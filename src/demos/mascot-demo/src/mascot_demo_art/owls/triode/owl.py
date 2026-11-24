"""Triode: palette and drawing API for the 32x32 glyph-grid owl.

Design: a tall, slim owl shaped like a vacuum tube. Three stacked zones are the tube's parts: a
polished nickel plate as the head and crown (with a three-pronged crest, the three electrodes),
a fine wire-grid pattern on the chest, and a warm amber filament core glowing low in the belly.
Smoky glass gray feathers, nickel pins for feet, pale cyan eye glow, Lucid cyan pips.

Everything is a function of a yaw angle. The body and head are shaded ellipsoids lit from the
upper left, and every part (eyes, grid, filament, wings, beak, crest) is placed on the sphere by
angle, so the eight directions come from one code path and cannot drift apart.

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
    'o': (10, 12, 24, 255),  # outline
    # smoky glass feather ramp, dark to light (body)
    '1': (30, 30, 42, 255),
    '2': (50, 50, 66, 255),
    '3': (76, 76, 96, 255),
    '4': (108, 108, 130, 255),
    '5': (148, 150, 172, 255),
    # facial disc and eye sockets (dark steel)
    '6': (8, 12, 22, 255),  # eye socket, vacuum black
    '7': (22, 28, 42, 255),  # socket rim
    '8': (44, 52, 72, 255),  # facial disc shadow, eyelid
    '9': (74, 86, 110, 255),  # facial disc lit
    # amber filament ramp, dark to light (belly core)
    'a': (124, 56, 18, 255),
    'b': (204, 104, 24, 255),
    'e': (248, 168, 50, 255),
    'f': (255, 226, 140, 255),
    # steel wing plate ramp, dark to light
    'k': (38, 46, 66, 255),
    'K': (72, 84, 110, 255),
    'n': (114, 128, 154, 255),
    'N': (176, 190, 212, 255),
    # polished nickel ramp (head, crown, pins), dark to light, then specular
    'Y': (66, 74, 96, 255),
    'y': (108, 120, 144, 255),
    'Z': (156, 168, 190, 255),
    'g': (202, 212, 228, 255),
    'G': (246, 250, 255, 255),
    # glass rim
    'h': (92, 208, 232, 255),  # cyan reflected rim
    # eye glow: pale cyan filament
    'O': (96, 226, 255, 255),
    'P': (178, 246, 255, 255),
    'Q': (255, 255, 255, 255),
    'R': (24, 112, 146, 255),  # deep eye glow
    'S': (20, 52, 72, 255),  # unlit filament
    'H': (150, 230, 255, 56),  # halo near
    'I': (150, 230, 255, 26),  # halo far
    # Lucid cyan
    'c': (79, 227, 255, 255),
    'C': (214, 252, 255, 255),
    'd': (24, 110, 140, 255),
    # brass beak
    'B': (240, 178, 62, 255),
    't': (170, 110, 30, 255),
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
FILAMENT_RAMP: Final = 'abef'
WING: Final = 'kKnN'
NICKEL: Final = 'YyZgG'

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


def mesh_cell(*, x: int, y: int, origin: Cell) -> bool:
    """True on the wire-mesh crossing points.

    The origin moves with the body so the texture never swims.

    Returns:
        Whether the pixel is on the mesh.

    """
    column, row = x - origin[0], y - origin[1]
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
BODY_CENTER: Final = (16.0, 21.2)
BODY_RADII: Final = (6.4, 7.6)
HEAD_CENTER: Final = (16.0, 11.0)
HEAD_RADII: Final = (7.2, 5.9)
SHADOW_CENTER_X: Final = 16.0
SHADOW_CENTER_Y: Final = 30.8
# Shadow pixels whose ellipsoid normal points this much toward the viewer are the darker ring
SHADOW_CORE: Final = 0.55
# Feet: facing screen right less than this (or left), the foot doubles toward screen left
FOOT_DOUBLES_LEFT_VIEW: Final = 0.3
# A view this much sideways or less shows the feet from the front or back: a second toe
FRONT_FOOT_VIEW: Final = 0.4


def draw_shadow(canvas: Canvas, *, center_x: float, scale: float = 1.0) -> None:
    """Soft two-ring ground shadow in the last rows. Paints empty pixels only."""
    if scale <= HALO_THRESHOLD:
        return
    for x, y, normal in ellipsoid_pixels(
        center=(center_x, SHADOW_CENTER_Y), radius_x=6.5 * scale, radius_y=1.9 * scale
    ):
        canvas.paint(x=x, y=y, glyph='z' if normal[2] > SHADOW_CORE else 'x', only_empty=True)


def draw_feet(canvas: Canvas, *, yaw: float, pose: Pose, center_x: float, bottom: int = 29) -> None:
    """Two nickel tube pins with short toes pointing where the owl faces. Draw before the body."""
    facing = direction_vector(azimuth_degrees=yaw, elevation_degrees=0)
    lateral = (math.cos(math.radians(yaw)), 0.0, -math.sin(math.radians(yaw)))
    for side, lift, step in (
        (-1, pose.left_foot_lift, pose.left_foot_step),
        (1, pose.right_foot_lift, pose.right_foot_step),
    ):
        foot_x = center_x + lateral[0] * 2.4 * side + facing[0] * step
        foot_y = bottom - 0.2 - lift + lateral[2] * 0.9 * side + facing[2] * step * 0.5
        base_x, base_y = round(foot_x), round(foot_y)
        toe_x = round(foot_x + facing[0] * 2.0)
        toe_y = round(foot_y + facing[2] * 0.8)
        canvas.paint(x=base_x, y=base_y, glyph='g')
        canvas.paint(
            x=base_x - 1 if facing[0] <= FOOT_DOUBLES_LEFT_VIEW else base_x, y=base_y, glyph='Z'
        )
        canvas.paint(x=toe_x, y=toe_y, glyph='y')
        if abs(facing[0]) < FRONT_FOOT_VIEW:  # front or back view: a second toe
            canvas.paint(x=base_x + 1, y=base_y, glyph='Z')


def draw_tail(canvas: Canvas, *, yaw: float, center: Point) -> None:
    """Three tail feathers on the side away from the facing direction."""
    facing = direction_vector(azimuth_degrees=yaw, elevation_degrees=0)
    base_x = center[0] - facing[0] * 4.0
    base_y = center[1] + 5.5
    tip_x = base_x - facing[0] * 2.5
    tip_y = base_y + 1.8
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
        glyph = 'e' if elevation < FOLDED_WING_BRIGHT_TIPS else 'N'
    return glyph


# The body tapers: at the foot it is this fraction of its shoulder width
BODY_FOOT_WIDTH: Final = 0.78
BODY_TAPER: Final = 1.0 - BODY_FOOT_WIDTH
# The chest grid wraps this far around the front (degrees) between these heights (body radii)
GRID_HALF_ANGLE: Final = 58.0
GRID_BOTTOM: Final = -0.05
GRID_TOP: Final = 0.82
# Grid wires: a column wire every GRID_SPACING pixels, GRID_WIRE_WIDTH wide (the offset keeps the
# modulo positive), a row wire every GRID_ROW_SPACING rows; wires lit above GRID_WIRE_LIT
GRID_OFFSET: Final = 30.0
GRID_SPACING: Final = 3.0
GRID_WIRE_WIDTH: Final = 1.0
GRID_ROW_SPACING: Final = 3
GRID_WIRE_LIT: Final = 0.35
GRID_BACKGROUND: Final = '12'
# Filament core: an oval centered this low in the belly (body radii), this tall and wide
FILAMENT_CENTER_HEIGHT: Final = -0.42
FILAMENT_HALF_HEIGHT: Final = 0.34
FILAMENT_HALF_AZIMUTH: Final = 40.0
# The core shows within this many degrees of the facing direction; its frame a little wider
FILAMENT_VISIBLE_ANGLE: Final = 70.0
FILAMENT_FRAME_ANGLE: Final = 80.0
# Past the oval's edge (radial distance 1) up to this distance is the nickel frame
FILAMENT_FRAME_EDGE: Final = 1.55
FILAMENT_FRAME_LIT: Final = 0.4
# The hottest streak: this close to the middle (degrees), with gem above the first; white above
# the second; inside this radial distance
FILAMENT_STREAK_ANGLE: Final = 7.0
FILAMENT_STREAK_GEM: Final = 0.45
FILAMENT_STREAK_WHITE_GEM: Final = 0.75
FILAMENT_STREAK_EDGE: Final = 0.8


def body_pixels(
    *, center: Point, radius_x: float, radius_y: float
) -> Iterator[tuple[int, int, Vector]]:
    """A tapering ellipsoid: widest at the shoulders, 22 percent narrower at the foot.

    Yields:
        (x, y, view-space normal) for each pixel.

    """
    center_x, center_y = center
    for y in range(math.floor(center_y - radius_y), math.ceil(center_y + radius_y) + 1):
        upward = (center_y - (y + 0.5)) / radius_y
        if abs(upward) > 1.0:
            continue
        effective_x = radius_x * (BODY_FOOT_WIDTH + BODY_TAPER * (upward + 1.0) / 2.0)
        for x in range(math.floor(center_x - effective_x), math.ceil(center_x + effective_x) + 1):
            across = (x + 0.5 - center_x) / effective_x
            squared = across * across + upward * upward
            if squared <= 1.0:
                yield x, y, (across, upward, math.sqrt(1.0 - squared))


class BodyPixel(BaseModel):
    """One body pixel as the chest and belly patterns see it."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    row: int
    normal: Vector
    facing_delta: float  # degrees from the facing direction
    height: float  # screen height above the body's center, in body radii
    lit: float  # dot of the normal with LIGHT


