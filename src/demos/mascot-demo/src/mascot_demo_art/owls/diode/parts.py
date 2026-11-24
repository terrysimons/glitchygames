"""Diode: palette and renderer for the 32x32 glyph-grid owl.

Design: a tall, upright burrowing owl on long legs, small-headed, with a near-black body, ONE
silver band around the belly (a diode's cathode stripe), an arrow-shaped silver crest pointing
forward (the way the diode faces) and red LED eyes under silver-white brows. Stubborn: it only
ever goes forward.

Everything is a function of a yaw angle. Body and head are lit ellipsoids (light from the upper
left), and every surface feature (band, spots, wing scallops, face disc, brows, eyes, beak) is
placed by its longitude and latitude on that ellipsoid, so the eight directions come from one
code path. West views are re-lit, never mirrored. Drawing code is Diode's own; the sheet format
and Pose idea follow the earlier owls.

Conventions: x grows right, y grows down, a frame is a list of 32 strings of 32 glyphs.
Yaw: 0 faces the viewer, +90 faces screen right (east), 180 faces away.
"""

from __future__ import annotations

import math
from types import MappingProxyType
from typing import TYPE_CHECKING, Final, Protocol

from pydantic import BaseModel, ConfigDict

from mascot_demo_art.canvas_bounds import GlyphGrid
from mascot_demo_art.owl_sprite import DIRECTIONS

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping

    from mascot_demo_art.owl_sprite import Frame

# A pixel (x, y), and a point on the canvas between pixels
type Cell = tuple[int, int]
type Point = tuple[float, float]


class GlyphPicker(Protocol):
    """Chooses the glyph of one pixel of a filled polygon."""

    def __call__(self, *, x: int, y: int) -> str:
        """Return the glyph for the pixel at (x, y)."""
        ...


YAW: Final = {name: index * 45.0 for index, name in enumerate(DIRECTIONS)}
KEY: Final = '@'
OUTLINE: Final = 'o'
CLEAR: Final = '.'

PALETTE: Final[Mapping[str, tuple[int, int, int, int]]] = MappingProxyType({
    '@': (255, 0, 255, 255),
    'o': (5, 6, 12, 255),  # outline
    # body ramp: near-black blue-black, dark to light
    '1': (18, 20, 34, 255),
    '2': (32, 37, 56, 255),
    '3': (50, 58, 84, 255),
    '4': (74, 84, 116, 255),
    '5': (112, 124, 158, 255),
    # folded wing and back ramp (slightly bluer, for scallops)
    'k': (16, 20, 38, 255),
    'K': (26, 34, 62, 255),
    'n': (44, 58, 98, 255),
    'N': (78, 98, 150, 255),
    # chest ramp and pale spots
    'a': (22, 25, 40, 255),
    'b': (34, 38, 58, 255),
    'e': (52, 58, 84, 255),
    'f': (78, 88, 120, 255),
    'Z': (178, 186, 206, 255),
    # face disc
    '7': (30, 33, 50, 255),
    '8': (46, 50, 72, 255),
    '9': (68, 74, 102, 255),
    # the silver ramp: band, crest and brows
    'v': (58, 62, 80, 255),
    'y': (100, 106, 124, 255),
    'Y': (150, 158, 178, 255),
    'w': (198, 206, 222, 255),
    'W': (240, 244, 252, 255),
    # red LED eyes
    'r': (140, 10, 26, 255),
    'R': (232, 38, 48, 255),
    'S': (255, 128, 104, 255),
    'T': (255, 232, 220, 255),
    'H': (255, 40, 50, 70),
    # Lucid cyan
    'c': (79, 227, 255, 255),
    'C': (214, 252, 255, 255),
    'd': (24, 110, 140, 255),
    # the amber beak and the sandy legs
    'B': (232, 176, 62, 255),
    't': (150, 100, 30, 255),
    'l': (222, 198, 126, 255),
    'L': (150, 128, 74, 255),
    'm': (244, 230, 170, 255),
    # ground shadow
    'z': (0, 0, 0, 96),
    'x': (0, 0, 0, 48),
    # emote extras
    'p': (255, 96, 128, 255),  # heart
    'P': (255, 176, 192, 255),
    'u': (255, 214, 64, 255),  # bulb
    'U': (255, 248, 180, 255),
    'g': (140, 196, 255, 255),  # tear
    'G': (222, 240, 255, 255),
    'q': (255, 150, 30, 255),  # spark orange
    'h': (60, 120, 220, 255),  # tear dark
})
SOFT_GLYPHS: Final = frozenset('Hzx')
# The ground shadow's glyphs: with the key, the only ones a flight frame's border may hold
SHADOW_GLYPHS: Final = frozenset('zx')

FEATHER: Final = '12345'
WINGRAMP: Final = 'kKnN'
CHEST: Final = 'abef'
_LIGHT: Final = (-0.55, -0.62, 0.56)
_LENGTH: Final = math.sqrt(sum(component * component for component in _LIGHT))
LIGHT: Final = tuple(component / _LENGTH for component in _LIGHT)
TILT: Final = 0.28  # how far features curve down toward the viewer (top-down view)
NEIGHBOR_STEPS: Final[tuple[Cell, ...]] = ((1, 0), (-1, 0), (0, 1), (0, -1))

# The body ellipsoid's radii and the head's (before breath and squash)
BODY_RADIUS_X: Final = 6.4
BODY_RADIUS_Y: Final = 6.8
BODY_CENTER_Y: Final = 16.5
HEAD_RADIUS_X: Final = 4.7
HEAD_RADIUS_Y: Final = 3.9
CENTER_X: Final = 16.0
# Where the shoulders and the tail root sit against the body's center and bottom
SHOULDER_RISE: Final = 2.0
TAIL_ROOT_RISE: Final = 3.0
# How far the head turns its center toward the facing side
HEAD_TURN: Final = 0.9

