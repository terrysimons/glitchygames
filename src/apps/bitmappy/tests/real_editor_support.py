"""Builders for tests that drive Bitmappy's real editor (``BitmapEditorScene``).

The editor itself is conftest.py's ``bitmap_editor`` fixture (one blank 32x32 frame, on the real
display, with a fresh controller manager). A test that needs a sprite with given animations writes
it with the engine and opens it the way File > Load does, through ``open_sprite``, so the editor
builds its real film strips. A test of the canvas alone builds a real canvas with
``make_real_canvas``, with no editor (its ``parent_scene`` is None until a test connects one).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pygame
from src.apps.bitmappy.tests.film_strip_support import make_real_animated_sprite

from bitmappy.animated_canvas import AnimatedCanvasSprite
from glitchygames.sprites.animated import AnimatedSprite, SpriteFrame

if TYPE_CHECKING:
    from pathlib import Path

    from bitmappy.editor import BitmapEditorScene

# The size of a sprite frame written for the editor: small, so a canvas of it is cheap
SPRITE_FRAME_SIZE = (4, 4)
SPRITE_FILE_NAME = 'sprite.toml'


def write_sprite_file(*, directory: Path, frame_counts: dict[str, int]) -> Path:
    """Write a sprite file with the given animations, through the engine's own save.

    Frame ``i`` of every animation has its own color and duration
    (``film_strip_support.make_real_animated_sprite``), so frames can be told apart. A sprite of
    one animation of one frame is saved in the static layout and loads as an animation named for
    the sprite: it is named for that animation, so the name survives.

    Args:
        directory: The folder to write into.
        frame_counts: Animation name to its number of frames, in order.

    Returns:
        The file.

    """
    sprite = make_real_animated_sprite(frame_counts=frame_counts, frame_size=SPRITE_FRAME_SIZE)
    # A sprite of one frame is saved in the static layout, which has no animation names: it
    # loads as one animation named for the sprite, so the sprite takes the animation's name
    sprite.name = next(iter(frame_counts))
    sprite_file = directory / SPRITE_FILE_NAME
    sprite.save(str(sprite_file))
    return sprite_file


def open_sprite(
    *, editor: BitmapEditorScene, directory: Path, frame_counts: dict[str, int]
) -> None:
    """Open a sprite with the given animations in the editor, as File > Load does.

    The editor builds a film strip for each animation and selects frame 0 of the first.

    Args:
        editor: The editor.
        directory: A folder to write the sprite file into (a test's ``tmp_path``).
        frame_counts: Animation name to its number of frames, in order.

    """
    editor.load_opened_file(write_sprite_file(directory=directory, frame_counts=frame_counts))


def make_frame_without_a_pixel_list(
    *, width: int, height: int, color: tuple[int, int, int, int]
) -> SpriteFrame:
    """A real frame built from a surface alone: no pixel list, its pixels are its image's.

    Args:
        width: The frame's width in pixels.
        height: The frame's height in pixels.
        color: The color of every pixel.

    Returns:
        The frame.

    """
    surface = pygame.Surface((width, height), pygame.SRCALPHA)
    surface.fill(color)
    return SpriteFrame(surface)


def make_sprite_of_pixel_rows(
    *, animations: dict[str, list[list[tuple[int, ...]]]]
) -> AnimatedSprite:
    """A real AnimatedSprite whose frames hold the given pixels, each frame one row of them.

    Args:
        animations: Animation name to its frames, each frame's pixel list (RGB or RGBA tuples,
            kept as given, as SpriteFrame.set_pixel_data keeps them).

    Returns:
        The sprite.

    """
    frames: dict[str, list[SpriteFrame]] = {}
    for name, frame_pixels in animations.items():
        frames[name] = []
        for pixels in frame_pixels:
            frame = SpriteFrame(pygame.Surface((len(pixels), 1), pygame.SRCALPHA))
            frame.set_pixel_data(pixels)
            frames[name].append(frame)
    sprite = AnimatedSprite()
    sprite.animation_data = frames
    return sprite


def make_real_canvas(
    *,
    pixels: list[tuple[int, ...]],
    canvas_size: int = 4,
    pixel_size: int = 16,
) -> AnimatedCanvasSprite:
    """A real canvas on one frame of the given pixels, in an animation named 'idle'.

    Args:
        pixels: The frame's pixels, row by row (canvas_size squared of them).
        canvas_size: The canvas's width and height in pixels.
        pixel_size: The screen size of one canvas pixel.

    Returns:
        The canvas, with no editor connected.

    """
    frame = SpriteFrame(pygame.Surface((canvas_size, canvas_size), pygame.SRCALPHA))
    frame.set_pixel_data(pixels)
    animated_sprite = AnimatedSprite()
    animated_sprite.add_animation('idle', [frame])
    animated_sprite.set_animation('idle')
    return AnimatedCanvasSprite(
        animated_sprite=animated_sprite,
        pixels_across=canvas_size,
        pixels_tall=canvas_size,
        pixel_width=pixel_size,
        pixel_height=pixel_size,
    )
