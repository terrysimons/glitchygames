"""The trees and props: trunks, stump, fern and leaf cluster, seen from above at an angle.

Three-quarter view, as the backdrop and the floor are (the owner's decision, the design's 5.1 and
6): a trunk shows its bark front running the piece's full height and a foreshortened foot where it
meets the ground, an ellipse in the ground plane wider than the bark; the stump shows its cut top
as an ellipse with its rings, above its bark front and foot; the fern is a fan of fronds seen from
above at an angle, the back fronds reaching up the piece, the front ones foreshortened; the leaf
cluster is a crown seen from above, an oval.

Every one is drawn flat for the light, as the floor is (``ground.flat_art``): its base color, and
the outline the rule picks (``outline.outline_color``) all the way round its rim and for its inner
lines (bark grooves, rings, midribs, leaf clumps), with no light direction baked in. The far trunk
is drawn the same way though mode A never lights it (it carries the night tint there): mode B does.
Shapes are computed, their irregularities from ``noise``, so the same file is written every run.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Final

from mascot_demo_art.forest.ground import BASE_GLYPH, OUTLINE_GLYPH, flat_art
from mascot_demo_art.forest.noise import value_noise
from mascot_demo_art.forest.pieces import LEAF_GREEN, LIGHT_GRAY, SEA_GREEN, TAN, PieceCanvas

if TYPE_CHECKING:
    from mascot_demo_art.forest.pieces import RGB, ForestPiece, PieceArt

# A trunk: its bark front BARK_HALF_WIDTH (far, near) pixels each side of the piece's middle, the
# sides wobbling by up to BARK_WOBBLE pixels over noise cells BARK_WOBBLE_CELL_SIZE rows long. Over
# its last ROOT_FLARE_ROWS rows above the foot's middle the bark flares by up to ROOT_FLARE pixels
# a side. The foot is an ellipse FOOT_RADIUS_Y rows tall, as wide as the piece, its bottom on the
# piece's last row
FAR_BARK_HALF_WIDTH: Final = 4.0
NEAR_BARK_HALF_WIDTH: Final = 5.0
BARK_WOBBLE: Final = 0.6
BARK_WOBBLE_CELL_SIZE: Final = 9.0
ROOT_FLARE_ROWS: Final = 10
ROOT_FLARE: Final = 2.5
FOOT_RADIUS_Y: Final = 3.0
# Bark grooves: in every BARK_GROOVE_SPACING-th column from the middle, a pixel whose noise (cells
# BARK_GROOVE_CELL_SIZE rows long) is above BARK_GROOVE_THRESHOLD is a groove
BARK_GROOVE_SPACING: Final = 3
BARK_GROOVE_CELL_SIZE: Final = 5.0
BARK_GROOVE_THRESHOLD: Final = 0.45
FAR_TRUNK_SEED: Final = 21
NEAR_TRUNK_SEED: Final = 22

# The stump: its cut top an ellipse STUMP_TOP_RADII across and down, centered STUMP_TOP_ROW rows
# down; its bark front down to the foot, an ellipse STUMP_FOOT_RADII, its bottom on the last row.
# The top's rings are ellipses at STUMP_RING_FRACTIONS of the top's radii, and its front edge (the
# outer STUMP_RIM_FRACTION of the top's lower half) is drawn where the top meets the bark
STUMP_TOP_RADII: Final = (10.0, 4.5)
STUMP_TOP_ROW: Final = 5.0
STUMP_FOOT_RADII: Final = (11.5, 3.5)
STUMP_RING_FRACTIONS: Final = (0.25, 0.6)
STUMP_RING_WIDTH: Final = 0.18
STUMP_RIM_FRACTION: Final = 0.78
STUMP_GROOVE_COLUMNS: Final = (6, 10, 14, 18)
STUMP_SEED: Final = 23

# The fern: FERN_FRONDS fronds fanning from its heart, FERN_HEART (column, row), the first at
# FERN_FIRST_ANGLE degrees; a frond reaches FERN_REACH_X pixels sideways, FERN_REACH_UP up the
# piece (the back fronds) and FERN_REACH_DOWN down it (the front ones, foreshortened). A frond is
# a blade at most FERN_FROND_HALF_WIDTH pixels each side of its midrib, its edge cut into
# FERN_LEAFLETS leaflets a side; the heart is a disk FERN_HEART_RADIUS across
FERN_FRONDS: Final = 7
FERN_HEART: Final = (11.5, 10.5)
FERN_FIRST_ANGLE: Final = -90.0
FERN_REACH_X: Final = 11.5
FERN_REACH_UP: Final = 10.5
FERN_REACH_DOWN: Final = 5.0
FERN_FROND_HALF_WIDTH: Final = 3.2
FERN_LEAFLETS: Final = 4
FERN_LEAFLET_DEPTH: Final = 0.35
FERN_MIDRIB_REACH: Final = 0.8
FERN_HEART_RADIUS: Final = 1.6
# A frond's midrib, and the narrowest its blade gets: this many pixels each side of its axis
FROND_NARROWEST_HALF_WIDTH: Final = 0.5

# The leaf cluster: an oval filling its piece, its edge ragged by up to LEAF_RAGGEDNESS of its
# radius over noise cells LEAF_EDGE_CELL_SIZE across; inside, a pixel whose noise (cells
# LEAF_CLUMP_CELL_SIZE across) is above LEAF_CLUMP_THRESHOLD is a darker leaf clump
LEAF_RAGGEDNESS: Final = 0.15
LEAF_EDGE_CELL_SIZE: Final = 4.0
LEAF_EDGE_SEED: Final = 24
LEAF_CLUMP_CELL_SIZE: Final = 2.5
LEAF_CLUMP_THRESHOLD: Final = 0.7
LEAF_CLUMP_SEED: Final = 25


def ellipse_distance(
    *, x: float, y: float, center: tuple[float, float], radii: tuple[float, float]
) -> float:
    """Return how far a pixel's center is from an ellipse's center, 1 on its edge.

    Returns:
        The normalized distance (below 1 inside).

    """
    across = (x + 0.5 - center[0]) / radii[0]
    down = (y + 0.5 - center[1]) / radii[1]
    return math.hypot(across, down)


def draw_trunk(*, piece: ForestPiece, bark_half_width: float, base: RGB, seed: int) -> PieceArt:
    """Draw a full-height trunk: its bark front, flaring into a foreshortened foot.

    Args:
        piece: The trunk piece (16x96).
        bark_half_width: The bark's half-width in pixels, above the flare.
        base: The bark's color.
        seed: The noise seed for its wobble and grooves.

    Returns:
        The art.

    """
    canvas = PieceCanvas(piece=piece)
    middle = piece.width / 2
    foot_center = (middle, piece.height - FOOT_RADIUS_Y)
    flare_start = foot_center[1] - ROOT_FLARE_ROWS
    for y in range(piece.height):
        wobble = BARK_WOBBLE * (
            value_noise(x=0, y=y, cell_size=BARK_WOBBLE_CELL_SIZE, seed=seed) - 0.5
        )
        flare = ROOT_FLARE * (max(0.0, y + 0.5 - flare_start) / ROOT_FLARE_ROWS) ** 2
        half_width = bark_half_width + wobble + flare
        in_bark = y + 0.5 <= foot_center[1]
        for x in range(piece.width):
            on_bark = in_bark and abs(x + 0.5 - middle) <= half_width
            on_foot = (
                ellipse_distance(x=x, y=y, center=foot_center, radii=(middle, FOOT_RADIUS_Y)) <= 1
            )
            if not (on_bark or on_foot):
                continue
            canvas.paint(x=x, y=y, glyph=BASE_GLYPH)
            groove_column = (x - round(middle)) % BARK_GROOVE_SPACING == 0
            groove = value_noise(x=x, y=y, cell_size=BARK_GROOVE_CELL_SIZE, seed=seed + x)
            if on_bark and groove_column and groove > BARK_GROOVE_THRESHOLD:
                canvas.paint(x=x, y=y, glyph=OUTLINE_GLYPH)
    return flat_art(canvas=canvas, base=base)


def draw_far_trunk(*, piece: ForestPiece) -> PieceArt:
    """Draw the far trunk: narrower gray bark, the distance's paler wood.

    Args:
        piece: The far trunk piece (16x96).

    Returns:
        The art.

    """
    return draw_trunk(
        piece=piece, bark_half_width=FAR_BARK_HALF_WIDTH, base=LIGHT_GRAY, seed=FAR_TRUNK_SEED
    )


def draw_near_trunk(*, piece: ForestPiece) -> PieceArt:
    """Draw the near trunk: wider tan bark, the wood the floor's roots are.

    Args:
        piece: The near trunk piece (16x96).

    Returns:
        The art.

    """
    return draw_trunk(
        piece=piece, bark_half_width=NEAR_BARK_HALF_WIDTH, base=TAN, seed=NEAR_TRUNK_SEED
    )


def draw_stump(*, piece: ForestPiece) -> PieceArt:
    """Draw a stump seen from above at an angle: its ringed cut top over its bark and foot.

    Args:
        piece: The stump piece (24x20).

    Returns:
        The art.

    """
    canvas = PieceCanvas(piece=piece)
    middle = piece.width / 2
    top_center = (middle, STUMP_TOP_ROW)
    foot_center = (middle, piece.height - STUMP_FOOT_RADII[1])
    for y in range(piece.height):
        for x in range(piece.width):
            on_top = ellipse_distance(x=x, y=y, center=top_center, radii=STUMP_TOP_RADII)
            on_front = (
                top_center[1] <= y + 0.5 <= foot_center[1]
                and abs(x + 0.5 - middle) <= STUMP_TOP_RADII[0]
            )
            on_foot = ellipse_distance(x=x, y=y, center=foot_center, radii=STUMP_FOOT_RADII) <= 1
            if not (on_top <= 1 or on_front or on_foot):
                continue
            canvas.paint(x=x, y=y, glyph=BASE_GLYPH)
            on_ring = on_top <= 1 and any(
                abs(on_top - fraction) <= STUMP_RING_WIDTH / 2 for fraction in STUMP_RING_FRACTIONS
            )
            on_rim = STUMP_RIM_FRACTION <= on_top <= 1 and y + 0.5 >= top_center[1]
            groove = (
                on_top > 1
                and x in STUMP_GROOVE_COLUMNS
                and value_noise(x=x, y=y, cell_size=BARK_GROOVE_CELL_SIZE, seed=STUMP_SEED)
                > BARK_GROOVE_THRESHOLD
            )
            if on_ring or on_rim or groove:
                canvas.paint(x=x, y=y, glyph=OUTLINE_GLYPH)
    canvas.paint(x=round(top_center[0]) - 1, y=round(top_center[1]) - 1, glyph=OUTLINE_GLYPH)
    return flat_art(canvas=canvas, base=TAN)


def fern_reach(*, angle: float) -> float:
    """Return how far a frond at an angle reaches: the fan's ellipse, longer up than down.

    Args:
        angle: The frond's direction in radians (0 right, a negative angle up the piece).

    Returns:
        Its reach in pixels.

    """
    reach_y = FERN_REACH_UP if math.sin(angle) < 0 else FERN_REACH_DOWN
    return 1 / math.hypot(math.cos(angle) / FERN_REACH_X, math.sin(angle) / reach_y)


def frond_glyph(*, x: int, y: int, angle: float) -> str | None:
    """Return the glyph a frond paints at a pixel: its midrib, its blade, or nothing.

    Returns:
        ``OUTLINE_GLYPH`` on the midrib, ``BASE_GLYPH`` on the blade, else None.

    """
    reach = fern_reach(angle=angle)
    relative_x = x + 0.5 - FERN_HEART[0]
    relative_y = y + 0.5 - FERN_HEART[1]
    along = relative_x * math.cos(angle) + relative_y * math.sin(angle)
    across = abs(relative_x * math.sin(angle) - relative_y * math.cos(angle))
    reached = along / reach
    if not 0 < reached <= 1:
        return None
    leaflets = 1 - FERN_LEAFLET_DEPTH * abs(math.sin(reached * FERN_LEAFLETS * math.pi))
    half_width = FERN_FROND_HALF_WIDTH * math.sin(math.pi * reached) ** 0.6 * leaflets
    half_width *= min(1.0, math.sqrt(reach / FERN_REACH_UP))
    if across > max(half_width, FROND_NARROWEST_HALF_WIDTH):
        return None
    if across < FROND_NARROWEST_HALF_WIDTH and reached < FERN_MIDRIB_REACH:
        return OUTLINE_GLYPH
    return BASE_GLYPH


def draw_fern(*, piece: ForestPiece) -> PieceArt:
    """Draw a fern seen from above at an angle: a fan of tapering fronds round its heart.

    Args:
        piece: The fern piece (24x16).

    Returns:
        The art.

    """
    canvas = PieceCanvas(piece=piece)
    angles = [
        math.radians(FERN_FIRST_ANGLE + index * 360 / FERN_FRONDS) for index in range(FERN_FRONDS)
    ]
    for y in range(piece.height):
        for x in range(piece.width):
            glyphs = {frond_glyph(x=x, y=y, angle=angle) for angle in angles} - {None}
            in_heart = (
                math.hypot(x + 0.5 - FERN_HEART[0], y + 0.5 - FERN_HEART[1]) <= FERN_HEART_RADIUS
            )
            if in_heart or BASE_GLYPH in glyphs:
                canvas.paint(x=x, y=y, glyph=BASE_GLYPH)
            if OUTLINE_GLYPH in glyphs and not in_heart:
                canvas.paint(x=x, y=y, glyph=OUTLINE_GLYPH)
    return flat_art(canvas=canvas, base=LEAF_GREEN)


def draw_leaf_cluster(*, piece: ForestPiece) -> PieceArt:
    """Draw a leaf cluster seen from above: a ragged oval crown with darker leaf clumps inside.

    Args:
        piece: The leaf cluster piece (32x24).

    Returns:
        The art.

    """
    canvas = PieceCanvas(piece=piece)
    center = (piece.width / 2, piece.height / 2)
    for y in range(piece.height):
        for x in range(piece.width):
            ragged = value_noise(x=x, y=y, cell_size=LEAF_EDGE_CELL_SIZE, seed=LEAF_EDGE_SEED)
            distance = ellipse_distance(x=x, y=y, center=center, radii=center)
            if distance > 1 - LEAF_RAGGEDNESS * ragged:
                continue
            canvas.paint(x=x, y=y, glyph=BASE_GLYPH)
            clump = value_noise(x=x, y=y, cell_size=LEAF_CLUMP_CELL_SIZE, seed=LEAF_CLUMP_SEED)
            if clump > LEAF_CLUMP_THRESHOLD:
                canvas.paint(x=x, y=y, glyph=OUTLINE_GLYPH)
    return flat_art(canvas=canvas, base=SEA_GREEN)
