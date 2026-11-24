"""Fuse: palette and drawing API for the 32x32 glyph-grid owl.

Design: a tiny eastern screech owl built around a glass fuse. A big rusty head with a cream
facial disc, big amber eyes and two short ear tufts sits on a clear glass tube. A fine wire runs
down the tube, and it glows orange and then red as Fuse's temper rises. A silver collar joins
the head to the tube and a silver cap closes the base. The back half of the tube is covered in
rusty streaked feathers (with one narrow glass slit that keeps the wire visible from behind),
stub wings sit on the sides and a short barred tail pokes out under the base cap.

Everything is a function of a yaw angle. The head is a shaded ellipsoid and the tube a shaded
cylinder, both lit from the upper left. Every part (eyes, beak, tufts, wings, saddle, LED) is
placed by angle, so the eight directions come from one code path and cannot drift apart. The
pose model and the wing code follow Hertz's owl.py (same sheet format); the drawing is Fuse's own.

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

# Each glyph's red, green, blue and alpha: rust feathers, clear glass, silver, a heat-colored wire.
PALETTE: Final[Mapping[str, tuple[int, int, int, int]]] = MappingProxyType({
    '@': (255, 0, 255, 255),  # transparency key
    'o': (34, 22, 30, 255),  # outline
    # rust feather ramp, dark to light
    '1': (58, 32, 26, 255),
    '2': (98, 54, 36, 255),
    '3': (142, 80, 46, 255),
    '4': (186, 114, 62, 255),
    '5': (226, 158, 94, 255),
    # cream facial disc, dark to lit
    '7': (170, 126, 96, 255),
    '8': (216, 178, 138, 255),
    '9': (244, 220, 184, 255),
    # clear glass ramp, dark to light
    'a': (84, 122, 156, 255),
    'b': (132, 176, 206, 255),
    'e': (184, 220, 238, 255),
    'f': (226, 244, 252, 255),
    # wing ramp (cool gray-brown, so wings separate from the rust head)
    'k': (72, 58, 66, 255),
    'K': (110, 88, 84, 255),
    'n': (152, 124, 100, 255),
    'N': (198, 168, 130, 255),
    # glass highlights
    'G': (255, 255, 255, 255),  # specular
    'h': (56, 92, 128, 255),  # glass edge (thick glass at the rim)
    'g': (190, 232, 255, 255),  # pale blue (tears)
    # silver caps
    'y': (176, 184, 198, 255),
    'Y': (92, 100, 120, 255),
    'Z': (236, 240, 248, 255),
    # the wire, cold to white-hot, and the glass tint it casts
    'S': (176, 150, 130, 255),  # cold wire (dull copper-silver)
    'R': (255, 160, 48, 255),  # orange
    'O': (255, 112, 24, 255),  # deep orange
    'u': (255, 56, 36, 255),  # red
    'U': (160, 24, 20, 255),  # dark red
    'P': (255, 206, 96, 255),  # bright yellow-orange
    'Q': (255, 248, 214, 255),  # white-hot
    'j': (244, 214, 176, 255),  # glass tinted warm
    'J': (255, 168, 130, 255),  # glass tinted hot
    'H': (255, 130, 40, 60),  # halo near
    'I': (255, 130, 40, 28),  # halo far
    # eyes
    'E': (255, 198, 42, 255),  # amber iris
    'F': (216, 142, 22, 255),  # iris edge
    'D': (26, 16, 30, 255),  # pupil
    # Lucid cyan
    'c': (79, 227, 255, 255),
    'C': (214, 252, 255, 255),
    'd': (24, 110, 140, 255),
    # beak and feet
    'B': (232, 208, 96, 255),
    't': (150, 124, 44, 255),
    # ground shadow
    'z': (0, 0, 0, 96),
    'x': (0, 0, 0, 48),
    # emotes: hearts, tears (g above), sparkle, confusion, bulb
    'L': (255, 92, 140, 255),
    'm': (190, 36, 96, 255),
    'M': (255, 184, 208, 255),
    'p': (150, 214, 255, 255),
    'q': (64, 140, 214, 255),
    'r': (255, 232, 110, 255),
    's': (176, 128, 255, 255),
    'T': (104, 66, 190, 255),
    'v': (255, 228, 90, 255),
    'V': (214, 150, 28, 255),
    'W': (255, 251, 214, 255),
})

# Soft glyphs are not part of the silhouette: no outline is drawn around them.
SOFT_GLYPHS: Final = frozenset('HIzx')

FEATHER: Final = '12345'
FACE_DISC: Final = '789'
GLASS: Final = 'abef'
WING: Final = 'kKnN'
SILVER: Final = 'YyZ'
GLASS_GLYPHS: Final = frozenset('abefGhjJ')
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


class Pose(BaseModel):
    """Everything a frame may vary. All defaults give the neutral standing owl."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    body_offset_x: int = 0
    body_offset_y: int = 0
    breath: float = 0.0  # 0..1, fattens the tube slightly
    head_offset_x: int = 0  # head offset from its neutral spot over the body
    head_offset_y: int = 0
    head_turn: float = 0.0  # degrees the head turns away from the body yaw
    head_nod: float = 0.0  # degrees of pitch added to the eye and beak elevation
    eye_left: str = 'open'  # a PUPILS name
    eye_right: str = 'open'
    pupil_offset_x: int = 0  # the pupils glance inside the amber eyes
    pupil_offset_y: int = 0
    eye_lid: float = 0.0  # 0 open .. 1 closed (lid comes down from the top)
    beak_open: int = 0  # pixels of lower beak shown
    wings: str = 'folded'  # 'folded' or 'spread'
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
    glow: float = 0.0  # outer warm halo strength 0..1
    # wire temperature: 0 cold, ~0.25 orange, ~0.5 deep orange, 1 red and white-hot
    heat: float = 0.2
    wire_phase: float = 0.0  # the wire's shimmer (0..1 is one full cycle)
    wire_wiggle: float = 1.0  # shimmer amplitude in pixels (0 = a dead straight wire)
    wire_bead: float = -1.0  # 0..1 position of a bright bead running up the wire (-1 none)
    wire_gap: int = -1  # wire row left dark (a flicker or break), -1 none
    tuft_lift: float = 0.0  # ear tufts: pixels added to the height (negative lowers)
    tail_phase: float = 0.0  # the tail wags with this (0..1 is one full cycle)
    tail_lift: float = 0.0  # tail pixels raised at the tip


