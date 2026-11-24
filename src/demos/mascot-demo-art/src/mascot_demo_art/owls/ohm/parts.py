"""Ohm's parts, palette and renderer.

Ohm is drawn from a lit ellipsoid: every body pixel gets a sphere normal, and the face disc, eyes,
beak, folded wings, resistor bands and light all come from that normal.  That keeps all eight
directions consistent (and the west directions lit from the upper left rather than mirrored) without
hand-drawing eight bodies.  The Omega halo is a billboard: it is the same in every direction, so it
never mirrors.

Conventions: x grows right, y grows down, the figure is drawn in the square 0 to 31, and a canvas
is the owl's FRAME (the figure at its center).
"""

from __future__ import annotations

import math
from types import MappingProxyType
from typing import TYPE_CHECKING, Final, Literal, NamedTuple

from pydantic import BaseModel, ConfigDict

from mascot_demo_art.canvas_bounds import GROWN_LOOK_HIGH, GROWN_LOOK_LOW, GlyphGrid
from mascot_demo_art.drawing.canvas import NEIGHBOR_STEPS
from mascot_demo_art.owl_sprite import TRANSPARENCY_KEY, OwlFrame

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping

type Canvas = GlyphGrid
# The eight directions Ohm faces (the demo's); an unknown one is refused
type Direction = Literal['s', 'se', 'e', 'ne', 'n', 'nw', 'w', 'sw']
type Cell = tuple[int, int]
type Point = tuple[float, float]
type Vector = tuple[float, float, float]

KEY: Final = TRANSPARENCY_KEY
# This owl's frame: every frame's size, its figure (0 to 31 on both axes) at the center
FRAME: Final = OwlFrame(width=42, height=34)
# Azimuth of the facing direction: 0 faces the viewer, 90 faces screen-right, 180 faces away.
THETA: Final = {'s': 0, 'se': 45, 'e': 90, 'ne': 135, 'n': 180, 'nw': -135, 'w': -90, 'sw': -45}

PALETTE: Final[Mapping[str, tuple[int, int, int, int]]] = MappingProxyType({
    KEY: (255, 0, 255, 255),
    'o': (0x3B, 0x20, 0x15, 255),  # outline
    'q': (0xA3, 0x77, 0x4A, 255),
    'Q': (0xC9, 0x9B, 0x65, 255),  # sand ramp, dark to light
    'h': (0xE6, 0xC5, 0x8C, 255),
    'H': (0xF7, 0xE3, 0xB4, 255),
    't': (0x5C, 0x2A, 0x1A, 255),
    'T': (0x8E, 0x44, 0x29, 255),  # terracotta ramp
    'r': (0xB8, 0x61, 0x3E, 255),
    'R': (0xDB, 0x84, 0x60, 255),
    'g': (0x8F, 0x64, 0x14, 255),
    'G': (0xC9, 0x95, 0x24, 255),  # gold ramp (halo)
    'y': (0xF5, 0xC8, 0x4A, 255),
    'Y': (0xFF, 0xEF, 0xA8, 255),
    'n': (0x6B, 0x3F, 0x22, 255),
    'k': (0x1E, 0x16, 0x12, 255),  # resistor bands: brown, black
    'x': (0xC0, 0x3A, 0x2B, 255),  # resistor band: red
    'w': (0x8A, 0x90, 0x99, 255),
    'W': (0xD3, 0xD8, 0xDC, 255),  # wire leads
    'c': (0x4F, 0xE3, 0xFF, 255),
    'C': (0xD6, 0xFC, 0xFF, 255),  # Lucid cyan, hot core
    'd': (0x18, 0x6E, 0x8C, 255),
    'e': (0x2F, 0xA9, 0xCC, 255),  # dim and mid cyan
    'b': (0xF0, 0xA0, 0x30, 255),
    'B': (0xB0, 0x66, 0x1C, 255),  # beak
    's': (0x2A, 0x1A, 0x12, 110),  # ground shadow
    'a': (0xF5, 0xC8, 0x4A, 85),
    'A': (0xFF, 0xE0, 0x80, 150),  # halo glow (soft)
    # extensions used by the emote modules
    '8': (0xFF, 0x6F, 0xA8, 255),
    '9': (0xB8, 0x2E, 0x68, 255),
    'f': (0xFF, 0xC2, 0xDA, 255),
    'j': (0xE0, 0x4A, 0x2A, 255),
    'J': (0x8C, 0x1E, 0x14, 255),
    'l': (0xFF, 0xD8, 0x5C, 255),
    'L': (0xFF, 0xFB, 0xD0, 255),
    'm': (0x7F, 0xD0, 0xFF, 255),
    'M': (0x3A, 0x8F, 0xD0, 255),
})
# Soft glyphs are not part of the silhouette: no outline is drawn around them.
SOFT: Final = frozenset('saA')

BODY_CENTER_X: Final = 16.0
BODY_CENTER_Y: Final = 17.6
BODY_RADIUS_X: Final = 9.8
BODY_RADIUS_Y: Final = 8.3
# Side views turn this much towards the viewer (up to a quarter turn) so the face stays readable
PROFILE_TURN: Final = 0.82
QUARTER_TURN_DEGREES: Final = 90
# The superellipse exponent of the pebble's silhouette (2.0 would be an ellipse)
PEBBLE_EXPONENT: Final = 2.5
# The smallest normal depth: it keeps the rim from flattening to zero, so every sample faces the
# viewer (its normalized depth is at least about 0.16) and has a front to shade
MINIMUM_NORMAL_DEPTH_SQUARED: Final = 0.03
_LIGHT_DIRECTION: Final = (-0.5, -0.62, 0.6)
_LIGHT_LENGTH: Final = math.sqrt(sum(component * component for component in _LIGHT_DIRECTION))
LIGHT: Final[Vector] = (
    _LIGHT_DIRECTION[0] / _LIGHT_LENGTH,
    _LIGHT_DIRECTION[1] / _LIGHT_LENGTH,
    _LIGHT_DIRECTION[2] / _LIGHT_LENGTH,
)
# Lambert values below which a pixel is in shade level 0, 1 and 2 (above the last: level 3)
SHADE_THRESHOLDS: Final = (-0.05, 0.32, 0.64)
BRIGHTEST_LEVEL: Final = 3

