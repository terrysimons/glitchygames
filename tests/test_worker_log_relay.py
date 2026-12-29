"""Tests for glitchygames.worker_log_relay: a worker's log lines reach this process's logging.

The worker is a real process started with the ``spawn`` start method, as Bitmappy's AI worker is
on macOS and Windows: it inherits none of this process's logging handlers.
"""

from __future__ import annotations

import logging
import multiprocessing
import multiprocessing.connection
import os
import struct
import sys
import textwrap
import threading
from typing import TYPE_CHECKING, Any

import pytest

from glitchygames.exit_codes import ExitCode
from glitchygames.process import OutputCapture, run_command
from glitchygames.worker_log_relay import (
    POLL_SECONDS,
    ParentLoggerForwarder,
    PipeHandler,
    WorkerLogRelay,
    lowest_level_in_use,
    send_logs_to_parent,
)
from tests import worker_log_relay_stand_ins
from tests.ast_scanning import PROJECT_ROOT
from tests.worker_log_relay_stand_ins import WORKER_LOGGER_NAME

if TYPE_CHECKING:
    from collections.abc import Callable, Generator
    from pathlib import Path

    from pytest_mock import MockerFixture

# How long a test waits for a worker that is only starting or ending
WORKER_SECONDS = 60.0
SPAWN = multiprocessing.get_context('spawn')
RELAY_THREAD_NAME = 'worker-log-relay'
# How many times a worker is killed in the middle of a record: a kill lands inside a write most
# of the time (6 runs in 8 on the queue this replaced), so the loop makes missing it improbable
KILLS = 3


class CollectingHandler(logging.Handler):
    """Keeps every record that reaches it, whatever its level, and says when one has."""

    def __init__(self) -> None:
        """Start empty, at level 0 (NOTSET), so only the logger's own level filters."""
        super().__init__(level=logging.NOTSET)
        self.records: list[logging.LogRecord] = []
        self.received = threading.Event()

    def emit(self, record: logging.LogRecord) -> None:
        """Keep the record."""
        self.records.append(record)
        self.received.set()


@pytest.fixture
def worker_logger() -> Generator[tuple[logging.Logger, CollectingHandler]]:
    """Give the logger the stand-in workers log to, with a handler that accepts every level.

    The handler is at level 0, so which records it holds is decided only by the logger's level
    (``caplog.set_level`` would raise its own handler's level as well, hiding a filter that
    stopped working). The logger does not propagate, so nothing reaches the root logger.

    Yields:
        The logger, and the handler holding what reaches it.

    """
    logger = logging.getLogger(WORKER_LOGGER_NAME)
    handler = CollectingHandler()
    saved = (logger.level, logger.propagate)
    logger.addHandler(handler)
    logger.propagate = False
    logger.setLevel(logging.DEBUG)
    yield logger, handler
    logger.removeHandler(handler)
    logger.setLevel(saved[0])
    logger.propagate = saved[1]


@pytest.fixture(autouse=True)
def every_relay_is_stopped(mocker: MockerFixture) -> Generator[None]:
    """Stop each relay a test made, even when the test failed before its own ``stop``.

    Windows CI (job 9157, 2026-12-28) showed a test that crashed mid-way leaving its relay thread
    running, which then failed the tests after it ("left process-wide state changed"). The real
    ``__init__`` runs; this only remembers the instance so the finalizer can close both pipe ends
    and stop the thread.

    Yields:
        Nothing.

    """
    made: list[WorkerLogRelay] = []
    real_init = WorkerLogRelay.__init__

    def remembering_init(self: WorkerLogRelay, **keywords: Any) -> None:
        real_init(self, **keywords)
        made.append(self)

    mocker.patch.object(WorkerLogRelay, '__init__', remembering_init)
    yield
    for relay in made:
        relay.log_connection.close()
        relay.stop()


def relay_threads() -> list[threading.Thread]:
    """Return the relay threads that are alive.

    Returns:
        The threads.

    """
    return [thread for thread in threading.enumerate() if thread.name == RELAY_THREAD_NAME]


def messages(handler: CollectingHandler) -> list[str]:
    """Return the first line of each record's message, in the order they arrived.

    Returns:
        The lines.

    """
    return [record.getMessage().splitlines()[0] for record in handler.records]


