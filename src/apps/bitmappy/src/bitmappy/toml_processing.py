"""TOML parsing and normalization for the Bitmappy editor.

Also provides shared utility functions for color quantization, glyph mapping,
and TOML generation used by both the file I/O and AI integration modules.
"""

from __future__ import annotations

import copy
import tomllib
from typing import TYPE_CHECKING, Any, cast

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
    upgrade_sprite_document,
    write_sprite_toml,
)

from .constants import (
    COLOR_QUANTIZATION_GROUP_DISTANCE_THRESHOLD,
    LOG,
    MAX_COLORS_FOR_AI_TRAINING,
    MIN_COLOR_FIELD_VALUES_FOR_BLUE,
    MIN_COLOR_FIELD_VALUES_FOR_GREEN,
    TRANSPARENT_GLYPH,
)

if TYPE_CHECKING:
    import logging
    from collections.abc import Sequence


def parse_toml_robustly(content: str, log: logging.Logger | None = None) -> dict[str, Any]:
    """Parse TOML content with graceful handling of duplicate keys and malformed content.

    Args:
        content: TOML content string
        log: Optional logger for warnings

    Returns:
        Parsed TOML data with duplicate keys resolved (last value wins), converted to the current
        sprite format version, the ``[glitchygames]`` header first (a response with no header is
        version 0, as every older sprite file is). A sprite header the engine cannot read
        (another kind, or a version that is not an integer, is below 1 or is newer than this
        engine reads) is a ValueError from ``upgrade_sprite_document``.

    """
    return upgrade_sprite_document(
        document=_parse_toml_with_recovery(content, log), source_name='the TOML content'
    )


def _parse_toml_with_recovery(content: str, log: logging.Logger | None) -> dict[str, Any]:
    """Parse TOML content, recovering from duplicate keys and malformed content (see above).

    Returns:
        The parsed data, header untouched.

    """
    if log is None:
        log = LOG

    try:
        # First try standard TOML parsing
        data = tomllib.loads(content)
        # Fix color format if needed
        return _fix_color_format_in_toml_data(data, log)
    except tomllib.TOMLDecodeError as e:
        # If parsing fails due to duplicate keys, use a more permissive approach
        log.warning('Standard TOML parsing failed: %s', e)
        log.info('Attempting to parse TOML with duplicate key handling...')

        # Use a custom parser that handles duplicates
        data = _parse_toml_permissively(content, log)
        # Fix color format if needed
        return _fix_color_format_in_toml_data(data, log)


def _parse_toml_permissively(content: str, log: logging.Logger) -> dict[str, Any]:
    """Parse TOML content permissively, handling duplicate keys by taking the last value.

    Args:
        content: TOML content string
        log: Logger for warnings

    Returns:
        Parsed TOML data with duplicate keys resolved

    """
    # Deduplicate by tracking the current section and keeping only the last
    # occurrence of each key within that section.
    lines = content.split('\n')
    current_section = ''
    # Maps (section, key) -> line index for last occurrence
    key_positions: dict[tuple[str, str], int] = {}
    duplicate_indices: set[int] = set()

    for line_index, line in enumerate(lines):
        stripped = line.strip()
        if not stripped or stripped.startswith('#'):
            continue

        # Track current section
        if stripped.startswith('[') and stripped.endswith(']'):
            current_section = stripped
            continue

        # Check for key = value pairs
        if '=' in stripped and not stripped.startswith('['):
            key_part = stripped.split('=')[0].strip()
            section_key = (current_section, key_part)

            if section_key in key_positions:
                # Mark the PREVIOUS occurrence for removal (keep last)
                duplicate_indices.add(key_positions[section_key])
                log.warning(
                    'Duplicate key found: %s in %s, keeping last value',
                    key_part,
                    current_section or 'root',
                )

            key_positions[section_key] = line_index

    # Build cleaned content without duplicate lines
    cleaned_lines = [
        line for line_index, line in enumerate(lines) if line_index not in duplicate_indices
    ]
    cleaned_content = '\n'.join(cleaned_lines)

    try:
        return tomllib.loads(cleaned_content)
    except tomllib.TOMLDecodeError as e:
        # If it still fails, try regex-based parsing
        log.warning('Cleaned TOML parsing also failed: %s', e)
        return _parse_toml_with_regex(content, log)