# --------------------------------------------------------------------------------------
# Eyes: pupil bitmaps drawn on the amber eyes (3 wide, 4 tall). Literal palette glyphs.
# --------------------------------------------------------------------------------------
PUPILS: Final[Mapping[str, list[str]]] = {
    'open': ['GD.', 'DDD', 'DDD', '.D.'],
    'wide': ['GDD', 'DDD', 'DDD', 'DDD'],
    'dot': ['...', '.D.', '.D.', '...'],
    'glare': ['...', '.D.', '.D.', '...'],
    'droop': ['...', '.D.', 'DDD', '...'],
    'line': ['...', '...', 'DDD', '...'],  # closed eye: a lash line on a rust lid
    'joy': ['.D.', 'D.D', '...', '...'],  # a happy arch on a rust lid
    'heart': ['L.L', 'LML', '.L.', '...'],
    'x': ['D.D', '.D.', 'D.D', '...'],
    'spiral': ['DDD', 'D.D', 'DD.', '...'],
    'question': ['.D.', '.D.', '...', '.D.'],
    'bang': ['.D.', '.D.', '...', '.D.'],
    'arc_down': ['...', 'D.D', '.D.', '...'],
}
CLOSED_EYES: Final = frozenset({'line', 'joy', 'arc_down'})
GLARING_EYES: Final = frozenset({'glare', 'glare_hot'})
# A pupil's size on the eye, and the columns kept when the eye is narrower
PUPIL_WIDTH: Final = 3
PUPIL_COLUMNS: Final[Mapping[int, list[int]]] = {3: [0, 1, 2], 2: [0, 2], 1: [1]}


# --------------------------------------------------------------------------------------
# Parts
# --------------------------------------------------------------------------------------
BODY_CENTER: Final = (16.5, 20.9)
BODY_RADII: Final = (5.5, 6.5)
HEAD_CENTER: Final = (16.5, 10.0)
HEAD_RADII: Final = (8.2, 5.9)
SADDLE_START: Final = 100.0  # degrees from the facing direction where the feathered back begins
SLIT_HALF: Final = 14.0  # degrees of glass kept at the very back so the wire shows from behind
SHADOW_CENTER_X: Final = 16.5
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
        center=(center_x, SHADOW_CENTER_Y), radius_x=7.0 * scale, radius_y=1.9 * scale
    ):
        canvas.paint(x=x, y=y, glyph='z' if normal[2] > SHADOW_CORE else 'x', only_empty=True)


def draw_feet(canvas: Canvas, *, yaw: float, pose: Pose, center_x: float, bottom: int = 27) -> None:
    """Two thin feet. Toes point where the owl faces. Draw before the body."""
    facing = direction_vector(azimuth_degrees=yaw, elevation_degrees=0)
    lateral = (math.cos(math.radians(yaw)), 0.0, -math.sin(math.radians(yaw)))
    for side, lift, step in (
        (-1, pose.left_foot_lift, pose.left_foot_step),
        (1, pose.right_foot_lift, pose.right_foot_step),
    ):
        foot_x = center_x + lateral[0] * 2.4 * side + facing[0] * step
        foot_y = bottom + 1.0 - lift + lateral[2] * 0.9 * side + facing[2] * step * 0.5
        base_x, base_y = round(foot_x - 0.5), min(round(foot_y), bottom + 1)
        toe_x = round(foot_x - 0.5 + facing[0] * 2.0)
        canvas.paint(x=base_x, y=base_y, glyph='B')
        canvas.paint(x=base_x, y=base_y + 1, glyph='B')
        canvas.paint(x=toe_x, y=base_y + 1, glyph='t' if toe_x != base_x else 'B')
        if abs(facing[0]) < FRONT_FOOT_VIEW:  # front or back view: a second toe
            canvas.paint(x=base_x + 1, y=base_y + 1, glyph='B')
            canvas.paint(x=base_x - 1, y=base_y + 1, glyph='B')


