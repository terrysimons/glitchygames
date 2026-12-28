"""Log lines from a worker process reach the game's own logging.

A worker started through ``multiprocessing`` with the ``spawn`` start method (Bitmappy's AI
worker, on macOS and Windows and wherever the editor sets it) inherits none of the game's
logging handlers, so what it logged went only to its own standard error, never to the game's log
file (the owner, 2026-12-17: route them into the game's log). The standard answer is a queue:

- In the parent, ``WorkerLogRelay`` owns a ``multiprocessing`` queue and a thread that takes
  each record off it and hands it to the logger of the same name in this process
  (``ParentLoggerForwarder``), so the parent's own handlers write it, with its level, its logger
  name and its traceback text.
- In the worker, ``send_logs_to_parent`` replaces the root logger's handlers with one
  ``logging.handlers.QueueHandler`` on that queue, so nothing is written to the worker's own
  standard error as well.

The parent's levels decide, twice: the worker sends only records at or above the lowest level
any logger has in the parent when the relay was made (``lowest_level_in_use``), so no DEBUG record
is pickled to be dropped, and the forwarder then drops those the parent's own logger would not
emit (``Logger.isEnabledFor``), so ``--log-level`` and a per-logger level apply to the worker as to
any other code.

The listener is a thread, desktop only: a worker is never started in the browser (the AI is off
there). ``stop`` ends it without sending anything through the queue (the standard library's
``QueueListener.stop`` writes a sentinel, which blocks for good when a killed worker died holding
the queue's write lock, so the standard listener is not used), so it also returns when the worker
was killed. Records still in the queue are delivered first; those a killed worker never wrote are
lost with it.
"""

from __future__ import annotations

import logging
import logging.handlers
import multiprocessing
import queue
import threading
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from multiprocessing.context import BaseContext

# The default context's queue, as ``multiprocessing.Process`` starts its processes from, taken
# here once: a test that replaces the name ``multiprocessing.Queue`` for its own queues must not
# replace the one the relay's thread reads
DEFAULT_QUEUE = multiprocessing.Queue
# How long the forwarding thread waits for a record before it looks at whether it must stop
POLL_SECONDS = 0.05
# How long ``stop`` waits for the forwarding thread to deliver what is left
STOP_JOIN_SECONDS = 5.0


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
            record: A record from the worker (QueueHandler has already put its message and
                traceback into ``record.msg``).

        """
        logger = logging.getLogger(record.name)
        if logger.isEnabledFor(record.levelno):
            logger.handle(record)


class WorkerLogRelay:
    """The queue a worker logs into, and the thread that delivers it to this process's logging."""

    def __init__(self, *, context: BaseContext | None = None) -> None:
        """Create the queue (not yet read).

        Args:
            context: The multiprocessing context the worker is started from (None: the
                default, as ``multiprocessing.Process`` uses).

        """
        self.log_queue: multiprocessing.Queue[logging.LogRecord] = (
            DEFAULT_QUEUE() if context is None else context.Queue()
        )
        # What the worker is told to send: nothing below any level this process logs at now
        self.worker_level = lowest_level_in_use()
        self._forwarder = ParentLoggerForwarder()
        self._stopping = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def is_running(self) -> bool:
        """Whether the forwarding thread is alive.

        Returns:
            True from ``start`` until ``stop`` has ended the thread.

        """
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        """Start delivering the worker's records (before the worker starts)."""
        self._thread = threading.Thread(
            target=self._deliver_until_stopped, name='worker-log-relay', daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        """Deliver what is queued, end the thread and close the queue.

        Safe to call more than once, and when the worker was killed.
        """
        self._stopping.set()
        if self._thread is not None:
            self._thread.join(timeout=STOP_JOIN_SECONDS)
            self._thread = None
        self.log_queue.close()

    def _deliver_until_stopped(self) -> None:
        """Forward records in the order they were queued until stopped and the queue is empty."""
        while True:
            try:
                record = self.log_queue.get(timeout=POLL_SECONDS)
            except queue.Empty:
                if self._stopping.is_set():
                    return
                continue
            except OSError, ValueError, EOFError:
                # A closed or broken queue never recovers
                return
            self._forwarder.forward(record)


def send_logs_to_parent(
    log_queue: multiprocessing.Queue[logging.LogRecord], *, level: int = logging.DEBUG
) -> None:
    """Send everything this process logs to the parent's ``WorkerLogRelay`` (in the worker).

    The root logger gets one ``QueueHandler`` and nothing else (a worker copied from its parent by
    ``fork`` would otherwise also write through the handlers it inherited), at ``level``: the
    parent's levels decide what is written.

    Args:
        log_queue: The relay's ``log_queue``.
        level: The relay's ``worker_level``: records below it are not sent.

    """
    root = logging.getLogger()
    root.handlers[:] = [logging.handlers.QueueHandler(log_queue)]
    root.setLevel(level)
