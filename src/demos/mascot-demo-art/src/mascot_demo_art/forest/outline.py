"""The outline color of a lit forest piece: the NES color nearest its base, a little darker.

A lit piece is stored flat (the design's 5.6): its base color, and an outline close to it so its
silhouette reads without baking in a light direction. The outline is chosen by one rule, never by
hand: among the NES palette's colors (as the engine lists them, ``glitchygames/color/resources/
nes.palette``) darker than the base (a lower CIELAB lightness, L*) and at least
``OUTLINE_LEAST_DISTANCE`` from it by CIELAB distance (Delta E 1976), the nearest; it must be
within ``OUTLINE_MOST_DISTANCE``. So a green base gets the next green down, and a gray the next
gray the palette has, even where that is a long step (the palette has no gray between
(188, 188, 188) and (124, 124, 124)). The floor keeps an outline visible: (124, 124, 124)'s
nearest darker color, (120, 120, 120), is 1.6 away, too close to see, so the rule skips it.

CIELAB from sRGB with the D65 white point, as in IEC 61966-2-1 (sRGB) and CIE 15 (CIELAB):
https://en.wikipedia.org/wiki/SRGB and https://en.wikipedia.org/wiki/CIELAB_color_space. The
sRGB transfer curve is the engine's own (``glitchygames.lighting.color.srgb_to_linear``), the one
every lighting stage uses, so the outline rule and the light agree on what linear light is.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Final

import numpy as np

from glitchygames.color.palette import NES, ColorPalette
from glitchygames.lighting.color import srgb_to_linear

if TYPE_CHECKING:
    from mascot_demo_art.forest.pieces import RGB

type Lab = tuple[float, float, float]

# An outline is at least this far from its base (closer is too close to see: about 2.3 is just
# noticeable) and at most this far (further is a different material: the stones' gray step, 24.2,
# is the longest a flat piece takes; the round-0 roots' 43 was too far)
OUTLINE_LEAST_DISTANCE: Final = 5.0
OUTLINE_MOST_DISTANCE: Final = 26.0
# The NES master palette's size: the engine's list holds fewer (55), so the rest answer None
NES_PALETTE_SIZE: Final = 64
CHANNEL_MAXIMUM: Final = 255
# Linear sRGB to CIE XYZ (D65), one row per X, Y, Z
SRGB_TO_XYZ: Final = (
    (0.4124, 0.3576, 0.1805),
    (0.2126, 0.7152, 0.0722),
    (0.0193, 0.1192, 0.9505),
)
# The D65 white point's X and Z (its Y is 1)
WHITE_X: Final = 0.95047
WHITE_Z: Final = 1.08883
# CIELAB's f(t): a cube root above (6/29)^3, linear below
LAB_EPSILON: Final = (6 / 29) ** 3
LAB_LINEAR_SLOPE: Final = 1 / (3 * (6 / 29) ** 2)
LAB_LINEAR_OFFSET: Final = 4 / 29


def nes_palette_colors() -> tuple[RGB, ...]:
    """Return the NES palette's colors as the engine lists them, without repeats.

    Returns:
        The colors, sorted.

    """
    palette = ColorPalette(colors=None, filename=NES)
    # get_color answers None past the engine's last entry
    listed = [palette.get_color(palette_index=index) for index in range(NES_PALETTE_SIZE)]
    colors: set[RGB] = set()
    for color in listed:
        if color is not None:
            red, green, blue = tuple(color)[:3]
            colors.add((int(red), int(green), int(blue)))
    return tuple(sorted(colors))


def lab_color(*, color: RGB) -> Lab:
    """Return an sRGB color in CIELAB (D65): (L*, a*, b*).

    Args:
        color: (red, green, blue), 0 to 255 each.

    Returns:
        Its L* (0 black to 100 white), a* and b*.

    """
    linear = srgb_to_linear(values=np.array(color, dtype=np.float64) / CHANNEL_MAXIMUM)
    x, y, z = (float(value) for value in np.array(SRGB_TO_XYZ) @ linear)
    f_x = _lab_f(t=x / WHITE_X)
    f_y = _lab_f(t=y)
    f_z = _lab_f(t=z / WHITE_Z)
    return (116 * f_y - 16, 500 * (f_x - f_y), 200 * (f_y - f_z))


def color_distance(*, first: RGB, second: RGB) -> float:
    """Return two colors' CIELAB distance (Delta E 1976).

    Returns:
        The distance (about 2.3 is just noticeable).

    """
    return math.dist(lab_color(color=first), lab_color(color=second))


def outline_color(*, base: RGB) -> RGB:
    """Return a lit piece's outline: the darker NES color nearest its base, but visibly apart.

    Args:
        base: The piece's base color.

    Returns:
        Among the NES colors with a lower L* than the base and at least
        ``OUTLINE_LEAST_DISTANCE`` from it, the nearest by CIELAB distance.

    Raises:
        ValueError: If no NES color is darker than the base (a black base), or none far enough
            to see is within ``OUTLINE_MOST_DISTANCE``.

    """
    lightness = lab_color(color=base)[0]
    darker = [color for color in nes_palette_colors() if lab_color(color=color)[0] < lightness]
    if not darker:
        message = f'{base}: no NES color is darker'
        raise ValueError(message)
    visible = [
        color
        for color in darker
        if color_distance(first=base, second=color) >= OUTLINE_LEAST_DISTANCE
    ]
    nearest = min(visible, key=lambda color: color_distance(first=base, second=color), default=None)
    if nearest is None or color_distance(first=base, second=nearest) > OUTLINE_MOST_DISTANCE:
        message = f'{base}: no darker NES color within {OUTLINE_MOST_DISTANCE} that is visible'
        raise ValueError(message)
    return nearest


def _lab_f(*, t: float) -> float:
    """Return CIELAB's f(t).

    Returns:
        The value.

    """
    if t > LAB_EPSILON:
        return t ** (1 / 3)
    return t * LAB_LINEAR_SLOPE + LAB_LINEAR_OFFSET
