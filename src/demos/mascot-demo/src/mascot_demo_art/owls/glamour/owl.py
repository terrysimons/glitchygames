"""Glamour: palette and drawing API for the 32x32 glyph-grid owl.

Design: Glamour is the illusion-magic owl, a plump show-off. Opaque, pearly feathers whose hue
sweeps through a rainbow (gold, green, teal, blue, violet and back) as a band that travels
across the body and around the loop; a heart-shaped pearl face with big dark eyes, Lucid-cyan
irises and long lashes; three curling plumes on the crown; a fan of five plume feathers for a
tail, each with a gold-and-cyan eyespot; a cyan jewel on the chest. A show-off's mirror-image
decoy can stand beside it (pose.decoy_gap).

Everything is a function of a yaw angle. Body and head are shaded ellipsoids lit from the upper
left; every part is placed on the sphere by angle, so the eight directions come from one code
path (west views are rendered, never mirrored, so lighting and the wink side stay right).
The structure follows Hertz's owl.py (same sheet format and pose model); the drawing is
Glamour's own.

Conventions: x grows right, y grows down, a frame is a list of 32 strings of 32 glyphs.
"""

from __future__ import annotations

import colorsys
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

# Iridescent hue states, in the order the sheen travels: gold, green, teal, blue, violet. The
# sheen ping-pongs through them (gold ... violet ... gold), so it never touches magenta.
HUE_DEGREES: Final = (42.0, 135.0, 178.0, 222.0, 268.0)
IRIDESCENT: Final = ('efgh', 'ijkl', 'mnpq', 'rstu', 'vwxy')  # glyphs per hue, dark to light
LEVEL_SATURATION_VALUE: Final = ((0.78, 0.36), (0.68, 0.60), (0.52, 0.86), (0.28, 1.0))
SHEEN_CYCLE: Final = 8.0  # sheen units for one full ping-pong (gold to violet and back)

_BASE_PALETTE: Final = MappingProxyType({
    '@': (255, 0, 255, 255),  # transparency key
    'o': (22, 12, 44, 255),  # outline and eye socket, deep indigo
    # pearl face disc, dark to light
    'A': (122, 112, 156, 255),
    'B': (178, 168, 208, 255),
    'D': (226, 220, 240, 255),
    'E': (252, 250, 255, 255),
    # belly, rose-cream pearl
    'F': (140, 104, 124, 255),
    'G': (200, 160, 172, 255),
    'H': (240, 212, 214, 255),
    'I': (255, 244, 236, 255),
    # Lucid cyan
    'c': (79, 227, 255, 255),
    'C': (214, 252, 255, 255),
    'd': (24, 110, 140, 255),
    'Z': (255, 255, 255, 255),  # sparkle white
    # gold: beak, feet, eyespots
    'K': (255, 214, 80, 255),
    'L': (196, 128, 24, 255),
    # halo and ground shadow
    'M': (226, 214, 255, 58),
    'N': (226, 214, 255, 26),
    'z': (0, 0, 0, 96),
    'x': (0, 0, 0, 48),
    # decoy mirror image: pale glass, dark to light
    'a': (92, 108, 160, 255),
    'b': (150, 170, 216, 255),
    '0': (214, 228, 252, 255),
    # emotes
    'P': (255, 92, 120, 255),  # heart rose
    'Q': (190, 36, 70, 255),  # heart shade
    'R': (255, 196, 206, 255),  # heart highlight
    'S': (150, 214, 255, 255),  # tear light
    'T': (64, 140, 214, 255),  # tear shade
    'U': (255, 64, 32, 255),  # anger red
    'V': (168, 24, 12, 255),  # anger dark red
    'W': (255, 228, 90, 255),  # bulb yellow
    'X': (214, 150, 28, 255),  # bulb amber
    'Y': (255, 251, 214, 255),  # bulb white-hot
})


def _iridescent_colors() -> dict[str, tuple[int, int, int, int]]:
    """Return the iridescent feathers' colors: each hue's glyphs, dark to light.

    Returns:
        Glyph -> (red, green, blue, alpha).

    """
    colors: dict[str, tuple[int, int, int, int]] = {}
    for hue, glyphs in zip(HUE_DEGREES, IRIDESCENT, strict=True):
        for glyph, (saturation, value) in zip(glyphs, LEVEL_SATURATION_VALUE, strict=True):
            red, green, blue = colorsys.hsv_to_rgb(hue / 360.0, saturation, value)
            colors[glyph] = (round(red * 255), round(green * 255), round(blue * 255), 255)
    return colors


PALETTE: Final[Mapping[str, tuple[int, int, int, int]]] = MappingProxyType({
    **_BASE_PALETTE,
    **_iridescent_colors(),
})

# Soft glyphs are not part of the silhouette: no outline is drawn around them.
SOFT_GLYPHS: Final = frozenset('MNzx')
FACE_RAMP: Final = 'ABDE'
BELLY_RAMP: Final = 'FGHI'

EYE_HALF_WIDTH: Final = 24.0  # degrees of azimuth
EYE_HALF_HEIGHT: Final = 30.0  # degrees of elevation

type Cell = tuple[int, int]
type Point = tuple[float, float]
type Vector = tuple[float, float, float]

NEIGHBOR_STEPS: Final[tuple[Cell, ...]] = ((1, 0), (-1, 0), (0, 1), (0, -1))
# Halo strengths: below the first nothing is drawn; from the second the near ring is drawn and a
# far ring outside it
HALO_THRESHOLD: Final = 0.05
HALO_NEAR_RING: Final = 0.5
# In a bitmap stamped onto the canvas, this glyph leaves the canvas as it is
CLEAR: Final = '.'
OUTLINE: Final = 'o'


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

    def halo(self, *, strength: float, near: str = 'M', far: str = 'N') -> None:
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
# Shading: the light level 0 (dark) to 3 (lit) is the ambient plus the diffuse share, in quarters
AMBIENT: Final = 0.08
DIFFUSE: Final = 0.8
LIGHT_LEVELS: Final = 4
BRIGHTEST_LEVEL: Final = 3
# The sheen ping-pongs through the hue states: this far along the cycle it turns back
SHEEN_TURNAROUND: Final = 4.0
LAST_HUE_STATE: Final = 4
# Where the traveling rainbow band sits on the screen
SHEEN_SLOPE_X: Final = 0.30
SHEEN_SLOPE_Y: Final = 0.22
FRAME_CENTER: Final = 16.0
# Scallops: a feather's dark edge repeats this often across and down
SCALLOP_PERIOD: Final = 4
SCALLOP_ROW_PERIOD: Final = 2


def direction_vector(*, azimuth_degrees: float, elevation_degrees: float) -> Vector:
    """Return the world unit vector. Azimuth 0 points at the viewer, +90 to screen right; y is up.

    Returns:
        The unit vector.

    """
    azimuth = math.radians(azimuth_degrees)
    elevation = math.radians(elevation_degrees)
    return (
        math.sin(azimuth) * math.cos(elevation),
        math.sin(elevation),
        math.cos(azimuth) * math.cos(elevation),
    )


