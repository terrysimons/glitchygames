"""TOML parsing and normalization for the Bitmappy editor.

Also provides shared utility functions for color quantization, glyph mapping,
and TOML generation used by both the file I/O and AI integration modules.
"""

from __future__ import annotations

import copy
from typing import TYPE_CHECKING, Any

from glitchygames.color import (
    MAX_COLOR_CHANNEL_VALUE,
    RGB_COMPONENT_COUNT,
    TRANSPARENCY_KEY_COLOR,
)
from glitchygames.file_header import HEADER_TABLE, make_header
from glitchygames.sprites import CORE_GLYPH_COUNT, sprite_glyphs
from glitchygames.sprites.sprite_text import sprite_from_text, sprite_to_text
from glitchygames.sprites.sprite_toml import (
    CURRENT_SPRITE_FORMAT_VERSION,
    SPRITE_FILE_KIND,
    write_sprite_toml,
)

from .constants import (
    COLOR_QUANTIZATION_GROUP_DISTANCE_THRESHOLD,
    LOG,
    MAX_COLORS_FOR_AI_TRAINING,
    TRANSPARENT_GLYPH,
)

if TYPE_CHECKING:
    import logging
    from collections.abc import Sequence


def _normalize_escaped_newlines(text: str) -> str:
    r"""Convert escaped newline sequences to actual newlines.

    Handles both \\\\n (double escaped) and \\n (single escaped).

    Args:
        text: String potentially containing escaped newlines.

    Returns:
        String with actual newline characters.

    """
    return text.replace('\\\\n', '\n').replace('\\n', '\n')


def _normalize_animation_pixels(animation_list: list[Any]) -> None:
    """Normalize pixel strings in animation frame data in-place.

    Args:
        animation_list: List of animation dictionaries with frame data.

    """
    for animation in animation_list:
        if not isinstance(animation, dict) or 'frame' not in animation:
            continue
        for frame in animation['frame']:  # type: ignore[index]
            if isinstance(frame, dict) and 'pixels' in frame and isinstance(frame['pixels'], str):
                frame['pixels'] = _normalize_escaped_newlines(frame['pixels'])


def normalize_toml_data(config_data: dict[str, Any]) -> dict[str, Any]:
    """Normalize TOML data by converting triple-quoted strings to proper format.

    Args:
        config_data: Raw TOML data loaded from file

    Returns:
        Normalized TOML data with proper string formatting

    """
    # Malformed data (a sprite or animation that is not a table) is returned as it came. A deep
    # copy: a shallow one shared the nested sprite and animation tables, so normalizing changed
    # the caller's data, and an error part way left it half-normalized (BUGS.md #177)
    try:
        normalized_data = copy.deepcopy(config_data)
        _normalize_pixel_strings(normalized_data)
    except (AttributeError, KeyError, TypeError) as e:
        LOG.warning(f'Error normalizing TOML data: {e}')
        return config_data
    return normalized_data


def _normalize_pixel_strings(config_data: dict[str, Any]) -> None:
    """Normalize the escaped newlines in the sprite's and the animation frames' pixels in place.

    Args:
        config_data: TOML data whose pixel strings are normalized.

    """
    # Handle sprite pixels
    if 'sprite' in config_data and 'pixels' in config_data['sprite']:
        pixels = config_data['sprite']['pixels']
        if isinstance(pixels, str):
            config_data['sprite']['pixels'] = _normalize_escaped_newlines(pixels)

    # Handle animation frame pixels
    if 'animation' in config_data:
        _normalize_animation_pixels(config_data['animation'])


# ──────────────────────────────────────────────────────────────────────────────
# Shared path from pixel colors to sprite text, for the PNG import (file_io.py) and the AI
# frame writer (ai_manager.py). Colors are (red, green, blue, alpha): only alpha 0 hides (sprite
# format version 2), so every alpha-0 pixel is the transparency key and every other pixel keeps
# its color and alpha; opaque magenta is a visible color like any other.
# ──────────────────────────────────────────────────────────────────────────────

type SpriteColor = tuple[int, int, int, int]


def sprite_color(pixel: Sequence[int]) -> SpriteColor:
    """Return a pixel's color as the sprite draws it: alpha 255 when missing, alpha 0 the key.

    Args:
        pixel: An RGB or RGBA pixel.

    Returns:
        The (red, green, blue, alpha) color; ``TRANSPARENCY_KEY_COLOR`` for any alpha-0 pixel.

    """
    red, green, blue = (int(channel) for channel in pixel[:RGB_COMPONENT_COUNT])
    alpha = int(pixel[RGB_COMPONENT_COUNT]) if len(pixel) > RGB_COMPONENT_COUNT else 255
    if alpha == 0:
        return TRANSPARENCY_KEY_COLOR
    return (red, green, blue, alpha)


