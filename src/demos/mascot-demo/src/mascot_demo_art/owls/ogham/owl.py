"""Ogham: palette and drawing API for the 32x32 glyph-grid owl.

Design: an owl like a carved standing stone or birch stave. A tall, slab-sided body of weathered
gray stone on the back and birch-white on the belly (with birch bark's dark horizontal dashes),
a flat-topped head with a heavy brow ridge, two twig ear tufts with a moss leaf, and glowing
lichen-gold eyes sunk in dark hollows. A vertical stem line runs down the chest (and the back)
carrying the ogham letters of OGAM (onn, gort, ailm, muin) in glowing Lucid cyan, read bottom
to top. See NOTES.md for how the strokes were verified.

Everything is a function of a yaw angle. The body and head are shaded slabs (superellipses)
lit from the upper left, and every part (eyes, beak, tufts, stem) is placed by angle, so the
eight directions come from one code path and cannot drift apart. The structure follows Hertz's
owl.py (same sheet format and pose model); the drawing is Ogham's own.

Conventions: x grows right, y grows down, a frame is a list of 32 strings of 32 glyphs.
The ogham strokes are drawn in screen space with one fixed handedness and are never mirrored.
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

# glyph: (red, green, blue, alpha). Same glyph letters as the other owls' palettes so the
# emote modules' reserved glyphs line up; the colors are Ogham's own.
PALETTE: Final[Mapping[str, tuple[int, int, int, int]]] = MappingProxyType({
    '@': (255, 0, 255, 255),  # transparency key
    'o': (18, 16, 24, 255),  # outline
    # stone/feather ramp, dark to light
    '1': (46, 44, 54, 255),
    '2': (84, 84, 90, 255),
    '3': (128, 128, 126, 255),
    '4': (176, 174, 164, 255),
    '5': (226, 222, 206, 255),
    # eye hollow and the brow ridge around it
    '6': (12, 12, 18, 255),  # hollow
    '7': (50, 50, 58, 255),  # brow dark
    '8': (96, 96, 100, 255),  # brow mid
    '9': (150, 148, 138, 255),  # brow lit
    # belly ramp, dark to light (birch white)
    'a': (150, 146, 134, 255),
    'b': (190, 186, 172, 255),
    'e': (224, 220, 204, 255),
    'f': (248, 246, 234, 255),
    # wing ramp (slate with a lichen tint)
    'k': (34, 42, 48, 255),
    'K': (62, 74, 76, 255),
    'n': (98, 114, 104, 255),
    'N': (146, 164, 134, 255),
    # small highlights
    'g': (206, 214, 208, 255),  # pale specular, tears
    'G': (250, 250, 244, 255),  # specular
    'h': (130, 152, 164, 255),  # cool rim
    # nickel (idea bulb base)
    'y': (176, 182, 190, 255),
    'Y': (100, 104, 114, 255),
    'Z': (232, 236, 240, 255),
    # lichen gold (eyes) and moss
    'O': (232, 190, 60, 255),  # eye glow
    'P': (255, 226, 130, 255),  # hot
    'Q': (255, 250, 215, 255),  # white-hot
    'R': (84, 132, 64, 255),  # moss
    'S': (72, 52, 20, 255),  # unlit eye
    'H': (79, 227, 255, 60),  # cyan halo near
    'I': (79, 227, 255, 28),  # cyan halo far
    # Lucid cyan
    'c': (79, 227, 255, 255),
    'C': (214, 252, 255, 255),
    'd': (24, 74, 92, 255),  # stem groove, dim stroke
    # beak and feet (aged bone and amber)
    'B': (214, 170, 78, 255),
    't': (140, 100, 44, 255),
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
# --------------------------------------------------------------------------------------
# Eye shapes drawn in the hollows (3 wide, 5 tall, centered): 'O' glow, 'P' hot, 'Q' white-hot.
# Other letters are literal palette colors (hearts, anger red, ...).
# --------------------------------------------------------------------------------------
EYE_GLYPHS: Final[Mapping[str, list[str]]] = {
    'open': ['.O.', 'OPO', 'PQP', 'OPO', '.O.'],
    'low': ['...', '.O.', 'OPO', '.O.', '...'],
    'ring': ['OOO', 'O.O', 'O.O', 'O.O', 'OOO'],
    'dot': ['...', '...', '.Q.', '...', '...'],
    'bar': ['...', '...', 'OPO', '...', '...'],
    'line': ['...', '...', '...', 'OOO', '...'],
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

# Names the emote modules inherited from the oscilloscope owl, mapped to eye shapes.
EYE_ALIASES: Final[Mapping[str, str]] = {
    'sine': 'open',
    'sine_fast': 'open',
    'sine_slow': 'open',
    'sine_low': 'low',
    'square': 'ring',
    'square_fast': 'ring',
    'spike': 'caret',
    'spike_fast': 'caret',
    'blip': 'dot',
    'flat': 'line',
}
# An eye shape's size in the hollow, and the columns kept when the hollow is narrower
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
    head_nod: float = 0.0  # degrees of pitch added to eye/beak elevation
    eye_left: str = 'open'  # an EYE_GLYPHS name (or alias), or '' for a dark hollow
    eye_right: str = 'open'
    eye_phase: float = 0.0  # unused by the stone eyes, kept for the shared module API
    eye_lid: float = 0.0  # 0 open .. 1 closed (lid comes down from the top)
    eye_look_azimuth: float = 0.0  # degrees the eyes glance
    eye_look_elevation: float = 0.0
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
    glow: float = 0.0  # outer cyan halo strength 0..1
    gem: float = 0.6  # ogham stroke brightness 0..1 (below 0.3 the strokes are dim)
    tuft_lift: float = 0.0  # twig tufts: pixels added to the height (negative lowers)
    tail_phase: float = 0.0  # unused sway phase kept for the shared module API
    tail_lift: float = 0.0  # tail pixels raised at the tip
    reading: int = -1  # -1: all strokes lit alike; 0..5: strokes lit up to this one, bottom to top


# --------------------------------------------------------------------------------------
# Parts
# --------------------------------------------------------------------------------------
BODY_CENTER: Final = (16.0, 20.5)
BODY_RADII: Final = (6.2, 8.0)
BODY_POWER: Final = 3.2
HEAD_CENTER: Final = (16.0, 7.4)
HEAD_RADII: Final = (8.0, 5.6)
HEAD_POWER: Final = 3.0
SHADOW_CENTER_X: Final = 16.0
SHADOW_CENTER_Y: Final = 30.8
# Shadow pixels whose ellipsoid normal points this much toward the viewer are the darker ring
SHADOW_CORE: Final = 0.55
# A view this much sideways or less shows the feet from the front or back: a second toe
FRONT_FOOT_VIEW: Final = 0.4
# The outline's glow is this fraction of the pose's glow
GLOW_SCALE: Final = 0.55
# The tail: facing this far away from the viewer (z below it) the fan hangs lower and longer
FACING_AWAY: Final = -0.2
TAIL_MINIMUM_REACH_AWAY: Final = 0.6
# Tail feathers: a band of lighter glyphs from the first fraction along to the second, and the
# darker tip from the third
TAIL_BAND_FROM: Final = 0.45
TAIL_BAND_TO: Final = 0.65
TAIL_TIP_FROM: Final = 0.85
# Tail feathers: (strand index, length), left to right
TAIL_STRANDS: Final = ((-2, 4.0), (-1, 6.0), (0, 7.5), (1, 6.0), (2, 4.0))


def slab_pixels(
    *, center: Point, radius_x: float, radius_y: float, power: float
) -> Iterator[tuple[int, int, Vector]]:
    """Like ellipsoid_pixels, but the outline is a superellipse: a slab with rounded corners.

    The corners outside the inscribed ellipse get an edge-on normal so they shade like a rim.

    Yields:
        Each pixel and its normal.

    """
    center_x, center_y = center
    for y in range(math.floor(center_y - radius_y), math.ceil(center_y + radius_y) + 1):
        for x in range(math.floor(center_x - radius_x), math.ceil(center_x + radius_x) + 1):
            across = (x + 0.5 - center_x) / radius_x
            upward = (center_y - (y + 0.5)) / radius_y
            if abs(across) ** power + abs(upward) ** power > 1.0:
                continue
            squared = across * across + upward * upward
            if squared <= 1.0:
                yield x, y, (across, upward, math.sqrt(1.0 - squared))
            else:
                length = math.sqrt(squared)
                yield x, y, (across / length, upward / length, 0.0)


def bark_dash(*, x: int, y: int, origin: Cell) -> bool:
    """Birch bark's dark horizontal dashes (lenticels): short, in staggered rows.

    Returns:
        Whether the pixel is on a dash.

    """
    origin_x, origin_y = origin
    row = y - origin_y
    if row % 3 != 0:
        return False
    return ((x - origin_x) + (row // 3) * 5) % 7 in {0, 1}


def weather(*, x: int, y: int) -> int:
    """Stone weathering: -1 for a pit, +1 for a chip, 0 elsewhere (fixed in screen space).

    Returns:
        The shade shift.

    """
    if (x * 5 + y * 11) % 13 == 0:
        return -1
    if (x * 3 + y * 7) % 17 == 0:
        return 1
    return 0


def draw_shadow(canvas: Canvas, *, center_x: float, scale: float = 1.0) -> None:
    """Soft two-ring ground shadow in the last rows. Paints empty pixels only."""
    if scale <= HALO_THRESHOLD:
        return
    for x, y, normal in ellipsoid_pixels(
        center=(center_x, SHADOW_CENTER_Y), radius_x=7.0 * scale, radius_y=1.9 * scale
    ):
        canvas.paint(x=x, y=y, glyph='z' if normal[2] > SHADOW_CORE else 'x', only_empty=True)


def draw_feet(canvas: Canvas, *, yaw: float, pose: Pose, center_x: float, bottom: int = 28) -> None:
    """Two short bone-colored feet. Toes point where the owl faces. Draw before the body."""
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


class TailStrand(BaseModel):
    """One tail feather's path: where it starts, which way it runs and fans out, how far."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    base: Point
    # direction of travel along the feather and the sideways direction of the fan
    travel: Point
    spread_axis: Point
    front_view: float  # 1 seen from the front or back, 0 from the side
    strand: int  # -2..2: left to right
    length: float


