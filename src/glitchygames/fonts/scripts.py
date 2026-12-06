"""Which writing systems (ISO 15924 script codes) a font file covers.

A face covers a script when it has a glyph for every character in ``SCRIPT_CHARACTERS`` for that
script's code. Later sub-plans of the font library add codes; a code's set never shrinks, so a
catalog entry checked against it stays valid.
"""

from __future__ import annotations

from types import MappingProxyType
from typing import TYPE_CHECKING, cast

import pygame.freetype

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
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
    'Arab': ((0x0600, 0x06FF), (0x0750, 0x077F)),
    'Hebr': ((0x0590, 0x05FF),),
    'Deva': ((0x0900, 0x097F),),
    'Thai': ((0x0E00, 0x0E7F),),
})

# Scripts whose glyphs must be shaped (joined, reordered or stacked) before drawing.
SHAPED_SCRIPTS: frozenset[str] = frozenset({'Arab', 'Deva', 'Thai'})

# Scripts written right to left.
RIGHT_TO_LEFT_SCRIPTS: frozenset[str] = frozenset({'Arab', 'Hebr'})


def scripts_in_text(*, text: str) -> tuple[str, ...]:
    """Tell which scripts a line of text holds.

    Args:
        text: The text to inspect.

    Returns:
        The ISO 15924 codes of its characters' scripts in order of first appearance; characters
        outside every script range (digits, spaces, punctuation) are ignored.
    """
    found: dict[str, None] = {}
    for character in text:
        code_point = ord(character)
        for code, ranges in SCRIPT_RANGES.items():
            if any(first <= code_point <= last for first, last in ranges):
                found.setdefault(code)
                break
    return tuple(found)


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
        The ISO 15924 codes of the scripts the face fully covers.
    """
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