SAND: Final = 'qQhH'
TERRACOTTA: Final = 'tTrR'
# The body's resistor bands: (top, bottom, glyph) in rows below the body's center: brown, black, red
# (gold is the headband)
BANDS: Final = ((0.4, 2.0, 'n'), (3.2, 4.5, 'k'), (5.6, 7.0, 'x'))
# The normal's height (negative is up) above which the crown starts, and the gold headband's range
CROWN_HEIGHT: Final = -0.62
HEADBAND_RANGE: Final = (-0.67, -0.56)
# Bands wrap the body only below this normal height
BAND_TOP_HEIGHT: Final = -0.2
BAND_CURVE: Final = 1.8
# The feather scallop texture lightens every fourth diagonal pixel, except where the body faces us
SCALLOP_PERIOD: Final = 4
SCALLOP_MINIMUM_LEVEL: Final = 2
SCALLOP_FACING_LIMIT: Final = 0.85
FACING_LIFT: Final = 0.2
# The level from which the headband is gold rather than dark
HEADBAND_LIT_LEVEL: Final = 2

# The shadow on the ground
SHADOW_CENTER_X: Final = 16
SHADOW_CENTER_Y: Final = 29.6
SHADOW_RADIUS_X: Final = 9.0
SHADOW_RADIUS_Y: Final = 1.5

# The Omega halo
HALO_CENTER_X: Final = 16
HALO_CENTER_Y: Final = 5.9
HALO_RADIUS_X: Final = 5.6
HALO_RADIUS_Y: Final = 3.3
HALO_GAP: Final = math.radians(52)
# The ring spans this fraction of the radius inward from the rim; inside it is the halo's interior
HALO_INNER_RADIUS: Final = 0.72
HALO_FOOT_LENGTH: Final = 4
HALO_FOOT_OFFSET: Final = 0.4
# Highlight cut-offs of the ring's light, brightest first
HALO_LIGHT_BRIGHT: Final = 0.55
HALO_LIGHT_MID: Final = 0.05
HALO_LIGHT_DIM: Final = -0.5
# The loading comet's head and tail, in degrees along the arc
HALO_COMET_HEAD: Final = 13
HALO_COMET_TAIL: Final = 34
# The halo glow: a soft ring from this strength, the bright one from the next
HALO_GLOW_RING: Final = 2
HALO_GLOW_BRIGHT: Final = 3
HALO_GLOW_DISTANCE: Final = 2
GEM_GLYPHS: Final = {'cyan': 'decC', 'red': 'JJjL'}

# The tail is only visible from behind
TAIL_ROWS: Final = 4
TAIL_SOLID_ROWS: Final = 3
TAIL_SPINE_WIDTH: Final = 0.6
# A leg's foot points outward when the owl is seen from this far to the side
LEG_SIDE_VIEW: Final = 0.3
# The beak is drawn from the front below this sideways view, and not at all deep behind the body
BEAK_FRONT_VIEW: Final = 0.55
BEAK_HIDDEN_DEPTH: Final = -0.1

# The face: the disc's elevation, its half-angle, and the rim ring's width
FACE_ELEVATION: Final = math.radians(34)
FACE_HALF_ANGLE: Final = math.radians(38)
FACE_RIM_WIDTH: Final = 0.05
# Where the eyes sit and how far they stay visible round the body
EYE_AZIMUTH: Final = math.radians(27)
EYE_ELEVATION: Final = math.radians(28)
EYE_VISIBLE_DEPTH: Final = 0.12
BLUSH_VISIBLE_DEPTH: Final = 0.3
# Folded wings sit on the body's sides, a feather oval each
FOLDED_WING_AZIMUTH: Final = 80
FOLDED_WING_AZIMUTH_BACK: Final = 45
WING_OVAL_HALF_ANGLE: Final = math.radians(27)
WING_OVAL_HALF_HEIGHT: Final = 0.62
WING_OVAL_RIM: Final = 0.72
WING_TIP_ELEVATION: Final = -0.35

# The eyes: an eye whose center is this close to the face's center looks straight ahead
EYE_INNER_TOLERANCE: Final = 0.4
EYE_OUTLINE_DISTANCE: Final = 1.05
EYE_PUPIL_DISTANCE: Final = 0.72
EYE_SPIRAL_DISTANCE: Final = 0.78
# Eye style shapes: the closed lash line, the happy arch and the cross's arms
CLOSED_LASH_HALF_HEIGHT: Final = 0.6
HAPPY_ARCH_HALF_HEIGHT: Final = 0.55
CROSS_HALF_WIDTH: Final = 0.7
CROSS_HALF_HEIGHT: Final = 2
SPIRAL_ARM_HALF_WIDTH: Final = 0.5
# The iris is cyan above the first depth, mid cyan to the second, dim below; the glint is on its
# left
IRIS_MID_DEPTH: Final = 0.9
IRIS_LOW_DEPTH: Final = 1.6
IRIS_GLINT_X: Final = -0.3
EYE_HEART_ROWS: Final = (' 8 8 ', '88888', ' 888 ', '  8  ')
BEAK_FRONT_ROWS: Final = {
    0: ('bbb', 'bBb', ' B '),
    1: ('bbb', 'ooo', 'oBo'),
    2: ('bbb', 'ooo', 'ooo', 'oBo'),
}
BEAK_SIDE_SHAPES: Final = ((2, 'b'), (3, 'b'), (2, 'B'))
BEAK_SIDE_OPEN_SHAPES: Final = ((2, 'b'), (2, 'o'), (3, 'B'))

# The spread wings
WING_FAR_DEPTH: Final = 0.2
WING_FAR_DIM: Final = {'R': 'r', 'r': 'T', 'T': 't', 'h': 'Q', 'Q': 'q', 'q': 'q'}
WING_UNDERSIDE_FLAP: Final = 0.5
WING_FEATHERS: Final = 5
WING_FEATHER_SPACING: Final = 0.8
WING_TIP_SPACING: Final = 1.7
WING_EDGE_OFFSET: Final = 0.9
WING_WEB_FRACTION: Final = 0.6
# Spread wings' feather tips keep this distance inside the grown-look bounds: (left, right, top,
# bottom)
WING_MARGIN: Final = (3.4, 3.4, 2.5, 2.0)
# The area the wing tips stay in (the owner's grown look, 2026-11-24: fixed, never the canvas's
# bounds): lowest and highest x, lowest and highest y, so -12.6 to 44.6 and -13.5 to 46.0
WING_AREA: Final = (
    GROWN_LOOK_LOW + WING_MARGIN[0],
    GROWN_LOOK_HIGH - WING_MARGIN[1],
    GROWN_LOOK_LOW + WING_MARGIN[2],
    GROWN_LOOK_HIGH - WING_MARGIN[3],
)

