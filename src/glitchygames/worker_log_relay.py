"""Log lines from a worker process reach the game's own logging.

A worker started through ``multiprocessing`` with the ``spawn`` start method (Bitmappy's AI
worker, on macOS and Windows and wherever the editor sets it) inherits none of the game's
logging handlers, so what it logged went only to its own standard error, never to the game's log
file (the owner, 2026-12-17: route them into the game's log). The answer is a pipe:

- In the parent, ``WorkerLogRelay`` owns a one-way pipe and a thread that takes each record off it
  and hands it to the logger of the same name in this process (``ParentLoggerForwarder``), so the
  parent's own handlers write it, with its level, its logger name and its traceback text.
- In the worker, ``send_logs_to_parent`` replaces the root logger's handlers with one
  ``PipeHandler`` on the pipe's write end, so nothing is written to the worker's own standard
  error as well.

Why a pipe and not the usual ``QueueHandler`` with a ``multiprocessing.Queue`` and a
``QueueListener`` (bugs/2026-12-28-ai-worker-logs-did-not-reach-the-game-log.md):

- ``QueueListener.stop`` writes a sentinel through the queue, which blocks for good when a killed
  worker died holding the queue's write lock.
- A ``Queue`` read blocks for good in the middle of a record a killed worker had half written,
  because the parent still holds the write end (measured on macOS: ``stop`` took its whole 5 s
  limit and left the thread, 6 runs in 8).
- A ``Queue`` is bounded by a semaphore (``queue.Full``, a "Logging error" in the worker, after
  32767 records the parent had not read) and holds semaphores that leak at shutdown when a
  relay is not closed.

With a pipe the parent closes its own copy of the write end once the worker has started
(``worker_started``), so the worker's end is the only one: when the worker dies, whole or in the
middle of a record, the read ends in ``EOFError`` and the thread ends by itself. A record a
killed worker had half written, and any it never wrote, are lost with it. On Windows a record cut
short can make CPython's own read raise a bare ``AssertionError`` (``assert left > 0`` in
``PipeConnection._get_more_data``) instead of ``EOFError``: the relay ends the thread on that
too, silently. ``stop`` delivers everything the worker wrote before it ended, without sending
anything through the pipe. A thread that has not ended within ``STOP_JOIN_SECONDS`` is stuck in a
read (``stop`` sets a flag the loop reads only between reads), so ``stop`` closes the reader under
it and waits ``CLOSE_JOIN_SECONDS`` more; only a thread that still has not ended is logged at ERROR
and left. Whether a close wakes a blocked read is the OS's: macOS does (measured); Linux does not
(measured: the thread stays until the writer end closes); Windows is meant to (CPython's
``PipeConnection`` read waits with no limit there, CircleCI job 9272, #438) but is unverified. It
only matters while a writer end stays open, as when ``worker_started`` was never called for a
worker that was started (bugs/2026-12-29-log-relay-stop-could-not-end-a-thread-stuck-in-a-read.md).

The pre-start window (Windows, CircleCI job 9180, 2026-12-28): starting a spawned worker pickles
the write end with ``multiprocessing.reduction.DupHandle`` and no process id, which duplicates the
handle into the editor; the worker closes that duplicate only when it unpickles its arguments,
about a second after the start. A worker killed before then leaves the duplicate open in the
editor, so the thread sees no end of the pipe and runs until ``stop`` ends it (the cause is read
from CPython's source, and tests/ print the process's handle counts on Windows to confirm it). On
macOS and Linux the worker inherits the descriptor and the editor holds no duplicate, so there
is no such window. The editor's cleanup always ends the thread; a worker killed in its first
second costs the thread its lifetime until then.

The parent's levels decide, twice: the worker sends only records at or above the lowest level
any logger had in the parent when the relay was made (``lowest_level_in_use``), so no DEBUG record
is pickled to be dropped, and the forwarder then drops those the parent's own logger would not
emit (``Logger.isEnabledFor``), so ``--log-level`` and a per-logger level apply to the worker as to
any other code. The cap is fixed when the relay is made: a logger whose level is lowered later gets
no worker records below the level the worker was started with.

A record the worker cannot pickle (an ``extra`` attribute that is a lock, say) is not sent: the
worker logs an ERROR record of its own (logger ``game.worker_log_relay``, with the traceback) naming
the lost record's logger and message, which reaches the game's log, and goes on. The relay is not
affected: the pickling happens before anything is written to the pipe.

The relay is a thread, desktop only: a worker is never started in the browser (the AI is off
there).
"""

