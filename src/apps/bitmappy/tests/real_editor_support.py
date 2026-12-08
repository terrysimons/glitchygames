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
from src.apps.bitmappy.tests.film_strip_support import make_real_animated_sprite, make_real_frame

from bitmappy.animated_canvas import AnimatedCanvasSprite
from glitchygames.checks import required
from glitchygames.sprites.animated import AnimatedSprite, SpriteFrame
from glitchygames.ui.checkerboard import check_color

if TYPE_CHECKING:
    from pathlib import Path

    from bitmappy.editor import BitmapEditorScene

# The size of a sprite frame written for the editor: small, so a canvas of it is cheap
SPRITE_FRAME_SIZE = (4, 4)
SPRITE_FILE_NAME = 'sprite.toml'
# Opaque colors far from magenta, from the checkerboard and from each other: one per animation of
# a sprite whose film strips a test tells apart on the screen
ANIMATION_SCREEN_COLORS = (
    (200, 30, 30),
    (30, 160, 40),
    (40, 60, 210),
    (230, 200, 20),
    (20, 200, 210),
    (150, 40, 180),
)
# One animation of one frame is saved in the static layout, which has no animation names
FEWEST_COLORED_ANIMATIONS = 2
# What a transparent pixel shows on a film strip's thumbnail (the checkerboard's two colors)
TRANSPARENT_THUMBNAIL_COLORS = frozenset({
    check_color(column=0, row=0),
    check_color(column=1, row=0),
})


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


def write_sprite_of_colored_animations(*, directory: Path, animation_names: list[str]) -> Path:
    """Write a sprite of one-frame animations, each frame all one color of its own.

    Animation ``i``'s frame is ``ANIMATION_SCREEN_COLORS[i]``, so the screen shows which
    animation a film strip slot holds (``animations_shown_in_slots``).

    Args:
        directory: The folder to write into.
        animation_names: The animations, in order (two at least, up to one per color).

    Returns:
        The file.

    Raises:
        ValueError: Fewer than two animations, or more than there are colors.

    """
    if not FEWEST_COLORED_ANIMATIONS <= len(animation_names) <= len(ANIMATION_SCREEN_COLORS):
        message = (
            f'{len(animation_names)} animations: from {FEWEST_COLORED_ANIMATIONS}'
            f' to {len(ANIMATION_SCREEN_COLORS)} fit'
        )
        raise ValueError(message)
    sprite = AnimatedSprite()
    for name, color in zip(animation_names, ANIMATION_SCREEN_COLORS, strict=False):
        sprite.add_animation(name, [make_real_frame(size=SPRITE_FRAME_SIZE, color=color)])
    sprite.name = animation_names[0]
    sprite_file = directory / SPRITE_FILE_NAME
    sprite.save(str(sprite_file))
    return sprite_file


def strip_slot_points(editor: BitmapEditorScene) -> list[tuple[int, int]]:
    """The screen point of frame 0's thumbnail in each film strip slot, top slot first.

    Read once, with the view scrolled to the top and every slot filled; the slots stay where
    they are as the view scrolls, so these points then show what each slot holds.

    Returns:
        list[tuple[int, int]]: One point per slot.

    """
    shown = sorted(
        (sprite for sprite in editor.film_strip_sprites.values() if sprite.visible),
        key=lambda sprite: sprite.rect.y,
    )
    points = []
    for sprite in shown:
        widget = required(sprite.film_strip_widget, what="the strip sprite's widget")
        frame_rect = widget.frame_layouts[widget.current_animation, 0]
        points.append((
            int(sprite.rect.x + frame_rect.centerx),
            int(sprite.rect.y + frame_rect.centery),
        ))
    return points


def animations_shown_in_slots(
    editor: BitmapEditorScene, *, slot_points: list[tuple[int, int]]
) -> list[str | None]:
    """Which animation each film strip slot shows on the screen, told by its frame's color.

    The display's pixel at each slot's frame 0 thumbnail is matched against frame 0 of every
    animation of the canvas sprite: an opaque frame by its color, a transparent one (a new
    animation's blank frame) by the checkerboard showing through.

    Returns:
        list[str | None]: Per slot, top first, the animation shown, or None for a slot that
            shows no single animation's frame.

    """
    screen = required(pygame.display.get_surface(), what='the display surface')
    shown: list[str | None] = []
    for point in slot_points:
        red, green, blue, _alpha = screen.get_at(point)
        matches = [
            name
            for name, frames in editor.canvas.animated_sprite.animation_data.items()
            if _thumbnail_shows(frame=frames[0], screen_rgb=(red, green, blue))
        ]
        shown.append(matches[0] if len(matches) == 1 else None)
    return shown


def _thumbnail_shows(*, frame: SpriteFrame, screen_rgb: tuple[int, int, int]) -> bool:
    """Whether a one-color frame's thumbnail shows this screen color at its center.

    Returns:
        bool: The color is the frame's (opaque), or the checkerboard's (transparent).

    """
    red, green, blue, *alpha = frame.get_pixel_data()[0]
    if alpha and alpha[0] == 0:
        return screen_rgb in TRANSPARENT_THUMBNAIL_COLORS
    return screen_rgb == (red, green, blue)
