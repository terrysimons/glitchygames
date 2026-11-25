"""The clearing floor: moss, roots and stones, seen from above and drawn flat for the light.

Each floor piece is one material in two colors and the key: its base, and a slightly darker
outline all the way round (``outline_edges``), so its silhouette reads but no light direction is
baked in. The outline's color is chosen by rule (``outline.outline_color``: the darker NES color
nearest the base). The firefly's light gives it its shape (the design's 5.6: "the lit pieces
are stored as their base colors, unshaded"). Each drawing paints the piece's solid pixels in the
base glyph on a ``PieceCanvas``, and ``outline_edges`` recolors every pixel on its rim. Shapes
are computed, their ragged edges from ``noise``, so the same file is written on every run.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Final

from mascot_demo_art.forest.noise import value_noise
from mascot_demo_art.forest.outline import outline_color
from mascot_demo_art.forest.pieces import LIGHT_GRAY, MOSS_GREEN, TAN, PieceCanvas
from mascot_demo_art.owl_sprite import TRANSPARENCY_KEY

if TYPE_CHECKING:
    from mascot_demo_art.forest.pieces import RGB, ForestPiece, PieceArt

# Every floor piece's two glyphs: its base and its outline
BASE_GLYPH: Final = 'a'
OUTLINE_GLYPH: Final = 'd'
# The four pixels next to a pixel: a solid pixel with an empty one among them is on the rim
NEIGHBOR_STEPS: Final = ((1, 0), (-1, 0), (0, 1), (0, -1))

# The moss patch: an oval filling its piece, its edge ragged by up to MOSS_RAGGEDNESS of its
# radius over noise cells MOSS_EDGE_CELL_SIZE pixels across; inside, a pixel whose noise (cells
# MOSS_TUFT_CELL_SIZE across) is above MOSS_TUFT_THRESHOLD is a darker tuft
MOSS_RAGGEDNESS: Final = 0.3
MOSS_EDGE_CELL_SIZE: Final = 3.0
MOSS_EDGE_SEED: Final = 11
MOSS_TUFT_CELL_SIZE: Final = 2.0
MOSS_TUFT_THRESHOLD: Final = 0.72
MOSS_TUFT_SEED: Final = 12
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


def outline_edges(*, canvas: PieceCanvas) -> None:
    """Recolor every solid pixel on a shape's rim (an empty pixel beside it) as the outline.

    The same on every side, so the outline carries no light direction.

    Args:
        canvas: The piece's canvas: every pixel not the transparency key is solid.

    """
    piece = canvas.piece
    solid = {
        (x, y)
        for y in range(piece.height)
        for x in range(piece.width)
        if canvas.get(x=x, y=y) != TRANSPARENCY_KEY
    }
    for x, y in sorted(solid):
        if any((x + step_x, y + step_y) not in solid for step_x, step_y in NEIGHBOR_STEPS):
            canvas.paint(x=x, y=y, glyph=OUTLINE_GLYPH)


def flat_art(*, canvas: PieceCanvas, base: RGB) -> PieceArt:
    """Outline a flat shape and return it as its piece's art in its two colors.

    Args:
        canvas: The piece's canvas, its solid pixels painted in ``BASE_GLYPH`` (and any inner
            detail already in ``OUTLINE_GLYPH``).
        base: The material's color; its outline is ``outline_color(base=base)``.

    Returns:
        The art.

    """
    outline_edges(canvas=canvas)
    return canvas.art(palette={BASE_GLYPH: base, OUTLINE_GLYPH: outline_color(base=base)})


def draw_moss(*, piece: ForestPiece) -> PieceArt:
    """Draw a low, wide moss patch seen from above: a ragged oval with darker tufts inside.

    Args:
        piece: The moss piece (32x12).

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
            ragged = value_noise(x=x, y=y, cell_size=MOSS_EDGE_CELL_SIZE, seed=MOSS_EDGE_SEED)
            if across * across + down * down > 1 - MOSS_RAGGEDNESS * ragged:
                continue
            tuft = value_noise(x=x, y=y, cell_size=MOSS_TUFT_CELL_SIZE, seed=MOSS_TUFT_SEED)
            canvas.paint(x=x, y=y, glyph=BASE_GLYPH)
            if tuft > MOSS_TUFT_THRESHOLD:
                canvas.paint(x=x, y=y, glyph=OUTLINE_GLYPH)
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
    radius_x = piece.width / 2
    radius_y = piece.height / 2
    for y in range(piece.height):
        for x in range(piece.width):
            across = (x + 0.5 - radius_x) / radius_x
            down = (y + 0.5 - radius_y) / radius_y
            if across * across + down * down <= 1:
                canvas.paint(x=x, y=y, glyph=BASE_GLYPH)
    return flat_art(canvas=canvas, base=LIGHT_GRAY)
