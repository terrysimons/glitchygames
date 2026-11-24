"""Hex: palette and drawing API for the 32x32 glyph-grid owl.

Design: an angular witch owl. Near-black feathers tiled with a honeycomb of faint teal hexagon
edges (a few cells lit toxic green), deep-teal wings with sawtooth tips, one tall crest tuft
whose point is bent sideways like a crooked witch hat, spiky cheeks, glowing toxic-green
hexagon eyes in dark sockets, a small Lucid-cyan hexagon on the chest and on the back, and a
fan tail ending in a cyan tip. Hexadecimal digits float up when it casts (the emotes).

Everything is a function of a yaw angle, as in Hertz's owl.py (same sheet format and pose
model; the pipeline was copied and the drawing is Hex's own): shaded ellipsoids lit from the
upper left, every part placed on the sphere by angle, so the eight directions share one code
path and west views are rendered, not mirrored.

Conventions: x grows right, y grows down, a frame is a list of 32 strings of 32 glyphs.
"""

import math
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict

if TYPE_CHECKING:
    from collections.abc import Iterator

SIZE = 32
DIRECTIONS = ('s', 'se', 'e', 'ne', 'n', 'nw', 'w', 'sw')
# Facing angle in degrees. 0 faces the viewer; +90 faces screen right (east); 180 faces away.
YAW = {name: index * 45.0 for index, name in enumerate(DIRECTIONS)}
KEY = '@'

# glyph: (red, green, blue, alpha). Navy body, phosphor-green screens and accents.
PALETTE: dict[str, tuple[int, int, int, int]] = {
    '@': (255, 0, 255, 255),  # transparency key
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
}

# Soft glyphs are not part of the silhouette: no outline is drawn around them.
SOFT_GLYPHS = frozenset('HIzx')

EYE_HALF_WIDTH = 22.0  # degrees of azimuth
EYE_HALF_HEIGHT = 27.0  # degrees of elevation
FEATHER = '12345'
FACE_DISC = '789'
BELLY = 'abef'
EDGE = 'abef'
WING = 'kKnN'

MODULE_GLYPHS: dict[str, str] = {}  # filled below: 8 reserved glyphs per module


def _reserve() -> None:
    allowed = 'aAbBcCdDeEfFgGhHiIjJkKlLmMnNoOpPqQrRsStTuUvVwWxXyYzZ0123456789@'
    free = [glyph for glyph in allowed if glyph not in PALETTE]  # '.' stays transparent in bitmaps
    for index, module in enumerate(('locomotion', 'emotes_a', 'emotes_b')):
        MODULE_GLYPHS[module] = ''.join(free[index * 8 : index * 8 + 8])


_reserve()


# --------------------------------------------------------------------------------------
# Canvas
# --------------------------------------------------------------------------------------
class Canvas:
    """A 32x32 grid of glyphs. Out-of-range writes are ignored."""

    def __init__(self) -> None:
        self.grid = [[KEY] * SIZE for _ in range(SIZE)]

    def get(self, x: int, y: int) -> str:
        if 0 <= x < SIZE and 0 <= y < SIZE:
            return self.grid[y][x]
        return KEY

    def set(self, x: int, y: int, glyph: str, *, only_empty: bool = False) -> None:
        if 0 <= x < SIZE and 0 <= y < SIZE and (not only_empty or self.grid[y][x] == KEY):
            self.grid[y][x] = glyph

    def rows(self) -> list[str]:
        return [''.join(row) for row in self.grid]

    def line(self, x0: int, y0: int, x1: int, y1: int, glyph: str) -> None:
        steps = max(abs(x1 - x0), abs(y1 - y0), 1)
        for step in range(steps + 1):
            self.set(
                round(x0 + (x1 - x0) * step / steps), round(y0 + (y1 - y0) * step / steps), glyph
            )

    def bitmap(
        self, rows: list[str], x: int, y: int, *, clip: set[tuple[int, int]] | None = None
    ) -> None:
        """Stamp rows of glyphs with top-left at (x, y); '.' is transparent."""
        for row_index, row in enumerate(rows):
            for column, glyph in enumerate(row):
                if glyph != '.' and (clip is None or (x + column, y + row_index) in clip):
                    self.set(x + column, y + row_index, glyph)

    def outline(self, glyph: str = 'o') -> None:
        solid = {
            (x, y)
            for y in range(SIZE)
            for x in range(SIZE)
            if self.grid[y][x] != KEY and self.grid[y][x] not in SOFT_GLYPHS
        }
        for y in range(SIZE):
            for x in range(SIZE):
                if self.grid[y][x] == KEY and any(
                    (x + dx, y + dy) in solid for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))
                ):
                    self.grid[y][x] = glyph

    def halo(self, strength: float, *, near: str = 'H', far: str = 'I') -> None:
        """Soft glow rings around the outline. strength 0..1: 0 none, 0.5 near ring, 1 both."""
        if strength <= 0.05:
            return
        outline_cells = [(x, y) for y in range(SIZE) for x in range(SIZE) if self.grid[y][x] == 'o']
        ring_near = []
        for x, y in outline_cells:
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                if self.get(x + dx, y + dy) == KEY:
                    ring_near.append((x + dx, y + dy))
        for x, y in ring_near:
            self.set(x, y, far if strength < 0.5 else near, only_empty=True)
        if strength >= 0.5:
            for x, y in set(ring_near):
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    self.set(x + dx, y + dy, far, only_empty=True)


