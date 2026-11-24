"""Nyx: palette and drawing API for the 32x32 glyph-grid owl.

Design: a soft, round starfield owl. Deep indigo feathers dusted with tiny stars, a pale lavender
round facial disc with big gold eyes, small rounded ear bumps and a star at the crown, a short
rounded tail fan with a star tip, and a nebula glow (violet, rose, teal) under the wings.
Constellation lines that double as circuit traces (dim cyan, with Lucid-cyan nodes) run across the
chest, the wings and the back.

Everything is a function of a yaw angle. The body and head are shaded ellipsoids lit from the
upper left, and every part (eyes, disc, beak, stars, traces, wings) is placed on the sphere by
angle, so the eight directions come from one code path and cannot drift apart. The pipeline shape
(Pose, Canvas, finalize_canvas, spread and side wings) follows Hertz's owl.py, which follows
Nixie's; the drawing is Nyx's own.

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
    from collections.abc import Iterable, Iterator, Mapping

# Facing angle in degrees. 0 faces the viewer; +90 faces screen right (east); 180 faces away.
YAW: Final = {name: index * 45.0 for index, name in enumerate(DIRECTIONS)}
KEY: Final = '@'
OUTLINE: Final = 'o'

# glyph: (red, green, blue, alpha). Indigo body, lavender disc, gold eyes, nebula and star accents.
PALETTE: Final[Mapping[str, tuple[int, int, int, int]]] = MappingProxyType({
    '@': (255, 0, 255, 255),  # transparency key
    'o': (10, 6, 34, 255),  # outline
    # feather ramp, dark to light (indigo)
    '1': (28, 20, 80, 255),
    '2': (46, 34, 122, 255),
    '3': (68, 52, 164, 255),
    '4': (98, 80, 204, 255),
    '5': (142, 124, 238, 255),
    # eye socket and facial disc (lavender), dark to light
    '6': (12, 8, 40, 255),  # eye socket, deep night
    '7': (112, 102, 200, 255),
    '8': (152, 142, 228, 255),
    '9': (198, 190, 250, 255),
    # belly ramp (soft lilac)
    'a': (72, 62, 152, 255),
    'b': (106, 94, 192, 255),
    'e': (148, 136, 228, 255),
    'f': (194, 184, 250, 255),
    # wing ramp (plum violet)
    'k': (46, 26, 100, 255),
    'K': (76, 42, 136, 255),
    'n': (108, 62, 170, 255),
    'N': (146, 94, 204, 255),
    # specular, bright specular, cool rim
    'g': (206, 202, 255, 255),
    'G': (248, 246, 255, 255),
    'h': (150, 172, 255, 255),
    # gold eye and star-crown ramp
    'O': (255, 212, 92, 255),
    'P': (255, 236, 150, 255),
    'Q': (255, 252, 226, 255),
    'R': (196, 132, 40, 255),
    # stars: bright, dim, faint
    'y': (244, 248, 255, 255),
    'Y': (160, 170, 238, 255),
    'Z': (104, 108, 192, 255),
    # nebula: violet, rose, teal, deep teal
    'v': (156, 98, 238, 255),
    'V': (240, 142, 196, 255),
    'u': (48, 196, 204, 255),
    'U': (30, 130, 156, 255),
    # Lucid cyan #4FE3FF, pale, dark (constellation traces)
    'c': (79, 227, 255, 255),
    'C': (214, 252, 255, 255),
    'd': (28, 112, 150, 255),
    # beak and feet (soft gold)
    'B': (252, 226, 176, 255),
    't': (206, 140, 96, 255),
    # glows and ground shadow
    'H': (160, 108, 255, 64),  # violet halo near
    'I': (70, 200, 220, 30),  # teal halo far
    'z': (0, 0, 0, 96),
    'x': (0, 0, 0, 48),
})


# Soft glyphs are not part of the silhouette: no outline is drawn around them.
SOFT_GLYPHS: Final = frozenset('HIzx')

EYE_HALF_WIDTH: Final = 24.0  # degrees of azimuth
EYE_HALF_HEIGHT: Final = 24.0  # degrees of elevation
FEATHER: Final = '12345'
FACE_DISC: Final = '789'
BELLY: Final = 'abef'
WING: Final = 'kKnN'
SURFACE: Final = frozenset(FEATHER + FACE_DISC + BELLY + WING)

# In a bitmap stamped onto the canvas, this glyph leaves the canvas as it is
CLEAR: Final = '.'

type Cell = tuple[int, int]
type Point = tuple[float, float]
type Vector = tuple[float, float, float]
type Trace = tuple[Cell, ...]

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

    def outline(self, glyph: str = OUTLINE) -> None:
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

    def halo(self, strength: float, *, near: str = 'H', far: str = 'I') -> None:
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


def as_vector(components: Iterable[float]) -> Vector:
    """Return three numbers as a vector.

    Returns:
        The vector.

    """
    first, second, third = components
    return (first, second, third)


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


def world_to_view(*, x: float, y: float, z: float) -> Vector:
    """Apply the camera pitch (looking down). Returns (right, up, toward-viewer) in view space.

    Returns:
        The vector in view space.

    """
    return (x, y * math.cos(PITCH) - z * math.sin(PITCH), y * math.sin(PITCH) + z * math.cos(PITCH))


def view_to_world(*, x: float, y: float, z: float) -> Vector:
    """Undo the camera pitch: a view-space vector back in world space.

    Returns:
        The vector in world space.

    """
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


def shade(ramp: str, normal_view: Vector, *, shift: int = 0) -> str:
    """Pick a ramp glyph for a surface's view-space normal, lit by ``LIGHT``.

    Returns:
        The glyph.

    """
    lambert = max(0.0, dot(normal_view, LIGHT))
    index = min(len(ramp) - 1, max(0, int((AMBIENT + DIFFUSE * lambert) * len(ramp)) + shift))
    return ramp[index]


def ellipsoid_pixels(
    *, center_x: float, center_y: float, radius_x: float, radius_y: float
) -> Iterator[tuple[int, int, Vector]]:
    """Yield (x, y, view-space normal) for each pixel of an ellipsoid seen from the front.

    Yields:
        Each pixel and its normal.

    """
    for y in range(math.floor(center_y - radius_y), math.ceil(center_y + radius_y) + 1):
        for x in range(math.floor(center_x - radius_x), math.ceil(center_x + radius_x) + 1):
            across = (x + 0.5 - center_x) / radius_x
            upward = (center_y - (y + 0.5)) / radius_y
            squared = across * across + upward * upward
            if squared <= 1.0:
                yield x, y, (across, upward, math.sqrt(1.0 - squared))


def project(
    point: Vector, *, center_x: float, center_y: float, radius_x: float, radius_y: float
) -> Vector:
    """World point (unit-sphere space) to screen (x, y) plus view depth.

    Returns:
        Screen x, screen y and the depth.

    """
    view_x, view_y, view_z = world_to_view(x=point[0], y=point[1], z=point[2])
    return center_x + view_x * radius_x, center_y - view_y * radius_y, view_z


def angle_difference(first: float, second: float) -> float:
    """Return the signed difference of two angles in degrees, in -180 to 180.

    Returns:
        The difference.

    """
    return (first - second + 180.0) % 360.0 - 180.0


class Placement(BaseModel):
    """Where a part of the owl sits: the yaw it faces and its ellipsoid on the canvas."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    yaw: float
    center_x: float
    center_y: float
    radius_x: float
    radius_y: float

    def project(self, point: Vector) -> Vector:
        """Return a world point's screen x, screen y and depth on this part.

        Returns:
            Screen x, screen y and the depth.

        """
        return project(
            point,
            center_x=self.center_x,
            center_y=self.center_y,
            radius_x=self.radius_x,
            radius_y=self.radius_y,
        )


