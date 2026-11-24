"""Qubit's parts, palette and renderer.

Qubit is a translucent, slender, egg-shaped owl in a superposition of two states, cyan and amber.
Every body pixel is lit from a body ellipsoid (so the eight directions agree and the west views are
lit from the upper left instead of mirrored), then colored cyan or amber by an ordered dither
against ``Pose.state`` (0 cyan, 1 amber, in between is a flicker). The eyes always show the
opposite state. A faint ghost duplicate sits offset beside the owl in the other state, and a small
sphere orbits it, passing behind the body on its far side.
"""

from __future__ import annotations

import math
from types import MappingProxyType
from typing import TYPE_CHECKING, Final, Literal

from pydantic import BaseModel, ConfigDict

from mascot_demo_art.canvas_bounds import GROWN_LOOK_HIGH, GROWN_LOOK_LOW, GlyphGrid
from mascot_demo_art.drawing.canvas import NEIGHBOR_STEPS
from mascot_demo_art.owl_sprite import TRANSPARENCY_KEY, OwlFrame

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from mascot_demo_art.owl_sprite import Frame

type Canvas = GlyphGrid
type Cell = tuple[int, int]
type Point = tuple[float, float]
type Vector = tuple[float, float, float]
type Overlay = Callable[[Canvas], None]

KEY: Final = TRANSPARENCY_KEY
# This owl's frame: every frame's size, its figure (0 to 31 on both axes) at the center
FRAME: Final = OwlFrame(width=38, height=32)
# Azimuth of the facing direction: 0 faces the viewer, 90 faces screen-right, 180 faces away.
THETA: Final = {'s': 0, 'se': 45, 'e': 90, 'ne': 135, 'n': 180, 'nw': -135, 'w': -90, 'sw': -45}

PALETTE: Final = MappingProxyType({
    KEY: (255, 0, 255, 255),
    'o': (0x0A, 0x18, 0x3C, 235),  # outline, deep blue
    # cyan state body ramp, dark to hot (translucent)
    'a': (0x14, 0x6A, 0xA8, 215),
    'b': (0x2C, 0xA8, 0xE0, 205),
    'c': (0x6C, 0xDC, 0xFF, 200),
    'd': (0xCC, 0xF6, 0xFF, 205),
    # amber state body ramp, dark to hot (translucent)
    'e': (0xB0, 0x4A, 0x10, 215),
    'f': (0xF0, 0x8C, 0x1C, 205),
    'g': (0xFF, 0xBE, 0x48, 200),
    'h': (0xFF, 0xEA, 0x9A, 205),
    # ghost duplicate: fill and rim, cyan and amber (mostly transparent)
    'i': (0x50, 0xC0, 0xFF, 125),
    'j': (0xFF, 0xB0, 0x30, 150),
    'k': (0x9C, 0xE8, 0xFF, 175),
    'l': (0xFF, 0xD0, 0x80, 175),
    'n': (0x20, 0x30, 0x88, 225),
    'N': (0x44, 0x58, 0xB0, 225),  # deep indigo feather bars
    'C': (0x4F, 0xE3, 0xFF, 255),  # Lucid cyan (opaque): the equator ring
    'w': (0xF4, 0xFC, 0xFF, 255),
    'p': (0x06, 0x0E, 0x28, 255),  # eye white highlight, pupil
    'y': (0xFF, 0xD2, 0x58, 255),
    'Y': (0xC8, 0x82, 0x20, 255),  # beak and talons
    'm': (0xFF, 0xFF, 0xFF, 255),
    'M': (0x9C, 0xEE, 0xFF, 170),  # orbiting sphere core, trail
    's': (0x06, 0x10, 0x30, 100),  # ground shadow
    # emote extras
    'r': (0xFF, 0x6F, 0xA8, 255),
    'R': (0xB8, 0x2E, 0x68, 255),
    'x': (0xFF, 0xC2, 0xDA, 255),
    'u': (0xFF, 0x4A, 0x2A, 255),
    'U': (0x9C, 0x1E, 0x14, 255),
    'v': (0xFF, 0xD8, 0x5C, 255),
    'V': (0xFF, 0xFB, 0xD0, 255),
    't': (0x7F, 0xD0, 0xFF, 255),
    'T': (0x3A, 0x8F, 0xD0, 255),
    'q': (0xE8, 0xF0, 0xFF, 255),
    'Q': (0x8A, 0x9C, 0xD0, 255),
})
CYAN_RAMP: Final = 'abcd'
AMBER_RAMP: Final = 'efgh'
BAYER: Final = ((0, 8, 2, 10), (12, 4, 14, 6), (3, 11, 1, 9), (15, 7, 13, 5))
BAYER_SIZE: Final = 4
BAYER_LEVELS: Final = 16

OUTLINE: Final = 'o'
SHADOW_GLYPH: Final = 's'
TRAIL_GLYPH: Final = 'M'
SPHERE_CORE_GLYPH: Final = 'm'
SPHERE_EDGE_GLYPH: Final = 'C'
BEAK_GLYPH: Final = 'y'
TALON_GLYPH: Final = 'Y'
PUPIL_GLYPH: Final = 'p'
HIGHLIGHT_GLYPH: Final = 'w'
BLUSH_GLYPH: Final = 'r'
DEEP_BAR_GLYPH: Final = 'n'
LIGHT_BAR_GLYPH: Final = 'N'

BODY_CENTER_X: Final = 16.0
BODY_RADIUS_X: Final = 7.6
BODY_RADIUS_Y: Final = 9.6
BODY_BASE_Y: Final = 26.2
# The light's direction (toward the upper left and the viewer), normalized below
LIGHT_DIRECTION: Final = (-0.5, -0.62, 0.6)
LIGHT_LENGTH: Final = math.sqrt(sum(component * component for component in LIGHT_DIRECTION))
LIGHT: Final[Vector] = (
    LIGHT_DIRECTION[0] / LIGHT_LENGTH,
    LIGHT_DIRECTION[1] / LIGHT_LENGTH,
    LIGHT_DIRECTION[2] / LIGHT_LENGTH,
)

# Shading: Lambert values below each threshold land in the ramp level of the same index
SHADE_THRESHOLDS: Final = (-0.05, 0.32, 0.64)
# The ordered dither of state_ramp: the state sweeps diagonally across the sprite
SWEEP_ORIGIN: Final = 8
SWEEP_SPAN: Final = 40.0
DITHER_BASE: Final = 0.04
DITHER_SWEEP: Final = 0.8
DITHER_SPREAD: Final = 0.14

# Views whose facing is within this many degrees of the viewer are narrowed a little (the owl is
# egg shaped, its head turns less than the angle says)
TURN_NARROWING: Final = 0.84
TURN_NARROWING_LIMIT: Final = 90
# The body is a teardrop: this much narrower at its base
TEARDROP_NARROWING: Final = 0.16
# Smallest squared depth of a body normal, so the rim does not shade to black
MINIMUM_NORMAL_DEPTH_SQUARED: Final = 0.03
# A normal facing away from the viewer by more than this is not drawn as a face or wing
FACE_MINIMUM_DEPTH: Final = 0.02

