"""Puca: palette and drawing API for the glyph-grid owl.

Design: a sleek, upright, ink-black owl, the folklore trickster. Black feathers with an indigo
sheen and a staggered scale texture, a faintly lighter face mask, two glowing gold eyes with
horizontal goat pupils under a lopsided, grinning brow, small ear tufts, a fan of five black tail
feathers tipped with gold, and a Lucid-cyan crescent moon on the chest. Its other shapes show as
hints (pose.hare, pose.goat, pose.mane): the tufts stretch into hare ears, small bone goat
horns curl out, a horse's silver mane streams from the crown and down the nape.

Everything is a function of a yaw angle. The body and head are shaded ellipsoids lit from the
upper left, and every part (eyes, markings, wings, beak, ears) is placed on the sphere by angle,
so the eight directions come from one code path and cannot drift apart. The structure follows
the earlier owls' owl.py (same sheet format and pose model, adapted from Hertz); the drawing is
Puca's own.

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
    TRANSPARENCY_KEY,
    OwlFrame,
    reserved_module_glyphs,
)

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

# Facing angle in degrees. 0 faces the viewer; +90 faces screen right (east); 180 faces away.
YAW: Final = {name: index * 45.0 for index, name in enumerate(DIRECTIONS)}
KEY: Final = TRANSPARENCY_KEY
OUTLINE: Final = 'o'

# glyph: (red, green, blue, alpha). Ink-black feathers with an indigo sheen, glowing gold eyes.
PALETTE: Final[Mapping[str, tuple[int, int, int, int]]] = MappingProxyType({
    KEY: (255, 0, 255, 255),  # transparency key
    'o': (4, 4, 14, 255),  # outline
    # feather ramp, dark to light (ink black with an indigo sheen)
    '1': (10, 10, 20, 255),
    '2': (22, 22, 40, 255),
    '3': (38, 40, 70, 255),
    '4': (58, 62, 102, 255),
    '5': (92, 100, 148, 255),
    '6': (30, 14, 2, 255),  # eye socket, burnt dark
    # horn (bone) ramp, dark to light
    '7': (96, 84, 68, 255),
    '8': (170, 154, 122, 255),
    '9': (228, 216, 184, 255),
    # belly ramp, dark to light (smoky lavender-gray)
    'a': (28, 28, 50, 255),
    'b': (46, 48, 80, 255),
    'e': (72, 76, 112, 255),
    'f': (108, 116, 156, 255),
    # wing ramp (blue-slate with a silver sheen) and mane silver
    'k': (26, 30, 60, 255),
    'K': (44, 54, 98, 255),
    'n': (70, 88, 142, 255),
    'N': (132, 156, 208, 255),
    # small highlights
    'g': (160, 180, 236, 255),  # pale blue (specular fringe, tears)
    'G': (238, 244, 255, 255),  # specular
    'h': (80, 150, 236, 255),  # cool rim
    # nickel (idea bulb base)
    'y': (176, 182, 202, 255),
    'Y': (100, 106, 132, 255),
    'Z': (232, 236, 248, 255),
    # glowing gold (eyes, feather tips)
    'O': (255, 196, 36, 255),  # gold
    'P': (255, 232, 120, 255),  # hot
    'Q': (255, 251, 215, 255),  # white-hot
    'R': (190, 118, 12, 255),  # deep amber
    'S': (58, 30, 4, 255),  # pupil, unlit
    'H': (255, 190, 40, 56),  # halo near
    'I': (255, 190, 40, 24),  # halo far
    # Lucid cyan
    'c': (79, 227, 255, 255),
    'C': (214, 252, 255, 255),
    'd': (24, 110, 140, 255),
    # beak and feet (old gold)
    'B': (222, 168, 44, 255),
    't': (128, 86, 18, 255),
    # ground shadow
    'z': (0, 0, 0, 96),
    'x': (0, 0, 0, 48),
})


# Soft glyphs are not part of the silhouette: no outline is drawn around them.
SOFT_GLYPHS: Final = frozenset('HIzx')
# This owl's frame: every frame's size, its figure (0 to 31 on both axes) at the center
FRAME: Final = OwlFrame(width=38, height=46)
# The glyphs this owl's canvas paints with
CANVAS_SETTINGS: Final = CanvasSettings(frame=FRAME, transparency_key=KEY, soft_glyphs=SOFT_GLYPHS)

EYE_HALF_WIDTH: Final = 21.0  # degrees of azimuth
EYE_HALF_HEIGHT: Final = 36.0  # degrees of elevation
FEATHER: Final = '12345'
BELLY: Final = 'abef'
WING: Final = 'kKnN'

# In a bitmap stamped onto the canvas, this glyph leaves the canvas as it is
CLEAR: Final = '.'

# The 8 characters reserved for each module's own colors
MODULE_GLYPHS: Final = MappingProxyType(reserved_module_glyphs(palette=PALETTE))

type Cell = tuple[int, int]
type Point = tuple[float, float]
type Vector = tuple[float, float, float]


# --------------------------------------------------------------------------------------
# Eye shapes (3 wide, 5 tall, centered) painted on the dark socket, for moods that are not
# the plain glowing gold eye: 'O' gold, 'P' hot, 'Q' white-hot, 'R' deep amber, other glyphs
# are literal palette colors. Plain moods ('open', 'wide') are drawn by draw_head itself.
# --------------------------------------------------------------------------------------
EYE_GLYPHS: Final[Mapping[str, list[str]]] = {
    'dot': ['...', '...', '.Q.', '...', '...'],
    'line': ['...', '...', 'OOO', '...', '...'],
    'bar': ['...', '...', 'OPO', '...', '...'],
    'plus': ['...', '.O.', 'OQO', '.O.', '...'],
    'x': ['O.O', '.P.', '.Q.', '.P.', 'O.O'],
    'joy': ['...', '.P.', 'O.O', '...', '...'],  # a happy arch ^
    'joy_wide': ['.Q.', 'POP', 'O.O', '...', '...'],
    'laugh_left': ['O..', '.P.', '..Q', '.P.', 'O..'],  # > < squeezed shut
    'laugh_right': ['..O', '.P.', 'Q..', '.P.', '..O'],
    'arc_down': ['...', '...', 'P.P', '.O.', '...'],
    'heart': ['...', 'm.m', 'LML', '.L.', '...'],
    'bang': ['.O.', '.O.', '.P.', '...', '.Q.'],
    'question': ['OPO', '..O', '.O.', '...', '.Q.'],
    'spiral': ['OOO', 'O.O', 'OQ.', 'O..', 'OOO'],
    'star': ['.P.', 'OQO', '.P.', '...', '...'],
    'sad': ['...', '.O.', 'OPO', 'OSO', '.O.'],
    'sleep': ['...', '...', 'R.R', '.RR', '...'],
    'glare_left': ['uU.', '.uU', '.PQ', '.O.', '...'],
    'glare_right': ['.Uu', 'Uu.', 'QP.', '.O.', '...'],
    'glare_hot_left': ['Wu.', '.uU', '.Qu', '.O.', '...'],
    'glare_hot_right': ['.uW', 'Uu.', 'uQ.', '.O.', '...'],
}
PLAIN_EYES: Final = frozenset({'open', 'wide', 'gaze'})
# An eye shape's size on the screen, and the columns kept when the screen is narrower
EYE_SHAPE_WIDTH: Final = 3
EYE_SHAPE_HALF_HEIGHT: Final = 2.5
EYE_SHAPE_COLUMNS: Final[Mapping[int, list[int]]] = {3: [0, 1, 2], 2: [0, 2], 1: [1]}


# Every eye a pose can name: a plain eye (PLAIN_EYES) or an EYE_GLYPHS shape (a test keeps them
# equal)
type EyeName = Literal[
    'open',
    'wide',
    'gaze',
    'arc_down',
    'bang',
    'bar',
    'dot',
    'glare_hot_left',
    'glare_hot_right',
    'glare_left',
    'glare_right',
    'heart',
    'joy',
    'joy_wide',
    'laugh_left',
    'laugh_right',
    'line',
    'plus',
    'question',
    'sad',
    'sleep',
    'spiral',
    'star',
    'x',
]

# How the wings are drawn
type WingMode = Literal['folded', 'spread', 'none']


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
    eye_left: EyeName = 'open'  # 'open', 'wide', or an EYE_GLYPHS name
    eye_right: EyeName = 'open'
    eye_lid: float = 0.0  # 0 open .. 1 closed (lid comes down from the top)
    brow_left: float = 0.55  # 0 flat .. 1 steep: the brow slants down toward the beak (mischief)
    brow_right: float = 0.15  # lower than the left on purpose: a lopsided, grinning brow
    eye_look_azimuth: float = 0.0  # degrees the eyes glance
    eye_look_elevation: float = 0.0
    beak_open: int = 0  # pixels of lower beak shown
    wings: WingMode = 'folded'  # 'folded', 'spread' or 'none'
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
    glow: float = 0.35  # outer gold halo strength 0..1
    gem: float = 0.7  # chest crescent brightness 0..1
    tuft_lift: float = 0.0  # ear tufts: pixels added to their height (negative lowers)
    ear_bend: float = 0.0  # ear tips bend outward (positive) or inward (negative) by pixels
    hare: float = 0.0  # 0..1: the ear tufts grow into long hare ears
    goat: float = 0.0  # 0..1: small curled goat horns grow
    mane: float = 0.0  # 0..1: a horse's mane streams from the crown and down the nape
    tail_phase: float = 0.0  # the tail sways with this (0..1 is one full cycle)
    tail_lift: float = 0.0  # tail pixels raised at the tip


# --------------------------------------------------------------------------------------
# Parts
# --------------------------------------------------------------------------------------
BODY_CENTER: Final = (16.0, 20.0)
BODY_RADII: Final = (5.0, 6.6)
HEAD_CENTER: Final = (16.0, 11.4)
HEAD_RADII: Final = (7.6, 6.6)
SHADOW_CENTER_X: Final = 16.0
SHADOW_CENTER_Y: Final = 30.8
# Shadow pixels whose ellipsoid normal points this much toward the viewer are the darker ring
SHADOW_CORE: Final = 0.55
# A view this much sideways or less shows the feet from the front or back: a second toe
FRONT_FOOT_VIEW: Final = 0.4
# Tail feathers: the glyph lightens past the first fraction along, the tip shows past the second
TAIL_DARKER_FROM: Final = 0.55
TAIL_TIP_FROM: Final = 0.8
TAIL_ROOT_FROM: Final = 0.3
# The outer-left and middle tail feathers get a lighter root
TAIL_LIGHT_ROOT_STRANDS: Final = frozenset({-2, 0})
# A view this far toward the side (or front) adds a second pixel beside each tail feather
TAIL_FILL_VIEW: Final = 0.5
# Tail feathers: (strand index, length), left to right
TAIL_STRANDS: Final = ((-2, 5.5), (-1, 7.5), (0, 9.0), (1, 7.5), (2, 5.5))


def scale_cell(*, x: int, y: int, origin: Cell) -> bool:
    """True on the staggered feather-scale texture (every other pair of rows is offset).

    Returns:
        Whether the pixel is on a scale.

    """
    origin_x, origin_y = origin
    row = y - origin_y
    return row % 2 == 0 and (x - origin_x + (row // 2 % 2) * 2) % 4 == 0


def draw_shadow(canvas: Canvas, *, center_x: float, scale: float = 1.0) -> None:
    """Soft two-ring ground shadow in the last rows. Paints empty pixels only."""
    if scale <= HALO_THRESHOLD:
        return
    for x, y, normal in ellipsoid_pixels(
        center=(center_x, SHADOW_CENTER_Y), radius_x=7.0 * scale, radius_y=1.9 * scale
    ):
        canvas.paint(x=x, y=y, glyph='z' if normal[2] > SHADOW_CORE else 'x', only_empty=True)


def draw_feet(canvas: Canvas, *, yaw: float, pose: Pose, center_x: float, bottom: int = 27) -> None:
    """Two thin lime feet. Toes point where the owl faces. Draw before the body."""
    facing = direction_vector(azimuth_degrees=yaw, elevation_degrees=0)
    lateral = (math.cos(math.radians(yaw)), 0.0, -math.sin(math.radians(yaw)))
    for side, lift, step in (
        (-1, pose.left_foot_lift, pose.left_foot_step),
        (1, pose.right_foot_lift, pose.right_foot_step),
    ):
        foot_x = center_x + lateral[0] * 2.4 * side + facing[0] * step
        foot_y = bottom + 0.0 - lift + lateral[2] * 0.9 * side + facing[2] * step * 0.5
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
    """One tail feather's path: where it starts, which way it runs and sways, how far."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    base: Point
    # direction of travel along the feather and the sideways direction of the sway
    travel: Point
    sideways: Point
    strand: int  # -2..2: left to right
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
        sway = math.sin(2.0 * math.pi * (pose.tail_phase + 0.2 * strand.strand)) * along
        x = (
            strand.base[0]
            + strand.travel[0] * strand.length * along
            + strand.sideways[0] * (sway + strand.spread * along)
        )
        y = (
            strand.base[1]
            + strand.travel[1] * strand.length * along
            + strand.sideways[1] * (sway + strand.spread * along)
            - pose.tail_lift * along
        )
        yield to_cell(x=x, y=y), along


