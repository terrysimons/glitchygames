"""Bramble: palette and drawing API for the 32x32 glyph-grid owl.

Design: a round, gentle, tawny-style druid owl. Bark-brown feathers with vertical ridges and
patches of moss across the shoulders and crown, a cream belly streaked like birch, a big round
head with a pale facial disc and warm amber eyes, two forked twig antlers with leaves instead
of ear tufts, a small glowing mushroom on each shoulder (one big, one small), and a tail of
fiber-optic roots whose cyan light pulses toward the tips. A little Lucid-cyan sprout sits on
the chest and a dotted cyan fiber runs down the back.

Everything is a function of a yaw angle. The body and head are shaded ellipsoids lit from the
upper left, and every part (eyes, belly, wings, beak, antlers, mushrooms, cloak, roots) is
placed on the sphere by angle, so the eight directions come from one code path and cannot
drift apart. The structure (Pose model, 3D-by-angle drawing, wing code) follows the pipeline
of the earlier owls in this folder (Hertz's owl.py in particular); the drawing is Bramble's own.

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

# glyph: (red, green, blue, alpha). Bark and moss, amber eyes, cyan fiber light.
PALETTE: dict[str, tuple[int, int, int, int]] = {
    '@': (255, 0, 255, 255),  # transparency key
    'o': (24, 14, 10, 255),  # outline (dark umber)
    # bark feather ramp, dark to light
    '1': (46, 28, 18, 255),
    '2': (74, 48, 30, 255),
    '3': (106, 72, 42, 255),
    '4': (140, 100, 60, 255),
    '5': (178, 134, 84, 255),
    # eye socket and facial disc (tan rings around the eyes)
    '6': (26, 14, 10, 255),  # eye socket, dark
    '7': (84, 58, 36, 255),  # disc rim dark
    '8': (130, 96, 62, 255),  # disc rim mid
    '9': (190, 152, 102, 255),  # disc rim lit
    # belly ramp, dark to light (cream birch)
    'a': (126, 96, 62, 255),
    'b': (170, 136, 92, 255),
    'e': (214, 186, 136, 255),
    'f': (242, 224, 178, 255),
    # moss and leaf ramp (wings, shoulders, crown)
    'k': (24, 54, 32, 255),
    'K': (42, 90, 42, 255),
    'n': (74, 134, 54, 255),
    'N': (126, 184, 80, 255),
    # small highlights
    'g': (216, 234, 172, 255),  # pale leaf (specular fringe, tears, leaf tips)
    'G': (250, 250, 232, 255),  # specular
    'h': (96, 164, 118, 255),  # cool green rim
    # mushroom (cap orange, shade, cream spot)
    'y': (240, 128, 52, 255),
    'Y': (176, 66, 34, 255),
    'Z': (255, 238, 196, 255),
    # amber eyes
    'O': (255, 184, 40, 255),  # iris
    'P': (255, 226, 110, 255),  # hot
    'Q': (255, 250, 214, 255),  # white-hot
    'R': (206, 112, 20, 255),  # deep amber
    'S': (112, 62, 16, 255),  # dim amber
    'H': (150, 232, 150, 56),  # halo near
    'I': (150, 232, 150, 26),  # halo far
    # Lucid cyan
    'c': (79, 227, 255, 255),
    'C': (214, 252, 255, 255),
    'd': (24, 110, 140, 255),
    # beak and feet (horn)
    'B': (234, 198, 112, 255),
    't': (160, 118, 56, 255),
    # ground shadow
    'z': (0, 0, 0, 96),
    'x': (0, 0, 0, 48),
}

# Soft glyphs are not part of the silhouette: no outline is drawn around them.
SOFT_GLYPHS = frozenset('HIzx')

EYE_HALF_WIDTH = 22.0  # degrees of azimuth
EYE_HALF_HEIGHT = 24.0  # degrees of elevation
FEATHER = '12345'
FACE_DISC = '789'
BELLY = 'abef'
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
# Eye shapes. Procedural iris states (EYE_STATES) are drawn by _draw_eye; bitmap shapes
# (EYE_GLYPHS, 3 wide, 5 tall) are stamped on a dark socket: 'O' amber, 'P' hot, 'Q' white-hot,
# other glyphs are literal palette colors.
# --------------------------------------------------------------------------------------
EYE_STATES = frozenset({'open', 'wide', 'pin', 'sad', 'angry', 'closed', 'happy', 'dim'})
EYE_GLYPHS: dict[str, list[str]] = {
    'dot': ['...', '...', '.Q.', '...', '...'],
    'bang': ['.O.', '.O.', '.P.', '...', '.Q.'],
    'question': ['OPO', '..O', '.O.', '...', '.Q.'],
    'spiral': ['OOO', 'O.O', 'OQ.', 'O..', 'OOO'],
    'star': ['.P.', 'OQO', '.P.', '...', '...'],
    'x': ['O.O', '.P.', '.Q.', '.P.', 'O.O'],
    'heart': ['...', 'O.O', 'PQP', '.O.', '...'],
    'leaf': ['.PO', 'OQO', 'OO.', 'O..', '...'],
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
    head_nod: float = 0.0  # degrees of pitch added to eye/beak elevation
    eye_left: str = 'open'  # an EYE_STATES or EYE_GLYPHS name
    eye_right: str = 'open'
    eye_phase: float = 0.0  # unused by the drawing, kept so every module can pass a frame phase
    eye_lid: float = 0.0  # 0 open .. 1 closed (lid comes down from the top)
    eye_look_azimuth: float = 0.0  # degrees the pupils glance (positive: screen right)
    eye_look_elevation: float = 0.0  # positive: up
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
    glow: float = 0.0  # outer halo strength 0..1
    gem: float = 0.7  # chest sprout brightness 0..1
    tuft_lift: float = 0.0  # antlers: pixels added to the height (negative lowers)
    tuft_sway: float = 0.0  # antlers: pixels the tips lean sideways on screen
    tail_phase: float = 0.0  # the roots sway and their light pulses with this (0..1 is one cycle)
    tail_lift: float = 0.0  # root pixels raised at the tips
    mushroom_dy: int = 0  # extra bob of the shoulder mushrooms
    mushroom_glow: bool = False  # soft glow around the mushrooms


# --------------------------------------------------------------------------------------
# Parts
# --------------------------------------------------------------------------------------
BODY_CENTER = (16.0, 20.8)
BODY_RADII = (6.2, 6.0)
HEAD_CENTER = (16.0, 11.2)
HEAD_RADII = (7.6, 6.4)


def bark_cell(x: int, y: int, origin_x: int, origin_y: int, *, period: int = 3) -> bool:
    """True on the vertical bark ridges: dashed columns, staggered from column to column."""
    column = x - origin_x
    return column % period == 0 and (y - origin_y + (column // period) * 2) % 5 not in (0, 1)


def moss_edge(x: int, y: int) -> float:
    """A deterministic 0..1 jitter that makes the moss boundary ragged."""
    return ((x * 3 + y * 5) % 4) / 3.0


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


ROOT_STRANDS = (  # (side offset, length, pulse offset)
    (-1.5, 6.5, 0.0),
    (-0.5, 9.5, 0.35),
    (0.5, 8.0, 0.7),
    (1.5, 6.0, 0.15),
)


def draw_tail(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """Four fiber-optic roots trailing away from the facing direction.

    Each root is dark bark-brown with a pulse of Lucid-cyan light travelling toward its tip
    (pose.tail_phase scrolls it and sways the roots). Seen from behind they hang over the
    lower back, which is what makes the back views read.
    """
    facing = direction_vector(yaw, 0)
    base_x = center_x - facing[0] * 3.0
    base_y = center_y + 4.2
    side_view = abs(facing[0])
    front_view = 1.0 - side_view
    travel = (-facing[0] * 0.95, 0.5 + 0.5 * front_view)
    ripple = (front_view, side_view)
    reach = 0.62 + 0.38 * side_view
    for strand_index, (offset, length_base, pulse_offset) in enumerate(ROOT_STRANDS):
        length = length_base * reach
        spread = offset * (1.1 + 1.5 * front_view)
        steps = int(length * 2.2)
        previous: tuple[int, int] | None = None
        for step in range(steps + 1):
            along = step / steps
            sway = (
                1.3
                * math.sin(2.0 * math.pi * (0.8 * along + pose.tail_phase + strand_index * 0.2))
                * (0.2 + 0.8 * along)
            )
            x = base_x + travel[0] * length * along + ripple[0] * (sway + spread * along)
            y = (
                base_y
                + travel[1] * length * along
                + ripple[1] * (sway + offset * 1.0 * along)
                - pose.tail_lift * along
            )
            cell = (round(x - 0.5), round(y - 0.5))
            if cell == previous:
                continue
            previous = cell
            pulse = (along * 1.6 - pose.tail_phase * 1.0 - pulse_offset) % 1.0
            glyph = '2' if along < 0.5 else '3'
            if pulse < 0.12:
                glyph = 'C' if along > 0.5 else 'c'
            elif pulse < 0.26:
                glyph = 'd'
            if along > 0.92:
                glyph = 'C' if pulse < 0.5 else 'c'
            canvas.set(*cell, glyph)


def draw_body(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """The torso: ridged bark, mossy shoulders, streaked cream belly, folded leaf wings, back cloak."""
    radius_x = BODY_RADII[0] + 0.4 * pose.breath
    radius_y = BODY_RADII[1] + 0.25 * pose.breath
    belly_direction = direction_vector(yaw, -6)
    belly_cos = math.cos(math.radians(42))
    wing_centers = [yaw + 106.0, yaw - 106.0] if pose.wings == 'folded' else []
    origin_x, origin_y = round(center_x), round(center_y)
    for x, y, normal in ellipsoid_pixels(center_x, center_y, radius_x, radius_y):
        world = view_to_world(*normal)
        azimuth = math.degrees(math.atan2(world[0], world[2]))
        elevation = math.degrees(math.asin(max(-1.0, min(1.0, world[1]))))
        ridge = -1 if bark_cell(x, y, origin_x, origin_y) else 0
        glyph = shade(FEATHER, normal, shift=ridge)
        from_front = abs(angle_difference(azimuth, yaw))
        if dot(world, belly_direction) > belly_cos:
            streak = -1 if (x - origin_x) % 3 == 0 and (y + (x - origin_x) // 3) % 3 == 0 else 0
            glyph = shade(BELLY, normal, shift=streak)
        elif elevation > 14.0 + 16.0 * moss_edge(x, y) and from_front > 52.0:
            glyph = shade(
                WING, normal, shift=-1 if bark_cell(x, y, origin_x, origin_y, period=2) else 0
            )
        for wing_center in wing_centers:
            taper = (elevation + 64.0) / 118.0
            if (
                taper > 0.0
                and abs(angle_difference(azimuth, wing_center)) <= 40.0 * math.sqrt(taper)
                and elevation < 46.0
            ):
                feather_line = int((elevation + 64.0) / 9.0) % 2 == 0 and elevation < 22.0
                glyph = shade(WING, normal, shift=-1 if feather_line else 0)
                if elevation < -36.0 and (x + y) % 2 == 0:
                    glyph = 'N' if elevation < -48.0 else 'n'
        # the back: a fiber spine of dotted cyan light with a pale leaf-vein fork either side
        from_back = abs(angle_difference(azimuth, yaw + 180.0))
        if from_back < 62.0 and -34.0 < elevation < 52.0:
            if from_back < 5.5:
                glyph = 'c' if (y + origin_y) % 2 == 0 else 'd'
            elif (
                elevation > -14.0
                and ((elevation * 0.55 + from_back * 0.5) % 11.0) < 1.8
                and from_back < 52.0
            ):
                glyph = shade(WING, normal, shift=1)
        canvas.set(x, y, glyph)
    # a ragged hem of bark feathers along the bottom edge
    bottom = round(center_y + radius_y) - 1
    for column in range(round(center_x - radius_x) + 1, round(center_x + radius_x)):
        if (column - origin_x) % 2 == 0:
            canvas.set(column, bottom + 1, '2')
    draw_chest_sprout(canvas, yaw, pose, center_x=center_x, center_y=center_y)


def draw_chest_sprout(
    canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float
) -> None:
    """A little Lucid-cyan sprout on the chest, shown when the chest turns toward the viewer."""
    direction = direction_vector(yaw, -2)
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
        canvas.set(cell_x, cell_y - 1, peak)
        canvas.set(cell_x, cell_y, body)
    else:
        canvas.set(cell_x - 1, cell_y - 1, peak)
        canvas.set(cell_x + 1, cell_y - 1, peak)
        canvas.set(cell_x, cell_y, body)
        canvas.set(cell_x, cell_y + 1, body)


MUSHROOM_BIG = ['.yyy.', 'yZyZY', '.YeY.', '..e..']
MUSHROOM_SMALL = ['.yy.', 'yZYY', '.e..']


def draw_mushrooms(
    canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float, far: bool
) -> None:
    """The glowing shoulder mushrooms: the owl's left one is big, its right one small."""
    radians = math.radians(yaw)
    for side in (-1, 1):
        lateral = (math.cos(radians) * side, -math.sin(radians) * side)  # (screen x, depth)
        if (lateral[1] < -0.35) != far:
            continue
        pattern = MUSHROOM_BIG if side == -1 else MUSHROOM_SMALL
        base_x = center_x + lateral[0] * 7.6
        base_y = center_y - 2.0 + lateral[1] * 1.3 + pose.mushroom_dy
        if abs(lateral[0]) < 0.5:  # a side view: shift the pair apart along the body
            base_x += -math.sin(radians) * side * 0.0 - side * 1.5 * math.sin(radians)
        left = round(base_x - len(pattern[0]) / 2.0)
        top = round(base_y - len(pattern))
        if pose.mushroom_glow:
            for row_index, row in enumerate(pattern):
                for column, glyph in enumerate(row):
                    if glyph == '.':
                        continue
                    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                        canvas.set(left + column + dx, top + row_index + dy, 'H', only_empty=True)
        canvas.bitmap(pattern, left, top)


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
                glyph = 'g'  # pale leaf tips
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
                glyph = 'g' if near else 'N'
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


