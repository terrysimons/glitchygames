"""Lich: palette and drawing API for the glyph-grid owl.

Design: an undead sorcerer owl, spooky-cute. A round bone-white mask over a hood of near-black
violet feathers, two bone ear horns, big hollow eye sockets with small spectral pupils, a tiny
amber beak, a ragged tattered robe hem and tail, and a glowing phylactery chip (its soul) on
the chest in spectral violet-white with a Lucid-cyan core. A pale violet outline and halo keep
the dark body readable on a dark blue background.

Everything is a function of a yaw angle. The body and head are shaded ellipsoids lit from the
upper left, and every part (mask, sockets, chip, wings, beak, horns, spine) is placed on the
sphere by angle, so the eight directions come from one code path and cannot drift apart. The
structure follows Hertz's owl.py (same sheet format and pose model); the drawing is Lich's own.

Conventions: x grows right, y grows down, the figure is drawn in the square 0 to 31, and a frame
is a list of strings of glyphs, the owl's FRAME in size (the figure at its center).
"""

from __future__ import annotations

import math
from types import MappingProxyType
from typing import TYPE_CHECKING, Final, Literal

from pydantic import BaseModel, ConfigDict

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
    TRANSPARENCY_KEY,
    OwlFrame,
    reserved_module_glyphs,
)

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

# Facing angle in degrees. 0 faces the viewer; +90 faces screen right (east); 180 faces away.
YAW: Final = {name: index * 45.0 for index, name in enumerate(DIRECTIONS)}
KEY: Final = TRANSPARENCY_KEY

# glyph: (red, green, blue, alpha). Near-black violet body, bone mask, spectral violet glow.
PALETTE: Final[Mapping[str, tuple[int, int, int, int]]] = MappingProxyType({
    KEY: (255, 0, 255, 255),  # transparency key
    'o': (118, 100, 178, 255),  # outline: pale violet so the dark body reads on dark blue
    # feather ramp, dark to light (hood and robe)
    '1': (16, 12, 32, 255),
    '2': (30, 22, 58, 255),
    '3': (46, 34, 86, 255),
    '4': (68, 50, 118, 255),
    '5': (98, 78, 156, 255),
    # bone mask ramp, dark to light
    '6': (88, 80, 110, 255),
    '7': (150, 140, 160, 255),
    '8': (214, 206, 200, 255),
    '9': (250, 244, 228, 255),
    # robe front ramp, dark to light (plum)
    'a': (42, 28, 74, 255),
    'b': (64, 46, 104, 255),
    'e': (92, 70, 142, 255),
    'f': (128, 104, 180, 255),
    # wing ramp (violet, lit edge)
    'k': (36, 24, 70, 255),
    'K': (62, 44, 112, 255),
    'n': (98, 74, 158, 255),
    'N': (142, 118, 204, 255),
    # small highlights
    'g': (204, 194, 236, 255),  # pale lavender (specular fringe, tears)
    'G': (246, 242, 255, 255),  # specular
    'h': (126, 104, 206, 255),  # cool rim
    # bone-gray stand (idea wisp)
    'y': (176, 170, 186, 255),
    'Y': (100, 96, 120, 255),
    'Z': (232, 230, 240, 255),
    # spectral violet-white (pupils, chip)
    'O': (160, 112, 255, 255),  # glow
    'P': (210, 188, 255, 255),  # hot
    'Q': (246, 240, 255, 255),  # white-hot
    'R': (98, 52, 192, 255),  # deep violet
    'S': (14, 8, 26, 255),  # eye socket, hollow
    'H': (170, 120, 255, 60),  # halo near
    'I': (170, 120, 255, 28),  # halo far
    # Lucid cyan
    'c': (79, 227, 255, 255),
    'C': (214, 252, 255, 255),
    'd': (24, 110, 140, 255),
    # beak and feet (dusty amber)
    'B': (204, 152, 84, 255),
    't': (122, 80, 46, 255),
    # ground shadow
    'z': (0, 0, 0, 96),
    'x': (0, 0, 0, 48),
})

# Soft glyphs are not part of the silhouette: no outline is drawn around them.
SOFT_GLYPHS: Final = frozenset('HIzx')
# This owl's frame: every frame's size, its figure (0 to 31 on both axes) at the center
FRAME: Final = OwlFrame(width=36, height=40)
# The glyphs this owl's canvas paints with
CANVAS_SETTINGS: Final = CanvasSettings(frame=FRAME, transparency_key=KEY, soft_glyphs=SOFT_GLYPHS)

