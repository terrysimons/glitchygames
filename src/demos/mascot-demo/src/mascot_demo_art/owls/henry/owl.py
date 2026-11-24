"""Henry: palette and drawing API for the 32x32 glyph-grid owl.

Design: a slender, upright long-eared owl butler. Tweed-brown feathers with a cream, streaked
belly, tawny facial disc, amber eyes, a brass monocle on a chain over one eye, a small burgundy
bow tie with a Lucid-cyan knot, and two very tall ear tufts that are springy copper coils.

Everything is a function of a yaw angle. Body and head are shaded ellipsoids lit from the upper
left; every marking (belly, folded wings, facial disc, eyes, collar, scapular V) is placed on the
sphere by angle, so the eight directions come from one code path and cannot drift apart. The
geometry helpers follow the sibling owls' owl.py (same sheet format, same pose idea); the
drawing, palette and parts are Henry's own.

Conventions: x grows right, y grows down, a frame is a list of 32 strings of 32 glyphs.
Left and right in Pose names are screen sides when facing the viewer (side -1 is screen left).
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

# Each glyph's red, green, blue and alpha
PALETTE: Final[Mapping[str, tuple[int, int, int, int]]] = MappingProxyType({
    '@': (255, 0, 255, 255),  # transparency key
    'o': (22, 12, 8, 255),  # outline
    # tweed brown feather ramp, dark to light
    '1': (40, 24, 15, 255),
    '2': (66, 40, 24, 255),
    '3': (98, 62, 36, 255),
    '4': (132, 88, 52, 255),
    '5': (166, 120, 76, 255),
    # facial disc, dark to light (tawny)
    '7': (178, 130, 86, 255),
    '8': (208, 162, 110, 255),
    '9': (232, 198, 148, 255),
    # cream belly ramp, dark to light
    'a': (176, 146, 106, 255),
    'b': (212, 186, 144, 255),
    'e': (236, 218, 180, 255),
    'f': (252, 242, 214, 255),
    # folded and spread wing ramp (warm tan), dark to light
    'k': (74, 44, 26, 255),
    'K': (122, 78, 42, 255),
    'n': (174, 120, 62, 255),
    'N': (214, 160, 92, 255),
    # copper coil (ear tufts), dark to light
    'y': (104, 46, 22, 255),
    'Y': (168, 82, 36, 255),
    'Z': (220, 126, 58, 255),
    'W': (255, 184, 110, 255),
    # brass for the monocle and its chain
    'h': (116, 80, 18, 255),
    'H': (204, 158, 52, 255),
    'i': (255, 240, 150, 255),
    # Lucid cyan
    'c': (79, 227, 255, 255),
    'C': (214, 252, 255, 255),
    'd': (24, 110, 140, 255),
    # eyes: amber iris, bright iris, pupil, glint
    'O': (206, 84, 10, 255),
    'P': (246, 142, 24, 255),
    'S': (14, 8, 8, 255),
    'G': (255, 250, 238, 255),
    # bow tie
    'r': (104, 20, 38, 255),
    'R': (164, 38, 58, 255),
    # beak and feet
    'B': (228, 208, 164, 255),
    't': (134, 112, 82, 255),
    'F': (214, 164, 88, 255),
    'T': (150, 104, 52, 255),
    # ground shadow
    'z': (0, 0, 0, 96),
    'x': (0, 0, 0, 48),
    # emote props
    'L': (255, 104, 148, 255),  # heart pink
    'm': (190, 36, 96, 255),  # heart shade
    'M': (255, 184, 206, 255),  # heart highlight
    'p': (150, 214, 255, 255),  # tear light
    'q': (64, 140, 214, 255),  # tear shade
    'v': (255, 236, 110, 255),  # sparkle / bulb yellow
    'V': (255, 190, 40, 255),  # bulb shade
    'w': (255, 255, 255, 255),  # white
    'j': (170, 130, 230, 255),  # confusion violet
    'J': (104, 66, 190, 255),  # confusion violet shade
    'u': (236, 56, 44, 255),  # anger red
    'U': (150, 22, 22, 255),  # anger shade
    'g': (190, 200, 214, 255),  # steam / z gray-blue
    'l': (226, 140, 130, 255),  # blush
})

# Soft glyphs are not part of the silhouette: no outline is drawn around them.
SOFT_GLYPHS: Final = frozenset('zx')
FEATHER: Final = '12345'
DISC: Final = '789'
BELLY: Final = 'abef'
WING: Final = 'kKnN'
COPPER: Final = 'yYZW'

BODY_CENTER: Final = (16.0, 20.8)
BODY_RADII: Final = (4.6, 7.0)
HEAD_CENTER: Final = (16.0, 11.6)
HEAD_RADII: Final = (5.8, 5.0)
EYE_AZIMUTH: Final = 32.0  # degrees either side of the head's facing direction
EYE_ELEVATION: Final = 6.0
EYE_HALF_WIDTH: Final = 19.0
EYE_HALF_HEIGHT: Final = 28.0
TUFT_BASE_OFFSET: Final = (2.9, -3.4)  # sideways, up from the head center (pixels)
TUFT_LENGTH: Final = 7.0

type Cell = tuple[int, int]
type Point = tuple[float, float]
type Vector = tuple[float, float, float]

NEIGHBOR_STEPS: Final[tuple[Cell, ...]] = ((1, 0), (-1, 0), (0, 1), (0, -1))
# In a bitmap stamped onto the canvas, this glyph leaves the canvas as it is
CLEAR: Final = '.'


class Canvas:
    """A 32x32 grid of glyphs. Out-of-range writes are ignored."""

    def __init__(self) -> None:
        """Start with every pixel the transparency key and no coil tips recorded."""
        self.grid = GlyphGrid(fill=KEY)
        self.tips: list[tuple[int, int, int]] = []  # coil tips (x, y, side)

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

    def bitmap(self, *, rows: list[str], x: int, y: int) -> None:
        """Stamp rows of glyphs with top-left at (x, y); '.' is transparent."""
        for row_index, row in enumerate(rows):
            for column, glyph in enumerate(row):
                if glyph != CLEAR:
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
# Geometry helpers (same camera model as the sibling owls)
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
# Tweed: a dark fleck on every this-many-th diagonal, a light one on some of the others
TWEED_PERIOD: Final = 4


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


def angles_of(*, normal_view: Vector) -> tuple[float, float]:
    """World azimuth and elevation (degrees) of a view-space normal.

    Returns:
        (azimuth, elevation).

    """
    world = view_to_world(vector=normal_view)
    return (
        math.degrees(math.atan2(world[0], world[2])),
        math.degrees(math.asin(max(-1.0, min(1.0, world[1])))),
    )


def tweed_shift(*, x: int, y: int) -> int:
    """Herringbone tweed: dark diagonal flecks and the occasional light one.

    Returns:
        The ramp shift: -1 dark, 1 light, 0 neither.

    """
    if (x + y) % TWEED_PERIOD == 0:
        return -1
    if (x - y) % TWEED_PERIOD == 0 and (x + y // 2) % 2 == 0:
        return 1
    return 0


class Pose(BaseModel):
    """Everything a frame may vary. All defaults give the neutral standing owl."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    body_offset_x: int = 0
    body_offset_y: int = 0
    breath: float = 0.0  # 0..1, fattens the body slightly
    head_offset_x: int = 0
    head_offset_y: int = 0
    head_turn: float = 0.0  # degrees the head turns away from the body yaw
    bow: float = 0.0  # 0..1, the polite bow: head dips toward the bow tie
    # eyes: 'open', 'arc_up' (happy ^), 'arc_down' (closed, content), 'heart', 'wide', 'dot'
    eye_left: str = 'open'
    eye_right: str = 'open'
    eye_lid: float = 0.0  # 0 open .. 1 shut
    eye_tilt: float = 0.0  # lid slope: + angry (lower toward the nose), - sad
    look_x: float = 0.0  # pupil offset, -0.5..0.5 of the eye
    look_y: float = 0.0
    brow_left: float = 0.0  # -1..1 raise
    brow_right: float = 0.0
    brow_tilt: float = 0.0  # + angry, - sad
    blush: bool = False
    beak_open: int = 0
    monocle: bool = True
    monocle_offset_x: int = 0  # detached offsets (a monocle that pops out)
    monocle_offset_y: int = 0
    monocle_glint: float = -1.0  # -1 resting glint, else 0..1 travels around the ring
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
    tuft_length_left: float = TUFT_LENGTH
    tuft_length_right: float = TUFT_LENGTH
    tuft_angle_left: float = 0.0  # degrees added to the outward lean (+ leans right on screen)
    tuft_angle_right: float = 0.0
    tuft_curl_left: float = 0.0  # degrees of bend per pixel (+ bends right)
    tuft_curl_right: float = 0.0
    tuft_sweep: float = 0.0  # degrees swept back (flight)
    coil_phase: float = 0.0  # 0..1 is one full turn of the helix
    tuft_spark: float = -1.0  # -1 none, else 0..1 position of a cyan spark along both coils
    tail_swing: float = 0.0  # pixels sideways at the tail tip
    tail_lift: float = 0.0


