"""Patch: palette and drawing API for the 32x32 glyph-grid owl.

Design: a scrappy patchwork rag-doll owl stitched from mismatched fabric (mustard, teal, plum felt
and denim wings, an oatmeal burlap belly) with visible cream stitches along every seam, two
mismatched button eyes (a brass one and a Lucid-cyan one), and coiled patch cables for the crest
tufts and the tail, each ending in a chrome jack plug. A small cyan tag is sewn on the chest.

Everything is a function of a yaw angle. The body and head are shaded ellipsoids lit from the
upper left; the patchwork is a fixed set of fabric seeds on the sphere (nearest seed wins, seams
where two are close), rotated with the facing, so the eight directions come from one code path and
the patches stay attached to the owl. The pose model and sheet plumbing follow the earlier owls
(Hertz's owl.py); the drawing is Patch's own.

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

# glyph: (red, green, blue, alpha). Mustard, teal and plum felt, oatmeal burlap, denim, cream
# thread.
PALETTE: Final[Mapping[str, tuple[int, int, int, int]]] = MappingProxyType({
    '@': (255, 0, 255, 255),  # transparency key
    'o': (34, 18, 30, 255),  # outline
    # mustard felt, dark to light
    'a': (122, 84, 14, 255),
    'b': (184, 130, 22, 255),
    'e': (230, 176, 42, 255),
    'f': (250, 216, 104, 255),
    # teal felt
    'k': (14, 70, 80, 255),
    'K': (22, 112, 116, 255),
    'n': (40, 160, 152, 255),
    'N': (112, 206, 186, 255),
    # plum felt
    'H': (66, 28, 68, 255),
    'I': (104, 46, 100, 255),
    'J': (146, 74, 134, 255),
    'j': (190, 120, 172, 255),
    # oatmeal burlap (belly, face ring)
    '1': (148, 126, 94, 255),
    '2': (188, 164, 124, 255),
    '3': (222, 200, 158, 255),
    '4': (244, 230, 196, 255),
    # denim, for the wings
    '5': (20, 30, 76, 255),
    '7': (34, 54, 116, 255),
    '8': (54, 86, 158, 255),
    '9': (96, 130, 194, 255),
    # button glass and cream thread
    '6': (24, 14, 26, 255),
    'O': (240, 228, 194, 255),  # thread
    'P': (255, 248, 226, 255),  # thread, light
    'Q': (255, 255, 255, 255),  # glint
    'R': (168, 146, 104, 255),  # thread in shadow
    # coiled patch cable
    'g': (58, 66, 100, 255),
    'G': (104, 116, 160, 255),
    'h': (168, 184, 226, 255),
    # chrome plug
    'Z': (238, 242, 250, 255),
    'y': (164, 172, 194, 255),
    'Y': (92, 98, 124, 255),
    # plug collars
    'D': (206, 46, 54, 255),  # red
    'S': (150, 214, 64, 255),  # lime
    # Lucid cyan
    'c': (79, 227, 255, 255),
    'C': (214, 252, 255, 255),
    'd': (24, 110, 140, 255),
    # beak and feet (burnt orange)
    'B': (226, 124, 44, 255),
    't': (146, 68, 28, 255),
    # ground shadow
    'z': (0, 0, 0, 96),
    'x': (0, 0, 0, 48),
    # emote colors (shared base, so the emote modules need no extension)
    'L': (255, 92, 140, 255),  # heart pink
    'm': (190, 36, 96, 255),  # heart shade
    'M': (255, 184, 208, 255),  # heart highlight
    'p': (150, 214, 255, 255),  # tear / sweat light
    'q': (64, 140, 214, 255),  # tear / sweat shade
    'r': (255, 232, 110, 255),  # sparkle yellow
    's': (176, 128, 255, 255),  # confusion violet
    'T': (104, 66, 190, 255),  # confusion violet shade
    'u': (255, 64, 32, 255),  # anger red
    'U': (168, 24, 12, 255),  # anger dark red
    'v': (255, 228, 90, 255),  # bulb filament yellow
    'V': (214, 150, 28, 255),  # bulb amber shade
    'W': (255, 251, 214, 255),  # bulb white-hot
})

# Soft glyphs are not part of the silhouette: no outline is drawn around them.
SOFT_GLYPHS: Final = frozenset('zx')

EYE_HALF_WIDTH: Final = 22.0  # degrees of azimuth
EYE_HALF_HEIGHT: Final = 27.0  # degrees of elevation
MUSTARD: Final = 'abef'
TEAL: Final = 'kKnN'
PLUM: Final = 'HIJj'
FABRICS: Final = (MUSTARD, TEAL, PLUM)
# The fabrics' indexes in FABRICS that get a texture
TEAL_FABRIC: Final = 1
PLUM_FABRIC: Final = 2
BELLY: Final = '1234'
WING: Final = '5789'
RIM_GLYPHS: Final = ('b', 'c')  # the left button is brass, the right one Lucid cyan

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


# --------------------------------------------------------------------------------------
# Canvas
# --------------------------------------------------------------------------------------
class Canvas:
    """A 32x32 grid of glyphs. Out-of-range writes are ignored."""

    def __init__(self) -> None:
        """Start with every pixel the transparency key."""
        self.grid = GlyphGrid(fill=KEY)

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
    view_x, view_y, view_z = world_to_view(vector=point)
    return center[0] + view_x * radius_x, center[1] - view_y * radius_y, view_z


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
    'open': ['...', 'Q..', '...', '...', '...'],
    'open_low': ['...', '...', '...', 'Q..', '...'],
    'wide': ['.O.', 'OQO', 'O.O', 'OPO', '.O.'],
}
# The eye shapes are 3 wide and 5 tall; squashed to 2 or 1 columns as a screen turns away
EYE_SHAPE_WIDTH: Final = 3
EYE_SHAPE_HALF_HEIGHT: Final = 2.5
EYE_SHAPE_COLUMNS: Final[Mapping[int, list[int]]] = {3: [0, 1, 2], 2: [0, 2], 1: [1]}

# Older pose names (from the shared pose model) map onto sewn pupil shapes.
WAVES: Final[Mapping[str, str]] = {
    'sine': 'open',
    'sine_slow': 'open',
    'sine_fast': 'open',
    'sine_low': 'open_low',
    'square': 'open',
    'square_fast': 'open',
    'spike': 'wide',
    'spike_fast': 'wide',
    'blip': 'open',
    'flat': 'line',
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


# --------------------------------------------------------------------------------------
# Parts
# --------------------------------------------------------------------------------------
BODY_CENTER: Final = (16.0, 20.2)
BODY_RADII: Final = (6.4, 5.6)
HEAD_CENTER: Final = (16.0, 12.0)
HEAD_RADII: Final = (8.9, 6.4)
SHADOW_CENTER_X: Final = 16.0
SHADOW_CENTER_Y: Final = 30.8
# A shadow scale at or below this draws nothing
SHADOW_MINIMUM_SCALE: Final = 0.05
# Shadow pixels whose ellipsoid normal points this much toward the viewer are the darker ring
SHADOW_CORE: Final = 0.55
# A view this much sideways or less shows the feet from the front or back: a second toe
FRONT_FOOT_VIEW: Final = 0.4
# Facing this far away from the viewer (cos yaw below it), the tail is drawn over the body
FACING_AWAY: Final = -0.2

type Seed = tuple[float, float, int]

# Fabric seeds on the sphere in body-fixed (azimuth, elevation, fabric index) coordinates. The
# nearest seed picks the fabric; a seam (with stitches) runs where the two nearest are close.
BODY_PATCHES: Final[tuple[Seed, ...]] = (
    (-55.0, 25.0, 0), (55.0, 30.0, 1), (-75.0, -25.0, 2), (70.0, -22.0, 0),
    (-110.0, 30.0, 1), (112.0, 22.0, 2), (180.0, 38.0, 2), (150.0, -28.0, 1),
    (-150.0, -22.0, 0), (180.0, -55.0, 0), (0.0, 70.0, 1), (-30.0, -58.0, 1),
)  # fmt: skip
HEAD_PATCHES: Final[tuple[Seed, ...]] = (
    (-50.0, 45.0, 0), (50.0, 45.0, 1), (-110.0, 0.0, 2), (110.0, 0.0, 0),
    (0.0, 78.0, 2), (180.0, 30.0, 1), (180.0, -30.0, 0), (-60.0, -50.0, 1), (60.0, -50.0, 2),
)  # fmt: skip
SEAM_WIDTH: Final = 0.045


def patch_lookup(*, patches: tuple[Seed, ...], world: Vector, yaw: float) -> tuple[int, float]:
    """Fabric index at a world-space direction and the margin to the next-nearest seed.

    Returns:
        (the nearest seed's fabric index, how much nearer it is than the next seed).

    """
    azimuth, elevation = surface_angles(world=world)
    point = direction_vector(azimuth_degrees=azimuth - yaw, elevation_degrees=elevation)
    scored = sorted(
        (
            (
                dot(
                    point,
                    direction_vector(
                        azimuth_degrees=seed_azimuth, elevation_degrees=seed_elevation
                    ),
                ),
                fabric,
            )
            for seed_azimuth, seed_elevation, fabric in patches
        ),
        reverse=True,
    )
    return scored[0][1], scored[0][0] - scored[1][0]


def fabric_pixel(*, fabric: int, normal: Vector, cell: Cell, margin: float) -> str:
    """Shade one pixel of felt: texture per fabric, darker seam, dashed cream stitches on the seam.

    Returns:
        The glyph.

    """
    x, y = cell
    shift = 0
    if fabric == TEAL_FABRIC and (x + y) % 4 == 0:
        shift = -1  # teal pinstripe
    elif fabric == PLUM_FABRIC and x % 3 == 1 and y % 3 == 1:
        shift = 1  # plum polka dot
    if margin < SEAM_WIDTH:
        if (x + y) % 2 == 0:
            return 'O'
        shift = -1
    return shade(ramp=FABRICS[fabric], normal_view=normal, shift=shift)


def draw_shadow(canvas: Canvas, *, center_x: float, scale: float = 1.0) -> None:
    """Soft two-ring ground shadow in the last rows. Paints empty pixels only."""
    if scale <= SHADOW_MINIMUM_SCALE:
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


# A chrome jack plug seen tip up, down, right or left; '@' is the colored collar
PLUGS: Final[Mapping[str, list[str]]] = {
    'up': ['.Z.', 'ZyY', '@@@'],
    'down': ['@@@', 'ZyY', '.Z.'],
    'right': ['@yy', '@yZ', '@YY'],
    'left': ['yy@', 'Zy@', 'YY@'],
}
COLLAR: Final = '@'


def draw_plug(canvas: Canvas, *, tip_direction: str, corner: Cell, ring: str) -> None:
    """A chrome jack plug with a colored collar. ``corner`` is the top-left of its 3x3 cell."""
    for row_index, row in enumerate(PLUGS[tip_direction]):
        for column, plug_glyph in enumerate(row):
            if plug_glyph != CLEAR:
                canvas.paint(
                    x=corner[0] + column,
                    y=corner[1] + row_index,
                    glyph=ring if plug_glyph == COLLAR else plug_glyph,
                )


# A cable coil is lit above this offset from its axis and dark below its negative
COIL_LIT: Final = 0.35


def coil_glyph(offset: float) -> str:
    """A helical cable: the coil is dark where it turns away, lit where it faces the light.

    Returns:
        The glyph.

    """
    if offset > COIL_LIT:
        return 'h'
    return 'g' if offset < -COIL_LIT else 'G'


class TailPath(BaseModel):
    """The tail cable's path: where it starts, which way it runs and coils, how long it is."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    base: Point
    travel: Point  # unit direction of travel
    sideways: Point  # unit direction of the coil's swing
    length: float


def _tail_path(*, yaw: float, center: Point) -> TailPath:
    """Return where the tail cable starts and runs for a facing direction.

    Returns:
        The path.

    """
    facing = direction_vector(azimuth_degrees=yaw, elevation_degrees=0)
    side_view = abs(facing[0])
    front_view = 1.0 - side_view
    if facing[2] < FACING_AWAY:
        base = (center[0] - facing[0] * 1.0, center[1] + 0.5)
        travel = (-facing[0] * 0.5, 1.0)
        length = 7.5
    else:
        base = (
            center[0] - facing[0] * 2.0 + 3.6 * front_view,
            center[1] + 3.6 + 0.9 * front_view,
        )
        travel = (-facing[0] * 0.95 + 0.85 * front_view, 0.15 + 0.3 * front_view)
        length = 8.5 * (0.75 + 0.25 * side_view)
    travel_length = math.hypot(*travel)
    travel = (travel[0] / travel_length, travel[1] / travel_length)
    return TailPath(base=base, travel=travel, sideways=(-travel[1], travel[0]), length=length)


def _tail_samples(*, path: TailPath, pose: Pose) -> Iterator[tuple[Cell, float]]:
    """Yield each pixel along the tail cable with the coil's offset there.

    Yields:
        (pixel, coil offset), a pixel once per step (it may repeat).

    """
    steps = int(path.length * 3)
    for step in range(steps + 1):
        along = step / steps
        coil = 1.3 * math.sin(2.0 * math.pi * (2.4 * along + pose.tail_phase)) * (0.4 + 0.6 * along)
        x = path.base[0] + path.travel[0] * path.length * along + path.sideways[0] * coil
        y = (
            path.base[1]
            + path.travel[1] * path.length * along
            + path.sideways[1] * coil
            - pose.tail_lift * along
        )
        yield to_cell(x=x, y=y), coil


def draw_tail(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """A coiled patch cable for a tail, ending in a lime-collared jack plug.

    From the side it trails behind in a spring; from the front it pokes out to the owl's right; from
    behind it hangs straight down over the back, so ne/n/nw have a readable tail.
    """
    path = _tail_path(yaw=yaw, center=center)
    last: Cell = (round(path.base[0]), round(path.base[1]))
    previous: Cell | None = None
    for cell, coil in _tail_samples(path=path, pose=pose):
        if cell != previous:
            canvas.paint(x=cell[0], y=cell[1], glyph=coil_glyph(coil))
            previous = cell
            last = cell
    if abs(path.travel[0]) > abs(path.travel[1]):
        rightward = path.travel[0] > 0
        draw_plug(
            canvas,
            tip_direction='right' if rightward else 'left',
            corner=(last[0] - (0 if rightward else 1), last[1] - 1),
            ring='S',
        )
    else:
        draw_plug(canvas, tip_direction='down', corner=(last[0] - 1, last[1]), ring='S')


# Folded wings: where they sit on the body (degrees from the facing direction and elevation)
FOLDED_WING_AZIMUTH: Final = 104.0
FOLDED_WING_HALF_WIDTH: Final = 44.0
FOLDED_WING_TOP: Final = 52.0
FOLDED_WING_BOTTOM: Final = 64.0
FOLDED_WING_HEIGHT: Final = 118.0
FOLDED_WING_FEATHER_HEIGHT: Final = 10.0
FOLDED_WING_FEATHER_TOP: Final = 20.0
FOLDED_WING_STITCH_TOP: Final = -34.0
FOLDED_WING_FRAYED_TOP: Final = -48.0
BELLY_HALF_ANGLE: Final = 40.0
# The belly's stitched edge is this much of a cosine wide
BELLY_STITCH_WIDTH: Final = 0.035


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
    taper = (elevation + FOLDED_WING_BOTTOM) / FOLDED_WING_HEIGHT
    on_wing = (
        taper > 0.0
        and abs(angle_difference(angle=azimuth, reference=wing_center))
        <= FOLDED_WING_HALF_WIDTH * math.sqrt(taper)
        and elevation < FOLDED_WING_TOP
    )
    if not on_wing:
        return glyph
    stitched = (cell[0] + cell[1]) % 2 == 0
    feather_line = (
        int((elevation + FOLDED_WING_BOTTOM) / FOLDED_WING_FEATHER_HEIGHT) % 2 == 0
        and elevation < FOLDED_WING_FEATHER_TOP
    )
    glyph = shade(ramp=WING, normal_view=normal, shift=-1 if feather_line else 0)
    if feather_line and stitched:
        glyph = 'R'
    if elevation < FOLDED_WING_STITCH_TOP and stitched:
        glyph = 'O' if elevation < FOLDED_WING_FRAYED_TOP else '9'
    return glyph


def _belly_glyph(
    *, glyph: str, cell: Cell, normal: Vector, belly_dot: float, belly_cosine: float
) -> str:
    """Return a body pixel's glyph where the burlap belly covers it (else the glyph it had).

    Args:
        glyph: The pixel's glyph so far.
        cell: The pixel.
        normal: Its view-space normal.
        belly_dot: How far its surface faces the belly's direction (a cosine).
        belly_cosine: The cosine at the belly's edge.

    Returns:
        The glyph.

    """
    if belly_dot <= belly_cosine:
        return glyph
    x, y = cell
    weave = -1 if x % 2 == 0 and y % 2 == 0 else 0
    glyph = shade(ramp=BELLY, normal_view=normal, shift=weave)
    if belly_dot < belly_cosine + BELLY_STITCH_WIDTH and (x + y) % 2 == 0:
        glyph = 'O'
    return glyph


def draw_body(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """The torso: patchwork felt, burlap belly, folded denim wings, sewn chest tag."""
    center_x, center_y = center
    radius_x = BODY_RADII[0] + 0.4 * pose.breath
    radius_y = BODY_RADII[1] + 0.25 * pose.breath
    belly_direction = direction_vector(azimuth_degrees=yaw, elevation_degrees=-6)
    belly_cosine = math.cos(math.radians(BELLY_HALF_ANGLE))
    wing_centers = (
        [yaw + FOLDED_WING_AZIMUTH, yaw - FOLDED_WING_AZIMUTH] if pose.wings == 'folded' else []
    )
    for x, y, normal in ellipsoid_pixels(center=center, radius_x=radius_x, radius_y=radius_y):
        world = view_to_world(vector=normal)
        fabric, margin = patch_lookup(patches=BODY_PATCHES, world=world, yaw=yaw)
        glyph = fabric_pixel(fabric=fabric, normal=normal, cell=(x, y), margin=margin)
        glyph = _belly_glyph(
            glyph=glyph,
            cell=(x, y),
            normal=normal,
            belly_dot=dot(world, belly_direction),
            belly_cosine=belly_cosine,
        )
        angles = surface_angles(world=world)
        for wing_center in wing_centers:
            glyph = _folded_wing_glyph(
                glyph=glyph, cell=(x, y), normal=normal, angles=angles, wing_center=wing_center
            )
        canvas.paint(x=x, y=y, glyph=glyph)
    # a ragged hem of stitched loops along the bottom edge
    bottom = round(center_y + radius_y) - 1
    origin_x = round(center_x)
    for column in range(round(center_x - radius_x) + 1, round(center_x + radius_x)):
        if (column - origin_x) % 2 == 0:
            canvas.paint(x=column, y=bottom + 1, glyph='R')
    draw_chest_wave(canvas, yaw=yaw, pose=pose, center=center)


# The chest tag shows from this depth toward the viewer, and in full from the second
CHEST_WAVE_VISIBLE: Final = 0.45
CHEST_WAVE_FULL: Final = 0.8
# Gem brightness from which the tag is cyan, and from which its peak is white-hot
CHEST_WAVE_LIT: Final = 0.35
CHEST_WAVE_PEAK: Final = 0.7


def draw_chest_wave(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """A small Lucid-cyan tag sewn on the chest, shown when the chest turns toward the viewer."""
    direction = direction_vector(azimuth_degrees=yaw, elevation_degrees=-4)
    screen_x, screen_y, depth = project(
        point=direction,
        center=(center[0], center[1] + 0.5),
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
        canvas.paint(x=cell_x, y=cell_y, glyph=peak)
        canvas.paint(x=cell_x - 1, y=cell_y, glyph=body)
        canvas.paint(x=cell_x, y=cell_y + 1, glyph='d')
    else:
        canvas.bitmap(rows=['O...O', '.cCc.', '.cdc.', 'O...O'], x=cell_x - 2, y=cell_y - 1)


# Wing glyph bands across the chord (from the leading edge), and the frayed tips' band
WING_LEADING_BAND: Final = 0.12
WING_MIDDLE_BAND: Final = 0.45
WING_TRAILING_BAND: Final = 0.78
WING_TIP_DEPTH: Final = 0.12
WING_TIP_FROM: Final = 0.5
# The quilting stitches run this close to the middle of the chord
WING_STITCH_HALF_WIDTH: Final = 0.05
WING_FEATHERS: Final = 4
# The sawtooth edge ends at this fraction of the span; past it the edge is flat
SPREAD_WING_SAWTOOTH_END: Final = 0.96
SIDE_WING_SAWTOOTH_END: Final = 0.95
SIDE_WING_LEADING_BAND: Final = 0.14
# A wing this far toward the viewer (or less) sits behind the body
WING_IN_FRONT_DEPTH: Final = 0.3
# A view this sideways (|sin yaw|) or more draws the wings in the screen plane (``_side_wing``)
SIDE_VIEW: Final = 0.5
# Seen this nearly head-on (|sin yaw| below it), both side wings count as near
HEAD_ON_VIEW: Final = 0.3


def _spread_wing_glyph(*, chord_fraction: float, edge: float, span_index: int) -> str:
    """Return a spread wing's glyph at a fraction across its chord.

    Returns:
        The glyph.

    """
    if chord_fraction < WING_LEADING_BAND:
        glyph = '9'
    elif chord_fraction < WING_MIDDLE_BAND:
        glyph = '8'
    elif chord_fraction < WING_TRAILING_BAND:
        glyph = '7'
    else:
        glyph = '5'
    if abs(chord_fraction - WING_TIP_FROM) < WING_STITCH_HALF_WIDTH and span_index % 2 == 0:
        glyph = 'R'  # quilting stitches
    if chord_fraction > edge - WING_TIP_DEPTH and chord_fraction > WING_TIP_FROM:
        glyph = 'O'  # frayed thread tips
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
) -> Iterator[tuple[Vector, int, float, float]]:
    """Yield the points of a spread wing's sheet, up to its sawtooth trailing edge.

    Yields:
        (point in unit-sphere space, index along the span, fraction across the chord, the
        edge's fraction there).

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
                point = _between(start=lead, end=trail, fraction=chord_fraction)
                yield point, span_index, chord_fraction, edge


def _spread_wing(canvas: Canvas, *, yaw: float, pose: Pose, side: int, center: Point) -> None:
    """A spread wing in 3D: a sheet from the shoulder to the tip with a sawtooth trailing edge."""
    for world, span_index, chord_fraction, edge in _spread_wing_samples(
        yaw=yaw, pose=pose, side=side
    ):
        view_x, view_y, _ = world_to_view(vector=world)
        # feathers hang in screen space so an edge-on wing keeps a width
        view_y -= chord_fraction * pose.wing_chord * 0.62
        cell = to_cell(x=center[0] + view_x, y=center[1] - view_y)
        glyph = _spread_wing_glyph(chord_fraction=chord_fraction, edge=edge, span_index=span_index)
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


def _side_wing_samples(*, wing: SideWing) -> Iterator[tuple[Point, int, float, float]]:
    """Yield the screen points of a side-view wing, up to its sawtooth trailing edge.

    Yields:
        (screen point, index along the span, fraction across the chord, the edge's fraction
        there).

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
            yield (x, y), along_index, chord_fraction, edge


def _side_wing(canvas: Canvas, *, yaw: float, pose: Pose, side: int, center: Point) -> None:
    """A wing seen from the side: it pivots at the shoulder in the screen plane, like a lever.

    Used for the east-ish and west-ish views, where a true 3D wing would collapse into a thin
    line. Wing angle 90 points straight up, 0 straight back, negative down and back. The wing on
    the far side is drawn a little higher, shorter and darker, so the pair reads as two wings.
    """
    wing = _side_wing_shape(yaw=yaw, pose=pose, side=side, center=center)
    for point, along_index, chord_fraction, edge in _side_wing_samples(wing=wing):
        glyph = WING[_side_wing_level(chord_fraction=chord_fraction, near=wing.near)]
        if abs(chord_fraction - WING_TIP_FROM) < WING_STITCH_HALF_WIDTH and along_index % 2 == 0:
            glyph = 'R'
        if chord_fraction > edge - WING_TIP_DEPTH and chord_fraction > WING_TIP_FROM:
            glyph = 'O' if wing.near else 'R'
        cell = to_cell(x=point[0], y=point[1])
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


class CableTuft(BaseModel):
    """One of the head's cable tufts: where it stands, how tall, and how its plug is collared."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    azimuth_offset: float  # degrees from the facing direction
    hooks_outward: bool  # False: stands tall and straight; True: shorter, hooks outward
    length: float  # the cable's length in pixels
    ring: str  # the plug collar's glyph
    index: int  # its place among the tufts (its coil's phase)


# Two coiled cable tufts. The left one stands tall and straight; the right one is shorter and
# hooks outward.
CABLE_TUFTS: Final = (
    CableTuft(azimuth_offset=-48.0, hooks_outward=False, length=3.0, ring='D', index=0),
    CableTuft(azimuth_offset=48.0, hooks_outward=True, length=2.5, ring='S', index=1),
)
# The tufts' cables rise from this elevation on the head
TUFT_ELEVATION: Final = 64.0
# A tuft's cable stays below this row and its plug below the top of the frame
TUFT_CABLE_TOP: Final = 4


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


def _tuft_samples(
    *, tuft: CableTuft, start: Cell, outward: int, height: float
) -> Iterator[tuple[Cell, float]]:
    """Yield each pixel along a tuft's cable with the coil's offset there.

    Yields:
        (pixel, coil offset), a pixel once per step (it may repeat).

    """
    steps = int(height * 3) + 1
    for step in range(steps + 1):
        along = step / steps
        coil = 0.9 * math.sin(2.0 * math.pi * (1.6 * along + 0.1 * tuft.index)) * along
        x = (
            start[0]
            + coil
            + (outward * 2.5 * along * along if tuft.hooks_outward else outward * along * 1.2)
        )
        y = start[1] - height * along * ((0.8 - 0.2 * along) if tuft.hooks_outward else 1.0)
        yield (round(x), max(TUFT_CABLE_TOP, round(y))), coil


def _draw_tuft_plug(canvas: Canvas, *, tuft: CableTuft, last: Cell, outward: int) -> None:
    """Draw the jack plug that ends a tuft's cable."""
    if not tuft.hooks_outward:
        draw_plug(
            canvas, tip_direction='up', corner=(last[0] - 1, max(1, last[1] - 3)), ring=tuft.ring
        )
    else:
        draw_plug(
            canvas,
            tip_direction='right' if outward > 0 else 'left',
            corner=(last[0] + (0 if outward > 0 else -2), max(1, last[1] - 2)),
            ring=tuft.ring,
        )


def _draw_tuft(canvas: Canvas, *, head: Head, pose: Pose, tuft: CableTuft, behind: bool) -> None:
    """Draw one cable tuft (a spring ending in a jack plug), if it is on the given side."""
    direction = direction_vector(
        azimuth_degrees=head.yaw + tuft.azimuth_offset, elevation_degrees=TUFT_ELEVATION
    )
    base_x, base_y, depth = _project_on_head(head=head, direction=direction)
    if (depth < 0.0) != behind:
        return
    base_cell = to_cell(x=base_x, y=base_y)
    start = (base_cell[0], base_cell[1] + 1)
    outward = 1 if base_x >= head.center[0] else -1
    height = max(1.0, tuft.length + pose.tuft_lift)
    last = start
    previous: Cell | None = None
    for cell, coil in _tuft_samples(tuft=tuft, start=start, outward=outward, height=height):
        if cell != previous:
            canvas.paint(x=cell[0], y=cell[1], glyph=coil_glyph(coil))
            previous = cell
            last = cell
    _draw_tuft_plug(canvas, tuft=tuft, last=last, outward=outward)


def _spikes(canvas: Canvas, *, head: Head, pose: Pose, behind: bool) -> None:
    """The two cable tufts on top of the head, each a spring ending in a jack plug."""
    for tuft in CABLE_TUFTS:
        _draw_tuft(canvas, head=head, pose=pose, tuft=tuft, behind=behind)


# The screens: their azimuth either side of the face and base elevation, in degrees
EYE_AZIMUTH: Final = 34.0
EYE_ELEVATION: Final = 3.0
# A side view turns the head this many degrees back toward the viewer
HEAD_TURN_TOWARD_VIEWER: Final = 28.0
# Superellipse distances: inside the first is the button's glass, inside the second its rim, and
# inside the third the burlap ring around it
BUTTON_GLASS_EDGE: Final = 0.55
BUTTON_RIM_EDGE: Final = 1.0
BUTTON_RING_EDGE: Final = 1.9
# A burlap ring pixel lit above this is shaded one step lighter
RING_LIGHT: Final = 0.2
# A screen this far toward the viewer (or less) is not drawn
SCREEN_VISIBLE: Final = 0.3
# The beak shows from this depth; facing the viewer from the second; a longer wedge below the third
BEAK_VISIBLE: Final = 0.15
BEAK_FACING: Final = 0.7
BEAK_PROFILE: Final = 0.45
# Above any row: the lid limit of an open eye
NO_LID: Final = -99


def _draw_head_surface(canvas: Canvas, *, head: Head, pose: Pose) -> list[set[Cell]]:
    """Paint the head's patchwork and the two button eyes; return each button's glass pixels.

    Returns:
        The left and right buttons' glass pixels.

    """
    eye_elevation = EYE_ELEVATION + pose.head_nod
    sockets: list[set[Cell]] = [set(), set()]
    for x, y, normal in ellipsoid_pixels(
        center=head.center, radius_x=HEAD_RADII[0], radius_y=HEAD_RADII[1]
    ):
        world = view_to_world(vector=normal)
        azimuth, elevation = surface_angles(world=world)
        fabric, margin = patch_lookup(patches=HEAD_PATCHES, world=world, yaw=head.yaw)
        glyph = fabric_pixel(fabric=fabric, normal=normal, cell=(x, y), margin=margin)
        for index, side in enumerate((-1, 1)):
            offset_azimuth = angle_difference(
                angle=azimuth, reference=head.yaw + side * EYE_AZIMUTH
            ) * math.cos(math.radians(elevation))
            offset_elevation = elevation - eye_elevation
            # a superellipse: a rounded-rectangle screen with a steel bezel around it
            distance = (
                abs(offset_azimuth / EYE_HALF_WIDTH) ** 3
                + abs(offset_elevation / EYE_HALF_HEIGHT) ** 3
            )
            if distance <= BUTTON_GLASS_EDGE:
                glyph = '6'
                sockets[index].add((x, y))
            elif distance <= BUTTON_RIM_EDGE:
                glyph = RIM_GLYPHS[index]  # the button's rim
            elif distance <= BUTTON_RING_EDGE:
                lit = dot(normal, LIGHT) > RING_LIGHT
                glyph = shade(ramp=BELLY, normal_view=normal, shift=1 if lit else 0)
        canvas.paint(x=x, y=y, glyph=glyph)
    return sockets


def _close_lid(canvas: Canvas, *, socket: set[Cell], lid: float) -> set[Cell]:
    """Paint the felt lid over the top of a button (``lid`` 0 open .. 1 closed).

    Returns:
        The button's pixels below the lid.

    """
    socket_rows = [y for _, y in socket]
    top, bottom = min(socket_rows), max(socket_rows)
    lid_limit = top + (bottom - top + 1) * lid if lid > 0.0 else NO_LID
    open_cells = {cell for cell in socket if cell[1] >= lid_limit}
    for x, y in socket:
        if y < lid_limit:
            canvas.paint(x=x, y=y, glyph='I')  # the felt eyelid
    return open_cells


def _draw_eye_shape(
    canvas: Canvas, *, rows: list[str], center_screen: Vector, open_cells: set[Cell]
) -> None:
    """Stamp a pupil shape on a button, narrower as the button turns away."""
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
    """Draw each button's lid, then its pupil shape."""
    eye_elevation = EYE_ELEVATION + pose.head_nod
    for index, (side, eye_name) in enumerate(((-1, pose.eye_left), (1, pose.eye_right))):
        eye_direction = direction_vector(
            azimuth_degrees=head.yaw + side * EYE_AZIMUTH + pose.eye_look_azimuth,
            elevation_degrees=eye_elevation + pose.eye_look_elevation,
        )
        center_screen = _project_on_head(head=head, direction=eye_direction)
        socket = sockets[index]
        if not socket or center_screen[2] < SCREEN_VISIBLE:
            continue
        open_cells = _close_lid(canvas, socket=socket, lid=pose.eye_lid)
        shape_name = WAVES.get(eye_name, eye_name)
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
    """Head: patchwork felt, two button eyes with sewn pupils, beak, cable tufts."""
    # The head turns toward the viewer so side views still show a cheek and a button.
    head = Head(
        yaw=yaw + pose.head_turn - HEAD_TURN_TOWARD_VIEWER * math.sin(math.radians(yaw)),
        center=center,
    )
    _spikes(canvas, head=head, pose=pose, behind=True)
    sockets = _draw_head_surface(canvas, head=head, pose=pose)
    _draw_screens(canvas, head=head, pose=pose, sockets=sockets, eye_glyphs=eye_glyphs)
    _draw_beak(canvas, head=head, pose=pose)
    _spikes(canvas, head=head, pose=pose, behind=False)


def draw_owl(
    direction: str,
    pose: Pose | None = None,
    *,
    finalize: bool = True,
    eye_glyphs: Mapping[str, list[str]] = EYE_GLYPHS,
) -> Canvas:
    """Draw the whole owl facing `direction` ('s', 'se', ..., 'sw').

    With finalize=False the outline and shadow are skipped so a module can add props first;
    then call finalize_canvas(canvas, pose). ``eye_glyphs`` holds the pupil shapes the pose's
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
    """Outline and ground shadow. Call once, after any props have been drawn."""
    pose = pose or Pose()
    canvas.outline()
    draw_shadow(canvas, center_x=SHADOW_CENTER_X + pose.shadow_offset_x, scale=pose.shadow)


def owl_rows(direction: str, pose: Pose | None = None) -> list[str]:
    """Convenience: the finished frame as 32 strings.

    Returns:
        The rows.

    """
    return draw_owl(direction, pose).rows()