from __future__ import annotations

import copy
import logging
import multiprocessing
import threading
from typing import TYPE_CHECKING, override

if TYPE_CHECKING:
    from multiprocessing.connection import Connection
    from multiprocessing.context import BaseContext

# The default context's pipe, as ``multiprocessing.Process`` starts its processes from, taken
# here once: a test that replaces a name in ``multiprocessing`` must not replace the relay's
DEFAULT_PIPE = multiprocessing.Pipe
# How long the forwarding thread waits for a record before it looks at whether it must stop
POLL_SECONDS = 0.05
# How long ``stop`` waits for the forwarding thread to deliver what is left
STOP_JOIN_SECONDS = 5.0
# How long ``stop`` waits again, once it has closed the reader under a thread stuck in a read
CLOSE_JOIN_SECONDS = 1.0

LOG = logging.getLogger('game.worker_log_relay')


def lowest_level_in_use() -> int:
    """Find the lowest level any logger in this process has set, the root's included.

    Returns:
        The level: records below it are dropped by every logger here (a logger with no level of
        its own takes its parent's, so none of them has a lower one).

    """
    levels = [logging.getLogger().level]
    levels.extend(
        logger.level
        for logger in list(logging.root.manager.loggerDict.values())
        if isinstance(logger, logging.Logger) and logger.level != logging.NOTSET
    )
    return min(levels)


class ParentLoggerForwarder:
    """Hands a worker's record to the logger of the same name in this process."""

    def forward(self, record: logging.LogRecord) -> None:
        """Deliver ``record`` to this process's logging if its logger would emit it.

        Args:
            record: A record from the worker (``PipeHandler`` has already put its message and
                traceback into ``record.msg``).

        """
        logger = logging.getLogger(record.name)
        if logger.isEnabledFor(record.levelno):
            logger.handle(record)


class PipeHandler(logging.Handler):
    """Sends each record, prepared as ``QueueHandler`` prepares it, through a pipe's write end."""

    def __init__(self, connection: Connection) -> None:
        """Take the pipe's write end."""
        super().__init__()
        # The message alone: ``logging.basicConfig`` would give a handler with no formatter its
        # own format, whose prefix the editor's handlers would then write a second time
        self.setFormatter(logging.Formatter())
        self.connection = connection

    @override
    def emit(self, record: logging.LogRecord) -> None:
        """Write the record to the pipe, which waits while the parent is not reading.

        The message and any traceback are formatted into the record (its arguments and exception
        may not unpickle in the parent). ``Handler.handle`` holds the handler's lock, so records
        are never interleaved. A record that cannot be pickled raises before anything is written,
        and is reported as a logging error (on the worker's standard error): the worker goes on.
        """
        prepared = self.prepared(record)
        try:
            self.connection.send(prepared)
        except OSError, ValueError:
            # The pipe is gone (the editor ended): no record can be sent, nor this one reported
            self.handleError(record)
        except Exception:
            # Not picklable (an ``extra`` that is a lock, a lambda...): nothing was written, so the
            # relay is not affected. Pickling fails as a TypeError (a lock, a module), a
            # PicklingError (a lambda, a local function), an AttributeError or whatever the
            # object's own __reduce__ raises: no short list of exceptions covers them, so every
            # one is caught, as logging's own handlers do. It is reported as a record of its own,
            # which is sent
            LOG.exception(
                'The worker could not send a log record, which is lost: logger %s, message %r',
                record.name,
                prepared.message,
            )

    def prepared(self, record: logging.LogRecord) -> logging.LogRecord:
        """Copy a record with its message and traceback as text, which any process can unpickle.

        Returns:
            The copy.

        """
        prepared = copy.copy(record)
        prepared.message = prepared.msg = self.format(record)
        prepared.args = None
        prepared.exc_info = prepared.exc_text = prepared.stack_info = None
        return prepared