def color_distance(color_1: Sequence[int], color_2: Sequence[int]) -> float:
    """Calculate the squared Euclidean distance between two colors of the same length.

    Args:
        color_1: First color tuple.
        color_2: Second color tuple.

    Returns:
        Squared Euclidean distance as a float.

    """
    return sum((int(a) - int(b)) ** 2 for a, b in zip(color_1, color_2, strict=True))


def quantize_colors_if_needed(
    unique_colors: set[SpriteColor],
    *,
    max_colors: int = 1000,
    log: logging.Logger | None = None,
) -> set[SpriteColor]:
    """Quantize colors if there are too many for the palette.

    The transparency key, when present, is never merged with another color: it keeps its own
    slot, so ``max_colors`` counts it.

    Args:
        unique_colors: Set of unique (red, green, blue, alpha) colors.
        max_colors: Maximum number of colors allowed, the key included.
        log: Optional logger.

    Returns:
        Possibly reduced set of unique colors.

    Raises:
        ValueError: When colors must be quantized but ``max_colors`` leaves no slot for them
            (all of it reserved for transparency); grouping would have no group to join.

    """
    if log is None:
        log = LOG

    if len(unique_colors) <= max_colors:
        return unique_colors

    has_transparency = TRANSPARENCY_KEY_COLOR in unique_colors
    reserved_for_transparency = 1 if has_transparency else 0
    available_colors = max_colors - reserved_for_transparency

    # With no slot, the first color would join a group that does not exist (BUGS.md #109)
    if available_colors < 1:
        message = (
            f'max_colors={max_colors} leaves no palette slot for colors'
            f' ({reserved_for_transparency} reserved for transparency)'
        )
        raise ValueError(message)

    log.info('Too many colors detected, using color quantization...')
    color_groups: dict[SpriteColor, list[SpriteColor]] = {}
    for color in sorted(unique_colors - {TRANSPARENCY_KEY_COLOR}):
        closest_group = None
        min_distance = float('inf')

        for group_color in color_groups:
            distance = color_distance(color, group_color)
            if distance < min_distance:
                min_distance = distance
                closest_group = group_color

        # If no close group exists and we have space, create new group
        if closest_group is None or min_distance > COLOR_QUANTIZATION_GROUP_DISTANCE_THRESHOLD:
            if len(color_groups) < available_colors:
                color_groups[color] = [color]
            else:
                # Add to closest existing group
                color_groups[closest_group].append(color)  # type: ignore[index] # ty: ignore[invalid-argument-type]
        else:
            color_groups[closest_group].append(color)

    result = set(color_groups)
    if has_transparency:
        result.add(TRANSPARENCY_KEY_COLOR)
    log.info('Quantized to %s representative colors', len(result))
    log.info('Available colors: %s, Color groups created: %s', available_colors, len(color_groups))
    return result


def build_color_to_glyph_mapping(
    unique_colors: set[SpriteColor],
    *,
    force_single_char_glyphs: bool = False,
    log: logging.Logger | None = None,
) -> dict[SpriteColor, str]:
    """Build a mapping from colors to glyph characters; the transparency key gets the block.

    Args:
        unique_colors: Set of unique (red, green, blue, alpha) colors.
        force_single_char_glyphs: If True, limit to first 64 single-char glyphs.
        log: Optional logger.

    Returns:
        Dictionary mapping colors to glyph strings.

    """
    if log is None:
        log = LOG

    # The core 64 when forced, else the first 1,000 of the whole list: the image import quantizes
    # to at most 1,000 colors (quantize_colors_if_needed), so each of them gets its own glyph.
    # The block is not in the list: it is only ever the key's
    max_glyphs = CORE_GLYPH_COUNT if force_single_char_glyphs else 1000
    available_glyphs = list(sprite_glyphs()[:max_glyphs])

    color_mapping: dict[SpriteColor, str] = {}
    if TRANSPARENCY_KEY_COLOR in unique_colors:
        color_mapping[TRANSPARENCY_KEY_COLOR] = TRANSPARENT_GLYPH

    other_colors = sorted(unique_colors - {TRANSPARENCY_KEY_COLOR})
    log.info(
        'Mapping colors: %s unique colors to %s available glyphs',
        len(other_colors),
        len(available_glyphs),
    )
    for glyph_index, color in enumerate(other_colors):
        if glyph_index < len(available_glyphs):
            color_mapping[color] = available_glyphs[glyph_index]
        else:
            # Map to the closest color that has a glyph of its own (never the key)
            closest_color = min(
                (mapped for mapped in color_mapping if mapped != TRANSPARENCY_KEY_COLOR),
                key=lambda mapped: color_distance(color, mapped),
            )
            color_mapping[color] = color_mapping[closest_color]

    log.info('Final color mapping: %s colors mapped to glyphs', len(color_mapping))
    return color_mapping


def collect_unique_colors_from_pixels(pixels: Sequence[Sequence[int]]) -> set[SpriteColor]:
    """Return the unique colors of a list of pixels, as ``sprite_color`` reads each.

    Args:
        pixels: List of pixel color tuples (RGB or RGBA).

    Returns:
        Set of unique (red, green, blue, alpha) colors; pixels with fewer than three components
        are skipped.

    """
    return {sprite_color(pixel) for pixel in pixels if len(pixel) >= RGB_COMPONENT_COUNT}


