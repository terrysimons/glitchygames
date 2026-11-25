"""The forest's backdrop: the night forest behind the clearing, its shading painted in.

The backdrop fills the forest's 320x180 native pixels and is never lit (the design's 5.3), so its
night shading is baked in (5.6), in the dark blue-greens of the NES palette: a sky darkening
upward behind far trunk silhouettes, the canopy's leaf clumps across the top (lighter on their
upper side, as if the moon caught them), a band of mist drifting through the trunks, and the
clearing floor below. Gradients are ordered dithers (``dither_shows``), so the backdrop keeps its
few colors. Every shape is computed, never random: the same file is written on every run.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from mascot_demo_art.forest.pieces import (
    BLACK,
    DARK_GREEN,
    DEEP_TEAL,
    GREEN,
    TEAL,
    PieceCanvas,
)

if TYPE_CHECKING:
    from mascot_demo_art.forest.pieces import ForestPiece, PieceArt

BLACK_GLYPH: Final = 'k'
DEEP_TEAL_GLYPH: Final = 't'
DARK_GREEN_GLYPH: Final = 'g'
GREEN_GLYPH: Final = 'G'
MIST_GLYPH: Final = 'm'

# The 4x4 ordered-dither thresholds (Bayer's matrix): a pixel shows the second color of a
# gradient when the gradient's fraction there is above its threshold / 16
DITHER_THRESHOLDS: Final = ((0, 8, 2, 10), (12, 4, 14, 6), (3, 11, 1, 9), (15, 7, 13, 5))
DITHER_LEVELS: Final = 16

# The sky: black at the top, deep teal from SKY_TEAL_ROW down to the floor
SKY_TEAL_ROW: Final = 90
# The clearing floor: from FLOOR_ROW down, deep teal fading to dark green by FLOOR_GREEN_ROW, with
# a sparse speckle of green (a pixel where (x * 7 + y * 13) % FLOOR_SPECKLE_SPACING is 0)
FLOOR_ROW: Final = 120
FLOOR_GREEN_ROW: Final = 150
FLOOR_SPECKLE_SPACING: Final = 23
# The far trunks: (center column, width), each from TRUNK_TOP_ROW to its foot at TRUNK_FOOT_ROW,
# flaring a pixel each side over its last TRUNK_FLARE_ROWS rows; a trunk at least
# RIMMED_TRUNK_WIDTH wide is nearer, and the moon catches its left side
TRUNKS: Final = ((18, 10), (61, 6), (97, 12), (142, 7), (188, 9), (226, 5), (259, 11), (301, 8))
TRUNK_TOP_ROW: Final = 16
TRUNK_FOOT_ROW: Final = 124
TRUNK_FLARE_ROWS: Final = 4
RIMMED_TRUNK_WIDTH: Final = 8
# The canopy: CANOPY_CLUMPS leaf clumps along the top, CANOPY_SPACING columns apart, each an
# ellipse whose upper CANOPY_LIT_FRACTION is lit; above CANOPY_BASE_ROW the canopy is solid
CANOPY_CLUMPS: Final = 15
CANOPY_SPACING: Final = 23
CANOPY_LIT_FRACTION: Final = 0.35
CANOPY_BASE_ROW: Final = 6
# The mist: a band centered on MIST_ROW, MIST_HALF_HEIGHT rows each way, densest at its middle
MIST_ROW: Final = 105
MIST_HALF_HEIGHT: Final = 9
MIST_DENSITY: Final = 0.55


def dither_shows(*, x: int, y: int, fraction: float) -> bool:
    """Return whether a gradient's second color shows at a pixel (an ordered dither).

    Args:
        x: The pixel's column.
        y: The pixel's row.
        fraction: How much of the second color the gradient holds there, 0 to 1.

    Returns:
        True where the second color is painted.

    """
    return DITHER_THRESHOLDS[y % 4][x % 4] < fraction * DITHER_LEVELS


def paint_sky_and_floor(*, canvas: PieceCanvas) -> None:
    """Fill every pixel: the sky above the floor row, the clearing floor below it."""
    piece = canvas.piece
    for y in range(piece.height):
        for x in range(piece.width):
            if y < FLOOR_ROW:
                teal = dither_shows(x=x, y=y, fraction=min(1.0, y / SKY_TEAL_ROW))
                glyph = DEEP_TEAL_GLYPH if teal else BLACK_GLYPH
            else:
                fraction = min(1.0, (y - FLOOR_ROW) / (FLOOR_GREEN_ROW - FLOOR_ROW))
                glyph = (
                    DARK_GREEN_GLYPH
                    if dither_shows(x=x, y=y, fraction=fraction)
                    else (DEEP_TEAL_GLYPH)
                )
                if (x * 7 + y * 13) % FLOOR_SPECKLE_SPACING == 0:
                    glyph = GREEN_GLYPH
            canvas.paint(x=x, y=y, glyph=glyph)


def paint_trunks(*, canvas: PieceCanvas) -> None:
    """Paint the far trunks' silhouettes, the nearer ones rimmed on their left by the moon."""
    for center, width in TRUNKS:
        left = center - width // 2
        for y in range(TRUNK_TOP_ROW, TRUNK_FOOT_ROW):
            flare = 1 if y >= TRUNK_FOOT_ROW - TRUNK_FLARE_ROWS else 0
            canvas.line(
                start=(left - flare, y), end=(left + width - 1 + flare, y), glyph=BLACK_GLYPH
            )
            if width >= RIMMED_TRUNK_WIDTH:
                canvas.paint(x=left - flare, y=y, glyph=DARK_GREEN_GLYPH)


