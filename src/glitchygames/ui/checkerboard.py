"""The checkerboard that shows where an image is transparent.

Editors draw it under an image so a transparent pixel (alpha 0, sprite format version 2) is told
apart from every color, opaque magenta included. Each check is one square of a grid laid over the
area; Bitmappy's canvas uses a check half a canvas pixel wide, so every transparent pixel shows its
own two-by-two pattern::

    from glitchygames.ui.checkerboard import checkerboard_surface

    canvas_image.blit(checkerboard_surface(size=(320, 240), check_size=(5, 5)), (0, 0))

The surface is cached by its arguments and shared between callers, so it is only ever blitted,
never drawn on.

Over it, an editor draws each pixel with ``draw_color_over``, the one rule for showing a color at
its alpha: alpha 0 leaves what is under it showing, alpha 255 covers it, and any alpha between
blends the color over it, so a translucent pixel shows the checks through it instead of writing
its alpha into the image (which would show whatever is behind the editor)::

    draw_color_over(canvas_image, color=(10, 200, 10, 128), rect=(0, 0, 5, 5))

Something that cannot blit, such as a terminal preview, shows the same thing one cell at a time:
``check_color`` is the shade of a check in the grid, and ``color_over`` the color a pixel draws
as over one, by the same rule::

    shown = color_over(color=(10, 200, 10, 128), background=check_color(column=0, row=0))

An editor can show transparency as plain magenta instead for a moment (Bitmappy, while M is held):
``show_transparency_as_magenta(magenta=True)`` makes ``checkerboard_surface`` return all magenta,
so everything drawn over it (``draw_color_over``) blends over magenta by the same rule, until it is
switched off again. The switch is the current engine context's, and display only: no pixel
changes. ``check_color`` and ``color_over`` keep the checks (a terminal preview has no such key).
"""

from __future__ import annotations

import functools
from typing import TYPE_CHECKING, Final

import pygame
from pydantic import BaseModel, ConfigDict

from glitchygames.color import (
    MAGENTA_TRANSPARENCY_KEY,
    MAX_COLOR_CHANNEL_VALUE,
    RGBA_COMPONENT_COUNT,
)
from glitchygames.engine_context import ContextSlot, SlotRestore, current_context

if TYPE_CHECKING:
    from collections.abc import Sequence

CHECKERBOARD_LIGHT: Final = (204, 204, 204)
CHECKERBOARD_DARK: Final = (153, 153, 153)
# What transparency shows as while an editor asks for magenta (show_transparency_as_magenta)
TRANSPARENCY_MAGENTA: Final = MAGENTA_TRANSPARENCY_KEY


class TransparencyBackdrop(BaseModel):
    """What shows through transparent pixels: the checkerboard, or magenta while asked for."""

    model_config = ConfigDict(extra='forbid', validate_assignment=True)

    magenta: bool = False


def _capture_transparency_backdrop(backdrop: TransparencyBackdrop) -> SlotRestore:
    """Capture whether transparency shows as magenta (rule 7 of glitchygames/engine_context.py).

    Args:
        backdrop: The context's value.

    Returns:
        Puts it back in place.

    """
    magenta = backdrop.magenta

    def restore() -> None:
        # Only when the build changed it: assigning a pydantic field marks it set
        if backdrop.magenta is not magenta:
            backdrop.magenta = magenta

    return restore


# Each engine context's backdrop, made on first use there (the checkerboard)
TRANSPARENCY_BACKDROP_SLOT: ContextSlot[TransparencyBackdrop] = ContextSlot(
    name='glitchygames.ui.checkerboard.transparency_backdrop',
    factory=TransparencyBackdrop,
    capture=_capture_transparency_backdrop,
)


def transparency_shows_as_magenta() -> bool:
    """Return whether transparency shows as magenta instead of the checkerboard just now.

    Returns:
        bool: True while magenta is asked for.

    """
    return current_context().value(slot=TRANSPARENCY_BACKDROP_SLOT).magenta


def show_transparency_as_magenta(*, magenta: bool) -> bool:
    """Show transparency as magenta (True) or as the checkerboard (False), from now on.

    Display only: what is drawn over the backdrop afterwards shows it; nothing already drawn is
    redrawn, so a caller redraws what shows transparency when this returns True.

    Args:
        magenta: Whether transparency shows as magenta.

    Returns:
        bool: True when this changed what shows (False when it already showed so).

    """
    backdrop = current_context().value(slot=TRANSPARENCY_BACKDROP_SLOT)
    if backdrop.magenta == magenta:
        return False
    backdrop.magenta = magenta
    return True


