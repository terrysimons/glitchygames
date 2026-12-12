"""The trees and props: trunks, stump, fern and leaf cluster, seen from above at an angle.

Three-quarter view, as the backdrop and the floor are (the owner's decision, the design's 5.1 and
6): a trunk shows its bark front running the piece's full height and a foreshortened foot where it
meets the ground, an ellipse in the ground plane wider than the bark; the stump shows its cut top
as an ellipse with its rings, above its bark front and foot; the fern is a rosette of pinnate
fronds squashed toward the ground plane, each an arched midrib whose tip bends down, short
leaflets alternating along both its sides; the leaf cluster is a crown seen from above, an oval.

Every one is drawn flat for the light through ``flat``, as the floor is: its base color, and the
outline the rule picks (``outline.outline_color``) round its rim and for its inner lines (bark
grooves, rings, leaf clumps), with no light direction baked in. The fern alone is not rimmed: its
leaflets are a pixel wide, so a rim would turn every one the outline color; its midribs are the
outline color and its leaflets the base. The far trunk is drawn flat though mode A never lights it
(it carries the night tint there): mode B does. Shapes are computed, their irregularities from
``noise``, so the same file is written every run.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Final

from pydantic import BaseModel, ConfigDict

from mascot_demo_art.forest.flat import (
    BASE_GLYPH,
    OUTLINE_GLYPH,
    OvalClumps,
    OvalEdge,
    ellipse_distance,
    flat_art,
    paint_ragged_oval_with_clumps,
    two_color_art,
)
from mascot_demo_art.forest.noise import hash_unit, value_noise
from mascot_demo_art.forest.pieces import (
    LEAF_GREEN,
    RED_BROWN,
    SEA_GREEN,
    TAN,
    Cell,
    PieceCanvas,
)

if TYPE_CHECKING:
    from mascot_demo_art.forest.pieces import RGB, ForestPiece, PieceArt

type Point = tuple[float, float]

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

# The fern: a frond leaves the heart (the piece's middle column, FERN_HEART_ROW down) for each of
# FERN_FRONDS, at its angle (degrees: 0 right, -90 up the piece) and its length in pixels (the
# back fronds longest, the front ones short), shortened by up to FERN_LENGTH_VARIATION of that by
# noise. The two back fronds lean either side of straight up, so their arches show rather than
# folding back over one column (a frond straight up arches along its own line). Each midrib
# starts FERN_HEART_OPENING pixels out from the heart, so the center stays open and the fronds
# read as fronds rather than meeting in a knot. The rosette lies on the ground seen at an angle,
# so a frond's run down the piece is squashed by FERN_GROUND_SQUASH. Each frond arches: its midrib
# rises FERN_ARCH of its length at its height and bends down toward its tip, over
# FERN_ARCH_SPAN of a half sine. A leaflet leaves the midrib every FERN_LEAFLET_SPACING pixels,
# sides alternating, from FERN_LEAFLET_START of the frond (nearer the heart the fronds crowd) up
# to FERN_LEAFLET_REACH of it, slanted FERN_LEAFLET_SLANT toward the
# tip, FERN_LEAFLET_LENGTH pixels long at the heart, shortening by FERN_LEAFLET_TAPER toward the tip
FERN_HEART_ROW: Final = 12.5
FERN_FRONDS: Final = (
    (-74.0, 13.0),
    (-106.0, 13.0),
    (-28.0, 12.0),
    (-152.0, 12.0),
    (45.0, 8.0),
    (135.0, 8.0),
)
FERN_LENGTH_VARIATION: Final = 0.15
FERN_GROUND_SQUASH: Final = 0.6
FERN_ARCH: Final = 0.2
FERN_ARCH_SPAN: Final = 1.0
FERN_LEAFLET_SPACING: Final = 1.0
FERN_LEAFLET_START: Final = 0.3
FERN_HEART_OPENING: Final = 2.0
FERN_LEAFLET_REACH: Final = 0.85
FERN_LEAFLET_SLANT: Final = 0.2
FERN_LEAFLET_LENGTH: Final = 2.4
FERN_LEAFLET_TAPER: Final = 0.6
FERN_SEED: Final = 26
# How finely a frond's curve is sampled: this many points a pixel of its length
FERN_SAMPLES_PER_PIXEL: Final = 4
# Half a step along a frond, for its tangent at a point
FERN_TANGENT_STEP: Final = 0.02

# The leaf cluster: an oval filling its piece, its edge ragged by up to 0.15 of its radius over
# noise cells 4 pixels across, with leaf-sized darker flecks inside (noise cells 1.2 across, above
# 0.78)
LEAF_EDGE: Final = OvalEdge(raggedness=0.15, cell_size=4.0, seed=24)
LEAF_FLECKS: Final = OvalClumps(cell_size=1.2, threshold=0.78, seed=25)


class Frond(BaseModel):
    """One fern frond, in the piece's pixels: its midrib and its leaflets.

    Attributes:
        midrib: The midrib's pixels, from near the heart to the tip, each next to the one before.
        leaflets: Each leaflet's pixels, from beside the midrib outward.

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    midrib: tuple[Cell, ...]
    leaflets: tuple[tuple[Cell, ...], ...]


