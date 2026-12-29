"""What runs in a spawned worker for tests/test_worker_log_relay.py (imported by name)."""

from __future__ import annotations

import logging
import threading
from typing import TYPE_CHECKING

from glitchygames.worker_log_relay import send_logs_to_parent

if TYPE_CHECKING:
    from multiprocessing.connection import Connection
    from multiprocessing.synchronize import Event

# The logger the stand-in workers log to, in the worker and (by name) in the test's process
WORKER_LOGGER_NAME = 'worker.test'
# How long each record of the killed worker is: more than a pipe holds, so a write is in progress
BIG_RECORD_CHARACTERS = 1_000_000


def log_lines_then_end(
    log_connection: Connection,
    lines: list[tuple[int, str]],
    level: int = logging.DEBUG,
) -> None:
    """Log each (level, message) in order, then a traceback, then end."""
    send_logs_to_parent(log_connection, level=level)
    logger = logging.getLogger(WORKER_LOGGER_NAME)
    for line_level, message in lines:
        logger.log(line_level, message)
    logger.error('the worker caught it', exc_info=ValueError('the worker failed'))


def log_one_line_then_wait(log_connection: Connection, ready: Event) -> None:
    """Log one line, say so, and wait to be killed."""
    send_logs_to_parent(log_connection)
    logging.getLogger(WORKER_LOGGER_NAME).error('the worker is waiting')
    ready.set()
    threading.Event().wait()


def log_big_records_until_killed(log_connection: Connection, ready: Event) -> None:
    """Log records far larger than a pipe holds, without end: a kill lands inside a write."""
    send_logs_to_parent(log_connection)
    logger = logging.getLogger(WORKER_LOGGER_NAME)
    big_message = 'x' * BIG_RECORD_CHARACTERS
    ready.set()
    while True:
        logger.error(big_message)


# What the numbered records hold between their number and their end marker
NUMBERED_FILLER_CHARACTERS = 200_000
NUMBERED_END_MARKER = ':end'


def numbered_record_message(number: int) -> str:
    """Return the message of numbered record ``number``: whole only when every part is there."""
    return f'{number}:' + 'y' * NUMBERED_FILLER_CHARACTERS + NUMBERED_END_MARKER


def log_numbered_records_until_killed(log_connection: Connection, ready: Event) -> None:
    """Log numbered records, each larger than a pipe holds, in a tight loop until killed."""
    send_logs_to_parent(log_connection)
    logger = logging.getLogger(WORKER_LOGGER_NAME)
    ready.set()
    number = 0
    while True:
        logger.error(numbered_record_message(number))
        number += 1


def log_with_an_unpicklable_extra_then_a_good_line(log_connection: Connection) -> None:
    """Log a record that cannot be pickled, then an ordinary one."""
    send_logs_to_parent(log_connection)
    logger = logging.getLogger(WORKER_LOGGER_NAME)
    logger.error('with a lock', extra={'lock': threading.Lock()})
    logger.error('after the bad one')