def _antlers(
    canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float, behind: bool
) -> None:
    """Two forked twig antlers with leaves, rising from the crown (the owl's ear tufts)."""
    radius_x, radius_y = HEAD_RADII
    back_lean = -math.sin(math.radians(yaw))
    for side in (-1, 1):
        direction = direction_vector(yaw + side * 90.0, 60.0)
        base_x, base_y, depth = project(direction, center_x, center_y, radius_x, radius_y)
        if (depth < 0.0) != behind:
            continue
        outward = (
            (base_x - center_x) * 0.75
            + back_lean * 2.2 * (1.0 if depth >= 0.0 else 1.6)
            + pose.tuft_sway
        )
        height = max(2.0, 6.0 + pose.tuft_lift - (1.0 if depth < 0.0 else 0.0))
        start = (round(base_x - 0.5), round(base_y - 0.5) + 1)
        tip = (round(base_x - 0.5 + outward), max(3, round(base_y - 0.5 - height)))
        middle = ((start[0] + tip[0]) // 2, (start[1] + tip[1]) // 2 + 1)
        canvas.line(start[0], start[1], middle[0], middle[1], '3')
        canvas.line(middle[0], middle[1], tip[0], tip[1], '3')
        canvas.line(start[0] + 1, start[1], middle[0] + 1, middle[1], '2')
        # the fork: a short side twig leaning away from the head
        lean = 1 if outward >= 0 else -1
        fork_end = (middle[0] + lean * 3, max(3, middle[1] - 3))
        canvas.line(middle[0], middle[1], fork_end[0], fork_end[1], '3')
        canvas.set(*tip, 'N')
        canvas.set(tip[0], tip[1] - 1, 'g')
        canvas.set(*fork_end, 'n')
        canvas.set(fork_end[0] + lean, fork_end[1], 'N')


def draw_head(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """Head: bark feathers, a mossy crown, tan facial disc, amber eyes, horn beak, twig antlers."""
    # The head turns about 28 degrees toward the viewer so side views still show a cheek and an eye.
    head_yaw = yaw + pose.head_turn - 28.0 * math.sin(math.radians(yaw))
    radius_x, radius_y = HEAD_RADII
    origin_x, origin_y = round(center_x), round(center_y)
    _antlers(canvas, head_yaw, pose, center_x=center_x, center_y=center_y, behind=True)
    eye_azimuth = 33.0
    eye_elevation = 2.0 + pose.head_nod
    eye_directions = [
        direction_vector(head_yaw + side * eye_azimuth, eye_elevation) for side in (-1, 1)
    ]
    sockets: list[set[tuple[int, int]]] = [set(), set()]
    for x, y, normal in ellipsoid_pixels(center_x, center_y, radius_x, radius_y):
        world = view_to_world(*normal)
        elevation = math.degrees(math.asin(max(-1.0, min(1.0, world[1]))))
        ridge = -1 if bark_cell(x, y, origin_x, origin_y, period=4) else 0
        glyph = shade(FEATHER, normal, shift=ridge)
        azimuth = math.degrees(math.atan2(world[0], world[2]))
        if elevation > 46.0 - 12.0 * moss_edge(x, y):
            glyph = shade(WING, normal, shift=-1 if (x + y) % 3 == 0 else 0)
        for index, side in enumerate((-1, 1)):
            offset_azimuth = angle_difference(azimuth, head_yaw + side * eye_azimuth) * math.cos(
                math.radians(elevation)
            )
            offset_elevation = elevation - eye_elevation
            distance = (
                abs(offset_azimuth / EYE_HALF_WIDTH) ** 2.6
                + abs(offset_elevation / EYE_HALF_HEIGHT) ** 2.6
            )
            if distance <= 1.0:
                glyph = '6'
                sockets[index].add((x, y))
            elif distance <= 1.9:
                light = dot(normal, LIGHT)
                glyph = '9' if light > 0.3 else ('8' if light > -0.1 else '7')
        rim = normal[2] < 0.42
        if glyph in FEATHER and normal[2] < 0.3 and normal[0] > 0.3 and normal[1] < -0.1:
            glyph = 'h'
        elif glyph in FEATHER and rim and dot(normal, LIGHT) > 0.62 and normal[1] > 0.15:
            glyph = 'g'
        canvas.set(x, y, glyph)
    # the eyes
    for index, state in enumerate((pose.eye_left, pose.eye_right)):
        depth = project(eye_directions[index], center_x, center_y, radius_x, radius_y)[2]
        socket = sockets[index]
        if not socket or depth < 0.3:
            continue
        _draw_eye(canvas, socket, state, pose, head_center_x=center_x)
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
    _antlers(canvas, head_yaw, pose, center_x=center_x, center_y=center_y, behind=False)


def _draw_eye(
    canvas: Canvas, socket: set[tuple[int, int]], state: str, pose: Pose, *, head_center_x: float
) -> None:
    """Fill one eye socket: an amber iris with a pupil, a closed arc, or a stamped shape."""
    xs = [x for x, _ in socket]
    ys = [y for _, y in socket]
    left, right, top, bottom = min(xs), max(xs), min(ys), max(ys)
    width, height = right - left + 1, bottom - top + 1
    center_x, center_y = (left + right + 1) / 2.0, (top + bottom + 1) / 2.0
    look_x = round(pose.eye_look_azimuth / 8.0)
    look_y = -round(pose.eye_look_elevation / 8.0)
    inner = 1 if center_x < head_center_x else -1  # screen direction toward the beak
    if state in EYE_GLYPHS:
        for x, y in socket:
            canvas.set(x, y, '6')
        rows = EYE_GLYPHS[state]
        squashed_width = 3 if width >= 3 else (2 if width == 2 else 1)
        columns = {3: [0, 1, 2], 2: [0, 2], 1: [1]}[squashed_width]
        pattern = [''.join(row[column] for column in columns) for row in rows]
        canvas.bitmap(
            pattern, round(center_x - squashed_width / 2.0), round(center_y - 2.5), clip=socket
        )
    elif state in ('closed', 'happy'):
        for x, y in socket:
            canvas.set(x, y, '8')
        for x, y in socket:
            if state == 'closed':
                line_y = top + round(height * 0.6)
                if y == line_y:
                    canvas.set(x, y, '6')
            else:
                u = (x + 0.5 - center_x) / max(1.0, width / 2.0)
                if y == round(center_y + 1.0 - 2.0 * (1.0 - u * u)):
                    canvas.set(x, y, '6')
    else:
        iris = {'angry': 'u'}.get(state, 'O')
        shade_glyph = {'angry': 'U', 'dim': 'S'}.get(state, 'R')
        for x, y in socket:
            canvas.set(x, y, shade_glyph if y == top else iris)
            if height >= 5 and y == bottom and state != 'dim':
                canvas.set(x, y, 'P' if state != 'angry' else 'u')
        pupil_width = (2 if width >= 4 else 1) if state not in ('wide', 'pin') else 1
        pupil_height = {'open': 3, 'sad': 3, 'dim': 2, 'wide': 2, 'pin': 1, 'angry': 2}.get(
            state, 2
        )
        pupil_height = min(pupil_height, max(1, height - 1))
        pupil_left = round(center_x - pupil_width / 2.0) + look_x
        pupil_top = round(center_y - pupil_height / 2.0) + look_y
        for x in range(pupil_left, pupil_left + pupil_width):
            for y in range(pupil_top, pupil_top + pupil_height):
                if (x, y) in socket:
                    canvas.set(x, y, '6')
        if pupil_width >= 2 and (pupil_left, pupil_top) in socket:
            canvas.set(pupil_left, pupil_top, 'Q')
        elif (pupil_left - 1, pupil_top) in socket:
            canvas.set(pupil_left - 1, pupil_top, 'Q' if state != 'angry' else 'P')
        if state in (
            'angry',
            'sad',
        ):  # angry: brow slants down toward the beak; sad: down away from it
            for x, y in socket:
                inner_fraction = (
                    (x + 0.5 - left) / width if inner > 0 else 1.0 - (x + 0.5 - left) / width
                )
                slope = inner_fraction if state == 'angry' else 1.0 - inner_fraction
                if (y - top) < slope * (3.0 if state == 'angry' else 2.4) - 0.2:
                    canvas.set(x, y, '2')
    lid_limit = top + height * pose.eye_lid if pose.eye_lid > 0.0 else -99
    for x, y in socket:
        if y < lid_limit:
            canvas.set(x, y, '8')
    if pose.eye_lid >= 0.5 and state not in ('closed', 'happy'):
        for x, y in socket:
            if y == math.ceil(lid_limit):
                canvas.set(x, y, '1')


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
    draw_mushrooms(canvas, yaw, pose, center_x=body_x, center_y=body_y, far=True)
    draw_body(canvas, yaw, pose, center_x=body_x, center_y=body_y)
    if facing_away:
        draw_tail(canvas, yaw, pose, center_x=body_x, center_y=body_y)
    draw_head(canvas, yaw, pose, center_x=head_x, center_y=head_y)
    draw_mushrooms(canvas, yaw, pose, center_x=body_x, center_y=body_y, far=False)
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
