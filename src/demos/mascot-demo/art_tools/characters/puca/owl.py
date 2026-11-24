"""Puca: palette and drawing API for the 32x32 glyph-grid owl.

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

# glyph: (red, green, blue, alpha). Ink-black feathers with an indigo sheen, glowing gold eyes.
PALETTE: dict[str, tuple[int, int, int, int]] = {
    '@': (255, 0, 255, 255),  # transparency key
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
}

# Soft glyphs are not part of the silhouette: no outline is drawn around them.
SOFT_GLYPHS = frozenset('HIzx')

EYE_HALF_WIDTH = 21.0  # degrees of azimuth
EYE_HALF_HEIGHT = 36.0  # degrees of elevation
FEATHER = '12345'
HORN = '789'
BELLY = 'abef'
WING = 'kKnN'

MODULE_GLYPHS: dict[str, str] = {'locomotion': '', 'emotes_a': 'LmMpqrsT', 'emotes_b': 'uUvVW'}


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
# Eye shapes (3 wide, 5 tall, centered) painted on the dark socket, for moods that are not
# the plain glowing gold eye: 'O' gold, 'P' hot, 'Q' white-hot, 'R' deep amber, other glyphs
# are literal palette colors. Plain moods ('open', 'wide') are drawn by draw_head itself.
# --------------------------------------------------------------------------------------
EYE_GLYPHS: dict[str, list[str]] = {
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
PLAIN_EYES = frozenset({'open', 'wide', 'gaze'})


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
    eye_left: str = 'open'  # 'open', 'wide', or an EYE_GLYPHS name
    eye_right: str = 'open'
    eye_lid: float = 0.0  # 0 open .. 1 closed (lid comes down from the top)
    brow_left: float = 0.55  # 0 flat .. 1 steep: the brow slants down toward the beak (mischief)
    brow_right: float = 0.15  # lower than the left on purpose: a lopsided, grinning brow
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
BODY_CENTER = (16.0, 20.0)
BODY_RADII = (5.0, 6.6)
HEAD_CENTER = (16.0, 11.4)
HEAD_RADII = (7.6, 6.6)


def scale_cell(x: int, y: int, origin_x: int, origin_y: int) -> bool:
    """True on the staggered feather-scale texture (every other pair of rows is offset)."""
    row = y - origin_y
    return row % 2 == 0 and (x - origin_x + (row // 2 % 2) * 2) % 4 == 0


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
        foot_y = bottom + 0.0 - lift + lateral[2] * 0.9 * side + facing[2] * step * 0.5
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
    """A fan of five long black tail feathers with gold tips; the middle one ends in cyan.

    Seen from behind the fan hangs below the body and is the main thing that says "back".
    The whole fan sways gently with pose.tail_phase.
    """
    facing = direction_vector(yaw, 0)
    base_x = center_x - facing[0] * 2.6
    base_y = center_y + 3.4
    side_view = abs(facing[0])
    front_view = 1.0 - side_view
    travel = (-facing[0] * 0.95, 0.45 + 0.55 * front_view)
    sideways = (front_view, side_view)
    reach = 0.7 + 0.3 * side_view
    for strand, length in ((-2, 5.5), (-1, 7.5), (0, 9.0), (1, 7.5), (2, 5.5)):
        length *= reach
        spread = strand * (1.5 * front_view + 0.9 * side_view)
        previous: tuple[int, int] | None = None
        steps = int(length * 2)
        for step in range(steps + 1):
            along = step / steps
            sway = 1.0 * math.sin(2.0 * math.pi * (pose.tail_phase + 0.2 * strand)) * along
            x = base_x + travel[0] * length * along + sideways[0] * (sway + spread * along)
            y = (
                base_y
                + travel[1] * length * along
                + sideways[1] * (sway + spread * along)
                - pose.tail_lift * along
            )
            cell = (round(x - 0.5), round(y - 0.5))
            if cell == previous:
                continue
            previous = cell
            glyph = '3' if along < 0.55 else '2'
            if along > 0.8:
                glyph = 'c' if strand == 0 else 'O'
            elif strand in (-2, 0) and along < 0.3:
                glyph = '4'
            canvas.set(*cell, glyph)
            if side_view > 0.5 and along < 0.8:
                canvas.set(cell[0], cell[1] + 1, '2')
            elif front_view > 0.5 and along < 0.8:
                canvas.set(cell[0] + 1, cell[1], '2')


CRESCENT_FULL = ['.cC', 'c..', 'c..', '.cd']
CRESCENT_NARROW = ['cC', 'c.', 'c.', 'cd']
BACK_CHEVRON = ['R.R', '.O.']


def draw_body(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """The torso: scaled black feathers, smoky belly, folded wings, cyan crescent, back chevrons."""
    radius_x = BODY_RADII[0] + 0.4 * pose.breath
    radius_y = BODY_RADII[1] + 0.25 * pose.breath
    belly_direction = direction_vector(yaw, -6)
    belly_cos = math.cos(math.radians(36))
    wing_centers = [yaw + 104.0, yaw - 104.0] if pose.wings == 'folded' else []
    origin_x, origin_y = round(center_x), round(center_y)
    for x, y, normal in ellipsoid_pixels(center_x, center_y, radius_x, radius_y):
        world = view_to_world(*normal)
        scaled = -1 if scale_cell(x, y, origin_x, origin_y) else 0
        glyph = shade(FEATHER, normal, shift=scaled)
        if dot(world, belly_direction) > belly_cos:
            glyph = shade(BELLY, normal, shift=scaled)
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
                if elevation < -34.0 and (x + y) % 2 == 0:
                    glyph = 'O' if elevation < -48.0 else 'R'
        canvas.set(x, y, glyph)
    # a scalloped hem of pointed feathers along the bottom edge
    bottom = round(center_y + radius_y) - 1
    for column in range(round(center_x - radius_x) + 1, round(center_x + radius_x)):
        if (column - origin_x) % 2 == 0:
            canvas.set(column, bottom + 1, '2')
    draw_markings(canvas, yaw, pose, center_x=center_x, center_y=center_y)


def draw_markings(
    canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float
) -> None:
    """Cyan crescent moon on the chest (front) and two gold chevrons between the shoulders (back)."""
    front = project(
        direction_vector(yaw, -4), center_x, center_y + 0.4, BODY_RADII[0], BODY_RADII[1]
    )
    if front[2] > 0.5:
        pattern = CRESCENT_FULL if front[2] > 0.8 else CRESCENT_NARROW
        left = round(front[0] - 0.5) - (1 if pattern is CRESCENT_FULL else 0)
        top = round(front[1] - 0.5) - 1
        dim = pose.gem <= 0.35
        for row_index, row in enumerate(pattern):
            for column, glyph in enumerate(row):
                if glyph == '.':
                    continue
                canvas.set(left + column, top + row_index, 'd' if dim else glyph)
    back = project(
        direction_vector(yaw + 180.0, 4), center_x, center_y, BODY_RADII[0], BODY_RADII[1]
    )
    if back[2] > 0.5:
        left = round(back[0] - 0.5) - 1
        top = round(back[1] - 0.5) - 3
        canvas.bitmap(BACK_CHEVRON, left, top)
        canvas.bitmap(BACK_CHEVRON, left, top + 3)
        canvas.set(left + 1, top - 2, 'c')
        if back[2] > 0.8:
            canvas.set(left + 1, top - 3, 'C')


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


HORN_PATH = ((0, 0), (1, -1), (2, -1), (2, -2), (2, -3), (1, -4))


def _ears(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """Two ear tufts; with pose.hare they grow into long, bending hare ears."""
    radius_x, radius_y = HEAD_RADII
    height = max(1, round(3.0 + pose.tuft_lift + 4.0 * pose.hare))
    for side in (-1, 1):
        base_x, base_y, _ = project(
            direction_vector(yaw + side * 40.0, 50.0), center_x, center_y, radius_x, radius_y
        )
        outward = 1 if base_x > center_x + 0.5 else (-1 if base_x < center_x - 0.5 else side)
        lean = 1.0 - 0.4 * pose.hare
        for step in range(height + 1):
            fraction = step / height
            shift = outward * (lean * fraction + pose.ear_bend * fraction * fraction)
            column = round(base_x - 0.5 + shift)
            row = max(1, round(base_y - 0.5) + 1 - step)
            if pose.hare > 0.4:
                width = 3 if fraction < 0.75 else (2 if fraction < 0.95 else 1)
                pattern = {3: '4e3', 2: '43', 1: '3'}[width]
            else:
                width = 2 if fraction < 0.6 else 1
                pattern = {2: '43', 1: '4'}[width]
            for offset, glyph in enumerate(pattern):
                canvas.set(column + offset - width // 2, row, glyph)
        if pose.hare <= 0.4:
            canvas.set(
                round(base_x - 0.5 + outward * lean), max(1, round(base_y - 0.5) + 1 - height), 'R'
            )


def _horns(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """Small curled goat horns, growing along HORN_PATH with pose.goat."""
    count = round(pose.goat * len(HORN_PATH))
    if count < 2:
        return
    radius_x, radius_y = HEAD_RADII
    for side in (-1, 1):
        base_x, base_y, depth = project(
            direction_vector(yaw + side * 62.0, 36.0), center_x, center_y, radius_x, radius_y
        )
        outward = 1 if base_x >= center_x else -1
        for index, (dx, dy) in enumerate(HORN_PATH[:count]):
            glyph = '7' if index < 2 else ('8' if index < len(HORN_PATH) - 1 else '9')
            if index == count - 1 and index >= 2:
                glyph = '9'
            canvas.set(
                round(base_x - 0.5) + outward * dx, max(1, round(base_y - 0.5) + dy + 1), glyph
            )
            if index in (1, 2, 3):
                canvas.set(
                    round(base_x - 0.5) + outward * (dx - 1),
                    max(1, round(base_y - 0.5) + dy + 1),
                    '7',
                )


def _mane(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """A horse's mane: silver-blue strands from the crown, flowing down the nape and side locks."""
    if pose.mane <= 0.05:
        return
    radius_x, radius_y = HEAD_RADII
    facing_x = math.sin(math.radians(yaw))
    front_amount = abs(math.cos(math.radians(yaw)))
    ripple = math.sin(2.0 * math.pi * pose.tail_phase)
    for index, position in enumerate((-0.8, -0.4, 0.0, 0.4, 0.8)):
        azimuth = yaw if position >= 0.0 else yaw + 180.0
        base_x, base_y, _ = project(
            direction_vector(azimuth, 90.0 - abs(position) * 50.0),
            center_x,
            center_y,
            radius_x,
            radius_y,
        )
        length = max(1, round(pose.mane * (2.0 + (index % 2) * 1.5)))
        tip_x = (
            base_x
            + (index - 2) * 1.2 * front_amount
            - facing_x * (1.5 + length * 0.5)
            + ripple * 0.7
        )
        tip_y = base_y - length
        start = (round(base_x - 0.5), round(base_y - 0.5) + 1)
        end = (round(tip_x - 0.5), max(1, round(tip_y - 0.5)))
        canvas.line(start[0], start[1], end[0], end[1], 'N')
        canvas.line(start[0] + 1, start[1], end[0] + 1, end[1] + 1, 'n')
        canvas.set(end[0], end[1], 'G')
    locks = ((yaw + 180.0, 24.0, -facing_x), (yaw + 88.0, 20.0, 1.0), (yaw - 88.0, 20.0, -1.0))
    for lock_index, (azimuth, elevation, lean) in enumerate(locks):
        base_x, base_y, depth = project(
            direction_vector(azimuth, elevation), center_x, center_y, radius_x, radius_y
        )
        if depth < -0.3 or (
            lock_index == 0 and front_amount > 0.9 and math.cos(math.radians(yaw)) > 0
        ):
            continue
        direction = 1 if lean >= 0 else -1
        drop = round(2.0 + 4.5 * pose.mane)
        for step in range(drop + 1):
            wobble = round(
                0.8 * math.sin(2.0 * math.pi * pose.tail_phase + step * 0.9 + lock_index)
            )
            column = round(base_x - 0.5) + direction * (step // 3) + wobble
            row = round(base_y - 0.5) + step
            canvas.set(column, row, 'N' if step % 2 == 0 else 'n')
            canvas.set(column + direction, row, 'n')
        canvas.set(round(base_x - 0.5) + direction * (drop // 3), round(base_y - 0.5) + drop, 'G')


def draw_head(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """Head: black scaled feathers, a faint lighter face mask, glowing gold eyes, brows, beak."""
    # The head turns about 28 degrees toward the viewer so side views still show a cheek and an eye.
    head_yaw = yaw + pose.head_turn - 28.0 * math.sin(math.radians(yaw))
    radius_x, radius_y = HEAD_RADII
    origin_x, origin_y = round(center_x), round(center_y)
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
        azimuth = math.degrees(math.atan2(world[0], world[2]))
        scaled = -1 if scale_cell(x, y, origin_x, origin_y + 1) else 0
        # a lighter face mask around the eyes, so the black face has a shape
        mask = abs(angle_difference(azimuth, head_yaw)) < 62.0 and -24.0 < elevation < 30.0
        glyph = shade(FEATHER, normal, shift=scaled + (1 if mask else 0))
        for index, side in enumerate((-1, 1)):
            offset_azimuth = angle_difference(azimuth, head_yaw + side * eye_azimuth) * math.cos(
                math.radians(elevation)
            )
            offset_elevation = elevation - eye_elevation
            distance = (offset_azimuth / EYE_HALF_WIDTH) ** 2 + (
                offset_elevation / EYE_HALF_HEIGHT
            ) ** 2
            if distance <= 1.0 and world[2] * math.cos(math.radians(head_yaw)) > -2:
                glyph = '6'
                sockets[index].add((x, y))
        rim = normal[2] < 0.42
        if glyph in FEATHER and rim and dot(normal, LIGHT) > 0.62 and normal[1] > 0.15:
            glyph = 'g'
        canvas.set(x, y, glyph)
    for index, glyph_name in enumerate((pose.eye_left, pose.eye_right)):
        center_screen = project(eye_directions[index], center_x, center_y, radius_x, radius_y)
        depth = center_screen[2]
        socket = sockets[index]
        if not socket or depth < 0.3:
            continue
        brow = (pose.brow_left, pose.brow_right)[index]
        _draw_eye(
            canvas,
            socket,
            glyph_name,
            center_screen,
            center_x=center_x,
            brow=brow,
            lid=pose.eye_lid,
            look=pose.eye_look_azimuth,
        )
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
    nape_x, nape_y, nape_depth = project(
        direction_vector(head_yaw + 180.0, 8.0), center_x, center_y, radius_x, radius_y
    )
    if (
        nape_depth > 0.55
    ):  # seen from behind: a gold-flecked V on the nape, so the back of the head reads
        column, row = round(nape_x - 0.5), round(nape_y - 0.5)
        for offset in (-3, -1, 1, 3):
            canvas.set(column + offset, row - abs(offset) // 2 + 1, 'R')
        canvas.set(column, row + 2, 'O')
        canvas.set(column, row - 1, 'c')
    _ears(canvas, head_yaw, pose, center_x=center_x, center_y=center_y)
    _horns(canvas, head_yaw, pose, center_x=center_x, center_y=center_y)
    _mane(canvas, head_yaw, pose, center_x=center_x, center_y=center_y)


def _draw_eye(
    canvas: Canvas,
    socket: set[tuple[int, int]],
    glyph_name: str,
    center_screen: tuple[float, float, float],
    *,
    center_x: float,
    brow: float,
    lid: float,
    look: float,
) -> None:
    """Fill a socket: glowing gold with a horizontal goat pupil, cut by a slanted brow and the lid."""
    xs = [x for x, _ in socket]
    ys = [y for _, y in socket]
    left, right, top, bottom = min(xs), max(xs), min(ys), max(ys)
    height = bottom - top + 1
    inner_is_right = center_screen[0] < center_x
    lid_limit = top + height * lid if lid > 0.0 else -99.0
    open_cells: set[tuple[int, int]] = set()
    for x, y in socket:
        t_inner = (
            0.5
            if right == left
            else ((x - left) / (right - left) if inner_is_right else (right - x) / (right - left))
        )
        cut = top + brow * height * 0.62 * t_inner
        if y < cut - 0.01 or y < lid_limit:
            canvas.set(x, y, '2' if y < lid_limit else '1')
        else:
            open_cells.add((x, y))
    if not open_cells:
        return
    if glyph_name in PLAIN_EYES:
        open_rows = sorted({y for _, y in open_cells})
        middle_row = open_rows[(len(open_rows) - 1) // 2]
        first_row, last_row = open_rows[0], open_rows[-1]
        shift = max(-1, min(1, round(look / 12.0)))
        middle_x = (left + right) // 2 + shift
        for x, y in open_cells:
            glyph = 'O'
            if y == last_row and len(open_rows) > 2:
                glyph = 'R'
            elif y == first_row and x == min(cx for cx, cy in open_cells if cy == y):
                glyph = 'P'
            pupil_width = 0 if glyph_name == 'wide' else (1 if right - left >= 2 else 0)
            if glyph_name == 'wide':
                if y == middle_row and x == middle_x:
                    glyph = 'S'
                elif y == middle_row - 1 and x == middle_x - 1 and right - left >= 2:
                    glyph = 'Q'
            elif y == middle_row and abs(x - middle_x) <= pupil_width and (right - left >= 1):
                glyph = 'S'
            canvas.set(x, y, glyph)
    elif glyph_name in EYE_GLYPHS:
        rows = EYE_GLYPHS[glyph_name]
        depth = center_screen[2]
        width = max(1, min(3, round(3 * depth * 1.1)))
        columns = {3: [0, 1, 2], 2: [0, 2], 1: [1]}[width]
        squashed = [''.join(row[column] for column in columns) for row in rows]
        origin_left = round(center_screen[0] - width / 2.0)
        canvas.bitmap(squashed, origin_left, round(center_screen[1] - 2.5), clip=socket)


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
