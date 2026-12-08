"""Keep the font front-end probe out of every test: warm before it, check after it.

front_end_capabilities() is a process-wide cache (tests/test_process_state_guard.py, R9) whose
first call opens fonts itself: one freetype and three pygame.font constructor calls. Cold, it
breaks tests in both directions:

- a test spying on the font constructors counts the probe's calls as font loads when it happens
  to run first;
- a test patching a constructor (to raise, or to a stand-in) makes the probe, run inside the
  patch, cache a wrong answer for the rest of the process.

Warming it before every test body (unpatched: a fixture is set up before the test patches
anything) removes both. After the test, the answer it left must equal a fresh unpatched probe:
a test that clears the cache and fills it under a patch fails here, naming itself. An emptied
cache is warmed again, so the next test never starts cold. test_font_capabilities clears the
cache around its own tests to exercise the cold path.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from glitchygames.fonts.capabilities import FrontEndCapabilities, front_end_capabilities

if TYPE_CHECKING:
    from collections.abc import Iterator


def settle_front_end_probe(*, warmed: FrontEndCapabilities, test_name: str) -> None:
    """Leave the cache holding an unpatched answer, or fail naming the test that changed it.

    Args:
        warmed: The answer the cache held when the test started.
        test_name: The test, for the failure message.
    """
    if front_end_capabilities.cache_info().currsize == 0:
        front_end_capabilities()
        return
    left_behind = front_end_capabilities()
    if left_behind is warmed:
        return
    front_end_capabilities.cache_clear()
    fresh = front_end_capabilities()
    if left_behind != fresh:
        pytest.fail(
            f'{test_name} left front_end_capabilities() holding {left_behind}, but an unpatched '
            f'probe answers {fresh}: it filled the cache while patching a font constructor',
            pytrace=False,
        )


WARMED_ANSWER = pytest.StashKey[FrontEndCapabilities]()


@pytest.fixture(autouse=True)
def front_end_probe_is_warm(request: pytest.FixtureRequest) -> None:
    """Run the one-time probe before the test body, recording the answer it gave."""
    request.node.stash[WARMED_ANSWER] = front_end_capabilities()


@pytest.hookimpl(wrapper=True)
def pytest_runtest_teardown(item: pytest.Item) -> Iterator[None]:
    """Check the probe's answer once the test's fixtures are gone.

    A fixture's own teardown is too early: a patch the test made (mocker) can still be active
    there, and a probe run inside it would answer wrongly.

    Yields:
        None: Control to pytest's teardown of the test's fixtures.
    """
    try:
        return (yield)
    finally:
        warmed = item.stash.get(WARMED_ANSWER, None)
        if warmed is not None:
            settle_front_end_probe(warmed=warmed, test_name=item.nodeid)