# --------------------------------------------------------------------------------------
# Geometry helpers
# --------------------------------------------------------------------------------------
PITCH = math.radians(20.0)
_LIGHT = (-0.5, 0.6, 0.62)
_LIGHT_LENGTH = math.sqrt(sum(component * component for component in _LIGHT))
LIGHT = tuple(component / _LIGHT_LENGTH for component in _LIGHT)

Vector = tuple[float, float, float]


def direction_vector(azimuth_degrees: float, elevation_degrees: float) -> Vector:
    """World unit vector. Azimuth 0 points at the viewer, +90 to screen right; y is up."""
    azimuth = math.radians(azimuth_degrees)
    elevation = math.radians(elevation_degrees)
    return (
        math.sin(azimuth) * math.cos(elevation),
        math.sin(elevation),
        math.cos(azimuth) * math.cos(elevation),
    )


def world_to_view(x: float, y: float, z: float) -> Vector:
    """Apply the camera pitch (looking down). Returns (right, up, toward-viewer) in view space."""
    return (x, y * math.cos(PITCH) - z * math.sin(PITCH), y * math.sin(PITCH) + z * math.cos(PITCH))


def view_to_world(x: float, y: float, z: float) -> Vector:
    return (
        x,
        y * math.cos(PITCH) + z * math.sin(PITCH),
        -y * math.sin(PITCH) + z * math.cos(PITCH),
    )


def dot(first: Vector, second: Vector) -> float:
    return sum(a * b for a, b in zip(first, second, strict=True))


def pick(ramp: str, brightness: float) -> str:
    """Pick a ramp glyph for brightness 0..1."""
    index = min(len(ramp) - 1, max(0, int(brightness * len(ramp))))
    return ramp[index]


def shade(ramp: str, normal_view: Vector, *, shift: int = 0) -> str:
    lambert = max(0.0, dot(normal_view, LIGHT))
    index = min(len(ramp) - 1, max(0, int((0.08 + 0.8 * lambert) * len(ramp)) + shift))
    return ramp[index]


def mesh_cell(x: int, y: int, origin_x: int, origin_y: int, *, lines: bool = False) -> bool:
    """True on the wire-mesh crossing points (or, with lines, the whole diagonal wires).

    The origin moves with the body so the texture never swims.
    """
    column, row = x - origin_x, y - origin_y
    if lines:
        return (column + row) % 4 == 0 or (column - row) % 4 == 0
    return (column + row) % 4 == 0 and (column - row) % 4 == 0


def ellipsoid_pixels(
    center_x: float, center_y: float, radius_x: float, radius_y: float
) -> Iterator[tuple[int, int, Vector]]:
    """Yield (x, y, view-space normal) for each pixel of an ellipsoid seen from the front."""
    for y in range(math.floor(center_y - radius_y), math.ceil(center_y + radius_y) + 1):
        for x in range(math.floor(center_x - radius_x), math.ceil(center_x + radius_x) + 1):
            u = (x + 0.5 - center_x) / radius_x
            v = (center_y - (y + 0.5)) / radius_y
            squared = u * u + v * v
            if squared <= 1.0:
                yield x, y, (u, v, math.sqrt(1.0 - squared))