def run_worker_that_logs(
    *,
    relay: WorkerLogRelay,
    lines: list[tuple[int, str]],
    level: int | None = None,
) -> None:
    """Start a spawned worker that logs ``lines``, told to send from ``level``, and wait for it."""
    worker = SPAWN.Process(
        target=worker_log_relay_stand_ins.log_lines_then_end,
        args=(relay.log_connection, lines, relay.worker_level if level is None else level),
    )
    worker.start()
    relay.worker_started()
    worker.join(timeout=WORKER_SECONDS)
    assert worker.exitcode == 0


def test_a_spawned_workers_lines_reach_this_processs_logging_in_order(worker_logger):
    """INFO and ERROR keep their level, logger name and order, and the traceback text."""
    _logger, handler = worker_logger
    relay = WorkerLogRelay(context=SPAWN)
    relay.start()

    run_worker_that_logs(
        relay=relay, lines=[(logging.INFO, 'first, info'), (logging.ERROR, 'second, error')]
    )
    relay.stop()

    assert [(record.levelno, record.name) for record in handler.records] == [
        (logging.INFO, WORKER_LOGGER_NAME),
        (logging.ERROR, WORKER_LOGGER_NAME),
        (logging.ERROR, WORKER_LOGGER_NAME),
    ]
    assert messages(handler) == ['first, info', 'second, error', 'the worker caught it']
    assert 'ValueError: the worker failed' in handler.records[-1].getMessage()


def test_the_worker_writes_nothing_to_its_own_standard_error(worker_logger, capfd):
    """Once, in this process's logging: not also on the worker's stderr (no line twice)."""
    _logger, handler = worker_logger
    relay = WorkerLogRelay(context=SPAWN)
    relay.start()

    run_worker_that_logs(relay=relay, lines=[(logging.ERROR, 'only through the relay')])
    relay.stop()

    assert capfd.readouterr().err.count('only through the relay') == 0
    assert messages(handler).count('only through the relay') == 1


def test_this_processs_logger_level_is_the_second_filter(worker_logger):
    """The worker is told a level lower than this logger's: this logger's level drops the rest."""
    logger, handler = worker_logger
    logger.setLevel(logging.ERROR)
    relay = WorkerLogRelay(context=SPAWN)
    relay.start()

    run_worker_that_logs(
        relay=relay,
        lines=[(logging.DEBUG, 'debug'), (logging.INFO, 'info'), (logging.ERROR, 'loud enough')],
        level=logging.DEBUG,
    )
    relay.stop()

    assert messages(handler) == ['loud enough', 'the worker caught it']


def test_a_worker_told_a_level_sends_nothing_below_it(worker_logger):
    """The worker's cap is the first filter: this logger would have taken every record."""
    _logger, handler = worker_logger
    relay = WorkerLogRelay(context=SPAWN)
    relay.start()

    run_worker_that_logs(
        relay=relay,
        lines=[(logging.DEBUG, 'debug'), (logging.INFO, 'info'), (logging.WARNING, 'warning')],
        level=logging.WARNING,
    )
    relay.stop()

    assert messages(handler) == ['warning', 'the worker caught it']


def test_forwarding_checks_this_processs_logger_level(worker_logger):
    """The forwarder drops a record this process's logger would not emit, whatever the handlers."""
    logger, handler = worker_logger
    logger.setLevel(logging.WARNING)
    forwarder = ParentLoggerForwarder()
    quiet = logging.LogRecord(WORKER_LOGGER_NAME, logging.INFO, __file__, 1, 'quiet', None, None)
    loud = logging.LogRecord(WORKER_LOGGER_NAME, logging.ERROR, __file__, 1, 'loud', None, None)

    forwarder.forward(quiet)
    forwarder.forward(loud)

    assert messages(handler) == ['loud']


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


def test_stopping_before_starting_closes_the_pipe_only():
    """A relay never started has no thread to end."""
    relay = WorkerLogRelay(context=SPAWN)

    relay.stop()

    assert not relay.is_running


