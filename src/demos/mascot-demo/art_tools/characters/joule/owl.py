"""Joule: palette and drawing API for the 32x32 glyph-grid barn owl.

Design: a slim, long-legged barn owl, elegant and a little vain. The heart-shaped facial disc is
a faceted emerald crystal in a gold setting, the back is gold-flecked tawny, the front is white,
three small emerald crystals crown the head (tipped with Lucid cyan) and a cyan gem hangs on the
chest like a brooch.

Everything is a function of a yaw angle. Body and head are shaded ellipsoids lit from the upper
left; every marking (disc, eyes, beak, belly line, wing seam) is placed on the sphere by angle, so
the eight directions come from one code path and cannot drift apart. Wings and tail are sampled
surfaces in 3D, projected with the camera pitch. West directions are not mirrors: they are
rendered from the same model, and the only markings are left-right symmetric.

The pipeline shape (owl / idle / locomotion / emotes_a / emotes_b / build, a Pose model, a
Canvas with outline) follows the earlier owls in this folder's parent; the drawing is Joule's own.

Conventions: x grows right, y grows down, a frame is a list of 32 strings of 32 glyphs.
"""

import math
from collections.abc import Callable, Iterator

from pydantic import BaseModel, ConfigDict

SIZE = 32
DIRECTIONS = ('s', 'se', 'e', 'ne', 'n', 'nw', 'w', 'sw')
# Facing angle in degrees. 0 faces the viewer; +90 faces screen right (east); 180 faces away.
YAW = {name: index * 45.0 for index, name in enumerate(DIRECTIONS)}
KEY = '@'

PALETTE: dict[str, tuple[int, int, int, int]] = {
    '@': (255, 0, 255, 255),  # transparency key
    'o': (34, 22, 28, 255),  # outline, warm near-black
    # emerald crystal ramp (facial disc, crown crystals)
    '1': (5, 36, 32, 255),
    '2': (8, 78, 60, 255),
    '3': (14, 124, 88, 255),
    '4': (44, 182, 124, 255),
    '5': (132, 238, 180, 255),
    '6': (226, 255, 240, 255),  # crystal sparkle
    # gold (setting, flecks, sparkles)
    'k': (88, 56, 10, 255),
    'K': (146, 100, 18, 255),
    'l': (210, 158, 38, 255),
    'L': (250, 206, 88, 255),
    'm': (255, 238, 168, 255),
    # tawny back, wings, tail
    't': (70, 42, 24, 255),
    'T': (116, 72, 34, 255),
    'u': (166, 108, 50, 255),
    'U': (208, 152, 82, 255),
    'v': (236, 194, 128, 255),
    # white front
    'w': (140, 128, 140, 255),
    'W': (184, 174, 176, 255),
    'x': (222, 214, 204, 255),
    'X': (244, 238, 228, 255),
    'y': (255, 252, 246, 255),
    # Lucid cyan
    'c': (79, 227, 255, 255),
    'C': (214, 252, 255, 255),
    'd': (24, 110, 140, 255),
    # eye
    'e': (12, 8, 18, 255),
    # beak and legs
    'p': (238, 224, 186, 255),
    'P': (176, 156, 118, 255),
    'q': (206, 160, 130, 255),
    'Q': (140, 98, 80, 255),
    # ground shadow
    'z': (0, 0, 0, 90),
    'Z': (0, 0, 0, 44),
    # emote colors
    'r': (255, 92, 124, 255),  # heart rose
    'R': (255, 160, 184, 255),
    's': (176, 36, 80, 255),
    'n': (104, 186, 255, 255),  # tear
    'N': (210, 238, 255, 255),
    'a': (236, 56, 44, 255),  # anger red
    'A': (150, 22, 22, 255),
    'b': (160, 120, 236, 255),  # confusion violet
    'B': (98, 70, 170, 255),
    'f': (255, 224, 80, 255),  # idea bulb
    'F': (255, 250, 196, 255),
}

SOFT_GLYPHS = frozenset('zZ')
EMERALD = '12345'
GOLD = 'kKlLm'
TAWNY = 'tTuUv'
WHITE = 'wWxXy'

Vector = tuple[float, float, float]
PITCH = math.radians(20.0)
_LIGHT = (-0.5, 0.6, 0.62)
_LIGHT_LENGTH = math.sqrt(sum(component * component for component in _LIGHT))
LIGHT = tuple(component / _LIGHT_LENGTH for component in _LIGHT)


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

    def bitmap(self, rows: list[str], x: int, y: int) -> None:
        """Stamp rows of glyphs with top-left at (x, y); '.' is transparent."""
        for row_index, row in enumerate(rows):
            for column, glyph in enumerate(row):
                if glyph != '.':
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
# Geometry
# --------------------------------------------------------------------------------------
def view_to_world(x: float, y: float, z: float) -> Vector:
    return (
        x,
        y * math.cos(PITCH) + z * math.sin(PITCH),
        -y * math.sin(PITCH) + z * math.cos(PITCH),
    )