SHADOW_CENTER_X: Final = 16
SHADOW_CENTER_Y: Final = 29.4
SHADOW_RADIUS_X: Final = 8.0
SHADOW_RADIUS_Y: Final = 1.5

# The ghost stands this far to the side, away from where the owl faces
GHOST_DISTANCE: Final = 5.0
GHOST_SIDE_SINE: Final = 0.35
GHOST_TUFT_DEGREES: Final = 38
GHOST_TUFT_ELEVATION_DEGREES: Final = 62
GHOST_TUFT_SPREAD: Final = 0.6
GHOST_EYE_MINIMUM_DEPTH: Final = 0.2
GHOST_AMBER_FROM: Final = 0.5

# The orbiting sphere: its path is a tilted ellipse around the body center
ORBIT_DROP: Final = 1.5
ORBIT_TILT_SINE: Final = 3.4
ORBIT_TILT_COSINE: Final = 2.6
TRAIL_LENGTH: Final = 3
TRAIL_STEP_DEGREES: Final = 14
SPHERE_PIXELS: Final = ((0, 0), (1, 0), (0, 1), (1, 1), (-1, 0), (0, -1))
SPHERE_CORE_PIXELS: Final = frozenset({(0, 0), (-1, 0), (0, -1)})

# The tail
TAIL_ELEVATION_DEGREES: Final = -12
TAIL_TIP_ELEVATION_DEGREES: Final = -52
TAIL_TIP_ELEVATION_SWING_DEGREES: Final = 17
TAIL_FRONT_DEPTH: Final = 0.15
TAIL_TIP_SIDE_REACH: Final = 4.0
TAIL_TIP_DROP: Final = 1.0
TAIL_TIP_BACK_DROP: Final = 3.2
TAIL_ROOT_HALF_WIDTH: Final = 1.8
TAIL_ROOT_BACK_WIDENING: Final = 0.8
TAIL_TIP_HALF_WIDTH: Final = 2.6
TAIL_TIP_BACK_WIDENING: Final = 1.8
TAIL_POINT_FORWARD: Final = 1.0
TAIL_POINT_DROP: Final = 1.6
TAIL_STRIPE_LENGTH: Final = 1.8
TAIL_SPINE_HALF_WIDTH: Final = 0.55

# The legs and feet
LEG_SPREAD_BASE: Final = 1.8
LEG_SPREAD_FACING: Final = 2.3
LEG_TOP_INSET: Final = 2
FOOT_DROP: Final = 2.3
FOOT_SIDE_SINE: Final = 0.3

# The body's pale belly and darker back
BELLY_MINIMUM_FRONT: Final = 0.35
BELLY_MINIMUM_UP: Final = -0.55
BELLY_MAXIMUM_UP: Final = 0.2
BELLY_BAR_ROWS: Final = 3
BELLY_BAR_SCALE: Final = 4
BACK_MAXIMUM_FRONT: Final = -0.15
BACK_BAR_SCALE: Final = 3
BACK_BAR_MAXIMUM_UP: Final = 0.7
# Shade levels below this take the deep bar glyph, the rest the lighter one
BAR_LEVEL_SPLIT: Final = 2
# The equator ring: a band across the body, tilted toward the light
RING_FRONT_SCALE: Final = 0.45
RING_UP_SCALE: Final = 0.85
RING_OFFSET: Final = 0.45
RING_HALF_WIDTH: Final = 0.085
RING_MAXIMUM_UP: Final = -0.12
RING_MINIMUM_FRONT: Final = -0.9

# Folded wings: ovals on the body's flanks
FOLDED_WING_DEGREES: Final = 82
FOLDED_WING_BACK_DEGREES: Final = 40
FOLDED_WING_HALF_WIDTH_DEGREES: Final = 28
FOLDED_WING_ELEVATION_CENTER: Final = 0.12
FOLDED_WING_HALF_HEIGHT: Final = 0.78
FOLDED_WING_EDGE: Final = 0.78
FOLDED_WING_BAR_MAXIMUM_ELEVATION: Final = 0.15

# Spread wings
WING_UP_DEGREES: Final = 18
WING_UP_STROKE_DEGREES: Final = 52
WING_DOWN_STROKE_DEGREES: Final = 66
WING_ROOT_REACH: Final = 4.5
WING_ROOT_DROP: Final = 1.5
WING_SWEEP: Final = 0.78
WING_SPREAD_DEGREES: Final = 30
WING_ROOT_HALF_WIDTH: Final = 2.4
FEATHER_COUNT: Final = 7
FEATHER_REACH: Final = (0.82, 0.96, 0.84, 1.0, 0.86, 0.94, 0.72)
# How far a wing's points stay inside the grown-look bounds' left, right, top and bottom edges
WING_MARGIN_LEFT: Final = 2.0
WING_MARGIN_RIGHT: Final = 2.5
WING_MARGIN_TOP: Final = 2.0
WING_MARGIN_BOTTOM: Final = 3.0
# The area a wing's points stay in (the owner's grown look, 2026-11-24: fixed, never the canvas's
# bounds): x from -14.0 to 45.5, y from -14.0 to 45.0
WING_AREA_LEFT: Final = GROWN_LOOK_LOW + WING_MARGIN_LEFT
WING_AREA_RIGHT: Final = GROWN_LOOK_HIGH - WING_MARGIN_RIGHT
WING_AREA_TOP: Final = GROWN_LOOK_LOW + WING_MARGIN_TOP
WING_AREA_BOTTOM: Final = GROWN_LOOK_HIGH - WING_MARGIN_BOTTOM
WING_FLAP_LIGHTEN: Final = 0.3
WING_TIP_FRACTION: Final = 0.62
WING_EDGE_FRACTION: Final = 0.9
WING_RIB_STEPS: Final = 12
WING_RIB_START: Final = 0.4
# A wing whose depth is below this is behind the body, the rest in front
WING_BEHIND_DEPTH: Final = -0.6

# Tufts, eyes, face and beak
EYE_AZIMUTH_DEGREES: Final = 31
EYE_ELEVATION_DEGREES: Final = 20
TUFT_AZIMUTH_DEGREES: Final = 40
TUFT_ELEVATION_DEGREES: Final = 58
TUFT_FRONT_COSINE: Final = 0.3
TUFT_SWAY: Final = 0.9
TUFT_RISE: Final = 4.6
TUFT_STEPS: Final = 6
# The tuft's first steps are drawn two pixels wide on the outside
TUFT_OUTER_STEPS: Final = 2
FACE_ELEVATION_DEGREES: Final = 18
FACE_CONE_DEGREES: Final = 43
FACE_EYE_REACH: Final = 4.6
FACE_EYE_MINIMUM_DEPTH: Final = 0.1
EYE_MINIMUM_DEPTH: Final = 0.12
BLUSH_MINIMUM_DEPTH: Final = 0.3
BLUSH_DROP: Final = 3.6
EYE_HALF_WIDTH: Final = 2.9
EYE_HALF_HEIGHT: Final = 3.0
EYE_MINIMUM_WIDTH: Final = 0.35
EYE_WIDTH_PER_DEPTH: Final = 0.65
EYE_INNER_THRESHOLD: Final = 0.4
EYE_RIM_SQUARED: Final = 0.66
EYE_OPEN_PUPIL_THRESHOLD: Final = 0.35
BEAK_ELEVATION_DEGREES: Final = 1
BEAK_MINIMUM_DEPTH: Final = 0.1
BEAK_SIDE_SINE: Final = 0.45
FRONT_BEAK_DROP: Final = 1

