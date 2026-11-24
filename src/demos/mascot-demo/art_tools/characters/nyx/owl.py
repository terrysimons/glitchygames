"""Nyx: palette and drawing API for the 32x32 glyph-grid owl.

Design: a soft, round starfield owl. Deep indigo feathers dusted with tiny stars, a pale lavender
round facial disc with big gold eyes, small rounded ear bumps and a star at the crown, a short
rounded tail fan with a star tip, and a nebula glow (violet, rose, teal) under the wings.
Constellation lines that double as circuit traces (dim cyan, with Lucid-cyan nodes) run across the
chest, the wings and the back.

Everything is a function of a yaw angle. The body and head are shaded ellipsoids lit from the
upper left, and every part (eyes, disc, beak, stars, traces, wings) is placed on the sphere by
angle, so the eight directions come from one code path and cannot drift apart. The pipeline shape
(Pose, Canvas, finalize_canvas, spread and side wings) follows Hertz's owl.py, which follows
Nixie's; the drawing is Nyx's own.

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

# glyph: (red, green, blue, alpha). Indigo body, lavender disc, gold eyes, nebula and star accents.
PALETTE: dict[str, tuple[int, int, int, int]] = {
    '@': (255, 0, 255, 255),  # transparency key
    'o': (10, 6, 34, 255),  # outline
    # feather ramp, dark to light (indigo)
    '1': (28, 20, 80, 255),
    '2': (46, 34, 122, 255),
    '3': (68, 52, 164, 255),
    '4': (98, 80, 204, 255),
    '5': (142, 124, 238, 255),
    # eye socket and facial disc (lavender), dark to light
    '6': (12, 8, 40, 255),  # eye socket, deep night
    '7': (112, 102, 200, 255),
    '8': (152, 142, 228, 255),
    '9': (198, 190, 250, 255),
    # belly ramp (soft lilac)
    'a': (72, 62, 152, 255),
    'b': (106, 94, 192, 255),
    'e': (148, 136, 228, 255),
    'f': (194, 184, 250, 255),
    # wing ramp (plum violet)
    'k': (46, 26, 100, 255),
    'K': (76, 42, 136, 255),
    'n': (108, 62, 170, 255),
    'N': (146, 94, 204, 255),
    # specular, bright specular, cool rim
    'g': (206, 202, 255, 255),
    'G': (248, 246, 255, 255),
    'h': (150, 172, 255, 255),
    # gold eye and star-crown ramp
    'O': (255, 212, 92, 255),
    'P': (255, 236, 150, 255),
    'Q': (255, 252, 226, 255),
    'R': (196, 132, 40, 255),
    # stars: bright, dim, faint
    'y': (244, 248, 255, 255),
    'Y': (160, 170, 238, 255),
    'Z': (104, 108, 192, 255),
    # nebula: violet, rose, teal, deep teal
    'v': (156, 98, 238, 255),
    'V': (240, 142, 196, 255),
    'u': (48, 196, 204, 255),
    'U': (30, 130, 156, 255),
    # Lucid cyan #4FE3FF, pale, dark (constellation traces)
    'c': (79, 227, 255, 255),
    'C': (214, 252, 255, 255),
    'd': (28, 112, 150, 255),
    # beak and feet (soft gold)
    'B': (252, 226, 176, 255),
    't': (206, 140, 96, 255),
    # glows and ground shadow
    'H': (160, 108, 255, 64),  # violet halo near
    'I': (70, 200, 220, 30),  # teal halo far
    'z': (0, 0, 0, 96),
    'x': (0, 0, 0, 48),
}

# Soft glyphs are not part of the silhouette: no outline is drawn around them.
SOFT_GLYPHS = frozenset('HIzx')

EYE_HALF_WIDTH = 24.0  # degrees of azimuth
EYE_HALF_HEIGHT = 24.0  # degrees of elevation
FEATHER = '12345'
FACE_DISC = '789'
BELLY = 'abef'
WING = 'kKnN'
SURFACE = frozenset(FEATHER + FACE_DISC + BELLY + WING)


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
# Eyes. A name in IRIS_STYLES draws a gold iris (value = pupil radius as a fraction); a name in
# EYE_GLYPHS stamps a 3x5 bitmap on the dark socket ('O P Q R' gold, others literal glyphs).
# --------------------------------------------------------------------------------------
PROCEDURAL_EYES = frozenset({'happy', 'joy', 'closed', 'laugh_left', 'laugh_right'})
IRIS_STYLES: dict[str, float] = {'open': 0.42, 'wide': 0.24, 'big': 0.66, 'tiny': 0.14}
EYE_GLYPHS: dict[str, list[str]] = {
    'dot': ['...', '...', '.Q.', '...', '...'],
    'line': ['...', '...', 'OOO', '...', '...'],
    'plus': ['...', '.O.', 'OQO', '.O.', '...'],
    'x': ['O.O', '.P.', '.Q.', '.P.', 'O.O'],
    'star': ['.Q.', 'OPO', 'PQP', 'OPO', '.Q.'],
    'spiral': ['OOO', 'O.O', 'OQ.', 'O..', 'OOO'],
    'bang': ['.O.', '.O.', '.P.', '...', '.Q.'],
    'question': ['OPO', '..O', '.O.', '...', '.Q.'],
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
    eye_left: str = 'open'  # an IRIS_STYLES or EYE_GLYPHS name, or '' for a dark socket
    eye_right: str = 'open'
    eye_lid: float = 0.0  # 0 open .. 1 closed (lid comes down from the top)
    eye_look_azimuth: float = 0.0  # degrees the eyes glance (moves the sockets)
    eye_look_elevation: float = 0.0
    pupil_dx: float = 0.0  # -1..1 pupil shift inside the iris
    pupil_dy: float = 0.0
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
    glow: float = 0.6  # outer halo strength 0..1
    gem: float = 0.7  # constellation node brightness 0..1
    star_phase: int = 0  # twinkle: which stars are bright this frame
    star_dim: bool = False  # dim every star (sad, sleepy)
    tuft_lift: float = 0.0  # ear bumps: pixels added to their height (negative lowers)
    tail_sway: float = 0.0  # tail tip pixels shifted sideways (left/right on screen)
    tail_lift: float = 0.0  # tail pixels raised at the tip


# --------------------------------------------------------------------------------------
# Parts
# --------------------------------------------------------------------------------------
BODY_CENTER = (16.0, 20.4)
BODY_RADII = (6.6, 6.3)
HEAD_CENTER = (16.0, 11.4)
HEAD_RADII = (8.2, 7.0)

# Stars dusted on the body and head: (azimuth relative to the part, elevation). They turn with
# the part, so back views show their own stars. Index decides the twinkle phase.
BODY_STARS = (
    (-52, 30), (-30, 10), (-8, 36), (22, 24), (46, 8), (62, 38), (-70, -6), (14, -30),
    (-40, -34), (36, -24), (80, 14), (-88, 22), (120, 30), (150, 4), (176, 36), (200, 8),
    (226, 30), (250, -10), (-110, 34), (168, -28), (190, -34), (110, -14), (-132, -16),
)  # fmt: skip
HEAD_STARS = (
    (-62, 44), (-26, 58), (30, 52), (64, 40), (96, 22), (-96, 18), (150, 40), (180, 56),
    (212, 40), (240, 14), (120, 52), (-128, 50),
)  # fmt: skip

# Constellation traces: polylines of (azimuth, elevation) nodes; nodes light up Lucid cyan.
BODY_TRACES = (
    # chest: a small triangle with a tail down to the belly
    ((-16, 6), (0, 16), (16, 4), (0, -6), (0, -22)),
    # back: a "W" like Cassiopeia with circuit-style jogs, then a trunk down toward the tail
    ((140, 34), (158, 14), (176, 30), (194, 10), (212, 30)),
    ((176, 30), (180, -4), (180, -30)),
)
HEAD_TRACES = (
    ((150, 50), (180, 40), (210, 50)),
    ((180, 40), (180, 16)),
)


def draw_stars(
    canvas: Canvas,
    yaw: float,
    pose: Pose,
    stars: tuple,
    *,
    center_x: float,
    center_y: float,
    radii: tuple,
    step: int,
) -> None:
    for index, (azimuth, elevation) in enumerate(stars):
        direction = direction_vector(yaw + azimuth, elevation)
        screen_x, screen_y, depth = project(direction, center_x, center_y, radii[0], radii[1])
        if depth < 0.22:
            continue
        cell_x, cell_y = round(screen_x - 0.5), round(screen_y - 0.5)
        if canvas.get(cell_x, cell_y) not in SURFACE or canvas.get(cell_x, cell_y) in FACE_DISC:
            continue
        twinkle = (index * step + pose.star_phase) % 4
        glyph = 'y' if twinkle == 0 else ('Z' if twinkle == 3 else 'Y')
        if pose.star_dim:
            glyph = 'Z' if twinkle else 'Y'
        canvas.set(cell_x, cell_y, glyph)
        if (
            glyph == 'y' and depth > 0.6 and index % 3 == 0 and not pose.star_dim
        ):  # a little plus-shaped star
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                if canvas.get(cell_x + dx, cell_y + dy) in FEATHER + WING + BELLY:
                    canvas.set(cell_x + dx, cell_y + dy, 'Y')


def draw_traces(
    canvas: Canvas,
    yaw: float,
    pose: Pose,
    traces: tuple,
    *,
    center_x: float,
    center_y: float,
    radii: tuple,
) -> None:
    """Constellation lines that double as circuit traces: dim cyan lines, Lucid-cyan nodes."""
    nodes: list[tuple[int, int, float]] = []
    for trace in traces:
        for (azimuth_a, elevation_a), (azimuth_b, elevation_b) in zip(
            trace, trace[1:], strict=False
        ):
            steps = max(6, int(max(abs(azimuth_b - azimuth_a), abs(elevation_b - elevation_a)) / 3))
            for step in range(steps + 1):
                fraction = step / steps
                direction = direction_vector(
                    yaw + azimuth_a + (azimuth_b - azimuth_a) * fraction,
                    elevation_a + (elevation_b - elevation_a) * fraction,
                )
                screen_x, screen_y, depth = project(
                    direction, center_x, center_y, radii[0], radii[1]
                )
                cell_x, cell_y = round(screen_x - 0.5), round(screen_y - 0.5)
                if (
                    depth > 0.15
                    and canvas.get(cell_x, cell_y) in SURFACE
                    and canvas.get(cell_x, cell_y) not in FACE_DISC
                ):
                    canvas.set(cell_x, cell_y, 'd')
        for azimuth, elevation in trace:
            screen_x, screen_y, depth = project(
                direction_vector(yaw + azimuth, elevation), center_x, center_y, radii[0], radii[1]
            )
            if depth > 0.2:
                nodes.append((round(screen_x - 0.5), round(screen_y - 0.5), depth))
    for cell_x, cell_y, depth in nodes:
        if canvas.get(cell_x, cell_y) in SURFACE | {'d'}:
            canvas.set(cell_x, cell_y, 'C' if (pose.gem > 0.7 and depth > 0.7) else 'c')


def draw_shadow(canvas: Canvas, *, center_x: float, scale: float = 1.0) -> None:
    """Soft two-ring ground shadow in the last rows. Paints empty pixels only."""
    if scale <= 0.05:
        return
    for x, y, normal in ellipsoid_pixels(center_x, 30.8, 7.4 * scale, 1.9 * scale):
        canvas.set(x, y, 'z' if normal[2] > 0.55 else 'x', only_empty=True)


def draw_feet(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, bottom: int = 27) -> None:
    """Two small soft-gold feet. Toes point where the owl faces. Draw before the body."""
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
        canvas.set(base_x, base_y, 'B')
        canvas.set(base_x, base_y + 1, 'B')
        canvas.set(toe_x, toe_y + 1, 'B')
        canvas.set(toe_x, toe_y + 2, 't')
        if abs(facing[0]) < 0.4:  # front or back view: a second toe
            canvas.set(base_x + 1, base_y + 1, 'B')
            canvas.set(base_x - 1, base_y + 1, 'B')


def draw_tail(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """A short rounded fan of feathers with a dim trace down the middle and a star at the tip.

    Seen from the side it trails behind the body; seen from behind it fans out below the body.
    """
    facing = direction_vector(yaw, 0)
    side_view = abs(facing[0])
    front_view = 1.0 - side_view
    base_x = center_x - facing[0] * 3.2
    base_y = center_y + 2.8 + 0.6 * front_view
    travel = (-facing[0] * 0.95, 0.42 + 0.58 * front_view)
    across = (front_view, side_view * 0.9)
    length = 4.6 + 2.6 * side_view
    steps = int(length * 2.2)
    for step in range(steps + 1):
        along = step / steps
        half_width = (1.0 + 2.6 * math.sin(math.pi * min(1.0, along * 0.7 + 0.12))) * (
            0.8 + 0.4 * front_view
        )
        sway = pose.tail_sway * along * along
        for offset in range(-int(half_width * 2), int(half_width * 2) + 1):
            lateral = offset / 2.0
            x = base_x + travel[0] * length * along + across[0] * (lateral + sway)
            y = base_y + travel[1] * length * along + across[1] * lateral - pose.tail_lift * along
            edge = abs(lateral) / max(half_width, 0.1)
            glyph = '2' if edge > 0.6 else '3'
            if along > 0.7 and edge > 0.5 and offset % 2 == 0:
                glyph = '4'
            canvas.set(round(x - 0.5), round(y - 0.5), glyph)
    for step in range(steps + 1):  # trace down the middle, a Lucid-cyan node, a star at the tip
        along = step / steps
        x = base_x + travel[0] * length * along + across[0] * pose.tail_sway * along * along
        y = base_y + travel[1] * length * along - pose.tail_lift * along
        cell = (round(x - 0.5), round(y - 0.5))
        if 0.25 < along < 0.95:
            canvas.set(*cell, 'd')
        if abs(along - 0.62) < 0.5 / steps:
            canvas.set(*cell, 'c')
        if step == steps:
            canvas.set(*cell, 'y')


def draw_body(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """The torso: indigo feathers, lilac belly, folded wings with a nebula band, stars, traces."""
    radius_x = BODY_RADII[0] + 0.4 * pose.breath
    radius_y = BODY_RADII[1] + 0.25 * pose.breath
    belly_direction = direction_vector(yaw, -4)
    belly_cos = math.cos(math.radians(36))
    wing_centers = [yaw + 100.0, yaw - 100.0] if pose.wings == 'folded' else []
    origin_x, origin_y = round(center_x), round(center_y)
    for x, y, normal in ellipsoid_pixels(center_x, center_y, radius_x, radius_y):
        world = view_to_world(*normal)
        row, column = y - origin_y, x - origin_x
        fleck = row % 3 == 0 and (column + (row // 3) * 2) % 4 == 0
        glyph = shade(FEATHER, normal, shift=-1 if fleck else 0)
        if dot(world, belly_direction) > belly_cos:
            glyph = shade(BELLY, normal, shift=-1 if fleck else 0)
        azimuth = math.degrees(math.atan2(world[0], world[2]))
        elevation = math.degrees(math.asin(max(-1.0, min(1.0, world[1]))))
        for wing_center in wing_centers:
            taper = (elevation + 66.0) / 120.0
            if (
                taper > 0.0
                and abs(angle_difference(azimuth, wing_center)) <= 42.0 * math.sqrt(taper)
                and elevation < 50.0
            ):
                feather_line = int((elevation + 66.0) / 11.0) % 2 == 0 and elevation < 20.0
                glyph = shade(WING, normal, shift=-1 if feather_line else 0)
                if elevation < -24.0:  # the nebula glow under the wing: teal, violet, rose
                    parity = (x + y) % 2 == 0
                    if elevation < -48.0:
                        glyph = 'u' if parity else 'U'
                    elif elevation < -36.0:
                        glyph = 'v' if parity else glyph
                    else:
                        glyph = 'V' if parity else 'v'
        canvas.set(x, y, glyph)
    draw_stars(
        canvas,
        yaw,
        pose,
        BODY_STARS,
        center_x=center_x,
        center_y=center_y,
        radii=(radius_x, radius_y),
        step=3,
    )
    draw_traces(
        canvas,
        yaw,
        pose,
        BODY_TRACES,
        center_x=center_x,
        center_y=center_y,
        radii=(radius_x, radius_y),
    )


def _wing_glyph(v: float, u: float, near: bool, edge: float) -> str:
    if v < 0.12:
        return 'N'
    if v < 0.42:
        return 'n'
    if v < 0.66:
        return 'K'
    if v < edge - 0.14:
        return 'V' if u < 0.5 else 'v'
    return 'u' if near else 'U'  # the rim of the wing glows teal


def _spread_wing(
    canvas: Canvas, yaw: float, pose: Pose, side: int, *, center_x: float, center_y: float
) -> None:
    radians = math.radians(yaw)
    facing = (math.sin(radians), 0.0, math.cos(radians))
    lateral = (math.cos(radians) * side, 0.0, -math.sin(radians) * side)
    angle = math.radians(pose.wing_angle)
    up = (0.0, 1.0, 0.0)
    span, chord = pose.wing_span, pose.wing_chord
    shoulder = tuple(lateral[i] * 4.6 + up[i] * 2.4 for i in range(3))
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
        # rounded scalloped trailing edge: each feather ends in a soft arch toward the wing tip
        edge = 0.66 + 0.34 * abs(math.sin(math.pi * u * feathers)) if u < 0.96 else 0.5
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
            glyph = _wing_glyph(v, u, True, edge)
            if v > 0.3 and v < 0.62 and (span_index * 5 + chord_index * 3) % 17 == 0:
                glyph = 'y' if pose.star_phase % 2 == 0 else 'Y'  # stars on the wing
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
        edge = 0.62 + 0.38 * abs(math.sin(math.pi * u * feathers)) if u < 0.95 else 0.45
        width = chord * (1.0 - 0.35 * u)
        for across_index in range(steps_across + 1):
            v = across_index / steps_across
            if v > edge:
                continue
            x = root[0] + axis[0] * span * u + perpendicular[0] * width * (v - 0.25)
            y = root[1] + axis[1] * span * u + perpendicular[1] * width * (v - 0.25)
            glyph = _wing_glyph(v, u, near, edge)
            if not near and glyph in 'NnK':
                glyph = WING[max(0, WING.index(glyph) - 1)]
            if near and 0.3 < v < 0.62 and (along_index * 5 + across_index * 3) % 17 == 0:
                glyph = 'y' if pose.star_phase % 2 == 0 else 'Y'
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


def _ears(
    canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float, behind: bool
) -> None:
    """Two small rounded ear bumps and, between them, a star at the crown."""
    radius_x, radius_y = HEAD_RADII
    height = max(1, round(4.0 + pose.tuft_lift))
    for side in (-1, 1):
        direction = direction_vector(yaw + side * 58.0, 50.0)
        base_x, base_y, depth = project(direction, center_x, center_y, radius_x, radius_y)
        if (depth < 0.0) != behind:
            continue
        cell_x, cell_y = round(base_x - 0.5), round(base_y - 0.5) + 1
        for rise in range(min(height, cell_y - 2) + 1):
            columns = (0,) if rise == min(height, cell_y - 2) else (-1, 0, 1)
            for column in columns:
                glyph = '5' if column < 0 else ('3' if column > 0 else '4')
                if rise == min(height, cell_y - 2):
                    glyph = '4'
                canvas.set(cell_x + column, cell_y - rise, glyph)
    if not behind:  # the crown star: a plus of pale star pixels
        top_x, top_y, depth = project(
            direction_vector(yaw, 84.0), center_x, center_y, radius_x, radius_y
        )
        cell_x, cell_y = (
            round(top_x - 0.5),
            max(2, round(top_y - 0.5) - 1 - int(max(0.0, pose.tuft_lift))),
        )
        canvas.set(cell_x, cell_y, 'y')
        for dx, dy in ((1, 0), (-1, 0), (0, 1)):
            canvas.set(cell_x + dx, cell_y + dy, 'Y')


def _iris(canvas: Canvas, cells: set[tuple[int, int]], pupil: float, pose: Pose) -> None:
    xs = [x for x, _ in cells]
    ys = [y for _, y in cells]
    center_x, center_y = (min(xs) + max(xs)) / 2.0, (min(ys) + max(ys)) / 2.0
    radius_x, radius_y = (
        max(1.0, (max(xs) - min(xs) + 1) / 2.0),
        max(1.0, (max(ys) - min(ys) + 1) / 2.0),
    )
    pupil_x = center_x + pose.pupil_dx * radius_x * 0.45
    pupil_y = center_y + pose.pupil_dy * radius_y * 0.45
    nearest = min(cells, key=lambda cell: math.hypot(cell[0] - pupil_x, cell[1] - pupil_y))
    highlight = min(cells, key=lambda cell: cell[0] + cell[1] * 1.3)
    for x, y in cells:
        distance = math.hypot((x - pupil_x) / radius_x, (y - pupil_y) / radius_y)
        if distance <= pupil:
            glyph = '6'
        else:
            glyph = 'O' if (x - center_x) + (y - center_y) < 0.9 else 'R'
            if y < center_y - 0.4 and x < center_x + 0.6:
                glyph = 'P'
        canvas.set(x, y, glyph)
    canvas.set(*nearest, '6')
    canvas.set(*highlight, 'Q')


def _closed_eye(canvas: Canvas, cells: set[tuple[int, int]], style: str) -> None:
    """Procedural eye shapes that scale with the socket: ^ (happy), > or < (laugh), a closed arc."""
    xs = [x for x, _ in cells]
    ys = [y for _, y in cells]
    left, right, top, bottom = min(xs), max(xs), min(ys), max(ys)
    for x, y in cells:
        canvas.set(x, y, '8')
    width, height = right - left + 1, bottom - top + 1
    if style in ('happy', 'joy', 'closed'):
        inset = 1 if style != 'closed' and width >= 5 else 0
        for column in range(inset, width - inset):
            fraction = (column - inset + 0.5) / (width - 2 * inset)
            lift = round(math.sin(math.pi * fraction) * (height - 1) * 0.65)
            row = (
                bottom - lift
                if style != 'closed'
                else top + 1 + round((1.0 - math.sin(math.pi * fraction)) * (height - 2) * 0.6)
            )
            canvas.set(left + column, row, 'O' if style != 'closed' else '2')
            if style != 'closed':
                canvas.set(left + column, row + 1, 'R')
            if style == 'joy' and column == width // 2:
                canvas.set(left + column, row - 1, 'Q')
    else:  # laugh: '>' on the left eye, '<' on the right, points toward the beak
        pointing_right = style == 'laugh_left'
        middle = (top + bottom) / 2.0
        for row in range(top, bottom + 1):
            reach = (1.0 - abs(row - middle) / max(1.0, middle - top + 0.5)) * (width - 1)
            column = left + round(reach) if pointing_right else right - round(reach)
            canvas.set(column, row, 'O')
            canvas.set(column - (1 if pointing_right else -1), row, 'R')


def draw_head(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """Head: indigo feathers, round lavender disc, big gold eyes, small beak, ears, stars."""
    # The head turns about 30 degrees toward the viewer so side views still show a cheek and an eye.
    head_yaw = yaw + pose.head_turn - 30.0 * math.sin(math.radians(yaw))
    radius_x, radius_y = HEAD_RADII
    origin_x, origin_y = round(center_x), round(center_y)
    _ears(canvas, head_yaw, pose, center_x=center_x, center_y=center_y, behind=True)
    eye_azimuth = 34.0
    eye_elevation = 2.0 + pose.head_nod
    eye_directions = [
        direction_vector(
            head_yaw + side * eye_azimuth + pose.eye_look_azimuth,
            eye_elevation + pose.eye_look_elevation,
        )
        for side in (-1, 1)
    ]
    sockets: list[set[tuple[int, int]]] = [set(), set()]
    rings: list[set[tuple[int, int]]] = [set(), set()]
    for x, y, normal in ellipsoid_pixels(center_x, center_y, radius_x, radius_y):
        world = view_to_world(*normal)
        elevation = math.degrees(math.asin(max(-1.0, min(1.0, world[1]))))
        azimuth = math.degrees(math.atan2(world[0], world[2]))
        row, column = y - origin_y, x - origin_x
        fleck = row % 3 == 0 and (column + (row // 3) * 2 + 1) % 4 == 0
        glyph = shade(FEATHER, normal, shift=-1 if fleck else 0)
        # the round facial disc: lavender, centered on where the face looks
        disc_azimuth = angle_difference(azimuth, head_yaw) * math.cos(math.radians(elevation))
        if (disc_azimuth / 62.0) ** 2 + ((elevation - 2.0) / 40.0) ** 2 <= 1.0 and abs(
            angle_difference(azimuth, head_yaw)
        ) < 90:
            glyph = shade(FACE_DISC, normal)
        for index, side in enumerate((-1, 1)):
            offset_azimuth = angle_difference(azimuth, head_yaw + side * eye_azimuth) * math.cos(
                math.radians(elevation)
            )
            offset_elevation = elevation - eye_elevation
            distance = (offset_azimuth / EYE_HALF_WIDTH) ** 2 + (
                offset_elevation / EYE_HALF_HEIGHT
            ) ** 2
            if distance <= 1.0 and abs(angle_difference(azimuth, head_yaw)) < 90:
                glyph = '6'
                sockets[index].add((x, y))
            elif distance <= 1.55 and abs(angle_difference(azimuth, head_yaw)) < 90:
                glyph = '2'
        if glyph in FEATHER and normal[2] < 0.3 and normal[0] > 0.3 and normal[1] < -0.1:
            glyph = 'h'
        elif (
            glyph in FEATHER and normal[2] < 0.42 and dot(normal, LIGHT) > 0.62 and normal[1] > 0.15
        ):
            glyph = 'g'
        canvas.set(x, y, glyph)
    for side in (
        -1,
        1,
    ):  # the "false face" owls wear on the back of the head: two pale watchful spots
        spot_x, spot_y, depth = project(
            direction_vector(head_yaw + 180.0 + side * 26.0, 2.0),
            center_x,
            center_y,
            radius_x,
            radius_y,
        )
        if depth > 0.4:
            cell_x, cell_y = round(spot_x - 0.5), round(spot_y - 0.5)
            canvas.bitmap(['.g.', '919', '.9.'], cell_x - 1, cell_y - 1)
    draw_stars(
        canvas,
        head_yaw,
        pose,
        HEAD_STARS,
        center_x=center_x,
        center_y=center_y,
        radii=HEAD_RADII,
        step=5,
    )
    draw_traces(
        canvas, head_yaw, pose, HEAD_TRACES, center_x=center_x, center_y=center_y, radii=HEAD_RADII
    )
    for index, style in enumerate((pose.eye_left, pose.eye_right)):
        center_screen = project(eye_directions[index], center_x, center_y, radius_x, radius_y)
        depth = center_screen[2]
        socket = sockets[index]
        if not socket or depth < 0.25:
            continue
        ys = [y for _, y in socket]
        top, bottom = min(ys), max(ys)
        lid_limit = top + (bottom - top + 1) * pose.eye_lid if pose.eye_lid > 0.0 else -99
        open_cells = {cell for cell in socket if cell[1] >= lid_limit}
        if pose.eye_lid >= 0.95:  # fully shut: a soft closed-eye arc on the disc
            open_cells, style, lid_limit = set(socket), 'closed', -99
        for x, y in socket:
            if y < lid_limit:
                canvas.set(x, y, '8' if y < lid_limit - 1 else '2')
        if open_cells and style in PROCEDURAL_EYES:
            _closed_eye(canvas, open_cells, style)
        elif open_cells and style in IRIS_STYLES:
            _iris(canvas, open_cells, IRIS_STYLES[style], pose)
        elif open_cells and style in EYE_GLYPHS:
            rows = EYE_GLYPHS[style]
            width = max(1, min(3, round(3 * depth * 1.1)))
            columns = {3: [0, 1, 2], 2: [0, 2], 1: [1]}[width]
            squashed = [''.join(row[column] for column in columns) for row in rows]
            left = round(center_screen[0] - width / 2.0)
            top_row = round(center_screen[1] - 2.5)
            canvas.bitmap(squashed, left, top_row, clip=open_cells)
    # beak
    beak_direction = direction_vector(head_yaw, -12.0 + pose.head_nod)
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
    _ears(canvas, head_yaw, pose, center_x=center_x, center_y=center_y, behind=False)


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
    if not facing_away and abs(math.cos(math.radians(yaw))) < 0.9:
        draw_tail(canvas, yaw, pose, center_x=body_x, center_y=body_y)
    if pose.feet:
        draw_feet(canvas, yaw, pose, center_x=body_x, bottom=round(body_y + BODY_RADII[1]))
    draw_body(canvas, yaw, pose, center_x=body_x, center_y=body_y)
    if facing_away:
        draw_tail(canvas, yaw, pose, center_x=body_x, center_y=body_y)
    wings_over_head = (
        math.cos(math.radians(yaw)) < 0.2
    )  # toward the viewer, the head stays in front
    if not wings_over_head:
        draw_wings_front(canvas, yaw, pose, center_x=body_x, center_y=body_y)
    draw_head(canvas, yaw, pose, center_x=head_x, center_y=head_y)
    if wings_over_head:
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
