"""Watt: palette and drawing API for the 32x32 glyph-grid owl.

Design: a little owl (the small, round, flat-headed species): stocky, warm cream and butter yellow,
a broad flat-topped head with no ear tufts, big round yellow eyes under white brow stripes, and a
lightbulb-glass chest with a tungsten filament shaped like a W. Brown, cream-spotted wings, a short
barred tail with Lucid-cyan tips, and a pair of pale nape spots (a false face) on the back of the
head so the back views read. Where owls ask "who?", Watt asks "watt?".

Everything is a function of a yaw angle. Body and head are shaded ellipsoids lit from the upper
left, and every part (bulb, eyes, beak, nape spots, wings) is placed on the shape by angle, so the
eight directions come from one code path and cannot drift apart. The pipeline shape (Pose, Canvas,
yaw model, wing code) follows the earlier owls (Nixie, Hertz); the drawing is Watt's own.

Conventions: x grows right, y grows down, a frame is a list of 32 strings of 32 glyphs.
"""

from __future__ import annotations

import math
from itertools import pairwise
from types import MappingProxyType
from typing import TYPE_CHECKING, Final

from pydantic import BaseModel, ConfigDict

from mascot_demo_art.canvas_bounds import GlyphGrid
from mascot_demo_art.owl_sprite import DIRECTIONS

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

# Facing angle in degrees. 0 faces the viewer; +90 faces screen right (east); 180 faces away.
YAW: Final = {name: index * 45.0 for index, name in enumerate(DIRECTIONS)}
KEY: Final = '@'
OUTLINE: Final = 'o'

# Each glyph's red, green, blue and alpha. Cream and butter feathers, brown wings, glass, filament.
PALETTE: Final[Mapping[str, tuple[int, int, int, int]]] = MappingProxyType({
    '@': (255, 0, 255, 255),  # transparency key
    'o': (58, 34, 20, 255),  # outline, warm dark brown
    # feather ramp, dark to light (amber shadow, butter, cream)
    '1': (112, 72, 36, 255),
    '2': (176, 128, 64, 255),
    '3': (232, 196, 110, 255),
    '4': (250, 232, 170, 255),
    '5': (255, 248, 224, 255),
    # eye white and the brown ring around each eye
    '6': (255, 250, 236, 255),
    '7': (88, 54, 28, 255),
    '8': (150, 98, 48, 255),
    '9': (206, 150, 76, 255),
    # bulb glass ramp: rim, body, light, highlight
    'a': (104, 160, 176, 255),
    'b': (196, 226, 226, 255),
    'e': (232, 246, 240, 255),
    'f': (255, 255, 252, 255),
    # wing ramp (brown to amber)
    'k': (60, 36, 24, 255),
    'K': (104, 64, 36, 255),
    'n': (148, 96, 52, 255),
    'N': (190, 134, 72, 255),
    # highlights
    'g': (255, 246, 214, 255),  # warm glass tint / pale highlight
    'G': (255, 255, 248, 255),  # white (brows, specular)
    'h': (255, 214, 150, 255),  # warm rim light
    # nickel for the bulb base
    'y': (190, 196, 206, 255),
    'Y': (104, 110, 126, 255),
    'Z': (236, 240, 248, 255),
    # tungsten filament: orange, hot, white-hot, dim, unlit
    'O': (255, 168, 32, 255),
    'P': (255, 216, 96, 255),
    'Q': (255, 250, 220, 255),
    'R': (196, 98, 24, 255),
    'S': (130, 78, 40, 255),
    # warm glow halo near and far
    'H': (255, 214, 90, 60),
    'I': (255, 214, 90, 28),
    # Lucid cyan
    'c': (79, 227, 255, 255),
    'C': (214, 252, 255, 255),
    'd': (24, 110, 140, 255),
    # eyes: iris dark, iris bright, pupil
    'E': (214, 128, 24, 255),
    'F': (255, 200, 40, 255),
    'D': (34, 20, 12, 255),
    # beak and feet
    'B': (238, 170, 44, 255),
    't': (160, 100, 30, 255),
    # bulb blaze
    'v': (255, 228, 90, 255),
    'V': (214, 150, 28, 255),
    'W': (255, 251, 214, 255),
    # ground shadow
    'z': (0, 0, 0, 96),
    'x': (0, 0, 0, 48),
})

# Soft glyphs are not part of the silhouette: no outline is drawn around them.
SOFT_GLYPHS: Final = frozenset('HIzx')

WING: Final = 'kKnN'
# Feather ramps: the cream face and chest, the butter sides, the amber back and crown
CREAM: Final = '345'
BUTTER: Final = '2345'
AMBER: Final = '1223'
MODULE_GLYPHS: Final = MappingProxyType({
    'locomotion': '',
    'emotes_a': 'LmMpqrsT',  # hearts, tears, sparkle, confusion
    'emotes_b': 'uU',  # anger
})
# In a bitmap stamped onto the canvas, this glyph leaves the canvas as it is
CLEAR: Final = '.'

type Cell = tuple[int, int]
type Point = tuple[float, float]
type Vector = tuple[float, float, float]

NEIGHBOR_STEPS: Final[tuple[Cell, ...]] = ((1, 0), (-1, 0), (0, 1), (0, -1))
# Halo strengths: below the first nothing is drawn; from the second the near ring is drawn and a
# far ring outside it
HALO_THRESHOLD: Final = 0.05
HALO_NEAR_RING: Final = 0.5


# --------------------------------------------------------------------------------------
# Canvas
# --------------------------------------------------------------------------------------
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

    def bitmap(self, *, rows: list[str], x: int, y: int, clip: set[Cell] | None = None) -> None:
        """Stamp rows of glyphs with top-left at (x, y); '.' is transparent."""
        for row_index, row in enumerate(rows):
            for column, glyph in enumerate(row):
                if glyph != CLEAR and (clip is None or (x + column, y + row_index) in clip):
                    self.paint(x=x + column, y=y + row_index, glyph=glyph)

    def outline(self, *, glyph: str = OUTLINE) -> None:
        """Paint every empty pixel next to a solid one (soft glyphs are not solid)."""
        solid = {
            (x, y)
            for x, y in self.grid.cells()
            if self.grid.get(x=x, y=y) != KEY and self.grid.get(x=x, y=y) not in SOFT_GLYPHS
        }
        for x, y in self.grid.cells():
            if self.grid.get(x=x, y=y) == KEY and any(
                (x + step_x, y + step_y) in solid for step_x, step_y in NEIGHBOR_STEPS
            ):
                self.grid.set(x=x, y=y, glyph=glyph)

    def halo(self, *, strength: float, near: str = 'H', far: str = 'I') -> None:
        """Soft glow rings around the outline. strength 0..1: 0 none, 0.5 near ring, 1 both."""
        if strength <= HALO_THRESHOLD:
            return
        outline_cells = [(x, y) for x, y in self.grid.cells() if self.grid.get(x=x, y=y) == OUTLINE]
        ring_near: list[Cell] = []
        for x, y in outline_cells:
            for step_x, step_y in NEIGHBOR_STEPS:
                if self.get(x=x + step_x, y=y + step_y) == KEY:
                    ring_near.append((x + step_x, y + step_y))
        for x, y in ring_near:
            self.paint(x=x, y=y, glyph=far if strength < HALO_NEAR_RING else near, only_empty=True)
        if strength >= HALO_NEAR_RING:
            for x, y in set(ring_near):
                for step_x, step_y in NEIGHBOR_STEPS:
                    self.paint(x=x + step_x, y=y + step_y, glyph=far, only_empty=True)


# --------------------------------------------------------------------------------------
# Geometry helpers
# --------------------------------------------------------------------------------------
PITCH: Final = math.radians(20.0)
_LIGHT: Final = (-0.5, 0.6, 0.62)
_LIGHT_LENGTH: Final = math.sqrt(sum(component * component for component in _LIGHT))
LIGHT: Final[Vector] = (
    _LIGHT[0] / _LIGHT_LENGTH,
    _LIGHT[1] / _LIGHT_LENGTH,
    _LIGHT[2] / _LIGHT_LENGTH,
)
# Lambert shading: brightness = AMBIENT + DIFFUSE * lambert, as a fraction of the ramp
AMBIENT: Final = 0.08
DIFFUSE: Final = 0.8