def _chest_grid_glyph(*, glyph: str, pixel: BodyPixel, radius_x: float, origin_row: int) -> str:
    """Return a body pixel's glyph where the chest grid covers it (else the glyph it had).

    Returns:
        The glyph.

    """
    if not (abs(pixel.facing_delta) < GRID_HALF_ANGLE and GRID_BOTTOM < pixel.height < GRID_TOP):
        return glyph
    lateral = math.sin(math.radians(pixel.facing_delta)) * radius_x
    column_wire = (lateral + GRID_OFFSET) % GRID_SPACING < GRID_WIRE_WIDTH
    row_wire = (pixel.row - origin_row) % GRID_ROW_SPACING == 0
    if column_wire or row_wire:
        return 'y' if pixel.lit > GRID_WIRE_LIT else 'Y'
    return shade(ramp=GRID_BACKGROUND, normal_view=pixel.normal)


def _filament_glyph(*, glyph: str, pixel: BodyPixel, gem: float) -> str:
    """Return a body pixel's glyph where the filament core or its frame covers it.

    Returns:
        The glyph.

    """
    offset_height = (pixel.height - FILAMENT_CENTER_HEIGHT) / FILAMENT_HALF_HEIGHT
    offset_azimuth = pixel.facing_delta / FILAMENT_HALF_AZIMUTH
    radial = offset_height * offset_height + offset_azimuth * offset_azimuth
    angle = abs(pixel.facing_delta)
    if radial <= 1.0 and angle < FILAMENT_VISIBLE_ANGLE:
        heat = (1.0 - radial**0.8) * (0.55 + 0.7 * gem) + 0.1
        glyph = pick(ramp=FILAMENT_RAMP, brightness=heat)
        if (
            angle < FILAMENT_STREAK_ANGLE
            and gem > FILAMENT_STREAK_GEM
            and radial < (FILAMENT_STREAK_EDGE)
        ):
            glyph = 'f' if gem > FILAMENT_STREAK_WHITE_GEM else 'e'
    elif radial <= FILAMENT_FRAME_EDGE and angle < FILAMENT_FRAME_ANGLE:
        glyph = 'Y' if pixel.lit < FILAMENT_FRAME_LIT else 'y'  # nickel frame around the window
    return glyph


