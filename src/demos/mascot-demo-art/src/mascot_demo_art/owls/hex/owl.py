"""Hex: palette and drawing API for the glyph-grid owl.

Design: an angular witch owl. Near-black feathers tiled with a honeycomb of faint teal hexagon
edges (a few cells lit toxic green), deep-teal wings with sawtooth tips, one tall crest tuft
whose point is bent sideways like a crooked witch hat, spiky cheeks, glowing toxic-green
hexagon eyes in dark sockets, a small Lucid-cyan hexagon on the chest and on the back, and a
fan tail ending in a cyan tip. Hexadecimal digits float up when it casts (the emotes).

Everything is a function of a yaw angle, as in Hertz's owl.py (same sheet format and pose
model; the pipeline was copied and the drawing is Hex's own): shaded ellipsoids lit from the
upper left, every part placed on the sphere by angle, so the eight directions share one code
path and west views are rendered, not mirrored.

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

# glyph: (red, green, blue, alpha). Navy body, phosphor-green screens and accents.
PALETTE: Final[Mapping[str, tuple[int, int, int, int]]] = MappingProxyType({
    KEY: (255, 0, 255, 255),  # transparency key
    'o': (2, 6, 6, 255),  # outline
    # feather ramp, dark to light (near-black with a teal cast)
    '1': (8, 14, 16, 255),
    '2': (14, 24, 27, 255),
    '3': (22, 38, 42, 255),
    '4': (34, 58, 62, 255),
    '5': (56, 92, 94, 255),
    # eye socket and bezel
    '6': (1, 6, 4, 255),  # socket black
    '7': (10, 32, 32, 255),  # bezel dark
    '8': (24, 72, 68, 255),  # bezel mid
    '9': (56, 128, 116, 255),  # bezel lit
    # hexagon edge / belly ramp, dark to light (deep teal)
    'a': (8, 34, 36, 255),
    'b': (14, 56, 56, 255),
    'e': (24, 90, 84, 255),
    'f': (50, 136, 118, 255),
    # wing ramp (deep teal)
    'k': (6, 44, 50, 255),
    'K': (10, 84, 88, 255),
    'n': (18, 128, 122, 255),
    'N': (52, 178, 160, 255),
    # small highlights
    'g': (170, 230, 220, 255),  # pale teal (specular fringe, tears)
    'G': (236, 255, 250, 255),  # specular
    'h': (60, 190, 190, 255),  # cool rim
    # nickel (bulb base)
    'y': (176, 182, 190, 255),
    'Y': (100, 106, 114, 255),
    'Z': (232, 236, 240, 255),
    # toxic green
    'O': (120, 255, 40, 255),  # glow
    'P': (192, 255, 110, 255),  # hot
    'Q': (240, 255, 208, 255),  # white-hot
    'R': (62, 160, 22, 255),  # deep toxic
    'S': (26, 74, 16, 255),  # unlit toxic
    'H': (120, 255, 40, 60),  # halo near
    'I': (120, 255, 40, 28),  # halo far
    # Lucid cyan
    'c': (79, 227, 255, 255),
    'C': (214, 252, 255, 255),
    'd': (24, 110, 140, 255),
    # beak and feet (dull bone-amber)
    'B': (222, 196, 104, 255),
    't': (132, 104, 44, 255),
    # ground shadow
    'z': (0, 0, 0, 96),
    'x': (0, 0, 0, 48),
})

# Soft glyphs are not part of the silhouette: no outline is drawn around them.
SOFT_GLYPHS: Final = frozenset('HIzx')
# This owl's frame: every frame's size, its figure (0 to 31 on both axes) at the center
FRAME: Final = OwlFrame(width=36, height=42)
# The glyphs this owl's canvas paints with
CANVAS_SETTINGS: Final = CanvasSettings(frame=FRAME, transparency_key=KEY, soft_glyphs=SOFT_GLYPHS)

EYE_HALF_WIDTH: Final = 22.0  # degrees of azimuth
EYE_HALF_HEIGHT: Final = 27.0  # degrees of elevation
FEATHER: Final = '12345'
BELLY: Final = 'abef'
EDGE: Final = 'abef'
WING: Final = 'kKnN'

# The 8 characters reserved for each module's own colors
MODULE_GLYPHS: Final = MappingProxyType(reserved_module_glyphs(palette=PALETTE))

type Cell = tuple[int, int]
type Point = tuple[float, float]
type Vector = tuple[float, float, float]


# --------------------------------------------------------------------------------------
# Eye shapes drawn on the screens (3 wide, 5 tall, centered): 'O' trace, 'P' hot, 'Q' white-hot.
# --------------------------------------------------------------------------------------
EYE_GLYPHS: Final[Mapping[str, list[str]]] = {
    # the idle eye: a glowing hexagon lozenge with a hot heart
    'open': ['.O.', 'OPO', 'OQO', 'OPO', '.O.'],
    'half': ['...', '.O.', 'OPO', 'OQO', '.O.'],
    '0': ['OPO', 'O.O', 'OQO', 'O.O', 'OPO'],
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
    'bang': ['.O.', '.O.', '.P.', '...', '.Q.'],
    'question': ['OPO', '..O', '.O.', '...', '.Q.'],
    'spiral': ['OOO', 'O.O', 'OQ.', 'O..', 'OOO'],
    'star': ['.P.', 'OQO', '.P.', '...', '...'],
    'z': ['OOO', '.O.', 'O..', '...', '...'],
    'square': ['OOO', 'O.O', 'O.O', 'O.O', 'OOO'],
    'heart': ['...', 'O.O', 'PQP', '.O.', '...'],
}
# An eye shape's size on the screen, and the columns kept when the screen is narrower
EYE_SHAPE_WIDTH: Final = 3
EYE_SHAPE_HALF_HEIGHT: Final = 2.5
EYE_SHAPE_COLUMNS: Final[Mapping[int, list[int]]] = {3: [0, 1, 2], 2: [0, 2], 1: [1]}

# Older sheets named eye states after waveforms; every one now maps to a hexagon-eye shape.
EYE_ALIASES: Final[Mapping[str, str]] = {
    'sine': 'open',
    'sine_slow': 'half',
    'sine_fast': 'open',
    'sine_low': 'half',
    'square': '8',
    'square_fast': '8',
    'spike': 'wide',
    'spike_fast': 'wide',
    'blip': 'plus',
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
    eye_left: str = 'open'  # an eye-alias or eye-shape name, or '' for a dark screen
    eye_right: str = 'open'
    eye_phase: float = 0.0  # unused by the hexagon eyes, kept so the modules' poses read alike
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
    gem: float = 0.7  # chest hexagon brightness 0..1
    tuft_lift: float = 0.0  # crest: pixels added to the spike height (negative lowers)
    tail_phase: float = 0.0  # the tail wave scrolls with this (0..1 is one full cycle)
    tail_lift: float = 0.0  # tail pixels raised at the tip


# --------------------------------------------------------------------------------------
# Parts
# --------------------------------------------------------------------------------------
BODY_CENTER: Final = (16.0, 20.2)
BODY_RADII: Final = (5.4, 6.2)
HEAD_CENTER: Final = (16.0, 12.4)
HEAD_RADII: Final = (8.4, 6.8)
SHADOW_CENTER_X: Final = 16.0
SHADOW_CENTER_Y: Final = 30.8
# Shadow pixels whose ellipsoid normal points this much toward the viewer are the darker ring
SHADOW_CORE: Final = 0.55
# A view this much sideways or less shows the feet from the front or back: a second toe
FRONT_FOOT_VIEW: Final = 0.4
# Tail strands: their color changes this far along, and the tip glyph shows past the second
TAIL_LIGHTER_FROM: Final = 0.7
TAIL_TIP_FROM: Final = 0.9
# Seen from the front (less than this much sideways) a tail facing the viewer is foreshortened
TAIL_FRONT_VIEW: Final = 0.9

HEX_SIZE: Final = 2.7  # circumradius in pixels of the pointy-top honeycomb cells
# The few honeycomb cells that glow: (7 * q + 13 * r) % 11 == 0; the glow is brighter in light
LIT_CELL_DARK_BELOW: Final = 0.45


def hex_cell(*, x: float, y: float) -> Cell:
    """Return the axial coordinates of the pointy-top hexagon containing a pixel position.

    Returns:
        The hexagon's (q, r).

    """
    q = (math.sqrt(3.0) / 3.0 * x - y / 3.0) / HEX_SIZE
    r = (2.0 / 3.0 * y) / HEX_SIZE
    cube_x, cube_z = q, r
    cube_y = -cube_x - cube_z
    round_x, round_y, round_z = round(cube_x), round(cube_y), round(cube_z)
    delta_x, delta_y, delta_z = abs(round_x - cube_x), abs(round_y - cube_y), abs(round_z - cube_z)
    if delta_x > delta_y and delta_x > delta_z:
        round_x = -round_y - round_z
    elif delta_y > delta_z:
        round_y = -round_x - round_z
    else:
        round_z = -round_x - round_y
    return round_x, round_z


def hex_edge(*, cell: Cell, origin: Cell) -> bool:
    """Return whether a pixel is on the honeycomb walls (the origin moves with the body).

    Returns:
        Whether the pixel is on a wall.

    """
    column, row = cell[0] - origin[0], cell[1] - origin[1]
    here = hex_cell(x=column, y=row)
    return here != hex_cell(x=column + 1, y=row) or here != hex_cell(x=column, y=row + 1)


def hex_lit(*, cell: Cell, origin: Cell) -> bool:
    """Return whether a pixel is in one of the few honeycomb cells that glow toxic green.

    Returns:
        Whether the cell is lit.

    """
    axial = hex_cell(x=cell[0] - origin[0], y=cell[1] - origin[1])
    return (axial[0] * 7 + axial[1] * 13) % 11 == 0


def texture_glyph(*, cell: Cell, normal: Vector, origin: Cell, belly: bool = False) -> str:
    """Near-black hexagon cells with teal walls; the belly is a lighter teal plate.

    Returns:
        The glyph.

    """
    wall = hex_edge(cell=cell, origin=origin)
    if belly:
        return shade(ramp=BELLY, normal_view=normal, shift=-2 if wall else -1)
    if wall:
        return shade(ramp=EDGE, normal_view=normal, shift=-3)
    if hex_lit(cell=cell, origin=origin):
        return 'S' if dot(first=normal, second=LIGHT) < LIT_CELL_DARK_BELOW else 'R'
    return shade(ramp=FEATHER, normal_view=normal)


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
        wave = 0.9 * math.sin(2.0 * math.pi * (0.6 * along + pose.tail_phase)) * (0.3 + 0.7 * along)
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
    """Three long wave-shaped tail strands trailing away from the facing direction.

    The strands ripple like a travelling sine wave (pose.tail_phase scrolls it). The middle
    strand is the longest and ends in a drop of Lucid cyan.
    """
    facing = direction_vector(azimuth_degrees=yaw, elevation_degrees=0)
    base = (center[0] - facing[0] * 2.6, center[1] + 3.6)
    side_view = abs(facing[0])
    front_view = 1.0 - side_view
    # seen from the front the tail is foreshortened
    reach = 0.6 + 0.4 * side_view if front_view < TAIL_FRONT_VIEW or facing[2] > 0 else 1.0
    for strand_index, length, tip_glyph in (
        (-1, 7.0 * reach, 'R'),
        (0, 9.0 * reach, 'c'),
        (1, 7.0 * reach, 'R'),
    ):
        strand = TailStrand(
            base=base,
            travel=(-facing[0] * 0.95, 0.5 + 0.5 * front_view),
            ripple=(front_view, side_view),
            strand=strand_index,
            length=length,
            spread=strand_index * (1.2 + 1.4 * front_view),
        )
        previous: Cell | None = None
        for cell, along in _tail_strand_samples(strand=strand, pose=pose):
            if cell != previous:
                glyph = '4' if along < TAIL_LIGHTER_FROM else '5'
                if along > TAIL_TIP_FROM:
                    glyph = tip_glyph
                canvas.paint(x=cell[0], y=cell[1], glyph=glyph)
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
        glyph = 'O' if elevation < FOLDED_WING_BRIGHT_TIPS else 'N'
    return glyph


def draw_body(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """The torso: honeycomb feathers, belly patch, folded wings, hexagon marks."""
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
        glyph = texture_glyph(cell=(x, y), normal=normal, origin=origin)
        if dot(first=world, second=belly_direction) > belly_cosine:
            glyph = texture_glyph(cell=(x, y), normal=normal, origin=origin, belly=True)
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
    # a zigzag hem of pointed feathers along the bottom edge
    bottom = round(center_y + radius_y) - 1
    for column in range(round(center_x - radius_x) + 1, round(center_x + radius_x)):
        if (column - origin[0]) % 2 == 0:
            canvas.paint(x=column, y=bottom + 1, glyph='3')
    draw_hex_marks(canvas, yaw=yaw, pose=pose, center=center)


HEX_BIG: Final = ['.cc.', 'c..c', 'cCdc', '.cc.']
HEX_BACK_LIT: Final = ['..RR..', '.R..R.', 'R.cC.R', '.R..R.', '..RR..']
HEX_BACK_DIM: Final = ['..SS..', '.S..S.', 'S.dd.S', '.S..S.', '..SS..']
# A hexagon mark shows from this depth toward the viewer, and in full from the second
MARK_VISIBLE: Final = 0.45
MARK_FULL: Final = 0.8
# Gem brightness from which the mark is cyan, and from which its center is white-hot
MARK_LIT: Final = 0.35
MARK_PEAK: Final = 0.7


def _hex_mark(canvas: Canvas, *, yaw: float, pose: Pose, center: Point, back: bool) -> None:
    """A Lucid-cyan hexagon on the chest, and a bigger toxic-ringed one on the back."""
    azimuth = yaw + (180.0 if back else 0.0)
    direction = direction_vector(azimuth_degrees=azimuth, elevation_degrees=-2 if back else -4)
    screen_x, screen_y, depth = project(
        point=direction,
        center=(center[0], center[1] + (0.0 if back else 1.0)),
        radius_x=BODY_RADII[0],
        radius_y=BODY_RADII[1],
    )
    if depth < MARK_VISIBLE:
        return
    cell_x, cell_y = to_cell(x=screen_x, y=screen_y)
    bright = pose.gem
    if depth < MARK_FULL:
        edge = 'c' if bright > MARK_LIT else 'd'
        canvas.paint(x=cell_x, y=cell_y - 1, glyph=edge)
        canvas.paint(x=cell_x, y=cell_y, glyph='C' if bright > MARK_PEAK else 'c')
        canvas.paint(x=cell_x, y=cell_y + 1, glyph=edge)
    elif back:
        ring = HEX_BACK_LIT if bright > MARK_LIT else HEX_BACK_DIM
        canvas.bitmap(rows=ring, x=cell_x - 2, y=cell_y - 2)
    else:
        shape = HEX_BIG if bright > MARK_LIT else [row.replace('C', 'c') for row in HEX_BIG]
        canvas.bitmap(rows=shape, x=cell_x - 1, y=cell_y - 1)


def draw_hex_marks(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """The hexagon on the chest and the one on the back, each shown when it faces the viewer."""
    _hex_mark(canvas, yaw=yaw, pose=pose, center=center, back=False)
    _hex_mark(canvas, yaw=yaw, pose=pose, center=center, back=True)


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


def _project_on_head(*, head: Head, direction: Vector) -> Vector:
    """Return where a direction from the head's center meets its surface, on screen.

    Returns:
        (screen x, screen y, depth toward the viewer).

    """
    return project(
        point=direction, center=head.center, radius_x=HEAD_RADII[0], radius_y=HEAD_RADII[1]
    )


# The crest tuft: its tallest height, how far its base sits below the head's top, its bend
CREST_HEIGHT: Final = 7.0
# Tuft pixel bands across a row, as a fraction from its left edge
CREST_LIGHT_BAND: Final = 0.3
CREST_MIDDLE_BAND: Final = 0.65
CREST_WALL_BAND: Final = 0.5
CREST_WALL_PERIOD: Final = 4


class CrestRow(BaseModel):
    """One row of the crest tuft: its screen row, center, extent and place from the base."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    row: int
    rows: int
    y: int
    center: float
    left: int
    right: int


