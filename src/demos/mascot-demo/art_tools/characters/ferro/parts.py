"""Ferro: palette and drawing API for the 32x32 glyph-grid owl.

Design: a great horned owl, the biggest and most solid of the family. Dark iron-gray feathers
with an iron-filing texture (short dashes that follow field lines), two tall horn tufts tipped
magnet red and magnet blue, a tawny facial disc with a fierce dark brow and amber eyes, a
cream, barred chest with a small Lucid-cyan horseshoe magnet, warm gunmetal wings and a barred
fan tail. Loose iron filings hover around the head and a steel bolt sticks to one shoulder.

Everything is a function of a yaw angle. The body and head are shaded ellipsoids lit from the
upper left and every part (disc, eyes, beak, horns, wings, markings) is placed on the sphere
by angle, so the eight directions come from one code path and cannot drift apart. The structure
follows Hertz's parts module (same sheet format and pose model, itself from Nixie's); the
drawing is Ferro's own.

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

# glyph: (red, green, blue, alpha). Iron gray body, tawny face, amber eyes, red and blue poles.
PALETTE: dict[str, tuple[int, int, int, int]] = {
    '@': (255, 0, 255, 255),  # transparency key
    'o': (8, 8, 12, 255),  # outline
    # feather ramp, dark to light (cool iron gray)
    '1': (20, 22, 30, 255),
    '2': (38, 42, 54, 255),
    '3': (62, 68, 82, 255),
    '4': (94, 102, 118, 255),
    '5': (138, 148, 164, 255),
    # eye ring and facial disc (tawny): ring, rim, mid, lit
    '6': (22, 14, 12, 255),
    '7': (112, 66, 40, 255),
    '8': (192, 130, 78, 255),
    '9': (234, 188, 124, 255),
    # chest and belly ramp, dark to light (cream with tan)
    'a': (118, 92, 66, 255),
    'b': (170, 138, 100, 255),
    'e': (216, 192, 152, 255),
    'f': (244, 230, 200, 255),
    # wing ramp (warm gunmetal, so wings separate from the cool body)
    'k': (42, 34, 40, 255),
    'K': (74, 62, 68, 255),
    'n': (126, 108, 98, 255),
    'N': (184, 164, 140, 255),
    # small highlights
    'g': (196, 206, 224, 255),  # pale steel (filings, tears)
    'G': (246, 248, 255, 255),  # specular
    'h': (110, 134, 170, 255),  # cool rim
    # steel (bolt, bulb base)
    'y': (176, 182, 194, 255),
    'Y': (96, 100, 114, 255),
    'Z': (236, 238, 244, 255),
    # eyes: iris amber, iris deep, glint, pupil; S pale feather tip
    'O': (255, 200, 52, 255),
    'P': (232, 138, 22, 255),
    'Q': (255, 244, 176, 255),
    'R': (14, 8, 8, 255),
    'S': (206, 192, 164, 255),
    # field glow around the outline
    'H': (150, 180, 230, 56),
    'I': (150, 180, 230, 26),
    # Lucid cyan
    'c': (79, 227, 255, 255),
    'C': (214, 252, 255, 255),
    'd': (24, 110, 140, 255),
    # beak (dark horn gray)
    'B': (150, 144, 134, 255),
    't': (78, 72, 70, 255),
    # magnet poles: red (north) and blue (south), light and dark
    'D': (236, 52, 48, 255),
    'E': (140, 22, 32, 255),
    'F': (64, 120, 255, 255),
    'j': (26, 52, 168, 255),
    # ground shadow
    'z': (0, 0, 0, 96),
    'x': (0, 0, 0, 48),
}

# Soft glyphs are not part of the silhouette: no outline is drawn around them.
SOFT_GLYPHS = frozenset('HIzx')

EYE_AZIMUTH = 36.0  # degrees either side of the head's facing direction
EYE_HALF_WIDTH = 15.0  # degrees of azimuth
EYE_HALF_HEIGHT = 21.0  # degrees of elevation
FEATHER = '12345'
FACE_DISC = '789'
BELLY = 'abef'
WING = 'kKnN'
# Stamped eye bitmaps use O (pupil), P (deep iris) and Q (glint) as role letters; they are
# translated to these palette glyphs. Every other glyph is a literal palette color.
EYE_ROLES = {'O': 'R', 'P': 'P', 'Q': 'Q'}


# --------------------------------------------------------------------------------------
# Canvas
# --------------------------------------------------------------------------------------
class Canvas:
    """A 32x32 grid of glyphs. Out-of-range writes are ignored."""

    def __init__(self) -> None:
        self.grid = [[KEY] * SIZE for _ in range(SIZE)]
        self.head_anchor = (
            16.0,
            12.8,
        )  # where draw_owl put the head; finalize_canvas hangs the filings on it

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


# --------------------------------------------------------------------------------------
# Eye shapes drawn on the amber iris (3 wide, 5 tall, centered). O pupil, P deep iris, Q glint.
# --------------------------------------------------------------------------------------
EYE_GLYPHS: dict[str, list[str]] = {
    'open': ['...', 'QOO', 'OOO', '.OO', '...'],  # round pupil with a glint
    'wide': ['QOO', 'OOO', 'OOO', 'OOO', '...'],  # large pupil
    'dot': ['...', '...', '.O.', '...', '...'],  # a startled pinprick
    'bar': ['...', '...', 'OOO', '...', '...'],
    'line': ['...', '...', '...', 'OOO', '...'],  # a closed eye
    'plus': ['...', '.O.', 'OOO', '.O.', '...'],
    'x': ['O.O', '.O.', '.O.', '.O.', 'O.O'],
    'caret': ['...', '.O.', 'O.O', '...', '...'],
    'arc_up': ['...', '.O.', 'O.O', '...', '...'],
    'arc_down': ['...', '...', 'O.O', '.O.', '...'],
    'bang': ['.O.', '.O.', '.O.', '...', '.O.'],
    'question': ['OOO', '..O', '.O.', '...', '.O.'],
    'spiral': ['OOO', 'O.O', 'OO.', 'O..', 'OOO'],
    'star': ['.O.', 'OQO', '.O.', '...', '...'],
    'z': ['OOO', '.O.', 'O..', '...', '...'],
    'heart': ['...', 'O.O', 'OOO', '.O.', '...'],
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
    eye_left: str = 'open'  # an EYE_GLYPHS name, or '' for a blank iris
    eye_right: str = 'open'
    eye_phase: float = 0.0  # unused by Ferro's eyes; kept so modules share Pose with the family
    eye_lid: float = 0.0  # 0 open .. 1 closed (lid comes down from the top)
    eye_look_azimuth: float = 0.0  # degrees the eyes glance
    eye_look_elevation: float = 0.0
    brow: int = 0  # 0 neutral, 1 lowered (angry), -1 raised (sad: inner ends up)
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
    glow: float = 0.6  # outer field glow strength 0..1
    gem: float = 0.7  # chest magnet brightness 0..1
    tuft_lift: float = 0.0  # horns: pixels added to the horn height (negative lowers)
    tail_phase: float = 0.0  # the tail sways and the filings drift with this (0..1 is one cycle)
    tail_lift: float = 0.0  # tail pixels raised at the tip
    tail_sway: float = 1.3  # tail sway amplitude in pixels


# --------------------------------------------------------------------------------------
# Parts
# --------------------------------------------------------------------------------------
BODY_CENTER = (16.0, 21.4)
BODY_RADII = (6.8, 5.6)
HEAD_CENTER = (16.0, 12.8)
HEAD_RADII = (9.0, 6.2)
HORN_HEIGHT = 6.4
RED_SIDE = 1  # the owl's side (as seen when it faces the viewer: screen right) with the red pole


def filing_cell(x: int, y: int, origin_x: int, origin_y: int, *, period: int = 3) -> bool:
    """True on the iron-filing dashes: short bits of arcs that bow like magnetic field lines."""
    column = x - origin_x
    arc = round(2.0 * math.cos(column * 0.42))
    return ((y - origin_y) + arc) % period == 0 and (column + (y - origin_y)) % 3 != 0


def draw_shadow(canvas: Canvas, *, center_x: float, scale: float = 1.0) -> None:
    """Soft two-ring ground shadow in the last rows. Paints empty pixels only."""
    if scale <= 0.05:
        return
    for x, y, normal in ellipsoid_pixels(center_x, 30.8, 8.0 * scale, 1.9 * scale):
        canvas.set(x, y, 'z' if normal[2] > 0.55 else 'x', only_empty=True)


def draw_feet(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, bottom: int = 27) -> None:
    """Two feathered tan legs with pale talons. Toes point where the owl faces. Draw before the body."""
    facing = direction_vector(yaw, 0)
    lateral = (math.cos(math.radians(yaw)), 0.0, -math.sin(math.radians(yaw)))
    for side, lift, step in (
        (-1, pose.left_foot_lift, pose.left_foot_step),
        (1, pose.right_foot_lift, pose.right_foot_step),
    ):
        foot_x = center_x + lateral[0] * 2.8 * side + facing[0] * step
        foot_y = bottom + 0.4 - lift + lateral[2] * 0.9 * side + facing[2] * step * 0.5
        base_x, base_y = round(foot_x), round(foot_y)
        toe_x = round(foot_x + facing[0] * 2.0)
        toe_y = round(foot_y + facing[2] * 0.8)
        for offset in (-1, 0, 1):  # a wide feathered leg
            canvas.set(base_x + offset, base_y, '8')
            canvas.set(base_x + offset, base_y + 1, '9' if offset <= 0 else '8')
        canvas.set(toe_x, toe_y + 2, 'B')
        canvas.set(toe_x, toe_y + 3, 't')
        if abs(facing[0]) < 0.4:  # front or back view: a second toe
            canvas.set(base_x + 1, base_y + 2, 'B')
            canvas.set(base_x - 1, base_y + 2, 'B')


def draw_tail(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """A barred fan tail trailing away from the facing direction, with a pale tip.

    pose.tail_phase sways it. From behind it hangs below the body as a clear fan of dark and
    tan bars; from the side it streams back and down.
    """
    facing = direction_vector(yaw, 0)
    side_view = abs(facing[0])
    front_view = 1.0 - side_view
    back_amount = max(0.0, -facing[2])
    base_x = center_x - facing[0] * 2.6
    base_y = center_y + 2.4 + 1.0 * side_view + (0.8 if facing[2] >= 0 else -1.0 * back_amount)
    travel = (-facing[0] * 0.95, 0.75 + 0.25 * front_view)
    ripple = (front_view, side_view)
    length = 4.4 + 3.6 * side_view + 3.0 * back_amount * front_view
    steps = int(length * 2)
    for step in range(steps + 1):
        along = step / steps
        sway = pose.tail_sway * math.sin(2.0 * math.pi * pose.tail_phase) * along
        half_width = (1.5 + 0.9 * along) + (1.6 + 0.6 * along) * back_amount * front_view
        center_along_x = base_x + travel[0] * length * along + ripple[0] * sway
        center_along_y = (
            base_y + travel[1] * length * along + ripple[1] * sway - pose.tail_lift * along
        )
        bar = int(along * length / 1.6) % 2
        glyph = '2' if bar == 0 else 'N'
        if along > 0.93:
            glyph = 'S'
        reach = int(half_width)
        for offset in range(-reach, reach + 1):
            x = center_along_x + ripple[0] * offset
            y = center_along_y + ripple[1] * offset
            edge = abs(offset) >= reach
            canvas.set(
                math.floor(x), math.floor(y), '1' if edge else glyph
            )  # floor: round() would collide on halves


def draw_bolt(canvas: Canvas, yaw: float, *, center_x: float, center_y: float) -> None:
    """A little steel hex nut stuck to the owl's shoulder (fixed to the body, so it turns with it)."""
    direction = direction_vector(yaw + 62.0, 22.0)
    screen_x, screen_y, depth = project(direction, center_x, center_y, BODY_RADII[0], BODY_RADII[1])
    if depth < 0.25:
        return
    cell_x, cell_y = round(screen_x - 0.5), round(screen_y - 0.5)
    canvas.set(cell_x, cell_y, 'Z')
    canvas.set(cell_x + 1, cell_y, 'y')
    canvas.set(cell_x, cell_y + 1, 'y')
    canvas.set(cell_x + 1, cell_y + 1, 'Y')


