"""Wyrd: palette and drawing API for the 32x32 glyph-grid owl.

Design: a great gray owl, named for fate. A huge round head that is almost all facial disc, with
concentric rings of ash gray and silver around two small yellow eyes (no ear tufts), a pale
bow-tie and a dark chin below a small pale beak. A broad ash-gray body with vertical chest
streaks and horizontal back barring, silver-slate wings, and a long barred tail. Threads of pale
gold light run from the wingtips like the warp of a loom; a Lucid-cyan bead hangs on a gold
spindle at the chest, and a gold weave diamond with a cyan center marks the back and the nape.

Everything is a function of a yaw angle. The head and body are shaded ellipsoids lit from the
upper left, and every part (eyes, rings, bow-tie, beak, wings) is placed on the sphere by angle,
so the eight directions come from one code path and cannot drift apart. The pose model and
sheet pipeline follow Hertz's and Nixie's owl.py; the drawing is Wyrd's own.

Conventions: x grows right, y grows down, a frame is a list of 32 strings of 32 glyphs.
"""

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

# glyph: (red, green, blue, alpha). Ash gray and silver, pale gold thread, yellow eyes.
PALETTE: Final[Mapping[str, tuple[int, int, int, int]]] = MappingProxyType({
    '@': (255, 0, 255, 255),  # transparency key
    'o': (20, 22, 34, 255),  # outline
    # ash feather ramp, dark to light
    '1': (36, 38, 48, 255),
    '2': (62, 66, 78, 255),
    '3': (96, 101, 114, 255),
    '4': (136, 141, 154, 255),
    '5': (180, 185, 197, 255),
    # facial disc: dark rings
    '6': (38, 40, 54, 255),
    '7': (62, 66, 84, 255),
    '8': (92, 97, 116, 255),
    # facial disc: light rings (silver)
    '9': (166, 172, 188, 255),
    'a': (204, 209, 221, 255),
    'b': (240, 242, 248, 255),
    # silver-slate ramp for the wings
    'k': (46, 58, 82, 255),
    'K': (80, 96, 126, 255),
    'n': (118, 136, 168, 255),
    'N': (166, 184, 212, 255),
    # pale gold thread
    'O': (255, 206, 92, 255),  # thread
    'P': (255, 232, 150, 255),  # hot
    'Q': (255, 248, 214, 255),  # white-hot
    'R': (176, 132, 40, 255),  # deep gold
    'S': (96, 72, 24, 255),  # dark gold
    'H': (255, 206, 92, 56),  # halo near
    'I': (255, 206, 92, 26),  # halo far
    # eyes
    'Y': (255, 212, 40, 255),  # iris
    'y': (196, 144, 16, 255),  # iris shade
    '0': (8, 8, 14, 255),  # pupil
    # beak and talons (pale horn)
    'B': (226, 204, 124, 255),
    't': (150, 126, 68, 255),
    # Lucid cyan
    'c': (79, 227, 255, 255),
    'C': (214, 252, 255, 255),
    'd': (24, 110, 140, 255),
    # specular
    'g': (214, 224, 240, 255),
    'G': (255, 255, 255, 255),
    # ground shadow
    'z': (0, 0, 0, 96),
    'x': (0, 0, 0, 48),
})

# Soft glyphs are not part of the silhouette: no outline is drawn around them.
SOFT_GLYPHS: Final = frozenset('HIzx')

FEATHER: Final = '12345'
RING_DARK: Final = '678'
RING_LIGHT: Final = '9ab'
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
# Below this strength a halo, shadow or thread is not drawn at all
FAINT: Final = 0.05
# Halo strengths from this one on draw the near ring and a far ring outside it
HALO_NEAR_RING: Final = 0.5


