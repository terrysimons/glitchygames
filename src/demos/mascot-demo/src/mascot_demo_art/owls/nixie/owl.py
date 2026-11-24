"""Nixie: palette and drawing API for the 32x32 glyph-grid owl.

Design: a small, sleek owl with a big glass-dome head (a Nixie tube): dark, mesh-gridded teal
feathers, a gold tube-base collar, two glass eyes whose glowing orange filaments show the mood
(numerals and symbols), a water-blue wing pair with Lucid-cyan shimmer on the feather tips, and a
Lucid-cyan droplet gem on the chest. Warm Nixie orange is the glow; teal and cyan are the water.

Everything is a function of a yaw angle. The body and head are shaded ellipsoids lit from the
upper left, and every part (eyes, belly, wings, beak, tufts) is placed on the sphere by angle,
so the eight directions come from one code path and cannot drift apart.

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

# glyph: (red, green, blue, alpha). 39 entries, magenta key included.
PALETTE: Final[Mapping[str, tuple[int, int, int, int]]] = MappingProxyType({
    '@': (255, 0, 255, 255),  # transparency key
    'o': (8, 12, 30, 255),  # outline
    # feather ramp, dark to light (head and body mesh feathers)
    '1': (12, 40, 58, 255),
    '2': (18, 64, 86, 255),
    '3': (28, 94, 116, 255),
    '4': (44, 130, 148, 255),
    '5': (86, 178, 190, 255),
    # dome interior and facial disc
    '6': (5, 18, 28, 255),  # eye socket, vacuum black
    '7': (10, 34, 48, 255),  # socket rim, dark disc
    '8': (20, 62, 80, 255),  # facial disc shadow
    '9': (34, 92, 110, 255),  # facial disc lit
    # belly ramp, dark to light
    'a': (30, 100, 118, 255),
    'b': (62, 148, 162, 255),
    'e': (112, 202, 204, 255),
    'f': (170, 232, 224, 255),
    # wing ramp (liquid blue), dark to light
    'k': (14, 36, 84, 255),
    'K': (24, 64, 132, 255),
    'n': (38, 100, 176, 255),
    'N': (78, 152, 218, 255),
    # glass
    'g': (168, 232, 240, 255),  # glass tint
    'G': (244, 255, 255, 255),  # specular
    'h': (92, 208, 232, 255),  # reflected water rim
    # gold tube base
    'y': (222, 164, 62, 255),
    'Y': (146, 96, 38, 255),
    'Z': (255, 222, 140, 255),
    # Nixie orange glow
    'O': (255, 122, 24, 255),  # filament
    'P': (255, 176, 80, 255),  # hot
    'Q': (255, 240, 196, 255),  # white hot
    'R': (184, 72, 14, 255),  # deep orange
    'S': (96, 40, 22, 255),  # ember, unlit filament
    'H': (255, 138, 40, 60),  # halo near
    'I': (255, 138, 40, 28),  # halo far
    # Lucid cyan
    'c': (79, 227, 255, 255),
    'C': (214, 252, 255, 255),
    'd': (24, 110, 140, 255),
    # beak and feet
    'B': (255, 154, 42, 255),
    't': (200, 106, 20, 255),
    # ground shadow
    'z': (0, 0, 0, 96),
    'x': (0, 0, 0, 48),
})

# Soft glyphs are not part of the silhouette: no outline is drawn around them.
SOFT_GLYPHS: Final = frozenset('HIzx')

EYE_HALF_WIDTH: Final = 24.0  # degrees of azimuth
EYE_HALF_HEIGHT: Final = 33.0  # degrees of elevation
FEATHER: Final = '12345'
FACE_DISC: Final = '789'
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
# The wire mesh repeats every this many pixels along each diagonal
MESH_PERIOD: Final = 4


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


def pick(*, ramp: str, brightness: float) -> str:
    """Pick a ramp glyph for brightness 0..1.

    Returns:
        The glyph.

    """
    index = min(len(ramp) - 1, max(0, int(brightness * len(ramp))))
    return ramp[index]


def shade(*, ramp: str, normal_view: Vector, shift: int = 0) -> str:
    """Pick a ramp glyph for a surface's view-space normal, lit by ``LIGHT``.

    Returns:
        The glyph.

    """
    lambert = max(0.0, dot(normal_view, LIGHT))
    index = min(len(ramp) - 1, max(0, int((AMBIENT + DIFFUSE * lambert) * len(ramp)) + shift))
    return ramp[index]


def mesh_cell(*, x: int, y: int, origin: Cell, lines: bool = False) -> bool:
    """True on the wire-mesh crossing points (or, with lines, the whole diagonal wires).

    The origin moves with the body so the texture never swims.

    Returns:
        Whether the pixel is on the mesh.

    """
    column, row = x - origin[0], y - origin[1]
    if lines:
        return (column + row) % MESH_PERIOD == 0 or (column - row) % MESH_PERIOD == 0
    return (column + row) % MESH_PERIOD == 0 and (column - row) % MESH_PERIOD == 0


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
# Eye glyphs: 3 wide, 5 tall; 'O' filament, 'P' hot, 'Q' white hot, '.' unlit.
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
# An eye shape's size in the socket, and the columns kept when the socket is narrower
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
    eye_left: str = '0'  # EYE_GLYPHS name, or '' for a dark socket
    eye_right: str = '0'
    eye_lid: float = 0.0  # 0 open .. 1 closed (lid comes down from the top)
    eye_look_azimuth: float = 0.0  # degrees the eyes glance
    eye_look_elevation: float = 0.0
    beak_open: int = 0  # pixels of lower beak shown
    wings: str = 'folded'  # 'folded', 'spread' or 'none'
    wing_angle: float = 20.0  # spread wings: degrees above horizontal (negative = down)
    wing_span: float = 12.0  # spread wings: length in pixels
    wing_chord: float = 6.0
    left_foot_lift: int = 0
    right_foot_lift: int = 0
    left_foot_step: float = 0.0  # foot offset along the facing direction (pixels)
    right_foot_step: float = 0.0
    feet: bool = True
    shadow: float = 1.0  # 0 none .. 1 full; smaller shadows read as height
    shadow_offset_x: int = 0
    glow: float = 0.6  # outer halo strength 0..1
    gem: float = 0.7  # chest gem brightness 0..1
    tuft_lift: float = 0.0  # ear tufts: pixels they are raised (negative lowers)


# --------------------------------------------------------------------------------------
# Parts
# --------------------------------------------------------------------------------------
BODY_CENTER: Final = (16.0, 21.6)
BODY_RADII: Final = (6.6, 7.2)
HEAD_CENTER: Final = (16.0, 11.0)
HEAD_RADII: Final = (9.4, 8.4)
SHADOW_CENTER_X: Final = 16.0
SHADOW_CENTER_Y: Final = 30.8
# Shadow pixels whose ellipsoid normal points this much toward the viewer are the darker ring
SHADOW_CORE: Final = 0.55
# Feet: facing screen right less than this (or left), the foot doubles toward screen left
FOOT_DOUBLES_LEFT_VIEW: Final = 0.3
# Facing the viewer more than this, the toe's tip drops one row
TOE_DROPS_VIEW: Final = 0.2
# A view this much sideways or less shows the feet from the front or back: a second toe
FRONT_FOOT_VIEW: Final = 0.4


def draw_shadow(canvas: Canvas, *, center_x: float, scale: float = 1.0) -> None:
    """Soft two-ring ground shadow in the last rows. Paints empty pixels only."""
    if scale <= HALO_THRESHOLD:
        return
    for x, y, normal in ellipsoid_pixels(
        center=(center_x, SHADOW_CENTER_Y), radius_x=8.0 * scale, radius_y=1.9 * scale
    ):
        canvas.paint(x=x, y=y, glyph='z' if normal[2] > SHADOW_CORE else 'x', only_empty=True)


def draw_feet(canvas: Canvas, *, yaw: float, pose: Pose, center_x: float, bottom: int = 29) -> None:
    """Two orange feet. Toes point where the owl faces. Draw before the body."""
    facing = direction_vector(azimuth_degrees=yaw, elevation_degrees=0)
    lateral = (math.cos(math.radians(yaw)), 0.0, -math.sin(math.radians(yaw)))
    for side, lift, step in (
        (-1, pose.left_foot_lift, pose.left_foot_step),
        (1, pose.right_foot_lift, pose.right_foot_step),
    ):
        foot_x = center_x + lateral[0] * 2.8 * side + facing[0] * step
        foot_y = bottom + 1.0 - lift + lateral[2] * 0.9 * side + facing[2] * step * 0.5
        base_x, base_y = round(foot_x), round(foot_y)
        toe_x = round(foot_x + facing[0] * 2.0)
        toe_y = round(foot_y + facing[2] * 0.8)
        canvas.paint(x=base_x, y=base_y, glyph='B')
        canvas.paint(
            x=base_x - 1 if facing[0] <= FOOT_DOUBLES_LEFT_VIEW else base_x, y=base_y, glyph='B'
        )
        canvas.paint(x=toe_x, y=toe_y, glyph='B')
        canvas.paint(x=toe_x, y=toe_y + 1 if facing[2] > TOE_DROPS_VIEW else toe_y, glyph='t')
        if abs(facing[0]) < FRONT_FOOT_VIEW:  # front or back view: a second toe
            canvas.paint(x=base_x + 1, y=base_y, glyph='B')


def draw_tail(canvas: Canvas, *, yaw: float, center: Point) -> None:
    """Three tail feathers on the side away from the facing direction."""
    facing = direction_vector(azimuth_degrees=yaw, elevation_degrees=0)
    base_x = center[0] - facing[0] * 5.0
    base_y = center[1] + 5.0
    tip_x = base_x - facing[0] * 2.5
    tip_y = base_y + 1.5
    for offset, glyph in ((-1, '2'), (0, '3'), (1, '2')):
        canvas.line(
            start=(round(base_x + offset), round(base_y)),
            end=(round(tip_x + offset * 1.4), round(tip_y)),
            glyph=glyph,
        )
    canvas.paint(x=round(tip_x), y=round(tip_y), glyph='c')  # a drop of Lucid cyan at the tip


# Folded wings: where they sit on the body (degrees from the facing direction and elevation)
FOLDED_WING_AZIMUTH: Final = 104.0
FOLDED_WING_HALF_WIDTH: Final = 46.0
FOLDED_WING_TOP: Final = 52.0
FOLDED_WING_BOTTOM: Final = -64.0
FOLDED_WING_HEIGHT: Final = 118.0
FOLDED_WING_FEATHER_HEIGHT: Final = 10.0
FOLDED_WING_FEATHER_TOP: Final = 20.0
FOLDED_WING_TIPS: Final = -34.0
FOLDED_WING_BRIGHT_TIPS: Final = -48.0
BELLY_HALF_ANGLE: Final = 46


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
        glyph = 'c' if elevation < FOLDED_WING_BRIGHT_TIPS else 'N'
    return glyph


def draw_body(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """The torso: mesh feathers, belly patch, folded wings, chest gem."""
    center_x, center_y = center
    radius_x = BODY_RADII[0] + 0.45 * pose.breath
    radius_y = BODY_RADII[1] + 0.25 * pose.breath
    belly_direction = direction_vector(azimuth_degrees=yaw, elevation_degrees=-6)
    belly_cosine = math.cos(math.radians(BELLY_HALF_ANGLE))
    wing_centers = (
        [yaw + FOLDED_WING_AZIMUTH, yaw - FOLDED_WING_AZIMUTH] if pose.wings == 'folded' else []
    )
    origin = (round(center_x), round(center_y))
    for x, y, normal in ellipsoid_pixels(center=center, radius_x=radius_x, radius_y=radius_y):
        world = view_to_world(vector=normal)
        meshed = -1 if mesh_cell(x=x, y=y, origin=origin) else 0
        glyph = shade(ramp=FEATHER, normal_view=normal, shift=meshed)
        if dot(world, belly_direction) > belly_cosine:
            glyph = shade(ramp=BELLY, normal_view=normal, shift=meshed)
        angles = surface_angles(world=world)
        for wing_center in wing_centers:
            glyph = _folded_wing_glyph(
                glyph=glyph, cell=(x, y), normal=normal, angles=angles, wing_center=wing_center
            )
        canvas.paint(x=x, y=y, glyph=glyph)
    draw_chest_gem(canvas, yaw=yaw, pose=pose, center=center)


# The chest gem shows from this depth toward the viewer, and as a full cross from the second
CHEST_GEM_VISIBLE: Final = 0.45
CHEST_GEM_FULL: Final = 0.8
# Gem brightness from which the gem is cyan, and from which its heart is white-hot
CHEST_GEM_LIT: Final = 0.35
CHEST_GEM_PEAK: Final = 0.7


def draw_chest_gem(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """Lucid-cyan droplet on the chest, shown when the chest turns toward the viewer."""
    gem_direction = direction_vector(azimuth_degrees=yaw, elevation_degrees=-4)
    screen_x, screen_y, depth = project(
        point=gem_direction,
        center=(center[0], center[1] + 1.0),
        radius_x=BODY_RADII[0],
        radius_y=BODY_RADII[1],
    )
    if depth < CHEST_GEM_VISIBLE:
        return
    cell_x, cell_y = to_cell(x=screen_x, y=screen_y)
    brightness = pose.gem
    arms = 'c' if brightness > CHEST_GEM_LIT else 'd'
    heart = 'C' if brightness > CHEST_GEM_PEAK else arms
    canvas.paint(x=cell_x, y=cell_y - 1, glyph=arms)
    canvas.paint(x=cell_x, y=cell_y, glyph=heart)
    canvas.paint(x=cell_x, y=cell_y + 1, glyph=arms)
    if depth >= CHEST_GEM_FULL:
        canvas.paint(x=cell_x - 1, y=cell_y, glyph=arms)
        canvas.paint(x=cell_x + 1, y=cell_y, glyph=arms)


# Wing glyph bands across the chord (from the leading edge)
WING_LEADING_BAND: Final = 0.14
WING_MIDDLE_BAND: Final = 0.46
WING_TRAILING_BAND: Final = 0.8
# Feather strips: past this chord fraction, the first part of each strip is a dark gap
WING_STRIP_GAP_FROM: Final = 0.4
WING_STRIP_GAP_WIDTH: Final = 0.16
# Past this chord fraction, every other strip ends in a cyan tip
WING_CYAN_TIP_FROM: Final = 0.9
# A wing this far toward the viewer (or less) sits behind the body
WING_IN_FRONT_DEPTH: Final = 0.3


def _spread_wing_band(*, span_fraction: float, chord_fraction: float, strips: int) -> str:
    """Return a spread wing's glyph at a point: bands across the chord, strips along the span.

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
    strip_phase = (span_fraction * strips) % 1.0
    if chord_fraction > WING_STRIP_GAP_FROM and strip_phase < WING_STRIP_GAP_WIDTH:
        glyph = 'k'
    if chord_fraction > WING_CYAN_TIP_FROM and int(span_fraction * strips) % 2 == 0:
        glyph = 'c'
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
    """Return a spread wing's corners: the shoulder to the tip, swept back a little.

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
        lateral[0] * 5.0 + up[0] * 2.5,
        lateral[1] * 5.0 + up[1] * 2.5,
        lateral[2] * 5.0 + up[2] * 2.5,
    )
    tip_direction = (
        lateral[0] * math.cos(angle) + up[0] * math.sin(angle),
        lateral[1] * math.cos(angle) + up[1] * math.sin(angle),
        lateral[2] * math.cos(angle) + up[2] * math.sin(angle),
    )
    tip = (
        shoulder[0] + tip_direction[0] * span - facing[0] * 2.0,
        shoulder[1] + tip_direction[1] * span - facing[1] * 2.0,
        shoulder[2] + tip_direction[2] * span - facing[2] * 2.0,
    )
    return WingEdges(
        leading_root=_along(base=shoulder, direction=facing, distance=1.5),
        trailing_root=_along(base=shoulder, direction=facing, distance=-chord),
        leading_tip=_along(base=tip, direction=facing, distance=0.5),
        trailing_tip=_along(base=tip, direction=facing, distance=-chord * 0.62),
    )


def _spread_wing_samples(
    *, yaw: float, pose: Pose, side: int
) -> Iterator[tuple[Vector, float, str]]:
    """Yield the points of a spread wing's sheet with their glyphs, root to tip.

    Yields:
        (point in unit-sphere space, fraction across the chord, glyph).

    """
    edges = _spread_wing_edges(yaw=yaw, pose=pose, side=side)
    span_steps = max(8, int(pose.wing_span * 3))
    chord_steps = max(6, int(pose.wing_chord * 3))
    strips = max(3, int(pose.wing_span / 2.2))
    for span_index in range(span_steps + 1):
        span_fraction = span_index / span_steps
        lead = _between(start=edges.leading_root, end=edges.leading_tip, fraction=span_fraction)
        trail = _between(start=edges.trailing_root, end=edges.trailing_tip, fraction=span_fraction)
        for chord_index in range(chord_steps + 1):
            chord_fraction = chord_index / chord_steps
            glyph = _spread_wing_band(
                span_fraction=span_fraction, chord_fraction=chord_fraction, strips=strips
            )
            yield _between(start=lead, end=trail, fraction=chord_fraction), chord_fraction, glyph


def _spread_wing(canvas: Canvas, *, yaw: float, pose: Pose, side: int, center: Point) -> None:
    """A spread wing in 3D: a sheet from the shoulder to the tip with feather strips."""
    for world, chord_fraction, glyph in _spread_wing_samples(yaw=yaw, pose=pose, side=side):
        view_x, view_y, _ = world_to_view(vector=world)
        # feathers hang a little in screen space so an edge-on wing still has a visible width
        view_y -= chord_fraction * pose.wing_chord * 0.5
        cell = to_cell(x=center[0] + view_x, y=center[1] - view_y)
        canvas.paint(x=cell[0], y=cell[1], glyph=glyph)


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
            _spread_wing(canvas, yaw=yaw, pose=pose, side=side, center=center)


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


# Ear tufts: base and tip directions on the head (degrees out from the face, elevation), and how
# far past the head's surface the tip reaches
TUFT_BASE_AZIMUTH: Final = 38.0
TUFT_BASE_ELEVATION: Final = 56.0
TUFT_TIP_AZIMUTH: Final = 46.0
TUFT_TIP_ELEVATION: Final = 66.0
TUFT_TIP_REACH: Final = 1.42


def _tuft(canvas: Canvas, *, head: Head, side: int, pose: Pose, behind: bool) -> None:
    """One ear tuft, if it is on the requested side of the head (behind it or not)."""
    base_world = direction_vector(
        azimuth_degrees=head.yaw + side * TUFT_BASE_AZIMUTH, elevation_degrees=TUFT_BASE_ELEVATION
    )
    tip_direction = direction_vector(
        azimuth_degrees=head.yaw + side * TUFT_TIP_AZIMUTH, elevation_degrees=TUFT_TIP_ELEVATION
    )
    tip_world = (
        tip_direction[0] * TUFT_TIP_REACH,
        tip_direction[1] * TUFT_TIP_REACH,
        tip_direction[2] * TUFT_TIP_REACH,
    )
    base_x, base_y, depth = _project_on_head(head=head, direction=base_world)
    tip_x, tip_y, _ = _project_on_head(head=head, direction=tip_world)
    if (depth > 0.0) == behind:
        return
    tip_y -= pose.tuft_lift
    start = to_cell(x=base_x, y=base_y)
    end = to_cell(x=tip_x, y=tip_y)
    canvas.line(start=start, end=end, glyph='3')
    canvas.line(start=(start[0] + side, start[1] + 1), end=(end[0], end[1] + 1), glyph='2')
    canvas.paint(x=end[0], y=end[1], glyph='P')


# A side view turns the head this many degrees back toward the viewer
HEAD_TURN_TOWARD_VIEWER: Final = 28.0
# The eyes: their azimuth either side of the face and base elevation, in degrees
EYE_AZIMUTH: Final = 28.0
EYE_ELEVATION: Final = 4.0
# The facial disc: two lobes around the eyes and one around the beak, each this wide (degrees)
FACE_DISC_LOBE_AZIMUTH: Final = 22.0
FACE_DISC_BEAK_ELEVATION: Final = -12.0
FACE_DISC_LOBE_COSINE: Final = math.cos(math.radians(30.0))
# Below this elevation the head is the gold tube base, and the facial disc never reaches it
TUBE_BASE_TOP: Final = -42.0
# Tube base light levels (dot with LIGHT): bright above the first, lit above the second
TUBE_BASE_BRIGHT: Final = 0.5
TUBE_BASE_LIT: Final = -0.1
# Ellipse distances: inside the first is socket, inside the second is socket rim
SOCKET_EDGE: Final = 1.0
SOCKET_RIM_EDGE: Final = 1.45
# A socket pixel this far behind the head's facing is not drawn as socket
SOCKET_BACK_LIMIT: Final = -2
# Rim light and glass tint: normals this far from the viewer, this lit, facing this way
RIM_DEPTH: Final = 0.42
WATER_RIM_DEPTH: Final = 0.3
WATER_RIM_RIGHT: Final = 0.3
WATER_RIM_DOWN: Final = -0.1
GLASS_TINT_LIGHT: Final = 0.62
GLASS_TINT_UP: Final = 0.15
# The dome's specular spot: how far out along the light direction, as a fraction of the radii
SPECULAR_REACH_X: Final = 0.78
SPECULAR_REACH_Y: Final = 0.8
# An eye this far toward the viewer (or less) is not drawn
EYE_VISIBLE: Final = 0.3
# The beak shows from this depth; facing the viewer from the second; a longer wedge below the third
BEAK_VISIBLE: Final = 0.15
BEAK_FACING: Final = 0.7
BEAK_PROFILE: Final = 0.45
# Above any row: the lid limit of an open eye
NO_LID: Final = -99


class HeadSurface(BaseModel):
    """What every head pixel is compared with: the head, its eye elevation and disc lobes."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    head: Head
    eye_elevation: float
    face_centers: tuple[Vector, ...]