# Ground shadow: the row of its core, its half width and the width of its fringe
SHADOW_ROW: Final = 30
SHADOW_HALF_WIDTH: Final = 7.0
SHADOW_CORE_SHARE: Final = 0.8

# Surface bands, in the ellipsoid's tilted latitude
BAND_FROM: Final = -0.02
BAND_TO: Final = 0.36
BAND_EDGE_BELOW: Final = 0.07
BAND_EDGE_ABOVE: Final = 0.29
BAND_INNER_FROM: Final = 0.05
BAND_INNER_TO: Final = 0.31
BAND_GLOW_BRIGHT: Final = 0.5
# The band is cut into this many cells for the loading chase, and its glow stripes are this many
# degrees wide
BAND_CELLS: Final = 12
BAND_STRIPE_DEGREES: Final = 30
RIM_LIGHT_FROM: Final = 0.80
RIM_LIGHT_RIGHT: Final = 0.55
RIM_LIGHT_BELOW: Final = -0.1
CHEST_HALF_ANGLE: Final = 62.0
CHEST_FLECK_BELOW: Final = -0.02
CHEST_FLECK_TOP: Final = -0.75
CHEST_FLECK_SIZE: Final = 0.2
CHEST_FLECK_BRIGHT_FROM: Final = -0.1
BACK_EDGE_SCALLOP: Final = 0.78
BACK_EDGE_FRACTION: Final = 0.12
BACK_TOP_SCALLOP: Final = 0.18
FACE_HALF_ANGLE: Final = 66.0
FACE_EDGE_ANGLE: Final = 54.0
FACE_TOP: Final = -0.62
FACE_BOTTOM: Final = 0.82
FACE_EDGE_BOTTOM: Final = 0.7
NAPE_FROM_ANGLE: Final = 120.0
NAPE_TOP: Final = -0.55
NAPE_BOTTOM: Final = -0.05
NAPE_CENTER_ANGLE: Final = 150.0
NAPE_HALF_ANGLE: Final = 11.0
NAPE_HALF_HEIGHT: Final = 0.13

# Face placement, in the head's longitude and latitude
BROW_STEPS: Final = 7
BROW_VISIBLE: Final = 0.18
BROW_BRIGHT_SIDE: Final = 0.2
EYE_LONGITUDE: Final = 34.0
EYE_LATITUDE: Final = 0.10
EYE_VISIBLE: Final = 0.22
EYE_FULL_VISIBLE: Final = 0.62
EYE_NARROW_VISIBLE: Final = 0.38
BEAK_LATITUDE: Final = 0.46
BEAK_VISIBLE: Final = 0.12
FRONT_VIEW: Final = 0.4
LID_CLOSED_FROM: Final = 0.6
LIDDED_STYLES: Final = frozenset({'open', 'half', 'wide'})

# How far the legs sit apart, how side-on a view must be before the toes line up, and the row of
# the feet
LEG_SPREAD: Final = 2.6
LEG_MINIMUM_FRONT: Final = 0.30
FOOT_ROW: Final = 29.0
FOOT_DEPTH: Final = 0.55
TOES_FRONT_VIEW: Final = 0.4

# The tail: its length, how many circles make it and where its feather bars begin
TAIL_LENGTH: Final = 6.5
TAIL_STEPS: Final = 9
TAIL_BARRED_FROM: Final = 0.4
TAIL_MIDDLE_FROM: Final = 0.3
TAIL_BAR_PERIOD: Final = 4
TAIL_FRONT_VIEW: Final = 0.5

# The chest mark shows only on views at least this front-facing, and larger when nearly head-on
CHEST_MARK_VISIBLE: Final = 0.5
CHEST_MARK_LARGE: Final = 0.9

HALF_TURN: Final = 180.0
FULL_TURN: Final = 360.0
SIDE_ON_FROM: Final = 0.2
CREST_PERIOD: Final = 5
WING_RIB_COUNT: Final = 4


