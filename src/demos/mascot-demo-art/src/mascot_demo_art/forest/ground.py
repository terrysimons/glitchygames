"""The clearing floor: moss, roots and stones, drawn flat for the light to shape.

Each floor piece is one material in three colors and the key: its base, a darker edge along its
underside and a lighter edge along its top (``shade_edges``), and nothing more, so the firefly's
light gives it its shape (the design's 5.6: "the lit pieces are stored as their base colors,
unshaded"). Each drawing paints the piece's solid pixels in the base glyph on a ``PieceCanvas``,
and ``shade_edges`` recolors the rims. Every shape is computed, never random, so the same file is
written on every run.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Final

from mascot_demo_art.forest.pieces import (
    DARK_BROWN,
    DARK_GREEN,
    GRAY,
    LEAF_GREEN,
    LIGHT_GRAY,
    MOSS_GREEN,
    OCHRE,
    SAND,
    WHITE,
    PieceCanvas,
)

if TYPE_CHECKING:
    from mascot_demo_art.forest.pieces import RGB, ForestPiece, PieceArt

# Every floor piece's three glyphs: its base, its darker edge and its lighter edge
BASE_GLYPH: Final = 'a'
DARKER_GLYPH: Final = 'd'
LIGHTER_GLYPH: Final = 'l'

# The moss mound: its tallest point and the tufts along its top (every few columns a pixel higher)
MOSS_PEAK_HEIGHT: Final = 11
MOSS_TUFT_SPACING: Final = 5
MOSS_TUFT_COLUMN: Final = 2
# The root: the row its top runs along, how thick it is, how far it wanders up and down, how many
# columns one wave takes, and the columns its two rootlets (two pixels wide) leave it from
ROOT_TOP_ROW: Final = 2
ROOT_THICKNESS: Final = 3
ROOT_WANDER: Final = 1.5
ROOT_WAVE_COLUMNS: Final = 3.0
ROOTLET_COLUMNS: Final = (6, 16)


def shade_edges(*, canvas: PieceCanvas) -> None:
    """Recolor a flat shape's rims: the lighter edge on top, the darker edge underneath.

    A base pixel with the key above it is the top edge; one with the key below it, the underside
    (which wins where both are true: a one-pixel-thin part reads as underside). Every other base
    pixel stays the base.

    Args:
        canvas: The piece's canvas, its solid pixels painted in ``BASE_GLYPH``.

    """
    piece = canvas.piece
    solid = {
        (x, y)
        for y in range(piece.height)
        for x in range(piece.width)
        if canvas.get(x=x, y=y) == BASE_GLYPH
    }
    for x, y in sorted(solid):
        if (x, y + 1) not in solid:
            canvas.paint(x=x, y=y, glyph=DARKER_GLYPH)
        elif (x, y - 1) not in solid:
            canvas.paint(x=x, y=y, glyph=LIGHTER_GLYPH)


def flat_art(*, canvas: PieceCanvas, base: RGB, darker: RGB, lighter: RGB) -> PieceArt:
    """Shade a flat shape's edges and return it as its piece's art in its three colors.

    Args:
        canvas: The piece's canvas, its solid pixels painted in ``BASE_GLYPH``.
        base: The material's color.
        darker: Its underside's.
        lighter: Its top edge's.

    Returns:
        The art.

    """
    shade_edges(canvas=canvas)
    return canvas.art(palette={BASE_GLYPH: base, DARKER_GLYPH: darker, LIGHTER_GLYPH: lighter})


def draw_moss(*, piece: ForestPiece) -> PieceArt:
    """Draw a low moss mound: a half-ellipse along the bottom, tufted along its top.

    Args:
        piece: The moss piece (32x12).

    Returns:
        The art.

    """
    canvas = PieceCanvas(piece=piece)
    half_width = piece.width / 2
    for x in range(piece.width):
        across = (x + 0.5 - half_width) / half_width
        height = round(MOSS_PEAK_HEIGHT * math.sqrt(1 - across * across))
        if height and x % MOSS_TUFT_SPACING == MOSS_TUFT_COLUMN:
            height += 1
        canvas.line(start=(x, piece.height - height), end=(x, piece.height - 1), glyph=BASE_GLYPH)
    return flat_art(canvas=canvas, base=MOSS_GREEN, darker=DARK_GREEN, lighter=LEAF_GREEN)


def draw_roots(*, piece: ForestPiece) -> PieceArt:
    """Draw a root wandering across, three pixels thick, with two rootlets reaching down.

    Args:
        piece: The roots piece (24x8).

    Returns:
        The art.

    """
    canvas = PieceCanvas(piece=piece)
    for x in range(piece.width):
        row = ROOT_TOP_ROW + round(ROOT_WANDER * math.sin(x / ROOT_WAVE_COLUMNS))
        canvas.line(start=(x, row), end=(x, row + ROOT_THICKNESS - 1), glyph=BASE_GLYPH)
    for column in ROOTLET_COLUMNS:
        start_row = ROOT_TOP_ROW + round(ROOT_WANDER * math.sin(column / ROOT_WAVE_COLUMNS))
        for offset in range(2):
            canvas.line(
                start=(column + offset, start_row + 1),
                end=(column + offset + piece.height - start_row - 2, piece.height - 1),
                glyph=BASE_GLYPH,
            )
    return flat_art(canvas=canvas, base=OCHRE, darker=DARK_BROWN, lighter=SAND)


def draw_stones(*, piece: ForestPiece) -> PieceArt:
    """Draw a rounded stone filling its piece: the pixels inside an ellipse.

    Args:
        piece: The stones piece (8x6).

    Returns:
        The art.

    """
    canvas = PieceCanvas(piece=piece)
    radius_x = piece.width / 2
    radius_y = piece.height / 2
    for y in range(piece.height):
        for x in range(piece.width):
            across = (x + 0.5 - radius_x) / radius_x
            down = (y + 0.5 - radius_y) / radius_y
            if across * across + down * down <= 1:
                canvas.paint(x=x, y=y, glyph=BASE_GLYPH)
    return flat_art(canvas=canvas, base=LIGHT_GRAY, darker=GRAY, lighter=WHITE)