def _socket_glyph(
    *, surface: HeadSurface, glyph: str, world: Vector, angles: tuple[float, float]
) -> tuple[str, list[int]]:
    """Return a head pixel's glyph where an eye socket or its rim covers it.

    Returns:
        (glyph, indices of the sockets the pixel belongs to).

    """
    azimuth, elevation = angles
    head_yaw = surface.head.yaw
    sockets: list[int] = []
    for index, side in enumerate((-1, 1)):
        offset_azimuth = angle_difference(
            angle=azimuth, reference=head_yaw + side * EYE_AZIMUTH
        ) * math.cos(math.radians(elevation))
        offset_elevation = elevation - surface.eye_elevation
        distance = (offset_azimuth / EYE_HALF_WIDTH) ** 2 + (
            offset_elevation / EYE_HALF_HEIGHT
        ) ** 2
        if (
            distance <= SOCKET_EDGE
            and world[2] * math.cos(math.radians(head_yaw)) > SOCKET_BACK_LIMIT
        ):
            glyph = '6'
            sockets.append(index)
        elif distance <= SOCKET_RIM_EDGE:
            glyph = '7'
    return glyph, sockets


def _glass_glyph(*, glyph: str, normal: Vector) -> str:
    """Return a head pixel's glyph with the glass light: water-blue rim low right, tint upper left.

    Returns:
        The glyph.

    """
    rim = normal[2] < RIM_DEPTH
    light = dot(normal, LIGHT)
    if (
        glyph in FEATHER
        and normal[2] < WATER_RIM_DEPTH
        and normal[0] > WATER_RIM_RIGHT
        and normal[1] < WATER_RIM_DOWN
    ):
        return 'h'
    if rim and light > GLASS_TINT_LIGHT and normal[1] > GLASS_TINT_UP:
        return 'g'
    return glyph


