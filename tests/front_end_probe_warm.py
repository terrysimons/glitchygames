"""A fixture that runs the front-end probe before a test body, for folders that count fonts.

front_end_capabilities() is a process-wide cache (tests/test_process_state_guard.py, R9) whose
first call opens fonts itself: one freetype and three pygame.font constructor calls. A test that
spies on those constructors would count the probe as font loads when it happens to run first, so
its result would depend on the tests that ran before it. A folder's conftest imports this fixture
to make that order irrelevant (tests/fonts, tests/ui, tests/debug); test_font_capabilities clears
the cache around its own tests and exercises the cold path explicitly.
"""

from __future__ import annotations

import pytest

from glitchygames.fonts.capabilities import front_end_capabilities


@pytest.fixture(autouse=True)
def front_end_probe_is_warm() -> None:
    """Run the one-time front-end probe before the test body, so no test sees it cold."""
    front_end_capabilities()
