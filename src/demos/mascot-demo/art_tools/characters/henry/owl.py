"""Henry: palette and drawing API for the 32x32 glyph-grid owl.

Design: a slender, upright long-eared owl butler. Tweed-brown feathers with a cream, streaked
belly, tawny facial disc, amber eyes, a brass monocle on a chain over one eye, a small burgundy
bow tie with a Lucid-cyan knot, and two very tall ear tufts that are springy copper coils.

Everything is a function of a yaw angle. Body and head are shaded ellipsoids lit from the upper
left; every marking (belly, folded wings, facial disc, eyes, collar, scapular V) is placed on the
sphere by angle, so the eight directions come from one code path and cannot drift apart. The
geometry helpers follow the sibling owls' owl.py (same sheet format, same pose idea); the
drawing, palette and parts are Henry's own.

Conventions: x grows right, y grows down, a frame is a list of 32 strings of 32 glyphs.
Left and right in Pose names are screen sides when facing the viewer (side -1 is screen left).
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

# glyph: (red, green, blue, alpha)
PALETTE: dict[str, tuple[int, int, int, int]] = {
    '@': (255, 0, 255, 255),  # transparency key
    'o': (22, 12, 8, 255),  # outline
    # tweed brown feather ramp, dark to light
    '1': (40, 24, 15, 255),
    '2': (66, 40, 24, 255),
    '3': (98, 62, 36, 255),
    '4': (132, 88, 52, 255),
    '5': (166, 120, 76, 255),
    # facial disc, dark to light (tawny)
    '7': (178, 130, 86, 255),
    '8': (208, 162, 110, 255),
    '9': (232, 198, 148, 255),
    # cream belly ramp, dark to light
    'a': (176, 146, 106, 255),
    'b': (212, 186, 144, 255),
    'e': (236, 218, 180, 255),
    'f': (252, 242, 214, 255),
    # folded and spread wing ramp (warm tan), dark to light
    'k': (74, 44, 26, 255),
    'K': (122, 78, 42, 255),
    'n': (174, 120, 62, 255),
    'N': (214, 160, 92, 255),
    # copper coil (ear tufts), dark to light
    'y': (104, 46, 22, 255),
    'Y': (168, 82, 36, 255),
    'Z': (220, 126, 58, 255),
    'W': (255, 184, 110, 255),
    # brass (monocle, chain)
    'h': (116, 80, 18, 255),
    'H': (204, 158, 52, 255),
    'i': (255, 240, 150, 255),
    # Lucid cyan
    'c': (79, 227, 255, 255),
    'C': (214, 252, 255, 255),
    'd': (24, 110, 140, 255),
    # eyes: amber iris, bright iris, pupil, glint
    'O': (206, 84, 10, 255),
    'P': (246, 142, 24, 255),
    'S': (14, 8, 8, 255),
    'G': (255, 250, 238, 255),
    # bow tie
    'r': (104, 20, 38, 255),
    'R': (164, 38, 58, 255),
    # beak and feet
    'B': (228, 208, 164, 255),
    't': (134, 112, 82, 255),
    'F': (214, 164, 88, 255),
    'T': (150, 104, 52, 255),
    # ground shadow
    'z': (0, 0, 0, 96),
    'x': (0, 0, 0, 48),
    # emote props
    'L': (255, 104, 148, 255),  # heart pink
    'm': (190, 36, 96, 255),  # heart shade
    'M': (255, 184, 206, 255),  # heart highlight
    'p': (150, 214, 255, 255),  # tear light
    'q': (64, 140, 214, 255),  # tear shade
    'v': (255, 236, 110, 255),  # sparkle / bulb yellow
    'V': (255, 190, 40, 255),  # bulb shade
    'w': (255, 255, 255, 255),  # white
    'j': (170, 130, 230, 255),  # confusion violet
    'J': (104, 66, 190, 255),  # confusion violet shade
    'u': (236, 56, 44, 255),  # anger red
    'U': (150, 22, 22, 255),  # anger shade
    'g': (190, 200, 214, 255),  # steam / z gray-blue
    'l': (226, 140, 130, 255),  # blush
}

SOFT_GLYPHS = frozenset('zx')
FEATHER = '12345'
DISC = '789'
BELLY = 'abef'
WING = 'kKnN'
COPPER = 'yYZW'

BODY_CENTER = (16.0, 20.8)
BODY_RADII = (4.6, 7.0)
HEAD_CENTER = (16.0, 11.6)
HEAD_RADII = (5.8, 5.0)
EYE_AZIMUTH = 32.0  # degrees either side of the head's facing direction
EYE_ELEVATION = 6.0
EYE_HALF_WIDTH = 19.0
EYE_HALF_HEIGHT = 28.0
TUFT_BASE_OFFSET = (2.9, -3.4)  # sideways, up from the head center (pixels)
TUFT_LENGTH = 7.0


class Canvas:
    """A 32x32 grid of glyphs. Out-of-range writes are ignored."""

    def __init__(self) -> None:
        self.grid = [[KEY] * SIZE for _ in range(SIZE)]
        self.tips: list[tuple[float, float, int]] = []  # coil tips (x, y, side)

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
# Geometry helpers (same camera model as the sibling owls)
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
    return (x, y * math.cos(PITCH) - z * math.sin(PITCH), y * math.sin(PITCH) + z * math.cos(PITCH))


def view_to_world(x: float, y: float, z: float) -> Vector:
    return (
        x,
        y * math.cos(PITCH) + z * math.sin(PITCH),
        -y * math.sin(PITCH) + z * math.cos(PITCH),
    )


def dot(first: Vector, second: Vector) -> float:
    return sum(a * b for a, b in zip(first, second, strict=True))


def shade(ramp: str, normal_view: Vector, *, shift: int = 0) -> str:
    lambert = max(0.0, dot(normal_view, LIGHT))
    index = min(len(ramp) - 1, max(0, int((0.08 + 0.8 * lambert) * len(ramp)) + shift))
    return ramp[index]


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


def project(
    point: Vector, center_x: float, center_y: float, radius_x: float, radius_y: float
) -> tuple[float, float, float]:
    view_x, view_y, view_z = world_to_view(*point)
    return center_x + view_x * radius_x, center_y - view_y * radius_y, view_z


def angle_difference(first: float, second: float) -> float:
    return (first - second + 180.0) % 360.0 - 180.0


def angles_of(normal_view: Vector) -> tuple[float, float]:
    """World azimuth and elevation (degrees) of a view-space normal."""
    world = view_to_world(*normal_view)
    return (
        math.degrees(math.atan2(world[0], world[2])),
        math.degrees(math.asin(max(-1.0, min(1.0, world[1])))),
    )


def tweed_shift(x: int, y: int) -> int:
    """Herringbone tweed: dark diagonal flecks and the occasional light one."""
    if (x + y) % 4 == 0:
        return -1
    if (x - y) % 4 == 0 and (x + y // 2) % 2 == 0:
        return 1
    return 0


class Pose(BaseModel):
    """Everything a frame may vary. All defaults give the neutral standing owl."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    body_dx: int = 0
    body_dy: int = 0
    breath: float = 0.0  # 0..1, fattens the body slightly
    head_dx: int = 0
    head_dy: int = 0
    head_turn: float = 0.0  # degrees the head turns away from the body yaw
    bow: float = 0.0  # 0..1, the polite bow: head dips toward the bow tie
    # eyes: 'open', 'arc_up' (happy ^), 'arc_down' (closed, content), 'heart', 'wide', 'dot'
    eye_left: str = 'open'
    eye_right: str = 'open'
    eye_lid: float = 0.0  # 0 open .. 1 shut
    eye_tilt: float = 0.0  # lid slope: + angry (lower toward the nose), - sad
    look_x: float = 0.0  # pupil offset, -0.5..0.5 of the eye
    look_y: float = 0.0
    brow_left: float = 0.0  # -1..1 raise
    brow_right: float = 0.0
    brow_tilt: float = 0.0  # + angry, - sad
    blush: bool = False
    beak_open: int = 0
    monocle: bool = True
    monocle_dx: int = 0  # detached offsets (a monocle that pops out)
    monocle_dy: int = 0
    monocle_glint: float = -1.0  # -1 resting glint, else 0..1 travels around the ring
    wings: str = 'folded'  # 'folded' or 'spread'
    wing_angle: float = 20.0
    wing_span: float = 10.0
    wing_chord: float = 7.0
    wing_sweep: float = -1.5
    left_foot_lift: int = 0
    right_foot_lift: int = 0
    left_foot_step: float = 0.0
    right_foot_step: float = 0.0
    feet: bool = True
    shadow: float = 1.0
    shadow_dx: int = 0
    tuft_length_left: float = TUFT_LENGTH
    tuft_length_right: float = TUFT_LENGTH
    tuft_angle_left: float = 0.0  # degrees added to the outward lean (+ leans right on screen)
    tuft_angle_right: float = 0.0
    tuft_curl_left: float = 0.0  # degrees of bend per pixel (+ bends right)
    tuft_curl_right: float = 0.0
    tuft_sweep: float = 0.0  # degrees swept back (flight)
    coil_phase: float = 0.0  # 0..1 is one full turn of the helix
    tuft_spark: float = -1.0  # -1 none, else 0..1 position of a cyan spark along both coils
    tail_swing: float = 0.0  # pixels sideways at the tail tip
    tail_lift: float = 0.0