class WorkerLogRelay:
    """The pipe a worker logs into, and the thread that delivers it to this process's logging."""

    def __init__(self, *, context: BaseContext | None = None) -> None:
        """Create the pipe (not yet read).

        Args:
            context: The multiprocessing context the worker is started from (None: the
                default, as ``multiprocessing.Process`` uses).

        """
        pipe = DEFAULT_PIPE if context is None else context.Pipe
        reader, writer = pipe(duplex=False)
        self._reader = reader
        self.log_connection = writer
        # What the worker is told to send: nothing below any level this process logs at now
        self.worker_level = lowest_level_in_use()
        self._forwarder = ParentLoggerForwarder()
        self._stopping = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def is_running(self) -> bool:
        """Whether the forwarding thread is alive.

        Returns:
            True from ``start`` until the thread has ended.

        """
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        """Start delivering the worker's records (before the worker starts)."""
        self._thread = threading.Thread(
            target=self._deliver_until_stopped, name='worker-log-relay', daemon=True
        )
        self._thread.start()

    def worker_started(self) -> None:
        """Close this process's copy of the write end, once the worker has started.

        From then on the worker's copy is the only one, so the worker's end, however it comes,
        ends the thread's read.
        """
        self.log_connection.close()

    def stop(self) -> None:
        """Deliver what the worker wrote, end the thread and close the pipe.

        Safe to call more than once, and when the worker was killed.
        """
        self._stopping.set()
        if self._thread is not None:
            self._thread.join(timeout=STOP_JOIN_SECONDS)
            if self._thread.is_alive():
                # The thread looks at ``_stopping`` only between reads, so a read that waits for
                # the rest of a record (a writer killed half way, another writer handle still
                # open) cannot see it: closing the reader under it ends that read with the
                # OSError / EOFError / ValueError the loop already takes for the end of the pipe
                self._reader.close()
                self._thread.join(timeout=CLOSE_JOIN_SECONDS)
            if self._thread.is_alive():
                LOG.error(
                    'The worker log relay thread did not end in %s s, nor %s s after its reader '
                    'was closed, and is left running (a worker still holds the pipe, or the '
                    'editor kept its end open)',
                    STOP_JOIN_SECONDS,
                    CLOSE_JOIN_SECONDS,
                )
                return
            self._thread = None
        self.log_connection.close()
        self._reader.close()

    def _deliver_until_stopped(self) -> None:
        """Forward records in the order they were written until the worker is gone or stopped."""
        while True:
            try:
                if not self._reader.poll(POLL_SECONDS):
                    if self._stopping.is_set():
                        return
                    continue
                record = self._reader.recv()
            except EOFError, OSError, ValueError:
                # The worker ended (a record cut short with it), or the pipe was closed
                return
            except AssertionError:
                # CPython's Windows ``PipeConnection._get_more_data`` (multiprocessing/
                # connection.py) does ``assert left > 0`` after ERROR_MORE_DATA. A worker killed
                # half way through writing a large record leaves ``PeekNamedPipe`` reporting
                # nothing left, so the read raises a bare AssertionError instead of EOFError
                # (CircleCI job 9200, 2026-12-28). It is the same end of pipe: the partial
                # record is lost with the worker. Caught around the read only, and silent like
                # the two cases above (the module docstring is the contract).
                return
            self._forwarder.forward(record)


def send_logs_to_parent(connection: Connection, *, level: int = logging.DEBUG) -> None:
    """Send everything this process logs to the parent's ``WorkerLogRelay`` (in the worker).

    The root logger gets one ``PipeHandler`` and nothing else (a worker copied from its parent by
    ``fork`` would otherwise also write through the handlers it inherited), at ``level``: the
    parent's levels decide what is written.

    This configures the worker's logging, which the repository's logger-level guard
    (tests/test_logger_level_source_guard.py) allows only where a command starts: a spawned
    worker's first call is its process start (a fresh interpreter, nothing configured before it),
    so it is the worker's own ``logging.basicConfig``, not a level set on a logger a module
    imported. ``force=True`` replaces handlers a ``fork`` worker inherited.

    Args:
        connection: The relay's ``log_connection``.
        level: The relay's ``worker_level``: records below it are not sent.

    """
    logging.basicConfig(level=level, handlers=[PipeHandler(connection)], force=True)
