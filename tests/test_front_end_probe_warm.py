"""The front-end probe is warm before a test body and checked after it (tests/harness.py)."""

from __future__ import annotations

from pathlib import Path

import pytest

from glitchygames.fonts.capabilities import front_end_capabilities
from tests.front_end_probe_warm import settle_front_end_probe

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SUBPROCESS_TIMEOUT_SECONDS = 120

# The first test in a fresh process, as a test run first would be. Patched constructors: pygame.font
# refusing to load (as tests/events/test_events_font_events.py patches freetype, the probe's
# constructor before #346) and spies that count font loads (tests/fonts/test_font_manager.py).
COLD_PROCESS_TESTS = """\
import pygame
import pygame.freetype

from glitchygames.fonts.capabilities import front_end_capabilities


def test_a_patched_constructor_does_not_change_the_probe_answer(mocker):
    mocker.patch('pygame.font.Font', side_effect=OSError('unreadable font file'))

    assert front_end_capabilities().shapes_text is True


def test_a_spy_sees_no_probe_loads(mocker):
    freetype_font = mocker.spy(pygame.freetype, 'Font')
    pygame_font = mocker.spy(pygame.font, 'Font')

    front_end_capabilities()

    assert freetype_font.call_count + pygame_font.call_count == 0
"""


@pytest.mark.parametrize('order', ['patched first', 'spy first'])
def test_a_cold_process_runs_the_probe_before_the_first_test_body(pytester, monkeypatch, order):
    """The first test in a fresh process sees an unpatched, already-run probe.

    Regression: tests/events/test_events_font_events.py patches pygame.freetype.Font to raise;
    run first in a process, the probe (which opened a WOFF2 file with freetype until #346) ran
    inside the patch and cached a wrong answer. A spy run first counted the probe's own
    constructor calls. The patched constructor is now pygame.font's, the one the probe uses. Run
    in a fresh interpreter, so the answer does not depend on what ran earlier in this worker.
    """
    test_name = (
        'test_a_patched_constructor_does_not_change_the_probe_answer'
        if order == 'patched first'
        else 'test_a_spy_sees_no_probe_loads'
    )
    pytester.makepyfile(test_cold_probe=COLD_PROCESS_TESTS)
    monkeypatch.setenv('PYTHONPATH', str(PROJECT_ROOT))
    monkeypatch.setenv('SDL_VIDEODRIVER', 'dummy')
    monkeypatch.setenv('SDL_AUDIODRIVER', 'dummy')

    # Same inner-run shape as tests/world/test_mock_isolation.py (see its comments)
    result = pytester.runpytest_subprocess(
        '-c',
        str(PROJECT_ROOT / 'pyproject.toml'),
        '--rootdir',
        str(pytester.path),
        '--confcutdir',
        str(pytester.path),
        '-p',
        'tests.harness',
        '-p',
        'no:cacheprovider',
        '-p',
        'no:xdist',
        '-p',
        'no:randomly',
        '-o',
        'addopts=',
        f'{pytester.path / "test_cold_probe.py"}::{test_name}',
        timeout=SUBPROCESS_TIMEOUT_SECONDS,
    )

    result.assert_outcomes(passed=1)


def test_a_cache_filled_under_a_patch_is_reported_naming_the_test(mocker):
    """The check names a test that cleared the cache and let a patched probe fill it."""
    warmed = front_end_capabilities()
    front_end_capabilities.cache_clear()
    mocker.patch('pygame.font.Font', side_effect=OSError('unreadable font file'))
    front_end_capabilities()
    mocker.stopall()

    problem = settle_front_end_probe(warmed=warmed, test_name='test_name_under_check')

    assert problem is not None
    assert 'test_name_under_check' in problem
    assert front_end_capabilities() == warmed


def test_an_emptied_cache_is_warmed_again():
    """A test that clears the cache leaves the next one a warm probe."""
    warmed = front_end_capabilities()
    front_end_capabilities.cache_clear()

    problem = settle_front_end_probe(warmed=warmed, test_name='test_name_under_check')

    assert problem is None
    assert front_end_capabilities.cache_info().currsize == 1


def test_a_cache_refilled_with_the_same_answer_is_not_a_problem():
    """A cleared and refilled cache that holds the unpatched answer passes."""
    warmed = front_end_capabilities()
    front_end_capabilities.cache_clear()
    front_end_capabilities()

    assert settle_front_end_probe(warmed=warmed, test_name='test_name_under_check') is None
    assert front_end_capabilities() == warmed