class _RegexParserState:
    """Mutable state for the regex-based TOML parser."""

    def __init__(self, lines: list[str]) -> None:
        self.data: dict[str, Any] = {}
        self.section_path: list[str] = []
        self.array_path: list[str] | None = None
        # True after a section header that could not be placed: its keys are skipped too, so
        # they don't land in the section before it (BUGS.md #177)
        self.skipping_section = False
        self.lines = lines
        self.line_index = 0

    def advance(self) -> tuple[str, int]:
        """Advance to the next line.

        Returns:
            Tuple of (stripped_line, line_number).
        """
        line = self.lines[self.line_index].strip()
        line_num = self.line_index + 1
        self.line_index += 1
        return line, line_num

    def get_target_dict(self) -> dict[str, Any]:
        """Get the dict where the current key-value pair should be stored.

        Returns:
            The target dictionary for the current section.
        """
        if self.array_path:
            last_entry = _get_array_last_entry(self.data, self.array_path)
            sub_path = self.section_path[len(self.array_path) :]
            return _get_nested_dict(last_entry, sub_path)
        return _get_nested_dict(self.data, self.section_path)


def _parse_toml_with_regex(content: str, log: logging.Logger) -> dict[str, Any]:
    """Parse TOML content using regex to handle malformed content.

    Args:
        content: TOML content string
        log: Logger for warnings

    Returns:
        Parsed TOML data
    """
    state = _RegexParserState(content.split('\n'))

    while state.line_index < len(state.lines):
        line, line_num = state.advance()

        if not line or line.startswith('#'):
            continue

        if line.startswith('[[') and line.endswith(']]'):
            _handle_array_of_tables(state, line, line_num, log)
        elif line.startswith('['):
            _handle_section_header(state, line, line_num, log)
        elif '=' in line:
            _handle_key_value(state, line, line_num, log)
        else:
            log.warning('Unrecognized line %s: %s', line_num, line)

    return state.data


def _handle_array_of_tables(
    state: _RegexParserState,
    line: str,
    line_num: int,
    log: logging.Logger,
) -> None:
    """Handle [[array.of.tables]] headers; one that cannot be placed is skipped and logged."""
    array_name = line[2:-2]
    # An unterminated quoted key raises ValueError; a path through a value that is not a table
    # raises TypeError. Either way the header and its keys are skipped (BUGS.md #177)
    try:
        array_path = _parse_section_path(array_name)
        _ensure_array_of_tables(state.data, array_path)
    except (ValueError, TypeError) as e:
        _skip_section(state, line=line, line_num=line_num, log=log, error=e)
        return
    state.skipping_section = False
    state.array_path = array_path
    state.section_path = array_path


def _skip_section(
    state: _RegexParserState,
    *,
    line: str,
    line_num: int,
    log: logging.Logger,
    error: Exception,
) -> None:
    """Skip a section header that cannot be placed, and the keys under it, logging it."""
    log.warning('Skipped section header at line %s: %s - %s', line_num, line, error)
    state.skipping_section = True
    state.array_path = None
    state.section_path = []


def _handle_section_header(
    state: _RegexParserState,
    line: str,
    line_num: int,
    log: logging.Logger,
) -> None:
    """Handle [section] headers, including malformed ones."""
    if line.endswith(']'):
        section_name = line[1:-1]
    else:
        section_name = line[1:]
        log.warning('Malformed section header at line %s: %s', line_num, line)

    # An unterminated quoted key raises ValueError; a path through a value that is not a table
    # (a key reused as a section name) raises TypeError. Either way the header and its keys
    # are skipped (BUGS.md #177)
    try:
        parsed_path = _parse_section_path(section_name)
        _place_section(state, parsed_path)
    except (ValueError, TypeError) as e:
        _skip_section(state, line=line, line_num=line_num, log=log, error=e)
        return
    state.skipping_section = False
    state.section_path = parsed_path