# --------------------------------------------------------------------------------------
# Eyes. A name in IRIS_STYLES draws a gold iris (value = pupil radius as a fraction); a name in
# EYE_GLYPHS stamps a 3x5 bitmap on the dark socket ('O P Q R' gold, others literal glyphs).
# --------------------------------------------------------------------------------------
PROCEDURAL_EYES: Final = frozenset({'happy', 'joy', 'closed', 'laugh_left', 'laugh_right'})
ARC_EYES: Final = frozenset({'happy', 'joy', 'closed'})
IRIS_STYLES: Final[dict[str, float]] = {'open': 0.42, 'wide': 0.24, 'big': 0.66, 'tiny': 0.14}
EYE_GLYPHS: Final[dict[str, list[str]]] = {
    'dot': ['...', '...', '.Q.', '...', '...'],
    'line': ['...', '...', 'OOO', '...', '...'],
    'plus': ['...', '.O.', 'OQO', '.O.', '...'],
    'x': ['O.O', '.P.', '.Q.', '.P.', 'O.O'],
    'star': ['.Q.', 'OPO', 'PQP', 'OPO', '.Q.'],
    'spiral': ['OOO', 'O.O', 'OQ.', 'O..', 'OOO'],
    'bang': ['.O.', '.O.', '.P.', '...', '.Q.'],
    'question': ['OPO', '..O', '.O.', '...', '.Q.'],
}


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
    eye_left: str = 'open'  # an IRIS_STYLES or EYE_GLYPHS name, or '' for a dark socket
    eye_right: str = 'open'
    eye_lid: float = 0.0  # 0 open .. 1 closed (lid comes down from the top)
    eye_look_azimuth: float = 0.0  # degrees the eyes glance (moves the sockets)
    eye_look_elevation: float = 0.0
    pupil_offset_x: float = 0.0  # -1..1 pupil shift inside the iris
    pupil_offset_y: float = 0.0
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
    glow: float = 0.6  # outer halo strength 0..1
    gem: float = 0.7  # constellation node brightness 0..1
    star_phase: int = 0  # twinkle: which stars are bright this frame
    star_dim: bool = False  # dim every star (sad, sleepy)
    tuft_lift: float = 0.0  # ear bumps: pixels added to their height (negative lowers)
    tail_sway: float = 0.0  # tail tip pixels shifted sideways (left/right on screen)
    tail_lift: float = 0.0  # tail pixels raised at the tip


# --------------------------------------------------------------------------------------
# Parts
# --------------------------------------------------------------------------------------
BODY_CENTER: Final = (16.0, 20.4)
BODY_RADII: Final = (6.6, 6.3)
HEAD_CENTER: Final = (16.0, 11.4)
HEAD_RADII: Final = (8.2, 7.0)

# Stars dusted on the body and head: (azimuth relative to the part, elevation). They turn with
# the part, so back views show their own stars. Index decides the twinkle phase.
BODY_STARS: Final[tuple[Cell, ...]] = (
    (-52, 30), (-30, 10), (-8, 36), (22, 24), (46, 8), (62, 38), (-70, -6), (14, -30),
    (-40, -34), (36, -24), (80, 14), (-88, 22), (120, 30), (150, 4), (176, 36), (200, 8),
    (226, 30), (250, -10), (-110, 34), (168, -28), (190, -34), (110, -14), (-132, -16),
)  # fmt: skip
HEAD_STARS: Final[tuple[Cell, ...]] = (
    (-62, 44), (-26, 58), (30, 52), (64, 40), (96, 22), (-96, 18), (150, 40), (180, 56),
    (212, 40), (240, 14), (120, 52), (-128, 50),
)  # fmt: skip

# Constellation traces: polylines of (azimuth, elevation) nodes; nodes light up Lucid cyan.
BODY_TRACES: Final[tuple[Trace, ...]] = (
    # chest: a small triangle with a tail down to the belly
    ((-16, 6), (0, 16), (16, 4), (0, -6), (0, -22)),
    # back: a "W" like Cassiopeia with circuit-style jogs, then a trunk down toward the tail
    ((140, 34), (158, 14), (176, 30), (194, 10), (212, 30)),
    ((176, 30), (180, -4), (180, -30)),
)
HEAD_TRACES: Final[tuple[Trace, ...]] = (
    ((150, 50), (180, 40), (210, 50)),
    ((180, 40), (180, 16)),
)

# Stars and traces show only where the part faces the viewer at least this much
STAR_MINIMUM_DEPTH: Final = 0.22
TRACE_MINIMUM_DEPTH: Final = 0.15
NODE_MINIMUM_DEPTH: Final = 0.2
# A star with a plus shape around it: bright, facing the viewer, one star in three
PLUS_STAR_MINIMUM_DEPTH: Final = 0.6
PLUS_STAR_INTERVAL: Final = 3
# Stars twinkle in a cycle of this many phases
TWINKLE_PHASES: Final = 4
DIMMEST_TWINKLE_PHASE: Final = 3
# Trace nodes are pale where the pose's gem is above the first and the node's depth above the second
NODE_GEM_THRESHOLD: Final = 0.7
NODE_DEPTH_THRESHOLD: Final = 0.7
TRACE_STEPS_MINIMUM: Final = 6
TRACE_DEGREES_PER_STEP: Final = 3


def draw_stars(
    canvas: Canvas, pose: Pose, stars: tuple[Cell, ...], *, placement: Placement, step: int
) -> None:
    """Dust a part with twinkling stars (a few of them plus-shaped)."""
    for index, (azimuth, elevation) in enumerate(stars):
        direction = direction_vector(
            azimuth_degrees=placement.yaw + azimuth, elevation_degrees=elevation
        )
        screen_x, screen_y, depth = placement.project(direction)
        if depth < STAR_MINIMUM_DEPTH:
            continue
        cell_x, cell_y = round(screen_x - 0.5), round(screen_y - 0.5)
        if (
            canvas.get(x=cell_x, y=cell_y) not in SURFACE
            or canvas.get(x=cell_x, y=cell_y) in FACE_DISC
        ):
            continue
        twinkle = (index * step + pose.star_phase) % TWINKLE_PHASES
        glyph = 'y' if twinkle == 0 else ('Z' if twinkle == DIMMEST_TWINKLE_PHASE else 'Y')
        if pose.star_dim:
            glyph = 'Z' if twinkle else 'Y'
        canvas.paint(x=cell_x, y=cell_y, glyph=glyph)
        if (
            glyph == 'y'
            and depth > PLUS_STAR_MINIMUM_DEPTH
            and index % PLUS_STAR_INTERVAL == 0
            and not pose.star_dim
        ):  # a little plus-shaped star
            for step_x, step_y in NEIGHBOR_STEPS:
                if canvas.get(x=cell_x + step_x, y=cell_y + step_y) in FEATHER + WING + BELLY:
                    canvas.paint(x=cell_x + step_x, y=cell_y + step_y, glyph='Y')


