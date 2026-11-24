"""Fuse: palette and drawing API for the 32x32 glyph-grid owl.

Design: a tiny eastern screech owl built around a glass fuse. A big rusty head with a cream
facial disc, big amber eyes and two short ear tufts sits on a clear glass tube. A fine wire runs
down the tube, and it glows orange and then red as Fuse's temper rises. A silver collar joins
the head to the tube and a silver cap closes the base. The back half of the tube is covered in
rusty streaked feathers (with one narrow glass slit that keeps the wire visible from behind),
stub wings sit on the sides and a short barred tail pokes out under the base cap.

Everything is a function of a yaw angle. The head is a shaded ellipsoid and the tube a shaded
cylinder, both lit from the upper left. Every part (eyes, beak, tufts, wings, saddle, LED) is
placed by angle, so the eight directions come from one code path and cannot drift apart. The
pose model and the wing code follow Hertz's owl.py (same sheet format); the drawing is Fuse's own.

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

# glyph: (red, green, blue, alpha). Rust feathers, clear glass, silver, a heat-colored wire.
PALETTE: dict[str, tuple[int, int, int, int]] = {
    '@': (255, 0, 255, 255),  # transparency key
    'o': (34, 22, 30, 255),  # outline
    # rust feather ramp, dark to light
    '1': (58, 32, 26, 255),
    '2': (98, 54, 36, 255),
    '3': (142, 80, 46, 255),
    '4': (186, 114, 62, 255),
    '5': (226, 158, 94, 255),
    # cream facial disc, dark to lit
    '7': (170, 126, 96, 255),
    '8': (216, 178, 138, 255),
    '9': (244, 220, 184, 255),
    # clear glass ramp, dark to light
    'a': (84, 122, 156, 255),
    'b': (132, 176, 206, 255),
    'e': (184, 220, 238, 255),
    'f': (226, 244, 252, 255),
    # wing ramp (cool gray-brown, so wings separate from the rust head)
    'k': (72, 58, 66, 255),
    'K': (110, 88, 84, 255),
    'n': (152, 124, 100, 255),
    'N': (198, 168, 130, 255),
    # glass highlights
    'G': (255, 255, 255, 255),  # specular
    'h': (56, 92, 128, 255),  # glass edge (thick glass at the rim)
    'g': (190, 232, 255, 255),  # pale blue (tears)
    # silver caps
    'y': (176, 184, 198, 255),
    'Y': (92, 100, 120, 255),
    'Z': (236, 240, 248, 255),
    # the wire, cold to white-hot, and the glass tint it casts
    'S': (176, 150, 130, 255),  # cold wire (dull copper-silver)
    'R': (255, 160, 48, 255),  # orange
    'O': (255, 112, 24, 255),  # deep orange
    'u': (255, 56, 36, 255),  # red
    'U': (160, 24, 20, 255),  # dark red
    'P': (255, 206, 96, 255),  # bright yellow-orange
    'Q': (255, 248, 214, 255),  # white-hot
    'j': (244, 214, 176, 255),  # glass tinted warm
    'J': (255, 168, 130, 255),  # glass tinted hot
    'H': (255, 130, 40, 60),  # halo near
    'I': (255, 130, 40, 28),  # halo far
    # eyes
    'E': (255, 198, 42, 255),  # amber iris
    'F': (216, 142, 22, 255),  # iris edge
    'D': (26, 16, 30, 255),  # pupil
    # Lucid cyan
    'c': (79, 227, 255, 255),
    'C': (214, 252, 255, 255),
    'd': (24, 110, 140, 255),
    # beak and feet
    'B': (232, 208, 96, 255),
    't': (150, 124, 44, 255),
    # ground shadow
    'z': (0, 0, 0, 96),
    'x': (0, 0, 0, 48),
    # emotes: hearts, tears (g above), sparkle, confusion, bulb
    'L': (255, 92, 140, 255),
    'm': (190, 36, 96, 255),
    'M': (255, 184, 208, 255),
    'p': (150, 214, 255, 255),
    'q': (64, 140, 214, 255),
    'r': (255, 232, 110, 255),
    's': (176, 128, 255, 255),
    'T': (104, 66, 190, 255),
    'v': (255, 228, 90, 255),
    'V': (214, 150, 28, 255),
    'W': (255, 251, 214, 255),
}

# Soft glyphs are not part of the silhouette: no outline is drawn around them.
SOFT_GLYPHS = frozenset('HIzx')

FEATHER = '12345'
FACE_DISC = '789'
GLASS = 'abef'
WING = 'kKnN'
SILVER = 'YyZ'
GLASS_GLYPHS = frozenset('abefGhjJ')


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


class Pose(BaseModel):
    """Everything a frame may vary. All defaults give the neutral standing owl."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    body_dx: int = 0
    body_dy: int = 0
    breath: float = 0.0  # 0..1, fattens the tube slightly
    head_dx: int = 0  # head offset from its neutral spot over the body
    head_dy: int = 0
    head_turn: float = 0.0  # degrees the head turns away from the body yaw
    head_nod: float = 0.0  # degrees of pitch added to the eye and beak elevation
    eye_left: str = 'open'  # a PUPILS name
    eye_right: str = 'open'
    pupil_dx: int = 0  # the pupils glance inside the amber eyes
    pupil_dy: int = 0
    eye_lid: float = 0.0  # 0 open .. 1 closed (lid comes down from the top)
    beak_open: int = 0  # pixels of lower beak shown
    wings: str = 'folded'  # 'folded' or 'spread'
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
    glow: float = 0.0  # outer warm halo strength 0..1
    heat: float = (
        0.2  # wire temperature 0 cold, ~0.25 orange, ~0.5 deep orange, 1 red and white-hot
    )
    wire_phase: float = 0.0  # the wire's shimmer (0..1 is one full cycle)
    wire_wiggle: float = 1.0  # shimmer amplitude in pixels (0 = a dead straight wire)
    wire_bead: float = -1.0  # 0..1 position of a bright bead running up the wire (-1 none)
    wire_gap: int = -1  # wire row left dark (a flicker or break), -1 none
    tuft_lift: float = 0.0  # ear tufts: pixels added to the height (negative lowers)
    tail_phase: float = 0.0  # the tail wags with this (0..1 is one full cycle)
    tail_lift: float = 0.0  # tail pixels raised at the tip


