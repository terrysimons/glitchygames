"""The glyphs a sprite file writes its colors with, and how many colors that allows.

A sprite file writes one glyph per color. ``SPRITE_GLYPHS`` is the long list: the 64 core glyphs
(``constants.CORE_SPRITE_GLYPHS``, a static literal) followed by one chunk per tier, in this
fixed order, every tier free of lookalikes of anything earlier:

1. the rest of safe ASCII punctuation (27 marks);
2. accented Latin, grouped by base letter (Latin-1, Latin Extended-A and B);
3. Greek and Cyrillic, less lookalikes;
4. other single-cell letters and symbols that read clearly apart;
5. double-width characters (CJK ideographs, Hangul syllables).

Each tier is a small generator that is pure arithmetic over the frozen code-point runs in
``glyph_ranges.py``: it never asks Python's Unicode database anything, so every Python (the
browser's included) builds the same list and one sprite saves the same on every machine.
``scripts/build_sprite_glyphs.py`` derives the runs once, by hand, with the Unicode data;
``tests/sprites/test_sprite_glyphs.py`` proves every generated glyph still meets every rule.
Appending is the only change ever allowed (a new tier, or a run added at the end of one): a
glyph's position is part of every saved sprite file.

Nothing is built at import. ``sprite_glyphs()`` builds the list on first use and caches it
(``constants.__getattr__`` serves it as ``SPRITE_GLYPHS``). The core list is not part of the
cache: ``CORE_SPRITE_GLYPHS`` is always there.
"""

from __future__ import annotations

from functools import cache
from typing import TYPE_CHECKING

from . import glyph_ranges
from .constants import CORE_SPRITE_GLYPHS

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

__all__ = [
    'SpriteGlyphLimitError',
    'accented_latin_glyphs',
    'ascii_punctuation_glyphs',
    'double_width_glyphs',
    'glyph_tier_counts',
    'glyphs_for_color_count',
    'greek_and_cyrillic_glyphs',
    'other_single_cell_glyphs',
    'sprite_glyphs',
]


def _glyphs_from_runs(runs: Sequence[tuple[int, int]]) -> str:
    """Walk frozen runs of code points (inclusive) in order.

    Args:
        runs: ``(first, last)`` pairs.

    Returns:
        The characters, one per code point.

    """
    return ''.join(chr(code_point) for first, last in runs for code_point in range(first, last + 1))


def ascii_punctuation_glyphs() -> str:
    """Return tier 1: the 27 safe ASCII marks beyond the core glyphs.

    Returns:
        The glyphs.

    """
    return _glyphs_from_runs(glyph_ranges.ASCII_PUNCTUATION_RUNS)


def accented_latin_glyphs() -> str:
    """Return tier 2: accented Latin, grouped by base letter.

    Returns:
        The glyphs.

    """
    return _glyphs_from_runs(glyph_ranges.ACCENTED_LATIN_RUNS)


def greek_and_cyrillic_glyphs() -> str:
    """Return tier 3: Greek and Cyrillic letters that do not look like an earlier glyph.

    Returns:
        The glyphs.

    """
    return _glyphs_from_runs(glyph_ranges.GREEK_AND_CYRILLIC_RUNS)


def other_single_cell_glyphs() -> str:
    """Return tier 4: other single-cell letters and symbols that read clearly apart.

    Returns:
        The glyphs.

    """
    return _glyphs_from_runs(glyph_ranges.OTHER_SINGLE_CELL_RUNS)


def double_width_glyphs() -> str:
    """Return tier 5: double-width ideographs and Hangul syllables.

    Returns:
        The glyphs.

    """
    return _glyphs_from_runs(glyph_ranges.DOUBLE_WIDTH_RUNS)


# The tiers in their fixed order; appending is the only change ever allowed
_TIER_GENERATORS: tuple[tuple[str, Callable[[], str]], ...] = (
    ('ascii punctuation', ascii_punctuation_glyphs),
    ('accented latin', accented_latin_glyphs),
    ('greek and cyrillic', greek_and_cyrillic_glyphs),
    ('other single cell', other_single_cell_glyphs),
    ('double width', double_width_glyphs),
)


@cache
def sprite_glyphs() -> str:
    """Return the whole glyph list: the core 64, then every tier in order.

    Built on first use and cached.

    Returns:
        The glyphs; the first 64 are ``CORE_SPRITE_GLYPHS``.

    """
    return CORE_SPRITE_GLYPHS + ''.join(generator() for _, generator in _TIER_GENERATORS)


def glyph_tier_counts() -> dict[str, int]:
    """Return how many glyphs each tier holds, the core first.

    Returns:
        Tier name to its glyph count.

    """
    counts = {'core': len(CORE_SPRITE_GLYPHS)}
    counts.update({name: len(generator()) for name, generator in _TIER_GENERATORS})
    return counts


class SpriteGlyphLimitError(ValueError):
    """More colors were asked for than the glyph list or the profile's budget allows.

    Attributes:
        color_count: How many colors were asked for.
        glyph_limit: How many glyphs the list holds.
        profile_name: The profile whose budget applies, or None.
        profile_limit: The profile's colors per sprite, or None.

    """

    def __init__(
        self,
        *,
        color_count: int,
        glyph_limit: int,
        profile_name: str | None = None,
        profile_limit: int | None = None,
    ) -> None:
        """Record the counts and name both limits in the message.

        Args:
            color_count: How many colors were asked for.
            glyph_limit: How many glyphs the list holds.
            profile_name: The profile whose budget applies, if one is known.
            profile_limit: The profile's colors per sprite, if one is known.

        """
        profile_text = (
            'no profile budget applies'
            if profile_limit is None
            else f"profile '{profile_name}' allows {profile_limit}"
        )
        super().__init__(
            f'Too many colors: {color_count} asked for; the glyph list holds {glyph_limit} '
            f'and {profile_text}'
        )
        self.color_count = color_count
        self.glyph_limit = glyph_limit
        self.profile_name = profile_name
        self.profile_limit = profile_limit


def glyphs_for_color_count(
    color_count: int,
    *,
    profile_name: str | None = None,
    profile_limit: int | None = None,
) -> str:
    """Return the first ``color_count`` glyphs, one per color, in the list's order.

    Args:
        color_count: How many colors need a glyph (including any the caller reserves).
        profile_name: The sprite's color profile, for the error message.
        profile_limit: The profile's colors per sprite; None for no budget (True Color).

    Returns:
        ``color_count`` distinct glyphs. The first 64 are always ``CORE_SPRITE_GLYPHS``.

    Raises:
        SpriteGlyphLimitError: If ``color_count`` exceeds the glyph list or the profile's budget.
        ValueError: If ``color_count`` is negative.

    """
    if color_count < 0:
        message = f'color_count must not be negative, got {color_count}'
        raise ValueError(message)
    glyph_limit = len(sprite_glyphs())
    if color_count > glyph_limit or (profile_limit is not None and color_count > profile_limit):
        raise SpriteGlyphLimitError(
            color_count=color_count,
            glyph_limit=glyph_limit,
            profile_name=profile_name,
            profile_limit=profile_limit,
        )
    return sprite_glyphs()[:color_count]
