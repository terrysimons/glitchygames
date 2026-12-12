r"""Derive the frozen code-point runs the sprite glyph generators walk.

A sprite file writes one glyph per color, so the glyph list caps a sprite's colors.
``SPRITE_GLYPHS`` (``src/glitchygames/sprites/glyphs.py``) is the 64 core glyphs followed by one
chunk per tier, each built by a small generator that is pure arithmetic over frozen runs of code
points (``src/glitchygames/sprites/glyph_ranges.py``). The generators never ask Python's Unicode
database anything: another Python's data (the browser's 3.14, a future 3.16) could change which
characters pass, and one sprite would then save differently on two machines. This script is the
one place that does use the Unicode data, once, by hand: run it, review the diff, commit the
runs. Appending is the only change ever allowed to them.

Design: plans/future-work.md, "Sprite color profiles and a glyph generator". The tiers, in order,
each free of lookalikes of every glyph before it:

1. The rest of safe ASCII punctuation, 27 marks (91 glyphs in ASCII with the core 64): all but
   ``"``, ``\\`` and ``'``.
2. Accented Latin grouped by base letter (``à á â ä``): Latin-1 Supplement, Latin Extended-A and B.
3. Greek and Cyrillic, less lookalikes (``LOOKALIKES``).
4. Other single-cell letters and symbols that read clearly apart: Latin Extended Additional (the
   accented letters Vietnamese uses) and a short hand-picked set of symbols (``OTHER_SYMBOLS``).
5. Double-width characters: CJK Unified Ideographs (and Extension A) and Hangul Syllables.

Every glyph is printable, not a combining mark, unchanged by NFKC, not whitespace, not a control
or format character, not ``"``, ``\\`` or ``'``, and reads left to right (never a right-to-left
letter, which would reorder a row). Tiers 1 to 4 are one terminal cell wide (East Asian width
``Na``, ``N`` or ``A``: ambiguous width is allowed, the owner, 2026-11-23); tier 5 is two (``W``).
Every character must also be assigned in Unicode 3.2, so the runs mean the same in any Python
whose Unicode data is newer than 2002 (the data only ever adds characters).

Lookalikes: Unicode's ``confusables.txt`` is not available offline (neither here nor in the Python
standard library), so ``LOOKALIKES`` is a small explicit list of the well-known Latin lookalikes
in Greek and Cyrillic. When the file is at hand, ``--confusables PATH`` also excludes every
character it maps to an earlier glyph (source:
https://www.unicode.org/Public/security/latest/confusables.txt, Unicode License v3).

Usage:
    uv run python -m scripts.build_sprite_glyphs --write
    uv run python -m scripts.build_sprite_glyphs --check
    uv run python -m scripts.build_sprite_glyphs --confusables confusables.txt --write
"""

from __future__ import annotations

import argparse
import re
import string
import sys
import unicodedata
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

# Today's 64 glyphs; they stay a static literal in constants.py (CORE_SPRITE_GLYPHS)
CORE_GLYPHS = '.aAbBcCdDeEfFgGhHiIjJkKlLmMnNoOpPqQrRsStTuUvVwWxXyYzZ0123456789@'

# The three ASCII marks a TOML string or key cannot hold plainly (the pixels are a multi-line
# basic string, the colors are keys)
UNSAFE_ASCII_MARKS = '"\\\''

# Tier 1's order: the marks that stand out from letters and digits first, the busy ones (a comma
# reads as a dot, a bar as l or I, a tilde or caret as a line fragment) last
ASCII_PUNCTUATION_ORDER = '!?#$%&*+-/=<>()[]{}:;,^_|~`'

