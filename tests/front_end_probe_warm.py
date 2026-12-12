"""Keep the font front-end probe out of every test: warm before it, check after it.

front_end_capabilities() is a process-wide cache (tests/test_process_state_guard.py, R9) whose
first call opens fonts itself: two pygame.font constructor calls (the shaped and unshaped
renders; no freetype call since the WOFF2 probe was removed, #346). Cold, it breaks tests in both
directions:

- a test spying on the font constructors counts the probe's calls as font loads when it happens
  to run first;
- a test patching a constructor (to raise, or to a stand-in) makes the probe, run inside the
  patch, cache a wrong answer for the rest of the process.

tests/harness.py (the one place for autouse fixtures and teardown hooks) warms it before every
test body (unpatched: a fixture is set up before the test patches anything) and, after the test's
fixtures are gone, calls ``settle_front_end_probe``: the answer the test left must equal a fresh
unpatched probe, and an emptied cache is warmed again, so the next test never starts cold.
test_font_capabilities clears the cache around its own tests to exercise the cold path.

Limit: a patch held by a higher-scoped (class, module or session) fixture outlives the test's
teardown, so a probe run then would answer under it; the check would blame the test that
emptied the cache. No such fixture exists today.
"""

from __future__ import annotations

from glitchygames.fonts.capabilities import FrontEndCapabilities, front_end_capabilities


def settle_front_end_probe(*, warmed: FrontEndCapabilities, test_name: str) -> str | None:
    """Leave the cache holding an unpatched answer, and say so when the test changed it.

    Args:
        warmed: The answer the cache held when the test started.
        test_name: The test, for the message.

    Returns:
        The problem to report, or None when the test left the answer it found (or the same one
        a fresh unpatched probe gives).
    """
    if front_end_capabilities.cache_info().currsize == 0:
        front_end_capabilities()
        return None
    left_behind = front_end_capabilities()
    if left_behind is warmed:
        return None
    front_end_capabilities.cache_clear()
    fresh = front_end_capabilities()
    if left_behind == fresh:
        return None
    return (
        f'{test_name} left front_end_capabilities() holding {left_behind}, but an unpatched '
        f'probe answers {fresh}: it filled the cache while patching a font constructor'
    )