def direction_vector(*, azimuth_degrees: float, elevation_degrees: float) -> Vector:
    """World unit vector. Azimuth 0 points at the viewer, +90 to screen right; y is up.

    Returns:
        The vector.

    """
    azimuth = math.radians(azimuth_degrees)
    elevation = math.radians(elevation_degrees)
    return (
        math.sin(azimuth) * math.cos(elevation),
        math.sin(elevation),
        math.cos(azimuth) * math.cos(elevation),
    )


def world_to_view(*, vector: Vector) -> Vector:
    """Apply the camera pitch (looking down). Returns (right, up, toward-viewer) in view space.

    Returns:
        The vector in view space.

    """
    x, y, z = vector
    return (
        x,
        y * math.cos(PITCH) - z * math.sin(PITCH),
        y * math.sin(PITCH) + z * math.cos(PITCH),
    )


def view_to_world(*, vector: Vector) -> Vector:
    """Undo the camera pitch: a view-space vector back in world space.

    Returns:
        The vector in world space.

    """
    x, y, z = vector
    return (
        x,
        y * math.cos(PITCH) + z * math.sin(PITCH),
        -y * math.sin(PITCH) + z * math.cos(PITCH),
    )


def dot(first: Vector, second: Vector) -> float:
    """Return the dot product of two vectors.

    Returns:
        The dot product.

    """
    return sum(
        first_component * second_component
        for first_component, second_component in zip(first, second, strict=True)
    )


def shade(*, ramp: str, normal_view: Vector, shift: int = 0) -> str:
    """Pick a ramp glyph for a surface's view-space normal, lit by ``LIGHT``.

    Returns:
        The glyph.

    """
    lambert = max(0.0, dot(normal_view, LIGHT))
    index = min(len(ramp) - 1, max(0, int((AMBIENT + DIFFUSE * lambert) * len(ramp)) + shift))
    return ramp[index]


def ellipsoid_pixels(
    *, center: Point, radius_x: float, radius_y: float
) -> Iterator[tuple[int, int, Vector]]:
    """Yield (x, y, view-space normal) for each pixel of an ellipsoid seen from the front.

    Yields:
        Each pixel and its normal.

    """
    center_x, center_y = center
    for y in range(math.floor(center_y - radius_y), math.ceil(center_y + radius_y) + 1):
        for x in range(math.floor(center_x - radius_x), math.ceil(center_x + radius_x) + 1):
            across = (x + 0.5 - center_x) / radius_x
            upward = (center_y - (y + 0.5)) / radius_y
            squared = across * across + upward * upward
            if squared <= 1.0:
                yield x, y, (across, upward, math.sqrt(1.0 - squared))


def project(*, point: Vector, center: Point, radius_x: float, radius_y: float) -> Vector:
    """World point (unit-sphere space) to screen (x, y) plus view depth.

    Returns:
        (screen x, screen y, depth toward the viewer).

    """
    center_x, center_y = center
    view_x, view_y, view_z = world_to_view(vector=point)
    return center_x + view_x * radius_x, center_y - view_y * radius_y, view_z


def angle_difference(*, angle: float, reference: float) -> float:
    """Return ``angle - reference`` in degrees, wrapped to -180..180.

    Returns:
        The difference.

    """
    return (angle - reference + 180.0) % 360.0 - 180.0


def to_cell(*, x: float, y: float) -> Cell:
    """Return the pixel holding a screen point (pixel centers sit at half coordinates).

    Returns:
        The pixel.

    """
    return round(x - 0.5), round(y - 0.5)


def surface_angles(*, world: Vector) -> tuple[float, float]:
    """Return a world-space surface normal's azimuth and elevation, in degrees.

    Returns:
        (azimuth, elevation).

    """
    azimuth = math.degrees(math.atan2(world[0], world[2]))
    elevation = math.degrees(math.asin(max(-1.0, min(1.0, world[1]))))
    return azimuth, elevation


# --------------------------------------------------------------------------------------
# Eye shapes (5 wide, 5 tall, centered on each socket). E ring, F bright iris, D pupil, G glint.
# --------------------------------------------------------------------------------------
EYE_GLYPHS: Final[Mapping[str, list[str]]] = {
    'open': ['.EEE.', 'EGFFE', 'EFDFE', 'EFFFE', '.EEE.'],
    'look_left': ['.EEE.', 'EGFFE', 'DDFFE', 'EFFFE', '.EEE.'],
    'look_right': ['.EEE.', 'EGFFE', 'EFFDD', 'EFFFE', '.EEE.'],
    'look_up': ['.EEE.', 'EDDDE', 'EFFFE', 'EFFFE', '.EEE.'],
    'look_down': ['.EEE.', 'EGFFE', 'EFFFE', 'EFDFE', '.EEE.'],
    'wide': ['.EEE.', 'E666E', 'E6D6E', 'E666E', '.EEE.'],  # a tiny pupil in a huge eye
    'small': ['.....', '.EEE.', '.EDE.', '.EEE.', '.....'],
    'dot': ['.....', '.....', '..D..', '.....', '.....'],
    'line': ['.....', '.....', 'DDDDD', '.....', '.....'],
    'closed': ['.....', '.....', '.DDD.', '.....', '.....'],
    'joy': ['.....', '.DDD.', 'D...D', '.....', '.....'],
    'sad': ['.EEE.', 'EGGFE', 'EFDFE', 'EFFFE', '.EEE.'],
    'laugh_left': ['D....', '.D...', '..D..', '.D...', 'D....'],
    'laugh_right': ['....D', '...D.', '..D..', '...D.', '....D'],
    'glare_left': ['uU...', '.uUU.', 'EFDFE', 'EFFFE', '.EEE.'],
    'glare_right': ['...Uu', '.UUu.', 'EFDFE', 'EFFFE', '.EEE.'],
    'star': ['..Q..', '.QPQ.', 'QPPPQ', '.QPQ.', '..Q..'],
    'spiral': ['EEEE.', 'E...E', 'E.E.E', 'E..EE', '.EEE.'],
    'heart': ['.....', 'L.L..', '.....', '.....', '.....'],  # emotes_a draws its own hearts
}
# An eye shape's size in the socket, and the columns kept when the socket is narrower
EYE_SHAPE_WIDTH: Final = 5
EYE_SHAPE_HALF_HEIGHT: Final = 2.5
EYE_SHAPE_COLUMNS: Final[Mapping[int, list[int]]] = {
    5: [0, 1, 2, 3, 4],
    4: [0, 1, 3, 4],
    3: [0, 2, 4],
    2: [1, 3],
    1: [2],
}

# Closed or arched eyes show face feathers, not a dark socket
FACE_BACKGROUND: Final = frozenset({'joy', 'laugh_left', 'laugh_right', 'closed', 'line'})


