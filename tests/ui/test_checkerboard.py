"""Tests for glitchygames.ui.checkerboard: the pattern that shows where an image is transparent."""

from __future__ import annotations

import pygame
import pytest

from glitchygames.ui.checkerboard import (
    CHECKERBOARD_DARK,
    CHECKERBOARD_LIGHT,
    checkerboard_surface,
    draw_color_over,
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


def blended(*, color: tuple[int, int, int, int], under: tuple[int, int, int]) -> tuple[int, ...]:
    """Return the exact blend of a color over another at the color's alpha.

    Returns:
        tuple[int, ...]: The RGB blend.

    """
    alpha = color[3]
    return tuple(
        round((top * alpha + bottom * (255 - alpha)) / 255)
        for top, bottom in zip(color[:3], under, strict=True)
    )


@pytest.mark.parametrize('alpha', [0, 1, 128, 254, 255])
@pytest.mark.parametrize('check', [CHECKERBOARD_LIGHT, CHECKERBOARD_DARK], ids=['light', 'dark'])
@pytest.mark.parametrize('flags', [0, pygame.SRCALPHA], ids=['opaque surface', 'alpha surface'])
def test_a_color_is_drawn_over_a_check_at_its_alpha(alpha, check, flags):
    """Each alpha blends the color over the check, one level of rounding either way; opaque."""
    surface = pygame.Surface((4, 4), flags)
    surface.fill(check)
    color = (10, 200, 10, alpha)

    draw_color_over(surface, color=color, rect=(1, 1, 2, 2))

    inside = tuple(surface.get_at((2, 2)))
    expected = blended(color=color, under=check)
    assert all(abs(drawn - want) <= 1 for drawn, want in zip(inside[:3], expected, strict=True))
    assert inside[3] == 255
    # Outside the rect nothing changed
    assert tuple(surface.get_at((0, 0)))[:3] == check
    assert tuple(surface.get_at((3, 3)))[:3] == check


def test_an_rgb_color_is_drawn_opaque():
    """A color without alpha covers what is under it."""
    surface = pygame.Surface((2, 2), pygame.SRCALPHA)

    draw_color_over(surface, color=(10, 20, 30), rect=(0, 0, 2, 2))

    assert tuple(surface.get_at((1, 1))) == (10, 20, 30, 255)


def test_an_empty_rect_draws_nothing():
    """A rect with no area is not an error and changes no pixel."""
    surface = pygame.Surface((2, 2))
    surface.fill(CHECKERBOARD_LIGHT)

    draw_color_over(surface, color=(10, 200, 10, 128), rect=(0, 0, 0, 2))

    assert rgb_at(surface, 0, 0) == CHECKERBOARD_LIGHT
