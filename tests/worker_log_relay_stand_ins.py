"""What runs in a spawned worker for tests/test_worker_log_relay.py (imported by name)."""

from __future__ import annotations

import logging
import threading
from typing import TYPE_CHECKING

from glitchygames.worker_log_relay import send_logs_to_parent

if TYPE_CHECKING:
    import multiprocessing
    from multiprocessing.synchronize import Event

# The logger the stand-in workers log to, in the worker and (by name) in the test's process
WORKER_LOGGER_NAME = 'worker.test'


def log_lines_then_end(
    log_queue: multiprocessing.Queue[logging.LogRecord],
    lines: list[tuple[int, str]],
    level: int = logging.DEBUG,
) -> None:
    """Log each (level, message) in order, the last with a traceback, then end."""
    send_logs_to_parent(log_queue, level=level)
    logger = logging.getLogger(WORKER_LOGGER_NAME)
    for line_level, message in lines:
        logger.log(line_level, message)
    logger.error('the worker caught it', exc_info=ValueError('the worker failed'))


def log_one_line_then_wait(
    log_queue: multiprocessing.Queue[logging.LogRecord], ready: Event
) -> None:
    """Log one line, say so, and wait to be killed."""
    send_logs_to_parent(log_queue)
    logging.getLogger(WORKER_LOGGER_NAME).error('the worker is waiting')
    ready.set()
    threading.Event().wait()