def test_the_default_context_is_the_one_a_process_is_started_from():
    """With no context the pipe is multiprocessing's own, as ``multiprocessing.Process`` uses."""
    relay = WorkerLogRelay()
    own_writer, own_reader = multiprocessing.Pipe()

    # The class is the platform's own (Connection on POSIX, PipeConnection on Windows)
    assert type(relay.log_connection) is type(own_writer)
    own_writer.close()
    own_reader.close()
    relay.stop()


@pytest.mark.parametrize('kill', range(KILLS))
def test_a_worker_killed_in_the_middle_of_a_record_leaves_no_thread(worker_logger, kill):
    """The thread ends by itself when the worker does: a record cut short is lost, none hangs.

    On the queue this replaced, ``stop`` took its whole limit and left the thread blocked in the
    middle of the record in 6 runs of 8.
    """
    _logger, handler = worker_logger
    relay = WorkerLogRelay(context=SPAWN)
    relay.start()
    ready = SPAWN.Event()
    worker = SPAWN.Process(
        target=worker_log_relay_stand_ins.log_big_records_until_killed,
        args=(relay.log_connection, ready),
    )
    worker.start()
    relay.worker_started()
    try:
        assert ready.wait(timeout=WORKER_SECONDS)
        assert handler.received.wait(timeout=WORKER_SECONDS)
    finally:
        worker.kill()
        worker.join(timeout=WORKER_SECONDS)

    relay.stop()

    assert not worker.is_alive()
    assert relay_threads() == []


ON_WINDOWS = sys.platform == 'win32'


def write_cut_short_record(*, connection: multiprocessing.connection.Connection) -> None:
    """Write a length header promising 100 bytes, and 3 of them: what a killed worker leaves.

    POSIX only: there a record is a length header and its bytes in a byte stream, and the
    connection's file number is a descriptor.
    """
    os.write(connection.fileno(), struct.pack('!i', 100) + b'abc')


def relay_errors(caplog: pytest.LogCaptureFixture) -> list[str]:
    """Return what the relay itself reported at ERROR or above (not the worker's own records).

    Returns:
        The messages.

    """
    return [
        record.getMessage()[:200]
        for record in caplog.records
        if record.name == 'game.worker_log_relay' and record.levelno >= logging.ERROR
    ]


def kill_a_real_writer_mid_stream(
    *, relay: WorkerLogRelay, handler: CollectingHandler, worker_end_stays_open: bool
) -> None:
    """Kill a spawned worker that sends numbered records without pause, then stop the relay.

    The worker is killed (a process kill, not an exit) once records are arriving, so it dies in
    the middle of one almost every time. The delivered records must be whole ones, numbered 0, 1,
    2, ... without a gap, each with all its filler and its end marker.

    Args:
        relay: The relay, started.
        handler: What collects the records the relay delivers.
        worker_end_stays_open: Whether this process keeps its copy of the worker's end open
            (``worker_started`` not called), as the relay's own reader then has a writer left.
    """
    ready = SPAWN.Event()
    worker = SPAWN.Process(
        target=worker_log_relay_stand_ins.log_numbered_records_until_killed,
        args=(relay.log_connection, ready),
    )
    worker.start()
    if not worker_end_stays_open:
        relay.worker_started()
    try:
        assert ready.wait(timeout=WORKER_SECONDS)
        assert handler.received.wait(timeout=WORKER_SECONDS)
    finally:
        worker.kill()
        worker.join(timeout=WORKER_SECONDS)
    assert not worker.is_alive()

    relay.stop()

    delivered = messages(handler)
    assert delivered, 'no record arrived before the kill'
    assert delivered == [
        worker_log_relay_stand_ins.numbered_record_message(number)
        for number in range(len(delivered))
    ]


def test_a_killed_real_writer_delivers_only_whole_records_and_the_thread_ends(worker_logger):
    """On every platform: a record is whole or lost, never half, and no thread is left.

    A real spawned writer is killed in the middle of its stream. On Windows a message pipe makes
    a half record impossible (the claim this test proves there); on POSIX the reader drops a
    record cut short.
    """
    _logger, handler = worker_logger
    relay = WorkerLogRelay(context=SPAWN)
    relay.start()

    kill_a_real_writer_mid_stream(relay=relay, handler=handler, worker_end_stays_open=False)

    assert relay_threads() == []