# --------------------------------------------------------------------------------------
# Canvas
# --------------------------------------------------------------------------------------
class Canvas:
    """A 32x32 grid of glyphs. Out-of-range writes are ignored."""

    def __init__(self) -> None:
        """Start with every pixel the transparency key."""
        self.grid = GlyphGrid(fill=KEY)
        self.threads: list[tuple[float, float, float, float]] = []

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

    def bitmap(
        self, *, rows: list[str], x: int, y: int, clip: set[tuple[int, int]] | None = None
    ) -> None:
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

    def halo(self, *, strength: float, near: str = 'H', far: str = 'I') -> None:
        """Soft glow rings around the outline. strength 0..1: 0 none, 0.5 near ring, 1 both."""
        if strength <= FAINT:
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
    """Return the world unit vector. Azimuth 0 points at the viewer, +90 to screen right; y is up.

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
    """Apply the camera pitch (looking down).

    Returns:
        (right, up, toward-viewer) in view space.

    """
    x, y, z = vector
    return (x, y * math.cos(PITCH) - z * math.sin(PITCH), y * math.sin(PITCH) + z * math.cos(PITCH))


def view_to_world(*, vector: Vector) -> Vector:
    """Undo the camera pitch.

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
        The product.

    """
    return sum(a * b for a, b in zip(first, second, strict=True))


def shade(*, ramp: str, normal_view: Vector, shift: int = 0) -> str:
    """Return the ramp glyph a surface with this view-space normal takes (lit from upper left).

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
        The pixel and its normal.

    """
    center_x, center_y = center
    for y in range(math.floor(center_y - radius_y), math.ceil(center_y + radius_y) + 1):
        for x in range(math.floor(center_x - radius_x), math.ceil(center_x + radius_x) + 1):
            u = (x + 0.5 - center_x) / radius_x
            v = (center_y - (y + 0.5)) / radius_y
            squared = u * u + v * v
            if squared <= 1.0:
                yield x, y, (u, v, math.sqrt(1.0 - squared))


def project(*, point: Vector, center: Point, radius_x: float, radius_y: float) -> Vector:
    """Project a world point (unit-sphere space) to screen (x, y) plus view depth.

    Returns:
        (screen x, screen y, view depth).

    """
    view_x, view_y, view_z = world_to_view(vector=point)
    center_x, center_y = center
    return center_x + view_x * radius_x, center_y - view_y * radius_y, view_z


def angle_difference(*, angle: float, reference: float) -> float:
    """Return the signed difference of two angles in degrees, wrapped to -180..180.

    Returns:
        The difference.

    """
    return (angle - reference + 180.0) % 360.0 - 180.0


# --------------------------------------------------------------------------------------
# Eye shapes, 3 wide and 3 tall, centered on each eye. '.' is transparent.
# 'Y' iris, 'y' iris shade, '0' pupil/lid line, other glyphs are literal palette colors.
# --------------------------------------------------------------------------------------
EYE_GLYPHS: Final[dict[str, list[str]]] = {
    'open': ['yYy', 'Y0Y', 'yYy'],
    'wide': ['YYY', 'YGY', 'YYY'],
    'closed': ['...', '000', '...'],
    'happy': ['.Y.', 'Y.Y', '...'],
    'laugh_left': ['Y..', '.Y.', 'Y..'],
    'laugh_right': ['..Y', '.Y.', '..Y'],
    'sad': ['000', 'Y0Y', '.Y.'],
    'sleepy': ['000', 'Y0Y', '...'],
    'slit': ['...', 'Y0Y', '...'],
    'glare_left': ['00.', 'Y00', '.Y.'],
    'glare_right': ['.00', '00Y', '.Y.'],
    'star': ['.Q.', 'QPQ', '.Q.'],
    'dot': ['...', '.0.', '...'],
}
# An eye shape is this many pixels wide and tall
EYE_SIZE: Final = 3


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
    eye_left: str = 'open'  # an EYE_GLYPHS name, or '' for none
    eye_right: str = 'open'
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
    glow: float = 0.3  # outer halo strength 0..1
    gem: float = 0.7  # chest bead brightness 0..1
    thread: float = 1.0  # length scale of the gold threads from the wingtips (0 hides them)
    thread_phase: float = 0.0  # the light travelling along the threads scrolls with this (0..1)
    tail_phase: float = 0.0  # the tail sways with this (0..1 is one full cycle)
    tail_lift: float = 0.0  # tail pixels raised at the tip
    tail_sway: float = 1.0  # sideways sway amplitude in pixels


# --------------------------------------------------------------------------------------
# Parts
# --------------------------------------------------------------------------------------
BODY_CENTER: Final = (16.0, 21.6)
BODY_RADII: Final = (7.0, 6.0)
HEAD_CENTER: Final = (16.0, 11.6)
HEAD_RADII: Final = (10.2, 8.3)
EYE_AZIMUTH: Final = 27.0
EYE_ELEVATION: Final = 2.0
# ring boundaries in degrees from the nearest eye: (limit, light?), then the feathers beyond
DISC_RINGS: Final = (
    (9.0, True),
    (16.0, False),
    (24.0, True),
    (31.0, False),
    (41.0, True),
    (47.0, False),
)
SHADOW_CENTER_X: Final = 16.0
# Shadow pixels this deep into the shadow ellipse (0..1) are the darker core
SHADOW_CORE_DEPTH: Final = 0.55
# Feet: a view this close to straight on (or away) shows three talons
FRONT_VIEW_FACING: Final = 0.4
# The owl faces away when the cosine of its yaw is below this
FACING_AWAY: Final = -0.2


def draw_shadow(canvas: Canvas, *, center_x: float, scale: float = 1.0) -> None:
    """Soft two-ring ground shadow in the last rows. Paints empty pixels only."""
    if scale <= FAINT:
        return
    for x, y, normal in ellipsoid_pixels(
        center=(center_x, 30.8), radius_x=7.0 * scale, radius_y=1.9 * scale
    ):
        canvas.paint(x=x, y=y, glyph='z' if normal[2] > SHADOW_CORE_DEPTH else 'x', only_empty=True)


def draw_feet(canvas: Canvas, *, yaw: float, pose: Pose, center_x: float, bottom: int = 27) -> None:
    """Two feathered legs ending in pale talons. Toes point where the owl faces.

    Draw before the body.
    """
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
        canvas.paint(x=base_x, y=base_y, glyph='4')
        canvas.paint(x=base_x, y=base_y + 1, glyph='3')
        canvas.paint(x=toe_x, y=toe_y + 2, glyph='B')
        canvas.paint(x=base_x, y=base_y + 2, glyph='B')
        if abs(facing[0]) < FRONT_VIEW_FACING:  # front or back view: three talons
            canvas.paint(x=base_x + 1, y=base_y + 2, glyph='B')
            canvas.paint(x=base_x - 1, y=base_y + 2, glyph='B')
            canvas.paint(x=base_x + 1, y=base_y + 1, glyph='3')
            canvas.paint(x=base_x - 1, y=base_y + 1, glyph='3')
        else:
            canvas.paint(x=toe_x, y=toe_y + 1, glyph='3')
            canvas.paint(x=base_x - round(facing[0]), y=base_y + 1, glyph='3')


class TailShape(BaseModel):
    """Where a tail lies: its length, the way it runs and the way across it, and its base."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    length: float
    travel: Point
    across: Point
    base: Point
    cosine: float
    sine: float


# The tail's bands alternate every this many pixels of its length
TAIL_BAND_PIXELS: Final = 2.0
# Within this distance of the tail's middle (past `TAIL_STRIPE_START` along it) runs the thread
TAIL_STRIPE_HALF_WIDTH: Final = 0.45
TAIL_STRIPE_START: Final = 0.2
# Past this fraction along the tail is its pale tip
TAIL_TIP_START: Final = 0.93