# Greek and Cyrillic characters that look like an earlier glyph (an ASCII letter, an accented
# Latin one or the German sharp s), left out so two colors never read alike. Chosen by hand from the
# well-known Latin lookalikes in Unicode's confusables.txt; see the module docstring.
_LOOKALIKE_CODE_POINTS = (
    0x0386,  # greek capital letter alpha with tonos
    0x0388,  # greek capital letter epsilon with tonos
    0x038A,  # greek capital letter iota with tonos
    0x038C,  # greek capital letter omicron with tonos
    0x0391,  # greek capital letter alpha
    0x0392,  # greek capital letter beta
    0x0395,  # greek capital letter epsilon
    0x0396,  # greek capital letter zeta
    0x0397,  # greek capital letter eta
    0x0399,  # greek capital letter iota
    0x039A,  # greek capital letter kappa
    0x039C,  # greek capital letter mu
    0x039D,  # greek capital letter nu
    0x039F,  # greek capital letter omicron
    0x03A1,  # greek capital letter rho
    0x03A4,  # greek capital letter tau
    0x03A5,  # greek capital letter upsilon
    0x03A7,  # greek capital letter chi
    0x03AA,  # greek capital letter iota with dialytika
    0x03AB,  # greek capital letter upsilon with dialytika
    0x03AC,  # greek small letter alpha with tonos
    0x03AF,  # greek small letter iota with tonos
    0x03B1,  # greek small letter alpha
    0x03B2,  # greek small letter beta
    0x03B9,  # greek small letter iota
    0x03BA,  # greek small letter kappa
    0x03BD,  # greek small letter nu
    0x03BF,  # greek small letter omicron
    0x03C1,  # greek small letter rho
    0x03C5,  # greek small letter upsilon
    0x03CA,  # greek small letter iota with dialytika
    0x03CC,  # greek small letter omicron with tonos
    0x03CD,  # greek small letter upsilon with tonos
    0x0400,  # cyrillic capital letter ie with grave
    0x0401,  # cyrillic capital letter io
    0x0405,  # cyrillic capital letter dze
    0x0406,  # cyrillic capital letter byelorussian-ukrainian i
    0x0407,  # cyrillic capital letter yi
    0x0408,  # cyrillic capital letter je
    0x0410,  # cyrillic capital letter a
    0x0412,  # cyrillic capital letter ve
    0x0415,  # cyrillic capital letter ie
    0x041A,  # cyrillic capital letter ka
    0x041C,  # cyrillic capital letter em
    0x041D,  # cyrillic capital letter en
    0x041E,  # cyrillic capital letter o
    0x0420,  # cyrillic capital letter er
    0x0421,  # cyrillic capital letter es
    0x0422,  # cyrillic capital letter te
    0x0425,  # cyrillic capital letter ha
    0x0430,  # cyrillic small letter a
    0x0435,  # cyrillic small letter ie
    0x043E,  # cyrillic small letter o
    0x0440,  # cyrillic small letter er
    0x0441,  # cyrillic small letter es
    0x0443,  # cyrillic small letter u
    0x0445,  # cyrillic small letter ha
    0x0450,  # cyrillic small letter ie with grave
    0x0451,  # cyrillic small letter io
    0x0455,  # cyrillic small letter dze
    0x0456,  # cyrillic small letter byelorussian-ukrainian i
    0x0457,  # cyrillic small letter yi
    0x0458,  # cyrillic small letter je
    0x04C0,  # cyrillic letter palochka
    0x04CF,  # cyrillic small letter palochka
    0x04D2,  # cyrillic capital letter a with diaeresis
    0x04D3,  # cyrillic small letter a with diaeresis
    0x04E6,  # cyrillic capital letter o with diaeresis
    0x04E7,  # cyrillic small letter o with diaeresis
    0x04F0,  # cyrillic capital letter u with diaeresis
    0x04F1,  # cyrillic small letter u with diaeresis
    0x0501,  # cyrillic small letter komi de
    0x051A,  # cyrillic capital letter qa
    0x051B,  # cyrillic small letter qa
    0x051C,  # cyrillic capital letter we
    0x051D,  # cyrillic small letter we
)
LOOKALIKES = frozenset(chr(code_point) for code_point in _LOOKALIKE_CODE_POINTS)

