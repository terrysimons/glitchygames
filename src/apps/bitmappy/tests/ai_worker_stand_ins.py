"""What runs in an AI worker's process in its place: a spawned process imports it by name."""

from __future__ import annotations

import faulthandler
import json
import os
import socket
import sys
import threading
from typing import TYPE_CHECKING, Any

import pytest

from bitmappy import ai_worker
from bitmappy.models import AIResponse
from glitchygames.ai.chat_models import ChatChoice, ChatCompletion, ChatMessage
from glitchygames.process import end_with_the_parent

if TYPE_CHECKING:
    import logging
    import multiprocessing
    from io import TextIOWrapper
    from multiprocessing.connection import Connection
    from multiprocessing.process import BaseProcess

    from bitmappy.models import AIRequest

# The loopback port the test listens on: for the worker it stands in for the AI service
# (StandInServiceClient), and it tells the editor when to end (wait_to_be_told_to_end)
SERVICE_PORT_ENVIRONMENT_VARIABLE = 'GLITCHYGAMES_TEST_AI_SERVICE_PORT'
# What the worker sends for each request it starts on
ASKED = 'asked'
# What the test sends the editor: to end, or to say how its worker is
END = 'end'
REPORT = 'report'
# How often a watched process logs where each of its threads is: before a test's wait runs out
# (tests.wait_for_work.WAIT_SECONDS), so the log of one that hangs says where
STACKS_LOGGED_EVERY_SECONDS = 20


def read_nothing(
    _request_queue: object, _response_queue: object, _log_connection: object, _log_level: int
) -> None:
    """Leave every request unread until the process is stopped.

    As a worker still starting, or one waiting for an answer, leaves what is queued behind it.
    """
    threading.Event().wait()


# How long an answer ``answer_with_a_large_response`` sends: many times what a pipe holds, so
# its write blocks, in the middle of the message, until the editor reads it
LARGE_ANSWER_CHARACTERS = 8_000_000


def answer_with_a_large_response(
    request_queue: multiprocessing.Queue[AIRequest | None],
    response_queue: multiprocessing.Queue[tuple[str, AIResponse]],
    _log_connection: object,
    _log_level: int,
) -> None:
    """Answer each request with a large response, until the shutdown message.

    The response is written by the queue's own thread, which waits whenever the pipe is full: a
    worker killed then dies in the middle of a message.
    """
    while (request := request_queue.get()) is not None:
        response_queue.put((request.request_id, AIResponse(content='x' * LARGE_ANSWER_CHARACTERS)))


def never_connect(
    _request_queue: object, _response_queue: object, _log_connection: object, _log_level: int
) -> None:
    """Do nothing for as long as the editor runs: a worker its test waits for in vain.

    It ends with the editor by itself, as on Windows the test stops the editor alone.
    """
    end_with_the_parent()
    threading.Event().wait()


def connect_to_the_test() -> TextIOWrapper:
    """Connect to the test, and say which process this is.

    Returns:
        The connection, for lines both ways.

    """
    port = int(os.environ[SERVICE_PORT_ENVIRONMENT_VARIABLE])
    lines = socket.create_connection(('127.0.0.1', port)).makefile(
        'rw', encoding='utf-8', newline='\n'
    )
    say(lines=lines, line=str(os.getpid()))
    return lines


def say(*, lines: TextIOWrapper, line: str) -> None:
    """Send the test a line."""
    lines.write(f'{line}\n')
    lines.flush()


def log_where_it_hangs() -> None:
    """Log every thread's stack from time to time, so a process that hangs says where."""
    faulthandler.dump_traceback_later(STACKS_LOGGED_EVERY_SECONDS, repeat=True)


def wait_to_be_told_to_end(*, lines: TextIOWrapper, worker: BaseProcess) -> None:
    """Wait in the editor for ``END``, or the test's own end; each ``REPORT`` gets a line.

    Over the connection, never standard input: on Windows a process that starts while its
    parent reads a piped standard input hangs, before any of its code, until that read ends
    (https://github.com/python/cpython/issues/78961). The editor's worker starts in this wait.
    """
    for line in lines:
        if line == f'{END}\n':
            return
        say(
            lines=lines,
            line=json.dumps({'worker_pid': worker.pid, 'worker_exit_code': worker.exitcode}),
        )


class StandInServiceClient:
    """An AI client whose service is the test, over one loopback connection.

    It sends the worker's process id as it connects, and ``ASKED`` for each request, then waits
    with no limit for a line: the length of the answer. The connection is the worker's for its
    whole life, so the test reads its end when the process ends, on every platform.
    """

    def __init__(self) -> None:
        """Connect, and say which process this is."""
        self.lines = connect_to_the_test()
        self.chat = self
        self.completions = self

    def create(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        max_tokens: int | None = None,
        seed: int | None = None,
    ) -> ChatCompletion:
        """Answer with as many characters as the test says, once it says so.

        Returns:
            The answer.

        """
        del model, messages, max_tokens, seed
        say(lines=self.lines, line=ASKED)
        content = 'x' * int(self.lines.readline())
        return ChatCompletion(choices=(ChatChoice(message=ChatMessage(content=content)),))


def run_with_the_test_as_its_service(
    request_queue: multiprocessing.Queue[AIRequest | None],
    response_queue: multiprocessing.Queue[tuple[str, AIResponse]],
    log_connection: Connection,
    log_level: int,
) -> None:
    """Run the real worker, whose AI client asks the test (StandInServiceClient)."""
    # With no such line in the log, a worker that never connected hung before any of its code
    sys.stderr.write(f'the AI worker, process {os.getpid()}, runs its code\n')
    sys.stderr.flush()
    log_where_it_hangs()

    def ask_the_test(_log: logging.Logger) -> StandInServiceClient:
        return StandInServiceClient()

    with pytest.MonkeyPatch.context() as patches:
        patches.setattr(ai_worker, '_initialize_ai_client', ask_the_test)
        ai_worker.run_ai_worker_process(request_queue, response_queue, log_connection, log_level)
