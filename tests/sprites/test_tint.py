"""Tests for a tint, part of an AnimatedSprite's look (glitchygames/sprites/tint.py)."""

from __future__ import annotations

import pydantic
import pygame
import pytest

from glitchygames.sprites.tint import Tint, tinted

KEY = (255, 0, 255)


def keyed_frame() -> pygame.Surface:
    """A 3x1 colorkey frame: red, keyed, blue.

    Returns:
        pygame.Surface: The frame.

    """
    surface = pygame.Surface((3, 1), depth=32)
    surface.fill(KEY)
    surface.set_at((0, 0), (200, 0, 0))
    surface.set_at((2, 0), (0, 0, 100))
    surface.set_colorkey(KEY)
    return surface


def translucent_frame() -> pygame.Surface:
    """A 2x1 per-pixel alpha frame: half-opaque green, then clear.

    Returns:
        pygame.Surface: The frame.

    """
    surface = pygame.Surface((2, 1), pygame.SRCALPHA)
    surface.set_at((0, 0), (0, 120, 0, 128))
    surface.set_at((1, 0), (0, 0, 0, 0))
    return surface


def test_full_strength_is_the_tint_color_on_every_visible_pixel():
    """A hit flash: the frame's shape in white, its keyed pixels clear."""
    result = tinted(surface=keyed_frame(), tint=Tint(color=(255, 255, 255)))

    assert tuple(result.get_at((0, 0))) == (255, 255, 255, 255)
    assert result.get_at((1, 0)).a == 0
    assert tuple(result.get_at((2, 0))) == (255, 255, 255, 255)


def test_a_partial_tint_moves_each_channel_part_way_and_keeps_alpha():
    """Each channel is round(channel * (1 - strength) + tint * strength); alpha is the frame's."""
    result = tinted(surface=translucent_frame(), tint=Tint(color=(255, 0, 0), strength=0.25))

    assert tuple(result.get_at((0, 0))) == (64, 90, 0, 128)
    assert result.get_at((1, 0)).a == 0


def test_strength_zero_changes_no_color_and_the_frame_is_never_changed():
    """No strength: the visible colors as they were; the frame given is left alone."""
    frame = keyed_frame()
    before = pygame.image.tobytes(frame, 'RGBA')

    result = tinted(surface=frame, tint=Tint(color=(1, 2, 3), strength=0.0))

    assert [tuple(result.get_at((x, 0))) for x in (0, 2)] == [(200, 0, 0, 255), (0, 0, 100, 255)]
    assert result.get_at((1, 0)).a == 0
    assert pygame.image.tobytes(frame, 'RGBA') == before
    assert result is not frame


def test_a_tint_the_color_of_the_key_stays_visible():
    """A magenta tint over a colorkey frame: the result has per-pixel alpha, so it shows."""
    result = tinted(surface=keyed_frame(), tint=Tint(color=KEY))

    assert tuple(result.get_at((0, 0))) == (*KEY, 255)
    assert result.get_colorkey() is None


def test_the_visible_pixels_are_the_frames():
    """A tint never changes which pixels are visible: the hitbox stays the frame's."""
    frame = keyed_frame()

    result = tinted(surface=frame, tint=Tint(color=(9, 9, 9), strength=0.7))

    assert pygame.mask.from_surface(result).count() == pygame.mask.from_surface(frame).count()
    assert result.get_bounding_rect() == frame.get_bounding_rect()


@pytest.mark.parametrize(
    'fields',
    [
        {'color': (256, 0, 0)},
        {'color': (0, 0)},
        {'color': (0, 0, 0), 'strength': 1.5},
        {'color': (0, 0, 0), 'strength': -0.1},
        {'color': (0, 0, 0), 'glow': 1},
    ],
)
def test_a_tint_refuses_values_outside_its_ranges(fields):
    """Channels 0-255, three of them; strength 0-1; no unknown fields."""
    with pytest.raises(pydantic.ValidationError):
        Tint(**fields)


def test_equal_tints_are_equal():
    """Tints compare and hash by value: the lighting step keys on them."""
    assert Tint(color=(1, 2, 3), strength=0.5) == Tint(color=(1, 2, 3), strength=0.5)
    assert hash(Tint(color=(1, 2, 3), strength=0.5)) == hash(Tint(color=(1, 2, 3), strength=0.5))


@pytest.mark.parametrize(('field_name', 'value'), [('color', (9, 9, 9)), ('strength', 1.0)])
def test_a_tint_never_changes(field_name, value):
    """The frozen model refuses an assignment to any field, through pydantic's own check."""
    tint = Tint(color=(1, 2, 3), strength=0.5)

    with pytest.raises(pydantic.ValidationError, match='frozen'):
        setattr(tint, field_name, value)

    assert tint == Tint(color=(1, 2, 3), strength=0.5)