def _head_pixel(
    *, surface: HeadSurface, cell: Cell, normal: Vector, origin: Cell
) -> tuple[str, list[int]]:
    """Return a head pixel's glyph: mesh feathers, tube base, facial disc, sockets, glass.

    Returns:
        (glyph, indices of the eye sockets the pixel belongs to).

    """
    world = view_to_world(vector=normal)
    elevation = math.degrees(math.asin(max(-1.0, min(1.0, world[1]))))
    meshed = -1 if mesh_cell(x=cell[0], y=cell[1], origin=origin, lines=True) else 0
    glyph = shade(ramp=FEATHER, normal_view=normal, shift=meshed - 1)
    sockets: list[int] = []
    if elevation < TUBE_BASE_TOP:
        lit = dot(normal, LIGHT)
        glyph = 'Z' if lit > TUBE_BASE_BRIGHT else ('y' if lit > TUBE_BASE_LIT else 'Y')
    else:
        if (
            any(dot(world, center) > FACE_DISC_LOBE_COSINE for center in surface.face_centers)
            and elevation > TUBE_BASE_TOP
        ):
            glyph = pick(ramp=FACE_DISC, brightness=0.2 + 0.8 * max(0.0, dot(normal, LIGHT)))
        azimuth = math.degrees(math.atan2(world[0], world[2]))
        glyph, sockets = _socket_glyph(
            surface=surface, glyph=glyph, world=world, angles=(azimuth, elevation)
        )
    return _glass_glyph(glyph=glyph, normal=normal), sockets


