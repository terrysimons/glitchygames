"""A sprite frame's drawn surface, built from its pixels: the one builder every frame uses.

Both the loader (``AnimatedSprite``, drawing a frame from its pixels) and ``SpriteFrame``
(``set_pixel_data``, giving a frame new pixels) build a frame's surface here, so a frame always
draws exactly its pixels: only alpha 0 hides, a translucent pixel keeps its alpha and opaque
magenta is a visible color. It lives apart from both because ``animated`` imports ``frame``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
import pygame

from glitchygames.color import (
    MAGENTA_TRANSPARENCY_KEY,
    MAX_COLOR_CHANNEL_VALUE,
    RGBA_COMPONENT_COUNT,
    TRANSPARENCY_KEY_COLOR,
)

from .pixel_utils import opaque_surface

if TYPE_CHECKING:
    from collections.abc import Sequence


def _rgba_of(*, pixel: tuple[int, ...]) -> tuple[int, int, int, int]:
    """Return a pixel as RGBA: an RGB pixel is opaque.

    Returns:
        The pixel as (red, green, blue, alpha).

    """
    if len(pixel) == RGBA_COMPONENT_COUNT:
        red, green, blue, alpha = pixel
        return (red, green, blue, alpha)
    red, green, blue = pixel[:3]
    return (red, green, blue, MAX_COLOR_CHANNEL_VALUE)


def _write_rgba_rows(*, surface: pygame.Surface, width: int, rgba: np.ndarray) -> None:
    """Write row-major RGBA pixels into the top of a surface, as many as there are.

    The surface's own pixels past them stay as they are. An opaque surface takes the red,
    green and blue; a per-pixel alpha surface the alpha too.

    Args:
        surface: The surface.
        width: Its width.
        rgba: Up to the surface's pixel count of pixels, one (red, green, blue, alpha) row each.

    """
    full_rows, partial = divmod(len(rgba), width)
    colors = pygame.surfarray.pixels3d(surface)
    alpha_plane = (
        pygame.surfarray.pixels_alpha(surface) if surface.get_flags() & pygame.SRCALPHA else None
    )
    if full_rows:
        block = rgba[: full_rows * width].reshape(full_rows, width, 4).transpose(1, 0, 2)
        colors[:, :full_rows] = block[:, :, :3]
        if alpha_plane is not None:
            alpha_plane[:, :full_rows] = block[:, :, 3]
    if partial:  # rgba never exceeds the surface's pixel count: a partial row fits inside it
        tail = rgba[full_rows * width :]
        colors[:partial, full_rows] = tail[:, :3]
        if alpha_plane is not None:
            alpha_plane[:partial, full_rows] = tail[:, 3]
    del colors, alpha_plane  # unlock the surface


def colorkey_for(*, visible: np.ndarray) -> tuple[int, int, int]:
    """Return the colorkey for an opaque frame: magenta, unless the frame draws it.

    A frame that draws opaque magenta (a visible color since only alpha 0 hides) needs
    another key, or its magenta pixels would vanish: the first color, counting down from
    magenta's blue, that no visible pixel has.

    Args:
        visible: The visible colors' red, green and blue, one row each (repeats allowed).

    Returns:
        The colorkey.

    """
    drawn_colors = {tuple(int(channel) for channel in row) for row in np.unique(visible, axis=0)}
    red, green, blue = MAGENTA_TRANSPARENCY_KEY
    while (red, green, blue) in drawn_colors:
        blue -= 1
    return (red, green, blue)


def filled_with_transparency(
    *, pixels: Sequence[tuple[int, ...]], count: int
) -> Sequence[tuple[int, ...]]:
    """Return the pixels, followed by the key up to count when there are fewer.

    For a frame given fewer pixels than its size holds: the positions without a pixel then
    draw nothing, whatever kind of surface the frame is built on.

    Returns:
        Sequence[tuple[int, ...]]: The pixels themselves, or a new list padded with the key.

    """
    missing = count - len(pixels)
    if missing <= 0:
        return pixels
    return [*pixels, *[TRANSPARENCY_KEY_COLOR] * missing]


def build_frame_surface(
    *, width: int, height: int, pixels: Sequence[tuple[int, ...]]
) -> pygame.Surface:
    """Build a frame's drawable surface from its RGB or RGBA pixels.

    Only alpha 0 hides a pixel (see pixel_utils.is_color_transparent); an RGB pixel is
    opaque, magenta too.

    A frame with translucent pixels (alpha 1-254) gives a per-pixel alpha surface that
    keeps each pixel's alpha, its transparent pixels the key at alpha 0. Any other frame
    gives a plain surface with a colorkey, in one 32-bit RGB format whatever the display's
    (``OPAQUE_FRAME_MASKS``: a faded blit then draws the same pixels on every driver,
    BUGS.md #254): it blits faster than per-pixel alpha, and its keyed pixels are never
    written, whatever the destination's alpha (a per-pixel alpha source over a destination
    pixel of alpha 0 copies its color instead of blending, as on a display with an alpha
    channel). The colorkey is magenta unless the frame draws opaque magenta, then the first
    color the frame does not draw (``colorkey_for``). Pixels past width * height are
    ignored; a frame given fewer keeps the new surface's own pixels past them (transparent
    black, or black).

    The frame is written in one array write, never pixel by pixel (sprite clean-up Task 5b,
    measured in tests/benchmarks/test_sprite_frame_benchmarks.py).

    Returns:
        pygame.Surface: The result.

    """
    pixel_count = width * height
    pixels_to_draw = pixels[:pixel_count]
    # One RGBA row per distinct color, and each pixel's row: a frame's pixels share one
    # tuple per color, so this is one dictionary lookup per pixel
    color_rows: dict[tuple[int, ...], int] = {}
    pixel_rows = [color_rows.setdefault(pixel, len(color_rows)) for pixel in pixels_to_draw]
    palette = np.array(
        [_rgba_of(pixel=color) for color in color_rows] or [(0, 0, 0, 0)], dtype=np.uint8
    )
    drawn = palette[np.array(pixel_rows, dtype=np.intp)]
    alphas = drawn[:, 3]
    transparent = alphas == 0
    has_translucent_pixels = bool(np.any((alphas > 0) & (alphas < MAX_COLOR_CHANNEL_VALUE)))
    if has_translucent_pixels:
        surface = pygame.Surface((width, height), pygame.SRCALPHA)
        drawn[transparent] = TRANSPARENCY_KEY_COLOR
    else:
        surface = opaque_surface(width, height)
        # The palette holds each drawn color once: its visible rows are the frame's colors
        colorkey = colorkey_for(visible=palette[palette[:, 3] != 0, :3])
        surface.set_colorkey(colorkey)
        drawn[transparent, :3] = colorkey
    if pixel_count == 0:
        return surface
    _write_rgba_rows(surface=surface, width=width, rgba=drawn)
    return surface