# Small bitmaps for the emotes ('.' is transparent).
HEART: Final = ['.f.8.', '88888', '.888.', '..9..']
SPARKLE: Final = ['.y.', 'yCy', '.y.']
BANG: Final = ['ll', 'lL', 'll', 'll', '..', 'll']
QUESTION: Final = ['.cc.', 'c..c', '...c', '..c.', '.c..', '....', '.c..']
SMALL_Z: Final = ['ccc', '.c.', 'ccc']
LARGE_Z: Final = ['cccc', '..c.', '.c..', 'cccc']
VEIN: Final = ['.j.j', 'jjjj', '.j.j', 'jjjj']
BULB_OFF: Final = ['.www.', 'wWqqw', 'wqqqw', 'wqqqw', '.www.', '.WwW.', '..w..']
BULB_ON: Final = ['.lll.', 'lLLLl', 'lLLLl', 'lLLLl', '.lll.', '.WwW.', '..w..']
PUFF: Final = ['.HH.', 'HHHH', '.HH.']


class Pose(BaseModel):
    """How Ohm stands in one frame: where it is, what its parts do and what its face shows."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    direction: Direction = 's'
    body_offset_x: float = 0.0
    body_offset_y: float = 0.0
    squash: float = 1.0  # vertical scale of the body, anchored at the base
    halo_offset_x: float = 0.0
    halo_offset_y: float = 0.0
    halo_glow: int = 2  # 0 none .. 3 bright
    gem: int = 2  # apex gem brightness 0..3
    band_glow: int = 0  # 0 off, 1 gold, 2 bright
    wings: Literal['folded', 'spread'] = 'folded'
    flap: float = 0.0  # +1 up-stroke, -1 down-stroke
    left_lift: int = 0
    right_lift: int = 0
    legs: Literal['stand', 'dangle'] = 'stand'
    shadow: float = 1.0  # radius scale, 0 hides
    openness: float = 0.6  # eye opening: 0 closed .. 1 wide
    slant: float = 0.0  # lid slant: positive angry, negative sad
    eye_style: Literal['normal', 'happy', 'closed', 'heart', 'spiral', 'cross'] = 'normal'
    look_offset_x: int = 0
    look_offset_y: int = 0
    beak_open: int = 0
    blush: int = 0
    band_lit: int = -1  # index of the one resistor band that glows (loading chase), -1 none
    # Degrees along the halo arc (-128 left foot .. +128 right foot); None: no comet
    halo_comet: float | None = None
    gem_tint: Literal['cyan', 'red'] = 'cyan'


class BodyFrame(BaseModel):
    """Geometry of the body for one pose; shared by every part."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    center_x: float
    center_y: float
    radius_x: float
    radius_y: float
    theta: float


class BodySample(NamedTuple):
    """One body pixel: its glyph, its unit surface normal and its shade level.

    A tuple, not a model: the renderer builds one for every pixel of every part.
    """

    glyph: str
    normal: Vector
    level: int


class EyePlacement(NamedTuple):
    """Where one eye sits on the body: its pixel position, its depth (1 faces us) and its side."""

    x: float
    y: float
    depth: float
    side: int


class EyeGeometry(BaseModel):
    """One eye's size and which way its inner corner lies."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    center_x: float
    center_y: float
    half_width: float
    half_height: float
    inner_sign: int


class HaloShape(BaseModel):
    """The halo's ring cells and the cells inside it, for the glow around the finished frame."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    ring_cells: frozenset[Cell]
    interior: frozenset[Cell]