def _place_section(state: _RegexParserState, parsed_path: list[str]) -> None:
    """Create the table a [section] header names, in the open array-of-tables entry if under it.

    A path that runs through a value that is not a table raises TypeError from the lookup.
    """
    if state.array_path and _is_sub_path(state.array_path, parsed_path):
        last_entry = _get_array_last_entry(state.data, state.array_path)
        sub_path = parsed_path[len(state.array_path) :]
        _ensure_nested_dict(last_entry, sub_path)
    else:
        _ensure_nested_dict(state.data, parsed_path)
        state.array_path = None


def _handle_key_value(
    state: _RegexParserState,
    line: str,
    line_num: int,
    log: logging.Logger,
) -> None:
    """Handle key = value pairs, including multi-line triple-quoted strings."""
    # The caller sends only lines holding '=', so the split always gives a key and a value
    key, value = line.split('=', 1)
    key = key.strip()
    value = _strip_inline_comment(value.strip())

    # Handle multi-line triple-quoted strings
    if value == '"""' or (value.startswith('"""') and not value.endswith('"""')):
        value = _read_multiline_string(state, value)
        parsed_value: str | bool | int | float | list[Any] = value
    else:
        parsed_value = _parse_toml_value(value)

    # Checked after reading the value, so a multi-line string's lines are consumed with it
    if state.skipping_section:
        log.warning('Skipped line %s under a skipped section header: %s', line_num, line)
        return

    # Remove quotes from key
    if key.startswith('"') and key.endswith('"'):
        key = key[1:-1]

    # The current section's path can run into a value that is not a table (a key reused as a
    # section name): that line is skipped
    try:
        state.get_target_dict()[key] = parsed_value
    except (TypeError, KeyError) as e:
        log.warning('Failed to parse line %s: %s - %s', line_num, line, e)


def _read_multiline_string(state: _RegexParserState, first_value: str) -> str:
    """Read a multi-line triple-quoted string from the parser state.

    Returns:
        The concatenated multi-line string content.
    """
    parts = [first_value.removeprefix('"""')]
    while state.line_index < len(state.lines):
        next_line = state.lines[state.line_index]
        state.line_index += 1
        if '"""' in next_line:
            parts.append(next_line[: next_line.index('"""')])
            break
        parts.append(next_line)
    return '\n'.join(parts)


def _is_sub_path(parent: list[str], child: list[str]) -> bool:
    """Check if child path starts with parent path.

    Returns:
        True if child starts with all elements of parent.
    """
    if len(child) <= len(parent):
        return False
    return child[: len(parent)] == parent


def _ensure_array_of_tables(data: dict[str, Any], path: list[str]) -> None:
    """Ensure a path points to a list and append a new dict entry.

    For [[animation.frame]], ensures data['animation'] is a list with
    the last entry having a 'frame' key that is also a list.
    """
    current = data
    for i, key in enumerate(path):
        if i == len(path) - 1:
            # Last key — ensure it's a list and append new dict
            if key not in current:
                current[key] = []
            if isinstance(current[key], list):
                current[key].append({})
            else:
                current[key] = [{}]
        else:
            # Intermediate key — navigate into it
            if key not in current:
                current[key] = {}
            current = current[key][-1] if isinstance(current[key], list) else current[key]


def _get_array_last_entry(data: dict[str, Any], path: list[str]) -> dict[str, Any]:
    """Get the last entry in an array-of-tables at the given path.

    Returns:
        The last dict entry in the array at the given path.
    """
    current: dict[str, Any] = data
    for key in path:
        value: Any = current[key]
        current = cast('dict[str, Any]', value[-1] if isinstance(value, list) else value)
    return current


