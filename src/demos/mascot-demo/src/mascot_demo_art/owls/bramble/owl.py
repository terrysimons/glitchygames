"""Bramble: palette and drawing API for the 32x32 glyph-grid owl.

Design: a round, gentle, tawny-style druid owl. Bark-brown feathers with vertical ridges and
patches of moss across the shoulders and crown, a cream belly streaked like birch, a big round
head with a pale facial disc and warm amber eyes, two forked twig antlers with leaves instead
of ear tufts, a small glowing mushroom on each shoulder (one big, one small), and a tail of
fiber-optic roots whose cyan light pulses toward the tips. A little Lucid-cyan sprout sits on
the chest and a dotted cyan fiber runs down the back.

Everything is a function of a yaw angle. The body and head are shaded ellipsoids lit from the
upper left, and every part (eyes, belly, wings, beak, antlers, mushrooms, cloak, roots) is
placed on the sphere by angle, so the eight directions come from one code path and cannot
drift apart. The structure (Pose model, 3D-by-angle drawing, wing code) follows the pipeline
of the earlier owls in this folder (Hertz's owl.py in particular); the drawing is Bramble's own.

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

# glyph: (red, green, blue, alpha). Bark and moss, amber eyes, cyan fiber light.
PALETTE: Final[Mapping[str, tuple[int, int, int, int]]] = MappingProxyType({
    '@': (255, 0, 255, 255),  # transparency key
    'o': (24, 14, 10, 255),  # outline (dark umber)
    # bark feather ramp, dark to light
    '1': (46, 28, 18, 255),
    '2': (74, 48, 30, 255),
    '3': (106, 72, 42, 255),
    '4': (140, 100, 60, 255),
    '5': (178, 134, 84, 255),
    # eye socket and facial disc (tan rings around the eyes)
    '6': (26, 14, 10, 255),  # eye socket, dark
    '7': (84, 58, 36, 255),  # disc rim dark
    '8': (130, 96, 62, 255),  # disc rim mid
    '9': (190, 152, 102, 255),  # disc rim lit
    # belly ramp, dark to light (cream birch)
    'a': (126, 96, 62, 255),
    'b': (170, 136, 92, 255),
    'e': (214, 186, 136, 255),
    'f': (242, 224, 178, 255),
    # moss and leaf ramp (wings, shoulders, crown)
    'k': (24, 54, 32, 255),
    'K': (42, 90, 42, 255),
    'n': (74, 134, 54, 255),
    'N': (126, 184, 80, 255),
    # small highlights
    'g': (216, 234, 172, 255),  # pale leaf (specular fringe, tears, leaf tips)
    'G': (250, 250, 232, 255),  # specular
    'h': (96, 164, 118, 255),  # cool green rim
    # mushroom (cap orange, shade, cream spot)
    'y': (240, 128, 52, 255),
    'Y': (176, 66, 34, 255),
    'Z': (255, 238, 196, 255),
    # amber eyes
    'O': (255, 184, 40, 255),  # iris
    'P': (255, 226, 110, 255),  # hot
    'Q': (255, 250, 214, 255),  # white-hot
    'R': (206, 112, 20, 255),  # deep amber
    'S': (112, 62, 16, 255),  # dim amber
    'H': (150, 232, 150, 56),  # halo near
    'I': (150, 232, 150, 26),  # halo far
    # Lucid cyan
    'c': (79, 227, 255, 255),
    'C': (214, 252, 255, 255),
    'd': (24, 110, 140, 255),
    # beak and feet, in horn colors
    'B': (234, 198, 112, 255),
    't': (160, 118, 56, 255),
    # ground shadow
    'z': (0, 0, 0, 96),
    'x': (0, 0, 0, 48),
})

# Soft glyphs are not part of the silhouette: no outline is drawn around them.
SOFT_GLYPHS: Final = frozenset('HIzx')

EYE_HALF_WIDTH: Final = 22.0  # degrees of azimuth
EYE_HALF_HEIGHT: Final = 24.0  # degrees of elevation
FEATHER: Final = '12345'
BELLY: Final = 'abef'
WING: Final = 'kKnN'

# The glyphs a sprite file may use, and the modules that may add colors, 8 reserved glyphs each
ALLOWED_GLYPHS: Final = 'aAbBcCdDeEfFgGhHiIjJkKlLmMnNoOpPqQrRsStTuUvVwWxXyYzZ0123456789@'
EXTENDING_MODULES: Final = ('locomotion', 'emotes_a', 'emotes_b')
GLYPHS_PER_MODULE: Final = 8
# In a bitmap stamped onto the canvas, this glyph leaves the canvas as it is
CLEAR: Final = '.'


def reserved_module_glyphs() -> dict[str, str]:
    """Return the glyphs reserved for each module's colors: 8 each, from those still free.

    Returns:
        Module name -> its reserved glyphs.

    """
    # '.' stays transparent in bitmaps, so it is never a color
    free = [glyph for glyph in ALLOWED_GLYPHS if glyph not in PALETTE]
    return {
        module: ''.join(free[index * GLYPHS_PER_MODULE : (index + 1) * GLYPHS_PER_MODULE])
        for index, module in enumerate(EXTENDING_MODULES)
    }


MODULE_GLYPHS: Final = MappingProxyType(reserved_module_glyphs())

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
# A ramp index is (AMBIENT + DIFFUSE * lambert) of the way up the ramp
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
# Eye shapes: bitmap shapes (EYE_GLYPHS, 3 wide, 5 tall) are stamped on a dark socket; 'O' is
# amber, 'P' hot, 'Q' white-hot, other glyphs are literal palette colors. The other eye states
# ('open', 'wide', 'pin', 'sad', 'angry', 'closed', 'happy', 'dim') are drawn by ``_draw_eye``.
# --------------------------------------------------------------------------------------
EYE_GLYPHS: Final[dict[str, list[str]]] = {
    'dot': ['...', '...', '.Q.', '...', '...'],
    'bang': ['.O.', '.O.', '.P.', '...', '.Q.'],
    'question': ['OPO', '..O', '.O.', '...', '.Q.'],
    'spiral': ['OOO', 'O.O', 'OQ.', 'O..', 'OOO'],
    'star': ['.P.', 'OQO', '.P.', '...', '...'],
    'x': ['O.O', '.P.', '.Q.', '.P.', 'O.O'],
    'heart': ['...', 'O.O', 'PQP', '.O.', '...'],
    'leaf': ['.PO', 'OQO', 'OO.', 'O..', '...'],
}
EYE_SHAPE_WIDTH: Final = 3
EYE_SHAPE_HALF_HEIGHT: Final = 2.5
EYE_SHAPE_COLUMNS: Final[dict[int, list[int]]] = {3: [0, 1, 2], 2: [0, 2], 1: [1]}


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
    eye_left: str = 'open'  # an eye state or an EYE_GLYPHS name
    eye_right: str = 'open'
    eye_phase: float = 0.0  # unused by the drawing, kept so every module can pass a frame phase
    eye_lid: float = 0.0  # 0 open .. 1 closed (lid comes down from the top)
    eye_look_azimuth: float = 0.0  # degrees the pupils glance (positive: screen right)
    eye_look_elevation: float = 0.0  # positive: up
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
    glow: float = 0.0  # outer halo strength 0..1
    gem: float = 0.7  # chest sprout brightness 0..1
    tuft_lift: float = 0.0  # antlers: pixels added to the height (negative lowers)
    tuft_sway: float = 0.0  # antlers: pixels the tips lean sideways on screen
    tail_phase: float = 0.0  # the roots sway and their light pulses with this (0..1 is one cycle)
    tail_lift: float = 0.0  # root pixels raised at the tips
    mushroom_offset_y: int = 0  # extra bob of the shoulder mushrooms
    mushroom_glow: bool = False  # soft glow around the mushrooms


# --------------------------------------------------------------------------------------
# Parts
# --------------------------------------------------------------------------------------
BODY_CENTER: Final = (16.0, 20.8)
BODY_RADII: Final = (6.2, 6.0)
HEAD_CENTER: Final = (16.0, 11.2)
HEAD_RADII: Final = (7.6, 6.4)
SHADOW_CENTER_Y: Final = 30.8
SHADOW_CENTER_X: Final = 16.0
# Shadow pixels whose ellipsoid normal points this much toward the viewer are the darker ring
SHADOW_CORE: Final = 0.55
# A view this much sideways or less shows the feet from the front or back: a second toe
FRONT_FOOT_VIEW: Final = 0.4
# The bark ridges' dashes: a ridge column is dashed with this period, and these phases are gaps
BARK_DASH_PERIOD: Final = 5
BARK_GAP_PHASES: Final = frozenset({0, 1})


def bark_cell(*, x: int, y: int, origin: Cell, period: int = 3) -> bool:
    """True on the vertical bark ridges: dashed columns, staggered from column to column.

    Returns:
        Whether the pixel is on a ridge.

    """
    origin_x, origin_y = origin
    column = x - origin_x
    return (
        column % period == 0
        and (y - origin_y + (column // period) * 2) % BARK_DASH_PERIOD not in BARK_GAP_PHASES
    )


def moss_edge(*, x: int, y: int) -> float:
    """A deterministic 0..1 jitter that makes the moss boundary ragged.

    Returns:
        The jitter.

    """
    return ((x * 3 + y * 5) % 4) / 3.0


def draw_shadow(canvas: Canvas, *, center_x: float, scale: float = 1.0) -> None:
    """Soft two-ring ground shadow in the last rows. Paints empty pixels only."""
    if scale <= HALO_THRESHOLD:
        return
    for x, y, normal in ellipsoid_pixels(
        center=(center_x, SHADOW_CENTER_Y), radius_x=7.0 * scale, radius_y=1.9 * scale
    ):
        canvas.paint(x=x, y=y, glyph='z' if normal[2] > SHADOW_CORE else 'x', only_empty=True)


def draw_feet(canvas: Canvas, *, yaw: float, pose: Pose, center_x: float, bottom: int = 27) -> None:
    """Two thin lime feet. Toes point where the owl faces. Draw before the body."""
    facing = direction_vector(azimuth_degrees=yaw, elevation_degrees=0)
    lateral = (math.cos(math.radians(yaw)), 0.0, -math.sin(math.radians(yaw)))
    for side, lift, step in (
        (-1, pose.left_foot_lift, pose.left_foot_step),
        (1, pose.right_foot_lift, pose.right_foot_step),
    ):
        foot_x = center_x + lateral[0] * 2.4 * side + facing[0] * step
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


class RootStrand(BaseModel):
    """One fiber-optic root of the tail."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    offset: float  # side offset
    length: float
    pulse_offset: float  # where its light pulse starts


