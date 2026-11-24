"""Joule: palette and drawing API for the 32x32 glyph-grid barn owl.

Design: a slim, long-legged barn owl, elegant and a little vain. The heart-shaped facial disc is
a faceted emerald crystal in a gold setting, the back is gold-flecked tawny, the front is white,
three small emerald crystals crown the head (tipped with Lucid cyan) and a cyan gem hangs on the
chest like a brooch.

Everything is a function of a yaw angle. Body and head are shaded ellipsoids lit from the upper
left; every marking (disc, eyes, beak, belly line, wing seam) is placed on the sphere by angle, so
the eight directions come from one code path and cannot drift apart. Wings and tail are sampled
surfaces in 3D, projected with the camera pitch. West directions are not mirrors: they are
rendered from the same model, and the only markings are left-right symmetric.

The pipeline shape (owl / idle / locomotion / emotes_a / emotes_b / build, a Pose model, a
Canvas with outline) follows the earlier owls in this folder's parent; the drawing is Joule's own.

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
    from collections.abc import Callable, Iterator, Mapping

# Facing angle in degrees. 0 faces the viewer; +90 faces screen right (east); 180 faces away.
YAW: Final = {name: index * 45.0 for index, name in enumerate(DIRECTIONS)}
KEY: Final = '@'
OUTLINE: Final = 'o'

PALETTE: Final[Mapping[str, tuple[int, int, int, int]]] = MappingProxyType({
    '@': (255, 0, 255, 255),  # transparency key
    'o': (34, 22, 28, 255),  # outline, warm near-black
    # emerald crystal ramp (facial disc, crown crystals)
    '1': (5, 36, 32, 255),
    '2': (8, 78, 60, 255),
    '3': (14, 124, 88, 255),
    '4': (44, 182, 124, 255),
    '5': (132, 238, 180, 255),
    '6': (226, 255, 240, 255),  # crystal sparkle
    # gold for the setting, flecks and sparkles
    'k': (88, 56, 10, 255),
    'K': (146, 100, 18, 255),
    'l': (210, 158, 38, 255),
    'L': (250, 206, 88, 255),
    'm': (255, 238, 168, 255),
    # tawny back, wings, tail
    't': (70, 42, 24, 255),
    'T': (116, 72, 34, 255),
    'u': (166, 108, 50, 255),
    'U': (208, 152, 82, 255),
    'v': (236, 194, 128, 255),
    # white front
    'w': (140, 128, 140, 255),
    'W': (184, 174, 176, 255),
    'x': (222, 214, 204, 255),
    'X': (244, 238, 228, 255),
    'y': (255, 252, 246, 255),
    # Lucid cyan
    'c': (79, 227, 255, 255),
    'C': (214, 252, 255, 255),
    'd': (24, 110, 140, 255),
    # eye
    'e': (12, 8, 18, 255),
    # beak and legs
    'p': (238, 224, 186, 255),
    'P': (176, 156, 118, 255),
    'q': (206, 160, 130, 255),
    'Q': (140, 98, 80, 255),
    # ground shadow
    'z': (0, 0, 0, 90),
    'Z': (0, 0, 0, 44),
    # emote colors
    'r': (255, 92, 124, 255),  # heart rose
    'R': (255, 160, 184, 255),
    's': (176, 36, 80, 255),
    'n': (104, 186, 255, 255),  # tear
    'N': (210, 238, 255, 255),
    'a': (236, 56, 44, 255),  # anger red
    'A': (150, 22, 22, 255),
    'b': (160, 120, 236, 255),  # confusion violet
    'B': (98, 70, 170, 255),
    'f': (255, 224, 80, 255),  # idea bulb
    'F': (255, 250, 196, 255),
})

SOFT_GLYPHS: Final = frozenset('zZ')
EMERALD: Final = '12345'
GOLD: Final = 'kKlLm'
TAWNY: Final = 'tTuUv'
WHITE: Final = 'wWxXy'
RAMP_LENGTH: Final = 5

type Cell = tuple[int, int]
type Point = tuple[float, float]
type Vector = tuple[float, float, float]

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
DIFFUSE: Final = 0.85

NEIGHBOR_STEPS: Final[tuple[Cell, ...]] = ((1, 0), (-1, 0), (0, 1), (0, -1))
# In a bitmap stamped onto the canvas, this glyph leaves the canvas as it is
CLEAR: Final = '.'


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
# Geometry
# --------------------------------------------------------------------------------------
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


def dot(first: Vector, second: Vector) -> float:
    """Return the dot product of two vectors.

    Returns:
        The dot product.

    """
    return sum(
        first_component * second_component
        for first_component, second_component in zip(first, second, strict=True)
    )


def wrap(angle: float) -> float:
    """Return an angle in degrees wrapped to -180..180.

    Returns:
        The wrapped angle.

    """
    return (angle + 180.0) % 360.0 - 180.0


def lerp(first: float, second: float, amount: float) -> float:
    """Return the value ``amount`` of the way from ``first`` to ``second``.

    Returns:
        The value.

    """
    return first + (second - first) * amount


# FNV-1a: a stable hash, so the texture's speckles stay put from frame to frame
FNV_OFFSET: Final = 2166136261
FNV_PRIME: Final = 16777619
WORD_MASK: Final = 0xFFFFFFFF


def hash_cell(*values: int) -> int:
    """Return a stable 32-bit hash of some integers (FNV-1a).

    Returns:
        The hash.

    """
    result = FNV_OFFSET
    for value in values:
        result = ((result ^ (value & WORD_MASK)) * FNV_PRIME) & WORD_MASK
    return result


def shade_index(*, normal_view: Vector, count: int = RAMP_LENGTH, shift: int = 0) -> int:
    """Return the ramp index for a surface's view-space normal, lit by ``LIGHT``.

    Returns:
        The index, 0..count-1.

    """
    lambert = max(0.0, dot(normal_view, LIGHT))
    return min(count - 1, max(0, int((AMBIENT + DIFFUSE * lambert) * count) + shift))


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


def project_point(*, point: Vector, center: Point) -> Vector:
    """World offset in pixels from a part center to screen (x, y) plus depth.

    Returns:
        (screen x, screen y, depth toward the viewer).

    """
    view_x, view_y, view_z = world_to_view(vector=point)
    return center[0] + view_x, center[1] - view_y, view_z


def heart_value(*, x: float, y: float) -> float:
    """The heart curve: at or below zero inside the heart.

    Returns:
        The curve's value at (x, y).

    """
    return (x * x + y * y - 1.0) ** 3 - x * x * y**3


# --------------------------------------------------------------------------------------
# Pose
# --------------------------------------------------------------------------------------
class Pose(BaseModel):
    """Everything a frame may vary. All defaults give the neutral standing owl."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    body_offset_x: int = 0
    body_offset_y: int = 0
    breath: float = 0.0
    head_offset_x: int = 0
    head_offset_y: int = 0
    head_turn: float = 0.0  # degrees the head turns away from the body yaw
    head_pitch: float = 0.0  # degrees the face looks up (+) or down (-)
    eye_left: str = 'open'
    eye_right: str = 'open'
    eye_lid: float = 0.0  # 0 open .. 1 closed (for the 'open' style)
    eye_look_azimuth: float = 0.0
    eye_look_elevation: float = 0.0
    beak_open: int = 0
    wings: str = 'folded'  # 'folded' or 'spread'
    wing_angle: float = 20.0
    wing_span: float = 9.0
    wing_chord: float = 7.5
    wing_sweep: float = 1.5
    left_foot_lift: int = 0
    right_foot_lift: int = 0
    left_foot_step: float = 0.0
    right_foot_step: float = 0.0
    feet: bool = True
    shadow: float = 1.0
    shadow_offset_x: int = 0
    shard_lift: float = 0.0  # pixels added to the crown crystals' height
    shard_sway: float = 0.0  # pixels the crystal tips lean to screen right
    shard_glow: tuple[float, float, float] = (0.0, 0.0, 0.0)  # left, middle, right tip glow 0..1
    tail_lift: float = 0.0  # degrees the tail rises
    tail_fan: float = 1.0
    tail_sway: float = 0.0  # pixels the tail tip swings sideways
    gem_glow: float = 0.0  # chest brooch brightness bump 0..1
    scan: float = -1.0  # a bright band sweeps the facial disc: 0..1 position, -1 off
    glint: int = -1  # flash one facet of the disc (index into the facet cells)