class WingFan(BaseModel):
    """One spread wing: the way its feathers point, their root and how it is lit."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    direction: Point
    normal: Point
    shoulder: Point
    span: float
    far: bool
    underside: bool


type Extras = Callable[[Canvas, BodyFrame], None]


def new_canvas() -> Canvas:
    """Return a canvas of transparency key.

    Returns:
        A ``GlyphGrid`` of key glyphs over Ohm's frame (or more while the triage tool measures).

    """
    return GlyphGrid(fill=KEY, frame=FRAME)


def put(canvas: Canvas, *, x: float, y: float, glyph: str) -> None:
    """Paint one pixel at the nearest cell; anything off the canvas is ignored."""
    column = round(x)
    row = round(y)
    canvas.set(x=column, y=row, glyph=glyph)


def stamp(canvas: Canvas, *, x: float, y: float, rows: list[str]) -> None:
    """Draw a small bitmap with its top-left at (x, y); '.' is skipped."""
    for row_index, row in enumerate(rows):
        for column_index, character in enumerate(row):
            if character != '.':
                put(canvas, x=x + column_index, y=y + row_index, glyph=character)


def line(canvas: Canvas, *, start: Point, end: Point, glyph: str) -> None:
    """Paint a straight line of pixels from ``start`` to ``end``."""
    start_x, start_y = start
    end_x, end_y = end
    steps = int(max(abs(end_x - start_x), abs(end_y - start_y)) * 2) + 1
    for step in range(steps + 1):
        fraction = step / steps
        put(
            canvas,
            x=start_x + (end_x - start_x) * fraction,
            y=start_y + (end_y - start_y) * fraction,
            glyph=glyph,
        )


def point_in_polygon(*, x: float, y: float, points: list[Point]) -> bool:
    """Tell whether a point is inside a polygon (even-odd rule).

    Returns:
        True when it is inside.

    """
    inside = False
    count = len(points)
    for index in range(count):
        start_x, start_y = points[index]
        end_x, end_y = points[(index + 1) % count]
        if (start_y > y) != (end_y > y) and x < (end_x - start_x) * (y - start_y) / (
            end_y - start_y
        ) + start_x:
            inside = not inside
    return inside


def fill_polygon(canvas: Canvas, *, points: list[Point], glyph: str) -> None:
    """Fill a convex-ish polygon with one glyph."""
    columns = [point[0] for point in points]
    rows = [point[1] for point in points]
    low_x, high_x, low_y, high_y = canvas.bounds()
    for y in range(max(low_y, int(min(rows))), min(high_y, int(max(rows)) + 1)):
        for x in range(max(low_x, int(min(columns))), min(high_x, int(max(columns)) + 1)):
            if point_in_polygon(x=x + 0.5, y=y + 0.5, points=points):
                canvas.set(x=x, y=y, glyph=glyph)


def shade_level(lambert: float) -> int:
    """Return the shade level (0 darkest .. 3 lightest) for a Lambert value.

    Returns:
        The level.

    """
    for level, threshold in enumerate(SHADE_THRESHOLDS):
        if lambert < threshold:
            return level
    return BRIGHTEST_LEVEL


def dot(first: Vector, second: Vector) -> float:
    """Return the dot product of two vectors.

    Returns:
        The product.

    """
    return first[0] * second[0] + first[1] * second[1] + first[2] * second[2]


def visual_theta(degrees: float) -> float:
    """Turn side views a little towards the viewer so the face stays readable in profile.

    Returns:
        The azimuth to draw, in degrees.

    """
    return degrees * PROFILE_TURN if abs(degrees) <= QUARTER_TURN_DEGREES else degrees


def frame_for(pose: Pose) -> BodyFrame:
    """Return the body's geometry for a pose.

    Returns:
        The frame.

    """
    squash = pose.squash
    radius_y = BODY_RADIUS_Y * squash
    base = BODY_CENTER_Y + BODY_RADIUS_Y + pose.body_offset_y
    return BodyFrame(
        center_x=BODY_CENTER_X + pose.body_offset_x,
        center_y=base - radius_y,
        radius_x=BODY_RADIUS_X,
        radius_y=radius_y,
        theta=math.radians(visual_theta(THETA[pose.direction])),
    )


def sphere_point(frame: BodyFrame, *, azimuth: float, elevation: float) -> Vector:
    """Return the screen position and depth of a point on the body.

    Args:
        frame: The body.
        azimuth: Radians round the body.
        elevation: Radians above its equator.

    Returns:
        ``(x, y, depth)``.

    """
    normal_x = math.cos(elevation) * math.sin(azimuth)
    normal_y = -math.sin(elevation)
    normal_z = math.cos(elevation) * math.cos(azimuth)
    return (
        frame.center_x + normal_x * frame.radius_x,
        frame.center_y + normal_y * frame.radius_y,
        normal_z,
    )


def draw_shadow(canvas: Canvas, *, pose: Pose) -> None:
    """Draw the ground shadow, an ellipse that shrinks as the owl rises."""
    if pose.shadow <= 0:
        return
    radius_x = SHADOW_RADIUS_X * pose.shadow
    radius_y = SHADOW_RADIUS_Y * pose.shadow
    for x, y in canvas.cells():
        if ((x + 0.5 - SHADOW_CENTER_X - pose.body_offset_x) / radius_x) ** 2 + (
            (y + 0.5 - SHADOW_CENTER_Y) / radius_y
        ) ** 2 <= 1:
            canvas.set(x=x, y=y, glyph='s')


def _halo_ring(
    canvas: Canvas, *, center_x: float, center_y: float
) -> list[tuple[int, int, float, float, float]]:
    """Return the halo ring's cells, with the gap at the bottom left out.

    Returns:
        ``(x, y, delta x, delta y, radius)`` for each cell.

    """
    ring: list[tuple[int, int, float, float, float]] = []
    for x, y in canvas.cells():
        delta_x = x + 0.5 - center_x
        delta_y = y + 0.5 - center_y
        radius = math.hypot(delta_x / HALO_RADIUS_X, delta_y / HALO_RADIUS_Y)
        if not (HALO_INNER_RADIUS < radius <= 1.0):
            continue
        if delta_y > 0 and math.atan2(abs(delta_x), delta_y) < HALO_GAP:
            continue
        ring.append((x, y, delta_x, delta_y, radius))
    return ring


def _halo_glyph(*, lit: float) -> str:
    """Return the gold ramp's glyph for the ring's light.

    Returns:
        The glyph.

    """
    if lit > HALO_LIGHT_BRIGHT:
        return 'Y'
    if lit > HALO_LIGHT_MID:
        return 'y'
    return 'G' if lit > HALO_LIGHT_DIM else 'g'


def _paint_halo_ring(
    canvas: Canvas, *, pose: Pose, ring: list[tuple[int, int, float, float, float]]
) -> None:
    """Paint the ring in gold, with the loading comet over it when the pose has one."""
    for x, y, delta_x, delta_y, radius in ring:
        lit = (-delta_x * 0.6 - delta_y * 0.8) / 4 + (1.0 - radius) * -0.5
        canvas.set(x=x, y=y, glyph=_halo_glyph(lit=lit))
        if pose.halo_comet is not None:
            angle = math.degrees(math.atan2(delta_x, -delta_y))
            distance = pose.halo_comet - angle
            if abs(distance) < HALO_COMET_HEAD:
                canvas.set(x=x, y=y, glyph='C')
            elif HALO_COMET_HEAD <= distance < HALO_COMET_TAIL:
                canvas.set(x=x, y=y, glyph='Y')


def _paint_halo_feet(canvas: Canvas, *, center_x: float, end_y: float) -> None:
    """Paint the flared feet where the arch's two ends stop."""
    end_x = HALO_RADIUS_X * math.sin(HALO_GAP)
    for side in (-1, 1):
        for step in range(HALO_FOOT_LENGTH):
            x = center_x + side * (end_x + step - HALO_FOOT_OFFSET)
            canvas.set(x=int(x), y=int(end_y), glyph='y' if step < HALO_FOOT_LENGTH - 1 else 'G')
            canvas.set(
                x=int(x), y=int(end_y) + 1, glyph='G' if step < HALO_FOOT_LENGTH - 1 else 'g'
            )


def draw_halo(canvas: Canvas, *, pose: Pose) -> HaloShape:
    """Draw the Omega: a billboard arch with flared feet, a cyan gem at the apex.

    Returns:
        The ring and interior cells, for the soft glow drawn after the outline.

    """
    center_x = HALO_CENTER_X + pose.halo_offset_x
    center_y = HALO_CENTER_Y + pose.halo_offset_y
    ring = _halo_ring(canvas, center_x=center_x, center_y=center_y)
    _paint_halo_ring(canvas, pose=pose, ring=ring)
    end_y = center_y + HALO_RADIUS_Y * math.cos(HALO_GAP)
    _paint_halo_feet(canvas, center_x=center_x, end_y=end_y)
    gem_glyphs = GEM_GLYPHS[pose.gem_tint]
    apex_x = int(center_x)
    apex_y = int(center_y - HALO_RADIUS_Y + 0.2)
    for offset in (-1, 0):
        canvas.set(x=apex_x + offset, y=apex_y, glyph=gem_glyphs[pose.gem])
        canvas.set(x=apex_x + offset, y=apex_y + 1, glyph=gem_glyphs[max(pose.gem - 1, 0)])
    interior = frozenset(
        (x, y)
        for x, y in canvas.cells()
        if math.hypot((x + 0.5 - center_x) / HALO_RADIUS_X, (y + 0.5 - center_y) / HALO_RADIUS_Y)
        <= HALO_INNER_RADIUS
        and y + 0.5 < end_y + 1
    )
    return HaloShape(ring_cells=frozenset((x, y) for x, y, *_ in ring), interior=interior)


