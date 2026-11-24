"""Strix: palette and drawing API for the 32x32 glyph-grid owl.

Design: a small scops owl of dusky umber feathers with vertical, broken streaks, two short
tattered ear tufts, drooping cheek feathers, a long wave-shaped tail, and hollow eye sockets
in which a pale glow floats (its size shows the mood). Ash-gray wings with sawtooth feather
tips, a Lucid-cyan sine wave on the chest, and false eyes on the back of the head.

Everything is a function of a yaw angle. The body and head are shaded ellipsoids lit from the
upper left, and every part (sockets, belly, wings, beak, tufts) is placed on the sphere by angle,
so the eight directions come from one code path and cannot drift apart. The structure follows
Nixie's owl.py (same sheet format and pose model); the drawing is Strix's own.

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

# glyph: (red, green, blue, alpha). Umber body, pale yellow-green glow and Lucid-cyan accents.
PALETTE: Final[Mapping[str, tuple[int, int, int, int]]] = MappingProxyType({
    '@': (255, 0, 255, 255),  # transparency key
    'o': (10, 6, 12, 255),  # outline
    # feather ramp, dark to light (dusky umber brown, streaked)
    '1': (30, 22, 26, 255),
    '2': (56, 44, 46, 255),
    '3': (88, 72, 66, 255),
    '4': (122, 102, 90, 255),
    '5': (162, 142, 124, 255),
    # hollow eye sockets: sunken dark rings (7 darkest) and the black hollow itself (6)
    '6': (4, 2, 8, 255),
    '7': (22, 14, 22, 255),
    '8': (44, 34, 42, 255),
    '9': (80, 66, 70, 255),
    # belly ramp, dark to light (pale gray-tan, thin)
    'a': (74, 62, 62, 255),
    'b': (108, 94, 86, 255),
    'e': (148, 134, 118, 255),
    'f': (190, 178, 158, 255),
    # wing ramp (ash gray, cooler than the body so wings separate from it)
    'k': (52, 54, 64, 255),
    'K': (82, 86, 98, 255),
    'n': (116, 120, 132, 255),
    'N': (160, 164, 176, 255),
    # small highlights
    'g': (208, 202, 190, 255),  # warm pale (specular fringe, tears)
    'G': (242, 240, 232, 255),  # specular
    'h': (110, 122, 154, 255),  # cool rim
    # nickel (bulb base)
    'y': (176, 182, 202, 255),
    'Y': (100, 106, 132, 255),
    'Z': (232, 236, 248, 255),
    # hollow eye glow (sickly pale yellow-green)
    'O': (214, 240, 120, 255),  # glow
    'P': (242, 255, 172, 255),  # hot
    'Q': (255, 255, 228, 255),  # white-hot
    'R': (118, 150, 52, 255),  # deep glow
    'S': (46, 56, 30, 255),  # dim ember
    'H': (176, 150, 214, 52),  # aura near (faint violet)
    'I': (176, 150, 214, 24),  # aura far
    # Lucid cyan
    'c': (79, 227, 255, 255),
    'C': (214, 252, 255, 255),
    'd': (24, 110, 140, 255),
    # bone for the beak and feet
    'B': (224, 208, 168, 255),
    't': (150, 132, 98, 255),
    # ground shadow
    'z': (0, 0, 0, 96),
    'x': (0, 0, 0, 48),
})

# Soft glyphs are not part of the silhouette: no outline is drawn around them.
SOFT_GLYPHS: Final = frozenset('HIzx')

EYE_HALF_WIDTH: Final = 27.0  # degrees of azimuth
EYE_HALF_HEIGHT: Final = 32.0  # degrees of elevation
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


# A torn scanline keeps a pixel only this far inside the frame's left and right edges
GLITCH_MARGIN: Final = 2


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

    def glitch(self, *, first_row: int, shift: int) -> None:
        """Slide two rows sideways (a torn scanline) and leave a stray cyan pixel at the tear."""
        if first_row <= self.grid.low or shift == 0:
            return
        columns = range(self.grid.low, self.grid.high)
        for y in (first_row, first_row + 1):
            row = {x: self.grid.get(x=x, y=y) for x in columns}
            filled = [x for x in columns if row[x] != KEY]
            if not filled:
                continue
            moved = dict.fromkeys(columns, KEY)
            for x in filled:
                if self.grid.low + GLITCH_MARGIN <= x + shift < self.grid.high - GLITCH_MARGIN:
                    moved[x + shift] = row[x]
            for x, glyph in moved.items():
                self.grid.set(x=x, y=y, glyph=glyph)
        filled = [x for x in columns if self.grid.get(x=x, y=first_row) != KEY]
        if filled:
            self.paint(
                x=(max(filled) + 1) if shift > 0 else (min(filled) - 1), y=first_row, glyph='c'
            )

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
# Eye shapes drawn on the screens (3 wide, 5 tall, centered): 'O' trace, 'P' hot, 'Q' white-hot.
# --------------------------------------------------------------------------------------
EYE_GLYPHS: Final[Mapping[str, list[str]]] = {
    # the idle numeral: a zero with a hot heart
    '0': ['OPO', 'O.O', 'OQO', 'O.O', 'OPO'],
    'open': ['OPO', 'O.O', 'OQO', 'O.O', 'OPO'],
    'dot': ['...', '...', '.Q.', '...', '...'],
    'bar': ['...', '...', 'OPO', '...', '...'],
    'line': ['...', '...', '...', 'OOO', '...'],
    '1': ['.PO', '.O.', '.O.', '.O.', '.PO'],
    '8': ['OPO', 'O.O', 'OPO', 'O.O', 'OPO'],
    '7': ['OPO', '..O', '.O.', '.O.', '.O.'],
    '3': ['OPO', '..O', 'OPO', '..O', 'OPO'],
    'plus': ['...', '.O.', 'OQO', '.O.', '...'],
    'x': ['O.O', '.P.', '.Q.', '.P.', 'O.O'],
    'caret': ['...', '.P.', 'O.O', '...', '...'],
    'arc_up': ['...', '.O.', 'P.P', '...', '...'],
    'arc_down': ['...', '...', 'P.P', '.O.', '...'],
    'heart': ['...', 'O.O', 'PQP', '.O.', '...'],
    'bang': ['.O.', '.O.', '.P.', '...', '.Q.'],
    'question': ['OPO', '..O', '.O.', '...', '.Q.'],
    'spiral': ['OOO', 'O.O', 'OQ.', 'O..', 'OOO'],
    'star': ['.P.', 'OQO', '.P.', '...', '...'],
    'z': ['OOO', '.O.', 'O..', '...', '...'],
}
# An eye shape's size on the screen, and the columns kept when the screen is narrower
EYE_SHAPE_WIDTH: Final = 3
EYE_SHAPE_HALF_HEIGHT: Final = 2.5
EYE_SHAPE_COLUMNS: Final[Mapping[int, list[int]]] = {3: [0, 1, 2], 2: [0, 2], 1: [1]}


# Oscilloscope waveforms: name -> (kind, cycles across the screen, amplitude 0..1). The trace is
# always sampled left to right on screen and every kind is symmetric, so nothing reads mirrored.
WAVES: Final[Mapping[str, tuple[str, float, float]]] = {
    'sine': ('sine', 1.0, 0.8),
    'sine_slow': ('sine', 0.75, 0.6),
    'sine_fast': ('sine', 1.75, 0.9),
    'square': ('square', 1.0, 0.8),
    'square_fast': ('square', 1.75, 0.9),
    'spike': ('triangle', 2.0, 1.0),
    'spike_fast': ('triangle', 3.0, 1.0),
    'blip': ('blip', 1.0, 1.0),
    'flat': ('flat', 1.0, 0.0),
    'sine_low': ('sine', 1.0, 0.3),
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
    head_nod: float = 0.0  # degrees of pitch added to screen/beak elevation
    eye_left: str = 'sine'  # a WAVES or eye-shape name, or '' for a dark screen
    eye_right: str = 'sine'
    eye_phase: float = 0.0  # scrolls the waveform (0..1 is one full cycle)
    eye_lid: float = 0.0  # 0 open .. 1 closed (lid comes down from the top)
    eye_look_azimuth: float = 0.0  # degrees the screens glance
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
    glow: float = 0.6  # outer halo strength 0..1
    gem: float = 0.7  # chest wave brightness 0..1
    tuft_lift: float = 0.0  # crest: pixels added to the spike height (negative lowers)
    tail_phase: float = 0.0  # the tail wave scrolls with this (0..1 is one full cycle)
    tail_lift: float = 0.0  # tail pixels raised at the tip
    glitch_row: int = 0  # first of two rows torn sideways (0 = no glitch)
    glitch_shift: int = 0  # pixels the torn rows slide (sign = direction)


# --------------------------------------------------------------------------------------
# Parts
# --------------------------------------------------------------------------------------
BODY_CENTER: Final = (16.0, 20.6)
BODY_RADII: Final = (4.6, 6.6)
HEAD_CENTER: Final = (16.0, 11.6)
HEAD_RADII: Final = (7.6, 6.4)
SHADOW_CENTER_X: Final = 16.0
SHADOW_CENTER_Y: Final = 30.8
# Shadow pixels whose ellipsoid normal points this much toward the viewer are the darker ring
SHADOW_CORE: Final = 0.55
# A view this much sideways or less shows the feet from the front or back: a second toe
FRONT_FOOT_VIEW: Final = 0.4
# Tail strands: a pale bar shows between these fractions, the strand's tip glyph past the third;
# past the first, every other pixel is missing (a frayed tip)
TAIL_FRAYED_FROM: Final = 0.7
TAIL_DARKER_FROM: Final = 0.5
TAIL_BAR_FROM: Final = 0.3
TAIL_BAR_TO: Final = 0.75
TAIL_BAR_SPACING: Final = 4
TAIL_BAR_STEP: Final = 2
TAIL_TIP_FROM: Final = 0.9
# Facing this far away from the viewer (cos yaw below it), the tail hangs toward the viewer
FACING_AWAY: Final = -0.2
# The plumage's vertical streaks: every this many columns, with a gap every few rows
STREAK_COLUMNS: Final = 3
STREAK_STAGGER: Final = 2
# The bottom hem's tatters: a pattern repeating over this many columns
HEM_PERIOD: Final = 5
HEM_MULTIPLIER: Final = 7
HEM_OFFSET: Final = 3
HEM_LONGEST: Final = 4


def stripe_cell(*, x: int, y: int, origin: Cell, period: int = 4) -> bool:
    """True on the vertical, broken streaks of a scops owl's plumage (a gap every few rows).

    Returns:
        Whether the pixel is on a streak.

    """
    origin_x, origin_y = origin
    column = x - origin_x
    return (
        column % STREAK_COLUMNS == 0
        and ((y - origin_y) + (column // STREAK_COLUMNS) * STREAK_STAGGER) % period != 0
    )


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
    """One tail strand's path: where it starts, which way it runs and ripples, how far."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    base: Point
    # direction of travel along the strand and the sideways direction of the ripple
    travel: Point
    ripple: Point
    strand: int  # -1, 0 or 1: left, middle or right
    length: float
    spread: float


