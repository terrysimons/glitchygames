"""Tests for glitchygames/screen_fit.py: a default window that fits the screen.

The fit is checked on desktops of several sizes with only the fit's own reads replaced (its
driver name, ``video_driver_name``, and pygame's ``get_desktop_sizes``, which only the fit calls),
so the rest of the engine sees the real driver; and on the dummy driver itself, whose result is
the stated reference desktop's (skipped on any other driver, as under ``nox -s test-linux-x11``).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pygame
import pytest
from pydantic import ValidationError

from glitchygames import screen_fit as screen_fit_module
from glitchygames.screen_fit import (
    DRIVERS_WITHOUT_A_DESKTOP,
    REFERENCE_DESKTOP_SIZE,
    SCREEN_FIT_HORIZONTAL_MARGIN,
    SCREEN_FIT_VERTICAL_MARGIN,
    FitScreen,
    desktop_size_for_fit,
    desktop_size_of_the_window,
    fitted_resolution,
    fitted_size,
)

if TYPE_CHECKING:
    from pytest_mock import MockerFixture

SIXTEEN_BY_NINE = FitScreen(aspect=(16, 9))


def skip_unless_on_a_driver_without_a_desktop() -> None:
    """Skip a test whose result is the reference fit (1728x972) of the dummy or offscreen driver.

    On a real driver (``nox -s test-linux-x11``'s x11) the fit is that machine's desktop, and an
    engine opens a real window of the fitted size, which the screen may refuse.
    """
    if pygame.display.get_driver() not in DRIVERS_WITHOUT_A_DESKTOP:
        pytest.skip('the reference fit of a driver without a desktop: this run has a real one')


@pytest.mark.parametrize(
    ('desktop_size', 'expected'),
    [
        # The owner's built-in Retina display, in points (2026-11-24): the width limits
        ((1728, 1117), (1728, 972)),
        # A 1080p monitor: the height less the margin limits
        ((1920, 1080), (1728, 972)),
        ((2560, 1440), (2368, 1332)),
        # The Raspberry Pi's 800x480 touch screen
        ((800, 480), (672, 378)),
    ],
)
def test_the_fit_is_the_largest_even_size_of_the_aspect_inside_the_usable_desktop(
    desktop_size: tuple[int, int], expected: tuple[int, int]
) -> None:
    """The fit is the largest exact 16:9 size, both sides even, inside the desktop's margins."""
    width, height = fitted_size(fit=SIXTEEN_BY_NINE, desktop_size=desktop_size)

    assert (width, height) == expected
    assert width * 9 == height * 16
    assert width % 2 == 0
    assert height % 2 == 0
    assert width <= desktop_size[0] - SCREEN_FIT_HORIZONTAL_MARGIN
    assert height <= desktop_size[1] - SCREEN_FIT_VERTICAL_MARGIN
    # The next even step of the aspect would not fit
    assert width + 32 > desktop_size[0] - SCREEN_FIT_HORIZONTAL_MARGIN or (
        height + 18 > desktop_size[1] - SCREEN_FIT_VERTICAL_MARGIN
    )


@pytest.mark.parametrize('aspect', [(16, 9), (4, 3), (1, 1), (21, 9), (3, 5), (32, 18)])
@pytest.mark.parametrize('desktop_size', [(1728, 1117), (1920, 1080), (2560, 1440), (800, 480)])
def test_every_fit_keeps_its_aspect_with_even_sides_inside_the_desktop(
    aspect: tuple[int, int], desktop_size: tuple[int, int]
) -> None:
    """For any aspect: exactly that ratio, even sides, inside the usable desktop, and maximal."""
    width, height = fitted_size(fit=FitScreen(aspect=aspect), desktop_size=desktop_size)
    usable_width = desktop_size[0] - SCREEN_FIT_HORIZONTAL_MARGIN
    usable_height = desktop_size[1] - SCREEN_FIT_VERTICAL_MARGIN

    assert width * aspect[1] == height * aspect[0]
    assert (width % 2, height % 2) == (0, 0)
    assert width <= usable_width
    assert height <= usable_height
    # No larger size of the same aspect with even sides fits
    larger_fits = [
        (candidate_width, candidate_height)
        for candidate_width in range(width + 2, usable_width + 1, 2)
        for candidate_height in [candidate_width * aspect[1] // aspect[0]]
        if candidate_width * aspect[1] == candidate_height * aspect[0]
        and candidate_height % 2 == 0
        and candidate_height <= usable_height
    ]
    assert larger_fits == []


def test_a_desktop_too_small_for_any_fit_still_gets_the_smallest_even_size() -> None:
    """A desktop smaller than the margins gets the aspect's smallest even size, never zero."""
    assert fitted_size(fit=SIXTEEN_BY_NINE, desktop_size=(40, 40)) == (32, 18)


@pytest.mark.parametrize(
    'aspect',
    [(16,), (16, 9, 1), (0, 9), (16, -9), (16.0, 9), (True, 9), '16:9'],
)
def test_an_aspect_that_is_not_two_positive_integers_is_refused(aspect: object) -> None:
    """The aspect is a pair of positive integers; anything else is refused when declared."""
    with pytest.raises(ValidationError):
        FitScreen.model_validate({'aspect': aspect})


def test_a_fit_is_frozen_and_takes_nothing_else() -> None:
    """FitScreen is immutable and refuses unknown fields."""
    assert FitScreen.model_config.get('frozen') is True
    fit = FitScreen(aspect=(16, 9))
    assert fit.aspect == (16, 9)
    with pytest.raises(ValidationError):
        FitScreen.model_validate({'aspect': (16, 9), 'margin': 0})


def test_a_fit_reads_as_what_it_does() -> None:
    """``--help`` shows a fit as its str: it fits the screen, at its aspect."""
    assert str(SIXTEEN_BY_NINE) == 'fits the screen at 16:9'


def test_the_dummy_driver_fits_the_reference_desktop() -> None:
    """The dummy driver has no real desktop: the fit is the reference desktop's, every time."""
    skip_unless_on_a_driver_without_a_desktop()

    assert desktop_size_for_fit() == REFERENCE_DESKTOP_SIZE == (1920, 1080)
    assert fitted_resolution(fit=SIXTEEN_BY_NINE) == '1728x972'


@pytest.mark.parametrize('driver', ['dummy', 'offscreen'])
def test_drivers_without_a_desktop_never_ask_for_one(mocker: MockerFixture, driver: str) -> None:
    """On the dummy and offscreen drivers the desktop SDL reports (1024x768) is not used."""
    mocker.patch.object(screen_fit_module, 'video_driver_name', return_value=driver)
    desktop_query = mocker.patch.object(
        pygame.display, 'get_desktop_sizes', return_value=[(1024, 768)]
    )

    assert desktop_size_for_fit() == REFERENCE_DESKTOP_SIZE
    desktop_query.assert_not_called()


@pytest.mark.parametrize(
    ('desktop_sizes', 'expected'),
    [
        ([(1728, 1117)], '1728x972'),
        # The window opens on the first display, so the fit is the first display's
        ([(1728, 1117), (2560, 1440)], '1728x972'),
        ([(2560, 1440), (1728, 1117)], '2368x1332'),
        ([(800, 480)], '672x378'),
    ],
)
def test_a_real_driver_fits_the_first_display(
    mocker: MockerFixture, desktop_sizes: list[tuple[int, int]], expected: str
) -> None:
    """On a driver with a desktop the fit is the first display's (where the window opens)."""
    mocker.patch.object(screen_fit_module, 'video_driver_name', return_value='cocoa')
    mocker.patch.object(pygame.display, 'get_desktop_sizes', return_value=desktop_sizes)

    assert fitted_resolution(fit=SIXTEEN_BY_NINE) == expected


def test_a_driver_that_reports_no_display_fits_the_reference_desktop(
    mocker: MockerFixture,
) -> None:
    """A driver reporting no display at all falls back to the reference desktop."""
    mocker.patch.object(screen_fit_module, 'video_driver_name', return_value='cocoa')
    mocker.patch.object(pygame.display, 'get_desktop_sizes', return_value=[])

    assert desktop_size_for_fit() == REFERENCE_DESKTOP_SIZE


def test_the_fit_reads_the_driver_pygame_runs_on() -> None:
    """The fit's driver name is the display's own (what the tests above replace)."""
    assert screen_fit_module.video_driver_name() == pygame.display.get_driver()


@pytest.mark.parametrize(
    ('display_index', 'expected'),
    [
        # Where pygame opens the window, and so where the check starts
        (0, (1728, 1117)),
        # Where SDL says the window went (WINDOWDISPLAYCHANGED's display_index)
        (1, (2560, 1440)),
        (2, (800, 480)),
    ],
)
def test_the_window_is_checked_against_the_display_it_is_on(
    mocker: MockerFixture, display_index: int, expected: tuple[int, int]
) -> None:
    """The desktop for the window check is that of the display the window is on, by index."""
    mocker.patch.object(screen_fit_module, 'video_driver_name', return_value='cocoa')
    mocker.patch.object(
        pygame.display,
        'get_desktop_sizes',
        return_value=[(1728, 1117), (2560, 1440), (800, 480)],
    )

    assert desktop_size_of_the_window(display_index=display_index) == expected


@pytest.mark.parametrize('display_index', [2, 7, -1])
def test_a_display_the_driver_does_not_report_has_no_desktop_to_check(
    mocker: MockerFixture, display_index: int
) -> None:
    """An index past the displays (a recording made with more monitors) or below 0 gives None.

    A replay serves the recorded WINDOWDISPLAYCHANGED, whose index names the recording machine's
    display: this machine may have fewer, so the check has nothing to compare against.
    """
    mocker.patch.object(screen_fit_module, 'video_driver_name', return_value='cocoa')
    mocker.patch.object(
        pygame.display, 'get_desktop_sizes', return_value=[(1728, 1117), (2560, 1440)]
    )

    assert desktop_size_of_the_window(display_index=display_index) is None