# --------------------------------------------------------------------------------------
# Eyes: pupil bitmaps drawn on the amber eyes (3 wide, 4 tall). Literal palette glyphs.
# --------------------------------------------------------------------------------------
PUPILS: dict[str, list[str]] = {
    'open': ['GD.', 'DDD', 'DDD', '.D.'],
    'wide': ['GDD', 'DDD', 'DDD', 'DDD'],
    'dot': ['...', '.D.', '.D.', '...'],
    'glare': ['...', '.D.', '.D.', '...'],
    'droop': ['...', '.D.', 'DDD', '...'],
    'line': ['...', '...', 'DDD', '...'],  # closed eye: a lash line on a rust lid
    'joy': ['.D.', 'D.D', '...', '...'],  # a happy arch on a rust lid
    'heart': ['L.L', 'LML', '.L.', '...'],
    'x': ['D.D', '.D.', 'D.D', '...'],
    'spiral': ['DDD', 'D.D', 'DD.', '...'],
    'question': ['.D.', '.D.', '...', '.D.'],
    'bang': ['.D.', '.D.', '...', '.D.'],
    'arc_down': ['...', 'D.D', '.D.', '...'],
}
CLOSED_EYES = frozenset({'line', 'joy', 'arc_down'})
GLARE_EYES = {'glare': 'O', 'glare_hot': 'O', 'droop': 'E'}


# --------------------------------------------------------------------------------------
# Parts
# --------------------------------------------------------------------------------------
BODY_CENTER = (16.5, 20.9)
BODY_RADII = (5.5, 6.5)
HEAD_CENTER = (16.5, 10.0)
HEAD_RADII = (8.2, 5.9)
SADDLE_START = 100.0  # degrees from the facing direction where the feathered back begins
SLIT_HALF = 14.0  # degrees of glass kept at the very back so the wire shows from behind


