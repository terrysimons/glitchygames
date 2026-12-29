"""Tests for bitmappy.ai_response_reader: the editor reads the AI worker's responses on a thread.

A real ``multiprocessing.Queue`` (``ResponseQueue``) carries the responses where a pipe is the
point; a stub source stands in for what only some platforms do (CPython's Windows pipe reader
raises a bare ``AssertionError`` when the pipe ends in the middle of a message). Every wait is
bounded.
"""

import logging
import queue
import threading
from collections import deque

import pytest

from bitmappy.ai_response_reader import (
    LOG,
    STOP_JOIN_SECONDS,
    AIResponseReader,
    ResponseQueue,
)
from bitmappy.models import AIResponse
from tests.wait_for_work import WAIT_SECONDS, wait_until

RESPONSE = ('request-1', AIResponse(content='a sprite'))


class ScriptedSource:
    """A response queue that answers each ``get`` from a script: a response or an error to raise."""

    def __init__(self, *script: tuple[str, AIResponse] | BaseException) -> None:
        """Take the script; once it runs out, ``get`` finds the queue empty."""
        self.script: deque[tuple[str, AIResponse] | BaseException] = deque(script)

    def get(self, *, timeout: float | None = None) -> tuple[str, AIResponse]:
        """Answer the next step of the script.

        Returns:
            The next response.

        Raises:
            queue.Empty: The script has run out.

        """
        del timeout
        if not self.script:
            raise queue.Empty
        step = self.script.popleft()
        if isinstance(step, BaseException):
            raise step
        return step


class BlockedSource:
    """A source whose ``get`` waits until released, as a read in the middle of a message does."""

    def __init__(self) -> None:
        """Start blocked."""
        self.released = threading.Event()

    def get(self, *, timeout: float | None = None) -> tuple[str, AIResponse]:
        """Wait for the release, however long ``timeout`` is.

        Raises:
            EOFError: When released: the pipe ended.

        """
        del timeout
        self.released.wait(timeout=WAIT_SECONDS)
        message = 'released'
        raise EOFError(message)


class ClosableBlockedSource:
    """A source whose ``get`` blocks until ``close``, then fails as a closed queue's read does.

    No platform pipe and no timing: the close is the only thing that releases the thread.
    """

    def __init__(self, *, error: BaseException) -> None:
        """Say which error the released ``get`` raises."""
        self.error = error
        self.in_get = threading.Event()
        self.closed = threading.Event()

    def get(self, *, timeout: float | None = None) -> tuple[str, AIResponse]:
        """Block until ``close``, then raise the error given at construction.

        Raises:
            AssertionError: When ``close`` is never called (a misuse of the stand-in).

        """
        del timeout
        self.in_get.set()
        if not self.closed.wait(timeout=WAIT_SECONDS):
            message = 'ClosableBlockedSource.close was never called'
            raise AssertionError(message)
        raise self.error

    def close(self) -> None:
        """Release a blocked ``get``."""
        self.closed.set()


def wait_for_the_end(reader: AIResponseReader) -> None:
    """Wait, bounded, until the reader's thread has ended."""
    wait_until(lambda: not reader.is_running, what='the reader thread to end')


