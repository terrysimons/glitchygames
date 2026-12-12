"""Constants for the sprites module."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    # The long list, built on first use (see __getattr__ below and glyphs.py)
    SPRITE_GLYPHS: str

# Default file format for saving sprites
DEFAULT_FILE_FORMAT = 'toml'

# The core glyphs: the first 64 of SPRITE_GLYPHS, one per color, as a static literal. They are
# what every sprite file written before the list grew uses, so they never change or reorder. A
# caller that means "the core 64" (not "every glyph") says so with this name or CORE_GLYPH_COUNT.
#
# This was once planned to grow by every Unicode letter not already here: each import walked all
# 1,114,112 codepoints (about 90 ms) to build that set, but the line adding it stayed commented
# out, so the set was never used. The long list is instead built on first use by small
# generators over frozen code-point runs (glyphs.py), never at import.
CORE_SPRITE_GLYPHS = '.aAbBcCdDeEfFgGhHiIjJkKlLmMnNoOpPqQrRsStTuUvVwWxXyYzZ0123456789@'
CORE_GLYPH_COUNT = 64


def __getattr__(name: str) -> str:
    """Build ``SPRITE_GLYPHS``, the whole glyph list, on its first use.

    ``from glitchygames.sprites.constants import SPRITE_GLYPHS`` still works: Python asks this
    function for a name the module lacks. The list is the core 64 followed by every tier's
    glyphs (about 39,000); building it costs a few milliseconds once, so importing the module
    stays free.

    Args:
        name: The attribute asked for.

    Returns:
        The glyph list, when ``name`` is ``SPRITE_GLYPHS``.

    Raises:
        AttributeError: For any other name.

    """
    if name == 'SPRITE_GLYPHS':
        from .glyphs import sprite_glyphs  # lazy on purpose, see the docstring

        return sprite_glyphs()
    message = f'module {__name__!r} has no attribute {name!r}'
    raise AttributeError(message)