# --------------------------------------------------------------------------------------
# Parts
# --------------------------------------------------------------------------------------
SHADOW_CENTER_X: Final = 16.0
SHADOW_CENTER_Y: Final = 30.9
# Shadow strengths at or below this draw nothing
SHADOW_THRESHOLD: Final = 0.05
# Shadow pixels whose ellipsoid normal points this much toward the viewer are the darker ring
SHADOW_CORE: Final = 0.55
# A view this much sideways or less shows the feet from the front or back: two toes
FRONT_FOOT_VIEW: Final = 0.5


def draw_shadow(canvas: Canvas, *, center_x: float, scale: float = 1.0) -> None:
    """Soft two-ring ground shadow in the last rows. Paints empty pixels only."""
    if scale <= SHADOW_THRESHOLD:
        return
    for x, y, normal in ellipsoid_pixels(
        center=(center_x, SHADOW_CENTER_Y), radius_x=6.6 * scale, radius_y=1.7 * scale
    ):
        canvas.paint(x=x, y=y, glyph='z' if normal[2] > SHADOW_CORE else 'x', only_empty=True)


class Stance(BaseModel):
    """Where the feet stand: the body's center column, the feet's row, and the facing."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    center_x: float
    bottom: int
    away: bool  # facing away from the viewer: the feet stand wider, behind the tail


def draw_feet(canvas: Canvas, *, yaw: float, pose: Pose, stance: Stance) -> None:
    """Two feathered tan feet. Draw before the body (front) or after the tail (back)."""
    facing = direction_vector(azimuth_degrees=yaw, elevation_degrees=0)
    lateral = (math.cos(math.radians(yaw)), 0.0, -math.sin(math.radians(yaw)))
    spread = 3.0 if stance.away else 2.4
    for side, lift, step in (
        (-1, pose.left_foot_lift, pose.left_foot_step),
        (1, pose.right_foot_lift, pose.right_foot_step),
    ):
        foot_x = stance.center_x + lateral[0] * spread * side + facing[0] * step
        foot_y = (
            stance.bottom
            - lift
            + (lateral[2] * 0.9 * side + facing[2] * step * 0.5) * math.sin(PITCH) * 2.0
        )
        base_x, base_y = round(foot_x), round(foot_y)
        canvas.paint(x=base_x - 1, y=base_y, glyph='F')
        canvas.paint(x=base_x, y=base_y, glyph='F')
        canvas.paint(x=base_x + 1, y=base_y, glyph='F')
        toe = round(facing[0] * 1.6)
        canvas.paint(x=base_x + toe, y=base_y + 1, glyph='T')
        if abs(facing[0]) < FRONT_FOOT_VIEW:
            canvas.paint(x=base_x - 1, y=base_y + 1, glyph='T')
            canvas.paint(x=base_x + 1, y=base_y + 1, glyph='T')
        else:
            canvas.paint(x=base_x, y=base_y + 1, glyph='T')


# The tail: its length and half width (pixels), sampled this finely along and across
TAIL_LENGTH: Final = 7.0
TAIL_HALF_WIDTH: Final = 2.4
TAIL_STEPS_ALONG: Final = 30
TAIL_STEPS_ACROSS: Final = 9
# Cream bars across the tail between these fractions of its length, and a pale tip past the last
TAIL_BARS: Final = ((0.28, 0.42), (0.58, 0.72))
TAIL_TIP_FROM: Final = 0.93


def _tail_samples(*, yaw: float, pose: Pose) -> Iterator[tuple[Vector, float, float]]:
    """Yield the points of the tail, as world offsets from the body center (y up).

    Yields:
        (world offset, fraction along the tail, signed distance across it).

    """
    facing = direction_vector(azimuth_degrees=yaw, elevation_degrees=0)
    lateral = (math.cos(math.radians(yaw)), 0.0, -math.sin(math.radians(yaw)))
    base = (-facing[0] * 2.0, -4.2, -facing[2] * 2.0)
    for along_index in range(TAIL_STEPS_ALONG + 1):
        along = along_index / TAIL_STEPS_ALONG
        droop = along * 3.0 - pose.tail_lift * along
        swing = pose.tail_swing * along * along
        width = TAIL_HALF_WIDTH * (0.75 + 0.25 * along)
        for across_index in range(TAIL_STEPS_ACROSS + 1):
            across = (across_index / TAIL_STEPS_ACROSS * 2.0 - 1.0) * width + swing
            world = (
                base[0] - facing[0] * TAIL_LENGTH * along * 0.8 + lateral[0] * across,
                base[1] - droop,
                base[2] - facing[2] * TAIL_LENGTH * along * 0.8 + lateral[2] * across,
            )
            yield world, along, across


def _tail_glyph(*, along: float, across: float) -> str:
    """Return the tail's glyph: cream bars, a pale tip, two-tone brown between.

    Returns:
        The glyph.

    """
    if any(start < along < end for start, end in TAIL_BARS):
        return 'b' if across < 0 else 'a'  # cream bars
    if along > TAIL_TIP_FROM:
        return 'e'  # pale tip
    return '3' if across < 0 else '2'


def draw_tail(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """A squared, barred tail trailing away from the facing direction (it reads from behind)."""
    for world, along, across in _tail_samples(yaw=yaw, pose=pose):
        view_x, view_y, _ = world_to_view(vector=world)
        cell = to_cell(x=center[0] + view_x, y=center[1] - view_y)
        canvas.paint(x=cell[0], y=cell[1], glyph=_tail_glyph(along=along, across=across))


# Body markings by angle from the facing direction (degrees) and elevation
BELLY_HALF_ANGLE: Final = 50.0
BELLY_BOTTOM: Final = -78.0
# Belly streaks: above this elevation none; one column in BELLY_STREAK_SPACING
BELLY_STREAK_TOP: Final = 38.0
BELLY_STREAK_SPACING: Final = 3
BELLY_LIGHT: Final = frozenset('ef')
# Folded wings: from the belly's edge round to the back, below this elevation
FOLDED_WING_BACK: Final = 176.0
FOLDED_WING_TOP: Final = 47.0
FOLDED_WING_SEAM: Final = 57.0  # the wing's front edge seam, up to this angle
FOLDED_WING_BACK_SEAM: Final = 168.0  # where the folded wings meet at the back
FOLDED_WING_BACK_SEAM_TOP: Final = 30.0
FOLDED_WING_TIPS: Final = -40.0
FOLDED_WING_CREAM_TIPS: Final = -60.0
# The cream scapular band seen from behind: past this angle, between these elevations
SCAPULAR_ANGLE: Final = 95.0
SCAPULAR_BOTTOM: Final = 47.0
SCAPULAR_TOP: Final = 54.0


def _folded_wing_glyph(*, cell: Cell, normal: Vector, distance: float, elevation: float) -> str:
    """Return a folded wing's glyph: tan with a dark seam at the front and back, cream tips.

    Returns:
        The glyph.

    """
    x, y = cell
    glyph = shade(ramp=WING, normal_view=normal, shift=tweed_shift(x=x, y=y))
    if distance < FOLDED_WING_SEAM:
        glyph = '2'  # the wing's edge seam
    elif distance > FOLDED_WING_BACK_SEAM and elevation < FOLDED_WING_BACK_SEAM_TOP:
        glyph = '2'  # the seam where the folded wings meet at the back
    elif elevation < FOLDED_WING_TIPS:
        glyph = 'k' if (x + y) % 2 else 'K'
        if elevation < FOLDED_WING_CREAM_TIPS and (x + y) % 2 == 0:
            glyph = 'e'  # cream feather tips
    return glyph


def _body_glyph(*, cell: Cell, normal: Vector, yaw: float, pose: Pose, origin_x: int) -> str:
    """Return a body pixel's glyph: streaked belly, folded wings, or brown back.

    Returns:
        The glyph.

    """
    x, y = cell
    azimuth, elevation = angles_of(normal_view=normal)
    distance = abs(angle_difference(angle=azimuth, reference=yaw))
    if distance < BELLY_HALF_ANGLE and elevation > BELLY_BOTTOM:
        glyph = shade(ramp=BELLY, normal_view=normal)
        streak = (
            elevation < BELLY_STREAK_TOP
            and (x - origin_x) % BELLY_STREAK_SPACING == 0
            and (y + x % 2) % BELLY_STREAK_SPACING != 0
        )
        if streak:
            glyph = '4' if glyph in BELLY_LIGHT else '3'
        return glyph
    if pose.wings != 'spread' and distance < FOLDED_WING_BACK and elevation < FOLDED_WING_TOP:
        return _folded_wing_glyph(cell=cell, normal=normal, distance=distance, elevation=elevation)
    glyph = shade(ramp=FEATHER, normal_view=normal, shift=tweed_shift(x=x, y=y))
    if distance > SCAPULAR_ANGLE and SCAPULAR_BOTTOM <= elevation < SCAPULAR_TOP:
        glyph = 'b'  # the cream scapular band seen from behind
    return glyph


def draw_body(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """Torso: streaked cream belly, tan folded wings with a dark seam, brown back, scapular V."""
    center_x, center_y = center
    radius_x = BODY_RADII[0] + 0.3 * pose.breath
    radius_y = BODY_RADII[1] + 0.2 * pose.breath
    origin_x = round(center_x)
    for x, y, normal in ellipsoid_pixels(center=center, radius_x=radius_x, radius_y=radius_y):
        glyph = _body_glyph(cell=(x, y), normal=normal, yaw=yaw, pose=pose, origin_x=origin_x)
        canvas.paint(x=x, y=y, glyph=glyph)
    # a pointed hem of feathers along the bottom edge
    bottom = round(center_y + radius_y) - 1
    for column in range(round(center_x - radius_x) + 1, round(center_x + radius_x)):
        if (column - origin_x) % 2 == 0:
            canvas.paint(x=column, y=bottom + 1, glyph='2', only_empty=True)


# The bow tie shows when the chest faces the viewer at least this much
BOW_TIE_VISIBLE: Final = 0.18


def draw_bow_tie(canvas: Canvas, *, yaw: float, center: Point) -> None:
    """A burgundy bow tie with a Lucid-cyan knot under the head, narrower as the owl turns."""
    facing = direction_vector(azimuth_degrees=yaw, elevation_degrees=0)
    visible = facing[2]
    if visible < BOW_TIE_VISIBLE:
        return
    knot_x = round(center[0] + facing[0] * 4.3 - 0.5)
    knot_y = round(center[1] - 4.2)
    wing_reach = max(1, round(2.0 * visible))
    for side in (-1, 1):
        for step in range(1, wing_reach + 1):
            column = knot_x + side * step
            canvas.paint(x=column, y=knot_y, glyph='R' if side < 0 else 'r')
            if step == wing_reach:
                canvas.paint(x=column, y=knot_y - 1, glyph='R' if side < 0 else 'r')
                canvas.paint(x=column, y=knot_y + 1, glyph='r')
    canvas.paint(x=knot_x, y=knot_y, glyph='c')


class TuftBase(BaseModel):
    """Where a coil tuft is rooted: its screen offset from the head center and its depth."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    offset: float  # screen x offset of the base
    depth: float  # positive = toward the viewer