class Pose(BaseModel):
    """Everything that varies from frame to frame: offsets, expression, wings, glow."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    body_offset_x: float = 0.0
    body_offset_y: float = 0.0
    head_offset_x: float = 0.0
    head_offset_y: float = 0.0
    breath: float = 0.0
    eye_style: str = 'open'
    eye_phase: int = 0  # spinner position for 'spin'
    lid: float = 0.0  # >= 0.6 blinks open eyes shut
    brow_slant: int = 0  # +1 angry (inner ends low), -1 sad (inner ends high)
    brow_offset_y: int = 0
    beak_open: int = 0
    foot_step: float = 0.0  # signed forward offset of the left foot, right is the opposite
    left_lift: int = 0
    right_lift: int = 0
    legs: bool = True
    leg_tuck: int = 0
    wings: str = 'folded'  # folded or spread
    wing_angle: float = 0.0  # degrees, + up
    wing_span: float = 8.0
    wing_sweep: float = 1.0
    tail_sway: float = 0.0
    tail_spread: float = 0.0
    tail_lift: int = 0
    crest_lift: float = 0.0
    band_glow: float = 0.0
    chase: int = -1  # band cell that glows cyan (loading), -1 none
    mark: bool = True
    mark_glyph: str = 'c'
    shadow: float = 1.0
    shadow_offset_x: int = 0
    squash: float = 0.0  # + shorter and wider


def _clamp(*, value: float, low: float, high: float) -> float:
    """Return ``value`` limited to ``low`` .. ``high``.

    Returns:
        The limited value.

    """
    return max(low, min(high, value))


class Canvas:
    """A 32x32 grid of glyphs. Out-of-range writes are ignored."""

    def __init__(self) -> None:
        """Start with every pixel the transparency key."""
        self.grid = GlyphGrid(fill=KEY)

    def get(self, *, x: int, y: int) -> str:
        """Return the glyph at a pixel (the key outside the canvas).

        Returns:
            The glyph.

        """
        return self.grid.get(x=x, y=y)

    def paint(self, *, x: int, y: int, glyph: str, only_empty: bool = False) -> None:
        """Paint a pixel (with ``only_empty``, only where the canvas is still empty)."""
        if not only_empty or self.grid.get(x=x, y=y) == KEY:
            self.grid.set(x=x, y=y, glyph=glyph)

    def rows(self) -> list[str]:
        """Return the canvas as 32 strings of 32 glyphs.

        Returns:
            The rows.

        """
        return self.grid.rows()

    def line(self, *, start: Cell, end: Cell, glyph: str) -> None:
        """Paint a straight line of pixels from ``start`` to ``end``, both included."""
        start_x, start_y = start
        end_x, end_y = end
        steps = max(abs(end_x - start_x), abs(end_y - start_y), 1)
        for step in range(steps + 1):
            self.paint(
                x=round(start_x + (end_x - start_x) * step / steps),
                y=round(start_y + (end_y - start_y) * step / steps),
                glyph=glyph,
            )

    def bitmap(self, *, rows: list[str], x: int, y: int) -> None:
        """Stamp rows of glyphs with top-left at (x, y); '.' is transparent."""
        for row_index, row in enumerate(rows):
            for column, glyph in enumerate(row):
                if glyph != CLEAR:
                    self.paint(x=x + column, y=y + row_index, glyph=glyph)

    def outline(self, *, glyph: str = OUTLINE) -> None:
        """Paint every empty pixel next to a solid one (soft glyphs are not solid)."""
        solid = {
            (x, y)
            for x, y in self.grid.cells()
            if self.grid.get(x=x, y=y) != KEY and self.grid.get(x=x, y=y) not in SOFT_GLYPHS
        }
        for x, y in solid:
            for step_x, step_y in NEIGHBOR_STEPS:
                neighbor = self.get(x=x + step_x, y=y + step_y)
                if neighbor == KEY or neighbor in SOFT_GLYPHS:
                    self.paint(x=x + step_x, y=y + step_y, glyph=glyph)


def _normalize_angle(angle: float) -> float:
    """Return ``angle`` in degrees wrapped into -180 (excluded) .. 180.

    Returns:
        The wrapped angle.

    """
    while angle > HALF_TURN:
        angle -= FULL_TURN
    while angle <= -HALF_TURN:
        angle += FULL_TURN
    return angle


class SurfacePoint(BaseModel):
    """A pixel of a shaded ellipsoid: its place on the sphere and how lit it is."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    normal_x: float
    normal_y: float
    normal_z: float
    longitude: float
    latitude: float
    shade: float
    rim: float


class Surface(BaseModel):
    """A shaded ellipsoid; features are addressed by longitude from facing and tilted latitude."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    center: Point
    radii: Point
    yaw: float

    def sample(self, *, x: int, y: int) -> SurfacePoint | None:
        """Return a pixel's place on the ellipsoid, or None outside it.

        Returns:
            The surface point.

        """
        center_x, center_y = self.center
        radius_x, radius_y = self.radii
        normal_x = (x - center_x) / radius_x
        normal_y = (y - center_y) / radius_y
        rim = normal_x * normal_x + normal_y * normal_y
        if rim > 1.0:
            return None
        normal_z = math.sqrt(1.0 - rim)
        azimuth = math.degrees(math.atan2(normal_x, normal_z))
        return SurfacePoint(
            normal_x=normal_x,
            normal_y=normal_y,
            normal_z=normal_z,
            longitude=_normalize_angle(azimuth - self.yaw),
            latitude=normal_y - TILT * normal_z,
            shade=LIGHT[0] * normal_x + LIGHT[1] * normal_y + LIGHT[2] * normal_z,
            rim=rim,
        )

    def points(self, canvas: Canvas) -> Iterator[tuple[Cell, SurfacePoint]]:
        """Yield every pixel of ``canvas`` the ellipsoid covers, row by row.

        Yields:
            The pixel and its surface point.

        """
        for x, y in canvas.grid.cells():
            point = self.sample(x=x, y=y)
            if point is not None:
                yield (x, y), point

    def project(self, *, longitude: float, latitude: float) -> tuple[float, float, float]:
        """Return the screen x, y and visibility (cos of the view angle) of a surface point."""
        center_x, center_y = self.center
        radius_x, radius_y = self.radii
        angle = math.radians(self.yaw + longitude)
        ring = math.sqrt(max(0.0, 1.0 - latitude * latitude))
        return (
            center_x + radius_x * ring * math.sin(angle),
            center_y + radius_y * latitude,
            math.cos(angle) * ring,
        )


def ramp_pick(ramp: str, shade: float, *, low: float = -0.45, high: float = 0.85) -> str:
    """Return the glyph of a ramp (dark to light) for a shade between ``low`` and ``high``.

    Returns:
        The glyph.

    """
    fraction = _clamp(value=(shade - low) / (high - low), low=0.0, high=0.999)
    return ramp[int(fraction * len(ramp))]


# 3x3 LED matrices for the eyes (left, right).
EYES: Final[Mapping[str, tuple[list[str], list[str]]]] = {
    'open': (['rRr', 'RSR', 'rRr'], ['rRr', 'RSR', 'rRr']),
    'wide': (['RRR', 'RTR', 'RRR'], ['RRR', 'RTR', 'RRR']),
    'closed': (['...', 'RRR', '...'], ['...', 'RRR', '...']),
    'sleepy': (['...', 'rrr', '...'], ['...', 'rrr', '...']),
    'happy': (['.R.', 'R.R', '...'], ['.R.', 'R.R', '...']),
    'half': (['rrr', 'RSR', '...'], ['rrr', 'RSR', '...']),
    'sad': (['rrr', 'RSR', '..r'], ['rrr', 'RSR', 'r..']),
    'angry': (['RR.', 'RSR', '.rr'], ['.RR', 'RSR', 'rr.']),
    'love': (['p.p', 'PpP', '.p.'], ['p.p', 'PpP', '.p.']),
    'confused': (['rRr', 'RSR', 'rRr'], ['...', 'RRR', '...']),
}
SPIN_RING: Final = ((0, 0), (1, 0), (2, 0), (2, 1), (2, 2), (1, 2), (0, 2), (0, 1))
SPIN_TRAIL: Final = ((0, 'T'), (1, 'S'), (2, 'R'))
SPIN_CENTER: Final = (1, 1)


def spinner_bitmap(phase: int) -> list[str]:
    """Return the 3x3 eye whose bright head sits at ``phase`` on the ring, with its trail.

    Returns:
        The three rows.

    """
    cells = [['r' if (x, y) != SPIN_CENTER else CLEAR for x in range(3)] for y in range(3)]
    for trail, glyph in SPIN_TRAIL:
        x, y = SPIN_RING[(phase - trail) % len(SPIN_RING)]
        cells[y][x] = glyph
    return [''.join(row) for row in cells]


def _fill_polygon(canvas: Canvas, *, points: list[Point], pick: GlyphPicker) -> None:
    """Fill a polygon, each pixel's glyph chosen by ``pick(x=, y=)`` (even-odd rule)."""
    min_y = math.floor(min(point[1] for point in points))
    max_y = math.ceil(max(point[1] for point in points))
    min_x = math.floor(min(point[0] for point in points))
    max_x = math.ceil(max(point[0] for point in points))
    count = len(points)
    for y in range(min_y, max_y + 1):
        for x in range(min_x, max_x + 1):
            inside = False
            previous = count - 1
            for current in range(count):
                current_x, current_y = points[current]
                previous_x, previous_y = points[previous]
                if (current_y > y) != (previous_y > y) and x < (previous_x - current_x) * (
                    y - current_y
                ) / (previous_y - current_y + 1e-9) + current_x:
                    inside = not inside
                previous = current
            if inside:
                canvas.paint(x=x, y=y, glyph=pick(x=x, y=y))


