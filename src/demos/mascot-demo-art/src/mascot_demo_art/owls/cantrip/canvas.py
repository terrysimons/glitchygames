"""Cantrip's canvas: a grid of palette characters (its frame), and the drawing steps on it.

The canvas is a ``canvas_bounds.GlyphGrid``, which makes every paint's bounds check (and records
the paints it drops while the triage tool measures). The ray-caster's own arrays (the glyphs and
which part each pixel shows) cover the canvas's bounds, and ``raycast.part_index_at`` reads them.
"""

from typing import TYPE_CHECKING, Final

from mascot_demo_art.canvas_bounds import GlyphGrid
from mascot_demo_art.owl_sprite import TRANSPARENCY_KEY, OwlFrame

if TYPE_CHECKING:
    from collections.abc import Sequence

# The glyph a pixel the owl does not cover keeps (the sprite's transparency key)
KEY: Final = TRANSPARENCY_KEY
# This owl's frame: every frame's size, its figure (0 to 31 on both axes) at the center
FRAME: Final = OwlFrame(width=32, height=40)
# The glyph that marks a pixel of an overlay art as empty (the art leaves what is under it)
EMPTY_GLYPH: Final = '.'

type Canvas = GlyphGrid


def put(canvas: Canvas, *, column: int, row: int, glyph: str) -> None:
    """Set one pixel (the canvas drops a pixel outside it)."""
    canvas.set(x=column, y=row, glyph=glyph)


def blit(
    canvas: Canvas,
    art: Sequence[str],
    *,
    column: int,
    row: int,
    behind: bool = False,
) -> None:
    """Draw an overlay art with its top-left at the given pixel; ``.`` leaves what is there.

    ``behind`` draws only where the canvas still holds the transparency key.
    """
    for offset_row, line in enumerate(art):
        for offset_column, glyph in enumerate(line):
            if glyph == EMPTY_GLYPH:
                continue
            target_column = column + offset_column
            target_row = row + offset_row
            if behind and canvas.get(x=target_column, y=target_row) != KEY:
                continue
            canvas.set(x=target_column, y=target_row, glyph=glyph)