# Tier 4's hand-picked symbols, in order: shapes, arrows, card suits, notes, math and Latin-1
# marks that read apart from every letter and from each other. Left out on purpose: lookalikes of
# an earlier glyph (the multiplication sign for x, the white circle for o or 0, the n-ary sum and
# product for the Greek capitals, the white triangle for delta, the empty set for o-slash, the
# middle dot for the dot, the broken bar for the bar, the inverted ! and ?), anything NFKC changes
# (micro sign, ordinal indicators, superscripts, fractions), and the block and box-drawing
# characters (the full block, U+2588, is the transparency key's glyph).
_OTHER_SYMBOL_CODE_POINTS = (
    0x00A2,  # cent sign
    0x00A3,  # pound sign
    0x00A4,  # currency sign
    0x00A5,  # yen sign
    0x00A7,  # section sign
    0x00A9,  # copyright sign
    0x00AB,  # left-pointing double angle quotation mark
    0x00AC,  # not sign
    0x00AE,  # registered sign
    0x00B0,  # degree sign
    0x00B1,  # plus-minus sign
    0x00B6,  # pilcrow sign
    0x00BB,  # right-pointing double angle quotation mark
    0x00F7,  # division sign
    0x2190,  # leftwards arrow
    0x2191,  # upwards arrow
    0x2192,  # rightwards arrow
    0x2193,  # downwards arrow
    0x2194,  # left right arrow
    0x2195,  # up down arrow
    0x2200,  # for all
    0x2202,  # partial differential
    0x2203,  # there exists
    0x2207,  # nabla
    0x2208,  # element of
    0x220B,  # contains as member
    0x221A,  # square root
    0x221E,  # infinity
    0x2227,  # logical and
    0x2228,  # logical or
    0x2229,  # intersection
    0x222A,  # union
    0x222B,  # integral
    0x2248,  # almost equal to
    0x2260,  # not equal to
    0x2261,  # identical to
    0x2264,  # less-than or equal to
    0x2265,  # greater-than or equal to
    0x2282,  # subset of
    0x2283,  # superset of
    0x25A0,  # black square
    0x25A1,  # white square
    0x25B2,  # black up-pointing triangle
    0x25BC,  # black down-pointing triangle
    0x25C6,  # black diamond
    0x25C7,  # white diamond
    0x25CF,  # black circle
    0x25C4,  # black left-pointing pointer
    0x25BA,  # black right-pointing pointer
    0x2605,  # black star
    0x2606,  # white star
    0x263A,  # white smiling face
    0x263B,  # black smiling face
    0x2660,  # black spade suit
    0x2663,  # black club suit
    0x2665,  # black heart suit
    0x2666,  # black diamond suit
    0x266A,  # eighth note
    0x266B,  # beamed eighth notes
)
OTHER_SYMBOLS = tuple(chr(code_point) for code_point in _OTHER_SYMBOL_CODE_POINTS)

LATIN_BLOCKS = ((0x00C0, 0x00FF), (0x0100, 0x017F), (0x0180, 0x024F))
LATIN_EXTENDED_ADDITIONAL_BLOCK = ((0x1E00, 0x1EFF),)
GREEK_BLOCK = ((0x0370, 0x03FF),)
CYRILLIC_BLOCKS = ((0x0400, 0x04FF), (0x0500, 0x052F))

# Tier 5, in this order: common ideographs, Extension A, Hangul (inclusive, as of Unicode 3.2)
DOUBLE_WIDTH_BLOCKS = ((0x4E00, 0x9FFF), (0x3400, 0x4DBF), (0xAC00, 0xD7AF))

SINGLE_CELL_WIDTHS = frozenset({'Na', 'N', 'A'})
DOUBLE_WIDTH_WIDTHS = frozenset({'W'})

# Bidirectional classes that would reorder a row of glyphs: right-to-left letters, Arabic
# numbers and every embedding, override and isolate control
REORDERING_BIDI_CLASSES = frozenset({
    'R',
    'AL',
    'AN',
    'RLE',
    'RLO',
    'RLI',
    'LRE',
    'LRO',
    'LRI',
    'PDF',
    'PDI',
    'FSI',
})

# A confusables.txt data line's first two fields: the source and the target
SOURCE_AND_TARGET_FIELD_COUNT = 2

LATIN_LETTER_NAME = re.compile(r'^LATIN (?:SMALL|CAPITAL) LETTER ([A-Z])(?: WITH .*)?$')

RANGES_PATH = Path(__file__).resolve().parent.parent / 'src/glitchygames/sprites/glyph_ranges.py'

