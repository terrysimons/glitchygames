"""Cinder: palette and drawing API for the glyph-grid owl.

Design: a slim, tall ember owl, a phoenix that reboots. Crimson-ember feathers tipped with
charcoal (scalloped rows, heavier toward the hem), a glowing orange-gold belly with a small
Lucid-cyan power ring, a charcoal facial mask with two glowing ember eyes, a flame crest of five
wavering tongues, bright orange wings with charcoal feather tips, and a fan of charcoal-tipped
tail feathers with spark ends. Embers drift up around it. In the thinking emote it crumbles to
ash and re-forms from glowing embers.

Everything is a function of a yaw angle. The body and head are shaded ellipsoids lit from the
upper left, and every part (eyes, belly, wings, beak, crest) is placed on the sphere by angle,
so the eight directions come from one code path and cannot drift apart. The pipeline structure
(sheet format, pose model, wing code) follows Hertz's owl.py, which follows Nixie's; the drawing,
palette, flame crest, tail, eyes and ember effects are Cinder's own.

Conventions: x grows right, y grows down, the figure is drawn in the square 0 to 31, and a frame
is a list of strings of glyphs, the owl's FRAME in size (the figure at its center).
"""

from __future__ import annotations

import math
from types import MappingProxyType
from typing import TYPE_CHECKING, Final, Literal

from pydantic import BaseModel, ConfigDict

from mascot_demo_art.canvas_bounds import GROWN_LOOK_LOW
from mascot_demo_art.drawing.canvas import HALO_THRESHOLD, Canvas, CanvasSettings
from mascot_demo_art.drawing.geometry import (
    LIGHT,
    Head,
    angle_difference,
    direction_vector,
    dot,
    ellipsoid_pixels,
    project,
    shade,
    surface_angles,
    to_cell,
    view_to_world,
    world_to_view,
)
from mascot_demo_art.drawing.wings import (
    WING_MIDDLE_BAND,
    WING_TRAILING_BAND,
    side_wing_level,
    side_wing_samples,
    side_wing_shape,
    spread_wing_samples,
)
from mascot_demo_art.owl_sprite import (
    DIRECTIONS,
    FIGURE_SIZE,
    TRANSPARENCY_KEY,
    OwlFrame,
    check_eye_name,
    reserved_module_glyphs,
)

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

SIZE: Final = FIGURE_SIZE
# Facing angle in degrees. 0 faces the viewer; +90 faces screen right (east); 180 faces away.
YAW: Final = {name: index * 45.0 for index, name in enumerate(DIRECTIONS)}
KEY: Final = TRANSPARENCY_KEY
OUTLINE: Final = 'o'

# glyph: (red, green, blue, alpha). Crimson-ember body, orange wings and belly, charcoal mask
# and tips.
PALETTE: Final[Mapping[str, tuple[int, int, int, int]]] = MappingProxyType({
    KEY: (255, 0, 255, 255),  # transparency key
    'o': (22, 8, 10, 255),  # outline
    # feather ramp, dark to light (crimson ember)
    '1': (52, 12, 14, 255),
    '2': (100, 22, 18, 255),
    '3': (156, 36, 22, 255),
    '4': (206, 60, 24, 255),
    '5': (240, 98, 34, 255),
    # eye socket and charcoal mask / feather tips (ash when lit)
    '6': (10, 6, 8, 255),  # socket
    '7': (36, 28, 32, 255),  # charcoal dark
    '8': (72, 60, 64, 255),  # charcoal mid
    '9': (96, 82, 84, 255),  # charcoal lit
    # belly ramp, dark to light (glowing coals)
    'a': (170, 46, 22, 255),
    'b': (228, 100, 32, 255),
    'e': (255, 160, 52, 255),
    'f': (255, 214, 112, 255),
    # wing ramp (bright orange, so wings separate from the crimson body)
    'k': (120, 26, 16, 255),
    'K': (196, 58, 20, 255),
    'n': (250, 120, 32, 255),
    'N': (255, 190, 72, 255),
    # small highlights
    'g': (255, 222, 186, 255),  # pale warm (specular fringe, Z, tears glint)
    'G': (255, 248, 232, 255),  # specular
    'h': (255, 132, 60, 255),  # warm rim
    # nickel (idea bulb base)
    'y': (176, 170, 174, 255),
    'Y': (96, 90, 98, 255),
    'Z': (236, 232, 238, 255),
    # flame
    'O': (255, 160, 36, 255),  # flame orange
    'P': (255, 220, 92, 255),  # flame yellow
    'Q': (255, 250, 206, 255),  # white-hot
    'R': (184, 56, 16, 255),  # dim ember
    'S': (192, 182, 178, 255),  # ash
    'H': (255, 120, 30, 60),  # glow near
    'I': (255, 120, 30, 28),  # glow far
    # Lucid cyan
    'c': (79, 227, 255, 255),
    'C': (214, 252, 255, 255),
    'd': (24, 110, 140, 255),
    # beak and feet (old gold)
    'B': (246, 196, 72, 255),
    't': (176, 120, 30, 255),
    # ground shadow
    'z': (0, 0, 0, 96),
    'x': (0, 0, 0, 48),
})