def world_to_view(*, vector: Vector) -> Vector:
    """Return a world vector as seen from the camera (tilted down by ``PITCH``).

    Returns:
        The view-space vector.

    """
    x, y, z = vector
    return (x, y * math.cos(PITCH) - z * math.sin(PITCH), y * math.sin(PITCH) + z * math.cos(PITCH))


def view_to_world(*, vector: Vector) -> Vector:
    """Return a view-space vector as a world vector.

    Returns:
        The world vector.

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
        first_value * second_value for first_value, second_value in zip(first, second, strict=True)
    )


def shade_level(*, normal_view: Vector, shift: int = 0) -> int:
    """Return the light level 0 (dark) to 3 (lit) for a view-space normal.

    Returns:
        The level.

    """
    lambert = max(0.0, dot(normal_view, LIGHT))
    return min(BRIGHTEST_LEVEL, max(0, int((AMBIENT + DIFFUSE * lambert) * LIGHT_LEVELS) + shift))


def shade(*, ramp: str, normal_view: Vector, shift: int = 0) -> str:
    """Return the glyph of a dark-to-light ramp that a view-space normal catches.

    Returns:
        The glyph.

    """
    return ramp[shade_level(normal_view=normal_view, shift=shift)]


def iridescent(*, sheen: float, level: int) -> str:
    """Return the glyph for a point on the sheen (units of SHEEN_CYCLE per loop) at a light level.

    Returns:
        The glyph.

    """
    wrapped = sheen % SHEEN_CYCLE
    hue = wrapped if wrapped <= SHEEN_TURNAROUND else SHEEN_CYCLE - wrapped
    return IRIDESCENT[min(LAST_HUE_STATE, int(hue + 0.5))][min(BRIGHTEST_LEVEL, max(0, level))]


def sheen_at(*, x: float, y: float, pose: Pose, offset: float = 0.0) -> float:
    """Return the traveling rainbow band: a diagonal ramp across the screen plus the loop phase.

    Returns:
        The sheen at a screen position.

    """
    return (
        pose.hue_phase * SHEEN_CYCLE
        + pose.sheen_scale
        * (SHEEN_SLOPE_X * (x - FRAME_CENTER) + SHEEN_SLOPE_Y * (y - FRAME_CENTER))
        + offset
    )


def scallop_cell(*, x: int, y: int, origin: Cell) -> bool:
    """Return whether a pixel is on the dark edge of a scale-like feather (a staggered scallop).

    Returns:
        True on the scallop edge.

    """
    origin_x, origin_y = origin
    return ((x - origin_x) + 2 * ((y - origin_y) % 2)) % SCALLOP_PERIOD == 0 and (
        y - origin_y
    ) % SCALLOP_ROW_PERIOD == 0


def ellipsoid_pixels(
    *, center: Point, radius_x: float, radius_y: float
) -> Iterator[tuple[int, int, Vector]]:
    """Yield (x, y, view-space normal) for each pixel of an ellipsoid seen from the front.

    Yields:
        The pixel and its normal.

    """
    center_x, center_y = center
    for y in range(math.floor(center_y - radius_y), math.ceil(center_y + radius_y) + 1):
        for x in range(math.floor(center_x - radius_x), math.ceil(center_x + radius_x) + 1):
            horizontal = (x + 0.5 - center_x) / radius_x
            vertical = (center_y - (y + 0.5)) / radius_y
            squared = horizontal * horizontal + vertical * vertical
            if squared <= 1.0:
                yield x, y, (horizontal, vertical, math.sqrt(1.0 - squared))


def project(*, point: Vector, center: Point, radius_x: float, radius_y: float) -> Vector:
    """Return where a world direction lands on an ellipsoid: screen x, screen y and depth.

    Returns:
        ``(screen x, screen y, depth)``.

    """
    view_x, view_y, view_z = world_to_view(vector=point)
    return center[0] + view_x * radius_x, center[1] - view_y * radius_y, view_z


def angle_difference(*, angle: float, reference: float) -> float:
    """Return the signed difference of two angles in degrees, wrapped to -180..180.

    Returns:
        The difference.

    """
    return (angle - reference + 180.0) % 360.0 - 180.0


def to_cell(*, x: float, y: float) -> Cell:
    """Return the pixel a sample at ``(x, y)`` falls in (pixel centers are at half units).

    Returns:
        The pixel.

    """
    return round(x - 0.5), round(y - 0.5)


# --------------------------------------------------------------------------------------
# Eyes. Shapes are 3 wide, 5 tall, centered on a dark socket. 'c' iris, 'C' pale iris, 'd' dark
# iris, 'o' pupil/lid line, 'Z' glint; other glyphs are literal palette colors. EYE_FILL names
# the socket fill for shapes that are not a dark open eye (closed lids show pearl).
# --------------------------------------------------------------------------------------
EYE_GLYPHS: Final[Mapping[str, list[str]]] = {
    'open': ['.c.', 'cZc', 'coc', 'cdc', '.d.'],
    'wide': ['ccc', 'cZc', 'cdc', 'cdc', 'ccc'],
    'dot': ['...', '...', '.Z.', '...', '...'],
    'happy': ['...', '.o.', 'o.o', '...', '...'],
    'closed': ['...', '...', '...', 'ooo', '...'],
    'droop': ['...', '...', 'o.o', '.o.', '...'],
    'laugh_left': ['o..', '.o.', '..o', '.o.', 'o..'],
    'laugh_right': ['..o', '.o.', 'o..', '.o.', '..o'],
    'heart': ['...', 'PRP', 'PPP', '.P.', '...'],
    'star': ['...', '.K.', 'KZK', '.K.', '...'],
    'spiral': ['ccc', 'c.c', 'cZc', 'c..', 'ccc'],
    'sad': ['...', 'cZc', 'cdc', '.d.', '...'],
    'glare_left': ['ooo', 'UoU', 'cUc', 'cdc', '.d.'],
    'glare_right': ['ooo', 'UoU', 'cUc', 'cdc', '.d.'],
    'question': ['ccc', '..c', '.c.', '...', '.c.'],
    'half': ['...', '...', 'cZc', 'cdc', '.d.'],
}
# A shape's socket fill: None keeps the pearl face (a shape not listed here keeps a dark socket)
EYE_FILL: Final[Mapping[str, str | None]] = MappingProxyType(
    dict.fromkeys(('happy', 'closed', 'droop', 'laugh_left', 'laugh_right'))
)
EYE_SHAPE_WIDTH: Final = 3
EYE_SHAPE_HALF_HEIGHT: Final = 2.5
# An eye turned away is squashed to fewer columns of its shape
EYE_SHAPE_COLUMNS: Final[Mapping[int, list[int]]] = {3: [0, 1, 2], 2: [0, 2], 1: [1]}
EYE_SQUASH: Final = 1.1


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
    eye_left: str = 'open'  # an EYE_GLYPHS name, or '' for a dark socket
    eye_right: str = 'open'
    eye_lid: float = 0.0  # 0 open .. 1 closed (lid comes down from the top)
    eye_look_azimuth: float = 0.0
    eye_look_elevation: float = 0.0
    lashes: bool = True
    beak_open: int = 0
    wings: str = 'folded'  # 'folded' or 'spread'
    wing_angle: float = 20.0
    wing_span: float = 10.0
    wing_chord: float = 7.0
    wing_sweep: float = -1.5
    left_foot_lift: int = 0
    right_foot_lift: int = 0
    left_foot_step: float = 0.0
    right_foot_step: float = 0.0
    feet: bool = True
    shadow: float = 1.0
    shadow_offset_x: int = 0
    glow: float = 0.5
    gem: float = 0.7  # chest jewel brightness 0..1
    tuft_lift: float = 0.0  # plumes: pixels added to their height (negative lowers)
    sheen_scale: float = 1.0  # spatial spread of the rainbow band (small = nearly one hue)
    hue_phase: float = 0.0  # 0..1 is one full rainbow ping-pong around the loop
    tail_phase: float = 0.0  # tail sway (0..1 is one cycle)
    tail_sway: float = 0.12  # radians of sway amplitude
    tail_spread: float = 0.0  # 0 closed fan .. 1 wide flaunted fan
    tail_lift: float = 0.0
    decoy_gap: int = 0  # >0 draws a mirror-image decoy this many pixels to the right


# --------------------------------------------------------------------------------------
# Parts
# --------------------------------------------------------------------------------------
BODY_CENTER: Final = (16.0, 20.8)
BODY_RADII: Final = (6.0, 5.8)
HEAD_CENTER: Final = (16.0, 12.2)
HEAD_RADII: Final = (8.4, 6.8)
SHADOW_CENTER_X: Final = 16.0
SHADOW_CENTER_Y: Final = 30.8
SHADOW_RADII: Final = (7.0, 1.9)
# Below this scale there is no shadow; shadow pixels facing the viewer this much are the darker ring
SHADOW_MINIMUM_SCALE: Final = 0.05
SHADOW_CORE: Final = 0.55
# A view this much sideways or less shows the feet from the front or back: a second toe
FRONT_FOOT_VIEW: Final = 0.4
# Facing away: the cosine of the yaw below which the owl shows its back
AWAY_COSINE: Final = -0.2
TAIL_FEATHERS: Final = 5
TAIL_MIDDLE: Final = 2
# Along a tail feather: past the first it is a lighter shade, past the others it ends in a tip
TAIL_LIGHTER_FROM: Final = 0.5
TAIL_NARROW_FROM: Final = 0.8
TAIL_GOLD_FROM: Final = 0.82
TAIL_EYESPOT_FROM: Final = 0.99
# A fan seen from behind also gets a darker edge pixel between these fractions of the feather
TAIL_BACK_EDGE_FROM: Final = 0.2
TAIL_BACK_EDGE_TO: Final = 0.85


def draw_shadow(canvas: Canvas, *, center_x: float, scale: float = 1.0) -> None:
    """Draw the ground shadow: a dark core ring inside a lighter one."""
    if scale <= SHADOW_MINIMUM_SCALE:
        return
    for x, y, normal in ellipsoid_pixels(
        center=(center_x, SHADOW_CENTER_Y),
        radius_x=SHADOW_RADII[0] * scale,
        radius_y=SHADOW_RADII[1] * scale,
    ):
        canvas.paint(x=x, y=y, glyph='z' if normal[2] > SHADOW_CORE else 'x', only_empty=True)


def draw_feet(canvas: Canvas, *, yaw: float, pose: Pose, center_x: float, bottom: int) -> None:
    """Two thin gold feet. Toes point where the owl faces. Draw before the body."""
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
        canvas.paint(x=base_x, y=base_y, glyph='K')
        canvas.paint(x=base_x, y=base_y + 1, glyph='K')
        canvas.paint(x=toe_x, y=toe_y + 1, glyph='K')
        canvas.paint(x=toe_x, y=toe_y + 2, glyph='L')
        if abs(facing[0]) < FRONT_FOOT_VIEW:
            canvas.paint(x=base_x + 1, y=base_y + 1, glyph='K')
            canvas.paint(x=base_x - 1, y=base_y + 1, glyph='K')


class TailFan(BaseModel):
    """How the tail's feathers fan out: where they start, their middle direction, spread, reach."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    base: Point
    center_angle: float
    spread: float  # radians from the leftmost to the rightmost feather
    reach: float  # pixels the longest feather runs
    away: bool  # seen from behind


