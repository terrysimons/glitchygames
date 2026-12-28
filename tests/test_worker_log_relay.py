"""Tests for glitchygames.worker_log_relay: a worker's log lines reach this process's logging.

The worker is a real process started with the ``spawn`` start method, as Bitmappy's AI worker is
on macOS and Windows: it inherits none of this process's logging handlers.
"""

from __future__ import annotations

import logging
import logging.handlers
import multiprocessing
import multiprocessing.queues
import os
import queue
import sys
import textwrap
import threading
from typing import TYPE_CHECKING

import pytest

from glitchygames.exit_codes import ExitCode
from glitchygames.process import OutputCapture, run_command
from glitchygames.worker_log_relay import (
    ParentLoggerForwarder,
    WorkerLogRelay,
    lowest_level_in_use,
    send_logs_to_parent,
)
from tests import worker_log_relay_stand_ins
from tests.ast_scanning import PROJECT_ROOT
from tests.worker_log_relay_stand_ins import WORKER_LOGGER_NAME

if TYPE_CHECKING:
    from multiprocessing.context import SpawnContext
    from pathlib import Path

# How long a test waits for a worker that is only starting or ending
WORKER_SECONDS = 60.0
SPAWN = multiprocessing.get_context('spawn')
RELAY_THREAD_NAME = 'worker-log-relay'


def relay_threads() -> list[threading.Thread]:
    """Return the relay threads that are alive.

    Returns:
        The threads.

    """
    return [thread for thread in threading.enumerate() if thread.name == RELAY_THREAD_NAME]


def run_worker_that_logs(
    *,
    relay: WorkerLogRelay,
    lines: list[tuple[int, str]],
    context: SpawnContext = SPAWN,
    level: int | None = None,
) -> None:
    """Start a worker that logs ``lines``, told to send from ``level``, and wait for its end."""
    worker = context.Process(
        target=worker_log_relay_stand_ins.log_lines_then_end,
        args=(relay.log_queue, lines, relay.worker_level if level is None else level),
    )
    worker.start()
    worker.join(timeout=WORKER_SECONDS)
    assert worker.exitcode == 0


def test_a_spawned_workers_lines_reach_this_processs_logging_in_order(caplog):
    """INFO and ERROR keep their level, logger name and order, and the traceback text."""
    caplog.set_level(logging.DEBUG, logger=WORKER_LOGGER_NAME)
    relay = WorkerLogRelay(context=SPAWN)
    relay.start()

    run_worker_that_logs(
        relay=relay, lines=[(logging.INFO, 'first, info'), (logging.ERROR, 'second, error')]
    )
    relay.stop()

    records = [record for record in caplog.records if record.name == WORKER_LOGGER_NAME]
    assert [(record.levelno, record.getMessage().splitlines()[0]) for record in records] == [
        (logging.INFO, 'first, info'),
        (logging.ERROR, 'second, error'),
        (logging.ERROR, 'the worker caught it'),
    ]
    assert 'ValueError: the worker failed' in records[-1].getMessage()


def test_the_worker_writes_nothing_to_its_own_standard_error(caplog, capfd):
    """Once, in this process's logging: not also on the worker's stderr (no line twice)."""
    caplog.set_level(logging.DEBUG, logger=WORKER_LOGGER_NAME)
    relay = WorkerLogRelay(context=SPAWN)
    relay.start()

    run_worker_that_logs(relay=relay, lines=[(logging.ERROR, 'only through the relay')])
    relay.stop()

    assert capfd.readouterr().err.count('only through the relay') == 0
    assert caplog.text.count('only through the relay') == 1


def test_this_processs_level_decides_what_is_delivered(caplog):
    """A record below the level its logger has here is dropped, one at it is kept."""
    caplog.set_level(logging.ERROR, logger=WORKER_LOGGER_NAME)
    relay = WorkerLogRelay(context=SPAWN)
    relay.start()

    run_worker_that_logs(
        relay=relay, lines=[(logging.INFO, 'too quiet'), (logging.ERROR, 'loud enough')]
    )
    relay.stop()

    assert 'loud enough' in caplog.text
    assert 'too quiet' not in caplog.text