# --------------------------------------------------------------------------------------
# Parts
# --------------------------------------------------------------------------------------
BODY_CENTER: Final = (16.0, 17.2)
BODY_RADII: Final = (5.2, 5.5)
HEAD_CENTER: Final = (16.0, 10.4)
HEAD_RADII: Final = (6.9, 5.3)
GROUND_Y: Final = 29

EYE_AZIMUTH: Final = 22.0
EYE_ELEVATION: Final = 3.0
EYE_HALF_AZIMUTH: Final = 12.0
EYE_HALF_ELEVATION: Final = 15.0
HEART_HALF_AZIMUTH: Final = 55.0  # the heart's widest half-width is 1.14 of this
HEART_CENTER_ELEVATION: Final = 3.0
HEART_SCALE_ELEVATION: Final = 41.0
FACET_AZIMUTH: Final = 17.0
FACET_ELEVATION: Final = 14.0

# Shadow strengths at or below this draw nothing; the shadow sits on these two rows
SHADOW_THRESHOLD: Final = 0.05
SHADOW_ROW: Final = 30
SHADOW_EDGE_ROW: Final = 31


def draw_shadow(canvas: Canvas, *, pose: Pose, center_x: float) -> None:
    """A two-row ground shadow: a dark core in a lighter band, narrower below."""
    scale = pose.shadow
    if scale <= SHADOW_THRESHOLD:
        return
    half_wide = max(1, round(5.0 * scale))
    half_narrow = max(1, round(3.0 * scale))
    middle = round(center_x)
    for x in range(middle - half_wide, middle + half_wide + 1):
        canvas.paint(
            x=x + pose.shadow_offset_x,
            y=SHADOW_ROW,
            glyph='z' if abs(x - middle) <= half_narrow else 'Z',
        )
    for x in range(middle - half_narrow, middle + half_narrow + 1):
        canvas.paint(x=x + pose.shadow_offset_x, y=SHADOW_EDGE_ROW, glyph='Z')


# Toes fan out toward the viewer when the view is less sideways than this
TOES_FAN_VIEW: Final = 0.8