def _tail_fan(*, yaw: float, pose: Pose, center: Point) -> TailFan:
    """Return the fan of five plume feathers for a view.

    Seen from behind the fan hangs over the lower back like a peacock's; from the side it
    streams back; from the front a few tips peek out below the belly.

    Returns:
        The fan.

    """
    facing = direction_vector(azimuth_degrees=yaw, elevation_degrees=0)
    side_view = abs(facing[0])
    front_view = 1.0 - side_view
    away = math.cos(math.radians(yaw)) < AWAY_COSINE
    base = (center[0] - facing[0] * 3.0, center[1] + (-1.0 if away else 3.0))
    if away:
        # hangs over the rump like a peacock's train, so the back shows a rainbow fan
        return TailFan(
            base=base,
            center_angle=math.atan2(1.0, -facing[0] * 0.5),
            spread=math.radians(
                130.0 + 30.0 * pose.tail_spread - (40.0 if pose.wings == 'spread' else 0.0)
            ),
            reach=9.5 + 1.0 * pose.tail_spread - (1.5 if pose.wings == 'spread' else 0.0),
            away=away,
        )
    return TailFan(
        base=base,
        center_angle=math.atan2(0.55 + 0.45 * front_view, -facing[0] * 0.95),
        spread=math.radians(52.0 + 36.0 * pose.tail_spread),
        reach=(6.5 + 3.5 * side_view) * (1.0 + 0.25 * pose.tail_spread),
        away=away,
    )


class TailFeather(BaseModel):
    """One plume feather of the tail: its path and where it sits on the rainbow."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    base: Point
    direction: Point
    length: float
    index: int


class TailSample(BaseModel):
    """A point along a tail feather: the exact position, its pixel and how far along it is."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    position: Point
    cell: Cell
    along: float


def _tail_feather_samples(*, feather: TailFeather, pose: Pose) -> Iterator[TailSample]:
    """Yield each new pixel along a tail feather.

    Yields:
        The samples, one per pixel (a step landing on the same pixel as the last is skipped).

    """
    steps = max(4, int(feather.length * 2))
    previous: Cell | None = None
    for step in range(steps + 1):
        along = step / steps
        position = (
            feather.base[0] + feather.direction[0] * feather.length * along,
            feather.base[1]
            + feather.direction[1] * feather.length * along
            - pose.tail_lift * along,
        )
        cell = to_cell(x=position[0], y=position[1])
        if cell == previous:
            continue
        previous = cell
        yield TailSample(position=position, cell=cell, along=along)


