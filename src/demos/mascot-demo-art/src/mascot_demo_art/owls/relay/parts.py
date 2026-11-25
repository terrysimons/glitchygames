"""Relay: palette and drawing API for the glyph-grid courier owl.

Design: a lean, fast courier owl. Khaki feathers with chevron barring, a low swept-back crest of
three red-tipped feathers, a smooth head with two round contact-window eyes (dark glass, brass
bezel, a cyan light that clicks open and shut like a relay contact), a signal-red messenger strap
across the chest with a satchel at the hip, brown wings with signal-red tips, a short fanned tail
with red bands and red boots. Lucid cyan (#4FE3FF) is the eye light and the satchel clasp.

Everything is a function of a yaw angle. Body and head are shaded ellipsoids lit from the upper
left; every part is placed on the sphere by angle, so the eight directions come from one code
path. The pose model and module layout follow Hertz and Nixie (same sheet format); the drawing
(palette, silhouette, strap and satchel, eyes, crest, tail, wings) is Relay's own.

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
    check_eye_name,
    reserved_module_glyphs,
)

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

# Facing angle in degrees. 0 faces the viewer; +90 faces screen right (east); 180 faces away.
YAW: Final = {name: index * 45.0 for index, name in enumerate(DIRECTIONS)}
KEY: Final = TRANSPARENCY_KEY
OUTLINE: Final = 'o'

# Each glyph's red, green, blue and alpha: khaki feathers, brass bezels, signal red, cyan light.
PALETTE: Final[Mapping[str, tuple[int, int, int, int]]] = MappingProxyType({
    KEY: (255, 0, 255, 255),  # transparency key
    'o': (36, 24, 14, 255),  # outline, warm dark brown
    # khaki feather ramp, dark to light
    '1': (70, 58, 34, 255),
    '2': (112, 94, 56, 255),
    '3': (156, 134, 82, 255),
    '4': (194, 172, 112, 255),
    '5': (228, 210, 150, 255),
    # contact window and brass bezel
    '6': (10, 14, 26, 255),  # window glass
    '7': (80, 58, 26, 255),  # bezel dark
    '8': (150, 110, 44, 255),  # bezel mid
    '9': (226, 184, 82, 255),  # bezel lit
    # cream belly ramp
    'a': (176, 156, 116, 255),
    'b': (208, 190, 146, 255),
    'e': (230, 216, 174, 255),
    'f': (248, 240, 208, 255),
    # wing ramp (umber brown, so wings separate from the khaki body)
    'k': (56, 36, 26, 255),
    'K': (92, 62, 40, 255),
    'n': (128, 90, 54, 255),
    'N': (170, 126, 74, 255),
    # small highlights
    'g': (255, 238, 196, 255),  # warm specular fringe
    'G': (255, 252, 238, 255),  # specular
    'h': (212, 120, 60, 255),  # warm rim
    # nickel for the idea bulb's base
    'y': (176, 182, 202, 255),
    'Y': (100, 106, 132, 255),
    'Z': (232, 236, 248, 255),
    # contact light (Lucid cyan family)
    'O': (79, 227, 255, 255),  # lit
    'P': (170, 244, 255, 255),  # hot
    'Q': (240, 255, 255, 255),  # white-hot
    'R': (24, 120, 150, 255),  # deep
    'S': (16, 60, 80, 255),  # unlit contact gap
    'H': (255, 90, 60, 60),  # speed glow near
    'I': (255, 90, 60, 28),  # speed glow far
    # Lucid cyan, one blue step below the lit contact O, so every palette color is unique
    # (plans/2026-11-24-sprite-light-data.md, Task 0)
    'c': (79, 227, 254, 255),
    'C': (214, 252, 255, 255),
    'd': (24, 110, 140, 255),
    # signal red (strap, tips, anger) and boots/beak
    'u': (232, 48, 36, 255),
    'U': (146, 24, 24, 255),
    'w': (255, 128, 96, 255),
    'B': (240, 96, 40, 255),
    't': (160, 48, 28, 255),
    # ground shadow
    'z': (0, 0, 0, 96),
    'x': (0, 0, 0, 48),
})

# Soft glyphs are not part of the silhouette: no outline is drawn around them.
SOFT_GLYPHS: Final = frozenset('HIzx')
# This owl's frame: every frame's size, its figure (0 to 31 on both axes) at the center
FRAME: Final = OwlFrame(width=40, height=42)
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
# Contact-light shapes in the eye windows (3 wide, 5 tall, centered): 'O' lit, 'P' hot,
# 'Q' white-hot.
# --------------------------------------------------------------------------------------
EYE_GLYPHS: Final[Mapping[str, list[str]]] = {
    # the idle numeral: a zero with a hot heart
    '0': ['.O.', 'OPO', 'OQO', 'OPO', '.O.'],
    'open': ['.O.', 'OPO', 'OQO', 'OPO', '.O.'],
    'half': ['...', '.O.', 'OPO', 'OQO', '...'],
    # (emotes_a once replaced this shape at import for every module; this is the one drawn)
    'wide': ['OPO', 'O.O', 'OQO', 'O.O', 'OPO'],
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
    'click': ['...', '...', 'OQO', '...', '...'],
}
# An eye shape's size in the window, and the columns kept when the window is narrower
EYE_SHAPE_WIDTH: Final = 3
EYE_SHAPE_HALF_HEIGHT: Final = 2.5
EYE_SHAPE_COLUMNS: Final[Mapping[int, list[int]]] = {3: [0, 1, 2], 2: [0, 2], 1: [1]}


# The old wave names stay valid as aliases so every module can keep its vocabulary: a "sine" is an
# open contact light, a "square" a wide one, a "spike" a startled one, "flat" a closed contact.
WAVES: Final[Mapping[str, str]] = {
    'sine': 'open',
    'sine_slow': 'half',
    'sine_fast': 'open',
    'sine_low': 'half',
    'square': 'wide',
    'square_fast': 'wide',
    'spike': 'wide',
    'spike_fast': 'wide',
    'blip': 'dot',
    'flat': 'line',
}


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
    head_nod: float = 0.0  # degrees of pitch added to screen/beak elevation
    eye_left: str = 'sine'  # a WAVES or eye-shape name, or '' for a dark window
    eye_right: str = 'sine'
    eye_phase: float = 0.0  # kept from the Hertz pose; the contact lights do not use it
    eye_lid: float = 0.0  # 0 open .. 1 closed (lid comes down from the top)
    eye_look_azimuth: float = 0.0  # degrees the screens glance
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
    glow: float = 0.6  # outer halo strength 0..1
    gem: float = 0.7  # kept from the Hertz pose; nothing on Relay uses it
    tuft_lift: float = 0.0  # crest: pixels added to the feathers' length (negative shortens)
    tail_phase: float = 0.0  # the tail fan flicks side to side with this (0..1 is one cycle)
    tail_lift: float = 0.0  # tail pixels raised at the tip


# --------------------------------------------------------------------------------------
# Parts
# --------------------------------------------------------------------------------------
BODY_CENTER: Final = (16.0, 20.2)
BODY_RADII: Final = (5.3, 6.3)
HEAD_CENTER: Final = (16.0, 11.8)
HEAD_RADII: Final = (8.3, 6.2)
SHADOW_CENTER_X: Final = 16.0
SHADOW_CENTER_Y: Final = 30.8
# Shadow pixels whose ellipsoid normal points this much toward the viewer are the darker ring
SHADOW_CORE: Final = 0.55
# A view this much sideways or less shows the feet from the front or back: a second toe
FRONT_FOOT_VIEW: Final = 0.4
# Tail feathers: red from this far along, and the middle feather has a red band between these
TAIL_RED_TIP_FROM: Final = 0.8
TAIL_BAND_START: Final = 0.45
TAIL_BAND_END: Final = 0.6
# Seen this much from the front or back, a tail feather's second pixel is beside it, else below
TAIL_FRONT_VIEW: Final = 0.5
# Chevron barring repeats every this many columns
CHEVRON_WIDTH: Final = 4


def stripe_cell(*, x: int, y: int, origin: Cell, period: int = 4) -> bool:
    """True on the chevron barring of the feather texture (V marks, like speed arrows).

    Returns:
        Whether the pixel is on a chevron.

    """
    origin_x, origin_y = origin
    return ((y - origin_y) + abs((x - origin_x) % CHEVRON_WIDTH - 2)) % period == 0


def draw_shadow(canvas: Canvas, *, center_x: float, scale: float = 1.0) -> None:
    """Soft two-ring ground shadow in the last rows. Paints empty pixels only."""
    if scale <= HALO_THRESHOLD:
        return
    for x, y, normal in ellipsoid_pixels(
        center=(center_x, SHADOW_CENTER_Y), radius_x=7.0 * scale, radius_y=1.9 * scale
    ):
        canvas.paint(x=x, y=y, glyph='z' if normal[2] > SHADOW_CORE else 'x', only_empty=True)


def draw_feet(canvas: Canvas, *, yaw: float, pose: Pose, center_x: float, bottom: int = 27) -> None:
    """Two red boots. Toes point where the owl faces. Draw before the body."""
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
    """One tail feather's path: where it starts, which way it runs and flicks, how far."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    base: Point
    # direction of travel along the feather and the sideways direction of the flick
    travel: Point
    ripple: Point
    strand: int  # -1, 0 or 1: left, middle or right
    length: float
    spread: float