def _draw_head_surface(canvas: Canvas, *, head: Head, pose: Pose) -> list[set[Cell]]:
    """Paint the dome, its facial disc, tube base and eye sockets; return each socket's pixels.

    Returns:
        The left and right sockets' pixels.

    """
    face_centers = [
        direction_vector(
            azimuth_degrees=head.yaw + side * FACE_DISC_LOBE_AZIMUTH,
            elevation_degrees=0.0 + pose.head_nod,
        )
        for side in (-1, 1)
    ]
    face_centers.append(
        direction_vector(
            azimuth_degrees=head.yaw, elevation_degrees=FACE_DISC_BEAK_ELEVATION + pose.head_nod
        )
    )
    surface = HeadSurface(
        head=head,
        eye_elevation=EYE_ELEVATION + pose.head_nod,
        face_centers=tuple(face_centers),
    )
    origin = (round(head.center[0]), round(head.center[1]))
    sockets: list[set[Cell]] = [set(), set()]
    for x, y, normal in ellipsoid_pixels(
        center=head.center, radius_x=HEAD_RADII[0], radius_y=HEAD_RADII[1]
    ):
        glyph, socket_indices = _head_pixel(
            surface=surface, cell=(x, y), normal=normal, origin=origin
        )
        for index in socket_indices:
            sockets[index].add((x, y))
        canvas.paint(x=x, y=y, glyph=glyph)
    return sockets