def test_a_record_cut_short_ends_the_thread_once_the_worker_end_is_closed(worker_logger):
    """Half a record in the pipe, then no writer left: the read ends instead of waiting.

    Two branches, one per platform: POSIX writes half a record by hand; Windows, where a message
    pipe cannot hold half a record, kills a real writer mid-stream and finds only whole records.
    """
    _logger, handler = worker_logger
    relay = WorkerLogRelay(context=SPAWN)
    relay.start()

    if ON_WINDOWS:
        kill_a_real_writer_mid_stream(relay=relay, handler=handler, worker_end_stays_open=False)
    else:
        write_cut_short_record(connection=relay.log_connection)
        relay.worker_started()
        relay.stop()
        assert handler.records == []

    assert relay_threads() == []


def test_a_thread_stuck_in_a_cut_short_record_is_reported_not_hidden(
    worker_logger, caplog, mocker: MockerFixture
):
    """A worker end kept open (``worker_started`` never called) is the one way a read can hang.

    One branch per platform, each asserting what that platform does when ``stop`` closes the
    reader under a read stuck in half a record:

    - macOS: the close wakes the blocked read (it fails with ``OSError: got end of file during
      message``): the thread ends and nothing is reported (measured).
    - Linux and other POSIX: the close does not wake a ``read`` blocked in the kernel: the thread
      stays, ``stop`` says so at ERROR, and it ends once the end is closed (measured in a
      ``python:3.13-slim`` container on Docker Desktop, 2026-12-29: an arm64 VM, not CircleCI's
      3.15 amd64 image).
    - Windows: a message pipe cannot be read half way by ``poll``, but CPython's read can still
      trip over a writer killed mid-record (round 4: it raises ``AssertionError``, which the
      relay treats as end of pipe); a real writer is killed mid-stream with the editor's end
      open, only whole records arrive, and the expectation is that closing the reader ends a read
      pending there, so nothing is reported at ERROR. UNVERIFIED: only a Windows run confirms it.

    The still-blocked case is also forced, with no OS involved, by
    ``test_a_reader_that_stays_blocked_after_the_close_is_still_reported``.
    """
    _logger, handler = worker_logger
    relay = WorkerLogRelay(context=SPAWN)
    relay.start()

    if ON_WINDOWS:
        with caplog.at_level(logging.ERROR, logger='game.worker_log_relay'):
            kill_a_real_writer_mid_stream(relay=relay, handler=handler, worker_end_stays_open=True)
        assert 'did not end' not in caplog.text
        assert relay_errors(caplog) == []
    else:
        write_cut_short_record(connection=relay.log_connection)
        mocker.patch('glitchygames.worker_log_relay.STOP_JOIN_SECONDS', 0.3)
        mocker.patch('glitchygames.worker_log_relay.CLOSE_JOIN_SECONDS', 0.3)

        with caplog.at_level(logging.ERROR, logger='game.worker_log_relay'):
            relay.stop()

        if sys.platform == 'darwin':
            assert not relay.is_running
            assert relay_errors(caplog) == []
        else:
            assert relay.is_running
            assert 'did not end in 0.3 s' in caplog.text

        relay.worker_started()
        relay.stop()

    assert relay_threads() == []


class StubReader:
    """A reader whose ``poll`` is scripted, so a branch is forced, not left to thread timing."""

    def __init__(
        self,
        *,
        release: threading.Event | None = None,
        idle_polls: int = 0,
        recv_error: BaseException | None = None,
    ) -> None:
        """Script the reader: block until ``release``, go idle ``idle_polls`` times, or fail.

        With ``recv_error`` the reader reports a record ready and ``recv`` raises that error.
        """
        self.release = release
        self.recv_error = recv_error
        self.idle_polls = idle_polls
        self.polls = 0
        self.timeouts: list[float] = []
        self.on_last_idle_poll: Callable[[], None] | None = None

    def poll(self, timeout: float) -> bool:
        """Report nothing ready, after waiting for ``release`` when there is one.

        Returns:
            True when ``recv_error`` is scripted (a record is "ready"), else False.

        """
        self.polls += 1
        self.timeouts.append(timeout)
        if self.recv_error is not None:
            return True
        if self.release is not None:
            self.release.wait(timeout=30)
        elif self.polls >= self.idle_polls and self.on_last_idle_poll is not None:
            self.on_last_idle_poll()
        return False

    def recv(self) -> object:
        """Raise the scripted error, as a read cut short by a killed writer does.

        The scripted error is raised as is.

        Raises:
            AssertionError: When no error was scripted (a misuse of the stub).

        """
        if self.recv_error is None:
            message = 'StubReader.recv called with no recv_error scripted'
            raise AssertionError(message)
        raise self.recv_error

    def close(self) -> None:
        """Close nothing (the relay closes its reader at the end of ``stop``)."""


