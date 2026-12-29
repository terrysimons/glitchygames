"""The editor's per-pixel loops as they were, kept as references for the conservation tests.

Bitmappy's pan (``panning.shift_pixels``), ASCII view (``pixel_ops``) and TOML writer
(``toml_processing``) each looked up, compared or copied one pixel at a time. They now work a
distinct pixel once, or a row by slice; these are the loops they replaced, so the tests can show
the two agree on synthetic pixels and on every repository sprite frame
(bugs/2026-12-28-editor-per-pixel-loops-sweep-two.md).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from bitmappy.constants import TRANSPARENT_GLYPH
from bitmappy.pixel_ops import _rgba_of
from bitmappy.toml_processing import (
    SpriteColor,
    color_distance,
    sprite_color,
)
from glitchygames.color import RGB_COMPONENT_COUNT, TRANSPARENCY_KEY_COLOR
from glitchygames.sprites import glyphs_for_color_count

if TYPE_CHECKING:
    from collections.abc import Sequence

type Pixel = tuple[int, ...]


def shift_pixels_per_pixel(
    *,
    pixels: Sequence[Pixel],
    width: int,
    height: int,
    offset_x: int,
    offset_y: int,
) -> list[Pixel]:
    """Move pixels one at a time, as ``shift_pixels`` did.

    Returns:
        The moved pixel data.

    """
    shifted_pixels: list[Pixel] = []
    for y in range(height):
        source_y = y - offset_y
        for x in range(width):
            source_x = x - offset_x
            if 0 <= source_x < width and 0 <= source_y < height:
                shifted_pixels.append(pixels[source_y * width + source_x])
            else:
                shifted_pixels.append(TRANSPARENCY_KEY_COLOR)
    return shifted_pixels


def color_to_glyph_map_per_pixel(pixels: Sequence[Pixel]) -> dict[Pixel, str]:
    """Map each distinct color to a glyph, converting every pixel, as ``pixel_ops`` did.

    Returns:
        RGBA color to glyph.

    """
    distinct_colors = list(dict.fromkeys(_rgba_of(pixel) for pixel in pixels))
    glyphs = glyphs_for_color_count(len(distinct_colors))
    return dict(zip(distinct_colors, glyphs, strict=True))


def ascii_grid_per_pixel(
    pixels: Sequence[Pixel], width: int, height: int, color_map: dict[Pixel, str]
) -> str:
    """Build the glyph grid one pixel at a time, as ``_build_ascii_grid`` did.

    Returns:
        The grid, a row to a line.

    """
    pixel_lines: list[str] = []
    for y in range(height):
        line: list[str] = []
        for x in range(width):
            index = y * width + x
            if index < len(pixels):
                line.append(color_map.get(_rgba_of(pixels[index]), ' '))
        pixel_lines.append(''.join(line))
    return '\n'.join(pixel_lines)


def unique_colors_per_pixel(pixels: Sequence[Sequence[int]]) -> set[SpriteColor]:
    """Collect the colors one pixel at a time, as ``collect_unique_colors_from_pixels`` did.

    Returns:
        The distinct sprite colors.

    """
    return {sprite_color(pixel) for pixel in pixels if len(pixel) >= RGB_COMPONENT_COUNT}


def pixel_string_per_pixel(
    pixels: Sequence[Sequence[int]],
    width: int,
    height: int,
    color_to_glyph: dict[SpriteColor, str],
) -> str:
    """Write the glyph string one pixel at a time, as ``build_pixel_string_from_pixels`` did.

    Returns:
        The rows joined by newlines.

    """
    rows: list[str] = []
    for y in range(height):
        row_chars: list[str] = []
        for x in range(width):
            pixel_index = y * width + x
            if pixel_index >= len(pixels):
                row_chars.append(TRANSPARENT_GLYPH)
                continue
            color = sprite_color(pixels[pixel_index])
            if color not in color_to_glyph:
                color = min(color_to_glyph, key=lambda mapped: color_distance(color, mapped))
            row_chars.append(color_to_glyph[color])
        rows.append(''.join(row_chars))
    return '\n'.join(rows)
