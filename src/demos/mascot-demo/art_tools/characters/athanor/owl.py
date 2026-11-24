"""Athanor: palette and drawing API for the 32x32 glyph-grid owl.

Design: a squat, wide furnace owl (the alchemist's slow-burning athanor). Soot-dark feathers
with scalloped texture, two riveted iron bands around the body, and an ember belly glowing
behind an iron grate (the grate's pilot light is the Lucid cyan). The eyes are round furnace
peepholes in iron rims with glowing ember irises. Two stubby soot ear tufts with ember tips, a
wisp of smoke that rises from the crown, iron-blue wings with ember-tipped feathers, brass beak
and feet, and a broad ash-fan tail whose tips glow. From behind: an iron ash door with a glowing
slit on the lower back, ember eyespots on the nape, the fan tail.

Everything is a function of a yaw angle. The body and head are shaded ellipsoids lit from the
upper left, and every part (peepholes, grate, ash door, wings, beak, tufts) is placed on the
sphere by angle, so the eight directions come from one code path and cannot drift apart. The
structure follows Hertz's and Nixie's owl.py (same sheet format and pose model); the drawing is
Athanor's own.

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

# glyph: (red, green, blue, alpha). Soot, iron and ember, with one Lucid-cyan pilot light.
PALETTE: dict[str, tuple[int, int, int, int]] = {
    '@': (255, 0, 255, 255),  # transparency key
    'o': (10, 6, 8, 255),  # outline
    # soot feather ramp, dark to light (warm charcoal)
    '1': (22, 18, 20, 255),
    '2': (38, 31, 33, 255),
    '3': (58, 48, 48, 255),
    '4': (84, 70, 64, 255),
    '5': (120, 102, 90, 255),
    # peephole socket and iron (rims, bands, grate): dark, mid, lit
    '6': (6, 2, 2, 255),
    '7': (44, 48, 62, 255),
    '8': (86, 92, 110, 255),
    '9': (138, 146, 166, 255),
    # ember ramp for the belly, dark to light
    'a': (140, 30, 12, 255),
    'b': (222, 72, 16, 255),
    'e': (255, 150, 30, 255),
    'f': (255, 222, 104, 255),
    # wing ramp (iron blue-gray, so wings separate from the soot body)
    'k': (40, 44, 58, 255),
    'K': (66, 72, 94, 255),
    'n': (100, 108, 134, 255),
    'N': (142, 152, 180, 255),
    # small highlights
    'g': (184, 182, 192, 255),  # pale gray (specular fringe)
    'G': (248, 246, 240, 255),  # specular
    'h': (214, 104, 44, 255),  # ember rim light on lower edges
    'Z': (216, 206, 176, 255),  # rivet
    # ember eyes: orange, hot, white-hot; deep red and dark red
    'O': (255, 132, 22, 255),
    'P': (255, 208, 84, 255),
    'Q': (255, 246, 204, 255),
    'R': (150, 36, 12, 255),
    'S': (72, 14, 10, 255),
    'H': (255, 120, 30, 60),  # halo near
    'I': (255, 120, 30, 28),  # halo far
    # Lucid cyan (the pilot light)
    'c': (79, 227, 255, 255),
    'C': (214, 252, 255, 255),
    'd': (24, 110, 140, 255),
    # brass beak and feet
    'B': (224, 170, 66, 255),
    't': (138, 92, 30, 255),
    # smoke
    'j': (140, 134, 144, 220),
    'J': (196, 190, 198, 150),
    # ground shadow
    'z': (0, 0, 0, 96),
    'x': (0, 0, 0, 48),
}

# Soft glyphs are not part of the silhouette: no outline is drawn around them.
SOFT_GLYPHS = frozenset('HIzxjJ')

EYE_HALF_WIDTH = 16.0  # degrees of azimuth
EYE_HALF_HEIGHT = 25.0  # degrees of elevation
FEATHER = '12345'
IRON = '789'
BELLY = 'abef'
WING = 'kKnN'

# Eight glyphs are reserved for each module's palette extension.
MODULE_GLYPHS: dict[str, str] = {
    'locomotion': 'ADEFilwY',
    'emotes_a': 'LmMpqrsT',
    'emotes_b': 'uUvVWxXy',
}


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
# Eye shapes drawn in the peepholes (3 wide, 5 tall, centered): 'O' ember, 'P' hot, 'Q' white-hot.
# --------------------------------------------------------------------------------------
EYE_GLYPHS: dict[str, list[str]] = {
    # the idle eye: a glowing round coal
    'open': ['.O.', 'OPO', 'PQP', 'OPO', '.O.'],
    'dot': ['...', '...', '.Q.', '...', '...'],
    'bar': ['...', '...', 'OPO', '...', '...'],
    'line': ['...', '...', '...', 'OOO', '...'],
    'half': ['...', '...', 'OPO', 'PQP', '.O.'],
    'low': ['...', '...', '...', 'OPO', '.O.'],
    'wide': ['OPO', 'PQP', 'QQQ', 'PQP', 'OPO'],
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
    'heart': ['...', 'O.O', 'PQP', '.O.', '...'],
}
# Names the shared Pose uses for what Hertz drew as waveforms: for Athanor they are coal shapes.
EYE_GLYPHS['sine'] = EYE_GLYPHS['open']
EYE_GLYPHS['sine_fast'] = EYE_GLYPHS['open']
EYE_GLYPHS['sine_slow'] = EYE_GLYPHS['half']
EYE_GLYPHS['sine_low'] = EYE_GLYPHS['low']
EYE_GLYPHS['square'] = EYE_GLYPHS['open']
EYE_GLYPHS['square_fast'] = EYE_GLYPHS['wide']
EYE_GLYPHS['spike'] = EYE_GLYPHS['wide']
EYE_GLYPHS['spike_fast'] = EYE_GLYPHS['wide']
EYE_GLYPHS['blip'] = EYE_GLYPHS['open']
EYE_GLYPHS['flat'] = EYE_GLYPHS['line']
WAVES: dict[str, tuple[str, float, float]] = {}  # no oscilloscope traces for Athanor


class Pose(BaseModel):
    """Everything a frame may vary. All defaults give the neutral standing owl."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    body_dx: int = 0
    body_dy: int = 0
    breath: float = 0.0  # 0..1, fattens the body slightly
    head_dx: int = 0  # head offset from its neutral spot over the body
    head_dy: int = 0
    head_turn: float = 0.0  # degrees the head turns away from the body yaw
    head_nod: float = 0.0  # degrees of pitch added to peephole/beak elevation
    eye_left: str = 'open'  # an EYE_GLYPHS name, or '' for a dark peephole
    eye_right: str = 'open'
    eye_phase: float = 0.0  # unused by coal eyes; kept so the pose model matches the family
    eye_lid: float = 0.0  # 0 open .. 1 closed (lid comes down from the top)
    eye_look_azimuth: float = 0.0  # degrees the eyes glance
    eye_look_elevation: float = 0.0
    beak_open: int = 0  # pixels of lower beak shown
    wings: str = 'folded'  # 'folded', 'spread' or 'none'
    wing_angle: float = 20.0  # spread wings: degrees above horizontal (negative = down)
    wing_span: float = 8.0  # spread wings: length in pixels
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
    gem: float = 0.7  # ember brightness 0..1 (belly, pilot light)
    tuft_lift: float = 0.0  # ear tufts: pixels added to their height (negative lowers)
    tail_phase: float = 0.0  # the ember flicker and tail fan sway use this (0..1)
    tail_lift: float = 0.0  # tail pixels raised at the tip
    smoke: float = -1.0  # smoke wisp phase 0..1, negative for none
    smoke_size: int = 1  # 1 thin wisp, 2 big puffs


