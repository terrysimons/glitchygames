"""Clockwork Keep's sprite files: loading them as frame surfaces, and fitting tiles to a size.

The game's objects are 8-bit+ sprite files in this package's ``sprites/`` directory (the
glitchygames sprite format, TOML text: the game ships no image files). Each object keeps its
own sprite class and its own image surface; it blits a loaded frame into that image, so the
rect, position, layer and hitbox rules do not change. The hitbox is still the visible pixels
of the image (the engine's default), which is why every frame's visible footprint is the one
the primitive drawing it replaced had (the tests pin each one).
"""

from __future__ import annotations

import functools
from pathlib import Path

import pygame

from glitchygames.sprites import SpriteFactory

SPRITES_DIRECTORY = Path(__file__).parent / 'sprites'


@functools.cache
def load_animation_frames(*, sprite_name: str) -> dict[str, tuple[pygame.Surface, ...]]:
    """Load a sprite file's animations as surfaces, with the engine's own sprite loader.

    The surfaces are shared by every caller: blit them, never draw on them.

    Args:
        sprite_name: The sprite file's name without ``.toml``.

    Returns:
        Each animation's frame surfaces (transparent where the sprite is), by animation name.

    """
    sprite = SpriteFactory.load_sprite(filename=str(SPRITES_DIRECTORY / f'{sprite_name}.toml'))
    frames: dict[str, tuple[pygame.Surface, ...]] = {}
    for animation_name, animation_frames in sprite.animations.items():
        surfaces: list[pygame.Surface] = []
        for frame_index in range(len(animation_frames)):
            sprite.set_animation(animation_name)
            sprite.set_frame(frame_index)
            surfaces.append(sprite.unlit_frame_surface().copy())
        frames[animation_name] = tuple(surfaces)
    return frames


def load_static_surface(*, sprite_name: str) -> pygame.Surface:
    """Load a static sprite file's one picture (a static sprite's animation is named for it).

    The surface is shared by every caller: blit it, never draw on it.

    Args:
        sprite_name: The sprite file's name without ``.toml``.

    Returns:
        The sprite's surface (transparent where the sprite is).

    """
    (surface,) = load_animation_frames(sprite_name=sprite_name)[sprite_name]
    return surface


def fitted_surface(
    *,
    tile: pygame.Surface,
    size: tuple[int, int],
    top_rows: int = 0,
    bottom_rows: int = 0,
) -> pygame.Surface:
    """Return a new surface of size made from a tile.

    The tile repeats across the width (a crop at the right edge). Vertically the tile's top
    top_rows and bottom bottom_rows keep their place, and the rows between repeat to fill
    the height, so one tile serves every height at least top_rows + bottom_rows tall.

    Args:
        tile: The tile.
        size: The (width, height) wanted.
        top_rows: Tile rows kept at the top.
        bottom_rows: Tile rows kept at the bottom.

    Returns:
        A per-pixel alpha surface.

    """
    width, height = size
    tile_width, tile_height = tile.get_size()
    middle_rows = tile_height - top_rows - bottom_rows
    fitted = pygame.Surface(size, pygame.SRCALPHA)
    for row in range(height):
        if row < top_rows:
            source_row = row
        elif row >= height - bottom_rows:
            source_row = tile_height - (height - row)
        else:
            source_row = top_rows + (row - top_rows) % middle_rows
        for tile_x in range(0, width, tile_width):
            fitted.blit(tile, (tile_x, row), pygame.Rect(0, source_row, tile_width, 1))
    return fitted