# Small bitmaps for the emote overlays ('.' is transparent).
HEART: Final = ['.r.r.', 'rxrrr', 'rrrrr', '.rrr.', '..r..']
HEART_TINY: Final = ['r.r', 'rrr', '.r.']
SPARKLE: Final = ['.v.', 'vVv', '.v.']
SPARK_DOT: Final = ['V']
BANG: Final = ['u', 'u', 'u', '.', 'u']
QUESTION: Final = ['.TT.', 'T..T', '..T.', '.T..', '....', '.T..']
ZED: Final = ['qqq', '..q', '.q.', 'q..', 'qqq']
ZED_SMALL: Final = ['qq', '.q', 'qq']
ANGER: Final = ['u.u', '.u.', 'u.u']
STEAM: Final = ['.q.', 'qqq', '.q.']
BULB: Final = [
    '..vVv..',
    '.vVVVv.',
    'vVVVVVv',
    'vVVVVVv',
    '.vVVVv.',
    '..vVv..',
    '...Q...',
    '...Q...',
]


# How a pose draws the eyes
type EyeStyle = Literal['normal', 'happy', 'closed', 'heart', 'dizzy']


# How the wings are drawn
type WingMode = Literal['folded', 'spread']


class Pose(BaseModel):
    """Everything that varies from one frame to the next."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    direction: str = 's'
    body_offset_x: float = 0.0
    body_offset_y: float = 0.0
    squash: float = 1.0
    state: float = 0.0  # 0 cyan, 1 amber, between: dithered flicker
    orbit: float | None = 0.0  # orbiting sphere angle in degrees, None hides it
    orbit_radius: float = 11.0
    trail: bool = True
    ghost: bool = True
    ghost_offset_x: float | None = None  # None: placed by the facing
    ghost_offset_y: float = -1.0
    wings: WingMode = 'folded'  # folded or spread
    flap: float = 0.0  # spread wings: +1 up-stroke, -1 down-stroke
    wing_length: float = 12.0
    left_lift: int = 0
    right_lift: int = 0
    shadow: float = 1.0
    tuft_offset_y: float = 0.0  # positive lowers the ear tufts
    tuft_spread: float = 0.0
    tail_swing: float = 0.0
    openness: float = 1.0
    openness_far: float | None = None  # second eye (the +1 side) if different
    slant: float = 0.0  # lid slant: positive angry, negative sad
    eye_style: EyeStyle = 'normal'  # normal, happy, closed, heart, dizzy
    look_offset_x: int = 0
    look_offset_y: int = 0
    beak_open: int = 0
    blush: int = 0
    ring: bool = True
    ring_color: str = 'C'
    sway: float = 0.0  # lean of the head in pixels (top shifts sideways)


class Ellipsoid(BaseModel):
    """The body ellipsoid on the canvas and the angle it faces."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    center_x: float
    center_y: float
    radius_x: float
    radius_y: float
    theta: float


class EyeSpot(BaseModel):
    """Where one eye sits, how far it faces the viewer, and which side of the face it is on."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    x: float
    y: float
    depth: float
    side: int


class WingGeometry(BaseModel):
    """A spread wing: its root, the vector to its tip and its depth, in screen space."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    root_x: float
    root_y: float
    reach_x: float
    reach_y: float
    depth: float