def _tuft_base(*, yaw: float, side: int) -> TuftBase:
    """Return where a tuft is rooted, staggered in profile so both coils show.

    Returns:
        The base.

    """
    radians = math.radians(yaw)
    lateral_x = math.cos(radians) * side
    lateral_z = -math.sin(radians) * side
    forward_x = math.sin(radians)
    offset = TUFT_BASE_OFFSET[0] * lateral_x + 1.0 * forward_x
    # in profile both tufts would overlap: stagger them so two coils show
    stagger = 1.4 * abs(math.sin(radians))
    offset += (
        -stagger * math.copysign(1.0, math.sin(radians) or 1.0) * (1.0 if lateral_z < 0 else -0.5)
    )
    return TuftBase(offset=offset, depth=lateral_z)


class Coil(BaseModel):
    """One copper coil tuft: where it starts, how long, its lean, bend and helix phase."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    base: Point
    length: float
    angle: float  # degrees from straight up (+ leans right on screen)
    curl: float  # degrees of bend per pixel
    phase: float  # 0..1 is one full turn of the helix
    dark: bool  # the far coil, a shade darker
    spark: float  # -1 none, else 0..1 position of a cyan spark along the coil
    side: int


# The coil is walked in steps this long; the helix turns once every COIL_TURN_LENGTH pixels with
# this radius
COIL_STEP: Final = 0.6
COIL_TURN_LENGTH: Final = 3.0
COIL_RADIUS: Final = 0.7
# Strand light: the front of the helix above the first, the middle above the second
COIL_FRONT: Final = 0.3
COIL_MIDDLE: Final = -0.35


def _coil_samples(*, coil: Coil) -> Iterator[tuple[int, Point, float, float]]:
    """Yield the points of a coil's helix, base to tip, as it bends.

    Yields:
        (step index, screen point, the coil's direction there in radians, how much the strand
        faces the viewer, -1..1).

    """
    x, y = coil.base
    theta = math.radians(coil.angle)
    steps = max(1, int(coil.length / COIL_STEP))
    for index in range(steps + 1):
        arc = index * COIL_STEP
        theta += math.radians(coil.curl) * COIL_STEP
        x += math.sin(theta) * COIL_STEP
        y -= math.cos(theta) * COIL_STEP
        helix = 2.0 * math.pi * (arc / COIL_TURN_LENGTH + coil.phase)
        offset = COIL_RADIUS * math.sin(helix)
        point = (x + math.cos(theta) * offset, y + math.sin(theta) * offset)
        yield index, point, theta, math.cos(helix)


def _coil_glyph(*, front: float, dark: bool, at_tip: bool) -> tuple[str, int]:
    """Return a coil strand's glyph and its light level (0 dark .. 2 light).

    Returns:
        (glyph, level).

    """
    level = 2 if front > COIL_FRONT else (1 if front > COIL_MIDDLE else 0)
    if dark:
        level = max(0, level - 1)
    glyph = COPPER[level]
    if at_tip:
        glyph = 'W' if not dark else 'Z'
    return glyph, level


def draw_coil(canvas: Canvas, *, coil: Coil) -> None:
    """A copper helix seen from the side: front strands light, back strands dark, a bright tip.

    The tip's pixel is recorded in ``canvas.tips`` (an emote draws a spark between the tips).
    """
    steps = max(1, int(coil.length / COIL_STEP))
    last = (round(coil.base[0]), round(coil.base[1]))
    spark_on = 0.0 <= coil.spark <= 1.0
    for index, point, theta, front in _coil_samples(coil=coil):
        glyph, level = _coil_glyph(front=front, dark=coil.dark, at_tip=index >= steps - 1)
        cell = (round(point[0]), round(point[1]))
        beside = (round(point[0] + math.cos(theta)), round(point[1] + math.sin(theta)))
        canvas.paint(x=cell[0], y=cell[1], glyph=glyph)
        canvas.paint(x=beside[0], y=beside[1], glyph=glyph if level else 'y')
        last = cell
        if spark_on and abs(index / steps - coil.spark) < 0.5 / steps:
            canvas.paint(x=cell[0], y=cell[1], glyph='C')
            canvas.paint(x=beside[0], y=beside[1], glyph='c')
    canvas.tips.append((last[0], last[1], coil.side))


# The tufts lean out this many degrees from the front; seen this sideways (|sin yaw|) they get an
# extra lean so the pair stays apart
TUFT_LEAN: Final = 9.0
TUFT_PROFILE_VIEW: Final = 0.7
TUFT_PROFILE_LEAN: Final = 4.0
# A tuft this far behind the head (depth below it) is the far, darker one, rooted a little lower
FAR_TUFT_DEPTH: Final = -0.3


def draw_tufts(canvas: Canvas, *, yaw: float, pose: Pose, head: Point) -> None:
    """The two coil tufts. Draw before the head so the head hides their roots."""
    bases = sorted(
        ((_tuft_base(yaw=yaw, side=side), side) for side in (-1, 1)),
        key=lambda item: item[0].depth,
    )
    radians = math.radians(yaw)
    for base, side in bases:
        delta = pose.tuft_angle_left if side < 0 else pose.tuft_angle_right
        angle = TUFT_LEAN * side * math.cos(radians) + delta + pose.tuft_sweep * -math.sin(radians)
        if abs(math.sin(radians)) > TUFT_PROFILE_VIEW:
            angle += (
                TUFT_PROFILE_LEAN
                * (1 if base.depth < 0 else -1)
                * -math.copysign(1.0, math.sin(radians))
            )
        far = base.depth < FAR_TUFT_DEPTH
        coil = Coil(
            base=(
                head[0] + base.offset - 0.5,
                head[1] + TUFT_BASE_OFFSET[1] + (0.6 if far else 0.0),
            ),
            length=pose.tuft_length_left if side < 0 else pose.tuft_length_right,
            angle=angle,
            curl=pose.tuft_curl_left if side < 0 else pose.tuft_curl_right,
            phase=pose.coil_phase + (0.3 if side > 0 else 0.0),
            dark=far,
            spark=pose.tuft_spark,
            side=side,
        )
        draw_coil(canvas, coil=coil)


# --------------------------------------------------------------------------------------
# Eyes: each eye is drawn per pixel from its position across the eye (-1..1 each way)
# --------------------------------------------------------------------------------------
# The eye styles drawn as a shape rather than an iris
SHAPE_EYE_STYLES: Final = frozenset({'arc_up', 'arc_down', 'heart', 'dot'})
# Shapes: a ^ arc and a closed-eye arc this thick, a heart, a dot this large (squared radius)
ARC_EYE_REACH: Final = 1.05
ARC_UP_THICKNESS: Final = 0.36
ARC_DOWN_THICKNESS: Final = 0.3
DOT_EYE_SIZE: Final = 0.2
# The wide eye is this much bigger; past this squared radius it shows white
WIDE_EYE_SCALE: Final = 1.25
WIDE_EYE_WHITE: Final = 0.55
WIDE_PUPIL_SIZE: Final = 0.1
PUPIL_SIZE: Final = 0.22
# Below this height the iris is the darker amber
# The heart's highlight: left of this across the eye, above this height
HEART_HIGHLIGHT_ACROSS: Final = -0.15
HEART_HIGHLIGHT_UPWARD: Final = 0.1
IRIS_DARK_FROM: Final = 0.2


def _heart_hit(*, across: float, upward: float) -> bool:
    """Return whether a point across the eye is inside a heart shape.

    Returns:
        Whether the point is inside.

    """
    x = across * 1.15
    y = upward * 1.1 + 0.15
    return (x * x + y * y - 1.0) ** 3 - x * x * y**3 <= 0.0


def _shape_eye_glyph(*, style: str, across: float, upward: float) -> str | None:
    """Glyph of a shape eye (^ arc, closed arc, heart, dot) at a point, or None outside it.

    Returns:
        The glyph, or None.

    """
    if style == 'arc_up':
        curve = 0.45 - 0.9 * abs(across)
        return (
            '1' if abs(across) < ARC_EYE_REACH and abs(upward - curve) < ARC_UP_THICKNESS else None
        )
    if style == 'arc_down':
        curve = -0.1 + 0.25 * across * across
        return (
            '1'
            if abs(across) < ARC_EYE_REACH and abs(upward - curve) < ARC_DOWN_THICKNESS
            else None
        )
    if style == 'heart':
        if _heart_hit(across=across, upward=upward):
            return (
                'M'
                if (across < HEART_HIGHLIGHT_ACROSS and upward > HEART_HIGHLIGHT_UPWARD)
                else 'L'
            )
        return None
    return 'S' if across * across + upward * upward < DOT_EYE_SIZE else None


def _iris_eye_glyph(
    *, style: str, across: float, upward: float, side: int, pose: Pose
) -> str | None:
    """Glyph of an open (or wide) eye at a point: lid, iris or pupil, or None outside it.

    Returns:
        The glyph, or None.

    """
    squared = across * across + upward * upward
    scale = WIDE_EYE_SCALE if style == 'wide' else 1.0
    if squared > scale * scale:
        return None
    toward_nose = -across * side
    cut = 1.0 - 2.0 * pose.eye_lid - pose.eye_tilt * toward_nose * 0.75
    if upward > cut:
        return '7'  # eyelid
    pupil_across = across - pose.look_x * 1.4
    pupil_upward = upward - pose.look_y * 1.4
    pupil = pupil_across * pupil_across + pupil_upward * pupil_upward
    if style == 'wide':
        if squared > WIDE_EYE_WHITE:
            return 'f'
        return 'S' if pupil < WIDE_PUPIL_SIZE else 'P'
    if pupil_across * pupil_across * 1.2 + pupil_upward * pupil_upward < PUPIL_SIZE:
        return 'S'
    return 'O' if upward > IRIS_DARK_FROM else 'P'


def eye_glyph(*, across: float, upward: float, side: int, style: str, pose: Pose) -> str | None:
    """Glyph for a point (across and upward, -1..1 across the eye), or None outside the eye.

    Returns:
        The glyph, or None.

    """
    if style in SHAPE_EYE_STYLES:
        return _shape_eye_glyph(style=style, across=across, upward=upward)
    return _iris_eye_glyph(style=style, across=across, upward=upward, side=side, pose=pose)


# Head markings by angle from the head's facing (degrees) and elevation
CROWN_STREAK_FROM: Final = 30.0
CROWN_STREAK_SPACING: Final = 3
FACE_HALF_ANGLE: Final = 80.0
# The nape collar seen from behind: past this angle, a cream band over a dark one
NAPE_ANGLE: Final = 105.0
NAPE_CREAM_BOTTOM: Final = -17.0
NAPE_CREAM_TOP: Final = -9.0
NAPE_DARK_BOTTOM: Final = -24.0
# The facial disc: an ellipse this wide and tall (degrees) centered this high, its outer part dark
DISC_HALF_WIDTH: Final = 70.0
DISC_HALF_HEIGHT: Final = 62.0
DISC_CENTER_ELEVATION: Final = 4.0
DISC_RIM: Final = 0.8
# The pale V between the eyes: this close to the middle, between these elevations
PALE_V_HALF_ANGLE: Final = 9.0
PALE_V_BOTTOM: Final = -2.0
PALE_V_TOP: Final = 34.0
# A dark patch around each eye out to this squared distance
EYE_PATCH_SIZE: Final = 1.5
# Eye pixels are looked up within this box (eye units)
EYE_BOX: Final = 1.3
# Brows: their reach across, thickness, and how far past the disc's edge they may go
BROW_REACH: Final = 1.25
BROW_THICKNESS: Final = 0.3
BROW_DISC_LIMIT: Final = 1.15
# Blush: a patch this far from the middle (degrees, give or take), between these elevations
BLUSH_ANGLE: Final = 50.0
BLUSH_HALF_WIDTH: Final = 12.0
BLUSH_BOTTOM: Final = -22.0
BLUSH_TOP: Final = -8.0


def _head_feather_glyph(
    *, cell: Cell, normal: Vector, origin_x: int, distance: float, elevation: float
) -> str:
    """Return the head's feather glyph: tweed, a streaked crown and the nape collar.

    Returns:
        The glyph.

    """
    x, y = cell
    glyph = shade(ramp=FEATHER, normal_view=normal, shift=tweed_shift(x=x - origin_x, y=y))
    if (
        elevation > CROWN_STREAK_FROM
        and (x - origin_x) % CROWN_STREAK_SPACING == 0
        and (y % 3) != 1
    ):
        glyph = '2'  # streaked crown
    if distance > NAPE_ANGLE and NAPE_CREAM_BOTTOM < elevation < NAPE_CREAM_TOP:
        glyph = 'b'  # cream nape collar
    elif distance > NAPE_ANGLE and NAPE_DARK_BOTTOM < elevation <= NAPE_CREAM_BOTTOM:
        glyph = '2'
    return glyph


class FacePoint(BaseModel):
    """A head pixel on the face: its normal, angle from the facing, elevation and disc distance."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    normal: Vector
    relative: float  # degrees from the head's facing (signed)
    elevation: float
    disc: float  # squared distance across the facial disc (1 at its edge)


