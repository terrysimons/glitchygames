"""The forest's backdrop: a night clearing seen from above at an angle, its shading painted in.

The owl walks and flies in eight directions over the ground, so the forest is seen in
three-quarter view (the design's 5.1; its 6, decision 1): most of the backdrop is the clearing
floor, and the forest stands around its far edge. From the top down:

- the canopy seen from above: overlapping tree crowns with black gaps, their tops catching a
  little moonlight;
- short trunk stubs under the crowns, standing on a high, ragged tree line (``tree_line_row``:
  rows 36 to 54 across the middle, dipping toward the left and right edges to enclose the
  clearing). Full-height trunks are separate pieces (FAR and MIDDLE), drawn over the backdrop;
- mist at ground level, hugging the tree line and dissolving into the floor;
- the floor, about three quarters of the backdrop: darkest at the tree line, lightening toward
  the viewer, a faintly lighter moonlit oval in the clearing, its texture finer and sparser at
  the back and in larger clusters at the front.

The backdrop is never lit (5.3), so its night shading is baked in (5.6), in the dark blue-greens
of the NES palette; gradients are ordered dithers (``dither_shows``) and scattered texture comes
from ``noise``, so every build writes the same file.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from mascot_demo_art.forest.flat import ellipse_distance
from mascot_demo_art.forest.noise import hash_unit, value_noise
from mascot_demo_art.forest.pieces import (
    BACKDROP,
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

# Each use of the noise has its own seed, so no two patterns line up
TREE_LINE_SEED: Final = 1
TREE_SEED: Final = 2
CROWN_EDGE_SEED: Final = 3
CROWN_LEAF_SEED: Final = 4
MIST_SEED: Final = 5
MIST_SPARKLE_SEED: Final = 6
FLOOR_CLUSTER_SEED: Final = 7
FLOOR_SPECK_SEED: Final = 8

# The tree line: where the far trees' feet meet the floor. Across the middle it wanders
# TREE_LINE_STAGGER rows either side of TREE_LINE_ROW (36 to 54), over noise cells
# TREE_LINE_CELL_SIZE columns wide; within EDGE_FRAMING_COLUMNS of the left or right edge it dips
# up to EDGE_FRAMING_DEPTH rows lower (feet around rows 60 to 80 at the very edges), easing in
TREE_LINE_ROW: Final = 45
TREE_LINE_STAGGER: Final = 9
TREE_LINE_CELL_SIZE: Final = 14
EDGE_FRAMING_COLUMNS: Final = 30
EDGE_FRAMING_DEPTH: Final = 26
EDGE_FRAMING_EASING: Final = 1.5

# The far trees: one every TREE_SPACING columns (from TREE_FIRST_COLUMN, some past each edge so
# the crowns reach it), each nudged up to TREE_JITTER columns either way. A trunk stub is
# STUB_SHORTEST to STUB_SHORTEST + STUB_EXTRA rows tall and STUB_NARROWEST to STUB_NARROWEST +
# STUB_EXTRA_WIDTH pixels wide, flaring a pixel each side over its last STUB_FLARE_ROWS rows. A
# crown's radius across is CROWN_SMALLEST to CROWN_SMALLEST + CROWN_EXTRA, its radius down
# CROWN_FORESHORTENING of that (seen at an angle), its center CROWN_OVERLAP of its radius down
# above the stub's top, so the crown hides the stub's top
TREE_SPACING: Final = 13
TREE_FIRST_COLUMN: Final = -10
TREE_COUNT: Final = 27
TREE_JITTER: Final = 5
STUB_SHORTEST: Final = 15
STUB_EXTRA: Final = 15
STUB_NARROWEST: Final = 3
STUB_EXTRA_WIDTH: Final = 3
STUB_FLARE_ROWS: Final = 2
CROWN_SMALLEST: Final = 11
CROWN_EXTRA: Final = 6
CROWN_FORESHORTENING: Final = 0.8
CROWN_OVERLAP: Final = 0.75
# A crown's edge is ragged by up to CROWN_RAGGEDNESS of its radius, over noise cells
# CROWN_EDGE_CELL_SIZE pixels across. Its upper CROWN_LIT_FRACTION (of its height from the top)
# catches the moon: dark green with a CROWN_LIT_TEAL share of deep teal. Below, dark green darkens
# to black toward its underside, up to CROWN_SHADE share of black; CROWN_LEAF_GAPS of its pixels
# are black gaps between leaves
CROWN_RAGGEDNESS: Final = 0.18
CROWN_EDGE_CELL_SIZE: Final = 4.0
CROWN_LIT_FRACTION: Final = 0.3
CROWN_LIT_TEAL: Final = 0.2
CROWN_SHADE: Final = 0.85
CROWN_LEAF_GAPS: Final = 0.08

# The mist: from MIST_ABOVE rows above the tree line to MIST_BELOW rows below it, thickest
# MIST_PEAK_OFFSET rows below the line and thinning to nothing over MIST_REACH rows either way,
# in patches MIST_CELL_SIZE pixels across. Where it shows, the dark becomes deep teal; teal
# glints in it, sparse (at most MIST_SPARKLE of its pixels). At its thickest, MIST_DENSITY of the
# dark turns deep teal
MIST_ABOVE: Final = 9
MIST_BELOW: Final = 13
MIST_PEAK_OFFSET: Final = 2
MIST_REACH: Final = 9
MIST_CELL_SIZE: Final = 10.0
MIST_SPARKLE: Final = 0.12
MIST_DENSITY: Final = 0.7

# The floor's tone, from 0 at the tree line to 1 at the bottom row: black to deep teal until
# FLOOR_DEEP_TEAL_LEVEL, deep teal to dark green until FLOOR_DARK_GREEN_LEVEL, then dark green
FLOOR_DEEP_TEAL_LEVEL: Final = 0.3
FLOOR_DARK_GREEN_LEVEL: Final = 0.85
# The moonlit clearing: an oval (2.5:1) centered on the clearing, lifting the tone by up to
# MOONLIGHT_LIFT at its center
MOONLIGHT_CENTER: Final = (160, 110)
MOONLIGHT_RADII: Final = (85, 34)
MOONLIGHT_LIFT: Final = 0.12
# The floor's texture: fine noise (cells FLOOR_FINE_CELL_SIZE pixels across) at the tree line,
# blending into coarse noise (cells FLOOR_COARSE_CELL_SIZE across) toward the bottom, so specks
# at the back and larger clusters at the front; a pixel is texture where the noise is above
# FLOOR_CLUSTER_THRESHOLD (lowered by FLOOR_CLUSTER_DENSER toward the front). In the dark green
# front, FLOOR_GREEN_SPECKS of the texture is green; elsewhere past the back's fade, texture is
# deep teal, but FLOOR_BLACK_SPECKS of it black (more black reads as holes punched in the floor)
FLOOR_FINE_CELL_SIZE: Final = 1.5
FLOOR_COARSE_CELL_SIZE: Final = 2.5
FLOOR_CLUSTER_THRESHOLD: Final = 0.8
FLOOR_CLUSTER_DENSER: Final = 0.08
FLOOR_GREEN_SPECKS: Final = 0.5
FLOOR_BLACK_SPECKS: Final = 0.1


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


def tree_line_row(*, x: int) -> int:
    """Return the row where the far trees' feet meet the floor, in a column of the backdrop.

    Args:
        x: The column (any; past the edges the framing dip stays at its deepest).

    Returns:
        The row: from it down, the column is floor.

    """
    stagger = value_noise(x=x, y=0, cell_size=TREE_LINE_CELL_SIZE, seed=TREE_LINE_SEED) * 2 - 1
    distance_from_edge = max(0, min(x, BACKDROP.width - 1 - x))
    framing = max(0, EDGE_FRAMING_COLUMNS - distance_from_edge) / EDGE_FRAMING_COLUMNS
    return round(
        TREE_LINE_ROW
        + stagger * TREE_LINE_STAGGER
        + framing**EDGE_FRAMING_EASING * EDGE_FRAMING_DEPTH
    )


def floor_glyph(*, x: int, y: int, line: int, height: int) -> str:
    """Return the floor's glyph at a pixel at or below its column's tree line.

    Args:
        x: The column.
        y: The row.
        line: The column's tree line row.
        height: The backdrop's height.

    Returns:
        The glyph.

    """
    depth = (y - line) / (height - line)
    center_x, center_y = MOONLIGHT_CENTER
    radius_x, radius_y = MOONLIGHT_RADII
    # A falloff, not an edge: the glow fades smoothly with this squared distance, and no pixel is
    # in or out of it, so it keeps its own measure rather than flat.ellipse_distance's edge test
    moon_distance = ((x - center_x) / radius_x) ** 2 + ((y - center_y) / radius_y) ** 2
    level = depth + MOONLIGHT_LIFT * max(0.0, 1 - moon_distance)
    fine = value_noise(x=x, y=y, cell_size=FLOOR_FINE_CELL_SIZE, seed=FLOOR_CLUSTER_SEED)
    coarse = value_noise(x=x, y=y, cell_size=FLOOR_COARSE_CELL_SIZE, seed=FLOOR_CLUSTER_SEED)
    cluster = fine + (coarse - fine) * depth
    textured = cluster > FLOOR_CLUSTER_THRESHOLD - FLOOR_CLUSTER_DENSER * depth
    if level < FLOOR_DEEP_TEAL_LEVEL:
        fraction = level / FLOOR_DEEP_TEAL_LEVEL
        teal = dither_shows(x=x, y=y, fraction=fraction) and not textured
        return DEEP_TEAL_GLYPH if teal else BLACK_GLYPH
    if textured:
        speck = hash_unit(x=x, y=y, seed=FLOOR_SPECK_SEED)
        if level >= FLOOR_DARK_GREEN_LEVEL and speck < FLOOR_GREEN_SPECKS:
            return GREEN_GLYPH
        return BLACK_GLYPH if speck > 1 - FLOOR_BLACK_SPECKS else DEEP_TEAL_GLYPH
    if level < FLOOR_DARK_GREEN_LEVEL:
        fraction = (level - FLOOR_DEEP_TEAL_LEVEL) / (
            FLOOR_DARK_GREEN_LEVEL - FLOOR_DEEP_TEAL_LEVEL
        )
        return DARK_GREEN_GLYPH if dither_shows(x=x, y=y, fraction=fraction) else DEEP_TEAL_GLYPH
    return DARK_GREEN_GLYPH


def paint_forest_floor(*, canvas: PieceCanvas) -> None:
    """Fill every pixel: the dark beneath the canopy above the tree line, the floor below it."""
    piece = canvas.piece
    for x in range(piece.width):
        line = tree_line_row(x=x)
        for y in range(piece.height):
            glyph = (
                floor_glyph(x=x, y=y, line=line, height=piece.height) if y >= line else BLACK_GLYPH
            )
            canvas.paint(x=x, y=y, glyph=glyph)


def tree_value(*, index: int, part: int) -> float:
    """Return one of a far tree's hashed values in [0, 1] (its jitter, stub, crown).

    Args:
        index: The tree's number.
        part: Which of its values.

    Returns:
        The value.

    """
    return hash_unit(x=index, y=part, seed=TREE_SEED)


def paint_stub(*, canvas: PieceCanvas, center: int, foot: int, height: int, width: int) -> None:
    """Paint a trunk stub: deep teal bark, its right side in shadow, flared at its foot."""
    left = center - width // 2
    for y in range(foot - height, foot):
        flare = 1 if y >= foot - STUB_FLARE_ROWS else 0
        canvas.line(
            start=(left - flare, y), end=(left + width - 1 + flare, y), glyph=DEEP_TEAL_GLYPH
        )
        canvas.paint(x=left + width - 1 + flare, y=y, glyph=BLACK_GLYPH)


def crown_glyph(*, x: int, y: int, top: int, height: int) -> str:
    """Return a crown's glyph at a pixel inside it: moonlit at the top, darkening below.

    Args:
        x: The column.
        y: The row.
        top: The crown's top row.
        height: The crown's height in rows.

    Returns:
        The glyph.

    """
    if hash_unit(x=x, y=y, seed=CROWN_LEAF_SEED) < CROWN_LEAF_GAPS:
        return BLACK_GLYPH
    down = (y - top) / height
    if down < CROWN_LIT_FRACTION:
        teal = dither_shows(x=x, y=y, fraction=CROWN_LIT_TEAL)
        return DEEP_TEAL_GLYPH if teal else DARK_GREEN_GLYPH
    shade = (down - CROWN_LIT_FRACTION) / (1 - CROWN_LIT_FRACTION) * CROWN_SHADE
    return BLACK_GLYPH if dither_shows(x=x, y=y, fraction=shade) else DARK_GREEN_GLYPH


def paint_crown(*, canvas: PieceCanvas, center: tuple[int, int], radius: int) -> None:
    """Paint a crown seen from above at an angle: a foreshortened, ragged oval of leaves."""
    center_x, center_y = center
    radius_x = radius
    radius_y = radius * CROWN_FORESHORTENING
    top = round(center_y - radius_y)
    height = round(2 * radius_y)
    for y in range(top, top + height + 1):
        for x in range(center_x - radius_x, center_x + radius_x + 1):
            # The crown is centered on its center pixel, so the ellipse's center is that pixel's
            distance = ellipse_distance(
                x=x, y=y, center=(center_x + 0.5, center_y + 0.5), radii=(radius_x, radius_y)
            )
            ragged = value_noise(x=x, y=y, cell_size=CROWN_EDGE_CELL_SIZE, seed=CROWN_EDGE_SEED)
            if distance <= 1 - CROWN_RAGGEDNESS * ragged:
                canvas.paint(x=x, y=y, glyph=crown_glyph(x=x, y=y, top=top, height=height))


def paint_trees(*, canvas: PieceCanvas) -> None:
    """Paint the far trees, farthest (highest foot) first: each its stub, then its crown."""
    trees: list[tuple[int, int, int, int, int]] = []
    for index in range(TREE_COUNT):
        jitter = round((tree_value(index=index, part=0) * 2 - 1) * TREE_JITTER)
        center = TREE_FIRST_COLUMN + index * TREE_SPACING + jitter
        foot = tree_line_row(x=center)
        stub_height = STUB_SHORTEST + round(tree_value(index=index, part=1) * STUB_EXTRA)
        stub_width = STUB_NARROWEST + round(tree_value(index=index, part=2) * STUB_EXTRA_WIDTH)
        radius = CROWN_SMALLEST + round(tree_value(index=index, part=3) * CROWN_EXTRA)
        trees.append((foot, center, stub_height, stub_width, radius))
    for foot, center, stub_height, stub_width, radius in sorted(trees):
        paint_stub(canvas=canvas, center=center, foot=foot, height=stub_height, width=stub_width)
        crown_row = round(foot - stub_height - radius * CROWN_FORESHORTENING * CROWN_OVERLAP)
        paint_crown(canvas=canvas, center=(center, crown_row), radius=radius)


def paint_mist(*, canvas: PieceCanvas) -> None:
    """Lay mist along the tree line: the dark turns deep teal in patches, with sparse teal.

    Only the dark (black and deep teal) takes mist, so the trunk stubs and crowns stay clear.
    """
    piece = canvas.piece
    for x in range(piece.width):
        line = tree_line_row(x=x)
        for y in range(max(0, line - MIST_ABOVE), min(piece.height, line + MIST_BELOW + 1)):
            profile = max(0.0, 1 - abs(y - line - MIST_PEAK_OFFSET) / MIST_REACH)
            patch = value_noise(x=x, y=y, cell_size=MIST_CELL_SIZE, seed=MIST_SEED)
            amount = profile * MIST_DENSITY * patch
            if canvas.get(x=x, y=y) not in {BLACK_GLYPH, DEEP_TEAL_GLYPH}:
                continue
            if hash_unit(x=x, y=y, seed=MIST_SPARKLE_SEED) < amount * MIST_SPARKLE:
                canvas.paint(x=x, y=y, glyph=MIST_GLYPH)
            elif dither_shows(x=x, y=y, fraction=amount):
                canvas.paint(x=x, y=y, glyph=DEEP_TEAL_GLYPH)


def draw_backdrop(*, piece: ForestPiece) -> PieceArt:
    """Draw the night clearing and the forest around it, back to front.

    Args:
        piece: The backdrop piece (320x180).

    Returns:
        The art.

    """
    canvas = PieceCanvas(piece=piece)
    paint_forest_floor(canvas=canvas)
    paint_trees(canvas=canvas)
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