def _tail_glyph(*, strand: int, along: float) -> str:
    """Return a tail feather's glyph a fraction along it: dark, lighter at the root, gold tip.

    Returns:
        The glyph.

    """
    glyph = '3' if along < TAIL_DARKER_FROM else '2'
    if along > TAIL_TIP_FROM:
        glyph = 'c' if strand == 0 else 'O'
    elif strand in TAIL_LIGHT_ROOT_STRANDS and along < TAIL_ROOT_FROM:
        glyph = '4'
    return glyph


def draw_tail(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """A fan of five long black tail feathers with gold tips; the middle one ends in cyan.

    Seen from behind the fan hangs below the body and is the main thing that says "back".
    The whole fan sways gently with pose.tail_phase.
    """
    facing = direction_vector(azimuth_degrees=yaw, elevation_degrees=0)
    base = (center[0] - facing[0] * 2.6, center[1] + 3.4)
    side_view = abs(facing[0])
    front_view = 1.0 - side_view
    reach = 0.7 + 0.3 * side_view
    for strand_index, base_length in TAIL_STRANDS:
        length = base_length * reach
        strand = TailStrand(
            base=base,
            travel=(-facing[0] * 0.95, 0.45 + 0.55 * front_view),
            sideways=(front_view, side_view),
            strand=strand_index,
            length=length,
            spread=strand_index * (1.5 * front_view + 0.9 * side_view),
        )
        previous: Cell | None = None
        for cell, along in _tail_strand_samples(strand=strand, pose=pose):
            if cell == previous:
                continue
            previous = cell
            canvas.paint(x=cell[0], y=cell[1], glyph=_tail_glyph(strand=strand_index, along=along))
            if along < TAIL_TIP_FROM:
                if side_view > TAIL_FILL_VIEW:
                    canvas.paint(x=cell[0], y=cell[1] + 1, glyph='2')
                else:  # front_view = 1 - side_view, so it is the larger
                    canvas.paint(x=cell[0] + 1, y=cell[1], glyph='2')


CRESCENT_FULL: Final = ['.cC', 'c..', 'c..', '.cd']
CRESCENT_NARROW: Final = ['cC', 'c.', 'c.', 'cd']
BACK_CHEVRON: Final = ['R.R', '.O.']
# The chest crescent and the back chevrons show from this depth toward the viewer, in full from
# the second; the crescent is dim at or below this gem brightness
MARKING_VISIBLE: Final = 0.5
MARKING_FULL: Final = 0.8
CRESCENT_DIM: Final = 0.35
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
    glyph = shade(ramp=WING, normal_view=normal, shift=0 if feather_line else 1)
    if elevation < FOLDED_WING_TIPS and (cell[0] + cell[1]) % 2 == 0:
        glyph = 'O' if elevation < FOLDED_WING_BRIGHT_TIPS else 'R'
    return glyph


def draw_body(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """The torso: scaled black feathers, smoky belly, folded wings, cyan crescent, back chevrons."""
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
        scaled = -1 if scale_cell(x=x, y=y, origin=origin) else 0
        glyph = shade(ramp=FEATHER, normal_view=normal, shift=scaled)
        if dot(first=world, second=belly_direction) > belly_cosine:
            glyph = shade(ramp=BELLY, normal_view=normal, shift=scaled)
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
    # a scalloped hem of pointed feathers along the bottom edge
    bottom = round(center_y + radius_y) - 1
    for column in range(round(center_x - radius_x) + 1, round(center_x + radius_x)):
        if (column - origin[0]) % 2 == 0:
            canvas.paint(x=column, y=bottom + 1, glyph='2')
    draw_markings(canvas, yaw=yaw, pose=pose, center=center)


def _draw_chest_crescent(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """Draw the cyan crescent moon on the chest, when the chest turns toward the viewer."""
    screen_x, screen_y, depth = project(
        point=direction_vector(azimuth_degrees=yaw, elevation_degrees=-4),
        center=(center[0], center[1] + 0.4),
        radius_x=BODY_RADII[0],
        radius_y=BODY_RADII[1],
    )
    if depth <= MARKING_VISIBLE:
        return
    pattern = CRESCENT_FULL if depth > MARKING_FULL else CRESCENT_NARROW
    cell_x, cell_y = to_cell(x=screen_x, y=screen_y)
    left = cell_x - (1 if pattern is CRESCENT_FULL else 0)
    top = cell_y - 1
    dim = pose.gem <= CRESCENT_DIM
    for row_index, row in enumerate(pattern):
        for column, glyph in enumerate(row):
            if glyph != CLEAR:
                canvas.paint(x=left + column, y=top + row_index, glyph='d' if dim else glyph)


def _draw_back_chevrons(canvas: Canvas, *, yaw: float, center: Point) -> None:
    """Draw two gold chevrons between the shoulders, when the back turns toward the viewer."""
    screen_x, screen_y, depth = project(
        point=direction_vector(azimuth_degrees=yaw + 180.0, elevation_degrees=4),
        center=center,
        radius_x=BODY_RADII[0],
        radius_y=BODY_RADII[1],
    )
    if depth <= MARKING_VISIBLE:
        return
    cell_x, cell_y = to_cell(x=screen_x, y=screen_y)
    left = cell_x - 1
    top = cell_y - 3
    canvas.bitmap(rows=BACK_CHEVRON, x=left, y=top)
    canvas.bitmap(rows=BACK_CHEVRON, x=left, y=top + 3)
    canvas.paint(x=left + 1, y=top - 2, glyph='c')
    if depth > MARKING_FULL:
        canvas.paint(x=left + 1, y=top - 3, glyph='C')


def draw_markings(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """Cyan crescent moon on the chest (front), two gold chevrons between the shoulders (back)."""
    _draw_chest_crescent(canvas, yaw=yaw, pose=pose, center=center)
    _draw_back_chevrons(canvas, yaw=yaw, center=center)


# Wing glyph bands across the chord (from the leading edge), and the feather tips' band
WING_LEADING_BAND: Final = 0.12
WING_TIP_DEPTH: Final = 0.12
WING_TIP_FROM: Final = 0.5
# A wing this far toward the viewer (or less) sits behind the body
WING_IN_FRONT_DEPTH: Final = 0.3
# A view this sideways (|sin yaw|) or more draws the wings in the screen plane (``_side_wing``)
SIDE_VIEW: Final = 0.5


def _spread_wing_band(*, chord_fraction: float, edge: float) -> str:
    """Return a spread wing's glyph at a fraction across its chord (phosphor at feather tips).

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
        glyph = 'O'  # phosphor feather tips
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
            glyph = 'O' if wing.near else 'R'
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


# The ears' tips, the horns and the mane's strands stay at this row or below, one row under the
# grown-look bounds' top so an outline fits (the owner's grown look, 2026-11-24: fixed, never the
# canvas's bounds): row -15
TOP_ROW: Final = GROWN_LOOK_LOW + 1
HORN_PATH: Final = ((0, 0), (1, -1), (2, -1), (2, -2), (2, -3), (1, -4))
# The first horn pixels are dark bone; the last is pale; a horn needs this many pixels to show
HORN_DARK_PIXELS: Final = 2
HORN_MINIMUM_PIXELS: Final = 2
# The horn pixels (by index) that get a darker pixel beside them, on the inside
HORN_THICK_INDEXES: Final = frozenset({1, 2, 3})
# Ear tufts: how many pixels wide each stage of a hare ear is, and the hare amount from which
# the ears are long hare ears
HARE_EARS: Final = 0.4
HARE_MIDDLE_FROM: Final = 0.75
HARE_TIP_FROM: Final = 0.95
TUFT_NARROW_FROM: Final = 0.6
HARE_EAR_PATTERNS: Final = {3: '4e3', 2: '43', 1: '3'}
TUFT_PATTERNS: Final = {2: '43', 1: '4'}
# Mane: a strand's base positions along the head's midline (negative: down the nape), and the
# index of the middle one
MANE_POSITIONS: Final = (-0.8, -0.4, 0.0, 0.4, 0.8)
MANE_MIDDLE: Final = 2
MANE_MINIMUM: Final = 0.05
# A side lock behind the head by more than this is not drawn; the first (nape) lock is skipped
# when the head faces the viewer this squarely
MANE_LOCK_BEHIND: Final = -0.3
MANE_NAPE_FACING: Final = 0.9


def _project_on_head(*, head: Head, direction: Vector) -> Vector:
    """Return where a direction from the head's center meets its surface, on screen.

    Returns:
        (screen x, screen y, depth toward the viewer).

    """
    return project(
        point=direction, center=head.center, radius_x=HEAD_RADII[0], radius_y=HEAD_RADII[1]
    )


def _ear_width(*, fraction: float, pose: Pose) -> tuple[int, str]:
    """Return an ear's width and glyphs a fraction of the way up (hare ears are wider).

    Returns:
        (width in pixels, its glyphs left to right).

    """
    if pose.hare > HARE_EARS:
        width = 3 if fraction < HARE_MIDDLE_FROM else (2 if fraction < HARE_TIP_FROM else 1)
        return width, HARE_EAR_PATTERNS[width]
    width = 2 if fraction < TUFT_NARROW_FROM else 1
    return width, TUFT_PATTERNS[width]


def _ears(canvas: Canvas, *, head: Head, pose: Pose) -> None:
    """Two ear tufts; with pose.hare they grow into long, bending hare ears."""
    height = max(1, round(3.0 + pose.tuft_lift + 4.0 * pose.hare))
    top_row = TOP_ROW
    for side in (-1, 1):
        base_x, base_y, _ = _project_on_head(
            head=head,
            direction=direction_vector(
                azimuth_degrees=head.yaw + side * 40.0, elevation_degrees=50.0
            ),
        )
        center_x = head.center[0]
        outward = 1 if base_x > center_x + 0.5 else (-1 if base_x < center_x - 0.5 else side)
        lean = 1.0 - 0.4 * pose.hare
        for step in range(height + 1):
            fraction = step / height
            shift = outward * (lean * fraction + pose.ear_bend * fraction * fraction)
            column = round(base_x - 0.5 + shift)
            row = max(top_row, round(base_y - 0.5) + 1 - step)
            width, pattern = _ear_width(fraction=fraction, pose=pose)
            for offset, glyph in enumerate(pattern):
                canvas.paint(x=column + offset - width // 2, y=row, glyph=glyph)
        if pose.hare <= HARE_EARS:
            canvas.paint(
                x=round(base_x - 0.5 + outward * lean),
                y=max(top_row, round(base_y - 0.5) + 1 - height),
                glyph='R',
            )


def _horn_glyph(*, index: int, count: int) -> str:
    """Return the glyph of a goat horn's pixel: dark bone at the base, pale at the tip.

    Returns:
        The glyph.

    """
    glyph = '7' if index < HORN_DARK_PIXELS else ('8' if index < len(HORN_PATH) - 1 else '9')
    if index == count - 1 and index >= HORN_DARK_PIXELS:
        glyph = '9'
    return glyph


def _horns(canvas: Canvas, *, head: Head, pose: Pose) -> None:
    """Small curled goat horns, growing along HORN_PATH with pose.goat."""
    count = round(pose.goat * len(HORN_PATH))
    if count < HORN_MINIMUM_PIXELS:
        return
    top_row = TOP_ROW
    for side in (-1, 1):
        base_x, base_y, _ = _project_on_head(
            head=head,
            direction=direction_vector(
                azimuth_degrees=head.yaw + side * 62.0, elevation_degrees=36.0
            ),
        )
        outward = 1 if base_x >= head.center[0] else -1
        for index, (step_x, step_y) in enumerate(HORN_PATH[:count]):
            row = max(top_row, round(base_y - 0.5) + step_y + 1)
            glyph = _horn_glyph(index=index, count=count)
            canvas.paint(x=round(base_x - 0.5) + outward * step_x, y=row, glyph=glyph)
            if index in HORN_THICK_INDEXES:
                canvas.paint(x=round(base_x - 0.5) + outward * (step_x - 1), y=row, glyph='7')


def _mane_strands(canvas: Canvas, *, head: Head, pose: Pose) -> None:
    """Draw the mane's silver-blue strands from the crown, down the nape."""
    facing_x = math.sin(math.radians(head.yaw))
    front_amount = abs(math.cos(math.radians(head.yaw)))
    ripple = math.sin(2.0 * math.pi * pose.tail_phase)
    top_row = TOP_ROW
    for index, position in enumerate(MANE_POSITIONS):
        azimuth = head.yaw if position >= 0.0 else head.yaw + 180.0
        base_x, base_y, _ = _project_on_head(
            head=head,
            direction=direction_vector(
                azimuth_degrees=azimuth, elevation_degrees=90.0 - abs(position) * 50.0
            ),
        )
        length = max(1, round(pose.mane * (2.0 + (index % 2) * 1.5)))
        tip_x = (
            base_x
            + (index - MANE_MIDDLE) * 1.2 * front_amount
            - facing_x * (1.5 + length * 0.5)
            + ripple * 0.7
        )
        tip_y = base_y - length
        start = (round(base_x - 0.5), round(base_y - 0.5) + 1)
        end = (round(tip_x - 0.5), max(top_row, round(tip_y - 0.5)))
        canvas.line(start=start, end=end, glyph='N')
        canvas.line(start=(start[0] + 1, start[1]), end=(end[0] + 1, end[1] + 1), glyph='n')
        canvas.paint(x=end[0], y=end[1], glyph='G')


def _mane_locks(canvas: Canvas, *, head: Head, pose: Pose) -> None:
    """Draw the mane's side locks and the lock down the nape."""
    facing_x = math.sin(math.radians(head.yaw))
    front_amount = abs(math.cos(math.radians(head.yaw)))
    locks = (
        (head.yaw + 180.0, 24.0, -facing_x),
        (head.yaw + 88.0, 20.0, 1.0),
        (head.yaw - 88.0, 20.0, -1.0),
    )
    for lock_index, (azimuth, elevation, lean) in enumerate(locks):
        base_x, base_y, depth = _project_on_head(
            head=head,
            direction=direction_vector(azimuth_degrees=azimuth, elevation_degrees=elevation),
        )
        nape_hidden = (
            lock_index == 0
            and front_amount > MANE_NAPE_FACING
            and math.cos(math.radians(head.yaw)) > 0
        )
        if depth < MANE_LOCK_BEHIND or nape_hidden:
            continue
        direction = 1 if lean >= 0 else -1
        drop = round(2.0 + 4.5 * pose.mane)
        for step in range(drop + 1):
            wobble = round(
                0.8 * math.sin(2.0 * math.pi * pose.tail_phase + step * 0.9 + lock_index)
            )
            column = round(base_x - 0.5) + direction * (step // 3) + wobble
            row = round(base_y - 0.5) + step
            canvas.paint(x=column, y=row, glyph='N' if step % 2 == 0 else 'n')
            canvas.paint(x=column + direction, y=row, glyph='n')
        canvas.paint(
            x=round(base_x - 0.5) + direction * (drop // 3), y=round(base_y - 0.5) + drop, glyph='G'
        )


def _mane(canvas: Canvas, *, head: Head, pose: Pose) -> None:
    """A horse's mane: silver-blue strands from the crown, flowing down the nape and side locks."""
    if pose.mane <= MANE_MINIMUM:
        return
    _mane_strands(canvas, head=head, pose=pose)
    _mane_locks(canvas, head=head, pose=pose)


# The eyes: their azimuth either side of the face and base elevation, in degrees
EYE_AZIMUTH: Final = 34.0
EYE_ELEVATION: Final = 3.0
# A side view turns the head this many degrees back toward the viewer
HEAD_TURN_TOWARD_VIEWER: Final = 28.0
# The lighter face mask: within this azimuth of the head's facing, between these elevations
FACE_MASK_AZIMUTH: Final = 62.0
FACE_MASK_LOW: Final = -24.0
FACE_MASK_HIGH: Final = 30.0
# An eye pixel this far behind the head's facing is not drawn as an eye
SOCKET_BACK_LIMIT: Final = -2
# Rim and specular fringe: normals this far from the viewer, this lit, facing this way
RIM_DEPTH: Final = 0.42
SPECULAR_LIGHT: Final = 0.62
SPECULAR_UP: Final = 0.15
# An eye this far toward the viewer (or less) is not drawn
EYE_VISIBLE: Final = 0.3
# The beak shows from this depth; facing the viewer from the second; a longer wedge below the third
BEAK_VISIBLE: Final = 0.15
BEAK_FACING: Final = 0.7
BEAK_PROFILE: Final = 0.45
# Seen from behind (the nape this far toward the viewer), a gold-flecked V shows
NAPE_VISIBLE: Final = 0.55
# Above any row: the lid limit of an open eye
NO_LID: Final = -99.0
# The brow's cut: its slant as a fraction of the eye's height, and the tolerance of the cut
BROW_SLANT: Final = 0.62
BROW_TOLERANCE: Final = 0.01
# The pupil moves one pixel for each of these degrees of glance
LOOK_DEGREES_PER_PIXEL: Final = 12.0
# An eye this many pixels wide (or more) shows a pupil and, when wide, a highlight
EYE_WIDTH_FOR_HIGHLIGHT: Final = 2
# An eye with more than this many rows shows a dark lower rim
EYE_ROWS_FOR_RIM: Final = 2
# The squeezed eye shape's width scales with the eye's depth by this factor
EYE_SHAPE_DEPTH_SCALE: Final = 1.1


def _face_mask(*, azimuth: float, elevation: float, head_yaw: float) -> bool:
    """Return whether a head pixel is on the lighter face mask around the eyes."""
    return (
        abs(angle_difference(angle=azimuth, reference=head_yaw)) < FACE_MASK_AZIMUTH
        and FACE_MASK_LOW < elevation < FACE_MASK_HIGH
    )


def _in_socket(*, head: Head, pose: Pose, angles: tuple[float, float], side: int) -> bool:
    """Return whether a head pixel (its normal's azimuth and elevation) is in an eye's socket."""
    azimuth, elevation = angles
    offset_azimuth = angle_difference(
        angle=azimuth, reference=head.yaw + side * EYE_AZIMUTH
    ) * math.cos(math.radians(elevation))
    offset_elevation = elevation - (EYE_ELEVATION + pose.head_nod)
    distance = (offset_azimuth / EYE_HALF_WIDTH) ** 2 + (offset_elevation / EYE_HALF_HEIGHT) ** 2
    return distance <= 1.0


def _draw_head_surface(canvas: Canvas, *, head: Head, pose: Pose) -> list[set[Cell]]:
    """Paint the head's feathers, face mask and rim light; return each eye socket's pixels.

    Returns:
        The left and right sockets' pixels.

    """
    origin = (round(head.center[0]), round(head.center[1]))
    sockets: list[set[Cell]] = [set(), set()]
    for x, y, normal in ellipsoid_pixels(
        center=head.center, radius_x=HEAD_RADII[0], radius_y=HEAD_RADII[1]
    ):
        world = view_to_world(vector=normal)
        angles = surface_angles(world=world)
        scaled = -1 if scale_cell(x=x, y=y, origin=(origin[0], origin[1] + 1)) else 0
        # a lighter face mask around the eyes, so the black face has a shape
        mask = _face_mask(azimuth=angles[0], elevation=angles[1], head_yaw=head.yaw)
        glyph = shade(ramp=FEATHER, normal_view=normal, shift=scaled + (1 if mask else 0))
        for index, side in enumerate((-1, 1)):
            in_front = world[2] * math.cos(math.radians(head.yaw)) > SOCKET_BACK_LIMIT
            if _in_socket(head=head, pose=pose, angles=angles, side=side) and in_front:
                glyph = '6'
                sockets[index].add((x, y))
        rim = normal[2] < RIM_DEPTH
        if (
            glyph in FEATHER
            and rim
            and dot(first=normal, second=LIGHT) > SPECULAR_LIGHT
            and normal[1] > SPECULAR_UP
        ):
            glyph = 'g'
        canvas.paint(x=x, y=y, glyph=glyph)
    return sockets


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


def _draw_nape(canvas: Canvas, *, head: Head) -> None:
    """Seen from behind, draw a gold-flecked V on the nape, so the back of the head reads."""
    nape_x, nape_y, depth = _project_on_head(
        head=head,
        direction=direction_vector(azimuth_degrees=head.yaw + 180.0, elevation_degrees=8.0),
    )
    if depth <= NAPE_VISIBLE:
        return
    column, row = to_cell(x=nape_x, y=nape_y)
    for offset in (-3, -1, 1, 3):
        canvas.paint(x=column + offset, y=row - abs(offset) // 2 + 1, glyph='R')
    canvas.paint(x=column, y=row + 2, glyph='O')
    canvas.paint(x=column, y=row - 1, glyph='c')


class EyeSocket(BaseModel):
    """One eye on screen: its socket's pixels, its center, and what the pose does to it."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    cells: set[Cell]
    center_screen: Vector
    inner_is_right: bool  # the side of the eye nearest the beak
    brow: float  # 0 flat .. 1 steep
    lid: float  # 0 open .. 1 closed
    look: float  # degrees the eyes glance sideways


def _socket_bounds(*, cells: set[Cell]) -> tuple[int, int, int, int]:
    """Return a socket's leftmost, rightmost, top and bottom pixel coordinates.

    Returns:
        (left, right, top, bottom).

    """
    columns = [x for x, _ in cells]
    rows = [y for _, y in cells]
    return min(columns), max(columns), min(rows), max(rows)


def _cut_socket(canvas: Canvas, *, eye: EyeSocket) -> set[Cell]:
    """Paint the lid and the slanted brow over a socket; return the pixels left open.

    Returns:
        The open pixels.

    """
    left, right, top, bottom = _socket_bounds(cells=eye.cells)
    height = bottom - top + 1
    lid_limit = top + height * eye.lid if eye.lid > 0.0 else NO_LID
    open_cells: set[Cell] = set()
    for x, y in eye.cells:
        if right == left:
            inner_fraction = 0.5
        elif eye.inner_is_right:
            inner_fraction = (x - left) / (right - left)
        else:
            inner_fraction = (right - x) / (right - left)
        cut = top + eye.brow * height * BROW_SLANT * inner_fraction
        if y < cut - BROW_TOLERANCE or y < lid_limit:
            canvas.paint(x=x, y=y, glyph='2' if y < lid_limit else '1')
        else:
            open_cells.add((x, y))
    return open_cells


class PlainEyeLayout(BaseModel):
    """Where a plain glowing eye's open pixels sit: its rows, its middle and its width."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    row_count: int
    first_row: int
    last_row: int
    middle_row: int
    first_row_left: int  # the leftmost open pixel of the first row
    middle_x: int  # where the pupil sits (shifted by the glance)
    width: int  # the socket's width in pixels, less one


def _plain_eye_layout(*, eye: EyeSocket, open_cells: set[Cell]) -> PlainEyeLayout:
    """Return where a plain eye's open pixels sit.

    Returns:
        The layout.

    """
    left, right, _, _ = _socket_bounds(cells=eye.cells)
    open_rows = sorted({y for _, y in open_cells})
    first_row = open_rows[0]
    shift = max(-1, min(1, round(eye.look / LOOK_DEGREES_PER_PIXEL)))
    return PlainEyeLayout(
        row_count=len(open_rows),
        first_row=first_row,
        last_row=open_rows[-1],
        middle_row=open_rows[(len(open_rows) - 1) // 2],
        first_row_left=min(x for x, y in open_cells if y == first_row),
        middle_x=(left + right) // 2 + shift,
        width=right - left,
    )


def _plain_eye_glyph(*, cell: Cell, layout: PlainEyeLayout, wide: bool) -> str:
    """Return the glyph of one pixel of a plain glowing eye (a goat pupil, or a wide eye).

    Returns:
        The glyph.

    """
    x, y = cell
    glyph = 'O'
    if y == layout.last_row and layout.row_count > EYE_ROWS_FOR_RIM:
        glyph = 'R'
    elif y == layout.first_row and x == layout.first_row_left:
        glyph = 'P'
    if wide:
        if y == layout.middle_row and x == layout.middle_x:
            glyph = 'S'
        elif (
            y == layout.middle_row - 1
            and x == layout.middle_x - 1
            and layout.width >= EYE_WIDTH_FOR_HIGHLIGHT
        ):
            glyph = 'Q'
    else:
        pupil_width = 1 if layout.width >= EYE_WIDTH_FOR_HIGHLIGHT else 0
        if y == layout.middle_row and abs(x - layout.middle_x) <= pupil_width and layout.width >= 1:
            glyph = 'S'
    return glyph


def _draw_eye_shape(canvas: Canvas, *, eye: EyeSocket, rows: list[str]) -> None:
    """Stamp an eye shape on the socket, narrower as the eye turns away."""
    depth = eye.center_screen[2]
    width = max(1, min(EYE_SHAPE_WIDTH, round(EYE_SHAPE_WIDTH * depth * EYE_SHAPE_DEPTH_SCALE)))
    columns = EYE_SHAPE_COLUMNS[width]
    squashed = [''.join(row[column] for column in columns) for row in rows]
    left = round(eye.center_screen[0] - width / 2.0)
    top_row = round(eye.center_screen[1] - EYE_SHAPE_HALF_HEIGHT)
    canvas.bitmap(rows=squashed, x=left, y=top_row, clip=eye.cells)


def _draw_eye(canvas: Canvas, *, eye: EyeSocket, glyph_name: str) -> None:
    """Fill a socket: glowing gold with a goat pupil, cut by a slanted brow and the lid."""
    open_cells = _cut_socket(canvas, eye=eye)
    if not open_cells:
        return
    if glyph_name in PLAIN_EYES:
        layout = _plain_eye_layout(eye=eye, open_cells=open_cells)
        for cell in open_cells:
            glyph = _plain_eye_glyph(cell=cell, layout=layout, wide=glyph_name == 'wide')
            canvas.paint(x=cell[0], y=cell[1], glyph=glyph)
    else:  # an EYE_GLYPHS shape (EyeName allows nothing else)
        _draw_eye_shape(canvas, eye=eye, rows=EYE_GLYPHS[glyph_name])


def _draw_eyes(canvas: Canvas, *, head: Head, pose: Pose, sockets: list[set[Cell]]) -> None:
    """Draw both eyes: glowing gold with goat pupils, or a mood's eye shape."""
    eye_elevation = EYE_ELEVATION + pose.head_nod
    for index, (side, glyph_name) in enumerate(((-1, pose.eye_left), (1, pose.eye_right))):
        eye_direction = direction_vector(
            azimuth_degrees=head.yaw + side * EYE_AZIMUTH + pose.eye_look_azimuth,
            elevation_degrees=eye_elevation + pose.eye_look_elevation,
        )
        center_screen = _project_on_head(head=head, direction=eye_direction)
        if not sockets[index] or center_screen[2] < EYE_VISIBLE:
            continue
        eye = EyeSocket(
            cells=sockets[index],
            center_screen=center_screen,
            inner_is_right=center_screen[0] < head.center[0],
            brow=(pose.brow_left, pose.brow_right)[index],
            lid=pose.eye_lid,
            look=pose.eye_look_azimuth,
        )
        _draw_eye(canvas, eye=eye, glyph_name=glyph_name)


def draw_head(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """Head: black scaled feathers, a faint lighter face mask, glowing gold eyes, brows, beak."""
    # The head turns toward the viewer so side views still show a cheek and an eye.
    head = Head(
        yaw=yaw + pose.head_turn - HEAD_TURN_TOWARD_VIEWER * math.sin(math.radians(yaw)),
        center=center,
    )
    sockets = _draw_head_surface(canvas, head=head, pose=pose)
    _draw_eyes(canvas, head=head, pose=pose, sockets=sockets)
    _draw_beak(canvas, head=head, pose=pose)
    _draw_nape(canvas, head=head)
    _ears(canvas, head=head, pose=pose)
    _horns(canvas, head=head, pose=pose)
    _mane(canvas, head=head, pose=pose)


# Facing this far away from the viewer (cos yaw below it), the tail is drawn over the body
FACING_AWAY: Final = -0.2


def draw_owl(direction: str, pose: Pose | None = None, *, finalize: bool = True) -> Canvas:
    """Draw the whole owl facing `direction` ('s', 'se', ..., 'sw').

    With finalize=False the outline, halo and shadow are skipped so a module can add props first;
    then call finalize_canvas(canvas, pose).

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
    draw_head(canvas, yaw=yaw, pose=pose, center=head)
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