ROOT_STRANDS: Final = (
    RootStrand(offset=-1.5, length=6.5, pulse_offset=0.0),
    RootStrand(offset=-0.5, length=9.5, pulse_offset=0.35),
    RootStrand(offset=0.5, length=8.0, pulse_offset=0.7),
    RootStrand(offset=1.5, length=6.0, pulse_offset=0.15),
)
# Root light: the pulse is this wide (the bright head, then a dim tail behind it); a root's
# color changes halfway along, and its last tenth is always lit
ROOT_PULSE_HEAD: Final = 0.12
ROOT_PULSE_TAIL: Final = 0.26
ROOT_HALFWAY: Final = 0.5
ROOT_TIP_FROM: Final = 0.92
ROOT_PULSE_SPEED: Final = 1.6


class RootGeometry(BaseModel):
    """Where the roots start and which way they trail, for one view."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    base: Point
    travel: Point  # per unit of length
    ripple: Point  # which screen axes the sway moves along
    reach: float  # how much of its length a root shows in this view
    spread_factor: float  # how far apart the roots fan out


def _root_geometry(*, yaw: float, center: Point) -> RootGeometry:
    """Return where the roots start and trail, for the facing direction.

    Returns:
        The geometry.

    """
    facing = direction_vector(azimuth_degrees=yaw, elevation_degrees=0)
    side_view = abs(facing[0])
    front_view = 1.0 - side_view
    return RootGeometry(
        base=(center[0] - facing[0] * 3.0, center[1] + 4.2),
        travel=(-facing[0] * 0.95, 0.5 + 0.5 * front_view),
        ripple=(front_view, side_view),
        reach=0.62 + 0.38 * side_view,
        spread_factor=1.1 + 1.5 * front_view,
    )


def _root_cells(
    *, strand_index: int, pose: Pose, geometry: RootGeometry
) -> Iterator[tuple[Cell, float]]:
    """Yield each new pixel of one root and how far along the root it is.

    Yields:
        (pixel, fraction of the root's length).

    """
    strand = ROOT_STRANDS[strand_index]
    length = strand.length * geometry.reach
    spread = strand.offset * geometry.spread_factor
    steps = int(length * 2.2)
    previous: Cell | None = None
    for step in range(steps + 1):
        along = step / steps
        sway = (
            1.3
            * math.sin(2.0 * math.pi * (0.8 * along + pose.tail_phase + strand_index * 0.2))
            * (0.2 + 0.8 * along)
        )
        x = (
            geometry.base[0]
            + geometry.travel[0] * length * along
            + geometry.ripple[0] * (sway + spread * along)
        )
        y = (
            geometry.base[1]
            + geometry.travel[1] * length * along
            + geometry.ripple[1] * (sway + strand.offset * along)
            - pose.tail_lift * along
        )
        cell = to_cell(x=x, y=y)
        if cell != previous:
            previous = cell
            yield cell, along


def _root_glyph(*, along: float, pulse: float) -> str:
    """Return a root pixel's glyph: bark brown with a pulse of cyan light traveling to the tip.

    Returns:
        The glyph.

    """
    glyph = '2' if along < ROOT_HALFWAY else '3'
    if pulse < ROOT_PULSE_HEAD:
        glyph = 'C' if along > ROOT_HALFWAY else 'c'
    elif pulse < ROOT_PULSE_TAIL:
        glyph = 'd'
    if along > ROOT_TIP_FROM:
        glyph = 'C' if pulse < ROOT_HALFWAY else 'c'
    return glyph


def draw_tail(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """Four fiber-optic roots trailing away from the facing direction.

    Each root is dark bark-brown with a pulse of Lucid-cyan light travelling toward its tip
    (pose.tail_phase scrolls it and sways the roots). Seen from behind they hang over the
    lower back, which is what makes the back views read.
    """
    geometry = _root_geometry(yaw=yaw, center=center)
    for strand_index, strand in enumerate(ROOT_STRANDS):
        for cell, along in _root_cells(strand_index=strand_index, pose=pose, geometry=geometry):
            pulse = (along * ROOT_PULSE_SPEED - pose.tail_phase - strand.pulse_offset) % 1.0
            canvas.paint(x=cell[0], y=cell[1], glyph=_root_glyph(along=along, pulse=pulse))


# The folded wings sit this far either side of the facing direction, and span these elevations
FOLDED_WING_AZIMUTH: Final = 106.0
FOLDED_WING_HALF_WIDTH: Final = 40.0
FOLDED_WING_TOP: Final = 46.0
FOLDED_WING_BOTTOM: Final = -64.0
FOLDED_WING_HEIGHT: Final = 118.0
FOLDED_WING_FEATHER_HEIGHT: Final = 9.0
FOLDED_WING_FEATHER_TOP: Final = 22.0
FOLDED_WING_TIPS: Final = -36.0
FOLDED_WING_BRIGHT_TIPS: Final = -48.0
BELLY_HALF_ANGLE: Final = 42
BELLY_TILT: Final = -6.0
# The moss on the shoulders: elevation above a ragged line, and not facing the viewer
MOSS_BASE: Final = 14.0
MOSS_JITTER: Final = 16.0
MOSS_MINIMUM_ANGLE: Final = 52.0
# The back's fiber spine and the leaf veins beside it
BACK_ANGLE: Final = 62.0
BACK_LOWEST: Final = -34.0
BACK_HIGHEST: Final = 52.0
SPINE_ANGLE: Final = 5.5
VEIN_LOWEST: Final = -14.0
VEIN_PERIOD: Final = 11.0
VEIN_WIDTH: Final = 1.8
VEIN_ANGLE: Final = 52.0
# The belly's birch streaks
STREAK_COLUMNS: Final = 3
# Bark ridges: the body's, the moss's and the head's periods
MOSS_RIDGE_PERIOD: Final = 2
HEAD_RIDGE_PERIOD: Final = 4
CHECKER: Final = 2


class BodyView(BaseModel):
    """What a body pixel's glyph depends on besides the pixel: facing, origin and wings."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    yaw: float
    origin: Cell
    wing_centers: tuple[float, ...]  # azimuths of the folded wings
    belly_direction: Vector


def _folded_wing_glyph(
    *, glyph: str, pixel: Cell, normal: Vector, angles: Point, view: BodyView
) -> str:
    """Return a body pixel's glyph after the folded leaf wings (feather lines, bright tips).

    Returns:
        The glyph.

    """
    azimuth, elevation = angles
    for wing_center in view.wing_centers:
        taper = (elevation - FOLDED_WING_BOTTOM) / FOLDED_WING_HEIGHT
        if (
            taper > 0.0
            and abs(angle_difference(angle=azimuth, reference=wing_center))
            <= FOLDED_WING_HALF_WIDTH * math.sqrt(taper)
            and elevation < FOLDED_WING_TOP
        ):
            feather_line = (
                int((elevation - FOLDED_WING_BOTTOM) / FOLDED_WING_FEATHER_HEIGHT) % 2 == 0
                and elevation < FOLDED_WING_FEATHER_TOP
            )
            glyph = shade(ramp=WING, normal_view=normal, shift=-1 if feather_line else 0)
            if elevation < FOLDED_WING_TIPS and sum(pixel) % 2 == 0:
                glyph = 'N' if elevation < FOLDED_WING_BRIGHT_TIPS else 'n'
    return glyph


def _back_glyph(*, glyph: str, pixel: Cell, normal: Vector, angles: Point, view: BodyView) -> str:
    """Return a body pixel's glyph after the back: a dotted cyan fiber spine and leaf veins.

    Returns:
        The glyph.

    """
    azimuth, elevation = angles
    from_back = abs(angle_difference(angle=azimuth, reference=view.yaw + 180.0))
    if from_back < BACK_ANGLE and BACK_LOWEST < elevation < BACK_HIGHEST:
        if from_back < SPINE_ANGLE:
            glyph = 'c' if (pixel[1] + view.origin[1]) % 2 == 0 else 'd'
        elif (
            elevation > VEIN_LOWEST
            and ((elevation * 0.55 + from_back * 0.5) % VEIN_PERIOD) < VEIN_WIDTH
            and from_back < VEIN_ANGLE
        ):
            glyph = shade(ramp=WING, normal_view=normal, shift=1)
    return glyph


def _body_glyph(*, pixel: Cell, normal: Vector, view: BodyView) -> str:
    """Return the glyph of one body pixel: ridged bark, mossy shoulders, streaked cream belly.

    Returns:
        The glyph.

    """
    x, y = pixel
    origin_x = view.origin[0]
    world = view_to_world(vector=normal)
    angles = surface_angles(world=world)
    azimuth, elevation = angles
    ridge = -1 if bark_cell(x=x, y=y, origin=view.origin) else 0
    glyph = shade(ramp=FEATHER, normal_view=normal, shift=ridge)
    from_front = abs(angle_difference(angle=azimuth, reference=view.yaw))
    if dot(world, view.belly_direction) > math.cos(math.radians(BELLY_HALF_ANGLE)):
        column = x - origin_x
        streak = (
            -1 if column % STREAK_COLUMNS == 0 and (y + column // STREAK_COLUMNS) % 3 == 0 else 0
        )
        glyph = shade(ramp=BELLY, normal_view=normal, shift=streak)
    elif (
        elevation > MOSS_BASE + MOSS_JITTER * moss_edge(x=x, y=y)
        and from_front > MOSS_MINIMUM_ANGLE
    ):
        moss_ridge = bark_cell(x=x, y=y, origin=view.origin, period=MOSS_RIDGE_PERIOD)
        glyph = shade(ramp=WING, normal_view=normal, shift=-1 if moss_ridge else 0)
    glyph = _folded_wing_glyph(glyph=glyph, pixel=pixel, normal=normal, angles=angles, view=view)
    return _back_glyph(glyph=glyph, pixel=pixel, normal=normal, angles=angles, view=view)


def draw_body(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """The torso: ridged bark, mossy shoulders, cream belly, folded leaf wings, back cloak."""
    radius_x = BODY_RADII[0] + 0.4 * pose.breath
    radius_y = BODY_RADII[1] + 0.25 * pose.breath
    origin = (round(center[0]), round(center[1]))
    view = BodyView(
        yaw=yaw,
        origin=origin,
        wing_centers=(
            (yaw + FOLDED_WING_AZIMUTH, yaw - FOLDED_WING_AZIMUTH) if pose.wings == 'folded' else ()
        ),
        belly_direction=direction_vector(azimuth_degrees=yaw, elevation_degrees=BELLY_TILT),
    )
    for x, y, normal in ellipsoid_pixels(center=center, radius_x=radius_x, radius_y=radius_y):
        canvas.paint(x=x, y=y, glyph=_body_glyph(pixel=(x, y), normal=normal, view=view))
    # a ragged hem of bark feathers along the bottom edge
    bottom = round(center[1] + radius_y) - 1
    for column in range(round(center[0] - radius_x) + 1, round(center[0] + radius_x)):
        if (column - origin[0]) % CHECKER == 0:
            canvas.paint(x=column, y=bottom + 1, glyph='2')
    draw_chest_sprout(canvas, yaw=yaw, pose=pose, center=center)


# The chest sprout shows when the chest turns this far toward the viewer; it is bigger past
# the second depth. Its brightness (pose.gem) picks the glyphs.
SPROUT_VISIBLE_DEPTH: Final = 0.45
SPROUT_LARGE_DEPTH: Final = 0.8
SPROUT_BRIGHT: Final = 0.35
SPROUT_BRIGHTEST: Final = 0.7


def draw_chest_sprout(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """A little Lucid-cyan sprout on the chest, shown when the chest turns toward the viewer."""
    direction = direction_vector(azimuth_degrees=yaw, elevation_degrees=-2)
    screen_x, screen_y, depth = project(
        point=direction,
        center=(center[0], center[1] + 0.5),
        radius_x=BODY_RADII[0],
        radius_y=BODY_RADII[1],
    )
    if depth < SPROUT_VISIBLE_DEPTH:
        return
    cell_x, cell_y = to_cell(x=screen_x, y=screen_y)
    bright = pose.gem
    body = 'c' if bright > SPROUT_BRIGHT else 'd'
    peak = 'C' if bright > SPROUT_BRIGHTEST else body
    if depth < SPROUT_LARGE_DEPTH:
        canvas.paint(x=cell_x, y=cell_y - 1, glyph=peak)
        canvas.paint(x=cell_x, y=cell_y, glyph=body)
    else:
        canvas.paint(x=cell_x - 1, y=cell_y - 1, glyph=peak)
        canvas.paint(x=cell_x + 1, y=cell_y - 1, glyph=peak)
        canvas.paint(x=cell_x, y=cell_y, glyph=body)
        canvas.paint(x=cell_x, y=cell_y + 1, glyph=body)


MUSHROOM_BIG: Final = ['.yyy.', 'yZyZY', '.YeY.', '..e..']
MUSHROOM_SMALL: Final = ['.yy.', 'yZYY', '.e..']
# A mushroom this far behind the shoulder line (screen depth) is on the far side
MUSHROOM_FAR_DEPTH: Final = -0.35
# A mushroom whose lateral offset is under this is seen from the side: the pair is shifted apart
MUSHROOM_SIDE_VIEW: Final = 0.5


def _mushroom_corner(*, yaw: float, pose: Pose, side: int, center: Point) -> Cell:
    """Return the top-left pixel of a shoulder mushroom's pattern.

    Returns:
        The corner.

    """
    radians = math.radians(yaw)
    lateral = (math.cos(radians) * side, -math.sin(radians) * side)  # (screen x, depth)
    pattern = MUSHROOM_BIG if side == -1 else MUSHROOM_SMALL
    base_x = center[0] + lateral[0] * 7.6
    base_y = center[1] - 2.0 + lateral[1] * 1.3 + pose.mushroom_offset_y
    if abs(lateral[0]) < MUSHROOM_SIDE_VIEW:  # a side view: shift the pair apart along the body
        base_x -= side * 1.5 * math.sin(radians)
    return round(base_x - len(pattern[0]) / 2.0), round(base_y - len(pattern))


def draw_mushrooms(canvas: Canvas, *, yaw: float, pose: Pose, center: Point, far: bool) -> None:
    """The glowing shoulder mushrooms: the owl's left one is big, its right one small."""
    radians = math.radians(yaw)
    for side in (-1, 1):
        depth = -math.sin(radians) * side
        if (depth < MUSHROOM_FAR_DEPTH) != far:
            continue
        pattern = MUSHROOM_BIG if side == -1 else MUSHROOM_SMALL
        left, top = _mushroom_corner(yaw=yaw, pose=pose, side=side, center=center)
        if pose.mushroom_glow:
            for row_index, row in enumerate(pattern):
                for column, glyph in enumerate(row):
                    if glyph == CLEAR:
                        continue
                    for step_x, step_y in NEIGHBOR_STEPS:
                        canvas.paint(
                            x=left + column + step_x,
                            y=top + row_index + step_y,
                            glyph='H',
                            only_empty=True,
                        )
        canvas.bitmap(rows=pattern, x=left, y=top)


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
    """Return a spread wing's glyph at a fraction across its chord (pale leaf tips).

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
        glyph = 'g'  # pale leaf tips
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
        lateral[0] * 4.0 + up[0] * 2.4,
        lateral[1] * 4.0 + up[1] * 2.4,
        lateral[2] * 4.0 + up[2] * 2.4,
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
            glyph = 'g' if wing.near else 'N'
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


# Antlers: where they rise from the crown, their height and how far their tips lean
ANTLER_AZIMUTH: Final = 90.0
ANTLER_ELEVATION: Final = 60.0
ANTLER_LEAN_FRONT: Final = 0.75
ANTLER_LEAN_BACK_VIEW: Final = 2.2
ANTLER_LEAN_BEHIND: Final = 1.6
ANTLER_HEIGHT: Final = 6.0
ANTLER_MINIMUM_HEIGHT: Final = 2.0
ANTLER_TOP_ROW: Final = 3
ANTLER_FORK_LENGTH: Final = 3


class Antler(BaseModel):
    """A forked twig antler's pixels: the base, the bend, the tip and the fork's end."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    start: Cell
    middle: Cell
    tip: Cell
    fork_end: Cell
    lean: int  # which way the fork leans: 1 right, -1 left


def _antler_shapes(*, head: Head, pose: Pose, behind: bool) -> Iterator[Antler]:
    """Yield the shape of each antler on one side of the head (behind it or in front).

    Yields:
        The antlers.

    """
    back_lean = -math.sin(math.radians(head.yaw))
    for side in (-1, 1):
        direction = direction_vector(
            azimuth_degrees=head.yaw + side * ANTLER_AZIMUTH, elevation_degrees=ANTLER_ELEVATION
        )
        base_x, base_y, depth = _project_on_head(head=head, direction=direction)
        if (depth < 0.0) != behind:
            continue
        outward = (
            (base_x - head.center[0]) * ANTLER_LEAN_FRONT
            + back_lean * ANTLER_LEAN_BACK_VIEW * (1.0 if depth >= 0.0 else ANTLER_LEAN_BEHIND)
            + pose.tuft_sway
        )
        height = max(
            ANTLER_MINIMUM_HEIGHT, ANTLER_HEIGHT + pose.tuft_lift - (1.0 if depth < 0.0 else 0.0)
        )
        start = (round(base_x - 0.5), round(base_y - 0.5) + 1)
        tip = (round(base_x - 0.5 + outward), max(ANTLER_TOP_ROW, round(base_y - 0.5 - height)))
        middle = ((start[0] + tip[0]) // 2, (start[1] + tip[1]) // 2 + 1)
        lean = 1 if outward >= 0 else -1
        yield Antler(
            start=start,
            middle=middle,
            tip=tip,
            fork_end=(
                middle[0] + lean * ANTLER_FORK_LENGTH,
                max(ANTLER_TOP_ROW, middle[1] - ANTLER_FORK_LENGTH),
            ),
            lean=lean,
        )


def _antlers(canvas: Canvas, *, head: Head, pose: Pose, behind: bool) -> None:
    """Two forked twig antlers with leaves, rising from the crown (the owl's ear tufts)."""
    for antler in _antler_shapes(head=head, pose=pose, behind=behind):
        start, middle, tip, fork_end = antler.start, antler.middle, antler.tip, antler.fork_end
        canvas.line(start=start, end=middle, glyph='3')
        canvas.line(start=middle, end=tip, glyph='3')
        canvas.line(start=(start[0] + 1, start[1]), end=(middle[0] + 1, middle[1]), glyph='2')
        # the fork: a short side twig leaning away from the head
        canvas.line(start=middle, end=fork_end, glyph='3')
        canvas.paint(x=tip[0], y=tip[1], glyph='N')
        canvas.paint(x=tip[0], y=tip[1] - 1, glyph='g')
        canvas.paint(x=fork_end[0], y=fork_end[1], glyph='n')
        canvas.paint(x=fork_end[0] + antler.lean, y=fork_end[1], glyph='N')


# The head turns about this many degrees toward the viewer so side views still show a cheek
HEAD_TURN_TOWARD_VIEWER: Final = 28.0
# The eyes sit this far either side of the face and this high, in degrees
EYE_AZIMUTH: Final = 33.0
EYE_ELEVATION: Final = 2.0
# Superellipse exponent of the eye socket, and the distances inside which a pixel is socket
# (the first) or the lit/dark facial disc around it (the second)
SOCKET_EXPONENT: Final = 2.6
SOCKET_EDGE: Final = 1.0
DISC_EDGE: Final = 1.9
# Facial disc light levels (dot with LIGHT): lit above the first, mid above the second
DISC_LIT: Final = 0.3
DISC_MIDDLE: Final = -0.1
# The mossy crown starts above this elevation, less a ragged jitter
CROWN_BASE: Final = 46.0
CROWN_JITTER: Final = 12.0
CROWN_RIDGE_MODULUS: Final = 3
# Rim feathers: a pixel this far from the viewer is on the rim; the cool rim light and the
# specular fringe have their own tests
RIM_DEPTH: Final = 0.42
COOL_RIM_DEPTH: Final = 0.3
COOL_RIM_RIGHT: Final = 0.3
COOL_RIM_DOWN: Final = -0.1
SPECULAR_LIGHT: Final = 0.62
SPECULAR_UP: Final = 0.15
# An eye this far behind the head's facing (depth below it) is not drawn
EYE_VISIBLE_DEPTH: Final = 0.3
# The beak: seen from this depth; facing the viewer past the second, in profile below the third
BEAK_VISIBLE: Final = 0.15
BEAK_FACING: Final = 0.7
BEAK_PROFILE: Final = 0.45
BEAK_ELEVATION: Final = -14.0


def _head_glyph(
    *, pixel: Cell, normal: Vector, head: Head, eye_elevation: float
) -> tuple[str, list[int]]:
    """Return the glyph of one head pixel and which eye sockets it belongs to.

    Returns:
        (glyph, the indexes of the sockets holding the pixel).

    """
    x, y = pixel
    world = view_to_world(vector=normal)
    azimuth, elevation = surface_angles(world=world)
    origin = (round(head.center[0]), round(head.center[1]))
    ridge = -1 if bark_cell(x=x, y=y, origin=origin, period=HEAD_RIDGE_PERIOD) else 0
    glyph = shade(ramp=FEATHER, normal_view=normal, shift=ridge)
    if elevation > CROWN_BASE - CROWN_JITTER * moss_edge(x=x, y=y):
        glyph = shade(
            ramp=WING, normal_view=normal, shift=-1 if (x + y) % CROWN_RIDGE_MODULUS == 0 else 0
        )
    sockets: list[int] = []
    for index, side in enumerate((-1, 1)):
        offset_azimuth = angle_difference(
            angle=azimuth, reference=head.yaw + side * EYE_AZIMUTH
        ) * math.cos(math.radians(elevation))
        offset_elevation = elevation - eye_elevation
        distance = (
            abs(offset_azimuth / EYE_HALF_WIDTH) ** SOCKET_EXPONENT
            + abs(offset_elevation / EYE_HALF_HEIGHT) ** SOCKET_EXPONENT
        )
        if distance <= SOCKET_EDGE:
            glyph = '6'
            sockets.append(index)
        elif distance <= DISC_EDGE:
            light = dot(normal, LIGHT)
            glyph = '9' if light > DISC_LIT else ('8' if light > DISC_MIDDLE else '7')
    rim = normal[2] < RIM_DEPTH
    if (
        glyph in FEATHER
        and normal[2] < COOL_RIM_DEPTH
        and normal[0] > COOL_RIM_RIGHT
        and normal[1] < COOL_RIM_DOWN
    ):
        glyph = 'h'
    elif (
        glyph in FEATHER and rim and dot(normal, LIGHT) > SPECULAR_LIGHT and normal[1] > SPECULAR_UP
    ):
        glyph = 'g'
    return glyph, sockets


def _draw_head_surface(canvas: Canvas, *, head: Head, eye_elevation: float) -> list[set[Cell]]:
    """Paint the head's ellipsoid: bark feathers, mossy crown, facial disc and eye sockets.

    Returns:
        The two eye sockets' pixels (left, right).
    """
    sockets: list[set[Cell]] = [set(), set()]
    for x, y, normal in ellipsoid_pixels(
        center=head.center, radius_x=HEAD_RADII[0], radius_y=HEAD_RADII[1]
    ):
        glyph, socket_indexes = _head_glyph(
            pixel=(x, y), normal=normal, head=head, eye_elevation=eye_elevation
        )
        for index in socket_indexes:
            sockets[index].add((x, y))
        canvas.paint(x=x, y=y, glyph=glyph)
    return sockets


class Socket(BaseModel):
    """One eye socket's pixels and their bounds."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    cells: set[Cell]
    left: int
    right: int
    top: int
    bottom: int

    @property
    def width(self) -> int:
        """The socket's width in pixels."""
        return self.right - self.left + 1

    @property
    def height(self) -> int:
        """The socket's height in pixels."""
        return self.bottom - self.top + 1

    @property
    def center(self) -> Point:
        """The socket's center."""
        return (self.left + self.right + 1) / 2.0, (self.top + self.bottom + 1) / 2.0


def _socket_of(*, cells: set[Cell]) -> Socket:
    """Return the socket made of some pixels.

    Returns:
        The socket.

    """
    columns = [x for x, _ in cells]
    rows = [y for _, y in cells]
    return Socket(
        cells=cells, left=min(columns), right=max(columns), top=min(rows), bottom=max(rows)
    )


# Eye drawing: a pupil glances one pixel per this many degrees; the eye states' iris and pupil
IRIS_GLYPHS: Final = {'angry': 'u'}
IRIS_DEFAULT: Final = 'O'
SHADE_GLYPHS: Final = {'angry': 'U', 'dim': 'S'}
SHADE_DEFAULT: Final = 'R'
GLANCE_DEGREES: Final = 8.0
PUPIL_HEIGHTS: Final = {'open': 3, 'sad': 3, 'dim': 2, 'wide': 2, 'pin': 1, 'angry': 2}
PUPIL_HEIGHT_DEFAULT: Final = 2
NARROW_PUPIL_STATES: Final = frozenset({'wide', 'pin'})
WIDE_PUPIL_WIDTH: Final = 4
CATCHLIGHT_MINIMUM_WIDTH: Final = 2
CATCHLIGHT_HEIGHT: Final = 5
CLOSED_LINE_FRACTION: Final = 0.6
BROW_STATES: Final = frozenset({'angry', 'sad'})
BROW_SLOPES: Final = {'angry': 3.0, 'sad': 2.4}
BROW_OFFSET: Final = 0.2
FLAT_STATES: Final = frozenset({'closed', 'happy'})
LID_CLOSED_FROM: Final = 0.5
NO_LID: Final = -99


def _draw_eye_shape(canvas: Canvas, *, socket: Socket, state: str) -> None:
    """Fill a socket dark and stamp an eye shape (narrower in a narrow socket) on it."""
    for x, y in socket.cells:
        canvas.paint(x=x, y=y, glyph='6')
    squashed_width = max(1, min(EYE_SHAPE_WIDTH, socket.width))
    columns = EYE_SHAPE_COLUMNS[squashed_width]
    pattern = [''.join(row[column] for column in columns) for row in EYE_GLYPHS[state]]
    center_x, center_y = socket.center
    canvas.bitmap(
        rows=pattern,
        x=round(center_x - squashed_width / 2.0),
        y=round(center_y - EYE_SHAPE_HALF_HEIGHT),
        clip=socket.cells,
    )


def _draw_flat_eye(canvas: Canvas, *, socket: Socket, state: str) -> None:
    """Draw a closed eye (a line) or a happy one (an arc) on a pale socket."""
    center_x, center_y = socket.center
    for x, y in socket.cells:
        canvas.paint(x=x, y=y, glyph='8')
    for x, y in socket.cells:
        if state == 'closed':
            line_y = socket.top + round(socket.height * CLOSED_LINE_FRACTION)
            if y == line_y:
                canvas.paint(x=x, y=y, glyph='6')
        else:
            across = (x + 0.5 - center_x) / max(1.0, socket.width / 2.0)
            if y == round(center_y + 1.0 - 2.0 * (1.0 - across * across)):
                canvas.paint(x=x, y=y, glyph='6')


def _draw_iris(canvas: Canvas, *, socket: Socket, state: str) -> None:
    """Fill a socket with the iris: a darker top row, and a hot bottom row on tall eyes."""
    iris = IRIS_GLYPHS.get(state, IRIS_DEFAULT)
    shade_glyph = SHADE_GLYPHS.get(state, SHADE_DEFAULT)
    for x, y in socket.cells:
        canvas.paint(x=x, y=y, glyph=shade_glyph if y == socket.top else iris)
        if socket.height >= CATCHLIGHT_HEIGHT and y == socket.bottom and state != 'dim':
            canvas.paint(x=x, y=y, glyph='P' if state != 'angry' else 'u')


def _draw_pupil(canvas: Canvas, *, socket: Socket, state: str, pose: Pose) -> None:
    """Draw the pupil (glancing where the pose looks) and its white-hot catchlight."""
    center_x, center_y = socket.center
    look_x = round(pose.eye_look_azimuth / GLANCE_DEGREES)
    look_y = -round(pose.eye_look_elevation / GLANCE_DEGREES)
    if state in NARROW_PUPIL_STATES:
        pupil_width = 1
    else:
        pupil_width = 2 if socket.width >= WIDE_PUPIL_WIDTH else 1
    pupil_height = PUPIL_HEIGHTS.get(state, PUPIL_HEIGHT_DEFAULT)
    pupil_height = min(pupil_height, max(1, socket.height - 1))
    pupil_left = round(center_x - pupil_width / 2.0) + look_x
    pupil_top = round(center_y - pupil_height / 2.0) + look_y
    for x in range(pupil_left, pupil_left + pupil_width):
        for y in range(pupil_top, pupil_top + pupil_height):
            if (x, y) in socket.cells:
                canvas.paint(x=x, y=y, glyph='6')
    if pupil_width >= CATCHLIGHT_MINIMUM_WIDTH and (pupil_left, pupil_top) in socket.cells:
        canvas.paint(x=pupil_left, y=pupil_top, glyph='Q')
    elif (pupil_left - 1, pupil_top) in socket.cells:
        canvas.paint(x=pupil_left - 1, y=pupil_top, glyph='Q' if state != 'angry' else 'P')


def _draw_brow(canvas: Canvas, *, socket: Socket, state: str, inner: int) -> None:
    """Angry: a brow slanting down toward the beak. Sad: down away from it."""
    for x, y in socket.cells:
        inner_fraction = (
            (x + 0.5 - socket.left) / socket.width
            if inner > 0
            else 1.0 - (x + 0.5 - socket.left) / socket.width
        )
        slope = inner_fraction if state == 'angry' else 1.0 - inner_fraction
        if (y - socket.top) < slope * BROW_SLOPES[state] - BROW_OFFSET:
            canvas.paint(x=x, y=y, glyph='2')


def _draw_lid(canvas: Canvas, *, socket: Socket, state: str, pose: Pose) -> None:
    """Paint the lid over the top of a socket (``pose.eye_lid`` 0 open .. 1 closed)."""
    lid_limit = socket.top + socket.height * pose.eye_lid if pose.eye_lid > 0.0 else NO_LID
    for x, y in socket.cells:
        if y < lid_limit:
            canvas.paint(x=x, y=y, glyph='8')
    if pose.eye_lid >= LID_CLOSED_FROM and state not in FLAT_STATES:
        for x, y in socket.cells:
            if y == math.ceil(lid_limit):
                canvas.paint(x=x, y=y, glyph='1')


def _draw_eye(
    canvas: Canvas, *, socket: Socket, state: str, pose: Pose, head_center_x: float
) -> None:
    """Fill one eye socket: an amber iris with a pupil, a closed arc, or a stamped shape."""
    if state in EYE_GLYPHS:
        _draw_eye_shape(canvas, socket=socket, state=state)
    elif state in FLAT_STATES:
        _draw_flat_eye(canvas, socket=socket, state=state)
    else:
        _draw_iris(canvas, socket=socket, state=state)
        _draw_pupil(canvas, socket=socket, state=state, pose=pose)
        if state in BROW_STATES:
            inner = (
                1 if socket.center[0] < head_center_x else -1
            )  # screen direction toward the beak
            _draw_brow(canvas, socket=socket, state=state, inner=inner)
    _draw_lid(canvas, socket=socket, state=state, pose=pose)


def _draw_eyes(
    canvas: Canvas, *, head: Head, pose: Pose, sockets: list[set[Cell]], eye_elevation: float
) -> None:
    """Draw each visible eye."""
    for index, (side, state) in enumerate(((-1, pose.eye_left), (1, pose.eye_right))):
        eye_direction = direction_vector(
            azimuth_degrees=head.yaw + side * EYE_AZIMUTH, elevation_degrees=eye_elevation
        )
        depth = _project_on_head(head=head, direction=eye_direction)[2]
        cells = sockets[index]
        if not cells or depth < EYE_VISIBLE_DEPTH:
            continue
        _draw_eye(
            canvas,
            socket=_socket_of(cells=cells),
            state=state,
            pose=pose,
            head_center_x=head.center[0],
        )


def _draw_beak(canvas: Canvas, *, head: Head, pose: Pose) -> None:
    """Draw the beak: two pixels facing the viewer, a wedge in three-quarter and profile."""
    beak_direction = direction_vector(
        azimuth_degrees=head.yaw, elevation_degrees=BEAK_ELEVATION + pose.head_nod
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


def draw_head(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """Head: bark feathers, a mossy crown, tan facial disc, amber eyes, horn beak, twig antlers."""
    head = Head(
        yaw=yaw + pose.head_turn - HEAD_TURN_TOWARD_VIEWER * math.sin(math.radians(yaw)),
        center=center,
    )
    eye_elevation = EYE_ELEVATION + pose.head_nod
    _antlers(canvas, head=head, pose=pose, behind=True)
    sockets = _draw_head_surface(canvas, head=head, eye_elevation=eye_elevation)
    _draw_eyes(canvas, head=head, pose=pose, sockets=sockets, eye_elevation=eye_elevation)
    _draw_beak(canvas, head=head, pose=pose)
    _antlers(canvas, head=head, pose=pose, behind=False)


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
    draw_mushrooms(canvas, yaw=yaw, pose=pose, center=body, far=True)
    draw_body(canvas, yaw=yaw, pose=pose, center=body)
    if facing_away:
        draw_tail(canvas, yaw=yaw, pose=pose, center=body)
    draw_head(canvas, yaw=yaw, pose=pose, center=head)
    draw_mushrooms(canvas, yaw=yaw, pose=pose, center=body, far=False)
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
