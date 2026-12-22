"""Draw a line with ``pygame.font``'s shaping (HarfBuzz) for scripts that need it.

Arabic, Devanagari and Thai letters change shape by their neighbors, and Hebrew and Arabic run
right to left. ``pygame.font`` shapes text when told its script (``set_script``) and direction
(``set_direction``); ``pygame.freetype`` does not. A line holding such a script is drawn by
``render_shaped_line``, which cuts it into direction runs (``line_runs``), shapes each run in its
own script and direction, and lays the runs out in the line's direction (the owner, 2026-12-06:
direction runs now).

The direction rule (a small subset of the Unicode bidirectional algorithm; full bidi, with
embedding levels, nesting and mirrored brackets, is sub-plan 6):

- A line is right to left when it has letters and every letter is from a right-to-left script
  (Arabic, Hebrew); otherwise it is left to right.
- In a left-to-right line, each stretch from a right-to-left letter to the last right-to-left
  letter before the next left-to-right letter is one right-to-left run: the spaces, digits and
  punctuation between two right-to-left letters belong to it, so "Hi سلام عليكم!" keeps its two
  Arabic words in one run, in their order. Every other character is left to right.
- A right-to-left run (or the whole of a right-to-left line) keeps each number (European or
  Arabic-Indic digits, joined by single ``.`` ``,`` or the Arabic separators) as a left-to-right
  run, placed among the run's other pieces right to left: "سلام ٤٥٦" reads ٤٥٦, not ٦٥٤.

Why this rule: it fixes what readers see first (a reversed word or number) with two regex
passes over the line, and it never moves a Latin or neutral character out of its place in a
left-to-right line. Where it differs from full bidi: a number right after an Arabic word in a
left-to-right line stays after it ("Hi سلام 12": full bidi puts 12 to the word's left), and
neutrals at the edge of a right-to-left run stay left to right.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pygame
import pygame.font
from pydantic import BaseModel, ConfigDict

from glitchygames.engine_context import ContextSlot, capture_dict_items, current_context
from glitchygames.fonts.capabilities import front_end_capabilities
from glitchygames.fonts.scripts import (
    RIGHT_TO_LEFT_SCRIPTS,
    SCRIPT_RANGES,
    SHAPED_SCRIPTS,
    character_ranges,
    scripts_in_text,
)

if TYPE_CHECKING:
    from pathlib import Path


# The pygame.font objects opened for shaping, per engine context, keyed on (font file, point
# size, script, direction): a game's own font wins in that game only, so two contexts never share
# an object (master decision 5). None as the file is pygame's default font.
SHAPED_FONTS_SLOT: ContextSlot[dict[tuple[Path | None, int, str | None, int], pygame.font.Font]] = (
    ContextSlot(
        name='glitchygames.fonts.shaping.fonts',
        factory=dict,
        capture=capture_dict_items,
    )
)

_SHAPING_SCRIPTS: frozenset[str] = SHAPED_SCRIPTS | RIGHT_TO_LEFT_SCRIPTS

# Any character of a shaped or right-to-left script (from SCRIPT_RANGES, never a second list):
# every text site asks needs_shaping for every line it draws, every frame, and a search costs
# about 0.1 microseconds where scanning each character against the ranges in Python cost 16
# (accented Latin) to 28 (Cyrillic) for 40 characters
SHAPING_CHARACTER_PATTERN: re.Pattern[str] = re.compile(
    f'[{character_ranges(scripts=_SHAPING_SCRIPTS)}]'
)

_LEFT_TO_RIGHT_LETTER = re.compile(
    f'[{character_ranges(scripts=set(SCRIPT_RANGES) - RIGHT_TO_LEFT_SCRIPTS)}]'
)
_RIGHT_TO_LEFT_LETTER = re.compile(f'[{character_ranges(scripts=RIGHT_TO_LEFT_SCRIPTS)}]')
# A right-to-left run of a left-to-right line: right-to-left letters, and whatever is not a
# letter of any script between two of them
_RIGHT_TO_LEFT_RUN = re.compile(
    f'{_RIGHT_TO_LEFT_LETTER.pattern}'
    f'(?:[^{character_ranges(scripts=SCRIPT_RANGES)}]*{_RIGHT_TO_LEFT_LETTER.pattern})*'
)
# A number inside a right-to-left run: decimal digits (European, Arabic-Indic and the rest),
# single separators between them (. , and the Arabic decimal and thousands separators)
_NUMBER = re.compile(r'\d(?:[.,\u066b\u066c]?\d)*')


# Left out of the measured text: the Alphabetic (Hebrew) and Arabic presentation forms. They
# stay in SCRIPT_RANGES, so a line written in them is detected and shaped, but shaping draws the
# font's own glyphs (chosen through its GSUB table), never these code points, and their ink is
# the base letters' on every shipped face (an invariant test in tests/fonts/test_font_manager.py),
# while measuring them cost the Arabic fixture 15 to 20 ms a font and size
INK_UNMEASURED_PRESENTATION_FORMS: range = range(0xFB1D, 0xFEFF + 1)

# Every character of every SCRIPT_RANGES range of a shaped or right-to-left script, from that
# table, but the presentation forms: ink_extent measures them, as pygame.font draws the lines
# holding them
SHAPING_SCRIPT_TEXT: str = ''.join(
    chr(code)
    for script in sorted(_SHAPING_SCRIPTS)
    for first, last in SCRIPT_RANGES[script]
    for code in range(first, last + 1)
    if code not in INK_UNMEASURED_PRESENTATION_FORMS
)


class ShapingRun(BaseModel):
    """A piece of a line shaped in one script and direction.

    Attributes:
        text: The run's characters, in reading (logical) order.
        script: The ISO 15924 code set on the font, or None for the font's default.
        direction: ``pygame.DIRECTION_LTR`` or ``pygame.DIRECTION_RTL``.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    text: str
    script: str | None
    direction: int