def draw_tail(canvas: Canvas, *, frame: BodyFrame) -> None:
    """Draw a short terracotta fan behind the body, only visible when the owl faces away."""
    center_x = frame.center_x - math.sin(frame.theta) * 6.5
    top = frame.center_y + frame.radius_y - 3 + (1 if math.cos(frame.theta) < 0 else -1)
    for row in range(TAIL_ROWS):
        half = 2.8 + row * 0.5
        for x in canvas.columns():
            if abs(x + 0.5 - center_x) <= half:
                glyph = 'T' if row < TAIL_SOLID_ROWS else 't'
                if abs(x + 0.5 - center_x) < TAIL_SPINE_WIDTH and row > 0:
                    glyph = 'r'
                put(canvas, x=x, y=top + row, glyph=glyph)


def draw_legs(canvas: Canvas, *, pose: Pose, frame: BodyFrame) -> None:
    """Draw the two wire legs and their gold feet, one lifted at a time when walking."""
    theta = frame.theta
    spread = 1.4 + 2.2 * abs(math.cos(theta))
    bottom = frame.center_y + frame.radius_y
    for side, lift in ((-1, pose.left_lift), (1, pose.right_lift)):
        leg_x = frame.center_x + side * spread
        leg_y_shift = -side * math.sin(theta) * 0.9
        foot_y = bottom + 2.2 - lift if pose.legs == 'dangle' else 28.6 + leg_y_shift - lift
        for y in range(int(bottom - 2), int(foot_y) + 1):
            put(canvas, x=leg_x, y=y, glyph='w' if y % 2 == 0 else 'W')
        # The foot points where the owl looks; seen from the front or back, outward
        direction = (
            1
            if math.sin(theta) > LEG_SIDE_VIEW
            else -1
            if math.sin(theta) < -LEG_SIDE_VIEW
            else side
        )
        put(canvas, x=leg_x + direction, y=foot_y, glyph='y')
        put(canvas, x=leg_x + 2 * direction, y=foot_y, glyph='G')
        put(canvas, x=leg_x, y=foot_y, glyph='y')


def _surface_normal(frame: BodyFrame, *, x: int, y: int) -> Vector | None:
    """Return the unit surface normal of the pebble at a pixel, or None outside its silhouette.

    The silhouette is a flattened-base superellipse; the normals are an ellipsoid's.

    Returns:
        The normal.

    """
    normal_x = (x + 0.5 - frame.center_x) / frame.radius_x
    normal_y = (y + 0.5 - frame.center_y) / frame.radius_y
    if abs(normal_x) ** PEBBLE_EXPONENT + abs(normal_y) ** PEBBLE_EXPONENT > 1.0:
        return None
    squared = normal_x * normal_x + normal_y * normal_y
    normal_z = math.sqrt(max(MINIMUM_NORMAL_DEPTH_SQUARED, 1 - squared))
    length = math.sqrt(squared + normal_z * normal_z)
    return (normal_x / length, normal_y / length, normal_z / length)


def _feather_glyph(frame: BodyFrame, *, x: int, y: int, normal: Vector, level: int) -> str:
    """Return the sand or terracotta feather glyph of a body pixel, with its scallop texture.

    Returns:
        The glyph.

    """
    theta = frame.theta
    facing = (math.sin(theta), FACING_LIFT, math.cos(theta))
    facing_length = math.sqrt(sum(component * component for component in facing))
    in_front = dot(normal, facing) / facing_length
    crown = normal[1] < CROWN_HEIGHT
    ramp = TERRACOTTA if crown else SAND
    glyph = ramp[level]
    scallop = level >= SCALLOP_MINIMUM_LEVEL and (x + 2 * y) % SCALLOP_PERIOD == 0
    if scallop and (crown or in_front < SCALLOP_FACING_LIMIT):
        glyph = ramp[level - 1]
    return glyph


def _band_glyph(pose: Pose, frame: BodyFrame, *, y: int, sample: BodySample) -> str:
    """Return a body pixel's glyph once the headband and the resistor bands are laid over it.

    The bands wrap the body: their height is measured on the ring, so they curve.

    Returns:
        The glyph.

    """
    glyph, normal, level = sample
    normal_y = normal[1]
    if (
        HEADBAND_RANGE[0] <= normal_y < HEADBAND_RANGE[1]
    ):  # the gold tolerance band, at the crown's edge
        glyph = 'y' if level >= HEADBAND_LIT_LEVEL else 'G'
        if pose.band_glow:
            glyph = 'Y'
    band_height = (y + 0.5 - frame.center_y) - BAND_CURVE * normal[2]
    for band_index, (low, high, band_glyph) in enumerate(BANDS):
        if low <= band_height < high and normal_y > BAND_TOP_HEIGHT:
            glyph = band_glyph
            if pose.band_lit == band_index:
                glyph = 'Y'
            elif pose.band_glow:
                glyph = 'G' if band_glyph == 'k' else 'Y' if pose.band_glow > 1 else 'y'
    return glyph


def body_pixel(pose: Pose, frame: BodyFrame, *, x: int, y: int) -> BodySample | None:
    """Return one body pixel, or None outside the pebble.

    Returns:
        The pixel's glyph, normal and shade level.

    """
    normal = _surface_normal(frame, x=x, y=y)
    if normal is None:
        return None
    level = shade_level(dot(normal, LIGHT))
    feathers = BodySample(
        glyph=_feather_glyph(frame, x=x, y=y, normal=normal, level=level),
        normal=normal,
        level=level,
    )
    return BodySample(
        glyph=_band_glyph(pose, frame, y=y, sample=feathers), normal=normal, level=level
    )


def body_samples(
    canvas: Canvas, pose: Pose, frame: BodyFrame
) -> Iterator[tuple[int, int, BodySample]]:
    """Yield every body pixel, row by row.

    Yields:
        ``(x, y, sample)`` for each pixel inside the pebble.

    """
    for x, y in canvas.cells():
        sample = body_pixel(pose, frame, x=x, y=y)
        if sample:
            yield x, y, sample


def draw_body(canvas: Canvas, *, pose: Pose, frame: BodyFrame) -> None:
    """Draw the pebble body."""
    for x, y, sample in body_samples(canvas, pose, frame):
        canvas.set(x=x, y=y, glyph=sample.glyph)


