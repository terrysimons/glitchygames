"""Wyrd: palette and drawing API for the 32x32 glyph-grid owl.

Design: a great grey owl, named for fate. A huge round head that is almost all facial disc, with
concentric rings of ash gray and silver around two small yellow eyes (no ear tufts), a pale
bow-tie and a dark chin below a small pale beak. A broad ash-gray body with vertical chest
streaks and horizontal back barring, silver-slate wings, and a long barred tail. Threads of pale
gold light run from the wingtips like the warp of a loom; a Lucid-cyan bead hangs on a gold
spindle at the chest, and a gold weave diamond with a cyan center marks the back and the nape.

Everything is a function of a yaw angle. The head and body are shaded ellipsoids lit from the
upper left, and every part (eyes, rings, bow-tie, beak, wings) is placed on the sphere by angle,
so the eight directions come from one code path and cannot drift apart. The pose model and
sheet pipeline follow Hertz's and Nixie's owl.py; the drawing is Wyrd's own.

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

# glyph: (red, green, blue, alpha). Ash gray and silver, pale gold thread, yellow eyes.
PALETTE: dict[str, tuple[int, int, int, int]] = {
    '@': (255, 0, 255, 255),  # transparency key
    'o': (20, 22, 34, 255),  # outline
    # ash feather ramp, dark to light
    '1': (36, 38, 48, 255),
    '2': (62, 66, 78, 255),
    '3': (96, 101, 114, 255),
    '4': (136, 141, 154, 255),
    '5': (180, 185, 197, 255),
    # facial disc: dark rings
    '6': (38, 40, 54, 255),
    '7': (62, 66, 84, 255),
    '8': (92, 97, 116, 255),
    # facial disc: light rings (silver)
    '9': (166, 172, 188, 255),
    'a': (204, 209, 221, 255),
    'b': (240, 242, 248, 255),
    # wings: silver-slate
    'k': (46, 58, 82, 255),
    'K': (80, 96, 126, 255),
    'n': (118, 136, 168, 255),
    'N': (166, 184, 212, 255),
    # pale gold thread
    'O': (255, 206, 92, 255),  # thread
    'P': (255, 232, 150, 255),  # hot
    'Q': (255, 248, 214, 255),  # white-hot
    'R': (176, 132, 40, 255),  # deep gold
    'S': (96, 72, 24, 255),  # dark gold
    'H': (
        255,
        206,
        92,
        56,
    ),  # halo near
    'I': (255, 206, 92, 26),  # halo far
    # eyes
    'Y': (255, 212, 40, 255),  # iris
    'y': (196, 144, 16, 255),  # iris shade
    '0': (8, 8, 14, 255),  # pupil
    # beak and talons (pale horn)
    'B': (226, 204, 124, 255),
    't': (150, 126, 68, 255),
    # Lucid cyan
    'c': (79, 227, 255, 255),
    'C': (214, 252, 255, 255),
    'd': (24, 110, 140, 255),
    # specular
    'g': (214, 224, 240, 255),
    'G': (255, 255, 255, 255),
    # ground shadow
    'z': (0, 0, 0, 96),
    'x': (0, 0, 0, 48),
}

# Soft glyphs are not part of the silhouette: no outline is drawn around them.
SOFT_GLYPHS = frozenset('HIzx')

FEATHER = '12345'
RING_DARK = '678'
RING_LIGHT = '9ab'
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
        self.threads: list[tuple[int, int, float, float]] = []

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
# Eye shapes, 3 wide and 3 tall, centered on each eye. '.' is transparent.
# 'Y' iris, 'y' iris shade, '0' pupil/lid line, other glyphs are literal palette colors.
# --------------------------------------------------------------------------------------
EYE_GLYPHS: dict[str, list[str]] = {
    'open': ['yYy', 'Y0Y', 'yYy'],
    'wide': ['YYY', 'YGY', 'YYY'],
    'closed': ['...', '000', '...'],
    'happy': ['.Y.', 'Y.Y', '...'],
    'laugh_left': ['Y..', '.Y.', 'Y..'],
    'laugh_right': ['..Y', '.Y.', '..Y'],
    'sad': ['000', 'Y0Y', '.Y.'],
    'sleepy': ['000', 'Y0Y', '...'],
    'slit': ['...', 'Y0Y', '...'],
    'glare_left': ['00.', 'Y00', '.Y.'],
    'glare_right': ['.00', '00Y', '.Y.'],
    'star': ['.Q.', 'QPQ', '.Q.'],
    'dot': ['...', '.0.', '...'],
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
    eye_left: str = 'open'  # an EYE_GLYPHS name, or '' for none
    eye_right: str = 'open'
    eye_look_azimuth: float = 0.0  # degrees the eyes glance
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
    glow: float = 0.3  # outer halo strength 0..1
    gem: float = 0.7  # chest bead brightness 0..1
    thread: float = 1.0  # length scale of the gold threads from the wingtips (0 hides them)
    thread_phase: float = 0.0  # the light travelling along the threads scrolls with this (0..1)
    tail_phase: float = 0.0  # the tail sways with this (0..1 is one full cycle)
    tail_lift: float = 0.0  # tail pixels raised at the tip
    tail_sway: float = 1.0  # sideways sway amplitude in pixels


# --------------------------------------------------------------------------------------
# Parts
# --------------------------------------------------------------------------------------
BODY_CENTER = (16.0, 21.6)
BODY_RADII = (7.0, 6.0)
HEAD_CENTER = (16.0, 11.6)
HEAD_RADII = (10.2, 8.3)
EYE_AZIMUTH = 27.0
EYE_ELEVATION = 2.0
# ring boundaries in degrees from the nearest eye: (limit, light?), then the feathers beyond
DISC_RINGS = ((9.0, True), (16.0, False), (24.0, True), (31.0, False), (41.0, True), (47.0, False))


def draw_shadow(canvas: Canvas, *, center_x: float, scale: float = 1.0) -> None:
    """Soft two-ring ground shadow in the last rows. Paints empty pixels only."""
    if scale <= 0.05:
        return
    for x, y, normal in ellipsoid_pixels(center_x, 30.8, 7.0 * scale, 1.9 * scale):
        canvas.set(x, y, 'z' if normal[2] > 0.55 else 'x', only_empty=True)


def draw_feet(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, bottom: int = 27) -> None:
    """Two feathered legs ending in pale talons. Toes point where the owl faces. Draw before the body."""
    facing = direction_vector(yaw, 0)
    lateral = (math.cos(math.radians(yaw)), 0.0, -math.sin(math.radians(yaw)))
    for side, lift, step in (
        (-1, pose.left_foot_lift, pose.left_foot_step),
        (1, pose.right_foot_lift, pose.right_foot_step),
    ):
        foot_x = center_x + lateral[0] * 2.6 * side + facing[0] * step
        foot_y = bottom + 1.0 - lift + lateral[2] * 0.9 * side + facing[2] * step * 0.5
        base_x, base_y = round(foot_x), round(foot_y)
        toe_x = round(foot_x + facing[0] * 2.0)
        toe_y = round(foot_y + facing[2] * 0.8)
        canvas.set(base_x, base_y, '4')
        canvas.set(base_x, base_y + 1, '3')
        canvas.set(toe_x, toe_y + 2, 'B')
        canvas.set(base_x, base_y + 2, 'B')
        if abs(facing[0]) < 0.4:  # front or back view: three talons
            canvas.set(base_x + 1, base_y + 2, 'B')
            canvas.set(base_x - 1, base_y + 2, 'B')
            canvas.set(base_x + 1, base_y + 1, '3')
            canvas.set(base_x - 1, base_y + 1, '3')
        else:
            canvas.set(toe_x, toe_y + 1, '3')
            canvas.set(base_x - round(facing[0]), base_y + 1, '3')


def draw_tail(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """A long barred tail, a fan of ash bands with a pale tip and a gold thread down the middle."""
    sine, cosine = math.sin(math.radians(yaw)), math.cos(math.radians(yaw))
    length = 9.5 * abs(sine) + (4.0 if cosine >= 0 else 5.0) * abs(cosine)
    travel = (-sine * 0.9, 0.45 + 0.55 * abs(cosine))
    norm = math.hypot(*travel)
    travel = (travel[0] / norm, travel[1] / norm)
    across = (-travel[1], travel[0])
    base_x = center_x - sine * 3.0
    base_y = center_y + (2.2 if cosine >= 0 else 3.6)
    steps = int(length * 2.5)
    for step in range(steps + 1):
        along = step / steps
        sway = (
            pose.tail_sway
            * 1.4
            * math.sin(2.0 * math.pi * (pose.tail_phase + 0.25 * along))
            * along
        )
        half_width = 2.9 * (1.0 - 0.18 * along) * (0.55 + 0.45 * abs(cosine) + 0.2 * abs(sine))
        center = (
            base_x + travel[0] * length * along + across[0] * sway,
            base_y + travel[1] * length * along + across[1] * sway - pose.tail_lift * along,
        )
        offset = -half_width
        while offset <= half_width + 0.01:
            x = round(center[0] + across[0] * offset - 0.5)
            y = round(center[1] + across[1] * offset - 0.5)
            band = int(along * length / 2.0) % 2
            glyph = '3' if band == 0 else '2'
            if abs(offset) > half_width - 0.7:
                glyph = '2' if band == 0 else '1'
            if abs(offset) < 0.45 and along > 0.2:
                glyph = 'R'
            if along > 0.93:
                glyph = '5' if abs(offset) > 0.45 else 'O'
            canvas.set(x, y, glyph)
            offset += 0.5


def draw_body(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """The torso: streaked chest, barred back, folded silver wings, spindle and weave marks."""
    radius_x = BODY_RADII[0] + 0.4 * pose.breath
    radius_y = BODY_RADII[1] + 0.25 * pose.breath
    belly_direction = direction_vector(yaw, -6)
    belly_cos = math.cos(math.radians(44))
    wing_centers = [yaw + 104.0, yaw - 104.0] if pose.wings == 'folded' else []
    origin_x, origin_y = round(center_x), round(center_y)
    for x, y, normal in ellipsoid_pixels(center_x, center_y, radius_x, radius_y):
        world = view_to_world(*normal)
        on_belly = dot(world, belly_direction) > belly_cos
        if on_belly:  # vertical chest streaks, wavering
            streak = (x - origin_x + (y - origin_y) // 3) % 3 == 0 and (y - origin_y) % 4 != 2
            glyph = shade('2345', normal, shift=-1 if streak else 1)
        else:  # horizontal barring on the back
            barred = (y - origin_y) % 3 == 0
            glyph = shade(FEATHER, normal, shift=0 if barred else 1)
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
                glyph = shade(WING, normal, shift=0 if feather_line else 1)
                if elevation < -38.0 and (x + y) % 2 == 0:
                    glyph = 'O' if elevation < -50.0 else 'N'
        canvas.set(x, y, glyph)
    draw_chest_spindle(canvas, yaw, pose, center_x=center_x, center_y=center_y)
    draw_back_weave(canvas, yaw, pose, center_x=center_x, center_y=center_y)


def draw_chest_spindle(
    canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float
) -> None:
    """A gold spindle with a Lucid-cyan bead on the chest, shown when the chest faces the viewer."""
    direction = direction_vector(yaw, -2)
    screen_x, screen_y, depth = project(
        direction, center_x, center_y + 0.6, BODY_RADII[0], BODY_RADII[1]
    )
    if depth < 0.5:
        return
    cell_x, cell_y = round(screen_x - 0.5), round(screen_y - 0.5)
    bright = pose.gem
    bead = 'c' if bright > 0.35 else 'd'
    glint = 'C' if bright > 0.75 else bead
    canvas.set(cell_x, cell_y - 2, 'R')
    canvas.set(cell_x, cell_y - 1, 'O')
    canvas.set(cell_x, cell_y, glint)
    canvas.set(cell_x, cell_y + 1, bead)
    canvas.set(cell_x, cell_y + 2, 'O')
    if depth > 0.8:
        canvas.set(cell_x - 1, cell_y, bead)
        canvas.set(cell_x + 1, cell_y, bead)
        canvas.set(cell_x, cell_y + 3, 'R')


def draw_back_weave(
    canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float
) -> None:
    """A gold weave diamond with a cyan center between the shoulders, shown from behind."""
    direction = direction_vector(yaw + 180.0, 22)
    screen_x, screen_y, depth = project(direction, center_x, center_y, BODY_RADII[0], BODY_RADII[1])
    if depth < 0.45:
        return
    cell_x, cell_y = round(screen_x - 0.5), round(screen_y - 0.5)
    canvas.bitmap(['.O.', 'OcO', '.O.'], cell_x - 1, cell_y - 1)
    if depth > 0.8:
        canvas.set(cell_x, cell_y - 2, 'R')
        canvas.set(cell_x, cell_y + 2, 'R')
        canvas.set(cell_x - 2, cell_y, 'R')
        canvas.set(cell_x + 2, cell_y, 'R')


def _spread_wing(
    canvas: Canvas, yaw: float, pose: Pose, side: int, *, center_x: float, center_y: float
) -> None:
    radians = math.radians(yaw)
    facing = (math.sin(radians), 0.0, math.cos(radians))
    lateral = (math.cos(radians) * side, 0.0, -math.sin(radians) * side)
    angle = math.radians(pose.wing_angle)
    up = (0.0, 1.0, 0.0)
    span, chord = pose.wing_span, pose.wing_chord
    shoulder = tuple(lateral[i] * 5.2 + up[i] * 2.0 for i in range(3))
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
    feathers = 5
    last = (center_x, center_y)
    for span_index in range(span_steps + 1):
        u = span_index / span_steps
        # fingered trailing edge: each primary ends in a point toward the wing tip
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
            if u > 0.2 and int(u * feathers * 2) % 2 == 1 and 0.2 < v < 0.8:
                glyph = WING[max(0, WING.index(glyph) - 1)]  # darker bars between the coverts
            if v > edge - 0.12 and v > 0.5:
                glyph = 'O'  # gold feather tips
            canvas.set(pixel_x, pixel_y, glyph)
            if u > 0.9 and v > 0.5:
                last = (pixel_x, pixel_y)
    canvas.threads.append((last[0], last[1], lateral[0] * 0.9 - facing[0] * 0.8, 0.25))


def _side_wing(
    canvas: Canvas, yaw: float, pose: Pose, side: int, *, center_x: float, center_y: float
) -> None:
    """A wing seen from the side: it pivots at the shoulder in the screen plane, like a lever.

    Wing angle 90 points straight up, 0 straight back, negative down and back. The wing on the
    far side is drawn a little higher, shorter and darker, so the pair reads as two wings.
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
    feathers = 5
    last = root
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
            level = 3 if v < 0.14 else 2 if v < 0.45 else 1 if v < 0.78 else 0
            if not near:
                level = max(0, level - 1)
            glyph = WING[level]
            if v > edge - 0.12 and v > 0.5:
                glyph = 'O' if near else 'R'
            canvas.set(round(x - 0.5), round(y - 0.5), glyph)
            if u > 0.9 and v > 0.5:
                last = (round(x - 0.5), round(y - 0.5))
    if near:
        canvas.threads.append((last[0], last[1], back * 1.0, 0.15))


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