def draw_trunk(*, piece: ForestPiece, bark_half_width: float, base: RGB, seed: int) -> PieceArt:
    """Draw a full-height trunk: its bark front, flaring into a foreshortened foot.

    Args:
        piece: The trunk piece (16 wide, the far 96 tall, the near 180).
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
    """Draw the far trunk: narrower red-brown bark, darker than the near trunk's.

    Args:
        piece: The far trunk piece (16x96).

    Returns:
        The art.

    """
    return draw_trunk(
        piece=piece, bark_half_width=FAR_BARK_HALF_WIDTH, base=RED_BROWN, seed=FAR_TRUNK_SEED
    )


def draw_near_trunk(*, piece: ForestPiece) -> PieceArt:
    """Draw the near trunk: wider tan bark, the wood the floor's roots are.

    Args:
        piece: The near trunk piece (16x180, the forest's height).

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


def cell_of(*, point: Point) -> Cell:
    """Return the pixel a point is in.

    Returns:
        The pixel.

    """
    return (math.floor(point[0]), math.floor(point[1]))


class FrondCurve(BaseModel):
    """A frond's midrib as a curve: from the heart along its run, arched, its tip bending down.

    Attributes:
        heart: Where it starts (the fern's heart).
        run: Where it would end unarched, from the heart (squashed toward the ground plane).
        length: Its length in pixels.

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    heart: Point
    run: Point
    length: float

    def point(self, *, along: float) -> Point:
        """Return the point a share of the way along the frond (0 the heart, 1 the tip).

        Returns:
            The point.

        """
        rise = FERN_ARCH * self.length * math.sin(math.pi * FERN_ARCH_SPAN * along)
        return (self.heart[0] + self.run[0] * along, self.heart[1] + self.run[1] * along - rise)

    def direction(self, *, along: float) -> Point:
        """Return the unit direction the frond runs in at a share of the way along it.

        Returns:
            The direction.

        """
        before = self.point(along=along - FERN_TANGENT_STEP)
        after = self.point(along=along + FERN_TANGENT_STEP)
        distance = math.dist(before, after)
        return ((after[0] - before[0]) / distance, (after[1] - before[1]) / distance)

    def midrib(self) -> tuple[Cell, ...]:
        """Return the midrib's pixels, from ``FERN_HEART_OPENING`` out from the heart to the tip.

        Returns:
            The pixels, each next to the one before, no pixel twice in a row.

        """
        opening = FERN_HEART_OPENING / self.length
        samples = math.ceil(self.length * FERN_SAMPLES_PER_PIXEL)
        cells: list[Cell] = []
        for sample in range(samples + 1):
            cell = cell_of(point=self.point(along=opening + (1 - opening) * sample / samples))
            if not cells or cells[-1] != cell:
                cells.append(cell)
        return tuple(cells)

    def leaflet(self, *, index: int, midrib: tuple[Cell, ...]) -> tuple[Cell, ...]:
        """Return a leaflet's pixels: off the midrib, the side alternating, slanted to the tip.

        Args:
            index: Which leaflet, counted from the heart in ``FERN_LEAFLET_SPACING`` steps (odd
                ones on one side, even ones on the other).
            midrib: The midrib's pixels, which the leaflet leaves out.

        Returns:
            The pixels, from beside the midrib outward.

        """
        along = index * FERN_LEAFLET_SPACING / self.length
        side = 1 if index % 2 else -1
        forward = self.direction(along=along)
        outward = (
            -forward[1] * side + FERN_LEAFLET_SLANT * forward[0],
            forward[0] * side + FERN_LEAFLET_SLANT * forward[1],
        )
        scale = math.hypot(*outward)
        start = self.point(along=along)
        reach = FERN_LEAFLET_LENGTH * (1 - FERN_LEAFLET_TAPER * along)
        cells: list[Cell] = []
        for sample in range(1, math.ceil(reach * FERN_SAMPLES_PER_PIXEL) + 1):
            distance = sample / FERN_SAMPLES_PER_PIXEL / scale
            cell = cell_of(
                point=(start[0] + outward[0] * distance, start[1] + outward[1] * distance)
            )
            if cell not in midrib and cell not in cells:
                cells.append(cell)
        return tuple(cells)


def fern_frond(*, piece: ForestPiece, index: int) -> Frond:
    """Return one of the fern's fronds: its arched midrib and its alternating leaflets.

    Args:
        piece: The fern piece (24x16).
        index: Which frond (its angle and length in ``FERN_FRONDS``, and its length's noise).

    Returns:
        The frond.

    """
    angle_degrees, full_length = FERN_FRONDS[index]
    angle = math.radians(angle_degrees)
    length = full_length * (1 - FERN_LENGTH_VARIATION * hash_unit(x=index, y=0, seed=FERN_SEED))
    curve = FrondCurve(
        heart=(piece.width / 2, FERN_HEART_ROW),
        run=(length * math.cos(angle), length * math.sin(angle) * FERN_GROUND_SQUASH),
        length=length,
    )
    midrib = curve.midrib()
    first = math.ceil(length * FERN_LEAFLET_START / FERN_LEAFLET_SPACING)
    last = math.floor(length * FERN_LEAFLET_REACH / FERN_LEAFLET_SPACING)
    leaflets = tuple(
        curve.leaflet(index=leaflet, midrib=midrib) for leaflet in range(first, last + 1)
    )
    return Frond(midrib=midrib, leaflets=leaflets)


def fern_fronds(*, piece: ForestPiece) -> tuple[Frond, ...]:
    """Return every frond of the fern, one for each of ``FERN_FRONDS``.

    Returns:
        The fronds.

    """
    return tuple(fern_frond(piece=piece, index=index) for index in range(len(FERN_FRONDS)))


def draw_fern(*, piece: ForestPiece) -> PieceArt:
    """Draw a fern seen from above at an angle: a rosette of arched, pinnate fronds.

    The leaflets are painted in the base glyph, then every midrib over them in the outline glyph.

    Args:
        piece: The fern piece (24x16).

    Returns:
        The art.

    """
    canvas = PieceCanvas(piece=piece)
    fronds = fern_fronds(piece=piece)
    for frond in fronds:
        for leaflet in frond.leaflets:
            for x, y in leaflet:
                canvas.paint(x=x, y=y, glyph=BASE_GLYPH)
    for frond in fronds:
        for x, y in frond.midrib:
            canvas.paint(x=x, y=y, glyph=OUTLINE_GLYPH)
    return two_color_art(canvas=canvas, base=LEAF_GREEN)


def draw_leaf_cluster(*, piece: ForestPiece) -> PieceArt:
    """Draw a leaf cluster seen from above: a ragged oval crown with darker leaf flecks inside.

    Args:
        piece: The leaf cluster piece (32x24).

    Returns:
        The art.

    """
    canvas = PieceCanvas(piece=piece)
    paint_ragged_oval_with_clumps(canvas=canvas, edge=LEAF_EDGE, clumps=LEAF_FLECKS)
    return flat_art(canvas=canvas, base=SEA_GREEN)
