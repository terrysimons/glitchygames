"""Patch: palette and drawing API for the 32x32 glyph-grid owl.

Design: a scrappy patchwork rag-doll owl stitched from mismatched fabric (mustard, teal, plum felt
and denim wings, an oatmeal burlap belly) with visible cream stitches along every seam, two
mismatched button eyes (a brass one and a Lucid-cyan one), and coiled patch cables for the crest
tufts and the tail, each ending in a chrome jack plug. A small cyan tag is sewn on the chest.

Everything is a function of a yaw angle. The body and head are shaded ellipsoids lit from the
upper left; the patchwork is a fixed set of fabric seeds on the sphere (nearest seed wins, seams
where two are close), rotated with the facing, so the eight directions come from one code path and
the patches stay attached to the owl. The pose model and sheet plumbing follow the earlier owls
(Hertz's owl.py); the drawing is Patch's own.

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

# glyph: (red, green, blue, alpha). Mustard, teal and plum felt, oatmeal burlap, denim, cream thread.
PALETTE: dict[str, tuple[int, int, int, int]] = {
    '@': (255, 0, 255, 255),  # transparency key
    'o': (34, 18, 30, 255),  # outline
    # mustard felt, dark to light
    'a': (122, 84, 14, 255),
    'b': (184, 130, 22, 255),
    'e': (230, 176, 42, 255),
    'f': (250, 216, 104, 255),
    # teal felt
    'k': (14, 70, 80, 255),
    'K': (22, 112, 116, 255),
    'n': (40, 160, 152, 255),
    'N': (112, 206, 186, 255),
    # plum felt
    'H': (66, 28, 68, 255),
    'I': (104, 46, 100, 255),
    'J': (146, 74, 134, 255),
    'j': (190, 120, 172, 255),
    # oatmeal burlap (belly, face ring)
    '1': (148, 126, 94, 255),
    '2': (188, 164, 124, 255),
    '3': (222, 200, 158, 255),
    '4': (244, 230, 196, 255),
    # denim (wings)
    '5': (20, 30, 76, 255),
    '7': (34, 54, 116, 255),
    '8': (54, 86, 158, 255),
    '9': (96, 130, 194, 255),
    # button glass and cream thread
    '6': (24, 14, 26, 255),
    'O': (240, 228, 194, 255),  # thread
    'P': (255, 248, 226, 255),  # thread, light
    'Q': (255, 255, 255, 255),  # glint
    'R': (168, 146, 104, 255),  # thread in shadow
    # coiled patch cable
    'g': (58, 66, 100, 255),
    'G': (104, 116, 160, 255),
    'h': (168, 184, 226, 255),
    # chrome plug
    'Z': (238, 242, 250, 255),
    'y': (164, 172, 194, 255),
    'Y': (92, 98, 124, 255),
    # plug collars
    'D': (206, 46, 54, 255),  # red
    'S': (150, 214, 64, 255),  # lime
    # Lucid cyan
    'c': (79, 227, 255, 255),
    'C': (214, 252, 255, 255),
    'd': (24, 110, 140, 255),
    # beak and feet (burnt orange)
    'B': (226, 124, 44, 255),
    't': (146, 68, 28, 255),
    # ground shadow
    'z': (0, 0, 0, 96),
    'x': (0, 0, 0, 48),
    # emote colors (shared base, so the emote modules need no extension)
    'L': (255, 92, 140, 255),  # heart pink
    'm': (190, 36, 96, 255),  # heart shade
    'M': (255, 184, 208, 255),  # heart highlight
    'p': (150, 214, 255, 255),  # tear / sweat light
    'q': (64, 140, 214, 255),  # tear / sweat shade
    'r': (255, 232, 110, 255),  # sparkle yellow
    's': (176, 128, 255, 255),  # confusion violet
    'T': (104, 66, 190, 255),  # confusion violet shade
    'u': (255, 64, 32, 255),  # anger red
    'U': (168, 24, 12, 255),  # anger dark red
    'v': (255, 228, 90, 255),  # bulb filament yellow
    'V': (214, 150, 28, 255),  # bulb amber shade
    'W': (255, 251, 214, 255),  # bulb white-hot
}

# Soft glyphs are not part of the silhouette: no outline is drawn around them.
SOFT_GLYPHS = frozenset('zx')

EYE_HALF_WIDTH = 22.0  # degrees of azimuth
EYE_HALF_HEIGHT = 27.0  # degrees of elevation
MUSTARD, TEAL, PLUM = 'abef', 'kKnN', 'HIJj'
FABRICS = (MUSTARD, TEAL, PLUM)
BELLY = '1234'
WING = '5789'
RIM_GLYPHS = ('b', 'c')  # the left button is brass, the right one Lucid cyan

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
    # the idle numeral: a zero with a hot heart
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
    'heart': ['...', 'PO.'[::-1] + '', 'OQO', '.O.', '...'],
    'bang': ['.O.', '.O.', '.P.', '...', '.Q.'],
    'question': ['OPO', '..O', '.O.', '...', '.Q.'],
    'spiral': ['OOO', 'O.O', 'OQ.', 'O..', 'OOO'],
    'star': ['.P.', 'OQO', '.P.', '...', '...'],
    'z': ['OOO', '.O.', 'O..', '...', '...'],
}
EYE_GLYPHS['heart'] = ['...', 'O.O', 'PQP', '.O.', '...']


# Older pose names (from the shared pose model) map onto sewn pupil shapes.
WAVES: dict[str, str] = {
    'sine': 'open',
    'sine_slow': 'open',
    'sine_fast': 'open',
    'sine_low': 'open_low',
    'square': 'open',
    'square_fast': 'open',
    'spike': 'wide',
    'spike_fast': 'wide',
    'blip': 'open',
    'flat': 'line',
}
EYE_GLYPHS['open'] = ['...', 'Q..', '...', '...', '...']
EYE_GLYPHS['open_low'] = ['...', '...', '...', 'Q..', '...']
EYE_GLYPHS['wide'] = ['.O.', 'OQO', 'O.O', 'OPO', '.O.']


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
    eye_left: str = 'sine'  # a WAVES or EYE_GLYPHS name, or '' for a dark screen
    eye_right: str = 'sine'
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
BODY_RADII = (6.4, 5.6)
HEAD_CENTER = (16.0, 12.0)
HEAD_RADII = (8.9, 6.4)

# Fabric seeds on the sphere in body-fixed (azimuth, elevation, fabric index) coordinates. The
# nearest seed picks the fabric; a seam (with stitches) runs where the two nearest are close.
BODY_PATCHES = (
    (-55.0, 25.0, 0), (55.0, 30.0, 1), (-75.0, -25.0, 2), (70.0, -22.0, 0),
    (-110.0, 30.0, 1), (112.0, 22.0, 2), (180.0, 38.0, 2), (150.0, -28.0, 1),
    (-150.0, -22.0, 0), (180.0, -55.0, 0), (0.0, 70.0, 1), (-30.0, -58.0, 1),
)  # fmt: skip
HEAD_PATCHES = (
    (-50.0, 45.0, 0), (50.0, 45.0, 1), (-110.0, 0.0, 2), (110.0, 0.0, 0),
    (0.0, 78.0, 2), (180.0, 30.0, 1), (180.0, -30.0, 0), (-60.0, -50.0, 1), (60.0, -50.0, 2),
)  # fmt: skip
SEAM_WIDTH = 0.045


def patch_lookup(patches: tuple, world: Vector, yaw: float) -> tuple[int, float]:
    """Fabric index at a world-space direction and the margin to the next-nearest seed."""
    azimuth = math.degrees(math.atan2(world[0], world[2])) - yaw
    elevation = math.degrees(math.asin(max(-1.0, min(1.0, world[1]))))
    point = direction_vector(azimuth, elevation)
    scored = sorted(
        (
            (dot(point, direction_vector(seed_azimuth, seed_elevation)), fabric)
            for seed_azimuth, seed_elevation, fabric in patches
        ),
        reverse=True,
    )
    return scored[0][1], scored[0][0] - scored[1][0]


def fabric_pixel(fabric: int, normal: Vector, x: int, y: int, margin: float) -> str:
    """Shade one pixel of felt: texture per fabric, darker seam, dashed cream stitches on the seam."""
    shift = 0
    if fabric == 1 and (x + y) % 4 == 0:
        shift = -1  # teal pinstripe
    elif fabric == 2 and x % 3 == 1 and y % 3 == 1:
        shift = 1  # plum polka dot
    if margin < SEAM_WIDTH:
        if (x + y) % 2 == 0:
            return 'O'
        shift = -1
    return shade(FABRICS[fabric], normal, shift=shift)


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


PLUG_UP = ['.Z.', 'ZyY', '@@@']
PLUG_DOWN = ['@@@', 'ZyY', '.Z.']
PLUG_RIGHT = ['@yy', '@yZ', '@YY']
PLUG_LEFT = ['yy@', 'Zy@', 'YY@']


def draw_plug(canvas: Canvas, tip_direction: str, x: int, y: int, ring: str) -> None:
    """A chrome jack plug with a colored collar. (x, y) is the top-left of its 3x3 cell."""
    pattern = {'up': PLUG_UP, 'down': PLUG_DOWN, 'right': PLUG_RIGHT, 'left': PLUG_LEFT}[
        tip_direction
    ]
    for row_index, row in enumerate(pattern):
        for column, glyph in enumerate(row):
            if glyph == '.':
                continue
            if glyph == '@':
                glyph = ring
            canvas.set(x + column, y + row_index, glyph)
    # the collar is the cell nearest the cable
    if tip_direction in ('up', 'down'):
        collar_row = 2 if tip_direction == 'up' else 0
        for column in range(3):
            canvas.set(x + column, y + collar_row, ring)
    else:
        collar_column = 0 if tip_direction == 'right' else 2
        for row_index in range(3):
            canvas.set(x + collar_column, y + row_index, ring)


def coil_glyph(offset: float) -> str:
    """A helical cable: the coil is dark where it turns away, lit where it faces the light."""
    if offset > 0.35:
        return 'h'
    return 'g' if offset < -0.35 else 'G'


def draw_tail(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """A coiled patch cable for a tail, ending in a lime-collared jack plug.

    From the side it trails behind in a spring; from the front it pokes out to the owl's right; from
    behind it hangs straight down over the back, so ne/n/nw have a readable tail.
    """
    facing = direction_vector(yaw, 0)
    side_view = abs(facing[0])
    front_view = 1.0 - side_view
    away = facing[2] < -0.2
    if away:
        base_x, base_y = center_x - facing[0] * 1.0, center_y + 0.5
        travel = (-facing[0] * 0.5, 1.0)
        length = 7.5
    else:
        base_x = center_x - facing[0] * 2.0 + 3.6 * front_view
        base_y = center_y + 3.6 + 0.9 * front_view
        travel = (-facing[0] * 0.95 + 0.85 * front_view, 0.15 + 0.3 * front_view)
        length = 8.5 * (0.75 + 0.25 * side_view)
    norm = math.hypot(*travel)
    travel = (travel[0] / norm, travel[1] / norm)
    sideways = (-travel[1], travel[0])
    steps = int(length * 3)
    last = (round(base_x), round(base_y))
    previous = None
    for step in range(steps + 1):
        along = step / steps
        coil = 1.3 * math.sin(2.0 * math.pi * (2.4 * along + pose.tail_phase)) * (0.4 + 0.6 * along)
        x = base_x + travel[0] * length * along + sideways[0] * coil
        y = base_y + travel[1] * length * along + sideways[1] * coil - pose.tail_lift * along
        cell = (round(x - 0.5), round(y - 0.5))
        if cell != previous:
            canvas.set(*cell, coil_glyph(coil))
            previous = cell
            last = cell
    if abs(travel[0]) > abs(travel[1]):
        draw_plug(
            canvas,
            'right' if travel[0] > 0 else 'left',
            last[0] - (0 if travel[0] > 0 else 1),
            last[1] - 1,
            'S',
        )
    else:
        draw_plug(canvas, 'down', last[0] - 1, last[1], 'S')


def draw_body(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """The torso: patchwork felt, burlap belly, folded denim wings, sewn chest tag."""
    radius_x = BODY_RADII[0] + 0.4 * pose.breath
    radius_y = BODY_RADII[1] + 0.25 * pose.breath
    belly_direction = direction_vector(yaw, -6)
    belly_cos = math.cos(math.radians(40))
    wing_centers = [yaw + 104.0, yaw - 104.0] if pose.wings == 'folded' else []
    for x, y, normal in ellipsoid_pixels(center_x, center_y, radius_x, radius_y):
        world = view_to_world(*normal)
        fabric, margin = patch_lookup(BODY_PATCHES, world, yaw)
        glyph = fabric_pixel(fabric, normal, x, y, margin)
        belly_dot = dot(world, belly_direction)
        if belly_dot > belly_cos:
            weave = -1 if x % 2 == 0 and y % 2 == 0 else 0
            glyph = shade(BELLY, normal, shift=weave)
            if belly_dot < belly_cos + 0.035 and (x + y) % 2 == 0:
                glyph = 'O'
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
                if feather_line and (x + y) % 2 == 0:
                    glyph = 'R'
                if elevation < -34.0 and (x + y) % 2 == 0:
                    glyph = 'O' if elevation < -48.0 else '9'
        canvas.set(x, y, glyph)
    # a ragged hem of stitched loops along the bottom edge
    bottom = round(center_y + radius_y) - 1
    origin_x = round(center_x)
    for column in range(round(center_x - radius_x) + 1, round(center_x + radius_x)):
        if (column - origin_x) % 2 == 0:
            canvas.set(column, bottom + 1, 'R')
    draw_chest_wave(canvas, yaw, pose, center_x=center_x, center_y=center_y)


def draw_chest_wave(
    canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float
) -> None:
    """A small Lucid-cyan tag sewn on the chest, shown when the chest turns toward the viewer."""
    direction = direction_vector(yaw, -4)
    screen_x, screen_y, depth = project(
        direction, center_x, center_y + 0.5, BODY_RADII[0], BODY_RADII[1]
    )
    if depth < 0.45:
        return
    cell_x, cell_y = round(screen_x - 0.5), round(screen_y - 0.5)
    bright = pose.gem
    body = 'c' if bright > 0.35 else 'd'
    peak = 'C' if bright > 0.7 else body
    if depth < 0.8:
        canvas.set(cell_x, cell_y, peak)
        canvas.set(cell_x - 1, cell_y, body)
        canvas.set(cell_x, cell_y + 1, 'd')
    else:
        canvas.bitmap(['O...O', '.cCc.', '.cdc.', 'O...O'], cell_x - 2, cell_y - 1)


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
                glyph = '9'
            elif v < 0.45:
                glyph = '8'
            elif v < 0.78:
                glyph = '7'
            else:
                glyph = '5'
            if abs(v - 0.5) < 0.05 and span_index % 2 == 0:
                glyph = 'R'  # quilting stitches
            if v > edge - 0.12 and v > 0.5:
                glyph = 'O'  # frayed thread tips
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
            if abs(v - 0.5) < 0.05 and along_index % 2 == 0:
                glyph = 'R'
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


# Two coiled cable tufts: (azimuth offset from the facing, bend, cable length, plug collar).
# The left one stands tall and straight; the right one is shorter and hooks outward.
CABLE_TUFTS = ((-48.0, 0, 3.0, 'D'), (48.0, 1, 2.5, 'S'))


def _spikes(
    canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float, behind: bool
) -> None:
    """The two cable tufts on top of the head, each a spring ending in a jack plug."""
    radius_x, radius_y = HEAD_RADII
    for index, (azimuth_offset, bend, length, ring) in enumerate(CABLE_TUFTS):
        direction = direction_vector(yaw + azimuth_offset, 64.0)
        base_x, base_y, depth = project(direction, center_x, center_y, radius_x, radius_y)
        if (depth < 0.0) != behind:
            continue
        start_x, start_y = round(base_x - 0.5), round(base_y - 0.5) + 1
        outward = 1 if base_x >= center_x else -1
        height = max(1.0, length + pose.tuft_lift)
        steps = int(height * 3) + 1
        last = (start_x, start_y)
        previous = None
        for step in range(steps + 1):
            along = step / steps
            coil = 0.9 * math.sin(2.0 * math.pi * (1.6 * along + 0.1 * index)) * along
            x = (
                start_x
                + coil
                + (outward * along * 1.2 if bend == 0 else outward * 2.5 * along * along)
            )
            y = start_y - height * along * (1.0 if bend == 0 else 0.8 - 0.2 * along)
            cell = (round(x), max(4, round(y)))
            if cell != previous:
                canvas.set(*cell, coil_glyph(coil))
                previous = cell
                last = cell
        if bend == 0:
            draw_plug(canvas, 'up', last[0] - 1, max(1, last[1] - 3), ring)
        else:
            draw_plug(
                canvas,
                'right' if outward > 0 else 'left',
                last[0] + (0 if outward > 0 else -2),
                max(1, last[1] - 2),
                ring,
            )


def draw_head(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """Head: striped navy feathers, oscilloscope-screen eyes with waveforms, beak, crest."""
    # The head turns about 28 degrees toward the viewer so side views still show a cheek and a screen.
    head_yaw = yaw + pose.head_turn - 28.0 * math.sin(math.radians(yaw))
    radius_x, radius_y = HEAD_RADII
    _spikes(canvas, head_yaw, pose, center_x=center_x, center_y=center_y, behind=True)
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
        fabric, margin = patch_lookup(HEAD_PATCHES, world, head_yaw)
        glyph = fabric_pixel(fabric, normal, x, y, margin)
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
            if distance <= 0.55:
                glyph = '6'
                sockets[index].add((x, y))
            elif distance <= 1.0:
                glyph = RIM_GLYPHS[index]  # the button's rim
            elif distance <= 1.9:
                glyph = shade(BELLY, normal, shift=1 if dot(normal, LIGHT) > 0.2 else 0)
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
                canvas.set(x, y, 'I')  # the felt eyelid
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
    _spikes(canvas, head_yaw, pose, center_x=center_x, center_y=center_y, behind=False)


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
    draw_shadow(canvas, center_x=16.0 + pose.shadow_dx, scale=pose.shadow)


def owl_rows(direction: str, pose: Pose | None = None) -> list[str]:
    """Convenience: the finished frame as 32 strings."""
    return draw_owl(direction, pose).rows()