class TailShape(BaseModel):
    """The tail: where it joins the body, the direction across it and its outline."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    base_x: float
    base_y: float
    across_x: float
    across_y: float
    outline: list[Point]


def spin(*, index: int, count: int, offset: float = 0.0, turns: int = 1) -> float:
    """Return the orbit angle in degrees for one frame of a loop.

    Returns:
        The angle, a whole number of turns over ``count`` frames.

    """
    return offset + 360.0 * turns * index / count


def new_canvas() -> Canvas:
    """Return a canvas of transparent pixels.

    Returns:
        A ``GlyphGrid`` of key glyphs (the frame, unless the triage tool measures).

    """
    return GlyphGrid(fill=KEY, frame=FRAME)


def put(canvas: Canvas, *, x: float, y: float, glyph: str) -> None:
    """Set one pixel, rounding the position (the canvas drops positions off it)."""
    canvas.set(x=round(x), y=round(y), glyph=glyph)


def stamp(canvas: Canvas, *, x: float, y: float, rows: Sequence[str]) -> None:
    """Draw a small bitmap with its top left at ``x``, ``y``; its '.' pixels stay transparent."""
    for row_index, row in enumerate(rows):
        for column_index, character in enumerate(row):
            if character != '.':
                put(canvas, x=x + column_index, y=y + row_index, glyph=character)


def point_in_polygon(*, point: Point, polygon: Sequence[Point]) -> bool:
    """Return whether the point is inside the polygon (even-odd rule).

    Returns:
        True when inside.

    """
    point_x, point_y = point
    inside = False
    count = len(polygon)
    for index in range(count):
        start_x, start_y = polygon[index]
        end_x, end_y = polygon[(index + 1) % count]
        if (start_y > point_y) != (end_y > point_y) and point_x < (end_x - start_x) * (
            point_y - start_y
        ) / (end_y - start_y) + start_x:
            inside = not inside
    return inside


def polygon_mask(canvas: Canvas, polygon: Sequence[Point]) -> set[Cell]:
    """Return the pixels whose centers are inside the polygon.

    Returns:
        The set of ``(x, y)`` pixels.

    """
    return {
        (x, y)
        for x, y in canvas.cells()
        if point_in_polygon(point=(x + 0.5, y + 0.5), polygon=polygon)
    }


def state_ramp(state: float, *, x: int, y: int) -> str:
    """Return the ramp (cyan or amber) a pixel takes at this state, by ordered dither.

    Returns:
        The four glyphs of the ramp, dark to hot.

    """
    if state <= 0.0:
        return CYAN_RAMP
    if state >= 1.0:
        return AMBER_RAMP
    sweep = min(1.0, max(0.0, (x + y - SWEEP_ORIGIN) / SWEEP_SPAN))
    bayer = BAYER[y % BAYER_SIZE][x % BAYER_SIZE]
    threshold = DITHER_BASE + DITHER_SWEEP * sweep + DITHER_SPREAD * (bayer + 0.5) / BAYER_LEVELS
    return AMBER_RAMP if state > threshold else CYAN_RAMP


def shade_level(lambert: float) -> int:
    """Return the ramp level (0 dark to 3 hot) for a Lambert value.

    Returns:
        The level.

    """
    for level, threshold in enumerate(SHADE_THRESHOLDS):
        if lambert < threshold:
            return level
    return len(SHADE_THRESHOLDS)


def lambert_of(normal: Vector) -> float:
    """Return how directly the light hits a surface normal.

    Returns:
        The dot product of the normal and the light.

    """
    normal_x, normal_y, normal_z = normal
    return normal_x * LIGHT[0] + normal_y * LIGHT[1] + normal_z * LIGHT[2]


def visual_theta(degrees: float) -> float:
    """Return the facing angle the drawing uses, narrowed for the views toward the viewer.

    Returns:
        The angle in degrees.

    """
    return degrees * TURN_NARROWING if abs(degrees) <= TURN_NARROWING_LIMIT else degrees


def body_ellipsoid(pose: Pose) -> Ellipsoid:
    """Return the body ellipsoid for a pose.

    Returns:
        The ellipsoid and the angle it faces.

    """
    radius_y = BODY_RADIUS_Y * pose.squash
    base = BODY_BASE_Y + pose.body_offset_y
    return Ellipsoid(
        center_x=BODY_CENTER_X + pose.body_offset_x,
        center_y=base - radius_y,
        radius_x=BODY_RADIUS_X,
        radius_y=radius_y,
        theta=math.radians(visual_theta(THETA[pose.direction])),
    )


def sphere_point(body: Ellipsoid, *, azimuth: float, elevation: float) -> Vector:
    """Return where a point on the ellipsoid, given by angles, lands on the canvas.

    Returns:
        The canvas x, the canvas y and the depth toward the viewer.

    """
    normal_x = math.cos(elevation) * math.sin(azimuth)
    normal_y = -math.sin(elevation)
    normal_z = math.cos(elevation) * math.cos(azimuth)
    return (
        body.center_x + normal_x * body.radius_x,
        body.center_y + normal_y * body.radius_y,
        normal_z,
    )


def body_mask_value(body: Ellipsoid, *, x: int, y: int, sway: float = 0.0) -> Point | None:
    """Return the normalized ellipse coordinates of a pixel on the teardrop body.

    Returns:
        The coordinates, or None when the pixel is outside the body.

    """
    normal_y = (y + 0.5 - body.center_y) / body.radius_y
    lean = sway * max(0.0, -normal_y)
    normal_x = (x + 0.5 - body.center_x - lean) / body.radius_x
    narrowing = 1.0 - TEARDROP_NARROWING * max(0.0, normal_y)
    if abs(normal_y) >= 1.0 or (normal_x / narrowing) ** 2 + normal_y**2 > 1.0:
        return None
    return normal_x / narrowing, normal_y


def body_normal(body: Ellipsoid, *, x: int, y: int, sway: float = 0.0) -> Vector | None:
    """Return the unit surface normal at a pixel of the body.

    Returns:
        The normal, or None when the pixel is outside the body.

    """
    value = body_mask_value(body, x=x, y=y, sway=sway)
    if value is None:
        return None
    normal_x, normal_y = value
    squared = normal_x * normal_x + normal_y * normal_y
    normal_z = math.sqrt(max(MINIMUM_NORMAL_DEPTH_SQUARED, 1 - squared))
    length = math.sqrt(squared + normal_z * normal_z)
    return normal_x / length, normal_y / length, normal_z / length


def body_mask(canvas: Canvas, body: Ellipsoid, sway: float = 0.0) -> set[Cell]:
    """Return the pixels of the body.

    Returns:
        The set of ``(x, y)`` pixels.

    """
    return {
        (x, y) for x, y in canvas.cells() if body_mask_value(body, x=x, y=y, sway=sway) is not None
    }


def inner_outline(canvas: Canvas, mask: set[Cell], glyph: str = OUTLINE) -> None:
    """Draw the edge pixels of a shape (those with a neighbor outside it) in ``glyph``."""
    for x, y in mask:
        for step_x, step_y in NEIGHBOR_STEPS:
            if (x + step_x, y + step_y) not in mask:
                canvas.set(x=x, y=y, glyph=glyph)
                break


def draw_shadow(canvas: Canvas, pose: Pose) -> None:
    """Draw the ground shadow under the owl."""
    if pose.shadow <= 0:
        return
    radius_x = SHADOW_RADIUS_X * pose.shadow
    radius_y = SHADOW_RADIUS_Y * pose.shadow
    for x, y in canvas.cells():
        offset_x = (x + 0.5 - SHADOW_CENTER_X - pose.body_offset_x) / radius_x
        offset_y = (y + 0.5 - SHADOW_CENTER_Y) / radius_y
        if offset_x**2 + offset_y**2 <= 1:
            canvas.set(x=x, y=y, glyph=SHADOW_GLYPH)


def ghost_offset(pose: Pose, body: Ellipsoid) -> Point:
    """Return how far the ghost stands from the owl, by the facing.

    Returns:
        The ghost's offset in pixels, x then y.

    """
    if pose.ghost_offset_x is not None:
        return pose.ghost_offset_x, pose.ghost_offset_y
    sine = math.sin(body.theta)
    if abs(sine) > GHOST_SIDE_SINE:
        return (-GHOST_DISTANCE if sine > 0 else GHOST_DISTANCE), pose.ghost_offset_y
    return GHOST_DISTANCE, pose.ghost_offset_y


def draw_ghost(canvas: Canvas, pose: Pose, body: Ellipsoid) -> None:
    """Draw the faint duplicate in the other state, first so the owl hides it where they overlap."""
    if not pose.ghost:
        return
    offset_x, offset_y = ghost_offset(pose, body)
    ghost_body = body.model_copy(
        update={'center_x': body.center_x + offset_x, 'center_y': body.center_y + offset_y}
    )
    amber = pose.state >= GHOST_AMBER_FROM
    fill = 'i' if amber else 'j'
    rim = 'k' if amber else 'l'
    mask = body_mask(canvas, ghost_body, pose.sway)
    for x, y in mask:
        canvas.set(x=x, y=y, glyph=fill)
    inner_outline(canvas, mask, rim)
    # ghost tufts and eyes, so it reads as a second owl rather than a smudge
    for side in (-1, 1):
        base_x, base_y, _ = sphere_point(
            ghost_body,
            azimuth=body.theta + side * math.radians(GHOST_TUFT_DEGREES),
            elevation=math.radians(GHOST_TUFT_ELEVATION_DEGREES),
        )
        put(canvas, x=base_x, y=base_y - 1, glyph=rim)
        put(canvas, x=base_x + side * GHOST_TUFT_SPREAD, y=base_y - 2, glyph=rim)
    for eye in eye_positions(ghost_body):
        if eye.depth > GHOST_EYE_MINIMUM_DEPTH:
            put(canvas, x=eye.x, y=eye.y, glyph=rim)
            put(canvas, x=eye.x + 1, y=eye.y, glyph=rim)


def orbit_position(body: Ellipsoid, *, radius: float, angle: float) -> Point:
    """Return where the orbiting sphere is at an angle (radians).

    Returns:
        The canvas x and y of its center.

    """
    return (
        body.center_x + radius * math.cos(angle),
        body.center_y
        + ORBIT_DROP
        + ORBIT_TILT_SINE * math.sin(angle)
        - ORBIT_TILT_COSINE * math.cos(angle),
    )


def draw_orbit(canvas: Canvas, pose: Pose, body: Ellipsoid, *, front: bool) -> None:
    """Draw the orbiting sphere and its trail, when it is on the side being drawn."""
    if pose.orbit is None:
        return
    phase = math.radians(pose.orbit)
    if (math.sin(phase) >= 0) != front:
        return
    if pose.trail:
        for step in range(1, TRAIL_LENGTH + 1):
            trail_x, trail_y = orbit_position(
                body,
                radius=pose.orbit_radius,
                angle=phase - math.radians(TRAIL_STEP_DEGREES * step),
            )
            put(canvas, x=trail_x, y=trail_y, glyph=TRAIL_GLYPH)
    center_x, center_y = orbit_position(body, radius=pose.orbit_radius, angle=phase)
    for pixel_x, pixel_y in SPHERE_PIXELS:
        is_core = (pixel_x, pixel_y) in SPHERE_CORE_PIXELS
        put(
            canvas,
            x=center_x + pixel_x - 0.5,
            y=center_y + pixel_y - 0.5,
            glyph=SPHERE_CORE_GLYPH if is_core else SPHERE_EDGE_GLYPH,
        )


def tail_shape(pose: Pose, body: Ellipsoid, *, base: Point, azimuth: float) -> TailShape:
    """Return the tail's outline, from its base to its tip.

    Returns:
        The tail's base, its across direction and the outline polygon.

    """
    base_x, base_y = base
    backness = max(0.0, -math.cos(body.theta))
    tip_x, tip_y, _ = sphere_point(
        body,
        azimuth=azimuth,
        elevation=math.radians(
            TAIL_TIP_ELEVATION_DEGREES
            + TAIL_TIP_ELEVATION_SWING_DEGREES * abs(math.sin(body.theta))
        ),
    )
    tip_x += -math.sin(body.theta) * TAIL_TIP_SIDE_REACH + pose.tail_swing
    tip_y += TAIL_TIP_DROP + TAIL_TIP_BACK_DROP * backness
    direction_x, direction_y = tip_x - base_x, tip_y - base_y
    length = math.hypot(direction_x, direction_y) or 1.0
    across_x, across_y = -direction_y / length, direction_x / length
    root_half = TAIL_ROOT_HALF_WIDTH + TAIL_ROOT_BACK_WIDENING * backness
    tip_half = TAIL_TIP_HALF_WIDTH + TAIL_TIP_BACK_WIDENING * backness
    outline = [
        (base_x - across_x * root_half, base_y - across_y * root_half),
        (base_x + across_x * root_half, base_y + across_y * root_half),
        (tip_x + across_x * tip_half, tip_y + across_y * tip_half),
        (tip_x + direction_x / length * TAIL_POINT_FORWARD, tip_y + TAIL_POINT_DROP),
        (tip_x - across_x * tip_half, tip_y - across_y * tip_half),
    ]
    return TailShape(
        base_x=base_x, base_y=base_y, across_x=across_x, across_y=across_y, outline=outline
    )


def draw_tail(canvas: Canvas, pose: Pose, body: Ellipsoid, *, after: bool) -> None:
    """Draw the tail, behind the body (``after`` False) or in front of it (``after`` True)."""
    azimuth = body.theta + math.pi
    base_x, base_y, depth = sphere_point(
        body, azimuth=azimuth, elevation=math.radians(TAIL_ELEVATION_DEGREES)
    )
    if (depth > TAIL_FRONT_DEPTH) != after:
        return
    shape = tail_shape(pose, body, base=(base_x, base_y), azimuth=azimuth)
    mask = polygon_mask(canvas, shape.outline)
    for x, y in mask:
        distance = math.hypot(x + 0.5 - shape.base_x, y + 0.5 - shape.base_y)
        ramp = state_ramp(pose.state, x=x, y=y)
        stripe = int(distance / TAIL_STRIPE_LENGTH) % 2 == 0
        glyph = DEEP_BAR_GLYPH if stripe else ramp[1]
        side = (x + 0.5 - shape.base_x) * shape.across_x + (y + 0.5 - shape.base_y) * shape.across_y
        if abs(side) < TAIL_SPINE_HALF_WIDTH:
            glyph = ramp[2]
        canvas.set(x=x, y=y, glyph=glyph)
    inner_outline(canvas, mask)


def foot_direction(sine: float, side: int) -> int:
    """Return which way a foot points: along the facing, or outward when facing the viewer.

    Returns:
        1 for screen right, -1 for screen left.

    """
    if sine > FOOT_SIDE_SINE:
        return 1
    if sine < -FOOT_SIDE_SINE:
        return -1
    return side


def draw_legs(canvas: Canvas, pose: Pose, body: Ellipsoid) -> None:
    """Draw the two legs and their feet."""
    theta = body.theta
    spread = LEG_SPREAD_BASE + LEG_SPREAD_FACING * abs(math.cos(theta))
    bottom = body.center_y + body.radius_y
    for side, lift in ((-1, pose.left_lift), (1, pose.right_lift)):
        leg_x = body.center_x + side * spread
        foot_y = bottom + FOOT_DROP - lift
        for y in range(int(bottom - LEG_TOP_INSET), int(foot_y) + 1):
            put(canvas, x=leg_x, y=y, glyph=TALON_GLYPH)
        direction = foot_direction(math.sin(theta), side)
        put(canvas, x=leg_x, y=foot_y, glyph=BEAK_GLYPH)
        put(canvas, x=leg_x + direction, y=foot_y, glyph=BEAK_GLYPH)
        put(canvas, x=leg_x + 2 * direction, y=foot_y, glyph=TALON_GLYPH)


def body_glyph(pose: Pose, body: Ellipsoid, *, x: int, y: int) -> str | None:
    """Return the glyph of one body pixel: shade, belly bars, back bars and the equator ring.

    Returns:
        The glyph, or None when the pixel is outside the body.

    """
    normal = body_normal(body, x=x, y=y, sway=pose.sway)
    if normal is None:
        return None
    normal_x, normal_y, normal_z = normal
    theta = body.theta
    across = normal_x * math.cos(theta) - normal_z * math.sin(theta)
    front = normal_x * math.sin(theta) + normal_z * math.cos(theta)
    up = -normal_y
    level = shade_level(lambert_of(normal))
    ramp = state_ramp(pose.state, x=x, y=y)
    glyph_level = level
    if front > BELLY_MINIMUM_FRONT and BELLY_MINIMUM_UP < up < BELLY_MAXIMUM_UP:  # pale belly
        glyph_level = min(3, level + 1)
        if (y + int(abs(across) * BELLY_BAR_SCALE)) % BELLY_BAR_ROWS == 0:
            glyph_level = max(0, level - 1)  # chevron belly bars
    elif front < BACK_MAXIMUM_FRONT:  # back: deeper, with scalloped bars
        if (y + int(abs(across) * BACK_BAR_SCALE)) % 3 == 0 and up < BACK_BAR_MAXIMUM_UP:
            return DEEP_BAR_GLYPH if level < BAR_LEVEL_SPLIT else LIGHT_BAR_GLYPH
        glyph_level = max(0, level - (1 if level > 1 else 0))
    on_ring = (
        abs(across * RING_FRONT_SCALE + up * RING_UP_SCALE + RING_OFFSET) < RING_HALF_WIDTH
        and up < RING_MAXIMUM_UP
        and front > RING_MINIMUM_FRONT
    )
    return pose.ring_color if pose.ring and on_ring else ramp[glyph_level]


def draw_body(canvas: Canvas, pose: Pose, body: Ellipsoid) -> None:
    """Draw the body and its outline."""
    for x, y in canvas.cells():
        glyph = body_glyph(pose, body, x=x, y=y)
        if glyph:
            canvas.set(x=x, y=y, glyph=glyph)
    inner_outline(canvas, body_mask(canvas, body, pose.sway))


def folded_wing_glyph(
    pose: Pose, normal: Vector, *, x: int, y: int, wing_azimuth: float
) -> str | None:
    """Return the glyph of a folded wing at a body pixel.

    Returns:
        The glyph, or None when the pixel is not on the wing.

    """
    normal_x, normal_y, normal_z = normal
    azimuth = math.atan2(normal_x, normal_z)
    elevation = math.asin(max(-1, min(1, -normal_y)))
    delta = (azimuth - wing_azimuth + math.pi) % (2 * math.pi) - math.pi
    oval = (delta / math.radians(FOLDED_WING_HALF_WIDTH_DEGREES)) ** 2 + (
        (elevation + FOLDED_WING_ELEVATION_CENTER) / FOLDED_WING_HALF_HEIGHT
    ) ** 2
    if oval >= 1.0:
        return None
    level = shade_level(lambert_of(normal))
    ramp = state_ramp(pose.state, x=x, y=y)
    glyph = ramp[max(0, level - 1)]
    if (y + (x // 2)) % 3 == 0 and elevation < FOLDED_WING_BAR_MAXIMUM_ELEVATION:
        glyph = DEEP_BAR_GLYPH if level < BAR_LEVEL_SPLIT else LIGHT_BAR_GLYPH
    if oval > FOLDED_WING_EDGE:
        glyph = DEEP_BAR_GLYPH
    return glyph


def draw_wings_folded(canvas: Canvas, pose: Pose, body: Ellipsoid) -> None:
    """Draw the two folded wings on the body's flanks."""
    theta = body.theta
    for side in (-1, 1):
        wing_azimuth = theta + side * math.radians(
            FOLDED_WING_DEGREES + FOLDED_WING_BACK_DEGREES * max(0.0, -math.cos(theta))
        )
        for x, y in canvas.cells():
            normal = body_normal(body, x=x, y=y, sway=pose.sway)
            if not normal or normal[2] < FACE_MINIMUM_DEPTH:
                continue
            glyph = folded_wing_glyph(pose, normal, x=x, y=y, wing_azimuth=wing_azimuth)
            if glyph is not None:
                canvas.set(x=x, y=y, glyph=glyph)


