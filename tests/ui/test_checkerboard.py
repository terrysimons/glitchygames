"""Tests for glitchygames.ui.checkerboard: the pattern that shows where an image is transparent."""

from __future__ import annotations

import pygame
import pytest

from glitchygames.ui.checkerboard import (
    CHECKERBOARD_DARK,
    CHECKERBOARD_LIGHT,
    checkerboard_surface,
)


@pytest.fixture(autouse=True)
def pygame_ready() -> None:
    """Surfaces need pygame initialized."""
    pygame.init()


def rgb_at(surface: pygame.Surface, x: int, y: int) -> tuple[int, ...]:
    """Return the RGB color at a point.

    Returns:
        tuple[int, ...]: The color.

    """
    return tuple(surface.get_at((x, y)))[:3]


def test_checks_alternate_from_a_light_top_left():
    """Neighboring checks differ, diagonal ones match, and the top-left check is light."""
    surface = checkerboard_surface(size=(8, 6), check_size=(2, 3))

    assert surface.get_size() == (8, 6)
    assert rgb_at(surface, 0, 0) == CHECKERBOARD_LIGHT
    assert rgb_at(surface, 1, 2) == CHECKERBOARD_LIGHT
    assert rgb_at(surface, 2, 0) == CHECKERBOARD_DARK
    assert rgb_at(surface, 0, 3) == CHECKERBOARD_DARK
    assert rgb_at(surface, 2, 3) == CHECKERBOARD_LIGHT
    assert rgb_at(surface, 7, 2) == CHECKERBOARD_DARK
    assert rgb_at(surface, 7, 5) == CHECKERBOARD_LIGHT


def test_every_point_is_one_of_the_two_colors():
    """Only the two checkerboard colors are drawn, also where a check is cut off at the edge."""
    surface = checkerboard_surface(size=(7, 5), check_size=(3, 2))

    colors = {rgb_at(surface, x, y) for x in range(7) for y in range(5)}

    assert colors == {CHECKERBOARD_LIGHT, CHECKERBOARD_DARK}


def test_a_check_size_under_one_draws_one_pixel_checks():
    """A zero check size is drawn as one pixel, not an endless loop or an error."""
    surface = checkerboard_surface(size=(2, 2), check_size=(0, 0))

    assert rgb_at(surface, 0, 0) == CHECKERBOARD_LIGHT
    assert rgb_at(surface, 1, 0) == CHECKERBOARD_DARK


def test_the_same_arguments_share_one_surface():
    """Callers share the cached surface (they only blit it)."""
    first = checkerboard_surface(size=(4, 4), check_size=(2, 2))

    assert checkerboard_surface(size=(4, 4), check_size=(2, 2)) is first