def draw_shadow(canvas: Canvas, *, pose: Pose) -> None:
    """Paint the ground shadow: a core row with a translucent fringe above and below."""
    center_x = 16 + pose.shadow_offset_x
    half_width = SHADOW_HALF_WIDTH * pose.shadow
    for x in range(int(center_x - half_width - 2), int(center_x + half_width + 3)):
        distance = abs(x - center_x) / max(half_width, 0.1)
        if distance <= 1.0:
            canvas.paint(x=x, y=SHADOW_ROW, glyph='z')
        if distance <= SHADOW_CORE_SHARE:
            canvas.paint(x=x, y=SHADOW_ROW - 1, glyph='x', only_empty=True)
            canvas.paint(x=x, y=SHADOW_ROW + 1, glyph='x', only_empty=True)


class Leg(BaseModel):
    """One leg: where it joins the body, where its foot lands and which side it is on."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    root: Cell
    foot: Cell
    side: int


def leg_geometry(*, pose: Pose, yaw: float, body: Surface) -> list[Leg]:
    """Return both legs for a yaw (left first), their feet stepped and lifted by the pose.

    Returns:
        The legs.

    """
    sine = math.sin(math.radians(yaw))
    cosine = math.cos(math.radians(yaw))
    body_center_x, body_center_y = body.center
    body_bottom = body_center_y + body.radii[1]
    legs: list[Leg] = []
    for side, step, lift in (
        (-1, pose.foot_step, pose.left_lift),
        (1, -pose.foot_step, pose.right_lift),
    ):
        root_x = body_center_x + side * LEG_SPREAD * max(abs(cosine), LEG_MINIMUM_FRONT)
        foot_x = root_x + step * sine
        foot_y = FOOT_ROW + step * FOOT_DEPTH * cosine - lift - pose.leg_tuck
        legs.append(
            Leg(
                root=(round(root_x), round(body_bottom - 1)),
                foot=(round(foot_x), round(foot_y)),
                side=side,
            )
        )
    return legs


def draw_legs(canvas: Canvas, *, pose: Pose, yaw: float, body: Surface) -> None:
    """Paint both legs, the far one first, each ending in toes."""
    sine = math.sin(math.radians(yaw))
    for leg in sorted(
        leg_geometry(pose=pose, yaw=yaw, body=body), key=lambda leg: -leg.side * sine
    ):
        root_x, root_y = leg.root
        foot_x, foot_y = leg.foot
        canvas.line(start=leg.root, end=leg.foot, glyph='L' if leg.side < 0 else 'l')
        canvas.paint(x=root_x, y=root_y + 1, glyph='2')
        canvas.paint(x=root_x + (1 if leg.side > 0 else -1), y=root_y, glyph='2')
        canvas.paint(x=root_x, y=root_y, glyph='3')
        if abs(sine) < TOES_FRONT_VIEW:
            canvas.paint(x=foot_x - 1, y=foot_y, glyph='m')
            canvas.paint(x=foot_x, y=foot_y, glyph='l')
            canvas.paint(x=foot_x + 1, y=foot_y, glyph='m')
        else:
            direction = 1 if sine > 0 else -1
            canvas.paint(x=foot_x, y=foot_y, glyph='l')
            canvas.paint(x=foot_x + direction, y=foot_y, glyph='m')
            canvas.paint(x=foot_x + 2 * direction, y=foot_y, glyph='m')


def draw_tail(canvas: Canvas, *, pose: Pose, yaw: float, root: Point) -> None:
    """Paint the tail as a chain of growing ellipses from ``root`` out to its swayed tip."""
    sine = math.sin(math.radians(yaw))
    cosine = math.cos(math.radians(yaw))
    root_x, root_y = root
    tip_x = root_x - sine * TAIL_LENGTH + pose.tail_sway
    tip_y = root_y + 4.0 * (-cosine) + 1.0 * abs(sine) - pose.tail_lift
    for index in range(TAIL_STEPS + 1):
        along = index / TAIL_STEPS
        center_x = root_x + (tip_x - root_x) * along
        center_y = root_y + (tip_y - root_y) * along
        radius_x = 1.9 + 1.6 * abs(cosine) * along + pose.tail_spread * along
        radius_y = 1.3 + 1.1 * abs(sine) * along
        for y in range(int(center_y - radius_y - 1), int(center_y + radius_y + 2)):
            for x in range(int(center_x - radius_x - 1), int(center_x + radius_x + 2)):
                if ((x - center_x) / radius_x) ** 2 + ((y - center_y) / radius_y) ** 2 <= 1.0:
                    column_shift = x if abs(cosine) > TAIL_FRONT_VIEW else 0
                    barred = (index + column_shift) % TAIL_BAR_PERIOD == TAIL_BAR_PERIOD - 1 and (
                        along > TAIL_BARRED_FROM
                    )
                    middle = 'n' if along > TAIL_MIDDLE_FROM else 'K'
                    canvas.paint(x=x, y=y, glyph='N' if barred else middle)
    canvas.line(start=(round(root_x), round(root_y)), end=(round(tip_x), round(tip_y)), glyph='k')


def _band_glyph(*, pose: Pose, point: SurfacePoint) -> str:
    """Return the glyph of the cathode band: a silver ring, with the cyan glow or chase on it.

    Returns:
        The glyph.

    """
    edge = point.latitude < BAND_EDGE_BELOW or point.latitude > BAND_EDGE_ABOVE
    inner = BAND_INNER_FROM <= point.latitude <= BAND_INNER_TO
    if pose.chase >= 0 and inner:
        cell = int((point.longitude + 180.0) / 360.0 * BAND_CELLS) % BAND_CELLS
        if cell == pose.chase % BAND_CELLS:
            return 'C'
        if cell == (pose.chase - 1) % BAND_CELLS:
            return 'c'
    elif (
        pose.band_glow > 0
        and inner
        and (int(point.longitude + 180.0) // BAND_STRIPE_DEGREES) % 2 == 0
    ):
        return 'c' if pose.band_glow > BAND_GLOW_BRIGHT else 'd'
    return ramp_pick('vyYwW', point.shade - (0.35 if edge else 0.0), low=-0.5, high=0.9)


def _chest_glyph(point: SurfacePoint) -> str:
    """Return the glyph of the chest: pale flecks on charcoal.

    Returns:
        The glyph.

    """
    if point.latitude < CHEST_FLECK_BELOW:
        cell_longitude = point.longitude / 24.0
        cell_latitude = (point.latitude + 1.0) * 5.0
        row = round(cell_latitude)
        column = round(cell_longitude - 0.5 * (row % 2))
        across = cell_longitude - 0.5 * (row % 2) - column
        down = cell_latitude - row
        if (
            abs(across) < CHEST_FLECK_SIZE
            and abs(down) < CHEST_FLECK_SIZE
            and point.latitude > CHEST_FLECK_TOP
        ):
            return 'Z' if point.shade > CHEST_FLECK_BRIGHT_FROM else 'f'
    return ramp_pick(CHEST, point.shade, high=1.15)


def _back_glyph(point: SurfacePoint) -> str:
    """Return the glyph of the back and folded wings: scalloped feathers.

    Returns:
        The glyph.

    """
    row_float = (point.latitude + 1.0) * 5.2
    row = int(row_float)
    scallop = row_float - row
    offset = (point.longitude / 22.0) + (0.5 if row % 2 else 0.0)
    fraction = offset - math.floor(offset)
    edge = scallop > BACK_EDGE_SCALLOP or fraction < BACK_EDGE_FRACTION
    if scallop < BACK_TOP_SCALLOP and not edge:
        return ramp_pick(WINGRAMP, point.shade - 0.4, low=-0.5, high=1.1)
    return ramp_pick(WINGRAMP, point.shade + (0.35 if edge else 0.0), low=-0.5, high=1.1)


def _body_glyph(*, pose: Pose, point: SurfacePoint) -> str:
    """Return the glyph of one body pixel.

    Returns:
        The glyph.

    """
    if BAND_FROM <= point.latitude <= BAND_TO:  # the cathode band: a silver ring all the way round
        return _band_glyph(pose=pose, point=point)
    if (
        point.rim > RIM_LIGHT_FROM
        and point.normal_x > RIM_LIGHT_RIGHT
        and point.normal_y > RIM_LIGHT_BELOW
    ):
        return 'd'  # cool cyan rim light, lower right
    if abs(point.longitude) < CHEST_HALF_ANGLE:
        return _chest_glyph(point)
    return _back_glyph(point)


def draw_body(canvas: Canvas, *, pose: Pose, body: Surface) -> None:
    """Paint the body ellipsoid."""
    for (x, y), point in body.points(canvas):
        canvas.paint(x=x, y=y, glyph=_body_glyph(pose=pose, point=point))


def _head_glyph(point: SurfacePoint) -> str:
    """Return the glyph of one head pixel: face disc, nape chevrons or feathers.

    Returns:
        The glyph.

    """
    absolute = abs(point.longitude)
    if absolute < FACE_HALF_ANGLE and FACE_TOP < point.normal_y < FACE_BOTTOM:
        edge = absolute > FACE_EDGE_ANGLE or point.normal_y > FACE_EDGE_BOTTOM
        return ramp_pick('789', point.shade - (0.5 if edge else 0.0), low=-0.2, high=0.9)
    if absolute > NAPE_FROM_ANGLE and NAPE_TOP < point.normal_y < NAPE_BOTTOM:
        # nape chevrons, readable from behind
        offset = abs(abs(point.longitude) - NAPE_CENTER_ANGLE)
        if (
            offset < NAPE_HALF_ANGLE
            and abs(point.normal_y + 0.3 + (offset / NAPE_HALF_ANGLE) * 0.12) < NAPE_HALF_HEIGHT
        ):
            return ramp_pick('vyYw', point.shade, low=-0.4, high=0.9)
    return ramp_pick(FEATHER, point.shade, low=-0.45, high=0.9)


def _draw_seam(canvas: Canvas, *, head: Surface) -> None:
    """Darken the pixels just outside the head's lower half, where it meets the body."""
    center_x, center_y = head.center
    radius_x, radius_y = head.radii
    for x, y in canvas.grid.cells():
        if (
            (
                head.sample(x=x, y=y) is None
                and ((x - center_x) / (radius_x + 1.0)) ** 2
                + ((y - center_y) / (radius_y + 1.0)) ** 2
                <= 1.0
            )
            and canvas.get(x=x, y=y) != KEY
            and y > center_y
        ):
            canvas.paint(x=x, y=y, glyph='1')