def wing_geometry(pose: Pose, body: Ellipsoid, side: int) -> WingGeometry:
    """Return the root, tip vector and depth of one spread wing, in screen space.

    Returns:
        The wing's geometry.

    """
    theta = body.theta
    flap_angle = (
        math.radians(WING_UP_DEGREES + WING_UP_STROKE_DEGREES * pose.flap)
        if pose.flap >= 0
        else math.radians(WING_UP_DEGREES + WING_DOWN_STROKE_DEGREES * pose.flap)
    )
    length = pose.wing_length
    sweep = WING_SWEEP * length
    return WingGeometry(
        root_x=body.center_x + side * math.cos(theta) * WING_ROOT_REACH,
        root_y=body.center_y - WING_ROOT_DROP,
        reach_x=(
            side * math.cos(theta) * math.cos(flap_angle) * length
            - math.sin(theta) * math.cos(flap_angle) * sweep
        ),
        reach_y=-math.sin(flap_angle) * length,
        depth=-math.sin(theta) * side,
    )


def clamp_to_wing_area(point: Point) -> Point:
    """Return the point moved inside the area a wing may reach (``WING_AREA_LEFT`` and the rest).

    Returns:
        The clamped point.

    """
    return (
        min(max(point[0], WING_AREA_LEFT), WING_AREA_RIGHT),
        min(max(point[1], WING_AREA_TOP), WING_AREA_BOTTOM),
    )


