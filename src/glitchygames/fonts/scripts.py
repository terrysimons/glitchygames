"""Which writing systems (ISO 15924 script codes) a font file covers.

A face covers a script when it has a glyph for every character in ``SCRIPT_CHARACTERS`` for that
script's code. Later sub-plans of the font library add codes; a code's set never shrinks, so a
catalog entry checked against it stays valid.
"""

from __future__ import annotations

import re
from types import MappingProxyType
from typing import TYPE_CHECKING, cast

import pygame.freetype

from glitchygames.fonts.catalog import require_font_file

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping
    from pathlib import Path

    from glitchygames.fonts.font_manager import GameFont

COVERAGE_CHECK_FONT_SIZE = 16
UNASSIGNED_GREEK_CODE_POINT = 0x03A2

_LATIN_ACCENTED = 'ÀÁÂÃÄÅÇÈÉÊËÌÍÎÏÑÒÓÔÕÖÙÚÛÜÝàáâãäåçèéêëìíîïñòóôõöùúûüýÿ'
_CYRILLIC_EXTRA = 'ЁёЇїІіЄєЎў'

# ISO 15924 code to the characters a face must have to cover it.
SCRIPT_CHARACTERS: Mapping[str, str] = MappingProxyType({
    'Latn': (
        ''.join(chr(code_point) for code_point in range(ord('A'), ord('Z') + 1))
        + ''.join(chr(code_point) for code_point in range(ord('a'), ord('z') + 1))
        + _LATIN_ACCENTED
    ),
    # U+03A2 is unassigned.
    'Grek': ''.join(
        chr(code_point)
        for code_point in (*range(0x0391, 0x03AA), *range(0x03B1, 0x03CA))
        if code_point != UNASSIGNED_GREEK_CODE_POINT
    ),
    'Cyrl': ''.join(chr(code_point) for code_point in range(0x0410, 0x0450)) + _CYRILLIC_EXTRA,
    # Arabic base letters (hamza to ghain, feh to yeh); the tatweel U+0640 is not a letter.
    'Arab': ''.join(
        chr(code_point) for code_point in (*range(0x0627, 0x063B), *range(0x0641, 0x064B))
    ),
    # Hebrew letters alef to tav.
    'Hebr': ''.join(chr(code_point) for code_point in range(0x05D0, 0x05EB)),
    # Devanagari independent vowels A to AU, then consonants KA to HA.
    'Deva': ''.join(
        chr(code_point) for code_point in (*range(0x0905, 0x0915), *range(0x0915, 0x093A))
    ),
    # Thai consonants KO KAI to HO NOKHUK.
    'Thai': ''.join(chr(code_point) for code_point in range(0x0E01, 0x0E2F)),
})

# Inclusive code point ranges per script, used to tell which script a character belongs to.
SCRIPT_RANGES: Mapping[str, tuple[tuple[int, int], ...]] = MappingProxyType({
    # Letters only: Basic Latin A-Z and a-z, Latin-1 Supplement letters (not U+00D7 or U+00F7),
    # Latin Extended-A, Latin Extended-B, Latin Extended Additional.
    'Latn': (
        (0x0041, 0x005A),
        (0x0061, 0x007A),
        (0x00C0, 0x00D6),
        (0x00D8, 0x00F6),
        (0x00F8, 0x00FF),
        (0x0100, 0x017F),
        (0x0180, 0x024F),
        (0x1E00, 0x1EFF),
    ),
    'Grek': ((0x0370, 0x03FF),),
    'Cyrl': ((0x0400, 0x04FF),),
    # Arabic, Arabic Supplement, Arabic Extended-A, and the presentation forms (A without its
    # Common ornate parentheses U+FD3E-U+FD3F, B without the byte order mark U+FEFF), as
    # Unicode's Scripts.txt assigns them
    'Arab': (
        (0x0600, 0x06FF),
        (0x0750, 0x077F),
        (0x08A0, 0x08FF),
        (0xFB50, 0xFD3D),
        (0xFD40, 0xFDCF),
        (0xFDF0, 0xFDFF),
        (0xFE70, 0xFEFC),
    ),
    # Hebrew, and its presentation forms in Alphabetic Presentation Forms
    'Hebr': ((0x0590, 0x05FF), (0xFB1D, 0xFB4F)),
    'Deva': ((0x0900, 0x097F),),
    'Thai': ((0x0E00, 0x0E7F),),
})