def draw_legs(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """Feathered white trousers, thin pale legs and three-toed feet."""
    center_x, center_y = center
    yaw_radians = math.radians(yaw)
    facing = (math.sin(yaw_radians), 0.0, math.cos(yaw_radians))
    lateral = (math.cos(yaw_radians), 0.0, -math.sin(yaw_radians))
    for side, lift, step in (
        (-1, pose.left_foot_lift, pose.left_foot_step),
        (1, pose.right_foot_lift, pose.right_foot_step),
    ):
        thigh_x = center_x + side * 2.3 * lateral[0] + step * 0.25 * facing[0]
        for x, y, normal in ellipsoid_pixels(
            center=(thigh_x, center_y + 4.6 - lift * 0.4), radius_x=2.3, radius_y=2.5
        ):
            canvas.paint(x=x, y=y, glyph=WHITE[shade_index(normal_view=normal)])
        ankle_x = round(center_x + side * 2.2 * lateral[0] + step * facing[0])
        ankle_y = GROUND_Y - lift - round(step * facing[2] * 0.34)
        top_y = round(center_y + 6.4 - lift * 0.4)
        for y in range(top_y, ankle_y + 1):
            column = round(lerp(thigh_x, ankle_x, (y - top_y) / max(1, ankle_y - top_y)))
            canvas.paint(x=column, y=y, glyph='q')
        tip_x = ankle_x + round(2.4 * facing[0])
        tip_y = ankle_y + round(0.34 * 2.4 * facing[2])
        tip_y = min(tip_y, ankle_y + 1)
        canvas.line(start=(ankle_x, ankle_y), end=(tip_x, tip_y), glyph='Q')
        if abs(facing[0]) < TOES_FAN_VIEW:  # toes fan out toward the viewer
            canvas.paint(x=ankle_x - 1, y=ankle_y, glyph='Q')
            canvas.paint(x=ankle_x + 1, y=ankle_y, glyph='Q')
        else:
            canvas.paint(x=ankle_x - round(math.copysign(1, facing[0])), y=ankle_y, glyph='Q')


# The tail is sampled this finely; it rounds off past TAIL_ROUND_FROM of its length
TAIL_STEPS_ALONG: Final = 22
TAIL_STEPS_ACROSS: Final = 14
TAIL_ROUND_FROM: Final = 0.7
# Dark bars across the tail between these fractions of its length, a pale tip past the last
TAIL_BARS: Final = ((0.42, 0.52), (0.68, 0.77))
TAIL_TIP_FROM: Final = 0.9
TAIL_BAR_CORE: Final = 0.3
# Gold flecks: one sample in TAIL_FLECK_PERIOD
TAIL_FLECK_PERIOD: Final = 11
# Seen this sideways (|sin yaw|) the tail gets a second, darker row
TAIL_EDGE_ON_VIEW: Final = 0.5


def _tail_glyph(*, fraction: float, offset: float, width: float, sample: Cell) -> str:
    """Return the tail's glyph: tawny shading across it, dark bars, a pale tip, gold flecks.

    Returns:
        The glyph.

    """
    across, along = sample
    glyph = TAWNY[3 - min(2, int(abs(offset) / width * 4.5))]
    if any(start < fraction < end for start, end in TAIL_BARS):
        glyph = 'T' if abs(offset) < width * TAIL_BAR_CORE else 't'
    elif fraction > TAIL_TIP_FROM:
        glyph = 'v'
    elif (across * 5 + along * 3) % TAIL_FLECK_PERIOD == 0:
        glyph = 'L'
    return glyph


def _tail_ends(*, yaw: float, pose: Pose) -> tuple[Vector, Vector]:
    """Return the tail's root and tip (world offsets from the body center, y up).

    Returns:
        (root, tip).

    """
    yaw_radians = math.radians(yaw)
    back = (-math.sin(yaw_radians), 0.0, -math.cos(yaw_radians))
    droop = math.radians(46.0 - pose.tail_lift)
    length = (7.0 if pose.wings == 'folded' else 6.0) * (
        0.5 + 0.5 * (1.0 - max(0.0, math.cos(yaw_radians)))
    )
    root = (back[0] * 2.6, -3.6, back[2] * 2.6)
    tip = (
        root[0] + back[0] * length * math.cos(droop),
        root[1] - math.sin(droop) * length,
        root[2] + back[2] * length * math.cos(droop),
    )
    return root, tip


def _tail_samples(*, yaw: float, pose: Pose) -> Iterator[tuple[Vector, float, str]]:
    """Yield the tail's points with their sideways sway and glyph, root to rounded tip.

    Yields:
        (world offset from the body center, screen sway, glyph).

    """
    yaw_radians = math.radians(yaw)
    lateral = (math.cos(yaw_radians), 0.0, -math.sin(yaw_radians))
    root, tip = _tail_ends(yaw=yaw, pose=pose)
    for along in range(TAIL_STEPS_ALONG + 1):
        fraction = along / TAIL_STEPS_ALONG
        width = lerp(2.8, 5.6, min(1.0, fraction * 1.3)) * pose.tail_fan
        middle = (
            lerp(root[0], tip[0], fraction),
            lerp(root[1], tip[1], fraction),
            lerp(root[2], tip[2], fraction),
        )
        sway = pose.tail_sway * fraction * fraction
        for across in range(TAIL_STEPS_ACROSS + 1):
            offset = (across / TAIL_STEPS_ACROSS - 0.5) * width
            if (
                fraction > TAIL_ROUND_FROM
                and ((across / TAIL_STEPS_ACROSS - 0.5) * 2.0) ** 2
                > 1.0 - ((fraction - TAIL_ROUND_FROM) / 0.3) ** 2 * 0.9
            ):
                continue
            point = (middle[0] + lateral[0] * offset, middle[1], middle[2] + lateral[2] * offset)
            glyph = _tail_glyph(
                fraction=fraction, offset=offset, width=width, sample=(across, along)
            )
            yield point, sway, glyph


def draw_tail(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """A fanned, barred tawny tail with a pale tip, trailing away from the facing direction."""
    edge_on = abs(math.sin(math.radians(yaw))) > TAIL_EDGE_ON_VIEW
    for point, sway, glyph in _tail_samples(yaw=yaw, pose=pose):
        screen_x, screen_y, _ = project_point(point=point, center=(center[0] + sway, center[1]))
        canvas.paint(x=round(screen_x), y=round(screen_y), glyph=glyph)
        if edge_on:  # seen edge-on the tail still has some thickness
            canvas.paint(
                x=round(screen_x),
                y=round(screen_y) + 1,
                glyph=TAWNY[max(0, TAWNY.index(glyph) - 1)] if glyph in TAWNY else 'K',
                only_empty=True,
            )


def _surface_normal(*, yaw: float, pixel_normal: Vector) -> tuple[float, float, float]:
    """(relative azimuth, elevation, facing dot) of a pixel's surface for a part facing yaw.

    Returns:
        (relative azimuth, elevation, how much it faces the part's front).

    """
    world = view_to_world(vector=pixel_normal)
    azimuth = math.degrees(math.atan2(world[0], world[2]))
    elevation = math.degrees(math.asin(max(-1.0, min(1.0, world[1]))))
    relative = wrap(azimuth - yaw)
    front = math.cos(math.radians(relative)) * math.cos(math.radians(elevation))
    return relative, elevation, front


# Tawny feathers: the underlap line is the first part of each row, a gold fleck may show late
UNDERLAP: Final = 0.3
FLECK_FROM: Final = 0.6
FLECK_PERIOD: Final = 4
FEATHER_COLUMN_WIDTH: Final = 20.0


def tawny_feather(
    *, relative: float, elevation: float, index: int, rows_per_half: float = 15.0, seed: int = 0
) -> str:
    """Scalloped tawny feathers: a darker underlap line and gold flecks, anchored to the sphere.

    Returns:
        The glyph.

    """
    scaled = (elevation + 90.0) / rows_per_half
    row = math.floor(scaled)
    fraction = scaled % 1.0
    column = math.floor((relative + (row % 2) * 10.0) / FEATHER_COLUMN_WIDTH)
    if fraction < UNDERLAP:
        return TAWNY[max(0, index - 1)]
    if fraction > FLECK_FROM and hash_cell(row, column, seed) % FLECK_PERIOD == 0:
        return GOLD[min(3, 1 + index // 2)]
    return TAWNY[index]


# The white front faces the viewer more than this; tawny speckles show past the second
WHITE_FRONT: Final = 0.32
SPECKLED_FRONT: Final = 0.5
SPECKLE_PERIOD: Final = 6
LIGHT_WHITES: Final = frozenset('xXy')
# The wing seam faces the viewer more than this, below this elevation
WING_SEAM_FRONT: Final = 0.22
WING_SEAM_TOP: Final = 38
# Gold coverts across the shoulders: this close to the back, between these elevations
COVERTS_HALF_ANGLE: Final = 62.0
COVERTS_BOTTOM: Final = 16.0
COVERTS_TOP: Final = 36.0
# The spine seam this close to the back, below this elevation; the crossing wing tips beside it
SPINE_HALF_ANGLE: Final = 4.5
SPINE_TOP: Final = 45.0
WING_TIPS_HALF_ANGLE: Final = 11.0
WING_TIPS_TOP: Final = -18.0


def _back_glyph(*, relative: float, elevation: float, normal: Vector) -> str:
    """Return the body's back glyph: tawny feathers, gold coverts, the spine and wing-tip seams.

    Returns:
        The glyph.

    """
    glyph = tawny_feather(
        relative=relative, elevation=elevation, index=shade_index(normal_view=normal), seed=9
    )
    deviation = abs(wrap(relative - 180.0))
    if deviation < COVERTS_HALF_ANGLE and COVERTS_BOTTOM < elevation < COVERTS_TOP:
        # gold wing coverts across the shoulders
        glyph = 'L' if (round(relative / 10.0) + round(elevation / 8.0)) % 2 == 0 else 'l'
    if deviation < SPINE_HALF_ANGLE and elevation < SPINE_TOP:
        glyph = 't'  # the spine seam between the folded wings
    elif SPINE_HALF_ANGLE <= deviation < WING_TIPS_HALF_ANGLE and elevation < WING_TIPS_TOP:
        glyph = 't'  # the two folded wing tips crossing toward the tail
    return glyph


def _body_glyph(*, relative: float, elevation: float, front: float, normal: Vector) -> str:
    """Return a body pixel's glyph: the speckled white front, the wing seam, or the back.

    Returns:
        The glyph.

    """
    if front > WHITE_FRONT:
        glyph = WHITE[shade_index(normal_view=normal)]
        if (
            front > SPECKLED_FRONT
            and hash_cell(round(relative / 13), round((elevation + 90) / 11), 3) % SPECKLE_PERIOD
            == 0
        ):
            glyph = 'U' if glyph in LIGHT_WHITES else 'W'
        return glyph
    if front > WING_SEAM_FRONT and elevation < WING_SEAM_TOP:
        return 't'  # the wing seam where the folded wing meets the white front
    return _back_glyph(relative=relative, elevation=elevation, normal=normal)


# The brooch shows on pixels facing the viewer more than this; a diamond this wide and tall
# (degrees) centered this high, its outer part dark unless it glows
BROOCH_FRONT: Final = 0.45
BROOCH_HALF_AZIMUTH: Final = 19.0
BROOCH_HALF_ELEVATION: Final = 14.0
BROOCH_ELEVATION: Final = 8.0
BROOCH_RIM: Final = 0.75
BROOCH_GLOWING: Final = 0.5


def _brooch_glyph(*, relative: float, elevation: float, gem_glow: float) -> str | None:
    """Return the cyan brooch's glyph at a point on the chest, or None off the brooch.

    Returns:
        The glyph, or None.

    """
    distance = abs(relative) / BROOCH_HALF_AZIMUTH + abs(elevation - BROOCH_ELEVATION) / (
        BROOCH_HALF_ELEVATION
    )
    if distance > 1.0:
        return None
    if relative < 0 and elevation > BROOCH_ELEVATION:
        return 'C'
    if distance > BROOCH_RIM and gem_glow < BROOCH_GLOWING:
        return 'd'
    return 'c'


def draw_body(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """The body: a speckled white front, tawny back with gold coverts, and the cyan brooch."""
    radius_x = BODY_RADII[0] + 0.5 * pose.breath
    radius_y = BODY_RADII[1] + 0.3 * pose.breath
    for x, y, normal in ellipsoid_pixels(center=center, radius_x=radius_x, radius_y=radius_y):
        relative, elevation, front = _surface_normal(yaw=yaw, pixel_normal=normal)
        glyph = _body_glyph(relative=relative, elevation=elevation, front=front, normal=normal)
        canvas.paint(x=x, y=y, glyph=glyph)
    # the cyan brooch on the chest
    for x, y, normal in ellipsoid_pixels(center=center, radius_x=radius_x, radius_y=radius_y):
        relative, elevation, front = _surface_normal(yaw=yaw, pixel_normal=normal)
        if front <= BROOCH_FRONT:
            continue
        glyph = _brooch_glyph(relative=relative, elevation=elevation, gem_glow=pose.gem_glow)
        if glyph is not None:
            canvas.paint(x=x, y=y, glyph=glyph)


# --- wings ---------------------------------------------------------------------------
class WingScreen(BaseModel):
    """A spread wing on screen: its shoulder, tip, the chord's direction and the span."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    shoulder: Point
    tip: Point
    chord: Point  # from the leading edge to the trailing edge
    span: float


# Near profile (|sin yaw| from WING_LEVER_FROM to 1) the tip blends into a lever in the screen plane
WING_LEVER_FROM: Final = 0.75
WING_LEVER_RANGE: Final = 0.25


def _wing_tip_world(*, yaw: float, pose: Pose, side: int, span: float) -> tuple[Vector, Vector]:
    """Return a spread wing's shoulder and tip as world offsets from the body center.

    Returns:
        (shoulder, tip).

    """
    yaw_radians = math.radians(yaw)
    lateral = (math.cos(yaw_radians), 0.0, -math.sin(yaw_radians))
    back = (-math.sin(yaw_radians), 0.0, -math.cos(yaw_radians))
    angle = math.radians(pose.wing_angle)
    shoulder = (lateral[0] * side * 3.9, 4.2, lateral[2] * side * 3.9)
    tip = (
        shoulder[0] + lateral[0] * side * span * math.cos(angle) + back[0] * pose.wing_sweep,
        shoulder[1] + span * math.sin(angle),
        shoulder[2] + lateral[2] * side * span * math.cos(angle) + back[2] * pose.wing_sweep,
    )
    return shoulder, tip


def _lever_point(*, shoulder: Point, sine: float, span: float, wing_angle: float) -> Point:
    """Return where the wing tip would be as a lever swung from the shoulder in the screen plane.

    Returns:
        The lever's tip on screen.

    """
    lever_angle = math.radians(wing_angle) * 0.9
    return (
        shoulder[0] - sine * span * 1.05 * math.cos(lever_angle),
        shoulder[1] - span * 1.05 * math.sin(lever_angle),
    )


def _wing_screen(*, yaw: float, pose: Pose, side: int, center: Point, far: bool) -> WingScreen:
    """Return where a spread wing sits on screen: from 3D, blended into a lever near profile.

    Returns:
        The wing on screen.

    """
    yaw_radians = math.radians(yaw)
    span = pose.wing_span * (0.82 if far else 1.0) * (1.0 + 0.3 * math.sin(2.0 * yaw_radians) ** 2)
    chord = pose.wing_chord * (0.85 if far else 1.0)
    shoulder_world, tip_world = _wing_tip_world(yaw=yaw, pose=pose, side=side, span=span)
    shoulder_x, shoulder_y, _ = project_point(point=shoulder_world, center=center)
    tip_x, tip_y, _ = project_point(point=tip_world, center=center)
    shoulder = (shoulder_x, shoulder_y)
    sine = math.sin(yaw_radians)
    blend = min(1.0, max(0.0, (abs(sine) - WING_LEVER_FROM) / WING_LEVER_RANGE))
    lever = _lever_point(shoulder=shoulder, sine=sine, span=span, wing_angle=pose.wing_angle)
    tip = (lerp(tip_x, lever[0], blend), lerp(tip_y, lever[1], blend))
    if far:
        tip = (tip[0] + sine * 2.8 * blend, tip[1] - 1.6 * blend)
        shoulder = (shoulder[0] + sine * 1.2 * blend, shoulder[1] - 1.0 * blend)
    return WingScreen(
        shoulder=shoulder,
        tip=tip,
        chord=(-sine * chord * 0.9, chord * (0.45 + 0.55 * abs(math.cos(yaw_radians)))),
        span=span,
    )


# The wing is sampled this finely across; its fingers start this far along the span and round
# off past the second fraction
WING_STEPS_ACROSS: Final = 18
FINGERS_FROM: Final = 0.4
FINGERS_ROUND_FROM: Final = 0.8


def _wing_samples(*, screen: WingScreen) -> Iterator[tuple[Cell, float, float]]:
    """Yield the pixels of a spread wing, shoulder to fingered tip.

    Yields:
        (pixel, fraction along the span, fraction across the chord).

    """
    trailing_root = (screen.shoulder[0] + screen.chord[0], screen.shoulder[1] + screen.chord[1])
    trailing_tip = (screen.tip[0] + screen.chord[0] * 0.12, screen.tip[1] + screen.chord[1] * 0.12)
    steps_along = max(12, int(screen.span * 4))
    finger_count = max(3, int(screen.span / 1.4))
    for along in range(steps_along + 1):
        fraction = along / steps_along
        lead = (
            lerp(screen.shoulder[0], screen.tip[0], fraction),
            lerp(screen.shoulder[1], screen.tip[1], fraction),
        )
        trail = (
            lerp(trailing_root[0], trailing_tip[0], fraction),
            lerp(trailing_root[1], trailing_tip[1], fraction),
        )
        finger = int(fraction * finger_count * 2) % 2
        reach = (
            (0.5 + 0.5 * finger)
            * (
                1.0 - 0.25 * ((fraction - FINGERS_ROUND_FROM) / 0.2) ** 2
                if fraction > FINGERS_ROUND_FROM
                else 1.0
            )
            if fraction > FINGERS_FROM
            else 1.0
        )
        for across in range(WING_STEPS_ACROSS + 1):
            depth = across / WING_STEPS_ACROSS
            if depth > reach:
                continue
            x = lerp(lead[0], trail[0], depth)
            y = lerp(lead[1], trail[1], depth)
            yield (round(x), round(y)), fraction, depth


# Underside: bands across the chord; the tips past the first fraction, a white band before them
UNDERSIDE_LEADING: Final = 0.15
UNDERSIDE_MIDDLE: Final = 0.7
UNDERSIDE_TIPS: Final = 0.78
UNDERSIDE_TIP_LEADING: Final = 0.3
UNDERSIDE_BAND: Final = 0.7
# Upper side: bands across the chord, a dark bar, the tips, gold bars every few stripes
UPPER_LEADING: Final = 0.2
UPPER_MIDDLE: Final = 0.62
UPPER_BAR_START: Final = 0.74
UPPER_BAR_END: Final = 0.84
GOLD_STRIPES: Final = 14
GOLD_STRIPE_PERIOD: Final = 4
GOLD_REACH: Final = 0.85


def _ramp(*, ramp: str, index: int) -> str:
    """Return a ramp's glyph at an index clamped to the ramp.

    Returns:
        The glyph.

    """
    return ramp[max(0, min(RAMP_LENGTH - 1, index))]


def _underside_glyph(*, fraction: float, depth: float, far: bool) -> str:
    """Return a wing's underside glyph: white bands, tawny tips, a pale band before them.

    Returns:
        The glyph.

    """
    shift = -1 if far else 0
    index = 3 if depth < UNDERSIDE_LEADING else (2 if depth < UNDERSIDE_MIDDLE else 1)
    glyph = _ramp(ramp=WHITE, index=index + 1 + shift)
    if fraction > UNDERSIDE_TIPS:
        glyph = _ramp(ramp=TAWNY, index=2 + shift + (1 if depth < UNDERSIDE_TIP_LEADING else 0))
    if UNDERSIDE_BAND < fraction <= UNDERSIDE_TIPS:
        glyph = 'x' if not far else 'W'
    return glyph


def _upper_wing_glyph(*, fraction: float, depth: float, far: bool) -> str:
    """Return a wing's upper-side glyph: tawny bands, a dark bar, dark tips, gold bars.

    Returns:
        The glyph.

    """
    shift = -1 if far else 0
    index = 4 if depth < UPPER_LEADING else (3 if depth < UPPER_MIDDLE else 2)
    glyph = _ramp(ramp=TAWNY, index=index + shift)
    if UPPER_BAR_START < fraction < UPPER_BAR_END:
        glyph = 't'
    elif fraction > UPPER_BAR_END:
        glyph = _ramp(ramp=TAWNY, index=1 + shift)
    elif int(fraction * GOLD_STRIPES) % GOLD_STRIPE_PERIOD == 1 and depth < GOLD_REACH:
        glyph = _ramp(ramp=GOLD, index=2 + shift)
    return glyph


# The underside shows with the wings raised past this angle, unless the owl faces away
UNDERSIDE_ANGLE: Final = 28.0
UNDERSIDE_FACING: Final = -0.25


def draw_wing(
    canvas: Canvas, *, yaw: float, pose: Pose, screen: WingScreen, far: bool
) -> set[Cell]:
    """Paint one spread wing (underside or upper side) and return the pixels it covers.

    Returns:
        The painted pixels.

    """
    underside = pose.wing_angle > UNDERSIDE_ANGLE and math.cos(math.radians(yaw)) > (
        UNDERSIDE_FACING
    )
    painted: set[Cell] = set()
    for cell, fraction, depth in _wing_samples(screen=screen):
        if underside:
            glyph = _underside_glyph(fraction=fraction, depth=depth, far=far)
        else:
            glyph = _upper_wing_glyph(fraction=fraction, depth=depth, far=far)
        canvas.paint(x=cell[0], y=cell[1], glyph=glyph)
        painted.add(cell)
    return painted


# Seen less sideways than this, both wings are near ones drawn in front
HEAD_ON_VIEW: Final = 0.2


def draw_wings(canvas: Canvas, *, yaw: float, pose: Pose, center: Point, phase: str) -> None:
    """Spread wings for one phase: 'behind' (the far wing) or 'front' (the near ones)."""
    if pose.wings != 'spread':
        return
    yaw_radians = math.radians(yaw)
    # The lateral axis has z = -sin(yaw); the side with the larger z is nearer the viewer.
    near_side = 1 if -math.sin(yaw_radians) > 0 else -1
    if abs(math.sin(yaw_radians)) < HEAD_ON_VIEW:
        wings_to_draw = [(-1, False, 'front'), (1, False, 'front')]
    else:
        wings_to_draw = [(-near_side, True, 'behind'), (near_side, False, 'front')]
    for side, far, wing_phase in wings_to_draw:
        if wing_phase != phase:
            continue
        screen = _wing_screen(yaw=yaw, pose=pose, side=side, center=center, far=far)
        painted = draw_wing(canvas, yaw=yaw, pose=pose, screen=screen, far=far)
        if not far:  # a dark edge keeps a near wing apart from the back it lies on
            for x, y in painted:
                for step_x, step_y in NEIGHBOR_STEPS:
                    neighbor = (x + step_x, y + step_y)
                    if neighbor not in painted and canvas.get(x=neighbor[0], y=neighbor[1]) != KEY:
                        canvas.paint(x=neighbor[0], y=neighbor[1], glyph='t')


# --- head ----------------------------------------------------------------------------
class EyeSample(BaseModel):
    """A point in one eye: across and up (-1..1 at the eye's edge), toward the nose, the lid."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    across: float
    upward: float
    inner: float  # positive toward the nose
    lid: float

    @property
    def radius(self) -> float:
        """The squared distance from the eye's center."""
        return self.across * self.across + self.upward * self.upward

    @property
    def glint(self) -> bool:
        """Whether the point is in the eye's glint (upper left)."""
        return (self.across + 0.35) ** 2 + (self.upward - 0.45) ** 2 < GLINT_SIZE


GLINT_SIZE: Final = 0.2
# Open eye: closed from this lid, as a dash this far down; the glint shows below the second lid
CLOSED_EYE_LID: Final = 0.9
CLOSED_DASH_HEIGHT: Final = -0.55
CLOSED_DASH_HALF: Final = 0.28
GLINT_LID: Final = 0.3


def _open_eye(eye: EyeSample) -> str | None:
    """The open eye, closing under its lid to a dash; a cyan glint while open.

    Returns:
        The glyph, or None outside the shape.

    """
    if eye.lid >= CLOSED_EYE_LID:
        if abs(eye.upward - CLOSED_DASH_HEIGHT) < CLOSED_DASH_HALF and abs(eye.across) <= 1.0:
            return 'e'
        return None
    lid_line = 1.0 - 2.0 * eye.lid
    if eye.radius <= 1.0 and eye.upward <= lid_line:
        return 'c' if eye.glint and eye.lid < GLINT_LID else 'e'
    return None


HAPPY_THICKNESS: Final = 0.3


def _happy_eye(eye: EyeSample) -> str | None:
    """A closed ^ arc.

    Returns:
        The glyph, or None outside the shape.

    """
    curve = 0.35 - 0.95 * eye.across * eye.across
    return 'e' if abs(eye.across) <= 1.0 and abs(eye.upward - curve) < HAPPY_THICKNESS else None


def _sad_eye(eye: EyeSample) -> str | None:
    """An eye under a lid that droops toward the outside.

    Returns:
        The glyph, or None outside the shape.

    """
    if eye.radius <= 1.0 and eye.upward <= 0.25 + 0.75 * eye.inner:
        return 'c' if eye.glint else 'e'
    return None


ANGRY_EYE_SIZE: Final = 1.1


def _angry_eye(eye: EyeSample) -> str | None:
    """An eye under a lid slanting down toward the nose, with a red glint.

    Returns:
        The glyph, or None outside the shape.

    """
    if eye.radius <= ANGRY_EYE_SIZE and eye.upward <= 0.25 - 0.85 * eye.inner:
        return 'a' if eye.glint else 'e'
    return None


WIDE_PUPIL: Final = 0.28
WIDE_IRIS: Final = 0.5
WIDE_EYE_SIZE: Final = 1.6


def _wide_eye(eye: EyeSample) -> str | None:
    """A wide white eye with a small pupil.

    Returns:
        The glyph, or None outside the shape.

    """
    if eye.radius <= WIDE_PUPIL:
        return 'e'
    if eye.radius <= WIDE_EYE_SIZE:
        return 'e' if eye.radius < WIDE_IRIS else 'y'
    return None


PUPIL_EYE_SIZE: Final = 1.5
PUPIL_DOT: Final = 0.07
PUPIL_CORE: Final = 0.3


def _pupil_eye(eye: EyeSample) -> str | None:
    """A white eye with a pinprick pupil.

    Returns:
        The glyph, or None outside the shape.

    """
    if eye.radius > PUPIL_EYE_SIZE:
        return None
    small = (eye.across * 0.5) ** 2 + (eye.upward * 0.5) ** 2 < PUPIL_DOT
    return 'e' if small or eye.radius < PUPIL_CORE else 'y'


HEART_HIGHLIGHT_UPWARD: Final = 0.2


def _heart_eye(eye: EyeSample) -> str | None:
    """A rose heart with a light upper-left lobe.

    Returns:
        The glyph, or None outside the shape.

    """
    x, y = eye.across * 1.15, eye.upward * 1.15 + 0.12
    if heart_value(x=x, y=y) <= 0.0:
        return 'R' if (eye.across < 0 and eye.upward > HEART_HIGHLIGHT_UPWARD) else 'r'
    return None


DASH_HALF: Final = 0.32


def _dash_eye(eye: EyeSample) -> str | None:
    """A flat dash.

    Returns:
        The glyph, or None outside the shape.

    """
    return 'e' if abs(eye.across) <= 1.0 and abs(eye.upward + 0.1) < DASH_HALF else None


DOT_SIZE: Final = 0.35


def _dot_eye(eye: EyeSample) -> str | None:
    """A small dot.

    Returns:
        The glyph, or None outside the shape.

    """
    return 'e' if eye.radius <= DOT_SIZE else None


RING_INNER: Final = 0.45
RING_CORE: Final = 0.15


def _ring_eye(eye: EyeSample) -> str | None:
    """A ring with a cyan center.

    Returns:
        The glyph, or None outside the shape.

    """
    if RING_INNER <= eye.radius <= 1.0:
        return 'e'
    return 'c' if eye.radius < RING_CORE else None


CROSS_HALF: Final = 0.35
CROSS_SIZE: Final = 1.3


def _cross_eye(eye: EyeSample) -> str | None:
    """An X.

    Returns:
        The glyph, or None outside the shape.

    """
    return (
        'e'
        if abs(abs(eye.across) - abs(eye.upward)) < CROSS_HALF and eye.radius <= CROSS_SIZE
        else None
    )


# Eye styles: each draws a pixel of the eye, or None outside its shape
EYE_STYLES: Final[Mapping[str, Callable[[EyeSample], str | None]]] = {
    'open': _open_eye,
    'happy': _happy_eye,
    'sad': _sad_eye,
    'angry': _angry_eye,
    'wide': _wide_eye,
    'pupil': _pupil_eye,
    'heart': _heart_eye,
    'dash': _dash_eye,
    'dot': _dot_eye,
    'ring': _ring_eye,
    'cross': _cross_eye,
}


def eye_pixel(*, style: str, eye: EyeSample) -> str | None:
    """Glyph for one eye pixel in eye-local coordinates, or None outside the eye's shape.

    Returns:
        The glyph, or None.

    """
    painter = EYE_STYLES.get(style)
    return painter(eye) if painter is not None else None


# Facets: the hashed cells pick a glint and a shade; the scan band is this wide (inner, outer)
FACET_GLINTS: Final = 9
SCAN_CORE: Final = 0.07
SCAN_EDGE: Final = 0.14


def facet_shade(*, relative: float, elevation: float, normal: Vector, pose: Pose) -> str:
    """The faceted emerald disc: triangle facets, a glinting facet, a scanning band.

    Returns:
        The glyph.

    """
    cell_x = math.floor(relative / FACET_AZIMUTH)
    cell_y = math.floor(elevation / FACET_ELEVATION)
    fraction_x = (relative / FACET_AZIMUTH) % 1.0
    fraction_y = (elevation / FACET_ELEVATION) % 1.0
    triangle = 0 if fraction_x + fraction_y < 1.0 else 1
    cell_index = hash_cell(cell_x + 40, cell_y + 40, triangle)
    if pose.glint >= 0 and cell_index % FACET_GLINTS == pose.glint % FACET_GLINTS:
        return '6'
    if pose.scan >= 0.0:
        position = (relative + 48.0) / 96.0 * 0.6 + (elevation + 40.0) / 80.0 * 0.4
        if abs(position - pose.scan) < SCAN_CORE:
            return '6'
        if abs(position - pose.scan) < SCAN_EDGE:
            return '5'
    lambert = max(0.0, dot(normal, LIGHT))
    index = int((0.25 + 0.75 * lambert) * 5) + (cell_index % 3 - 1)
    return EMERALD[max(2, min(4, index))]


HEAD_TURN_TOWARD_VIEWER: Final = 26.0


def head_yaw_for(yaw: float, pose: Pose) -> float:
    """The head turns toward the viewer in side views so the facial disc stays readable.

    Returns:
        The head's yaw in degrees.

    """
    return yaw - HEAD_TURN_TOWARD_VIEWER * math.sin(math.radians(yaw)) + pose.head_turn


# Eyes show on pixels facing the head's front more than this, within this box (eye units)
EYE_FRONT: Final = 0.12
EYE_BOX: Final = 1.7


def _eye_glyph_at(*, relative: float, elevation_face: float, pose: Pose) -> str | None:
    """Return the glyph of whichever eye covers a head point, or None.

    Returns:
        The glyph, or None.

    """
    for side, style in ((-1, pose.eye_left), (1, pose.eye_right)):
        azimuth_center = side * EYE_AZIMUTH + pose.eye_look_azimuth
        elevation_center = EYE_ELEVATION + pose.eye_look_elevation
        across = (relative - azimuth_center) / EYE_HALF_AZIMUTH
        upward = (elevation_face - elevation_center) / EYE_HALF_ELEVATION
        if abs(across) < EYE_BOX and abs(upward) < EYE_BOX:
            eye = EyeSample(across=across, upward=upward, inner=-across * side, lid=pose.eye_lid)
            glyph = eye_pixel(style=style, eye=eye)
            if glyph:
                return glyph
    return None


# The ruff around the disc faces the front more than this; the pale nape ruff below this elevation
RUFF_FRONT: Final = -0.3
NAPE_TOP: Final = -24.0
# The disc's bright ridge: this close to the middle, between these elevations; lit left of this
RIDGE_HALF_ANGLE: Final = 5.0
RIDGE_BOTTOM: Final = -2.0
RIDGE_TOP: Final = 12.0
RIDGE_LIT_RIGHT: Final = 0.2


class HeadPoint(BaseModel):
    """A head pixel: its normal, angle from the face, elevation, the face's tilt, and front."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    normal: Vector
    relative: float
    elevation: float
    elevation_face: float  # elevation with the head's pitch added
    front: float


def _head_surface_glyph(*, point: HeadPoint, pose: Pose) -> str:
    """Return a head pixel's glyph off the eyes: the emerald disc, its gold setting, the ruffs.

    Returns:
        The glyph.

    """
    heart_x = point.relative / HEART_HALF_AZIMUTH
    heart_y = (point.elevation_face + HEART_CENTER_ELEVATION) / HEART_SCALE_ELEVATION
    in_disc = point.front > 0.0 and heart_value(x=heart_x, y=heart_y) <= 0.0
    inside_setting = heart_value(x=heart_x * 1.2, y=(heart_y - 0.15) * 1.2 + 0.15) <= 0.0
    in_ruff = (
        point.front > RUFF_FRONT
        and heart_value(x=heart_x * 0.84, y=(heart_y - 0.15) * 0.84 + 0.15) <= 0.0
    )
    shade = shade_index(normal_view=point.normal)
    if in_disc and inside_setting:
        if (
            abs(point.relative) < RIDGE_HALF_ANGLE
            and RIDGE_BOTTOM < point.elevation_face < RIDGE_TOP
        ):
            return '5' if point.normal[0] < RIDGE_LIT_RIGHT else '4'
        return facet_shade(
            relative=point.relative, elevation=point.elevation_face, normal=point.normal, pose=pose
        )
    if in_disc:
        return GOLD[max(1, min(3, shade - 1))] if point.front > 0.0 else 'K'
    if in_ruff:
        return WHITE[max(1, shade)]
    if point.elevation < NAPE_TOP:
        return WHITE[max(2, shade_index(normal_view=point.normal, shift=1))]  # pale nape ruff
    return tawny_feather(
        relative=point.relative,
        elevation=point.elevation,
        index=shade,
        rows_per_half=13.0,
        seed=21,
    )


class Head(BaseModel):
    """Where the head is drawn: its yaw (turned toward the viewer) and its center on screen."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    yaw: float
    center: Point


def draw_head(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """The head: a faceted emerald heart-shaped disc in gold, white ruff, tawny crown, beak."""
    head = Head(yaw=head_yaw_for(yaw, pose), center=center)
    for x, y, normal in ellipsoid_pixels(
        center=center, radius_x=HEAD_RADII[0], radius_y=HEAD_RADII[1]
    ):
        relative, elevation, front = _surface_normal(yaw=head.yaw, pixel_normal=normal)
        elevation_face = elevation + pose.head_pitch
        glyph = None
        if front > EYE_FRONT:
            glyph = _eye_glyph_at(relative=relative, elevation_face=elevation_face, pose=pose)
        if glyph is None:
            point = HeadPoint(
                normal=normal,
                relative=relative,
                elevation=elevation,
                elevation_face=elevation_face,
                front=front,
            )
            glyph = _head_surface_glyph(point=point, pose=pose)
        canvas.paint(x=x, y=y, glyph=glyph)
    draw_beak(canvas, head=head, pose=pose)


def _beak_point(*, head: Head, elevation: float, scale: float) -> Vector:
    """Return a point on (or past, with ``scale`` above 1) the head's surface below the face.

    Returns:
        (screen x, screen y, depth toward the viewer).

    """
    direction = direction_vector(azimuth_degrees=head.yaw, elevation_degrees=elevation)
    view_x, view_y, view_z = world_to_view(vector=direction)
    return (
        head.center[0] + view_x * HEAD_RADII[0] * scale,
        head.center[1] - view_y * HEAD_RADII[1] * scale,
        view_z,
    )


# The beak hides when its base faces away more than this; seen less sideways than the second it
# is a short wedge two pixels wide
BEAK_HIDDEN: Final = -0.4
BEAK_FRONT_VIEW: Final = 0.55


def draw_beak(canvas: Canvas, *, head: Head, pose: Pose) -> None:
    """A pale hooked beak from the disc's ridge down past its point; open, a dark gape."""
    base_x, base_y, depth = _beak_point(head=head, elevation=-9.0 - pose.head_pitch, scale=1.0)
    if depth < BEAK_HIDDEN:
        return
    tip_x, tip_y, _ = _beak_point(head=head, elevation=-24.0 - pose.head_pitch, scale=1.12)
    base = (round(base_x), round(base_y))
    tip = (round(tip_x), round(tip_y))
    front_view = abs(math.sin(math.radians(head.yaw))) < BEAK_FRONT_VIEW
    canvas.line(start=base, end=tip, glyph='p')
    if front_view:  # seen from the front the beak is a short wedge two pixels wide
        canvas.paint(x=base[0] - 1, y=base[1], glyph='p')
        canvas.paint(x=base[0], y=base[1] - 1, glyph='P')
        canvas.paint(x=base[0] - 1, y=base[1] - 1, glyph='P')
        canvas.paint(x=tip[0], y=tip[1], glyph='P')
        canvas.paint(x=tip[0] - 1, y=tip[1], glyph='P')
    else:
        canvas.paint(x=tip[0], y=tip[1], glyph='P')
        canvas.paint(x=base[0], y=base[1] - 1, glyph='p')
    for extra in range(pose.beak_open):
        canvas.paint(x=tip[0], y=tip[1] + 1 + extra, glyph='e')
        if front_view:
            canvas.paint(x=tip[0] - 1, y=tip[1] + 1 + extra, glyph='e')
            canvas.paint(x=tip[0] + 1, y=tip[1] + 1 + extra, glyph='e')


# The crown crystals: (azimuth from the face, height in pixels); they sit at this elevation and
# are drawn far to near (sorted at this elevation)
SHARDS: Final = ((-40.0, 3.0), (0.0, 4.0), (40.0, 3.0))
SHARD_ELEVATION: Final = 72.0
SHARD_SORT_ELEVATION: Final = 70.0
# A crystal this tall gets a second column; a glow above the first level adds a pixel above the
# tip, brighter above the second and third
TALL_SHARD: Final = 4.0
SHARD_GLOW_PIXEL: Final = 0.3
SHARD_GLOW_BRIGHT_TIP: Final = 0.6
SHARD_GLOW_BRIGHT_PIXEL: Final = 0.8


def _crystal_base(*, head: Head, offset: float) -> Point:
    """Return where a crown crystal stands on the head, on screen.

    Returns:
        The base point.

    """
    direction = direction_vector(
        azimuth_degrees=head.yaw + offset, elevation_degrees=SHARD_ELEVATION
    )
    view_x, view_y, _ = world_to_view(vector=direction)
    return head.center[0] + view_x * HEAD_RADII[0], head.center[1] - view_y * HEAD_RADII[1]


def _draw_crystal(canvas: Canvas, *, head: Head, pose: Pose, index: int) -> None:
    """One emerald crown crystal with a Lucid-cyan tip (and a glow pixel above it)."""
    offset, base_height = SHARDS[index]
    base_x, base_y = _crystal_base(head=head, offset=offset)
    height = max(1, round(base_height + pose.shard_lift))
    glow = pose.shard_glow[index]
    reserve = 1 if glow > SHARD_GLOW_PIXEL else 0  # the glow adds a pixel above the tip
    height = max(1, min(height, round(base_y) - 2 - reserve + 1))  # keep the outline off row 0
    lean = pose.shard_sway + math.sin(math.radians(head.yaw + offset)) * 0.8
    for step in range(height):
        fraction = step / max(1, height - 1)
        x = round(base_x + lean * fraction)
        y = round(base_y) - step
        glyph = '3' if step == 0 else ('4' if step < height - 1 else '5')
        canvas.paint(x=x, y=y, glyph=glyph)
        if step < height - 1 and base_height >= TALL_SHARD:
            canvas.paint(x=x + 1, y=y, glyph='2')
    top_x = round(base_x + lean)
    top_y = round(base_y) - height + 1
    canvas.paint(x=top_x, y=top_y, glyph='C' if glow > SHARD_GLOW_BRIGHT_TIP else 'c')
    if glow > SHARD_GLOW_PIXEL:
        canvas.paint(x=top_x, y=top_y - 1, glyph='c' if glow < SHARD_GLOW_BRIGHT_PIXEL else 'C')


def draw_crystals(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """Three emerald crown crystals with Lucid-cyan tips, drawn far to near."""
    head = Head(yaw=head_yaw_for(yaw, pose), center=center)
    toward_viewer = (0.0, 0.0, 1.0)

    def nearness(index: int) -> float:
        return -dot(
            direction_vector(
                azimuth_degrees=head.yaw + SHARDS[index][0],
                elevation_degrees=SHARD_SORT_ELEVATION,
            ),
            toward_viewer,
        )

    for index in sorted(range(len(SHARDS)), key=nearness):
        _draw_crystal(canvas, head=head, pose=pose, index=index)


# --------------------------------------------------------------------------------------
# Assembly
# --------------------------------------------------------------------------------------
type Overlay = Callable[[Canvas], None]

# Facing this far away from the viewer (cos yaw below it), the tail is drawn over the body
BACK_VIEW: Final = -0.1
# Without feet (flying) the legs are tucked up this far
TUCKED_FOOT_LIFT: Final = 6


def draw_owl(
    direction: str,
    pose: Pose | None = None,
    *,
    before_outline: Overlay | None = None,
    after_outline: Overlay | None = None,
) -> Canvas:
    """Draw the whole owl facing ``direction``, with optional props before and after the outline.

    Returns:
        The canvas.

    """
    pose = pose or Pose()
    canvas = Canvas()
    _draw_parts(canvas, yaw=YAW[direction], pose=pose)
    if before_outline is not None:
        before_outline(canvas)
    canvas.outline()
    if after_outline is not None:
        after_outline(canvas)
    return canvas


def _draw_parts(canvas: Canvas, *, yaw: float, pose: Pose) -> None:
    """Draw every part of the owl in depth order: shadow, legs, tail, wings, body, head."""
    body = (BODY_CENTER[0] + pose.body_offset_x, BODY_CENTER[1] + pose.body_offset_y)
    head = (
        HEAD_CENTER[0] + pose.body_offset_x + pose.head_offset_x,
        HEAD_CENTER[1] + pose.body_offset_y + pose.head_offset_y,
    )
    draw_shadow(canvas, pose=pose, center_x=body[0])
    leg_pose = (
        pose
        if pose.feet
        else pose.model_copy(
            update={'left_foot_lift': TUCKED_FOOT_LIFT, 'right_foot_lift': TUCKED_FOOT_LIFT}
        )
    )
    draw_legs(canvas, yaw=yaw, pose=leg_pose, center=body)
    back_view = math.cos(math.radians(yaw)) < BACK_VIEW
    if not back_view:
        draw_tail(canvas, yaw=yaw, pose=pose, center=body)
    draw_wings(canvas, yaw=yaw, pose=pose, center=body, phase='behind')
    draw_body(canvas, yaw=yaw, pose=pose, center=body)
    if back_view:
        draw_tail(canvas, yaw=yaw, pose=pose, center=body)
    draw_head(canvas, yaw=yaw, pose=pose, center=head)
    draw_crystals(canvas, yaw=yaw, pose=pose, center=head)
    draw_wings(canvas, yaw=yaw, pose=pose, center=body, phase='front')


def owl_rows(
    direction: str,
    pose: Pose | None = None,
    *,
    before_outline: Overlay | None = None,
    after_outline: Overlay | None = None,
) -> list[str]:
    """Convenience: the finished frame as 32 strings.

    Returns:
        The rows.

    """
    return draw_owl(
        direction, pose, before_outline=before_outline, after_outline=after_outline
    ).rows()


# --------------------------------------------------------------------------------------
# Emote props (stamped by the emote modules; '.' is transparent)
# --------------------------------------------------------------------------------------
SPARKLE_BIG: Final = ['..m..', '..L..', 'mLCLm', '..L..', '..m..']
SPARKLE_SMALL: Final = ['.L.', 'LCL', '.L.']
SPARKLE_DOT: Final = ['m']
HEART_BIG: Final = ['.ss.ss.', 'sRRsrrs', 'sRrrrrs', '.srrrs.', '..srs..', '...s...']
HEART_SMALL: Final = ['.s.s.', 'sRrrs', '.srs.', '..s..']
HEART_TINY: Final = ['s.s', 'srs', '.s.']
TEAR: Final = ['.n.', 'nNn', '.n.']
TEAR_SMALL: Final = ['n', 'N']
QUESTION: Final = ['.bbb.', 'b...B', '...bB', '..bB.', '..b..', '.....', '..b..']
QUESTION_SMALL: Final = ['bbb', 'B.b', '.bB', '...', '.b.']
EXCLAIM: Final = ['cC', 'cC', 'cC', '..', 'cC']
ZEE_BIG: Final = ['cccc', '..cC', '.cC.', 'cccc']
ZEE_SMALL: Final = ['ccc', '.c.', 'ccc']
ANGER: Final = ['aa.aa', 'a...a', '.....', 'a...a', 'aa.aa']
ANGER_SMALL: Final = ['a.a', '...', 'a.a']
BULB: Final = [
    '..fff..',
    '.fFfff.',
    'fFfffff',
    'fFfffff',
    '.fffff.',
    '..fff..',
    '..WwW..',
    '...w...',
]
BULB_FLASH: Final = [
    '..FFF..',
    '.FFFFF.',
    'FFFFFFF',
    'FFFFFFF',
    '.FFFFF.',
    '..FFF..',
    '..WwW..',
    '...w...',
]


def stamp(rows: list[str], *, x: int, y: int) -> Overlay:
    """An overlay that stamps a bitmap with its top-left corner at (x, y).

    Returns:
        The overlay.

    """

    def draw(canvas: Canvas) -> None:
        canvas.bitmap(rows=rows, x=x, y=y)

    return draw


def combine(*overlays: Overlay) -> Overlay:
    """An overlay that applies several overlays in order.

    Returns:
        The overlay.

    """

    def draw(canvas: Canvas) -> None:
        for overlay in overlays:
            overlay(canvas)

    return draw