EYE_HALF_WIDTH: Final = 17.0  # degrees of azimuth
EYE_HALF_HEIGHT: Final = 25.0  # degrees of elevation
FEATHER: Final = '12345'
MASK: Final = '6789'
BELLY: Final = 'abef'
WING: Final = 'kKnN'

# The 8 characters reserved for each module's own colors
MODULE_GLYPHS: Final = MappingProxyType(reserved_module_glyphs(palette=PALETTE))

type Cell = tuple[int, int]
# The eye styles a pose may name (the owl's own, its emotes' extra shapes, and '' for a dark
# socket); an unknown one is refused, never drawn as something else
type EyeStyle = Literal[
    'sine',
    'sine_fast',
    'sine_slow',
    'sine_low',
    'square',
    'square_fast',
    'spike',
    'spike_fast',
    'blip',
    'flat',
    'open',
    'wide',
    'half',
    'dot',
    'bar',
    'line',
    'plus',
    'x',
    'caret',
    'arc_up',
    'arc_down',
    'bang',
    'question',
    'spiral',
    'star',
    'z',
    'heart',
    'sad_small',
    'joy',
    'laugh_left',
    'laugh_right',
    'sad',
    'one_based',
    'glare_left',
    'glare_right',
    'glare_hot_left',
    'glare_hot_right',
    '',
]
type WingStyle = Literal['folded', 'spread', 'none']
type Point = tuple[float, float]
type Vector = tuple[float, float, float]


# --------------------------------------------------------------------------------------
# Geometry helpers
# --------------------------------------------------------------------------------------


def pick(*, ramp: str, brightness: float) -> str:
    """Pick a ramp glyph for brightness 0..1.

    Returns:
        The glyph.

    """
    index = min(len(ramp) - 1, max(0, int(brightness * len(ramp))))
    return ramp[index]


# --------------------------------------------------------------------------------------
# Eye shapes drawn on the screens (3 wide, 5 tall, centered): 'O' trace, 'P' hot, 'Q' white-hot.
# --------------------------------------------------------------------------------------
EYE_GLYPHS: Final[Mapping[str, list[str]]] = {
    'open': ['...', 'OPO', 'PQP', 'OPO', '...'],
    'wide': ['OPO', 'PQP', 'QQQ', 'PQP', 'OPO'],
    'half': ['...', '...', 'OPO', 'PQP', '...'],
    'dot': ['...', '...', '.Q.', '...', '...'],
    'bar': ['...', '...', 'PPP', '...', '...'],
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
    'sad_small': ['...', '...', '.O.', 'OPO', '.O.'],
}
# Names used by the shared pose code, mapped to Lich's pupil shapes.
EYE_ALIASES: Final[Mapping[str, str]] = {
    'sine': 'open',
    'sine_fast': 'open',
    'sine_slow': 'half',
    'sine_low': 'sad_small',
    'square': 'wide',
    'square_fast': 'wide',
    'spike': 'star',
    'spike_fast': 'star',
    'blip': 'dot',
    'flat': 'line',
}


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
    eye_left: EyeStyle = 'sine'  # a name in EYE_GLYPHS or EYE_ALIASES, or '' for a dark socket
    eye_right: EyeStyle = 'sine'
    eye_phase: float = 0.0  # scrolls the waveform (0..1 is one full cycle)
    eye_lid: float = 0.0  # 0 open .. 1 closed (lid comes down from the top)
    eye_look_azimuth: float = 0.0  # degrees the screens glance
    eye_look_elevation: float = 0.0
    beak_open: int = 0  # pixels of lower beak shown
    wings: WingStyle = 'folded'  # 'folded', 'spread' or 'none'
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
    gem: float = 0.7  # chest chip brightness 0..1
    tuft_lift: float = 0.0  # horns: pixels added to their height (negative lowers)
    tail_phase: float = 0.0  # the tail wave scrolls with this (0..1 is one full cycle)
    tail_lift: float = 0.0  # tail pixels raised at the tip