# ISO 15924 code to the script's name in plain words, as the download prompt names what a face
# covers (decision 16): every code SCRIPT_CHARACTERS knows has one, listed in its order
SCRIPT_NAMES: Mapping[str, str] = MappingProxyType({
    'Latn': 'Latin',
    'Grek': 'Greek',
    'Cyrl': 'Cyrillic',
    'Arab': 'Arabic',
    'Hebr': 'Hebrew',
    'Deva': 'Devanagari',
    'Thai': 'Thai',
})


def scripts_in_plain_words(*, scripts: Iterable[str]) -> str:
    """Name the scripts a face covers as a player reads them (decision 16).

    Args:
        scripts: ISO 15924 codes; a code ``SCRIPT_NAMES`` lacks is named by its code.

    Returns:
        For example ``'Latin letters'`` or ``'Latin, Greek and Cyrillic letters'``.
    """
    known = [name for code, name in SCRIPT_NAMES.items() if code in set(scripts)]
    names = [*known, *sorted(set(scripts) - set(SCRIPT_NAMES))]
    if len(names) <= 1:
        return f'{"".join(names)} letters'
    return f'{", ".join(names[:-1])} and {names[-1]} letters'


# Scripts whose glyphs must be shaped (joined, reordered or stacked) before drawing.
SHAPED_SCRIPTS: frozenset[str] = frozenset({'Arab', 'Deva', 'Thai'})

# Scripts written right to left.
RIGHT_TO_LEFT_SCRIPTS: frozenset[str] = frozenset({'Arab', 'Hebr'})


def character_ranges(*, scripts: Iterable[str]) -> str:
    """Give the SCRIPT_RANGES ranges of some scripts as the inside of a regex character class.

    Every pattern that asks which script a character is in is built from this, so no second
    table of ranges exists.

    Args:
        scripts: ISO 15924 codes from ``SCRIPT_RANGES``.

    Returns:
        The ranges as ``first-last`` pairs of characters (Latin's begin ``A-Za-z``), for use
        inside ``[...]`` or ``[^...]``.
    """
    return ''.join(
        f'{re.escape(chr(first))}-{re.escape(chr(last))}'
        for script in sorted(scripts)
        for first, last in SCRIPT_RANGES[script]
    )


# One compiled character class per script, from SCRIPT_RANGES: a line's scripts are found by one
# search each (C speed), where scanning each character against the ranges in Python cost about
# 30 microseconds for a 37-character Arabic line, paid by every shaped line every frame
SCRIPT_PATTERNS: Mapping[str, re.Pattern[str]] = MappingProxyType({
    script: re.compile(f'[{character_ranges(scripts=(script,))}]') for script in SCRIPT_RANGES
})


def scripts_in_text(*, text: str) -> tuple[str, ...]:
    """Tell which scripts a line of text holds.

    Args:
        text: The text to inspect.

    Returns:
        The ISO 15924 codes of its characters' scripts in order of first appearance; characters
        outside every script range (digits, spaces, punctuation) are ignored.
    """
    first_positions = [
        (found.start(), script)
        for script, pattern in SCRIPT_PATTERNS.items()
        if (found := pattern.search(text)) is not None
    ]
    return tuple(script for _position, script in sorted(first_positions))


def covered_scripts(
    *,
    font_path: Path,
    font_factory: Callable[[Path, int], pygame.freetype.Font] = pygame.freetype.Font,
) -> frozenset[str]:
    """Tell which scripts a font file has every required character for.

    Args:
        font_path: The font file to open.
        font_factory: Opens the face at a size; tests pass a font reporting missing glyphs.

    Returns:
        The ISO 15924 codes of the scripts the face fully covers. A file that is no font raises
        ``catalog.NotAFontFileError`` and is never handed to FreeType, whose failure for one
        crashed a process on Windows (``catalog.require_font_file``).
    """
    require_font_file(path=font_path)
    # FreeType is process-global; a caller with no pygame setup (a command-line tool) has none.
    if not pygame.freetype.get_init():
        pygame.freetype.init()
    # Read through GameFont: pygame's stubs say get_metrics never returns None for a character
    # the face lacks, but it does (see ink_extent).
    font = cast('GameFont', font_factory(font_path, COVERAGE_CHECK_FONT_SIZE))
    return frozenset(
        code
        for code, characters in SCRIPT_CHARACTERS.items()
        if all(font.get_metrics(character)[0] is not None for character in characters)
    )