TIER_NAMES = (
    'ASCII_PUNCTUATION',
    'ACCENTED_LATIN',
    'GREEK_AND_CYRILLIC',
    'OTHER_SINGLE_CELL',
    'DOUBLE_WIDTH',
)


def is_allowed_glyph(character: str, *, double_width: bool = False) -> bool:
    """Return whether a character meets every glyph rule.

    Args:
        character: One character.
        double_width: True for tier 5 (two cells wide), False for tiers 1 to 4 (one cell).

    Returns:
        True if it is printable, assigned in Unicode 3.2, not a combining mark, not whitespace,
        not a control or format character, unchanged by NFKC, reads left to right, not one of the
        three unsafe ASCII marks, and has the width of its tier.

    """
    widths = DOUBLE_WIDTH_WIDTHS if double_width else SINGLE_CELL_WIDTHS
    return (
        len(character) == 1
        and character not in UNSAFE_ASCII_MARKS
        and character.isprintable()
        and not character.isspace()
        and unicodedata.ucd_3_2_0.category(character) != 'Cn'
        and unicodedata.category(character)[0] not in 'MCZ'
        and unicodedata.combining(character) == 0
        and unicodedata.normalize('NFKC', character) == character
        and unicodedata.bidirectional(character) not in REORDERING_BIDI_CLASSES
        and unicodedata.east_asian_width(character) in widths
    )


def _code_points(blocks: Sequence[tuple[int, int]]) -> list[str]:
    return [chr(code_point) for start, end in blocks for code_point in range(start, end + 1)]


def ascii_punctuation() -> list[str]:
    """Return tier 1: the safe ASCII punctuation beyond the core glyphs, in order.

    Returns:
        The 27 marks.

    Raises:
        ValueError: If the order list disagrees with ASCII's punctuation.

    """
    safe_marks = {
        character
        for code_point in range(0x21, 0x7F)
        if not (character := chr(code_point)).isalnum()
        and character not in CORE_GLYPHS
        and character not in UNSAFE_ASCII_MARKS
    }
    if safe_marks != set(ASCII_PUNCTUATION_ORDER) or len(ASCII_PUNCTUATION_ORDER) != len(
        safe_marks
    ):
        message = f'ASCII_PUNCTUATION_ORDER must list exactly {sorted(safe_marks)}'
        raise ValueError(message)
    return list(ASCII_PUNCTUATION_ORDER)


def accented_latin(*, blocks: Sequence[tuple[int, int]]) -> list[str]:
    """Return the Latin letters of some blocks, grouped by base letter.

    A letter's base is the single letter its Unicode name starts with (``LATIN SMALL LETTER A
    WITH GRAVE`` is under ``a``). Each base lists its lowercase letters then its capitals, as the
    core list does (``aA``). Letters with no single-letter base (``Æ``, ``Ð``) follow, by code
    point. Only letters qualify: no symbols, no digraph that NFKC splits.

    Args:
        blocks: Inclusive code-point ranges to draw from.

    Returns:
        The glyphs.

    """
    by_base: dict[str, list[str]] = {}
    others: list[str] = []
    for character in _code_points(blocks):
        name = unicodedata.name(character, '')
        if not name.startswith(('LATIN SMALL LETTER', 'LATIN CAPITAL LETTER')):
            continue
        if not is_allowed_glyph(character):
            continue
        match = LATIN_LETTER_NAME.match(name)
        if match is None:
            others.append(character)
            continue
        by_base.setdefault(match.group(1).lower(), []).append(character)
    ordered: list[str] = []
    for base in string.ascii_lowercase:
        group = by_base.get(base, [])
        ordered.extend(c for c in group if c.islower())
        ordered.extend(c for c in group if not c.islower())
    return ordered + others


def _alphabetical_pairs(characters: Sequence[str]) -> list[str]:
    """Order letters by their lowercase form, the lowercase letter before its capital.

    Returns:
        The characters, ordered.

    """
    return sorted(characters, key=lambda c: (ord(c.lower()), c.isupper(), ord(c)))