class TestTheReaderThread:
    """What the thread does with what it reads."""

    def test_responses_arrive_in_order_and_the_frame_loop_can_take_them(self):
        """Each whole response reaches ``arrived``, which never waits."""
        second = ('request-2', AIResponse(content='another'))
        reader = AIResponseReader(source=ScriptedSource(RESPONSE, second))

        reader.start()
        wait_until(lambda: reader.arrived.qsize() == 2, what='both responses to arrive')

        assert [reader.arrived.get_nowait(), reader.arrived.get_nowait()] == [RESPONSE, second]
        with pytest.raises(queue.Empty):
            reader.arrived.get_nowait()
        assert reader.stop()
        assert not reader.is_running
        assert reader.end_reason is None

    @pytest.mark.parametrize(
        ('error', 'reason'),
        [
            pytest.param(EOFError(), 'EOFError', id='end-of-file'),
            pytest.param(
                OSError('got end of file during message'),
                'OSError: got end of file during message',
                id='cut-short',
            ),
            pytest.param(ValueError('Queue is closed'), 'ValueError: Queue is closed', id='closed'),
            # CPython's PipeConnection._get_more_data asserts, with no message, on a Windows pipe
            # that ends in the middle of a message: forced here on every platform
            pytest.param(AssertionError(), 'AssertionError', id='windows-assert'),
        ],
    )
    def test_the_thread_ends_by_itself_and_says_why_when_the_read_fails(self, error, reason):
        """Whatever way a pipe ends, the thread ends cleanly and the manager can ask why."""
        reader = AIResponseReader(source=ScriptedSource(RESPONSE, error))

        reader.start()
        wait_for_the_end(reader)

        assert reader.end_reason == reason
        # What arrived before the end is still there for the frame loop
        assert reader.arrived.get_nowait() == RESPONSE
        assert reader.stop()

    def test_stop_ends_an_idle_thread_without_a_reason(self):
        """A stop is not the worker's end: nothing to report."""
        reader = AIResponseReader(source=ScriptedSource())
        reader.start()

        assert reader.stop()

        assert not reader.is_running
        assert reader.end_reason is None

    def test_stop_delivers_what_is_already_on_the_queue(self):
        """Responses the worker wrote before the stop are delivered, then the thread ends."""
        reader = AIResponseReader(source=ScriptedSource(RESPONSE))

        reader.start()
        assert reader.stop()

        assert reader.arrived.get_nowait() == RESPONSE

    def test_a_failure_after_the_stop_is_not_the_workers_end(self):
        """A read that fails while the stop waits is the stop's own doing: nothing to report."""
        source = BlockedSource()
        reader = AIResponseReader(source=source)
        reader.start()
        release_during_the_stop = threading.Timer(0.2, source.released.set)
        release_during_the_stop.start()

        assert reader.stop()

        release_during_the_stop.join(timeout=WAIT_SECONDS)
        assert reader.end_reason is None

    def test_stop_without_a_start_is_nothing(self):
        """A reader that never started has nothing to stop."""
        assert AIResponseReader(source=ScriptedSource()).stop()

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.ai_response_reader', 'did not end in 0.2 s'
    )
    def test_a_thread_stuck_in_a_message_is_left_and_reported_at_error(self, mocker, caplog):
        """A worker still holding the pipe in the middle of a response: bounded, then said."""
        mocker.patch('bitmappy.ai_response_reader.STOP_JOIN_SECONDS', 0.2)
        source = BlockedSource()
        reader = AIResponseReader(source=source)
        reader.start()

        with caplog.at_level(logging.ERROR, logger=LOG.name):
            assert not reader.stop()

        assert reader.is_running
        assert 'did not end in 0.2 s' in caplog.text
        source.released.set()
        wait_for_the_end(reader)
        assert reader.stop()

    @pytest.mark.parametrize(
        'error', [OSError('handle is closed'), EOFError(), ValueError('closed')]
    )
    def test_stop_closes_the_source_so_a_thread_stuck_in_a_read_ends(self, error, caplog, mocker):
        """A read waiting for the rest of a response is reached by closing the source under it.

        The source blocks until it is closed, then fails as a closed queue's read does. Before
        the fix ``stop`` only set the flag the loop reads between reads: it logged "did not end"
        and left the thread (the same defect as ``WorkerLogRelay.stop``,
        bugs/2026-12-29-log-relay-stop-could-not-end-a-thread-stuck-in-a-read.md).
        """
        mocker.patch('bitmappy.ai_response_reader.STOP_JOIN_SECONDS', 0.05)
        source = ClosableBlockedSource(error=error)
        reader = AIResponseReader(source=source, close_source=source.close)
        reader.start()
        assert source.in_get.wait(timeout=WAIT_SECONDS)

        with caplog.at_level(logging.ERROR, logger=LOG.name):
            assert reader.stop()

        assert source.closed.is_set()
        assert not reader.is_running
        assert reader.end_reason is None
        assert not caplog.text

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.ai_response_reader', 'nor 0.05 s after close'
    )
    def test_a_source_that_stays_blocked_after_the_close_is_still_reported(self, caplog, mocker):
        """Closing is an attempt: only a thread that still has not ended is reported and left."""
        mocker.patch('bitmappy.ai_response_reader.STOP_JOIN_SECONDS', 0.05)
        mocker.patch('bitmappy.ai_response_reader.CLOSE_JOIN_SECONDS', 0.05)
        source = BlockedSource()
        closes: list[bool] = []
        reader = AIResponseReader(source=source, close_source=lambda: closes.append(True))
        reader.start()

        with caplog.at_level(logging.ERROR, logger=LOG.name):
            assert not reader.stop()

        assert closes == [True]
        assert reader.is_running
        assert 'did not end in 0.05 s, nor 0.05 s after close' in caplog.text
        source.released.set()
        wait_for_the_end(reader)
        assert reader.stop()

    def test_the_stop_wait_is_bounded(self):
        """The limit is a few seconds: a stuck thread never holds up a quit for long."""
        assert 0 < STOP_JOIN_SECONDS <= 10


class TestTheResponseQueue:
    """A real queue between two ends, in this process."""

    def test_a_response_put_on_the_queue_reaches_the_reader(self):
        """The queue's own pipe carries it, whole."""
        responses = ResponseQueue()
        reader = AIResponseReader(source=responses)
        reader.start()

        responses.put(RESPONSE)
        wait_until(lambda: not reader.arrived.empty(), what='the response to arrive')

        assert reader.arrived.get_nowait()[0] == 'request-1'
        assert reader.stop()
        responses.close()

    def test_closing_the_editors_write_end_makes_the_pipes_end_an_end_of_file(self):
        """With the write end closed and nothing else holding it, the read fails at once.

        The editor's copy is the only write end here (no worker): the read finds the pipe ended
        instead of waiting for a writer that cannot come.
        """
        responses = ResponseQueue()
        reader = AIResponseReader(source=responses)
        reader.start()

        responses.close_editors_write_end()
        wait_for_the_end(reader)

        assert reader.end_reason is not None
        assert reader.end_reason.startswith(('EOFError', 'OSError'))
        responses.close()