class ShapedLine(BaseModel):
    """A line drawn by the shaping helper, and where its baseline is.

    Attributes:
        surface: The render: pygame.font's line box, transparent behind the text.
        ascent: The rows from the render's top to its baseline (the shaped font's ascent).
    """

    model_config = ConfigDict(frozen=True, extra='forbid', arbitrary_types_allowed=True)

    surface: pygame.Surface
    ascent: int


def build_shapes_text() -> bool:
    """Tell whether this build shapes text (the front end's probe).

    Returns:
        True when lines holding a shaped or right-to-left script take the shaping path.
    """
    return front_end_capabilities().shapes_text


def needs_shaping(*, text: str) -> bool:
    """Tell whether a line takes the shaping path.

    Args:
        text: The line.

    Returns:
        True when the line holds a shaped or right-to-left script and this build shapes text.
    """
    if SHAPING_CHARACTER_PATTERN.search(text) is None:
        return False
    return build_shapes_text()


def line_runs(*, text: str) -> tuple[ShapingRun, ...]:
    """Cut a line into the runs it is drawn as, by the direction rule (module docstring).

    Args:
        text: The line.

    Returns:
        The runs, left to right as drawn; together they hold every character once. A line
        without right-to-left letters is one left-to-right run.
    """
    if _RIGHT_TO_LEFT_LETTER.search(text) is None:
        return (_left_to_right_run(text=text),)
    if _LEFT_TO_RIGHT_LETTER.search(text) is None:
        return _right_to_left_runs(text=text)
    runs: list[ShapingRun] = []
    position = 0
    for right_to_left in _RIGHT_TO_LEFT_RUN.finditer(text):
        if right_to_left.start() > position:
            runs.append(_left_to_right_run(text=text[position : right_to_left.start()]))
        runs.extend(_right_to_left_runs(text=right_to_left.group()))
        position = right_to_left.end()
    if position < len(text):
        runs.append(_left_to_right_run(text=text[position:]))
    return tuple(runs)


def _shaping_script(*, text: str) -> str | None:
    """Give the script a run is shaped in: its first shaped or right-to-left script, or None.

    Returns:
        The ISO 15924 code, or None (the font's default) when the run has neither.
    """
    return next((found for found in scripts_in_text(text=text) if found in _SHAPING_SCRIPTS), None)