# --------------------------------------------------------------------------------------
# Parts
# --------------------------------------------------------------------------------------
def draw_shadow(canvas: Canvas, *, center_x: float, scale: float = 1.0) -> None:
    if scale <= 0.05:
        return
    for x, y, normal in ellipsoid_pixels(center_x, 30.9, 6.6 * scale, 1.7 * scale):
        canvas.set(x, y, 'z' if normal[2] > 0.55 else 'x', only_empty=True)


def draw_feet(
    canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, bottom: int, away: bool
) -> None:
    """Two feathered tan feet. Draw before the body (front) or after the tail (back)."""
    facing = direction_vector(yaw, 0)
    lateral = (math.cos(math.radians(yaw)), 0.0, -math.sin(math.radians(yaw)))
    spread = 3.0 if away else 2.4
    for side, lift, step in (
        (-1, pose.left_foot_lift, pose.left_foot_step),
        (1, pose.right_foot_lift, pose.right_foot_step),
    ):
        foot_x = center_x + lateral[0] * spread * side + facing[0] * step
        foot_y = (
            bottom
            - lift
            + (lateral[2] * 0.9 * side + facing[2] * step * 0.5) * math.sin(PITCH) * 2.0
        )
        base_x, base_y = round(foot_x), round(foot_y)
        canvas.set(base_x - 1, base_y, 'F')
        canvas.set(base_x, base_y, 'F')
        canvas.set(base_x + 1, base_y, 'F')
        toe = round(facing[0] * 1.6)
        canvas.set(base_x + toe, base_y + 1, 'T')
        if abs(facing[0]) < 0.5:
            canvas.set(base_x - 1, base_y + 1, 'T')
            canvas.set(base_x + 1, base_y + 1, 'T')
        else:
            canvas.set(base_x, base_y + 1, 'T')


