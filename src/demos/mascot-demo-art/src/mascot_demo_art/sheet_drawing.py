"""What the sheet and triage tools share: finding, checking, loading and drawing a sprite.

The renderers need pygame with a display (the engine's loader converts the frames), so each
sets the dummy drivers before pygame starts unless the caller chose others, and opens a one-pixel
display unless one is open already (a test's, or a caller's, which is left as it is).
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Final

import pygame

from glitchygames.display_mode import set_display_mode
from glitchygames.render_target import display_surface
from glitchygames.sprites import AnimatedSprite
from glitchygames.sprites.sprite_file_schema import validate_sprite_file
from glitchygames.sprites.sprite_toml import parse_sprite_toml
from mascot_demo_art.demo_files import sprites_directory

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from glitchygames.sprites.frame import SpriteFrame
    from glitchygames.sprites.sprite_file_schema import SpriteFile

MAGENTA: Final = (255, 0, 255)
TRANSPARENT: Final = (0, 0, 0, 0)
RGB_CHANNELS: Final = 3
OPAQUE_ALPHA: Final = 255
# The smallest display the loader needs
DISPLAY_SIZE: Final = (1, 1)
# What a sheet says for a sprite file naming no color budget (one with no [sprite] table)
NO_COLOR_BUDGET: Final = 'no color budget'

type Color = tuple[int, ...]


def owl_sprite_path(*, demo: Path, stem: str) -> Path:
    """Return the sprite file the demo ships for an owl.

    Args:
        demo: The demo's directory (``demo_files.demo_directory()``).
        stem: The owl's file stem (``hertz``).

    Returns:
        ``<demo>/src/mascot_demo/sprites/<stem>.toml``.

    """
    return sprites_directory(demo=demo) / f'{stem}.toml'


def checked_sprite_file(*, sprite_path: Path) -> SpriteFile:
    """Read a sprite file and check it against the engine's schema.

    Args:
        sprite_path: The sprite file.

    Returns:
        The checked file: its colors by character and its animations' frames as text.

    """
    text = sprite_path.read_text(encoding='utf-8')
    return validate_sprite_file(
        data=parse_sprite_toml(text=text, source_name=str(sprite_path)),
        source_name=str(sprite_path),
    )


def matching_names(*, pattern: str, names: Sequence[str]) -> list[str]:
    """Return the animation names a pattern picks: itself, if a name, else those it starts.

    ``idle_s`` picks idle_s alone (not idle_se); ``idle_`` picks every idle; ``emote_`` every
    emote.

    Args:
        pattern: An animation's name, or a prefix.
        names: The sprite's animation names, in the file's order.

    Returns:
        The names picked, in the file's order.

    """
    if pattern in names:
        return [pattern]
    return [name for name in names if name.startswith(pattern)]


def chosen_names(*, patterns: Sequence[str], names: Sequence[str]) -> list[str]:
    """Return the animation names any of the patterns picks (every name, for no pattern).

    Returns:
        The names, in the file's order.

    """
    if not patterns:
        return list(names)
    picked = {name for pattern in patterns for name in matching_names(pattern=pattern, names=names)}
    return [name for name in names if name in picked]


def start_pygame() -> None:
    """Start pygame on the dummy drivers (unless already chosen), with a display.

    A display already open is used as it is; otherwise a one-pixel one is opened.
    """
    os.environ.setdefault('SDL_VIDEODRIVER', 'dummy')
    os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')
    pygame.init()
    if display_surface() is None:
        set_display_mode(size=DISPLAY_SIZE)


def load_checked_sprite(*, sprite_path: Path) -> tuple[AnimatedSprite, str]:
    """Check a sprite file against the engine's schema, then load it with the engine's loader.

    Args:
        sprite_path: The sprite file.

    Returns:
        The loaded sprite and its color budget.

    """
    checked = checked_sprite_file(sprite_path=sprite_path)
    color_budget = None if checked.sprite is None else checked.sprite.color_budget
    return AnimatedSprite(str(sprite_path)), color_budget or NO_COLOR_BUDGET


def with_alpha(pixel: Color) -> Color:
    """Return a pixel as (red, green, blue, alpha).

    Returns:
        The pixel with its alpha.

    """
    return pixel if len(pixel) > RGB_CHANNELS else (*pixel, OPAQUE_ALPHA)


def frame_colors(frame: SpriteFrame) -> set[Color]:
    """Return the colors a frame uses (the magenta key among them).

    Returns:
        The colors.

    """
    return {with_alpha(tuple(pixel)) for pixel in frame.get_pixel_data()}


def frame_surface(frame: SpriteFrame) -> pygame.Surface:
    """Return a frame as a surface with real transparency where it has the magenta key.

    Returns:
        The surface.

    """
    width, height = frame.get_size()
    surface = pygame.Surface((width, height), pygame.SRCALPHA)
    for index, pixel in enumerate(frame.get_pixel_data()):
        color = with_alpha(tuple(pixel))
        if color[:RGB_CHANNELS] == MAGENTA:
            color = TRANSPARENT
        surface.set_at((index % width, index // width), color)
    return surface