def _tail_strand_samples(*, strand: TailStrand, pose: Pose) -> Iterator[tuple[Cell, float]]:
    """Yield each pixel along a tail feather with how far along the feather it is (0..1).

    Yields:
        (pixel, fraction along), a pixel once per step (it may repeat).

    """
    flick = math.sin(2.0 * math.pi * pose.tail_phase)
    steps = int(strand.length * 2)
    for step in range(steps + 1):
        along = step / steps
        wave = 1.2 * flick * along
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
    """A short fan of three broad khaki feathers with signal-red bands and tips.

    Each feather is two pixels wide. pose.tail_phase flicks the fan side to side, pose.tail_lift
    raises it. Seen from behind the fan spreads wide and shows its red bands (the readable back).
    """
    facing = direction_vector(azimuth_degrees=yaw, elevation_degrees=0)
    side_view = abs(facing[0])
    front_view = 1.0 - side_view
    reach = 0.62 + 0.38 * side_view
    beside = front_view > TAIL_FRONT_VIEW
    for strand_index, length in ((-1, 7.0 * reach), (0, 9.0 * reach), (1, 7.0 * reach)):
        strand = TailStrand(
            base=(center[0] - facing[0] * 2.4, center[1] + 4.4),
            travel=(-facing[0] * 0.95, 0.55 + 0.45 * front_view),
            ripple=(front_view, side_view * 0.6),
            strand=strand_index,
            length=length,
            spread=strand_index * (1.5 + 2.0 * front_view),
        )
        previous: Cell | None = None
        for cell, along in _tail_strand_samples(strand=strand, pose=pose):
            if cell == previous:
                continue
            previous = cell
            banded = strand_index == 0 and TAIL_BAND_START < along < TAIL_BAND_END
            glyph = 'u' if along > TAIL_RED_TIP_FROM or banded else '3'
            canvas.paint(x=cell[0], y=cell[1], glyph=glyph)
            canvas.paint(
                x=cell[0] + (1 if beside else 0),
                y=cell[1] + (0 if beside else 1),
                glyph='4' if glyph == '3' else 'U',
            )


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
        glyph = 'u' if elevation < FOLDED_WING_BRIGHT_TIPS else 'N'  # signal-red tips
    return glyph