def checkerboard_surface(*, size: tuple[int, int], check_size: tuple[int, int]) -> pygame.Surface:
    """Return the opaque backdrop for transparency: a checkerboard, its top-left check light.

    While transparency shows as magenta (``show_transparency_as_magenta``) it is all magenta.

    Args:
        size: The surface's (width, height), in screen pixels.
        check_size: Each check's (width, height); a size under 1 is drawn as 1.

    Returns:
        pygame.Surface: The backdrop (shared: blit it, never draw on it).

    """
    return _backdrop_surface(
        size=size, check_size=check_size, magenta=transparency_shows_as_magenta()
    )


@functools.lru_cache(maxsize=32)
def _backdrop_surface(
    *, size: tuple[int, int], check_size: tuple[int, int], magenta: bool
) -> pygame.Surface:
    """Return the checkerboard, or all magenta, of a size (cached by its arguments).

    Returns:
        pygame.Surface: The backdrop (shared: blit it, never draw on it).

    """
    width, height = size
    check_width, check_height = max(1, check_size[0]), max(1, check_size[1])
    surface = pygame.Surface((max(1, width), max(1, height)))
    if magenta:
        surface.fill(TRANSPARENCY_MAGENTA)
        return surface
    surface.fill(CHECKERBOARD_LIGHT)
    for row, top in enumerate(range(0, height, check_height)):
        for column, left in enumerate(range(0, width, check_width)):
            shade = check_color(column=column, row=row)
            if shade != CHECKERBOARD_LIGHT:
                surface.fill(shade, (left, top, check_width, check_height))
    return surface


def check_color(*, column: int, row: int) -> tuple[int, int, int]:
    """Return the shade of the check at a column and row of the grid: the top-left is light.

    Returns:
        tuple[int, int, int]: ``CHECKERBOARD_LIGHT`` or ``CHECKERBOARD_DARK``.

    """
    return CHECKERBOARD_DARK if (row + column) % 2 else CHECKERBOARD_LIGHT


@functools.lru_cache(maxsize=1024)
def color_over(*, color: tuple[int, ...], background: tuple[int, int, int]) -> tuple[int, int, int]:
    """Return the color ``draw_color_over`` draws for a color over an opaque background.

    Drawn, not computed apart, so it is exactly what an editor's canvas shows.

    Args:
        color: An (R, G, B) or (R, G, B, A) color.
        background: The opaque (R, G, B) under it.

    Returns:
        tuple[int, int, int]: The color shown.

    """
    cell = pygame.Surface((1, 1))
    cell.fill(background)
    draw_color_over(cell, color=color, rect=(0, 0, 1, 1))
    red, green, blue, _ = cell.get_at((0, 0))
    return (red, green, blue)


@functools.lru_cache(maxsize=256)
def _translucent_fill(color: tuple[int, int, int, int], size: tuple[int, int]) -> pygame.Surface:
    """Return a per-pixel alpha surface of one color, to blend over what it is blitted on.

    Positional arguments: it is called once per translucent pixel of a redraw.

    Returns:
        pygame.Surface: The surface (shared: blit it, never draw on it).

    """
    surface = pygame.Surface(size, pygame.SRCALPHA)
    surface.fill(color)
    return surface


def draw_color_over(
    surface: pygame.Surface,
    *,
    color: Sequence[int],
    rect: tuple[int, int, int, int] | pygame.Rect,
) -> None:
    """Draw a color over what the rect already shows, at the color's alpha.

    Alpha 0 draws nothing; alpha 255 (or an RGB color) fills the rect, opaque; any other alpha
    blends the color over the rect's pixels and leaves them opaque where they were, so over the
    checkerboard a translucent pixel shows the checks through it.

    Args:
        surface: The surface drawn on.
        color: An (R, G, B) or (R, G, B, A) color.
        rect: The (x, y, width, height) area.

    """
    alpha = color[3] if len(color) == RGBA_COMPONENT_COUNT else MAX_COLOR_CHANNEL_VALUE
    if alpha == 0:
        return
    red, green, blue = color[0], color[1], color[2]
    if alpha == MAX_COLOR_CHANNEL_VALUE:
        surface.fill((red, green, blue, MAX_COLOR_CHANNEL_VALUE), rect)
        return
    left, top, width, height = rect
    if width <= 0 or height <= 0:
        return
    surface.blit(_translucent_fill((red, green, blue, alpha), (width, height)), (left, top))