def wing_tips(wing: WingGeometry, *, length: float) -> list[Point]:
    """Return the tips of a wing's feathers, fanned around the wing's direction.

    Returns:
        One clamped tip per feather.

    """
    base_angle = math.atan2(wing.reach_y, wing.reach_x)
    spread = math.radians(WING_SPREAD_DEGREES)
    tips: list[Point] = []
    for index in range(FEATHER_COUNT):
        fraction = index / (FEATHER_COUNT - 1)
        angle = base_angle + (fraction - 0.5) * 2 * spread
        reach = length * FEATHER_REACH[index]
        tips.append(
            clamp_to_wing_area(
                (
                    wing.root_x + math.cos(angle) * reach,
                    wing.root_y + math.sin(angle) * reach,
                ),
            )
        )
    return tips


def wing_glyph(pose: Pose, wing: WingGeometry, *, x: int, y: int, length: float) -> str:
    """Return the glyph of one pixel of a spread wing.

    Returns:
        The glyph.

    """
    offset_x = x + 0.5 - wing.root_x
    offset_y = y + 0.5 - wing.root_y
    distance = math.hypot(offset_x, offset_y) / length
    along = (offset_x * wing.reach_x + offset_y * wing.reach_y) / (length * length)
    across = (offset_x * (-wing.reach_y) + offset_y * wing.reach_x) / (length * length)
    # wings show the other state, so they read against the body
    ramp = state_ramp(1.0 - pose.state, x=x, y=y)
    level = 2 if across * (1 if wing.reach_x >= 0 else -1) < 0.0 else 1
    if pose.flap > WING_FLAP_LIGHTEN:
        level = min(3, level + 1)
    glyph = ramp[level]
    if along > WING_TIP_FRACTION:
        glyph = ramp[max(0, level - 1)]
        if int(distance * 10) % 2 == 0:
            glyph = LIGHT_BAR_GLYPH
    if along > WING_EDGE_FRACTION:
        glyph = DEEP_BAR_GLYPH
    return glyph