# The messenger strap crosses the chest diagonally: this half thick, dark on its upper edge and
# light on its lower edge
STRAP_HALF_WIDTH: Final = 0.21
STRAP_DARK_EDGE: Final = 0.13
STRAP_LIGHT_EDGE: Final = -0.15
# A red chevron between the shoulders (the readable back): this wide (degrees), this thick
BACK_CHEVRON_HALF_ANGLE: Final = 62.0
BACK_CHEVRON_HALF_HEIGHT: Final = 4.0


def _strap_and_chevron_glyph(
    *, glyph: str, world: Vector, angles: tuple[float, float], yaw: float
) -> str:
    """Return a body pixel's glyph where the messenger strap or the back chevron covers it.

    Returns:
        The glyph.

    """
    azimuth, elevation = angles
    relative = math.radians(azimuth - yaw)
    local_x = math.sin(relative) * math.cos(math.radians(elevation))
    strap_offset = world[1] - (0.22 - 0.85 * local_x)
    if abs(strap_offset) < STRAP_HALF_WIDTH:
        if strap_offset > STRAP_DARK_EDGE:
            glyph = 'U'
        else:
            glyph = 'w' if strap_offset < STRAP_LIGHT_EDGE else 'u'
    back_offset = angle_difference(angle=azimuth - yaw, reference=180.0)
    if (
        abs(back_offset) < BACK_CHEVRON_HALF_ANGLE
        and abs(elevation - (4.0 - 0.55 * abs(back_offset))) < BACK_CHEVRON_HALF_HEIGHT
    ):
        glyph = 'u'  # a red chevron between the shoulders: the readable back
    return glyph