def _strip_inline_comment(value: str) -> str:
    """Strip an inline comment from a TOML value string.

    Preserves '#' characters inside quoted strings.

    Args:
        value: The raw value string (may include trailing comment).

    Returns:
        The value with any inline comment removed.
    """
    if value.startswith('"'):
        # Find the closing quote, then check for comment after it
        close_quote = value.find('"', 1)
        if close_quote >= 0:
            after_quote = value[close_quote + 1 :]
            comment_index = after_quote.find('#')
            if comment_index >= 0:
                return value[: close_quote + 1].strip()
        return value
    # Unquoted value — strip at first '#'
    comment_index = value.find('#')
    if comment_index >= 0:
        return value[:comment_index].strip()
    return value


def _parse_section_path(section_name: str) -> list[str]:
    """Parse a dotted TOML section name into path components.

    Handles quoted keys like 'colors."."' -> ['colors', '.'].

    Args:
        section_name: The section name string (e.g., 'colors."."').

    Returns:
        List of path components with quotes stripped.
    """
    parts: list[str] = []
    remaining = section_name.strip()
    while remaining:
        if remaining.startswith('"'):
            # Quoted key — find closing quote
            end_quote = remaining.index('"', 1)
            parts.append(remaining[1:end_quote])
            remaining = remaining[end_quote + 1 :]
            remaining = remaining.removeprefix('.')
        else:
            # Unquoted key — split on dot
            dot_index = remaining.find('.')
            if dot_index >= 0:
                parts.append(remaining[:dot_index])
                remaining = remaining[dot_index + 1 :]
            else:
                parts.append(remaining)
                remaining = ''
    return parts


def _ensure_nested_dict(data: dict[str, Any], path: list[str]) -> None:
    """Ensure a nested dict structure exists for the given path.

    Args:
        data: Root dictionary.
        path: List of keys to create nested dicts for.
    """
    current = data
    for key in path:
        if key not in current:
            current[key] = {}
        current = current[key]


def _get_nested_dict(data: dict[str, Any], path: list[str]) -> dict[str, Any]:
    """Get the nested dict at the given path, or root if path is empty.

    Args:
        data: Root dictionary.
        path: List of keys to traverse.

    Returns:
        The nested dict at the path location.
    """
    current = data
    for key in path:
        current = current[key]
    return current


def _parse_toml_value(value: str) -> str | bool | int | float | list[Any]:  # ruff: ignore[too-many-return-statements]
    """Parse a TOML value string into Python object.

    Args:
        value: Value string from TOML

    Returns:
        Parsed Python value

    """
    value = value.strip()

    # Handle triple-quoted strings (must check before single quotes)
    if value.startswith('"""') and value.endswith('"""'):
        return value[3:-3]

    # Handle quoted strings
    if value.startswith('"') and value.endswith('"'):
        return value[1:-1]

    # Handle boolean values
    if value.lower() in {'true', 'false'}:
        return value.lower() == 'true'

    # Handle numeric values
    try:
        if '.' in value:
            return float(value)
        return int(value)
    except ValueError:
        pass

    # Handle arrays (comma-separated values)
    if ',' in value:
        return [_parse_toml_value(item.strip()) for item in value.split(',')]

    # Return as string if nothing else matches
    return value


