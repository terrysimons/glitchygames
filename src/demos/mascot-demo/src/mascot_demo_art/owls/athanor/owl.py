"""Athanor: palette and drawing API for the 32x32 glyph-grid owl.

Design: a squat, wide furnace owl (the alchemist's slow-burning athanor). Soot-dark feathers
with scalloped texture, two riveted iron bands around the body, and an ember belly glowing
behind an iron grate (the grate's pilot light is the Lucid cyan). The eyes are round furnace
peepholes in iron rims with glowing ember irises. Two stubby soot ear tufts with ember tips, a
wisp of smoke that rises from the crown, iron-blue wings with ember-tipped feathers, brass beak
and feet, and a broad ash-fan tail whose tips glow. From behind: an iron ash door with a glowing
slit on the lower back, ember eyespots on the nape, the fan tail.

Everything is a function of a yaw angle. The body and head are shaded ellipsoids lit from the
upper left, and every part (peepholes, grate, ash door, wings, beak, tufts) is placed on the
sphere by angle, so the eight directions come from one code path and cannot drift apart. The
structure follows Hertz's and Nixie's owl.py (same sheet format and pose model); the drawing is
Athanor's own.

Conventions: x grows right, y grows down, a frame is a list of 32 strings of 32 glyphs.
"""

from __future__ import annotations

import math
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

# glyph: (red, green, blue, alpha). Soot, iron and ember, with one Lucid-cyan pilot light.
PALETTE: Final[Mapping[str, tuple[int, int, int, int]]] = MappingProxyType({
    '@': (255, 0, 255, 255),  # transparency key
    'o': (10, 6, 8, 255),  # outline
    # soot feather ramp, dark to light (warm charcoal)
    '1': (22, 18, 20, 255),
    '2': (38, 31, 33, 255),
    '3': (58, 48, 48, 255),
    '4': (84, 70, 64, 255),
    '5': (120, 102, 90, 255),
    # peephole socket and iron (rims, bands, grate): dark, mid, lit
    '6': (6, 2, 2, 255),
    '7': (44, 48, 62, 255),
    '8': (86, 92, 110, 255),
    '9': (138, 146, 166, 255),
    # ember ramp for the belly, dark to light
    'a': (140, 30, 12, 255),
    'b': (222, 72, 16, 255),
    'e': (255, 150, 30, 255),
    'f': (255, 222, 104, 255),
    # wing ramp (iron blue-gray, so wings separate from the soot body)
    'k': (40, 44, 58, 255),
    'K': (66, 72, 94, 255),
    'n': (100, 108, 134, 255),
    'N': (142, 152, 180, 255),
    # small highlights
    'g': (184, 182, 192, 255),  # pale gray (specular fringe)
    'G': (248, 246, 240, 255),  # specular
    'h': (214, 104, 44, 255),  # ember rim light on lower edges
    'Z': (216, 206, 176, 255),  # rivet
    # ember eyes: orange, hot, white-hot; deep red and dark red
    'O': (255, 132, 22, 255),
    'P': (255, 208, 84, 255),
    'Q': (255, 246, 204, 255),
    'R': (150, 36, 12, 255),
    'S': (72, 14, 10, 255),
    'H': (255, 120, 30, 60),  # halo near
    'I': (255, 120, 30, 28),  # halo far
    # Lucid cyan (the pilot light)
    'c': (79, 227, 255, 255),
    'C': (214, 252, 255, 255),
    'd': (24, 110, 140, 255),
    # brass beak and feet
    'B': (224, 170, 66, 255),
    't': (138, 92, 30, 255),
    # smoke
    'j': (140, 134, 144, 220),
    'J': (196, 190, 198, 150),
    # ground shadow
    'z': (0, 0, 0, 96),
    'x': (0, 0, 0, 48),
})
# Soft glyphs are not part of the silhouette: no outline is drawn around them.
SOFT_GLYPHS: Final = frozenset('HIzxjJ')

EYE_HALF_WIDTH: Final = 16.0  # degrees of azimuth
EYE_HALF_HEIGHT: Final = 25.0  # degrees of elevation
FEATHER: Final = '12345'
IRON: Final = '789'
BELLY: Final = 'abef'
WING: Final = 'kKnN'