def draw_body(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """The torso: chevron-barred feathers, belly patch, strap, folded wings, satchel."""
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
        striped = -1 if stripe_cell(x=x, y=y, origin=origin) else 0
        glyph = shade(ramp=FEATHER, normal_view=normal, shift=striped)
        if dot(first=world, second=belly_direction) > belly_cosine:
            glyph = shade(ramp=BELLY, normal_view=normal, shift=striped)
        angles = surface_angles(world=world)
        glyph = _strap_and_chevron_glyph(glyph=glyph, world=world, angles=angles, yaw=yaw)
        for wing_center in wing_centers:
            glyph = _folded_wing_glyph(
                glyph=glyph,
                cell=(x, y),
                normal=normal,
                angles=angles,
                wing_center=wing_center,
            )
        canvas.paint(x=x, y=y, glyph=glyph)
    # a zigzag hem of pointed feathers along the bottom edge
    bottom = round(center_y + radius_y) - 1
    for column in range(round(center_x - radius_x) + 1, round(center_x + radius_x)):
        if (column - origin[0]) % 2 == 0:
            canvas.paint(x=column, y=bottom + 1, glyph='2')
    draw_satchel(canvas, yaw=yaw, center=center, behind=False)


# The satchel hangs this far round from the facing direction, this low; behind the body below
# this depth; it is five rows tall
SATCHEL_AZIMUTH: Final = 92.0
SATCHEL_ELEVATION: Final = -22.0
SATCHEL_BEHIND_DEPTH: Final = -0.05
SATCHEL_ROWS: Final = 5
SATCHEL_FLAP_ROWS: Final = 2
SATCHEL_BOTTOM_ROW: Final = 4


def draw_satchel(canvas: Canvas, *, yaw: float, center: Point, behind: bool) -> None:
    """The messenger satchel hangs at the owl's left hip (screen right when it faces the viewer).

    It is a small khaki-brown box with a flap and a Lucid-cyan clasp. It is narrower seen edge-on.
    Drawn over the body when on the near side, before the body when on the far side.
    """
    direction = direction_vector(
        azimuth_degrees=yaw + SATCHEL_AZIMUTH, elevation_degrees=SATCHEL_ELEVATION
    )
    screen_x, screen_y, depth = project(
        point=direction, center=center, radius_x=BODY_RADII[0] + 1.2, radius_y=BODY_RADII[1] + 0.2
    )
    if (depth < SATCHEL_BEHIND_DEPTH) != behind:
        return
    narrow = abs(math.cos(math.radians(yaw + SATCHEL_AZIMUTH)))
    width = 2 + round(3 * narrow)
    left = round(screen_x - width / 2.0)
    top = round(screen_y - 2.5)
    for row in range(SATCHEL_ROWS):
        for column in range(width):
            glyph = 'K' if row < SATCHEL_FLAP_ROWS else 'n'
            if row == 0 or (column == 0 and depth > 0):
                glyph = 'k'
            if row == SATCHEL_BOTTOM_ROW:
                glyph = 'k'
            canvas.paint(x=left + column, y=top + row, glyph=glyph)
    if depth > 0.0:
        canvas.paint(x=left + width // 2, y=top + 2, glyph='c')
        canvas.paint(x=left + width // 2, y=top + 1, glyph='N')


# Wing glyph bands across the chord (from the leading edge), and the feather tips' band
WING_LEADING_BAND: Final = 0.12
WING_TIP_DEPTH: Final = 0.12
WING_TIP_FROM: Final = 0.5
# A wing this far toward the viewer (or less) sits behind the body
WING_IN_FRONT_DEPTH: Final = 0.3
# A view this sideways (|sin yaw|) or more draws the wings in the screen plane (``_side_wing``)
SIDE_VIEW: Final = 0.5


def _spread_wing_band(*, chord_fraction: float, edge: float) -> str:
    """Return a spread wing's glyph at a fraction across its chord (red at feather tips).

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
        glyph = 'u'  # signal-red feather tips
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
            glyph = 'u' if wing.near else 'U'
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


CREST_POSITIONS: Final = (-0.5, 0.0, 0.5)
# The middle crest feather's index (the longest); feathers fan out from it
CREST_MIDDLE: Final = 1
# Seen more sideways than this (|sin yaw|), the crest streams back like a pennant
CREST_STREAM_VIEW: Final = 0.2
# A feather this many pixels long or more gets a red middle mark
CREST_MARK_LENGTH: Final = 3


def _project_on_head(*, head: Head, direction: Vector) -> Vector:
    """Return where a direction from the head's center meets its surface, on screen.

    Returns:
        (screen x, screen y, depth toward the viewer).

    """
    return project(
        point=direction, center=head.center, radius_x=HEAD_RADII[0], radius_y=HEAD_RADII[1]
    )


def _crest_feathers(*, head: Head, pose: Pose, behind: bool) -> Iterator[tuple[Cell, Cell]]:
    """Yield each crest feather's base and tip pixels, for the feathers behind the head or not.

    Yields:
        (base, tip) of each feather on that side.

    """
    facing_x = math.sin(math.radians(head.yaw))
    front_amount = abs(math.cos(math.radians(head.yaw)))
    back_sign = -1.0 if facing_x >= 0.0 else 1.0
    for index, position in enumerate(CREST_POSITIONS):
        direction = direction_vector(
            azimuth_degrees=head.yaw if position >= 0.0 else head.yaw + 180.0,
            elevation_degrees=90.0 - abs(position) * 40.0,
        )
        base_x, base_y, depth = _project_on_head(head=head, direction=direction)
        if (depth < 0.0) != behind:
            continue
        length = max(1.5, 4.0 + pose.tuft_lift + (1.5 if index == CREST_MIDDLE else 0.0))
        sweep = (
            length * (0.35 + 0.9 * (1.0 - front_amount)) * back_sign
            if abs(facing_x) > CREST_STREAM_VIEW
            else 0.0
        )
        tip_x = base_x + sweep + (index - CREST_MIDDLE) * 1.8 * front_amount
        tip_y = base_y - length * (0.55 + 0.45 * front_amount)
        start = (round(base_x - 0.5), round(base_y - 0.5) + 1)
        end = (round(tip_x - 0.5), max(1, round(tip_y - 0.5)))  # keep the outline inside the frame
        yield start, end


def _spikes(canvas: Canvas, *, head: Head, pose: Pose, behind: bool) -> None:
    """The crest: three feathers swept back along the head's midline, tipped signal red.

    Seen from the front they are short and lean outward; from the side they stream backward like
    a pennant (pose.tuft_lift lengthens them). There are no cheek feathers: the head stays smooth.
    """
    for start, end in _crest_feathers(head=head, pose=pose, behind=behind):
        canvas.line(start=start, end=end, glyph='4')
        canvas.line(start=(start[0] + 1, start[1]), end=(end[0], end[1] + 1), glyph='3')
        canvas.paint(x=end[0], y=end[1], glyph='u')
        if abs(end[0] - start[0]) + abs(end[1] - start[1]) >= CREST_MARK_LENGTH:
            canvas.paint(
                x=round((end[0] + start[0]) / 2), y=round((end[1] + start[1]) / 2), glyph='u'
            )


# The screens: their azimuth either side of the face and base elevation, in degrees
EYE_AZIMUTH: Final = 34.0
EYE_ELEVATION: Final = 3.0
# A side view turns the head this many degrees back toward the viewer
HEAD_TURN_TOWARD_VIEWER: Final = 28.0
# Superellipse distances: inside the first is screen, inside the second is bezel
SCREEN_EDGE: Final = 1.0
BEZEL_EDGE: Final = 1.7
# A screen pixel this far behind the head's facing is not drawn as screen
SCREEN_BACK_LIMIT: Final = -2
# Bezel light levels (dot with LIGHT): lit above the first, mid above the second
BEZEL_LIT: Final = 0.35
BEZEL_MIDDLE: Final = -0.1
# Rim and specular fringe: normals this far from the viewer, this lit, facing this way
RIM_DEPTH: Final = 0.42
COOL_RIM_DEPTH: Final = 0.3
COOL_RIM_RIGHT: Final = 0.3
COOL_RIM_DOWN: Final = -0.1
SPECULAR_LIGHT: Final = 0.62
SPECULAR_UP: Final = 0.15
# A screen this far toward the viewer (or less) is not drawn
SCREEN_VISIBLE: Final = 0.3
# The beak shows from this depth; facing the viewer from the second; a longer wedge below the third
BEAK_VISIBLE: Final = 0.15
BEAK_FACING: Final = 0.7
BEAK_PROFILE: Final = 0.45
# Above any row: the lid limit of an open eye
NO_LID: Final = -99


def _draw_head_surface(canvas: Canvas, *, head: Head, pose: Pose) -> list[set[Cell]]:
    """Paint the head's feathers, rim light and screen bezels; return each screen's pixels.

    Returns:
        The left and right screens' pixels.

    """
    head_yaw = head.yaw
    origin = (round(head.center[0]), round(head.center[1]))
    eye_elevation = EYE_ELEVATION + pose.head_nod
    sockets: list[set[Cell]] = [set(), set()]
    for x, y, normal in ellipsoid_pixels(
        center=head.center, radius_x=HEAD_RADII[0], radius_y=HEAD_RADII[1]
    ):
        world = view_to_world(vector=normal)
        azimuth, elevation = surface_angles(world=world)
        striped = -1 if stripe_cell(x=x, y=y, origin=origin, period=5) else 0
        glyph = shade(ramp=FEATHER, normal_view=normal, shift=striped)
        for index, side in enumerate((-1, 1)):
            offset_azimuth = angle_difference(
                angle=azimuth, reference=head_yaw + side * EYE_AZIMUTH
            ) * math.cos(math.radians(elevation))
            offset_elevation = elevation - eye_elevation
            # a superellipse: a rounded-rectangle screen with a steel bezel around it
            distance = (
                abs(offset_azimuth / EYE_HALF_WIDTH) ** 3
                + abs(offset_elevation / EYE_HALF_HEIGHT) ** 3
            )
            if (
                distance <= SCREEN_EDGE
                and world[2] * math.cos(math.radians(head_yaw)) > SCREEN_BACK_LIMIT
            ):
                glyph = '6'
                sockets[index].add((x, y))
            elif distance <= BEZEL_EDGE:
                lit = dot(first=normal, second=LIGHT)
                glyph = '9' if lit > BEZEL_LIT else ('8' if lit > BEZEL_MIDDLE else '7')
        glyph = _nape_chevron_glyph(glyph=glyph, angles=(azimuth, elevation), head_yaw=head_yaw)
        canvas.paint(x=x, y=y, glyph=_rim_glyph(glyph=glyph, normal=normal))
    return sockets


# The red chevron on the nape: this wide (degrees); red within the first distance of its line,
# dark red within the second
NAPE_CHEVRON_HALF_ANGLE: Final = 50.0
NAPE_CHEVRON_CORE: Final = 3.0
NAPE_CHEVRON_EDGE: Final = 4.5


def _nape_chevron_glyph(*, glyph: str, angles: tuple[float, float], head_yaw: float) -> str:
    """Return a head pixel's glyph where the red chevron on the nape covers it.

    Returns:
        The glyph.

    """
    azimuth, elevation = angles
    nape = angle_difference(angle=azimuth - head_yaw, reference=180.0)
    offset = abs(elevation - (16.0 - 0.8 * abs(nape)))
    if abs(nape) < NAPE_CHEVRON_HALF_ANGLE and offset < NAPE_CHEVRON_EDGE:
        return 'u' if offset < NAPE_CHEVRON_CORE else 'U'
    return glyph


def _rim_glyph(*, glyph: str, normal: Vector) -> str:
    """Return a feather pixel's glyph with the warm rim light low right and the specular fringe.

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


def _close_lid(canvas: Canvas, *, socket: set[Cell], lid: float) -> set[Cell]:
    """Paint the lid over the top of a screen (``lid`` 0 open .. 1 closed); return what is open.

    Returns:
        The screen's pixels below the lid.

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
    """Stamp an eye shape on a screen, narrower as the screen turns away."""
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
    """Draw each window's lid, then its contact light (wave names are aliases of shapes)."""
    eye_elevation = EYE_ELEVATION + pose.head_nod
    for index, (side, glyph_name) in enumerate(((-1, pose.eye_left), (1, pose.eye_right))):
        check_eye_name(name=WAVES.get(glyph_name, glyph_name), known=eye_glyphs)
        eye_direction = direction_vector(
            azimuth_degrees=head.yaw + side * EYE_AZIMUTH + pose.eye_look_azimuth,
            elevation_degrees=eye_elevation + pose.eye_look_elevation,
        )
        center_screen = _project_on_head(head=head, direction=eye_direction)
        socket = sockets[index]
        if not socket or center_screen[2] < SCREEN_VISIBLE:
            continue
        open_cells = _close_lid(canvas, socket=socket, lid=pose.eye_lid)
        shape_name = WAVES.get(glyph_name, glyph_name)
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
    """Head: chevron-barred feathers, contact-window eyes, beak, swept-back crest."""
    # The head turns toward the viewer so side views still show a cheek and a screen.
    head = Head(
        yaw=yaw + pose.head_turn - HEAD_TURN_TOWARD_VIEWER * math.sin(math.radians(yaw)),
        center=center,
    )
    _spikes(canvas, head=head, pose=pose, behind=True)
    sockets = _draw_head_surface(canvas, head=head, pose=pose)
    _draw_screens(canvas, head=head, pose=pose, sockets=sockets, eye_glyphs=eye_glyphs)
    _draw_beak(canvas, head=head, pose=pose)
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
    draw_satchel(canvas, yaw=yaw, center=body, behind=True)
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