def _fix_comma_separated_color_field(
    field_name: str,
    field_value: str,
    fixed_color: dict[str, Any],
    color_key: str,
    log: logging.Logger,
) -> None:
    """Parse a comma-separated color field value and populate the fixed_color dict.

    Args:
        field_name: The color field name ("red", "green", or "blue").
        field_value: The comma-separated string value.
        fixed_color: Dictionary to populate with parsed values.
        color_key: The color key name (for logging).
        log: Logger for warnings.

    """
    try:
        values = [int(value.strip()) for value in field_value.split(',')]
    except ValueError as e:
        log.warning(
            "Failed to parse comma-separated color value '%s' for '%s': %s",
            field_value,
            color_key,
            e,
        )
        fixed_color[field_name] = field_value
        return

    # Each index is read only after its length check, so none can be out of range
    if field_name == 'red' and len(values) >= 1:
        fixed_color['red'] = values[0]
        if len(values) >= MIN_COLOR_FIELD_VALUES_FOR_GREEN:
            fixed_color['green'] = values[1]
        if len(values) >= MIN_COLOR_FIELD_VALUES_FOR_BLUE:
            fixed_color['blue'] = values[2]
        log.warning(
            "Fixed comma-separated color format for '%s': %s -> separate fields",
            color_key,
            field_value,
        )
    elif field_name == 'green' and len(values) >= 1:
        fixed_color['green'] = values[0]
    elif field_name == 'blue' and len(values) >= 1:
        fixed_color['blue'] = values[0]


def _fix_list_color_field(
    field_name: str,
    field_value: list[Any],
    fixed_color: dict[str, Any],
    color_key: str,
    log: logging.Logger,
) -> None:
    """Fix a color field that was parsed as a list (e.g., [255, 0, 0] from regex parser).

    Args:
        field_name: The color field name ("red", "green", or "blue").
        field_value: The list of parsed values.
        fixed_color: Dictionary to populate with parsed values.
        color_key: The color key name (for logging).
        log: Logger for warnings.
    """
    values = [int(value) for value in field_value if isinstance(value, int | float)]

    if field_name == 'red' and len(values) >= 1:
        fixed_color['red'] = values[0]
        if len(values) >= MIN_COLOR_FIELD_VALUES_FOR_GREEN:
            fixed_color['green'] = values[1]
        if len(values) >= MIN_COLOR_FIELD_VALUES_FOR_BLUE:
            fixed_color['blue'] = values[2]
        log.warning(
            "Fixed list color format for '%s': %s -> separate fields",
            color_key,
            field_value,
        )
    elif field_name == 'green' and len(values) >= 1:
        fixed_color['green'] = values[0]
    elif field_name == 'blue' and len(values) >= 1:
        fixed_color['blue'] = values[0]


def _fix_color_entry(
    color_data: dict[str, Any],
    color_key: str,
    log: logging.Logger,
) -> dict[str, Any]:
    """Fix a single color entry's format, handling comma-separated values.

    Args:
        color_data: Dictionary of color fields for one color entry.
        color_key: The color key name (for logging).
        log: Logger for warnings.

    Returns:
        Fixed color entry dictionary.

    """
    fixed_color: dict[str, Any] = {}
    for field_name in ['red', 'green', 'blue']:
        if field_name not in color_data:
            continue
        field_value = color_data[field_name]
        if isinstance(field_value, list):
            # Handle list values from regex parser (e.g., [255, 0, 0])
            _fix_list_color_field(
                field_name,
                cast('list[Any]', field_value),
                fixed_color,
                color_key,
                log,
            )
        elif isinstance(field_value, str) and ',' in field_value:
            _fix_comma_separated_color_field(field_name, field_value, fixed_color, color_key, log)
        else:
            fixed_color[field_name] = field_value
    return fixed_color


def _fix_color_format_in_toml_data(data: dict[str, Any], log: logging.Logger) -> dict[str, Any]:
    """Fix incorrect color format in TOML data.

    Converts comma-separated values to separate fields.

    Args:
        data: Parsed TOML data
        log: Logger for warnings

    Returns:
        Fixed TOML data with proper color format

    """
    if 'colors' not in data:
        return data

    fixed_colors = {}
    for color_key, color_data in data['colors'].items():
        if isinstance(color_data, dict):
            fixed_colors[color_key] = _fix_color_entry(color_data, color_key, log)  # type: ignore[arg-type]
        else:
            fixed_colors[color_key] = color_data

    data['colors'] = fixed_colors
    return data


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