def test_stopping_ends_the_thread_and_may_repeat():
    """No relay thread is left, and a second stop is harmless."""
    relay = WorkerLogRelay(context=SPAWN)
    relay.start()
    assert relay.is_running
    assert len(relay_threads()) == 1

    relay.stop()
    relay.stop()

    assert not relay.is_running
    assert relay_threads() == []


def test_stopping_before_starting_closes_the_queue_only():
    """A relay never started has no thread to end."""
    relay = WorkerLogRelay(context=SPAWN)

    relay.stop()

    assert not relay.is_running


def test_the_default_context_is_the_one_a_process_is_started_from():
    """With no context the queue is multiprocessing's own, as ``multiprocessing.Process`` uses."""
    relay = WorkerLogRelay()

    assert isinstance(relay.log_queue, multiprocessing.queues.Queue)
    relay.stop()


def test_stopping_after_the_worker_was_killed_returns_and_leaves_no_thread(caplog):
    """A worker that dies mid-run must not leave the thread, or hang the stop."""
    caplog.set_level(logging.DEBUG, logger=WORKER_LOGGER_NAME)
    relay = WorkerLogRelay(context=SPAWN)
    relay.start()
    ready = SPAWN.Event()
    worker = SPAWN.Process(
        target=worker_log_relay_stand_ins.log_one_line_then_wait, args=(relay.log_queue, ready)
    )
    worker.start()
    try:
        assert ready.wait(timeout=WORKER_SECONDS)
    finally:
        worker.kill()
        worker.join(timeout=WORKER_SECONDS)

    relay.stop()

    assert not worker.is_alive()
    assert not relay.is_running
    assert relay_threads() == []
    assert 'the worker is waiting' in caplog.text


def test_a_closed_queue_ends_the_delivery_loop():
    """A queue that cannot be read again ends the thread's loop instead of spinning."""
    relay = WorkerLogRelay(context=SPAWN)
    relay.log_queue.close()

    relay._deliver_until_stopped()

    relay.stop()


def test_forwarding_checks_this_processs_logger_level(caplog):
    """The forwarder drops a record this process's logger would not emit."""
    caplog.set_level(logging.WARNING, logger=WORKER_LOGGER_NAME)
    forwarder = ParentLoggerForwarder()
    quiet = logging.LogRecord(WORKER_LOGGER_NAME, logging.INFO, __file__, 1, 'quiet', None, None)
    loud = logging.LogRecord(WORKER_LOGGER_NAME, logging.ERROR, __file__, 1, 'loud', None, None)

    forwarder.forward(quiet)
    forwarder.forward(loud)

    assert [record.getMessage() for record in caplog.records] == ['loud']


def test_an_empty_queue_is_polled_until_stopped():
    """The loop waits through an empty queue and ends at the stop, with nothing delivered."""
    relay = WorkerLogRelay(context=SPAWN)
    with pytest.raises(queue.Empty):
        relay.log_queue.get(timeout=0.01)
    relay.start()

    relay.stop()

    assert relay_threads() == []


def test_a_worker_logs_through_one_queue_handler_at_every_level(mocker):
    """Inherited handlers go (no line twice), one QueueHandler stays, and DEBUG is let through."""
    root = logging.getLogger()
    inherited = mocker.Mock(spec=logging.Handler)
    mocker.patch.object(root, 'handlers', new=[inherited])
    mocker.patch.object(root, 'level', new=logging.WARNING)
    relay = WorkerLogRelay(context=SPAWN)

    send_logs_to_parent(relay.log_queue)

    assert [type(handler) for handler in root.handlers] == [logging.handlers.QueueHandler]
    assert root.level == logging.DEBUG
    logging.getLogger(WORKER_LOGGER_NAME).debug('sent, whatever the level here')
    record = relay.log_queue.get(timeout=WORKER_SECONDS)
    assert (record.name, record.levelno) == (WORKER_LOGGER_NAME, logging.DEBUG)
    inherited.handle.assert_not_called()
    relay.stop()