def draw_head(canvas: Canvas, *, pose: Pose, head: Surface) -> None:
    """Paint the head ellipsoid with its seam and its face."""
    _draw_seam(canvas, head=head)
    for (x, y), point in head.points(canvas):
        canvas.paint(x=x, y=y, glyph=_head_glyph(point))
    _draw_brows(canvas, pose=pose, head=head)
    _draw_eyes(canvas, pose=pose, head=head)
    _draw_beak(canvas, pose=pose, head=head)


def _draw_brows(canvas: Canvas, *, pose: Pose, head: Surface) -> None:
    """Paint the silver-white brows; their ends slope with the expression."""
    sine = math.sin(math.radians(head.yaw))
    for side in (-1, 1):
        for step in range(BROW_STEPS):
            fraction = step / 6.0  # 0 inner .. 1 outer
            longitude = side * (14.0 + 38.0 * fraction)
            slant = pose.brow_slant * (1.0 - fraction) * 0.22
            latitude = -0.80 + slant - 0.10 * fraction + pose.brow_offset_y * 0.25
            x, y, visible = head.project(longitude=longitude, latitude=latitude)
            if visible > BROW_VISIBLE:
                canvas.paint(
                    x=round(x), y=round(y), glyph='W' if side * sine <= BROW_BRIGHT_SIDE else 'w'
                )


