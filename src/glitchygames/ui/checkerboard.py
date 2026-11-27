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
"""

from __future__ import annotations

import functools
from typing import TYPE_CHECKING, Final

import pygame

from glitchygames.color import MAX_COLOR_CHANNEL_VALUE, RGBA_COMPONENT_COUNT

if TYPE_CHECKING:
    from collections.abc import Sequence

CHECKERBOARD_LIGHT: Final = (204, 204, 204)
CHECKERBOARD_DARK: Final = (153, 153, 153)


@functools.lru_cache(maxsize=32)
def checkerboard_surface(*, size: tuple[int, int], check_size: tuple[int, int]) -> pygame.Surface:
    """Return an opaque checkerboard of the given size, its top-left check light.

    Args:
        size: The surface's (width, height), in screen pixels.
        check_size: Each check's (width, height); a size under 1 is drawn as 1.

    Returns:
        pygame.Surface: The checkerboard (shared: blit it, never draw on it).

    """
    width, height = size
    check_width, check_height = max(1, check_size[0]), max(1, check_size[1])
    surface = pygame.Surface((max(1, width), max(1, height)))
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