def _paint_trace_segment(canvas: Canvas, start: Cell, end: Cell, *, placement: Placement) -> None:
    """Paint one dim-cyan segment of a trace between two (azimuth, elevation) nodes."""
    azimuth_a, elevation_a = start
    azimuth_b, elevation_b = end
    steps = max(
        TRACE_STEPS_MINIMUM,
        int(
            max(abs(azimuth_b - azimuth_a), abs(elevation_b - elevation_a)) / TRACE_DEGREES_PER_STEP
        ),
    )
    for step in range(steps + 1):
        fraction = step / steps
        direction = direction_vector(
            azimuth_degrees=placement.yaw + azimuth_a + (azimuth_b - azimuth_a) * fraction,
            elevation_degrees=elevation_a + (elevation_b - elevation_a) * fraction,
        )
        screen_x, screen_y, depth = placement.project(direction)
        cell_x, cell_y = round(screen_x - 0.5), round(screen_y - 0.5)
        if (
            depth > TRACE_MINIMUM_DEPTH
            and canvas.get(x=cell_x, y=cell_y) in SURFACE
            and canvas.get(x=cell_x, y=cell_y) not in FACE_DISC
        ):
            canvas.paint(x=cell_x, y=cell_y, glyph='d')


def draw_traces(
    canvas: Canvas, pose: Pose, traces: tuple[Trace, ...], *, placement: Placement
) -> None:
    """Constellation lines that double as circuit traces: dim cyan lines, Lucid-cyan nodes."""
    nodes: list[tuple[int, int, float]] = []
    for trace in traces:
        for start, end in pairwise(trace):
            _paint_trace_segment(canvas, start, end, placement=placement)
        for azimuth, elevation in trace:
            screen_x, screen_y, depth = placement.project(
                direction_vector(
                    azimuth_degrees=placement.yaw + azimuth, elevation_degrees=elevation
                )
            )
            if depth > NODE_MINIMUM_DEPTH:
                nodes.append((round(screen_x - 0.5), round(screen_y - 0.5), depth))
    for cell_x, cell_y, depth in nodes:
        if canvas.get(x=cell_x, y=cell_y) in SURFACE | {'d'}:
            bright = pose.gem > NODE_GEM_THRESHOLD and depth > NODE_DEPTH_THRESHOLD
            canvas.paint(x=cell_x, y=cell_y, glyph='C' if bright else 'c')


# The ground shadow: below this scale it is skipped; the core ring is where the depth is above
# the second number
SHADOW_MINIMUM_SCALE: Final = 0.05
SHADOW_CORE_DEPTH: Final = 0.55


def draw_shadow(canvas: Canvas, *, center_x: float, scale: float = 1.0) -> None:
    """Soft two-ring ground shadow in the last rows. Paints empty pixels only."""
    if scale <= SHADOW_MINIMUM_SCALE:
        return
    for x, y, normal in ellipsoid_pixels(
        center_x=center_x, center_y=30.8, radius_x=7.4 * scale, radius_y=1.9 * scale
    ):
        canvas.paint(x=x, y=y, glyph='z' if normal[2] > SHADOW_CORE_DEPTH else 'x', only_empty=True)


# Feet show a second toe when the owl faces within this of the viewer or away (|facing x| below)
FRONT_VIEW_FACING: Final = 0.4


def draw_feet(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, bottom: int = 27) -> None:
    """Two small soft-gold feet. Toes point where the owl faces. Draw before the body."""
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
        if abs(facing[0]) < FRONT_VIEW_FACING:  # front or back view: a second toe
            canvas.paint(x=base_x + 1, y=base_y + 1, glyph='B')
            canvas.paint(x=base_x - 1, y=base_y + 1, glyph='B')


class TailShape(BaseModel):
    """Where a tail fans out: its base, the way it travels and spreads, and its length."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    base_x: float
    base_y: float
    travel: Point
    across: Point
    length: float
    front_view: float
    steps: int


# The tail's edge glyph is the darker one beyond this fraction of the half width; its tip feathers
# are lighter beyond the other two
TAIL_EDGE_FRACTION: Final = 0.6
TAIL_TIP_ALONG: Final = 0.7
TAIL_TIP_EDGE_FRACTION: Final = 0.5
# The trace down the tail runs between these fractions of its length; the node sits at the middle
TAIL_TRACE_START: Final = 0.25
TAIL_TRACE_END: Final = 0.95
TAIL_NODE_ALONG: Final = 0.62
TAIL_NODE_REACH: Final = 0.5


def _tail_shape(yaw: float, *, center_x: float, center_y: float) -> TailShape:
    """Work out where a tail fans out, for a facing angle.

    Returns:
        The tail's shape.

    """
    facing = direction_vector(azimuth_degrees=yaw, elevation_degrees=0)
    side_view = abs(facing[0])
    front_view = 1.0 - side_view
    length = 4.6 + 2.6 * side_view
    return TailShape(
        base_x=center_x - facing[0] * 3.2,
        base_y=center_y + 2.8 + 0.6 * front_view,
        travel=(-facing[0] * 0.95, 0.42 + 0.58 * front_view),
        across=(front_view, side_view * 0.9),
        length=length,
        front_view=front_view,
        steps=int(length * 2.2),
    )


def _paint_tail_fan(canvas: Canvas, pose: Pose, shape: TailShape) -> None:
    """Paint the tail's feathers: a rounded fan, darker at the edges."""
    for step in range(shape.steps + 1):
        along = step / shape.steps
        half_width = (1.0 + 2.6 * math.sin(math.pi * min(1.0, along * 0.7 + 0.12))) * (
            0.8 + 0.4 * shape.front_view
        )
        sway = pose.tail_sway * along * along
        for offset in range(-int(half_width * 2), int(half_width * 2) + 1):
            lateral = offset / 2.0
            x = (
                shape.base_x
                + shape.travel[0] * shape.length * along
                + shape.across[0] * (lateral + sway)
            )
            y = (
                shape.base_y
                + shape.travel[1] * shape.length * along
                + shape.across[1] * lateral
                - pose.tail_lift * along
            )
            edge = abs(lateral) / max(half_width, 0.1)
            glyph = '2' if edge > TAIL_EDGE_FRACTION else '3'
            if along > TAIL_TIP_ALONG and edge > TAIL_TIP_EDGE_FRACTION and offset % 2 == 0:
                glyph = '4'
            canvas.paint(x=round(x - 0.5), y=round(y - 0.5), glyph=glyph)