def _paint_tail_feather(canvas: Canvas, *, feather: TailFeather, away: bool, pose: Pose) -> None:
    """Paint one feather: a rainbow body with a lighter second half, a gold-and-cyan eyespot tip."""
    direction = feather.direction
    normal = (-direction[1], direction[0])
    for sample in _tail_feather_samples(feather=feather, pose=pose):
        along = sample.along
        sample_x, sample_y = sample.position
        cell_x, cell_y = sample.cell
        sheen = sheen_at(x=sample_x, y=sample_y, pose=pose, offset=feather.index * 1.1 + 2.0)
        canvas.paint(
            x=cell_x,
            y=cell_y,
            glyph=iridescent(sheen=sheen, level=1 if along < TAIL_LIGHTER_FROM else 2),
        )
        if away and TAIL_BACK_EDGE_FROM < along < TAIL_BACK_EDGE_TO:
            edge_x, edge_y = to_cell(x=sample_x - normal[0] * 0.9, y=sample_y - normal[1] * 0.9)
            canvas.paint(x=edge_x, y=edge_y, glyph=iridescent(sheen=sheen, level=2))
        if along < TAIL_NARROW_FROM:
            edge_x, edge_y = to_cell(x=sample_x + normal[0] * 0.9, y=sample_y + normal[1] * 0.9)
            canvas.paint(x=edge_x, y=edge_y, glyph=iridescent(sheen=sheen, level=0))
        if along >= TAIL_EYESPOT_FROM:
            canvas.paint(x=cell_x, y=cell_y, glyph='c')
        elif along >= TAIL_GOLD_FROM:
            canvas.paint(x=cell_x, y=cell_y, glyph='K')