def _crest_tuft_rows(*, head: Head, pose: Pose) -> Iterator[CrestRow]:
    """Yield the rows of the tuft, from its base to its bent tip.

    Yields:
        Each row.

    """
    yaw, center_x, center_y = head.yaw, head.center[0], head.center[1]
    radius_y = HEAD_RADII[1]
    base_x = center_x - math.sin(math.radians(yaw)) * 1.0
    base_y = center_y - radius_y * 0.93 + 1.5
    height = min(CREST_HEIGHT + pose.tuft_lift, base_y - 1.0)
    bend = 5.0 * math.cos(math.radians(yaw)) - 3.0 * math.sin(math.radians(yaw))
    squash = 0.55 + 0.45 * abs(math.cos(math.radians(yaw)))  # a side view is a narrower hat
    rows = round(height)
    for row in range(rows + 1):
        progress = row / max(1, rows)
        half_width = (2.8 * (1.0 - progress) ** 1.3 + 0.3) * squash
        center = base_x + bend * progress**1.8
        yield CrestRow(
            row=row,
            rows=rows,
            y=round(base_y - row),
            center=center,
            left=round(center - half_width),
            right=round(center + half_width),
        )


def _crest_tuft(canvas: Canvas, *, head: Head, pose: Pose) -> None:
    """One tall pointed tuft whose tip is bent sideways, like a crooked witch hat.

    The bend is toward the owl's own left (screen right from the front, screen left from
    behind) and leans back along the body in side views, so it stays one 3D shape in all eight
    directions and never flips when the owl turns.
    """
    for tuft_row in _crest_tuft_rows(head=head, pose=pose):
        for x in range(tuft_row.left, tuft_row.right + 1):
            place = (x - tuft_row.left) / max(1, tuft_row.right - tuft_row.left)
            glyph = '5' if place < CREST_LIGHT_BAND else ('4' if place < CREST_MIDDLE_BAND else '3')
            if (tuft_row.row + x) % CREST_WALL_PERIOD == 0 and 0 < tuft_row.row < tuft_row.rows:
                glyph = 'f' if place < CREST_WALL_BAND else 'e'  # a honeycomb wall catching light
            canvas.paint(x=x, y=tuft_row.y, glyph=glyph)
        if tuft_row.row == tuft_row.rows:
            canvas.paint(x=round(tuft_row.center), y=tuft_row.y, glyph='O')


