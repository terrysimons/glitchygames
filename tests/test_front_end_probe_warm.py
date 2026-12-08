"""The front-end probe is warm before a test body and checked after it."""

from __future__ import annotations

import pygame
import pygame.freetype
import pytest

from glitchygames.fonts.capabilities import front_end_capabilities
from tests.front_end_probe_warm import settle_front_end_probe


def test_a_constructor_patched_in_the_test_body_does_not_change_the_probe_answer(mocker):
    """A freetype font that refuses to load must not make the build look WOFF2-incapable.

    Regression: tests/events/test_events_font_events.py patches pygame.freetype.Font to raise;
    run first in a process, the probe ran inside the patch and cached loads_woff2=False.
    """
    mocker.patch('pygame.freetype.Font', side_effect=OSError('unreadable font file'))

    assert front_end_capabilities().loads_woff2 is True


def test_a_constructor_spy_sees_no_probe_loads(mocker):
    """A spy installed in the test body counts no constructor call from the probe."""
    freetype_font = mocker.spy(pygame.freetype, 'Font')
    pygame_font = mocker.spy(pygame.font, 'Font')

    front_end_capabilities()

    assert freetype_font.call_count + pygame_font.call_count == 0


def test_a_cache_filled_under_a_patch_fails_naming_the_test(mocker):
    """The check fails a test that cleared the cache and let a patched probe fill it."""
    warmed = front_end_capabilities()
    front_end_capabilities.cache_clear()
    mocker.patch('pygame.freetype.Font', side_effect=OSError('unreadable font file'))
    front_end_capabilities()
    mocker.stopall()

    with pytest.raises(pytest.fail.Exception, match='test_name_under_check'):
        settle_front_end_probe(warmed=warmed, test_name='test_name_under_check')

    assert front_end_capabilities() == warmed


def test_an_emptied_cache_is_warmed_again():
    """A test that clears the cache leaves the next one a warm probe."""
    warmed = front_end_capabilities()
    front_end_capabilities.cache_clear()

    settle_front_end_probe(warmed=warmed, test_name='test_name_under_check')

    assert front_end_capabilities.cache_info().currsize == 1


def test_a_cache_refilled_with_the_same_answer_passes():
    """A cleared and refilled cache that holds the unpatched answer is not a failure."""
    warmed = front_end_capabilities()
    front_end_capabilities.cache_clear()
    front_end_capabilities()

    settle_front_end_probe(warmed=warmed, test_name='test_name_under_check')

    assert front_end_capabilities() == warmed