# --------------------------------------------------------------------------------------
# Parts
# --------------------------------------------------------------------------------------
BODY_CENTER: Final = (16.0, 20.2)
BODY_RADII: Final = (5.4, 6.2)
HEAD_CENTER: Final = (16.0, 11.4)
HEAD_RADII: Final = (8.4, 6.8)
SHADOW_CENTER_X: Final = 16.0
SHADOW_CENTER_Y: Final = 30.8
# Shadow pixels whose ellipsoid normal points this much toward the viewer are the darker ring
SHADOW_CORE: Final = 0.55
# A view this much sideways or less shows the feet from the front or back: a second toe
FRONT_FOOT_VIEW: Final = 0.4
# Tail feathers: their color changes this far along, and the bone tip shows past the second
TAIL_LIGHTER_FROM: Final = 0.55
TAIL_TIP_FROM: Final = 0.8
# A tail seen this much from the front (or more) is two pixels wide sideways, else downward
TAIL_FRONT_VIEW: Final = 0.5


def stripe_cell(*, x: int, y: int, origin: Cell, period: int = 4) -> bool:
    """True on the sparse diagonal flecks that make the hood and robe look tattered.

    Returns:
        Whether the pixel is on a fleck.

    """
    origin_x, origin_y = origin
    return ((x - origin_x) + 2 * (y - origin_y)) % (period + 2) == 0


def draw_shadow(canvas: Canvas, *, center_x: float, scale: float = 1.0) -> None:
    """Soft two-ring ground shadow in the last rows. Paints empty pixels only."""
    if scale <= HALO_THRESHOLD:
        return
    for x, y, normal in ellipsoid_pixels(
        center=(center_x, SHADOW_CENTER_Y), radius_x=7.0 * scale, radius_y=1.9 * scale
    ):
        canvas.paint(x=x, y=y, glyph='z' if normal[2] > SHADOW_CORE else 'x', only_empty=True)


def draw_feet(canvas: Canvas, *, yaw: float, pose: Pose, center_x: float, bottom: int = 27) -> None:
    """Two thin amber feet. Toes point where the owl faces. Draw before the body."""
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


def _tail_strand_samples(*, strand: TailStrand, pose: Pose) -> Iterator[tuple[Cell, float]]:
    """Yield each pixel along a tail strand with how far along the strand it is (0..1).

    Yields:
        (pixel, fraction along), a pixel once per step (it may repeat).

    """
    steps = int(strand.length * 2)
    for step in range(steps + 1):
        along = step / steps
        wave = 0.9 * math.sin(2.0 * math.pi * (0.8 * along + pose.tail_phase)) * (0.3 + 0.7 * along)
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
        yield to_cell(x=x, y=y), along