def project(
    point: Vector, center_x: float, center_y: float, radius_x: float, radius_y: float
) -> tuple[float, float, float]:
    """World point (unit-sphere space) to screen (x, y) plus view depth."""
    view_x, view_y, view_z = world_to_view(*point)
    return center_x + view_x * radius_x, center_y - view_y * radius_y, view_z


def angle_difference(first: float, second: float) -> float:
    return (first - second + 180.0) % 360.0 - 180.0


# --------------------------------------------------------------------------------------
# Eye shapes drawn on the screens (3 wide, 5 tall, centered): 'O' trace, 'P' hot, 'Q' white-hot.
# --------------------------------------------------------------------------------------
EYE_GLYPHS: dict[str, list[str]] = {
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
}
EYE_GLYPHS['heart'] = ['...', 'O.O', 'PQP', '.O.', '...']

# Older sheets named eye states after waveforms; every one now maps to a hexagon-eye shape.
WAVES: dict[str, str] = {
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

    body_dx: int = 0
    body_dy: int = 0
    breath: float = 0.0  # 0..1, fattens the body slightly
    head_dx: int = 0  # head offset from its neutral spot over the body
    head_dy: int = 0
    head_turn: float = 0.0  # degrees the head turns away from the body yaw
    head_nod: float = 0.0  # degrees of pitch added to screen/beak elevation
    eye_left: str = 'open'  # a WAVES or EYE_GLYPHS name, or '' for a dark screen
    eye_right: str = 'open'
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
    shadow_dx: int = 0
    glow: float = 0.6  # outer halo strength 0..1
    gem: float = 0.7  # chest wave brightness 0..1
    tuft_lift: float = 0.0  # crest: pixels added to the spike height (negative lowers)
    tail_phase: float = 0.0  # the tail wave scrolls with this (0..1 is one full cycle)
    tail_lift: float = 0.0  # tail pixels raised at the tip


# --------------------------------------------------------------------------------------
# Parts
# --------------------------------------------------------------------------------------
BODY_CENTER = (16.0, 20.2)
BODY_RADII = (5.4, 6.2)
HEAD_CENTER = (16.0, 12.4)
HEAD_RADII = (8.4, 6.8)


HEX_SIZE = 2.7  # circumradius in pixels of the pointy-top honeycomb cells


def hex_cell(x: float, y: float) -> tuple[int, int]:
    """Axial coordinates of the pointy-top hexagon containing pixel position (x, y)."""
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


def hex_edge(x: int, y: int, origin_x: int, origin_y: int) -> bool:
    """True on the honeycomb walls. The origin moves with the body so the texture never swims."""
    column, row = x - origin_x, y - origin_y
    here = hex_cell(column, row)
    return here != hex_cell(column + 1, row) or here != hex_cell(column, row + 1)


def hex_lit(x: int, y: int, origin_x: int, origin_y: int) -> bool:
    """True for the few honeycomb cells that glow toxic green."""
    cell = hex_cell(x - origin_x, y - origin_y)
    return (cell[0] * 7 + cell[1] * 13) % 11 == 0


def texture_glyph(
    x: int, y: int, normal: Vector, origin_x: int, origin_y: int, *, belly: bool = False
) -> str:
    """Near-black hexagon cells with teal walls; the belly is a lighter teal plate."""
    wall = hex_edge(x, y, origin_x, origin_y)
    if belly:
        return shade(BELLY, normal, shift=-2 if wall else -1)
    if wall:
        return shade(EDGE, normal, shift=-3)
    if hex_lit(x, y, origin_x, origin_y):
        return 'S' if dot(normal, LIGHT) < 0.45 else 'R'
    return shade(FEATHER, normal)


def draw_shadow(canvas: Canvas, *, center_x: float, scale: float = 1.0) -> None:
    """Soft two-ring ground shadow in the last rows. Paints empty pixels only."""
    if scale <= 0.05:
        return
    for x, y, normal in ellipsoid_pixels(center_x, 30.8, 7.0 * scale, 1.9 * scale):
        canvas.set(x, y, 'z' if normal[2] > 0.55 else 'x', only_empty=True)


def draw_feet(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, bottom: int = 27) -> None:
    """Two thin lime feet. Toes point where the owl faces. Draw before the body."""
    facing = direction_vector(yaw, 0)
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
        canvas.set(base_x, base_y, 'B')
        canvas.set(base_x, base_y + 1, 'B')
        canvas.set(toe_x, toe_y + 1, 'B')
        canvas.set(toe_x, toe_y + 2, 't')
        if abs(facing[0]) < 0.4:  # front or back view: a second toe
            canvas.set(base_x + 1, base_y + 1, 'B')
            canvas.set(base_x - 1, base_y + 1, 'B')


def draw_tail(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """Three long wave-shaped tail strands trailing away from the facing direction.

    The strands ripple like a travelling sine wave (pose.tail_phase scrolls it). The middle
    strand is the longest and ends in a drop of Lucid cyan.
    """
    facing = direction_vector(yaw, 0)
    base_x = center_x - facing[0] * 2.6
    base_y = center_y + 3.6
    side_view = abs(facing[0])
    front_view = 1.0 - side_view
    # direction of travel along the strand and the sideways direction of the ripple
    travel = (-facing[0] * 0.95, 0.5 + 0.5 * front_view)
    ripple = (front_view, side_view)
    reach = (
        0.6 + 0.4 * side_view if front_view < 0.9 or facing[2] > 0 else 1.0
    )  # seen from the front the tail is foreshortened
    for strand, length, tip_glyph in (
        (-1, 7.0 * reach, 'R'),
        (0, 9.0 * reach, 'c'),
        (1, 7.0 * reach, 'R'),
    ):
        spread = strand * (1.2 + 1.4 * front_view)
        previous: tuple[int, int] | None = None
        steps = int(length * 2)
        for step in range(steps + 1):
            along = step / steps
            wave = (
                0.9
                * math.sin(2.0 * math.pi * (0.6 * along + pose.tail_phase))
                * (0.3 + 0.7 * along)
            )
            x = base_x + travel[0] * length * along + ripple[0] * (wave + spread * along)
            y = (
                base_y
                + travel[1] * length * along
                + ripple[1] * (wave + strand * 1.1 * along)
                - pose.tail_lift * along
            )
            cell = (round(x - 0.5), round(y - 0.5))
            if cell != previous:
                glyph = '4' if along < 0.7 else '5'
                if along > 0.9:
                    glyph = tip_glyph
                canvas.set(*cell, glyph)
                previous = cell


def draw_body(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """The torso: sine-striped feathers, belly patch, folded wings, chest wave."""
    radius_x = BODY_RADII[0] + 0.4 * pose.breath
    radius_y = BODY_RADII[1] + 0.25 * pose.breath
    belly_direction = direction_vector(yaw, -6)
    belly_cos = math.cos(math.radians(40))
    wing_centers = [yaw + 104.0, yaw - 104.0] if pose.wings == 'folded' else []
    origin_x, origin_y = round(center_x), round(center_y)
    for x, y, normal in ellipsoid_pixels(center_x, center_y, radius_x, radius_y):
        world = view_to_world(*normal)
        glyph = texture_glyph(x, y, normal, origin_x, origin_y)
        if dot(world, belly_direction) > belly_cos:
            glyph = texture_glyph(x, y, normal, origin_x, origin_y, belly=True)
        azimuth = math.degrees(math.atan2(world[0], world[2]))
        elevation = math.degrees(math.asin(max(-1.0, min(1.0, world[1]))))
        for wing_center in wing_centers:
            taper = (elevation + 64.0) / 118.0
            if (
                taper > 0.0
                and abs(angle_difference(azimuth, wing_center)) <= 44.0 * math.sqrt(taper)
                and elevation < 52.0
            ):
                feather_line = int((elevation + 64.0) / 10.0) % 2 == 0 and elevation < 20.0
                glyph = shade(WING, normal, shift=-1 if feather_line else 0)
                if elevation < -34.0 and (x + y) % 2 == 0:
                    glyph = 'O' if elevation < -48.0 else 'N'
        canvas.set(x, y, glyph)
    # a zigzag hem of pointed feathers along the bottom edge
    bottom = round(center_y + radius_y) - 1
    for column in range(round(center_x - radius_x) + 1, round(center_x + radius_x)):
        if (column - origin_x) % 2 == 0:
            canvas.set(column, bottom + 1, '3')
    draw_chest_wave(canvas, yaw, pose, center_x=center_x, center_y=center_y)


HEX_BIG = ['.cc.', 'c..c', 'cCdc', '.cc.']
HEX_SMALL = ['.c.', 'cCc', '.c.']


def _hex_mark(
    canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float, back: bool
) -> None:
    """A Lucid-cyan hexagon on the chest, and a bigger toxic-ringed one on the back."""
    azimuth = yaw + (180.0 if back else 0.0)
    direction = direction_vector(azimuth, -2 if back else -4)
    screen_x, screen_y, depth = project(
        direction, center_x, center_y + (0.0 if back else 1.0), BODY_RADII[0], BODY_RADII[1]
    )
    if depth < 0.45:
        return
    cell_x, cell_y = round(screen_x - 0.5), round(screen_y - 0.5)
    bright = pose.gem
    if depth < 0.8:
        canvas.set(cell_x, cell_y - 1, 'c' if bright > 0.35 else 'd')
        canvas.set(cell_x, cell_y, 'C' if bright > 0.7 else 'c')
        canvas.set(cell_x, cell_y + 1, 'c' if bright > 0.35 else 'd')
        return
    if back:
        ring = (
            ['..RR..', '.R..R.', 'R.cC.R', '.R..R.', '..RR..']
            if bright > 0.35
            else ['..SS..', '.S..S.', 'S.dd.S', '.S..S.', '..SS..']
        )
        canvas.bitmap(ring, cell_x - 2, cell_y - 2)
        return
    shape = HEX_BIG if bright > 0.35 else [row.replace('C', 'c') for row in HEX_BIG]
    canvas.bitmap(shape, cell_x - 1, cell_y - 1)


def draw_chest_wave(
    canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float
) -> None:
    _hex_mark(canvas, yaw, pose, center_x=center_x, center_y=center_y, back=False)
    _hex_mark(canvas, yaw, pose, center_x=center_x, center_y=center_y, back=True)


def _spread_wing(
    canvas: Canvas, yaw: float, pose: Pose, side: int, *, center_x: float, center_y: float
) -> None:
    radians = math.radians(yaw)
    facing = (math.sin(radians), 0.0, math.cos(radians))
    lateral = (math.cos(radians) * side, 0.0, -math.sin(radians) * side)
    angle = math.radians(pose.wing_angle)
    up = (0.0, 1.0, 0.0)
    span, chord = pose.wing_span, pose.wing_chord
    shoulder = tuple(lateral[i] * 4.0 + up[i] * 2.4 for i in range(3))
    tip_direction = tuple(lateral[i] * math.cos(angle) + up[i] * math.sin(angle) for i in range(3))
    tip = tuple(
        shoulder[i] + tip_direction[i] * span + facing[i] * pose.wing_sweep for i in range(3)
    )

    def point(base: Vector, along: float) -> Vector:
        return tuple(base[i] + facing[i] * along for i in range(3))

    leading_root, trailing_root = point(shoulder, 1.2), point(shoulder, -chord)
    leading_tip, trailing_tip = point(tip, 0.4), point(tip, -chord * 0.55)
    span_steps = max(10, int(span * 3.5))
    chord_steps = max(8, int(chord * 3.5))
    feathers = 4
    for span_index in range(span_steps + 1):
        u = span_index / span_steps
        # sawtooth trailing edge: each feather ends in a point toward the wing tip
        edge = 0.62 + 0.38 * ((u * feathers) % 1.0) if u < 0.96 else 0.5
        for chord_index in range(chord_steps + 1):
            v = chord_index / chord_steps
            if v > edge:
                continue
            lead = tuple(leading_root[i] + (leading_tip[i] - leading_root[i]) * u for i in range(3))
            trail = tuple(
                trailing_root[i] + (trailing_tip[i] - trailing_root[i]) * u for i in range(3)
            )
            world = tuple(lead[i] + (trail[i] - lead[i]) * v for i in range(3))
            view_x, view_y, _ = world_to_view(*world)
            view_y -= (
                v * chord * 0.62
            )  # feathers hang in screen space so an edge-on wing keeps a width
            pixel_x, pixel_y = round(center_x + view_x - 0.5), round(center_y - view_y - 0.5)
            if v < 0.12:
                glyph = 'N'
            elif v < 0.45:
                glyph = 'n'
            elif v < 0.78:
                glyph = 'K'
            else:
                glyph = 'k'
            if v > edge - 0.12 and v > 0.5:
                glyph = 'O'  # phosphor feather tips
            canvas.set(pixel_x, pixel_y, glyph)


def _side_wing(
    canvas: Canvas, yaw: float, pose: Pose, side: int, *, center_x: float, center_y: float
) -> None:
    """A wing seen from the side: it pivots at the shoulder in the screen plane, like a lever.

    Used for the east-ish and west-ish views, where a true 3D wing would collapse into a thin
    line. Wing angle 90 points straight up, 0 straight back, negative down and back. The wing on
    the far side is drawn a little higher, shorter and darker, so the pair reads as two wings.
    """
    sine = math.sin(math.radians(yaw))
    back = -1.0 if sine > 0 else 1.0  # screen x direction away from where the owl faces
    near = -sine * side > 0.0 or abs(sine) < 0.3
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
        center_x + back * 1.5 + (0.0 if near else back * 0.5),
        center_y - 2.4 - (0.0 if near else 1.5),
    )
    steps_along = max(12, int(span * 4))
    steps_across = max(8, int(chord * 4))
    feathers = 4
    for along_index in range(steps_along + 1):
        u = along_index / steps_along
        edge = 0.6 + 0.4 * ((u * feathers) % 1.0) if u < 0.95 else 0.45
        width = chord * (1.0 - 0.4 * u)
        for across_index in range(steps_across + 1):
            v = across_index / steps_across
            if v > edge:
                continue
            x = root[0] + axis[0] * span * u + perpendicular[0] * width * (v - 0.25)
            y = root[1] + axis[1] * span * u + perpendicular[1] * width * (v - 0.25)
            if v < 0.14:
                level = 3
            elif v < 0.45:
                level = 2
            elif v < 0.78:
                level = 1
            else:
                level = 0
            if not near:
                level = max(0, level - 1)
            glyph = WING[level]
            if v > edge - 0.12 and v > 0.5:
                glyph = 'O' if near else 'R'
            canvas.set(round(x - 0.5), round(y - 0.5), glyph)


def _wing(
    canvas: Canvas, yaw: float, pose: Pose, side: int, *, center_x: float, center_y: float
) -> None:
    if abs(math.sin(math.radians(yaw))) > 0.5:
        _side_wing(canvas, yaw, pose, side, center_x=center_x, center_y=center_y)
    else:
        _spread_wing(canvas, yaw, pose, side, center_x=center_x, center_y=center_y)


def draw_wings_behind(
    canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float
) -> None:
    """Spread wings that sit behind the body (draw before draw_body)."""
    if pose.wings != 'spread':
        return
    radians = math.radians(yaw)
    for side in (-1, 1):
        depth = -math.sin(radians) * side
        if depth <= 0.3:
            _wing(canvas, yaw, pose, side, center_x=center_x, center_y=center_y)


def draw_wings_front(
    canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float
) -> None:
    """Spread wings that sit in front of the body (draw after draw_body)."""
    if pose.wings != 'spread':
        return
    radians = math.radians(yaw)
    for side in (-1, 1):
        depth = -math.sin(radians) * side
        if depth > 0.3:
            _wing(canvas, yaw, pose, side, center_x=center_x, center_y=center_y)


def _crest_tuft(
    canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float
) -> None:
    """One tall pointed tuft whose tip is bent sideways, like a crooked witch hat.

    The bend is toward the owl's own left (screen right from the front, screen left from
    behind) and leans back along the body in side views, so it stays one 3D shape in all eight
    directions and never flips when the owl turns.
    """
    radius_y = HEAD_RADII[1]
    base_x = center_x - math.sin(math.radians(yaw)) * 1.0
    base_y = center_y - radius_y * 0.93 + 1.5
    height = min(7.0 + pose.tuft_lift, base_y - 1.0)
    bend = 5.0 * math.cos(math.radians(yaw)) - 3.0 * math.sin(math.radians(yaw))
    squash = 0.55 + 0.45 * abs(math.cos(math.radians(yaw)))  # a side view is a narrower hat
    rows = int(round(height))
    for row in range(rows + 1):
        progress = row / max(1, rows)
        half_width = (2.8 * (1.0 - progress) ** 1.3 + 0.3) * squash
        center = base_x + bend * progress**1.8
        y = round(base_y - row)
        left, right = round(center - half_width), round(center + half_width)
        for x in range(left, right + 1):
            place = (x - left) / max(1, right - left)
            glyph = '5' if place < 0.3 else ('4' if place < 0.65 else '3')
            if (row + x) % 4 == 0 and 0 < row < rows:
                glyph = 'f' if place < 0.5 else 'e'  # a honeycomb wall catching the light
            canvas.set(x, y, glyph)
        if row == rows:
            canvas.set(round(center), y, 'O')


def _cheeks(canvas: Canvas, yaw: float, *, center_x: float, center_y: float, behind: bool) -> None:
    """Two angular cheek feathers."""
    radius_x, radius_y = HEAD_RADII
    for cheek in (-1, 1):
        direction = direction_vector(yaw + cheek * 88.0, -6.0)
        base_x, base_y, depth = project(direction, center_x, center_y, radius_x, radius_y)
        if (depth < 0.0) != behind:
            continue
        outward = 1 if base_x >= center_x else -1
        start = (round(base_x - 0.5) - outward, round(base_y - 0.5))
        canvas.line(start[0], start[1], start[0] + outward * 4, start[1] + 3, '4')
        canvas.line(start[0], start[1] + 1, start[0] + outward * 3, start[1] + 3, '3')
        canvas.set(start[0] + outward * 4, start[1] + 3, 'O')


def draw_head(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """Head: striped navy feathers, oscilloscope-screen eyes with waveforms, beak, crest."""
    # The head turns about 28 degrees toward the viewer so side views still show a cheek and a screen.
    head_yaw = yaw + pose.head_turn - 28.0 * math.sin(math.radians(yaw))
    radius_x, radius_y = HEAD_RADII
    origin_x, origin_y = round(center_x), round(center_y)
    _cheeks(canvas, head_yaw, center_x=center_x, center_y=center_y, behind=True)
    eye_azimuth = 34.0
    eye_elevation = 3.0 + pose.head_nod
    eye_directions = [
        direction_vector(
            head_yaw + side * eye_azimuth + pose.eye_look_azimuth,
            eye_elevation + pose.eye_look_elevation,
        )
        for side in (-1, 1)
    ]
    sockets: list[set[tuple[int, int]]] = [set(), set()]
    for x, y, normal in ellipsoid_pixels(center_x, center_y, radius_x, radius_y):
        world = view_to_world(*normal)
        elevation = math.degrees(math.asin(max(-1.0, min(1.0, world[1]))))
        glyph = texture_glyph(x, y, normal, origin_x, origin_y)
        azimuth = math.degrees(math.atan2(world[0], world[2]))
        for index, side in enumerate((-1, 1)):
            offset_azimuth = angle_difference(azimuth, head_yaw + side * eye_azimuth) * math.cos(
                math.radians(elevation)
            )
            offset_elevation = elevation - eye_elevation
            # a superellipse: a rounded-rectangle screen with a steel bezel around it
            distance = (
                abs(offset_azimuth / EYE_HALF_WIDTH) ** 3
                + abs(offset_elevation / EYE_HALF_HEIGHT) ** 3
            )
            if distance <= 1.0 and world[2] * math.cos(math.radians(head_yaw)) > -2:
                glyph = '6'
                sockets[index].add((x, y))
            elif distance <= 1.7:
                glyph = (
                    '9'
                    if dot(normal, LIGHT) > 0.35
                    else ('8' if dot(normal, LIGHT) > -0.1 else '7')
                )
        rim = normal[2] < 0.42
        if glyph in FEATHER + 'SR' and normal[2] < 0.3 and normal[0] > 0.3 and normal[1] < -0.1:
            glyph = 'h'
        elif glyph in FEATHER and rim and dot(normal, LIGHT) > 0.62 and normal[1] > 0.15:
            glyph = 'g'
        canvas.set(x, y, glyph)
    # screens: a dim center line, then the trace
    for index, glyph_name in enumerate((pose.eye_left, pose.eye_right)):
        center_screen = project(eye_directions[index], center_x, center_y, radius_x, radius_y)
        depth = center_screen[2]
        socket = sockets[index]
        if not socket or depth < 0.3:
            continue
        ys = [y for _, y in socket]
        top, bottom = min(ys), max(ys)
        lid_limit = top + (bottom - top + 1) * pose.eye_lid if pose.eye_lid > 0.0 else -99
        open_cells = {cell for cell in socket if cell[1] >= lid_limit}
        for x, y in socket:
            if y < lid_limit:
                canvas.set(x, y, '7')
        glyph_name = WAVES.get(glyph_name, glyph_name)
        if glyph_name in EYE_GLYPHS:
            rows = EYE_GLYPHS[glyph_name]
            width = max(1, min(3, round(3 * depth * 1.1)))
            columns = {3: [0, 1, 2], 2: [0, 2], 1: [1]}[width]
            squashed = [''.join(row[column] for column in columns) for row in rows]
            left = round(center_screen[0] - width / 2.0)
            top_row = round(center_screen[1] - 2.5)
            canvas.bitmap(squashed, left, top_row, clip=open_cells)
    # beak
    beak_direction = direction_vector(head_yaw, -14.0 + pose.head_nod)
    base_x, base_y, depth = project(beak_direction, center_x, center_y, radius_x, radius_y)
    if depth > 0.15:
        cell_x, cell_y = round(base_x - 0.5), round(base_y - 0.5)
        if depth > 0.7:  # facing the viewer: a two-pixel beak
            canvas.set(cell_x, cell_y, 'B')
            canvas.set(cell_x - 1, cell_y, 'B')
            canvas.set(cell_x, cell_y + 1, 't')
            canvas.set(cell_x - 1, cell_y + 1, 't')
        else:  # three-quarter or profile: a little wedge pointing outward
            outward = 1 if base_x >= center_x else -1
            canvas.set(cell_x, cell_y, 'B')
            canvas.set(cell_x + outward, cell_y, 'B')
            canvas.set(cell_x, cell_y + 1, 't')
            if depth < 0.45:
                canvas.set(cell_x + outward * 2, cell_y + 1, 't')
        for gap in range(pose.beak_open):
            canvas.set(cell_x, cell_y + 2 + gap, 'o')
            canvas.set(cell_x - 1, cell_y + 2 + gap, 'o')
    _cheeks(canvas, head_yaw, center_x=center_x, center_y=center_y, behind=False)
    _crest_tuft(canvas, head_yaw, pose, center_x=center_x, center_y=center_y)


def draw_owl(direction: str, pose: Pose | None = None, *, finalize: bool = True) -> Canvas:
    """Draw the whole owl facing `direction` ('s', 'se', ..., 'sw').

    With finalize=False the outline, halo and shadow are skipped so a module can add props first;
    then call finalize_canvas(canvas, pose).
    """
    pose = pose or Pose()
    yaw = YAW[direction]
    canvas = Canvas()
    body_x = BODY_CENTER[0] + pose.body_dx
    body_y = BODY_CENTER[1] + pose.body_dy
    head_x = HEAD_CENTER[0] + pose.body_dx + pose.head_dx
    head_y = HEAD_CENTER[1] + pose.body_dy + pose.head_dy
    facing_away = math.cos(math.radians(yaw)) < -0.2
    draw_wings_behind(canvas, yaw, pose, center_x=body_x, center_y=body_y)
    if not facing_away:
        draw_tail(canvas, yaw, pose, center_x=body_x, center_y=body_y)
    if pose.feet:
        draw_feet(canvas, yaw, pose, center_x=body_x, bottom=round(body_y + BODY_RADII[1]))
    draw_body(canvas, yaw, pose, center_x=body_x, center_y=body_y)
    if facing_away:
        draw_tail(canvas, yaw, pose, center_x=body_x, center_y=body_y)
    draw_head(canvas, yaw, pose, center_x=head_x, center_y=head_y)
    draw_wings_front(canvas, yaw, pose, center_x=body_x, center_y=body_y)
    if finalize:
        finalize_canvas(canvas, pose)
    return canvas


def finalize_canvas(canvas: Canvas, pose: Pose | None = None) -> None:
    """Outline, halo and ground shadow. Call once, after any props have been drawn."""
    pose = pose or Pose()
    canvas.outline()
    canvas.halo(pose.glow)
    draw_shadow(canvas, center_x=16.0 + pose.shadow_dx, scale=pose.shadow)


def owl_rows(direction: str, pose: Pose | None = None) -> list[str]:
    """Convenience: the finished frame as 32 strings."""
    return draw_owl(direction, pose).rows()


# --------------------------------------------------------------------------------------
# Floating hexadecimal digits: a 3x5 font, never mirrored (the glyph rows are fixed text).
# --------------------------------------------------------------------------------------
HEX_FONT: dict[str, list[str]] = {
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
    canvas: Canvas, digit: str, x: int, y: int, *, glyph: str = 'O', hot: str = 'P'
) -> None:
    """Stamp one hexadecimal digit with its top-left at (x, y); the top row is the hot color."""
    for row_index, row in enumerate(HEX_FONT[digit]):
        for column, mark in enumerate(row):
            if mark == 'x':
                canvas.set(x + column, y + row_index, hot if row_index == 0 else glyph)