def _tail_shape(*, yaw: float, center: Point) -> TailShape:
    """Return where the tail lies for a yaw.

    Returns:
        The shape.

    """
    sine, cosine = math.sin(math.radians(yaw)), math.cos(math.radians(yaw))
    length = 9.5 * abs(sine) + (4.0 if cosine >= 0 else 5.0) * abs(cosine)
    travel = (-sine * 0.9, 0.45 + 0.55 * abs(cosine))
    magnitude = math.hypot(*travel)
    travel = (travel[0] / magnitude, travel[1] / magnitude)
    return TailShape(
        length=length,
        travel=travel,
        across=(-travel[1], travel[0]),
        base=(center[0] - sine * 3.0, center[1] + (2.2 if cosine >= 0 else 3.6)),
        cosine=cosine,
        sine=sine,
    )


def _tail_samples(
    *, shape: TailShape, pose: Pose
) -> Iterator[tuple[int, int, float, float, float]]:
    """Yield the tail's pixels from the base out, across each cross-section in half pixels.

    Yields:
        ``(x, y, fraction along the tail, offset across it, half width there)``.

    """
    steps = int(shape.length * 2.5)
    for step in range(steps + 1):
        along = step / steps
        sway = (
            pose.tail_sway
            * 1.4
            * math.sin(2.0 * math.pi * (pose.tail_phase + 0.25 * along))
            * along
        )
        half_width = (
            2.9 * (1.0 - 0.18 * along) * (0.55 + 0.45 * abs(shape.cosine) + 0.2 * abs(shape.sine))
        )
        center = (
            shape.base[0] + shape.travel[0] * shape.length * along + shape.across[0] * sway,
            shape.base[1]
            + shape.travel[1] * shape.length * along
            + shape.across[1] * sway
            - pose.tail_lift * along,
        )
        offset = -half_width
        while offset <= half_width + 0.01:
            x = round(center[0] + shape.across[0] * offset - 0.5)
            y = round(center[1] + shape.across[1] * offset - 0.5)
            yield x, y, along, offset, half_width
            offset += 0.5