def greek_and_cyrillic(*, earlier: set[str], confusable: frozenset[str]) -> list[str]:
    """Return tier 3: the Greek and Cyrillic letters, less lookalikes of anything earlier.

    Args:
        earlier: Every glyph chosen before these.
        confusable: Characters to leave out as lookalikes.

    Returns:
        The glyphs: Greek, then Cyrillic.

    """

    def letters(blocks: Sequence[tuple[int, int]], prefix: str) -> list[str]:
        return _alphabetical_pairs([
            character
            for character in _code_points(blocks)
            if unicodedata.name(character, '').startswith(prefix)
            and unicodedata.category(character) in {'Lu', 'Ll'}
            and is_allowed_glyph(character)
            and character not in confusable
            and character not in earlier
        ])

    return letters(GREEK_BLOCK, 'GREEK') + letters(CYRILLIC_BLOCKS, 'CYRILLIC')


def other_single_cell(*, earlier: set[str], confusable: frozenset[str]) -> list[str]:
    """Return tier 4: Latin Extended Additional, then the hand-picked symbols.

    Args:
        earlier: Every glyph chosen before these.
        confusable: Characters to leave out as lookalikes.

    Returns:
        The glyphs.

    Raises:
        ValueError: If a hand-picked symbol breaks a glyph rule.

    """
    broken = [symbol for symbol in OTHER_SYMBOLS if not is_allowed_glyph(symbol)]
    if broken:
        message = f'OTHER_SYMBOLS breaks the glyph rules: {broken}'
        raise ValueError(message)
    additional = accented_latin(blocks=LATIN_EXTENDED_ADDITIONAL_BLOCK)
    return [
        character
        for character in [*additional, *OTHER_SYMBOLS]
        if character not in earlier and character not in confusable
    ]


def double_width() -> list[str]:
    """Return tier 5: CJK ideographs, then Hangul syllables, every one that passes the rules.

    Returns:
        The glyphs.

    """
    return [
        character
        for character in _code_points(DOUBLE_WIDTH_BLOCKS)
        if is_allowed_glyph(character, double_width=True)
    ]


def parse_confusables(*, text: str, earlier: set[str]) -> frozenset[str]:
    """Read Unicode's confusables.txt and return the characters that map to an earlier glyph.

    A data line holds the source code point, a semicolon, the target code points, a semicolon and
    a type, then a comment (``0430 ; 0061 ; MA # ...``).

    Args:
        text: The file's text.
        earlier: Glyphs chosen before the ones being filtered.

    Returns:
        The source characters whose single-character target is in ``earlier``.

    """
    found: set[str] = set()
    for line in text.splitlines():
        fields = line.split('#', maxsplit=1)[0].split(';')
        if len(fields) < SOURCE_AND_TARGET_FIELD_COUNT:
            continue
        source = ''.join(chr(int(part, 16)) for part in fields[0].split())
        target = ''.join(chr(int(part, 16)) for part in fields[1].split())
        if len(source) == 1 and target in earlier:
            found.add(source)
    return frozenset(found)


def build_tiers(*, confusables_text: str | None = None) -> dict[str, list[str]]:
    """Build every tier's glyphs, in order.

    Args:
        confusables_text: The text of Unicode's confusables.txt, if at hand.

    Returns:
        Tier name to its glyphs. Across the core and all tiers, every glyph is distinct.

    Raises:
        ValueError: If a glyph repeats.

    """
    earlier: set[str] = set(CORE_GLYPHS)
    tiers: dict[str, list[str]] = {}

    def add(name: str, glyphs: list[str]) -> None:
        tiers[name] = glyphs
        earlier.update(glyphs)

    def confusable_with_earlier() -> frozenset[str]:
        if confusables_text is None:
            return LOOKALIKES
        return LOOKALIKES | parse_confusables(text=confusables_text, earlier=earlier)

    add('ASCII_PUNCTUATION', ascii_punctuation())
    add('ACCENTED_LATIN', accented_latin(blocks=LATIN_BLOCKS))
    add(
        'GREEK_AND_CYRILLIC',
        greek_and_cyrillic(earlier=earlier, confusable=confusable_with_earlier()),
    )
    add(
        'OTHER_SINGLE_CELL',
        other_single_cell(earlier=earlier, confusable=confusable_with_earlier()),
    )
    tier_five = double_width()
    if earlier & set(tier_five):
        message = 'A double-width glyph repeats an earlier one'
        raise ValueError(message)
    tiers['DOUBLE_WIDTH'] = tier_five
    every_glyph = [*CORE_GLYPHS, *(glyph for glyphs in tiers.values() for glyph in glyphs)]
    if len(set(every_glyph)) != len(every_glyph):
        message = 'A glyph repeats'
        raise ValueError(message)
    return tiers


