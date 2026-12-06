"""Tests for glitchygames/fonts/scripts.py: which writing systems a font file covers."""

from typing import TYPE_CHECKING

import pygame.freetype

from glitchygames.fonts.font_manager import BUNDLED_FONT_DIRECTORY
from glitchygames.fonts.scripts import SCRIPT_CHARACTERS, covered_scripts

if TYPE_CHECKING:
    from pathlib import Path

    from pytest_mock import MockerFixture


def test_vera_covers_latin_but_not_greek_or_cyrillic():
    """Bitstream Vera is a Latin face: it has no Greek or Cyrillic letters."""
    path = BUNDLED_FONT_DIRECTORY / 'Vera.ttf'

    assert covered_scripts(font_path=path) == frozenset({'Latn'})


def test_a_script_is_covered_only_with_every_required_character():
    """A real face reporting one Greek letter missing does not cover Greek."""

    class NoCapitalOmega(pygame.freetype.Font):
        """A real font reporting no glyph for the Greek capital omega."""

        def get_metrics(self, text, size=0):
            """Report the capital omega missing and every other character present.

            Returns:
                list: One entry per character, None for the capital omega.
            """
            return [None if character == 'Ω' else (0, 0, 0, 0, 1, 0) for character in text]

    def font_factory(font_path: Path, size: int) -> pygame.freetype.Font:
        return NoCapitalOmega(font_path, size)

    path = BUNDLED_FONT_DIRECTORY / 'Vera.ttf'

    assert covered_scripts(font_path=path, font_factory=font_factory) == frozenset({'Latn', 'Cyrl'})


def test_script_characters_are_not_empty_and_unique():
    """Every script lists at least one character, none twice."""
    for code, characters in SCRIPT_CHARACTERS.items():
        assert characters
        assert len(set(characters)) == len(characters), code


def test_script_characters_match_the_required_sets():
    """The required characters are exactly the specified ranges."""
    latin = SCRIPT_CHARACTERS['Latn']
    greek = SCRIPT_CHARACTERS['Grek']
    cyrillic = SCRIPT_CHARACTERS['Cyrl']

    assert len(latin) == 52 + len('ÀÁÂÃÄÅÇÈÉÊËÌÍÎÏÑÒÓÔÕÖÙÚÛÜÝàáâãäåçèéêëìíîïñòóôõöùúûüýÿ')
    assert set(greek) == {
        chr(code_point) for code_point in (*range(0x391, 0x3AA), *range(0x3B1, 0x3CA))
    } - {'΢'}
    assert set(cyrillic) == {chr(code_point) for code_point in range(0x410, 0x450)} | set(
        'ЁёЇїІіЄєЎў'
    )


def test_covered_scripts_initializes_freetype_when_it_is_not_initialized(
    mocker: MockerFixture,
) -> None:
    """A caller with no pygame setup (a command-line tool) still gets an answer."""
    mocker.patch('pygame.freetype.get_init', return_value=False)
    init = mocker.patch('pygame.freetype.init')

    covered_scripts(font_path=BUNDLED_FONT_DIRECTORY / 'Vera.ttf')

    init.assert_called_once_with()


def test_covered_scripts_leaves_an_initialized_freetype_alone(mocker: MockerFixture) -> None:
    """FreeType is process-global: an initialized one is never re-initialized."""
    init = mocker.patch('pygame.freetype.init')

    covered_scripts(font_path=BUNDLED_FONT_DIRECTORY / 'Vera.ttf')

    init.assert_not_called()