def _tail_strand_samples(*, strand: TailStrand, pose: Pose) -> Iterator[tuple[Cell, float, int]]:
    """Yield each pixel along a tail strand with how far along it is (0..1) and its step.

    The tip is frayed: past ``TAIL_FRAYED_FROM`` every other step yields nothing.

    Yields:
        (pixel, fraction along, step), a pixel once per step (it may repeat).

    """
    steps = int(strand.length * 2)
    for step in range(steps + 1):
        along = step / steps
        wave = 0.9 * math.sin(2.0 * math.pi * (1.1 * along + pose.tail_phase)) * (0.3 + 0.7 * along)
        x = (
            strand.base[0]
            + strand.travel[0] * strand.length * along
            + strand.ripple[0] * (wave + strand.spread * along)
        )
        y = (
            strand.base[1]
            + strand.travel[1] * strand.length * along
            + strand.ripple[1] * (wave + strand.strand * 1.1 * along)
            - pose.tail_lift * along
        )
        if along > TAIL_FRAYED_FROM and step % 2 == 1:
            continue  # frayed tip: every other pixel missing
        yield to_cell(x=x, y=y), along, step


def _tail_glyph(*, along: float, step: int, tip_glyph: str) -> str:
    """Return a tail pixel's glyph from how far along its strand it is.

    Returns:
        The glyph.

    """
    glyph = '3' if along < TAIL_DARKER_FROM else '2'
    if TAIL_BAR_FROM < along < TAIL_BAR_TO and step % TAIL_BAR_SPACING == TAIL_BAR_STEP:
        glyph = 'e'  # pale tail bars
    if along > TAIL_TIP_FROM:
        glyph = tip_glyph
    return glyph