def _disc_glyph(*, glyph: str, face: FacePoint) -> str:
    """Return the facial disc's glyph: tawny with a dark rim and a pale V between the eyes.

    Returns:
        The glyph.

    """
    if face.disc >= 1.0:
        return glyph
    disc_glyph = shade(ramp=DISC, normal_view=face.normal)
    if face.disc > DISC_RIM:
        return '2'  # dark rim of the disc
    if abs(face.relative) < PALE_V_HALF_ANGLE and PALE_V_BOTTOM < face.elevation < PALE_V_TOP:
        return 'e' if disc_glyph != '7' else 'b'  # pale V between the eyes
    return disc_glyph


def _eye_position(*, face: FacePoint, side: int) -> Point:
    """Return a face point's position across one eye (-1..1 each way at the eye's edge).

    Returns:
        (across, upward).

    """
    return (
        (face.relative - side * EYE_AZIMUTH) / EYE_HALF_WIDTH,
        (face.elevation - EYE_ELEVATION) / EYE_HALF_HEIGHT,
    )


def _eyes_and_brows_glyph(*, glyph: str, face: FacePoint, pose: Pose) -> str:
    """Return a face pixel's glyph with the eye patches, eyes and brows drawn over it.

    Returns:
        The glyph.

    """
    for side in (-1, 1):
        across, upward = _eye_position(face=face, side=side)
        style = pose.eye_left if side < 0 else pose.eye_right
        if (
            across * across + upward * upward < EYE_PATCH_SIZE
            and face.disc < 1.0
            and not style.startswith('arc')
        ):
            glyph = '2'  # dark patch around each eye
    for side in (-1, 1):
        across, upward = _eye_position(face=face, side=side)
        style = pose.eye_left if side < 0 else pose.eye_right
        result = (
            eye_glyph(across=across, upward=upward, side=side, style=style, pose=pose)
            if abs(across) < EYE_BOX and abs(upward) < EYE_BOX
            else None
        )
        if result is not None:
            glyph = result
        brow_raise = pose.brow_left if side < 0 else pose.brow_right
        toward_nose = -across * side
        brow_height = 1.45 + brow_raise * 0.65 - pose.brow_tilt * toward_nose * 0.6
        if (
            abs(across) < BROW_REACH
            and abs(upward - brow_height) < BROW_THICKNESS
            and face.disc < BROW_DISC_LIMIT
        ):
            glyph = '1'
    return glyph