# Soft glyphs are not part of the silhouette: no outline is drawn around them.
SOFT_GLYPHS: Final = frozenset('HIzx')
# This owl's frame: every frame's size, its figure (0 to 31 on both axes) at the center
FRAME: Final = OwlFrame(width=40, height=46)
# The glyphs this owl's canvas paints with
CANVAS_SETTINGS: Final = CanvasSettings(frame=FRAME, transparency_key=KEY, soft_glyphs=SOFT_GLYPHS)

EYE_HALF_WIDTH: Final = 22.0  # degrees of azimuth
EYE_HALF_HEIGHT: Final = 27.0  # degrees of elevation
FEATHER: Final = '12345'
BELLY: Final = 'abef'
WING: Final = 'kKnN'

# The 8 characters reserved for each module's own colors
MODULE_GLYPHS: Final = MappingProxyType(reserved_module_glyphs(palette=PALETTE))

type Cell = tuple[int, int]
type Point = tuple[float, float]
type Vector = tuple[float, float, float]


# --------------------------------------------------------------------------------------
# Eye shapes drawn in the mask sockets (3 wide, 5 tall, centered): 'O' flame, 'P' hot, 'Q'
# white-hot.
# --------------------------------------------------------------------------------------
_BASE_EYE_GLYPHS: Final[Mapping[str, list[str]]] = {
    'orb': ['.O.', 'OPO', 'OQO', 'OPO', '.O.'],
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
# Names the pose and emote modules use for moods (kept from the shared pipeline's vocabulary).
EYE_GLYPHS: Final[Mapping[str, list[str]]] = {
    **_BASE_EYE_GLYPHS,
    'sine': _BASE_EYE_GLYPHS['orb'],  # calm, glowing orb
    'sine_fast': ['.O.', 'PQP', 'OQO', 'PQP', '.O.'],  # bright, excited
    'sine_slow': ['...', 'OOO', 'OPO', '.O.', '...'],  # half-lidded
    'sine_low': ['...', '.O.', 'OPO', '.O.', '...'],  # low, droopy
    'square': ['OOO', 'OPO', 'OQO', 'OPO', 'OOO'],  # wide, staring
    'square_fast': ['OPO', 'PQP', 'OQO', 'PQP', 'OPO'],
    'spike': ['OPO', 'PQP', 'PQP', 'PQP', 'OPO'],  # startled, white-hot
    'spike_fast': ['PQP', 'QQQ', 'PQP', 'QQQ', 'PQP'],
    'blip': ['...', '.P.', 'PQP', '.P.', '...'],  # a pinprick of heat
    'flat': _BASE_EYE_GLYPHS['line'],
    'open': _BASE_EYE_GLYPHS['orb'],
}
# An eye shape's size on the mask, and the columns kept when the socket is narrower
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
    head_nod: float = 0.0  # degrees of pitch added to screen/beak elevation
    eye_left: str = 'sine'  # an EYE_GLYPHS name, or '' for a dark socket
    eye_right: str = 'sine'
    eye_phase: float = 0.0  # unused by the ember eyes; kept so shared pose code still works
    eye_lid: float = 0.0  # 0 open .. 1 closed (lid comes down from the top)
    eye_look_azimuth: float = 0.0  # degrees the screens glance
    eye_look_elevation: float = 0.0
    beak_open: int = 0  # pixels of lower beak shown
    wings: Literal['folded', 'spread', 'none'] = 'folded'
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
    gem: float = 0.7  # chest power-ring brightness 0..1
    tuft_lift: float = 0.0  # flame crest: pixels added to the tongue height (negative lowers)
    # flame sway, tail ripple and drifting embers all loop with this (0..1 is one cycle)
    tail_phase: float = 0.0
    embers: float = 1.0  # 0 none .. 1 full: drifting ember sparks around the owl
    tail_lift: float = 0.0  # tail pixels raised at the tip


# --------------------------------------------------------------------------------------
# Parts
# --------------------------------------------------------------------------------------
BODY_CENTER: Final = (16.0, 20.6)
BODY_RADII: Final = (4.7, 6.6)
HEAD_CENTER: Final = (16.0, 11.8)
HEAD_RADII: Final = (7.3, 6.0)
SHADOW_CENTER_X: Final = 16.0
SHADOW_CENTER_Y: Final = 30.8
# Shadow pixels whose ellipsoid normal points this much toward the viewer are the darker ring
SHADOW_CORE: Final = 0.55
# A view this much sideways or less shows the feet from the front or back: a second toe
FRONT_FOOT_VIEW: Final = 0.4
# Scalloped feather rows: the tip row of each period, and the columns left out of the tip row
SCALLOP_GAP_COLUMN: Final = 3
SCALLOP_COLUMN_PERIOD: Final = 4


def scallop_cell(*, x: int, y: int, origin: Cell, period: int = 4) -> bool:
    """True on the feather-tip row of a scalloped pattern (alternate rows offset like roof tiles).

    Returns:
        Whether the pixel is on a feather tip.

    """
    origin_x, origin_y = origin
    row = (y - origin_y) % period
    shift = (((y - origin_y) // period) % 2) * 2
    return (
        row == period - 1 and (x - origin_x + shift) % SCALLOP_COLUMN_PERIOD != SCALLOP_GAP_COLUMN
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
        canvas.paint(x=base_x, y=base_y, glyph='B')
        canvas.paint(x=base_x, y=base_y + 1, glyph='B')
        canvas.paint(x=toe_x, y=toe_y + 1, glyph='B')
        canvas.paint(x=toe_x, y=toe_y + 2, glyph='t')
        if abs(facing[0]) < FRONT_FOOT_VIEW:  # front or back view: a second toe
            canvas.paint(x=base_x + 1, y=base_y + 1, glyph='B')
            canvas.paint(x=base_x - 1, y=base_y + 1, glyph='B')


# Tail feathers: colors change this far along (crimson, then flame orange, then charcoal), and a
# spark glyph shows past the last
TAIL_ORANGE_FROM: Final = 0.4
TAIL_CHARCOAL_FROM: Final = 0.7
TAIL_SPARK_FROM: Final = 0.92
# Seen this much from behind, each tail feather is two pixels wide
TAIL_BACK_VIEW_WIDE: Final = 0.5
# The tail's strand without a spark
NO_SPARK: Final = 'o'


class TailStrand(BaseModel):
    """One tail feather's path: where it starts, which way it runs and ripples, how far."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    base: Point
    # direction of travel along the feather and the sideways direction of the ripple
    travel: Point
    ripple: Point
    strand: float  # which feather in the fan (-1.5 .. 1.5)
    length: float
    spread: float


def _tail_strand_samples(*, strand: TailStrand, pose: Pose) -> Iterator[tuple[Cell, float]]:
    """Yield each pixel along a tail feather with how far along the feather it is (0..1).

    Yields:
        (pixel, fraction along), a pixel once per step (it may repeat).

    """
    steps = int(strand.length * 2)
    for step in range(steps + 1):
        along = step / steps
        wave = (
            1.1
            * math.sin(2.0 * math.pi * (pose.tail_phase + 0.9 * along + strand.strand * 0.15))
            * (0.3 + 0.7 * along)
        )
        x = (
            strand.base[0]
            + strand.travel[0] * strand.length * along
            + strand.ripple[0] * (wave + strand.spread * along)
        )
        y = (
            strand.base[1]
            + strand.travel[1] * strand.length * along
            + strand.ripple[1] * (wave + strand.strand * 1.0 * along)
            - pose.tail_lift * along
        )
        yield to_cell(x=x, y=y), along


def _tail_glyph(*, along: float, spark: str) -> str:
    """Return a tail feather's glyph at a fraction along it.

    Returns:
        The glyph.

    """
    glyph = '3' if along < TAIL_ORANGE_FROM else ('O' if along < TAIL_CHARCOAL_FROM else '7')
    if along > TAIL_SPARK_FROM and spark != NO_SPARK:
        glyph = spark
    return glyph


def draw_tail(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """A fan of four long tail feathers trailing away from the facing direction.

    Each feather is crimson at the root, flame orange in the middle and charcoal at the tip; the
    two middle feathers end in a spark (yellow, and Lucid cyan). The fan ripples like a flame
    (pose.tail_phase) and is seen end-on, fanned wide, from behind.
    """
    facing = direction_vector(azimuth_degrees=yaw, elevation_degrees=0)
    back_view = max(0.0, -facing[2])  # 1 seen from behind: the fan hangs over the rump
    base = (center[0] - facing[0] * 2.4, center[1] + 3.8 - 2.6 * back_view)
    side_view = abs(facing[0])
    front_view = 1.0 - side_view
    # seen from the front the tail is foreshortened
    reach = 0.62 + 0.38 * side_view + 0.3 * back_view
    feathers = ((-1.5, 6.5, 'o'), (-0.5, 9.0, 'c'), (0.5, 9.0, 'P'), (1.5, 6.5, 'o'))
    for strand_position, feather_length, spark in feathers:
        strand = TailStrand(
            base=base,
            travel=(-facing[0] * 0.95, 0.55 + 0.45 * front_view),
            ripple=(front_view, side_view),
            strand=strand_position,
            length=feather_length * reach,
            spread=strand_position * (1.0 + 1.2 * front_view),
        )
        previous: Cell | None = None
        for cell, along in _tail_strand_samples(strand=strand, pose=pose):
            if cell == previous:
                continue
            glyph = _tail_glyph(along=along, spark=spark)
            canvas.paint(x=cell[0], y=cell[1], glyph=glyph)
            if back_view > TAIL_BACK_VIEW_WIDE:
                # from behind each feather is two pixels wide, and brighter than the body
                canvas.paint(x=cell[0] + 1, y=cell[1], glyph='O' if glyph == '3' else glyph)
                if glyph == '3':
                    canvas.paint(x=cell[0], y=cell[1], glyph='O')
            previous = cell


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
BELLY_HALF_ANGLE: Final = 36.0
# Body feathers: charcoal tips toward the hem, below these rows from the body's center
HEM_TIP_ROW: Final = 1
HEM_BELLY_TIP_ROW: Final = 3
# Charcoal tip light levels (dot with LIGHT): dark below the threshold, mid above
BODY_TIP_DARK: Final = 0.45
# The spine's ember streak: its half width in degrees of azimuth, and its elevations
SPINE_HALF_WIDTH: Final = 13.0
SPINE_BOTTOM: Final = -34.0
SPINE_TOP: Final = 44.0
SPINE_DASH: Final = 3


class BodyView(BaseModel):
    """What a body pixel's glyph depends on besides the pixel: the pose's yaw-derived geometry."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    origin: Cell
    belly_direction: Vector
    belly_cosine: float
    back_azimuth: float
    wing_centers: list[float]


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
        glyph = '8' if elevation < FOLDED_WING_BRIGHT_TIPS else '7'  # charcoal wing tips
    return glyph


def _body_glyph(
    *, cell: Cell, normal: Vector, angles: tuple[float, float], world: Vector, view: BodyView
) -> str:
    """Return a body pixel's glyph before any folded wing: feathers, belly and spine streak.

    Args:
        cell: The pixel.
        normal: Its view-space normal.
        angles: Its normal's azimuth and elevation (``surface_angles``).
        world: Its normal in world space.
        view: The body's geometry for this yaw.

    Returns:
        The glyph.

    """
    x, y = cell
    azimuth, elevation = angles
    origin_y = view.origin[1]
    tipped = scallop_cell(x=x, y=y, origin=view.origin)
    glyph = shade(ramp=FEATHER, normal_view=normal, shift=-2 if tipped else -1)
    if tipped and y >= origin_y + HEM_TIP_ROW:
        glyph = (
            '7' if dot(first=normal, second=LIGHT) < BODY_TIP_DARK else '8'
        )  # charcoal tips toward the hem
    if dot(first=world, second=view.belly_direction) > view.belly_cosine:
        glyph = shade(ramp=BELLY, normal_view=normal, shift=-1 if tipped else 0)
        if tipped and y >= origin_y + HEM_BELLY_TIP_ROW:
            glyph = 'R'
    elif (
        abs(angle_difference(angle=azimuth, reference=view.back_azimuth)) < SPINE_HALF_WIDTH
        and SPINE_BOTTOM < elevation < SPINE_TOP
    ):
        # a dashed ember streak down the spine
        glyph = 'O' if (y - origin_y) % SPINE_DASH == 0 else '5'
    return glyph


def draw_body(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """The torso: scalloped crimson feathers, charcoal tips, glowing belly, folded wings, ring."""
    center_x, center_y = center
    radius_x = BODY_RADII[0] + 0.4 * pose.breath
    radius_y = BODY_RADII[1] + 0.25 * pose.breath
    view = BodyView(
        origin=(round(center_x), round(center_y)),
        belly_direction=direction_vector(azimuth_degrees=yaw, elevation_degrees=-6),
        belly_cosine=math.cos(math.radians(BELLY_HALF_ANGLE)),
        back_azimuth=yaw + 180.0,
        wing_centers=(
            [yaw + FOLDED_WING_AZIMUTH, yaw - FOLDED_WING_AZIMUTH] if pose.wings == 'folded' else []
        ),
    )
    for x, y, normal in ellipsoid_pixels(center=center, radius_x=radius_x, radius_y=radius_y):
        world = view_to_world(vector=normal)
        angles = surface_angles(world=world)
        glyph = _body_glyph(cell=(x, y), normal=normal, angles=angles, world=world, view=view)
        for wing_center in view.wing_centers:
            glyph = _folded_wing_glyph(
                glyph=glyph, cell=(x, y), normal=normal, angles=angles, wing_center=wing_center
            )
        canvas.paint(x=x, y=y, glyph=glyph)
    # a zigzag hem of charcoal-tipped feathers along the bottom edge
    bottom = round(center_y + radius_y) - 1
    for column in range(round(center_x - radius_x) + 1, round(center_x + radius_x)):
        if (column - view.origin[0]) % 2 == 0:
            canvas.paint(x=column, y=bottom + 1, glyph='7')
    draw_power_ring(canvas, yaw=yaw, pose=pose, center=center)


# The power ring shows from this depth toward the viewer, and in full from the second
POWER_RING_VISIBLE: Final = 0.45
POWER_RING_FULL: Final = 0.8
# Gem brightness from which the ring is cyan, and from which its peak is white-hot
POWER_RING_LIT: Final = 0.35
POWER_RING_PEAK: Final = 0.7


def draw_power_ring(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """A small Lucid-cyan power-symbol ring (the reboot mark), on the chest when it faces us."""
    direction = direction_vector(azimuth_degrees=yaw, elevation_degrees=-4)
    screen_x, screen_y, depth = project(
        point=direction,
        center=(center[0], center[1] + 0.6),
        radius_x=BODY_RADII[0],
        radius_y=BODY_RADII[1],
    )
    if depth < POWER_RING_VISIBLE:
        return
    cell_x, cell_y = to_cell(x=screen_x, y=screen_y)
    bright = pose.gem
    body = 'c' if bright > POWER_RING_LIT else 'd'
    peak = 'C' if bright > POWER_RING_PEAK else body
    if depth < POWER_RING_FULL:  # three-quarter view: a thin vertical tick and arc
        canvas.paint(x=cell_x, y=cell_y - 1, glyph=peak)
        canvas.paint(x=cell_x, y=cell_y, glyph=body)
        canvas.paint(x=cell_x, y=cell_y + 1, glyph=body)
        canvas.paint(x=cell_x + 1, y=cell_y + 1, glyph=body)
    else:  # ring with the tick through its gap
        canvas.bitmap(
            rows=[body + peak + body, body + '.' + body, '.' + body + '.'],
            x=cell_x - 1,
            y=cell_y - 1,
        )


# Wing glyph bands across the chord (from the leading edge), and the feather tips' band
WING_LEADING_BAND: Final = 0.12
WING_TIP_DEPTH: Final = 0.12
WING_TIP_FROM: Final = 0.5
# A wing this far toward the viewer (or less) sits behind the body
WING_IN_FRONT_DEPTH: Final = 0.3
# A view this sideways (|sin yaw|) or more draws the wings in the screen plane (``_side_wing``)
SIDE_VIEW: Final = 0.5


def _spread_wing_band(*, chord_fraction: float, edge: float) -> str:
    """Return a spread wing's glyph at a fraction across its chord (charcoal at feather tips).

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
        glyph = '7'  # charcoal feather tips
    return glyph


def _spread_wing(canvas: Canvas, *, yaw: float, pose: Pose, side: int, center: Point) -> None:
    """A spread wing in 3D: a sheet from the shoulder to the tip with a sawtooth trailing edge."""
    for world, chord_fraction, edge in spread_wing_samples(yaw=yaw, pose=pose, side=side):
        view_x, view_y, _ = world_to_view(vector=world)
        # feathers hang in screen space so an edge-on wing keeps a width
        view_y -= chord_fraction * pose.wing_chord * 0.62
        cell = to_cell(x=center[0] + view_x, y=center[1] - view_y)
        glyph = _spread_wing_band(chord_fraction=chord_fraction, edge=edge)
        canvas.paint(x=cell[0], y=cell[1], glyph=glyph)


def _side_wing(canvas: Canvas, *, yaw: float, pose: Pose, side: int, center: Point) -> None:
    """A wing seen from the side: it pivots at the shoulder in the screen plane, like a lever.

    Used for the east-ish and west-ish views, where a true 3D wing would collapse into a thin
    line. Wing angle 90 points straight up, 0 straight back, negative down and back. The wing on
    the far side is drawn a little higher, shorter and darker, so the pair reads as two wings.
    """
    wing = side_wing_shape(yaw=yaw, pose=pose, side=side, center=center)
    for x, y, chord_fraction, edge in side_wing_samples(wing=wing):
        glyph = WING[side_wing_level(chord_fraction=chord_fraction, near=wing.near)]
        if chord_fraction > edge - WING_TIP_DEPTH and chord_fraction > WING_TIP_FROM:
            glyph = '7' if wing.near else '1'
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


CREST_POSITIONS: Final = (-0.9, -0.45, 0.0, 0.45, 0.9)
# A flame tongue's tip stays at this row or below, -15 (the owner's grown look, 2026-11-24:
# fixed, never the canvas's bounds)
FLAME_TOPMOST_ROW: Final = GROWN_LOOK_LOW + 1
FLAME_HEIGHTS: Final = (3.0, 4.5, 6.0, 4.5, 3.0)
# The middle crest tongue's index; tongues count out from it
CREST_MIDDLE: Final = 2
# A flame tongue's progress: white-hot above the first, yellow above the second
FLAME_WHITE_HOT_FROM: Final = 0.88
FLAME_YELLOW_FROM: Final = 0.6


def _project_on_head(*, head: Head, direction: Vector) -> Vector:
    """Return where a direction from the head's center meets its surface, on screen.

    Returns:
        (screen x, screen y, depth toward the viewer).

    """
    return project(
        point=direction, center=head.center, radius_x=HEAD_RADII[0], radius_y=HEAD_RADII[1]
    )


def _flame_samples(
    *, head: Head, pose: Pose, behind: bool, topmost_row: int
) -> Iterator[tuple[Cell, float, bool]]:
    """Yield each pixel of the flame crest's tongues that sit behind the head (or in front).

    A tongue's tip is kept at ``topmost_row`` or below (``FLAME_TOPMOST_ROW``, -15).

    Yields:
        (pixel, progress up the tongue 0..1, whether it is the tongue's last pixel but one).

    """
    facing_x = math.sin(math.radians(head.yaw))
    front_amount = abs(math.cos(math.radians(head.yaw)))
    for index, position in enumerate(CREST_POSITIONS):
        direction = direction_vector(
            azimuth_degrees=head.yaw if position >= 0.0 else head.yaw + 180.0,
            elevation_degrees=90.0 - abs(position) * 56.0,
        )
        base_x, base_y, depth = _project_on_head(head=head, direction=direction)
        if (depth < 0.0) != behind:
            continue
        height = max(2, round(FLAME_HEIGHTS[index] + pose.tuft_lift))
        base_x += (index - CREST_MIDDLE) * 1.3 * front_amount
        for step in range(height + 1):
            progress = step / height
            sway = (
                math.sin(2.0 * math.pi * pose.tail_phase + index * 1.7 - step * 0.6)
                * 1.2
                * progress
            )
            lean = (
                -facing_x * 1.1 * progress + (index - CREST_MIDDLE) * 0.7 * front_amount * progress
            )
            column = round(base_x + lean + sway - 0.5)
            row = max(topmost_row, round(base_y - 0.5) + 1 - step)
            yield (column, row), progress, step == height - 1


def _flames(canvas: Canvas, *, head: Head, pose: Pose, behind: bool) -> None:
    """The flame crest: five tongues along the head's midline, swaying with tail_phase."""
    for (column, row), progress, last_but_one in _flame_samples(
        head=head, pose=pose, behind=behind, topmost_row=FLAME_TOPMOST_ROW
    ):
        if progress > FLAME_WHITE_HOT_FROM:
            canvas.paint(x=column, y=row, glyph='Q')
        elif progress > FLAME_YELLOW_FROM or last_but_one:
            canvas.paint(x=column, y=row, glyph='P')
        else:
            canvas.paint(x=column, y=row, glyph='O')
            canvas.paint(x=column + 1, y=row, glyph='P')


# The eyes: their azimuth either side of the face and base elevation, in degrees
EYE_AZIMUTH: Final = 34.0
EYE_ELEVATION: Final = 3.0
# A side view turns the head this many degrees back toward the viewer
HEAD_TURN_TOWARD_VIEWER: Final = 28.0
# Ellipse distances: inside the first is the socket, inside the second is the charcoal mask
SOCKET_EDGE: Final = 1.0
MASK_EDGE: Final = 2.1
# A socket pixel this far behind the head's facing is not drawn as socket
SOCKET_BACK_LIMIT: Final = -2
# Mask light levels (dot with LIGHT): lit above the first, mid above the second
MASK_LIT: Final = 0.35
MASK_MID: Final = -0.1
# Head feathers: charcoal tips above this elevation, a charcoal nape within this azimuth of the
# back and below this elevation, and lighter below this light level
HEAD_TIP_ELEVATION: Final = 18.0
NAPE_HALF_WIDTH: Final = 62.0
NAPE_TOP: Final = 52.0
NAPE_DARK: Final = 0.4
SCALLOP_PERIOD_HEAD: Final = 3
# Rim and specular fringe: normals this far from the viewer, this lit, facing this way
RIM_DEPTH: Final = 0.42
WARM_RIM_DEPTH: Final = 0.3
WARM_RIM_RIGHT: Final = 0.3
WARM_RIM_DOWN: Final = -0.1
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


def _head_feather_glyph(
    *,
    cell: Cell,
    normal: Vector,
    angles: tuple[float, float],
    head_yaw: float,
    origin: Cell,
) -> str:
    """Return a head pixel's feather glyph: scalloped tips and the charcoal nape.

    Returns:
        The glyph.

    """
    x, y = cell
    azimuth, elevation = angles
    tipped = (
        scallop_cell(x=x, y=y, origin=(origin[0], origin[1] - 1), period=SCALLOP_PERIOD_HEAD)
        and elevation > HEAD_TIP_ELEVATION
    )
    glyph = shade(ramp=FEATHER, normal_view=normal, shift=-2 if tipped else -1)
    nape = (
        abs(angle_difference(angle=azimuth, reference=head_yaw + 180.0)) < NAPE_HALF_WIDTH
        and elevation < NAPE_TOP
    )
    if nape and scallop_cell(x=x, y=y, origin=origin, period=SCALLOP_PERIOD_HEAD):
        # a charcoal-scalloped nape, so the back of the head reads
        glyph = '7' if dot(first=normal, second=LIGHT) < NAPE_DARK else '8'
    return glyph


def _head_rim_glyph(*, glyph: str, normal: Vector) -> str:
    """Return a head pixel's glyph with the warm rim light and specular fringe on feathers.

    Returns:
        The glyph.

    """
    rim = normal[2] < RIM_DEPTH
    if (
        glyph in FEATHER
        and normal[2] < WARM_RIM_DEPTH
        and normal[0] > WARM_RIM_RIGHT
        and normal[1] < WARM_RIM_DOWN
    ):
        return 'h'
    if (
        glyph in FEATHER
        and rim
        and dot(first=normal, second=LIGHT) > SPECULAR_LIGHT
        and normal[1] > SPECULAR_UP
    ):
        return 'g'
    return glyph


def _draw_head_surface(canvas: Canvas, *, head: Head, pose: Pose) -> list[set[Cell]]:
    """Paint the head's feathers, rim light and charcoal mask; return each socket's pixels.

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
        angles = surface_angles(world=world)
        azimuth, elevation = angles
        glyph = _head_feather_glyph(
            cell=(x, y), normal=normal, angles=angles, head_yaw=head_yaw, origin=origin
        )
        for index, side in enumerate((-1, 1)):
            offset_azimuth = angle_difference(
                angle=azimuth, reference=head_yaw + side * EYE_AZIMUTH
            ) * math.cos(math.radians(elevation))
            offset_elevation = elevation - eye_elevation
            # an ellipse socket with a charcoal mask around it
            distance = (offset_azimuth / EYE_HALF_WIDTH) ** 2 + (
                offset_elevation / EYE_HALF_HEIGHT
            ) ** 2
            if (
                distance <= SOCKET_EDGE
                and world[2] * math.cos(math.radians(head_yaw)) > SOCKET_BACK_LIMIT
            ):
                glyph = '6'
                sockets[index].add((x, y))
            elif distance <= MASK_EDGE:
                lit = dot(first=normal, second=LIGHT)
                glyph = '9' if lit > MASK_LIT else ('8' if lit > MASK_MID else '7')
        canvas.paint(x=x, y=y, glyph=_head_rim_glyph(glyph=glyph, normal=normal))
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
            # the lid is crimson feather, not mask
            canvas.paint(x=x, y=y, glyph='2' if y < lid_limit - 1 else '1')
    return open_cells


def _draw_eye_shape(
    canvas: Canvas, *, rows: list[str], center_screen: Vector, open_cells: set[Cell]
) -> None:
    """Stamp an eye shape in a socket, narrower as the socket turns away."""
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
    """Draw each socket's lid, then its glowing ember shape."""
    eye_elevation = EYE_ELEVATION + pose.head_nod
    for index, (side, glyph_name) in enumerate(((-1, pose.eye_left), (1, pose.eye_right))):
        check_eye_name(name=glyph_name, known=eye_glyphs)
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
    """Head: scalloped feathers, charcoal mask with glowing ember eyes, beak, flame crest."""
    # The head turns toward the viewer so side views still show a cheek and an eye.
    head = Head(
        yaw=yaw + pose.head_turn - HEAD_TURN_TOWARD_VIEWER * math.sin(math.radians(yaw)),
        center=center,
    )
    _flames(canvas, head=head, pose=pose, behind=True)
    sockets = _draw_head_surface(canvas, head=head, pose=pose)
    _draw_eyes(canvas, head=head, pose=pose, sockets=sockets, eye_glyphs=eye_glyphs)
    _draw_beak(canvas, head=head, pose=pose)
    _flames(canvas, head=head, pose=pose, behind=False)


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
    then call finalize_canvas(canvas, pose). ``eye_glyphs`` holds the eye shapes the pose's eyes
    may name (a module adds its own to ``EYE_GLYPHS``).

    Returns:
        The canvas.

    """
    pose = pose or Pose()
    yaw = YAW[direction]
    canvas = Canvas(settings=CANVAS_SETTINGS)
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


EMBER_COLUMNS: Final = (5.0, 26.0, 8.0, 24.0)
# Embers: fewer below this strength; yellow while young, orange in the middle, dim red when old
EMBERS_OFF_BELOW: Final = 0.05
FEW_EMBERS_BELOW: Final = 0.6
EMBER_YELLOW_UNTIL: Final = 0.3
EMBER_ORANGE_UNTIL: Final = 0.65
EMBER_CELLS_OVER: Final = frozenset({KEY, 'H', 'I'})


def draw_embers(canvas: Canvas, pose: Pose) -> None:
    """Sparks drifting up beside the owl.

    They loop with tail_phase, burn from yellow to dim red, and only land on empty or glow
    cells, so they never cover the owl.
    """
    if pose.embers <= EMBERS_OFF_BELOW:
        return
    count = 2 if pose.embers < FEW_EMBERS_BELOW else 4
    for index in range(count):
        progress = (pose.tail_phase + index / 4.0) % 1.0
        x = round(EMBER_COLUMNS[index] + 1.5 * math.sin(2.0 * math.pi * (progress + index * 0.37)))
        y = round(27.0 - 22.0 * progress)
        glyph = (
            'P'
            if progress < EMBER_YELLOW_UNTIL
            else ('O' if progress < EMBER_ORANGE_UNTIL else 'R')
        )
        if canvas.get(x=x, y=y) in EMBER_CELLS_OVER:
            canvas.paint(x=x, y=y, glyph=glyph)


def finalize_canvas(canvas: Canvas, pose: Pose | None = None) -> None:
    """Outline, halo and ground shadow. Call once, after any props have been drawn."""
    pose = pose or Pose()
    canvas.outline()
    canvas.halo(strength=pose.glow)
    draw_embers(canvas, pose)
    draw_shadow(canvas, center_x=SHADOW_CENTER_X + pose.shadow_offset_x, scale=pose.shadow)


def owl_rows(direction: str, pose: Pose | None = None) -> list[str]:
    """Convenience: the finished frame as its rows of glyphs.

    Returns:
        The rows.

    """
    return draw_owl(direction, pose).rows()
