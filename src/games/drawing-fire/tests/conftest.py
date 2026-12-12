"""Fixtures shared by the Drawing Fire tests."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pygame
import pytest

from glitchygames.testing import expected_logs

if TYPE_CHECKING:
    from collections.abc import Generator


@pytest.fixture(autouse=True)
def every_warning_is_expected(request: pytest.FixtureRequest) -> Generator[None]:
    """Fail a test that logs a WARNING-or-above record it did not declare.

    The rules are in glitchygames.testing.expected_logs. First in this file, so it is set up
    before, and torn down after, the fixtures a test asks for: their records count too.
    """
    yield from expected_logs.only_declared_warnings(request.node)


@pytest.fixture(autouse=True)
def empty_event_queue_afterwards():
    """Clear SDL's event queue after each test.

    The scene posts its own GAMEEVENTs (a soldier killed, a seat changed) as it ticks, and most
    tests never pump them. Left queued, they would be pumped by a later test on the same worker:
    one recording a session would record them as its own internal events, and its replay, which
    never posts them, would diverge ("missing internal event").

    Yields:
        Nothing: the test runs, then the queue is cleared.

    """
    yield
    if pygame.display.get_init():
        pygame.event.clear()