class Pose(BaseModel):
    """Everything a frame may vary. All defaults give the neutral standing owl."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    body_offset_x: int = 0
    body_offset_y: int = 0
    breath: float = 0.0  # 0..1, fattens the body slightly
    head_offset_x: int = 0  # head offset from its neutral spot over the body
    head_offset_y: int = 0
    head_turn: float = 0.0  # degrees the head turns away from the body yaw
    head_nod: float = 0.0  # degrees of pitch added to eye/beak elevation
    eye_left: str = 'open'
    eye_right: str = 'open'
    eye_lid: float = 0.0  # 0 open .. 1 closed (lid comes down from the top)
    brow_raise: int = 0  # pixels the white brow stripes sit higher (negative lowers)
    brow_tilt: int = 0  # pixels the inner end of each brow drops (negative: worried, raised)
    beak_open: int = 0  # pixels of lower beak shown
    wings: str = 'folded'  # 'folded', 'spread' or 'none'
    wing_angle: float = 20.0  # spread wings: degrees above horizontal (negative = down)
    wing_span: float = 10.0  # spread wings: length in pixels
    wing_chord: float = 7.0
    wing_sweep: float = -1.5  # tip offset along the facing direction (pixels; negative trails)
    left_foot_lift: int = 0
    right_foot_lift: int = 0
    left_foot_step: float = 0.0  # foot offset along the facing direction (pixels)
    right_foot_step: float = 0.0
    feet: bool = True
    shadow: float = 1.0  # 0 none .. 1 full; smaller shadows read as height
    shadow_offset_x: int = 0
    glow: float = 0.0  # warm outer halo strength 0..1
    gem: float = 0.4  # bulb brightness 0..1 (0 unlit, 0.4 dim, 0.7 warm, 1 blaze)
    tail_sway: float = 0.0  # pixels the tail tip swings sideways
    tail_lift: float = 0.0  # pixels the tail tip is raised


# --------------------------------------------------------------------------------------
# Parts
# --------------------------------------------------------------------------------------
BODY_CENTER: Final = (16.0, 19.6)
BODY_RADII: Final = (7.0, 5.8)
HEAD_CENTER: Final = (16.0, 11.6)
HEAD_RADII: Final = (9.0, 6.3)
EYE_AZIMUTH: Final = 33.0
EYE_ELEVATION: Final = 2.0
EYE_HALF_WIDTH: Final = 15.0
EYE_HALF_HEIGHT: Final = 21.0
SHADOW_CENTER_X: Final = 16.0
SHADOW_CENTER_Y: Final = 30.8
# Shadow pixels whose ellipsoid normal points this much toward the viewer are the darker ring
SHADOW_CORE: Final = 0.55
# A view this much sideways or less shows the feet from the front or back: a second toe
FRONT_FOOT_VIEW: Final = 0.4


def draw_shadow(canvas: Canvas, *, center_x: float, scale: float = 1.0) -> None:
    """Soft two-ring ground shadow in the last rows. Paints empty pixels only."""
    if scale <= HALO_THRESHOLD:
        return
    for x, y, normal in ellipsoid_pixels(
        center=(center_x, SHADOW_CENTER_Y), radius_x=7.5 * scale, radius_y=1.9 * scale
    ):
        canvas.paint(x=x, y=y, glyph='z' if normal[2] > SHADOW_CORE else 'x', only_empty=True)


def draw_feet(canvas: Canvas, *, yaw: float, pose: Pose, center_x: float, bottom: int) -> None:
    """Two short feet. Toes point where the owl faces. Draw before the body."""
    facing = direction_vector(azimuth_degrees=yaw, elevation_degrees=0)
    lateral = (math.cos(math.radians(yaw)), 0.0, -math.sin(math.radians(yaw)))
    for side, lift, step in (
        (-1, pose.left_foot_lift, pose.left_foot_step),
        (1, pose.right_foot_lift, pose.right_foot_step),
    ):
        foot_x = center_x + lateral[0] * 2.6 * side + facing[0] * step
        foot_y = bottom + 1.0 - lift + lateral[2] * 0.9 * side + facing[2] * step * 0.5
        base_x, base_y = round(foot_x), round(foot_y)
        toe_x = round(foot_x + facing[0] * 2.0)
        toe_y = round(foot_y + facing[2] * 0.8)
        canvas.paint(x=base_x, y=base_y, glyph='B')
        canvas.paint(x=base_x, y=base_y + 1, glyph='B')
        canvas.paint(x=toe_x, y=toe_y + 1, glyph='B')
        canvas.paint(x=toe_x, y=toe_y + 2, glyph='t')
        if abs(facing[0]) < FRONT_FOOT_VIEW:  # front or back view: a second toe
            canvas.paint(x=base_x + 1, y=base_y + 1, glyph='B')
            canvas.paint(x=base_x - 1, y=base_y + 1, glyph='B')


class TailFan(BaseModel):
    """The tail's fan in screen space: its root, which way it runs, how far and how wide."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    base: Point
    travel: Point  # screen direction along the feathers, per pixel of length
    spread: float  # sideways spread between feathers, per unit along
    side_view: float  # |sin yaw|: 1 in profile
    reach: float  # the middle feather's length


# Tail feather bands along the length (from the root), and the outer feathers' cyan tips
TAIL_ROOT_BAND: Final = 0.34
TAIL_BAR_BAND: Final = 0.5
TAIL_MIDDLE_BAND: Final = 0.78
TAIL_TIP_FROM: Final = 0.9
TAIL_OUTER_STRAND: Final = 2


def _tail_fan(*, yaw: float, center: Point) -> TailFan:
    """Return the tail's fan: longer seen from behind, a stub from the front.

    Returns:
        The fan.

    """
    facing = direction_vector(azimuth_degrees=yaw, elevation_degrees=0)
    side_view = abs(facing[0])
    away = max(0.0, -facing[2])
    toward = max(0.0, facing[2])
    return TailFan(
        base=(center[0] - facing[0] * 3.0, center[1] + 3.4 - 0.8 * away),
        travel=(-facing[0] * 0.8, 0.6 + 0.4 * (1.0 - side_view)),
        spread=1.0 + 1.0 * (1.0 - side_view),
        side_view=side_view,
        reach=5.0 + 3.5 * away + 1.0 * side_view - 2.0 * toward,
    )


def _tail_samples(*, fan: TailFan, pose: Pose) -> Iterator[tuple[Point, float, bool]]:
    """Yield the screen points of the five tail feathers, the middle one last.

    Yields:
        (screen point, fraction along the feather, whether it is an outer feather).

    """
    for strand in (-2, -1, 1, 2, 0):
        outer = abs(strand) == TAIL_OUTER_STRAND
        length = fan.reach * (0.82 if outer else (1.0 if strand == 0 else 0.92))
        steps = max(4, int(length * 2))
        for step in range(steps + 1):
            along = step / steps
            sway = pose.tail_sway * along
            x = (
                fan.base[0]
                + fan.travel[0] * length * along
                + (strand * fan.spread * along + sway) * (1.0 - fan.side_view * 0.6)
            )
            y = (
                fan.base[1]
                + fan.travel[1] * length * along
                - pose.tail_lift * along
                + strand * 0.35 * along * fan.side_view
            )
            yield (x, y), along, outer


def _tail_glyph(*, along: float, outer: bool) -> str:
    """Return a tail feather's glyph: barred brown, a cream end, cyan tips on the outer pair.

    Returns:
        The glyph.

    """
    if along < TAIL_ROOT_BAND:
        glyph = 'n'
    elif along < TAIL_BAR_BAND:
        glyph = 'k'
    elif along < TAIL_MIDDLE_BAND:
        glyph = 'K'
    else:
        glyph = '5'
    if along > TAIL_TIP_FROM and outer:
        glyph = 'c'
    return glyph