# Eight glyphs are reserved for each module's palette extension.
MODULE_GLYPHS: Final = MappingProxyType({
    'locomotion': 'ADEFilwY',
    'emotes_a': 'LmMpqrsT',
    'emotes_b': 'uUvVWxXy',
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
# Facing this far away from the viewer (cos yaw below it), the tail is drawn over the body
FACING_AWAY: Final = -0.2


# --------------------------------------------------------------------------------------
# Canvas
# --------------------------------------------------------------------------------------
class Canvas:
    """A 32x32 grid of glyphs. Out-of-range writes are dropped (and recorded while measured).

    Its glyphs are a ``canvas_bounds.GlyphGrid``, which makes every bounds check: the frame,
    unless the triage tool's measurement grows the canvas past it on every side (frame
    coordinates stay as they are).
    """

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
        """Return the canvas as 32 strings of 32 glyphs (more while a measurement grows it).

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
            if self.get(x=x, y=y) != KEY and self.get(x=x, y=y) not in SOFT_GLYPHS
        }
        for x, y in self.grid.cells():
            if self.get(x=x, y=y) == KEY and any(
                (x + step_x, y + step_y) in solid for step_x, step_y in NEIGHBOR_STEPS
            ):
                self.grid.set(x=x, y=y, glyph=glyph)

    def halo(self, *, strength: float, near: str = 'H', far: str = 'I') -> None:
        """Soft glow rings around the outline. strength 0..1: 0 none, 0.5 near ring, 1 both."""
        if strength <= HALO_THRESHOLD:
            return
        outline_cells = [(x, y) for x, y in self.grid.cells() if self.get(x=x, y=y) == OUTLINE]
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
# Eye shapes drawn in the peepholes (3 wide, 5 tall, centered): 'O' ember, 'P' hot, 'Q' white-hot.
# --------------------------------------------------------------------------------------
_OWN_EYE_GLYPHS: Final[Mapping[str, list[str]]] = {
    # the idle eye: a glowing round coal
    'open': ['.O.', 'OPO', 'PQP', 'OPO', '.O.'],
    'dot': ['...', '...', '.Q.', '...', '...'],
    'bar': ['...', '...', 'OPO', '...', '...'],
    'line': ['...', '...', '...', 'OOO', '...'],
    'half': ['...', '...', 'OPO', 'PQP', '.O.'],
    'low': ['...', '...', '...', 'OPO', '.O.'],
    'wide': ['OPO', 'PQP', 'QQQ', 'PQP', 'OPO'],
    '1': ['.PO', '.O.', '.O.', '.O.', '.PO'],
    '8': ['OPO', 'O.O', 'OPO', 'O.O', 'OPO'],
    '7': ['OPO', '..O', '.O.', '.O.', '.O.'],
    '3': ['OPO', '..O', 'OPO', '..O', 'OPO'],
    'plus': ['...', '.O.', 'OQO', '.O.', '...'],
    'x': ['O.O', '.P.', '.Q.', '.P.', 'O.O'],
    'caret': ['...', '.P.', 'O.O', '...', '...'],
    'arc_up': ['...', '.O.', 'P.P', '...', '...'],
    'arc_down': ['...', '...', 'P.P', '.O.', '...'],
    'bang': ['.O.', '.O.', '.P.', '...', '.Q.'],
    'question': ['OPO', '..O', '.O.', '...', '.Q.'],
    'spiral': ['OOO', 'O.O', 'OQ.', 'O..', 'OOO'],
    'star': ['.P.', 'OQO', '.P.', '...', '...'],
    'z': ['OOO', '.O.', 'O..', '...', '...'],
    'heart': ['...', 'O.O', 'PQP', '.O.', '...'],
}

# The shared Pose names the owl uses for what Hertz drew as waveforms: for Athanor they are
# coal shapes.
EYE_GLYPHS: Final[Mapping[str, list[str]]] = {
    **_OWN_EYE_GLYPHS,
    'sine': _OWN_EYE_GLYPHS['open'],
    'sine_fast': _OWN_EYE_GLYPHS['open'],
    'sine_slow': _OWN_EYE_GLYPHS['half'],
    'sine_low': _OWN_EYE_GLYPHS['low'],
    'square': _OWN_EYE_GLYPHS['open'],
    'square_fast': _OWN_EYE_GLYPHS['wide'],
    'spike': _OWN_EYE_GLYPHS['wide'],
    'spike_fast': _OWN_EYE_GLYPHS['wide'],
    'blip': _OWN_EYE_GLYPHS['open'],
    'flat': _OWN_EYE_GLYPHS['line'],
}
# An eye shape's size on the screen, and the columns kept when the screen is narrower
EYE_SHAPE_WIDTH: Final = 3
EYE_SHAPE_HALF_HEIGHT: Final = 2.5
EYE_SHAPE_COLUMNS: Final[Mapping[int, list[int]]] = {3: [0, 1, 2], 2: [0, 2], 1: [1]}


class Pose(BaseModel):
    """Everything a frame may vary. All defaults give the neutral standing owl."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    body_offset_x: int = 0
    body_offset_y: int = 0
    breath: float = 0.0  # 0..1, fattens the body slightly
    head_offset_x: int = 0  # head offset from its neutral spot over the body
    head_offset_y: int = 0
    head_turn: float = 0.0  # degrees the head turns away from the body yaw
    head_nod: float = 0.0  # degrees of pitch added to peephole/beak elevation
    eye_left: str = 'open'  # an EYE_GLYPHS name, or '' for a dark peephole
    eye_right: str = 'open'
    eye_phase: float = 0.0  # unused by coal eyes; kept so the pose model matches the family
    eye_lid: float = 0.0  # 0 open .. 1 closed (lid comes down from the top)
    eye_look_azimuth: float = 0.0  # degrees the eyes glance
    eye_look_elevation: float = 0.0
    beak_open: int = 0  # pixels of lower beak shown
    wings: str = 'folded'  # 'folded', 'spread' or 'none'
    wing_angle: float = 20.0  # spread wings: degrees above horizontal (negative = down)
    wing_span: float = 8.0  # spread wings: length in pixels
    wing_chord: float = 7.0
    wing_sweep: float = -1.5  # tip offset along the facing direction (pixels; negative trails)
    left_foot_lift: int = 0
    right_foot_lift: int = 0
    left_foot_step: float = 0.0  # foot offset along the facing direction (pixels)
    right_foot_step: float = 0.0
    feet: bool = True
    shadow: float = 1.0  # 0 none .. 1 full; smaller shadows read as height
    shadow_offset_x: int = 0
    glow: float = 0.6  # outer halo strength 0..1
    gem: float = 0.7  # ember brightness 0..1 (belly, pilot light)
    tuft_lift: float = 0.0  # ear tufts: pixels added to their height (negative lowers)
    tail_phase: float = 0.0  # the ember flicker and tail fan sway use this (0..1)
    tail_lift: float = 0.0  # tail pixels raised at the tip
    smoke: float = -1.0  # smoke wisp phase 0..1, negative for none
    smoke_size: int = 1  # 1 thin wisp, 2 big puffs


# --------------------------------------------------------------------------------------
# Parts
# --------------------------------------------------------------------------------------
BODY_CENTER: Final = (16.0, 21.6)
BODY_RADII: Final = (8.6, 5.6)
HEAD_CENTER: Final = (16.0, 13.4)
HEAD_RADII: Final = (9.0, 6.4)
EYE_AZIMUTH: Final = 36.0
SHADOW_CENTER_X: Final = 16.0
SHADOW_CENTER_Y: Final = 30.8
# Shadow pixels whose ellipsoid normal points this much toward the viewer are the darker ring
SHADOW_CORE: Final = 0.55
# A view this much sideways or less shows the feet from the front or back: a second toe
FRONT_FOOT_VIEW: Final = 0.4


def scale_cell(*, x: int, y: int, origin: Cell, period: int = 4) -> bool:
    """True on the dark gaps of the scalloped soot-feather texture (staggered rows of scales).

    Returns:
        Whether the pixel is on a gap.

    """
    origin_x, origin_y = origin
    row = y - origin_y
    return row % 2 == 0 and (x - origin_x + 2 * ((row // 2) % 2)) % period == 0


def draw_shadow(canvas: Canvas, *, center_x: float, scale: float = 1.0) -> None:
    """Soft two-ring ground shadow in the last rows. Paints empty pixels only."""
    if scale <= HALO_THRESHOLD:
        return
    for x, y, normal in ellipsoid_pixels(
        center=(center_x, SHADOW_CENTER_Y), radius_x=8.5 * scale, radius_y=1.9 * scale
    ):
        canvas.paint(x=x, y=y, glyph='z' if normal[2] > SHADOW_CORE else 'x', only_empty=True)


def draw_feet(canvas: Canvas, *, yaw: float, pose: Pose, center_x: float, bottom: int = 27) -> None:
    """Two short brass feet. Toes point where the owl faces. Draw before the body."""
    facing = direction_vector(azimuth_degrees=yaw, elevation_degrees=0)
    lateral = (math.cos(math.radians(yaw)), 0.0, -math.sin(math.radians(yaw)))
    for side, lift, step in (
        (-1, pose.left_foot_lift, pose.left_foot_step),
        (1, pose.right_foot_lift, pose.right_foot_step),
    ):
        foot_x = center_x + lateral[0] * 3.4 * side + facing[0] * step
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


# The five tail feathers: (fan angle in degrees, length as a fraction of the tail's reach)
TAIL_FEATHERS: Final = ((-48.0, 0.7), (-24.0, 0.85), (0.0, 1.0), (24.0, 0.85), (48.0, 0.7))
# Seen this far head-on (or more), the fan is foreshortened; this far sideways it is narrower
FRONT_TAIL_VIEW: Final = 0.5
SIDE_TAIL_VIEW: Final = 0.5
FRONT_TAIL_SHORTENING: Final = 0.75
SIDE_TAIL_NARROWING: Final = 0.8
# Tail feathers: their color changes this far along, then the ember, then the glowing tip
TAIL_LIGHTER_FROM: Final = 0.6
TAIL_EMBER_FROM: Final = 0.7
TAIL_TIP_FROM: Final = 0.85
# Gem brightness from which the tip is hot, and from which the ember band is lit
TAIL_TIP_HOT: Final = 0.55
TAIL_EMBER_HOT: Final = 0.3


class TailFan(BaseModel):
    """The tail's fan: where it starts, how far it reaches and which way it points."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    base: Point
    reach: float
    side_view: float
    front_view: float
    away: bool
    sway: float
    base_angle: float  # the direction the fan's middle runs, on screen


def _tail_fan(*, yaw: float, pose: Pose, center: Point) -> TailFan:
    """Return the tail's fan for a yaw: trailing away from the facing direction.

    Returns:
        The fan.

    """
    facing = direction_vector(azimuth_degrees=yaw, elevation_degrees=0)
    side_view = abs(facing[0])
    front_view = 1.0 - side_view
    away = math.cos(math.radians(yaw)) < FACING_AWAY
    back_x = -facing[0] * 0.95
    down_y = 0.55 + 0.45 * front_view
    if away:
        down_y, back_x = 1.0, 0.0
    return TailFan(
        base=(
            center[0] - facing[0] * (6.0 * side_view),
            center[1] + (4.4 if away else 3.0) + 0.5 * side_view,
        ),
        reach=(4.5 if away else 5.0) + 1.5 * side_view,
        side_view=side_view,
        front_view=front_view,
        away=away,
        sway=math.sin(2.0 * math.pi * pose.tail_phase),
        base_angle=math.atan2(down_y, back_x),
    )


def _tail_feather_samples(
    *, fan: TailFan, pose: Pose, angle: float, length: float
) -> Iterator[tuple[Cell, float]]:
    """Yield each pixel along a tail feather with how far along it is (0..1).

    Yields:
        (pixel, fraction along), a pixel once per step (it may repeat).

    """
    fanned = math.radians(angle * (0.55 + 0.45 * fan.front_view) + fan.sway * 6.0) * (
        1.0 if fan.side_view < SIDE_TAIL_VIEW else SIDE_TAIL_NARROWING
    )
    direction_x = math.cos(fan.base_angle + fanned)
    direction_y = math.sin(fan.base_angle + fanned)
    steps = int(length * 2)
    for step in range(steps + 1):
        along = step / steps
        x = fan.base[0] + direction_x * length * along
        y = fan.base[1] + direction_y * length * along - pose.tail_lift * along
        yield to_cell(x=x, y=y), along


def _tail_glyph(*, along: float, gem: float) -> str:
    """Return a tail feather's glyph at a fraction along it (the tips glow like embers).

    Returns:
        The glyph.

    """
    glyph = '3' if along < TAIL_LIGHTER_FROM else '4'
    if along > TAIL_TIP_FROM:
        glyph = 'O' if gem > TAIL_TIP_HOT else 'b'
    elif along > TAIL_EMBER_FROM:
        glyph = 'R' if gem > TAIL_EMBER_HOT else '5'
    return glyph


def draw_tail(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """A broad ash fan of five short feathers whose tips glow like cooling embers.

    Seen from the side the fan trails away from the facing direction; from behind it spreads
    below the body (drawn over it); from the front only the outer tips peek out beside the feet.
    """
    fan = _tail_fan(yaw=yaw, pose=pose, center=center)
    for angle, reach_fraction in TAIL_FEATHERS:
        length = fan.reach * reach_fraction
        if fan.front_view > FRONT_TAIL_VIEW and not fan.away:
            length *= FRONT_TAIL_SHORTENING
        previous: Cell | None = None
        for cell, along in _tail_feather_samples(fan=fan, pose=pose, angle=angle, length=length):
            if cell != previous:
                canvas.paint(x=cell[0], y=cell[1], glyph=_tail_glyph(along=along, gem=pose.gem))
                previous = cell


# One pixel of coal in the grate: a flicker of this many steps, hotter low in the firebox
EMBER_FLICKER_STEPS: Final = 11
EMBER_FLICKER_RATE: Final = 24


def ember_glyph(*, cell: Cell, pose: Pose, heat: float) -> str:
    """One pixel of coal for the grate: hotter low in the firebox, flickering with the frame.

    Returns:
        The glyph.

    """
    x, y = cell
    flicker = (
        (x * 7 + y * 13 + round(pose.tail_phase * EMBER_FLICKER_RATE) * 5) % EMBER_FLICKER_STEPS
    ) / EMBER_FLICKER_STEPS
    value = 0.2 + 0.6 * pose.gem * heat + 0.3 * flicker * pose.gem
    index = min(len(BELLY) - 1, max(0, int(value * len(BELLY))))
    return BELLY[index]


# Folded wings: where they sit on the body (degrees from the facing direction and elevation)
FOLDED_WING_AZIMUTH: Final = 104.0
FOLDED_WING_HALF_WIDTH: Final = 44.0
FOLDED_WING_TOP: Final = 52.0
FOLDED_WING_BOTTOM: Final = -64.0
FOLDED_WING_HEIGHT: Final = 118.0
FOLDED_WING_FEATHER_HEIGHT: Final = 10.0
FOLDED_WING_FEATHER_TOP: Final = 20.0
FOLDED_WING_TIPS: Final = -34.0
FOLDED_WING_BRIGHT_TIPS: Final = -48.0
# The belly's grate and its iron frame: the angles (degrees) they cover around the belly's center
BELLY_COSINE: Final = math.cos(math.radians(37))
BELLY_FRAME_COSINE: Final = math.cos(math.radians(45))
# The ash door on the back, and its iron frame
DOOR_COSINE: Final = math.cos(math.radians(26))
DOOR_FRAME_COSINE: Final = math.cos(math.radians(33))
# Iron bands: the shoulder collar and the hip band, as elevation ranges in degrees
COLLAR_RANGE: Final = (8.0, 19.0)
COLLAR_RIVETS: Final = (11.0, 16.0)
HIP_RANGE: Final = (-60.0, -50.0)
HIP_RIVETS: Final = (-57.0, -53.0)
# Rivets sit every few columns around the body
COLLAR_RIVET_SPACING: Final = 4
HIP_RIVET_SPACING: Final = 4
HIP_RIVET_COLUMN: Final = 2
GRATE_BAR_SPACING: Final = 3
DOOR_RIVET_SPACING: Final = 5
DOOR_RIVET_COLUMN: Final = 1
# The ash door's slit: its half width, its half height, and the hot middle's half height
SLIT_HALF_WIDTH: Final = 1.1
SLIT_HALF_HEIGHT: Final = 3.0
SLIT_HOT_HALF_HEIGHT: Final = 1.0
# The grate: the coals' heat falls from the bottom over this many rows, from this far above center
GRATE_HEAT_TOP: Final = 5.0
GRATE_HEIGHT: Final = 11.0
# Gem brightness from which the door slit glows hotter
DOOR_GLOW: Final = 0.5
# The ember rim light on the lower right edge: normals this far from the viewer, facing this way
EMBER_RIM_DEPTH: Final = 0.35
EMBER_RIM_RIGHT: Final = 0.25
EMBER_RIM_DOWN: Final = -0.1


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
    if elevation < FOLDED_WING_TIPS and (cell[0] + cell[1]) % 2 == 0:
        glyph = 'O' if elevation < FOLDED_WING_BRIGHT_TIPS else 'N'
    return glyph


def _is_ember_rim(*, glyph: str, normal: Vector) -> bool:
    """Whether a feather pixel gets the ember rim light (a lower right edge facing away).

    Returns:
        Whether it does.

    """
    return (
        glyph in FEATHER
        and normal[2] < EMBER_RIM_DEPTH
        and normal[0] > EMBER_RIM_RIGHT
        and normal[1] < EMBER_RIM_DOWN
    )


class BodyFeatures(BaseModel):
    """What sits on the torso: the belly grate, the ash door on the back and the folded wings."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    belly_direction: Vector
    door_direction: Vector
    belly_center: Vector  # on screen: x, y, depth
    door_center: Vector
    wing_centers: tuple[float, ...]
    origin: Cell  # the texture's origin: it moves with the body so the texture never swims


class Surface(BaseModel):
    """One pixel of an ellipsoid: where it is, its view-space normal and its surface angles."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    cell: Cell
    normal: Vector
    world: Vector
    azimuth: float
    elevation: float


def _body_features(*, yaw: float, pose: Pose, center: Point) -> BodyFeatures:
    """Return where the belly, the ash door and the folded wings sit for a yaw.

    Returns:
        The features.

    """
    belly_direction = direction_vector(azimuth_degrees=yaw, elevation_degrees=-10)
    door_direction = direction_vector(azimuth_degrees=yaw + 180.0, elevation_degrees=-14)
    return BodyFeatures(
        belly_direction=belly_direction,
        door_direction=door_direction,
        belly_center=project(
            point=belly_direction, center=center, radius_x=BODY_RADII[0], radius_y=BODY_RADII[1]
        ),
        door_center=project(
            point=door_direction, center=center, radius_x=BODY_RADII[0], radius_y=BODY_RADII[1]
        ),
        wing_centers=(
            (yaw + FOLDED_WING_AZIMUTH, yaw - FOLDED_WING_AZIMUTH) if pose.wings == 'folded' else ()
        ),
        origin=(round(center[0]), round(center[1])),
    )


def _iron_band_glyph(*, glyph: str, features: BodyFeatures, surface: Surface) -> str:
    """Return the glyph with the shoulder collar and the hip band (riveted iron) on it.

    Returns:
        The glyph.

    """
    column = surface.cell[0] - features.origin[0]
    elevation = surface.elevation
    if COLLAR_RANGE[0] < elevation < COLLAR_RANGE[1]:
        glyph = shade(ramp=IRON, normal_view=surface.normal)
        if column % COLLAR_RIVET_SPACING == 0 and COLLAR_RIVETS[0] < elevation < COLLAR_RIVETS[1]:
            glyph = 'Z'
    elif HIP_RANGE[0] < elevation < HIP_RANGE[1]:
        glyph = shade(ramp=IRON, normal_view=surface.normal)
        if column % HIP_RIVET_SPACING == HIP_RIVET_COLUMN and (
            HIP_RIVETS[0] < elevation < HIP_RIVETS[1]
        ):
            glyph = 'Z'
    return glyph


def _belly_glyph(*, glyph: str, features: BodyFeatures, pose: Pose, surface: Surface) -> str:
    """Return the glyph with the ember belly behind its iron grate on it.

    Returns:
        The glyph.

    """
    belly_dot = dot(surface.world, features.belly_direction)
    if belly_dot <= BELLY_FRAME_COSINE:
        return glyph
    if belly_dot <= BELLY_COSINE:
        return shade(ramp=IRON, normal_view=surface.normal, shift=-1)
    x, y = surface.cell
    belly_x, belly_y, _ = features.belly_center
    heat = 1.0 - (y - (belly_y - GRATE_HEAT_TOP)) / GRATE_HEIGHT
    glyph = ember_glyph(cell=surface.cell, pose=pose, heat=max(0.0, min(1.0, heat)))
    if (x - to_cell(x=belly_x, y=belly_y)[0]) % GRATE_BAR_SPACING == 0:  # grate bars
        glyph = '7'
    return glyph


def _ash_door_glyph(*, glyph: str, features: BodyFeatures, pose: Pose, surface: Surface) -> str:
    """Return the glyph with the iron ash door and its glowing slit on it.

    Returns:
        The glyph.

    """
    door_dot = dot(surface.world, features.door_direction)
    if door_dot <= DOOR_FRAME_COSINE:
        return glyph
    if door_dot <= DOOR_COSINE:
        return shade(ramp=IRON, normal_view=surface.normal, shift=-1)
    x, y = surface.cell
    door_x, door_y, _ = features.door_center
    glyph = shade(ramp=IRON, normal_view=surface.normal)
    if abs(x + 0.5 - door_x) < SLIT_HALF_WIDTH and abs(y + 0.5 - door_y) < SLIT_HALF_HEIGHT:
        glyph = 'e' if pose.gem > DOOR_GLOW else 'b'
        if abs(y + 0.5 - door_y) < SLIT_HOT_HALF_HEIGHT:
            glyph = 'P' if pose.gem > DOOR_GLOW else 'e'
    elif (x - features.origin[0]) % DOOR_RIVET_SPACING == DOOR_RIVET_COLUMN and abs(
        y + 0.5 - door_y
    ) > SLIT_HALF_HEIGHT:
        glyph = 'Z'
    return glyph


def _body_glyph(*, features: BodyFeatures, pose: Pose, surface: Surface) -> str:
    """Return one torso pixel's glyph: soot scales, iron bands, the grated belly, wings, door.

    Returns:
        The glyph.

    """
    x, y = surface.cell
    scaled = -1 if scale_cell(x=x, y=y, origin=features.origin) else 0
    glyph = shade(ramp=FEATHER, normal_view=surface.normal, shift=scaled)
    glyph = _iron_band_glyph(glyph=glyph, features=features, surface=surface)
    glyph = _belly_glyph(glyph=glyph, features=features, pose=pose, surface=surface)
    for wing_center in features.wing_centers:
        glyph = _folded_wing_glyph(
            glyph=glyph,
            cell=surface.cell,
            normal=surface.normal,
            angles=(surface.azimuth, surface.elevation),
            wing_center=wing_center,
        )
    glyph = _ash_door_glyph(glyph=glyph, features=features, pose=pose, surface=surface)
    # ember rim light on the lower right edge
    if _is_ember_rim(glyph=glyph, normal=surface.normal):
        glyph = 'h'
    return glyph


def draw_body(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """The torso: soot scales, two iron bands, the grated ember belly, folded wings, ash door."""
    center_x, center_y = center
    radius_x = BODY_RADII[0] + 0.4 * pose.breath
    radius_y = BODY_RADII[1] + 0.25 * pose.breath
    features = _body_features(yaw=yaw, pose=pose, center=center)
    for x, y, normal in ellipsoid_pixels(center=center, radius_x=radius_x, radius_y=radius_y):
        world = view_to_world(vector=normal)
        azimuth, elevation = surface_angles(world=world)
        surface = Surface(
            cell=(x, y), normal=normal, world=world, azimuth=azimuth, elevation=elevation
        )
        canvas.paint(x=x, y=y, glyph=_body_glyph(features=features, pose=pose, surface=surface))
    # a ragged hem of ash feathers along the bottom edge
    bottom = round(center_y + radius_y) - 1
    for column in range(round(center_x - radius_x) + 2, round(center_x + radius_x) - 1):
        if (column - features.origin[0]) % 3 == 0:
            canvas.paint(x=column, y=bottom + 1, glyph='2')
    draw_pilot_light(canvas, yaw=yaw, pose=pose, center=center)


# The pilot light shows from this depth toward the viewer, and in full from the second
PILOT_LIGHT_VISIBLE: Final = 0.5
PILOT_LIGHT_FULL: Final = 0.75
# Gem brightness from which the flame is cyan, and from which its peak is white-hot
PILOT_LIGHT_LIT: Final = 0.3
PILOT_LIGHT_PEAK: Final = 0.65


def draw_pilot_light(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """A little Lucid-cyan pilot flame in the grate, shown when the belly faces the viewer."""
    direction = direction_vector(azimuth_degrees=yaw, elevation_degrees=-4)
    screen_x, screen_y, depth = project(
        point=direction, center=center, radius_x=BODY_RADII[0], radius_y=BODY_RADII[1]
    )
    if depth < PILOT_LIGHT_VISIBLE:
        return
    cell_x, cell_y = to_cell(x=screen_x, y=screen_y)
    cell_y += 1
    bright = pose.gem
    body = 'c' if bright > PILOT_LIGHT_LIT else 'd'
    peak = 'C' if bright > PILOT_LIGHT_PEAK else body
    canvas.paint(x=cell_x, y=cell_y, glyph=body)
    canvas.paint(x=cell_x, y=cell_y - 1, glyph=peak)
    if depth > PILOT_LIGHT_FULL:
        canvas.paint(x=cell_x - 1, y=cell_y, glyph='d')
        canvas.paint(x=cell_x + 1, y=cell_y, glyph='d')
        canvas.paint(x=cell_x, y=cell_y - 2, glyph='c' if bright > PILOT_LIGHT_PEAK else 'd')


# Smoke: a thin wisp is size 1, big puffs size 2
BIG_SMOKE: Final = 2
# A puff fades to the lighter glyph from this age, and big puffs trail a second pixel until
# the second age
SMOKE_FADE_AGE: Final = 0.55
SMOKE_TAIL_AGE: Final = 0.7


def draw_smoke(canvas: Canvas, *, pose: Pose, center_x: float, top_y: float) -> None:
    """Wisps of smoke rising from the crown between the tufts, drifting in a slow S curve."""
    if pose.smoke < 0.0:
        return
    puffs = 3 if pose.smoke_size == 1 else 4
    rise = 7.0 if pose.smoke_size == 1 else 9.0
    for index in range(puffs):
        age = (pose.smoke + index / puffs) % 1.0
        x = center_x + 1.8 * math.sin(2.0 * math.pi * (age + index * 0.3)) * (0.3 + age)
        y = top_y - 1.0 - rise * age
        cell = to_cell(x=x, y=y)
        glyph = 'j' if age < SMOKE_FADE_AGE else 'J'
        canvas.paint(x=cell[0], y=cell[1], glyph=glyph, only_empty=True)
        if pose.smoke_size == BIG_SMOKE and age < SMOKE_TAIL_AGE:
            canvas.paint(x=cell[0] + 1, y=cell[1], glyph='J', only_empty=True)
            canvas.paint(x=cell[0], y=cell[1] + 1, glyph='J', only_empty=True)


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
    """Return a spread wing's glyph at a fraction across its chord (phosphor at feather tips).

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
        glyph = 'O'  # phosphor feather tips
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
        lateral[0] * 5.6 + up[0] * 2.4,
        lateral[1] * 5.6 + up[1] * 2.4,
        lateral[2] * 5.6 + up[2] * 2.4,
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
            glyph = 'O' if wing.near else 'R'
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


# The ear tufts sit this far around the head either side of its facing, and this high
TUFT_AZIMUTH: Final = 72.0
TUFT_ELEVATION: Final = 62.0
# A tuft is at least this tall; its tip never goes above this row (the outline stays in frame)
TUFT_MINIMUM_HEIGHT: Final = 1.5
TUFT_HIGHEST_ROW: Final = 2
# Gem brightness from which a tuft's tip glows orange, and from which the ember under it shows
TUFT_TIP_GLOW: Final = 0.35
TUFT_EMBER_GLOW: Final = 0.5


def _tuft_ends(*, head: Head, pose: Pose, behind: bool) -> Iterator[tuple[Cell, Cell]]:
    """Yield each ear tuft's base and tip pixels, for the tufts behind the head or not.

    Yields:
        (base, tip) of each tuft on that side.

    """
    facing_x = math.sin(math.radians(head.yaw))
    front_amount = abs(math.cos(math.radians(head.yaw)))
    height = 3.0 + pose.tuft_lift
    for side in (-1, 1):
        direction = direction_vector(
            azimuth_degrees=head.yaw + side * TUFT_AZIMUTH, elevation_degrees=TUFT_ELEVATION
        )
        base_x, base_y, depth = _project_on_head(head=head, direction=direction)
        if (depth < 0.0) != behind:
            continue
        outward = 1 if base_x >= head.center[0] else -1
        tip_x = base_x + outward * (1.2 * front_amount + 0.4) - facing_x * 0.8
        tip_y = base_y - max(TUFT_MINIMUM_HEIGHT, height)
        start = (round(base_x - 0.5), round(base_y - 0.5) + 1)
        end = (round(tip_x - 0.5), max(TUFT_HIGHEST_ROW, round(tip_y - 0.5)))
        yield start, end


def _tufts(canvas: Canvas, *, head: Head, pose: Pose, behind: bool) -> None:
    """Two stubby soot ear tufts with ember tips, set on the head's top corners."""
    for start, end in _tuft_ends(head=head, pose=pose, behind=behind):
        canvas.line(start=start, end=end, glyph='4')
        canvas.line(start=(start[0] + 1, start[1]), end=(end[0] + 1, end[1] + 1), glyph='3')
        canvas.line(start=(start[0] - 1, start[1]), end=(end[0] - 1, end[1] + 1), glyph='3')
        canvas.paint(x=end[0], y=end[1], glyph='O' if pose.gem > TUFT_TIP_GLOW else 'R')
        canvas.paint(x=end[0], y=end[1] + 1, glyph='b' if pose.gem > TUFT_EMBER_GLOW else '3')


# The peepholes: their base elevation in degrees
EYE_ELEVATION: Final = 3.0
# A side view turns the head this many degrees back toward the viewer
HEAD_TURN_TOWARD_VIEWER: Final = 28.0
# Ellipse distances: inside the first is peephole, inside the second is its iron rim
PEEPHOLE_EDGE: Final = 1.0
RIM_EDGE: Final = 1.9
# A peephole pixel this far behind the head's facing is not drawn as peephole
PEEPHOLE_BACK_LIMIT: Final = -2
# Rim light levels (dot with LIGHT): lit above the first, mid above the second
RIM_LIT: Final = 0.35
RIM_MIDDLE: Final = -0.1
# Specular fringe: normals this far from the viewer, this lit, facing up this much
FRINGE_DEPTH: Final = 0.42
FRINGE_LIGHT: Final = 0.62
FRINGE_UP: Final = 0.15
# The nape's chevron barring: the angle (degrees) it covers and the stripe spacing
NAPE_HALF_ANGLE: Final = 62.0
NAPE_STRIPE_SPACING: Final = 4
# The nape eyespots: their azimuth either side of the nape, elevation, and the depth they show from
NAPE_SPOT_AZIMUTH: Final = 26.0
NAPE_ELEVATION: Final = 8.0
NAPE_SPOT_VISIBLE: Final = 0.45
# Gem brightness from which the nape spots glow brighter
NAPE_SPOT_GLOW: Final = 0.4
# A peephole this far toward the viewer (or less) is not drawn
PEEPHOLE_VISIBLE: Final = 0.3
# The beak shows from this depth; facing the viewer from the second; a longer wedge below the third
BEAK_VISIBLE: Final = 0.15
BEAK_FACING: Final = 0.7
BEAK_PROFILE: Final = 0.45
# Above any row: the lid limit of an open eye
NO_LID: Final = -99
# The head's texture: scales a little wider apart than the body's
HEAD_SCALE_PERIOD: Final = 5


def _eye_zone(*, head: Head, pose: Pose, side: int, surface: Surface) -> str:
    """Return which part of a peephole a head pixel is on: 'peephole', 'rim' or '' (neither).

    Returns:
        The zone.

    """
    offset_azimuth = angle_difference(
        angle=surface.azimuth, reference=head.yaw + side * EYE_AZIMUTH
    ) * math.cos(math.radians(surface.elevation))
    offset_elevation = surface.elevation - (EYE_ELEVATION + pose.head_nod)
    # a rounded peephole with an iron rim riveted around it
    distance = (offset_azimuth / EYE_HALF_WIDTH) ** 2 + (offset_elevation / EYE_HALF_HEIGHT) ** 2
    if (
        distance <= PEEPHOLE_EDGE
        and surface.world[2] * math.cos(math.radians(head.yaw)) > PEEPHOLE_BACK_LIMIT
    ):
        return 'peephole'
    return 'rim' if distance <= RIM_EDGE else ''


def _head_glyph(*, head: Head, surface: Surface, nape_direction: Vector) -> str:
    """Return a head pixel's feather glyph: soot scales, lighter chevron barring on the nape.

    Returns:
        The glyph.

    """
    x, y = surface.cell
    origin = (round(head.center[0]), round(head.center[1]))
    scaled = -1 if scale_cell(x=x, y=y, origin=origin, period=HEAD_SCALE_PERIOD) else 0
    glyph = shade(ramp=FEATHER, normal_view=surface.normal, shift=scaled)
    if (
        dot(surface.world, nape_direction) > math.cos(math.radians(NAPE_HALF_ANGLE))
        and (y - origin[1] + abs(x - origin[0])) % NAPE_STRIPE_SPACING == 0
    ):
        glyph = shade(ramp=FEATHER, normal_view=surface.normal, shift=1)  # chevron barring
    return glyph


def _rim_light_glyph(*, glyph: str, normal: Vector) -> str:
    """Return the glyph with the ember rim light or the specular fringe on a feather's edge.

    Returns:
        The glyph.

    """
    if _is_ember_rim(glyph=glyph, normal=normal):
        return 'h'
    if (
        glyph in FEATHER
        and normal[2] < FRINGE_DEPTH
        and dot(normal, LIGHT) > FRINGE_LIGHT
        and normal[1] > FRINGE_UP
    ):
        return 'g'
    return glyph


def _draw_head_surface(canvas: Canvas, *, head: Head, pose: Pose) -> list[set[Cell]]:
    """Paint the head's feathers, rim light and peephole rims; return each peephole's pixels.

    Returns:
        The left and right peepholes' pixels.

    """
    nape_direction = direction_vector(azimuth_degrees=head.yaw + 180.0, elevation_degrees=8.0)
    sockets: list[set[Cell]] = [set(), set()]
    for x, y, normal in ellipsoid_pixels(
        center=head.center, radius_x=HEAD_RADII[0], radius_y=HEAD_RADII[1]
    ):
        world = view_to_world(vector=normal)
        azimuth, elevation = surface_angles(world=world)
        surface = Surface(
            cell=(x, y), normal=normal, world=world, azimuth=azimuth, elevation=elevation
        )
        glyph = _head_glyph(head=head, surface=surface, nape_direction=nape_direction)
        for index, side in enumerate((-1, 1)):
            zone = _eye_zone(head=head, pose=pose, side=side, surface=surface)
            if zone == 'peephole':
                glyph = '6'
                sockets[index].add((x, y))
            elif zone == 'rim':
                lit = dot(normal, LIGHT)
                glyph = '9' if lit > RIM_LIT else ('8' if lit > RIM_MIDDLE else '7')
        canvas.paint(x=x, y=y, glyph=_rim_light_glyph(glyph=glyph, normal=normal))
    return sockets


def _draw_nape_eyespots(canvas: Canvas, *, head: Head, pose: Pose) -> None:
    """Nape eyespots (visible only from behind): a dim ember dot on a dark ring."""
    for side in (-1, 1):
        direction = direction_vector(
            azimuth_degrees=head.yaw + 180.0 + side * NAPE_SPOT_AZIMUTH,
            elevation_degrees=NAPE_ELEVATION,
        )
        spot_x, spot_y, depth = _project_on_head(head=head, direction=direction)
        if depth > NAPE_SPOT_VISIBLE:
            cell = to_cell(x=spot_x, y=spot_y)
            lit = pose.gem > NAPE_SPOT_GLOW
            canvas.paint(x=cell[0], y=cell[1], glyph='e' if lit else 'b')
            for offset_x, offset_y in ((0, -1), (0, 1), (-1, 0), (1, 0)):
                canvas.paint(x=cell[0] + offset_x, y=cell[1] + offset_y, glyph='R' if lit else 'a')


def _close_lid(canvas: Canvas, *, socket: set[Cell], lid: float) -> set[Cell]:
    """Paint the lid over the top of a screen (``lid`` 0 open .. 1 closed); return what is open.

    Returns:
        The screen's pixels below the lid.

    """
    socket_rows = [y for _, y in socket]
    top, bottom = min(socket_rows), max(socket_rows)
    lid_limit = top + (bottom - top + 1) * lid if lid > 0.0 else NO_LID
    open_cells = {cell for cell in socket if cell[1] >= lid_limit}
    for x, y in socket:
        if y < lid_limit:
            canvas.paint(x=x, y=y, glyph='7')
    return open_cells


def _draw_eye_shape(
    canvas: Canvas, *, rows: list[str], center_screen: Vector, open_cells: set[Cell]
) -> None:
    """Stamp an eye shape on a screen, narrower as the screen turns away."""
    depth = center_screen[2]
    width = max(1, min(EYE_SHAPE_WIDTH, round(EYE_SHAPE_WIDTH * depth * 1.1)))
    columns = EYE_SHAPE_COLUMNS[width]
    squashed = [''.join(row[column] for column in columns) for row in rows]
    left = round(center_screen[0] - width / 2.0)
    top_row = round(center_screen[1] - EYE_SHAPE_HALF_HEIGHT)
    canvas.bitmap(rows=squashed, x=left, y=top_row, clip=open_cells)


def _draw_peepholes(
    canvas: Canvas,
    *,
    head: Head,
    pose: Pose,
    sockets: list[set[Cell]],
    eye_glyphs: Mapping[str, list[str]],
) -> None:
    """Draw each peephole's lid, then its coal shape."""
    eye_elevation = EYE_ELEVATION + pose.head_nod
    for index, (side, glyph_name) in enumerate(((-1, pose.eye_left), (1, pose.eye_right))):
        eye_direction = direction_vector(
            azimuth_degrees=head.yaw + side * EYE_AZIMUTH + pose.eye_look_azimuth,
            elevation_degrees=eye_elevation + pose.eye_look_elevation,
        )
        center_screen = _project_on_head(head=head, direction=eye_direction)
        socket = sockets[index]
        if not socket or center_screen[2] < PEEPHOLE_VISIBLE:
            continue
        open_cells = _close_lid(canvas, socket=socket, lid=pose.eye_lid)
        if glyph_name in eye_glyphs:
            _draw_eye_shape(
                canvas,
                rows=eye_glyphs[glyph_name],
                center_screen=center_screen,
                open_cells=open_cells,
            )


def _draw_beak(canvas: Canvas, *, head: Head, pose: Pose) -> None:
    """Draw the beak: two pixels facing the viewer, a wedge in three-quarter and profile."""
    beak_direction = direction_vector(
        azimuth_degrees=head.yaw, elevation_degrees=-16.0 + pose.head_nod
    )
    base_x, base_y, depth = _project_on_head(head=head, direction=beak_direction)
    if depth <= BEAK_VISIBLE:
        return
    cell_x, cell_y = to_cell(x=base_x, y=base_y)
    if depth > BEAK_FACING:  # facing the viewer: a two-pixel beak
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
    for gap in range(pose.beak_open):
        canvas.paint(x=cell_x, y=cell_y + 2 + gap, glyph=OUTLINE)
        canvas.paint(x=cell_x - 1, y=cell_y + 2 + gap, glyph=OUTLINE)


def draw_head(
    canvas: Canvas, *, yaw: float, pose: Pose, center: Point, eye_glyphs: Mapping[str, list[str]]
) -> None:
    """Head: soot scales, iron-rimmed peepholes, ember eyes, brass beak, tufts, nape eyespots."""
    # The head turns toward the viewer so side views still show a cheek and an eye.
    head = Head(
        yaw=yaw + pose.head_turn - HEAD_TURN_TOWARD_VIEWER * math.sin(math.radians(yaw)),
        center=center,
    )
    _tufts(canvas, head=head, pose=pose, behind=True)
    sockets = _draw_head_surface(canvas, head=head, pose=pose)
    _draw_nape_eyespots(canvas, head=head, pose=pose)
    _draw_peepholes(canvas, head=head, pose=pose, sockets=sockets, eye_glyphs=eye_glyphs)
    _draw_beak(canvas, head=head, pose=pose)
    _tufts(canvas, head=head, pose=pose, behind=False)
    draw_smoke(canvas, pose=pose, center_x=center[0], top_y=center[1] - HEAD_RADII[1])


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