def _draw_eyes(canvas: Canvas, *, pose: Pose, head: Surface) -> None:
    """Paint the two LED eyes, narrowed to the columns that face the viewer."""
    spin = pose.eye_style == 'spin'
    head_center_x = head.center[0]
    for index, side in enumerate((-1, 1)):
        x, y, visible = head.project(longitude=side * EYE_LONGITUDE, latitude=EYE_LATITUDE)
        if visible < EYE_VISIBLE:
            continue
        style = pose.eye_style
        if pose.lid >= LID_CLOSED_FROM and style in LIDDED_STYLES:
            style = 'closed'
        bitmap = spinner_bitmap(pose.eye_phase + 4 * index) if spin else EYES[style][index]
        if visible > EYE_FULL_VISIBLE:
            columns = [0, 1, 2]
            left = round(x) - 1
        elif visible > EYE_NARROW_VISIBLE:
            columns = [1, 2] if x > head_center_x else [0, 1]
            left = round(x) if x > head_center_x else round(x) - 1
        else:
            columns = [1]
            left = round(x)
        for column_index, column in enumerate(columns):
            for row in range(3):
                glyph = bitmap[row][column]
                if glyph != CLEAR:
                    canvas.paint(x=left + column_index, y=round(y) - 1 + row, glyph=glyph)


def _draw_beak(canvas: Canvas, *, pose: Pose, head: Surface) -> None:
    """Paint the beak: head-on a small wedge, in profile a hook pointing the way it faces."""
    sine = math.sin(math.radians(head.yaw))
    x, y, visible = head.project(longitude=0.0, latitude=BEAK_LATITUDE)
    if visible <= BEAK_VISIBLE:
        return
    beak_x, beak_y = round(x), round(y)
    if abs(sine) < FRONT_VIEW:
        canvas.paint(x=beak_x, y=beak_y, glyph='B')
        if pose.beak_open:
            canvas.bitmap(rows=['rrr', '.B.'], x=beak_x - 1, y=beak_y + 1)
        else:
            canvas.paint(x=beak_x, y=beak_y + 1, glyph='t')
    else:
        direction = 1 if sine > 0 else -1
        canvas.paint(x=beak_x, y=beak_y, glyph='B')
        canvas.paint(x=beak_x + direction, y=beak_y, glyph='B')
        canvas.paint(x=beak_x + direction, y=beak_y + 1 + pose.beak_open, glyph='t')
        if pose.beak_open:
            canvas.paint(x=beak_x, y=beak_y + 1, glyph='r')
            canvas.paint(x=beak_x + direction, y=beak_y + 1, glyph='r')