def test_a_thread_that_outlives_the_stop_wait_is_reported_on_every_platform(
    caplog, mocker: MockerFixture
):
    """``stop`` logs at ERROR and returns when the thread has not ended within its limit.

    The thread is held in its read by a reader that blocks until released, so the thread is
    alive at the join on every OS (no killed worker, no platform pipe behavior, no timing).
    """
    release = threading.Event()
    relay = WorkerLogRelay(context=SPAWN)
    mocker.patch.object(relay, '_reader', StubReader(release=release))
    mocker.patch('glitchygames.worker_log_relay.STOP_JOIN_SECONDS', 0.05)
    mocker.patch('glitchygames.worker_log_relay.CLOSE_JOIN_SECONDS', 0.05)
    relay.start()

    try:
        with caplog.at_level(logging.ERROR, logger='game.worker_log_relay'):
            relay.stop()

        assert 'did not end in 0.05 s' in caplog.text
        assert relay.is_running
    finally:
        release.set()
        relay.stop()

    assert relay_threads() == []


class BlockingReader:
    """A reader whose ``recv`` blocks until ``close`` is called, then fails as a closed one does.

    Built from the contract of ``multiprocessing.connection.Connection``: a ``recv`` waiting for the
    rest of a record raises ``OSError`` ("handle is closed") when the handle is closed under it
    (``EOFError`` and ``ValueError`` are the other ends of a pipe the loop knows). No platform pipe,
    no timing: the event is the only thing that releases the thread.
    """

    def __init__(self, *, error: BaseException) -> None:
        """Say which error the released ``recv`` raises."""
        self.error = error
        self.in_recv = threading.Event()
        self.closed = threading.Event()
        self.close_calls = 0
        self.timeouts: list[float] = []

    def poll(self, timeout: float) -> bool:
        """Report a record ready, as the first bytes of a record cut short are.

        Returns:
            True.

        """
        self.timeouts.append(timeout)
        return True

    def recv(self) -> object:
        """Block as a read in the middle of a record does, until ``close``.

        Raises:
            AssertionError: When ``close`` is never called (a misuse of the stub).

        """
        self.in_recv.set()
        if not self.closed.wait(timeout=WORKER_SECONDS):
            message = 'BlockingReader.close was never called'
            raise AssertionError(message)
        raise self.error

    def close(self) -> None:
        """Release a blocked ``recv`` (idempotent, as a Connection's close is)."""
        self.close_calls += 1
        self.closed.set()


@pytest.mark.parametrize('error', [OSError('handle is closed'), EOFError(), ValueError('closed')])
def test_stop_closes_the_reader_so_a_thread_stuck_in_a_read_ends(
    error, caplog, mocker: MockerFixture
):
    """A thread blocked in ``recv`` is reached by ``stop`` closing the reader, and ends quietly.

    The thread waits for the rest of a record (a record cut short, a writer handle still open).

    Before the fix ``stop`` only set the flag the loop reads between reads, so it logged "did not
    end" and left the thread (Windows CI job 9272, #438).
    """
    thread_exceptions = mocker.patch('threading.excepthook')
    relay = WorkerLogRelay(context=SPAWN)
    reader = BlockingReader(error=error)
    mocker.patch.object(relay, '_reader', reader)
    mocker.patch('glitchygames.worker_log_relay.STOP_JOIN_SECONDS', 0.05)
    relay.start()
    assert reader.in_recv.wait(timeout=WORKER_SECONDS)

    with caplog.at_level(logging.ERROR, logger='game.worker_log_relay'):
        relay.stop()

    assert reader.closed.is_set()
    assert not relay.is_running
    assert relay_threads() == []
    assert 'game.worker_log_relay' not in {record.name for record in caplog.records}
    thread_exceptions.assert_not_called()


