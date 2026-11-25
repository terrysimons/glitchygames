"""The outline color of a lit forest piece: the NES color nearest its base, a little darker.

A lit piece is stored flat (the design's 5.6): its base color, and an outline close to it so its
silhouette reads without baking in a light direction. The outline is chosen by one rule, never by
hand: among the NES palette's colors (as the engine lists them, ``glitchygames/color/resources/
nes.palette``) darker than the base (a lower CIELAB lightness, L*), the one nearest the base by
CIELAB distance (Delta E 1976). So a green base gets the next green down, and a gray the next gray
the palette has, even where that is a long step (the palette has no gray between (188, 188, 188)
and (124, 124, 124)).

CIELAB from sRGB with the D65 white point, as in IEC 61966-2-1 (sRGB) and CIE 15 (CIELAB):
https://en.wikipedia.org/wiki/SRGB and https://en.wikipedia.org/wiki/CIELAB_color_space.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Final

from glitchygames.color.palette import NES, ColorPalette

if TYPE_CHECKING:
    from mascot_demo_art.forest.pieces import RGB

type Lab = tuple[float, float, float]

# The NES master palette's size: the engine's list holds fewer (55), so the rest answer None
NES_PALETTE_SIZE: Final = 64
CHANNEL_MAXIMUM: Final = 255
# sRGB's transfer function (IEC 61966-2-1): below the threshold it is linear
SRGB_LINEAR_THRESHOLD: Final = 0.04045
SRGB_LINEAR_SLOPE: Final = 12.92
SRGB_OFFSET: Final = 0.055
SRGB_EXPONENT: Final = 2.4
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
    linear = [_linear_channel(value=channel / CHANNEL_MAXIMUM) for channel in color]
    x, y, z = (
        sum(weight * value for weight, value in zip(row, linear, strict=True))
        for row in SRGB_TO_XYZ
    )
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
    """Return a lit piece's outline: the darker NES color nearest its base.

    Args:
        base: The piece's base color.

    Returns:
        The NES color with a lower L* than the base nearest to it by CIELAB distance.

    Raises:
        ValueError: If no NES color is darker than the base (a black base).

    """
    lightness = lab_color(color=base)[0]
    darker = [color for color in nes_palette_colors() if lab_color(color=color)[0] < lightness]
    if not darker:
        message = f'{base}: no NES color is darker'
        raise ValueError(message)
    return min(darker, key=lambda color: color_distance(first=base, second=color))


def _linear_channel(*, value: float) -> float:
    """Return an sRGB channel (0 to 1) as linear light.

    Returns:
        The linear value.

    """
    if value <= SRGB_LINEAR_THRESHOLD:
        return value / SRGB_LINEAR_SLOPE
    return ((value + SRGB_OFFSET) / (1 + SRGB_OFFSET)) ** SRGB_EXPONENT


def _lab_f(*, t: float) -> float:
    """Return CIELAB's f(t).

    Returns:
        The value.

    """
    if t > LAB_EPSILON:
        return t ** (1 / 3)
    return t * LAB_LINEAR_SLOPE + LAB_LINEAR_OFFSET