def draw_tail(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """A short rounded fan of feathers with a dim trace down the middle and a star at the tip.

    Seen from the side it trails behind the body; seen from behind it fans out below the body.
    """
    shape = _tail_shape(yaw, center_x=center_x, center_y=center_y)
    _paint_tail_fan(canvas, pose, shape)
    for step in range(
        shape.steps + 1
    ):  # trace down the middle, a Lucid-cyan node, a star at the tip
        along = step / shape.steps
        x = (
            shape.base_x
            + shape.travel[0] * shape.length * along
            + shape.across[0] * pose.tail_sway * along * along
        )
        y = shape.base_y + shape.travel[1] * shape.length * along - pose.tail_lift * along
        cell = (round(x - 0.5), round(y - 0.5))
        if TAIL_TRACE_START < along < TAIL_TRACE_END:
            canvas.paint(x=cell[0], y=cell[1], glyph='d')
        if abs(along - TAIL_NODE_ALONG) < TAIL_NODE_REACH / shape.steps:
            canvas.paint(x=cell[0], y=cell[1], glyph='c')
        if step == shape.steps:
            canvas.paint(x=cell[0], y=cell[1], glyph='y')


# The body's wing band: where on the body a folded wing shows (degrees of elevation and azimuth)
WING_BAND_TOP: Final = 50.0
WING_FEATHER_LINE_TOP: Final = 20.0
# The nebula glow under the wing: teal below the first elevation, violet below the second, rose
# below the third
NEBULA_START: Final = -24.0
NEBULA_TEAL_BELOW: Final = -48.0
NEBULA_VIOLET_BELOW: Final = -36.0


def _nebula_glyph(*, elevation: float, parity: bool, glyph: str) -> str:
    """Return the glow glyph under a folded wing (teal, violet, then rose, going down).

    Returns:
        The glyph.

    """
    if elevation < NEBULA_TEAL_BELOW:
        return 'u' if parity else 'U'
    if elevation < NEBULA_VIOLET_BELOW:
        return 'v' if parity else glyph
    return 'V' if parity else 'v'


def _folded_wing_glyph(
    *, normal: Vector, angles: Point, wing_center: float, cell: Cell, glyph: str
) -> str:
    """Return the glyph of a body pixel once a folded wing at ``wing_center`` is laid over it.

    Returns:
        The wing's glyph where the wing covers the pixel, else ``glyph``.

    """
    azimuth, elevation = angles
    taper = (elevation + 66.0) / 120.0
    if (
        taper > 0.0
        and abs(angle_difference(azimuth, wing_center)) <= 42.0 * math.sqrt(taper)
        and elevation < WING_BAND_TOP
    ):
        feather_line = int((elevation + 66.0) / 11.0) % 2 == 0 and elevation < WING_FEATHER_LINE_TOP
        glyph = shade(WING, normal, shift=-1 if feather_line else 0)
        if elevation < NEBULA_START:  # the nebula glow under the wing: teal, violet, rose
            parity = (cell[0] + cell[1]) % 2 == 0
            glyph = _nebula_glyph(elevation=elevation, parity=parity, glyph=glyph)
    return glyph


def draw_body(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """The torso: indigo feathers, lilac belly, folded wings with a nebula band, stars, traces."""
    radius_x = BODY_RADII[0] + 0.4 * pose.breath
    radius_y = BODY_RADII[1] + 0.25 * pose.breath
    belly_direction = direction_vector(azimuth_degrees=yaw, elevation_degrees=-4)
    belly_cos = math.cos(math.radians(36))
    wing_centers = [yaw + 100.0, yaw - 100.0] if pose.wings == 'folded' else []
    origin_x, origin_y = round(center_x), round(center_y)
    for x, y, normal in ellipsoid_pixels(
        center_x=center_x, center_y=center_y, radius_x=radius_x, radius_y=radius_y
    ):
        world = view_to_world(x=normal[0], y=normal[1], z=normal[2])
        row, column = y - origin_y, x - origin_x
        fleck = row % 3 == 0 and (column + (row // 3) * 2) % 4 == 0
        glyph = shade(FEATHER, normal, shift=-1 if fleck else 0)
        if dot(world, belly_direction) > belly_cos:
            glyph = shade(BELLY, normal, shift=-1 if fleck else 0)
        azimuth = math.degrees(math.atan2(world[0], world[2]))
        elevation = math.degrees(math.asin(max(-1.0, min(1.0, world[1]))))
        for wing_center in wing_centers:
            glyph = _folded_wing_glyph(
                normal=normal,
                angles=(azimuth, elevation),
                wing_center=wing_center,
                cell=(x, y),
                glyph=glyph,
            )
        canvas.paint(x=x, y=y, glyph=glyph)
    placement = Placement(
        yaw=yaw, center_x=center_x, center_y=center_y, radius_x=radius_x, radius_y=radius_y
    )
    draw_stars(canvas, pose, BODY_STARS, placement=placement, step=3)
    draw_traces(canvas, pose, BODY_TRACES, placement=placement)


# --------------------------------------------------------------------------------------
# Wings
# --------------------------------------------------------------------------------------
# A wing's chord fractions where its glyph changes (N, n, K), and the fraction of the way to the
# trailing edge at which the rim starts
WING_BAND_FIRST: Final = 0.12
WING_BAND_SECOND: Final = 0.42
WING_BAND_THIRD: Final = 0.66
WING_RIM_WIDTH: Final = 0.14
WING_SCALLOP_SPLIT: Final = 0.5
# Stars on a wing: between these chord fractions, every 17th sample
WING_STAR_FIRST: Final = 0.3
WING_STAR_LAST: Final = 0.62
WING_STAR_SPACING: Final = 17
# Wings seen mostly from the side (|sin yaw| above this) are drawn as levers
SIDE_VIEW_SINE: Final = 0.5
# A wing is behind the body when its depth is at most this
WING_BEHIND_DEPTH: Final = 0.3
# Spread wings: the scalloped trailing edge ends here along the span, at this chord fraction
SPREAD_SCALLOP_END: Final = 0.96
SPREAD_TIP_EDGE: Final = 0.5
SIDE_SCALLOP_END: Final = 0.95
SIDE_TIP_EDGE: Final = 0.45
SIDE_NEAR_SINE: Final = 0.3
FEATHER_COUNT: Final = 4


def _wing_glyph(*, chord_fraction: float, span_fraction: float, edge: float, near: bool) -> str:
    """Return the glyph at a point of a wing: darker toward the trailing edge, a glowing rim.

    Returns:
        The glyph.

    """
    if chord_fraction < WING_BAND_FIRST:
        return 'N'
    if chord_fraction < WING_BAND_SECOND:
        return 'n'
    if chord_fraction < WING_BAND_THIRD:
        return 'K'
    if chord_fraction < edge - WING_RIM_WIDTH:
        return 'V' if span_fraction < WING_SCALLOP_SPLIT else 'v'
    return 'u' if near else 'U'  # the rim of the wing glows teal


def _star_on_wing(*, chord_fraction: float, sample: int, star_phase: int) -> str | None:
    """Return the star glyph a wing sample gets, or None when it gets none.

    Returns:
        The glyph or None.

    """
    if WING_STAR_FIRST < chord_fraction < WING_STAR_LAST and sample % WING_STAR_SPACING == 0:
        return 'y' if star_phase % 2 == 0 else 'Y'
    return None


def _interpolate(first: Vector, second: Vector, fraction: float) -> Vector:
    """Return the point ``fraction`` of the way from ``first`` to ``second``.

    Returns:
        The point.

    """
    return as_vector(first[index] + (second[index] - first[index]) * fraction for index in range(3))


class SpreadWingFrame(BaseModel):
    """The four corners of a spread wing in world space, and its size."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    leading_root: Vector
    trailing_root: Vector
    leading_tip: Vector
    trailing_tip: Vector
    span: float
    chord: float


def _spread_wing_frame(yaw: float, pose: Pose, side: int) -> SpreadWingFrame:
    """Place a spread wing's corners for a facing angle and a side.

    Returns:
        The frame.

    """
    radians = math.radians(yaw)
    facing = (math.sin(radians), 0.0, math.cos(radians))
    lateral = (math.cos(radians) * side, 0.0, -math.sin(radians) * side)
    angle = math.radians(pose.wing_angle)
    up = (0.0, 1.0, 0.0)
    span, chord = pose.wing_span, pose.wing_chord
    shoulder = as_vector(lateral[axis] * 4.6 + up[axis] * 2.4 for axis in range(3))
    tip_direction = as_vector(
        lateral[axis] * math.cos(angle) + up[axis] * math.sin(angle) for axis in range(3)
    )
    tip = as_vector(
        shoulder[axis] + tip_direction[axis] * span + facing[axis] * pose.wing_sweep
        for axis in range(3)
    )

    def point(base: Vector, along: float) -> Vector:
        return as_vector(base[axis] + facing[axis] * along for axis in range(3))

    return SpreadWingFrame(
        leading_root=point(shoulder, 1.2),
        trailing_root=point(shoulder, -chord),
        leading_tip=point(tip, 0.4),
        trailing_tip=point(tip, -chord * 0.55),
        span=span,
        chord=chord,
    )


def _spread_wing_cells(
    frame: SpreadWingFrame, pose: Pose, *, center_x: float, center_y: float
) -> Iterator[tuple[int, int, str]]:
    """Yield (x, y, glyph) for each sample of a spread wing, in painting order.

    Yields:
        Each pixel and its glyph.

    """
    span_steps = max(10, int(frame.span * 3.5))
    chord_steps = max(8, int(frame.chord * 3.5))
    for span_index in range(span_steps + 1):
        span_fraction = span_index / span_steps
        # rounded scalloped trailing edge: each feather ends in a soft arch toward the wing tip
        edge = (
            0.66 + 0.34 * abs(math.sin(math.pi * span_fraction * FEATHER_COUNT))
            if span_fraction < SPREAD_SCALLOP_END
            else SPREAD_TIP_EDGE
        )
        lead = _interpolate(frame.leading_root, frame.leading_tip, span_fraction)
        trail = _interpolate(frame.trailing_root, frame.trailing_tip, span_fraction)
        for chord_index in range(chord_steps + 1):
            chord_fraction = chord_index / chord_steps
            if chord_fraction > edge:
                continue
            world = _interpolate(lead, trail, chord_fraction)
            view_x, view_y, _ = world_to_view(x=world[0], y=world[1], z=world[2])
            view_y -= (
                chord_fraction * frame.chord * 0.62
            )  # feathers hang in screen space so an edge-on wing keeps a width
            glyph = _wing_glyph(
                chord_fraction=chord_fraction, span_fraction=span_fraction, edge=edge, near=True
            )
            star = _star_on_wing(
                chord_fraction=chord_fraction,
                sample=span_index * 5 + chord_index * 3,
                star_phase=pose.star_phase,
            )
            yield (
                round(center_x + view_x - 0.5),
                round(center_y - view_y - 0.5),
                star or glyph,
            )


class SideWingFrame(BaseModel):
    """A side-view wing's lever: where it pivots, which way it points and how big it is."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    axis: Point
    perpendicular: Point
    root: Point
    span: float
    chord: float
    near: bool


def _side_wing_frame(
    yaw: float, pose: Pose, side: int, *, center_x: float, center_y: float
) -> SideWingFrame:
    """Place a side-view wing's lever for a facing angle and a side.

    Returns:
        The frame.

    """
    sine = math.sin(math.radians(yaw))
    back = -1.0 if sine > 0 else 1.0  # screen x direction away from where the owl faces
    near = -sine * side > 0.0 or abs(sine) < SIDE_NEAR_SINE
    angle = math.radians(pose.wing_angle + (0.0 if near else 18.0))
    span = pose.wing_span * 1.15 * (1.0 if near else 0.82)
    chord = pose.wing_chord * (1.0 if near else 0.85)
    bias_x, bias_y = back * (math.cos(angle) + 0.4), -math.sin(angle)
    length = math.hypot(bias_x, bias_y)
    axis = (bias_x / length, bias_y / length)
    perpendicular = (axis[1], -axis[0])
    if perpendicular[0] * back + perpendicular[1] * 0.3 < 0.0:
        perpendicular = (-perpendicular[0], -perpendicular[1])
    root = (
        center_x + back * 1.5 + (0.0 if near else back * 0.5),
        center_y - 2.4 - (0.0 if near else 1.5),
    )
    return SideWingFrame(
        axis=axis, perpendicular=perpendicular, root=root, span=span, chord=chord, near=near
    )


def _side_wing_cells(frame: SideWingFrame, pose: Pose) -> Iterator[tuple[int, int, str]]:
    """Yield (x, y, glyph) for each sample of a side-view wing, in painting order.

    Yields:
        Each pixel and its glyph.

    """
    steps_along = max(12, int(frame.span * 4))
    steps_across = max(8, int(frame.chord * 4))
    for along_index in range(steps_along + 1):
        span_fraction = along_index / steps_along
        edge = (
            0.62 + 0.38 * abs(math.sin(math.pi * span_fraction * FEATHER_COUNT))
            if span_fraction < SIDE_SCALLOP_END
            else SIDE_TIP_EDGE
        )
        width = frame.chord * (1.0 - 0.35 * span_fraction)
        for across_index in range(steps_across + 1):
            chord_fraction = across_index / steps_across
            if chord_fraction > edge:
                continue
            x = (
                frame.root[0]
                + frame.axis[0] * frame.span * span_fraction
                + frame.perpendicular[0] * width * (chord_fraction - 0.25)
            )
            y = (
                frame.root[1]
                + frame.axis[1] * frame.span * span_fraction
                + frame.perpendicular[1] * width * (chord_fraction - 0.25)
            )
            glyph = _wing_glyph(
                chord_fraction=chord_fraction,
                span_fraction=span_fraction,
                edge=edge,
                near=frame.near,
            )
            if not frame.near and glyph in 'NnK':
                glyph = WING[max(0, WING.index(glyph) - 1)]
            if frame.near:
                glyph = (
                    _star_on_wing(
                        chord_fraction=chord_fraction,
                        sample=along_index * 5 + across_index * 3,
                        star_phase=pose.star_phase,
                    )
                    or glyph
                )
            yield round(x - 0.5), round(y - 0.5), glyph


def _wing(canvas: Canvas, yaw: float, pose: Pose, side: int, *, center: Point) -> None:
    """Paint one spread wing: as a lever in side views, as a 3D wing otherwise."""
    center_x, center_y = center
    if abs(math.sin(math.radians(yaw))) > SIDE_VIEW_SINE:
        side_frame = _side_wing_frame(yaw, pose, side, center_x=center_x, center_y=center_y)
        cells = _side_wing_cells(side_frame, pose)
    else:
        cells = _spread_wing_cells(
            _spread_wing_frame(yaw, pose, side), pose, center_x=center_x, center_y=center_y
        )
    for x, y, glyph in cells:
        canvas.paint(x=x, y=y, glyph=glyph)


def draw_wings_behind(
    canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float
) -> None:
    """Spread wings that sit behind the body (draw before draw_body)."""
    if pose.wings != 'spread':
        return
    radians = math.radians(yaw)
    for side in (-1, 1):
        depth = -math.sin(radians) * side
        if depth <= WING_BEHIND_DEPTH:
            _wing(canvas, yaw, pose, side, center=(center_x, center_y))


def draw_wings_front(
    canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float
) -> None:
    """Spread wings that sit in front of the body (draw after draw_body)."""
    if pose.wings != 'spread':
        return
    radians = math.radians(yaw)
    for side in (-1, 1):
        depth = -math.sin(radians) * side
        if depth > WING_BEHIND_DEPTH:
            _wing(canvas, yaw, pose, side, center=(center_x, center_y))


# --------------------------------------------------------------------------------------
# Head
# --------------------------------------------------------------------------------------
EAR_BUMP_AZIMUTH: Final = 58.0
EAR_BUMP_ELEVATION: Final = 50.0
CROWN_ELEVATION: Final = 84.0
EAR_HEIGHT: Final = 4.0
CROWN_TOP_ROW: Final = 2


def _paint_ear_bumps(
    canvas: Canvas, yaw: float, pose: Pose, *, placement: Placement, behind: bool
) -> None:
    """Paint the two small rounded ear bumps (those behind the head, or those in front)."""
    height = max(1, round(EAR_HEIGHT + pose.tuft_lift))
    for side in (-1, 1):
        direction = direction_vector(
            azimuth_degrees=yaw + side * EAR_BUMP_AZIMUTH, elevation_degrees=EAR_BUMP_ELEVATION
        )
        base_x, base_y, depth = placement.project(direction)
        if (depth < 0.0) != behind:
            continue
        cell_x, cell_y = round(base_x - 0.5), round(base_y - 0.5) + 1
        peak = min(height, cell_y - 2)
        for rise in range(peak + 1):
            columns = (0,) if rise == peak else (-1, 0, 1)
            for column in columns:
                glyph = '5' if column < 0 else ('3' if column > 0 else '4')
                if rise == peak:
                    glyph = '4'
                canvas.paint(x=cell_x + column, y=cell_y - rise, glyph=glyph)


def _paint_crown_star(canvas: Canvas, yaw: float, pose: Pose, *, placement: Placement) -> None:
    """Paint the crown star between the ears: a plus of pale star pixels."""
    top_x, top_y, _depth = placement.project(
        direction_vector(azimuth_degrees=yaw, elevation_degrees=CROWN_ELEVATION)
    )
    cell_x, cell_y = (
        round(top_x - 0.5),
        max(CROWN_TOP_ROW, round(top_y - 0.5) - 1 - int(max(0.0, pose.tuft_lift))),
    )
    canvas.paint(x=cell_x, y=cell_y, glyph='y')
    for step_x, step_y in ((1, 0), (-1, 0), (0, 1)):
        canvas.paint(x=cell_x + step_x, y=cell_y + step_y, glyph='Y')


def _ears(canvas: Canvas, yaw: float, pose: Pose, *, placement: Placement, behind: bool) -> None:
    """Two small rounded ear bumps and, between them, a star at the crown."""
    _paint_ear_bumps(canvas, yaw, pose, placement=placement, behind=behind)
    if not behind:
        _paint_crown_star(canvas, yaw, pose, placement=placement)


# The iris glyphs: the pupil is where the distance is within the style's radius; the glyph is
# gold below this, deep gold otherwise, and pale at the upper left
IRIS_GOLD_LIMIT: Final = 0.9
PUPIL_REACH: Final = 0.45
# Eyes need at least this much depth to show; a lid this closed shuts the eye
EYE_MINIMUM_DEPTH: Final = 0.25
EYE_SHUT_LID: Final = 0.95
NO_LID: Final = -99
# Eye socket: inside the eye's ellipse is the socket, inside the larger ring its rim; the face is
# only drawn within this many degrees of the head's facing
EYE_RING_DISTANCE: Final = 1.55
FACE_VISIBLE_DEGREES: Final = 90
# The facial disc's half width and half height in degrees, and where its center sits
DISC_HALF_WIDTH: Final = 62.0
DISC_HALF_HEIGHT: Final = 40.0
DISC_CENTER_ELEVATION: Final = 2.0
# Rim light and glint on the head's feathers: (z limit, x or dot limit, y limit) per glyph
RIM_DEPTH_LIMIT: Final = 0.3
RIM_SIDE_LIMIT: Final = 0.3
RIM_UNDER_LIMIT: Final = -0.1
GLINT_DEPTH_LIMIT: Final = 0.42
GLINT_LIGHT_LIMIT: Final = 0.62
GLINT_UP_LIMIT: Final = 0.15
# Eyes of these widths: columns of the 3-wide eye bitmap kept
BITMAP_EYE_COLUMNS: Final = {3: [0, 1, 2], 2: [0, 2], 1: [1]}
BITMAP_EYE_MAXIMUM_WIDTH: Final = 3
# A closed arc eye is inset on wide sockets
ARC_EYE_INSET_WIDTH: Final = 5


def _iris(canvas: Canvas, cells: set[Cell], pupil: float, pose: Pose) -> None:
    """Paint a gold iris on a socket's cells, with a pupil and a glint."""
    columns = [x for x, _ in cells]
    rows = [y for _, y in cells]
    center_x, center_y = (min(columns) + max(columns)) / 2.0, (min(rows) + max(rows)) / 2.0
    radius_x, radius_y = (
        max(1.0, (max(columns) - min(columns) + 1) / 2.0),
        max(1.0, (max(rows) - min(rows) + 1) / 2.0),
    )
    pupil_x = center_x + pose.pupil_offset_x * radius_x * PUPIL_REACH
    pupil_y = center_y + pose.pupil_offset_y * radius_y * PUPIL_REACH
    nearest = min(cells, key=lambda cell: math.hypot(cell[0] - pupil_x, cell[1] - pupil_y))
    highlight = min(cells, key=lambda cell: cell[0] + cell[1] * 1.3)
    for x, y in cells:
        distance = math.hypot((x - pupil_x) / radius_x, (y - pupil_y) / radius_y)
        if distance <= pupil:
            glyph = '6'
        else:
            glyph = 'O' if (x - center_x) + (y - center_y) < IRIS_GOLD_LIMIT else 'R'
            if y < center_y - 0.4 and x < center_x + 0.6:
                glyph = 'P'
        canvas.paint(x=x, y=y, glyph=glyph)
    canvas.paint(x=nearest[0], y=nearest[1], glyph='6')
    canvas.paint(x=highlight[0], y=highlight[1], glyph='Q')


def _closed_eye(canvas: Canvas, cells: set[Cell], style: str) -> None:
    """Procedural eye shapes that scale with the socket: ^ (happy), > or < (laugh), a closed arc."""
    columns = [x for x, _ in cells]
    rows = [y for _, y in cells]
    left, right, top, bottom = min(columns), max(columns), min(rows), max(rows)
    for x, y in cells:
        canvas.paint(x=x, y=y, glyph='8')
    width, height = right - left + 1, bottom - top + 1
    if style in ARC_EYES:
        inset = 1 if style != 'closed' and width >= ARC_EYE_INSET_WIDTH else 0
        for column in range(inset, width - inset):
            fraction = (column - inset + 0.5) / (width - 2 * inset)
            lift = round(math.sin(math.pi * fraction) * (height - 1) * 0.65)
            row = (
                bottom - lift
                if style != 'closed'
                else top + 1 + round((1.0 - math.sin(math.pi * fraction)) * (height - 2) * 0.6)
            )
            canvas.paint(x=left + column, y=row, glyph='O' if style != 'closed' else '2')
            if style != 'closed':
                canvas.paint(x=left + column, y=row + 1, glyph='R')
            if style == 'joy' and column == width // 2:
                canvas.paint(x=left + column, y=row - 1, glyph='Q')
    else:  # laugh: '>' on the left eye, '<' on the right, points toward the beak
        pointing_right = style == 'laugh_left'
        middle = (top + bottom) / 2.0
        for row in range(top, bottom + 1):
            reach = (1.0 - abs(row - middle) / max(1.0, middle - top + 0.5)) * (width - 1)
            column = left + round(reach) if pointing_right else right - round(reach)
            canvas.paint(x=column, y=row, glyph='O')
            canvas.paint(x=column - (1 if pointing_right else -1), y=row, glyph='R')


def _head_surface_glyph(
    *, normal: Vector, azimuth: float, elevation: float, head_yaw: float, fleck: bool
) -> str:
    """Return a head pixel's feather or facial-disc glyph.

    Returns:
        The glyph.

    """
    glyph = shade(FEATHER, normal, shift=-1 if fleck else 0)
    # the round facial disc: lavender, centered on where the face looks
    disc_azimuth = angle_difference(azimuth, head_yaw) * math.cos(math.radians(elevation))
    if (disc_azimuth / DISC_HALF_WIDTH) ** 2 + (
        (elevation - DISC_CENTER_ELEVATION) / DISC_HALF_HEIGHT
    ) ** 2 <= 1.0 and abs(angle_difference(azimuth, head_yaw)) < FACE_VISIBLE_DEGREES:
        glyph = shade(FACE_DISC, normal)
    return glyph


def _eye_rings(
    *, azimuth: float, elevation: float, head_yaw: float, eye_azimuth: float, eye_elevation: float
) -> list[tuple[int, str]]:
    """Return which eye (0 left, 1 right) a head pixel touches, and the glyph it gets.

    Returns:
        (eye index, glyph) pairs: '6' for the socket, '2' for its rim.

    """
    hits: list[tuple[int, str]] = []
    for index, side in enumerate((-1, 1)):
        offset_azimuth = angle_difference(azimuth, head_yaw + side * eye_azimuth) * math.cos(
            math.radians(elevation)
        )
        offset_elevation = elevation - eye_elevation
        distance = (offset_azimuth / EYE_HALF_WIDTH) ** 2 + (
            offset_elevation / EYE_HALF_HEIGHT
        ) ** 2
        facing = abs(angle_difference(azimuth, head_yaw)) < FACE_VISIBLE_DEGREES
        if distance <= 1.0 and facing:
            hits.append((index, '6'))
        elif distance <= EYE_RING_DISTANCE and facing:
            hits.append((index, '2'))
    return hits


def _rim_lit_glyph(glyph: str, normal: Vector) -> str:
    """Return a feather glyph with the cool rim light or the specular glint on it, if it earns one.

    Returns:
        The glyph.

    """
    if (
        glyph in FEATHER
        and normal[2] < RIM_DEPTH_LIMIT
        and normal[0] > RIM_SIDE_LIMIT
        and normal[1] < RIM_UNDER_LIMIT
    ):
        return 'h'
    if (
        glyph in FEATHER
        and normal[2] < GLINT_DEPTH_LIMIT
        and dot(normal, LIGHT) > GLINT_LIGHT_LIMIT
        and normal[1] > GLINT_UP_LIMIT
    ):
        return 'g'
    return glyph


def _paint_head_surface(
    canvas: Canvas,
    *,
    placement: Placement,
    eye_azimuth: float,
    eye_elevation: float,
) -> list[set[Cell]]:
    """Paint the head's ellipsoid: feathers, the facial disc and the eye sockets.

    Returns:
        The two eye sockets' cells (left, right).
    """
    sockets: list[set[Cell]] = [set(), set()]
    origin_x, origin_y = round(placement.center_x), round(placement.center_y)
    for x, y, normal in ellipsoid_pixels(
        center_x=placement.center_x,
        center_y=placement.center_y,
        radius_x=placement.radius_x,
        radius_y=placement.radius_y,
    ):
        world = view_to_world(x=normal[0], y=normal[1], z=normal[2])
        elevation = math.degrees(math.asin(max(-1.0, min(1.0, world[1]))))
        azimuth = math.degrees(math.atan2(world[0], world[2]))
        row, column = y - origin_y, x - origin_x
        fleck = row % 3 == 0 and (column + (row // 3) * 2 + 1) % 4 == 0
        glyph = _head_surface_glyph(
            normal=normal,
            azimuth=azimuth,
            elevation=elevation,
            head_yaw=placement.yaw,
            fleck=fleck,
        )
        for index, ring_glyph in _eye_rings(
            azimuth=azimuth,
            elevation=elevation,
            head_yaw=placement.yaw,
            eye_azimuth=eye_azimuth,
            eye_elevation=eye_elevation,
        ):
            glyph = ring_glyph
            if ring_glyph == '6':
                sockets[index].add((x, y))
        canvas.paint(x=x, y=y, glyph=_rim_lit_glyph(glyph, normal))
    return sockets


FALSE_FACE_MINIMUM_DEPTH: Final = 0.4


def _paint_false_face(canvas: Canvas, *, placement: Placement) -> None:
    """Paint the "false face" owls wear on the back of the head: two pale watchful spots."""
    for side in (-1, 1):
        spot_x, spot_y, depth = placement.project(
            direction_vector(
                azimuth_degrees=placement.yaw + 180.0 + side * 26.0, elevation_degrees=2.0
            )
        )
        if depth > FALSE_FACE_MINIMUM_DEPTH:
            cell_x, cell_y = round(spot_x - 0.5), round(spot_y - 0.5)
            canvas.bitmap(rows=['.g.', '919', '.9.'], x=cell_x - 1, y=cell_y - 1)


def _stamp_eye_bitmap(
    canvas: Canvas, bitmap_rows: list[str], *, center_screen: Vector, open_cells: set[Cell]
) -> None:
    """Stamp an eye bitmap on the socket, squashed to fewer columns when the eye turns away."""
    width = max(1, min(BITMAP_EYE_MAXIMUM_WIDTH, round(3 * center_screen[2] * 1.1)))
    columns = BITMAP_EYE_COLUMNS[width]
    squashed = [''.join(row[column] for column in columns) for row in bitmap_rows]
    left = round(center_screen[0] - width / 2.0)
    top_row = round(center_screen[1] - 2.5)
    canvas.bitmap(rows=squashed, x=left, y=top_row, clip=open_cells)


def _paint_eye(
    canvas: Canvas,
    pose: Pose,
    *,
    eye: tuple[str, set[Cell], Vector],
    eye_glyphs: Mapping[str, list[str]],
) -> None:
    """Paint one eye in its socket: the lid, then an arc, an iris or a stamped bitmap.

    ``eye`` is the eye's style name, its socket's cells and where its center falls on screen.
    """
    style, socket, center_screen = eye
    rows = [y for _, y in socket]
    top, bottom = min(rows), max(rows)
    lid_limit: float = top + (bottom - top + 1) * pose.eye_lid if pose.eye_lid > 0.0 else NO_LID
    open_cells = {cell for cell in socket if cell[1] >= lid_limit}
    shown_style = style
    if pose.eye_lid >= EYE_SHUT_LID:  # fully shut: a soft closed-eye arc on the disc
        open_cells, shown_style, lid_limit = set(socket), 'closed', NO_LID
    for x, y in socket:
        if y < lid_limit:
            canvas.paint(x=x, y=y, glyph='8' if y < lid_limit - 1 else '2')
    if open_cells and shown_style in PROCEDURAL_EYES:
        _closed_eye(canvas, open_cells, shown_style)
    elif open_cells and shown_style in IRIS_STYLES:
        _iris(canvas, open_cells, IRIS_STYLES[shown_style], pose)
    elif open_cells and shown_style in eye_glyphs:
        _stamp_eye_bitmap(
            canvas,
            eye_glyphs[shown_style],
            center_screen=center_screen,
            open_cells=open_cells,
        )


# The beak: shown where the depth is above the first; a two-pixel beak facing the viewer above
# the second; a wedge in profile gets a longer tip below the third
BEAK_MINIMUM_DEPTH: Final = 0.15
BEAK_FRONT_DEPTH: Final = 0.7
BEAK_PROFILE_DEPTH: Final = 0.45


def _paint_beak(canvas: Canvas, pose: Pose, *, placement: Placement) -> None:
    """Paint the beak: two pixels facing the viewer, a wedge in profile, plus an open lower beak."""
    beak_direction = direction_vector(
        azimuth_degrees=placement.yaw, elevation_degrees=-12.0 + pose.head_nod
    )
    base_x, base_y, depth = placement.project(beak_direction)
    if depth <= BEAK_MINIMUM_DEPTH:
        return
    cell_x, cell_y = round(base_x - 0.5), round(base_y - 0.5)
    if depth > BEAK_FRONT_DEPTH:  # facing the viewer: a two-pixel beak
        canvas.paint(x=cell_x, y=cell_y, glyph='B')
        canvas.paint(x=cell_x - 1, y=cell_y, glyph='B')
        canvas.paint(x=cell_x, y=cell_y + 1, glyph='t')
        canvas.paint(x=cell_x - 1, y=cell_y + 1, glyph='t')
    else:  # three-quarter or profile: a little wedge pointing outward
        outward = 1 if base_x >= placement.center_x else -1
        canvas.paint(x=cell_x, y=cell_y, glyph='B')
        canvas.paint(x=cell_x + outward, y=cell_y, glyph='B')
        canvas.paint(x=cell_x, y=cell_y + 1, glyph='t')
        if depth < BEAK_PROFILE_DEPTH:
            canvas.paint(x=cell_x + outward * 2, y=cell_y + 1, glyph='t')
    for gap in range(pose.beak_open):
        canvas.paint(x=cell_x, y=cell_y + 2 + gap, glyph='o')
        canvas.paint(x=cell_x - 1, y=cell_y + 2 + gap, glyph='o')


def draw_head(
    canvas: Canvas, yaw: float, pose: Pose, *, center: Point, eye_glyphs: Mapping[str, list[str]]
) -> None:
    """Head: indigo feathers, round lavender disc, big gold eyes, small beak, ears, stars."""
    # The head turns about 30 degrees toward the viewer so side views still show a cheek and an eye.
    center_x, center_y = center
    head_yaw = yaw + pose.head_turn - 30.0 * math.sin(math.radians(yaw))
    placement = Placement(
        yaw=head_yaw,
        center_x=center_x,
        center_y=center_y,
        radius_x=HEAD_RADII[0],
        radius_y=HEAD_RADII[1],
    )
    _ears(canvas, head_yaw, pose, placement=placement, behind=True)
    eye_azimuth = 34.0
    eye_elevation = 2.0 + pose.head_nod
    eye_directions = [
        direction_vector(
            azimuth_degrees=head_yaw + side * eye_azimuth + pose.eye_look_azimuth,
            elevation_degrees=eye_elevation + pose.eye_look_elevation,
        )
        for side in (-1, 1)
    ]
    sockets = _paint_head_surface(
        canvas, placement=placement, eye_azimuth=eye_azimuth, eye_elevation=eye_elevation
    )
    _paint_false_face(canvas, placement=placement)
    draw_stars(canvas, pose, HEAD_STARS, placement=placement, step=5)
    draw_traces(canvas, pose, HEAD_TRACES, placement=placement)
    for index, style in enumerate((pose.eye_left, pose.eye_right)):
        center_screen = placement.project(eye_directions[index])
        socket = sockets[index]
        if not socket or center_screen[2] < EYE_MINIMUM_DEPTH:
            continue
        _paint_eye(canvas, pose, eye=(style, socket, center_screen), eye_glyphs=eye_glyphs)
    _paint_beak(canvas, pose, placement=placement)
    _ears(canvas, head_yaw, pose, placement=placement, behind=False)


# --------------------------------------------------------------------------------------
# The whole owl
# --------------------------------------------------------------------------------------
# The owl faces away when the cosine of its yaw is below the first; the tail is drawn behind the
# body unless it faces away or nearly front or back (above the second); wings go over the head
# when the cosine is below the third
FACING_AWAY_COSINE: Final = -0.2
TAIL_HIDDEN_COSINE: Final = 0.9
WINGS_OVER_HEAD_COSINE: Final = 0.2


def draw_owl(
    direction: str,
    pose: Pose | None = None,
    *,
    finalize: bool = True,
    eye_glyphs: Mapping[str, list[str]] = EYE_GLYPHS,
) -> Canvas:
    """Draw the whole owl facing `direction` ('s', 'se', ..., 'sw').

    With finalize=False the outline, halo and shadow are skipped so a module can add props first;
    then call finalize_canvas(canvas, pose). ``eye_glyphs`` holds the eye shapes the pose's
    eyes may name (a module with shapes of its own passes the owl's plus its own).

    Returns:
        The canvas.
    """
    pose = pose or Pose()
    yaw = YAW[direction]
    canvas = Canvas()
    body_x = BODY_CENTER[0] + pose.body_offset_x
    body_y = BODY_CENTER[1] + pose.body_offset_y
    head_x = HEAD_CENTER[0] + pose.body_offset_x + pose.head_offset_x
    head_y = HEAD_CENTER[1] + pose.body_offset_y + pose.head_offset_y
    facing_away = math.cos(math.radians(yaw)) < FACING_AWAY_COSINE
    draw_wings_behind(canvas, yaw, pose, center_x=body_x, center_y=body_y)
    if not facing_away and abs(math.cos(math.radians(yaw))) < TAIL_HIDDEN_COSINE:
        draw_tail(canvas, yaw, pose, center_x=body_x, center_y=body_y)
    if pose.feet:
        draw_feet(canvas, yaw, pose, center_x=body_x, bottom=round(body_y + BODY_RADII[1]))
    draw_body(canvas, yaw, pose, center_x=body_x, center_y=body_y)
    if facing_away:
        draw_tail(canvas, yaw, pose, center_x=body_x, center_y=body_y)
    # toward the viewer, the head stays in front
    wings_over_head = math.cos(math.radians(yaw)) < WINGS_OVER_HEAD_COSINE
    if not wings_over_head:
        draw_wings_front(canvas, yaw, pose, center_x=body_x, center_y=body_y)
    draw_head(canvas, yaw, pose, center=(head_x, head_y), eye_glyphs=eye_glyphs)
    if wings_over_head:
        draw_wings_front(canvas, yaw, pose, center_x=body_x, center_y=body_y)
    if finalize:
        finalize_canvas(canvas, pose)
    return canvas


def finalize_canvas(canvas: Canvas, pose: Pose | None = None) -> None:
    """Outline, halo and ground shadow. Call once, after any props have been drawn."""
    pose = pose or Pose()
    canvas.outline()
    canvas.halo(pose.glow)
    draw_shadow(canvas, center_x=16.0 + pose.shadow_offset_x, scale=pose.shadow)


def owl_rows(direction: str, pose: Pose | None = None) -> list[str]:
    """Convenience: the finished frame as 32 strings.

    Returns:
        The rows.
    """
    return draw_owl(direction, pose).rows()