def compress_to_runs(*, glyphs: Sequence[str]) -> list[tuple[int, int]]:
    """Compress an ordered glyph list to inclusive runs of consecutive code points.

    Args:
        glyphs: The ordered glyphs.

    Returns:
        ``(first, last)`` pairs that, walked in order, give the glyphs back.

    """
    runs: list[tuple[int, int]] = []
    for glyph in glyphs:
        code_point = ord(glyph)
        if runs and runs[-1][1] + 1 == code_point:
            runs[-1] = (runs[-1][0], code_point)
        else:
            runs.append((code_point, code_point))
    return runs


def render_ranges(*, tiers: dict[str, list[str]]) -> str:
    """Render the ranges module's source.

    Args:
        tiers: Tier name to its glyphs.

    Returns:
        The module text.

    """
    lines = [
        '"""The frozen code-point runs the sprite glyph generators walk (generated).',
        '',
        'Written by ``uv run python -m scripts.build_sprite_glyphs --write``, which holds the',
        'rules, the lookalike exclusions and the reasons. Never edit by hand, and never reorder',
        "or remove: a run's glyphs are in saved sprite files. Appending (a new tier, or a run",
        'added at the end of one) is the only change allowed. The generators in ``glyphs.py``',
        "walk these as plain arithmetic and never ask Python's Unicode database anything, so",
        'every Python builds the same list.',
        '"""',
        '',
        '# The Unicode version the script derived them with; the runs only use characters',
        '# assigned since Unicode 3.2, so any newer data agrees',
        f"DERIVED_WITH_UNICODE_VERSION = '{unicodedata.unidata_version}'",
    ]
    for name in TIER_NAMES:
        runs = compress_to_runs(glyphs=tiers[name])
        lines.extend([
            '',
            f'# {len(tiers[name])} glyphs',
            f'{name}_RUNS: tuple[tuple[int, int], ...] = (',
        ])
        lines.extend(f'    (0x{start:04X}, 0x{end:04X}),' for start, end in runs)
        lines.append(')')
    return '\n'.join(lines) + '\n'


def main(argv: Sequence[str] | None = None) -> int:
    """Write or check the ranges module.

    Args:
        argv: Command-line arguments (default: sys.argv).

    Returns:
        0 on success, 1 when --check finds the file differs from the derived runs.

    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument('--write', action='store_true', help='rewrite glyph_ranges.py')
    parser.add_argument('--check', action='store_true', help='fail if glyph_ranges.py differs')
    parser.add_argument('--confusables', type=Path, help="Unicode's confusables.txt, if at hand")
    arguments = parser.parse_args(argv)

    confusables_text = (
        arguments.confusables.read_text(encoding='utf-8') if arguments.confusables else None
    )
    tiers = build_tiers(confusables_text=confusables_text)
    for name in TIER_NAMES:
        sys.stdout.write(f'{name}: {len(tiers[name])}\n')
    sys.stdout.write(f'total: {len(CORE_GLYPHS) + sum(len(g) for g in tiers.values())}\n')
    text = render_ranges(tiers=tiers)
    if arguments.write:
        RANGES_PATH.write_text(text, encoding='utf-8')
        return 0
    if arguments.check:
        # Compare the runs only, not the version note
        def without_version(source: str) -> list[str]:
            return [line for line in source.splitlines() if 'DERIVED_WITH' not in line]

        if without_version(RANGES_PATH.read_text(encoding='utf-8')) != without_version(text):
            sys.stdout.write(f'{RANGES_PATH} differs from the derived runs\n')
            return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