def draw_body(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """The torso: filing-textured iron feathers, barred cream chest, folded wings, back markings."""
    radius_x = BODY_RADII[0] + 0.4 * pose.breath
    radius_y = BODY_RADII[1] + 0.25 * pose.breath
    belly_direction = direction_vector(yaw, -6)
    belly_cos = math.cos(math.radians(54))
    wing_centers = [yaw + 114.0, yaw - 114.0] if pose.wings == 'folded' else []
    origin_x, origin_y = round(center_x), round(center_y)
    for x, y, normal in ellipsoid_pixels(center_x, center_y, radius_x, radius_y):
        world = view_to_world(*normal)
        azimuth = math.degrees(math.atan2(world[0], world[2]))
        elevation = math.degrees(math.asin(max(-1.0, min(1.0, world[1]))))
        filings = 1 if filing_cell(x, y, origin_x, origin_y) else 0
        glyph = shade(FEATHER, normal, shift=filings)
        relative = angle_difference(azimuth, yaw)
        if abs(relative) > 118.0 and elevation > -50.0:
            # the back: pale mantle bars and a dark spine so it reads from behind
            if (x * 5 + y * 3) % 7 == 0:
                glyph = 'N'  # tawny mottling on the back
            if abs(angle_difference(azimuth, yaw + 180.0)) < 8.0:
                glyph = shade(FEATHER, normal, shift=-2)  # a dark spine
        if dot(world, belly_direction) > belly_cos:
            barred = -1 if (y - origin_y) % 3 == 0 else 0
            glyph = shade(BELLY, normal, shift=barred)
        for wing_center in wing_centers:
            taper = (elevation + 64.0) / 118.0
            if (
                taper > 0.0
                and abs(angle_difference(azimuth, wing_center)) <= 50.0 * math.sqrt(taper)
                and elevation < 52.0
            ):
                feather_line = int((elevation + 64.0) / 10.0) % 2 == 0 and elevation < 20.0
                glyph = shade(WING, normal, shift=-1 if feather_line else 0)
                if elevation < -34.0 and (x + y) % 2 == 0:
                    glyph = 'S' if elevation < -48.0 else 'N'
                elif (x * 3 + y * 5) % 11 == 0 and elevation > -30.0:
                    glyph = 'N'  # pale covert spots
        canvas.set(x, y, glyph)
    # a ragged hem along the bottom edge
    bottom = round(center_y + radius_y) - 1
    for column in range(round(center_x - radius_x) + 1, round(center_x + radius_x)):
        if (column - origin_x) % 2 == 0:
            canvas.set(column, bottom + 1, '2')
    draw_bolt(canvas, yaw, center_x=center_x, center_y=center_y)
    draw_chest_magnet(canvas, yaw, pose, center_x=center_x, center_y=center_y)


def draw_chest_magnet(
    canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float
) -> None:
    """A small horseshoe magnet in Lucid cyan on the chest, with red and blue pole tips."""
    direction = direction_vector(yaw, -2)
    screen_x, screen_y, depth = project(
        direction, center_x, center_y + 0.6, BODY_RADII[0], BODY_RADII[1]
    )
    if depth < 0.45:
        return
    cell_x, cell_y = round(screen_x - 0.5), round(screen_y - 0.5)
    bright = pose.gem
    body = 'c' if bright > 0.35 else 'd'
    peak = 'C' if bright > 0.7 else body
    if depth < 0.8:
        canvas.set(cell_x - 1, cell_y, body)
        canvas.set(cell_x, cell_y + 1, peak)
        canvas.set(cell_x + 1, cell_y, body)
    else:
        red_left = -RED_SIDE
        canvas.set(cell_x + 2 * red_left, cell_y - 1, 'D')
        canvas.set(cell_x - 2 * red_left, cell_y - 1, 'F')
        for offset, rise in ((-2, 0), (-1, 1), (0, 1), (1, 1), (2, 0)):
            canvas.set(cell_x + offset, cell_y + rise, peak if rise == 1 and offset == 0 else body)


def _spread_wing(
    canvas: Canvas, yaw: float, pose: Pose, side: int, *, center_x: float, center_y: float
) -> None:
    radians = math.radians(yaw)
    facing = (math.sin(radians), 0.0, math.cos(radians))
    lateral = (math.cos(radians) * side, 0.0, -math.sin(radians) * side)
    angle = math.radians(pose.wing_angle)
    up = (0.0, 1.0, 0.0)
    span, chord = pose.wing_span, pose.wing_chord * 1.4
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
                glyph = 'S'  # pale feather tips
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
                glyph = 'S' if near else '2'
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


def _horns(
    canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float, behind: bool
) -> None:
    """Two tall horn tufts tipped with the magnet poles: red on one side, blue on the other.

    The poles belong to the owl's sides, so a turned owl shows them on the matching sides.
    """
    radius_x, radius_y = HEAD_RADII
    facing_x = math.sin(math.radians(yaw))
    height = HORN_HEIGHT + pose.tuft_lift
    for side in (-1, 1):
        direction = direction_vector(yaw + side * 40.0, 64.0)
        base_x, base_y, depth = project(direction, center_x, center_y, radius_x, radius_y)
        if (depth < 0.0) != behind:
            continue
        outward = 1 if base_x >= center_x else -1
        # a horn leans outward from the front and leans along the head's turn from the side
        lean = outward * (1.2 + 0.8 * abs(math.cos(math.radians(yaw)))) - facing_x * 0.8
        red = side == RED_SIDE
        pole, pole_dark = ('D', 'E') if red else ('F', 'j')
        top = max(1, round(base_y - height))
        rows = max(2, round(base_y - top))
        for step in range(rows + 1):
            progress = step / rows
            horn_y = round(base_y - 0.5) - step
            if horn_y < 1:
                continue
            horn_x = base_x + lean * progress - 0.5
            half_width = (1.0 - progress) * 1.3 + 0.4
            left, right = round(horn_x - half_width), round(horn_x + half_width)
            for x in range(left, right + 1):
                glyph = '4' if x <= horn_x else '3'
                if progress > 0.5:
                    glyph = pole if x <= horn_x else pole_dark
                if step == rows:
                    glyph = pole
                canvas.set(x, horn_y, glyph)


def draw_head(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """Head: filing-textured feathers, tawny facial disc, brow, amber eyes, throat bib, beak, horns."""
    # The head turns about 28 degrees toward the viewer so side views still show a cheek and an eye.
    head_yaw = yaw + pose.head_turn - 28.0 * math.sin(math.radians(yaw))
    radius_x, radius_y = HEAD_RADII
    origin_x, origin_y = round(center_x), round(center_y)
    _horns(canvas, head_yaw, pose, center_x=center_x, center_y=center_y, behind=True)
    eye_elevation = 4.0 + pose.head_nod
    eye_directions = [
        direction_vector(
            head_yaw + side * EYE_AZIMUTH + pose.eye_look_azimuth,
            eye_elevation + pose.eye_look_elevation,
        )
        for side in (-1, 1)
    ]
    sockets: list[set[tuple[int, int]]] = [set(), set()]
    for x, y, normal in ellipsoid_pixels(center_x, center_y, radius_x, radius_y):
        world = view_to_world(*normal)
        elevation = math.degrees(math.asin(max(-1.0, min(1.0, world[1]))))
        azimuth = math.degrees(math.atan2(world[0], world[2]))
        filings = 1 if filing_cell(x, y, origin_x, origin_y, period=4) else 0
        glyph = shade(FEATHER, normal, shift=filings)
        relative = angle_difference(azimuth, head_yaw)
        if abs(relative) > 120.0 and -34.0 < elevation < -4.0:
            glyph = shade(FACE_DISC, normal)  # a tan collar at the nape
        # the facial disc: a rounded rectangle of tawny feathers with a dark rim
        disc = (abs(relative) / 72.0) ** 2.4 + (abs(elevation - 3.0) / 54.0) ** 2.4
        if disc <= 1.0 and abs(relative) < 90.0:
            glyph = shade(FACE_DISC, normal, shift=1)
            if disc > 0.85:
                glyph = '7'
        # the cream throat bib under the beak
        if abs(relative) < 30.0 and elevation < -26.0:
            glyph = shade(BELLY, normal, shift=1)
        for index, side in enumerate((-1, 1)):
            offset_azimuth = angle_difference(azimuth, head_yaw + side * EYE_AZIMUTH) * math.cos(
                math.radians(elevation)
            )
            offset_elevation = elevation - eye_elevation
            distance = (
                abs(offset_azimuth / EYE_HALF_WIDTH) ** 3
                + abs(offset_elevation / EYE_HALF_HEIGHT) ** 3
            )
            if distance <= 1.0 and abs(relative) < 100.0:
                glyph = 'P' if offset_elevation > 4.0 else 'O'
                sockets[index].add((x, y))
            elif distance <= 1.9 and abs(relative) < 100.0:
                glyph = '6'
        rim = normal[2] < 0.42
        if glyph in FEATHER and normal[2] < 0.3 and normal[0] > 0.3 and normal[1] < -0.1:
            glyph = 'h'
        elif glyph in FEATHER and rim and dot(normal, LIGHT) > 0.62 and normal[1] > 0.15:
            glyph = 'g'
        canvas.set(x, y, glyph)
    # eyes: pupil, lids, expression shapes and the fierce brow
    for index, glyph_name in enumerate((pose.eye_left, pose.eye_right)):
        center_screen = project(eye_directions[index], center_x, center_y, radius_x, radius_y)
        depth = center_screen[2]
        socket = sockets[index]
        if not socket or depth < 0.3:
            continue
        ys = [y for _, y in socket]
        xs = [x for x, _ in socket]
        top, bottom = min(ys), max(ys)
        lid_limit = top + (bottom - top + 1) * pose.eye_lid if pose.eye_lid > 0.0 else -99
        open_cells = {cell for cell in socket if cell[1] >= lid_limit}
        for x, y in socket:
            if y < lid_limit:
                canvas.set(x, y, '6')
        if glyph_name in EYE_GLYPHS:
            rows = EYE_GLYPHS[glyph_name]
            squash = max(1, min(3, round(3 * depth * 1.1)))
            columns = {3: [0, 1, 2], 2: [0, 2], 1: [1]}[squash]
            squashed = [''.join(row[column] for column in columns) for row in rows]
            squashed = [row.translate(str.maketrans(EYE_ROLES)) for row in squashed]
            left = round(center_screen[0] - squash / 2.0)
            top_row = round(center_screen[1] - 2.5)
            canvas.bitmap(squashed, left, top_row, clip=open_cells)
        # the brow: a dark bar above the eye; inner end low when angry, high when sad
        inner = 1 if index == 0 else -1  # screen direction toward the beak
        center_x_eye = (min(xs) + max(xs)) / 2.0
        for x in range(min(xs) - 1, max(xs) + 2):
            drop = 0
            toward_inner = (x - center_x_eye) * inner
            if pose.brow > 0 and toward_inner > 0:
                drop = 1
            if pose.brow < 0 and toward_inner > 0:
                drop = -1
            if pose.brow < 0 and toward_inner <= 0:
                drop = 0
            canvas.set(x, top - 1 + drop, '6')
            if pose.brow > 0 and toward_inner > 1.5:
                canvas.set(x, top - 1 + drop - 1, '7')
    # beak
    beak_direction = direction_vector(head_yaw, -13.0 + pose.head_nod)
    base_x, base_y, depth = project(beak_direction, center_x, center_y, radius_x, radius_y)
    if depth > 0.15:
        cell_x, cell_y = round(base_x - 0.5), round(base_y - 0.5)
        if depth > 0.7:  # facing the viewer: a two-pixel beak
            canvas.set(cell_x, cell_y, 'B')
            canvas.set(cell_x - 1, cell_y, 'B')
            canvas.set(cell_x, cell_y + 1, 't')
            canvas.set(cell_x - 1, cell_y + 1, 't')
        else:  # three-quarter or profile: a little hooked wedge pointing outward
            outward = 1 if base_x >= center_x else -1
            canvas.set(cell_x, cell_y, 'B')
            canvas.set(cell_x + outward, cell_y, 'B')
            canvas.set(cell_x, cell_y + 1, 't')
            if depth < 0.45:
                canvas.set(cell_x + outward * 2, cell_y + 1, 't')
        for gap in range(pose.beak_open):
            canvas.set(cell_x, cell_y + 2 + gap, 'o')
            canvas.set(cell_x - 1, cell_y + 2 + gap, 'o')
    _horns(canvas, head_yaw, pose, center_x=center_x, center_y=center_y, behind=False)


FILING_ANCHORS = ((-11, 4), (-12, 9), (-9, -1), (11, 4), (12, 9), (9, -1))


def draw_filings(canvas: Canvas, pose: Pose, *, center_x: float, center_y: float) -> None:
    """Loose iron filings hovering around the head, drawn after the outline so they stay single pixels."""
    for index, (anchor_x, anchor_y) in enumerate(FILING_ANCHORS):
        phase = pose.tail_phase + index / 6.0
        wobble_x = round(math.sin(2.0 * math.pi * phase))
        wobble_y = round(math.cos(2.0 * math.pi * phase))
        x = round(center_x) + anchor_x + wobble_x
        y = round(center_y) + anchor_y + wobble_y
        if canvas.get(x, y) in (KEY, 'H', 'I', 'z', 'x'):
            canvas.set(x, y, 'g' if index % 2 == 0 else 'y')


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
    canvas.head_anchor = (head_x, head_y)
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
    """Outline, field glow, ground shadow and filings. Call once, after any props have been drawn."""
    pose = pose or Pose()
    canvas.outline()
    canvas.halo(pose.glow)
    draw_shadow(canvas, center_x=16.0 + pose.shadow_dx, scale=pose.shadow)
    head_x, head_y = canvas.head_anchor
    draw_filings(canvas, pose, center_x=head_x, center_y=head_y)


def owl_rows(direction: str, pose: Pose | None = None) -> list[str]:
    """Convenience: the finished frame as 32 strings."""
    return draw_owl(direction, pose).rows()
