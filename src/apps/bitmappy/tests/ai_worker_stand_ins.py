"""What runs in an AI worker's process in its place: a spawned process imports it by name."""

from __future__ import annotations

import os
import socket
import threading
from typing import TYPE_CHECKING, Any

import pytest

from bitmappy import ai_worker
from glitchygames.ai.chat_models import ChatChoice, ChatCompletion, ChatMessage

if TYPE_CHECKING:
    import logging
    import multiprocessing

    from bitmappy.models import AIRequest, AIResponse

# The loopback port of the test that stands in for the AI service (StandInServiceClient)
SERVICE_PORT_ENVIRONMENT_VARIABLE = 'GLITCHYGAMES_TEST_AI_SERVICE_PORT'
# What the worker sends for each request it starts on
ASKED = 'asked'


def read_nothing(_request_queue: object, _response_queue: object) -> None:
    """Leave every request unread until the process is stopped.

    As a worker still starting, or one waiting for an answer, leaves what is queued behind it.
    """
    threading.Event().wait()


class StandInServiceClient:
    """An AI client whose service is the test, over one loopback connection.

    It sends the worker's process id as it connects, and ``ASKED`` for each request, then waits
    with no limit for a line: the length of the answer. The connection is the worker's for its
    whole life, so the test reads its end when the process ends, on every platform.
    """

    def __init__(self) -> None:
        """Connect, and say which process this is."""
        port = int(os.environ[SERVICE_PORT_ENVIRONMENT_VARIABLE])
        self.lines = socket.create_connection(('127.0.0.1', port)).makefile(
            'rw', encoding='utf-8', newline='\n'
        )
        self.say(str(os.getpid()))
        self.chat = self
        self.completions = self

    def say(self, line: str) -> None:
        """Send the test a line."""
        self.lines.write(f'{line}\n')
        self.lines.flush()

    def create(
        self, *, model: str, messages: list[dict[str, Any]], max_tokens: int | None = None
    ) -> ChatCompletion:
        """Answer with as many characters as the test says, once it says so.

        Returns:
            The answer.

        """
        del model, messages, max_tokens
        self.say(ASKED)
        content = 'x' * int(self.lines.readline())
        return ChatCompletion(choices=(ChatChoice(message=ChatMessage(content=content)),))


def run_with_the_test_as_its_service(
    request_queue: multiprocessing.Queue[AIRequest | None],
    response_queue: multiprocessing.Queue[tuple[str, AIResponse]],
) -> None:
    """Run the real worker, whose AI client asks the test (StandInServiceClient)."""

    def connect_to_the_test(_log: logging.Logger) -> StandInServiceClient:
        return StandInServiceClient()

    with pytest.MonkeyPatch.context() as patches:
        patches.setattr(ai_worker, '_initialize_ai_client', connect_to_the_test)
        ai_worker.run_ai_worker_process(request_queue, response_queue)
