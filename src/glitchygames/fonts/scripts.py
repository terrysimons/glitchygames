"""Which writing systems (ISO 15924 script codes) a font file covers.

A face covers a script when it has a glyph for every character in ``SCRIPT_CHARACTERS`` for that
script's code. Later sub-plans of the font library add codes; a code's set never shrinks, so a
catalog entry checked against it stays valid.
"""

from __future__ import annotations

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
SCRIPT_CHARACTERS: Mapping[str, str] = {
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
}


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