def _face_glyph(*, glyph: str, face: FacePoint, pose: Pose) -> str:
    """Return a face pixel's glyph: disc, eyes, brows and blush.

    Returns:
        The glyph.

    """
    glyph = _disc_glyph(glyph=glyph, face=face)
    glyph = _eyes_and_brows_glyph(glyph=glyph, face=face, pose=pose)
    if (
        pose.blush
        and abs(abs(face.relative) - BLUSH_ANGLE) < BLUSH_HALF_WIDTH
        and BLUSH_BOTTOM < face.elevation < BLUSH_TOP
        and face.disc < 1.0
    ):
        glyph = 'l'
    return glyph


def draw_head(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """The head: tweed feathers, streaked crown, nape collar, facial disc, eyes, brows, beak."""
    head_yaw = yaw + pose.head_turn
    origin_x = round(center[0])
    for x, y, normal in ellipsoid_pixels(
        center=center, radius_x=HEAD_RADII[0], radius_y=HEAD_RADII[1]
    ):
        azimuth, elevation = angles_of(normal_view=normal)
        relative = angle_difference(angle=azimuth, reference=head_yaw)
        distance = abs(relative)
        glyph = _head_feather_glyph(
            cell=(x, y), normal=normal, origin_x=origin_x, distance=distance, elevation=elevation
        )
        if distance < FACE_HALF_ANGLE:
            face = FacePoint(
                normal=normal,
                relative=relative,
                elevation=elevation,
                disc=(relative / DISC_HALF_WIDTH) ** 2
                + ((elevation - DISC_CENTER_ELEVATION) / DISC_HALF_HEIGHT) ** 2,
            )
            glyph = _face_glyph(glyph=glyph, face=face, pose=pose)
        canvas.paint(x=x, y=y, glyph=glyph)
    draw_beak(canvas, head_yaw=head_yaw, pose=pose, center=center)


# The beak hides when the head faces this far away (cos head yaw below it); seen this sideways it
# is a profile wedge; turned this far it shifts a pixel
BEAK_HIDDEN: Final = -0.2
BEAK_PROFILE: Final = 0.6
BEAK_SHIFT: Final = 0.2


def draw_beak(canvas: Canvas, *, head_yaw: float, pose: Pose, center: Point) -> None:
    """A pale two-pixel beak, a wedge in profile; open, it shows a dark gape."""
    point = direction_vector(azimuth_degrees=head_yaw, elevation_degrees=-10.0)
    screen_x, screen_y, _ = project(
        point=point, center=center, radius_x=HEAD_RADII[0] * 1.1, radius_y=HEAD_RADII[1] * 1.1
    )
    if math.cos(math.radians(head_yaw)) < BEAK_HIDDEN:
        return
    beak_x, beak_y = to_cell(x=screen_x, y=screen_y)
    sideways = math.sin(math.radians(head_yaw))
    if abs(sideways) > BEAK_PROFILE:
        direction = 1 if sideways > 0 else -1
        canvas.paint(x=beak_x, y=beak_y, glyph='B')
        canvas.paint(x=beak_x + direction, y=beak_y, glyph='B')
        canvas.paint(x=beak_x + direction, y=beak_y + 1, glyph='t')
        canvas.paint(x=beak_x, y=beak_y + 1, glyph='B' if pose.beak_open == 0 else 'S')
        if pose.beak_open:
            canvas.paint(x=beak_x + direction, y=beak_y + 2, glyph='t')
        return
    shift = 1 if sideways > BEAK_SHIFT else 0
    canvas.paint(x=beak_x, y=beak_y, glyph='B')
    canvas.paint(x=beak_x + 1, y=beak_y, glyph='B')
    if pose.beak_open:
        canvas.paint(x=beak_x + shift, y=beak_y + 1, glyph='S')
        canvas.paint(x=beak_x + 1, y=beak_y + 1, glyph='S')
        canvas.paint(x=beak_x + shift, y=beak_y + 2, glyph='t')
        canvas.paint(x=beak_x + 1, y=beak_y + 2, glyph='t')
    else:
        canvas.paint(x=beak_x + shift, y=beak_y + 1, glyph='t')


# Facing these directions the monocle is on the screen-left eye (the near one)
MONOCLE_LEFT_DIRECTIONS: Final = frozenset({'se', 'e'})
# The monocle shows when its eye faces the viewer this much; its chain from the second
MONOCLE_VISIBLE: Final = 0.25
MONOCLE_CHAIN_VISIBLE: Final = 0.45
# The ring's inner and outer radius (pixels), squeezed sideways no narrower than this
MONOCLE_INNER: Final = 1.9
MONOCLE_OUTER: Final = 2.9
MONOCLE_MINIMUM_SQUEEZE: Final = 0.6
MONOCLE_REACH: Final = 4
# Ring light: the upper-left part (offset sum below the first) is bright, the lower right dark
MONOCLE_BRIGHT_SIDE: Final = -2
MONOCLE_DARK_SIDE: Final = 2
# The resting glint sits this far round the ring (half turns)
MONOCLE_RESTING_GLINT: Final = -0.75
# Glyphs the lens glint may light inside the ring
GLINT_LIGHTS: Final = frozenset('HihS')
MONOCLE_CHAIN_LINKS: Final = 6


def monocle_side(direction: str) -> int:
    """The eye that wears the monocle: screen right facing the viewer, else the near eye.

    Returns:
        -1 for the screen-left eye, 1 for the screen-right one.

    """
    return -1 if direction in MONOCLE_LEFT_DIRECTIONS else 1


type RingCell = tuple[int, int, int, int]  # (x, y, offset x, offset y from the ring center)


def _monocle_ring(*, eye: Point, squeeze: float) -> list[RingCell]:
    """Return the monocle ring's pixels around the eye, squeezed sideways as the head turns.

    Returns:
        Each pixel with its offset from the ring center.

    """
    ring_cells: list[RingCell] = []
    for offset_y in range(-MONOCLE_REACH, MONOCLE_REACH + 1):
        for offset_x in range(-MONOCLE_REACH, MONOCLE_REACH + 1):
            sample_x = (offset_x + 0.5) / squeeze
            distance = math.hypot(sample_x, offset_y)
            if MONOCLE_INNER <= distance <= MONOCLE_OUTER:
                ring_cells.append((
                    round(eye[0] - 0.5) + offset_x,
                    round(eye[1] - 0.5) + offset_y,
                    offset_x,
                    offset_y,
                ))
    return ring_cells


def _draw_glint(canvas: Canvas, *, ring_cells: list[RingCell], glint: float) -> None:
    """The cyan lens glint rides the ring (``glint`` 0..1 round it, -1 at rest)."""
    glint_angle = (MONOCLE_RESTING_GLINT if glint < 0 else glint * 2.0 - 1.0) * math.pi
    target = math.degrees(glint_angle) - 90.0

    def distance_from_glint(cell: RingCell) -> float:
        return abs(
            angle_difference(angle=math.degrees(math.atan2(cell[3], cell[2])), reference=target)
        )

    best = min(ring_cells, key=distance_from_glint, default=None)
    if best is None:
        return
    canvas.paint(x=best[0], y=best[1], glyph='C')
    inward_x = best[0] - (1 if best[2] > 0 else -1 if best[2] < 0 else 0)
    if canvas.get(x=inward_x, y=best[1]) in GLINT_LIGHTS:
        canvas.paint(x=inward_x, y=best[1], glyph='c')


def draw_monocle(canvas: Canvas, *, direction: str, yaw: float, pose: Pose, center: Point) -> None:
    """The brass monocle over one eye, its glint, and a dotted chain down the cheek."""
    if not pose.monocle:
        return
    head_yaw = yaw + pose.head_turn
    side = monocle_side(direction)
    point = direction_vector(
        azimuth_degrees=head_yaw + side * EYE_AZIMUTH, elevation_degrees=EYE_ELEVATION
    )
    screen_x, screen_y, depth = project(
        point=point, center=center, radius_x=HEAD_RADII[0], radius_y=HEAD_RADII[1]
    )
    if depth < MONOCLE_VISIBLE:
        return
    eye = (screen_x + pose.monocle_offset_x, screen_y + pose.monocle_offset_y)
    ring_cells = _monocle_ring(eye=eye, squeeze=max(MONOCLE_MINIMUM_SQUEEZE, depth))
    for pixel_x, pixel_y, offset_x, offset_y in ring_cells:
        glyph = 'H'
        if offset_x + offset_y < MONOCLE_BRIGHT_SIDE:
            glyph = 'i'
        elif offset_x + offset_y > MONOCLE_DARK_SIDE:
            glyph = 'h'
        canvas.paint(x=pixel_x, y=pixel_y, glyph=glyph)
    _draw_glint(canvas, ring_cells=ring_cells, glint=pose.monocle_glint)
    # chain: dotted brass swinging down the cheek toward the shoulder
    if depth > MONOCLE_CHAIN_VISIBLE:
        start_x = round(eye[0] - 0.5) + (2 if side > 0 else -2)
        start_y = round(eye[1] - 0.5) + 3
        for step in range(MONOCLE_CHAIN_LINKS):
            if step % 2 == 0:
                canvas.paint(x=start_x + round(step * 0.35 * side), y=start_y + step, glyph='H')


# --------------------------------------------------------------------------------------
# Wings
# --------------------------------------------------------------------------------------
# Wing glyph bands across the chord (from the leading edge), a dark bar across the flight
# feathers past PRIMARIES_FROM of the span, and the feather tips' band
WING_LEADING_BAND: Final = 0.12
WING_MIDDLE_BAND: Final = 0.45
WING_TRAILING_BAND: Final = 0.78
WING_BAR_START: Final = 0.50
WING_BAR_END: Final = 0.62
PRIMARIES_FROM: Final = 0.25
WING_TIP_DEPTH: Final = 0.12
WING_TIP_FROM: Final = 0.5
WING_FEATHERS: Final = 5
# Spread wing: the sawtooth edge ends at this fraction of the span; past it the edge is flat
SPREAD_WING_SAWTOOTH_END: Final = 0.96
SIDE_WING_SAWTOOTH_END: Final = 0.95
# A wing this far toward the viewer (or less) sits behind the body
WING_IN_FRONT_DEPTH: Final = 0.3
# A view this sideways (|sin yaw|) or more draws the wings in the screen plane (``_side_wing``)
SIDE_VIEW: Final = 0.5
# Seen this nearly head-on (|sin yaw| below it), both side wings count as near
HEAD_ON_VIEW: Final = 0.3
# The far side wing has no light leading edge
FAR_WING_LIGHT: Final = frozenset('Nn')


def _wing_glyph(*, span_fraction: float, chord_fraction: float, edge: float, near: bool) -> str:
    """Return a wing's glyph across its chord: bands, a dark bar, cream tips.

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
    if WING_BAR_START < chord_fraction < WING_BAR_END and span_fraction > PRIMARIES_FROM:
        glyph = 'k'  # a dark bar across the flight feathers
    if chord_fraction > edge - WING_TIP_DEPTH and chord_fraction > WING_TIP_FROM:
        glyph = 'e' if near else 'a'  # cream feather tips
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
) -> Iterator[tuple[Vector, float, float, float]]:
    """Yield the points of a spread wing's sheet, up to its sawtooth trailing edge.

    Yields:
        (point in unit-sphere space, fraction along the span, fraction across the chord, the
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
                yield point, span_fraction, chord_fraction, edge


def _spread_wing(canvas: Canvas, *, yaw: float, pose: Pose, side: int, center: Point) -> None:
    """A spread wing in 3D: a sheet from the shoulder to the tip with a sawtooth trailing edge."""
    for world, span_fraction, chord_fraction, edge in _spread_wing_samples(
        yaw=yaw, pose=pose, side=side
    ):
        view_x, view_y, _ = world_to_view(vector=world)
        # feathers hang in screen space so an edge-on wing keeps a width
        view_y -= chord_fraction * pose.wing_chord * 0.62
        cell = to_cell(x=center[0] + view_x, y=center[1] - view_y)
        glyph = _wing_glyph(
            span_fraction=span_fraction, chord_fraction=chord_fraction, edge=edge, near=True
        )
        canvas.paint(x=cell[0], y=cell[1], glyph=glyph)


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


def _side_wing_samples(*, wing: SideWing) -> Iterator[tuple[Point, float, float, float]]:
    """Yield the screen points of a side-view wing, up to its sawtooth trailing edge.

    Yields:
        (screen point, fraction along the span, fraction across the chord, the edge's fraction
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
            yield (x, y), span_fraction, chord_fraction, edge


def _side_wing(canvas: Canvas, *, yaw: float, pose: Pose, side: int, center: Point) -> None:
    """A wing seen from the side: it pivots at the shoulder in the screen plane, like a lever."""
    wing = _side_wing_shape(yaw=yaw, pose=pose, side=side, center=center)
    for point, span_fraction, chord_fraction, edge in _side_wing_samples(wing=wing):
        glyph = _wing_glyph(
            span_fraction=span_fraction, chord_fraction=chord_fraction, edge=edge, near=wing.near
        )
        if not wing.near and glyph in FAR_WING_LIGHT:
            glyph = 'K'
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


# --------------------------------------------------------------------------------------
# Whole owl
# --------------------------------------------------------------------------------------
# Facing this far away from the viewer (cos yaw below it), the tail and feet go over the body
FACING_AWAY: Final = -0.2


def draw_owl(direction: str, pose: Pose | None = None, *, finalize: bool = True) -> Canvas:
    """Draw the whole owl facing `direction`.

    finalize=False skips outline and shadow so a module can add props first; then call
    finalize_canvas(canvas, pose).

    Returns:
        The canvas.

    """
    pose = pose or Pose()
    yaw = YAW[direction]
    canvas = Canvas()
    body = (
        BODY_CENTER[0] + pose.body_offset_x,
        BODY_CENTER[1] + pose.body_offset_y + 0.5 * pose.bow,
    )
    head = (
        HEAD_CENTER[0] + pose.body_offset_x + pose.head_offset_x,
        HEAD_CENTER[1] + pose.body_offset_y + pose.head_offset_y + 3.0 * pose.bow,
    )
    away = math.cos(math.radians(yaw)) < FACING_AWAY
    stance = Stance(center_x=body[0], bottom=round(body[1] + BODY_RADII[1]) - 1, away=away)
    draw_wings(canvas, yaw=yaw, pose=pose, center=body, in_front=False)
    if not away:
        draw_tail(canvas, yaw=yaw, pose=pose, center=body)
        if pose.feet:
            draw_feet(canvas, yaw=yaw, pose=pose, stance=stance)
    draw_body(canvas, yaw=yaw, pose=pose, center=body)
    if away:
        draw_tail(canvas, yaw=yaw, pose=pose, center=body)
        if pose.feet:
            draw_feet(canvas, yaw=yaw, pose=pose, stance=stance)
    draw_bow_tie(canvas, yaw=yaw, center=body)
    draw_tufts(canvas, yaw=yaw, pose=pose, head=head)
    draw_head(canvas, yaw=yaw, pose=pose, center=head)
    draw_monocle(canvas, direction=direction, yaw=yaw, pose=pose, center=head)
    draw_wings(canvas, yaw=yaw, pose=pose, center=body, in_front=True)
    if finalize:
        finalize_canvas(canvas, pose)
    return canvas


def finalize_canvas(canvas: Canvas, pose: Pose | None = None) -> None:
    """Outline and ground shadow. Call once, after any props that need an outline."""
    pose = pose or Pose()
    canvas.outline()
    draw_shadow(canvas, center_x=SHADOW_CENTER_X + pose.shadow_offset_x, scale=pose.shadow)


def owl_rows(direction: str, pose: Pose | None = None) -> list[str]:
    """Convenience: the finished frame as 32 strings.

    Returns:
        The rows.

    """
    return draw_owl(direction, pose).rows()