def draw_shadow(canvas: Canvas, *, center_x: float, scale: float = 1.0) -> None:
    """Soft two-ring ground shadow in the last rows. Paints empty pixels only."""
    if scale <= 0.05:
        return
    for x, y, normal in ellipsoid_pixels(center_x, 30.8, 7.0 * scale, 1.9 * scale):
        canvas.set(x, y, 'z' if normal[2] > 0.55 else 'x', only_empty=True)


def draw_feet(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, bottom: int = 27) -> None:
    """Two thin feet. Toes point where the owl faces. Draw before the body."""
    facing = direction_vector(yaw, 0)
    lateral = (math.cos(math.radians(yaw)), 0.0, -math.sin(math.radians(yaw)))
    for side, lift, step in (
        (-1, pose.left_foot_lift, pose.left_foot_step),
        (1, pose.right_foot_lift, pose.right_foot_step),
    ):
        foot_x = center_x + lateral[0] * 2.4 * side + facing[0] * step
        foot_y = bottom + 1.0 - lift + lateral[2] * 0.9 * side + facing[2] * step * 0.5
        base_x, base_y = round(foot_x - 0.5), min(round(foot_y), bottom + 1)
        toe_x = round(foot_x - 0.5 + facing[0] * 2.0)
        toe_y = round(foot_y + facing[2] * 0.8)
        canvas.set(base_x, base_y, 'B')
        canvas.set(base_x, base_y + 1, 'B')
        canvas.set(toe_x, base_y + 1, 't' if toe_x != base_x else 'B')
        if abs(facing[0]) < 0.4:  # front or back view: a second toe
            canvas.set(base_x + 1, base_y + 1, 'B')
            canvas.set(base_x - 1, base_y + 1, 'B')


