"""The editor reads the AI worker's responses on a thread of its own, never in the frame loop.

``multiprocessing.Queue.get_nowait`` only checks that the pipe has something to read: it then waits,
with no limit, for the whole message. A worker killed while it is writing a large ``AIResponse``
leaves half a message, and the end of the pipe never comes, because the editor itself holds the
pipe's write end (a ``Queue`` keeps both ends): the editor's frame loop, which called
``get_nowait`` each frame, blocked for good and the window froze
(bugs/2026-12-28-the-editor-froze-when-the-ai-worker-was-killed-mid-result.md). A timeout does not
help: it covers only the wait for the lock and for the first bytes.

Two parts fix it, the way ``glitchygames.worker_log_relay`` fixed the same read for log lines:

- ``ResponseQueue`` closes the editor's copy of the write end once the worker has started
  (``close_editors_write_end``), so the worker's copy is the only one: its death, whole or in the
  middle of a message, is an end of file and the read fails at once instead of waiting. The owner
  agreed to this use of ``multiprocessing.Queue``'s private ``_writer`` (2026-12-28).
- ``AIResponseReader`` does the blocking read on a thread and hands each whole response to an
  in-process queue, which the frame loop polls without ever waiting. The thread ends by itself
  when the read fails with ``EOFError``, ``OSError``, ``ValueError`` or ``AssertionError`` (on
  Windows, CPython's ``PipeConnection._get_more_data`` asserts when the pipe ends in the middle of
  a message), or when ``stop`` is called. ``end_reason`` then says why, for the manager to report.

The reader is a thread, desktop only: the AI is off in the browser and in replays, so none starts
there.
"""

from __future__ import annotations

import logging
import multiprocessing
import multiprocessing.queues
import queue
import threading
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable
    from multiprocessing.connection import Connection

    from .models import AIResponse
    from .protocols import TimedQueueReader

# How long the thread waits for a response before it looks at whether it must stop
POLL_SECONDS = 0.05
# How long ``stop`` waits for the thread to end
STOP_JOIN_SECONDS = 5.0
# How long ``stop`` waits again, once it has closed the source under a thread stuck in a read
CLOSE_JOIN_SECONDS = 1.0

LOG = logging.getLogger('game.tools.bitmappy.ai_response_reader')


class ResponseQueue(multiprocessing.queues.Queue[tuple[str, 'AIResponse']]):
    """The worker's response queue, which can close the editor's copy of its write end."""

    # ``multiprocessing.Queue`` keeps its pipe's write end here (not in typeshed's stubs): this
    # declares it, and ``Queue.__init__`` sets it, which the checker cannot see
    _writer: Connection  # pyright: ignore[reportUninitializedInstanceVariable]

    def __init__(self) -> None:
        """Make the queue on the default context, as ``multiprocessing.Queue()`` does."""
        # The queue asks its context only for ``Lock`` and ``BoundedSemaphore``: no process starts
        # here (tests/test_child_launches_go_through_process.py lists this call for that reason)
        super().__init__(ctx=multiprocessing.get_context())

    def close_editors_write_end(self) -> None:
        """Close this process's copy of the pipe's write end, once the worker has started.

        Nothing is ever put on this queue here: from then on the worker's copy is the only one, so
        the worker's end, however it comes, is an end of file for the reader.
        """
        # The owner's yes (2026-12-28) to use this private attribute for this one purpose
        self._writer.close()


class AIResponseReader:
    """Takes the worker's responses off its queue on a thread, for the frame loop to poll."""

    def __init__(
        self,
        *,
        source: TimedQueueReader[tuple[str, AIResponse]],
        close_source: Callable[[], None] | None = None,
    ) -> None:
        """Make the reader (not yet reading).

        Args:
            source: The worker's response queue.
            close_source: What ends a read blocked on ``source`` (the queue's own ``close``, which
                closes the pipe's read end); ``stop`` calls it when the thread has not ended in
                ``STOP_JOIN_SECONDS``. None: a stuck thread is only reported.

        """
        self._source = source
        self._close_source = close_source
        self.arrived: queue.Queue[tuple[str, AIResponse]] = queue.Queue()
        self._stopping = threading.Event()
        self._thread: threading.Thread | None = None
        self.end_reason: str | None = None

    @property
    def is_running(self) -> bool:
        """Whether the reading thread is alive.

        Returns:
            True from ``start`` until the thread has ended.

        """
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        """Start reading (after the worker has started)."""
        self._thread = threading.Thread(
            target=self._read_until_ended, name='ai-response-reader', daemon=True
        )
        self._thread.start()

    def stop(self) -> bool:
        """Deliver what the worker wrote, end the thread, and wait for it ``STOP_JOIN_SECONDS``.

        Safe to call more than once. A thread in the middle of a message waits for the worker's
        end, so stop the worker first; one still waiting after ``STOP_JOIN_SECONDS`` has the
        source closed under it (``close_source``) and gets ``CLOSE_JOIN_SECONDS`` more.

        Returns:
            True when the thread has ended; False (after logging an error) when it is left running.

        """
        self._stopping.set()
        if self._thread is None:
            return True
        self._thread.join(timeout=STOP_JOIN_SECONDS)
        if self._thread.is_alive() and self._close_source is not None:
            # The thread looks at ``_stopping`` only between reads, so a read that waits for the
            # rest of a response cannot see it: closing the queue under it ends that read with the
            # OSError / ValueError / EOFError the loop takes for the end of the pipe
            # (glitchygames.worker_log_relay does the same; whether a close wakes a blocked read is
            # the OS's: bugs/2026-12-29-log-relay-stop-could-not-end-a-thread-stuck-in-a-read.md)
            self._close_source()
            self._thread.join(timeout=CLOSE_JOIN_SECONDS)
        if self._thread.is_alive():
            LOG.error(
                'The AI response reader thread did not end in %s s%s and is left running '
                '(a worker still holds the pipe, in the middle of a response)',
                STOP_JOIN_SECONDS,
                '' if self._close_source is None else f', nor {CLOSE_JOIN_SECONDS} s after close',
            )
            return False
        self._thread = None
        return True

    def _read_until_ended(self) -> None:
        """Hand each response to ``arrived`` until the worker is gone or ``stop`` is called.

        After ``stop``, the responses already on the queue are still delivered: the thread ends at
        the first wait that finds none.
        """
        while True:
            try:
                response = self._source.get(timeout=POLL_SECONDS)
            except queue.Empty:
                if self._stopping.is_set():
                    return
                continue
            except (EOFError, OSError, ValueError, AssertionError) as error:
                # The worker ended (a response cut short with it), or the queue was closed. A
                # Windows pipe reader asserts, with no message, when the pipe ends mid-message
                if not self._stopping.is_set():
                    self.end_reason = f'{type(error).__name__}: {error}'.rstrip(': ')
                return
            self.arrived.put(response)
