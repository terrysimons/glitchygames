"""Pixel utility functions for sprite animation.

This module contains helper functions for pixel color manipulation, alpha channel
detection, and color map lookups used by the animation system.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterable, Mapping, Sequence

import numpy as np
import pygame

from glitchygames.color import (
    MAGENTA_TRANSPARENCY_KEY,
    MAX_COLOR_CHANNEL_VALUE,
    RGB_COMPONENT_COUNT,
    RGBA_COMPONENT_COUNT,
    TRANSPARENCY_KEY_COLOR,
)

# Constants
PIXEL_ARRAY_SHAPE_DIMENSIONS = 3

# A padded pixel in normalize_pixel_rows' rows: no palette glyph, so it loads as the
# transparency key (TRANSPARENCY_KEY_COLOR). A palette key U+0000 is reported and dropped so it
# can't collide.
PADDING_GLYPH = '\x00'

# Trimmed from the end of every pixel line: trailing spaces, tabs and Windows line endings' \r
PIXEL_LINE_TRAILING_WHITESPACE = ' \t\r'
# Indentation that normalize_pixel_rows removes when every non-blank line shares it
PIXEL_LINE_INDENTATION = ' \t'
# The format's "no pixel here" glyph: it draws transparent and is never reported as missing
TRANSPARENT_SPACE_GLYPH = ' '

# Error message templates
ERR_COLOR_NOT_FOUND = 'Color {} not found in color map. Available colors: {}'
ERR_COLOR_NOT_FOUND_WITH_RGBA = 'Color {} (or RGBA {}) not found in color map. Available colors: {}'


def needs_alpha_channel(pixels: Sequence[tuple[int, ...]]) -> bool:
    """Check if pixel data needs alpha channel support.

    Args:
        pixels: List of pixel tuples (RGB or RGBA)

    Returns:
        True if any pixel has an alpha below 255 (the transparency key, alpha 0, included); an
        RGB pixel is opaque, magenta too

    """
    return any(
        len(pixel) == RGBA_COMPONENT_COUNT and pixel[3] != MAX_COLOR_CHANNEL_VALUE
        for pixel in pixels
    )


def convert_pixels_to_rgb_if_possible(
    pixels: Sequence[tuple[int, ...]],
) -> list[tuple[int, ...]]:
    """Convert RGBA pixels to RGB if all alphas are opaque.

    Args:
        pixels: List of pixel tuples (RGB or RGBA)

    Returns:
        List of RGB tuples, converting RGBA to RGB if all alphas are opaque: one tuple per
        color, shared by every pixel of it (``_one_tuple_per_color``)

    """
    # Check if we need alpha
    if not needs_alpha_channel(pixels):
        # Convert RGBA to RGB (every RGBA pixel is opaque: needs_alpha_channel said so)
        return _one_tuple_per_color(pixels, convert=_without_alpha)
    # Keep as RGBA
    return _one_tuple_per_color(pixels, convert=tuple)


def _without_alpha(pixel: tuple[int, ...]) -> tuple[int, ...]:
    """Return an RGBA pixel as RGB; an RGB pixel as it is.

    Returns:
        The pixel without its alpha.

    """
    if len(pixel) == RGBA_COMPONENT_COUNT:
        r, g, b, _alpha = pixel
        return (r, g, b)
    return tuple(pixel)


def _with_alpha(pixel: tuple[int, ...]) -> tuple[int, ...]:
    """Return an RGB pixel as opaque RGBA; an RGBA pixel as it is.

    Returns:
        The pixel with an alpha.

    """
    if len(pixel) == RGB_COMPONENT_COUNT:
        r, g, b = pixel
        return (r, g, b, MAX_COLOR_CHANNEL_VALUE)
    return tuple(pixel)


def _one_tuple_per_color(
    pixels: Sequence[tuple[int, ...]],
    *,
    convert: Callable[[tuple[int, ...]], tuple[int, ...]],
) -> list[tuple[int, ...]]:
    """Convert each pixel, building one tuple per distinct color that every pixel of it shares.

    A frame's pixels live as long as the frame: a new tuple per pixel cost about 89 bytes each,
    746 MiB for a game's sixteen zombies
    (bugs/2026-11-18-sprite-frames-held-a-tuple-per-pixel.md).

    Returns:
        The converted pixels, in order.

    """
    converted: dict[tuple[int, ...], tuple[int, ...]] = {}
    result: list[tuple[int, ...]] = []
    for pixel in pixels:
        shared = converted.get(pixel)
        if shared is None:
            shared = converted[pixel] = convert(pixel)
        result.append(shared)
    return result


def convert_pixels_to_rgba_if_needed(
    pixels: Sequence[tuple[int, ...]],
) -> list[tuple[int, ...]]:
    """Convert RGB pixels to RGBA if needed for consistency.

    Args:
        pixels: List of pixel tuples (RGB or RGBA)

    Returns:
        List of RGBA tuples, one tuple per color shared by every pixel of it (an RGB color
        becomes opaque RGBA)

    """
    return _one_tuple_per_color(pixels, convert=_with_alpha)


def writes_as_transparency_key(pixel: tuple[int, ...]) -> bool:
    """Whether a save writes a pixel with the transparency key's glyph.

    Only the key itself, magenta at alpha 0 (``TRANSPARENCY_KEY_COLOR``): since sprite format
    version 2 opaque magenta is a color, written with its own glyph (sprite clean-up Task 5b).

    Args:
        pixel: An RGB or RGBA pixel.

    Returns:
        True when the pixel takes the key's glyph.

    """
    return tuple(pixel) == TRANSPARENCY_KEY_COLOR


def is_transparency_key_form(pixel: tuple[int, ...]) -> bool:
    """Whether a pixel is written with the transparency key's glyph by a version 1 save.

    The key is magenta at alpha 0 (``TRANSPARENCY_KEY_COLOR``). Opaque magenta, RGB or alpha 255,
    is written the same way: sprite format version 1 reads opaque magenta as the key on any
    glyph, so it cannot hold a visible magenta (version 2 can, sprite clean-up Task 5b step 3).
    Translucent magenta (alpha 1-254) is a color.

    Args:
        pixel: An RGB or RGBA pixel.

    Returns:
        True for magenta with no alpha, alpha 0 or alpha 255.

    """
    if pixel[:3] != MAGENTA_TRANSPARENCY_KEY:
        return False
    return len(pixel) == RGB_COMPONENT_COUNT or pixel[3] in {0, MAX_COLOR_CHANNEL_VALUE}


def lookup_pixel_char(
    pixel: tuple[int, ...],
    color_map: Mapping[tuple[int, ...], str],
    *,
    map_uses_alpha: bool,
) -> str:
    """Look up the character for a pixel in the color map.

    Handles RGBA/RGB normalization; the key (``writes_as_transparency_key``) takes the key's
    glyph.

    Returns:
        The character mapped to this pixel color.

    Raises:
        KeyError: If the pixel color is not found in the color map.

    """
    if writes_as_transparency_key(pixel):
        return _lookup_magenta_char(color_map)
    if len(pixel) == RGBA_COMPONENT_COUNT:
        return lookup_rgba_pixel_char(pixel, color_map, map_uses_alpha=map_uses_alpha)
    if map_uses_alpha:
        # Try RGBA version first, then fall back to RGB
        lookup_rgba = (pixel[0], pixel[1], pixel[2], 255)
        if lookup_rgba in color_map:
            return color_map[lookup_rgba]
        if pixel in color_map:
            return color_map[pixel]
        raise KeyError(
            ERR_COLOR_NOT_FOUND_WITH_RGBA.format(pixel, lookup_rgba, list(color_map.keys())),
        )
    return lookup_in_map(pixel, color_map)


def lookup_rgba_pixel_char(
    pixel: tuple[int, ...],
    color_map: Mapping[tuple[int, ...], str],
    *,
    map_uses_alpha: bool,
) -> str:
    """Look up the character for an RGBA pixel in the color map.

    Returns:
        The character mapped to this RGBA pixel color.

    Raises:
        KeyError: If the pixel color is not found in the color map.

    """
    r, g, b, a = pixel
    if writes_as_transparency_key(pixel):
        return _lookup_magenta_char(color_map)
    if map_uses_alpha:
        # Map has some RGBA keys (magenta), but may have RGB keys for other colors.
        if a == MAX_COLOR_CHANNEL_VALUE:
            # Try RGB version first
            if (r, g, b) in color_map:
                return color_map[r, g, b]
            if (r, g, b, a) in color_map:
                return color_map[r, g, b, a]
            raise KeyError(
                ERR_COLOR_NOT_FOUND_WITH_RGBA.format(
                    (r, g, b),
                    (r, g, b, a),
                    list(color_map.keys()),
                ),
            )
        # Pixel has transparency, must use RGBA
        return lookup_in_map((r, g, b, a), color_map)
    # Non-alpha map: collapse to RGB for opaque, map transparent to magenta
    if a != MAX_COLOR_CHANNEL_VALUE:
        return _lookup_magenta_char(color_map)
    return lookup_in_map((r, g, b), color_map)


def _lookup_magenta_char(color_map: Mapping[tuple[int, ...], str]) -> str:
    """Look up the transparency key's character: the map's entry for the key itself.

    Since version 2 opaque magenta is a color of its own, so neither it nor RGB magenta stands
    in for the key (the owner, 2026-11-28): a save's map always holds ``TRANSPARENCY_KEY_COLOR``
    (``_build_toml_color_map``), and a map without it is an error, not a visible glyph.

    Returns:
        The character mapped to the key.

    Raises:
        KeyError: If the map has no entry for the key.
    """
    if TRANSPARENCY_KEY_COLOR in color_map:
        return color_map[TRANSPARENCY_KEY_COLOR]
    raise KeyError(
        ERR_COLOR_NOT_FOUND.format(TRANSPARENCY_KEY_COLOR, list(color_map.keys())),
    )


def lookup_in_map(lookup: tuple[int, ...], color_map: Mapping[tuple[int, ...], str]) -> str:
    """Look up a color tuple in the color map.

    Returns:
        The character mapped to this color.

    Raises:
        KeyError: If the color is not found in the color map.

    """
    if lookup not in color_map:
        raise KeyError(
            ERR_COLOR_NOT_FOUND.format(lookup, list(color_map.keys())),
        )
    return color_map[lookup]


def normalize_pixel_for_color_map(
    pixel: tuple[int, ...],
    *,
    needs_alpha: bool,
) -> tuple[int, ...]:
    """Normalize a pixel tuple for use as a color map key.

    The key (``writes_as_transparency_key``) stays ``TRANSPARENCY_KEY_COLOR``.

    Returns:
        Normalized color tuple.

    """
    if writes_as_transparency_key(pixel):
        return TRANSPARENCY_KEY_COLOR
    if len(pixel) == RGBA_COMPONENT_COUNT:
        r, g, b, a = pixel
        if needs_alpha:
            # RGBA mode: every color keeps its alpha (translucent magenta is a color)
            return (r, g, b, a)
        # RGB/indexed mode holds no alpha: an opaque color collapses to RGB, anything else (no
        # sprite in this mode has one: _sprite_uses_per_pixel_alpha) to the key
        if a != MAX_COLOR_CHANNEL_VALUE:
            return TRANSPARENCY_KEY_COLOR
        return (r, g, b)
    return pixel


def extract_pixel_colors(
    pixel_lines: Sequence[str],
    width: int,
    height: int,
    color_map: Mapping[str, tuple[int, ...]],
) -> list[tuple[int, ...]]:
    """Extract pixel colors from pixel lines using the color map.

    The color map is read once per distinct glyph, never once per pixel (the cost follows the
    glyphs). A character outside width x height is the transparency key, and so is a glyph the
    palette lacks (a stray glyph, padding). Every pixel of a color is the palette's own tuple.

    Returns:
        One color per character of the lines, row by row.

    """
    text = ''.join(pixel_lines)
    if not text:
        return []
    codes = glyph_text_codes(text)
    line_lengths = np.fromiter(map(len, pixel_lines), dtype=np.int64, count=len(pixel_lines))
    row_of_pixel = np.repeat(np.arange(len(line_lengths)), line_lengths)
    column_of_pixel = np.arange(len(codes)) - np.repeat(
        np.cumsum(line_lengths) - line_lengths, line_lengths
    )
    inside = (column_of_pixel < width) & (row_of_pixel < height)
    return colors_of_codes(
        codes=np.where(inside, codes, NO_GLYPH_CODE),
        color_of_glyph=lambda glyph: color_map.get(glyph, TRANSPARENCY_KEY_COLOR),
    )


def is_pixel_transparent(
    char: str,
    color_map: Mapping[str, tuple[int, ...]],
) -> bool:
    """Check if a pixel character represents a transparent pixel.

    A pixel is transparent when its color has alpha 0 (the transparency key included), or the
    character has no color map entry (it loads as the key). Semi-transparent pixels (alpha
    1-254) and every RGB color, magenta too, are visible.

    Args:
        char: Single character from the pixel grid.
        color_map: Maps characters to RGB or RGBA color tuples.

    Returns:
        True if the pixel is fully transparent.

    """
    return is_color_transparent(color_map.get(char, TRANSPARENCY_KEY_COLOR))


def is_color_transparent(color: tuple[int, ...]) -> bool:
    """Check if a color tuple represents a transparent pixel.

    Only alpha 0 hides a pixel (sprite clean-up Task 5b): an RGB color is opaque, magenta too.
    is_pixel_transparent applies the same rule to a glyph.

    Args:
        color: RGB or RGBA color tuple.

    Returns:
        True if the color has alpha 0.

    """
    return len(color) == RGBA_COMPONENT_COUNT and color[3] == 0


def compute_bounding_box_from_pixels(
    pixels: Sequence[tuple[int, ...]],
    width: int,
    height: int,
) -> dict[str, int] | None:
    """Compute the smallest bounding box from a flat list of pixel color tuples.

    Works directly on pixel data (RGB/RGBA tuples) without needing a
    color map. Suitable for use in the save pipeline where pixel data
    is already resolved.

    Args:
        pixels: Flat list of color tuples, row-major order.
        width: Frame width in pixels.
        height: Frame height in pixels.

    Returns:
        Dict with offset_x, offset_y, width, height keys, or None if
        the frame is fully transparent.

    """
    expected_pixel_count = width * height
    min_x = float('inf')
    min_y = float('inf')
    max_x = float('-inf')
    max_y = float('-inf')

    for index, color in enumerate(pixels[:expected_pixel_count]):
        if not is_color_transparent(color):
            x = index % width
            y = index // width
            min_x = min(min_x, x)
            min_y = min(min_y, y)
            max_x = max(max_x, x)
            max_y = max(max_y, y)

    if min_x == float('inf'):
        return None

    return {
        'offset_x': int(min_x),
        'offset_y': int(min_y),
        'width': int(max_x - min_x + 1),
        'height': int(max_y - min_y + 1),
    }


def compute_bounding_box(
    pixel_lines: list[str],
    color_map: Mapping[str, tuple[int, ...]],
) -> dict[str, int] | None:
    """Compute the smallest bounding box enclosing all opaque pixels.

    Iterates through the pixel grid and finds the tightest rectangle
    that contains all non-transparent pixels.

    Args:
        pixel_lines: List of pixel row strings from a TOML sprite frame.
        color_map: Maps characters to RGB or RGBA color tuples.

    Returns:
        Dict with offset_x, offset_y, width, height keys matching the
        hitbox TOML format, or None if the frame is fully transparent.

    """
    min_x = float('inf')
    min_y = float('inf')
    max_x = float('-inf')
    max_y = float('-inf')

    for y, row in enumerate(pixel_lines):
        for x, char in enumerate(row):
            if not is_pixel_transparent(char, color_map):
                min_x = min(min_x, x)
                min_y = min(min_y, y)
                max_x = max(max_x, x)
                max_y = max(max_y, y)

    if min_x == float('inf'):
        # Fully transparent frame -- no opaque pixels found
        return None

    return {
        'offset_x': int(min_x),
        'offset_y': int(min_y),
        'width': int(max_x - min_x + 1),
        'height': int(max_y - min_y + 1),
    }


def compute_envelope_bounding_box(
    bounding_boxes: list[dict[str, int]],
) -> dict[str, int] | None:
    """Compute the union envelope of multiple bounding boxes.

    Returns the smallest rectangle that encompasses all provided
    bounding boxes. Useful for computing a sprite-level hitbox
    that covers all animation frames.

    Args:
        bounding_boxes: List of per-frame bounding box dicts, each with
            offset_x, offset_y, width, height keys.

    Returns:
        Union bounding box dict, or None if the input list is empty.

    """
    if not bounding_boxes:
        return None

    envelope_min_x = min(bounding_box['offset_x'] for bounding_box in bounding_boxes)
    envelope_min_y = min(bounding_box['offset_y'] for bounding_box in bounding_boxes)
    envelope_max_x = max(
        bounding_box['offset_x'] + bounding_box['width'] for bounding_box in bounding_boxes
    )
    envelope_max_y = max(
        bounding_box['offset_y'] + bounding_box['height'] for bounding_box in bounding_boxes
    )

    return {
        'offset_x': envelope_min_x,
        'offset_y': envelope_min_y,
        'width': envelope_max_x - envelope_min_x,
        'height': envelope_max_y - envelope_min_y,
    }


def write_rgba_rows(*, surface: pygame.Surface, width: int, rgba: np.ndarray) -> None:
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


# What _glyph_codes marks a pixel no row reaches with (a glyph's code point is never negative)
NO_GLYPH_CODE = -1


def _glyph_codes(*, width: int, height: int, pixel_lines: Sequence[str]) -> np.ndarray:
    """Return each pixel's glyph as a code point, row by row, NO_GLYPH_CODE where no row reaches.

    A row longer than the width, and a row past the height, are ignored; a shorter row leaves
    its last pixels unreached, as the per-pixel loop this replaced did.

    Returns:
        A (height, width) array of code points.

    """
    rows = pixel_lines[:height]
    if len(rows) == height and all(len(row) == width for row in rows):
        # The usual frame is rectangular (normalize_pixel_rows): every glyph in one conversion
        text = ''.join(rows)
        return (
            np
            .frombuffer(text.encode('utf-32-le'), dtype=np.uint32)
            .astype(np.int64)
            .reshape(height, width)
        )
    codes = np.full((height, width), NO_GLYPH_CODE, dtype=np.int64)
    for y, row in enumerate(rows):
        visible = row[:width]
        if visible:
            codes[y, : len(visible)] = np.frombuffer(visible.encode('utf-32-le'), dtype=np.uint32)
    return codes


def glyph_text_codes(text: str) -> np.ndarray:
    """Return each character of the text as a code point, in one conversion.

    Returns:
        A one-dimensional array of code points.

    """
    return np.frombuffer(text.encode('utf-32-le'), dtype=np.uint32).astype(np.int64)


def surface_rgba_pixels(
    *,
    surface: pygame.Surface,
    transparent_pixel: tuple[int, int, int, int] | None = None,
) -> list[tuple[int, int, int, int]]:
    """Read a surface's pixels as (red, green, blue, alpha), row by row, in array reads.

    The one reader of a surface's pixels (``SpriteFrame.get_pixel_data``,
    ``sprite_text.surface_rgba_pixels``): the color and alpha planes are read whole, each
    distinct color becomes its tuple once, and every pixel of a color shares it. A surface with no
    alpha channel reads as fully opaque, and a colorkey is not applied: what ``Surface.get_at``
    answers.

    Args:
        surface: The surface to read.
        transparent_pixel: When given, every pixel of alpha 0 reads as this pixel whatever its
            color (the save-from-surface path's one transparent pixel), decided once per
            distinct color, never per pixel.

    Returns:
        One tuple per pixel, row-major: the first row left to right, then the next.

    """
    # pygame-ce has no surfarray.array4d (BUGS.md #87), so read the color and alpha planes
    # separately; both are indexed [x, y], so each is turned to row-major
    color_planes = pygame.surfarray.array3d(surface)
    alpha_plane = pygame.surfarray.array_alpha(surface)
    rgba = np.ascontiguousarray(
        np.concatenate([color_planes, alpha_plane[:, :, np.newaxis]], axis=2).transpose(1, 0, 2)
    ).reshape(-1, RGBA_COMPONENT_COUNT)
    # Four uint8 channels are one uint32, so finding the distinct colors is one sort
    _, first_index, inverse = np.unique(
        rgba.view(np.uint32).reshape(-1), return_index=True, return_inverse=True
    )
    table = [
        transparent_pixel
        if transparent_pixel is not None and alpha == 0
        else (red, green, blue, alpha)
        for red, green, blue, alpha in rgba[first_index].tolist()
    ]
    return list(map(table.__getitem__, inverse.reshape(-1).tolist()))


def rgba_pixels_of(pixels: Sequence[tuple[int, ...]]) -> list[tuple[int, int, int, int]]:
    """Return each pixel as (red, green, blue, alpha), an RGB pixel fully opaque.

    Each distinct pixel is converted once, and every pixel of a color shares its tuple.

    Args:
        pixels: RGB or RGBA pixels, in any order.

    Returns:
        One RGBA tuple per pixel, in the same order.

    """
    table: dict[tuple[int, ...], tuple[int, int, int, int]] = {}
    for pixel in dict.fromkeys(pixels):
        table[pixel] = (
            (pixel[0], pixel[1], pixel[2], pixel[3])
            if len(pixel) == RGBA_COMPONENT_COUNT
            else (pixel[0], pixel[1], pixel[2], MAX_COLOR_CHANNEL_VALUE)
        )
    return [table[pixel] for pixel in pixels]


def colors_of_codes[ColorT](
    *,
    codes: np.ndarray,
    color_of_glyph: Callable[[str], ColorT],
) -> list[ColorT]:
    """Return a color for each code point, asking for each distinct glyph once.

    Args:
        codes: Glyph code points in any shape (flattened row by row); ``NO_GLYPH_CODE`` is
            the transparency key without asking.
        color_of_glyph: Gives a glyph's color; called once per distinct glyph in the codes.

    Returns:
        The colors, one per code point, sharing one object per glyph.

    """
    distinct_codes, inverse = np.unique(codes.reshape(-1), return_inverse=True)
    table = [
        cast('ColorT', TRANSPARENCY_KEY_COLOR)
        if code == NO_GLYPH_CODE
        else color_of_glyph(chr(code))
        for code in distinct_codes.tolist()
    ]
    return list(map(table.__getitem__, inverse.reshape(-1).tolist()))


def glyph_codes_to_rgba(
    *,
    codes: np.ndarray,
    color_map: Mapping[str, tuple[int, ...]],
    rgba_of_color: Callable[[tuple[int, ...]], tuple[int, ...]],
    unreached: tuple[int, ...],
) -> np.ndarray:
    """Return a frame's pixels as row-major RGBA, built from its glyphs without a loop per pixel.

    The color map is read once per distinct glyph, never once per pixel: each distinct code
    point is looked up, and the colors are taken by index.

    Args:
        codes: Each pixel's glyph as a code point (``_glyph_codes``), in any shape.
        color_map: Glyph to color; a glyph it lacks is the transparency key.
        rgba_of_color: Gives a color as the (red, green, blue, alpha) written for it.
        unreached: What a pixel no row reaches (``NO_GLYPH_CODE``) is written as.

    Returns:
        A (pixel count, 4) uint8 array.

    """
    distinct_codes, inverse = np.unique(codes.reshape(-1), return_inverse=True)
    palette = np.array(
        [
            unreached
            if code == NO_GLYPH_CODE
            else rgba_of_color(color_map.get(chr(code), TRANSPARENCY_KEY_COLOR))
            for code in distinct_codes.tolist()
        ],
        dtype=np.uint8,
    ).reshape(-1, 4)
    return palette[inverse.reshape(-1)]


def frame_pixels_from_rows(
    *,
    rows: Sequence[str],
    width: int,
    height: int,
    color_map: Mapping[str, tuple[int, ...]],
) -> tuple[list[tuple[int, ...]], bool]:
    """Return a frame's pixels and whether it needs alpha, from its rows, without a pixel loop.

    The load's "plan" stage (``AnimatedSprite._frame_plan``): the same colors
    ``extract_pixel_colors`` looks up, in the shape ``convert_pixels_to_rgba_if_needed`` (a pixel
    has an alpha below 255: RGBA) or ``convert_pixels_to_rgb_if_possible`` (every pixel opaque:
    RGB) gives, but the color map is read once per distinct glyph and the decision made once per
    distinct color, so the cost follows the glyphs and not the pixels. Every pixel of a color
    shares one tuple (bugs/2026-11-18-sprite-frames-held-a-tuple-per-pixel.md).

    Args:
        rows: The frame's normalized rows (``normalize_pixel_rows``), one glyph per pixel.
        width: The frame's width.
        height: The frame's height.
        color_map: Glyph to color; a glyph it lacks is the transparency key.

    Returns:
        The row-major pixels, RGBA when the flag is true and RGB otherwise, and the flag: whether
        any pixel has an alpha below 255 (a pixel no row reaches is the transparency key).

    """
    if not width * height:
        return [], False
    distinct_codes, inverse = np.unique(
        _glyph_codes(width=width, height=height, pixel_lines=rows).reshape(-1),
        return_inverse=True,
    )
    colors = [
        TRANSPARENCY_KEY_COLOR
        if code == NO_GLYPH_CODE
        else color_map.get(chr(code), TRANSPARENCY_KEY_COLOR)
        for code in distinct_codes.tolist()
    ]
    needs_alpha = needs_alpha_channel(colors)
    convert = _with_alpha if needs_alpha else _without_alpha
    one_tuple_per_color: dict[tuple[int, ...], tuple[int, ...]] = {}
    table: list[tuple[int, ...]] = []
    for color in colors:
        converted = convert(color)
        table.append(one_tuple_per_color.setdefault(converted, converted))
    return list(map(table.__getitem__, inverse.reshape(-1).tolist())), needs_alpha


def create_alpha_surface(
    width: int,
    height: int,
    pixel_lines: Sequence[str],
    color_map: Mapping[str, tuple[int, ...]],
    *,
    unreached: tuple[int, ...] = TRANSPARENCY_KEY_COLOR,
) -> pygame.Surface:
    """Create a per-pixel alpha surface from TOML pixel data, written in one array write.

    A glyph the palette lacks is transparent; an RGB color is opaque.

    Args:
        width: The surface's width.
        height: The surface's height.
        pixel_lines: The glyph rows.
        color_map: Glyph to color.
        unreached: What a pixel no row reaches is (the transparency key unless a caller says).

    Returns:
        pygame.Surface with SRCALPHA.

    """
    surface = pygame.Surface((width, height), pygame.SRCALPHA)
    surface.fill(unreached)
    if width * height:
        rgba = glyph_codes_to_rgba(
            codes=_glyph_codes(width=width, height=height, pixel_lines=pixel_lines),
            color_map=color_map,
            rgba_of_color=_with_alpha,
            unreached=unreached,
        )
        write_rgba_rows(surface=surface, width=width, rgba=rgba)
    return surface


def create_surface_from_colors(
    *,
    width: int,
    height: int,
    colors: Sequence[Sequence[int]],
) -> pygame.Surface:
    """Create a per-pixel alpha surface from row-major colors, written in one array write.

    A color is (red, green, blue) (opaque) or (red, green, blue, alpha), mixed as they come. The
    colors past width x height are ignored; a pixel they do not reach stays fully transparent
    black, as a new per-pixel alpha surface is (what the ``set_at`` loop this replaced left).

    Args:
        width: The surface's width.
        height: The surface's height.
        colors: The colors, row by row.

    Returns:
        pygame.Surface with SRCALPHA.

    """
    surface = pygame.Surface((width, height), pygame.SRCALPHA)
    wanted = colors[: width * height]
    if not wanted:
        return surface
    try:
        distinct = list(dict.fromkeys(wanted))
    except TypeError:  # colors held as lists: tuples, as a dictionary key needs
        wanted = [tuple(color) for color in wanted]
        distinct = list(dict.fromkeys(wanted))
    # The cost follows the distinct colors, not the pixels: each is made RGBA once, and each pixel
    # is only its color's number
    number_of = {color: number for number, color in enumerate(distinct)}
    numbers = np.fromiter(map(number_of.__getitem__, wanted), dtype=np.intp, count=len(wanted))
    rgba_palette = np.array([_with_alpha(tuple(color)) for color in distinct], dtype=np.uint8)
    write_rgba_rows(surface=surface, width=width, rgba=rgba_palette[numbers])
    return surface


# An opaque frame's surface format, the same on every display: 32-bit RGB, no alpha channel. A
# surface made without one takes the display's, which has an alpha channel on some drivers
# (cocoa) and not on others (dummy): a faded blit (set_alpha) of it then blended through
# different arithmetic, so the same frame drew different pixels per driver (BUGS.md #254), and
# a frame's own image was a different surface per driver too (#253)
OPAQUE_FRAME_DEPTH = 32
OPAQUE_FRAME_MASKS = (0xFF0000, 0x00FF00, 0x0000FF, 0)


def opaque_surface(width: int, height: int) -> pygame.Surface:
    """Return a new opaque frame surface: 32-bit RGB without alpha, whatever the display's.

    Every sprite frame without translucent pixels is made here (the loaders' frame images and
    the drawn images), never in the display's format: none needs a display to exist, and each
    is the same surface on every driver.

    Args:
        width: Its width in pixels.
        height: Its height in pixels.

    Returns:
        The surface, black.

    """
    return pygame.Surface((width, height), 0, OPAQUE_FRAME_DEPTH, OPAQUE_FRAME_MASKS)


def _indexed_rgba(color: tuple[int, ...]) -> tuple[int, ...]:
    """Return a color as an indexed frame writes it: opaque colors as they are, any other magenta.

    Returns:
        The color's red, green and blue, with the alpha the array holds (ignored by the frame).

    """
    if len(color) == RGBA_COMPONENT_COUNT:
        red, green, blue, alpha = color
        if alpha == MAX_COLOR_CHANNEL_VALUE:  # Only keep fully opaque pixels
            return (red, green, blue, MAX_COLOR_CHANNEL_VALUE)
        return (*MAGENTA_TRANSPARENCY_KEY, MAX_COLOR_CHANNEL_VALUE)  # Transparent
    return (*color, MAX_COLOR_CHANNEL_VALUE)


def create_indexed_surface(
    width: int,
    height: int,
    pixel_lines: Sequence[str],
    color_map: Mapping[str, tuple[int, ...]],
) -> pygame.Surface:
    """Create an RGB indexed transparency surface from TOML pixel data, in one array write.

    Only called for a frame whose every pixel is opaque (needs_alpha_channel is false), so no
    pixel is transparent here.

    Returns:
        pygame.Surface: the frame's opaque image.

    """
    surface = opaque_surface(width, height)
    surface.fill(MAGENTA_TRANSPARENCY_KEY)
    if width * height:
        rgba = glyph_codes_to_rgba(
            codes=_glyph_codes(width=width, height=height, pixel_lines=pixel_lines),
            color_map=color_map,
            rgba_of_color=_indexed_rgba,
            unreached=(*MAGENTA_TRANSPARENCY_KEY, MAX_COLOR_CHANNEL_VALUE),
        )
        write_rgba_rows(surface=surface, width=width, rgba=rgba)
    return surface


@dataclass(frozen=True)
class NormalizedPixelRows:
    """A pixel block made rectangular by normalize_pixel_rows.

    Attributes:
        rows: The rows, every one ``width`` glyphs long; padded pixels are PADDING_GLYPH.
        width: The glyphs per row (0 when there are no rows).
        height: The number of rows.
        repairs: What changed, or might have changed, the picture; empty when nothing did.

    """

    rows: tuple[str, ...]
    width: int
    height: int
    repairs: tuple[str, ...]


def normalize_pixel_rows(
    pixels: str,
    palette_glyphs: Collection[str],
    *,
    strict: bool = False,
    label: str = 'pixels',
) -> NormalizedPixelRows:
    """Turn a pixels block into rectangular rows: the one rule every loader uses.

    The rule (docs/specs/2026-10-30-unified-pixel-rows-design.md, "The rule"): split on U+000A;
    trim trailing spaces, tabs and carriage returns from each line; drop blank lines at the top
    and bottom; remove the leading spaces and tabs that every non-blank line shares, character
    for character; then pad every row at the end with transparent pixels (PADDING_GLYPH) to the
    longest. A blank line between rows becomes a transparent row. Nothing is ever cut off.

    Tidying (trimming, outer blank lines, shared indentation) is not reported. Ragged rows,
    blank lines between rows and glyphs missing from the palette are: each is one entry in
    ``repairs``. A row counts as short only if it is shorter than the width even with its
    trimmed trailing whitespace, and a space is never a missing glyph (it is the format's
    transparent pixel).

    Lengths are counted in code points, as Python iterates a str.

    Args:
        pixels: The block's text, as TOML gives it.
        palette_glyphs: The glyphs the sprite's palette defines.
        strict: Raise instead of repairing.
        label: Names the block in strict mode's error (e.g. 'walk frame 0').

    Returns:
        NormalizedPixelRows: The rows, their size and the repairs made.

    Raises:
        ValueError: In strict mode, when the block needed a repair; the message is the label
            followed by every repair.

    """
    raw_lines = pixels.split('\n')
    trimmed_lines = [line.rstrip(PIXEL_LINE_TRAILING_WHITESPACE) for line in raw_lines]

    # Drop blank lines at the top and bottom, keeping each line's untrimmed length
    first = next((index for index, line in enumerate(trimmed_lines) if line), None)
    if first is None:
        return NormalizedPixelRows(rows=(), width=0, height=0, repairs=())
    last = max(index for index, line in enumerate(trimmed_lines) if line)
    lines = trimmed_lines[first : last + 1]
    untrimmed_lengths = [len(line) for line in raw_lines[first : last + 1]]

    prefix_length = _shared_indentation_length([line for line in lines if line])
    rows = [line[prefix_length:] if line else line for line in lines]
    width = max(len(row) for row in rows)

    repairs = _pixel_row_repairs(
        rows,
        short_rows=[
            bool(row) and untrimmed_length - prefix_length < width
            for row, untrimmed_length in zip(rows, untrimmed_lengths, strict=True)
        ],
        palette_glyphs=palette_glyphs,
    )
    if strict and repairs:
        raise ValueError(f'{label}: ' + '; '.join(repairs))

    padded_rows = tuple(row + PADDING_GLYPH * (width - len(row)) for row in rows)
    return NormalizedPixelRows(
        rows=padded_rows, width=width, height=len(padded_rows), repairs=repairs
    )


def _pixel_row_repairs(
    rows: Sequence[str],
    *,
    short_rows: Sequence[bool],
    palette_glyphs: Collection[str],
) -> tuple[str, ...]:
    """Describe what normalize_pixel_rows has to repair in rows (tidied, not yet padded).

    Args:
        rows: The tidied rows; a blank line between rows is ''.
        short_rows: For each row, whether it is short even with its trimmed trailing whitespace.
        palette_glyphs: The glyphs the sprite's palette defines.

    Returns:
        tuple[str, ...]: The repairs, in the order ragged rows, blank lines, missing glyphs.

    """
    width = max(len(row) for row in rows)
    repairs: list[str] = []
    if any(short_rows):
        row_widths = sorted({len(row) for row in rows if row})
        repairs.append(
            f'row widths differ ({", ".join(str(row_width) for row_width in row_widths)}); '
            f'short rows padded with transparent pixels to {width}'
        )
    blank_line_numbers = [str(number) for number, row in enumerate(rows, start=1) if not row]
    if blank_line_numbers:
        repairs.append(
            f'blank line between rows (line {", ".join(blank_line_numbers)}); '
            'drawn as transparent rows'
        )
    known_glyphs = set(palette_glyphs) - {PADDING_GLYPH}
    missing_glyphs = sorted(
        {glyph for row in rows for glyph in row} - known_glyphs - {TRANSPARENT_SPACE_GLYPH}
    )
    if missing_glyphs:
        repairs.append(
            f'glyphs not in the palette: {", ".join(repr(glyph) for glyph in missing_glyphs)}; '
            'drawn transparent'
        )
    return tuple(repairs)


def _common_prefix(lines: Sequence[str]) -> str:
    """Return the longest prefix every line shares, compared character for character.

    The alphabetically first and last lines differ soonest, so their shared prefix is every
    line's: the method of CPython's ``os.path.commonprefix`` (Lib/genericpath.py), which this
    replaces. Python 3.15 deprecates that function for ``os.path.commonpath``, which compares
    path components, not characters.

    Returns:
        str: The shared prefix ('' when lines is empty).

    """
    first, last = min(lines, default=''), max(lines, default='')
    for index, (character, other_character) in enumerate(zip(first, last, strict=False)):
        if character != other_character:
            return first[:index]
    return first


def _shared_indentation_length(lines: Sequence[str]) -> int:
    """Return how many leading spaces and tabs every line shares, character for character.

    Returns:
        int: The length of the shared prefix (0 when lines is empty).

    """
    shared_prefix = _common_prefix(lines)
    return len(shared_prefix) - len(shared_prefix.lstrip(PIXEL_LINE_INDENTATION))


def palette_key_problems(palette_glyphs: Iterable[str]) -> tuple[str, ...]:
    """Report palette keys that can never match a pixel.

    A pixel is one code point, so a key of any other length (e.g. '\u2764\ufe0f', a heart and
    its variation selector) never matches; U+0000 is PADDING_GLYPH, so it is reported too and
    loaders drop it.

    Args:
        palette_glyphs: The palette's keys.

    Returns:
        tuple[str, ...]: One problem naming every bad key (sorted by repr), or nothing.

    """
    bad_keys = sorted(
        repr(glyph) for glyph in palette_glyphs if len(glyph) != 1 or glyph == PADDING_GLYPH
    )
    if not bad_keys:
        return ()
    return (f'palette keys that are not one code point: {", ".join(bad_keys)}',)