def draw_crest(canvas: Canvas, *, pose: Pose, yaw: float, head: Surface) -> None:
    """Paint a silver arrowhead lying on the crown, its tip pointing the way the owl faces."""
    sine = math.sin(math.radians(yaw))
    cosine = math.cos(math.radians(yaw))
    head_center_x, head_center_y = head.center
    head_top = head_center_y - head.radii[1]

    def to_screen(*, lateral: float, forward: float) -> Point:
        return (
            head_center_x + lateral * cosine + forward * sine,
            head_top - 1.0 - pose.crest_lift + 0.5 * (forward * cosine - lateral * sine),
        )

    points = [
        to_screen(lateral=0.0, forward=4.4),
        to_screen(lateral=3.3, forward=-0.6),
        to_screen(lateral=0.0, forward=0.9),
        to_screen(lateral=-3.3, forward=-0.6),
    ]

    def pick(*, x: int, y: int) -> str:
        shade = LIGHT[0] * (x - head_center_x) * 0.2 + LIGHT[1] * (y - head_top) * 0.4
        return ramp_pick('yYwW', shade, low=-1.0, high=0.8) if (x + y) % CREST_PERIOD else 'Y'

    _fill_polygon(canvas, points=points, pick=pick)
    canvas.paint(x=round(points[0][0]), y=round(points[0][1]), glyph='W')


def draw_chest_mark(canvas: Canvas, *, pose: Pose, yaw: float, body: Surface) -> None:
    """Paint the diode symbol, a triangle over a bar, on the chest of front-facing views."""
    sine = math.sin(math.radians(yaw))
    cosine = math.cos(math.radians(yaw))
    if not pose.mark or cosine < CHEST_MARK_VISIBLE:
        return
    body_center_x, body_center_y = body.center
    glyph = pose.mark_glyph
    x = round(body_center_x + body.radii[0] * sine * 0.8)
    y = round(body_center_y + 1.5)
    if cosine > CHEST_MARK_LARGE:
        canvas.bitmap(
            rows=[glyph * 5, CLEAR + glyph * 3 + CLEAR, CLEAR * 2 + glyph + CLEAR * 2, glyph * 5],
            x=x - 2,
            y=y,
        )
    else:
        canvas.bitmap(rows=[glyph * 3, CLEAR + glyph + CLEAR, glyph * 3], x=x - 1, y=y)


