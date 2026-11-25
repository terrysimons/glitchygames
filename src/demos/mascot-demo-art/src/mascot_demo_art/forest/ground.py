"""The clearing floor: moss, roots and stones, seen from above and drawn flat for the light.

Each floor piece is one material in two colors and the key: its base, and a slightly darker
outline all the way round, so its silhouette reads but no light direction is baked in. The
outline's color is chosen by rule (``outline.outline_color``). The firefly's light gives it its
shape (the design's 5.6: "the lit pieces are stored as their base colors, unshaded"). Each piece
is drawn through ``flat`` (the glyphs, the rim outline, the ragged oval the moss and the stone
share). Shapes are computed, their ragged edges from ``noise``, so the same file is written on
every run.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Final

from mascot_demo_art.forest.flat import (
    BASE_GLYPH,
    OvalClumps,
    OvalEdge,
    flat_art,
    paint_ragged_oval_with_clumps,
)
from mascot_demo_art.forest.pieces import LIGHT_GRAY, MOSS_GREEN, TAN, PieceCanvas

if TYPE_CHECKING:
    from mascot_demo_art.forest.pieces import ForestPiece, PieceArt

# The moss patch: an oval filling its piece, its edge ragged by up to 0.3 of its radius over
# noise cells 3 pixels across, with darker tufts inside (noise cells 2 across, above 0.72)
MOSS_EDGE: Final = OvalEdge(raggedness=0.3, cell_size=3.0, seed=11)
MOSS_TUFTS: Final = OvalClumps(cell_size=2.0, threshold=0.72, seed=12)
# The stone: a smooth oval filling its piece, with no tufts
STONE_EDGE: Final = OvalEdge(raggedness=0.0, cell_size=1.0, seed=0)
# The root, seen from above: it leaves its tree at the left ROOT_THICKEST pixels thick and tapers
# to ROOT_THINNEST at the right, its middle wandering ROOT_WANDER rows about the piece's middle
# row, one wave every ROOT_WAVE_COLUMNS columns (in radians). Its rootlets branch off at
# ROOTLET_COLUMNS, alternately toward the top and the bottom of the piece, two pixels thick,
# reaching ROOTLET_REACH columns further right as they go
ROOT_THICKEST: Final = 4
ROOT_THINNEST: Final = 2
ROOT_WANDER: Final = 1.2
ROOT_WAVE_COLUMNS: Final = 4.0
ROOTLET_COLUMNS: Final = (5, 11, 16)
ROOTLET_REACH: Final = 3


def draw_moss(*, piece: ForestPiece) -> PieceArt:
    """Draw a low, wide moss patch seen from above: a ragged oval with darker tufts inside.

    Args:
        piece: The moss piece (32x12).

    Returns:
        The art.

    """
    canvas = PieceCanvas(piece=piece)
    paint_ragged_oval_with_clumps(canvas=canvas, edge=MOSS_EDGE, clumps=MOSS_TUFTS)
    return flat_art(canvas=canvas, base=MOSS_GREEN)


def root_middle_row(*, piece: ForestPiece, x: int) -> float:
    """Return the row the root's middle runs along in a column.

    Returns:
        The row (a real number).

    """
    return (piece.height - 1) / 2 + ROOT_WANDER * math.sin(x / ROOT_WAVE_COLUMNS)


def draw_roots(*, piece: ForestPiece) -> PieceArt:
    """Draw a root seen from above, tapering left to right, rootlets branching both ways.

    Args:
        piece: The roots piece (24x8).

    Returns:
        The art.

    """
    canvas = PieceCanvas(piece=piece)
    for x in range(piece.width):
        thickness = ROOT_THICKEST - (ROOT_THICKEST - ROOT_THINNEST) * x / (piece.width - 1)
        middle = root_middle_row(piece=piece, x=x)
        canvas.line(
            start=(x, round(middle - thickness / 2)),
            end=(x, round(middle + thickness / 2) - 1),
            glyph=BASE_GLYPH,
        )
    for index, column in enumerate(ROOTLET_COLUMNS):
        start_row = round(root_middle_row(piece=piece, x=column))
        end_row = 0 if index % 2 == 0 else piece.height - 1
        for offset in range(2):
            canvas.line(
                start=(column + offset, start_row),
                end=(column + offset + ROOTLET_REACH, end_row),
                glyph=BASE_GLYPH,
            )
    return flat_art(canvas=canvas, base=TAN)


def draw_stones(*, piece: ForestPiece) -> PieceArt:
    """Draw a rounded stone filling its piece: the pixels inside an ellipse.

    Args:
        piece: The stones piece (8x6).

    Returns:
        The art.

    """
    canvas = PieceCanvas(piece=piece)
    paint_ragged_oval_with_clumps(canvas=canvas, edge=STONE_EDGE, clumps=None)
    return flat_art(canvas=canvas, base=LIGHT_GRAY)