def folded_wing_threads(
    canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float
) -> None:
    """With the wings folded, a gold thread hangs from each wingtip at the lower sides of the body."""
    if pose.wings != 'folded':
        return
    for side in (-1, 1):
        direction = direction_vector(yaw + side * 104.0, -44.0)
        screen_x, screen_y, depth = project(
            direction, center_x, center_y, BODY_RADII[0], BODY_RADII[1]
        )
        if depth < -0.75:
            continue
        outward = 1.0 if screen_x >= center_x else -1.0
        canvas.threads.append((
            round(screen_x - 0.5),
            round(screen_y - 0.5),
            outward * 1.0 - math.sin(math.radians(yaw)) * 0.5,
            0.0,
        ))


def draw_threads(canvas: Canvas, pose: Pose) -> None:
    """Gold threads that wave away from the wingtips, with a bead of light running along each.

    Drawn after the outline so they stay one pixel thin, and only over empty or soft pixels.
    """
    if pose.thread <= 0.05:
        return
    for index, (start_x, start_y, direction_x, direction_y) in enumerate(canvas.threads):
        length = (6.0 + 2.0 * abs(direction_x)) * pose.thread
        norm = math.hypot(direction_x, direction_y) or 1.0
        unit = (direction_x / norm, direction_y / norm)
        perpendicular = (-unit[1], unit[0])
        steps = int(length * 1.6)
        bead = (pose.thread_phase + 0.37 * index) % 1.0
        previous = None
        for step in range(steps + 1):
            along = step / steps
            wave = (
                1.8
                * math.sin(2.0 * math.pi * (1.1 * along - pose.thread_phase + 0.3 * index))
                * along
            )
            x = round(start_x + unit[0] * length * along + perpendicular[0] * wave)
            y = round(start_y + unit[1] * length * along + perpendicular[1] * wave + 0.0)
            if (x, y) == previous:
                continue
            previous = (x, y)
            if not (1 <= x <= SIZE - 2 and 0 <= y <= SIZE - 3):
                continue
            distance = abs(along - bead)
            glyph = (
                'Q' if distance < 0.06 else 'P' if distance < 0.14 else 'O' if along < 0.7 else 'R'
            )
            if canvas.get(x, y) == KEY or canvas.get(x, y) in SOFT_GLYPHS:
                canvas.set(x, y, glyph)