def draw_tail(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """A short barred tail of three feathers poking out under the base cap.

    From the side it trails back and down; from behind it fans out below the cap and wags
    (pose.tail_phase); from the front only the tips show between the feet.
    """
    radius_x, radius_y = BODY_RADII
    facing_x = math.sin(math.radians(yaw))
    facing_z = math.cos(math.radians(yaw))
    wag = round(1.1 * math.sin(2.0 * math.pi * pose.tail_phase))
    start_x = center_x - 0.5 - facing_x * (radius_x - 1.5)
    start_y = center_y + radius_y - 3.0
    away = max(0.0, -facing_z)
    for strand in (-1, 0, 1):
        drop = (3.0 + 1.8 * away) if strand == 0 else (2.4 + 1.8 * away)
        end_x = (
            start_x
            - facing_x * 5.2 * (1.0 if strand == 0 else 0.8)
            + strand * (1.2 + 1.0 * away)
            + wag * away
        )
        end_y = start_y + drop - pose.tail_lift
        if abs(facing_x) > 0.5:
            end_y = start_y + 2.0 + strand * 0.9 - pose.tail_lift
        steps = max(1, round(max(abs(end_x - start_x), abs(end_y - start_y))))
        for step in range(steps + 1):
            along = step / steps
            x = round(start_x + (end_x - start_x) * along)
            y = round(start_y + (end_y - start_y) * along)
            glyph = '3' if strand == 0 else '2'
            if along > 0.75:
                glyph = '8'  # cream tip bar
            elif 0.4 < along <= 0.6:
                glyph = '1'  # dark bar
            canvas.set(x, y, glyph)


def cylinder_pixels(
    center_x: float, center_y: float, radius_x: float, radius_y: float
) -> Iterator[tuple[int, int, float, float, Vector]]:
    """Yield (x, y, u, v, view normal) for each pixel of a vertical rounded cylinder."""
    for y in range(math.floor(center_y - radius_y), math.ceil(center_y + radius_y) + 1):
        for x in range(math.floor(center_x - radius_x), math.ceil(center_x + radius_x) + 1):
            u = (x + 0.5 - center_x) / radius_x
            v = (center_y - (y + 0.5)) / radius_y
            if abs(u) ** 4 + abs(v) ** 4 <= 1.0:
                depth = math.sqrt(max(0.0, 1.0 - u * u))
                length = math.sqrt(u * u + (0.3 * v) ** 2 + depth * depth)
                yield x, y, u, v, (u / length, 0.3 * v / length, depth / length)


def draw_body(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """The glass tube: glass front, feathered saddle at the back, stub wings, wire, caps, LED."""
    radius_x = BODY_RADII[0] + 0.3 * pose.breath
    radius_y = BODY_RADII[1] + 0.2 * pose.breath
    origin_x, origin_y = round(center_x), round(center_y)
    top_row = math.floor(center_y - radius_y + 0.5)
    bottom_row = math.ceil(center_y + radius_y - 0.5)
    cap_top = bottom_row - 2
    wing_centers = [yaw + 88.0, yaw - 88.0] if pose.wings == 'folded' else []
    # From the side the wing stops above the middle of the tube so the wire stays visible.
    wing_floor = 0.0 if abs(math.sin(math.radians(yaw))) > 0.5 else -0.35
    streak_column = round(center_x - 0.5 * radius_x)
    for x, y, u, v, normal in cylinder_pixels(center_x, center_y, radius_x, radius_y):
        world = view_to_world(*normal)
        azimuth = math.degrees(math.atan2(world[0], world[2]))
        from_front = abs(angle_difference(azimuth, yaw))
        if from_front > SADDLE_START and from_front < 180.0 - SLIT_HALF:
            streak = -1 if ((x - origin_x) + (y - origin_y) // 2) % 3 == 0 else 0
            glyph = shade(FEATHER, normal, shift=streak)
        else:
            glyph = shade(GLASS, normal)
            if normal[2] < 0.42:
                glyph = 'h' if dot(normal, LIGHT) < 0.3 else 'b'
            elif x == streak_column and top_row + 2 <= y <= cap_top - 2:
                glyph = 'G'
            elif x == streak_column + 1 and top_row + 3 <= y <= cap_top - 3:
                glyph = 'f'
        for wing_center in wing_centers:
            reach = (v - wing_floor) / (0.8 - wing_floor)
            half_width = 34.0 * (0.45 + 0.55 * max(0.0, reach))
            if (
                wing_floor < v < 0.8
                and reach > 0
                and abs(angle_difference(azimuth, wing_center)) <= half_width
            ):
                glyph = shade(WING, normal, shift=-1 if (y - origin_y) % 3 == 0 else 0)
                if v < wing_floor + 0.22 and (x + y) % 2 == 0:
                    glyph = '9' if v < wing_floor + 0.12 else 'N'  # cream-tipped primaries
        canvas.set(x, y, glyph)
    draw_wire(canvas, pose, center_x=center_x, top_row=top_row + 3, bottom_row=cap_top - 1)
    # silver base cap: three rows, a little wider than the glass, with a cyan pilot LED
    cap_radius = radius_x + 0.6
    for row_index, y in enumerate(range(cap_top, bottom_row + 1)):
        for x in range(math.floor(center_x - cap_radius), math.ceil(center_x + cap_radius) + 1):
            u = (x + 0.5 - center_x) / cap_radius
            if abs(u) > 1.0:
                continue
            normal = (u, 0.0, math.sqrt(1.0 - u * u))
            glyph = shade(SILVER, normal)
            if row_index == 0 and glyph != 'Y':
                glyph = 'Z' if dot(normal, LIGHT) > 0.5 else 'y'
            if row_index == 2:
                glyph = 'Y' if glyph != 'Z' else 'y'
            canvas.set(x, y, glyph)
    led_x = center_x + math.sin(math.radians(yaw)) * radius_x * 0.9
    led_depth = math.cos(math.radians(yaw))
    if led_depth > 0.35:
        led_cell = round(led_x - 0.5)
        canvas.set(led_cell, cap_top + 1, 'c')
        if led_depth > 0.8:
            canvas.set(led_cell + 1, cap_top + 1, 'C')
    # back-side pilot dot is not drawn: the LED sits on the front of the cap only


def draw_collar(
    canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float
) -> None:
    """The silver neck collar, drawn after the head so it sits over the tube top."""
    radius_x = BODY_RADII[0] + 0.3 * pose.breath + 0.5
    row = math.floor(center_y - BODY_RADII[1] - 0.2 * pose.breath + 0.5) + 2
    for x in range(math.floor(center_x - radius_x), math.ceil(center_x + radius_x) + 1):
        u = (x + 0.5 - center_x) / radius_x
        if abs(u) <= 1.0:
            glyph = shade(SILVER, (u, 0.0, math.sqrt(1.0 - u * u)))
            canvas.set(x, row, 'Y' if glyph == 'Y' else ('Z' if glyph == 'Z' else 'y'))


def wire_color(heat: float, row: int, phase: float) -> str:
    """The wire's color: dull copper when cold, orange, deep orange, then red with white-hot flecks."""
    flicker = int(phase * 8.0)
    if heat > 1.2:  # a flare: the whole wire goes yellow-white
        return 'Q' if (row + flicker) % 2 == 0 else 'P'
    if heat <= 0.08:
        return 'S'
    if heat <= 0.4:
        return 'P' if (row + flicker) % 5 == 0 and heat > 0.2 else 'R'
    if heat <= 0.7:
        return 'P' if (row + flicker) % 4 == 0 else 'O'
    return 'P' if (row + flicker) % 5 == 0 else 'u'


def draw_wire(
    canvas: Canvas, pose: Pose, *, center_x: float, top_row: int, bottom_row: int
) -> None:
    """The fuse wire down the middle of the tube, with its glass tint. Only shows on glass pixels."""
    column = math.floor(center_x)
    count = bottom_row - top_row + 1
    for index in range(count):
        y = top_row + index
        if index == pose.wire_gap:
            continue
        offset = round(pose.wire_wiggle * math.sin(2.0 * math.pi * (index / 8.0 + pose.wire_phase)))
        x = column + offset
        if canvas.get(x, y) not in GLASS_GLYPHS:
            continue
        glyph = wire_color(pose.heat, index, pose.wire_phase)
        if pose.wire_bead >= 0.0:
            bead = round(pose.wire_bead * (count - 1))
            if index == bead:
                glyph = 'c'  # a Lucid-cyan bead, the loading indicator
            elif abs(index - bead) == 1:
                glyph = 'd'
        if pose.heat > 0.3:
            tint = 'P' if pose.heat > 1.2 else ('j' if pose.heat <= 0.7 else 'J')
            for side in (-1, 1):
                if (
                    canvas.get(x + side, y) in GLASS_GLYPHS
                    and canvas.get(x + side, y) not in 'GfJP'
                ):
                    canvas.set(x + side, y, tint)
        canvas.set(x, y, glyph)
    # terminals: the wire is clipped to the silver at both ends
    for y in (top_row - 1, bottom_row + 1):
        canvas.set(column, y, 'Z')


def _spread_wing(
    canvas: Canvas, yaw: float, pose: Pose, side: int, *, center_x: float, center_y: float
) -> None:
    radians = math.radians(yaw)
    facing = (math.sin(radians), 0.0, math.cos(radians))
    lateral = (math.cos(radians) * side, 0.0, -math.sin(radians) * side)
    angle = math.radians(pose.wing_angle)
    up = (0.0, 1.0, 0.0)
    span, chord = pose.wing_span, pose.wing_chord
    shoulder = tuple(lateral[i] * 4.8 + up[i] * 2.4 for i in range(3))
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
                glyph = '9'  # cream feather tips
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
                glyph = '9' if near else '8'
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
    """Two short ear tufts at the upper corners of the head."""
    radius_x, radius_y = HEAD_RADII
    height = 4.0 + pose.tuft_lift
    for side in (-1, 1):
        direction = direction_vector(yaw + side * 40.0, 50.0)
        base_x, base_y, depth = project(direction, center_x, center_y, radius_x, radius_y)
        if (depth < 0.0) != behind:
            continue
        outward = 1 if base_x >= center_x else -1
        start = (round(base_x - 0.5), round(base_y - 0.5) + 1)
        end = (start[0] + outward, max(2, start[1] - max(1, round(height))))
        canvas.line(start[0], start[1], end[0], end[1], '3')
        canvas.line(start[0] - outward, start[1], end[0] - outward, end[1] + 1, '2')
        canvas.set(end[0], end[1], '4')
        if height >= 2.0:
            canvas.set(end[0] - outward, end[1] + 1, '3')


def draw_head(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """Head: rust feathers, cream facial disc, big amber eyes, beak, ear tufts, silver crown cap."""
    # The head turns about 28 degrees toward the viewer so side views still show a cheek and an eye.
    head_yaw = yaw + pose.head_turn - 28.0 * math.sin(math.radians(yaw))
    radius_x, radius_y = HEAD_RADII
    origin_x, origin_y = round(center_x), round(center_y)
    _tufts(canvas, head_yaw, pose, center_x=center_x, center_y=center_y, behind=True)
    eye_azimuth = 30.0
    eye_elevation = 2.0 + pose.head_nod
    eye_directions = [
        direction_vector(head_yaw + side * eye_azimuth, eye_elevation) for side in (-1, 1)
    ]
    sockets: list[set[tuple[int, int]]] = [set(), set()]
    for x, y, normal in ellipsoid_pixels(center_x, center_y, radius_x, radius_y):
        world = view_to_world(*normal)
        elevation = math.degrees(math.asin(max(-1.0, min(1.0, world[1]))))
        azimuth = math.degrees(math.atan2(world[0], world[2]))
        streak = -1 if elevation > 25.0 and ((x - origin_x) + (y - origin_y)) % 3 == 0 else 0
        glyph = shade(FEATHER, normal, shift=streak)
        facing = angle_difference(azimuth, head_yaw) * math.cos(math.radians(elevation))
        disc = (facing / 62.0) ** 2 + ((elevation - 2.0) / 44.0) ** 2
        if disc <= 1.0:
            speckle = -1 if (x + 2 * y) % 5 == 0 else 0
            glyph = shade(FACE_DISC, normal, shift=speckle + 1)
        elif disc <= 1.2:
            glyph = shade(FEATHER, normal, shift=-2)
        back_view = angle_difference(azimuth, head_yaw + 180.0)
        for spot in (-24.0, 24.0):  # two cream false eyes on the back of the head
            spot_distance = math.hypot(
                angle_difference(back_view, spot) * math.cos(math.radians(elevation)),
                (elevation - 6.0) * 1.2,
            )
            if spot_distance <= 11.0:
                glyph = '9' if spot_distance <= 6.5 else '1'
        for index, side in enumerate((-1, 1)):
            offset_azimuth = angle_difference(azimuth, head_yaw + side * eye_azimuth) * math.cos(
                math.radians(elevation)
            )
            offset_elevation = elevation - eye_elevation
            distance = abs(offset_azimuth / 20.0) ** 2.4 + abs(offset_elevation / 25.0) ** 2.4
            if distance <= 1.0:
                glyph = 'E'
                sockets[index].add((x, y))
            elif distance <= 1.5:
                glyph = '2' if dot(normal, LIGHT) < 0.45 else '3'
        canvas.set(x, y, glyph)
    _draw_eyes(canvas, sockets, eye_directions, pose, center_x=center_x, center_y=center_y)
    # beak
    beak_direction = direction_vector(head_yaw, -13.0 + pose.head_nod)
    base_x, base_y, depth = project(beak_direction, center_x, center_y, radius_x, radius_y)
    if depth > 0.15:
        cell_x, cell_y = round(base_x - 0.5), round(base_y - 0.5)
        if depth > 0.75:  # facing the viewer: a small hooked wedge
            canvas.set(cell_x, cell_y, 'B')
            canvas.set(cell_x, cell_y + 1, 't')
            beak_cells = [cell_x]
        else:  # three-quarter or profile: a little wedge pointing outward
            outward = 1 if base_x >= center_x else -1
            canvas.set(cell_x, cell_y, 'B')
            canvas.set(cell_x + outward, cell_y, 'B')
            canvas.set(cell_x, cell_y + 1, 't')
            if depth < 0.45:
                canvas.set(cell_x + outward * 2, cell_y + 1, 't')
            beak_cells = [cell_x, cell_x + outward]
        for gap in range(pose.beak_open):
            for column in beak_cells:
                canvas.set(column, cell_y + 2 + gap, 'o')
    _tufts(canvas, head_yaw, pose, center_x=center_x, center_y=center_y, behind=False)
    # silver crown cap between the tufts
    top = math.floor(center_y - radius_y + 0.5)
    column = math.floor(center_x)
    canvas.bitmap(['yZy'], column - 1, top - 1)
    canvas.bitmap(['yZyyY'], column - 2, top)


def _draw_eyes(
    canvas: Canvas,
    sockets: list[set[tuple[int, int]]],
    eye_directions: list[Vector],
    pose: Pose,
    *,
    center_x: float,
    center_y: float,
) -> None:
    """Amber iris, lid, then the named pupil. Sockets are the pixels of each eye."""
    radius_x, radius_y = HEAD_RADII
    for index, name in enumerate((pose.eye_left, pose.eye_right)):
        socket = sockets[index]
        screen_x, screen_y, depth = project(
            eye_directions[index], center_x, center_y, radius_x, radius_y
        )
        if not socket or depth < 0.12:
            continue
        xs = [x for x, _ in socket]
        ys = [y for _, y in socket]
        left, right, top, bottom = min(xs), max(xs), min(ys), max(ys)
        hot = name == 'glare_hot'
        for x, y in socket:
            edge = any(
                (x + dx, y + dy) not in socket for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))
            )
            if hot:
                canvas.set(x, y, 'u' if edge else 'O')
            else:
                canvas.set(x, y, 'F' if edge else 'E')
        covered: set[tuple[int, int]] = set()
        for x, y in socket:
            inner = (
                ((x - left) / max(1, right - left))
                if index == 0
                else ((right - x) / max(1, right - left))
            )
            rows = y - top + 1
            if name in CLOSED_EYES:
                limit = 99.0
            elif name in ('glare', 'glare_hot'):
                limit = 1.0 + 2.0 * inner
            elif name == 'droop':
                limit = 2.2 * (1.0 - inner)
            else:
                limit = (bottom - top + 1) * pose.eye_lid if pose.eye_lid > 0.0 else 0.0
            if rows <= limit:
                covered.add((x, y))
        for x, y in covered:
            canvas.set(x, y, '3' if (x, y + 1) in covered else '1')
        open_cells = socket - covered
        pupil = 'glare' if hot else name
        if pupil in PUPILS:
            width = max(1, min(3, round(3 * depth * 1.15)))
            columns = {3: [0, 1, 2], 2: [0, 2], 1: [1]}[width]
            squashed = [''.join(row[column] for column in columns) for row in PUPILS[pupil]]
            clip = socket if name in CLOSED_EYES else open_cells
            pupil_left = round(screen_x - 0.5 - width / 2.0 + 0.5) + pose.pupil_dx
            pupil_top = round(screen_y - 0.5 - 2.0) + pose.pupil_dy
            canvas.bitmap(squashed, pupil_left, pupil_top, clip=clip)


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
    draw_collar(canvas, yaw, pose, center_x=body_x, center_y=body_y)
    draw_wings_front(canvas, yaw, pose, center_x=body_x, center_y=body_y)
    if finalize:
        finalize_canvas(canvas, pose)
    return canvas


def finalize_canvas(canvas: Canvas, pose: Pose | None = None) -> None:
    """Outline, halo and ground shadow. Call once, after any props have been drawn."""
    pose = pose or Pose()
    canvas.outline()
    canvas.halo(pose.glow)
    draw_shadow(canvas, center_x=16.5 + pose.shadow_dx, scale=pose.shadow)


def owl_rows(direction: str, pose: Pose | None = None) -> list[str]:
    """Convenience: the finished frame as 32 strings."""
    return draw_owl(direction, pose).rows()