# --------------------------------------------------------------------------------------
# Parts
# --------------------------------------------------------------------------------------
BODY_CENTER = (16.0, 21.6)
BODY_RADII = (8.6, 5.6)
HEAD_CENTER = (16.0, 13.4)
HEAD_RADII = (9.0, 6.4)
EYE_AZIMUTH = 36.0


def scale_cell(x: int, y: int, origin_x: int, origin_y: int, *, period: int = 4) -> bool:
    """True on the dark gaps of the scalloped soot-feather texture (staggered rows of scales)."""
    row = y - origin_y
    return row % 2 == 0 and (x - origin_x + 2 * ((row // 2) % 2)) % period == 0


def draw_shadow(canvas: Canvas, *, center_x: float, scale: float = 1.0) -> None:
    """Soft two-ring ground shadow in the last rows. Paints empty pixels only."""
    if scale <= 0.05:
        return
    for x, y, normal in ellipsoid_pixels(center_x, 30.8, 8.5 * scale, 1.9 * scale):
        canvas.set(x, y, 'z' if normal[2] > 0.55 else 'x', only_empty=True)


def draw_feet(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, bottom: int = 27) -> None:
    """Two short brass feet. Toes point where the owl faces. Draw before the body."""
    facing = direction_vector(yaw, 0)
    lateral = (math.cos(math.radians(yaw)), 0.0, -math.sin(math.radians(yaw)))
    for side, lift, step in (
        (-1, pose.left_foot_lift, pose.left_foot_step),
        (1, pose.right_foot_lift, pose.right_foot_step),
    ):
        foot_x = center_x + lateral[0] * 3.4 * side + facing[0] * step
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
    """A broad ash fan of five short feathers whose tips glow like cooling embers.

    Seen from the side the fan trails away from the facing direction; from behind it spreads
    below the body (drawn over it); from the front only the outer tips peek out beside the feet.
    """
    facing = direction_vector(yaw, 0)
    side_view = abs(facing[0])
    front_view = 1.0 - side_view
    away = math.cos(math.radians(yaw)) < -0.2
    base_x = center_x - facing[0] * (6.0 * side_view)
    base_y = center_y + (4.4 if away else 3.0) + 0.5 * side_view
    reach = (4.5 if away else 5.0) + 1.5 * side_view
    sway = math.sin(2.0 * math.pi * pose.tail_phase) * 1.0
    for index, angle in enumerate((-48.0, -24.0, 0.0, 24.0, 48.0)):
        center_strand = index == 2
        length = reach * (1.0 if center_strand else 0.85 if index in (1, 3) else 0.7)
        if front_view > 0.5 and not away:
            length *= 0.75
        # direction on screen: away from the facing direction, tipped down; fan by angle
        back_x = -facing[0] * 0.95
        down_y = 0.55 + 0.45 * front_view
        if away:
            down_y, back_x = 1.0, 0.0
        base_angle = math.atan2(down_y, back_x)
        fan = math.radians(angle * (0.55 + 0.45 * front_view) + sway * 6.0) * (
            1.0 if side_view < 0.5 else 0.8
        )
        direction_x = math.cos(base_angle + fan)
        direction_y = math.sin(base_angle + fan)
        steps = int(length * 2)
        previous: tuple[int, int] | None = None
        for step in range(steps + 1):
            along = step / steps
            x = base_x + direction_x * length * along
            y = base_y + direction_y * length * along - pose.tail_lift * along
            cell = (round(x - 0.5), round(y - 0.5))
            if cell != previous:
                glyph = '3' if along < 0.6 else '4'
                if along > 0.85:
                    glyph = 'O' if pose.gem > 0.55 else 'b'
                elif along > 0.7:
                    glyph = 'R' if pose.gem > 0.3 else '5'
                canvas.set(*cell, glyph)
                previous = cell


def ember_glyph(x: int, y: int, pose: Pose, *, heat: float) -> str:
    """One pixel of coal for the grate: hotter low in the firebox, flickering with the frame."""
    flicker = ((x * 7 + y * 13 + round(pose.tail_phase * 24) * 5) % 11) / 11.0
    value = 0.2 + 0.6 * pose.gem * heat + 0.3 * flicker * pose.gem
    return pick(BELLY, value)


def draw_body(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """The torso: soot scales, two iron bands, the grated ember belly, folded wings, ash door."""
    radius_x = BODY_RADII[0] + 0.4 * pose.breath
    radius_y = BODY_RADII[1] + 0.25 * pose.breath
    belly_direction = direction_vector(yaw, -10)
    belly_cos = math.cos(math.radians(37))
    frame_cos = math.cos(math.radians(45))
    door_direction = direction_vector(yaw + 180.0, -14)
    door_cos = math.cos(math.radians(26))
    door_frame_cos = math.cos(math.radians(33))
    door_center = project(door_direction, center_x, center_y, BODY_RADII[0], BODY_RADII[1])
    belly_center = project(belly_direction, center_x, center_y, BODY_RADII[0], BODY_RADII[1])
    wing_centers = [yaw + 104.0, yaw - 104.0] if pose.wings == 'folded' else []
    origin_x, origin_y = round(center_x), round(center_y)
    for x, y, normal in ellipsoid_pixels(center_x, center_y, radius_x, radius_y):
        world = view_to_world(*normal)
        azimuth = math.degrees(math.atan2(world[0], world[2]))
        elevation = math.degrees(math.asin(max(-1.0, min(1.0, world[1]))))
        scaled = -1 if scale_cell(x, y, origin_x, origin_y) else 0
        glyph = shade(FEATHER, normal, shift=scaled)
        if 8.0 < elevation < 19.0:  # shoulder collar
            glyph = shade(IRON, normal)
            if (x - origin_x) % 4 == 0 and 11.0 < elevation < 16.0:
                glyph = 'Z'
        elif -60.0 < elevation < -50.0:  # hip band
            glyph = shade(IRON, normal)
            if (x - origin_x) % 4 == 2 and -57.0 < elevation < -53.0:
                glyph = 'Z'
        belly_dot = dot(world, belly_direction)
        if belly_dot > frame_cos:
            if belly_dot > belly_cos:
                heat = 1.0 - (y - (belly_center[1] - 5.0)) / 11.0
                glyph = ember_glyph(x, y, pose, heat=max(0.0, min(1.0, heat)))
                if (x - round(belly_center[0] - 0.5)) % 3 == 0:  # grate bars
                    glyph = '7'
            else:
                glyph = shade(IRON, normal, shift=-1)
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
        door_dot = dot(world, door_direction)
        if door_dot > door_frame_cos:
            if door_dot > door_cos:
                glyph = shade(IRON, normal)
                near_slit = (
                    abs(x + 0.5 - door_center[0]) < 1.1 and abs(y + 0.5 - door_center[1]) < 3.0
                )
                if near_slit:
                    glyph = 'e' if pose.gem > 0.5 else 'b'
                    if abs(y + 0.5 - door_center[1]) < 1.0:
                        glyph = 'P' if pose.gem > 0.5 else 'e'
                elif (x - origin_x) % 5 == 1 and abs(y + 0.5 - door_center[1]) > 3.0:
                    glyph = 'Z'
            else:
                glyph = shade(IRON, normal, shift=-1)
        # ember rim light on the lower right edge
        if glyph in FEATHER and normal[2] < 0.35 and normal[0] > 0.25 and normal[1] < -0.1:
            glyph = 'h'
        canvas.set(x, y, glyph)
    # a ragged hem of ash feathers along the bottom edge
    bottom = round(center_y + radius_y) - 1
    for column in range(round(center_x - radius_x) + 2, round(center_x + radius_x) - 1):
        if (column - origin_x) % 3 == 0:
            canvas.set(column, bottom + 1, '2')
    draw_pilot_light(canvas, yaw, pose, center_x=center_x, center_y=center_y)


def draw_pilot_light(
    canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float
) -> None:
    """A little Lucid-cyan pilot flame in the grate, shown when the belly faces the viewer."""
    direction = direction_vector(yaw, -4)
    screen_x, screen_y, depth = project(direction, center_x, center_y, BODY_RADII[0], BODY_RADII[1])
    if depth < 0.5:
        return
    cell_x, cell_y = round(screen_x - 0.5), round(screen_y - 0.5) + 1
    bright = pose.gem
    body = 'c' if bright > 0.3 else 'd'
    peak = 'C' if bright > 0.65 else body
    canvas.set(cell_x, cell_y, body)
    canvas.set(cell_x, cell_y - 1, peak)
    if depth > 0.75:
        canvas.set(cell_x - 1, cell_y, 'd')
        canvas.set(cell_x + 1, cell_y, 'd')
        canvas.set(cell_x, cell_y - 2, 'c' if bright > 0.65 else 'd')


def draw_smoke(canvas: Canvas, pose: Pose, *, center_x: float, top_y: float) -> None:
    """Wisps of smoke rising from the crown between the tufts, drifting in a slow S curve."""
    if pose.smoke < 0.0:
        return
    puffs = 3 if pose.smoke_size == 1 else 4
    rise = 7.0 if pose.smoke_size == 1 else 9.0
    for index in range(puffs):
        age = (pose.smoke + index / puffs) % 1.0
        x = center_x + 1.8 * math.sin(2.0 * math.pi * (age + index * 0.3)) * (0.3 + age)
        y = top_y - 1.0 - rise * age
        cell = (round(x - 0.5), round(y - 0.5))
        canvas.set(*cell, 'j' if age < 0.55 else 'J', only_empty=True)
        if pose.smoke_size == 2 and age < 0.7:
            canvas.set(cell[0] + 1, cell[1], 'J', only_empty=True)
            canvas.set(cell[0], cell[1] + 1, 'J', only_empty=True)


def _spread_wing(
    canvas: Canvas, yaw: float, pose: Pose, side: int, *, center_x: float, center_y: float
) -> None:
    radians = math.radians(yaw)
    facing = (math.sin(radians), 0.0, math.cos(radians))
    lateral = (math.cos(radians) * side, 0.0, -math.sin(radians) * side)
    angle = math.radians(pose.wing_angle)
    up = (0.0, 1.0, 0.0)
    span, chord = pose.wing_span, pose.wing_chord
    shoulder = tuple(lateral[i] * 5.6 + up[i] * 2.4 for i in range(3))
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


def _tufts(
    canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float, behind: bool
) -> None:
    """Two stubby soot ear tufts with ember tips, set on the head's top corners."""
    radius_x, radius_y = HEAD_RADII
    facing_x = math.sin(math.radians(yaw))
    front_amount = abs(math.cos(math.radians(yaw)))
    height = 3.0 + pose.tuft_lift
    for side in (-1, 1):
        direction = direction_vector(yaw + side * 72.0, 62.0)
        base_x, base_y, depth = project(direction, center_x, center_y, radius_x, radius_y)
        if (depth < 0.0) != behind:
            continue
        outward = 1 if base_x >= center_x else -1
        tip_x = base_x + outward * (1.2 * front_amount + 0.4) - facing_x * 0.8
        tip_y = base_y - max(1.5, height)
        start = (round(base_x - 0.5), round(base_y - 0.5) + 1)
        end = (round(tip_x - 0.5), max(2, round(tip_y - 0.5)))  # keep the outline inside the frame
        canvas.line(start[0], start[1], end[0], end[1], '4')
        canvas.line(start[0] + 1, start[1], end[0] + 1, end[1] + 1, '3')
        canvas.line(start[0] - 1, start[1], end[0] - 1, end[1] + 1, '3')
        canvas.set(end[0], end[1], 'O' if pose.gem > 0.35 else 'R')
        canvas.set(end[0], end[1] + 1, 'b' if pose.gem > 0.5 else '3')


def draw_head(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """Head: soot scales, iron-rimmed peepholes with ember eyes, brass beak, tufts, nape eyespots."""
    # The head turns about 28 degrees toward the viewer so side views still show a cheek and an eye.
    head_yaw = yaw + pose.head_turn - 28.0 * math.sin(math.radians(yaw))
    radius_x, radius_y = HEAD_RADII
    origin_x, origin_y = round(center_x), round(center_y)
    _tufts(canvas, head_yaw, pose, center_x=center_x, center_y=center_y, behind=True)
    eye_elevation = 3.0 + pose.head_nod
    eye_directions = [
        direction_vector(
            head_yaw + side * EYE_AZIMUTH + pose.eye_look_azimuth,
            eye_elevation + pose.eye_look_elevation,
        )
        for side in (-1, 1)
    ]
    nape_direction = direction_vector(head_yaw + 180.0, 8.0)
    nape_directions = [direction_vector(head_yaw + 180.0 + side * 26.0, 8.0) for side in (-1, 1)]
    sockets: list[set[tuple[int, int]]] = [set(), set()]
    for x, y, normal in ellipsoid_pixels(center_x, center_y, radius_x, radius_y):
        world = view_to_world(*normal)
        elevation = math.degrees(math.asin(max(-1.0, min(1.0, world[1]))))
        scaled = -1 if scale_cell(x, y, origin_x, origin_y, period=5) else 0
        glyph = shade(FEATHER, normal, shift=scaled)
        if (
            dot(world, nape_direction) > math.cos(math.radians(62))
            and (y - origin_y + abs(x - origin_x)) % 4 == 0
        ):
            glyph = shade(FEATHER, normal, shift=1)  # lighter chevron barring on the nape
        azimuth = math.degrees(math.atan2(world[0], world[2]))
        for index, side in enumerate((-1, 1)):
            offset_azimuth = angle_difference(azimuth, head_yaw + side * EYE_AZIMUTH) * math.cos(
                math.radians(elevation)
            )
            offset_elevation = elevation - eye_elevation
            # a rounded peephole with an iron rim riveted around it
            distance = (offset_azimuth / EYE_HALF_WIDTH) ** 2 + (
                offset_elevation / EYE_HALF_HEIGHT
            ) ** 2
            if distance <= 1.0 and world[2] * math.cos(math.radians(head_yaw)) > -2:
                glyph = '6'
                sockets[index].add((x, y))
            elif distance <= 1.9:
                glyph = (
                    '9'
                    if dot(normal, LIGHT) > 0.35
                    else ('8' if dot(normal, LIGHT) > -0.1 else '7')
                )
        rim = normal[2] < 0.42
        if glyph in FEATHER and normal[2] < 0.35 and normal[0] > 0.25 and normal[1] < -0.1:
            glyph = 'h'
        elif glyph in FEATHER and rim and dot(normal, LIGHT) > 0.62 and normal[1] > 0.15:
            glyph = 'g'
        canvas.set(x, y, glyph)
    # nape eyespots (visible only from behind): a dim ember dot on a dark ring
    for direction in nape_directions:
        spot_x, spot_y, depth = project(direction, center_x, center_y, radius_x, radius_y)
        if depth > 0.45:
            cell = (round(spot_x - 0.5), round(spot_y - 0.5))
            canvas.set(cell[0], cell[1], 'e' if pose.gem > 0.4 else 'b')
            for offset_x, offset_y in ((0, -1), (0, 1), (-1, 0), (1, 0)):
                canvas.set(cell[0] + offset_x, cell[1] + offset_y, 'R' if pose.gem > 0.4 else 'a')
    # eyes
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
        if glyph_name in EYE_GLYPHS:
            rows = EYE_GLYPHS[glyph_name]
            width = max(1, min(3, round(3 * depth * 1.1)))
            columns = {3: [0, 1, 2], 2: [0, 2], 1: [1]}[width]
            squashed = [''.join(row[column] for column in columns) for row in rows]
            left = round(center_screen[0] - width / 2.0)
            top_row = round(center_screen[1] - 2.5)
            canvas.bitmap(squashed, left, top_row, clip=open_cells)
    # beak
    beak_direction = direction_vector(head_yaw, -16.0 + pose.head_nod)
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
    _tufts(canvas, head_yaw, pose, center_x=center_x, center_y=center_y, behind=False)
    draw_smoke(canvas, pose, center_x=center_x, top_y=center_y - radius_y)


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