def draw_tail(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """A short fan of five barred tail feathers trailing away from the facing direction.

    Seen from behind it hangs below the body, fully visible; from the front only a stub shows
    under the belly. The two outer feathers end in Lucid cyan. tail_sway swings the tip.
    """
    fan = _tail_fan(yaw=yaw, center=center)
    for point, along, outer in _tail_samples(fan=fan, pose=pose):
        glyph = _tail_glyph(along=along, outer=outer)
        cell_x, cell_y = to_cell(x=point[0], y=point[1])
        canvas.paint(x=cell_x, y=cell_y, glyph=glyph)
        if along < TAIL_TIP_FROM:  # two pixels wide, except at the tip
            canvas.paint(x=cell_x + 1, y=cell_y, glyph=glyph)


# The bulb on the chest: a globe centered this high, this wide and tall (degrees)
GLOBE_CENTER_ELEVATION: Final = 6.0
GLOBE_HALF_AZIMUTH: Final = 42.0
GLOBE_HALF_ELEVATION: Final = 42.0
FILAMENT_POINTS: Final = (
    (-20.0, 12.0),
    (-10.0, -6.0),
    (0.0, 8.0),
    (10.0, -6.0),
    (20.0, 12.0),
)  # a W
POST_LEFT: Final = ((-6.0, -36.0), (-20.0, 12.0))
POST_RIGHT: Final = ((6.0, -36.0), (20.0, 12.0))
# The bulb shows within this many degrees of the facing direction
BULB_VISIBLE_ANGLE: Final = 85.0
# The glass neck under the globe: this wide (degrees), down to this elevation
NECK_HALF_ANGLE: Final = 15.0
NECK_BOTTOM: Final = -50.0
NECK_TOP: Final = GLOBE_CENTER_ELEVATION - GLOBE_HALF_ELEVATION + 3.0
# The nickel base under the neck: this wide, down to this elevation, with a cyan band between
BASE_HALF_ANGLE: Final = 17.0
BASE_BOTTOM: Final = -68.0
BASE_BAND_BOTTOM: Final = -62.0
BASE_BAND_TOP: Final = -57.0
BASE_LIT: Final = 0.2
# Glass: the rim past this distance; the specular spot upper left past the second; warm when lit
GLASS_RIM: Final = 0.74
GLASS_SPECULAR_AZIMUTH: Final = -10.0
GLASS_SPECULAR_ABOVE_CENTER: Final = 8.0
GLASS_SPECULAR_FROM: Final = 0.34
GLASS_BLAZE: Final = 0.8
GLASS_BLAZE_CORE: Final = 0.46
GLASS_WARM: Final = 0.5
GLASS_WARM_CORE: Final = 0.5
GLASS_LIT: Final = 0.2


def _glass_glyph(
    *, normal: Vector, ratio: float, azimuth: float, elevation: float, gem: float
) -> str:
    """The glass of the bulb: pale rim, light body, specular at the upper left, warm when lit.

    Returns:
        The glyph.

    """
    if ratio > GLASS_RIM:
        glyph = 'a'
    elif (
        azimuth < GLASS_SPECULAR_AZIMUTH
        and elevation > GLOBE_CENTER_ELEVATION + GLASS_SPECULAR_ABOVE_CENTER
        and ratio > GLASS_SPECULAR_FROM
    ):
        glyph = 'f'
    elif gem > GLASS_BLAZE:
        glyph = 'W' if ratio < GLASS_BLAZE_CORE else 'v'
    elif gem > GLASS_WARM:
        glyph = 'g' if ratio < GLASS_WARM_CORE else 'e'
    else:
        glyph = 'e' if dot(normal, LIGHT) > GLASS_LIT else 'b'
    return glyph


def _bulb_glyph(
    *, glyph: str, normal: Vector, relative: float, elevation: float, gem: float
) -> str:
    """Return a body pixel's glyph where the bulb (globe, neck, base) covers it.

    Returns:
        The glyph.

    """
    if abs(relative) >= BULB_VISIBLE_ANGLE:
        return glyph
    ratio = (relative / GLOBE_HALF_AZIMUTH) ** 2 + (
        (elevation - GLOBE_CENTER_ELEVATION) / GLOBE_HALF_ELEVATION
    ) ** 2
    if ratio <= 1.0:
        return _glass_glyph(
            normal=normal, ratio=ratio, azimuth=relative, elevation=elevation, gem=gem
        )
    if abs(relative) <= NECK_HALF_ANGLE and NECK_BOTTOM < elevation <= NECK_TOP:
        return 'a'  # glass neck
    if abs(relative) <= BASE_HALF_ANGLE and BASE_BOTTOM < elevation <= NECK_BOTTOM:
        if BASE_BAND_BOTTOM < elevation < BASE_BAND_TOP:
            return 'c'
        return 'y' if dot(normal, LIGHT) > BASE_LIT else 'Y'
    return glyph


# Plumage: facing the viewer more than the first is the cream chest, more than the second the
# butter sides, else the amber back. Chest flecks show below FLECK_TOP and off the very front.
CHEST_FACING: Final = 0.25
SIDE_FACING: Final = -0.35
FLECK_TOP: Final = 30
FLECK_FACING_LIMIT: Final = 0.9
FLECK_PERIOD: Final = 7
BACK_FLECK_PERIOD: Final = 11


def _plumage_glyph(*, normal: Vector, facing_amount: float, elevation: float, fleck: int) -> str:
    """Return the body's feather glyph: flecked cream chest, butter sides, amber back.

    Returns:
        The glyph.

    """
    if facing_amount > CHEST_FACING:
        flecked = (
            fleck % FLECK_PERIOD == 0
            and elevation < FLECK_TOP
            and facing_amount < FLECK_FACING_LIMIT
        )
        return shade(ramp=CREAM, normal_view=normal, shift=-1 if flecked else 0)
    if facing_amount > SIDE_FACING:
        return shade(ramp=BUTTER, normal_view=normal)
    if (fleck * 3) % BACK_FLECK_PERIOD == 0:
        return '4'
    return shade(ramp=AMBER, normal_view=normal)


# Folded wings: where they sit on the body (degrees from the facing direction and elevation)
FOLDED_WING_AZIMUTH: Final = 132.0
FOLDED_WING_HALF_WIDTH: Final = 50.0
FOLDED_WING_TOP: Final = 52.0
FOLDED_WING_BOTTOM: Final = -64.0
FOLDED_WING_HEIGHT: Final = 118.0
FOLDED_WING_FEATHER_HEIGHT: Final = 10.0
FOLDED_WING_FEATHER_TOP: Final = 20.0
FOLDED_WING_TIPS: Final = -34.0
FOLDED_WING_CREAM_TIPS: Final = -48.0
# Cream spots on the wing between the tips and this elevation, one pixel in WING_SPOT_PERIOD
FOLDED_WING_SPOTS_TOP: Final = 30.0
WING_SPOT_PERIOD: Final = 5


def _folded_wing_glyph(
    *, glyph: str, cell: Cell, normal: Vector, angles: tuple[float, float], wing_center: float
) -> str:
    """Return a body pixel's glyph where a folded wing covers it (else the glyph it had).

    Args:
        glyph: The pixel's glyph so far.
        cell: The pixel.
        normal: Its view-space normal.
        angles: Its normal's azimuth and elevation (``surface_angles``).
        wing_center: The wing's azimuth.

    Returns:
        The glyph.

    """
    azimuth, elevation = angles
    x, y = cell
    taper = (elevation - FOLDED_WING_BOTTOM) / FOLDED_WING_HEIGHT
    on_wing = (
        taper > 0.0
        and abs(angle_difference(angle=azimuth, reference=wing_center))
        <= FOLDED_WING_HALF_WIDTH * math.sqrt(taper)
        and elevation < FOLDED_WING_TOP
    )
    if not on_wing:
        return glyph
    feather_line = (
        int((elevation - FOLDED_WING_BOTTOM) / FOLDED_WING_FEATHER_HEIGHT) % 2 == 0
        and elevation < FOLDED_WING_FEATHER_TOP
    )
    glyph = shade(ramp=WING, normal_view=normal, shift=-1 if feather_line else 0)
    if (x * 3 + y * 2) % WING_SPOT_PERIOD == 0 and (
        FOLDED_WING_TIPS < elevation < FOLDED_WING_SPOTS_TOP
    ):
        glyph = '5'
    if elevation < FOLDED_WING_TIPS and (x + y) % 2 == 0:
        glyph = '5' if elevation < FOLDED_WING_CREAM_TIPS else 'N'
    return glyph


class Ellipsoid(BaseModel):
    """An ellipsoid on screen: its center and radii."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    center: Point
    radius_x: float
    radius_y: float


def draw_body(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """The torso: cream chest with flecks, amber back, brown spotted folded wings, bulb."""
    body = Ellipsoid(
        center=center,
        radius_x=BODY_RADII[0] + 0.4 * pose.breath,
        radius_y=BODY_RADII[1] + 0.25 * pose.breath,
    )
    chest_direction = direction_vector(azimuth_degrees=yaw, elevation_degrees=0)
    wing_centers = (
        [yaw + FOLDED_WING_AZIMUTH, yaw - FOLDED_WING_AZIMUTH] if pose.wings == 'folded' else []
    )
    origin_x, origin_y = round(center[0]), round(center[1])
    for x, y, normal in ellipsoid_pixels(
        center=center, radius_x=body.radius_x, radius_y=body.radius_y
    ):
        world = view_to_world(vector=normal)
        angles = surface_angles(world=world)
        glyph = _plumage_glyph(
            normal=normal,
            facing_amount=dot(world, chest_direction),
            elevation=angles[1],
            fleck=(x - origin_x) * 5 + (y - origin_y) * 3,
        )
        for wing_center in wing_centers:
            glyph = _folded_wing_glyph(
                glyph=glyph, cell=(x, y), normal=normal, angles=angles, wing_center=wing_center
            )
        # the glass bulb on the chest, placed by angle so it foreshortens with the turn
        glyph = _bulb_glyph(
            glyph=glyph,
            normal=normal,
            relative=angle_difference(angle=angles[0], reference=yaw),
            elevation=angles[1],
            gem=pose.gem,
        )
        canvas.paint(x=x, y=y, glyph=glyph)
    _draw_filament(canvas, yaw=yaw, pose=pose, body=body)
    bottom = round(center[1] + body.radius_y) - 1
    for column in range(round(center[0] - body.radius_x) + 1, round(center[0] + body.radius_x)):
        if (column - origin_x) % 3 == 0:
            canvas.paint(x=column, y=bottom + 1, glyph='2', only_empty=True)


type ChestPoint = tuple[int, int, float]  # (x, y, depth toward the viewer)


def _project_chest(*, yaw: float, angles: Point, body: Ellipsoid) -> ChestPoint:
    """Return the pixel on the body at an azimuth (from the facing) and elevation, and its depth.

    Returns:
        (x, y, depth).

    """
    azimuth, elevation = angles
    direction = direction_vector(azimuth_degrees=yaw + azimuth, elevation_degrees=elevation)
    screen_x, screen_y, depth = project(
        point=direction, center=body.center, radius_x=body.radius_x, radius_y=body.radius_y
    )
    cell_x, cell_y = to_cell(x=screen_x, y=screen_y)
    return cell_x, cell_y, depth


# Bulb brightness steps for the filament: unlit below the first, dim, warm, then a blaze
FILAMENT_UNLIT: Final = 0.2
FILAMENT_DIM: Final = 0.5
FILAMENT_WARM: Final = 0.8
# Posts and filament segments show when both ends face the viewer this much
POST_VISIBLE: Final = 0.3
FILAMENT_VISIBLE: Final = 0.25
# Only these glyphs (glass and the filament) are overdrawn by the filament
GLASS_GLYPHS: Final = frozenset('abefgWvQS')


def _filament_glyphs(*, gem: float) -> tuple[str, str, str]:
    """Return the filament's glow, hot-point and post glyphs for a bulb brightness.

    Returns:
        (glow, hot, post).

    """
    if gem < FILAMENT_UNLIT:
        return 'S', 'S', 'S'
    if gem < FILAMENT_DIM:
        return 'R', 'O', 'S'
    if gem < FILAMENT_WARM:
        return 'O', 'P', 'R'
    return 'O', 'R', 'R'


def _draw_filament(canvas: Canvas, *, yaw: float, pose: Pose, body: Ellipsoid) -> None:
    """The tungsten filament: a W between two posts, dim when idle, hot and white at a blaze."""
    glow, hot, post = _filament_glyphs(gem=pose.gem)
    for path in (POST_LEFT, POST_RIGHT):
        start = _project_chest(yaw=yaw, angles=path[0], body=body)
        end = _project_chest(yaw=yaw, angles=path[1], body=body)
        if start[2] > POST_VISIBLE and end[2] > POST_VISIBLE:
            _line_over_glass(canvas, start=start, end=end, glyph=post)
    points = [_project_chest(yaw=yaw, angles=angles, body=body) for angles in FILAMENT_POINTS]
    for first, second in pairwise(points):
        if first[2] > FILAMENT_VISIBLE and second[2] > FILAMENT_VISIBLE:
            _line_over_glass(canvas, start=first, end=second, glyph=glow)
    for point in points[1:4]:
        if point[2] > FILAMENT_VISIBLE and pose.gem >= FILAMENT_UNLIT:
            canvas.paint(x=point[0], y=point[1], glyph=hot)


def _line_over_glass(canvas: Canvas, *, start: ChestPoint, end: ChestPoint, glyph: str) -> None:
    """Paint a straight line from ``start`` to ``end``, only over the bulb's glass."""
    steps = max(abs(end[0] - start[0]), abs(end[1] - start[1]), 1)
    for step in range(steps + 1):
        x = round(start[0] + (end[0] - start[0]) * step / steps)
        y = round(start[1] + (end[1] - start[1]) * step / steps)
        if canvas.get(x=x, y=y) in GLASS_GLYPHS:
            canvas.paint(x=x, y=y, glyph=glyph)


# Wing glyph bands across the chord (from the leading edge), and the feather tips' band
WING_LEADING_BAND: Final = 0.12
WING_MIDDLE_BAND: Final = 0.45
WING_TRAILING_BAND: Final = 0.78
WING_TIP_DEPTH: Final = 0.12
WING_TIP_FROM: Final = 0.5
WING_FEATHERS: Final = 4
# Spread wing: the sawtooth edge ends at this fraction of the span; past it the edge is flat
SPREAD_WING_SAWTOOTH_END: Final = 0.96
SIDE_WING_SAWTOOTH_END: Final = 0.95
SIDE_WING_LEADING_BAND: Final = 0.14
# A wing this far toward the viewer (or less) sits behind the body
WING_IN_FRONT_DEPTH: Final = 0.3
# A view this sideways (|sin yaw|) or more draws the wings in the screen plane (``_side_wing``)
SIDE_VIEW: Final = 0.5
# Seen this nearly head-on (|sin yaw| below it), both side wings count as near
HEAD_ON_VIEW: Final = 0.3


def _spread_wing_band(*, chord_fraction: float, edge: float) -> str:
    """Return a spread wing's glyph at a fraction across its chord (cream at feather tips).

    Returns:
        The glyph.

    """
    if chord_fraction < WING_LEADING_BAND:
        glyph = 'N'
    elif chord_fraction < WING_MIDDLE_BAND:
        glyph = 'n'
    elif chord_fraction < WING_TRAILING_BAND:
        glyph = 'K'
    else:
        glyph = 'k'
    if chord_fraction > edge - WING_TIP_DEPTH and chord_fraction > WING_TIP_FROM:
        glyph = '5'  # cream feather tips
    return glyph


def _along(*, base: Vector, direction: Vector, distance: float) -> Vector:
    """Return ``base`` moved ``distance`` along ``direction``.

    Returns:
        The moved point.

    """
    return (
        base[0] + direction[0] * distance,
        base[1] + direction[1] * distance,
        base[2] + direction[2] * distance,
    )


def _between(*, start: Vector, end: Vector, fraction: float) -> Vector:
    """Return the point a fraction of the way from ``start`` to ``end``.

    Returns:
        The point.

    """
    return (
        start[0] + (end[0] - start[0]) * fraction,
        start[1] + (end[1] - start[1]) * fraction,
        start[2] + (end[2] - start[2]) * fraction,
    )


class WingEdges(BaseModel):
    """A spread wing's four corners in unit-sphere space: leading and trailing, root and tip."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    leading_root: Vector
    trailing_root: Vector
    leading_tip: Vector
    trailing_tip: Vector


def _spread_wing_edges(*, yaw: float, pose: Pose, side: int) -> WingEdges:
    """Return a spread wing's corners: the shoulder to the tip, swept along the facing direction.

    Returns:
        The corners.

    """
    radians = math.radians(yaw)
    facing = (math.sin(radians), 0.0, math.cos(radians))
    lateral = (math.cos(radians) * side, 0.0, -math.sin(radians) * side)
    angle = math.radians(pose.wing_angle)
    up = (0.0, 1.0, 0.0)
    span, chord = pose.wing_span, pose.wing_chord
    shoulder = (
        lateral[0] * 5.0 + up[0] * 2.2,
        lateral[1] * 5.0 + up[1] * 2.2,
        lateral[2] * 5.0 + up[2] * 2.2,
    )
    tip_direction = (
        lateral[0] * math.cos(angle) + up[0] * math.sin(angle),
        lateral[1] * math.cos(angle) + up[1] * math.sin(angle),
        lateral[2] * math.cos(angle) + up[2] * math.sin(angle),
    )
    tip = (
        shoulder[0] + tip_direction[0] * span + facing[0] * pose.wing_sweep,
        shoulder[1] + tip_direction[1] * span + facing[1] * pose.wing_sweep,
        shoulder[2] + tip_direction[2] * span + facing[2] * pose.wing_sweep,
    )
    return WingEdges(
        leading_root=_along(base=shoulder, direction=facing, distance=1.2),
        trailing_root=_along(base=shoulder, direction=facing, distance=-chord),
        leading_tip=_along(base=tip, direction=facing, distance=0.4),
        trailing_tip=_along(base=tip, direction=facing, distance=-chord * 0.55),
    )


def _spread_wing_samples(
    *, yaw: float, pose: Pose, side: int
) -> Iterator[tuple[Vector, float, float]]:
    """Yield the points of a spread wing's sheet, up to its sawtooth trailing edge.

    Yields:
        (point in unit-sphere space, fraction across the chord, the edge's fraction there).

    """
    edges = _spread_wing_edges(yaw=yaw, pose=pose, side=side)
    span_steps = max(10, int(pose.wing_span * 3.5))
    chord_steps = max(8, int(pose.wing_chord * 3.5))
    for span_index in range(span_steps + 1):
        span_fraction = span_index / span_steps
        # sawtooth trailing edge: each feather ends in a point toward the wing tip
        edge = (
            0.62 + 0.38 * ((span_fraction * WING_FEATHERS) % 1.0)
            if span_fraction < SPREAD_WING_SAWTOOTH_END
            else 0.5
        )
        lead = _between(start=edges.leading_root, end=edges.leading_tip, fraction=span_fraction)
        trail = _between(start=edges.trailing_root, end=edges.trailing_tip, fraction=span_fraction)
        for chord_index in range(chord_steps + 1):
            chord_fraction = chord_index / chord_steps
            if chord_fraction <= edge:
                yield _between(start=lead, end=trail, fraction=chord_fraction), chord_fraction, edge


def _spread_wing(canvas: Canvas, *, yaw: float, pose: Pose, side: int, center: Point) -> None:
    """A spread wing in 3D: a sheet from the shoulder to the tip with a sawtooth trailing edge."""
    for world, chord_fraction, edge in _spread_wing_samples(yaw=yaw, pose=pose, side=side):
        view_x, view_y, _ = world_to_view(vector=world)
        # feathers hang in screen space so an edge-on wing keeps a width
        view_y -= chord_fraction * pose.wing_chord * 0.62
        cell = to_cell(x=center[0] + view_x, y=center[1] - view_y)
        glyph = _spread_wing_band(chord_fraction=chord_fraction, edge=edge)
        canvas.paint(x=cell[0], y=cell[1], glyph=glyph)


def _side_wing_level(*, chord_fraction: float, near: bool) -> int:
    """Return a side wing's ramp level across its chord (one darker on the far wing).

    Returns:
        The index into ``WING``.

    """
    if chord_fraction < SIDE_WING_LEADING_BAND:
        level = 3
    elif chord_fraction < WING_MIDDLE_BAND:
        level = 2
    elif chord_fraction < WING_TRAILING_BAND:
        level = 1
    else:
        level = 0
    if not near:
        level = max(0, level - 1)
    return level


class SideWing(BaseModel):
    """A side-view wing in screen space: its root, axis along the span, and chord direction."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    near: bool  # the wing on the viewer's side (the far one is higher, shorter and darker)
    span: float
    chord: float
    axis: Point
    perpendicular: Point
    root: Point


def _side_wing_shape(*, yaw: float, pose: Pose, side: int, center: Point) -> SideWing:
    """Return where a side-view wing sits and which way it points.

    Returns:
        The wing.

    """
    sine = math.sin(math.radians(yaw))
    back = -1.0 if sine > 0 else 1.0  # screen x direction away from where the owl faces
    near = -sine * side > 0.0 or abs(sine) < HEAD_ON_VIEW
    angle = math.radians(pose.wing_angle + (0.0 if near else 18.0))
    bias_x, bias_y = back * (math.cos(angle) + 0.4), -math.sin(angle)
    length = math.hypot(bias_x, bias_y)
    axis = (bias_x / length, bias_y / length)
    perpendicular = (axis[1], -axis[0])
    if perpendicular[0] * back + perpendicular[1] * 0.3 < 0.0:
        perpendicular = (-perpendicular[0], -perpendicular[1])
    return SideWing(
        near=near,
        span=pose.wing_span * 1.15 * (1.0 if near else 0.82),
        chord=pose.wing_chord * (1.0 if near else 0.85),
        axis=axis,
        perpendicular=perpendicular,
        root=(
            center[0] + back * 1.5 + (0.0 if near else back * 0.5),
            center[1] - 2.4 - (0.0 if near else 1.5),
        ),
    )


def _side_wing_samples(*, wing: SideWing) -> Iterator[tuple[float, float, float, float]]:
    """Yield the screen points of a side-view wing, up to its sawtooth trailing edge.

    Yields:
        (screen x, screen y, fraction across the chord, the edge's fraction there).

    """
    steps_along = max(12, int(wing.span * 4))
    steps_across = max(8, int(wing.chord * 4))
    for along_index in range(steps_along + 1):
        span_fraction = along_index / steps_along
        edge = (
            0.6 + 0.4 * ((span_fraction * WING_FEATHERS) % 1.0)
            if span_fraction < SIDE_WING_SAWTOOTH_END
            else 0.45
        )
        width = wing.chord * (1.0 - 0.4 * span_fraction)
        for across_index in range(steps_across + 1):
            chord_fraction = across_index / steps_across
            if chord_fraction > edge:
                continue
            x = (
                wing.root[0]
                + wing.axis[0] * wing.span * span_fraction
                + wing.perpendicular[0] * width * (chord_fraction - 0.25)
            )
            y = (
                wing.root[1]
                + wing.axis[1] * wing.span * span_fraction
                + wing.perpendicular[1] * width * (chord_fraction - 0.25)
            )
            yield x, y, chord_fraction, edge


def _side_wing(canvas: Canvas, *, yaw: float, pose: Pose, side: int, center: Point) -> None:
    """A wing seen from the side: it pivots at the shoulder in the screen plane, like a lever.

    Used for the east-ish and west-ish views, where a true 3D wing would collapse into a thin
    line. Wing angle 90 points straight up, 0 straight back, negative down and back. The wing on
    the far side is drawn a little higher, shorter and darker, so the pair reads as two wings.
    """
    wing = _side_wing_shape(yaw=yaw, pose=pose, side=side, center=center)
    for x, y, chord_fraction, edge in _side_wing_samples(wing=wing):
        glyph = WING[_side_wing_level(chord_fraction=chord_fraction, near=wing.near)]
        if chord_fraction > edge - WING_TIP_DEPTH and chord_fraction > WING_TIP_FROM:
            glyph = '5' if wing.near else '3'
        cell = to_cell(x=x, y=y)
        canvas.paint(x=cell[0], y=cell[1], glyph=glyph)


def _wing(canvas: Canvas, *, yaw: float, pose: Pose, side: int, center: Point) -> None:
    """Draw one spread wing: in the screen plane from the side, in 3D otherwise."""
    if abs(math.sin(math.radians(yaw))) > SIDE_VIEW:
        _side_wing(canvas, yaw=yaw, pose=pose, side=side, center=center)
    else:
        _spread_wing(canvas, yaw=yaw, pose=pose, side=side, center=center)


def draw_wings(canvas: Canvas, *, yaw: float, pose: Pose, center: Point, in_front: bool) -> None:
    """Spread wings that sit in front of the body (``in_front``) or behind it.

    Draw the wings behind before ``draw_body`` and those in front after it.
    """
    if pose.wings != 'spread':
        return
    radians = math.radians(yaw)
    for side in (-1, 1):
        depth = -math.sin(radians) * side
        if (depth > WING_IN_FRONT_DEPTH) == in_front:
            _wing(canvas, yaw=yaw, pose=pose, side=side, center=center)


# The head's top is flatter than its bottom: these exponents shape the squarish ellipse, and the
# normal keeps at least this much depth so the flat parts still shade
HEAD_SIDE_EXPONENT: Final = 2.5
HEAD_TOP_EXPONENT: Final = 3.4
HEAD_MINIMUM_DEPTH: Final = 0.05


def head_pixels(
    *, center: Point, radius_x: float, radius_y: float
) -> Iterator[tuple[int, int, Vector]]:
    """Yield (x, y, view normal) for a broad flat-topped head: a squarish ellipse, flat above.

    Yields:
        Each pixel and its normal.

    """
    center_x, center_y = center
    for y in range(math.floor(center_y - radius_y), math.ceil(center_y + radius_y) + 1):
        for x in range(math.floor(center_x - radius_x), math.ceil(center_x + radius_x) + 1):
            across = (x + 0.5 - center_x) / radius_x
            upward = (center_y - (y + 0.5)) / radius_y
            shape = abs(across) ** HEAD_SIDE_EXPONENT + (
                abs(upward) ** HEAD_TOP_EXPONENT if upward > 0 else upward * upward
            )
            if shape <= 1.0:
                flat = max(HEAD_MINIMUM_DEPTH, 1.0 - across * across - upward * upward)
                length = math.sqrt(across * across + upward * upward + flat)
                yield x, y, (across / length, upward / length, math.sqrt(flat) / length)


class Head(BaseModel):
    """Where the head is drawn: its yaw (turned toward the viewer) and its center on screen."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    yaw: float
    center: Point


def _project_on_head(*, head: Head, direction: Vector) -> Vector:
    """Return where a direction from the head's center meets its surface, on screen.

    Returns:
        (screen x, screen y, depth toward the viewer).

    """
    return project(
        point=direction, center=head.center, radius_x=HEAD_RADII[0], radius_y=HEAD_RADII[1]
    )


# A side view turns the head this many degrees back toward the viewer
HEAD_TURN_TOWARD_VIEWER: Final = 28.0
# The amber crown above this elevation, and the nape facing away more than this
CROWN_BOTTOM: Final = 52.0
NAPE_FACING: Final = -0.2
# The cream face: facing the viewer more than this, below this elevation
FACE_FACING: Final = 0.3
FACE_TOP: Final = 46.0
HEAD_FLECK_PERIOD: Final = 9
# Superellipse distances: inside the first is socket, inside the second is the brown eye ring
SOCKET_EDGE: Final = 1.0
EYE_RING_EDGE: Final = 1.8
EYE_RING_LIT: Final = 0.3
# The nape spots: either side of the back of the head (degrees), at this elevation; seen this
# far toward the viewer they show, and squeezed to one pixel wide below the second
NAPE_SPOT_AZIMUTH: Final = 24.0
NAPE_SPOT_ELEVATION: Final = 6.0
NAPE_SPOT_VISIBLE: Final = 0.25
NAPE_SPOT_SQUEEZED: Final = 0.55
NAPE_SPOT: Final = ['.ooo.', 'oGGGo', 'oGGGo', '.ooo.']
NAPE_SPOT_NARROW: Final = ['o', 'G', 'G', 'o']
# An eye this far toward the viewer (or less) is not drawn
EYE_VISIBLE: Final = 0.3
# Above any row: the lid limit of an open eye
NO_LID: Final = -99
# White brows overdraw only these feather glyphs
BROW_OVER: Final = frozenset('2345')
# The beak shows from this depth; facing the viewer from the second; a longer wedge below the third
BEAK_VISIBLE: Final = 0.15
BEAK_FACING: Final = 0.7
BEAK_PROFILE: Final = 0.45


def _head_feather_glyph(
    *, normal: Vector, facing_amount: float, elevation: float, fleck: int
) -> str:
    """Return the head's feather glyph: flecked amber crown and nape, cream face, butter sides.

    Returns:
        The glyph.

    """
    flecked = fleck % HEAD_FLECK_PERIOD == 0
    if elevation > CROWN_BOTTOM or facing_amount < NAPE_FACING:
        return '4' if flecked else shade(ramp=AMBER, normal_view=normal)  # amber crown and nape
    if facing_amount > FACE_FACING and elevation < FACE_TOP:
        return shade(ramp=CREAM, normal_view=normal)  # the cream face
    return '3' if flecked else shade(ramp=BUTTER, normal_view=normal)


def _socket_glyph(
    *, glyph: str, normal: Vector, angles: tuple[float, float], head: Head, eye_elevation: float
) -> tuple[str, list[int]]:
    """Return a head pixel's glyph where an eye socket or its brown ring covers it.

    Returns:
        (glyph, indices of the sockets the pixel belongs to).

    """
    azimuth, elevation = angles
    sockets: list[int] = []
    for index, side in enumerate((-1, 1)):
        offset_azimuth = angle_difference(
            angle=azimuth, reference=head.yaw + side * EYE_AZIMUTH
        ) * math.cos(math.radians(elevation))
        offset_elevation = elevation - eye_elevation
        distance = (
            abs(offset_azimuth / EYE_HALF_WIDTH) ** 3 + abs(offset_elevation / EYE_HALF_HEIGHT) ** 3
        )
        if distance <= SOCKET_EDGE:
            glyph = '7'
            sockets.append(index)
        elif distance <= EYE_RING_EDGE:
            glyph = '8' if dot(normal, LIGHT) > EYE_RING_LIT else '7'
    return glyph, sockets


def _draw_head_surface(canvas: Canvas, *, head: Head, pose: Pose) -> list[set[Cell]]:
    """Paint the head's feathers and eye rings; return each eye socket's pixels.

    Returns:
        The left and right sockets' pixels.

    """
    origin_x, origin_y = round(head.center[0]), round(head.center[1])
    eye_elevation = EYE_ELEVATION + pose.head_nod
    sockets: list[set[Cell]] = [set(), set()]
    for x, y, normal in head_pixels(
        center=head.center, radius_x=HEAD_RADII[0], radius_y=HEAD_RADII[1]
    ):
        azimuth, elevation = surface_angles(world=view_to_world(vector=normal))
        relative = angle_difference(angle=azimuth, reference=head.yaw)
        facing_amount = math.cos(math.radians(relative)) * math.cos(math.radians(elevation))
        glyph = _head_feather_glyph(
            normal=normal,
            facing_amount=facing_amount,
            elevation=elevation,
            fleck=(x - origin_x) * 7 + (y - origin_y) * 4,
        )
        if facing_amount > 0.0:
            glyph, socket_indices = _socket_glyph(
                glyph=glyph,
                normal=normal,
                angles=(azimuth, elevation),
                head=head,
                eye_elevation=eye_elevation,
            )
            for index in socket_indices:
                sockets[index].add((x, y))
        canvas.paint(x=x, y=y, glyph=glyph)
    return sockets


def _draw_nape_spots(canvas: Canvas, *, head: Head) -> None:
    """The nape spots: a false face on the back of the head, seen from behind."""
    for side in (-1, 1):
        direction = direction_vector(
            azimuth_degrees=head.yaw + 180.0 + side * NAPE_SPOT_AZIMUTH,
            elevation_degrees=NAPE_SPOT_ELEVATION,
        )
        spot_x, spot_y, depth = _project_on_head(head=head, direction=direction)
        if depth > NAPE_SPOT_VISIBLE:
            cell_x, cell_y = to_cell(x=spot_x, y=spot_y)
            squeeze = depth < NAPE_SPOT_SQUEEZED
            pattern = NAPE_SPOT_NARROW if squeeze else NAPE_SPOT
            canvas.bitmap(rows=pattern, x=cell_x - (0 if squeeze else 2), y=cell_y - 1)


def _close_lid(canvas: Canvas, *, socket: set[Cell], name: str, lid: float) -> set[Cell]:
    """Fill a socket with face feathers where the lid covers it; return the open pixels.

    Closed or arched eyes fill the whole socket; a lowered lid gets a dark edge.

    Returns:
        The socket's pixels below the lid.

    """
    socket_rows = [y for _, y in socket]
    top, bottom = min(socket_rows), max(socket_rows)
    lid_limit = top + (bottom - top + 1) * lid if lid > 0.0 else NO_LID
    open_cells = {cell for cell in socket if cell[1] >= lid_limit}
    if name in FACE_BACKGROUND:
        for x, y in socket:
            canvas.paint(x=x, y=y, glyph='4')
    for x, y in socket:
        if y < lid_limit:
            canvas.paint(x=x, y=y, glyph='4')
    if lid > 0.0 and lid_limit > top:
        for x, y in socket:
            if y == math.ceil(lid_limit):
                canvas.paint(x=x, y=y, glyph='1')
    return open_cells


def _draw_eye_shape(
    canvas: Canvas, *, rows: list[str], center_screen: Vector, open_cells: set[Cell]
) -> None:
    """Stamp an eye shape in a socket, narrower as the socket turns away."""
    depth = center_screen[2]
    width = max(1, min(EYE_SHAPE_WIDTH, round(EYE_SHAPE_WIDTH * depth * 1.1)))
    columns = EYE_SHAPE_COLUMNS[width]
    squashed = [''.join(row[column] for column in columns) for row in rows]
    left = round(center_screen[0] - width / 2.0)
    top_row = round(center_screen[1] - EYE_SHAPE_HALF_HEIGHT)
    canvas.bitmap(rows=squashed, x=left, y=top_row, clip=open_cells)


def _eye_centers(*, head: Head, pose: Pose) -> list[Vector]:
    """Return each eye's center on screen with its depth (left, right).

    Returns:
        (screen x, screen y, depth) for each eye.

    """
    eye_elevation = EYE_ELEVATION + pose.head_nod
    return [
        _project_on_head(
            head=head,
            direction=direction_vector(
                azimuth_degrees=head.yaw + side * EYE_AZIMUTH, elevation_degrees=eye_elevation
            ),
        )
        for side in (-1, 1)
    ]


def _draw_eyes(
    canvas: Canvas,
    *,
    head: Head,
    pose: Pose,
    sockets: list[set[Cell]],
    eye_glyphs: Mapping[str, list[str]],
) -> None:
    """Eyes: the lid, then the shape of the mood clipped to what the lid leaves open."""
    centers = _eye_centers(head=head, pose=pose)
    for index, name in enumerate((pose.eye_left, pose.eye_right)):
        center_screen = centers[index]
        socket = sockets[index]
        if not socket or center_screen[2] < EYE_VISIBLE:
            continue
        open_cells = _close_lid(canvas, socket=socket, name=name, lid=pose.eye_lid)
        if name in eye_glyphs:
            _draw_eye_shape(
                canvas, rows=eye_glyphs[name], center_screen=center_screen, open_cells=open_cells
            )


def _draw_brows(canvas: Canvas, *, head: Head, pose: Pose, sockets: list[set[Cell]]) -> None:
    """White brow stripes above each eye, raised and tilted by the pose."""
    centers = _eye_centers(head=head, pose=pose)
    for index, side in enumerate((-1, 1)):
        socket = sockets[index]
        if not socket or centers[index][2] < EYE_VISIBLE:
            continue
        columns = [x for x, _ in socket]
        low, high = min(columns), max(columns)
        top = min(y for _, y in socket)
        for x in range(low - 1, high + 2):
            inner = (
                ((x - low) / max(1, high - low)) if side < 0 else ((high - x) / max(1, high - low))
            )
            row = top - 2 - pose.brow_raise + round(pose.brow_tilt * max(0.0, min(1.0, inner)))
            if canvas.get(x=x, y=row) in BROW_OVER:
                canvas.paint(x=x, y=row, glyph='G')


def _draw_beak(canvas: Canvas, *, head: Head, pose: Pose) -> None:
    """A small hooked beak facing the viewer, a wedge in three-quarter and profile; the gape."""
    beak_direction = direction_vector(
        azimuth_degrees=head.yaw, elevation_degrees=-14.0 + pose.head_nod
    )
    base_x, base_y, depth = _project_on_head(head=head, direction=beak_direction)
    if depth <= BEAK_VISIBLE:
        return
    cell_x, cell_y = to_cell(x=base_x, y=base_y)
    if depth > BEAK_FACING:  # facing the viewer: a small hooked beak
        canvas.paint(x=cell_x, y=cell_y - 1, glyph='B')
        canvas.paint(x=cell_x - 1, y=cell_y - 1, glyph='B')
        canvas.paint(x=cell_x, y=cell_y, glyph='B')
        canvas.paint(x=cell_x - 1, y=cell_y, glyph='B')
        canvas.paint(x=cell_x, y=cell_y + 1, glyph='t')
        canvas.paint(x=cell_x - 1, y=cell_y + 1, glyph='t')
    else:  # three-quarter or profile: a little wedge pointing outward
        outward = 1 if base_x >= head.center[0] else -1
        canvas.paint(x=cell_x, y=cell_y, glyph='B')
        canvas.paint(x=cell_x + outward, y=cell_y, glyph='B')
        canvas.paint(x=cell_x, y=cell_y + 1, glyph='t')
        if depth < BEAK_PROFILE:
            canvas.paint(x=cell_x + outward * 2, y=cell_y + 1, glyph='t')
    for gap in range(pose.beak_open):  # the gape: dark mouth, an orange tongue at the bottom
        glyph = 'R' if gap == pose.beak_open - 1 and gap > 0 else 'S'
        canvas.paint(x=cell_x, y=cell_y + 2 + gap, glyph=glyph)
        canvas.paint(x=cell_x - 1, y=cell_y + 2 + gap, glyph=glyph)


def draw_head(
    canvas: Canvas, *, yaw: float, pose: Pose, center: Point, eye_glyphs: Mapping[str, list[str]]
) -> None:
    """Head: cream face, amber crown with flecks, big round eyes, white brows, beak, nape spots."""
    # The head turns toward the viewer so side views still show a cheek and an eye.
    head = Head(
        yaw=yaw + pose.head_turn - HEAD_TURN_TOWARD_VIEWER * math.sin(math.radians(yaw)),
        center=center,
    )
    sockets = _draw_head_surface(canvas, head=head, pose=pose)
    _draw_nape_spots(canvas, head=head)
    _draw_eyes(canvas, head=head, pose=pose, sockets=sockets, eye_glyphs=eye_glyphs)
    _draw_brows(canvas, head=head, pose=pose, sockets=sockets)
    _draw_beak(canvas, head=head, pose=pose)


# Facing this far away from the viewer (cos yaw below it), the tail is drawn over the body
FACING_AWAY: Final = -0.2


def draw_owl(
    direction: str,
    pose: Pose | None = None,
    *,
    finalize: bool = True,
    eye_glyphs: Mapping[str, list[str]] = EYE_GLYPHS,
) -> Canvas:
    """Draw the whole owl facing `direction` ('s', 'se', ..., 'sw').

    With finalize=False the outline, halo and shadow are skipped so a module can add props first;
    then call finalize_canvas(canvas, pose). ``eye_glyphs`` holds the eye shapes the pose's eyes
    may name (a module adds its own to ``EYE_GLYPHS``).

    Returns:
        The canvas.

    """
    pose = pose or Pose()
    yaw = YAW[direction]
    canvas = Canvas()
    body = (BODY_CENTER[0] + pose.body_offset_x, BODY_CENTER[1] + pose.body_offset_y)
    head = (
        HEAD_CENTER[0] + pose.body_offset_x + pose.head_offset_x,
        HEAD_CENTER[1] + pose.body_offset_y + pose.head_offset_y,
    )
    facing_away = math.cos(math.radians(yaw)) < FACING_AWAY
    draw_wings(canvas, yaw=yaw, pose=pose, center=body, in_front=False)
    if not facing_away:
        draw_tail(canvas, yaw=yaw, pose=pose, center=body)
    if pose.feet:
        draw_feet(
            canvas, yaw=yaw, pose=pose, center_x=body[0], bottom=round(body[1] + BODY_RADII[1])
        )
    draw_body(canvas, yaw=yaw, pose=pose, center=body)
    if facing_away:
        draw_tail(canvas, yaw=yaw, pose=pose, center=body)
    draw_head(canvas, yaw=yaw, pose=pose, center=head, eye_glyphs=eye_glyphs)
    draw_wings(canvas, yaw=yaw, pose=pose, center=body, in_front=True)
    if finalize:
        finalize_canvas(canvas, pose)
    return canvas


def finalize_canvas(canvas: Canvas, pose: Pose | None = None) -> None:
    """Outline, halo and ground shadow. Call once, after any props have been drawn."""
    pose = pose or Pose()
    canvas.outline()
    canvas.halo(strength=pose.glow)
    draw_shadow(canvas, center_x=SHADOW_CENTER_X + pose.shadow_offset_x, scale=pose.shadow)


def owl_rows(direction: str, pose: Pose | None = None) -> list[str]:
    """Convenience: the finished frame as 32 strings.

    Returns:
        The rows.

    """
    return draw_owl(direction, pose).rows()
