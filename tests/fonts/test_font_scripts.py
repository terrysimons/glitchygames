"""Tests for glitchygames/fonts/scripts.py: which writing systems a font file covers."""

from types import MappingProxyType
from typing import TYPE_CHECKING

import pygame.freetype
import pytest

from glitchygames.fonts.font_manager import BUNDLED_FONT_DIRECTORY
from glitchygames.fonts.scripts import (
    RIGHT_TO_LEFT_SCRIPTS,
    SCRIPT_CHARACTERS,
    SCRIPT_NAMES,
    SCRIPT_PATTERNS,
    SCRIPT_RANGES,
    SHAPED_SCRIPTS,
    covered_scripts,
    scripts_in_plain_words,
    scripts_in_text,
)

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

    covered = covered_scripts(font_path=path, font_factory=font_factory)

    # The double has every other glyph, so every other script is covered; only Greek is not.
    assert covered == frozenset(SCRIPT_CHARACTERS) - {'Grek'}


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


def test_scripts_in_text_lists_scripts_in_order_of_first_appearance():
    """A line's scripts come back once each, in the order they first appear."""
    assert scripts_in_text(text='abc') == ('Latn',)
    assert scripts_in_text(text='Hi سلام') == ('Latn', 'Arab')
    assert scripts_in_text(text='سلام hi שלום hello') == ('Arab', 'Latn', 'Hebr')


def test_scripts_in_text_ignores_digits_spaces_and_punctuation():
    """Characters outside every script range name no script."""
    assert scripts_in_text(text='123 .,!?') == ()
    assert scripts_in_text(text='') == ()
    assert scripts_in_text(text='\u00d7\u00f7') == ()


def test_scripts_in_text_detects_each_supported_script():
    """One sample character per script is detected as that script."""
    samples = {
        'Latn': 'a',
        'Grek': chr(0x3B1),
        'Cyrl': 'я',
        'Arab': 'س',
        'Hebr': 'ש',
        'Deva': 'क',
        'Thai': 'ก',
    }
    for code, sample in samples.items():
        assert scripts_in_text(text=sample) == (code,)


def test_every_script_character_lies_in_its_script_ranges():
    """Invariant: the characters a face must have are inside the script's own ranges."""
    assert set(SCRIPT_CHARACTERS) <= set(SCRIPT_RANGES)
    for code, characters in SCRIPT_CHARACTERS.items():
        for character in characters:
            assert any(first <= ord(character) <= last for first, last in SCRIPT_RANGES[code]), (
                code,
                character,
            )
            assert scripts_in_text(text=character) == (code,)


def test_script_ranges_do_not_overlap_between_scripts():
    """Invariant: no code point belongs to two scripts."""
    owners: dict[int, str] = {}
    for code, ranges in SCRIPT_RANGES.items():
        for first, last in ranges:
            assert first <= last
            for code_point in range(first, last + 1):
                assert owners.setdefault(code_point, code) == code


def test_shaped_and_right_to_left_scripts_are_known_scripts():
    """Both groupings only name scripts that have ranges."""
    assert set(SHAPED_SCRIPTS) <= set(SCRIPT_RANGES)
    assert set(RIGHT_TO_LEFT_SCRIPTS) <= set(SCRIPT_RANGES)
    assert frozenset({'Arab', 'Deva', 'Thai'}) == SHAPED_SCRIPTS
    assert frozenset({'Arab', 'Hebr'}) == RIGHT_TO_LEFT_SCRIPTS


def test_new_scripts_require_the_specified_characters():
    """Arabic, Hebrew, Devanagari and Thai list exactly the specified letters."""
    assert set(SCRIPT_CHARACTERS['Arab']) == {
        chr(code_point) for code_point in (*range(0x627, 0x63B), *range(0x641, 0x64B))
    }
    assert set(SCRIPT_CHARACTERS['Hebr']) == {chr(code_point) for code_point in range(0x5D0, 0x5EB)}
    assert set(SCRIPT_CHARACTERS['Deva']) == {chr(code_point) for code_point in range(0x905, 0x93A)}
    assert set(SCRIPT_CHARACTERS['Thai']) == {chr(code_point) for code_point in range(0xE01, 0xE2F)}