def draw_body(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """The torso: smoky feathers, wire-grid chest, amber filament core, folded wings, cyan pip."""
    center_x, center_y = center
    radius_x = BODY_RADII[0] + 0.45 * pose.breath
    radius_y = BODY_RADII[1] + 0.25 * pose.breath
    wing_centers = (
        [yaw + FOLDED_WING_AZIMUTH, yaw - FOLDED_WING_AZIMUTH] if pose.wings == 'folded' else []
    )
    origin = (round(center_x), round(center_y))
    for x, y, normal in body_pixels(center=center, radius_x=radius_x, radius_y=radius_y):
        world = view_to_world(vector=normal)
        meshed = -1 if mesh_cell(x=x, y=y, origin=origin) else 0
        glyph = shade(ramp=FEATHER, normal_view=normal, shift=meshed - 1)
        angles = surface_angles(world=world)
        pixel = BodyPixel(
            row=y,
            normal=normal,
            facing_delta=angle_difference(angle=angles[0], reference=yaw),
            height=(center_y - (y + 0.5)) / radius_y,
            lit=dot(normal, LIGHT),
        )
        glyph = _chest_grid_glyph(glyph=glyph, pixel=pixel, radius_x=radius_x, origin_row=origin[1])
        glyph = _filament_glyph(glyph=glyph, pixel=pixel, gem=pose.gem)
        for wing_center in wing_centers:
            glyph = _folded_wing_glyph(
                glyph=glyph, cell=(x, y), normal=normal, angles=angles, wing_center=wing_center
            )
        canvas.paint(x=x, y=y, glyph=glyph)
    draw_chest_pip(canvas, yaw=yaw, pose=pose, center=center)


# The pip sits this high on the chest (degrees of elevation)
CHEST_PIP_ELEVATION: Final = 38
# The pip shows from this depth toward the viewer, and with arms beyond the second
CHEST_PIP_VISIBLE: Final = 0.55
CHEST_PIP_FULL: Final = 0.8
# Gem brightness from which the pip is cyan, and from which its heart is white-hot
CHEST_PIP_LIT: Final = 0.35
CHEST_PIP_PEAK: Final = 0.7


def draw_chest_pip(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """A Lucid-cyan indicator pip at the top of the chest grid, shown when the chest faces us."""
    pip_direction = direction_vector(azimuth_degrees=yaw, elevation_degrees=CHEST_PIP_ELEVATION)
    screen_x, screen_y, depth = project(
        point=pip_direction, center=center, radius_x=BODY_RADII[0], radius_y=BODY_RADII[1]
    )
    if depth < CHEST_PIP_VISIBLE:
        return
    cell_x, cell_y = to_cell(x=screen_x, y=screen_y)
    brightness = pose.gem
    arms = 'c' if brightness > CHEST_PIP_LIT else 'd'
    heart = 'C' if brightness > CHEST_PIP_PEAK else arms
    canvas.paint(x=cell_x, y=cell_y, glyph=heart)
    if depth > CHEST_PIP_FULL:
        canvas.paint(x=cell_x - 1, y=cell_y, glyph=arms)
        canvas.paint(x=cell_x + 1, y=cell_y, glyph=arms)


# The shoulder sits this far out and up on the body (pixels)
SHOULDER_OUT: Final = 4.4
SHOULDER_UP: Final = 3.4
# The wing's leading edge stays between these screen columns (a pixel of margin and the outline)
WING_REACH_LEFT: Final = 2.0
WING_REACH_RIGHT: Final = 29.0
# Paddle bands across the chord (from the leading edge)
WING_LEADING_BAND: Final = 0.16
WING_MIDDLE_BAND: Final = 0.46
WING_TRAILING_BAND: Final = 0.78
# Primaries (fingers) start this far along the span; each finger is full length for this part of
# its phase, and the gap between fingers reaches this far across the chord
PRIMARIES_FROM: Final = 0.3
FINGER_LENGTH: Final = 0.6
FINGER_GAP_REACH: Final = 0.72
# The shadow line between primaries: past this chord fraction, late in each finger's phase
SHADOW_LINE_CHORD: Final = 0.5
SHADOW_LINE_PHASE: Final = 0.52
# Amber feather tips: past this chord fraction, early in each finger's phase
AMBER_TIP_CHORD: Final = 0.86
AMBER_TIP_PHASE: Final = 0.5
# A wing this far toward the viewer (or less) sits behind the body
WING_IN_FRONT_DEPTH: Final = 0.3


class WingPaddle(BaseModel):
    """A spread wing in screen space: the shoulder, the leading edge to the tip, the chord."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    root: Point
    edge: Point
    length: float  # of the leading edge
    perpendicular: Point  # unit direction of the chord, toward the trailing side
    chord: float


def _wing_shoulder_and_tip(*, yaw: float, pose: Pose, side: int) -> tuple[Vector, Vector]:
    """Return a spread wing's shoulder and tip in unit-sphere space, swept back with the span.

    Returns:
        (shoulder, tip).

    """
    radians = math.radians(yaw)
    facing = (math.sin(radians), 0.0, math.cos(radians))
    lateral = (math.cos(radians) * side, 0.0, -math.sin(radians) * side)
    angle = math.radians(pose.wing_angle)
    up = (0.0, 1.0, 0.0)
    shoulder_lift = (0.0, SHOULDER_UP, 0.0)
    span = pose.wing_span
    shoulder = (
        lateral[0] * SHOULDER_OUT + shoulder_lift[0],
        lateral[1] * SHOULDER_OUT + shoulder_lift[1],
        lateral[2] * SHOULDER_OUT + shoulder_lift[2],
    )
    tip_direction = (
        lateral[0] * math.cos(angle) + up[0] * math.sin(angle),
        lateral[1] * math.cos(angle) + up[1] * math.sin(angle),
        lateral[2] * math.cos(angle) + up[2] * math.sin(angle),
    )
    sweep = 1.5 + 0.3 * span + 2.0 * abs(math.sin(radians))
    tip = (
        shoulder[0] + tip_direction[0] * span - facing[0] * sweep,
        shoulder[1] + tip_direction[1] * span - facing[1] * sweep,
        shoulder[2] + tip_direction[2] * span - facing[2] * sweep,
    )
    return shoulder, tip


def _wing_paddle(*, yaw: float, pose: Pose, side: int, center: Point) -> WingPaddle:
    """Return where a spread wing sits on screen: its leading edge projected from 3D.

    Returns:
        The paddle.

    """
    shoulder, tip = _wing_shoulder_and_tip(yaw=yaw, pose=pose, side=side)
    shoulder_x, shoulder_y, _ = world_to_view(vector=shoulder)
    tip_x, tip_y, _ = world_to_view(vector=tip)
    root = (center[0] + shoulder_x, center[1] - shoulder_y)
    edge = (tip_x - shoulder_x, -(tip_y - shoulder_y))
    # keep the whole wing inside the frame (one pixel of margin plus the outline)
    reach_x = root[0] + edge[0]
    if reach_x < WING_REACH_LEFT or reach_x > WING_REACH_RIGHT:
        limit = WING_REACH_LEFT if reach_x < WING_REACH_LEFT else WING_REACH_RIGHT
        factor = (limit - root[0]) / edge[0]
        edge = (edge[0] * factor, edge[1] * (0.5 + 0.5 * factor))
    length = max(math.hypot(*edge), 1e-6)
    perpendicular = (-edge[1] / length, edge[0] / length)
    trailing = (-math.sin(math.radians(yaw)), 0.8)
    if perpendicular[0] * trailing[0] + perpendicular[1] * trailing[1] < 0:
        perpendicular = (-perpendicular[0], -perpendicular[1])
    return WingPaddle(
        root=root, edge=edge, length=length, perpendicular=perpendicular, chord=pose.wing_chord
    )


def _wing_paddle_glyph(*, span_fraction: float, chord_fraction: float, finger_phase: float) -> str:
    """Return a paddle's glyph: bands across the chord, shadow lines and amber tips on primaries.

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
    primaries = span_fraction > PRIMARIES_FROM
    if chord_fraction > SHADOW_LINE_CHORD and finger_phase > SHADOW_LINE_PHASE and primaries:
        glyph = 'k'  # shadow line between primaries
    if chord_fraction > AMBER_TIP_CHORD and finger_phase < AMBER_TIP_PHASE and primaries:
        glyph = 'e'  # amber feather tips
    return glyph


def _wing_paddle_samples(*, paddle: WingPaddle) -> Iterator[tuple[Cell, str]]:
    """Yield the pixels of a paddle wing with their glyphs, root to tip, up to the fingers' ends.

    Yields:
        (pixel, glyph).

    """
    fingers = max(3, int(paddle.length / 2.4))
    steps_along = max(10, int(paddle.length * 3))
    steps_across = max(8, int(paddle.chord * 3))
    for along_index in range(steps_along + 1):
        span_fraction = along_index / steps_along
        finger_phase = (span_fraction * fingers) % 1.0
        reach = (
            1.0
            if finger_phase < FINGER_LENGTH or span_fraction < PRIMARIES_FROM
            else FINGER_GAP_REACH
        )
        local_chord = paddle.chord * (1.0 - 0.5 * span_fraction * span_fraction)
        for across_index in range(steps_across + 1):
            chord_fraction = across_index / steps_across
            if chord_fraction > reach:
                continue
            x = (
                paddle.root[0]
                + paddle.edge[0] * span_fraction
                + paddle.perpendicular[0] * local_chord * chord_fraction
            )
            y = (
                paddle.root[1]
                + paddle.edge[1] * span_fraction
                + paddle.perpendicular[1] * local_chord * chord_fraction
            )
            glyph = _wing_paddle_glyph(
                span_fraction=span_fraction,
                chord_fraction=chord_fraction,
                finger_phase=finger_phase,
            )
            yield to_cell(x=x, y=y), glyph


def _spread_wing(canvas: Canvas, *, yaw: float, pose: Pose, side: int, center: Point) -> None:
    """One spread wing as a paddle in screen space, so it keeps its width from every direction.

    The leading edge runs from the shoulder to the tip (projected from 3D, so the stroke angle
    and sweep follow the facing direction); the chord is then laid perpendicular to that edge on
    the trailing side, at full width, instead of being foreshortened. The trailing edge has
    fingered primaries and amber feather tips.
    """
    paddle = _wing_paddle(yaw=yaw, pose=pose, side=side, center=center)
    for cell, glyph in _wing_paddle_samples(paddle=paddle):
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


# Crest prongs: the side prongs sit this far out (pixels, from the front) and shift this much
# with the head's turn; the middle one shifts less
PRONG_SPACING: Final = 3.3
PRONG_TURN_SHIFT: Final = 1.2
MIDDLE_PRONG_TURN_SHIFT: Final = 0.6
PRONG_HEIGHT: Final = 3.0
# Side prongs lean out one pixel every this many rows, when seen this much from the front
PRONG_LEAN_ROWS: Final = 3
PRONG_LEAN_VIEW: Final = 0.3
# The middle prong gets a hot tip once it is this tall
MIDDLE_PRONG_TIP_HEIGHT: Final = 3


def _prong_column(*, head: Head, side: int) -> int:
    """Return the screen column a crest prong stands in (side -1, 0 or 1).

    Returns:
        The column.

    """
    radians = math.radians(head.yaw)
    if side == 0:
        return round(head.center[0] + math.sin(radians) * MIDDLE_PRONG_TURN_SHIFT - 0.5)
    return round(
        head.center[0]
        + side * PRONG_SPACING * math.cos(radians)
        + math.sin(radians) * side * PRONG_TURN_SHIFT
        - 0.5
    )


def _crest_prong(canvas: Canvas, *, head: Head, side: int, pose: Pose) -> None:
    """One of the three electrode prongs of the crest: side -1, 0 (center, tallest) or 1.

    Prongs stand on the crown at fixed screen heights; their spacing follows the head's yaw
    (wide from the front, stacked in profile). `pose.tuft_lift` shortens them (negative) or
    lengthens them (positive).
    """
    spread = math.cos(math.radians(head.yaw))
    column = _prong_column(head=head, side=side)
    offset = (column + 0.5 - head.center[0]) / HEAD_RADII[0]
    crown_y = head.center[1] - HEAD_RADII[1] * math.sqrt(max(0.0, 1.0 - offset * offset))
    crown_row = round(crown_y)
    height = max(1, round(PRONG_HEIGHT + pose.tuft_lift))
    canvas.paint(x=column, y=crown_row, glyph='Y')
    for step in range(1, height + 1):
        row = crown_row - step
        lean = side * (step // PRONG_LEAN_ROWS) if spread > PRONG_LEAN_VIEW else 0
        canvas.paint(x=column + lean, y=row, glyph='Z' if step < height else 'e')
        canvas.paint(x=column + lean + 1, y=row, glyph='y' if step < height else 'f')
    if side == 0 and height >= MIDDLE_PRONG_TIP_HEIGHT:
        canvas.paint(x=column, y=crown_row - height, glyph='f')


# A side view turns the head this many degrees back toward the viewer
HEAD_TURN_TOWARD_VIEWER: Final = 28.0
# The eyes: their azimuth either side of the face and base elevation, in degrees
EYE_AZIMUTH: Final = 28.0
EYE_ELEVATION: Final = 2.0
# The facial disc: two lobes around the eyes and one around the beak, each this wide (degrees),
# below this elevation
FACE_DISC_LOBE_AZIMUTH: Final = 24.0
FACE_DISC_BEAK_ELEVATION: Final = -12.0
FACE_DISC_LOBE_COSINE: Final = math.cos(math.radians(32.0))
FACE_DISC_TOP: Final = 50.0
# Nickel plate: specular above this light level
NICKEL_SPECULAR: Final = 0.9
# The crown seam runs between these elevations; lit above the light level
CROWN_SEAM_BOTTOM: Final = 51.0
CROWN_SEAM_TOP: Final = 57.0
CROWN_SEAM_LIT: Final = 0.6
# Below this elevation is the neck ring, lit above the light level
NECK_RING_TOP: Final = -48.0
NECK_RING_LIT: Final = 0.5
# Ellipse distances: inside the first is socket, inside the second is socket rim
SOCKET_EDGE: Final = 1.0
SOCKET_RIM_EDGE: Final = 1.45
# A socket pixel this far behind the head's facing is not drawn as socket
SOCKET_BACK_LIMIT: Final = -2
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


def _head_pixel(*, surface: HeadSurface, normal: Vector) -> tuple[str, list[int]]:
    """Return a head pixel's glyph: nickel plate, crown seam, neck ring, facial disc, sockets.

    Returns:
        (glyph, indices of the eye sockets the pixel belongs to).

    """
    world = view_to_world(vector=normal)
    elevation = math.degrees(math.asin(max(-1.0, min(1.0, world[1]))))
    light = dot(normal, LIGHT)
    glyph = shade(ramp=NICKEL, normal_view=normal, shift=-1)
    if light > NICKEL_SPECULAR:
        glyph = 'G'
    seam = CROWN_SEAM_BOTTOM < elevation < CROWN_SEAM_TOP
    if seam:
        glyph = 'Y' if light < CROWN_SEAM_LIT else 'Z'  # crown seam
    sockets: list[int] = []
    if elevation < NECK_RING_TOP:
        glyph = 'Y' if light < NECK_RING_LIT else 'y'  # neck ring
    elif elevation > NECK_RING_TOP and not seam:
        if (
            any(dot(world, center) > FACE_DISC_LOBE_COSINE for center in surface.face_centers)
            and elevation < FACE_DISC_TOP
        ):
            glyph = pick(ramp=FACE_DISC, brightness=0.2 + 0.8 * max(0.0, light))
        azimuth = math.degrees(math.atan2(world[0], world[2]))
        glyph, sockets = _socket_glyph(
            surface=surface, glyph=glyph, world=world, angles=(azimuth, elevation)
        )
    return glyph, sockets


def _draw_head_surface(canvas: Canvas, *, head: Head, pose: Pose) -> list[set[Cell]]:
    """Paint the nickel plate, its seam, neck ring, facial disc and sockets; return the sockets.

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
    sockets: list[set[Cell]] = [set(), set()]
    for x, y, normal in ellipsoid_pixels(
        center=head.center, radius_x=HEAD_RADII[0], radius_y=HEAD_RADII[1]
    ):
        glyph, socket_indices = _head_pixel(surface=surface, normal=normal)
        for index in socket_indices:
            sockets[index].add((x, y))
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
    """Nickel plate head: crest, seam, dark facial disc, cyan filament eyes, brass beak."""
    # The head turns toward the viewer so side views still show a cheek and an eye.
    head = Head(
        yaw=yaw + pose.head_turn - HEAD_TURN_TOWARD_VIEWER * math.sin(math.radians(yaw)),
        center=center,
    )
    for side in (-1, 0, 1):
        _crest_prong(canvas, head=head, side=side, pose=pose)
    sockets = _draw_head_surface(canvas, head=head, pose=pose)
    _draw_eyes(canvas, head=head, pose=pose, sockets=sockets, eye_glyphs=eye_glyphs)
    _draw_beak(canvas, head=head, pose=pose)


class RingStyle(BaseModel):
    """How the sound rings look: their young and fading glyphs, angular reach and sides."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    near: str = 'c'
    far: str = 'd'
    half_angle: float = 40.0
    sides: tuple[int, ...] = (-1, 1)


# A ring starts this far from the head's center and travels this much further over a cycle; it is
# young (near glyph) for the first part of the cycle. Rings are flattened vertically.
RING_START_RADIUS: Final = 9.0
RING_TRAVEL: Final = 4.5
RING_YOUNG: Final = 0.55
RING_FLATTENING: Final = 0.8
RING_ANGLE_STEP: Final = 3
RINGS_CENTER: Final = (16.0, 11.0)


def sound_rings(
    canvas: Canvas, *, phase: float, center: Point = RINGS_CENTER, style: RingStyle | None = None
) -> None:
    """Triode's amplification mark: two arcs of sound waves on each side of the head.

    phase 0..1 is how far the newest ring has traveled; a second ring trails it by half a cycle.
    Rings brighten (near) while young and dim (far) as they fade. Paints empty pixels only.
    """
    style = style or RingStyle()
    for offset in (0.0, 0.5):
        progress = (phase + offset) % 1.0
        radius = RING_START_RADIUS + RING_TRAVEL * progress
        glyph = style.near if progress < RING_YOUNG else style.far
        for degrees in range(-int(style.half_angle), int(style.half_angle) + 1, RING_ANGLE_STEP):
            for side in style.sides:
                x = round(center[0] + side * radius * math.cos(math.radians(degrees)))
                y = round(center[1] + radius * RING_FLATTENING * math.sin(math.radians(degrees)))
                canvas.paint(x=x, y=y, glyph=glyph, only_empty=True)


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