def world_to_view(x: float, y: float, z: float) -> Vector:
    return (x, y * math.cos(PITCH) - z * math.sin(PITCH), y * math.sin(PITCH) + z * math.cos(PITCH))


def direction_vector(azimuth_degrees: float, elevation_degrees: float) -> Vector:
    """World unit vector. Azimuth 0 points at the viewer, +90 to screen right; y is up."""
    azimuth = math.radians(azimuth_degrees)
    elevation = math.radians(elevation_degrees)
    return (
        math.sin(azimuth) * math.cos(elevation),
        math.sin(elevation),
        math.cos(azimuth) * math.cos(elevation),
    )


def dot(first: Vector, second: Vector) -> float:
    return sum(a * b for a, b in zip(first, second, strict=True))


def wrap(angle: float) -> float:
    return (angle + 180.0) % 360.0 - 180.0


def lerp(first: float, second: float, amount: float) -> float:
    return first + (second - first) * amount


def hash_cell(*values: int) -> int:
    result = 2166136261
    for value in values:
        result = ((result ^ (value & 0xFFFFFFFF)) * 16777619) & 0xFFFFFFFF
    return result


def shade_index(normal_view: Vector, count: int, *, shift: int = 0) -> int:
    lambert = max(0.0, dot(normal_view, LIGHT))
    return min(count - 1, max(0, int((0.08 + 0.85 * lambert) * count) + shift))


def ellipsoid_pixels(
    center_x: float, center_y: float, radius_x: float, radius_y: float
) -> Iterator[tuple[int, int, Vector]]:
    for y in range(math.floor(center_y - radius_y), math.ceil(center_y + radius_y) + 1):
        for x in range(math.floor(center_x - radius_x), math.ceil(center_x + radius_x) + 1):
            u = (x + 0.5 - center_x) / radius_x
            v = (center_y - (y + 0.5)) / radius_y
            squared = u * u + v * v
            if squared <= 1.0:
                yield x, y, (u, v, math.sqrt(1.0 - squared))


def project_point(point: Vector, center_x: float, center_y: float) -> tuple[float, float, float]:
    """World offset in pixels from a part center to screen (x, y) plus depth."""
    view_x, view_y, view_z = world_to_view(*point)
    return center_x + view_x, center_y - view_y, view_z


def heart_value(x: float, y: float) -> float:
    return (x * x + y * y - 1.0) ** 3 - x * x * y**3


# --------------------------------------------------------------------------------------
# Pose
# --------------------------------------------------------------------------------------
class Pose(BaseModel):
    model_config = ConfigDict(frozen=True, extra='forbid')

    body_dx: int = 0
    body_dy: int = 0
    breath: float = 0.0
    head_dx: int = 0
    head_dy: int = 0
    head_turn: float = 0.0  # degrees the head turns away from the body yaw
    head_pitch: float = 0.0  # degrees the face looks up (+) or down (-)
    eye_left: str = 'open'
    eye_right: str = 'open'
    eye_lid: float = 0.0  # 0 open .. 1 closed (for the 'open' style)
    eye_look_azimuth: float = 0.0
    eye_look_elevation: float = 0.0
    beak_open: int = 0
    wings: str = 'folded'  # 'folded' or 'spread'
    wing_angle: float = 20.0
    wing_span: float = 9.0
    wing_chord: float = 7.5
    wing_sweep: float = 1.5
    left_foot_lift: int = 0
    right_foot_lift: int = 0
    left_foot_step: float = 0.0
    right_foot_step: float = 0.0
    feet: bool = True
    shadow: float = 1.0
    shadow_dx: int = 0
    shard_lift: float = 0.0  # pixels added to the crown crystals' height
    shard_sway: float = 0.0  # pixels the crystal tips lean to screen right
    shard_glow: tuple[float, float, float] = (0.0, 0.0, 0.0)  # left, middle, right tip glow 0..1
    tail_lift: float = 0.0  # degrees the tail rises
    tail_fan: float = 1.0
    tail_sway: float = 0.0  # pixels the tail tip swings sideways
    gem_glow: float = 0.0  # chest brooch brightness bump 0..1
    scan: float = -1.0  # a bright band sweeps the facial disc: 0..1 position, -1 off
    glint: int = -1  # flash one facet of the disc (index into the facet cells)


# --------------------------------------------------------------------------------------
# Parts
# --------------------------------------------------------------------------------------
BODY_CENTER = (16.0, 17.2)
BODY_RADII = (5.2, 5.5)
HEAD_CENTER = (16.0, 10.4)
HEAD_RADII = (6.9, 5.3)
GROUND_Y = 29

