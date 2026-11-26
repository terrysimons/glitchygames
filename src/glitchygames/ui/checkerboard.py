"""The checkerboard that shows where an image is transparent.

Editors draw it under an image so a transparent pixel (alpha 0, sprite format version 2) is told
apart from every color, opaque magenta included. Each check is one square of a grid laid over the
area; Bitmappy's canvas uses a check half a canvas pixel wide, so every transparent pixel shows its
own two-by-two pattern::

    from glitchygames.ui.checkerboard import checkerboard_surface

    canvas_image.blit(checkerboard_surface(size=(320, 240), check_size=(5, 5)), (0, 0))

The surface is cached by its arguments and shared between callers, so it is only ever blitted,
never drawn on.
"""

from __future__ import annotations

import functools
from typing import Final

import pygame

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
            if (row + column) % 2:
                surface.fill(CHECKERBOARD_DARK, (left, top, check_width, check_height))
    return surface