def build_pixel_string_from_pixels(
    pixels: Sequence[Sequence[int]],
    width: int,
    height: int,
    color_to_glyph: dict[SpriteColor, str],
) -> str:
    """Build a glyph pixel string from a flat list of pixel colors.

    Args:
        pixels: List of pixel color tuples (RGB or RGBA), row by row.
        width: Image width in pixels.
        height: Image height in pixels.
        color_to_glyph: Mapping from colors to glyph characters.

    Returns:
        The pixel string with newlines between rows.

    """
    rows: list[str] = []
    for y in range(height):
        row_chars: list[str] = []
        for x in range(width):
            pixel_index = y * width + x
            if pixel_index >= len(pixels):
                # Out of bounds: transparent
                row_chars.append(TRANSPARENT_GLYPH)
                continue
            color = sprite_color(pixels[pixel_index])
            if color not in color_to_glyph:
                # A quantized-away color takes its closest mapped color's glyph
                color = min(color_to_glyph, key=lambda mapped: color_distance(color, mapped))
            row_chars.append(color_to_glyph[color])
        rows.append(''.join(row_chars))

    return '\n'.join(rows)


def color_definitions(color_to_glyph: dict[SpriteColor, str]) -> dict[str, dict[str, int]]:
    """Return the ``[colors]`` tables for a color mapping, the key's always included.

    Past the glyph limit several colors can share a glyph: each glyph's table is written once,
    with the color that owns it (the first in sorted order), or the TOML declares a table twice
    and cannot be parsed (BUGS.md #171). Alpha is written only when it is not 255. The key is
    declared whether or not a pixel uses it, as sprite format version 2 always declares it.

    Args:
        color_to_glyph: Mapping from colors to glyph characters.

    Returns:
        Glyph to its color table.

    """
    definitions: dict[str, dict[str, int]] = {}
    for color in sorted(color_to_glyph):
        glyph = color_to_glyph[color]
        if glyph in definitions:
            continue
        red, green, blue, alpha = color
        definitions[glyph] = {'red': red, 'green': green, 'blue': blue}
        if alpha != MAX_COLOR_CHANNEL_VALUE:
            definitions[glyph]['alpha'] = alpha
    red, green, blue, alpha = TRANSPARENCY_KEY_COLOR
    definitions[TRANSPARENT_GLYPH] = {'red': red, 'green': green, 'blue': blue, 'alpha': alpha}
    return definitions


def sprite_text_from_pixels(  # ruff: ignore[too-many-arguments]
    pixels: Sequence[Sequence[int]],
    *,
    width: int,
    height: int,
    name: str,
    force_single_char_glyphs: bool = False,
    version: int = CURRENT_SPRITE_FORMAT_VERSION,
    log: logging.Logger | None = None,
) -> str:
    """Return the sprite text of a picture's pixels, written by the engine's one writer.

    The one path from pixel colors to a sprite file, for the PNG import and the AI frame writer.
    Colors are quantized to the glyphs available (64 with ``force_single_char_glyphs``, else
    1,000), the key included. The document is written at the current version, so no migration
    reads opaque magenta as the key, then loaded and written back (sprite clean-up Task 5b step
    3), so the text is exactly what the engine writes for that sprite, in ``version``.

    Args:
        pixels: The pixels (RGB or RGBA), row by row.
        width: Picture width in pixels.
        height: Picture height in pixels.
        name: The sprite's name.
        force_single_char_glyphs: If True, limit to the 64 single-character core glyphs.
        version: The sprite format version written.
        log: Optional logger.

    Returns:
        The sprite text.

    Raises:
        ValueError: If the pixels hold no color.

    """
    if log is None:
        log = LOG

    unique_colors = collect_unique_colors_from_pixels(pixels)
    if not unique_colors:
        msg = 'No colors found in the converted sprite'
        raise ValueError(msg)
    max_colors = MAX_COLORS_FOR_AI_TRAINING if force_single_char_glyphs else 1000
    unique_colors = quantize_colors_if_needed(unique_colors, max_colors=max_colors, log=log)
    color_to_glyph = build_color_to_glyph_mapping(
        unique_colors,
        force_single_char_glyphs=force_single_char_glyphs,
        log=log,
    )
    pixel_string = build_pixel_string_from_pixels(pixels, width, height, color_to_glyph)
    written_text = write_sprite_toml(
        data={
            HEADER_TABLE: make_header(
                kind=SPRITE_FILE_KIND,
                version=CURRENT_SPRITE_FORMAT_VERSION,
            ),
            'sprite': {'name': name, 'pixels': f'{pixel_string}\n'},
            'colors': color_definitions(color_to_glyph),
        }
    )
    sprite = sprite_from_text(text=written_text, source_name=name)
    return sprite_to_text(sprite=sprite, version=version)