def _cheeks(canvas: Canvas, *, head: Head, behind: bool) -> None:
    """Two angular cheek feathers."""
    for cheek in (-1, 1):
        direction = direction_vector(
            azimuth_degrees=head.yaw + cheek * 88.0, elevation_degrees=-6.0
        )
        base_x, base_y, depth = _project_on_head(head=head, direction=direction)
        if (depth < 0.0) != behind:
            continue
        outward = 1 if base_x >= head.center[0] else -1
        start = (round(base_x - 0.5) - outward, round(base_y - 0.5))
        canvas.line(start=start, end=(start[0] + outward * 4, start[1] + 3), glyph='4')
        canvas.line(
            start=(start[0], start[1] + 1), end=(start[0] + outward * 3, start[1] + 3), glyph='3'
        )
        canvas.paint(x=start[0] + outward * 4, y=start[1] + 3, glyph='O')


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
# The glyphs the cool rim may recolor
COOL_RIM_GLYPHS: Final = FEATHER + 'SR'
# A screen this far toward the viewer (or less) is not drawn
SCREEN_VISIBLE: Final = 0.3
# The beak shows from this depth; facing the viewer from the second; a longer wedge below the third
BEAK_VISIBLE: Final = 0.15
BEAK_FACING: Final = 0.7
BEAK_PROFILE: Final = 0.45
# Above any row: the lid limit of an open eye
NO_LID: Final = -99


