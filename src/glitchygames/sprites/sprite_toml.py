"""A sprite file's text as data: parsed from TOML text and written back as TOML text.

This module imports only the standard library and tomlkit (no pygame, no engine module) so it can
be lifted into a pygame-free package unchanged. A sprite file is a TOML document;
``parse_sprite_toml`` turns text into that document with the standard library's ``tomllib``, and
``write_sprite_toml`` turns a document into text. The writer has two cases:

- a new file (no ``original_text``): the document in the layout the engine writes, so parsing
  a file in that layout and writing it gives back its text, byte for byte;
- a save over an existing file (``original_text``, the file's text): the file's own text as a
  tomlkit document, changed only where the document differs from it (the owner, 2026-11-25: "We
  should retain comments in our writes"), so comments, blank lines and the file's order survive,
  and an unchanged document saves byte for byte. New pieces (a frame, a color, a key) are
  written in the engine's layout.

tomlkit's own types stay inside the writer: everything parsed or returned is plain Python.
"""

from __future__ import annotations

import datetime as dt
import difflib
import math
import re
import tomllib
from collections.abc import Mapping
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Final, cast

import tomlkit
from tomlkit.container import Container
from tomlkit.items import AoT, Item, Key, Table, Trivia, Whitespace
from tomlkit.toml_document import TOMLDocument

from glitchygames.file_header import HEADER_TABLE, make_header, read_file_header

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

# The format version a sprite file is written in, and the version of a file with no header
# (every sprite file written before versioning). Same names and rules as the sound format
# (glitchygames.audio.assets); the header is read by glitchygames.file_header.
# Bump CURRENT only when a file uses something an older reader cannot read, and register the
# converter from the version it leaves in SPRITE_FORMAT_MIGRATIONS.
# Version 2 (plans/2026-11-25-sprite-cleanup.md, Task 5b): only alpha 0 hides, the key is declared
# as exactly (255, 0, 255, 0) on the block glyph, and [sprite] carries color_budget and
# color_palette (version 1's profile and color_space, renamed). The light-data features join
# version 2 before anything is released (plans/2026-11-24-sprite-light-data.md).
CURRENT_SPRITE_FORMAT_VERSION: Final[int] = 2
LEGACY_SPRITE_FORMAT_VERSION: Final[int] = 0
VERSION_ONE: Final[int] = 1
# The versions a writer writes: only the current one (every save writes the current version)
WRITABLE_SPRITE_FORMAT_VERSIONS: Final = (CURRENT_SPRITE_FORMAT_VERSION,)
# What a refusal of text that is not TOML says after its source's name (the AI retry finds it)
NOT_VALID_TOML: Final[str] = 'is not valid TOML'
# The transparency key's glyph and color (the engine's one definition; animated.py imports it)
TRANSPARENCY_KEY_GLYPH: Final[str] = '\u2588'
# Opaque magenta, the color version 1 reads as the key on any glyph
OPAQUE_MAGENTA_RGB: Final = (255, 0, 255)
OPAQUE_ALPHA: Final = 255
TRANSPARENCY_KEY_ENTRY: Mapping[str, int] = MappingProxyType({
    'red': 255,
    'green': 0,
    'blue': 255,
    'alpha': 0,
})
# A version 2 [sprite] always has both color keys; what an unmarked sprite means (3b)
DEFAULT_COLOR_BUDGET: Final[str] = 'Modern'
DEFAULT_COLOR_PALETTE: Final[str] = '32-bit RGBA'
# The header's kind: a sound file passed as a sprite is refused by it
SPRITE_FILE_KIND: Final[str] = 'sprite'

# The [sprite] key holding a sprite's tags (the engine's glitchygames.sprites.tags.TAGS_KEY;
# a test keeps the two equal, as this module may import only the standard library)
TAGS_KEY = 'tags'

# The keys the engine's loader reads (AnimatedSprite._load_toml and its static loader), by table.
# The loader treats every one as optional, so the writer writes a key when the document has it
# and omits it when it does not, never defaulting: a round trip keeps the parsed sprite exactly.
# Inside these tables the writer refuses any other key rather than dropping it. A top-level table
# the engine does not own (a game's own, such as Drawing Fire's [swatches]) is written back as is.
DOCUMENT_KEYS = frozenset({HEADER_TABLE, 'sprite', 'colors', 'animation', 'transition'})
# color_budget and color_palette are the color keys (version 1's profile and color_space, which
# the version 1 to 2 migration renames; plans/2026-11-25-sprite-cleanup.md, 3b)
SPRITE_KEYS = frozenset({
    'name',
    'description',
    TAGS_KEY,
    'frame_anchor',
    'color_budget',
    'color_palette',
    'pixels',
    'hitbox',
})
# The [sprite] keys whose value is a single-line string, in the order they are written
SPRITE_LINE_STRING_KEYS = ('name', 'frame_anchor', 'color_budget', 'color_palette')
# The values each color key may hold (3b): how many colors one sprite may use, and the colors it
# picks them from. A later palette adds its name here, to the one list.
COLOR_BUDGETS: Final = ('8-bit', '16-bit', '8-bit+', '16-bit+', 'High Color', 'Modern')
COLOR_PALETTES: Final = (
    '32-bit RGBA',
    '24-bit RGB',
    '15-bit RGB',
    '12-bit RGB',
    '9-bit RGB',
    '6-bit RGB',
    'NES palette',
    '1-bit mono',
    '2-bit mono',
    '4-bit mono',
)
HITBOX_KEYS = ('offset_x', 'offset_y', 'width', 'height')
ANIMATION_KEYS = frozenset({'namespace', 'frame_interval', 'loop', 'frame'})
FRAME_KEYS = frozenset({'namespace', 'frame_index', 'frame_interval', 'pixels', 'hitbox'})
COLOR_KEYS = frozenset({'red', 'green', 'blue', 'alpha'})
# What each key of the engine's tables must hold (a bool is never an integer or a number here):
# 'string', 'integer', 'number' or 'boolean'. Keys not listed (tags, hitbox, frame) are checked
# on their own.
SPRITE_VALUE_KINDS: Mapping[str, str] = MappingProxyType({
    'name': 'string',
    'description': 'string',
    'frame_anchor': 'string',
    'color_budget': 'string',
    'color_palette': 'string',
    'pixels': 'string',
})
HITBOX_VALUE_KINDS: Mapping[str, str] = MappingProxyType(dict.fromkeys(HITBOX_KEYS, 'integer'))
COLOR_VALUE_KINDS: Mapping[str, str] = MappingProxyType(
    dict.fromkeys(('red', 'green', 'blue', 'alpha'), 'integer')
)
ANIMATION_VALUE_KINDS: Mapping[str, str] = MappingProxyType({
    'namespace': 'string',
    'frame_interval': 'number',
    'loop': 'boolean',
})
FRAME_VALUE_KINDS: Mapping[str, str] = MappingProxyType({
    'namespace': 'string',
    'frame_index': 'integer',
    'frame_interval': 'number',
    'pixels': 'string',
})
KIND_DESCRIPTIONS: Mapping[str, str] = MappingProxyType({
    'string': 'a string',
    'integer': 'an integer',
    'number': 'a number',
    'boolean': 'true or false',
})

# Characters TOML basic strings must escape with a short escape sequence
# (https://toml.io/en/v1.0.0#string)
TOML_SHORT_ESCAPES = {
    '\\': '\\\\',
    '"': '\\"',
    '\b': '\\b',
    '\t': '\\t',
    '\n': '\\n',
    '\f': '\\f',
    '\r': '\\r',
}
# Code points below this, and DEL, are control characters TOML strings must escape
TOML_FIRST_PRINTABLE_CODE_POINT = 0x20
TOML_DELETE_CODE_POINT = 0x7F
# Bare TOML keys may use only these characters
TOML_BARE_KEY_CHARACTERS = frozenset(
    'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-'
)


def toml_basic_string(value: str) -> str:
    """Quote a string as a TOML basic string, escaping what TOML requires.

    Returns:
        str: The quoted, escaped string: a quote becomes backslash-quote, a backslash
        becomes two backslashes and control characters use their escape sequences.

    """
    escaped_characters: list[str] = []
    for character in value:
        if character in TOML_SHORT_ESCAPES:
            escaped_characters.append(TOML_SHORT_ESCAPES[character])
        elif (
            ord(character) < TOML_FIRST_PRINTABLE_CODE_POINT
            or ord(character) == TOML_DELETE_CODE_POINT
        ):
            escaped_characters.append(f'\\u{ord(character):04X}')
        else:
            escaped_characters.append(character)
    return '"' + ''.join(escaped_characters) + '"'


def toml_pixel_block(pixel_text: str) -> str:
    """Write pixel rows as a TOML multi-line basic string, one row per line.

    Each row is escaped as toml_basic_string escapes (a backslash, a quote and control
    characters), so any glyph survives: unescaped, a row ending in a backslash glyph joins the
    next row (TOML's line-ending backslash), and three quote glyphs end the string. The line
    breaks between rows stay real so the rows stay readable. The text is written exactly as
    given: TOML drops the newline right after the opening quotes, so the string parses back
    equal, with a final line break only if the text had one ('' and 'a' stay '' and 'a').

    Returns:
        str: The rows wrapped in triple quotes, the opening quotes on their own line.

    """
    rows = pixel_text.split('\n')
    # toml_basic_string quotes a row; the quotes are dropped, the escapes kept
    escaped_rows = [toml_basic_string(row)[1:-1] for row in rows]
    return '"""\n' + '\n'.join(escaped_rows) + '"""'


def toml_tags_line(tags: list[str]) -> str:
    """Return the ``tags = [...]`` line a writer puts in ``[sprite]``, or '' for no tags.

    Args:
        tags: The tags (``glitchygames.sprites.tags``: already in their one spelling).

    Returns:
        The line, with its newline, or ''.

    """
    if not tags:
        return ''
    return f'{TAGS_KEY} = [{", ".join(toml_basic_string(tag) for tag in tags)}]\n'


def toml_multiline_basic_string(value: str) -> str:
    """Quote a string as a TOML multi-line basic string (triple quotes), escaping as needed.

    Newlines stay as real line breaks so descriptions stay readable. Backslashes and quotes
    are escaped (so no run of three quotes can end the string early), as are other control
    characters, and a leading newline is written as an escape because TOML drops a newline
    right after the opening quotes.

    Returns:
        str: The value wrapped in triple quotes.

    """
    escaped_characters: list[str] = []
    for position, character in enumerate(value):
        if character == '\n' and position > 0:
            escaped_characters.append(character)
        elif character in TOML_SHORT_ESCAPES:
            escaped_characters.append(TOML_SHORT_ESCAPES[character])
        elif (
            ord(character) < TOML_FIRST_PRINTABLE_CODE_POINT
            or ord(character) == TOML_DELETE_CODE_POINT
        ):
            escaped_characters.append(f'\\u{ord(character):04X}')
        else:
            escaped_characters.append(character)
    return '"""' + ''.join(escaped_characters) + '"""'