class TailRoot(BaseModel):
    """Where the tail pokes out under the base cap, and how the view and the wag bend it."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    start: Point
    facing_x: float  # sin yaw
    away: float  # how much the owl faces away, 0..1
    wag: int  # pixels the tail swings sideways (seen from behind)


# Seen more sideways than this (|sin yaw|), the tail trails back level instead of hanging down
TAIL_SIDE_VIEW: Final = 0.5
# A cream bar at the tip past this fraction, a dark bar between these
TAIL_TIP_FROM: Final = 0.75
TAIL_BAR_START: Final = 0.4
TAIL_BAR_END: Final = 0.6


def _tail_root(*, yaw: float, pose: Pose, center: Point) -> TailRoot:
    """Return where the tail starts and how it is seen.

    Returns:
        The root.

    """
    radius_x, radius_y = BODY_RADII
    facing_x = math.sin(math.radians(yaw))
    return TailRoot(
        start=(center[0] - 0.5 - facing_x * (radius_x - 1.5), center[1] + radius_y - 3.0),
        facing_x=facing_x,
        away=max(0.0, -math.cos(math.radians(yaw))),
        wag=round(1.1 * math.sin(2.0 * math.pi * pose.tail_phase)),
    )


def _tail_feather_end(*, root: TailRoot, strand: int, pose: Pose) -> Point:
    """Return where one tail feather ends (strand -1, 0 or 1).

    Returns:
        The end point.

    """
    start_x, start_y = root.start
    drop = (3.0 + 1.8 * root.away) if strand == 0 else (2.4 + 1.8 * root.away)
    end_x = (
        start_x
        - root.facing_x * 5.2 * (1.0 if strand == 0 else 0.8)
        + strand * (1.2 + 1.0 * root.away)
        + root.wag * root.away
    )
    end_y = start_y + drop - pose.tail_lift
    if abs(root.facing_x) > TAIL_SIDE_VIEW:
        end_y = start_y + 2.0 + strand * 0.9 - pose.tail_lift
    return end_x, end_y


def _tail_glyph(*, strand: int, along: float) -> str:
    """Return a tail feather's glyph: rust, a dark bar, a cream tip.

    Returns:
        The glyph.

    """
    if along > TAIL_TIP_FROM:
        return '8'  # cream tip bar
    if TAIL_BAR_START < along <= TAIL_BAR_END:
        return '1'  # dark bar
    return '3' if strand == 0 else '2'


def draw_tail(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """A short barred tail of three feathers poking out under the base cap.

    From the side it trails back and down; from behind it fans out below the cap and wags
    (pose.tail_phase); from the front only the tips show between the feet.
    """
    root = _tail_root(yaw=yaw, pose=pose, center=center)
    start_x, start_y = root.start
    for strand in (-1, 0, 1):
        end_x, end_y = _tail_feather_end(root=root, strand=strand, pose=pose)
        steps = max(1, round(max(abs(end_x - start_x), abs(end_y - start_y))))
        for step in range(steps + 1):
            along = step / steps
            x = round(start_x + (end_x - start_x) * along)
            y = round(start_y + (end_y - start_y) * along)
            canvas.paint(x=x, y=y, glyph=_tail_glyph(strand=strand, along=along))


# The tube is a rounded cylinder: this superellipse exponent, and this much of the height in the
# normal (so the ends shade a little)
TUBE_EXPONENT: Final = 4
TUBE_NORMAL_HEIGHT: Final = 0.3


def cylinder_pixels(
    *, center: Point, radius_x: float, radius_y: float
) -> Iterator[tuple[int, int, float, Vector]]:
    """Yield the pixels of a vertical rounded cylinder.

    Yields:
        (x, y, height on the tube -1..1, view normal) for each pixel.

    """
    center_x, center_y = center
    for y in range(math.floor(center_y - radius_y), math.ceil(center_y + radius_y) + 1):
        for x in range(math.floor(center_x - radius_x), math.ceil(center_x + radius_x) + 1):
            across = (x + 0.5 - center_x) / radius_x
            upward = (center_y - (y + 0.5)) / radius_y
            if abs(across) ** TUBE_EXPONENT + abs(upward) ** TUBE_EXPONENT <= 1.0:
                depth = math.sqrt(max(0.0, 1.0 - across * across))
                length = math.sqrt(
                    across * across + (TUBE_NORMAL_HEIGHT * upward) ** 2 + depth * depth
                )
                yield (
                    x,
                    y,
                    upward,
                    (across / length, TUBE_NORMAL_HEIGHT * upward / length, depth / length),
                )


class Tube(BaseModel):
    """The tube this frame: its feather texture origin, highlight column, rows and folded wings."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    yaw: float
    origin: Cell
    streak_column: int  # the glass's specular streak
    top_row: int
    cap_top: int
    wing_floor: float  # the folded wings' lowest height on the tube (-1..1)
    wing_centers: tuple[float, ...]


