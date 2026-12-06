"""Draw a whole line with ``pygame.font``'s shaping (HarfBuzz) for scripts that need it.

Arabic, Devanagari and Thai letters change shape by their neighbors, and Hebrew and Arabic run
right to left. ``pygame.font`` shapes a line when told its script (``set_script``) and direction
(``set_direction``); ``pygame.freetype`` does not. A line holding such a script is drawn whole by
``render_shaped_line``, never split into runs.

Reordering a line that mixes directions (bidi) is not done here: ``DIRECTION_RTL`` is set only when
every letter of the line is from a right-to-left script. A mixed line is drawn left to right, so its
Latin stays in reading order and its Arabic still joins.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pygame
import pygame.font

from glitchygames.engine_context import ContextSlot, current_context
from glitchygames.fonts.capabilities import front_end_capabilities
from glitchygames.fonts.scripts import (
    RIGHT_TO_LEFT_SCRIPTS,
    SCRIPT_RANGES,
    SHAPED_SCRIPTS,
    scripts_in_text,
)

if TYPE_CHECKING:
    from pathlib import Path

# The pygame.font objects opened for shaping, per engine context, keyed on (font file, point
# size, script, direction): a game's own font wins in that game only, so two contexts never share
# an object (master decision 5). None as the file is pygame's default font.
SHAPED_FONTS_SLOT: ContextSlot[dict[tuple[Path | None, int, str | None, int], pygame.font.Font]] = (
    ContextSlot(name='glitchygames.fonts.shaping.fonts', factory=dict)
)


# One character class of every SCRIPT_RANGES range of a shaped or right-to-left script, built
# from that table (never a second list): every text site asks needs_shaping for every line it
# draws, every frame, and a search costs about 0.1 microseconds where scanning each character
# against the ranges in Python cost 16 (accented Latin) to 28 (Cyrillic) for 40 characters
SHAPING_CHARACTER_PATTERN: re.Pattern[str] = re.compile(
    '['
    + ''.join(
        f'{re.escape(chr(first))}-{re.escape(chr(last))}'
        for script in sorted(SHAPED_SCRIPTS | RIGHT_TO_LEFT_SCRIPTS)
        for first, last in SCRIPT_RANGES[script]
    )
    + ']'
)


# Every character of every SCRIPT_RANGES range of a shaped or right-to-left script, from that
# table: ink_extent measures them, as pygame.font draws the lines holding them
SHAPING_SCRIPT_TEXT: str = ''.join(
    chr(code)
    for script in sorted(SHAPED_SCRIPTS | RIGHT_TO_LEFT_SCRIPTS)
    for first, last in SCRIPT_RANGES[script]
    for code in range(first, last + 1)
)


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


def line_direction(*, text: str) -> int:
    """Give the direction a line is drawn in.

    Args:
        text: The line.

    Returns:
        ``pygame.DIRECTION_RTL`` when the line has letters and every letter is from a
        right-to-left script (digits, spaces and punctuation are not letters); otherwise
        ``pygame.DIRECTION_LTR``.
    """
    return _direction_of(letter_scripts=scripts_in_text(text=text))


def _direction_of(*, letter_scripts: tuple[str, ...]) -> int:
    """Give the direction of a line holding these scripts (see ``line_direction``).

    Returns:
        ``pygame.DIRECTION_RTL`` or ``pygame.DIRECTION_LTR``.
    """
    if letter_scripts and all(script in RIGHT_TO_LEFT_SCRIPTS for script in letter_scripts):
        return pygame.DIRECTION_RTL
    return pygame.DIRECTION_LTR


def shaping_script(*, text: str) -> str | None:
    """Give the script a shaped line is drawn in.

    Args:
        text: The line.

    Returns:
        The first shaped or right-to-left script found in the line, or None when it has none.
    """
    return _shaping_script_of(letter_scripts=scripts_in_text(text=text))


def _shaping_script_of(*, letter_scripts: tuple[str, ...]) -> str | None:
    """Give the script a line holding these scripts is shaped in (see ``shaping_script``).

    Returns:
        The first shaped or right-to-left script, or None.
    """
    return next(
        (
            found
            for found in letter_scripts
            if found in SHAPED_SCRIPTS or found in RIGHT_TO_LEFT_SCRIPTS
        ),
        None,
    )


def shaped_font(
    *, font_file: Path | None, point_size: int, script: str | None, direction: int
) -> pygame.font.Font:
    """Open (once per engine context) the font a shaped line is drawn with.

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


def shaped_line_font(*, font_file: Path | None, point_size: int, text: str) -> pygame.font.Font:
    """Give the font a line is shaped with: in the line's script and direction.

    Args:
        font_file: The font file, or None for pygame's default font.
        point_size: The size in points.
        text: The line.

    Returns:
        The cached ``pygame.font.Font`` (its ascent is the shaped line's baseline row).
    """
    # The line is scanned for its scripts once, for both its script and its direction
    letter_scripts = scripts_in_text(text=text)
    return shaped_font(
        font_file=font_file,
        point_size=point_size,
        script=_shaping_script_of(letter_scripts=letter_scripts),
        direction=_direction_of(letter_scripts=letter_scripts),
    )


def render_shaped_line(
    *,
    font_file: Path | None,
    point_size: int,
    text: str,
    color: tuple[int, ...],
    antialias: bool,
) -> pygame.Surface:
    """Draw a whole line shaped, in its script and direction.

    The script is the first shaped or right-to-left script found in the line. A face without the
    line's script draws what it has (boxes), without error and without logging.

    Args:
        font_file: The font file, or None for pygame's default font.
        point_size: The size in points.
        text: The line.
        color: The text color, passed to the render.
        antialias: Whether to smooth the edges.

    Returns:
        The rendered line.
    """
    font = shaped_line_font(font_file=font_file, point_size=point_size, text=text)
    return font.render(text, antialias, color)