def toml_key(key: str) -> str:
    """Return a TOML key: bare when TOML allows it, otherwise a quoted basic string.

    Returns:
        str: The key as written in a TOML file.

    """
    if key and all(character in TOML_BARE_KEY_CHARACTERS for character in key):
        return key
    return toml_basic_string(key)


def toml_scalar(value: object) -> str:
    """Format a string, boolean, integer, float, date, datetime or time as a TOML value.

    Returns:
        str: The value as written in a TOML file.

    Raises:
        TypeError: For any other type (TOML tables and arrays are not supported here).

    """
    if isinstance(value, bool):
        return 'true' if value else 'false'
    if isinstance(value, str):
        return toml_basic_string(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, dt.date | dt.time):
        # A TOML date, datetime or time literal is its ISO 8601 form (https://toml.io/en/v1.0.0)
        return value.isoformat()
    if isinstance(value, float):
        return _toml_float(value)
    msg = f'Cannot write {type(value).__name__} value {value!r} as a TOML scalar'
    raise TypeError(msg)


def frame_tables_in_load_order(frame_tables: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return an animation's ``[[animation.frame]]`` tables in the order the loader uses.

    A table's ``frame_index`` key places it; a table without one counts as its position in the
    file. Ties keep the file's order (the sort is stable), so a file whose indexes match its
    order (what save() writes) loads in file order (BUGS.md #232). The engine's loader and
    ``split_sprite_text`` both order frames with this one function.

    Args:
        frame_tables: The animation's frame tables, in file order.

    Returns:
        The frame tables, sorted.

    """
    positioned_tables = sorted(
        enumerate(frame_tables),
        key=lambda position_and_table: position_and_table[1].get(
            'frame_index', position_and_table[0]
        ),
    )
    return [frame_table for _position, frame_table in positioned_tables]


def _toml_float(value: float) -> str:
    """Format a float as a TOML float, with TOML's spellings of nan and infinity.

    Returns:
        str: The float as written in a TOML file.

    """
    if math.isnan(value):
        return 'nan'
    if math.isinf(value):
        return 'inf' if value > 0 else '-inf'
    return repr(value)


def parse_sprite_toml(*, text: str, source_name: str) -> dict[str, Any]:
    """Parse a sprite file's text into its document.

    Args:
        text: The sprite file's TOML text.
        source_name: What the text came from (a file name, a console), named in the error.

    Returns:
        The parsed document: tables as dicts, ``[[animation]]`` and ``[[transition]]`` as lists,
        keys in the file's order.

    Raises:
        ValueError: If the text is not valid TOML, naming ``source_name``.

    """
    try:
        document = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        msg = f'{source_name} {NOT_VALID_TOML}: {error}'
        raise ValueError(msg) from error
    return upgrade_sprite_document(document=document, source_name=source_name)


def parse_sprite_toml_with_repairs(
    *, text: str, source_name: str
) -> tuple[dict[str, Any], tuple[str, ...], tuple[str, ...]]:
    """Parse a sprite's text as the loader does, repairing what a reply or a hand edit gets wrong.

    Liberal in what we accept, conservative in what we send (plans/2026-11-25-sprite-cleanup.md):
    the loader repairs and reports, the repository's checks read shipped files strictly
    (``parse_sprite_toml``, the schema) and refuse one that needs a repair, and every write is
    clean. The repairs here are the three an AI reply needs most, once in Bitmappy's own parser:

    - a key given twice in one table (``duplicate_key_repairs``): the last is kept;
    - pixels written with escaped newlines between rows (``escaped_newline_repairs``): read as
      row breaks;
    - a color written as one string or list (``color_form_repairs``): split into its fields,
      before the document is upgraded, so a version 1 magenta written that way is still the key.

    Anything else that is not TOML is refused, as ``parse_sprite_toml`` refuses it: a ValueError
    naming ``source_name`` and the parser's error on the text as given
    (``parse_toml_with_repairs``); a header that cannot be read is a ValueError from
    ``upgrade_sprite_document``.

    Args:
        text: The sprite's TOML text.
        source_name: What the text came from, named in the error.

    Returns:
        The parsed document at the current version, the text repairs (duplicate keys, then
        escaped newlines) and the color repairs (each empty when nothing needed repair).

    """
    document, text_repairs = parse_toml_with_repairs(text=text, source_name=source_name)
    unescaped, newline_repairs = escaped_newline_repairs(document=document)
    repaired, palette_repairs = color_form_repairs(document=unescaped)
    upgraded = upgrade_sprite_document(document=repaired, source_name=source_name)
    return upgraded, text_repairs + newline_repairs, palette_repairs


def parse_toml_with_repairs(
    *, text: str, source_name: str
) -> tuple[dict[str, Any], tuple[str, ...]]:
    """Parse TOML text, removing the earlier line of any key given twice.

    The repair is ``duplicate_key_repairs``.

    The text step of ``parse_sprite_toml_with_repairs``, also what the AI path's validation asks
    (``glitchygames.ai.sprite_generator``), so a reply is refused for exactly what the loader
    cannot read.

    Returns:
        The parsed document, as written (no header read), and the duplicate-key repairs.

    Raises:
        ValueError: If the text is not valid TOML even with duplicate keys removed: the parser's
            error on the text as given, naming ``source_name``.

    """
    try:
        return tomllib.loads(text), ()
    except tomllib.TOMLDecodeError as error:
        repaired_text, repairs = duplicate_key_repairs(text=text)
        if repairs:
            try:
                return tomllib.loads(repaired_text), repairs
            except tomllib.TOMLDecodeError:
                pass
        msg = f'{source_name} {NOT_VALID_TOML}: {error}'
        raise ValueError(msg) from error


# A key at the start of a line: bare, quoted or dotted, before its '='
_KEY_LINE = re.compile(
    r"""^\s*(?P<key>(?:[A-Za-z0-9_-]+|"(?:[^"\\]|\\.)*"|'[^']*')"""
    r"""(?:\s*\.\s*(?:[A-Za-z0-9_-]+|"(?:[^"\\]|\\.)*"|'[^']*'))*)\s*="""
)
# A table header, [table] or [[array.of.tables]], with an optional comment after it
_HEADER_LINE = re.compile(r'^\s*(?P<header>\[\[?[^\[\]]+\]\]?)\s*(?:#.*)?$')
_MULTILINE_DELIMITERS: Final = ('"""', "'''")


def _value_span_end(*, lines: Sequence[str], start: int, value: str) -> int:
    """Return the index of the last line a key's value spans from ``lines[start]``.

    A multi-line string runs to the line that closes it; anything else ends on its own line.

    Returns:
        int: The last line's index (``start`` for a one-line value).

    """
    for delimiter in _MULTILINE_DELIMITERS:
        if value.lstrip().startswith(delimiter) and value.count(delimiter) % 2 == 1:
            for index in range(start + 1, len(lines)):
                if delimiter in lines[index]:
                    return index
            return len(lines) - 1
    return start


def duplicate_key_repairs(*, text: str) -> tuple[str, tuple[str, ...]]:
    """Remove every earlier line of a key given twice in one table, keeping the last.

    A table runs from its header to the next; each ``[[array]]`` header starts a table of its
    own, so the same key in two frames is no duplicate. A multi-line string is one value: its
    lines are never read as keys, and an earlier one goes whole.

    Args:
        text: TOML text, possibly with duplicate keys (which ``tomllib`` refuses).

    Returns:
        The text without the earlier duplicates, and one repair per duplicate, naming its table
        (``"[sprite]: 'name' was given twice; kept the last"``).

    """
    lines = text.split('\n')
    removed: set[int] = set()
    repairs: list[str] = []
    table = 'the top level'
    spans_in_table: dict[str, tuple[int, int]] = {}
    index = 0
    while index < len(lines):
        line = lines[index]
        header = _HEADER_LINE.match(line)
        if header:
            table = header.group('header')
            spans_in_table = {}
            index += 1
            continue
        key_line = _KEY_LINE.match(line)
        if not key_line:
            index += 1
            continue
        key = re.sub(r'\s*\.\s*', '.', key_line.group('key'))
        end = _value_span_end(lines=lines, start=index, value=line[key_line.end() :])
        if key in spans_in_table:
            earlier_start, earlier_end = spans_in_table[key]
            removed.update(range(earlier_start, earlier_end + 1))
            repairs.append(f'{table}: {key!r} was given twice; kept the last')
        spans_in_table[key] = (index, end)
        index = end + 1
    kept = [line for line_index, line in enumerate(lines) if line_index not in removed]
    return '\n'.join(kept), tuple(repairs)


_COLOR_CHANNELS: Final = ('red', 'green', 'blue', 'alpha')
# A color written in one field holds at least red, green and blue
_FEWEST_CHANNELS_IN_ONE_FIELD: Final = 3


# Never a glyph (the owner, 2026-11-28; sprite_file_schema rule 6): in pixel text a backslash
# and an 'n' are always an escaped row break
ROW_BREAK_ESCAPE: Final = '\\'
# A row break an AI reply escaped inside a pixel string: escaped twice, then once
_ESCAPED_ROW_BREAKS: Final = ('\\\\n', '\\n')


def _unescaped_rows(pixels: object) -> object:
    """Return pixels with escaped row breaks made newlines; anything else as it came.

    Returns:
        object: The repaired string, or ``pixels`` itself when there is nothing to repair.

    """
    if not isinstance(pixels, str):
        return pixels
    repaired = pixels
    for escaped in _ESCAPED_ROW_BREAKS:
        repaired = repaired.replace(escaped, '\n')
    return repaired


def _table_or_none(value: object) -> Mapping[str, object] | None:
    """Return a parsed table as one, or None for a value of another shape.

    Returns:
        Mapping[str, object] | None: The table, or None.

    """
    return cast('Mapping[str, object]', value) if isinstance(value, Mapping) else None


def escaped_newline_repairs(
    *, document: Mapping[str, Any]
) -> tuple[Mapping[str, Any], tuple[str, ...]]:
    r"""Read escaped newlines in pixel strings as the row breaks they stand for, and say so.

    An AI reply often writes a sprite's rows on one line, ``"ab\ncd"``, or escapes the escape
    (``"ab\\ncd"``): parsed, that is a backslash and an ``n`` between the rows, which no palette
    defines. Both become a newline in ``[sprite]`` pixels and in each frame's. Moved here from
    Bitmappy's own ``normalize_toml_data`` (the owner, 2026-11-28), so every load repairs it and
    reports it. A table or value of the wrong shape is left as it is for the schema to refuse.

    Args:
        document: A parsed document; not changed.

    Returns:
        The repaired document (a new one when anything changed, sharing what did not) and one
        entry per pixel string repaired, naming it by its path.

    """
    repaired = dict(document)
    repairs: list[str] = []
    sprite: object = document.get('sprite')
    if isinstance(sprite, Mapping):
        sprite_table = cast('Mapping[str, object]', sprite)
        pixels = sprite_table.get('pixels')
        unescaped = _unescaped_rows(pixels)
        if unescaped != pixels:
            repaired['sprite'] = {**sprite_table, 'pixels': unescaped}
            repairs.append('sprite.pixels: escaped newlines read as row breaks')
    animations: object = document.get('animation')
    if isinstance(animations, list):
        animation_list = cast('list[object]', animations)
        frame_repairs: list[str] = []
        repaired_animations: list[object] = []
        for animation_index, animation in enumerate(animation_list):
            animation_table = _table_or_none(animation)
            frames: object = None if animation_table is None else animation_table.get('frame')
            if animation_table is None or not isinstance(frames, list):
                repaired_animations.append(animation)
                continue
            repaired_frames: list[object] = []
            for frame_index, frame in enumerate(cast('list[object]', frames)):
                frame_table = _table_or_none(frame)
                pixels = None if frame_table is None else frame_table.get('pixels')
                unescaped = _unescaped_rows(pixels)
                if frame_table is None or unescaped == pixels:
                    repaired_frames.append(frame)
                    continue
                repaired_frames.append({**frame_table, 'pixels': unescaped})
                frame_repairs.append(
                    f'animation[{animation_index}].frame[{frame_index}].pixels: escaped newlines '
                    'read as row breaks'
                )
            repaired_animations.append({**animation_table, 'frame': repaired_frames})
        if frame_repairs:
            repaired['animation'] = repaired_animations
            repairs.extend(frame_repairs)
    if not repairs:
        return document, ()
    return repaired, tuple(repairs)


def _color_numbers(value: object) -> list[int] | None:
    """Read a color field written as a string of numbers or a list of them.

    Returns:
        list[int] | None: The numbers, or None when the value is not that form (an integer
            already, or something that is not numbers).

    """
    if isinstance(value, str):
        parts = [part.strip() for part in value.split(',')]
        if parts and all(part.isdecimal() for part in parts):
            return [int(part) for part in parts]
        return None
    if isinstance(value, list):
        items = cast('list[object]', value)
        if items and all(isinstance(item, int) and not isinstance(item, bool) for item in items):
            return [cast('int', item) for item in items]
    return None


def _repaired_color_entry(
    *, glyph: str, entry: Mapping[str, object]
) -> tuple[dict[str, object], list[str]]:
    """Return one ``[colors]`` entry with each channel an integer field, and its repairs.

    Returns:
        tuple[dict[str, object], list[str]]: The entry and what was repaired.

    """
    repaired = dict(entry)
    repairs: list[str] = []
    for channel in _COLOR_CHANNELS:
        value = entry.get(channel)
        numbers = _color_numbers(value)
        if numbers is None:
            continue
        if len(numbers) == 1:
            repaired[channel] = numbers[0]
            repairs.append(f'colors.{glyph}: {channel} was {value!r}; read as {numbers[0]}')
            continue
        channels = _COLOR_CHANNELS[_COLOR_CHANNELS.index(channel) :][: len(numbers)]
        if (
            channel != 'red'
            or len(numbers) != len(channels)
            or len(numbers) < _FEWEST_CHANNELS_IN_ONE_FIELD
        ):
            continue
        repaired.update(zip(channels, numbers, strict=True))
        named = ', '.join(channels[:-1]) + f' and {channels[-1]}'
        repairs.append(f'colors.{glyph}: {channel} was {value!r}; split into {named}')
    return repaired, repairs


def color_form_repairs(*, document: Mapping[str, Any]) -> tuple[Mapping[str, Any], tuple[str, ...]]:
    """Split each color written as one string or list into its integer fields, and report it.

    An AI reply often writes ``red = "255, 0, 255"`` or ``red = [255, 0, 255]``: the red field
    then holds every channel, in order, and is split into red, green and blue (and alpha, for
    four). A channel holding one number as a string or a one-item list is read as that number.
    Anything else is left as it is, for the schema to refuse by name.

    Args:
        document: A parsed sprite document; not changed.

    Returns:
        The document (a new one when anything changed) and one entry per repair.

    """
    palette = document.get('colors')
    if not isinstance(palette, Mapping):
        return document, ()
    entries = cast('Mapping[str, object]', palette)
    repaired_palette: dict[str, object] = {}
    repairs: list[str] = []
    for glyph, entry in entries.items():
        if isinstance(entry, Mapping):
            repaired_palette[glyph], entry_repairs = _repaired_color_entry(
                glyph=glyph, entry=cast('Mapping[str, object]', entry)
            )
            repairs.extend(entry_repairs)
        else:
            repaired_palette[glyph] = entry
    if not repairs:
        return document, ()
    return {**document, 'colors': repaired_palette}, tuple(repairs)


def _version_zero_to_one(document: dict[str, Any]) -> dict[str, Any]:
    """Convert a version 0 document (no header) to version 1: only the header is added.

    Returns:
        A new document with the same content (the header is stamped by the chain).

    """
    return dict(document)


def upgrade_sprite_document(*, document: Mapping[str, Any], source_name: str) -> dict[str, Any]:
    """Read a parsed sprite document's header and convert it to the current format version.

    A document with no header is version 0, as every sprite file written before versioning is.
    The converters run in order, each from version N to N+1, up to
    ``CURRENT_SPRITE_FORMAT_VERSION``; the result always carries the current header, first.

    Args:
        document: A parsed sprite file; not changed.
        source_name: The file or text, named in an error.

    Returns:
        A new document at the current version, the header first.

    Raises:
        ValueError: (``FileHeaderError``) naming ``source_name``, for a header that is not a
            table, whose kind is not ``sprite``, whose version is not an integer, is below 1 or
            is newer than this engine reads. A gap in ``SPRITE_FORMAT_MIGRATIONS`` is also a
            ValueError.

    """
    version = read_file_header(
        document=document,
        expected_kind=SPRITE_FILE_KIND,
        current_version=CURRENT_SPRITE_FORMAT_VERSION,
        legacy_version=LEGACY_SPRITE_FORMAT_VERSION,
        source_name=source_name,
    )
    upgraded: dict[str, Any] = {
        key: value for key, value in document.items() if key != HEADER_TABLE
    }
    while version < CURRENT_SPRITE_FORMAT_VERSION:
        converter = SPRITE_FORMAT_MIGRATIONS.get(version)
        if converter is None:
            msg = f'{source_name}: no converter from sprite format version {version}'
            raise ValueError(msg)
        upgraded = converter(upgraded)
        version += 1
    return {
        HEADER_TABLE: make_header(kind=SPRITE_FILE_KIND, version=CURRENT_SPRITE_FORMAT_VERSION),
        **upgraded,
    }


def sprite_header_text(*, version: int = CURRENT_SPRITE_FORMAT_VERSION) -> str:
    """Return the ``[glitchygames]`` header the writer starts a sprite file's tables with.

    Args:
        version: The format version written (the current one unless a writer asks for another).

    Returns:
        The header table, with its closing blank line.

    """
    return (
        f'[{HEADER_TABLE}]\nkind = {toml_basic_string(SPRITE_FILE_KIND)}\nversion = {version}\n\n'
    )


def _is_opaque_magenta(*, entry: object) -> bool:
    """Whether a [colors] entry is opaque magenta: version 1 reads it as the key on any glyph.

    Returns:
        True for red 255, green 0, blue 255 with no alpha or alpha 255.

    """
    if not isinstance(entry, Mapping):
        return False
    color = cast('Mapping[str, object]', entry)
    rgb = (color.get('red'), color.get('green'), color.get('blue'))
    return rgb == OPAQUE_MAGENTA_RGB and color.get('alpha', OPAQUE_ALPHA) == OPAQUE_ALPHA


def version_one_to_two(document: Mapping[str, Any]) -> dict[str, Any]:
    """Convert a version 1 document's content to version 2, keeping what every pixel means.

    In version 1 opaque magenta is the transparency key on any glyph; in version 2 only the block
    glyph at exactly (255, 0, 255, 0) is. So every glyph whose entry is opaque magenta (or is
    already the version 2 key) becomes the block in every pixel block, its entry goes, and
    ``[colors."█"]`` is declared as the key, where the first such entry was (at the end when
    there was none, in a ``[colors]`` made for it if need be). A ``[sprite]`` the document lacks
    is not created: a TOML file with none stays without one. A translucent magenta entry and a
    non-key alpha-0 entry stay as they are.
    ``profile`` and ``color_space`` are renamed ``color_budget`` and ``color_palette``, a missing
    one written as ``"Modern"`` and ``"32-bit RGBA"`` (what an unmarked sprite means). It is the
    version 1 to 2 migration (``SPRITE_FORMAT_MIGRATIONS``; sprite clean-up Task 5b step 5).

    Args:
        document: A version 1 document's content (its header, if any, is dropped); not changed.

    Returns:
        A new document with version 2's content, no header (the caller stamps it).

    Raises:
        ValueError: If the block glyph is a color other than the key (it cannot hold both).

    """
    converted: dict[str, Any] = {
        key: value for key, value in document.items() if key != HEADER_TABLE
    }
    raw_colors: object = converted.get('colors', {})
    raw_sprite: object = converted.get('sprite', {})
    if not isinstance(raw_colors, Mapping) or not isinstance(raw_sprite, Mapping):
        # A [colors] or [sprite] that is not a table is left as it is, for the checks to name
        return converted
    colors = cast('Mapping[str, object]', raw_colors)
    key_glyphs = {
        glyph
        for glyph, entry in colors.items()
        if _is_opaque_magenta(entry=entry) or entry == TRANSPARENCY_KEY_ENTRY
    }
    if TRANSPARENCY_KEY_GLYPH in colors and TRANSPARENCY_KEY_GLYPH not in key_glyphs:
        msg = (
            f'colors.{TRANSPARENCY_KEY_GLYPH}: the block glyph is a color here, but version 2 '
            'keeps it for the transparency key; give that color another glyph first'
        )
        raise ValueError(msg)
    new_colors: dict[str, object] = {}
    for glyph, entry in colors.items():
        if glyph in key_glyphs:
            new_colors.setdefault(TRANSPARENCY_KEY_GLYPH, dict(TRANSPARENCY_KEY_ENTRY))
        else:
            new_colors[glyph] = entry
    new_colors.setdefault(TRANSPARENCY_KEY_GLYPH, dict(TRANSPARENCY_KEY_ENTRY))
    converted['colors'] = new_colors
    to_block = str.maketrans(
        dict.fromkeys((glyph for glyph in key_glyphs if len(glyph) == 1), TRANSPARENCY_KEY_GLYPH)
    )
    if 'sprite' in converted:
        sprite = dict(cast('Mapping[str, Any]', raw_sprite))
        if isinstance(sprite.get('pixels'), str):
            sprite['pixels'] = sprite['pixels'].translate(to_block)
        sprite['color_budget'] = sprite.pop('profile', None) or sprite.get(
            'color_budget', DEFAULT_COLOR_BUDGET
        )
        sprite['color_palette'] = sprite.pop('color_space', None) or sprite.get(
            'color_palette', DEFAULT_COLOR_PALETTE
        )
        converted['sprite'] = sprite
    if isinstance(converted.get('animation'), list):
        converted['animation'] = [
            _animation_with_rows_translated(animation=animation, table=to_block)
            for animation in cast('list[object]', converted['animation'])
        ]
    return converted


def _animation_with_rows_translated(*, animation: object, table: dict[int, str]) -> object:
    """Return an ``[[animation]]`` table with every frame's pixel rows translated.

    Returns:
        A new table (an entry that is not a table is returned as it is, for the checks to name).

    """
    if not isinstance(animation, Mapping):
        return animation
    animation_table = dict(cast('Mapping[str, Any]', animation))
    frames = animation_table.get('frame')
    if isinstance(frames, list):
        animation_table['frame'] = [
            _frame_with_rows_translated(frame=frame, table=table)
            for frame in cast('list[object]', frames)
        ]
    return animation_table


def _frame_with_rows_translated(*, frame: object, table: dict[int, str]) -> object:
    """Return an ``[[animation.frame]]`` table with its pixel rows translated.

    Returns:
        A new table (an entry that is not a table, or has no string pixels, as it is).

    """
    if not isinstance(frame, Mapping):
        return frame
    frame_table = dict(cast('Mapping[str, object]', frame))
    pixels = frame_table.get('pixels')
    if isinstance(pixels, str):
        frame_table['pixels'] = pixels.translate(table)
    return frame_table


# Glyphs a color drawn on the block glyph moves to (transparency_key_repairs), in this order
GLYPHS_FOR_A_MOVED_COLOR: Final[str] = (
    'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789@#$%&*+-=?'
)


def _pixel_texts(*, document: Mapping[str, Any]) -> list[str]:
    """Return every pixel block of a document: ``[sprite]``'s and each frame's.

    Returns:
        The blocks that are strings (anything else is left for the checks to name).

    """
    texts: list[str] = []
    sprite: object = document.get('sprite')
    if isinstance(sprite, Mapping):
        pixels = cast('Mapping[str, object]', sprite).get('pixels')
        if isinstance(pixels, str):
            texts.append(pixels)
    animations: object = document.get('animation')
    for animation in cast('list[object]', animations) if isinstance(animations, list) else []:
        if not isinstance(animation, Mapping):
            continue
        frames: object = cast('Mapping[str, object]', animation).get('frame')
        for frame in cast('list[object]', frames) if isinstance(frames, list) else []:
            if isinstance(frame, Mapping):
                pixels = cast('Mapping[str, object]', frame).get('pixels')
                if isinstance(pixels, str):
                    texts.append(pixels)
    return texts


def _with_rows_translated(*, document: Mapping[str, Any], table: dict[int, str]) -> dict[str, Any]:
    """Return the document with ``[sprite]``'s and every frame's pixel rows translated.

    Returns:
        A new document.

    """
    translated = dict(document)
    sprite: object = translated.get('sprite')
    if isinstance(sprite, Mapping):
        translated['sprite'] = _frame_with_rows_translated(
            frame=cast('Mapping[str, object]', sprite), table=table
        )
    if isinstance(translated.get('animation'), list):
        translated['animation'] = [
            _animation_with_rows_translated(animation=animation, table=table)
            for animation in cast('list[object]', translated['animation'])
        ]
    return translated


def _is_meant_as_the_key(*, color: Mapping[str, object]) -> bool:
    """Whether a block-glyph entry was meant as the key: magenta at any alpha, or alpha 0.

    Returns:
        True for red 255, green 0, blue 255 (versions 0 and 1 wrote the key so), or any color at
        alpha 0 (it draws nothing either way).

    """
    rgb = (color.get('red'), color.get('green'), color.get('blue'))
    return rgb == OPAQUE_MAGENTA_RGB or color.get('alpha') == 0


def transparency_key_repairs(
    *, document: Mapping[str, Any]
) -> tuple[dict[str, Any], tuple[str, ...]]:
    """Declare a version 2 document's transparency key where it is missing or wrong, and say so.

    Liberal in what we accept (plans/2026-11-25-sprite-cleanup.md): the loader repairs and
    reports, the repository's checks refuse a shipped file that needs it, and the writer applies
    the same repair silently, so every write is clean. A version 2 sprite declares
    ``[colors."█"]`` as exactly (255, 0, 255, 0). The repairs, for what a reply or a hand edit
    most often gets wrong:

    - no ``[colors."█"]``: the key is declared;
    - the block glyph as magenta at any alpha (versions 0 and 1 wrote the key as opaque magenta),
      or as any color at alpha 0 (it draws nothing either way): it becomes the key;
    - the block glyph as another visible color (it was drawn as a solid block): the color moves
      to the first glyph of ``GLYPHS_FOR_A_MOVED_COLOR`` no color or pixel uses, every pixel
      block follows, and the key is declared, so every pixel draws as written.

    Opaque magenta under another glyph is a color in version 2 and is never touched. A
    ``[colors]`` or block entry that is not a table, or a color with no free glyph to move to, is
    left as it is for ``validate_sprite_file`` to refuse.

    Args:
        document: A version 2 document (as ``parse_sprite_toml`` returns); not changed.

    Returns:
        The repaired document (a new one when anything changed) and one entry per repair.

    """
    colors: object = document.get('colors', {})
    if not isinstance(colors, Mapping):
        return dict(document), ()
    palette = dict(cast('Mapping[str, object]', colors))
    block: object = palette.get(TRANSPARENCY_KEY_GLYPH)
    if block is None:
        palette[TRANSPARENCY_KEY_GLYPH] = dict(TRANSPARENCY_KEY_ENTRY)
        repair = f'no [colors."{TRANSPARENCY_KEY_GLYPH}"]: declared the transparency key'
        return {**document, 'colors': palette}, (repair,)
    if not isinstance(block, Mapping) or block == TRANSPARENCY_KEY_ENTRY:
        return dict(document), ()
    color = cast('Mapping[str, object]', block)
    written = tuple(color[part] for part in ('red', 'green', 'blue', 'alpha') if part in color)
    if _is_meant_as_the_key(color=color):
        palette[TRANSPARENCY_KEY_GLYPH] = dict(TRANSPARENCY_KEY_ENTRY)
        repair = f'colors.{TRANSPARENCY_KEY_GLYPH} was {written}: made it the transparency key'
        return {**document, 'colors': palette}, (repair,)
    used = set(palette).union(*(set(text) for text in _pixel_texts(document=document)))
    free = next((glyph for glyph in GLYPHS_FOR_A_MOVED_COLOR if glyph not in used), None)
    if free is None:
        return dict(document), ()
    moved = {
        (free if glyph == TRANSPARENCY_KEY_GLYPH else glyph): entry
        for glyph, entry in palette.items()
    }
    moved[TRANSPARENCY_KEY_GLYPH] = dict(TRANSPARENCY_KEY_ENTRY)
    repaired = _with_rows_translated(
        document={**document, 'colors': moved}, table={ord(TRANSPARENCY_KEY_GLYPH): free}
    )
    repair = f'colors.{TRANSPARENCY_KEY_GLYPH} was a color {written}; moved it to {free!r}'
    return repaired, (repair,)


# The converter from each version to the next, by the version it starts from. Each is a small,
# pure function of the parsed document (it never changes its argument) that returns the converted
# document; upgrade_sprite_document stamps the new version in the header after each step, so a
# converter changes content only.
SPRITE_FORMAT_MIGRATIONS: Mapping[int, Callable[[dict[str, Any]], dict[str, Any]]] = (
    MappingProxyType({
        LEGACY_SPRITE_FORMAT_VERSION: _version_zero_to_one,
        VERSION_ONE: version_one_to_two,
    })
)


# The error a document that is not one sprite's content raises (SpriteFactory.load_sprite)
INVALID_SPRITE_FILE_ERROR = 'Invalid sprite file'


def analyze_sprite_content(document: Mapping[str, Any]) -> dict[str, bool]:
    """Report which kinds of sprite content a parsed document holds.

    Args:
        document: A parsed sprite file (``parse_sprite_toml``).

    Returns:
        ``has_sprite_pixels`` (non-empty ``[sprite]`` pixels: a static sprite),
        ``has_animation_sections`` and ``has_frame_sections`` (an animated sprite's tables).

    """
    has_sprite_pixels = False
    has_animation_sections = False
    has_frame_sections = False

    # Check for sprite.pixels (ignore empty strings and empty lists)
    if 'sprite' in document and 'pixels' in document['sprite']:
        pixels = document['sprite']['pixels']
        if (isinstance(pixels, str) and pixels.strip()) or (isinstance(pixels, list) and pixels):
            has_sprite_pixels = True

    # Check for animation sections (both keys and arrays of tables)
    if (
        'animation' in document
        or 'animations' in document
        or (isinstance(document.get('animation'), list) and document['animation'])
    ):
        has_animation_sections = True

    # Check for frame sections (both keys and arrays of tables)
    if 'frame' in document or (isinstance(document.get('frame'), list) and document['frame']):
        has_frame_sections = True

    # Check for nested frame sections within animation arrays
    if isinstance(document.get('animation'), list):
        for animation in document['animation']:
            if isinstance(animation, dict) and 'frame' in animation:
                has_frame_sections = True
                break

    return {
        'has_sprite_pixels': has_sprite_pixels,
        'has_animation_sections': has_animation_sections,
        'has_frame_sections': has_frame_sections,
    }


def is_empty_sprite(document: Mapping[str, Any]) -> bool:
    """Whether a parsed document is the empty sprite: what the writer writes for no frames.

    The explicit form only: a ``[sprite]`` table whose ``pixels`` is empty (blank lines at most)
    and no animation tables. A document missing ``pixels`` or ``[sprite]`` is not one, so a
    broken or truncated file is still refused (the owner, 2026-11-25).

    Args:
        document: A parsed sprite file (``parse_sprite_toml``).

    Returns:
        True for the empty sprite.

    """
    sprite = document.get('sprite')
    if not isinstance(sprite, Mapping) or 'pixels' not in sprite:
        return False
    pixels = cast('object', sprite['pixels'])
    if not isinstance(pixels, str) or pixels.strip():
        return False
    content = analyze_sprite_content(document)
    return not (content['has_animation_sections'] or content['has_frame_sections'])


def is_one_sprite(content: Mapping[str, bool]) -> bool:
    """Whether a document's content (``analyze_sprite_content``) is one static or animated sprite.

    Returns:
        False for no sprite content, or for static pixels and animation tables together.

    """
    animated = content['has_animation_sections'] or content['has_frame_sections']
    if not (content['has_sprite_pixels'] or animated):
        return False
    return not (content['has_sprite_pixels'] and animated)


def write_sprite_toml(
    *,
    data: Mapping[str, Any],
    original_text: str | None = None,
    original_name: str = 'the original sprite text',
    version: int = CURRENT_SPRITE_FORMAT_VERSION,
) -> str:
    """Write a sprite document as TOML text: a new file, or a save over an existing file's text.

    **The version written** is always the current one (``version`` may only name it). A document
    whose header declares the current version is written as it is; an older or header-less one is
    upgraded first (``upgrade_sprite_document``: version 1's key moved onto the block glyph at
    alpha 0, ``profile`` and ``color_space`` renamed ``color_budget`` and ``color_palette``).

    **A new file** (no ``original_text``) is written in the engine's layout. The static layout
    is a ``[sprite]`` table with ``pixels``; an animated sprite is ``[sprite]``, then each
    ``[[animation]]`` with its ``[[animation.frame]]`` tables. Then come ``[colors]`` in the
    document's order, each ``[[transition]]`` and any other top-level table (a game's own),
    written as it is. A key the document has is written, one it lacks is left out, so parsing the
    text gives the document back. A key the writer does not know inside the engine's own tables
    (it would be dropped) is refused with a ValueError naming each by its path
    (``sprite.unknown_key``, ``animation[0].frame[1].extra``).

    Every document ``parse_sprite_toml`` accepts is either written so that it parses back equal,
    or refused. Values of the engine's own tables must have the types the loader expects (strings
    for ``name``, ``description``, ``frame_anchor``, ``color_budget``, ``color_palette`` and
    ``pixels``, an array of strings for ``tags``, integers for colors and hitboxes, and so on), and
    ``[[animation]]`` and ``[[transition]]`` must be arrays of tables. Dates, datetimes and times
    anywhere are written as TOML literals.

    **A save over an existing file** (``original_text``: the text the sprite was loaded from)
    starts from that text, read by tomlkit, and changes only what the document changes, so the
    file's comments, blank lines and order survive (the owner, 2026-11-25: "We should retain
    comments in our writes"):

    - an unchanged document gives ``original_text`` back, byte for byte; a file without the
      header (version 0) gains it, as every save writes the current version;
    - a changed value is written in the engine's layout on its line, keeping the key's spelling
      and its inline comment;
    - a removed key or table goes with the comments above it; the comments above whatever
      follows it stay there;
    - a new key goes after the key the engine's layout puts before it, written that way (a
      value of a table before its sub-tables, as TOML needs). A new key where a removed one was
      (a renamed glyph in ``[colors]``) takes the removed key's place and the comments above it;
    - tables stay where the file put them, whatever order the document has;
    - the tables of an array (``[[animation]]``, ``[[animation.frame]]``, ``[[transition]]``)
      are matched to the document's by content, so an added or removed frame leaves every other
      frame's text, and the comments above it, as they were; a changed one is edited in place.
      The comments above an array's first table stay with the array.

    A save never drops a comment silently. A file the edit cannot follow (a table split across
    the file, a dotted key) is refused with SaveOverRefusedError naming the file and what it
    holds, so the person can fix the file or save to a new one; an edit whose text would not
    parse back to the document (a writer bug) is refused the same way. Nothing is written then.

    Args:
        data: The sprite document (as ``parse_sprite_toml`` returns).
        original_text: The text of the file the document is saved over, or None for a new file.
        original_name: The file ``original_text`` came from, named in a refusal.
        version: The format version to write: one of ``WRITABLE_SPRITE_FORMAT_VERSIONS``.

    Returns:
        The TOML text.

    Raises:
        ValueError: If the engine's own tables hold an unknown key, a value of the wrong type or
            the wrong shape; one error names every problem by its path
            (``sprite.name``, ``colors.a.red``, ``animation[0].frame[1].pixels``). A value no
            parse returns (an object) in a game's own table raises TypeError instead. An
            ``original_text`` that is not valid TOML is a ValueError too, and so is
            SaveOverRefusedError, raised when the save over ``original_text`` would lose its
            comments (the file holds what the edit cannot follow, or the edit went wrong).

    """
    data = _document_in_version(data=data, version=version)
    problems = _document_problems(data=data, check_unknown_keys=True)
    if problems:
        msg = 'Cannot write the sprite document: ' + '; '.join(problems)
        raise ValueError(msg)
    new_file_text = _new_file_text(data=data, version=version)
    if original_text is None:
        return new_file_text
    return _saved_over_text(
        data=data,
        new_file_text=new_file_text,
        original_text=original_text,
        original_name=original_name,
    )


def _document_in_version(*, data: Mapping[str, Any], version: int) -> dict[str, Any]:
    """Return the document at the current version, its header first.

    A document declaring the current version is taken as written; an older or header-less one is
    upgraded through ``SPRITE_FORMAT_MIGRATIONS`` (version 1's opaque magenta glyphs become the
    key on the block glyph, ``profile`` and ``color_space`` become ``color_budget`` and
    ``color_palette``), so it says what it said before.

    Returns:
        A new document with the current version's header.

    Raises:
        ValueError: For a version no writer writes (only the current one is written), or a
            header that is not a sprite header or is newer than this engine reads.

    """
    if version not in WRITABLE_SPRITE_FORMAT_VERSIONS:
        msg = (
            f'cannot write sprite format version {version}: the writer writes version '
            f'{CURRENT_SPRITE_FORMAT_VERSION}, the current one'
        )
        raise ValueError(msg)
    return _with_what_every_file_declares(
        document=upgrade_sprite_document(document=data, source_name='the sprite document')
    )


def _with_what_every_file_declares(*, document: dict[str, Any]) -> dict[str, Any]:
    """Return the document with the key and both color keys a written file always declares.

    Conservative in what is written (plans/2026-11-25-sprite-cleanup.md): a current-version
    document missing ``[colors."█"]`` or with the block glyph as anything but the key gets the
    loader's repair (``transparency_key_repairs``, applied silently), and a ``[sprite]`` missing a
    color key gets it, as the version 1 to 2 migration gives an older one (no ``[sprite]`` is
    created, and a ``[colors]`` or ``[sprite]`` that is not a table is left for the checks to
    name).

    Returns:
        A new document.

    """
    completed, _repairs = transparency_key_repairs(document=document)
    sprite: object = completed.get('sprite')
    if isinstance(sprite, Mapping):
        sprite_table = cast('Mapping[str, object]', sprite)
        completed['sprite'] = {
            **sprite_table,
            'color_budget': sprite_table.get('color_budget', DEFAULT_COLOR_BUDGET),
            'color_palette': sprite_table.get('color_palette', DEFAULT_COLOR_PALETTE),
        }
    return completed


def _new_file_text(*, data: Mapping[str, Any], version: int = CURRENT_SPRITE_FORMAT_VERSION) -> str:
    """Write a checked, current-version sprite document in the engine's layout (a new file).

    Returns:
        The TOML text.

    """
    # A value of the document's root must come before any table header, or it joins that table
    lines: list[str] = [
        f'{toml_key(key)} = {_inline_value(value)}\n'
        for key, value in data.items()
        if key not in DOCUMENT_KEYS and not isinstance(value, dict)
    ]
    # An empty array of tables has no header to write, so it is a value of the root
    lines.extend(f'{key} = []\n' for key in ('animation', 'transition') if data.get(key) == [])
    # The header is the first table (a root value would join it, so those stay above)
    lines.append(sprite_header_text(version=version))
    if 'sprite' in data:
        lines.append(_sprite_section(sprite=data['sprite']))
    lines.extend(_animation_section(animation=animation) for animation in data.get('animation', []))
    # Always there: the writer's key repair declares [colors] (_with_what_every_file_declares)
    lines.append(_colors_section(colors=data['colors']))
    for transition in data.get('transition', []):
        lines.extend((
            '\n[[transition]]\n',
            *(f'{toml_key(key)} = {_inline_value(value)}\n' for key, value in transition.items()),
        ))
    lines.extend(
        _generic_table_section(path=(key,), table=cast('dict[str, Any]', table))
        for key, table in data.items()
        if key not in DOCUMENT_KEYS and isinstance(table, dict)
    )
    return ''.join(lines)


def text_to_save_over(*, path: Path) -> str | None:
    """Return the text of the file a save is about to replace, for ``write_sprite_toml``.

    A save over an existing sprite file passes this as ``original_text``, so the file keeps its
    comments, blank lines and order. Read in text mode, as the loader reads (any line ends).

    Args:
        path: The file the save writes.

    Returns:
        The file's text, or None when there is nothing to keep: no such file, a folder, or a
        file that is not UTF-8 TOML (it is replaced by a new file, as before). A file that
        exists but cannot be read (no permission, locked) raises its OSError: the save must not
        silently drop its comments.

    """
    # Asked first: opening a folder is IsADirectoryError on POSIX but PermissionError on
    # Windows, which must still surface for a file that cannot be read
    if path.is_dir():
        return None
    try:
        text = path.read_text(encoding='utf-8')
        tomllib.loads(text)
    except FileNotFoundError, UnicodeDecodeError, tomllib.TOMLDecodeError:
        return None
    return text


# One entry of a tomlkit container's body: a key and its item, or None and a comment or blank line
type _Entry = tuple[Key | None, Item]
# One key of a container with the comments and blank lines above it: (leading entries, key, item)
type _Slot = tuple[list[_Entry], Key, Item]


class SaveOverRefusedError(ValueError):
    """A save over a file's text was refused because it would lose the file's comments."""


def _saved_over_text(
    *, data: Mapping[str, Any], new_file_text: str, original_text: str, original_name: str
) -> str:
    """Save a checked, current-version document over a file's text (write_sprite_toml's rules).

    Returns:
        The file's text changed only where the document differs from it.

    Raises:
        ValueError: If the original text is not valid TOML.
        SaveOverRefusedError: If the save would lose the file's comments.

    """
    try:
        original_document = tomllib.loads(original_text)
    except tomllib.TOMLDecodeError as error:
        msg = f'{original_name} is not valid TOML: {error}'
        raise ValueError(msg) from error
    # Nothing changed, the header included (a version 0 file gains it): the text, byte for byte
    if original_document == data:
        return original_text
    # A file with no keys (empty, or only comments) keeps its comments above a new file's text
    if not original_document:
        kept_text = original_text if original_text.strip() else ''
        if kept_text and not kept_text.endswith('\n'):
            kept_text += '\n'
        return kept_text + new_file_text
    original = tomlkit.parse(original_text)
    construct = _construct_the_edit_cannot_follow(container=original, path=())
    if construct is not None:
        msg = (
            f'{original_name} holds {construct}, which a save over it cannot edit without losing '
            'its comments: nothing was saved. Write that table in one place (no dotted keys) or '
            'save to a new file'
        )
        raise SaveOverRefusedError(msg)
    edited_text = _edited_text(original=original, data=data, new_file_text=new_file_text)
    # The saved text must parse back to the document (a float's nan equals itself here)
    if not _same_value(first=tomllib.loads(edited_text), second=data):
        msg = (
            f'{original_name}: the edited text does not parse back to the sprite document (a '
            'writer bug): nothing was saved, so its comments are kept'
        )
        raise SaveOverRefusedError(msg)
    return edited_text


def _edited_text(*, original: TOMLDocument, data: Mapping[str, Any], new_file_text: str) -> str:
    """Edit the file's text, as a tomlkit document, into the document's text.

    Both texts are normalized first (_normalized_entries): the comments and blank lines tomlkit
    keeps at the end of a table belong to whatever follows it, so they move out of the table.
    The new-file text supplies each new piece in the engine's layout.

    Returns:
        The edited text.

    """
    original_entries, original_tail = _normalized_entries(container=original)
    layout_entries, _layout_tail = _normalized_entries(container=tomlkit.parse(new_file_text))
    edited = TOMLDocument(parsed=True)
    for key, item in [
        *_merged_entries(original=original_entries, target=data, layout=layout_entries),
        *original_tail,
    ]:
        edited.append(key, item)
    return edited.as_string()


def _construct_the_edit_cannot_follow(*, container: Container, path: tuple[str, ...]) -> str | None:
    """Name the first dotted key or table split in two in a container, or None when there is none.

    A dotted key (``a.b = 1``) and a table split across the file (``[sprite]``, another table,
    then ``[sprite.hitbox]``) put one key's content in several places of tomlkit's document.

    Returns:
        What the file holds, with the path to its key (``a dotted key (sprite.hitbox)`` for
        ``hitbox.width = 1`` in ``[sprite]``), or None.

    """
    names: set[str] = set()
    for key, item in container.body:
        if key is None:
            continue
        key_path = '.'.join((*path, key.as_string().strip()))
        if key.is_dotted():
            return f'a dotted key ({key_path})'
        if key.key in names:
            return f'a table split across the file ({key_path})'
        names.add(key.key)
        tables = item.body if isinstance(item, AoT) else [item] if isinstance(item, Table) else []
        for table in tables:
            construct = _construct_the_edit_cannot_follow(
                container=table.value, path=(*path, key.key)
            )
            if construct is not None:
                return construct
    return None


def _normalized_entries(*, container: Container) -> tuple[list[_Entry], list[_Entry]]:
    """Return a container's entries, each table's trailing comments and blank lines moved out.

    tomlkit keeps the comments and blank lines between two tables at the end of the first; they
    head the second. Each table's trailing run moves to just after the table, where it renders
    the same text; after an array's table it moves into the next table's indent (an array holds
    only tables). So every comment is above the key it heads, and a container's own trailing run
    is returned apart (the document's end, or what follows a table).

    Returns:
        The entries without the trailing run, and the trailing run.

    """
    entries: list[_Entry] = []
    for key, item in container.body:
        if isinstance(item, Table):
            table, tail = _normalized_table(table=item, indent=item.trivia.indent)
            entries.append((key, table))
            entries.extend(tail)
        elif isinstance(item, AoT):
            array, tail = _normalized_array(array=item)
            entries.append((key, array))
            entries.extend(tail)
        else:
            entries.append((key, item))
    tail_start = len(entries)
    while tail_start > 0 and entries[tail_start - 1][0] is None:
        tail_start -= 1
    return entries[:tail_start], entries[tail_start:]


def _normalized_table(*, table: Table, indent: str) -> tuple[Table, list[_Entry]]:
    """Return a table normalized (_normalized_entries), with the given indent, and its tail.

    Returns:
        The new table and the comments and blank lines that ended it.

    """
    entries, tail = _normalized_entries(container=table.value)
    return _table_like(table=table, entries=entries, indent=indent), tail


def _normalized_array(*, array: AoT) -> tuple[AoT, list[_Entry]]:
    """Return an array of tables normalized, each table's tail in the next table's indent.

    Returns:
        The new array and the last table's tail.

    """
    tables: list[Table] = []
    carried: list[_Entry] = []
    for table in array.body:
        normalized, carried_next = _normalized_table(
            table=table, indent=_entries_text(entries=carried) + table.trivia.indent
        )
        tables.append(normalized)
        carried = carried_next
    return AoT(tables, name=array.name, parsed=True), carried


def _entries_text(*, entries: Sequence[_Entry]) -> str:
    """Return the text of comments and blank lines, as tomlkit renders them."""
    return ''.join(item.as_string() for _key, item in entries)


def _table_like(*, table: Table, entries: Sequence[_Entry], indent: str) -> Table:
    """Return a new table like the given one (header, kind, comment) with these entries.

    Returns:
        The new table.

    """
    container = Container(parsed=True)
    for key, item in entries:
        container.append(key, item)
    trivia = Trivia(
        indent=indent,
        comment_ws=table.trivia.comment_ws,
        comment=table.trivia.comment,
        trail=table.trivia.trail,
    )
    return Table(
        container,
        trivia,
        is_aot_element=table.is_aot_element(),
        is_super_table=table.is_super_table(),
        name=table.name,
        display_name=table.display_name,
    )


def _slots(*, entries: Sequence[_Entry]) -> list[_Slot]:
    """Group a normalized container's entries by key, each with the entries above it.

    Returns:
        The slots, in order.

    """
    slots: list[_Slot] = []
    leading: list[_Entry] = []
    for key, item in entries:
        if key is None:
            leading.append((key, item))
        else:
            slots.append((leading, key, item))
            leading = []
    return slots


def _is_table_or_array(item: Item) -> bool:
    """Return whether an item is written under a header ([table] or [[array]]), not as a value."""
    return isinstance(item, Table | AoT)


def _merged_entries(
    *, original: Sequence[_Entry], target: Mapping[str, Any], layout: Sequence[_Entry]
) -> list[_Entry]:
    """Edit a normalized container's entries into the target's (write_sprite_toml's rules).

    Args:
        original: The file's entries.
        target: The document's table.
        layout: The new-file layout's entries for the same table.

    Returns:
        The edited entries.

    """
    original_slots = _slots(entries=original)
    layout_slots = _slots(entries=layout)
    original_by_name = {slot[1].key: slot for slot in original_slots}
    layout_by_name = {slot[1].key: slot for slot in layout_slots}
    merged: list[_Slot] = []
    # The new keys that took a removed key's place, with the comments above it
    inherited: set[str] = set()
    new_in_run: list[_Slot] = []
    removed_in_run: list[_Slot] = []
    for name in _merged_order(original_slots=original_slots, layout_slots=layout_slots):
        if name not in target:
            removed_in_run.append(original_by_name[name])
        elif name not in original_by_name:
            new_in_run.append(layout_by_name[name])
        else:
            merged.extend(
                _slots_of_a_run(new=new_in_run, removed=removed_in_run, inherited=inherited)
            )
            new_in_run, removed_in_run = [], []
            merged.append(
                _merged_slot(
                    original=original_by_name[name],
                    target=target[name],
                    layout=layout_by_name[name],
                )
            )
    merged.extend(_slots_of_a_run(new=new_in_run, removed=removed_in_run, inherited=inherited))
    # A table's values come before its sub-tables, or they would join the last sub-table
    merged = [slot for slot in merged if not _is_table_or_array(slot[2])] + [
        slot for slot in merged if _is_table_or_array(slot[2])
    ]
    merged = _first_slot_settled(
        merged=merged,
        original_slots=original_slots,
        layout_slots=layout_slots,
        inherited=inherited,
    )
    return [entry for leading, key, item in merged for entry in (*leading, (key, item))]


def _merged_order(*, original_slots: Sequence[_Slot], layout_slots: Sequence[_Slot]) -> list[str]:
    """Return the keys of an edited container in order, the removed ones still in their places.

    Every original key keeps the file's order; each new key goes after the nearest key the
    engine's layout puts before it (first when there is none).

    Returns:
        The key names.

    """
    order = [key.key for _leading, key, _item in original_slots]
    target_names = [key.key for _leading, key, _item in layout_slots]
    for position, name in enumerate(target_names):
        if name not in order:
            earlier = set(target_names[:position])
            order.insert(
                max(
                    (index + 1 for index, placed in enumerate(order) if placed in earlier),
                    default=0,
                ),
                name,
            )
    return order


def _slots_of_a_run(
    *, new: Sequence[_Slot], removed: Sequence[_Slot], inherited: set[str]
) -> list[_Slot]:
    """Return the new keys of a run of new and removed keys between two kept ones.

    The n-th new key takes the n-th removed key's place and the comments above it (a renamed
    glyph), and is added to ``inherited``; the other new keys keep the layout's lines above them.

    Returns:
        The new keys' slots.

    """
    slots: list[_Slot] = []
    for index, (layout_leading, key, item) in enumerate(new):
        leading = layout_leading
        if index < len(removed):
            leading = removed[index][0]
            inherited.add(key.key)
        slots.append((leading, key, item))
    return slots


def _merged_slot(*, original: _Slot, target: object, layout: _Slot) -> _Slot:
    """Edit a kept key's slot: its item edited (_merged_item), the lines above it kept.

    Returns:
        The slot: the file's spelling of the key and the lines above it, unless the value became
        a table or the other way round; it then moves (values come first), keyed and spaced as
        the layout does (a table's key has no ' = ').

    """
    leading, key, item = original
    layout_leading, layout_key, layout_item = layout
    merged_item = _merged_item(original=item, target=target, layout=layout_item)
    if _is_table_or_array(merged_item) != _is_table_or_array(item):
        return layout_leading, layout_key, merged_item
    return leading, key, merged_item


def _first_slot_settled(
    *,
    merged: list[_Slot],
    original_slots: Sequence[_Slot],
    layout_slots: Sequence[_Slot],
    inherited: set[str],
) -> list[_Slot]:
    """Keep a container's opening comments first when its first key is new or was removed.

    A new first key goes below the comments that opened the container (a version 0 file's
    first comment stays above the header it gains), with the layout's gap after it. A key that
    becomes first because the keys above it were removed drops the blank lines that separated
    it from them, taking the original first key's.

    Returns:
        The slots, the first two settled.

    """
    if not merged or not original_slots:
        return merged
    first_leading, first_key, first_item = merged[0]
    original_first = original_slots[0]
    original_names = {key.key for _leading, key, _item in original_slots}
    if first_key.key not in original_names:
        rest = merged[1:]
        if first_key.key in inherited or not rest or rest[0][1] is not original_first[1]:
            return merged
        layout_names = [key.key for _leading, key, _item in layout_slots]
        following = layout_slots[layout_names.index(first_key.key) + 1 :]
        gap = following[0][0] if following else []
        _second_leading, second_key, second_item = rest[0]
        return [
            ([*original_first[0], *first_leading], first_key, first_item),
            (list(gap), second_key, second_item),
            *rest[1:],
        ]
    if first_key is original_first[1]:
        return merged
    kept_leading = _without_leading_blank_entries(entries=first_leading)
    opening_blank = original_first[0][
        : len(original_first[0]) - len(_without_leading_blank_entries(entries=original_first[0]))
    ]
    return [([*opening_blank, *kept_leading], first_key, first_item), *merged[1:]]


def _without_leading_blank_entries(*, entries: Sequence[_Entry]) -> list[_Entry]:
    """Return the entries after the blank lines that start them.

    Returns:
        The entries from the first comment on.

    """
    start = 0
    while start < len(entries) and isinstance(entries[start][1], Whitespace):
        start += 1
    return list(entries[start:])


def _without_leading_blank_lines(*, text: str) -> str:
    """Return an indent's text after the blank lines that start it.

    Returns:
        The text from the first line that is not blank.

    """
    lines = text.splitlines(keepends=True)
    start = 0
    while start < len(lines) and lines[start].endswith('\n') and not lines[start].strip():
        start += 1
    return ''.join(lines[start:])


def _same_value(*, first: object, second: object) -> bool:
    """Return whether two plain values are the same TOML value (a bool is no integer, 1.0 no 1).

    Tables compare by their keys and values, in any order: a file's order is kept. A float nan
    is the same as a nan (TOML's ``nan`` reads back as one).

    Returns:
        True when they are the same.

    """
    # Taken before isinstance narrows them: a bool is no int, a float no int
    same_type = type(first) is type(second)
    if isinstance(first, Mapping) and isinstance(second, Mapping):
        first_table = cast('Mapping[str, object]', first)
        second_table = cast('Mapping[str, object]', second)
        return first_table.keys() == second_table.keys() and all(
            _same_value(first=value, second=second_table[key]) for key, value in first_table.items()
        )
    if not same_type:
        return False
    if isinstance(first, list):
        first_items = cast('list[object]', first)
        second_items = cast('list[object]', second)
        return len(first_items) == len(second_items) and all(
            _same_value(first=one, second=other)
            for one, other in zip(first_items, second_items, strict=True)
        )
    if isinstance(first, float) and math.isnan(first):
        return math.isnan(cast('float', second))
    return first == second


def _merged_item(*, original: Item, target: object, layout: Item) -> Item:
    """Edit one item into the target value: kept when the same, edited inside, or replaced.

    Returns:
        The original item when unchanged, a table or array edited in place, or else the
        layout's item with the original's inline comment.

    """
    if _same_value(first=original.unwrap(), second=target):
        return original
    if isinstance(original, Table) and isinstance(layout, Table):
        return _merged_table(
            original=original, target=cast('Mapping[str, Any]', target), layout=layout
        )
    if isinstance(original, AoT) and isinstance(layout, AoT):
        return _merged_array(
            original=original, target=cast('list[Mapping[str, Any]]', target), layout=layout
        )
    if not _is_table_or_array(original) and not _is_table_or_array(layout):
        # The key's inline comment stays on its line (layout is this save's own parse)
        layout.trivia.comment_ws = original.trivia.comment_ws
        layout.trivia.comment = original.trivia.comment
    return layout


def _merged_table(*, original: Table, target: Mapping[str, Any], layout: Table) -> Table:
    """Edit a normalized table into the target table, keeping its header and indent.

    Returns:
        The edited table.

    """
    entries = _merged_entries(original=original.value.body, target=target, layout=layout.value.body)
    return _table_like(table=original, entries=entries, indent=original.trivia.indent)


def _merged_array(*, original: AoT, target: list[Mapping[str, Any]], layout: AoT) -> AoT:
    """Edit an array of tables into the target's tables, matching them by content.

    Unchanged tables are kept, changed ones edited in place, removed ones dropped (with the
    comments above them) and new ones written in the layout. A table that becomes first takes
    the original first table's indent; a new first table puts the layout's gap after it.

    Returns:
        The edited array.

    """
    original_tables = list(original.body)
    layout_tables = list(layout.body)
    matcher = difflib.SequenceMatcher(
        a=[repr(table.unwrap()) for table in original_tables],
        b=[repr(table) for table in target],
        autojunk=False,
    )
    tables: list[Table] = []
    from_original: list[bool] = []
    for operation, original_start, original_end, target_start, target_end in matcher.get_opcodes():
        if operation == 'equal':
            tables.extend(original_tables[original_start:original_end])
            from_original.extend([True] * (original_end - original_start))
            continue
        paired = min(original_end - original_start, target_end - target_start)
        for offset in range(paired):
            tables.append(
                _merged_table(
                    original=original_tables[original_start + offset],
                    target=target[target_start + offset],
                    layout=layout_tables[target_start + offset],
                )
            )
            from_original.append(True)
        new_tables = layout_tables[target_start + paired : target_end]
        tables.extend(new_tables)
        from_original.extend([False] * len(new_tables))
    first_indent = original_tables[0].trivia.indent
    if from_original[0] and tables[0].trivia.indent != first_indent:
        # A table that becomes first: its own comments, after the first table's indent
        tables[0] = _table_like(
            table=tables[0],
            entries=tables[0].value.body,
            indent=first_indent + _without_leading_blank_lines(text=tables[0].trivia.indent),
        )
    elif not from_original[0] and len(tables) > 1 and from_original[1]:
        gap = layout_tables[1].trivia.indent if len(layout_tables) > 1 else ''
        tables[1] = _table_like(
            table=tables[1], entries=tables[1].value.body, indent=gap + tables[1].trivia.indent
        )
    return AoT(tables, name=original.name, parsed=True)


def split_sprite_text(*, text: str) -> list[str]:
    """Split a sprite file's text into one single-image sprite text per frame.

    Each frame becomes a static-layout document: ``[sprite]`` named
    ``<sprite>-<animation>-<frame>`` (the sprite's name defaults to ``animated_sprite`` and an
    animation's namespace to ``default``, as the loader does; frames are numbered from 0 within
    their animation, animations in file order), the source's ``description``, ``tags`` and
    ``frame_anchor`` where it has them, the frame's ``pixels`` and its hitbox (the frame's, else
    the sprite's) as ``[sprite.hitbox]``. ``[colors]`` keeps the glyphs the frame uses, in the
    source's color order. A static sprite is one frame, named with the ``default`` animation and
    frame 0, even without pixels. A frame without ``pixels`` (the loader defaults them to '')
    becomes a sprite with empty pixels, and an animation with no frames gives none.

    Frames are numbered in the order the loader plays them (``frame_tables_in_load_order``:
    by ``frame_index``, a frame without one at its file position), not in file order. A per-frame
    ``frame_interval`` is not carried into the split frames: a static sprite has no timing.

    Names follow from that rule, so two animations with the same namespace (or both omitting it)
    give frames with the same name: the names are not made unique.

    A split frame is a new single-image sprite, not a round trip: a game's own top-level tables
    (Drawing Fire's ``[swatches]``) and ``[[transition]]`` are not carried into it, because they
    name glyphs and animations the frame may not keep.

    Args:
        text: The sprite file's TOML text.

    Returns:
        One TOML text per frame, in animation and frame order.

    Raises:
        ValueError: If the text is not valid TOML (naming "sprite text"), or its engine tables
            hold a value of the wrong type or shape (as ``write_sprite_toml`` refuses; unknown
            keys are ignored, as the loader ignores them), naming each by its path.

    """
    # parse_sprite_toml raises ValueError for text that is not valid TOML
    document = parse_sprite_toml(text=text, source_name='sprite text')
    problems = _document_problems(data=document, check_unknown_keys=False)
    if problems:
        msg = 'Cannot split the sprite text: ' + '; '.join(problems)
        raise ValueError(msg)
    sprite: Mapping[str, Any] = document.get('sprite', {})
    sprite_name = sprite.get('name', 'animated_sprite')
    colors: Mapping[str, Any] = document.get('colors', {})
    animations: list[Mapping[str, Any]] = document.get('animation', [])
    if animations:
        frames = [
            (animation.get('namespace', 'default'), frame_number, frame)
            for animation in animations
            for frame_number, frame in enumerate(
                frame_tables_in_load_order(animation.get('frame', []))
            )
        ]
    else:
        frames = [('default', 0, sprite)]
    return [
        _frame_text(
            sprite=sprite,
            colors=colors,
            frame_name=f'{sprite_name}-{animation_name}-{frame_number}',
            frame=frame,
        )
        for animation_name, frame_number, frame in frames
    ]


def _frame_text(
    *,
    sprite: Mapping[str, Any],
    colors: Mapping[str, Any],
    frame_name: str,
    frame: Mapping[str, Any],
) -> str:
    """Write one frame as a single-image sprite text (see split_sprite_text).

    Returns:
        The TOML text.

    """
    frame_sprite: dict[str, Any] = {'name': frame_name}
    frame_sprite.update({
        key: sprite[key] for key in ('description', TAGS_KEY, 'frame_anchor') if key in sprite
    })
    # The loader defaults a frame's missing pixels to '': an empty frame is still a frame
    pixels = frame.get('pixels', '')
    frame_sprite['pixels'] = pixels
    hitbox = frame.get('hitbox', sprite.get('hitbox'))
    if hitbox is not None:
        frame_sprite['hitbox'] = hitbox
    glyphs_used = set(pixels)
    frame_document: dict[str, Any] = {'sprite': frame_sprite}
    frame_colors = {glyph: color for glyph, color in colors.items() if glyph in glyphs_used}
    if frame_colors:
        frame_document['colors'] = frame_colors
    return write_sprite_toml(data=frame_document)


def _sprite_section(*, sprite: Mapping[str, Any]) -> str:
    """Write the ``[sprite]`` table and its hitbox.

    Returns:
        The TOML text.

    """
    lines = ['[sprite]\n']
    if 'name' in sprite:
        lines.append(f'name = {toml_basic_string(sprite["name"])}\n')
    if 'description' in sprite:
        lines.append(f'description = {toml_multiline_basic_string(sprite["description"])}\n')
    if TAGS_KEY in sprite:
        # toml_tags_line writes no line for no tags, which would lose an empty list
        lines.append(toml_tags_line(sprite[TAGS_KEY]) or f'{TAGS_KEY} = []\n')
    lines.extend(
        f'{key} = {toml_basic_string(sprite[key])}\n'
        for key in SPRITE_LINE_STRING_KEYS[1:]
        if key in sprite
    )
    if 'pixels' in sprite:
        lines.append(f'pixels = {toml_pixel_block(sprite["pixels"])}\n')
    lines.append('\n')
    if 'hitbox' in sprite:
        lines.append(_hitbox_section(section_header='[sprite.hitbox]', hitbox=sprite['hitbox']))
    return ''.join(lines)


def _document_problems(*, data: Mapping[str, Any], check_unknown_keys: bool) -> list[str]:
    """Find what the writer could not write back equal in the engine's own tables.

    Args:
        data: The sprite document.
        check_unknown_keys: Whether a key the writer does not know is a problem (the writer would
            drop it; a split ignores it).

    Returns:
        A problem for each key of the wrong type or shape, by path; empty when all is well.

    """
    problems: list[str] = []
    known = check_unknown_keys
    if 'sprite' in data:
        sprite = _table_or_problem(value=data['sprite'], path='sprite', problems=problems)
        if sprite is not None:
            _check_table(
                table=sprite,
                path='sprite',
                known_keys=SPRITE_KEYS if known else None,
                value_kinds=SPRITE_VALUE_KINDS,
                problems=problems,
            )
            _check_tags(sprite=sprite, problems=problems)
            _check_hitbox(
                hitbox=sprite.get('hitbox'), path='sprite.hitbox', known=known, problems=problems
            )
    if 'colors' in data:
        colors = _table_or_problem(value=data['colors'], path='colors', problems=problems)
        for character, color_value in (colors or {}).items():
            color_path = f'colors.{character}'
            color = _table_or_problem(value=color_value, path=color_path, problems=problems)
            if color is not None:
                _check_table(
                    table=color,
                    path=color_path,
                    known_keys=COLOR_KEYS if known else None,
                    value_kinds=COLOR_VALUE_KINDS,
                    problems=problems,
                )
    _check_animations(data=data, known=known, problems=problems)
    # A transition's keys are the game's own: only its shape is checked
    _tables_of_array(value=data.get('transition', []), path='transition', problems=problems)
    return problems


def _table_or_problem(*, value: object, path: str, problems: list[str]) -> Mapping[str, Any] | None:
    """Return the value when it is a table, else add a problem and return None."""
    if isinstance(value, dict):
        return cast('Mapping[str, Any]', value)
    problems.append(f'{path} must be a table, not {type(value).__name__}')
    return None


def _tables_of_array(
    *, value: object, path: str, problems: list[str]
) -> list[tuple[int, Mapping[str, Any]]]:
    """Return an array of tables as (index, table) pairs, adding a problem for anything else."""
    if not isinstance(value, list):
        problems.append(
            f'{path} must be an array of tables ([[{path}]]), not {type(value).__name__}'
        )
        return []
    tables: list[tuple[int, Mapping[str, Any]]] = []
    for index, item in enumerate(cast('list[object]', value)):
        table = _table_or_problem(value=item, path=f'{path}[{index}]', problems=problems)
        if table is not None:
            tables.append((index, table))
    return tables


def _check_animations(*, data: Mapping[str, Any], known: bool, problems: list[str]) -> None:
    """Check the ``[[animation]]`` tables and their ``[[animation.frame]]`` tables."""
    for animation_index, animation in _tables_of_array(
        value=data.get('animation', []), path='animation', problems=problems
    ):
        animation_path = f'animation[{animation_index}]'
        _check_table(
            table=animation,
            path=animation_path,
            known_keys=ANIMATION_KEYS if known else None,
            value_kinds=ANIMATION_VALUE_KINDS,
            problems=problems,
        )
        for frame_index, frame in _tables_of_array(
            value=animation.get('frame', []), path=f'{animation_path}.frame', problems=problems
        ):
            frame_path = f'{animation_path}.frame[{frame_index}]'
            _check_table(
                table=frame,
                path=frame_path,
                known_keys=FRAME_KEYS if known else None,
                value_kinds=FRAME_VALUE_KINDS,
                problems=problems,
            )
            _check_hitbox(
                hitbox=frame.get('hitbox'),
                path=f'{frame_path}.hitbox',
                known=known,
                problems=problems,
            )


def _has_kind(*, value: object, kind: str) -> bool:
    """Return whether a value is of a kind named in KIND_DESCRIPTIONS (a bool is no number)."""
    if kind == 'string':
        return isinstance(value, str)
    if kind == 'boolean':
        return isinstance(value, bool)
    if isinstance(value, bool):
        return False
    if kind == 'integer':
        return isinstance(value, int)
    return isinstance(value, int | float)


def _check_table(
    *,
    table: Mapping[str, Any],
    path: str,
    known_keys: frozenset[str] | None,
    value_kinds: Mapping[str, str],
    problems: list[str],
) -> None:
    """Add a problem for each unknown key (when known_keys is given) and each wrong type."""
    if known_keys is not None:
        problems.extend(f'unknown key {path}.{key}' for key in table if key not in known_keys)
    for key, kind in value_kinds.items():
        if key in table and not _has_kind(value=table[key], kind=kind):
            problems.append(
                f'{path}.{key} must be {KIND_DESCRIPTIONS[kind]}, not {type(table[key]).__name__}'
            )


def _check_tags(*, sprite: Mapping[str, Any], problems: list[str]) -> None:
    """Check that the sprite's tags, when it has them, are an array of strings."""
    if TAGS_KEY not in sprite:
        return
    tags = sprite[TAGS_KEY]
    if not isinstance(tags, list):
        problems.append(f'sprite.{TAGS_KEY} must be an array of strings, not {type(tags).__name__}')
        return
    problems.extend(
        f'sprite.{TAGS_KEY}[{index}] must be a string, not {type(tag).__name__}'
        for index, tag in enumerate(cast('list[object]', tags))
        if not isinstance(tag, str)
    )


def _check_hitbox(*, hitbox: object, path: str, known: bool, problems: list[str]) -> None:
    """Check a hitbox table, when there is one."""
    if hitbox is None:
        return
    table = _table_or_problem(value=hitbox, path=path, problems=problems)
    if table is not None:
        _check_table(
            table=table,
            path=path,
            known_keys=frozenset(HITBOX_KEYS) if known else None,
            value_kinds=HITBOX_VALUE_KINDS,
            problems=problems,
        )


def _animation_section(*, animation: Mapping[str, Any]) -> str:
    """Write one ``[[animation]]`` table with its ``[[animation.frame]]`` tables.

    Returns:
        The TOML text.

    """
    lines = ['[[animation]]\n']
    lines.extend(
        f'{key} = {_inline_value(animation[key])}\n'
        for key in ('namespace', 'frame_interval', 'loop')
        if key in animation
    )
    # An empty array of frames has no header to write, so it is a value of the animation
    if animation.get('frame') == []:
        lines.append('frame = []\n')
    lines.append('\n')
    for frame in animation.get('frame', []):
        lines.append('[[animation.frame]]\n')
        lines.extend(
            f'{key} = {_frame_value(key=key, value=frame[key])}\n'
            for key in ('namespace', 'frame_index', 'frame_interval', 'pixels')
            if key in frame
        )
        lines.append('\n')
        if 'hitbox' in frame:
            lines.append(
                _hitbox_section(section_header='[animation.frame.hitbox]', hitbox=frame['hitbox'])
            )
    return ''.join(lines)


def _frame_value(*, key: str, value: object) -> str:
    """Write a frame's value: pixels as a block of rows, any other key inline.

    Returns:
        The TOML text of the value.

    """
    return toml_pixel_block(cast('str', value)) if key == 'pixels' else _inline_value(value)


def _hitbox_section(*, section_header: str, hitbox: Mapping[str, int]) -> str:
    """Write a hitbox table: the offset and size keys it has.

    Returns:
        The TOML text, ending in a blank line.

    """
    return (
        f'{section_header}\n'
        + ''.join(f'{key} = {hitbox[key]}\n' for key in HITBOX_KEYS if key in hitbox)
        + '\n'
    )


def _colors_section(*, colors: Mapping[str, Mapping[str, int]]) -> str:
    """Write the ``[colors]`` tables in the mapping's order, or '' for no colors.

    Returns:
        The TOML text.

    """
    lines = ['[colors]\n']
    for character, color in colors.items():
        # Quoted and escaped, so a backslash or quote glyph is a valid key
        lines.append(f'[colors.{toml_basic_string(character)}]\n')
        lines.extend(
            f'{key} = {color[key]}\n' for key in ('red', 'green', 'blue', 'alpha') if key in color
        )
        lines.append('\n')
    return ''.join(lines)


def _generic_table_section(*, path: tuple[str, ...], table: dict[str, Any]) -> str:
    """Write a table the engine does not own: its values first, then its sub-tables.

    Returns:
        The TOML text.

    """
    values = {key: item for key, item in table.items() if not isinstance(item, dict)}
    sub_tables = {
        key: cast('dict[str, Any]', item) for key, item in table.items() if isinstance(item, dict)
    }
    lines: list[str] = []
    # A table with only sub-tables needs no header of its own; an empty one keeps its header
    if values or not sub_tables:
        lines.append('\n[' + '.'.join(toml_key(part) for part in path) + ']\n')
        lines.extend(f'{toml_key(key)} = {_inline_value(item)}\n' for key, item in values.items())
    lines.extend(
        _generic_table_section(path=(*path, key), table=item) for key, item in sub_tables.items()
    )
    return ''.join(lines)


def _inline_value(value: object) -> str:
    """Write a value on one line: a scalar, an array or an inline table.

    Returns:
        The TOML text of the value.

    """
    if isinstance(value, list):
        items = cast('list[object]', value)
        return '[' + ', '.join(_inline_value(item) for item in items) + ']'
    if isinstance(value, dict):
        table = cast('dict[str, object]', value)
        return (
            '{ '
            + ', '.join(f'{toml_key(key)} = {_inline_value(item)}' for key, item in table.items())
            + ' }'
            if table
            else '{}'
        )
    return toml_scalar(value)