class TubePixel(BaseModel):
    """One tube pixel: where it is, its normal, height on the tube and azimuth."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    cell: Cell
    normal: Vector
    upward: float
    azimuth: float


# Glass: the thick edge faces the viewer less than this, lit above the second
GLASS_EDGE_DEPTH: Final = 0.42
GLASS_EDGE_LIT: Final = 0.3
# The feather saddle's streaks: one in SADDLE_STREAK_PERIOD
SADDLE_STREAK_PERIOD: Final = 3
# Folded stub wings: this far round from the facing direction, this wide (degrees), up to this
# height; cream-tipped primaries in the bottom part
FOLDED_WING_AZIMUTH: Final = 88.0
FOLDED_WING_HALF_WIDTH: Final = 34.0
FOLDED_WING_TOP: Final = 0.8
WING_BAR_PERIOD: Final = 3
PRIMARIES_HEIGHT: Final = 0.22
CREAM_PRIMARIES_HEIGHT: Final = 0.12


def _tube_surface_glyph(*, pixel: TubePixel, tube: Tube) -> str:
    """Return a tube pixel's glyph: feathered saddle at the back, glass with a streak elsewhere.

    Returns:
        The glyph.

    """
    x, y = pixel.cell
    from_front = abs(angle_difference(angle=pixel.azimuth, reference=tube.yaw))
    if SADDLE_START < from_front < 180.0 - SLIT_HALF:
        streak = (
            -1
            if ((x - tube.origin[0]) + (y - tube.origin[1]) // 2) % SADDLE_STREAK_PERIOD == 0
            else 0
        )
        return shade(ramp=FEATHER, normal_view=pixel.normal, shift=streak)
    if pixel.normal[2] < GLASS_EDGE_DEPTH:
        return 'h' if dot(pixel.normal, LIGHT) < GLASS_EDGE_LIT else 'b'
    if x == tube.streak_column and tube.top_row + 2 <= y <= tube.cap_top - 2:
        return 'G'
    if x == tube.streak_column + 1 and tube.top_row + 3 <= y <= tube.cap_top - 3:
        return 'f'
    return shade(ramp=GLASS, normal_view=pixel.normal)


def _stub_wing_glyph(*, glyph: str, pixel: TubePixel, tube: Tube) -> str:
    """Return a tube pixel's glyph where a folded stub wing covers it (else the glyph it had).

    Returns:
        The glyph.

    """
    x, y = pixel.cell
    for wing_center in tube.wing_centers:
        reach = (pixel.upward - tube.wing_floor) / (FOLDED_WING_TOP - tube.wing_floor)
        half_width = FOLDED_WING_HALF_WIDTH * (0.45 + 0.55 * max(0.0, reach))
        if (
            tube.wing_floor < pixel.upward < FOLDED_WING_TOP
            and reach > 0
            and abs(angle_difference(angle=pixel.azimuth, reference=wing_center)) <= half_width
        ):
            banded = (y - tube.origin[1]) % WING_BAR_PERIOD == 0
            glyph = shade(ramp=WING, normal_view=pixel.normal, shift=-1 if banded else 0)
            if pixel.upward < tube.wing_floor + PRIMARIES_HEIGHT and (x + y) % 2 == 0:
                # cream-tipped primaries
                glyph = '9' if pixel.upward < tube.wing_floor + CREAM_PRIMARIES_HEIGHT else 'N'
    return glyph


# Seen more sideways than this, the folded wing stops above the middle so the wire stays visible
WING_SIDE_VIEW: Final = 0.5


def _tube_frame(*, yaw: float, pose: Pose, center: Point, radius_x: float, radius_y: float) -> Tube:
    """Return what the tube's pixels are compared with this frame.

    Returns:
        The tube.

    """
    bottom_row = math.ceil(center[1] + radius_y - 0.5)
    return Tube(
        yaw=yaw,
        origin=(round(center[0]), round(center[1])),
        streak_column=round(center[0] - 0.5 * radius_x),
        top_row=math.floor(center[1] - radius_y + 0.5),
        cap_top=bottom_row - 2,
        # From the side the wing stops above the middle of the tube so the wire stays visible.
        wing_floor=0.0 if abs(math.sin(math.radians(yaw))) > WING_SIDE_VIEW else -0.35,
        wing_centers=(
            (yaw + FOLDED_WING_AZIMUTH, yaw - FOLDED_WING_AZIMUTH) if pose.wings == 'folded' else ()
        ),
    )


def draw_body(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """The glass tube: glass front, feathered saddle at the back, stub wings, wire, caps, LED."""
    radius_x = BODY_RADII[0] + 0.3 * pose.breath
    radius_y = BODY_RADII[1] + 0.2 * pose.breath
    tube = _tube_frame(yaw=yaw, pose=pose, center=center, radius_x=radius_x, radius_y=radius_y)
    for x, y, upward, normal in cylinder_pixels(
        center=center, radius_x=radius_x, radius_y=radius_y
    ):
        world = view_to_world(vector=normal)
        pixel = TubePixel(
            cell=(x, y),
            normal=normal,
            upward=upward,
            azimuth=math.degrees(math.atan2(world[0], world[2])),
        )
        glyph = _tube_surface_glyph(pixel=pixel, tube=tube)
        canvas.paint(x=x, y=y, glyph=_stub_wing_glyph(glyph=glyph, pixel=pixel, tube=tube))
    draw_wire(
        canvas, pose=pose, center_x=center[0], top_row=tube.top_row + 3, bottom_row=tube.cap_top - 1
    )
    _draw_base_cap(canvas, center_x=center[0], radius_x=radius_x, cap_top=tube.cap_top)
    _draw_pilot_light(canvas, yaw=yaw, center_x=center[0], radius_x=radius_x, cap_top=tube.cap_top)


# The base cap's rows (top lit, bottom dark); its top row is bright above this light level
CAP_ROWS: Final = 3
CAP_TOP_ROW_LIT: Final = 0.5


def _draw_base_cap(canvas: Canvas, *, center_x: float, radius_x: float, cap_top: int) -> None:
    """The silver base cap: three rows, a little wider than the glass."""
    cap_radius = radius_x + 0.6
    for row_index in range(CAP_ROWS):
        y = cap_top + row_index
        for x in range(math.floor(center_x - cap_radius), math.ceil(center_x + cap_radius) + 1):
            across = (x + 0.5 - center_x) / cap_radius
            if abs(across) > 1.0:
                continue
            normal = (across, 0.0, math.sqrt(1.0 - across * across))
            glyph = shade(ramp=SILVER, normal_view=normal)
            if row_index == 0 and glyph != 'Y':
                glyph = 'Z' if dot(normal, LIGHT) > CAP_TOP_ROW_LIT else 'y'
            if row_index == CAP_ROWS - 1:
                glyph = 'Y' if glyph != 'Z' else 'y'
            canvas.paint(x=x, y=y, glyph=glyph)


# The cyan pilot light shows when the cap faces the viewer this much, two pixels from the second
PILOT_VISIBLE: Final = 0.35
PILOT_FULL: Final = 0.8


def _draw_pilot_light(
    canvas: Canvas, *, yaw: float, center_x: float, radius_x: float, cap_top: int
) -> None:
    """A cyan pilot light on the front of the base cap (there is none at the back)."""
    light_x = center_x + math.sin(math.radians(yaw)) * radius_x * 0.9
    depth = math.cos(math.radians(yaw))
    if depth > PILOT_VISIBLE:
        cell = round(light_x - 0.5)
        canvas.paint(x=cell, y=cap_top + 1, glyph='c')
        if depth > PILOT_FULL:
            canvas.paint(x=cell + 1, y=cap_top + 1, glyph='C')


def draw_collar(canvas: Canvas, *, pose: Pose, center: Point) -> None:
    """The silver neck collar, drawn after the head so it sits over the tube top."""
    center_x, center_y = center
    radius_x = BODY_RADII[0] + 0.3 * pose.breath + 0.5
    row = math.floor(center_y - BODY_RADII[1] - 0.2 * pose.breath + 0.5) + 2
    for x in range(math.floor(center_x - radius_x), math.ceil(center_x + radius_x) + 1):
        across = (x + 0.5 - center_x) / radius_x
        if abs(across) <= 1.0:
            normal = (across, 0.0, math.sqrt(1.0 - across * across))
            canvas.paint(x=x, y=row, glyph=shade(ramp=SILVER, normal_view=normal))


# Wire heat steps: a flare above the first, cold at or below the second, then orange, deep orange,
# red; bright flecks every few rows (more often when hotter), from WIRE_FLECK_HEAT on
WIRE_FLARE: Final = 1.2
WIRE_COLD: Final = 0.08
WIRE_ORANGE: Final = 0.4
WIRE_DEEP_ORANGE: Final = 0.7
WIRE_FLECK_HEAT: Final = 0.2
WIRE_FLICKER_STEPS: Final = 8.0
SPARSE_FLECKS: Final = 5
DENSE_FLECKS: Final = 4


def wire_color(*, heat: float, row: int, phase: float) -> str:
    """The wire's color: dull copper when cold, orange, deep orange, then red with white-hot flecks.

    Returns:
        The glyph.

    """
    flicker = int(phase * WIRE_FLICKER_STEPS)
    if heat > WIRE_FLARE:  # a flare: the whole wire goes yellow-white
        return 'Q' if (row + flicker) % 2 == 0 else 'P'
    if heat <= WIRE_COLD:
        return 'S'
    if heat <= WIRE_ORANGE:
        return 'P' if (row + flicker) % SPARSE_FLECKS == 0 and heat > WIRE_FLECK_HEAT else 'R'
    if heat <= WIRE_DEEP_ORANGE:
        return 'P' if (row + flicker) % DENSE_FLECKS == 0 else 'O'
    return 'P' if (row + flicker) % SPARSE_FLECKS == 0 else 'u'


# The wire tints the glass beside it from this heat on; the tint never covers these glyphs
WIRE_TINT_HEAT: Final = 0.3
UNTINTED_GLASS: Final = frozenset('GfJP')
WIRE_WAVE_ROWS: Final = 8.0


def _wire_glyph(*, pose: Pose, index: int, count: int) -> str:
    """Return the wire's glyph on one row: its heat color, or the cyan bead running up it.

    Returns:
        The glyph.

    """
    glyph = wire_color(heat=pose.heat, row=index, phase=pose.wire_phase)
    if pose.wire_bead >= 0.0:
        bead = round(pose.wire_bead * (count - 1))
        if index == bead:
            glyph = 'c'  # a Lucid-cyan bead, the loading indicator
        elif abs(index - bead) == 1:
            glyph = 'd'
    return glyph


def draw_wire(
    canvas: Canvas, *, pose: Pose, center_x: float, top_row: int, bottom_row: int
) -> None:
    """The fuse wire down the middle of the tube, tinting the glass. Shows on glass pixels only."""
    column = math.floor(center_x)
    count = bottom_row - top_row + 1
    tint = 'P' if pose.heat > WIRE_FLARE else ('j' if pose.heat <= WIRE_DEEP_ORANGE else 'J')
    for index in range(count):
        y = top_row + index
        if index == pose.wire_gap:
            continue
        offset = round(
            pose.wire_wiggle * math.sin(2.0 * math.pi * (index / WIRE_WAVE_ROWS + pose.wire_phase))
        )
        x = column + offset
        if canvas.get(x=x, y=y) not in GLASS_GLYPHS:
            continue
        if pose.heat > WIRE_TINT_HEAT:
            for side in (-1, 1):
                beside = canvas.get(x=x + side, y=y)
                if beside in GLASS_GLYPHS and beside not in UNTINTED_GLASS:
                    canvas.paint(x=x + side, y=y, glyph=tint)
        canvas.paint(x=x, y=y, glyph=_wire_glyph(pose=pose, index=index, count=count))
    # terminals: the wire is clipped to the silver at both ends
    for y in (top_row - 1, bottom_row + 1):
        canvas.paint(x=column, y=y, glyph='Z')


# Wing glyph bands across the chord (from the leading edge), and the feather tips' band
WING_LEADING_BAND: Final = 0.12
WING_MIDDLE_BAND: Final = 0.45
WING_TRAILING_BAND: Final = 0.78
WING_TIP_DEPTH: Final = 0.12
WING_TIP_FROM: Final = 0.5
WING_FEATHERS: Final = 4
SPREAD_WING_SAWTOOTH_END: Final = 0.96
SIDE_WING_SAWTOOTH_END: Final = 0.95
SIDE_WING_LEADING_BAND: Final = 0.14
WING_IN_FRONT_DEPTH: Final = 0.3
SIDE_VIEW: Final = 0.5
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
        glyph = '9'  # cream feather tips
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
        lateral[0] * 4.8 + up[0] * 2.4,
        lateral[1] * 4.8 + up[1] * 2.4,
        lateral[2] * 4.8 + up[2] * 2.4,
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
            glyph = '9' if wing.near else '8'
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


# Ear tufts: this far round from the face and this high (degrees); a second pixel from this height
TUFT_AZIMUTH: Final = 40.0
TUFT_ELEVATION: Final = 50.0
TUFT_HEIGHT: Final = 4.0
TUFT_FULL_HEIGHT: Final = 2.0


def _tufts(canvas: Canvas, *, head: Head, pose: Pose, behind: bool) -> None:
    """Two short ear tufts at the upper corners of the head."""
    height = TUFT_HEIGHT + pose.tuft_lift
    for side in (-1, 1):
        direction = direction_vector(
            azimuth_degrees=head.yaw + side * TUFT_AZIMUTH, elevation_degrees=TUFT_ELEVATION
        )
        base_x, base_y, depth = _project_on_head(head=head, direction=direction)
        if (depth < 0.0) != behind:
            continue
        outward = 1 if base_x >= head.center[0] else -1
        start = (round(base_x - 0.5), round(base_y - 0.5) + 1)
        end = (start[0] + outward, max(2, start[1] - max(1, round(height))))
        canvas.line(start=start, end=end, glyph='3')
        canvas.line(
            start=(start[0] - outward, start[1]), end=(end[0] - outward, end[1] + 1), glyph='2'
        )
        canvas.paint(x=end[0], y=end[1], glyph='4')
        if height >= TUFT_FULL_HEIGHT:
            canvas.paint(x=end[0] - outward, y=end[1] + 1, glyph='3')


# A side view turns the head this many degrees back toward the viewer
HEAD_TURN_TOWARD_VIEWER: Final = 28.0
# The eyes: their azimuth either side of the face and base elevation, half width and height
EYE_AZIMUTH: Final = 30.0
EYE_ELEVATION: Final = 2.0
EYE_HALF_WIDTH: Final = 20.0
EYE_HALF_HEIGHT: Final = 25.0
EYE_EXPONENT: Final = 2.4
# Superellipse distances: inside the first is eye, inside the second its dark rim (lit above)
EYE_EDGE: Final = 1.0
EYE_RIM_EDGE: Final = 1.5
EYE_RIM_LIT: Final = 0.45
# Crown streaks above this elevation, one in CROWN_STREAK_PERIOD
CROWN_STREAK_FROM: Final = 25.0
CROWN_STREAK_PERIOD: Final = 3
# The facial disc: this wide and tall (degrees) centered this high; a dark ring to the second
DISC_HALF_WIDTH: Final = 62.0
DISC_HALF_HEIGHT: Final = 44.0
DISC_CENTER_ELEVATION: Final = 2.0
DISC_RING_EDGE: Final = 1.2
DISC_SPECKLE_PERIOD: Final = 5
# Two cream false eyes on the back of the head: either side of the back (degrees), this high;
# cream within the first distance, a dark ring to the second
FALSE_EYE_AZIMUTHS: Final = (-24.0, 24.0)
FALSE_EYE_ELEVATION: Final = 6.0
FALSE_EYE_CORE: Final = 6.5
FALSE_EYE_RING: Final = 11.0
# An eye this far toward the viewer (or less) is not drawn
EYE_VISIBLE: Final = 0.12
# The beak shows from this depth; facing the viewer from the second; a longer wedge below the third
BEAK_VISIBLE: Final = 0.15
BEAK_FACING: Final = 0.75
BEAK_PROFILE: Final = 0.45


def _head_feather_glyph(
    *, cell: Cell, normal: Vector, origin: Cell, angles: Point, head: Head
) -> str:
    """Return the head's feather glyph: streaked rust, the speckled cream disc and its dark ring.

    Returns:
        The glyph.

    """
    x, y = cell
    azimuth, elevation = angles
    streaked = (
        elevation > CROWN_STREAK_FROM
        and ((x - origin[0]) + (y - origin[1])) % CROWN_STREAK_PERIOD == 0
    )
    glyph = shade(ramp=FEATHER, normal_view=normal, shift=-1 if streaked else 0)
    facing = angle_difference(angle=azimuth, reference=head.yaw) * math.cos(math.radians(elevation))
    disc = (facing / DISC_HALF_WIDTH) ** 2 + (
        (elevation - DISC_CENTER_ELEVATION) / DISC_HALF_HEIGHT
    ) ** 2
    if disc <= 1.0:
        speckle = -1 if (x + 2 * y) % DISC_SPECKLE_PERIOD == 0 else 0
        glyph = shade(ramp=FACE_DISC, normal_view=normal, shift=speckle + 1)
    elif disc <= DISC_RING_EDGE:
        glyph = shade(ramp=FEATHER, normal_view=normal, shift=-2)
    back_view = angle_difference(angle=azimuth, reference=head.yaw + 180.0)
    for spot in FALSE_EYE_AZIMUTHS:  # two cream false eyes on the back of the head
        spot_distance = math.hypot(
            angle_difference(angle=back_view, reference=spot) * math.cos(math.radians(elevation)),
            (elevation - FALSE_EYE_ELEVATION) * 1.2,
        )
        if spot_distance <= FALSE_EYE_RING:
            glyph = '9' if spot_distance <= FALSE_EYE_CORE else '1'
    return glyph


def _eye_glyph(
    *, glyph: str, normal: Vector, angles: Point, head: Head, eye_elevation: float
) -> tuple[str, list[int]]:
    """Return a head pixel's glyph where an amber eye or its rim covers it.

    Returns:
        (glyph, indices of the eyes the pixel belongs to).

    """
    azimuth, elevation = angles
    sockets: list[int] = []
    for index, side in enumerate((-1, 1)):
        offset_azimuth = angle_difference(
            angle=azimuth, reference=head.yaw + side * EYE_AZIMUTH
        ) * math.cos(math.radians(elevation))
        offset_elevation = elevation - eye_elevation
        distance = (
            abs(offset_azimuth / EYE_HALF_WIDTH) ** EYE_EXPONENT
            + abs(offset_elevation / EYE_HALF_HEIGHT) ** EYE_EXPONENT
        )
        if distance <= EYE_EDGE:
            glyph = 'E'
            sockets.append(index)
        elif distance <= EYE_RIM_EDGE:
            glyph = '2' if dot(normal, LIGHT) < EYE_RIM_LIT else '3'
    return glyph, sockets


def _draw_head_surface(canvas: Canvas, *, head: Head, pose: Pose) -> list[set[Cell]]:
    """Paint the head's feathers, disc, false eyes and amber eyes; return each eye's pixels.

    Returns:
        The left and right eyes' pixels.

    """
    origin = (round(head.center[0]), round(head.center[1]))
    eye_elevation = EYE_ELEVATION + pose.head_nod
    sockets: list[set[Cell]] = [set(), set()]
    for x, y, normal in ellipsoid_pixels(
        center=head.center, radius_x=HEAD_RADII[0], radius_y=HEAD_RADII[1]
    ):
        angles = surface_angles(world=view_to_world(vector=normal))
        glyph = _head_feather_glyph(
            cell=(x, y), normal=normal, origin=origin, angles=angles, head=head
        )
        glyph, socket_indices = _eye_glyph(
            glyph=glyph, normal=normal, angles=angles, head=head, eye_elevation=eye_elevation
        )
        for index in socket_indices:
            sockets[index].add((x, y))
        canvas.paint(x=x, y=y, glyph=glyph)
    return sockets


def _paint_iris(canvas: Canvas, *, socket: set[Cell], hot: bool) -> None:
    """Paint an amber eye with a darker edge (a red-orange one when glaring hot)."""
    for x, y in socket:
        edge = any((x + step_x, y + step_y) not in socket for step_x, step_y in NEIGHBOR_STEPS)
        if hot:
            canvas.paint(x=x, y=y, glyph='u' if edge else 'O')
        else:
            canvas.paint(x=x, y=y, glyph='F' if edge else 'E')


# Lid shapes: a glare slants down toward the nose, a droop toward the outside
CLOSED_LID_ROWS: Final = 99.0


def _covered_cells(*, socket: set[Cell], name: str, index: int, eye_lid: float) -> set[Cell]:
    """Return an eye's pixels under its lid (all of a closed eye, a slant for glare and droop).

    Returns:
        The covered pixels.

    """
    columns = [x for x, _ in socket]
    rows_of_socket = [y for _, y in socket]
    left, right = min(columns), max(columns)
    top, bottom = min(rows_of_socket), max(rows_of_socket)
    covered: set[Cell] = set()
    for x, y in socket:
        inner = (
            ((x - left) / max(1, right - left))
            if index == 0
            else ((right - x) / max(1, right - left))
        )
        rows = y - top + 1
        if name in CLOSED_EYES:
            limit = CLOSED_LID_ROWS
        elif name in GLARING_EYES:
            limit = 1.0 + 2.0 * inner
        elif name == 'droop':
            limit = 2.2 * (1.0 - inner)
        else:
            limit = (bottom - top + 1) * eye_lid if eye_lid > 0.0 else 0.0
        if rows <= limit:
            covered.add((x, y))
    return covered


def _draw_pupil(
    canvas: Canvas, *, name: str, center_screen: Vector, clip: set[Cell], pose: Pose
) -> None:
    """Stamp the named pupil on an eye, narrower as the eye turns away."""
    screen_x, screen_y, depth = center_screen
    width = max(1, min(PUPIL_WIDTH, round(PUPIL_WIDTH * depth * 1.15)))
    columns = PUPIL_COLUMNS[width]
    squashed = [''.join(row[column] for column in columns) for row in PUPILS[name]]
    pupil_left = round(screen_x - 0.5 - width / 2.0 + 0.5) + pose.pupil_offset_x
    pupil_top = round(screen_y - 0.5 - 2.0) + pose.pupil_offset_y
    canvas.bitmap(rows=squashed, x=pupil_left, y=pupil_top, clip=clip)


def _draw_eyes(canvas: Canvas, *, head: Head, pose: Pose, sockets: list[set[Cell]]) -> None:
    """Amber iris, lid, then the named pupil. Sockets are the pixels of each eye."""
    eye_elevation = EYE_ELEVATION + pose.head_nod
    for index, name in enumerate((pose.eye_left, pose.eye_right)):
        side = (-1, 1)[index]
        socket = sockets[index]
        center_screen = _project_on_head(
            head=head,
            direction=direction_vector(
                azimuth_degrees=head.yaw + side * EYE_AZIMUTH, elevation_degrees=eye_elevation
            ),
        )
        if not socket or center_screen[2] < EYE_VISIBLE:
            continue
        hot = name == 'glare_hot'
        _paint_iris(canvas, socket=socket, hot=hot)
        covered = _covered_cells(socket=socket, name=name, index=index, eye_lid=pose.eye_lid)
        for x, y in covered:
            canvas.paint(x=x, y=y, glyph='3' if (x, y + 1) in covered else '1')
        pupil = 'glare' if hot else name
        if pupil in PUPILS:
            clip = socket if name in CLOSED_EYES else socket - covered
            _draw_pupil(canvas, name=pupil, center_screen=center_screen, clip=clip, pose=pose)


def _draw_beak(canvas: Canvas, *, head: Head, pose: Pose) -> None:
    """A small hooked beak facing the viewer, a wedge in three-quarter and profile; the gape."""
    beak_direction = direction_vector(
        azimuth_degrees=head.yaw, elevation_degrees=-13.0 + pose.head_nod
    )
    base_x, base_y, depth = _project_on_head(head=head, direction=beak_direction)
    if depth <= BEAK_VISIBLE:
        return
    cell_x, cell_y = to_cell(x=base_x, y=base_y)
    if depth > BEAK_FACING:  # facing the viewer: a small hooked wedge
        canvas.paint(x=cell_x, y=cell_y, glyph='B')
        canvas.paint(x=cell_x, y=cell_y + 1, glyph='t')
        beak_columns = [cell_x]
    else:  # three-quarter or profile: a little wedge pointing outward
        outward = 1 if base_x >= head.center[0] else -1
        canvas.paint(x=cell_x, y=cell_y, glyph='B')
        canvas.paint(x=cell_x + outward, y=cell_y, glyph='B')
        canvas.paint(x=cell_x, y=cell_y + 1, glyph='t')
        if depth < BEAK_PROFILE:
            canvas.paint(x=cell_x + outward * 2, y=cell_y + 1, glyph='t')
        beak_columns = [cell_x, cell_x + outward]
    for gap in range(pose.beak_open):
        for column in beak_columns:
            canvas.paint(x=column, y=cell_y + 2 + gap, glyph=OUTLINE)


def draw_head(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """Head: rust feathers, cream facial disc, big amber eyes, beak, ear tufts, silver crown cap."""
    # The head turns toward the viewer so side views still show a cheek and an eye.
    head = Head(
        yaw=yaw + pose.head_turn - HEAD_TURN_TOWARD_VIEWER * math.sin(math.radians(yaw)),
        center=center,
    )
    _tufts(canvas, head=head, pose=pose, behind=True)
    sockets = _draw_head_surface(canvas, head=head, pose=pose)
    _draw_eyes(canvas, head=head, pose=pose, sockets=sockets)
    _draw_beak(canvas, head=head, pose=pose)
    _tufts(canvas, head=head, pose=pose, behind=False)
    # silver crown cap between the tufts
    top = math.floor(center[1] - HEAD_RADII[1] + 0.5)
    column = math.floor(center[0])
    canvas.bitmap(rows=['yZy'], x=column - 1, y=top - 1)
    canvas.bitmap(rows=['yZyyY'], x=column - 2, y=top)


# Facing this far away from the viewer (cos yaw below it), the tail is drawn over the body
FACING_AWAY: Final = -0.2


def draw_owl(direction: str, pose: Pose | None = None, *, finalize: bool = True) -> Canvas:
    """Draw the whole owl facing `direction` ('s', 'se', ..., 'sw').

    With finalize=False the outline, halo and shadow are skipped so a module can add props first;
    then call finalize_canvas(canvas, pose).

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
    draw_head(canvas, yaw=yaw, pose=pose, center=head)
    draw_collar(canvas, pose=pose, center=body)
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