def draw_tail(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """A long barred tail, a fan of ash bands with a pale tip and a gold thread down the middle."""
    shape = _tail_shape(yaw=yaw, center=center)
    for x, y, along, offset, half_width in _tail_samples(shape=shape, pose=pose):
        band = int(along * shape.length / TAIL_BAND_PIXELS) % 2
        glyph = '3' if band == 0 else '2'
        if abs(offset) > half_width - 0.7:
            glyph = '2' if band == 0 else '1'
        if abs(offset) < TAIL_STRIPE_HALF_WIDTH and along > TAIL_STRIPE_START:
            glyph = 'R'
        if along > TAIL_TIP_START:
            glyph = '5' if abs(offset) > TAIL_STRIPE_HALF_WIDTH else 'O'
        canvas.paint(x=x, y=y, glyph=glyph)


# The belly (the chest streaks) is within this many degrees of the belly direction
BELLY_COSINE: Final = math.cos(math.radians(44))
# Chest streaks skip this row of every four
CHEST_STREAK_GAP_ROW: Final = 2
# Folded wing: its body-angle reach and the elevations (degrees) it covers
FOLDED_WING_OFFSET: Final = 104.0
FOLDED_WING_TOP: Final = 52.0
FOLDED_WING_FEATHER_LINES_BELOW: Final = 20.0
FOLDED_WING_TIP_BELOW: Final = -38.0
FOLDED_WING_TIP_GOLD_BELOW: Final = -50.0


def _folded_wing_glyph(
    *, glyph: str, normal: Vector, world: Vector, wing_centers: list[float], checker: bool
) -> str:
    """Return the glyph at a body pixel once the folded wings are laid over it.

    Returns:
        The pixel's glyph.
    """
    azimuth = math.degrees(math.atan2(world[0], world[2]))
    elevation = math.degrees(math.asin(max(-1.0, min(1.0, world[1]))))
    for wing_center in wing_centers:
        taper = (elevation + 64.0) / 118.0
        if (
            taper > 0.0
            and abs(angle_difference(angle=azimuth, reference=wing_center))
            <= 44.0 * math.sqrt(taper)
            and elevation < FOLDED_WING_TOP
        ):
            feather_line = (
                int((elevation + 64.0) / 10.0) % 2 == 0
                and elevation < FOLDED_WING_FEATHER_LINES_BELOW
            )
            glyph = shade(ramp=WING, normal_view=normal, shift=0 if feather_line else 1)
            if elevation < FOLDED_WING_TIP_BELOW and checker:
                glyph = 'O' if elevation < FOLDED_WING_TIP_GOLD_BELOW else 'N'
    return glyph


def _torso_glyph(*, normal: Vector, column: int, row: int, on_belly: bool) -> str:
    """Return a body pixel's glyph before the wings: wavering chest streaks, barred back.

    Returns:
        The glyph.

    """
    if on_belly:  # vertical chest streaks, wavering
        streak = (column + row // 3) % 3 == 0 and row % 4 != CHEST_STREAK_GAP_ROW
        return shade(ramp='2345', normal_view=normal, shift=-1 if streak else 1)
    barred = row % 3 == 0  # horizontal barring on the back
    return shade(ramp=FEATHER, normal_view=normal, shift=0 if barred else 1)


def draw_body(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """The torso: streaked chest, barred back, folded silver wings, spindle and weave marks."""
    belly_direction = direction_vector(azimuth_degrees=yaw, elevation_degrees=-6)
    wing_centers = (
        [yaw + FOLDED_WING_OFFSET, yaw - FOLDED_WING_OFFSET] if pose.wings == 'folded' else []
    )
    origin = (round(center[0]), round(center[1]))
    for x, y, normal in ellipsoid_pixels(
        center=center,
        radius_x=BODY_RADII[0] + 0.4 * pose.breath,
        radius_y=BODY_RADII[1] + 0.25 * pose.breath,
    ):
        world = view_to_world(vector=normal)
        on_belly = dot(world, belly_direction) > BELLY_COSINE
        glyph = _torso_glyph(
            normal=normal, column=x - origin[0], row=y - origin[1], on_belly=on_belly
        )
        glyph = _folded_wing_glyph(
            glyph=glyph,
            normal=normal,
            world=world,
            wing_centers=wing_centers,
            checker=(x + y) % 2 == 0,
        )
        canvas.paint(x=x, y=y, glyph=glyph)
    draw_chest_spindle(canvas, yaw=yaw, pose=pose, center=center)
    draw_back_weave(canvas, yaw=yaw, center=center)


# The chest bead is seen when its direction is at least this deep toward the viewer
SPINDLE_MINIMUM_DEPTH: Final = 0.5
SPINDLE_FULL_DEPTH: Final = 0.8
# Gem brightness above which the bead is bright, and above which it glints
GEM_BRIGHT: Final = 0.35
GEM_GLINT: Final = 0.75
WEAVE_MINIMUM_DEPTH: Final = 0.45


def draw_chest_spindle(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """A gold spindle with a Lucid-cyan bead on the chest, shown when the chest faces the viewer."""
    direction = direction_vector(azimuth_degrees=yaw, elevation_degrees=-2)
    screen_x, screen_y, depth = project(
        point=direction,
        center=(center[0], center[1] + 0.6),
        radius_x=BODY_RADII[0],
        radius_y=BODY_RADII[1],
    )
    if depth < SPINDLE_MINIMUM_DEPTH:
        return
    cell_x, cell_y = round(screen_x - 0.5), round(screen_y - 0.5)
    bright = pose.gem
    bead = 'c' if bright > GEM_BRIGHT else 'd'
    glint = 'C' if bright > GEM_GLINT else bead
    canvas.paint(x=cell_x, y=cell_y - 2, glyph='R')
    canvas.paint(x=cell_x, y=cell_y - 1, glyph='O')
    canvas.paint(x=cell_x, y=cell_y, glyph=glint)
    canvas.paint(x=cell_x, y=cell_y + 1, glyph=bead)
    canvas.paint(x=cell_x, y=cell_y + 2, glyph='O')
    if depth > SPINDLE_FULL_DEPTH:
        canvas.paint(x=cell_x - 1, y=cell_y, glyph=bead)
        canvas.paint(x=cell_x + 1, y=cell_y, glyph=bead)
        canvas.paint(x=cell_x, y=cell_y + 3, glyph='R')


def draw_back_weave(canvas: Canvas, *, yaw: float, center: Point) -> None:
    """A gold weave diamond with a cyan center between the shoulders, shown from behind."""
    direction = direction_vector(azimuth_degrees=yaw + 180.0, elevation_degrees=22)
    screen_x, screen_y, depth = project(
        point=direction, center=center, radius_x=BODY_RADII[0], radius_y=BODY_RADII[1]
    )
    if depth < WEAVE_MINIMUM_DEPTH:
        return
    cell_x, cell_y = round(screen_x - 0.5), round(screen_y - 0.5)
    canvas.bitmap(rows=['.O.', 'OcO', '.O.'], x=cell_x - 1, y=cell_y - 1)
    if depth > SPINDLE_FULL_DEPTH:
        canvas.paint(x=cell_x, y=cell_y - 2, glyph='R')
        canvas.paint(x=cell_x, y=cell_y + 2, glyph='R')
        canvas.paint(x=cell_x - 2, y=cell_y, glyph='R')
        canvas.paint(x=cell_x + 2, y=cell_y, glyph='R')


UP: Final[Vector] = (0.0, 1.0, 0.0)
# Wings: how many fingered feathers a wing's trailing edge has
WING_FEATHERS: Final = 5
# A wing's chord bands, as (upper limit of the chord fraction, glyph) from the leading edge
SPREAD_WING_BANDS: Final = ((0.12, 'N'), (0.45, 'n'), (0.78, 'K'))
SPREAD_WING_LAST_BAND: Final = 'k'
# Side wing: chord bands as (upper limit, ramp level)
SIDE_WING_BANDS: Final = ((0.14, 3), (0.45, 2), (0.78, 1))
# Spread wing: where the feathered edge ends along the span, and the covert bars' extent
SPREAD_FINGERS_END: Final = 0.96
SIDE_FINGERS_END: Final = 0.95
COVERTS_START: Final = 0.2
COVERTS_CHORD_START: Final = 0.2
COVERTS_CHORD_END: Final = 0.8
# Gold feather tips: within this of the trailing edge, past this chord fraction
TIP_EDGE_MARGIN: Final = 0.12
TIP_MINIMUM_CHORD: Final = 0.5
# The wing thread hangs from the pixel last drawn past this span fraction
THREAD_ANCHOR_SPAN: Final = 0.9
# A view with more than this much side-on sine draws wings as levers
SIDE_VIEW_SINE: Final = 0.5
# A wing is the near one when its sideways depth is above this, or the view is nearly front/back
NEAR_WING_SINE: Final = 0.3
WING_DEPTH_THRESHOLD: Final = 0.3


def _blend(*, first: Vector, first_scale: float, second: Vector, second_scale: float) -> Vector:
    """Return ``first * first_scale + second * second_scale``, component by component.

    Returns:
        The vector.

    """
    return (
        first[0] * first_scale + second[0] * second_scale,
        first[1] * first_scale + second[1] * second_scale,
        first[2] * first_scale + second[2] * second_scale,
    )


def _along(*, base: Vector, direction: Vector, distance: float) -> Vector:
    """Return the point ``distance`` from ``base`` along ``direction``.

    Returns:
        The point.

    """
    return (
        base[0] + direction[0] * distance,
        base[1] + direction[1] * distance,
        base[2] + direction[2] * distance,
    )


def _between(*, start: Vector, end: Vector, fraction: float) -> Vector:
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
    """A spread wing seen from the front or back: the corners of its quadrilateral."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    leading_root: Vector
    trailing_root: Vector
    leading_tip: Vector
    trailing_tip: Vector
    chord: float
    lateral: Vector
    facing: Vector


def _spread_wing_shape(*, yaw: float, pose: Pose, side: int) -> SpreadWing:
    """Return where a spread wing's corners lie in world space.

    Returns:
        The wing.

    """
    radians = math.radians(yaw)
    facing = (math.sin(radians), 0.0, math.cos(radians))
    lateral = (math.cos(radians) * side, 0.0, -math.sin(radians) * side)
    angle = math.radians(pose.wing_angle)
    shoulder = _blend(first=lateral, first_scale=5.2, second=UP, second_scale=2.0)
    tip_direction = _blend(
        first=lateral, first_scale=math.cos(angle), second=UP, second_scale=math.sin(angle)
    )
    tip = _along(
        base=_along(base=shoulder, direction=tip_direction, distance=pose.wing_span),
        direction=facing,
        distance=pose.wing_sweep,
    )
    chord = pose.wing_chord
    return SpreadWing(
        leading_root=_along(base=shoulder, direction=facing, distance=1.2),
        trailing_root=_along(base=shoulder, direction=facing, distance=-chord),
        leading_tip=_along(base=tip, direction=facing, distance=0.4),
        trailing_tip=_along(base=tip, direction=facing, distance=-chord * 0.55),
        chord=chord,
        lateral=lateral,
        facing=facing,
    )


def _spread_wing_samples(
    *, wing: SpreadWing, span: float, center: Point
) -> Iterator[tuple[float, float, float, int, int]]:
    """Yield the wing's pixels from the root out, across each chord line.

    Yields:
        ``(span fraction, chord fraction, trailing edge limit, pixel x, pixel y)``.

    """
    span_steps = max(10, int(span * 3.5))
    chord_steps = max(8, int(wing.chord * 3.5))
    for span_index in range(span_steps + 1):
        span_fraction = span_index / span_steps
        # fingered trailing edge: each primary ends in a point toward the wing tip
        edge = (
            0.62 + 0.38 * ((span_fraction * WING_FEATHERS) % 1.0)
            if span_fraction < SPREAD_FINGERS_END
            else 0.5
        )
        for chord_index in range(chord_steps + 1):
            chord_fraction = chord_index / chord_steps
            if chord_fraction > edge:
                continue
            lead = _between(start=wing.leading_root, end=wing.leading_tip, fraction=span_fraction)
            trail = _between(
                start=wing.trailing_root, end=wing.trailing_tip, fraction=span_fraction
            )
            world = _between(start=lead, end=trail, fraction=chord_fraction)
            view_x, view_y, _ = world_to_view(vector=world)
            # feathers hang in screen space so an edge-on wing keeps a width
            view_y -= chord_fraction * wing.chord * 0.62
            yield (
                span_fraction,
                chord_fraction,
                edge,
                round(center[0] + view_x - 0.5),
                round(center[1] - view_y - 0.5),
            )


def _spread_wing_glyph(*, span_fraction: float, chord_fraction: float, edge: float) -> str:
    """Return the glyph of a spread wing's pixel.

    Returns:
        The glyph.

    """
    glyph = SPREAD_WING_LAST_BAND
    for limit, band_glyph in SPREAD_WING_BANDS:
        if chord_fraction < limit:
            glyph = band_glyph
            break
    if (
        span_fraction > COVERTS_START
        and int(span_fraction * WING_FEATHERS * 2) % 2 == 1
        and COVERTS_CHORD_START < chord_fraction < COVERTS_CHORD_END
    ):
        glyph = WING[max(0, WING.index(glyph) - 1)]  # darker bars between the coverts
    if chord_fraction > edge - TIP_EDGE_MARGIN and chord_fraction > TIP_MINIMUM_CHORD:
        glyph = 'O'  # gold feather tips
    return glyph


def _spread_wing(canvas: Canvas, *, yaw: float, pose: Pose, side: int, center: Point) -> None:
    """Draw a spread wing seen from the front or back, and hang a thread from its tip."""
    wing = _spread_wing_shape(yaw=yaw, pose=pose, side=side)
    last = center
    for span_fraction, chord_fraction, edge, pixel_x, pixel_y in _spread_wing_samples(
        wing=wing, span=pose.wing_span, center=center
    ):
        glyph = _spread_wing_glyph(
            span_fraction=span_fraction, chord_fraction=chord_fraction, edge=edge
        )
        canvas.paint(x=pixel_x, y=pixel_y, glyph=glyph)
        if span_fraction > THREAD_ANCHOR_SPAN and chord_fraction > TIP_MINIMUM_CHORD:
            last = (pixel_x, pixel_y)
    canvas.threads.append((
        last[0],
        last[1],
        wing.lateral[0] * 0.9 - wing.facing[0] * 0.8,
        0.25,
    ))


class SideWing(BaseModel):
    """A wing seen from the side: a lever pivoting at its root in the screen plane."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    root: Point
    axis: Point
    perpendicular: Point
    span: float
    chord: float
    near: bool
    back: float


def _side_wing_shape(*, yaw: float, pose: Pose, side: int, center: Point) -> SideWing:
    """Return a side-on wing's root, axes and size (the far wing is higher, shorter, darker).

    Returns:
        The wing.

    """
    sine = math.sin(math.radians(yaw))
    back = -1.0 if sine > 0 else 1.0  # screen x direction away from where the owl faces
    near = -sine * side > 0.0 or abs(sine) < NEAR_WING_SINE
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
        center[0] + back * 1.5 + (0.0 if near else back * 0.5),
        center[1] - 2.4 - (0.0 if near else 1.5),
    )
    return SideWing(
        root=root,
        axis=axis,
        perpendicular=perpendicular,
        span=span,
        chord=chord,
        near=near,
        back=back,
    )


def _side_wing_samples(*, wing: SideWing) -> Iterator[tuple[float, float, float, float, float]]:
    """Yield the side wing's pixels from the root out, across each chord line.

    Yields:
        ``(span fraction, chord fraction, trailing edge limit, x, y)``.

    """
    steps_along = max(12, int(wing.span * 4))
    steps_across = max(8, int(wing.chord * 4))
    for along_index in range(steps_along + 1):
        span_fraction = along_index / steps_along
        edge = (
            0.6 + 0.4 * ((span_fraction * WING_FEATHERS) % 1.0)
            if span_fraction < SIDE_FINGERS_END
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
            yield span_fraction, chord_fraction, edge, x, y


def _side_wing_level(*, chord_fraction: float, near: bool) -> int:
    """Return the ramp level of a side wing's pixel (the far wing one level darker).

    Returns:
        The level, an index into ``WING``.

    """
    level = 0
    for limit, band_level in SIDE_WING_BANDS:
        if chord_fraction < limit:
            level = band_level
            break
    if not near:
        level = max(0, level - 1)
    return level


def _side_wing(canvas: Canvas, *, yaw: float, pose: Pose, side: int, center: Point) -> None:
    """A wing seen from the side: it pivots at the shoulder in the screen plane, like a lever.

    Wing angle 90 points straight up, 0 straight back, negative down and back. The wing on the
    far side is drawn a little higher, shorter and darker, so the pair reads as two wings.
    """
    wing = _side_wing_shape(yaw=yaw, pose=pose, side=side, center=center)
    last = wing.root
    for span_fraction, chord_fraction, edge, x, y in _side_wing_samples(wing=wing):
        glyph = WING[_side_wing_level(chord_fraction=chord_fraction, near=wing.near)]
        if chord_fraction > edge - TIP_EDGE_MARGIN and chord_fraction > TIP_MINIMUM_CHORD:
            glyph = 'O' if wing.near else 'R'
        canvas.paint(x=round(x - 0.5), y=round(y - 0.5), glyph=glyph)
        if span_fraction > THREAD_ANCHOR_SPAN and chord_fraction > TIP_MINIMUM_CHORD:
            last = (round(x - 0.5), round(y - 0.5))
    if wing.near:
        canvas.threads.append((last[0], last[1], wing.back * 1.0, 0.15))


def _wing(canvas: Canvas, *, yaw: float, pose: Pose, side: int, center: Point) -> None:
    """Draw one spread wing the way the view angle needs."""
    if abs(math.sin(math.radians(yaw))) > SIDE_VIEW_SINE:
        _side_wing(canvas, yaw=yaw, pose=pose, side=side, center=center)
    else:
        _spread_wing(canvas, yaw=yaw, pose=pose, side=side, center=center)


def draw_wings(canvas: Canvas, *, yaw: float, pose: Pose, center: Point, in_front: bool) -> None:
    """Draw the spread wings in front of the body (after ``draw_body``) or behind it (before)."""
    if pose.wings != 'spread':
        return
    radians = math.radians(yaw)
    for side in (-1, 1):
        depth = -math.sin(radians) * side
        if (depth > WING_DEPTH_THRESHOLD) == in_front:
            _wing(canvas, yaw=yaw, pose=pose, side=side, center=center)


# Folded wing threads hang from tips at least this deep toward the viewer (not hidden behind)
FOLDED_THREAD_MINIMUM_DEPTH: Final = -0.75
FOLDED_THREAD_ELEVATION: Final = -44.0
# Thread bead glow: within these distances of the bead, white-hot then hot; the thread's first
# part (before this fraction of its length) is gold, then deep gold
BEAD_WHITE_HOT: Final = 0.06
BEAD_HOT: Final = 0.14
THREAD_GOLD_END: Final = 0.7


def folded_wing_threads(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """With the wings folded, a gold thread hangs from each wingtip at the body's lower sides."""
    if pose.wings != 'folded':
        return
    for side in (-1, 1):
        direction = direction_vector(
            azimuth_degrees=yaw + side * FOLDED_WING_OFFSET,
            elevation_degrees=FOLDED_THREAD_ELEVATION,
        )
        screen_x, screen_y, depth = project(
            point=direction, center=center, radius_x=BODY_RADII[0], radius_y=BODY_RADII[1]
        )
        if depth < FOLDED_THREAD_MINIMUM_DEPTH:
            continue
        outward = 1.0 if screen_x >= center[0] else -1.0
        canvas.threads.append((
            round(screen_x - 0.5),
            round(screen_y - 0.5),
            outward * 1.0 - math.sin(math.radians(yaw)) * 0.5,
            0.0,
        ))


def _thread_glyph(*, distance: float, along: float) -> str:
    """Return the glyph at a point of a thread, given its distance from the bead of light.

    Returns:
        The glyph.

    """
    if distance < BEAD_WHITE_HOT:
        return 'Q'
    if distance < BEAD_HOT:
        return 'P'
    return 'O' if along < THREAD_GOLD_END else 'R'


def draw_threads(canvas: Canvas, pose: Pose) -> None:
    """Gold threads that wave away from the wingtips, with a bead of light running along each.

    Drawn after the outline so they stay one pixel thin, and only over empty or soft pixels.
    """
    if pose.thread <= FAINT:
        return
    grid = canvas.grid
    for index, (start_x, start_y, direction_x, direction_y) in enumerate(canvas.threads):
        length = (6.0 + 2.0 * abs(direction_x)) * pose.thread
        magnitude = math.hypot(direction_x, direction_y) or 1.0
        unit = (direction_x / magnitude, direction_y / magnitude)
        perpendicular = (-unit[1], unit[0])
        steps = int(length * 1.6)
        bead = (pose.thread_phase + 0.37 * index) % 1.0
        previous = None
        for step in range(steps + 1):
            along = step / steps
            wave = (
                1.8
                * math.sin(2.0 * math.pi * (1.1 * along - pose.thread_phase + 0.3 * index))
                * along
            )
            x = round(start_x + unit[0] * length * along + perpendicular[0] * wave)
            y = round(start_y + unit[1] * length * along + perpendicular[1] * wave)
            if (x, y) == previous:
                continue
            previous = (x, y)
            # Threads stay clear of the canvas's sides and bottom rows (its bounds, not the frame's)
            if not (grid.low + 1 <= x <= grid.high - 2 and grid.low <= y <= grid.high - 3):
                continue
            if canvas.get(x=x, y=y) == KEY or canvas.get(x=x, y=y) in SOFT_GLYPHS:
                canvas.paint(x=x, y=y, glyph=_thread_glyph(distance=abs(along - bead), along=along))


class Head(BaseModel):
    """Where the head is and which way it faces."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    center: Point
    yaw: float
    eye_elevation: float


# The head turns about this many degrees toward the viewer so side views still show the face
HEAD_TOWARD_VIEWER: Final = 22.0
# The white bow-tie: within this many degrees of the facing direction, between these elevations
BOW_TIE_HALF_WIDTH: Final = 24.0
BOW_TIE_ELEVATIONS: Final = (-26.0, -12.0)
# The dark chin: within this many degrees of facing, between these elevations
CHIN_HALF_WIDTH: Final = 12.0
CHIN_ELEVATIONS: Final = (-42.0, -26.0)
# A facial point this deep toward the viewer takes the lighter glyph of its pair
LIGHT_DEPTH: Final = 0.5
# The nape mark shows when the head turns away this far
NAPE_MINIMUM_DEPTH: Final = 0.6
# An eye is drawn when this deep toward the viewer
EYE_MINIMUM_DEPTH: Final = 0.3
# Beak: seen at all from this depth, a front beak from this one, a long wedge below the third
BEAK_MINIMUM_DEPTH: Final = 0.15
BEAK_FRONT_DEPTH: Final = 0.7
BEAK_LONG_WEDGE_DEPTH: Final = 0.45


def _distance_from_eyes(*, head: Head, azimuth: float, elevation: float) -> float:
    """Return how far (degrees on the sphere) a facial point is from the nearer eye.

    Returns:
        The distance.

    """
    elevation_scale = math.cos(math.radians(elevation))
    return min(
        math.hypot(
            angle_difference(angle=azimuth, reference=head.yaw + side * EYE_AZIMUTH)
            * elevation_scale,
            elevation - head.eye_elevation,
        )
        for side in (-1, 1)
    )


def _head_glyph(*, head: Head, normal: Vector, column: int, row: int) -> str:
    """Return a head pixel's glyph: the facial disc's rings, the bow-tie and the dark chin.

    Returns:
        The glyph.

    """
    world = view_to_world(vector=normal)
    elevation = math.degrees(math.asin(max(-1.0, min(1.0, world[1]))))
    azimuth = math.degrees(math.atan2(world[0], world[2]))
    distance = _distance_from_eyes(head=head, azimuth=azimuth, elevation=elevation)
    barred = (row + column // 4) % 3 == 0
    glyph = shade(ramp=FEATHER, normal_view=normal, shift=-1 if barred else 0)
    for limit, light in DISC_RINGS:
        if distance < limit:
            glyph = shade(ramp=RING_LIGHT if light else RING_DARK, normal_view=normal)
            break
    facing_offset = angle_difference(angle=azimuth, reference=head.yaw)
    if abs(facing_offset) < BOW_TIE_HALF_WIDTH and (
        BOW_TIE_ELEVATIONS[0] < elevation < BOW_TIE_ELEVATIONS[1]
    ):
        glyph = 'b' if normal[2] > LIGHT_DEPTH else 'a'  # white bow-tie
    elif (
        abs(facing_offset) < CHIN_HALF_WIDTH
        and CHIN_ELEVATIONS[0] < elevation <= CHIN_ELEVATIONS[1]
    ):
        glyph = '1' if normal[2] > LIGHT_DEPTH else '6'  # dark chin
    return glyph


def _squashed_eye(*, rows: list[str], width: int, side: int, depth: float) -> list[str]:
    """Return an eye shape squeezed to ``width`` columns (asymmetric shapes keep their outer side).

    Returns:
        The rows of the narrowed shape.

    """
    columns = {3: [0, 1, 2], 2: [0, 2], 1: [1]}[width]
    if width < EYE_SIZE and rows[0][0] != rows[0][2]:
        columns = [0, 1] if side * depth > 0 else [1, 2]
        columns = columns[:width]
    return [''.join(row[column] for column in columns) for row in rows]


def _draw_eyes(
    canvas: Canvas, *, head: Head, pose: Pose, eye_glyphs: Mapping[str, list[str]]
) -> None:
    """Draw both eyes, squeezed narrower as they turn away from the viewer."""
    for index, glyph_name in enumerate((pose.eye_left, pose.eye_right)):
        side = (-1, 1)[index]
        eye_direction = direction_vector(
            azimuth_degrees=head.yaw + side * EYE_AZIMUTH + pose.eye_look_azimuth,
            elevation_degrees=head.eye_elevation + pose.eye_look_elevation,
        )
        screen = project(
            point=eye_direction, center=head.center, radius_x=HEAD_RADII[0], radius_y=HEAD_RADII[1]
        )
        depth = screen[2]
        if glyph_name not in eye_glyphs or depth < EYE_MINIMUM_DEPTH:
            continue
        width = max(1, min(EYE_SIZE, round(3 * depth * 1.15)))
        squashed = _squashed_eye(rows=eye_glyphs[glyph_name], width=width, side=side, depth=depth)
        canvas.bitmap(rows=squashed, x=round(screen[0] - width / 2.0), y=round(screen[1] - 1.5))


def _draw_beak(canvas: Canvas, *, head: Head, pose: Pose) -> None:
    """Draw the beak: two pixels facing the viewer, a wedge in profile, opening with the pose."""
    beak_direction = direction_vector(
        azimuth_degrees=head.yaw, elevation_degrees=-5.0 + pose.head_nod
    )
    base_x, base_y, depth = project(
        point=beak_direction, center=head.center, radius_x=HEAD_RADII[0], radius_y=HEAD_RADII[1]
    )
    if depth <= BEAK_MINIMUM_DEPTH:
        return
    cell_x, cell_y = round(base_x - 0.5), round(base_y - 0.5)
    if depth > BEAK_FRONT_DEPTH:  # facing the viewer: a small two-pixel beak
        canvas.paint(x=cell_x, y=cell_y, glyph='B')
        canvas.paint(x=cell_x - 1, y=cell_y, glyph='B')
        canvas.paint(x=cell_x, y=cell_y + 1, glyph='t')
        canvas.paint(x=cell_x - 1, y=cell_y + 1, glyph='t')
    else:  # three-quarter or profile: a little wedge pointing outward
        outward = 1 if base_x >= head.center[0] else -1
        canvas.paint(x=cell_x, y=cell_y, glyph='B')
        canvas.paint(x=cell_x + outward, y=cell_y, glyph='B')
        canvas.paint(x=cell_x, y=cell_y + 1, glyph='t')
        if depth < BEAK_LONG_WEDGE_DEPTH:
            canvas.paint(x=cell_x + outward * 2, y=cell_y + 1, glyph='t')
    for gap in range(pose.beak_open):
        canvas.paint(x=cell_x, y=cell_y + 2 + gap, glyph='o')
        canvas.paint(x=cell_x - 1, y=cell_y + 2 + gap, glyph='o')


def draw_head(
    canvas: Canvas,
    *,
    yaw: float,
    pose: Pose,
    center: Point,
    eye_glyphs: Mapping[str, list[str]],
) -> None:
    """Head: a great round facial disc of rings, small yellow eyes, bow-tie, chin and beak."""
    head = Head(
        center=center,
        yaw=yaw + pose.head_turn - HEAD_TOWARD_VIEWER * math.sin(math.radians(yaw)),
        eye_elevation=EYE_ELEVATION + pose.head_nod,
    )
    origin = (round(center[0]), round(center[1]))
    for x, y, normal in ellipsoid_pixels(
        center=center, radius_x=HEAD_RADII[0], radius_y=HEAD_RADII[1]
    ):
        canvas.paint(
            x=x,
            y=y,
            glyph=_head_glyph(head=head, normal=normal, column=x - origin[0], row=y - origin[1]),
        )
    # nape mark when the head turns away
    nape = project(
        point=direction_vector(azimuth_degrees=head.yaw + 180.0, elevation_degrees=8.0),
        center=center,
        radius_x=HEAD_RADII[0],
        radius_y=HEAD_RADII[1],
    )
    if nape[2] > NAPE_MINIMUM_DEPTH:
        cell_x, cell_y = round(nape[0] - 0.5), round(nape[1] - 0.5)
        canvas.bitmap(rows=['.O.', 'OcO', '.O.'], x=cell_x - 1, y=cell_y - 1)
    _draw_eyes(canvas, head=head, pose=pose, eye_glyphs=eye_glyphs)
    _draw_beak(canvas, head=head, pose=pose)


def draw_owl(
    direction: str,
    pose: Pose | None = None,
    *,
    finalize: bool = True,
    eye_glyphs: Mapping[str, list[str]] = EYE_GLYPHS,
) -> Canvas:
    """Draw the whole owl facing `direction` ('s', 'se', ..., 'sw').

    With finalize=False the outline, halo and threads are skipped so a module can add props first;
    then call finalize_canvas(canvas, pose). ``eye_glyphs`` holds the eye shapes the pose's eyes
    may name (a module adds its own to a copy of ``EYE_GLYPHS``).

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
    folded_wing_threads(canvas, yaw=yaw, pose=pose, center=body)
    draw_head(canvas, yaw=yaw, pose=pose, center=head, eye_glyphs=eye_glyphs)
    draw_wings(canvas, yaw=yaw, pose=pose, center=body, in_front=True)
    if finalize:
        finalize_canvas(canvas, pose)
    return canvas


def finalize_canvas(canvas: Canvas, pose: Pose | None = None) -> None:
    """Outline, halo, gold threads and ground shadow. Call once, after any props have been drawn."""
    pose = pose or Pose()
    canvas.outline()
    canvas.halo(strength=pose.glow)
    draw_threads(canvas, pose)
    draw_shadow(canvas, center_x=SHADOW_CENTER_X + pose.shadow_offset_x, scale=pose.shadow)


def owl_rows(direction: str, pose: Pose | None = None) -> list[str]:
    """Convenience: the finished frame as 32 strings.

    Returns:
        The rows.

    """
    return draw_owl(direction, pose).rows()