def draw_wings_folded(canvas: Canvas, *, pose: Pose, frame: BodyFrame) -> None:
    """Draw the folded wings: a lit feather oval on each side of the body."""
    theta = frame.theta
    samples = list(body_samples(canvas, pose, frame))
    for side in (-1, 1):
        wing_azimuth = theta + side * math.radians(
            FOLDED_WING_AZIMUTH + FOLDED_WING_AZIMUTH_BACK * max(0.0, -math.cos(theta))
        )
        for x, y, sample in samples:
            normal_x, normal_y, normal_z = sample.normal
            azimuth = math.atan2(normal_x, normal_z)
            elevation = math.asin(max(-1, min(1, -normal_y)))
            delta = (azimuth - wing_azimuth + math.pi) % (2 * math.pi) - math.pi
            oval = (delta / WING_OVAL_HALF_ANGLE) ** 2 + (
                (elevation + 0.2) / WING_OVAL_HALF_HEIGHT
            ) ** 2
            if oval < 1.0:
                glyph = TERRACOTTA[min(BRIGHTEST_LEVEL, max(0, sample.level))]
                if elevation < WING_TIP_ELEVATION and (x + y) % 2 == 0:
                    glyph = TERRACOTTA[max(0, sample.level - 1)]  # feather tips
                if oval > WING_OVAL_RIM:
                    glyph = TERRACOTTA[max(0, sample.level - 1)]
                canvas.set(x=x, y=y, glyph=glyph)


def eye_placements(frame: BodyFrame) -> list[EyePlacement]:
    """Return where the two eyes sit on the body.

    Returns:
        The left and right eye.

    """
    placements: list[EyePlacement] = []
    for side in (-1, 1):
        x, y, depth = sphere_point(
            frame, azimuth=frame.theta + side * EYE_AZIMUTH, elevation=EYE_ELEVATION
        )
        placements.append(EyePlacement(x=x, y=y, depth=depth, side=side))
    return placements


def _draw_face_disc(canvas: Canvas, *, pose: Pose, frame: BodyFrame) -> None:
    """Draw the lighter facial disc with its terracotta rim."""
    theta = frame.theta
    face: Vector = (
        math.cos(FACE_ELEVATION) * math.sin(theta),
        -math.sin(FACE_ELEVATION),
        math.cos(FACE_ELEVATION) * math.cos(theta),
    )
    threshold = math.cos(FACE_HALF_ANGLE)
    for x, y, sample in body_samples(canvas, pose, frame):
        ring_value = dot(sample.normal, face)
        if ring_value > threshold:
            level = sample.level
            glyph = SAND[min(BRIGHTEST_LEVEL, level + 1)] if level >= 1 else SAND[1]
            if ring_value < threshold + FACE_RIM_WIDTH:
                glyph = 'T' if level < SCALLOP_MINIMUM_LEVEL else 'r'  # terracotta rim of the disc
            canvas.set(x=x, y=y, glyph=glyph)


def draw_face(canvas: Canvas, *, pose: Pose, frame: BodyFrame) -> None:
    """Draw the facial disc, the eyes, the beak and the blush."""
    _draw_face_disc(canvas, pose=pose, frame=frame)
    face_center_x = sphere_point(frame, azimuth=frame.theta, elevation=FACE_ELEVATION)[0]
    for placement in eye_placements(frame):
        if placement.depth > EYE_VISIBLE_DEPTH:
            draw_eye(canvas, pose=pose, placement=placement, face_center_x=face_center_x)
    draw_beak(canvas, pose=pose, frame=frame)
    if pose.blush:
        for placement in eye_placements(frame):
            if placement.depth > BLUSH_VISIBLE_DEPTH:
                for offset in (-1, 0, 1):
                    put(
                        canvas,
                        x=placement.x + offset,
                        y=placement.y + 3.4,
                        glyph='8' if offset < 1 else 'f',
                    )


def draw_eye(canvas: Canvas, *, pose: Pose, placement: EyePlacement, face_center_x: float) -> None:
    """Draw one eye in the pose's eye style."""
    half_width = 2.7 * (0.3 + 0.7 * placement.depth)
    half_height = 2.6
    inner_sign = 1 if face_center_x > placement.x else -1
    if abs(face_center_x - placement.x) < EYE_INNER_TOLERANCE:
        inner_sign = -placement.side
    eye = EyeGeometry(
        center_x=placement.x,
        center_y=placement.y,
        half_width=half_width,
        half_height=half_height,
        inner_sign=inner_sign,
    )
    first_x = int(placement.x - half_width - 0.5)
    last_x = int(placement.x + half_width + 0.5)
    for y in range(int(placement.y - half_height - 1), int(placement.y + half_height + 2)):
        for x in range(first_x, last_x + 1):
            normal_x = (x + 0.5 - placement.x) / (half_width + 0.3)
            normal_y = (y + 0.5 - placement.y) / half_height
            distance = normal_x * normal_x + normal_y * normal_y
            if distance > EYE_OUTLINE_DISTANCE:
                continue
            glyph = eye_pixel(pose, eye, x=x, y=y, distance=distance)
            if glyph:
                canvas.set(x=x, y=y, glyph=glyph)


def _closed_eye_pixel(*, relative_y: float) -> str | None:
    """Return the glyph of a closed eye's lash line at a pixel, or None.

    Returns:
        The glyph.

    """
    return 'o' if abs(relative_y - 0.8) < CLOSED_LASH_HALF_HEIGHT else None


def _happy_eye_pixel(*, eye: EyeGeometry, relative_x: float, relative_y: float) -> str | None:
    """Return the glyph of a happy eye's ^ arch at a pixel, or None.

    Returns:
        The glyph.

    """
    arch = -abs(relative_x) * 0.9 + 0.9
    return (
        'o'
        if abs(relative_y - arch + 0.3) < HAPPY_ARCH_HALF_HEIGHT
        and abs(relative_x) < eye.half_width + 0.5
        else None
    )


def _heart_eye_pixel(*, relative_x: float, relative_y: float) -> str | None:
    """Return the glyph of a heart-shaped eye at a pixel, or None.

    Returns:
        The glyph.

    """
    column = round(relative_x + 2.0)
    row = round(relative_y + 1.5)
    if (
        0 <= row < len(EYE_HEART_ROWS)
        and 0 <= column < len(EYE_HEART_ROWS[0])
        and EYE_HEART_ROWS[row][column] == '8'
    ):
        return '8' if (row, column) != (0, 1) else 'f'
    return None


def _cross_eye_pixel(*, relative_x: float, relative_y: float) -> str | None:
    """Return the glyph of an X-shaped eye at a pixel, or None.

    Returns:
        The glyph.

    """
    return (
        'o'
        if abs(abs(relative_x) - abs(relative_y) * 0.8) < CROSS_HALF_WIDTH
        and abs(relative_y) < CROSS_HALF_HEIGHT
        else None
    )