def _draw_specular(canvas: Canvas, *, head: Head) -> None:
    """The specular spot on the dome (upper left, away from the eyes)."""
    specular_x = head.center[0] + LIGHT[0] * HEAD_RADII[0] * SPECULAR_REACH_X
    specular_y = head.center[1] - LIGHT[1] * HEAD_RADII[1] * SPECULAR_REACH_Y
    cell_x, cell_y = to_cell(x=specular_x, y=specular_y)
    canvas.paint(x=cell_x, y=cell_y, glyph='G')
    canvas.paint(x=cell_x + 1, y=cell_y, glyph='g')
    canvas.paint(x=cell_x, y=cell_y + 1, glyph='g')


def _close_lid(canvas: Canvas, *, socket: set[Cell], lid: float) -> set[Cell]:
    """Paint the lid over the top of a socket (``lid`` 0 open .. 1 closed); return what is open.

    Returns:
        The socket's pixels below the lid.

    """
    socket_rows = [y for _, y in socket]
    top, bottom = min(socket_rows), max(socket_rows)
    lid_limit = top + (bottom - top + 1) * lid if lid > 0.0 else NO_LID
    for x, y in socket:
        if y < lid_limit:
            canvas.paint(x=x, y=y, glyph='8')
    return {cell for cell in socket if cell[1] >= lid_limit}