def draw_tail(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """Three ragged tail feathers trailing away from the facing direction, tipped with bone.

    The feathers sway a little (pose.tail_phase scrolls it) and are two pixels wide so they
    read from behind. The middle one is the longest.
    """
    facing = direction_vector(azimuth_degrees=yaw, elevation_degrees=0)
    base = (center[0] - facing[0] * 2.6, center[1] + 3.6)
    side_view = abs(facing[0])
    front_view = 1.0 - side_view
    reach = 0.65 + 0.35 * side_view
    sideways = (1, 0) if front_view > TAIL_FRONT_VIEW else (0, 1)
    for strand_index, length, tip_glyph in (
        (-1, 6.0 * reach, '7'),
        (0, 8.0 * reach, '8'),
        (1, 6.0 * reach, '7'),
    ):
        strand = TailStrand(
            base=base,
            travel=(-facing[0] * 0.95, 0.5 + 0.5 * front_view),
            ripple=(front_view, side_view),
            strand=strand_index,
            length=length,
            spread=strand_index * (1.2 + 1.8 * front_view),
        )
        previous: Cell | None = None
        for cell, along in _tail_strand_samples(strand=strand, pose=pose):
            if cell == previous:
                continue
            previous = cell
            near_root = along < TAIL_LIGHTER_FROM
            canvas.paint(x=cell[0], y=cell[1], glyph='3' if near_root else '4')
            canvas.paint(
                x=cell[0] + sideways[0], y=cell[1] + sideways[1], glyph='2' if near_root else '3'
            )
            if along > TAIL_TIP_FROM:
                canvas.paint(x=cell[0], y=cell[1], glyph=tip_glyph)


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
    if elevation < FOLDED_WING_TIPS and (cell[0] + cell[1]) % 2 == 0:
        glyph = '8' if elevation < FOLDED_WING_BRIGHT_TIPS else '7'
    return glyph


def draw_body(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """The torso: dark violet robe, plum front, folded wings, ragged hem, spine, chest chip."""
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
        fleck = 1 if stripe_cell(x=x, y=y, origin=origin) else 0
        glyph = shade(ramp=FEATHER, normal_view=normal, shift=fleck)
        if dot(first=world, second=belly_direction) > belly_cosine:
            glyph = shade(ramp=BELLY, normal_view=normal, shift=fleck)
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
    # a ragged hem: pointed robe tatters of uneven length along the bottom edge
    bottom = round(center_y + radius_y) - 1
    for column in range(round(center_x - radius_x) + 1, round(center_x + radius_x)):
        offset = (column - origin[0]) % 3
        if offset == 0:
            canvas.paint(x=column, y=bottom + 1, glyph='2')
            canvas.paint(x=column, y=bottom + 2, glyph='1')
        elif offset == 1:
            canvas.paint(x=column, y=bottom + 1, glyph='2')
    draw_spine(canvas, yaw=yaw, center=center, radii=(radius_x, radius_y))
    draw_chest_chip(canvas, yaw=yaw, pose=pose, center=center)


# The spine's vertebrae show from this depth toward the viewer, and larger from the second
SPINE_VISIBLE: Final = 0.3
SPINE_FACING: Final = 0.7
# (elevation, size) of each vertebra
VERTEBRAE: Final = ((34.0, 2), (16.0, 2), (-2.0, 3), (-20.0, 2))


def draw_spine(canvas: Canvas, *, yaw: float, center: Point, radii: Point) -> None:
    """Pale vertebrae down the back, so the back views have a face of their own."""
    for elevation, size in VERTEBRAE:
        direction = direction_vector(azimuth_degrees=yaw + 180.0, elevation_degrees=elevation)
        screen_x, screen_y, depth = project(
            point=direction, center=center, radius_x=radii[0], radius_y=radii[1]
        )
        if depth < SPINE_VISIBLE:
            continue
        cell_x, cell_y = to_cell(x=screen_x, y=screen_y)
        half = size // 2 if depth > SPINE_FACING else 0
        for offset in range(-half, size - half):
            canvas.paint(
                x=cell_x + offset,
                y=cell_y,
                glyph='7' if offset < size - half - 1 or size == 1 else '6',
            )
        canvas.paint(x=cell_x, y=cell_y - 1, glyph='8' if depth > SPINE_FACING else '7')


CHIP: Final = [
    '.O.O.',
    'OPQPO',
    '.QcQ.',
    'OPQPO',
    '.O.O.',
]
# The chip shows from this depth toward the viewer, and in full from the second
CHIP_VISIBLE: Final = 0.5
CHIP_FULL: Final = 0.8
# Gem brightness from which the core is cyan, below which the chip burns low, and from which its
# white-hot glyphs are at full
CHIP_CORE_LIT: Final = 0.3
CHIP_LOW: Final = 0.35
CHIP_FULL_BRIGHT: Final = 0.7
CHIP_DIM_GLYPHS: Final = {'Q': 'O', 'P': 'O', 'O': 'R'}


def draw_chest_chip(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """The phylactery chip (Lich's soul) on the chest: spectral violet-white with a cyan core.

    pose.gem 0..1 sets how bright it burns. It narrows as the chest turns away.
    """
    direction = direction_vector(azimuth_degrees=yaw, elevation_degrees=-4)
    screen_x, screen_y, depth = project(
        point=direction,
        center=(center[0], center[1] + 1.0),
        radius_x=BODY_RADII[0],
        radius_y=BODY_RADII[1],
    )
    if depth < CHIP_VISIBLE:
        return
    columns = [0, 1, 2, 3, 4] if depth > CHIP_FULL else [1, 2, 3]
    left = round(screen_x - len(columns) / 2.0)
    top = round(screen_y - 2.5)
    bright = pose.gem
    for row_index, row in enumerate(CHIP):
        for place, column in enumerate(columns):
            glyph = row[column]
            if glyph == '.':
                continue
            if glyph == 'c':
                glyph = 'c' if bright > CHIP_CORE_LIT else 'd'
            elif bright < CHIP_LOW:
                glyph = CHIP_DIM_GLYPHS[glyph]
            elif bright < CHIP_FULL_BRIGHT and glyph == 'Q':
                glyph = 'P'
            canvas.paint(x=left + place, y=top + row_index, glyph=glyph)


# Wing glyph bands across the chord (from the leading edge), and the feather tips' band
WING_LEADING_BAND: Final = 0.12
WING_TIP_DEPTH: Final = 0.12
WING_TIP_FROM: Final = 0.5
# A wing this far toward the viewer (or less) sits behind the body
WING_IN_FRONT_DEPTH: Final = 0.3
# A view this sideways (|sin yaw|) or more draws the wings in the screen plane (``_side_wing``)
SIDE_VIEW: Final = 0.5


def _spread_wing_band(*, chord_fraction: float, edge: float) -> str:
    """Return a spread wing's glyph at a fraction across its chord (bone at feather tips).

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
        glyph = '8'  # bone feather tips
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
            glyph = '8' if wing.near else '7'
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


def _project_on_head(*, head: Head, direction: Vector) -> Vector:
    """Return where a direction from the head's center meets its surface, on screen.

    Returns:
        (screen x, screen y, depth toward the viewer).

    """
    return project(
        point=direction, center=head.center, radius_x=HEAD_RADII[0], radius_y=HEAD_RADII[1]
    )


# The horns: how far out from the face they stand and up from the brow, in degrees; the height
# they have before ``Pose.tuft_lift``; the steps that get a second, outer shade
HORN_AZIMUTH: Final = 58.0
HORN_ELEVATION: Final = 56.0
HORN_HEIGHT: Final = 4
HORN_MINIMUM_STEPS: Final = 2
HORN_OUTER_STEPS: Final = 2


def _draw_horn(canvas: Canvas, *, base: Vector, head: Head, height: int) -> None:
    """Draw one bone horn climbing from a base point, leaning outward more and more."""
    base_x, base_y, _ = base
    outward = 1 if base_x >= head.center[0] else -1
    start_x, start_y = round(base_x - 0.5), round(base_y - 0.5) + 1
    for step in range(max(HORN_MINIMUM_STEPS, height)):
        lean = (step + 1) // 2
        x, y = start_x + outward * lean, max(1, start_y - step)
        glyph = '9' if step == height - 1 else ('8' if step > 0 else '7')
        canvas.paint(x=x, y=y, glyph=glyph)
        canvas.paint(x=x - outward, y=y, glyph='7' if step < height - 1 else '8')
        if step < HORN_OUTER_STEPS:
            canvas.paint(x=x - 2 * outward, y=y, glyph='6')


def _spikes(canvas: Canvas, *, head: Head, pose: Pose, behind: bool) -> None:
    """Two thick bone ear horns, curving outward, on the upper sides of the head."""
    height = HORN_HEIGHT + round(pose.tuft_lift)
    for side in (-1, 1):
        direction = direction_vector(
            azimuth_degrees=head.yaw + side * HORN_AZIMUTH, elevation_degrees=HORN_ELEVATION
        )
        base = _project_on_head(head=head, direction=direction)
        if (base[2] < 0.0) != behind:
            continue
        _draw_horn(canvas, base=base, head=head, height=height)


# The screens: their azimuth either side of the face and base elevation, in degrees
EYE_AZIMUTH: Final = 33.0
EYE_ELEVATION: Final = 4.0
# A side view turns the head this many degrees back toward the viewer
HEAD_TURN_TOWARD_VIEWER: Final = 28.0
# The mask: a rounded bone face (half width and half height in degrees, a rim toward its edge
# that is darker, and the face's reach around the head), with a hairline crack in the brow
MASK_HALF_WIDTH: Final = 78.0
MASK_HALF_HEIGHT: Final = 44.0
MASK_RIM: Final = 0.8
MASK_RIM_DARKENING: Final = 0.3
FACE_REACH: Final = 88.0
CRACK_HALF_WIDTH: Final = 4.0
CRACK_BOTTOM: Final = 24.0
CRACK_TOP: Final = 44.0
# Rim and specular fringe: normals this far from the viewer, this lit, facing this way
RIM_DEPTH: Final = 0.42
COOL_RIM_DEPTH: Final = 0.3
COOL_RIM_RIGHT: Final = 0.3
COOL_RIM_DOWN: Final = -0.1
SPECULAR_LIGHT: Final = 0.62
SPECULAR_UP: Final = 0.15
# A socket this far toward the viewer (or less) gets no pupil
SOCKET_VISIBLE: Final = 0.3
# The beak shows from this depth; facing the viewer from the second; a longer wedge below the third
BEAK_VISIBLE: Final = 0.15
BEAK_FACING: Final = 0.7
BEAK_PROFILE: Final = 0.45
# Above any row: the lid limit of an open eye
NO_LID: Final = -99
# The hood rune shows from this depth toward the viewer, and wider from the second
RUNE_VISIBLE: Final = 0.45
RUNE_WIDE: Final = 0.75


def _mask_glyph(*, glyph: str, normal: Vector, azimuth: float, elevation: float, yaw: float) -> str:
    """Return a head pixel's glyph where the bone mask covers it (else the glyph it had).

    Args:
        glyph: The pixel's glyph so far.
        normal: Its view-space normal.
        azimuth: Its normal's azimuth, in degrees.
        elevation: Its normal's elevation, in degrees.
        yaw: The head's yaw.

    Returns:
        The glyph.

    """
    around = angle_difference(angle=azimuth, reference=yaw)
    mask_azimuth = around * math.cos(math.radians(elevation))
    mask_distance = (mask_azimuth / MASK_HALF_WIDTH) ** 2 + (elevation / MASK_HALF_HEIGHT) ** 2
    if mask_distance > 1.0 or abs(around) >= FACE_REACH:
        return glyph
    brightness = (
        0.5
        + 0.7 * max(0.0, dot(first=normal, second=LIGHT))
        - (MASK_RIM_DARKENING if mask_distance > MASK_RIM else 0.0)
    )
    if abs(mask_azimuth) < CRACK_HALF_WIDTH and CRACK_BOTTOM < elevation < CRACK_TOP:
        return '6'  # a hairline crack in the brow
    return pick(ramp=MASK, brightness=brightness)


def _socket_indexes(
    *, azimuth: float, elevation: float, yaw: float, eye_elevation: float
) -> list[int]:
    """Return which sockets (0 left, 1 right) a head pixel lies in.

    Returns:
        The sockets' indexes.

    """
    if abs(angle_difference(angle=azimuth, reference=yaw)) >= FACE_REACH:
        return []
    indexes: list[int] = []
    for index, side in enumerate((-1, 1)):
        offset_azimuth = angle_difference(
            angle=azimuth, reference=yaw + side * EYE_AZIMUTH
        ) * math.cos(math.radians(elevation))
        offset_elevation = elevation - eye_elevation
        distance = (
            abs(offset_azimuth / EYE_HALF_WIDTH) ** 3 + abs(offset_elevation / EYE_HALF_HEIGHT) ** 3
        )
        if distance <= 1.0:
            indexes.append(index)
    return indexes


def _rim_glyph(*, glyph: str, normal: Vector) -> str:
    """Return a feather pixel's glyph with the cool rim light or the specular fringe on it.

    Returns:
        The glyph.

    """
    if glyph not in FEATHER:
        return glyph
    if normal[2] < COOL_RIM_DEPTH and normal[0] > COOL_RIM_RIGHT and normal[1] < COOL_RIM_DOWN:
        return 'h'
    if (
        normal[2] < RIM_DEPTH
        and dot(first=normal, second=LIGHT) > SPECULAR_LIGHT
        and normal[1] > SPECULAR_UP
    ):
        return 'g'
    return glyph


def _draw_head_surface(canvas: Canvas, *, head: Head, pose: Pose) -> list[set[Cell]]:
    """Paint the head's hood, bone mask and sockets; return each socket's pixels.

    Returns:
        The left and right sockets' pixels.

    """
    origin = (round(head.center[0]), round(head.center[1]))
    eye_elevation = EYE_ELEVATION + pose.head_nod
    sockets: list[set[Cell]] = [set(), set()]
    for x, y, normal in ellipsoid_pixels(
        center=head.center, radius_x=HEAD_RADII[0], radius_y=HEAD_RADII[1]
    ):
        world = view_to_world(vector=normal)
        azimuth, elevation = surface_angles(world=world)
        fleck = 1 if stripe_cell(x=x, y=y, origin=origin, period=5) else 0
        glyph = shade(ramp=FEATHER, normal_view=normal, shift=fleck)
        glyph = _mask_glyph(
            glyph=glyph, normal=normal, azimuth=azimuth, elevation=elevation, yaw=head.yaw
        )
        for index in _socket_indexes(
            azimuth=azimuth, elevation=elevation, yaw=head.yaw, eye_elevation=eye_elevation
        ):
            glyph = 'S'
            sockets[index].add((x, y))
        canvas.paint(x=x, y=y, glyph=_rim_glyph(glyph=glyph, normal=normal))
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
    """Stamp a pupil shape in a socket, narrower as the socket turns away."""
    depth = center_screen[2]
    width = max(1, min(EYE_SHAPE_WIDTH, round(EYE_SHAPE_WIDTH * depth * 1.1)))
    columns = EYE_SHAPE_COLUMNS[width]
    squashed = [''.join(row[column] for column in columns) for row in rows]
    left = round(center_screen[0] - width / 2.0)
    top_row = round(center_screen[1] - EYE_SHAPE_HALF_HEIGHT)
    canvas.bitmap(rows=squashed, x=left, y=top_row, clip=open_cells)


def _draw_pupils(
    canvas: Canvas,
    *,
    head: Head,
    pose: Pose,
    sockets: list[set[Cell]],
    eye_glyphs: Mapping[str, list[str]],
) -> None:
    """Draw each socket's lid, then its pupil shape."""
    eye_elevation = EYE_ELEVATION + pose.head_nod
    for index, (side, eye_name) in enumerate(((-1, pose.eye_left), (1, pose.eye_right))):
        eye_direction = direction_vector(
            azimuth_degrees=head.yaw + side * EYE_AZIMUTH + pose.eye_look_azimuth,
            elevation_degrees=eye_elevation + pose.eye_look_elevation,
        )
        center_screen = _project_on_head(head=head, direction=eye_direction)
        socket = sockets[index]
        if not socket or center_screen[2] < SOCKET_VISIBLE:
            continue
        open_cells = _close_lid(canvas, socket=socket, lid=pose.eye_lid)
        shape_name = EYE_ALIASES.get(eye_name, eye_name)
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
        canvas.paint(x=cell_x, y=cell_y + 2 + gap, glyph='S')
        canvas.paint(x=cell_x - 1, y=cell_y + 2 + gap, glyph='S')


def draw_hood_rune(canvas: Canvas, *, head: Head) -> None:
    """A small spectral rune on the back of the hood, so the head has a back."""
    direction = direction_vector(azimuth_degrees=head.yaw + 180.0, elevation_degrees=18.0)
    screen_x, screen_y, depth = _project_on_head(head=head, direction=direction)
    if depth < RUNE_VISIBLE:
        return
    cell_x, cell_y = to_cell(x=screen_x, y=screen_y)
    width = 1 if depth < RUNE_WIDE else 2
    for offset in range(-width, width + 1):
        canvas.paint(x=cell_x + offset, y=cell_y, glyph='O')
    canvas.paint(x=cell_x, y=cell_y - 1, glyph='P')
    canvas.paint(x=cell_x, y=cell_y + 1, glyph='P')


def draw_head(
    canvas: Canvas, *, yaw: float, pose: Pose, center: Point, eye_glyphs: Mapping[str, list[str]]
) -> None:
    """Head: dark violet hood, bone mask, hollow sockets with spectral pupils, beak, horns."""
    # The head turns toward the viewer so side views still show a cheek and a socket.
    head = Head(
        yaw=yaw + pose.head_turn - HEAD_TURN_TOWARD_VIEWER * math.sin(math.radians(yaw)),
        center=center,
    )
    _spikes(canvas, head=head, pose=pose, behind=True)
    sockets = _draw_head_surface(canvas, head=head, pose=pose)
    _draw_pupils(canvas, head=head, pose=pose, sockets=sockets, eye_glyphs=eye_glyphs)
    _draw_beak(canvas, head=head, pose=pose)
    draw_hood_rune(canvas, head=head)
    _spikes(canvas, head=head, pose=pose, behind=False)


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
    then call finalize_canvas(canvas, pose). ``eye_glyphs`` holds the pupil shapes the pose's eyes
    may name (a module passes its own, built from ``EYE_GLYPHS``).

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


def finalize_canvas(canvas: Canvas, pose: Pose | None = None) -> None:
    """Outline, halo and ground shadow. Call once, after any props have been drawn."""
    pose = pose or Pose()
    canvas.outline()
    canvas.halo(strength=pose.glow)
    draw_shadow(canvas, center_x=SHADOW_CENTER_X + pose.shadow_offset_x, scale=pose.shadow)


def owl_rows(direction: str, pose: Pose | None = None) -> list[str]:
    """Convenience: the finished frame as its rows of glyphs.

    Returns:
        The rows.

    """
    return draw_owl(direction, pose).rows()