class WingShape(BaseModel):
    """The five corners of a spread wing, in screen coordinates."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    front_root: Point
    tip: Point
    trailing: Point
    mid_back: Point
    back_root: Point


def _wing_shape(*, pose: Pose, yaw: float, shoulder: Point, side: int) -> WingShape:
    """Return the corners of one spread wing for the pose's angle, span and sweep.

    Returns:
        The wing's corners.

    """
    sine = math.sin(math.radians(yaw))
    cosine = math.cos(math.radians(yaw))
    shoulder_x, shoulder_y = shoulder
    angle = math.radians(pose.wing_angle)
    span = pose.wing_span
    root_lateral = 5.0
    chord = 4.6

    def project(*, lateral: float, forward: float, height: float) -> Point:
        return (
            shoulder_x + lateral * cosine + forward * sine,
            shoulder_y - height + 0.55 * (forward * cosine - lateral * sine),
        )

    outward = side * (root_lateral + span * math.cos(angle))
    lift = span * math.sin(angle)
    sweep = pose.wing_sweep
    return WingShape(
        front_root=project(lateral=side * root_lateral, forward=1.8, height=0.0),
        tip=project(lateral=outward, forward=-sweep, height=lift),
        trailing=project(lateral=outward - side * 1.2, forward=-sweep - chord, height=lift - 1.0),
        mid_back=project(
            lateral=side * (root_lateral + span * 0.5 * math.cos(angle)),
            forward=-chord * 0.9 - 1.0,
            height=lift * 0.5 - 0.8,
        ),
        back_root=project(lateral=side * root_lateral, forward=-2.6, height=-0.5),
    )


def _draw_wing_ribs(canvas: Canvas, *, wing: WingShape) -> None:
    """Paint the feather ribs fanning from the leading edge to the trailing edge."""
    for index in range(1, WING_RIB_COUNT):
        along = index / WING_RIB_COUNT
        start = (
            wing.front_root[0] + (wing.tip[0] - wing.front_root[0]) * along * 0.35,
            wing.front_root[1] + (wing.tip[1] - wing.front_root[1]) * along * 0.35,
        )
        end = (
            wing.tip[0] + (wing.trailing[0] - wing.tip[0]) * along,
            wing.tip[1] + (wing.trailing[1] - wing.tip[1]) * along,
        )
        canvas.line(
            start=(round(start[0]), round(start[1])), end=(round(end[0]), round(end[1])), glyph='k'
        )


def draw_wing(canvas: Canvas, *, pose: Pose, yaw: float, shoulder: Point, side: int) -> None:
    """Paint one spread wing: a ramp from root to tip, ribs, a bright leading edge and outlines."""
    wing = _wing_shape(pose=pose, yaw=yaw, shoulder=shoulder, side=side)
    points = [wing.front_root, wing.tip, wing.trailing, wing.mid_back, wing.back_root]
    length_squared = max(
        (wing.tip[0] - wing.front_root[0]) ** 2 + (wing.tip[1] - wing.front_root[1]) ** 2, 1.0
    )

    def pick(*, x: int, y: int) -> str:
        along = _clamp(
            value=(
                (x - wing.front_root[0]) * (wing.tip[0] - wing.front_root[0])
                + (y - wing.front_root[1]) * (wing.tip[1] - wing.front_root[1])
            )
            / length_squared,
            low=0.0,
            high=1.0,
        )
        return ramp_pick(
            WINGRAMP, 0.15 + 0.9 * along - (0.3 if side > 0 else 0.0), low=-0.3, high=0.9
        )

    _fill_polygon(canvas, points=points, pick=pick)
    _draw_wing_ribs(canvas, wing=wing)
    for start, end, glyph in (
        (wing.front_root, wing.tip, 'N'),
        (wing.tip, wing.trailing, 'o'),
        (wing.trailing, wing.mid_back, 'o'),
    ):
        canvas.line(
            start=(round(start[0]), round(start[1])),
            end=(round(end[0]), round(end[1])),
            glyph=glyph,
        )


def _body_surface(*, pose: Pose, yaw: float) -> Surface:
    """Return the body ellipsoid: breath stretches it, squash shortens and widens it.

    Returns:
        The body.

    """
    radius_y = BODY_RADIUS_Y + 0.5 * pose.breath - 0.9 * pose.squash
    radius_x = BODY_RADIUS_X + 0.9 * pose.squash
    return Surface(
        center=(
            CENTER_X + pose.body_offset_x,
            BODY_CENTER_Y + pose.body_offset_y + 0.9 * pose.squash,
        ),
        radii=(radius_x, radius_y),
        yaw=yaw,
    )


def _head_surface(*, pose: Pose, yaw: float, body: Surface) -> Surface:
    """Return the head ellipsoid, sitting on top of the body and turned toward the facing side.

    Returns:
        The head.

    """
    sine = math.sin(math.radians(yaw))
    body_center_x, body_center_y = body.center
    return Surface(
        center=(
            body_center_x + pose.head_offset_x + sine * HEAD_TURN,
            body_center_y - body.radii[1] + 0.3 + pose.head_offset_y + 0.9 * pose.squash,
        ),
        radii=(HEAD_RADIUS_X, HEAD_RADIUS_Y),
        yaw=yaw,
    )


def _wing_sides(*, sine: float, cosine: float) -> tuple[int, int]:
    """Return the far and the near wing's side (-1 left, +1 right) for a view.

    Returns:
        ``(far side, near side)``.

    """
    if abs(sine) < SIDE_ON_FROM:  # front-on or back-on views tell the sides by cosine
        return (-1, 1) if cosine > 0 else (1, -1)
    return (-1, 1) if sine > 0 else (1, -1)


def render(direction: str, pose: Pose, extras: Callable[[Canvas], None] | None = None) -> Frame:
    """Draw one frame: the owl facing ``direction`` in ``pose``, with optional extras on top.

    Args:
        direction: One of the eight compass directions (``s``, ``se``, ... ``sw``).
        pose: The pose.
        extras: Draws on the canvas after the owl and before its outline (emote symbols).

    Returns:
        The 32 rows of 32 glyphs.

    """
    yaw = YAW[direction]
    sine = math.sin(math.radians(yaw))
    cosine = math.cos(math.radians(yaw))
    canvas = Canvas()
    draw_shadow(canvas, pose=pose)
    body = _body_surface(pose=pose, yaw=yaw)
    body_center_x, body_center_y = body.center
    shoulder = (body_center_x, body_center_y - SHOULDER_RISE)
    tail_root = (body_center_x, body_center_y + body.radii[1] - TAIL_ROOT_RISE)
    far_side, near_side = _wing_sides(sine=sine, cosine=cosine)
    flying = pose.wings == 'spread'
    if flying:
        draw_wing(canvas, pose=pose, yaw=yaw, shoulder=shoulder, side=far_side)
    if cosine >= 0:
        draw_tail(canvas, pose=pose, yaw=yaw, root=tail_root)
    if pose.legs:
        draw_legs(canvas, pose=pose, yaw=yaw, body=body)
    draw_body(canvas, pose=pose, body=body)
    if cosine < 0:
        draw_tail(canvas, pose=pose, yaw=yaw, root=tail_root)
    draw_chest_mark(canvas, pose=pose, yaw=yaw, body=body)
    head = _head_surface(pose=pose, yaw=yaw, body=body)
    draw_head(canvas, pose=pose, head=head)
    draw_crest(canvas, pose=pose, yaw=yaw, head=head)
    if flying:
        draw_wing(canvas, pose=pose, yaw=yaw, shoulder=shoulder, side=near_side)
    if extras is not None:
        extras(canvas)
    canvas.outline()
    return canvas.rows()


def render_frames(
    *,
    count: int,
    pose_for: Callable[[int], Pose],
    extras_for: Callable[[Canvas, int], None] | None = None,
    direction: str = 's',
) -> list[Frame]:
    """Render an animation's frames: frame ``index`` is drawn in ``pose_for(index)``.

    Args:
        count: How many frames.
        pose_for: The pose of a frame, from its index.
        extras_for: Draws a frame's extras (emote symbols), from the canvas and the index.
        direction: The way the owl faces (the emotes face the viewer, south).

    Returns:
        The frames.

    """
    frames: list[Frame] = []
    for index in range(count):
        extras = None if extras_for is None else _extras_of_frame(extras_for, index=index)
        frames.append(render(direction, pose_for(index), extras))
    return frames


def _extras_of_frame(
    extras_for: Callable[[Canvas, int], None], *, index: int
) -> Callable[[Canvas], None]:
    """Return ``extras_for`` bound to one frame's index.

    Returns:
        A function of the canvas alone.

    """

    def extras(canvas: Canvas) -> None:
        extras_for(canvas, index)

    return extras