def _draw_eye_shape(
    canvas: Canvas, *, rows: list[str], center_screen: Vector, open_cells: set[Cell]
) -> None:
    """Stamp a filament shape in a socket, narrower as the socket turns away."""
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
    """Draw each eye's lid, then its filament, squashed by foreshortening, clipped to the socket."""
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
    """Glass-dome head: mesh feathers, facial disc, glass eyes with filaments, beak, tufts."""
    # The head turns toward the viewer so side views still show a cheek and an eye.
    head = Head(
        yaw=yaw + pose.head_turn - HEAD_TURN_TOWARD_VIEWER * math.sin(math.radians(yaw)),
        center=center,
    )
    for side in (-1, 1):
        _tuft(canvas, head=head, side=side, pose=pose, behind=True)
    sockets = _draw_head_surface(canvas, head=head, pose=pose)
    _draw_specular(canvas, head=head)
    _draw_eyes(canvas, head=head, pose=pose, sockets=sockets, eye_glyphs=eye_glyphs)
    _draw_beak(canvas, head=head, pose=pose)
    for side in (-1, 1):
        _tuft(canvas, head=head, side=side, pose=pose, behind=False)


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
    then call finalize_canvas(canvas, pose). ``eye_glyphs`` holds the filament shapes the pose's
    eyes may name (a module adds its own to ``EYE_GLYPHS``).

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
        draw_tail(canvas, yaw=yaw, center=body)
    if pose.feet:
        draw_feet(
            canvas, yaw=yaw, pose=pose, center_x=body[0], bottom=round(body[1] + BODY_RADII[1])
        )
    draw_body(canvas, yaw=yaw, pose=pose, center=body)
    if facing_away:
        draw_tail(canvas, yaw=yaw, center=body)
    draw_wings(canvas, yaw=yaw, pose=pose, center=body, in_front=True)
    draw_head(canvas, yaw=yaw, pose=pose, center=head, eye_glyphs=eye_glyphs)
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