def test_a_worker_told_a_level_sends_nothing_below_it_and_the_parent_still_filters(caplog):
    """Two checks: the worker's cap (no DEBUG shipped to be dropped), then this process's level."""
    caplog.set_level(logging.DEBUG, logger=WORKER_LOGGER_NAME)
    relay = WorkerLogRelay(context=SPAWN)
    relay.start()

    run_worker_that_logs(
        relay=relay,
        lines=[(logging.DEBUG, 'debug'), (logging.INFO, 'info'), (logging.WARNING, 'warning')],
        level=logging.WARNING,
    )
    relay.stop()

    assert [record.getMessage().splitlines()[0] for record in caplog.records] == [
        'warning',
        'the worker caught it',
    ]


def test_the_level_a_worker_is_told_is_the_lowest_this_process_has(caplog, mocker):
    """Never above the root's level, and a logger's own lower level counts."""
    mocker.patch.object(logging.getLogger(), 'level', new=logging.WARNING)

    assert lowest_level_in_use() <= logging.WARNING

    caplog.set_level(logging.DEBUG, logger=WORKER_LOGGER_NAME)

    assert lowest_level_in_use() <= logging.DEBUG
    assert WorkerLogRelay(context=SPAWN).worker_level <= logging.DEBUG


def test_a_worker_level_caps_what_the_worker_sends(mocker):
    """Below the level it is told, a record is not even put on the queue."""
    root = logging.getLogger()
    mocker.patch.object(root, 'handlers', new=[])
    mocker.patch.object(root, 'level', new=logging.WARNING)
    relay = WorkerLogRelay(context=SPAWN)
    send_logs_to_parent(relay.log_queue, level=logging.INFO)

    logging.getLogger(WORKER_LOGGER_NAME).debug('too low')
    logging.getLogger(WORKER_LOGGER_NAME).info('sent')

    record = relay.log_queue.get(timeout=WORKER_SECONDS)
    assert (root.level, record.getMessage()) == (logging.INFO, 'sent')
    relay.stop()


# A program of its own: pytest's process has threads, and a fork of one may deadlock (and warns)
FORK_PROGRAM = textwrap.dedent("""
    import logging
    import multiprocessing
    import sys
    from pathlib import Path

    if __name__ == '__main__':
        from glitchygames.worker_log_relay import WorkerLogRelay
        from tests import worker_log_relay_stand_ins

        log_file = Path(sys.argv[1])
        file_handler = logging.FileHandler(log_file, encoding='utf-8')
        file_handler.setFormatter(logging.Formatter('%(name)s %(message)s'))
        logging.getLogger().addHandler(file_handler)
        logging.getLogger().setLevel(logging.DEBUG)
        context = multiprocessing.get_context('fork')
        relay = WorkerLogRelay(context=context)
        relay.start()
        worker = context.Process(
            target=worker_log_relay_stand_ins.log_lines_then_end,
            args=(relay.log_queue, [(logging.ERROR, 'once only')], relay.worker_level),
        )
        worker.start()
        worker.join(timeout=60)
        relay.stop()
        sys.exit(worker.exitcode)
""")


@pytest.mark.skipif(
    'fork' not in multiprocessing.get_all_start_methods(),
    reason='this platform has no fork start method (Windows)',
)
def test_a_forked_worker_writes_nothing_through_the_handlers_it_inherited(tmp_path: Path):
    """The parent's file handler is copied into a forked worker: the line is still in it once."""
    log_file = tmp_path / 'game.log'

    completed = run_command(
        command=[sys.executable, '-c', FORK_PROGRAM, str(log_file)],
        environment=os.environ,
        working_directory=PROJECT_ROOT,
        capture_output=OutputCapture.APART,
        timeout_seconds=WORKER_SECONDS,
    )

    assert completed.returncode == ExitCode.SUCCESS, completed.stderr
    lines = log_file.read_text(encoding='utf-8').splitlines()
    assert [line for line in lines if 'once only' in line] == ['worker.test once only']