def test_a_reader_that_stays_blocked_after_the_close_is_still_reported(
    caplog, mocker: MockerFixture
):
    """Closing is an attempt, not a promise (POSIX: a ``read`` is not woken by a close).

    The reader is closed, the thread is joined once more briefly, and only a thread that STILL
    did not end is reported at ERROR, with both limits.
    """
    release = threading.Event()
    reader = StubReader(release=release)
    close = mocker.spy(reader, 'close')
    relay = WorkerLogRelay(context=SPAWN)
    mocker.patch.object(relay, '_reader', reader)
    mocker.patch('glitchygames.worker_log_relay.STOP_JOIN_SECONDS', 0.05)
    mocker.patch('glitchygames.worker_log_relay.CLOSE_JOIN_SECONDS', 0.05)
    relay.start()

    try:
        with caplog.at_level(logging.ERROR, logger='game.worker_log_relay'):
            relay.stop()

        close.assert_called_once_with()
        assert 'did not end in 0.05 s, nor 0.05 s after its reader was closed' in caplog.text
        assert relay.is_running
    finally:
        release.set()
        relay.stop()

    assert relay_threads() == []


def test_a_read_that_trips_cpythons_windows_assert_ends_the_thread_quietly(
    caplog, mocker: MockerFixture
):
    """A killed writer mid-record makes CPython's Windows read raise a bare ``AssertionError``.

    CircleCI job 9200 (2026-12-28): ``PipeConnection._get_more_data`` asserts ``left > 0`` after
    ERROR_MORE_DATA, and ``PeekNamedPipe`` reported nothing left because the writer was killed
    half way through a record. The relay treats it as the end of the pipe, as for ``EOFError``:
    the thread ends by itself, ``stop`` returns, nothing is reported at ERROR and no exception
    escapes the thread (pytest reports one as ``PytestUnhandledThreadExceptionWarning``).
    """
    thread_exceptions = mocker.patch('threading.excepthook')
    relay = WorkerLogRelay(context=SPAWN)
    mocker.patch.object(relay, '_reader', StubReader(recv_error=AssertionError()))

    with caplog.at_level(logging.ERROR, logger='game.worker_log_relay'):
        relay.start()
        thread = relay._thread
        assert thread is not None
        thread.join(timeout=WORKER_SECONDS)
        ended_by_itself = not thread.is_alive()
        relay.stop()

    assert ended_by_itself
    assert not relay.is_running
    assert 'game.worker_log_relay' not in {record.name for record in caplog.records}
    thread_exceptions.assert_not_called()
    assert relay_threads() == []


def test_an_idle_poll_is_repeated_until_the_relay_is_stopped(mocker: MockerFixture):
    """A poll that finds nothing, with no stop asked for, polls again; the stop ends the loop.

    The reader reports nothing ready a counted number of times, then the stop is set: the loop
    must have polled once per idle report, with no waiting.
    """
    relay = WorkerLogRelay(context=SPAWN)
    reader = StubReader(idle_polls=3)
    reader.on_last_idle_poll = relay._stopping.set
    mocker.patch.object(relay, '_reader', reader)

    relay._deliver_until_stopped()

    assert reader.polls == 3
    assert reader.timeouts == [POLL_SECONDS] * 3


def test_a_record_that_cannot_be_pickled_is_reported_and_the_worker_and_relay_go_on(
    worker_logger, caplog, capfd
):
    """What the user sees: an ERROR record in the game's log naming the lost one, then the rest."""
    _logger, handler = worker_logger
    relay = WorkerLogRelay(context=SPAWN)
    relay.start()
    worker = SPAWN.Process(
        target=worker_log_relay_stand_ins.log_with_an_unpicklable_extra_then_a_good_line,
        args=(relay.log_connection,),
    )

    with caplog.at_level(logging.ERROR, logger='game.worker_log_relay'):
        worker.start()
        relay.worker_started()
        worker.join(timeout=WORKER_SECONDS)
        relay.stop()

    assert worker.exitcode == 0
    assert messages(handler) == ['after the bad one']
    lost_record = [r for r in caplog.records if r.name == 'game.worker_log_relay']
    assert len(lost_record) == 1
    assert 'logger worker.test' in lost_record[0].getMessage()
    assert "'with a lock'" in lost_record[0].getMessage()
    assert "cannot pickle '_thread.lock' object" in lost_record[0].getMessage()
    assert 'Logging error' not in capfd.readouterr().err