EYE_AZIMUTH = 22.0
EYE_ELEVATION = 3.0
EYE_HALF_AZIMUTH = 12.0
EYE_HALF_ELEVATION = 15.0
HEART_HALF_AZIMUTH = 55.0  # the heart's widest half-width is 1.14 of this
HEART_CENTER_ELEVATION = 3.0
HEART_SCALE_ELEVATION = 41.0
FACET_AZIMUTH = 17.0
FACET_ELEVATION = 14.0


def draw_shadow(canvas: Canvas, pose: Pose, *, center_x: float) -> None:
    scale = pose.shadow
    if scale <= 0.05:
        return
    half_wide = max(1, round(5.0 * scale))
    half_narrow = max(1, round(3.0 * scale))
    for x in range(round(center_x) - half_wide, round(center_x) + half_wide + 1):
        canvas.set(x + pose.shadow_dx, 30, 'z' if abs(x - round(center_x)) <= half_narrow else 'Z')
    for x in range(round(center_x) - half_narrow, round(center_x) + half_narrow + 1):
        canvas.set(x + pose.shadow_dx, 31, 'Z')


def draw_legs(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """Feathered white trousers, thin pale legs and three-toed feet."""
    yaw_radians = math.radians(yaw)
    facing = (math.sin(yaw_radians), 0.0, math.cos(yaw_radians))
    lateral = (math.cos(yaw_radians), 0.0, -math.sin(yaw_radians))
    for side, lift, step in (
        (-1, pose.left_foot_lift, pose.left_foot_step),
        (1, pose.right_foot_lift, pose.right_foot_step),
    ):
        thigh_x = center_x + side * 2.3 * lateral[0] + step * 0.25 * facing[0]
        for x, y, normal in ellipsoid_pixels(thigh_x, center_y + 4.6 - lift * 0.4, 2.3, 2.5):
            canvas.set(x, y, WHITE[shade_index(normal, 5, shift=0)])
        ankle_x = round(center_x + side * 2.2 * lateral[0] + step * facing[0])
        ankle_y = GROUND_Y - lift - round(max(0.0, facing[2]) * 0 + step * facing[2] * 0.34)
        top_y = round(center_y + 6.4 - lift * 0.4)
        for y in range(top_y, ankle_y + 1):
            canvas.set(round(lerp(thigh_x, ankle_x, (y - top_y) / max(1, ankle_y - top_y))), y, 'q')
        tip_x = ankle_x + round(2.4 * facing[0])
        tip_y = ankle_y + round(0.34 * 2.4 * facing[2])
        tip_y = min(tip_y, ankle_y + 1)
        canvas.line(ankle_x, ankle_y, tip_x, tip_y, 'Q')
        if abs(facing[0]) < 0.8:  # toes fan out toward the viewer
            canvas.set(ankle_x - 1, ankle_y, 'Q')
            canvas.set(ankle_x + 1, ankle_y, 'Q')
        else:
            canvas.set(ankle_x - round(math.copysign(1, facing[0])), ankle_y, 'Q')


def draw_tail(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    yaw_radians = math.radians(yaw)
    back = (-math.sin(yaw_radians), 0.0, -math.cos(yaw_radians))
    lateral = (math.cos(yaw_radians), 0.0, -math.sin(yaw_radians))
    droop = math.radians(46.0 - pose.tail_lift)
    length = (7.0 if pose.wings == 'folded' else 6.0) * (
        0.5 + 0.5 * (1.0 - max(0.0, math.cos(yaw_radians)))
    )
    root = (back[0] * 2.6, -3.6, back[2] * 2.6)
    tip = (
        root[0] + back[0] * length * math.cos(droop),
        root[1] - math.sin(droop) * length,
        root[2] + back[2] * length * math.cos(droop),
    )
    steps_along = 22
    steps_across = 14
    for along in range(steps_along + 1):
        fraction = along / steps_along
        width = lerp(2.8, 5.6, min(1.0, fraction * 1.3)) * pose.tail_fan
        center = tuple(lerp(root[axis], tip[axis], fraction) for axis in range(3))
        sway = pose.tail_sway * fraction * fraction
        for across in range(steps_across + 1):
            offset = (across / steps_across - 0.5) * width
            if (
                fraction > 0.7
                and ((across / steps_across - 0.5) * 2.0) ** 2
                > 1.0 - ((fraction - 0.7) / 0.3) ** 2 * 0.9
            ):
                continue
            point = (center[0] + lateral[0] * offset, center[1], center[2] + lateral[2] * offset)
            screen_x, screen_y, _ = project_point(point, center_x + sway, center_y)
            glyph = TAWNY[3 - min(2, int(abs(offset) / width * 4.5))]
            if 0.42 < fraction < 0.52 or 0.68 < fraction < 0.77:
                glyph = 'T' if abs(offset) < width * 0.3 else 't'
            elif fraction > 0.9:
                glyph = 'v'
            elif (across * 5 + along * 3) % 11 == 0:
                glyph = 'L'
            canvas.set(round(screen_x), round(screen_y), glyph)
            if abs(math.sin(yaw_radians)) > 0.5:  # seen edge-on the tail still has some thickness
                canvas.set(
                    round(screen_x),
                    round(screen_y) + 1,
                    TAWNY[max(0, TAWNY.index(glyph) - 1)] if glyph in TAWNY else 'K',
                    only_empty=True,
                )


def _surface_normal(yaw: float, pixel_normal: Vector) -> tuple[float, float, float, float]:
    """(relative azimuth, elevation, facing dot) of a pixel's surface for a part facing yaw."""
    world = view_to_world(*pixel_normal)
    azimuth = math.degrees(math.atan2(world[0], world[2]))
    elevation = math.degrees(math.asin(max(-1.0, min(1.0, world[1]))))
    relative = wrap(azimuth - yaw)
    front = math.cos(math.radians(relative)) * math.cos(math.radians(elevation))
    return relative, elevation, front


def tawny_feather(
    relative: float, elevation: float, index: int, *, rows_per_half: float = 15.0, seed: int = 0
) -> str:
    """Scalloped tawny feathers: a darker underlap line and gold flecks, anchored to the sphere."""
    scaled = (elevation + 90.0) / rows_per_half
    row = math.floor(scaled)
    fraction = scaled % 1.0
    column = math.floor((relative + (row % 2) * 10.0) / 20.0)
    if fraction < 0.3:
        return TAWNY[max(0, index - 1)]
    if fraction > 0.6 and hash_cell(row, column, seed) % 4 == 0:
        return GOLD[min(3, 1 + index // 2)]
    return TAWNY[index]


def draw_body(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    radius_x = BODY_RADII[0] + 0.5 * pose.breath
    radius_y = BODY_RADII[1] + 0.3 * pose.breath
    for x, y, normal in ellipsoid_pixels(center_x, center_y, radius_x, radius_y):
        relative, elevation, front = _surface_normal(yaw, normal)
        if front > 0.32:
            glyph = WHITE[shade_index(normal, 5, shift=0)]
            if (
                front > 0.5
                and hash_cell(round(relative / 13), round((elevation + 90) / 11), 3) % 6 == 0
            ):
                glyph = 'U' if glyph in 'xXy' else 'W'
        elif front > 0.22 and elevation < 38:
            glyph = 't'  # the wing seam where the folded wing meets the white front
        else:
            glyph = tawny_feather(relative, elevation, shade_index(normal, 5, shift=0), seed=9)
            deviation = abs(wrap(relative - 180.0))
            if (
                deviation < 62.0 and 16.0 < elevation < 36.0
            ):  # gold wing coverts across the shoulders
                glyph = 'L' if (round(relative / 10.0) + round(elevation / 8.0)) % 2 == 0 else 'l'
            if deviation < 4.5 and elevation < 45.0:
                glyph = 't'  # the spine seam between the folded wings
            elif 4.5 <= deviation < 11.0 and elevation < -18.0:
                glyph = 't'  # the two folded wing tips crossing toward the tail
        canvas.set(x, y, glyph)
    # the cyan brooch on the chest
    abs(wrap(yaw)) < 80 or abs(wrap(yaw)) > 280
    for x, y, normal in ellipsoid_pixels(center_x, center_y, radius_x, radius_y):
        relative, elevation, front = _surface_normal(yaw, normal)
        if front <= 0.45:
            continue
        distance = abs(relative) / 19.0 + abs(elevation - 8.0) / 14.0
        if distance <= 1.0:
            glow_bump = pose.gem_glow
            glyph = 'c'
            if relative < 0 and elevation > 8.0:
                glyph = 'C'
            elif distance > 0.75 and glow_bump < 0.5:
                glyph = 'd'
            canvas.set(x, y, glyph)


# --- wings ---------------------------------------------------------------------------
def _wing_screen(yaw: float, pose: Pose, side: int, *, center_x: float, center_y: float, far: bool):
    yaw_radians = math.radians(yaw)
    lateral = (math.cos(yaw_radians), 0.0, -math.sin(yaw_radians))
    back = (-math.sin(yaw_radians), 0.0, -math.cos(yaw_radians))
    angle = math.radians(pose.wing_angle)
    span = pose.wing_span * (0.82 if far else 1.0) * (1.0 + 0.3 * math.sin(2.0 * yaw_radians) ** 2)
    chord = pose.wing_chord * (0.85 if far else 1.0)
    shoulder_world = (lateral[0] * side * 3.9, 4.2, lateral[2] * side * 3.9)
    tip_world = (
        shoulder_world[0] + lateral[0] * side * span * math.cos(angle) + back[0] * pose.wing_sweep,
        shoulder_world[1] + span * math.sin(angle),
        shoulder_world[2] + lateral[2] * side * span * math.cos(angle) + back[2] * pose.wing_sweep,
    )
    shoulder = project_point(shoulder_world, center_x, center_y)[:2]
    tip3d = project_point(tip_world, center_x, center_y)[:2]
    sine = math.sin(yaw_radians)
    blend = min(1.0, max(0.0, (abs(sine) - 0.75) / 0.25)) ** 1.0
    lever_angle = angle * 0.9
    lever = (
        shoulder[0] - sine * span * 1.05 * math.cos(lever_angle),
        shoulder[1] - span * 1.05 * math.sin(lever_angle),
    )
    tip = [lerp(tip3d[0], lever[0], blend), lerp(tip3d[1], lever[1], blend)]
    if far:
        tip[0] += sine * 2.8 * blend
        tip[1] -= 1.6 * blend
        shoulder = (shoulder[0] + sine * 1.2 * blend, shoulder[1] - 1.0 * blend)
    chord_vector = (-sine * chord * 0.9, chord * (0.45 + 0.55 * abs(math.cos(yaw_radians))))
    return shoulder, tuple(tip), chord_vector, span


def draw_wing(
    canvas: Canvas,
    yaw: float,
    pose: Pose,
    side: int,
    *,
    center_x: float,
    center_y: float,
    far: bool,
) -> set[tuple[int, int]]:
    shoulder, tip, chord_vector, span = _wing_screen(
        yaw, pose, side, center_x=center_x, center_y=center_y, far=far
    )
    trailing_root = (shoulder[0] + chord_vector[0], shoulder[1] + chord_vector[1])
    trailing_tip = (tip[0] + chord_vector[0] * 0.12, tip[1] + chord_vector[1] * 0.12)
    underside = pose.wing_angle > 28.0 and math.cos(math.radians(yaw)) > -0.25
    shift = -1 if far else 0
    steps_along = max(12, int(span * 4))
    steps_across = 18
    finger_count = max(3, int(span / 1.4))
    painted: set[tuple[int, int]] = set()
    for along in range(steps_along + 1):
        fraction = along / steps_along
        lead = (lerp(shoulder[0], tip[0], fraction), lerp(shoulder[1], tip[1], fraction))
        trail = (
            lerp(trailing_root[0], trailing_tip[0], fraction),
            lerp(trailing_root[1], trailing_tip[1], fraction),
        )
        finger = int(fraction * finger_count * 2) % 2
        reach = (
            (0.5 + 0.5 * finger)
            * (1.0 - 0.25 * ((fraction - 0.8) / 0.2) ** 2 if fraction > 0.8 else 1.0)
            if fraction > 0.4
            else 1.0
        )
        for across in range(steps_across + 1):
            depth = across / steps_across
            if depth > reach:
                continue
            x = lerp(lead[0], trail[0], depth)
            y = lerp(lead[1], trail[1], depth)
            if underside:
                index = 3 if depth < 0.15 else (2 if depth < 0.7 else 1)
                glyph = WHITE[max(0, min(4, index + 1 + shift))]
                if fraction > 0.78:
                    glyph = TAWNY[max(0, min(4, 2 + shift + (1 if depth < 0.3 else 0)))]
                if 0.7 < fraction <= 0.78:
                    glyph = 'x' if not far else 'W'
            else:
                index = 4 if depth < 0.2 else (3 if depth < 0.62 else 2)
                glyph = TAWNY[max(0, min(4, index + shift))]
                if 0.74 < fraction < 0.84:
                    glyph = 't'
                elif fraction > 0.84:
                    glyph = TAWNY[max(0, min(4, 1 + shift))]
                elif int(fraction * 14) % 4 == 1 and depth < 0.85:
                    glyph = GOLD[max(0, min(4, 2 + shift))]
            canvas.set(round(x), round(y), glyph)
            painted.add((round(x), round(y)))
    return painted


def draw_wings(
    canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float, phase: str
) -> None:
    if pose.wings != 'spread':
        return
    yaw_radians = math.radians(yaw)
    # The lateral axis has z = -sin(yaw); the side with the larger z is nearer the viewer.
    near_side = 1 if -math.sin(yaw_radians) > 0 else -1
    if abs(math.sin(yaw_radians)) < 0.2:
        wings_to_draw = [(-1, False, 'front'), (1, False, 'front')]
    else:
        wings_to_draw = [(-near_side, True, 'behind'), (near_side, False, 'front')]
    for side, far, wing_phase in wings_to_draw:
        if wing_phase == phase:
            painted = draw_wing(
                canvas, yaw, pose, side, center_x=center_x, center_y=center_y, far=far
            )
            if not far:  # a dark edge keeps a near wing apart from the back it lies on
                for x, y in painted:
                    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                        if (x + dx, y + dy) not in painted and canvas.get(x + dx, y + dy) != KEY:
                            canvas.set(x + dx, y + dy, 't')


# --- head ----------------------------------------------------------------------------
def eye_pixel(style: str, u: float, v: float, inner: float, lid: float) -> str | None:
    """Glyph for one eye pixel in eye-local coordinates (u across, v up, inner toward the nose)."""
    radius = u * u + v * v
    glint = (u + 0.35) ** 2 + (v - 0.45) ** 2 < 0.2
    if style == 'open':
        if lid >= 0.9:
            return 'e' if abs(v + 0.55) < 0.28 and abs(u) <= 1.0 else None
        lid_line = 1.0 - 2.0 * lid
        if radius <= 1.0 and v <= lid_line:
            return 'c' if glint and lid < 0.3 else 'e'
        return None
    if style == 'happy':
        return 'e' if abs(u) <= 1.0 and abs(v - (0.35 - 0.95 * u * u)) < 0.3 else None
    if style == 'sad':
        lid_line = 0.25 + 0.75 * inner
        if radius <= 1.0 and v <= lid_line:
            return 'c' if glint else 'e'
        return None
    if style == 'angry':
        lid_line = 0.25 - 0.85 * inner
        if radius <= 1.1 and v <= lid_line:
            return 'a' if glint else 'e'
        return None
    if style == 'wide':
        if radius <= 0.28:
            return 'e'
        if radius <= 1.6:
            return 'y' if not (radius < 0.5) else 'e'
        return None
    if style == 'pupil':
        if radius <= 1.5:
            return 'e' if (u * 0.5) ** 2 + (v * 0.5) ** 2 < 0.07 or radius < 0.3 else 'y'
        return None
    if style == 'heart':
        x, y = u * 1.15, v * 1.15 + 0.12
        if heart_value(x, y) <= 0.0:
            return 'R' if (u < 0 and v > 0.2) else 'r'
        return None
    if style == 'dash':
        return 'e' if abs(u) <= 1.0 and abs(v + 0.1) < 0.32 else None
    if style == 'dot':
        return 'e' if radius <= 0.35 else None
    if style == 'ring':
        return 'e' if 0.45 <= radius <= 1.0 else ('c' if radius < 0.15 else None)
    if style == 'cross':
        return 'e' if abs(abs(u) - abs(v)) < 0.35 and radius <= 1.3 else None
    return None


def facet_shade(relative: float, elevation: float, normal: Vector, pose: Pose) -> str:
    cell_x = math.floor(relative / FACET_AZIMUTH)
    cell_y = math.floor(elevation / FACET_ELEVATION)
    fraction_x = (relative / FACET_AZIMUTH) % 1.0
    fraction_y = (elevation / FACET_ELEVATION) % 1.0
    triangle = 0 if fraction_x + fraction_y < 1.0 else 1
    cell_index = hash_cell(cell_x + 40, cell_y + 40, triangle)
    if pose.glint >= 0 and cell_index % 9 == pose.glint % 9:
        return '6'
    if pose.scan >= 0.0:
        position = (relative + 48.0) / 96.0 * 0.6 + (elevation + 40.0) / 80.0 * 0.4
        if abs(position - pose.scan) < 0.07:
            return '6'
        if abs(position - pose.scan) < 0.14:
            return '5'
    lambert = max(0.0, dot(normal, LIGHT))
    index = int((0.25 + 0.75 * lambert) * 5) + (cell_index % 3 - 1)
    return EMERALD[max(2, min(4, index))]


HEAD_TURN_TOWARD_VIEWER = 26.0


def head_yaw_for(yaw: float, pose: Pose) -> float:
    """The head turns toward the viewer in side views so the facial disc stays readable."""
    return yaw - HEAD_TURN_TOWARD_VIEWER * math.sin(math.radians(yaw)) + pose.head_turn


def draw_head(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    head_yaw = head_yaw_for(yaw, pose)
    for x, y, normal in ellipsoid_pixels(center_x, center_y, HEAD_RADII[0], HEAD_RADII[1]):
        relative, elevation, front = _surface_normal(head_yaw, normal)
        elevation_face = elevation + pose.head_pitch
        glyph = None
        if front > 0.12:
            for side, style in ((-1, pose.eye_left), (1, pose.eye_right)):
                azimuth_center = side * EYE_AZIMUTH + pose.eye_look_azimuth
                elevation_center = EYE_ELEVATION + pose.eye_look_elevation
                u = (relative - azimuth_center) / EYE_HALF_AZIMUTH
                v = (elevation_face - elevation_center) / EYE_HALF_ELEVATION
                if abs(u) < 1.7 and abs(v) < 1.7:
                    inner = -u * side
                    glyph = eye_pixel(style, u, v, inner, pose.eye_lid)
                    if glyph:
                        break
        if glyph is None:
            heart_x = relative / HEART_HALF_AZIMUTH
            heart_y = (elevation_face + HEART_CENTER_ELEVATION) / HEART_SCALE_ELEVATION
            in_disc = front > 0.0 and heart_value(heart_x, heart_y) <= 0.0
            inside_setting = heart_value(heart_x * 1.2, (heart_y - 0.15) * 1.2 + 0.15) <= 0.0
            in_ruff = (
                front > -0.3 and heart_value(heart_x * 0.84, (heart_y - 0.15) * 0.84 + 0.15) <= 0.0
            )
            if in_disc and inside_setting:
                if abs(relative) < 5.0 and -2.0 < elevation_face < 12.0:
                    glyph = '5' if normal[0] < 0.2 else '4'
                else:
                    glyph = facet_shade(relative, elevation_face, normal, pose)
            elif in_disc:
                glyph = (
                    GOLD[max(1, min(3, shade_index(normal, 5, shift=0) - 1))]
                    if front > 0.0
                    else 'K'
                )
            elif in_ruff:
                glyph = WHITE[max(1, shade_index(normal, 5, shift=0))]
            elif elevation < -24.0:
                glyph = WHITE[max(2, shade_index(normal, 5, shift=1))]  # pale ruff at the nape
            else:
                glyph = tawny_feather(
                    relative,
                    elevation,
                    shade_index(normal, 5, shift=0),
                    rows_per_half=13.0,
                    seed=21,
                )
        canvas.set(x, y, glyph)
    draw_beak(canvas, head_yaw, pose, center_x=center_x, center_y=center_y)


def draw_beak(
    canvas: Canvas, head_yaw: float, pose: Pose, *, center_x: float, center_y: float
) -> None:
    def surface(elevation: float, scale: float) -> tuple[float, float, float]:
        direction = direction_vector(head_yaw, elevation + pose.head_pitch * 0.0)
        view_x, view_y, view_z = world_to_view(*direction)
        return (
            center_x + view_x * HEAD_RADII[0] * scale,
            center_y - view_y * HEAD_RADII[1] * scale,
            view_z,
        )

    base_x, base_y, depth = surface(-9.0 - pose.head_pitch, 1.0)
    if depth < -0.4:
        return
    tip_x, tip_y, _ = surface(-24.0 - pose.head_pitch, 1.12)
    front = math.cos(math.radians(pose.head_turn if False else 0.0))
    facing_x = abs(math.sin(math.radians(head_yaw)))
    canvas.line(round(base_x), round(base_y), round(tip_x), round(tip_y), 'p')
    if facing_x < 0.55:  # seen from the front the beak is a short wedge two pixels wide
        canvas.set(round(base_x) - 1, round(base_y), 'p')
        canvas.set(round(base_x), round(base_y) - 1, 'P')
        canvas.set(round(base_x) - 1, round(base_y) - 1, 'P')
        canvas.set(round(tip_x), round(tip_y), 'P')
        canvas.set(round(tip_x) - 1, round(tip_y), 'P')
    else:
        canvas.set(round(tip_x), round(tip_y), 'P')
        canvas.set(round(base_x), round(base_y) - 1, 'p')
    for extra in range(pose.beak_open):
        canvas.set(round(tip_x), round(tip_y) + 1 + extra, 'e')
        if facing_x < 0.55:
            canvas.set(round(tip_x) - 1, round(tip_y) + 1 + extra, 'e')
            canvas.set(round(tip_x) + 1, round(tip_y) + 1 + extra, 'e')
    _ = front


def draw_crystals(
    canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float
) -> None:
    """Three emerald crown crystals with Lucid-cyan tips."""
    head_yaw = head_yaw_for(yaw, pose)
    shards = ((-40.0, 3.0), (0.0, 4.0), (40.0, 3.0))
    ordered = sorted(
        range(3),
        key=lambda index: (
            -dot(direction_vector(head_yaw + shards[index][0], 70.0), (0.0, 0.0, 1.0))
        ),
    )
    for index in ordered:
        offset, base_height = shards[index]
        direction = direction_vector(head_yaw + offset, 72.0)
        view_x, view_y, _ = world_to_view(*direction)
        base_x = center_x + view_x * HEAD_RADII[0]
        base_y = center_y - view_y * HEAD_RADII[1]
        height = max(1, round(base_height + pose.shard_lift))
        glow = pose.shard_glow[index]
        reserve = 1 if glow > 0.3 else 0  # the glow adds a pixel above the tip
        height = max(1, min(height, round(base_y) - 2 - reserve + 1))  # keep the outline off row 0
        lean = pose.shard_sway + math.sin(math.radians(head_yaw + offset)) * 0.8
        glow = pose.shard_glow[index]
        for step in range(height):
            fraction = step / max(1, height - 1)
            x = round(base_x + lean * fraction)
            y = round(base_y) - step
            glyph = '3' if step == 0 else ('4' if step < height - 1 else '5')
            canvas.set(x, y, glyph)
            if step < height - 1 and base_height >= 4.0:
                canvas.set(x + 1, y, '2')
        top_x = round(base_x + lean)
        top_y = round(base_y) - height + 1
        canvas.set(top_x, top_y, 'C' if glow > 0.6 else 'c')
        if glow > 0.3:
            canvas.set(top_x, top_y - 1, 'c' if glow < 0.8 else 'C')


# --------------------------------------------------------------------------------------
# Assembly
# --------------------------------------------------------------------------------------
Overlay = Callable[[Canvas], None]


def draw_owl(
    direction: str,
    pose: Pose | None = None,
    *,
    before_outline: Overlay | None = None,
    after_outline: Overlay | None = None,
) -> Canvas:
    pose = pose or Pose()
    yaw = YAW[direction]
    cosine = math.cos(math.radians(yaw))
    canvas = Canvas()
    body_x = BODY_CENTER[0] + pose.body_dx
    body_y = BODY_CENTER[1] + pose.body_dy
    head_x = HEAD_CENTER[0] + pose.body_dx + pose.head_dx
    head_y = HEAD_CENTER[1] + pose.body_dy + pose.head_dy
    draw_shadow(canvas, pose, center_x=body_x)
    if pose.feet:
        draw_legs(canvas, yaw, pose, center_x=body_x, center_y=body_y)
    else:
        draw_legs(
            canvas,
            yaw,
            pose.model_copy(update={'left_foot_lift': 6, 'right_foot_lift': 6}),
            center_x=body_x,
            center_y=body_y,
        )
    back_view = cosine < -0.1
    if not back_view:
        draw_tail(canvas, yaw, pose, center_x=body_x, center_y=body_y)
    draw_wings(canvas, yaw, pose, center_x=body_x, center_y=body_y, phase='behind')
    draw_body(canvas, yaw, pose, center_x=body_x, center_y=body_y)
    if back_view:
        draw_tail(canvas, yaw, pose, center_x=body_x, center_y=body_y)
    draw_head(canvas, yaw, pose, center_x=head_x, center_y=head_y)
    draw_crystals(canvas, yaw, pose, center_x=head_x, center_y=head_y)
    draw_wings(canvas, yaw, pose, center_x=body_x, center_y=body_y, phase='front')
    if before_outline is not None:
        before_outline(canvas)
    canvas.outline()
    if after_outline is not None:
        after_outline(canvas)
    return canvas


def owl_rows(direction: str, pose: Pose | None = None, **overlays: Overlay) -> list[str]:
    return draw_owl(direction, pose, **overlays).rows()


# --------------------------------------------------------------------------------------
# Emote props (stamped by the emote modules; '.' is transparent)
# --------------------------------------------------------------------------------------
SPARKLE_BIG = ['..m..', '..L..', 'mLCLm', '..L..', '..m..']
SPARKLE_SMALL = ['.L.', 'LCL', '.L.']
SPARKLE_DOT = ['m']
HEART_BIG = ['.ss.ss.', 'sRRsrrs', 'sRrrrrs', '.srrrs.', '..srs..', '...s...']
HEART_SMALL = ['.s.s.', 'sRrrs', '.srs.', '..s..']
HEART_TINY = ['s.s', 'srs', '.s.']
TEAR = ['.n.', 'nNn', '.n.']
TEAR_SMALL = ['n', 'N']
QUESTION = ['.bbb.', 'b...B', '...bB', '..bB.', '..b..', '.....', '..b..']
QUESTION_SMALL = ['bbb', 'B.b', '.bB', '...', '.b.']
EXCLAIM = ['cC', 'cC', 'cC', '..', 'cC']
ZEE_BIG = ['cccc', '..cC', '.cC.', 'cccc']
ZEE_SMALL = ['ccc', '.c.', 'ccc']
ANGER = ['aa.aa', 'a...a', '.....', 'a...a', 'aa.aa']
ANGER_SMALL = ['a.a', '...', 'a.a']
BULB = ['..fff..', '.fFfff.', 'fFfffff', 'fFfffff', '.fffff.', '..fff..', '..WwW..', '...w...']
BULB_FLASH = [
    '..FFF..',
    '.FFFFF.',
    'FFFFFFF',
    'FFFFFFF',
    '.FFFFF.',
    '..FFF..',
    '..WwW..',
    '...w...',
]


def stamp(rows: list[str], x: int, y: int) -> Overlay:
    """An overlay that stamps a bitmap with its top-left corner at (x, y)."""

    def draw(canvas: Canvas) -> None:
        canvas.bitmap(rows, x, y)

    return draw


def combine(*overlays: Overlay) -> Overlay:
    def draw(canvas: Canvas) -> None:
        for overlay in overlays:
            overlay(canvas)

    return draw