def draw_tail(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """A fan of five plume feathers, each a different point on the rainbow, with an eyespot tip."""
    fan = _tail_fan(yaw=yaw, pose=pose, center=center)
    # the outer feathers first, the middle one on top
    for index in sorted(range(TAIL_FEATHERS), key=lambda index: -abs(index - TAIL_MIDDLE)):
        offset = (index - 2) / 2.0
        sway = pose.tail_sway * math.sin(2.0 * math.pi * (pose.tail_phase + index * 0.12))
        angle = fan.center_angle + offset * fan.spread / 2.0 + sway
        feather = TailFeather(
            base=fan.base,
            direction=(math.cos(angle), math.sin(angle)),
            length=fan.reach * (1.0 - 0.22 * abs(offset)),
            index=index,
        )
        _paint_tail_feather(canvas, feather=feather, away=fan.away, pose=pose)


# Folded wings: where they sit on the body (degrees from the facing direction and elevation)
FOLDED_WING_AZIMUTH: Final = 104.0
FOLDED_WING_HALF_WIDTH: Final = 44.0
FOLDED_WING_TOP: Final = 52.0
FOLDED_WING_BOTTOM: Final = -64.0
FOLDED_WING_HEIGHT: Final = 118.0
FOLDED_WING_FEATHER_HEIGHT: Final = 10.0
FOLDED_WING_FEATHER_TOP: Final = 20.0
FOLDED_WING_TIPS: Final = -38.0
FOLDED_WING_BRIGHT_TIPS: Final = -50.0
BELLY_HALF_ANGLE: Final = 38.0
BELLY_ELEVATION: Final = -6
# The hem along the body's bottom edge: a rounded feather every this many columns
HEM_PERIOD: Final = 2
FOLDED_WING_SHEEN_OFFSET: Final = 2.4


def _folded_wing_glyph(
    *, x: int, y: int, normal: Vector, azimuth_and_elevation: Point, pose: Pose
) -> str | None:
    """Return the glyph a folded wing paints at a body pixel, or None where it covers nothing.

    Returns:
        The glyph, or None.

    """
    azimuth_from_wing, elevation = azimuth_and_elevation
    taper = (elevation - FOLDED_WING_BOTTOM) / FOLDED_WING_HEIGHT
    if not (
        taper > 0.0
        and abs(azimuth_from_wing) <= FOLDED_WING_HALF_WIDTH * math.sqrt(taper)
        and elevation < FOLDED_WING_TOP
    ):
        return None
    feather_line = (
        int((elevation - FOLDED_WING_BOTTOM) / FOLDED_WING_FEATHER_HEIGHT) % 2 == 0
        and elevation < FOLDED_WING_FEATHER_TOP
    )
    sheen = sheen_at(x=x, y=y, pose=pose, offset=FOLDED_WING_SHEEN_OFFSET)
    glyph = iridescent(
        sheen=sheen, level=shade_level(normal_view=normal, shift=-1 if feather_line else 0)
    )
    if elevation < FOLDED_WING_TIPS and (x + y) % 2 == 0:
        glyph = 'K' if elevation < FOLDED_WING_BRIGHT_TIPS else iridescent(sheen=sheen, level=3)
    return glyph


def _paint_hem(
    canvas: Canvas, *, pose: Pose, center: Point, radius_x: float, radius_y: float
) -> None:
    """Paint a scalloped hem of rounded feathers along the body's bottom edge."""
    center_x, center_y = center
    bottom = round(center_y + radius_y) - 1
    for column in range(round(center_x - radius_x) + 1, round(center_x + radius_x)):
        if (column - round(center_x)) % HEM_PERIOD == 0:
            canvas.paint(
                x=column,
                y=bottom + 1,
                glyph=iridescent(sheen=sheen_at(x=column, y=bottom, pose=pose), level=0),
            )


def draw_body(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """The torso: scalloped iridescent feathers, rose-cream belly, folded wings, chest jewel."""
    center_x, center_y = center
    radius_x = BODY_RADII[0] + 0.4 * pose.breath
    radius_y = BODY_RADII[1] + 0.25 * pose.breath
    belly_direction = direction_vector(azimuth_degrees=yaw, elevation_degrees=BELLY_ELEVATION)
    belly_cosine = math.cos(math.radians(BELLY_HALF_ANGLE))
    wing_centers = (
        [yaw + FOLDED_WING_AZIMUTH, yaw - FOLDED_WING_AZIMUTH] if pose.wings == 'folded' else []
    )
    origin = (round(center_x), round(center_y))
    for x, y, normal in ellipsoid_pixels(center=center, radius_x=radius_x, radius_y=radius_y):
        world = view_to_world(vector=normal)
        scalloped = -1 if scallop_cell(x=x, y=y, origin=origin) else 0
        level = shade_level(normal_view=normal, shift=scalloped)
        glyph = iridescent(sheen=sheen_at(x=x, y=y, pose=pose), level=level)
        if dot(world, belly_direction) > belly_cosine:
            glyph = BELLY_RAMP[shade_level(normal_view=normal, shift=scalloped)]
        azimuth = math.degrees(math.atan2(world[0], world[2]))
        elevation = math.degrees(math.asin(max(-1.0, min(1.0, world[1]))))
        for wing_center in wing_centers:
            wing_glyph = _folded_wing_glyph(
                x=x,
                y=y,
                normal=normal,
                azimuth_and_elevation=(
                    angle_difference(angle=azimuth, reference=wing_center),
                    elevation,
                ),
                pose=pose,
            )
            if wing_glyph is not None:
                glyph = wing_glyph
        canvas.paint(x=x, y=y, glyph=glyph)
    _paint_hem(canvas, pose=pose, center=center, radius_y=radius_y, radius_x=radius_x)
    draw_chest_jewel(canvas, yaw=yaw, pose=pose, center=center)


# The chest jewel: where it sits, and how turned toward the viewer the chest must be to show it
JEWEL_ELEVATION: Final = 4
JEWEL_MINIMUM_DEPTH: Final = 0.45
JEWEL_FULL_DEPTH: Final = 0.8
JEWEL_BRIGHT_FROM: Final = 0.35
JEWEL_HEART_BRIGHT_FROM: Final = 0.6


def draw_chest_jewel(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """A Lucid-cyan diamond on the chest, shown when the chest turns toward the viewer."""
    direction = direction_vector(azimuth_degrees=yaw, elevation_degrees=JEWEL_ELEVATION)
    screen_x, screen_y, depth = project(
        point=direction,
        center=(center[0], center[1] + 0.5),
        radius_x=BODY_RADII[0],
        radius_y=BODY_RADII[1],
    )
    if depth < JEWEL_MINIMUM_DEPTH:
        return
    cell_x, cell_y = to_cell(x=screen_x, y=screen_y)
    body = 'c' if pose.gem > JEWEL_BRIGHT_FROM else 'd'
    heart = 'C' if pose.gem > JEWEL_HEART_BRIGHT_FROM else body
    if depth < JEWEL_FULL_DEPTH:
        canvas.paint(x=cell_x, y=cell_y - 1, glyph=body)
        canvas.paint(x=cell_x, y=cell_y, glyph=heart)
        canvas.paint(x=cell_x, y=cell_y + 1, glyph='d')
    else:
        canvas.paint(x=cell_x, y=cell_y - 1, glyph=body)
        canvas.paint(x=cell_x - 1, y=cell_y, glyph=body)
        canvas.paint(x=cell_x, y=cell_y, glyph=heart)
        canvas.paint(x=cell_x + 1, y=cell_y, glyph='d')
        canvas.paint(x=cell_x, y=cell_y + 1, glyph='d')


# --------------------------------------------------------------------------------------
# Wings
# --------------------------------------------------------------------------------------
# A wing is a grid of samples across its span and chord; the feather edge is scalloped in this
# many feathers, and the gold tips are the outer band of the chord
WING_FEATHERS: Final = 4
WING_TIP_BAND: Final = 0.12
WING_TIP_FROM: Final = 0.5
# Facing views that show a wing from the side rather than spread toward the viewer
SIDE_VIEW_SINE: Final = 0.5
# A wing is drawn behind the body when the owl turns away from it more than this, else in front
WING_FRONT_SINE: Final = 0.3
WING_NEAR_SINE: Final = 0.3
# Chord fractions where a wing's feathers step from the lightest to the darkest level
SPREAD_WING_LEVELS: Final = (0.12, 0.45, 0.78)
SIDE_WING_LEVELS: Final = (0.14, 0.45, 0.78)
# Along a wing's span, the last stretch is the plain tip rather than scalloped feathers
SPREAD_WING_EDGE_UNTIL: Final = 0.96
SIDE_WING_EDGE_UNTIL: Final = 0.95


def _wing_glyph(*, pose: Pose, x: float, y: float, level: int, offset: float = 2.4) -> str:
    return iridescent(sheen=sheen_at(x=x, y=y, pose=pose, offset=offset), level=level)


def _feather_level(*, chord_fraction: float, bounds: tuple[float, float, float]) -> int:
    """Return the light level 3 (lit) to 0 of a wing pixel by how far across the chord it is.

    Returns:
        The level.

    """
    if chord_fraction < bounds[0]:
        return 3
    if chord_fraction < bounds[1]:
        return 2
    return 1 if chord_fraction < bounds[2] else 0


def _blend(first: Vector, first_scale: float, second: Vector, second_scale: float) -> Vector:
    """Return ``first * first_scale + second * second_scale`` for vectors.

    Returns:
        The sum.

    """
    return (
        first[0] * first_scale + second[0] * second_scale,
        first[1] * first_scale + second[1] * second_scale,
        first[2] * first_scale + second[2] * second_scale,
    )


def _advance(base: Vector, direction: Vector, amount: float) -> Vector:
    """Return ``base + direction * amount`` for vectors.

    Returns:
        The moved point.

    """
    return (
        base[0] + direction[0] * amount,
        base[1] + direction[1] * amount,
        base[2] + direction[2] * amount,
    )


def _interpolate(start: Vector, end: Vector, fraction: float) -> Vector:
    """Return the point ``fraction`` of the way from ``start`` to ``end``.

    Returns:
        The point.

    """
    return (
        start[0] + (end[0] - start[0]) * fraction,
        start[1] + (end[1] - start[1]) * fraction,
        start[2] + (end[2] - start[2]) * fraction,
    )


class SpreadWing(BaseModel):
    """A wing spread toward the viewer: the four corners of its parallelogram, in world space."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    leading_root: Vector
    trailing_root: Vector
    leading_tip: Vector
    trailing_tip: Vector
    span_steps: int
    chord_steps: int
    chord: float


def _spread_wing_shape(*, yaw: float, pose: Pose, side: int) -> SpreadWing:
    """Return a spread wing's corners.

    Returns:
        The wing.

    """
    radians = math.radians(yaw)
    facing = (math.sin(radians), 0.0, math.cos(radians))
    lateral = (math.cos(radians) * side, 0.0, -math.sin(radians) * side)
    angle = math.radians(pose.wing_angle)
    up = (0.0, 1.0, 0.0)
    span, chord = pose.wing_span, pose.wing_chord
    shoulder = _blend(lateral, 4.0, up, 2.4)
    tip_direction = _blend(lateral, math.cos(angle), up, math.sin(angle))
    tip = _advance(_advance(shoulder, tip_direction, span), facing, pose.wing_sweep)
    return SpreadWing(
        leading_root=_advance(shoulder, facing, 1.2),
        trailing_root=_advance(shoulder, facing, -chord),
        leading_tip=_advance(tip, facing, 0.4),
        trailing_tip=_advance(tip, facing, -chord * 0.55),
        span_steps=max(10, int(span * 3.5)),
        chord_steps=max(8, int(chord * 3.5)),
        chord=chord,
    )


def _spread_wing(canvas: Canvas, *, yaw: float, pose: Pose, side: int, center: Point) -> None:
    wing = _spread_wing_shape(yaw=yaw, pose=pose, side=side)
    for span_index in range(wing.span_steps + 1):
        span_fraction = span_index / wing.span_steps
        edge = (
            0.62 + 0.38 * ((span_fraction * WING_FEATHERS) % 1.0)
            if span_fraction < SPREAD_WING_EDGE_UNTIL
            else 0.5
        )
        lead = _interpolate(wing.leading_root, wing.leading_tip, span_fraction)
        trail = _interpolate(wing.trailing_root, wing.trailing_tip, span_fraction)
        for chord_index in range(wing.chord_steps + 1):
            chord_fraction = chord_index / wing.chord_steps
            if chord_fraction > edge:
                continue
            world = _interpolate(lead, trail, chord_fraction)
            view_x, view_y, _ = world_to_view(vector=world)
            view_y -= chord_fraction * wing.chord * 0.62
            pixel_x, pixel_y = to_cell(x=center[0] + view_x, y=center[1] - view_y)
            level = _feather_level(chord_fraction=chord_fraction, bounds=SPREAD_WING_LEVELS)
            glyph = _wing_glyph(
                pose=pose, x=pixel_x, y=pixel_y, level=level, offset=2.4 + span_fraction * 1.6
            )
            if chord_fraction > edge - WING_TIP_BAND and chord_fraction > WING_TIP_FROM:
                glyph = 'K'  # gold feather tips
            canvas.paint(x=pixel_x, y=pixel_y, glyph=glyph)


class SideWing(BaseModel):
    """A wing seen from the side: a lever pivoting at the shoulder in the screen plane."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    root: Point
    axis: Point
    perpendicular: Point
    span: float
    chord: float
    near: bool  # the wing nearer the viewer


def _side_wing_shape(*, yaw: float, pose: Pose, side: int, center: Point) -> SideWing:
    """Return a side wing's lever.

    Returns:
        The wing.

    """
    sine = math.sin(math.radians(yaw))
    back = -1.0 if sine > 0 else 1.0
    near = -sine * side > 0.0 or abs(sine) < WING_NEAR_SINE
    angle = math.radians(pose.wing_angle + (0.0 if near else 18.0))
    bias_x, bias_y = back * (math.cos(angle) + 0.4), -math.sin(angle)
    length = math.hypot(bias_x, bias_y)
    axis = (bias_x / length, bias_y / length)
    perpendicular = (axis[1], -axis[0])
    if perpendicular[0] * back + perpendicular[1] * 0.3 < 0.0:
        perpendicular = (-perpendicular[0], -perpendicular[1])
    return SideWing(
        root=(
            center[0] + back * 1.5 + (0.0 if near else back * 0.5),
            center[1] - 2.4 - (0.0 if near else 1.5),
        ),
        axis=axis,
        perpendicular=perpendicular,
        span=pose.wing_span * 1.15 * (1.0 if near else 0.82),
        chord=pose.wing_chord * (1.0 if near else 0.85),
        near=near,
    )


def _side_wing(canvas: Canvas, *, yaw: float, pose: Pose, side: int, center: Point) -> None:
    """A wing seen from the side: it pivots at the shoulder in the screen plane, like a lever."""
    wing = _side_wing_shape(yaw=yaw, pose=pose, side=side, center=center)
    steps_along = max(12, int(wing.span * 4))
    steps_across = max(8, int(wing.chord * 4))
    for along_index in range(steps_along + 1):
        span_fraction = along_index / steps_along
        edge = (
            0.6 + 0.4 * ((span_fraction * WING_FEATHERS) % 1.0)
            if span_fraction < SIDE_WING_EDGE_UNTIL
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
            level = _feather_level(chord_fraction=chord_fraction, bounds=SIDE_WING_LEVELS)
            if not wing.near:
                level = max(0, level - 1)
            glyph = _wing_glyph(pose=pose, x=x, y=y, level=level, offset=2.4 + span_fraction * 1.6)
            if chord_fraction > edge - WING_TIP_BAND and chord_fraction > WING_TIP_FROM:
                glyph = 'K' if wing.near else 'L'
            cell_x, cell_y = to_cell(x=x, y=y)
            canvas.paint(x=cell_x, y=cell_y, glyph=glyph)


def _wing(canvas: Canvas, *, yaw: float, pose: Pose, side: int, center: Point) -> None:
    if abs(math.sin(math.radians(yaw))) > SIDE_VIEW_SINE:
        _side_wing(canvas, yaw=yaw, pose=pose, side=side, center=center)
    else:
        _spread_wing(canvas, yaw=yaw, pose=pose, side=side, center=center)


def draw_wings_behind(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """Draw the spread wings turned away from the viewer, before the body."""
    if pose.wings != 'spread':
        return
    for side in (-1, 1):
        if -math.sin(math.radians(yaw)) * side <= WING_FRONT_SINE:
            _wing(canvas, yaw=yaw, pose=pose, side=side, center=center)


def draw_wings_front(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """Draw the spread wings turned toward the viewer, after the body and head."""
    if pose.wings != 'spread':
        return
    for side in (-1, 1):
        if -math.sin(math.radians(yaw)) * side > WING_FRONT_SINE:
            _wing(canvas, yaw=yaw, pose=pose, side=side, center=center)


# --------------------------------------------------------------------------------------
# Head
# --------------------------------------------------------------------------------------
PLUME_SIDES: Final = (-1, 0, 1)
PLUME_AZIMUTH_STEP: Final = 70.0
PLUME_STEPS: Final = 10
PLUME_BLOOM_FROM: Final = 0.8


def _plume_samples(
    *, base: Point, lean: float, curl: float, height: float
) -> Iterator[tuple[int, float, float, Cell]]:
    """Yield each new pixel along a plume's curl.

    Yields:
        ``(step, x, y, pixel)``, once per pixel (a step landing on the last pixel is skipped).

    """
    previous: Cell | None = None
    for step in range(PLUME_STEPS + 1):
        fraction = step / PLUME_STEPS
        x = base[0] + lean * fraction + curl * fraction * fraction
        y = base[1] + 1.0 - height * fraction + 1.2 * fraction * fraction * height / 5.0
        cell_x, cell_y = to_cell(x=x, y=y)
        cell = (cell_x, max(1, cell_y))
        if cell == previous:
            continue
        previous = cell
        yield step, x, y, cell


def _plumes(canvas: Canvas, *, yaw: float, pose: Pose, center: Point, behind: bool) -> None:
    """Three curling crown plumes (two outer, one center), each ending in a cyan dot."""
    radius_x, radius_y = HEAD_RADII
    facing_x = math.sin(math.radians(yaw))
    front_amount = abs(math.cos(math.radians(yaw)))
    for side in PLUME_SIDES:
        azimuth = yaw + side * PLUME_AZIMUTH_STEP
        elevation = 84.0 if side == 0 else 66.0
        base_x, base_y, depth = project(
            point=direction_vector(azimuth_degrees=azimuth, elevation_degrees=elevation),
            center=center,
            radius_x=radius_x,
            radius_y=radius_y,
        )
        if (depth < 0.0) != behind:
            continue
        for step, x, y, cell in _plume_samples(
            base=(base_x, base_y),
            lean=side * 3.0 * front_amount - facing_x * 2.0,
            curl=side * 2.2 * front_amount - facing_x * 2.6,
            height=(6.0 if side == 0 else 5.0) + pose.tuft_lift,
        ):
            sheen = sheen_at(x=x, y=y, pose=pose, offset=1.0 + side * 0.8)
            bloom = step / PLUME_STEPS >= PLUME_BLOOM_FROM
            canvas.paint(
                x=cell[0], y=cell[1], glyph=iridescent(sheen=sheen, level=3 if bloom else 2)
            )
            canvas.paint(
                x=cell[0] + 1, y=cell[1], glyph=iridescent(sheen=sheen, level=1), only_empty=True
            )
            if step == PLUME_STEPS:
                canvas.paint(x=cell[0], y=cell[1], glyph='c')


# The eyes sit this many degrees to each side of where the head faces, a little above its middle
EYE_AZIMUTH: Final = 34.0
EYE_BASE_ELEVATION: Final = 3.0
# The head turns this much against the body's yaw, so the face leads the turn
HEAD_LEAD: Final = 28.0
# The pearl face disc: each eye's halo, and the band joining them down to the cheeks
EYE_DISC_WIDTH_SCALE: Final = 1.5
EYE_DISC_HEIGHT_SCALE: Final = 1.25
FACE_BAND_BOTTOM: Final = -36.0
FACE_BAND_HALF_WIDTH: Final = 46.0
FACE_BAND_TAPER: Final = 38.0
FACE_MINIMUM_DEPTH: Final = 0.18
# Eyes turned away further than this (depth 0 edge-on .. 1 facing us) are not drawn
EYE_MINIMUM_DEPTH: Final = 0.3
LASH_MINIMUM_DEPTH: Final = 0.5
LASH_LONG_DEPTH: Final = 0.75
# A lid limit above every socket row leaves the whole socket open
NO_LID: Final = -99
BEAK_MINIMUM_DEPTH: Final = 0.15
BEAK_FRONT_DEPTH: Final = 0.7
BEAK_LONG_DEPTH: Final = 0.45
BEAK_ELEVATION: Final = -14.0
NAPE_ELEVATION: Final = 18.0
NAPE_MINIMUM_DEPTH: Final = 0.5
SIDES: Final = (-1, 1)


class Head(BaseModel):
    """Where the head is drawn and which way it faces."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    yaw: float
    center: Point
    eye_elevation: float


def _head_pixel(
    *, head: Head, pose: Pose, pixel: Cell, normal: Vector, origin: Cell
) -> tuple[str, list[int]]:
    """Return the glyph of one head pixel, and which eye sockets (0 left, 1 right) it is part of.

    Returns:
        ``(glyph, socket indexes)``.

    """
    world = view_to_world(vector=normal)
    elevation = math.degrees(math.asin(max(-1.0, min(1.0, world[1]))))
    azimuth = math.degrees(math.atan2(world[0], world[2]))
    scalloped = -1 if scallop_cell(x=pixel[0], y=pixel[1], origin=origin) else 0
    glyph = iridescent(
        sheen=sheen_at(x=pixel[0], y=pixel[1], pose=pose),
        level=shade_level(normal_view=normal, shift=scalloped),
    )
    relative_elevation = elevation - head.eye_elevation
    relative_azimuth = angle_difference(angle=azimuth, reference=head.yaw) * math.cos(
        math.radians(elevation)
    )
    eye_offsets = [
        angle_difference(angle=azimuth, reference=head.yaw + side * EYE_AZIMUTH)
        * math.cos(math.radians(elevation))
        for side in SIDES
    ]
    in_disc = any(
        (offset / (EYE_HALF_WIDTH * EYE_DISC_WIDTH_SCALE)) ** 2
        + (relative_elevation / (EYE_HALF_HEIGHT * EYE_DISC_HEIGHT_SCALE)) ** 2
        <= 1.0
        for offset in eye_offsets
    ) or (
        FACE_BAND_BOTTOM <= relative_elevation <= 0.0
        and abs(relative_azimuth)
        <= FACE_BAND_HALF_WIDTH * (1.0 + relative_elevation / FACE_BAND_TAPER)
    )
    if in_disc and normal[2] > FACE_MINIMUM_DEPTH:
        glyph = shade(
            ramp=FACE_RAMP,
            normal_view=normal,
            shift=scalloped if scalloped and shade_level(normal_view=normal) > 1 else 0,
        )
    names = (pose.eye_left, pose.eye_right)
    sockets: list[int] = []
    for index, offset in enumerate(eye_offsets):
        distance = (
            abs(offset / EYE_HALF_WIDTH) ** 3 + abs(relative_elevation / EYE_HALF_HEIGHT) ** 3
        )
        if distance <= 1.0:
            fill = EYE_FILL.get(names[index], 'o') if names[index] else 'o'
            glyph = fill or shade(ramp=FACE_RAMP, normal_view=normal)
            sockets.append(index)
    return glyph, sockets


def _paint_eye(canvas: Canvas, *, head: Head, pose: Pose, index: int, socket: set[Cell]) -> None:
    """Paint one eye into its socket: the lid, the shape squashed by the turn, the lashes."""
    name = (pose.eye_left, pose.eye_right)[index]
    center_screen = project(
        point=direction_vector(
            azimuth_degrees=head.yaw + SIDES[index] * EYE_AZIMUTH + pose.eye_look_azimuth,
            elevation_degrees=head.eye_elevation + pose.eye_look_elevation,
        ),
        center=head.center,
        radius_x=HEAD_RADII[0],
        radius_y=HEAD_RADII[1],
    )
    depth = center_screen[2]
    if not socket or depth < EYE_MINIMUM_DEPTH:
        return
    socket_rows = [y for _, y in socket]
    socket_columns = [x for x, _ in socket]
    top, bottom = min(socket_rows), max(socket_rows)
    lid_limit = top + (bottom - top + 1) * pose.eye_lid if pose.eye_lid > 0.0 else NO_LID
    open_cells = {cell for cell in socket if cell[1] >= lid_limit}
    for x, y in socket:
        if y < lid_limit:
            canvas.paint(x=x, y=y, glyph='B')
    if name in EYE_GLYPHS:
        width = max(1, min(EYE_SHAPE_WIDTH, round(EYE_SHAPE_WIDTH * depth * EYE_SQUASH)))
        columns = EYE_SHAPE_COLUMNS[width]
        squashed = [''.join(row[column] for column in columns) for row in EYE_GLYPHS[name]]
        canvas.bitmap(
            rows=squashed,
            x=round(center_screen[0] - width / 2.0),
            y=round(center_screen[1] - EYE_SHAPE_HALF_HEIGHT),
            clip=open_cells,
        )
    if pose.lashes and depth > LASH_MINIMUM_DEPTH and name != 'closed':
        outward = -1 if index == 0 else 1
        edge_x = max(socket_columns) if outward > 0 else min(socket_columns)
        canvas.paint(x=edge_x + outward, y=top - 1, glyph='o')
        canvas.paint(
            x=edge_x + 2 * outward,
            y=top - 2 if depth > LASH_LONG_DEPTH else top - 1,
            glyph='o',
        )


def _paint_beak(canvas: Canvas, *, head: Head, pose: Pose) -> None:
    """Paint the gold beak, and its open lower half."""
    beak_direction = direction_vector(
        azimuth_degrees=head.yaw, elevation_degrees=BEAK_ELEVATION + pose.head_nod
    )
    base_x, base_y, depth = project(
        point=beak_direction, center=head.center, radius_x=HEAD_RADII[0], radius_y=HEAD_RADII[1]
    )
    if depth <= BEAK_MINIMUM_DEPTH:
        return
    cell_x, cell_y = to_cell(x=base_x, y=base_y)
    if depth > BEAK_FRONT_DEPTH:
        canvas.paint(x=cell_x, y=cell_y, glyph='K')
        canvas.paint(x=cell_x - 1, y=cell_y, glyph='K')
        canvas.paint(x=cell_x, y=cell_y + 1, glyph='L')
        canvas.paint(x=cell_x - 1, y=cell_y + 1, glyph='L')
    else:
        outward = 1 if base_x >= head.center[0] else -1
        canvas.paint(x=cell_x, y=cell_y, glyph='K')
        canvas.paint(x=cell_x + outward, y=cell_y, glyph='K')
        canvas.paint(x=cell_x, y=cell_y + 1, glyph='L')
        if depth < BEAK_LONG_DEPTH:
            canvas.paint(x=cell_x + outward * 2, y=cell_y + 1, glyph='L')
    for gap in range(pose.beak_open):
        canvas.paint(x=cell_x, y=cell_y + 2 + gap, glyph='o')
        canvas.paint(x=cell_x - 1, y=cell_y + 2 + gap, glyph='o')


def _paint_nape_jewel(canvas: Canvas, *, head: Head) -> None:
    """From behind the head shows a gold-and-cyan gem so the back reads."""
    nape_x, nape_y, nape_depth = project(
        point=direction_vector(azimuth_degrees=head.yaw + 180.0, elevation_degrees=NAPE_ELEVATION),
        center=head.center,
        radius_x=HEAD_RADII[0],
        radius_y=HEAD_RADII[1],
    )
    if nape_depth <= NAPE_MINIMUM_DEPTH:
        return
    cell_x, cell_y = to_cell(x=nape_x, y=nape_y)
    canvas.paint(x=cell_x, y=cell_y - 1, glyph='K')
    canvas.paint(x=cell_x - 1, y=cell_y, glyph='K')
    canvas.paint(x=cell_x + 1, y=cell_y, glyph='L')
    canvas.paint(x=cell_x, y=cell_y, glyph='c')
    canvas.paint(x=cell_x, y=cell_y + 1, glyph='L')


def draw_head(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """Head: iridescent crown, heart-shaped pearl face, big cyan-iris eyes, lashes, gold beak."""
    head = Head(
        yaw=yaw + pose.head_turn - HEAD_LEAD * math.sin(math.radians(yaw)),
        center=center,
        eye_elevation=EYE_BASE_ELEVATION + pose.head_nod,
    )
    origin = (round(center[0]), round(center[1]))
    _plumes(canvas, yaw=head.yaw, pose=pose, center=center, behind=True)
    sockets: list[set[Cell]] = [set(), set()]
    for x, y, normal in ellipsoid_pixels(
        center=center, radius_x=HEAD_RADII[0], radius_y=HEAD_RADII[1]
    ):
        glyph, socket_indexes = _head_pixel(
            head=head, pose=pose, pixel=(x, y), normal=normal, origin=origin
        )
        for socket_index in socket_indexes:
            sockets[socket_index].add((x, y))
        canvas.paint(x=x, y=y, glyph=glyph)
    for index, socket in enumerate(sockets):
        _paint_eye(canvas, head=head, pose=pose, index=index, socket=socket)
    _paint_beak(canvas, head=head, pose=pose)
    _paint_nape_jewel(canvas, head=head)
    _plumes(canvas, yaw=head.yaw, pose=pose, center=center, behind=False)


# --------------------------------------------------------------------------------------
# Decoy and the whole owl
# --------------------------------------------------------------------------------------
# A decoy glyph is picked by the luminance of the glyph it mirrors: dark, middle or light glass
DECOY_DARK_BELOW: Final = 70
DECOY_MIDDLE_BELOW: Final = 150
# A glint crosses the decoy where (x + y) is one of these remainders
# The decoy copies nothing of the outline, the halo and shadow, or the empty canvas
DECOY_SKIPPED_GLYPHS: Final = SOFT_GLYPHS | {KEY, OUTLINE}
GLINT_PERIOD: Final = 9
GLINT_REMAINDERS: Final = frozenset({0, 1})


def _luminance(glyph: str) -> float:
    red, green, blue, _ = PALETTE[glyph]
    return 0.3 * red + 0.59 * green + 0.11 * blue


def stamp_decoy(canvas: Canvas, source: Canvas, *, center_x: float, gap: int) -> None:
    """Mirror `source` about a vertical line gap/2 right of center and stamp it as pale glass.

    Edges alternate cyan and white (a mirror's bright rim) and a diagonal glint crosses it.
    """
    mirror = center_x + gap / 2.0
    cells: set[Cell] = set()
    for x, y in source.grid.cells():
        glyph = source.get(x=x, y=y)
        if glyph in DECOY_SKIPPED_GLYPHS:
            continue
        target_x = round(2.0 * mirror - 1.0 - x)
        luminance = _luminance(glyph)
        decoy_glyph = (
            'a' if luminance < DECOY_DARK_BELOW else 'b' if luminance < DECOY_MIDDLE_BELOW else '0'
        )
        canvas.paint(x=target_x, y=y, glyph=decoy_glyph)
        cells.add((target_x, y))
    for x, y in cells:
        if any((x + step_x, y + step_y) not in cells for step_x, step_y in NEIGHBOR_STEPS):
            canvas.paint(x=x, y=y, glyph='c')
        elif (x + y) % GLINT_PERIOD in GLINT_REMAINDERS:
            canvas.paint(x=x, y=y, glyph='Z')


def _add_decoy(canvas: Canvas, *, center_x: float, gap: int) -> None:
    """Draw the mirror-image decoy behind whatever the canvas already holds."""
    decoy_canvas = Canvas()
    stamp_decoy(decoy_canvas, canvas, center_x=center_x, gap=gap)
    for x, y in canvas.grid.cells():
        if canvas.get(x=x, y=y) == KEY and decoy_canvas.get(x=x, y=y) != KEY:
            canvas.grid.set(x=x, y=y, glyph=decoy_canvas.get(x=x, y=y))


def draw_owl(direction: str, pose: Pose | None = None, *, finalize: bool = True) -> Canvas:
    """Draw the whole owl facing `direction`. finalize=False skips outline, halo and shadow.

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
    draw_wings_behind(canvas, yaw=yaw, pose=pose, center=body)
    facing_away = math.cos(math.radians(yaw)) < AWAY_COSINE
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
    draw_wings_front(canvas, yaw=yaw, pose=pose, center=body)
    if pose.decoy_gap > 0:
        _add_decoy(canvas, center_x=body[0], gap=pose.decoy_gap)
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