def _rim_lit(*, glyph: str, normal: Vector) -> str:
    """Return a head pixel's glyph with the cool rim light and the specular fringe.

    Returns:
        The glyph.

    """
    rim = normal[2] < RIM_DEPTH
    if (
        glyph in COOL_RIM_GLYPHS
        and normal[2] < COOL_RIM_DEPTH
        and normal[0] > COOL_RIM_RIGHT
        and normal[1] < COOL_RIM_DOWN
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
    """Paint the head's feathers, rim light and screen bezels; return each screen's pixels.

    Returns:
        The left and right screens' pixels.

    """
    origin = (round(head.center[0]), round(head.center[1]))
    eye_elevation = EYE_ELEVATION + pose.head_nod
    sockets: list[set[Cell]] = [set(), set()]
    for x, y, normal in ellipsoid_pixels(
        center=head.center, radius_x=HEAD_RADII[0], radius_y=HEAD_RADII[1]
    ):
        world = view_to_world(vector=normal)
        azimuth, elevation = surface_angles(world=world)
        glyph = texture_glyph(cell=(x, y), normal=normal, origin=origin)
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
            if (
                distance <= SCREEN_EDGE
                and world[2] * math.cos(math.radians(head.yaw)) > SCREEN_BACK_LIMIT
            ):
                glyph = '6'
                sockets[index].add((x, y))
            elif distance <= BEZEL_EDGE:
                lit = dot(first=normal, second=LIGHT)
                glyph = '9' if lit > BEZEL_LIT else ('8' if lit > BEZEL_MIDDLE else '7')
        canvas.paint(x=x, y=y, glyph=_rim_lit(glyph=glyph, normal=normal))
    return sockets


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
    """Draw each screen's lid, then its eye shape."""
    eye_elevation = EYE_ELEVATION + pose.head_nod
    for index, (side, glyph_name) in enumerate(((-1, pose.eye_left), (1, pose.eye_right))):
        check_eye_name(name=EYE_ALIASES.get(glyph_name, glyph_name), known=eye_glyphs)
        eye_direction = direction_vector(
            azimuth_degrees=head.yaw + side * EYE_AZIMUTH + pose.eye_look_azimuth,
            elevation_degrees=eye_elevation + pose.eye_look_elevation,
        )
        center_screen = _project_on_head(head=head, direction=eye_direction)
        socket = sockets[index]
        if not socket or center_screen[2] < SCREEN_VISIBLE:
            continue
        open_cells = _close_lid(canvas, socket=socket, lid=pose.eye_lid)
        shape_name = EYE_ALIASES.get(glyph_name, glyph_name)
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
    """Head: honeycomb feathers, hexagon-eye screens, beak, cheeks and the crooked crest."""
    # The head turns toward the viewer so side views still show a cheek and a screen.
    head = Head(
        yaw=yaw + pose.head_turn - HEAD_TURN_TOWARD_VIEWER * math.sin(math.radians(yaw)),
        center=center,
    )
    _cheeks(canvas, head=head, behind=True)
    sockets = _draw_head_surface(canvas, head=head, pose=pose)
    _draw_screens(canvas, head=head, pose=pose, sockets=sockets, eye_glyphs=eye_glyphs)
    _draw_beak(canvas, head=head, pose=pose)
    _cheeks(canvas, head=head, behind=False)
    _crest_tuft(canvas, head=head, pose=pose)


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


# --------------------------------------------------------------------------------------
# Floating hexadecimal digits: a 3x5 font, never mirrored (the glyph rows are fixed text).
# --------------------------------------------------------------------------------------
HEX_FONT: Final[Mapping[str, list[str]]] = {
    '0': ['xxx', 'x.x', 'x.x', 'x.x', 'xxx'],
    '1': ['.x.', 'xx.', '.x.', '.x.', 'xxx'],
    '2': ['xxx', '..x', 'xxx', 'x..', 'xxx'],
    '3': ['xxx', '..x', '.xx', '..x', 'xxx'],
    '4': ['x.x', 'x.x', 'xxx', '..x', '..x'],
    '5': ['xxx', 'x..', 'xxx', '..x', 'xxx'],
    '6': ['xxx', 'x..', 'xxx', 'x.x', 'xxx'],
    '7': ['xxx', '..x', '.x.', '.x.', '.x.'],
    '8': ['xxx', 'x.x', 'xxx', 'x.x', 'xxx'],
    '9': ['xxx', 'x.x', 'xxx', '..x', 'xxx'],
    'A': ['.x.', 'x.x', 'xxx', 'x.x', 'x.x'],
    'B': ['xx.', 'x.x', 'xx.', 'x.x', 'xx.'],
    'C': ['.xx', 'x..', 'x..', 'x..', '.xx'],
    'D': ['xx.', 'x.x', 'x.x', 'x.x', 'xx.'],
    'E': ['xxx', 'x..', 'xx.', 'x..', 'xxx'],
    'F': ['xxx', 'x..', 'xx.', 'x..', 'x..'],
}


def draw_hex_digit(
    canvas: Canvas, *, digit: str, cell: Cell, glyph: str = 'O', hot: str = 'P'
) -> None:
    """Stamp one hexadecimal digit with its top-left at ``cell``; the top row is the hot color."""
    x, y = cell
    for row_index, row in enumerate(HEX_FONT[digit]):
        for column, mark in enumerate(row):
            if mark == 'x':
                canvas.paint(x=x + column, y=y + row_index, glyph=hot if row_index == 0 else glyph)