def draw_tail(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """A squared, barred tail trailing away from the facing direction (long enough to read from behind)."""
    facing = direction_vector(yaw, 0)
    lateral = (math.cos(math.radians(yaw)), 0.0, -math.sin(math.radians(yaw)))
    length = 7.0
    half_width = 2.4
    base = (-facing[0] * 2.0, -4.2, -facing[2] * 2.0)  # world offset from the body center, y up
    steps_along = 30
    steps_across = 9
    for along_index in range(steps_along + 1):
        along = along_index / steps_along
        droop = along * 3.0 - pose.tail_lift * along
        swing = pose.tail_swing * along * along
        width = half_width * (0.75 + 0.25 * along)
        for across_index in range(steps_across + 1):
            across = (across_index / steps_across * 2.0 - 1.0) * width + swing
            world = (
                base[0] - facing[0] * length * along * 0.8 + lateral[0] * across,
                base[1] - droop,
                base[2] - facing[2] * length * along * 0.8 + lateral[2] * across,
            )
            view_x, view_y, _ = world_to_view(*world)
            pixel_x = round(center_x + view_x - 0.5)
            pixel_y = round(center_y - view_y - 0.5)
            if 0.28 < along < 0.42 or 0.58 < along < 0.72:
                glyph = 'b' if across < 0 else 'a'  # cream bars
            elif along > 0.93:
                glyph = 'e'  # pale tip
            else:
                glyph = '3' if across < 0 else '2'
            canvas.set(pixel_x, pixel_y, glyph)


def draw_body(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """Torso: streaked cream belly, tan folded wings with a dark seam, brown shoulders with a scapular V."""
    radius_x = BODY_RADII[0] + 0.3 * pose.breath
    radius_y = BODY_RADII[1] + 0.2 * pose.breath
    spread = pose.wings == 'spread'
    origin_x = round(center_x)
    for x, y, normal in ellipsoid_pixels(center_x, center_y, radius_x, radius_y):
        azimuth, elevation = angles_of(normal)
        relative = angle_difference(azimuth, yaw)
        distance = abs(relative)
        texture = tweed_shift(x, y)
        if distance < 50.0 and elevation > -78.0:
            glyph = shade(BELLY, normal)
            streak = elevation < 38.0 and (x - origin_x) % 3 == 0 and (y + x % 2) % 3 != 0
            if streak:
                glyph = '4' if shade(BELLY, normal) in 'ef' else '3'
        elif not spread and distance < 176.0 and elevation < 47.0:
            glyph = shade(WING, normal, shift=texture)
            if distance < 57.0:
                glyph = '2'  # the wing's edge seam
            elif distance > 168.0 and elevation < 30.0:
                glyph = '2'  # the seam where the folded wings meet at the back
            elif elevation < -40.0:
                glyph = 'k' if (x + y) % 2 else 'K'
                if elevation < -60.0 and (x + y) % 2 == 0:
                    glyph = 'e'  # cream feather tips
        else:
            glyph = shade(FEATHER, normal, shift=texture)
            if distance > 95.0 and 47.0 <= elevation < 54.0:
                glyph = 'b'  # the cream scapular band seen from behind
        canvas.set(x, y, glyph)
    # a pointed hem of feathers along the bottom edge
    bottom = round(center_y + radius_y) - 1
    for column in range(round(center_x - radius_x) + 1, round(center_x + radius_x)):
        if (column - origin_x) % 2 == 0 and canvas.get(column, bottom + 1) == KEY:
            canvas.set(column, bottom + 1, '2')


def draw_bow_tie(canvas: Canvas, yaw: float, *, center_x: float, center_y: float) -> None:
    facing = direction_vector(yaw, 0)
    visible = facing[2]
    if visible < 0.18:
        return
    knot_x = round(center_x + facing[0] * 4.3 - 0.5)
    knot_y = round(center_y - 4.2)
    wing_reach = max(1, round(2.0 * visible))
    for side in (-1, 1):
        for step in range(1, wing_reach + 1):
            column = knot_x + side * step
            canvas.set(column, knot_y, 'R' if side < 0 else 'r')
            if step == wing_reach:
                canvas.set(column, knot_y - 1, 'R' if side < 0 else 'r')
                canvas.set(column, knot_y + 1, 'r')
    canvas.set(knot_x, knot_y, 'c')


def _tuft_geometry(yaw: float, side: int) -> tuple[float, float, float]:
    """Screen x offset of the tuft base, depth (positive = toward the viewer), outward lean factor."""
    radians = math.radians(yaw)
    lateral_x = math.cos(radians) * side
    lateral_z = -math.sin(radians) * side
    forward_x = math.sin(radians)
    offset = TUFT_BASE_OFFSET[0] * lateral_x + 1.0 * forward_x
    # in profile both tufts would overlap: stagger them so two coils show
    stagger = 1.4 * abs(math.sin(radians))
    offset += (
        -stagger * math.copysign(1.0, math.sin(radians) or 1.0) * (1.0 if lateral_z < 0 else -0.5)
    )
    return offset, lateral_z, lateral_x


def draw_coil(
    canvas: Canvas,
    *,
    base_x: float,
    base_y: float,
    length: float,
    angle: float,
    curl: float,
    phase: float,
    dark: bool,
    spark: float,
    side: int,
) -> None:
    """A copper helix seen from the side: front strands light, back strands dark, a bright tip."""
    x, y = base_x, base_y
    theta = math.radians(angle)
    steps = max(1, int(length / 0.6))
    last = (round(x), round(y))
    for index in range(steps + 1):
        arc = index * 0.6
        theta += math.radians(curl) * 0.6
        x += math.sin(theta) * 0.6
        y -= math.cos(theta) * 0.6
        helix = 2.0 * math.pi * (arc / 3.0 + phase)
        offset = 0.7 * math.sin(helix)
        pixel_x = x + math.cos(theta) * offset
        pixel_y = y + math.sin(theta) * offset
        front = math.cos(helix)
        level = 2 if front > 0.3 else (1 if front > -0.35 else 0)
        if dark:
            level = max(0, level - 1)
        glyph = COPPER[level]
        if index >= steps - 1:
            glyph = 'W' if not dark else 'Z'
        cell = (round(pixel_x), round(pixel_y))
        canvas.set(*cell, glyph)
        canvas.set(
            round(pixel_x + math.cos(theta)),
            round(pixel_y + math.sin(theta)),
            glyph if level else 'y',
        )
        last = cell
        if 0.0 <= spark <= 1.0 and abs(index / steps - spark) < 0.5 / steps:
            canvas.set(*cell, 'C')
            canvas.set(round(pixel_x + math.cos(theta)), round(pixel_y + math.sin(theta)), 'c')
    canvas.tips.append((last[0], last[1], side))


def draw_tufts(canvas: Canvas, yaw: float, pose: Pose, *, head_x: float, head_y: float) -> None:
    """The two coil tufts. Draw before the head so the head hides their roots."""
    order = []
    for side in (-1, 1):
        offset, depth, lateral_x = _tuft_geometry(yaw, side)
        order.append((depth, side, offset, lateral_x))
    order.sort(key=lambda item: item[0])
    radians = math.radians(yaw)
    for depth, side, offset, lateral_x in order:
        length = pose.tuft_length_left if side < 0 else pose.tuft_length_right
        delta = pose.tuft_angle_left if side < 0 else pose.tuft_angle_right
        curl = pose.tuft_curl_left if side < 0 else pose.tuft_curl_right
        angle = 9.0 * side * math.cos(radians) + delta + pose.tuft_sweep * -math.sin(radians)
        if abs(math.sin(radians)) > 0.7:
            angle += 4.0 * (1 if depth < 0 else -1) * -math.copysign(1.0, math.sin(radians))
        phase = pose.coil_phase + (0.3 if side > 0 else 0.0)
        draw_coil(
            canvas,
            base_x=head_x + offset - 0.5,
            base_y=head_y + TUFT_BASE_OFFSET[1] + (0.6 if depth < -0.3 else 0.0),
            length=length,
            angle=angle,
            curl=curl,
            phase=phase,
            dark=depth < -0.3,
            spark=pose.tuft_spark,
            side=side,
        )


# eye pixel shapes ----------------------------------------------------------------------
def _heart_hit(u: float, v: float) -> bool:
    x = u * 1.15
    y = v * 1.1 + 0.15
    return (x * x + y * y - 1.0) ** 3 - x * x * y**3 <= 0.0


def eye_glyph(u: float, v: float, side: int, style: str, pose: Pose) -> str | None:
    """Glyph for a point (u, v in -1..1 across the eye), or None if outside the eye."""
    toward_nose = -u * side
    if style == 'arc_up':
        curve = 0.45 - 0.9 * abs(u)
        return '1' if abs(u) < 1.05 and abs(v - curve) < 0.36 else None
    if style == 'arc_down':
        curve = -0.1 + 0.25 * u * u
        return '1' if abs(u) < 1.05 and abs(v - curve) < 0.3 else None
    if style == 'heart':
        if _heart_hit(u, v):
            return 'M' if (u < -0.15 and v > 0.1) else 'L'
        return None
    squared = u * u + v * v
    if style == 'dot':
        return 'S' if squared < 0.2 else None
    scale = 1.25 if style == 'wide' else 1.0
    if squared > scale * scale:
        return None
    cut = 1.0 - 2.0 * pose.eye_lid - pose.eye_tilt * toward_nose * 0.75
    if v > cut:
        return '7'  # eyelid
    pupil_u = u - pose.look_x * 1.4
    pupil_v = v - pose.look_y * 1.4
    if style == 'wide':
        if squared > 0.55:
            return 'f'
        return 'S' if pupil_u * pupil_u + pupil_v * pupil_v < 0.1 else 'P'
    if pupil_u * pupil_u * 1.2 + pupil_v * pupil_v < 0.22:
        return 'S'
    return 'O' if v > 0.2 else 'P'


def draw_head(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    head_yaw = yaw + pose.head_turn
    origin_x = round(center_x)
    for x, y, normal in ellipsoid_pixels(center_x, center_y, HEAD_RADII[0], HEAD_RADII[1]):
        azimuth, elevation = angles_of(normal)
        relative = angle_difference(azimuth, head_yaw)
        distance = abs(relative)
        glyph = shade(FEATHER, normal, shift=tweed_shift(x - origin_x, y))
        if elevation > 30.0 and (x - origin_x) % 3 == 0 and (y % 3) != 1:
            glyph = '2'  # streaked crown
        front = distance < 80.0
        if distance > 105.0 and -17.0 < elevation < -9.0:
            glyph = 'b'  # cream nape collar
        elif distance > 105.0 and -24.0 < elevation <= -17.0:
            glyph = '2'
        if front:
            disc = (relative / 70.0) ** 2 + ((elevation - 4.0) / 62.0) ** 2
            if disc < 1.0:
                glyph = shade(DISC, normal)
                if disc > 0.8:
                    glyph = '2'  # dark rim of the disc
                elif abs(relative) < 9.0 and -2.0 < elevation < 34.0:
                    glyph = 'e' if shade(DISC, normal) != '7' else 'b'  # pale V between the eyes
            for side in (-1, 1):
                patch_u = (relative - side * EYE_AZIMUTH) / EYE_HALF_WIDTH
                patch_v = (elevation - EYE_ELEVATION) / EYE_HALF_HEIGHT
                patch_style = pose.eye_left if side < 0 else pose.eye_right
                if (
                    patch_u * patch_u + patch_v * patch_v < 1.5
                    and disc < 1.0
                    and not patch_style.startswith('arc')
                ):
                    glyph = '2'  # dark patch around each eye
            for side in (-1, 1):
                eye_u = (relative - side * EYE_AZIMUTH) / EYE_HALF_WIDTH
                eye_v = (elevation - EYE_ELEVATION) / EYE_HALF_HEIGHT
                style = pose.eye_left if side < 0 else pose.eye_right
                result = (
                    eye_glyph(eye_u, eye_v, side, style, pose)
                    if abs(eye_u) < 1.3 and abs(eye_v) < 1.3
                    else None
                )
                if result is not None:
                    glyph = result
                brow_raise = pose.brow_left if side < 0 else pose.brow_right
                toward_nose = -eye_u * side
                brow_v = 1.45 + brow_raise * 0.65 - pose.brow_tilt * toward_nose * 0.6
                if abs(eye_u) < 1.25 and abs(eye_v - brow_v) < 0.3 and disc < 1.15:
                    glyph = '1'
            if (
                pose.blush
                and abs(abs(relative) - 50.0) < 12.0
                and -22.0 < elevation < -8.0
                and disc < 1.0
            ):
                glyph = 'l'
        canvas.set(x, y, glyph)
    draw_beak(canvas, head_yaw, pose, center_x=center_x, center_y=center_y)


def draw_beak(
    canvas: Canvas, head_yaw: float, pose: Pose, *, center_x: float, center_y: float
) -> None:
    point = direction_vector(head_yaw, -10.0)
    screen_x, screen_y, depth = project(
        point, center_x, center_y, HEAD_RADII[0] * 1.1, HEAD_RADII[1] * 1.1
    )
    if math.cos(math.radians(head_yaw)) < -0.2:
        return
    beak_x, beak_y = round(screen_x - 0.5), round(screen_y - 0.5)
    sideways = math.sin(math.radians(head_yaw))
    if abs(sideways) > 0.6:
        direction = 1 if sideways > 0 else -1
        canvas.set(beak_x, beak_y, 'B')
        canvas.set(beak_x + direction, beak_y, 'B')
        canvas.set(beak_x + direction, beak_y + 1, 't')
        canvas.set(beak_x, beak_y + 1, 'B' if pose.beak_open == 0 else 'S')
        if pose.beak_open:
            canvas.set(beak_x + direction, beak_y + 2, 't')
        return
    shift = 1 if sideways > 0.2 else 0
    canvas.set(beak_x, beak_y, 'B')
    canvas.set(beak_x + 1, beak_y, 'B')
    if pose.beak_open:
        canvas.set(beak_x + shift, beak_y + 1, 'S')
        canvas.set(beak_x + 1 - (1 - shift if shift else 0), beak_y + 1, 'S')
        canvas.set(beak_x + shift, beak_y + 2, 't')
        canvas.set(beak_x + 1, beak_y + 2, 't')
    else:
        canvas.set(beak_x + (0 if sideways <= 0.2 else 1), beak_y + 1, 't')


def monocle_side(direction: str) -> int:
    """The eye that wears the monocle: screen right facing the viewer, else the near eye."""
    return -1 if direction in ('se', 'e') else 1


def draw_monocle(
    canvas: Canvas, direction: str, yaw: float, pose: Pose, *, center_x: float, center_y: float
) -> None:
    if not pose.monocle:
        return
    head_yaw = yaw + pose.head_turn
    side = monocle_side(direction)
    point = direction_vector(head_yaw + side * EYE_AZIMUTH, EYE_ELEVATION)
    screen_x, screen_y, depth = project(point, center_x, center_y, HEAD_RADII[0], HEAD_RADII[1])
    if depth < 0.25:
        return
    eye_x = screen_x + pose.monocle_dx
    eye_y = screen_y + pose.monocle_dy
    squeeze = max(0.6, depth)
    inner, outer = 1.9, 2.9
    glint_angle = (-0.75 if pose.monocle_glint < 0 else pose.monocle_glint * 2.0 - 1.0) * math.pi
    ring_cells = []
    for dy in range(-4, 5):
        for dx in range(-4, 5):
            sample_x = (dx + 0.5 - (eye_x % 1.0 - 0.5 if False else 0.0)) / squeeze
            distance = math.hypot(sample_x, dy + 0.0)
            if inner <= distance <= outer:
                ring_cells.append((round(eye_x - 0.5) + dx, round(eye_y - 0.5) + dy, dx, dy))
    for pixel_x, pixel_y, dx, dy in ring_cells:
        glyph = 'H'
        if dx + dy < -2:
            glyph = 'i'
        elif dx + dy > 2:
            glyph = 'h'
        canvas.set(pixel_x, pixel_y, glyph)
    # the cyan lens glint rides the ring
    best = min(
        ring_cells,
        key=lambda cell: abs(
            angle_difference(
                math.degrees(math.atan2(cell[3], cell[2])), math.degrees(glint_angle) - 90.0
            )
        ),
        default=None,
    )
    if best is not None:
        canvas.set(best[0], best[1], 'C')
        inward_x = best[0] - (1 if best[2] > 0 else -1 if best[2] < 0 else 0)
        canvas.set(inward_x, best[1], 'c') if canvas.get(inward_x, best[1]) in 'HihS' else None
    # chain: dotted brass swinging down the cheek toward the shoulder
    if depth > 0.45:
        start_x = round(eye_x - 0.5) + (2 if side > 0 else -2)
        start_y = round(eye_y - 0.5) + 3
        for step in range(6):
            if step % 2 == 0:
                canvas.set(start_x + round(step * 0.35 * side), start_y + step, 'H')


# wings -----------------------------------------------------------------------------------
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
    feathers = 5
    for span_index in range(span_steps + 1):
        u = span_index / span_steps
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
            view_y -= v * chord * 0.62
            pixel_x, pixel_y = round(center_x + view_x - 0.5), round(center_y - view_y - 0.5)
            glyph = _wing_glyph(u, v, edge, near=True)
            canvas.set(pixel_x, pixel_y, glyph)


def _wing_glyph(u: float, v: float, edge: float, *, near: bool) -> str:
    if v < 0.12:
        glyph = 'N'
    elif v < 0.45:
        glyph = 'n'
    elif v < 0.78:
        glyph = 'K'
    else:
        glyph = 'k'
    if 0.50 < v < 0.62 and u > 0.25:
        glyph = 'k'  # a dark bar across the flight feathers
    if v > edge - 0.12 and v > 0.5:
        glyph = 'e' if near else 'a'  # cream feather tips
    return glyph


def _side_wing(
    canvas: Canvas, yaw: float, pose: Pose, side: int, *, center_x: float, center_y: float
) -> None:
    """A wing seen from the side: it pivots at the shoulder in the screen plane, like a lever."""
    sine = math.sin(math.radians(yaw))
    back = -1.0 if sine > 0 else 1.0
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
            glyph = _wing_glyph(u, v, edge, near=near)
            if not near and glyph in 'Nn':
                glyph = 'K'
            canvas.set(round(x - 0.5), round(y - 0.5), glyph)


def _wing(
    canvas: Canvas, yaw: float, pose: Pose, side: int, *, center_x: float, center_y: float
) -> None:
    if abs(math.sin(math.radians(yaw))) > 0.5:
        _side_wing(canvas, yaw, pose, side, center_x=center_x, center_y=center_y)
    else:
        _spread_wing(canvas, yaw, pose, side, center_x=center_x, center_y=center_y)


def draw_wings(
    canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float, front: bool
) -> None:
    if pose.wings != 'spread':
        return
    radians = math.radians(yaw)
    for side in (-1, 1):
        depth = -math.sin(radians) * side
        if (depth > 0.3) == front:
            _wing(canvas, yaw, pose, side, center_x=center_x, center_y=center_y)


# --------------------------------------------------------------------------------------
# Whole owl
# --------------------------------------------------------------------------------------
def draw_owl(direction: str, pose: Pose | None = None, *, finalize: bool = True) -> Canvas:
    """Draw the whole owl facing `direction`. finalize=False skips outline and shadow so a
    module can add props first; then call finalize_canvas(canvas, pose).
    """
    pose = pose or Pose()
    yaw = YAW[direction]
    canvas = Canvas()
    body_x = BODY_CENTER[0] + pose.body_dx
    body_y = BODY_CENTER[1] + pose.body_dy + 0.5 * pose.bow
    head_x = HEAD_CENTER[0] + pose.body_dx + pose.head_dx
    head_y = HEAD_CENTER[1] + pose.body_dy + pose.head_dy + 3.0 * pose.bow
    away = math.cos(math.radians(yaw)) < -0.2
    bottom = round(body_y + BODY_RADII[1]) - 1
    draw_wings(canvas, yaw, pose, center_x=body_x, center_y=body_y, front=False)
    if not away:
        draw_tail(canvas, yaw, pose, center_x=body_x, center_y=body_y)
        if pose.feet:
            draw_feet(canvas, yaw, pose, center_x=body_x, bottom=bottom, away=False)
    draw_body(canvas, yaw, pose, center_x=body_x, center_y=body_y)
    if away:
        draw_tail(canvas, yaw, pose, center_x=body_x, center_y=body_y)
        if pose.feet:
            draw_feet(canvas, yaw, pose, center_x=body_x, bottom=bottom, away=True)
    draw_bow_tie(canvas, yaw, center_x=body_x, center_y=body_y)
    draw_tufts(canvas, yaw, pose, head_x=head_x, head_y=head_y)
    draw_head(canvas, yaw, pose, center_x=head_x, center_y=head_y)
    draw_monocle(canvas, direction, yaw, pose, center_x=head_x, center_y=head_y)
    draw_wings(canvas, yaw, pose, center_x=body_x, center_y=body_y, front=True)
    if finalize:
        finalize_canvas(canvas, pose)
    return canvas


def finalize_canvas(canvas: Canvas, pose: Pose | None = None) -> None:
    pose = pose or Pose()
    canvas.outline()
    draw_shadow(canvas, center_x=16.0 + pose.shadow_dx, scale=pose.shadow)


def owl_rows(direction: str, pose: Pose | None = None) -> list[str]:
    return draw_owl(direction, pose).rows()