def draw_wing(canvas: Canvas, pose: Pose, body: Ellipsoid, side: int) -> None:
    """Draw one spread wing: a fan of feathers with darker ribs."""
    wing = wing_geometry(pose, body, side)
    length = math.hypot(wing.reach_x, wing.reach_y) or 1.0
    across_x, across_y = -wing.reach_y / length, wing.reach_x / length
    tips = wing_tips(wing, length=length)
    outline = [
        clamp_to_wing_area(
            (
                wing.root_x - across_x * WING_ROOT_HALF_WIDTH,
                wing.root_y - across_y * WING_ROOT_HALF_WIDTH,
            ),
        ),
        *tips,
        clamp_to_wing_area(
            (
                wing.root_x + across_x * WING_ROOT_HALF_WIDTH,
                wing.root_y + across_y * WING_ROOT_HALF_WIDTH,
            ),
        ),
    ]
    mask = polygon_mask(canvas, outline)
    for x, y in mask:
        canvas.set(x=x, y=y, glyph=wing_glyph(pose, wing, x=x, y=y, length=length))
    for index, (tip_x, tip_y) in enumerate(tips):
        if index % 2 == 1:  # darker feather ribs make the wing read as feathers, not a wedge
            for step in range(int(WING_RIB_STEPS * WING_RIB_START), WING_RIB_STEPS):
                fraction = step / WING_RIB_STEPS
                rib_x = int(wing.root_x + (tip_x - wing.root_x) * fraction)
                rib_y = int(wing.root_y + (tip_y - wing.root_y) * fraction)
                if (rib_x, rib_y) in mask:
                    canvas.set(x=rib_x, y=rib_y, glyph=LIGHT_BAR_GLYPH)
    inner_outline(canvas, mask)


def eye_positions(body: Ellipsoid) -> list[EyeSpot]:
    """Return the two eyes, the -1 side first.

    Returns:
        Each eye's position, depth and side.

    """
    eyes: list[EyeSpot] = []
    for side in (-1, 1):
        x, y, depth = sphere_point(
            body,
            azimuth=body.theta + side * math.radians(EYE_AZIMUTH_DEGREES),
            elevation=math.radians(EYE_ELEVATION_DEGREES),
        )
        eyes.append(EyeSpot(x=x, y=y, depth=depth, side=side))
    return eyes


def draw_tufts(canvas: Canvas, pose: Pose, body: Ellipsoid) -> None:
    """Draw the two ear tufts."""
    for side in (-1, 1):
        base_x, base_y, _ = sphere_point(
            body,
            azimuth=body.theta + side * math.radians(TUFT_AZIMUTH_DEGREES),
            elevation=math.radians(TUFT_ELEVATION_DEGREES),
        )
        base_x += pose.sway * TUFT_SWAY
        base_y += pose.tuft_offset_y * 0.5
        outward = side * (1.0 + pose.tuft_spread) * (0.4 + 0.6 * abs(math.cos(body.theta)))
        if abs(math.cos(body.theta)) < TUFT_FRONT_COSINE:
            outward = -math.sin(body.theta) * 0.5
        tip_x = base_x + outward * 1.2
        tip_y = base_y - TUFT_RISE + pose.tuft_offset_y
        for step in range(TUFT_STEPS + 1):
            fraction = step / TUFT_STEPS
            x = base_x + (tip_x - base_x) * fraction
            y = base_y + (tip_y - base_y) * fraction
            ramp = state_ramp(pose.state, x=int(x), y=int(y))
            put(
                canvas,
                x=x,
                y=y,
                glyph=DEEP_BAR_GLYPH if step > TUFT_STEPS - 2 else ramp[1],
            )
            if step < TUFT_STEPS - 1:
                put(
                    canvas,
                    x=x - (1 if side < 0 else -1),
                    y=y,
                    glyph=ramp[2] if step > 1 else ramp[1],
                )
            if step < TUFT_OUTER_STEPS:
                put(canvas, x=x + (1 if side < 0 else -1), y=y, glyph=ramp[1])


def paint_face_patch(canvas: Canvas, pose: Pose, body: Ellipsoid, eyes: list[EyeSpot]) -> None:
    """Brighten the part of the body that faces the viewer, around the eyes."""
    theta = body.theta
    elevation = math.radians(FACE_ELEVATION_DEGREES)
    face_x = math.cos(elevation) * math.sin(theta)
    face_y = -math.sin(elevation)
    face_z = math.cos(elevation) * math.cos(theta)
    threshold = math.cos(math.radians(FACE_CONE_DEGREES))
    for x, y in canvas.cells():
        normal = body_normal(body, x=x, y=y, sway=pose.sway)
        if not normal or normal[2] < FACE_MINIMUM_DEPTH:
            continue
        value = normal[0] * face_x + normal[1] * face_y + normal[2] * face_z
        near_eye = any(
            eye.depth > FACE_EYE_MINIMUM_DEPTH
            and math.hypot(x + 0.5 - eye.x, y + 0.5 - eye.y) < FACE_EYE_REACH
            for eye in eyes
        )
        if value > threshold and near_eye:
            level = shade_level(lambert_of(normal))
            ramp = state_ramp(pose.state, x=x, y=y)
            canvas.set(x=x, y=y, glyph=ramp[min(3, max(2, level + 1))])


def draw_face(canvas: Canvas, pose: Pose, body: Ellipsoid) -> None:
    """Draw the face: the brightened patch, the eyes, the beak and the blush."""
    eyes = eye_positions(body)
    paint_face_patch(canvas, pose, body, eyes)
    face_center_x = sphere_point(
        body, azimuth=body.theta, elevation=math.radians(FACE_ELEVATION_DEGREES)
    )[0]
    for eye in eyes:
        if eye.depth > EYE_MINIMUM_DEPTH:
            draw_eye(canvas, pose, eye, face_center_x=face_center_x)
    draw_beak(canvas, pose, body)
    if pose.blush:
        for eye in eyes:
            if eye.depth > BLUSH_MINIMUM_DEPTH:
                for offset in (-1, 0, 1):
                    put(canvas, x=eye.x + offset, y=eye.y + BLUSH_DROP, glyph=BLUSH_GLYPH)


def eye_half_width(eye: EyeSpot) -> float:
    """Return half the width of an eye, narrower the more it turns from the viewer.

    Returns:
        The half width in pixels.

    """
    return EYE_HALF_WIDTH * (EYE_MINIMUM_WIDTH + EYE_WIDTH_PER_DEPTH * eye.depth)


def eye_columns(eye: EyeSpot, half_width: float) -> range:
    """Return the columns a lid line of an eye spans.

    Returns:
        The range of columns.

    """
    return range(int(eye.x - half_width - 0.5), int(eye.x + half_width + 1.5))


def draw_eyeball(
    canvas: Canvas,
    pose: Pose,
    eye: EyeSpot,
    *,
    openness: float,
    inner_sign: int,
) -> None:
    """Draw an eye's white (lid, rim and iris), the iris showing the opposite state."""
    half_width = eye_half_width(eye)
    iris_state = 1.0 - pose.state
    for y in range(int(eye.y - EYE_HALF_HEIGHT - 1), int(eye.y + EYE_HALF_HEIGHT + 2)):
        for x in range(int(eye.x - half_width - 1), int(eye.x + half_width + 2)):
            normal_x = (x + 0.5 - eye.x) / (half_width + 0.3)
            normal_y = (y + 0.5 - eye.y) / EYE_HALF_HEIGHT
            squared = normal_x * normal_x + normal_y * normal_y
            if squared > 1.0:
                continue
            lid_line = eye.y + EYE_HALF_HEIGHT - openness * 2 * EYE_HALF_HEIGHT
            lid_line += pose.slant * inner_sign * (x + 0.5 - eye.x) * 1.1
            if y + 0.5 < lid_line - 0.6:
                canvas.set(x=x, y=y, glyph=state_ramp(pose.state, x=x, y=y)[2])
                continue
            if squared > EYE_RIM_SQUARED or y + 0.5 < lid_line:
                canvas.set(x=x, y=y, glyph=OUTLINE)
                continue
            iris = state_ramp(iris_state, x=x, y=y)
            canvas.set(x=x, y=y, glyph=iris[2] if normal_y < 0 else iris[1])
            if pose.eye_style == 'dizzy':
                canvas.set(x=x, y=y, glyph=iris[3])