def _spiral_eye_pixel(*, relative_x: float, relative_y: float, distance: float) -> str:
    """Return the glyph of a spiral eye at a pixel.

    Returns:
        The glyph.

    """
    angle = math.atan2(relative_y, relative_x)
    radius = math.hypot(relative_x, relative_y * 1.1)
    if abs(((radius * 1.6 - angle / math.pi) % 2) - 1) < SPIRAL_ARM_HALF_WIDTH:
        return 'c'
    return 'o' if distance > EYE_SPIRAL_DISTANCE else 'd'


def _open_eye_pixel(
    pose: Pose, eye: EyeGeometry, *, y: int, relative: Point, distance: float
) -> str:
    """Return the glyph of a normal eye at a pixel: outline, lid, then iris.

    Returns:
        The glyph.

    """
    relative_x, relative_y = relative
    if distance > EYE_PUPIL_DISTANCE:
        return 'o'
    # lid: covers the eye above a line set by openness and slant
    lid_line = (
        eye.center_y
        - eye.half_height
        + 2 * eye.half_height * (1 - pose.openness)
        + pose.slant * relative_x * eye.inner_sign
    )
    if y + 0.5 < lid_line:
        return 'T' if y + 0.5 > lid_line - 1.2 else 'r'
    if y + 0.5 < lid_line + 0.9:
        return 'o'
    iris_x = relative_x - pose.look_offset_x * 0.6
    iris_y = relative_y - pose.look_offset_y * 0.6
    glyph = 'c' if iris_y < IRIS_MID_DEPTH else 'e'
    if iris_y > IRIS_LOW_DEPTH:
        glyph = 'd'
    if iris_x < IRIS_GLINT_X and relative_y < lid_line - eye.center_y + 1.9 and glyph == 'c':
        glyph = 'C'
    return glyph


def eye_pixel(pose: Pose, eye: EyeGeometry, *, x: int, y: int, distance: float) -> str | None:
    """Return the glyph of one pixel of an eye, or None to leave it as it is.

    Returns:
        The glyph.

    """
    relative_x = x + 0.5 - eye.center_x
    relative_y = y + 0.5 - eye.center_y
    match pose.eye_style:
        case 'closed':
            return _closed_eye_pixel(relative_y=relative_y)
        case 'happy':
            return _happy_eye_pixel(eye=eye, relative_x=relative_x, relative_y=relative_y)
        case 'heart':
            return _heart_eye_pixel(relative_x=relative_x, relative_y=relative_y)
        case 'cross':
            return _cross_eye_pixel(relative_x=relative_x, relative_y=relative_y)
        case 'spiral':
            return _spiral_eye_pixel(
                relative_x=relative_x, relative_y=relative_y, distance=distance
            )
        case _:  # 'normal', the last style the Literal allows
            return _open_eye_pixel(
                pose, eye, y=y, relative=(relative_x, relative_y), distance=distance
            )


def draw_beak(canvas: Canvas, *, pose: Pose, frame: BodyFrame) -> None:
    """Draw the beak: three columns wide from the front, a pointed wedge from the side."""
    theta = frame.theta
    x, y, depth = sphere_point(frame, azimuth=theta, elevation=math.radians(4))
    if depth < BEAK_HIDDEN_DEPTH:
        return
    side = math.sin(theta)
    if abs(side) < BEAK_FRONT_VIEW:
        for row_index, row in enumerate(BEAK_FRONT_ROWS[pose.beak_open]):
            for column_index, character in enumerate(row):
                if character != ' ':
                    put(canvas, x=x - 1.5 + column_index, y=y - 1.0 + row_index, glyph=character)
        return
    direction = 1 if side > 0 else -1
    shapes = BEAK_SIDE_OPEN_SHAPES if pose.beak_open else BEAK_SIDE_SHAPES
    for row_index, (length, glyph) in enumerate(shapes):
        for step in range(length):
            put(
                canvas,
                x=x + direction * (step - 1) + direction * 0.5,
                y=y - 1.0 + row_index,
                glyph=glyph,
            )


def _blend(first: Point, second: Point, *, fraction: float = WING_WEB_FRACTION) -> Point:
    """Return the point part of the way from the first to the second.

    Returns:
        The point.

    """
    return (
        first[0] + (second[0] - first[0]) * fraction,
        first[1] + (second[1] - first[1]) * fraction,
    )


def _wing_fan(pose: Pose, frame: BodyFrame, *, side_x: float, side_z: float) -> WingFan:
    """Return how one spread wing's feathers fan out from its shoulder.

    Seen from the front or back the wings reach out to the sides; seen from the side they trail
    behind.  Diagonals blend the two.  The flap angle swings the fan up and down.

    Returns:
        The fan.

    """
    theta = frame.theta
    angle = math.radians(12 + 46 * pose.flap)
    profile_weight = abs(math.sin(theta))
    facing_sign = 1 if math.sin(theta) >= 0 else -1
    lateral = (side_x * math.cos(angle), -math.sin(angle))
    trailing = (-facing_sign * math.cos(angle), -math.sin(angle))
    direction_x = (1 - profile_weight) * lateral[0] + profile_weight * trailing[0]
    direction_y = (1 - profile_weight) * lateral[1] + profile_weight * trailing[1]
    length = math.hypot(direction_x, direction_y) or 1.0
    direction_x, direction_y = direction_x / length, direction_y / length
    normal_x, normal_y = -direction_y, direction_x
    if normal_y < 0:
        normal_x, normal_y = -normal_x, -normal_y  # the fan always opens downwards/backwards
    shoulder_x = (
        frame.center_x
        + side_x * (frame.radius_x - 1.5)
        + math.sin(theta) * (-side_z) * 1.8
        - facing_sign * 3.0 * profile_weight
    )
    return WingFan(
        direction=(direction_x, direction_y),
        normal=(normal_x, normal_y),
        shoulder=(shoulder_x, frame.center_y - 2.5 + 1.8 * side_z),
        span=5.4 + 3.1 * profile_weight,
        far=side_z < -WING_FAR_DEPTH,
        underside=pose.flap > WING_UNDERSIDE_FLAP,
    )