def _tail_strand_samples(*, strand: TailStrand, pose: Pose) -> Iterator[tuple[Cell, float]]:
    """Yield each pixel along a tail feather with how far along the feather it is (0..1).

    Yields:
        (pixel, fraction along), a pixel once per step (it may repeat).

    """
    steps = max(2, int(strand.length * 2))
    for step in range(steps + 1):
        along = step / steps
        fan = strand.strand * (0.7 + 0.5 * strand.front_view) * along * 1.4
        x = strand.base[0] + strand.travel[0] * strand.length * along + strand.spread_axis[0] * fan
        y = (
            strand.base[1]
            + strand.travel[1] * strand.length * along
            + strand.spread_axis[1] * fan * 0.8
            - pose.tail_lift * along
        )
        yield to_cell(x=x, y=y), along


def _tail_glyph(*, along: float) -> str:
    """Return a tail feather's glyph a fraction along it: stone gray with one birch-white band.

    Returns:
        The glyph.

    """
    if TAIL_BAND_FROM <= along < TAIL_BAND_TO:
        return '5'
    return '2' if along >= TAIL_TIP_FROM else '3'


def draw_tail(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """A short fan of five barred tail feathers (stone gray with one birch-white band)."""
    facing = direction_vector(azimuth_degrees=yaw, elevation_degrees=0)
    side_view = abs(facing[0])
    front_view = 1.0 - side_view
    away = facing[2] < FACING_AWAY
    base = (
        center[0] - facing[0] * 3.0,
        center[1] + 3.5 + (5.2 if away else 3.0) * front_view,
    )
    reach = 0.5 + 0.5 * side_view
    if away:
        reach = max(reach, TAIL_MINIMUM_REACH_AWAY)
    for strand_index, base_length in TAIL_STRANDS:
        strand = TailStrand(
            base=base,
            travel=(-facing[0] * 0.95, 0.3 + 0.7 * front_view),
            spread_axis=(front_view, side_view),
            front_view=front_view,
            strand=strand_index,
            length=base_length * reach,
        )
        previous: Cell | None = None
        for cell, along in _tail_strand_samples(strand=strand, pose=pose):
            if cell != previous:
                previous = cell
                canvas.paint(x=cell[0], y=cell[1], glyph=_tail_glyph(along=along))


# The ogham letters of OGAM, top to bottom on the body (they read bottom to top):
# muin (1 slanted stroke), ailm (1 short crossing stroke), gort (2 slanted strokes), onn (2 short
# crossing strokes). Offsets are in rows from the body's nominal center row (20).
# 'slant' is the muin-group stroke: on a vertical stem read bottom to top it leans like a
# backslash (see NOTES.md); 'cross' is the vowel stroke, perpendicular to the stem.
OGHAM_STROKES: Final = (
    (-6, 'slant'),  # M, muin
    (-3, 'cross'),  # A, ailm
    (0, 'slant'),  # G, gort (first stroke)
    (2, 'slant'),  # G, gort (second stroke)
    (5, 'cross'),  # O, onn (first stroke)
    (7, 'cross'),  # O, onn (second stroke)
)
STEM_TOP_ROW_OFFSET: Final = -7
STEM_BOTTOM_ROW_OFFSET: Final = 8
OGHAM_MIN_DEPTH: Final = 0.5
# The stem's meridian is searched from -85 to +85 degrees elevation, in tenths of a degree
STEM_SEARCH_TENTHS: Final = 850
STEM_SEARCH_STEP: Final = 5
# Strokes show bright cyan from this gem brightness (dim below it), hot white-cyan from the second
STROKE_BRIGHT_GEM: Final = 0.3
STROKE_HOT_GEM: Final = 0.75
# A stem this square to the viewer (or more) draws crossing strokes the wider
CROSS_WIDE_FACING: Final = 0.6


def stem_column(*, azimuth: float, row: int, center: Point) -> int:
    """Return the screen column of the body meridian at ``azimuth`` where it crosses ``row``.

    Returns:
        The column.

    """
    best_distance = 999.0
    best_column = 0
    for elevation_tenths in range(-STEM_SEARCH_TENTHS, STEM_SEARCH_TENTHS + 1, STEM_SEARCH_STEP):
        direction = direction_vector(
            azimuth_degrees=azimuth, elevation_degrees=elevation_tenths / 10.0
        )
        screen_x, screen_y, _ = project(
            point=direction, center=center, radius_x=BODY_RADII[0], radius_y=BODY_RADII[1]
        )
        distance = abs(screen_y - (row + 0.5))
        if distance < best_distance:
            best_distance = distance
            best_column = round(screen_x - 0.5)
    return best_column


def _paint_on_body(canvas: Canvas, *, x: int, y: int, glyph: str) -> None:
    """Paint a stem pixel, but never past the silhouette."""
    if canvas.get(x=x, y=y) != KEY:
        canvas.paint(x=x, y=y, glyph=glyph)


def _stroke_glyphs(*, pose: Pose, from_bottom: int) -> tuple[str, str]:
    """Return a stroke's body and center glyphs, lit by the gem and by what is being 'read'.

    Returns:
        (bright glyph, hot glyph).

    """
    if pose.reading >= 0 and from_bottom > pose.reading:
        return 'd', 'd'
    bright = 'c' if pose.gem >= STROKE_BRIGHT_GEM else 'd'
    hot = 'C' if pose.gem >= STROKE_HOT_GEM or pose.reading >= 0 else bright
    if pose.reading == from_bottom:
        return 'C', 'C'
    return bright, hot


def _draw_stem_face(canvas: Canvas, *, azimuth: float, pose: Pose, center: Point) -> None:
    """Draw the stem line and the strokes of OGAM on one face (the chest or the back)."""
    # 1 square to the viewer, 0 edge-on, negative hidden
    facing = math.cos(math.radians(azimuth))
    if facing < OGHAM_MIN_DEPTH:
        return
    base_row = round(center[1] - 0.5)
    # the chest is a flat face, so the stem is a straight vertical line at the meridian's column
    column = stem_column(azimuth=azimuth, row=base_row, center=center)
    for row in range(base_row + STEM_TOP_ROW_OFFSET, base_row + STEM_BOTTOM_ROW_OFFSET + 1):
        _paint_on_body(canvas, x=column, y=row, glyph='d')
    for list_index, (offset, kind) in enumerate(OGHAM_STROKES):
        row = base_row + offset
        bright, hot = _stroke_glyphs(pose=pose, from_bottom=len(OGHAM_STROKES) - 1 - list_index)
        if kind == 'cross':
            half = 2 if facing > CROSS_WIDE_FACING else 1
            for step in range(-half, half + 1):
                _paint_on_body(canvas, x=column + step, y=row, glyph=bright)
        else:
            for step in (-1, 0, 1):  # backslash: left end up, right end down
                _paint_on_body(canvas, x=column + step, y=row + step, glyph=bright)
        _paint_on_body(canvas, x=column, y=row, glyph=hot)


def draw_ogham_stem(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """The stem line with the strokes of OGAM, on the chest and, identically, on the back.

    Strokes are placed in screen space and always have the same handedness: the stroke shapes
    are never mirrored, whichever way the owl faces.
    """
    for azimuth in (yaw, yaw + 180.0):
        _draw_stem_face(canvas, azimuth=azimuth, pose=pose, center=center)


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
BELLY_HALF_ANGLE: Final = 46.0
# Bark dashes shade the belly this many steps darker
BARK_DASH_SHIFT: Final = -3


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
        glyph = 'R' if elevation < FOLDED_WING_BRIGHT_TIPS else 'N'
    return glyph


def draw_body(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """The torso: weathered stone back, birch belly with bark dashes, folded wings, ogham stem."""
    radius_x = BODY_RADII[0] + 0.4 * pose.breath
    radius_y = BODY_RADII[1] + 0.25 * pose.breath
    belly_direction = direction_vector(azimuth_degrees=yaw, elevation_degrees=-6)
    belly_cosine = math.cos(math.radians(BELLY_HALF_ANGLE))
    wing_centers = (
        [yaw + FOLDED_WING_AZIMUTH, yaw - FOLDED_WING_AZIMUTH] if pose.wings == 'folded' else []
    )
    origin = (round(center[0]), round(center[1]))
    for x, y, normal in slab_pixels(
        center=center, radius_x=radius_x, radius_y=radius_y, power=BODY_POWER
    ):
        world = view_to_world(vector=normal)
        glyph = shade(ramp=FEATHER, normal_view=normal, shift=weather(x=x, y=y))
        if dot(world, belly_direction) > belly_cosine:
            dash = BARK_DASH_SHIFT if bark_dash(x=x, y=y, origin=origin) else 0
            glyph = shade(ramp=BELLY, normal_view=normal, shift=dash)
        angles = surface_angles(world=world)
        for wing_center in wing_centers:
            glyph = _folded_wing_glyph(
                glyph=glyph,
                cell=(x, y),
                normal=normal,
                angles=angles,
                wing_center=wing_center,
            )
        canvas.paint(x=x, y=y, glyph=glyph)
    draw_ogham_stem(canvas, yaw=yaw, pose=pose, center=center)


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
    """Return a spread wing's glyph at a fraction across its chord (birch-white at feather tips).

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
        glyph = '5'  # birch-white feather tips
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
        lateral[0] * 4.4 + up[0] * 3.4,
        lateral[1] * 4.4 + up[1] * 3.4,
        lateral[2] * 4.4 + up[2] * 3.4,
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
        # blunt, stepped trailing edge: each feather ends square, like split slate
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
    """A spread wing in 3D: a sheet from the shoulder to the tip with a stepped trailing edge."""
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
            center[1] - 3.4 - (0.0 if near else 1.5),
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


# Twig ear tufts: where they sit on the head (degrees from its facing and elevation)
TUFT_AZIMUTH: Final = 62.0
TUFT_ELEVATION: Final = 38.0
# The nape's false eyes: their offset from the back of the head, and their size and position
# in degrees, and the distance inside which a pixel is the dark pupil
FALSE_EYE_AZIMUTH: Final = 30.0
FALSE_EYE_HALF_WIDTH: Final = 16.0
FALSE_EYE_HALF_HEIGHT: Final = 22.0
FALSE_EYE_ELEVATION: Final = 6.0
FALSE_EYE_PUPIL: Final = 0.22
# The eyes: their azimuth either side of the face and base elevation, in degrees
EYE_AZIMUTH: Final = 34.0
EYE_ELEVATION: Final = 3.0
# A side view turns the head this many degrees back toward the viewer
HEAD_TURN_TOWARD_VIEWER: Final = 28.0
# Superellipse distances: inside the first is the hollow, inside the second is the brow ridge
HOLLOW_EDGE: Final = 1.0
BROW_RIDGE_EDGE: Final = 1.55
# Brow ridge light levels (dot with LIGHT): lit above the first, mid above the second
BROW_LIT: Final = 0.35
BROW_MIDDLE: Final = -0.1
# Rim and specular fringe: normals this far from the viewer, this lit, facing this way
RIM_DEPTH: Final = 0.42
SPECULAR_LIGHT: Final = 0.62
SPECULAR_UP: Final = 0.15
# An eye this far toward the viewer (or less) is not drawn
EYE_VISIBLE: Final = 0.3
# The beak shows from this depth; facing the viewer from the second; a longer wedge below the third
BEAK_VISIBLE: Final = 0.15
BEAK_FACING: Final = 0.7
BEAK_PROFILE: Final = 0.45
# Above any row: the lid limit of an open eye
NO_LID: Final = -99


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


def _tufts(canvas: Canvas, *, head: Head, pose: Pose, behind: bool) -> None:
    """Two twig ear tufts, each ending in a moss leaf. They sit on the head's shoulders."""
    height = 3.0 + pose.tuft_lift
    for side in (-1, 1):
        direction = direction_vector(
            azimuth_degrees=head.yaw + side * TUFT_AZIMUTH, elevation_degrees=TUFT_ELEVATION
        )
        base_x, base_y, depth = _project_on_head(head=head, direction=direction)
        if (depth < 0.0) != behind:
            continue
        outward = 1 if base_x >= head.center[0] else -1
        length = max(1.0, height)
        start = to_cell(x=base_x, y=base_y)
        tip = (start[0] + outward, max(1, start[1] - round(length)))
        canvas.line(start=start, end=tip, glyph='4')
        canvas.line(
            start=(start[0] - outward, start[1]), end=(tip[0] - outward, tip[1] + 1), glyph='3'
        )
        canvas.paint(x=tip[0], y=tip[1], glyph='R')
        canvas.paint(x=tip[0] + outward, y=tip[1], glyph='R')
        canvas.paint(x=tip[0] + outward, y=tip[1] + 1, glyph='R')


def _false_eyes(canvas: Canvas, *, head: Head) -> None:
    """Pale 'false eyes' on the nape: markings that make the back of the head read as a head."""
    for x, y, normal in slab_pixels(
        center=head.center, radius_x=HEAD_RADII[0], radius_y=HEAD_RADII[1], power=HEAD_POWER
    ):
        azimuth, elevation = surface_angles(world=view_to_world(vector=normal))
        for side in (-1, 1):
            offset = angle_difference(
                angle=azimuth, reference=head.yaw + 180.0 + side * FALSE_EYE_AZIMUTH
            ) * math.cos(math.radians(elevation))
            distance = (offset / FALSE_EYE_HALF_WIDTH) ** 2 + (
                (elevation - FALSE_EYE_ELEVATION) / FALSE_EYE_HALF_HEIGHT
            ) ** 2
            if distance <= FALSE_EYE_PUPIL:
                canvas.paint(x=x, y=y, glyph='1')
            elif distance <= 1.0:
                canvas.paint(x=x, y=y, glyph='5')


def _brow_glyph(*, lit: float) -> str:
    """Return the glyph of the stone brow ridge around an eye hollow, by how lit it is.

    Returns:
        The glyph.

    """
    if lit > BROW_LIT:
        return '9'
    return '8' if lit > BROW_MIDDLE else '7'


def _draw_head_surface(canvas: Canvas, *, head: Head, pose: Pose) -> list[set[Cell]]:
    """Paint the head's stone, brow ridges and rim light; return each eye hollow's pixels.

    Returns:
        The left and right hollows' pixels.

    """
    eye_elevation = EYE_ELEVATION + pose.head_nod
    sockets: list[set[Cell]] = [set(), set()]
    for x, y, normal in slab_pixels(
        center=head.center, radius_x=HEAD_RADII[0], radius_y=HEAD_RADII[1], power=HEAD_POWER
    ):
        world = view_to_world(vector=normal)
        azimuth, elevation = surface_angles(world=world)
        glyph = shade(ramp=FEATHER, normal_view=normal, shift=weather(x=x, y=y))
        lit = dot(normal, LIGHT)
        for index, side in enumerate((-1, 1)):
            offset_azimuth = angle_difference(
                angle=azimuth, reference=head.yaw + side * EYE_AZIMUTH
            ) * math.cos(math.radians(elevation))
            offset_elevation = elevation - eye_elevation
            # a superellipse: a rounded hollow with a stone brow ridge around it
            distance = (
                abs(offset_azimuth / EYE_HALF_WIDTH) ** 3
                + abs(offset_elevation / EYE_HALF_HEIGHT) ** 3
            )
            if distance <= HOLLOW_EDGE:
                glyph = '6'
                sockets[index].add((x, y))
            elif distance <= BROW_RIDGE_EDGE:
                glyph = _brow_glyph(lit=lit)
        rim = normal[2] < RIM_DEPTH
        if glyph in FEATHER and rim and lit > SPECULAR_LIGHT and normal[1] > SPECULAR_UP:
            glyph = 'g'
        canvas.paint(x=x, y=y, glyph=glyph)
    return sockets


def _close_lid(canvas: Canvas, *, socket: set[Cell], lid: float) -> set[Cell]:
    """Paint the lid over the top of a hollow (``lid`` 0 open .. 1 closed); return what is open.

    Returns:
        The hollow's pixels below the lid.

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
    """Stamp an eye shape in a hollow, narrower as the hollow turns away."""
    depth = center_screen[2]
    width = max(1, min(EYE_SHAPE_WIDTH, round(EYE_SHAPE_WIDTH * depth * 1.1)))
    columns = EYE_SHAPE_COLUMNS[width]
    squashed = [''.join(row[column] for column in columns) for row in rows]
    left = round(center_screen[0] - width / 2.0)
    top_row = round(center_screen[1] - EYE_SHAPE_HALF_HEIGHT)
    canvas.bitmap(rows=squashed, x=left, y=top_row, clip=open_cells)


def _draw_eyes(
    canvas: Canvas,
    *,
    head: Head,
    pose: Pose,
    sockets: list[set[Cell]],
    eye_glyphs: Mapping[str, list[str]],
) -> None:
    """Draw each hollow's lid, then the glowing eye shape in it."""
    eye_elevation = EYE_ELEVATION + pose.head_nod
    for index, (side, glyph_name) in enumerate(((-1, pose.eye_left), (1, pose.eye_right))):
        eye_direction = direction_vector(
            azimuth_degrees=head.yaw + side * EYE_AZIMUTH + pose.eye_look_azimuth,
            elevation_degrees=eye_elevation + pose.eye_look_elevation,
        )
        center_screen = _project_on_head(head=head, direction=eye_direction)
        socket = sockets[index]
        if not socket or center_screen[2] < EYE_VISIBLE:
            continue
        open_cells = _close_lid(canvas, socket=socket, lid=pose.eye_lid)
        shape_name = EYE_ALIASES.get(glyph_name, glyph_name)
        if shape_name in eye_glyphs:
            _draw_eye_shape(
                canvas,
                rows=eye_glyphs[shape_name],
                center_screen=center_screen,
                open_cells=open_cells,
            )


def _draw_beak(canvas: Canvas, *, head: Head, pose: Pose) -> None:
    """Draw the beak: two pixels facing the viewer, a wedge in three-quarter and profile."""
    beak_direction = direction_vector(
        azimuth_degrees=head.yaw, elevation_degrees=-14.0 + pose.head_nod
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
    """Head: flat-topped stone with a brow ridge, glowing eyes in dark hollows, beak, twig tufts."""
    # The head turns toward the viewer so side views still show a cheek and an eye.
    head = Head(
        yaw=yaw + pose.head_turn - HEAD_TURN_TOWARD_VIEWER * math.sin(math.radians(yaw)),
        center=center,
    )
    _tufts(canvas, head=head, pose=pose, behind=True)
    sockets = _draw_head_surface(canvas, head=head, pose=pose)
    if math.cos(math.radians(head.yaw)) < FACING_AWAY:
        _false_eyes(canvas, head=head)
    _draw_eyes(canvas, head=head, pose=pose, sockets=sockets, eye_glyphs=eye_glyphs)
    _draw_beak(canvas, head=head, pose=pose)
    _tufts(canvas, head=head, pose=pose, behind=False)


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
    canvas.halo(strength=pose.glow * GLOW_SCALE)
    draw_shadow(canvas, center_x=SHADOW_CENTER_X + pose.shadow_offset_x, scale=pose.shadow)


def owl_rows(direction: str, pose: Pose | None = None) -> list[str]:
    """Convenience: the finished frame as 32 strings.

    Returns:
        The rows.

    """
    return draw_owl(direction, pose).rows()