def draw_dizzy_pupil(canvas: Canvas, eye: EyeSpot) -> None:
    """Draw the dizzy eye's ring of dark pixels around a bright center."""
    center_x = int(eye.x)
    center_y = int(eye.y)
    for step_x, step_y in ((0, 0), (1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1)):
        put(canvas, x=center_x + step_x, y=center_y + step_y, glyph=PUPIL_GLYPH)
    put(canvas, x=center_x, y=center_y, glyph=HIGHLIGHT_GLYPH)


def draw_pupil(canvas: Canvas, pose: Pose, eye: EyeSpot) -> None:
    """Draw the pupil over the iris, and its highlight, where the eye is open."""
    pupil_x = int(eye.x) + pose.look_offset_x
    pupil_y = int(eye.y) + pose.look_offset_y
    for step_x in (0, 1):
        for step_y in (0, 1):
            if canvas.get(x=pupil_x + step_x - 1, y=pupil_y + step_y) in AMBER_RAMP + CYAN_RAMP:
                canvas.set(x=pupil_x + step_x - 1, y=pupil_y + step_y, glyph=PUPIL_GLYPH)
    if canvas.get(x=pupil_x - 1, y=pupil_y - 1) in AMBER_RAMP + CYAN_RAMP + PUPIL_GLYPH:
        canvas.set(x=pupil_x - 1, y=pupil_y - 1, glyph=HIGHLIGHT_GLYPH)


def draw_eye(canvas: Canvas, pose: Pose, eye: EyeSpot, *, face_center_x: float) -> None:
    """Draw one eye in the pose's eye style."""
    half_width = eye_half_width(eye)
    openness = pose.openness if (eye.side < 0 or pose.openness_far is None) else pose.openness_far
    inner_sign = 1 if face_center_x > eye.x else -1
    if abs(face_center_x - eye.x) < EYE_INNER_THRESHOLD:
        inner_sign = -eye.side
    style = pose.eye_style
    if style == 'happy':
        for x in eye_columns(eye, half_width):
            span = (x + 0.5 - eye.x) / (half_width + 0.5)
            put(canvas, x=x, y=eye.y + 1.0 - round(2.0 * (1 - span * span)), glyph=OUTLINE)
        return
    if style == 'closed':
        for x in eye_columns(eye, half_width):
            span = (x + 0.5 - eye.x) / (half_width + 0.5)
            put(canvas, x=x, y=eye.y + 0.5 + round(1.4 * (1 - span * span)), glyph=OUTLINE)
        return
    if style == 'heart':
        stamp(canvas, x=eye.x - 2, y=eye.y - 2.0, rows=HEART)
        return
    draw_eyeball(canvas, pose, eye, openness=openness, inner_sign=inner_sign)
    if style == 'dizzy':
        draw_dizzy_pupil(canvas, eye)
        return
    if openness > EYE_OPEN_PUPIL_THRESHOLD:
        draw_pupil(canvas, pose, eye)


def draw_beak(canvas: Canvas, pose: Pose, body: Ellipsoid) -> None:
    """Draw the beak: two pixels wide from the front, a short hook from the side."""
    theta = body.theta
    x, y, depth = sphere_point(body, azimuth=theta, elevation=math.radians(BEAK_ELEVATION_DEGREES))
    if depth < BEAK_MINIMUM_DEPTH:
        return
    direction = 1 if math.sin(theta) > 0 else -1
    front = abs(math.sin(theta)) < BEAK_SIDE_SINE
    base = round(x) - (0 if front else direction)
    row = round(y + FRONT_BEAK_DROP)
    if front:
        put(canvas, x=base - 1, y=row, glyph=BEAK_GLYPH)
        put(canvas, x=base, y=row, glyph=BEAK_GLYPH)
        if pose.beak_open:
            put(canvas, x=base - 1, y=row + 1, glyph=PUPIL_GLYPH)
            put(canvas, x=base, y=row + 1, glyph=PUPIL_GLYPH)
            put(canvas, x=base - 1, y=row + 2, glyph=TALON_GLYPH)
            put(canvas, x=base, y=row + 2, glyph=TALON_GLYPH)
        else:
            put(canvas, x=base - 1, y=row + 1, glyph=TALON_GLYPH)
            put(canvas, x=base, y=row + 1, glyph=BEAK_GLYPH)
    else:
        put(canvas, x=base, y=row, glyph=BEAK_GLYPH)
        put(canvas, x=base + direction, y=row, glyph=BEAK_GLYPH)
        put(canvas, x=base + direction * 2, y=row + 1, glyph=TALON_GLYPH)
        put(canvas, x=base + direction, y=row + 1, glyph=TALON_GLYPH)
        if pose.beak_open:
            put(canvas, x=base + direction, y=row + 2, glyph=BEAK_GLYPH)
            put(canvas, x=base + direction, y=row + 1, glyph=PUPIL_GLYPH)


def draw_spread_wings(
    canvas: Canvas,
    pose: Pose,
    body: Ellipsoid,
    wing_sides: list[tuple[float, int]],
    *,
    behind: bool,
) -> None:
    """Draw the spread wings that are behind the body or in front of it, deepest first."""
    for depth, side in wing_sides:
        if (depth < WING_BEHIND_DEPTH) == behind:
            draw_wing(canvas, pose, body, side)


def draw_qubit(pose: Pose, overlay: Overlay | None = None) -> Frame:
    """Draw one frame of Qubit, back to front, then the emote overlay on top.

    Returns:
        The frame: its rows of palette characters.

    """
    canvas = new_canvas()
    body = body_ellipsoid(pose)
    draw_shadow(canvas, pose)
    draw_ghost(canvas, pose, body)
    draw_orbit(canvas, pose, body, front=False)
    spread = pose.wings == 'spread'
    wing_sides = sorted((wing_geometry(pose, body, side).depth, side) for side in (-1, 1))
    if spread:
        draw_spread_wings(canvas, pose, body, wing_sides, behind=True)
    draw_tail(canvas, pose, body, after=False)
    draw_legs(canvas, pose, body)
    draw_body(canvas, pose, body)
    draw_tail(canvas, pose, body, after=True)
    if not spread:
        draw_wings_folded(canvas, pose, body)
    draw_tufts(canvas, pose, body)
    draw_face(canvas, pose, body)
    if spread:
        draw_spread_wings(canvas, pose, body, wing_sides, behind=False)
    draw_orbit(canvas, pose, body, front=True)
    if overlay:
        overlay(canvas)
    return canvas.rows()
