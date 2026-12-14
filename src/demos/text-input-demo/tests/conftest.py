"""Fixtures shared by the text input demo tests."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from glitchygames.testing import expected_logs, input_focus

if TYPE_CHECKING:
    from collections.abc import Generator


@pytest.fixture(autouse=True)
def every_warning_is_expected(request: pytest.FixtureRequest) -> Generator[None]:
    """Fail a test that logs a WARNING-or-above record it did not declare.

    The rules are in glitchygames.testing.expected_logs. First in this file, so it is set up
    before, and torn down after, the fixtures a test asks for: their records count too.
    """
    yield from expected_logs.only_declared_warnings(request.node)


@pytest.fixture
def widgets_let_go_of_the_focus(monkeypatch: pytest.MonkeyPatch) -> Generator[None]:
    """A test that ends with a widget holding the focus has it deactivate, like a scene's cleanup.

    Asked for by the test classes that open dialogs or text boxes and end with them focused
    (glitchygames/testing/input_focus.py): the harness fails a test that ends with a widget still
    holding the focus (tests/leaked_state_guard.py). Not autouse: a test of the hand-back asserts
    before it ends, and any test that forgets to ask fails by name.

    Yields:
        None, while the test runs.
    """
    yield from input_focus.widgets_let_go_of_the_focus(monkeypatch=monkeypatch)