def test_a_record_with_an_attribute_that_cannot_be_pickled_writes_nothing_and_is_reported(
    caplog, mocker: MockerFixture
):
    """Nothing is half written, so the pipe stays readable; the loss is a record of its own."""
    relay = WorkerLogRelay(context=SPAWN)
    handler = PipeHandler(relay.log_connection)
    record = logging.LogRecord(
        WORKER_LOGGER_NAME, logging.ERROR, __file__, 1, 'with a lock', None, None
    )
    record.lock = threading.Lock()
    report = mocker.patch.object(handler, 'handleError')

    with caplog.at_level(logging.ERROR, logger='game.worker_log_relay'):
        handler.emit(record)

    assert relay._reader.poll(0) is False
    assert "message 'with a lock'" in caplog.text
    assert "cannot pickle '_thread.lock' object" in caplog.text
    report.assert_not_called()
    relay.stop()


def test_a_closed_pipe_is_reported_by_logging_not_raised(mocker: MockerFixture):
    """With the editor's end gone nothing can be sent: logging's own error report, no exception."""
    relay = WorkerLogRelay(context=SPAWN)
    handler = PipeHandler(relay.log_connection)
    relay.log_connection.close()
    report = mocker.patch.object(handler, 'handleError')
    record = logging.LogRecord(WORKER_LOGGER_NAME, logging.ERROR, __file__, 1, 'late', None, None)

    handler.emit(record)

    report.assert_called_once_with(record)
    relay.stop()


def test_a_closed_pipe_ends_the_delivery_loop():
    """A pipe that cannot be read again ends the thread's loop instead of spinning."""
    relay = WorkerLogRelay(context=SPAWN)
    relay.stop()

    relay._deliver_until_stopped()

    assert not relay.is_running


def test_an_empty_pipe_is_polled_until_stopped():
    """The loop waits through a pipe with nothing in it and ends at the stop."""
    relay = WorkerLogRelay(context=SPAWN)
    relay.start()
    assert relay.is_running

    relay.stop()

    assert relay_threads() == []


def test_a_worker_logs_through_one_pipe_handler_at_every_level(worker_logger, mocker):
    """Inherited handlers go (no line twice), one PipeHandler stays, at the level it was told."""
    logger, handler = worker_logger
    logger.setLevel(logging.NOTSET)
    root = logging.getLogger()
    inherited = mocker.Mock(spec=logging.Handler)
    mocker.patch.object(root, 'handlers', new=[inherited])
    mocker.patch.object(root, 'level', new=logging.WARNING)
    relay = WorkerLogRelay(context=SPAWN)
    relay.start()

    send_logs_to_parent(relay.log_connection, level=logging.INFO)
    logging.getLogger(WORKER_LOGGER_NAME).debug('too low')
    logging.getLogger(WORKER_LOGGER_NAME).info('sent')
    # The forwarder takes the root's handlers off again before the handler is put back
    relay.worker_started()
    relay.stop()

    assert [type(item) for item in root.handlers] == [PipeHandler]
    assert root.level == logging.INFO
    assert messages(handler) == ['sent']
    inherited.handle.assert_not_called()


def test_the_level_a_worker_is_told_is_the_lowest_this_process_has(worker_logger, mocker):
    """Never above the root's level, and a logger's own lower level counts."""
    logger, _handler = worker_logger
    mocker.patch.object(logging.getLogger(), 'level', new=logging.WARNING)
    logger.setLevel(logging.INFO)

    assert lowest_level_in_use() <= logging.INFO

    logger.setLevel(logging.DEBUG)

    assert lowest_level_in_use() <= logging.DEBUG
    assert WorkerLogRelay(context=SPAWN).worker_level <= logging.DEBUG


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
            args=(relay.log_connection, [(logging.ERROR, 'once only')], relay.worker_level),
        )
        worker.start()
        relay.worker_started()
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