def _left_to_right_run(*, text: str) -> ShapingRun:
    """Make a left-to-right run, shaped in its first shaping script (Devanagari, Thai) if any.

    Returns:
        The run.
    """
    return ShapingRun(text=text, script=_shaping_script(text=text), direction=pygame.DIRECTION_LTR)


def _right_to_left_runs(*, text: str) -> tuple[ShapingRun, ...]:
    """Cut a right-to-left stretch into its pieces: its numbers left to right, the rest not.

    One script (the stretch's first right-to-left one) shapes every piece.

    Returns:
        The pieces, left to right as drawn (the reverse of their reading order).
    """
    script = _shaping_script(text=text)
    pieces: list[ShapingRun] = []
    position = 0
    for number in _NUMBER.finditer(text):
        if number.start() > position:
            pieces.append(
                ShapingRun(
                    text=text[position : number.start()],
                    script=script,
                    direction=pygame.DIRECTION_RTL,
                )
            )
        pieces.append(
            ShapingRun(text=number.group(), script=script, direction=pygame.DIRECTION_LTR)
        )
        position = number.end()
    if position < len(text):
        pieces.append(
            ShapingRun(text=text[position:], script=script, direction=pygame.DIRECTION_RTL)
        )
    return tuple(reversed(pieces))


def shaped_font(
    *, font_file: Path | None, point_size: int, script: str | None, direction: int
) -> pygame.font.Font:
    """Open (once per engine context) the font a shaped run is drawn with.

    The script and direction are set on the new font before it is cached and never changed after
    (a cached font is never restyled in place: tests/test_shared_font_cache_guard.py), so each
    script and direction has its own font object.

    Args:
        font_file: The font file, or None for pygame's default font.
        point_size: The size in points.
        script: The ISO 15924 script code to shape for, or None for the font's default.
        direction: ``pygame.DIRECTION_LTR`` or ``pygame.DIRECTION_RTL``.

    Returns:
        The cached ``pygame.font.Font``.
    """
    fonts = current_context().value(slot=SHAPED_FONTS_SLOT)
    key = (font_file, point_size, script, direction)
    if key not in fonts:
        new_font = pygame.font.Font(font_file, point_size)
        if script is not None:
            new_font.set_script(script)
        new_font.set_direction(direction)
        fonts[key] = new_font
    return fonts[key]


def render_shaped_line(
    *,
    font_file: Path | None,
    point_size: int,
    text: str,
    color: tuple[int, ...],
    antialias: bool,
) -> ShapedLine:
    """Draw a line shaped: each direction run in its script and direction, laid out in order.

    A face without a run's script draws what it has (boxes), without error and without logging.
    Every run is drawn by the same file and size, so they share one baseline (its ascent).

    Args:
        font_file: The font file, or None for pygame's default font.
        point_size: The size in points.
        text: The line.
        color: The text color, passed to the render.
        antialias: Whether to smooth the edges.

    Returns:
        The rendered line and its baseline row.
    """
    runs = line_runs(text=text)
    fonts = [
        shaped_font(
            font_file=font_file, point_size=point_size, script=run.script, direction=run.direction
        )
        for run in runs
    ]
    ascent = fonts[0].get_ascent()
    if len(runs) == 1:
        return ShapedLine(surface=fonts[0].render(text, antialias, color), ascent=ascent)
    renders = [
        font.render(run.text, antialias, color) for font, run in zip(fonts, runs, strict=True)
    ]
    line = pygame.Surface(
        (
            sum(render.get_width() for render in renders),
            max(render.get_height() for render in renders),
        ),
        pygame.SRCALPHA,
    )
    left = 0
    for render in renders:
        # Runs never overlap: a plain blit copies each pixel (pygame keeps the source's alpha on
        # a transparent target, and an unsmoothed render's color key stays transparent)
        line.blit(render, (left, 0))
        left += render.get_width()
    return ShapedLine(surface=line, ascent=ascent)