def draw_head(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """Head: a great round facial disc of concentric rings, small yellow eyes, bow-tie, chin and beak."""
    # The head turns about 22 degrees toward the viewer so side views still show the face.
    head_yaw = yaw + pose.head_turn - 22.0 * math.sin(math.radians(yaw))
    radius_x, radius_y = HEAD_RADII
    eye_elevation = EYE_ELEVATION + pose.head_nod
    origin_x, origin_y = round(center_x), round(center_y)
    for x, y, normal in ellipsoid_pixels(center_x, center_y, radius_x, radius_y):
        world = view_to_world(*normal)
        elevation = math.degrees(math.asin(max(-1.0, min(1.0, world[1]))))
        azimuth = math.degrees(math.atan2(world[0], world[2]))
        elevation_scale = math.cos(math.radians(elevation))
        distance = min(
            math.hypot(
                angle_difference(azimuth, head_yaw + side * EYE_AZIMUTH) * elevation_scale,
                elevation - eye_elevation,
            )
            for side in (-1, 1)
        )
        barred = (y - origin_y + (x - origin_x) // 4) % 3 == 0
        glyph = shade(FEATHER, normal, shift=-1 if barred else 0)
        for limit, light in DISC_RINGS:
            if distance < limit:
                glyph = shade(RING_LIGHT if light else RING_DARK, normal)
                break
        facing_offset = angle_difference(azimuth, head_yaw)
        if abs(facing_offset) < 24.0 and -26.0 < elevation < -12.0:
            glyph = 'b' if normal[2] > 0.5 else 'a'  # white bow-tie
        elif abs(facing_offset) < 12.0 and -42.0 < elevation <= -26.0:
            glyph = '1' if normal[2] > 0.5 else '6'  # dark chin
        canvas.set(x, y, glyph)
    # nape mark when the head turns away
    nape = project(direction_vector(head_yaw + 180.0, 8.0), center_x, center_y, radius_x, radius_y)
    if nape[2] > 0.6:
        cell_x, cell_y = round(nape[0] - 0.5), round(nape[1] - 0.5)
        canvas.bitmap(['.O.', 'OcO', '.O.'], cell_x - 1, cell_y - 1)
    # eyes
    for index, glyph_name in enumerate((pose.eye_left, pose.eye_right)):
        side = (-1, 1)[index]
        eye_direction = direction_vector(
            head_yaw + side * EYE_AZIMUTH + pose.eye_look_azimuth,
            eye_elevation + pose.eye_look_elevation,
        )
        screen = project(eye_direction, center_x, center_y, radius_x, radius_y)
        depth = screen[2]
        if glyph_name not in EYE_GLYPHS or depth < 0.3:
            continue
        rows = EYE_GLYPHS[glyph_name]
        width = max(1, min(3, round(3 * depth * 1.15)))
        columns = {3: [0, 1, 2], 2: [0, 2], 1: [1]}[width]
        if width < 3 and rows[0][0] != rows[0][2]:  # keep asymmetric shapes on their outer side
            columns = [0, 1] if side * depth > 0 else [1, 2]
            columns = columns[:width]
        squashed = [''.join(row[column] for column in columns) for row in rows]
        left = round(screen[0] - width / 2.0)
        top = round(screen[1] - 1.5)
        canvas.bitmap(squashed, left, top)
    # beak
    beak_direction = direction_vector(head_yaw, -5.0 + pose.head_nod)
    base_x, base_y, depth = project(beak_direction, center_x, center_y, radius_x, radius_y)
    if depth > 0.15:
        cell_x, cell_y = round(base_x - 0.5), round(base_y - 0.5)
        if depth > 0.7:  # facing the viewer: a small two-pixel beak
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


def draw_owl(direction: str, pose: Pose | None = None, *, finalize: bool = True) -> Canvas:
    """Draw the whole owl facing `direction` ('s', 'se', ..., 'sw').

    With finalize=False the outline, halo and threads are skipped so a module can add props first;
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
    folded_wing_threads(canvas, yaw, pose, center_x=body_x, center_y=body_y)
    draw_head(canvas, yaw, pose, center_x=head_x, center_y=head_y)
    draw_wings_front(canvas, yaw, pose, center_x=body_x, center_y=body_y)
    if finalize:
        finalize_canvas(canvas, pose)
    return canvas


def finalize_canvas(canvas: Canvas, pose: Pose | None = None) -> None:
    """Outline, halo, gold threads and ground shadow. Call once, after any props have been drawn."""
    pose = pose or Pose()
    canvas.outline()
    canvas.halo(pose.glow)
    draw_threads(canvas, pose)
    draw_shadow(canvas, center_x=16.0 + pose.shadow_dx, scale=pose.shadow)


def owl_rows(direction: str, pose: Pose | None = None) -> list[str]:
    """Convenience: the finished frame as 32 strings."""
    return draw_owl(direction, pose).rows()