def _wing_feathers(fan: WingFan) -> list[tuple[Point, Point]]:
    """Return each feather's root and tip.

    Returns:
        ``(root, tip)`` for each of the wing's feathers.

    """
    direction_x, direction_y = fan.direction
    normal_x, normal_y = fan.normal
    shoulder_x, shoulder_y = fan.shoulder
    low_x, high_x, low_y, high_y = WING_AREA
    feathers: list[tuple[Point, Point]] = []
    for feather in range(WING_FEATHERS):
        offset = feather - 2
        root = (
            shoulder_x + normal_x * offset * WING_FEATHER_SPACING,
            shoulder_y + normal_y * offset * WING_FEATHER_SPACING,
        )
        tip_span = fan.span * (1.0 - 0.1 * abs(offset)) + (
            0.0 if offset % 2 else 1.2
        )  # staggered feather tips
        tip = (
            shoulder_x + direction_x * tip_span + normal_x * offset * WING_TIP_SPACING,
            shoulder_y + direction_y * tip_span + normal_y * offset * WING_TIP_SPACING,
        )
        tip = (min(high_x, max(low_x, tip[0])), min(high_y, max(low_y, tip[1])))
        feathers.append((root, tip))
    return feathers


def _paint_wing_layer(layer: Canvas, *, fan: WingFan) -> None:
    """Paint one wing on its own layer: the web between the outer feathers, then each feather."""
    shades = ('h', 'Q', 'Q', 'q', 'q') if fan.underside else ('R', 'r', 'r', 'T', 'T')
    if fan.far:
        shades = tuple(WING_FAR_DIM.get(shade, shade) for shade in shades)
    feathers = _wing_feathers(fan)
    web = [feathers[0][0], _blend(*feathers[0]), _blend(*feathers[-1]), feathers[-1][0]]
    fill_polygon(layer, points=web, glyph=shades[2])
    normal_x, normal_y = fan.normal
    for (root, tip), glyph in zip(feathers, shades, strict=True):
        line(layer, start=root, end=tip, glyph=glyph)
        line(
            layer,
            start=(root[0] + normal_x * WING_EDGE_OFFSET, root[1] + normal_y * WING_EDGE_OFFSET),
            end=(tip[0] + normal_x * WING_EDGE_OFFSET, tip[1] + normal_y * WING_EDGE_OFFSET),
            glyph=glyph,
        )
    # leading edge in gold, like the folded wing's shoulder
    leading_root, leading_tip = feathers[0]
    line(layer, start=leading_root, end=leading_tip, glyph='H' if fan.underside else 'y')


def _composite_wing_layer(canvas: Canvas, layer: Canvas, *, near_pass: bool) -> None:
    """Lay a wing's layer over the canvas; the near wing also gets a dark outline on the body."""
    for x, y in canvas.cells():
        if layer.get(x=x, y=y) != KEY:
            canvas.set(x=x, y=y, glyph=layer.get(x=x, y=y))
    if not near_pass:
        return
    for x, y in canvas.cells():
        if (
            layer.get(x=x, y=y) != KEY
            or canvas.get(x=x, y=y) in SOFT
            or canvas.get(x=x, y=y) == KEY
        ):
            continue
        if any(layer.get(x=x + step_x, y=y + step_y) != KEY for step_x, step_y in NEIGHBOR_STEPS):
            canvas.set(x=x, y=y, glyph='o')


def draw_wings_spread(canvas: Canvas, *, pose: Pose, frame: BodyFrame, near_pass: bool) -> None:
    """Draw the open wings for flight: a feather fan that swings about the shoulder.

    The flap angle is +1 at the top of the up-stroke (lit underside shows) and -1 at the bottom of
    the down-stroke.  The far wing is drawn behind the body and the near wing over it.
    """
    theta = frame.theta
    for side in (-1, 1):
        side_x = side * math.cos(theta)
        side_z = -side * math.sin(theta)
        if (side_z > WING_FAR_DEPTH) != near_pass:
            continue
        fan = _wing_fan(pose, frame, side_x=side_x, side_z=side_z)
        layer = new_canvas()  # the wing is drawn on its own layer, then composited with an outline
        _paint_wing_layer(layer, fan=fan)
        _composite_wing_layer(canvas, layer, near_pass=near_pass)


def draw_ohm(pose: Pose, extras: Extras | None = None) -> list[str]:
    """Draw one frame of Ohm.

    Args:
        pose: How Ohm stands.
        extras: Draws props over the finished owl (emote hearts, sparkles), before the outline.

    Returns:
        The frame's rows of glyphs.

    """
    canvas = new_canvas()
    frame = frame_for(pose)
    draw_shadow(canvas, pose=pose)
    halo = draw_halo(canvas, pose=pose)
    draw_tail(canvas, frame=frame)
    draw_legs(canvas, pose=pose, frame=frame)
    spread = pose.wings == 'spread'
    if spread:
        draw_wings_spread(canvas, pose=pose, frame=frame, near_pass=False)
    draw_body(canvas, pose=pose, frame=frame)
    if not spread:
        draw_wings_folded(canvas, pose=pose, frame=frame)
    draw_face(canvas, pose=pose, frame=frame)
    if spread:
        draw_wings_spread(canvas, pose=pose, frame=frame, near_pass=True)
    if extras:
        extras(canvas, frame)
    return finish(canvas, pose=pose, halo=halo)


def _outlined(canvas: Canvas) -> Canvas:
    """Return a copy of the canvas with a dark outline round every solid pixel.

    Soft glyphs (shadow, glow) are not solid, and the outline replaces any of them it touches.

    Returns:
        The outlined canvas.

    """
    solid = {
        (x, y)
        for x, y in canvas.cells()
        if canvas.get(x=x, y=y) not in SOFT and canvas.get(x=x, y=y) != KEY
    }
    result = new_canvas()
    result.copy_from(other=canvas)
    for x, y in canvas.cells():
        if (x, y) in solid:
            continue
        for step_x, step_y in NEIGHBOR_STEPS:
            if (x + step_x, y + step_y) in solid:
                result.set(x=x, y=y, glyph='o')
                break
    return result


def _add_halo_glow(canvas: Canvas, *, pose: Pose, halo: HaloShape) -> None:
    """Add the soft glow a fixed distance outside the halo ring, on empty pixels."""
    glow = 'a' if pose.halo_glow < HALO_GLOW_BRIGHT else 'A'
    for x, y in canvas.cells():
        if canvas.get(x=x, y=y) != KEY or (x, y) in halo.interior:
            continue
        nearest = min(max(abs(x - ring_x), abs(y - ring_y)) for ring_x, ring_y in halo.ring_cells)
        if nearest == HALO_GLOW_DISTANCE:
            canvas.set(x=x, y=y, glyph=glow)


def finish(canvas: Canvas, *, pose: Pose, halo: HaloShape) -> list[str]:
    """Outline the owl and add the halo's soft glow.

    Returns:
        The frame's rows of glyphs.

    """
    result = _outlined(canvas)
    if pose.halo_glow >= HALO_GLOW_RING:
        _add_halo_glow(result, pose=pose, halo=halo)
    return result.rows()