def test_script_constants_are_read_only():
    """Module-level script tables are read-only views, not plain dicts."""
    assert isinstance(SCRIPT_CHARACTERS, MappingProxyType)
    assert isinstance(SCRIPT_RANGES, MappingProxyType)


BASIC_MULTILINGUAL_PLANE_END = 0xFFFF


def test_each_script_pattern_matches_exactly_its_ranges():
    """Invariant: each script's pattern matches exactly the code points of its ranges.

    Every code point of the Basic Multilingual Plane, against plain range comparison.
    """
    disagreeing = [
        (hex(code_point), script)
        for code_point in range(BASIC_MULTILINGUAL_PLANE_END + 1)
        for script, ranges in SCRIPT_RANGES.items()
        if (SCRIPT_PATTERNS[script].match(chr(code_point)) is not None)
        != any(first <= code_point <= last for first, last in ranges)
    ]

    assert disagreeing == []


@pytest.mark.parametrize(
    ('character', 'script'),
    [
        ('\u08a0', 'Arab'),  # Arabic Extended-A: beh with small v below
        ('\ufb50', 'Arab'),  # Arabic Presentation Forms-A: alef wasla isolated
        ('\ufdf2', 'Arab'),  # Arabic Presentation Forms-A: the Allah ligature
        ('\ufefb', 'Arab'),  # Arabic Presentation Forms-B: lam-alef isolated
        ('\ufb2a', 'Hebr'),  # Alphabetic Presentation Forms: shin with shin dot
    ],
)
def test_presentation_forms_and_arabic_extended_a_are_their_script(character: str, script: str):
    """Arabic and Hebrew presentation forms and Arabic Extended-A belong to their script."""
    assert scripts_in_text(text=character) == (script,)


@pytest.mark.parametrize('character', ['\ufd3e', '\ufd3f', '\ufeff'])
def test_common_characters_inside_the_presentation_blocks_name_no_script(character: str):
    """The ornate parentheses and the byte order mark are Common (Unicode Scripts.txt)."""
    assert scripts_in_text(text=character) == ()


def test_every_script_code_has_a_plain_name_in_the_same_order():
    """The download prompt names what a face covers (decision 16): no code is left unnamed."""
    assert tuple(SCRIPT_NAMES) == tuple(SCRIPT_CHARACTERS)


@pytest.mark.parametrize(
    ('scripts', 'words'),
    [
        (('Latn',), 'Latin letters'),
        (('Cyrl', 'Latn'), 'Latin and Cyrillic letters'),
        (('Grek', 'Cyrl', 'Latn'), 'Latin, Greek and Cyrillic letters'),
        (('Latn', 'Zzzz'), 'Latin and Zzzz letters'),
    ],
)
def test_scripts_are_named_in_plain_words_in_the_tables_order(scripts, words):
    """A code the table lacks is named by its code, after the named ones."""
    assert scripts_in_plain_words(scripts=scripts) == words


def test_covered_scripts_refuses_a_file_that_is_no_font_before_freetype_opens_it(
    tmp_path: Path, mocker: MockerFixture
) -> None:
    """A file with no font signature is a clean error, never handed to FreeType.

    FreeType's failure path for such a file crashed a pytest worker natively on Windows (#346).
    """
    corrupt = tmp_path / 'corrupt.ttf'
    corrupt.write_bytes(b'not a font')
    font_factory = mocker.Mock()

    with pytest.raises(ValueError, match='is not a font file'):
        covered_scripts(font_path=corrupt, font_factory=font_factory)

    font_factory.assert_not_called()