def draw_tail(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """Three long wave-shaped tail strands trailing away from the facing direction.

    The strands ripple like a traveling sine wave (pose.tail_phase scrolls it). The middle
    strand is the longest and ends in a drop of Lucid cyan.
    """
    facing = direction_vector(azimuth_degrees=yaw, elevation_degrees=0)
    base = (center[0] - facing[0] * 2.6, center[1] + 3.6)
    side_view = abs(facing[0])
    front_view = 1.0 - side_view
    reach = 0.6 + 0.4 * side_view  # seen from the front the tail is foreshortened
    if math.cos(math.radians(yaw)) < FACING_AWAY:
        reach = 1.0  # from behind the tail hangs toward the viewer: show it fully
    for strand_index, length, tip_glyph in (
        (-1, 6.0 * reach, '2'),
        (0, 9.0 * reach, 'c'),
        (1, 6.0 * reach, '2'),
    ):
        strand = TailStrand(
            base=base,
            travel=(-facing[0] * 0.95, 0.5 + 0.5 * front_view),
            ripple=(front_view, side_view),
            strand=strand_index,
            length=length,
            spread=strand_index * (1.2 + 1.4 * front_view),
        )
        previous: Cell | None = None
        for cell, along, step in _tail_strand_samples(strand=strand, pose=pose):
            if cell != previous:
                glyph = _tail_glyph(along=along, step=step, tip_glyph=tip_glyph)
                canvas.paint(x=cell[0], y=cell[1], glyph=glyph)
                previous = cell


# Folded wings: where they sit on the body (degrees from the facing direction and elevation)
FOLDED_WING_AZIMUTH: Final = 104.0
FOLDED_WING_HALF_WIDTH: Final = 44.0
FOLDED_WING_TOP: Final = 52.0
FOLDED_WING_BOTTOM: Final = -64.0
FOLDED_WING_HEIGHT: Final = 118.0
FOLDED_WING_FEATHER_HEIGHT: Final = 10.0
FOLDED_WING_FEATHER_TOP: Final = 20.0
FOLDED_WING_SPOTS_FROM: Final = 14.0
FOLDED_WING_SPOTS_TO: Final = 26.0
FOLDED_WING_SPOT_SPACING: Final = 3
FOLDED_WING_TIPS: Final = -34.0
FOLDED_WING_BRIGHT_TIPS: Final = -48.0
BELLY_HALF_ANGLE: Final = 40.0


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
    spot_sum = cell[0] + cell[1]
    if (
        FOLDED_WING_SPOTS_FROM < elevation < FOLDED_WING_SPOTS_TO
        and spot_sum % FOLDED_WING_SPOT_SPACING == 0
    ):
        glyph = 'g'  # pale scapular spots: the back's markings
    if elevation < FOLDED_WING_TIPS and spot_sum % 2 == 0:
        glyph = 'k' if elevation < FOLDED_WING_BRIGHT_TIPS else 'N'
    return glyph


def draw_body(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """The torso: streaked feathers, belly patch, folded wings, chest wave."""
    center_x, center_y = center
    radius_x = BODY_RADII[0] + 0.4 * pose.breath
    radius_y = BODY_RADII[1] + 0.25 * pose.breath
    belly_direction = direction_vector(azimuth_degrees=yaw, elevation_degrees=-6)
    belly_cosine = math.cos(math.radians(BELLY_HALF_ANGLE))
    wing_centers = (
        [yaw + FOLDED_WING_AZIMUTH, yaw - FOLDED_WING_AZIMUTH] if pose.wings == 'folded' else []
    )
    origin = (round(center_x), round(center_y))
    for x, y, normal in ellipsoid_pixels(center=center, radius_x=radius_x, radius_y=radius_y):
        world = view_to_world(vector=normal)
        striped = -1 if stripe_cell(x=x, y=y, origin=origin) else 0
        glyph = shade(ramp=FEATHER, normal_view=normal, shift=striped)
        if dot(world, belly_direction) > belly_cosine:
            glyph = shade(ramp=BELLY, normal_view=normal, shift=striped)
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
    # a zigzag hem of pointed feathers along the bottom edge
    bottom = round(center_y + radius_y) - 1
    for column in range(round(center_x - radius_x), round(center_x + radius_x) + 1):
        raggedness = (column * HEM_MULTIPLIER + HEM_OFFSET) % HEM_PERIOD  # same for a column
        if raggedness >= 1:
            canvas.paint(x=column, y=bottom + 1, glyph='2')
        if raggedness == HEM_LONGEST:
            canvas.paint(x=column, y=bottom + 2, glyph='1')
    draw_chest_wave(canvas, yaw=yaw, pose=pose, center=center)


# The chest wave shows from this depth toward the viewer, and in full from the second
CHEST_WAVE_VISIBLE: Final = 0.45
CHEST_WAVE_FULL: Final = 0.8
# Gem brightness from which the wave is cyan, and from which its peak is white-hot
CHEST_WAVE_LIT: Final = 0.35
CHEST_WAVE_PEAK: Final = 0.7


def draw_chest_wave(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """A little Lucid-cyan sine wave on the chest, shown when the chest turns toward the viewer."""
    direction = direction_vector(azimuth_degrees=yaw, elevation_degrees=-4)
    screen_x, screen_y, depth = project(
        point=direction,
        center=(center[0], center[1] + 1.0),
        radius_x=BODY_RADII[0],
        radius_y=BODY_RADII[1],
    )
    if depth < CHEST_WAVE_VISIBLE:
        return
    cell_x, cell_y = to_cell(x=screen_x, y=screen_y)
    brightness = pose.gem
    body = 'c' if brightness > CHEST_WAVE_LIT else 'd'
    peak = 'C' if brightness > CHEST_WAVE_PEAK else body
    if depth < CHEST_WAVE_FULL:
        canvas.paint(x=cell_x - 1, y=cell_y, glyph=body)
        canvas.paint(x=cell_x, y=cell_y - 1, glyph=peak)
        canvas.paint(x=cell_x + 1, y=cell_y, glyph=body)
    else:
        for offset, rise in ((-2, 0), (-1, -1), (0, 0), (1, 1), (2, 0)):
            canvas.paint(x=cell_x + offset, y=cell_y + rise, glyph=peak if rise < 0 else body)


# Wing glyph bands across the chord (from the leading edge), and the feather tips' band
WING_LEADING_BAND: Final = 0.12
WING_MIDDLE_BAND: Final = 0.45
WING_TRAILING_BAND: Final = 0.78
WING_TIP_DEPTH: Final = 0.12
WING_TIP_FROM: Final = 0.5
WING_FEATHERS: Final = 5
# Spread wing: the sawtooth edge ends at this fraction of the span; past it the edge is flat
SPREAD_WING_SAWTOOTH_END: Final = 0.96
SIDE_WING_SAWTOOTH_END: Final = 0.95
# The sawtooth's flat edge past its end, and the dent every few half-feathers
SPREAD_WING_FLAT_EDGE: Final = 0.4
SIDE_WING_FLAT_EDGE: Final = 0.4
SAWTOOTH_DENT: Final = 0.2
SAWTOOTH_DENT_SPACING: Final = 5
SAWTOOTH_DENT_AT: Final = 3
SIDE_WING_LEADING_BAND: Final = 0.14
# A wing this far toward the viewer (or less) sits behind the body
WING_IN_FRONT_DEPTH: Final = 0.3
# A view this sideways (|sin yaw|) or more draws the wings in the screen plane (``_side_wing``)
SIDE_VIEW: Final = 0.5
# Seen this nearly head-on (|sin yaw| below it), both side wings count as near
HEAD_ON_VIEW: Final = 0.3


def _spread_wing_band(*, chord_fraction: float, edge: float) -> str:
    """Return a spread wing's glyph at a fraction across its chord (frosted at feather tips).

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
        glyph = 'N'  # frosted feather tips
    return glyph


def _sawtooth_edge(*, span_fraction: float, end: float, flat_edge: float) -> float:
    """Return how far across its chord a wing reaches at a fraction of its span.

    Each feather ends in a point toward the wing tip (a sawtooth), with a dent in some of them.
    Past ``end`` the edge is flat.

    Returns:
        The fraction of the chord the wing covers there.

    """
    if span_fraction >= end:
        return flat_edge
    dented = int(span_fraction * WING_FEATHERS * 2) % SAWTOOTH_DENT_SPACING == SAWTOOTH_DENT_AT
    return (
        0.42 + 0.58 * ((span_fraction * WING_FEATHERS) % 1.0) - (SAWTOOTH_DENT if dented else 0.0)
    )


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
        edge = _sawtooth_edge(
            span_fraction=span_fraction,
            end=SPREAD_WING_SAWTOOTH_END,
            flat_edge=SPREAD_WING_FLAT_EDGE,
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
        edge = _sawtooth_edge(
            span_fraction=span_fraction,
            end=SIDE_WING_SAWTOOTH_END,
            flat_edge=SIDE_WING_FLAT_EDGE,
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
            glyph = 'N' if wing.near else 'K'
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


# The ear tufts: their azimuth either side of the face and elevation, and their base height
TUFT_AZIMUTH: Final = 62.0
TUFT_ELEVATION: Final = 64.0
TUFT_HEIGHT: Final = 4.0
# A head turned this nearly sideways (|cos yaw| below it) points a tuft by its side of the screen
TUFT_SIDE_VIEW: Final = 0.25
# The cheek feathers: their azimuth either side of the face and elevation
CHEEK_AZIMUTH: Final = 88.0
CHEEK_ELEVATION: Final = -6.0


def _draw_tuft(canvas: Canvas, *, head: Head, pose: Pose, side: int, behind: bool) -> None:
    """Draw one short, tattered ear tuft (``side`` -1 or 1), if it is on the wanted side."""
    direction = direction_vector(
        azimuth_degrees=head.yaw + side * TUFT_AZIMUTH, elevation_degrees=TUFT_ELEVATION
    )
    base_x, base_y, depth = _project_on_head(head=head, direction=direction)
    if (depth < 0.0) != behind:
        return
    head_cosine = math.cos(math.radians(head.yaw))
    outward = 1 if side * head_cosine >= 0 else -1
    if abs(head_cosine) < TUFT_SIDE_VIEW:
        outward = 1 if base_x >= head.center[0] else -1
    start = (round(base_x - 0.5), round(base_y - 0.5) + 1)
    top_row = canvas.grid.low + 1  # the tuft stays one row below the canvas's top edge
    end = (start[0] + outward, max(top_row, start[1] - round(TUFT_HEIGHT + pose.tuft_lift)))
    canvas.line(start=start, end=end, glyph='4')
    canvas.line(start=(start[0] - outward, start[1]), end=(end[0] - outward, end[1] + 1), glyph='3')
    canvas.paint(x=end[0] + outward, y=end[1], glyph='5')  # a stray, glitching tip pixel
    canvas.paint(x=end[0], y=end[1] - 1 if end[1] > top_row else end[1], glyph='2')


def _draw_cheek(canvas: Canvas, *, head: Head, side: int, behind: bool) -> None:
    """Draw one ragged cheek feather that droops (``side`` -1 or 1), if it is on the wanted side."""
    direction = direction_vector(
        azimuth_degrees=head.yaw + side * CHEEK_AZIMUTH, elevation_degrees=CHEEK_ELEVATION
    )
    base_x, base_y, depth = _project_on_head(head=head, direction=direction)
    if (depth < 0.0) != behind:
        return
    outward = 1 if base_x >= head.center[0] else -1
    start = (round(base_x - 0.5) - outward, round(base_y - 0.5))
    canvas.line(start=start, end=(start[0] + outward * 2, start[1] + 4), glyph='3')
    canvas.line(
        start=(start[0] - outward, start[1] + 1), end=(start[0] + outward, start[1] + 3), glyph='2'
    )
    canvas.paint(x=start[0] + outward * 2, y=start[1] + 4, glyph='1')


def _spikes(canvas: Canvas, *, head: Head, pose: Pose, behind: bool) -> None:
    """Two short, tattered scops-owl ear tufts, plus two ragged cheek feathers that droop."""
    for side in (-1, 1):
        _draw_tuft(canvas, head=head, pose=pose, side=side, behind=behind)
    for cheek in (-1, 1):
        _draw_cheek(canvas, head=head, side=cheek, behind=behind)


# The sockets: their azimuth either side of the face and base elevation, in degrees
EYE_AZIMUTH: Final = 36.0
EYE_ELEVATION: Final = 3.0
# A side view turns the head this many degrees back toward the viewer
HEAD_TURN_TOWARD_VIEWER: Final = 28.0
# Superellipse distances: inside the first is socket, inside the second is the sunken ring
SCREEN_EDGE: Final = 1.0
BEZEL_EDGE: Final = 1.9
# A socket pixel this far behind the head's facing is not drawn as socket
SCREEN_BACK_LIMIT: Final = -2
# Ring light levels (dot with LIGHT): lit above the first, mid above the second
BEZEL_LIT: Final = 0.35
BEZEL_MID: Final = -0.1
# Rim and specular fringe: normals this far from the viewer, this lit, facing this way
RIM_DEPTH: Final = 0.42
COOL_RIM_DEPTH: Final = 0.3
COOL_RIM_RIGHT: Final = 0.3
COOL_RIM_DOWN: Final = -0.1
SPECULAR_LIGHT: Final = 0.62
SPECULAR_UP: Final = 0.15
# False eyes on the back of the head, seen in the back views: their azimuth either side of the
# back, size (degrees), and elevation; the glyph changes inside the first, then the second, distance
NAPE_AZIMUTH: Final = 32.0
NAPE_RADIUS: Final = 20.0
NAPE_ELEVATION: Final = 6.0
NAPE_PUPIL: Final = 0.25
NAPE_IRIS: Final = 0.8
# The false eyes show when the head's cos(yaw) is below this (it faces away)
NAPE_VISIBLE: Final = -0.2
# A socket this far toward the viewer (or less) is not drawn
SCREEN_VISIBLE: Final = 0.3
# The beak shows from this depth; facing the viewer from the second; a longer wedge below the third
BEAK_VISIBLE: Final = 0.15
BEAK_FACING: Final = 0.7
BEAK_PROFILE: Final = 0.45
# Above any row: the lid limit of an open eye
NO_LID: Final = -99


def _nape_glyph(*, azimuth: float, elevation: float, head_yaw: float, glyph: str) -> str:
    """Return a head pixel's glyph where a false eye on the nape covers it (else its glyph).

    Returns:
        The glyph.

    """
    for nape in (-1, 1):
        nape_offset = angle_difference(
            angle=azimuth, reference=head_yaw + 180.0 + nape * NAPE_AZIMUTH
        ) * math.cos(math.radians(elevation))
        nape_distance = (nape_offset / NAPE_RADIUS) ** 2 + (
            (elevation - NAPE_ELEVATION) / NAPE_RADIUS
        ) ** 2
        if nape_distance <= 1.0 and math.cos(math.radians(head_yaw)) < NAPE_VISIBLE:
            glyph = (
                '1' if nape_distance < NAPE_PUPIL else ('g' if nape_distance < NAPE_IRIS else 'e')
            )
    return glyph


def _draw_head_surface(canvas: Canvas, *, head: Head, pose: Pose) -> list[set[Cell]]:
    """Paint the head's feathers, rim light and socket rings; return each socket's pixels.

    Returns:
        The left and right sockets' pixels.

    """
    head_yaw = head.yaw
    origin = (round(head.center[0]), round(head.center[1]))
    eye_elevation = EYE_ELEVATION + pose.head_nod
    sockets: list[set[Cell]] = [set(), set()]
    for x, y, normal in ellipsoid_pixels(
        center=head.center, radius_x=HEAD_RADII[0], radius_y=HEAD_RADII[1]
    ):
        world = view_to_world(vector=normal)
        azimuth, elevation = surface_angles(world=world)
        striped = -1 if stripe_cell(x=x, y=y, origin=origin, period=5) else 0
        glyph = shade(ramp=FEATHER, normal_view=normal, shift=striped)
        for index, side in enumerate((-1, 1)):
            offset_azimuth = angle_difference(
                angle=azimuth, reference=head_yaw + side * EYE_AZIMUTH
            ) * math.cos(math.radians(elevation))
            offset_elevation = elevation - eye_elevation
            # a superellipse: a rounded-rectangle socket with a sunken ring around it
            distance = (
                abs(offset_azimuth / EYE_HALF_WIDTH) ** 3
                + abs(offset_elevation / EYE_HALF_HEIGHT) ** 3
            )
            if (
                distance <= SCREEN_EDGE
                and world[2] * math.cos(math.radians(head_yaw)) > SCREEN_BACK_LIMIT
            ):
                glyph = '6'
                sockets[index].add((x, y))
            elif distance <= BEZEL_EDGE:
                lit = dot(normal, LIGHT)
                glyph = '9' if lit > BEZEL_LIT else ('8' if lit > BEZEL_MID else '7')
        glyph = _nape_glyph(azimuth=azimuth, elevation=elevation, head_yaw=head_yaw, glyph=glyph)
        rim = normal[2] < RIM_DEPTH
        if (
            glyph in FEATHER
            and normal[2] < COOL_RIM_DEPTH
            and normal[0] > COOL_RIM_RIGHT
            and normal[1] < COOL_RIM_DOWN
        ):
            glyph = 'h'
        elif (
            glyph in FEATHER
            and rim
            and dot(normal, LIGHT) > SPECULAR_LIGHT
            and normal[1] > SPECULAR_UP
        ):
            glyph = 'g'
        canvas.paint(x=x, y=y, glyph=glyph)
    return sockets


def _close_lid(canvas: Canvas, *, socket: set[Cell], lid: float) -> set[Cell]:
    """Paint the lid over the top of a socket (``lid`` 0 open .. 1 closed); return what is open.

    Returns:
        The socket's pixels below the lid.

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
    """Stamp an eye shape on a socket, narrower as the socket turns away."""
    depth = center_screen[2]
    width = max(1, min(EYE_SHAPE_WIDTH, round(EYE_SHAPE_WIDTH * depth * 1.1)))
    columns = EYE_SHAPE_COLUMNS[width]
    squashed = [''.join(row[column] for column in columns) for row in rows]
    left = round(center_screen[0] - width / 2.0)
    top_row = round(center_screen[1] - EYE_SHAPE_HALF_HEIGHT)
    canvas.bitmap(rows=squashed, x=left, y=top_row, clip=open_cells)


def _draw_screens(
    canvas: Canvas,
    *,
    head: Head,
    pose: Pose,
    sockets: list[set[Cell]],
    eye_glyphs: Mapping[str, list[str]],
) -> None:
    """Draw each socket's lid, then its glow or eye shape."""
    eye_elevation = EYE_ELEVATION + pose.head_nod
    for index, (side, glyph_name) in enumerate(((-1, pose.eye_left), (1, pose.eye_right))):
        eye_direction = direction_vector(
            azimuth_degrees=head.yaw + side * EYE_AZIMUTH + pose.eye_look_azimuth,
            elevation_degrees=eye_elevation + pose.eye_look_elevation,
        )
        center_screen = _project_on_head(head=head, direction=eye_direction)
        socket = sockets[index]
        if not socket or center_screen[2] < SCREEN_VISIBLE:
            continue
        open_cells = _close_lid(canvas, socket=socket, lid=pose.eye_lid)
        if glyph_name in WAVES:
            _draw_glow(canvas, cells=open_cells, wave_name=glyph_name, phase=pose.eye_phase)
        elif glyph_name in eye_glyphs:
            _draw_eye_shape(
                canvas,
                rows=eye_glyphs[glyph_name],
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
    """Head: streaked feathers, hollow sockets with a glow in each, beak, ear tufts."""
    # The head turns toward the viewer so side views still show a cheek and a socket.
    head = Head(
        yaw=yaw + pose.head_turn - HEAD_TURN_TOWARD_VIEWER * math.sin(math.radians(yaw)),
        center=center,
    )
    _spikes(canvas, head=head, pose=pose, behind=True)
    sockets = _draw_head_surface(canvas, head=head, pose=pose)
    _draw_screens(canvas, head=head, pose=pose, sockets=sockets, eye_glyphs=eye_glyphs)
    _draw_beak(canvas, head=head, pose=pose)
    _spikes(canvas, head=head, pose=pose, behind=False)


# How big the glow floating in a socket is, by waveform name (a fraction of the socket)
GLOW_SIZE: Final = {
    'sine_low': 0.3,
    'sine_slow': 0.5,
    'sine': 0.62,
    'square': 0.6,
    'blip': 0.45,
    'sine_fast': 0.8,
    'square_fast': 0.75,
    'spike': 0.9,
    'spike_fast': 1.0,
    'flat': 0.0,
}
# The flat wave is a closed slit
SLIT_WAVE: Final = 'flat'
# The glow pulses by this fraction once per eye_phase cycle
GLOW_PULSE: Final = 0.12
# The smallest half-size a socket is measured by
GLOW_MINIMUM_HALF_SIZE: Final = 0.6
# Glow zones, as fractions of its size: white-hot core, hot ring, trace; then the dim ember rim
GLOW_CORE: Final = 0.3
GLOW_HOT: Final = 0.62
GLOW_EDGE: Final = 1.05
GLOW_EMBER: Final = 1.3


def _draw_glow(canvas: Canvas, *, cells: set[Cell], wave_name: str, phase: float) -> None:
    """A hollow eye: a pale glow floating in the dark socket. Its size shows the mood.

    The glow pulses once per eye_phase cycle; 'flat' is a closed slit.
    """
    if not cells:
        return
    columns = [x for x, _ in cells]
    rows = [y for _, y in cells]
    center_x = (min(columns) + max(columns) + 1) / 2.0
    center_y = (min(rows) + max(rows) + 1) / 2.0
    half_width = (max(columns) - min(columns) + 1) / 2.0
    half_height = (max(rows) - min(rows) + 1) / 2.0
    size = GLOW_SIZE[wave_name]
    if wave_name == SLIT_WAVE:
        for x, y in cells:
            if y == round(center_y - 0.5) + 1:
                canvas.paint(x=x, y=y, glyph='R')
        return
    size *= 1.0 + GLOW_PULSE * math.sin(2.0 * math.pi * phase)
    for x, y in cells:
        across = (x + 0.5 - center_x) / max(GLOW_MINIMUM_HALF_SIZE, half_width)
        upward = (y + 0.5 - center_y) / max(GLOW_MINIMUM_HALF_SIZE, half_height)
        distance = math.hypot(across, upward)
        if distance <= size * GLOW_EDGE:
            glyph = (
                'Q' if distance < GLOW_CORE * size else ('P' if distance < GLOW_HOT * size else 'O')
            )
            canvas.paint(x=x, y=y, glyph=glyph)
        elif distance <= size * GLOW_EMBER:
            canvas.paint(x=x, y=y, glyph='S')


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
    canvas.glitch(first_row=pose.glitch_row, shift=pose.glitch_shift)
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