def paint_canopy(*, canvas: PieceCanvas) -> None:
    """Paint the canopy: a solid top edge and leaf clumps, lit on their upper side."""
    piece = canvas.piece
    for y in range(CANOPY_BASE_ROW):
        canvas.line(start=(0, y), end=(piece.width - 1, y), glyph=BLACK_GLYPH)
    for index in range(CANOPY_CLUMPS):
        center_x = index * CANOPY_SPACING + (index * 37) % 11
        center_y = 8 + (index * 5) % 14
        radius_x = 14 + (index * 7) % 8
        radius_y = 7 + (index * 3) % 5
        for y in range(center_y - radius_y, center_y + radius_y + 1):
            down = (y - center_y) / radius_y
            for x in range(center_x - radius_x, center_x + radius_x + 1):
                across = (x - center_x) / radius_x
                if across * across + down * down > 1:
                    continue
                lit = (y - (center_y - radius_y)) < CANOPY_LIT_FRACTION * 2 * radius_y
                shaded = down > 0 and dither_shows(x=x, y=y, fraction=down)
                glyph = GREEN_GLYPH if lit else DARK_GREEN_GLYPH
                canvas.paint(x=x, y=y, glyph=BLACK_GLYPH if shaded else glyph)


def paint_mist(*, canvas: PieceCanvas) -> None:
    """Dither a band of mist over the trunks, densest at its middle row."""
    piece = canvas.piece
    for y in range(MIST_ROW - MIST_HALF_HEIGHT, MIST_ROW + MIST_HALF_HEIGHT + 1):
        density = MIST_DENSITY * (1 - abs(y - MIST_ROW) / MIST_HALF_HEIGHT)
        for x in range(piece.width):
            if dither_shows(x=x, y=y, fraction=density):
                canvas.paint(x=x, y=y, glyph=MIST_GLYPH)


def draw_backdrop(*, piece: ForestPiece) -> PieceArt:
    """Draw the night forest behind the clearing, back to front.

    Args:
        piece: The backdrop piece (320x180).

    Returns:
        The art.

    """
    canvas = PieceCanvas(piece=piece)
    paint_sky_and_floor(canvas=canvas)
    paint_trunks(canvas=canvas)
    paint_canopy(canvas=canvas)
    paint_mist(canvas=canvas)
    return canvas.art(
        palette={
            BLACK_GLYPH: BLACK,
            DEEP_TEAL_GLYPH: DEEP_TEAL,
            DARK_GREEN_GLYPH: DARK_GREEN,
            GREEN_GLYPH: GREEN,
            MIST_GLYPH: TEAL,
        }
    )
