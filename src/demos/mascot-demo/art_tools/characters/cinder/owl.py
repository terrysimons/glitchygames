"""Cinder: palette and drawing API for the 32x32 glyph-grid owl.

Design: a slim, tall ember owl, a phoenix that reboots. Crimson-ember feathers tipped with
charcoal (scalloped rows, heavier toward the hem), a glowing orange-gold belly with a small
Lucid-cyan power ring, a charcoal facial mask with two glowing ember eyes, a flame crest of five
wavering tongues, bright orange wings with charcoal feather tips, and a fan of charcoal-tipped
tail feathers with spark ends. Embers drift up around it. In the thinking emote it crumbles to
ash and re-forms from glowing embers.

Everything is a function of a yaw angle. The body and head are shaded ellipsoids lit from the
upper left, and every part (eyes, belly, wings, beak, crest) is placed on the sphere by angle,
so the eight directions come from one code path and cannot drift apart. The pipeline structure
(sheet format, pose model, wing code) follows Hertz's owl.py, which follows Nixie's; the drawing,
palette, flame crest, tail, eyes and ember effects are Cinder's own.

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

# glyph: (red, green, blue, alpha). Crimson-ember body, orange wings and belly, charcoal mask and tips.
PALETTE: dict[str, tuple[int, int, int, int]] = {
    '@': (255, 0, 255, 255),  # transparency key
    'o': (22, 8, 10, 255),  # outline
    # feather ramp, dark to light (crimson ember)
    '1': (52, 12, 14, 255),
    '2': (100, 22, 18, 255),
    '3': (156, 36, 22, 255),
    '4': (206, 60, 24, 255),
    '5': (240, 98, 34, 255),
    # eye socket and charcoal mask / feather tips (ash when lit)
    '6': (10, 6, 8, 255),  # socket
    '7': (36, 28, 32, 255),  # charcoal dark
    '8': (72, 60, 64, 255),  # charcoal mid
    '9': (96, 82, 84, 255),  # charcoal lit
    # belly ramp, dark to light (glowing coals)
    'a': (170, 46, 22, 255),
    'b': (228, 100, 32, 255),
    'e': (255, 160, 52, 255),
    'f': (255, 214, 112, 255),
    # wing ramp (bright orange, so wings separate from the crimson body)
    'k': (120, 26, 16, 255),
    'K': (196, 58, 20, 255),
    'n': (250, 120, 32, 255),
    'N': (255, 190, 72, 255),
    # small highlights
    'g': (255, 222, 186, 255),  # pale warm (specular fringe, Z, tears glint)
    'G': (255, 248, 232, 255),  # specular
    'h': (255, 132, 60, 255),  # warm rim
    # nickel (idea bulb base)
    'y': (176, 170, 174, 255),
    'Y': (96, 90, 98, 255),
    'Z': (236, 232, 238, 255),
    # flame
    'O': (255, 160, 36, 255),  # flame orange
    'P': (255, 220, 92, 255),  # flame yellow
    'Q': (255, 250, 206, 255),  # white-hot
    'R': (184, 56, 16, 255),  # dim ember
    'S': (192, 182, 178, 255),  # ash
    'H': (255, 120, 30, 60),  # glow near
    'I': (255, 120, 30, 28),  # glow far
    # Lucid cyan
    'c': (79, 227, 255, 255),
    'C': (214, 252, 255, 255),
    'd': (24, 110, 140, 255),
    # beak and feet (old gold)
    'B': (246, 196, 72, 255),
    't': (176, 120, 30, 255),
    # ground shadow
    'z': (0, 0, 0, 96),
    'x': (0, 0, 0, 48),
}

# Soft glyphs are not part of the silhouette: no outline is drawn around them.
SOFT_GLYPHS = frozenset('HIzx')

EYE_HALF_WIDTH = 22.0  # degrees of azimuth
EYE_HALF_HEIGHT = 27.0  # degrees of elevation
FEATHER = '12345'
FACE_DISC = '789'  # the charcoal mask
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
# Eye shapes drawn in the mask sockets (3 wide, 5 tall, centered): 'O' flame, 'P' hot, 'Q' white-hot.
# --------------------------------------------------------------------------------------
EYE_GLYPHS: dict[str, list[str]] = {
    'orb': ['.O.', 'OPO', 'OQO', 'OPO', '.O.'],
    'dot': ['...', '...', '.Q.', '...', '...'],
    'bar': ['...', '...', 'OPO', '...', '...'],
    'line': ['...', '...', '...', 'OOO', '...'],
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
# Names the pose and emote modules use for moods (kept from the shared pipeline's vocabulary).
EYE_GLYPHS.update({
    'sine': EYE_GLYPHS['orb'],  # calm, glowing orb
    'sine_fast': ['.O.', 'PQP', 'OQO', 'PQP', '.O.'],  # bright, excited
    'sine_slow': ['...', 'OOO', 'OPO', '.O.', '...'],  # half-lidded
    'sine_low': ['...', '.O.', 'OPO', '.O.', '...'],  # low, droopy
    'square': ['OOO', 'OPO', 'OQO', 'OPO', 'OOO'],  # wide, staring
    'square_fast': ['OPO', 'PQP', 'OQO', 'PQP', 'OPO'],
    'spike': ['OPO', 'PQP', 'PQP', 'PQP', 'OPO'],  # startled, white-hot
    'spike_fast': ['PQP', 'QQQ', 'PQP', 'QQQ', 'PQP'],
    'blip': ['...', '.P.', 'PQP', '.P.', '...'],  # a pinprick of heat
    'flat': EYE_GLYPHS['line'],
    'open': EYE_GLYPHS['orb'],
})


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
    eye_left: str = 'sine'  # an EYE_GLYPHS name, or '' for a dark socket
    eye_right: str = 'sine'
    eye_phase: float = 0.0  # unused by the ember eyes; kept so shared pose code still works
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
    gem: float = 0.7  # chest power-ring brightness 0..1
    tuft_lift: float = 0.0  # flame crest: pixels added to the tongue height (negative lowers)
    tail_phase: float = (
        0.0  # flame sway, tail ripple and drifting embers all loop with this (0..1 is one cycle)
    )
    embers: float = 1.0  # 0 none .. 1 full: drifting ember sparks around the owl
    tail_lift: float = 0.0  # tail pixels raised at the tip


# --------------------------------------------------------------------------------------
# Parts
# --------------------------------------------------------------------------------------
BODY_CENTER = (16.0, 20.6)
BODY_RADII = (4.7, 6.6)
HEAD_CENTER = (16.0, 11.8)
HEAD_RADII = (7.3, 6.0)


def scallop_cell(x: int, y: int, origin_x: int, origin_y: int, *, period: int = 4) -> bool:
    """True on the feather-tip row of a scalloped pattern; alternate rows are offset like roof tiles."""
    row = (y - origin_y) % period
    shift = (((y - origin_y) // period) % 2) * 2
    return row == period - 1 and (x - origin_x + shift) % 4 != 3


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


def draw_tail(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """A fan of four long tail feathers trailing away from the facing direction.

    Each feather is crimson at the root, flame orange in the middle and charcoal at the tip; the
    two middle feathers end in a spark (yellow, and Lucid cyan). The fan ripples like a flame
    (pose.tail_phase) and is seen end-on, fanned wide, from behind.
    """
    facing = direction_vector(yaw, 0)
    base_x = center_x - facing[0] * 2.4
    back_view = max(0.0, -facing[2])  # 1 seen from behind: the fan hangs over the rump
    base_y = center_y + 3.8 - 2.6 * back_view
    side_view = abs(facing[0])
    front_view = 1.0 - side_view
    travel = (-facing[0] * 0.95, 0.55 + 0.45 * front_view)
    ripple = (front_view, side_view)
    reach = (
        0.62 + 0.38 * side_view + 0.3 * back_view
    )  # seen from the front the tail is foreshortened
    feathers = ((-1.5, 6.5, 'o'), (-0.5, 9.0, 'c'), (0.5, 9.0, 'P'), (1.5, 6.5, 'o'))
    for strand, length, spark in feathers:
        length *= reach
        spread = strand * (1.0 + 1.2 * front_view)
        previous: tuple[int, int] | None = None
        steps = int(length * 2)
        for step in range(steps + 1):
            along = step / steps
            wave = (
                1.1
                * math.sin(2.0 * math.pi * (pose.tail_phase + 0.9 * along + strand * 0.15))
                * (0.3 + 0.7 * along)
            )
            x = base_x + travel[0] * length * along + ripple[0] * (wave + spread * along)
            y = (
                base_y
                + travel[1] * length * along
                + ripple[1] * (wave + strand * 1.0 * along)
                - pose.tail_lift * along
            )
            cell = (round(x - 0.5), round(y - 0.5))
            if cell != previous:
                glyph = '3' if along < 0.4 else ('O' if along < 0.7 else '7')
                if along > 0.92 and spark != 'o':
                    glyph = spark
                canvas.set(*cell, glyph)
                if (
                    back_view > 0.5
                ):  # from behind each feather is two pixels wide, and brighter than the body
                    canvas.set(cell[0] + 1, cell[1], 'O' if glyph == '3' else glyph)
                    if glyph == '3':
                        canvas.set(*cell, 'O')
                previous = cell


def draw_body(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """The torso: scalloped crimson feathers with charcoal tips, glowing belly, folded wings, power ring."""
    radius_x = BODY_RADII[0] + 0.4 * pose.breath
    radius_y = BODY_RADII[1] + 0.25 * pose.breath
    belly_direction = direction_vector(yaw, -6)
    belly_cos = math.cos(math.radians(36))
    back_azimuth = yaw + 180.0
    wing_centers = [yaw + 104.0, yaw - 104.0] if pose.wings == 'folded' else []
    origin_x, origin_y = round(center_x), round(center_y)
    for x, y, normal in ellipsoid_pixels(center_x, center_y, radius_x, radius_y):
        world = view_to_world(*normal)
        tipped = scallop_cell(x, y, origin_x, origin_y)
        glyph = shade(FEATHER, normal, shift=-2 if tipped else -1)
        if tipped and y >= origin_y + 1:
            glyph = '7' if dot(normal, LIGHT) < 0.45 else '8'  # charcoal tips toward the hem
        azimuth = math.degrees(math.atan2(world[0], world[2]))
        elevation = math.degrees(math.asin(max(-1.0, min(1.0, world[1]))))
        if dot(world, belly_direction) > belly_cos:
            glyph = shade(BELLY, normal, shift=-1 if tipped else 0)
            if tipped and y >= origin_y + 3:
                glyph = 'R'
        elif abs(angle_difference(azimuth, back_azimuth)) < 13.0 and -34.0 < elevation < 44.0:
            glyph = 'O' if (y - origin_y) % 3 == 0 else '5'  # a dashed ember streak down the spine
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
                    glyph = '8' if elevation < -48.0 else '7'  # charcoal wing tips
        canvas.set(x, y, glyph)
    # a zigzag hem of charcoal-tipped feathers along the bottom edge
    bottom = round(center_y + radius_y) - 1
    for column in range(round(center_x - radius_x) + 1, round(center_x + radius_x)):
        if (column - origin_x) % 2 == 0:
            canvas.set(column, bottom + 1, '7')
    draw_power_ring(canvas, yaw, pose, center_x=center_x, center_y=center_y)


def draw_power_ring(
    canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float
) -> None:
    """A small Lucid-cyan power-symbol ring (the reboot mark) on the chest, shown when it faces the viewer."""
    direction = direction_vector(yaw, -4)
    screen_x, screen_y, depth = project(
        direction, center_x, center_y + 0.6, BODY_RADII[0], BODY_RADII[1]
    )
    if depth < 0.45:
        return
    cell_x, cell_y = round(screen_x - 0.5), round(screen_y - 0.5)
    bright = pose.gem
    body = 'c' if bright > 0.35 else 'd'
    peak = 'C' if bright > 0.7 else body
    if depth < 0.8:  # three-quarter view: a thin vertical tick and arc
        canvas.set(cell_x, cell_y - 1, peak)
        canvas.set(cell_x, cell_y, body)
        canvas.set(cell_x, cell_y + 1, body)
        canvas.set(cell_x + 1, cell_y + 1, body)
    else:  # ring with the tick through its gap
        canvas.bitmap(
            [body + peak + body, body + '.' + body, '.' + body + '.'], cell_x - 1, cell_y - 1
        )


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
                glyph = '7'  # charcoal feather tips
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
                glyph = '7' if near else '1'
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


CREST_POSITIONS = (-0.9, -0.45, 0.0, 0.45, 0.9)
FLAME_HEIGHTS = (3.0, 4.5, 6.0, 4.5, 3.0)


def _flames(
    canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float, behind: bool
) -> None:
    """The flame crest: five tongues along the head's midline that sway and flicker with tail_phase."""
    radius_x, radius_y = HEAD_RADII
    facing_x = math.sin(math.radians(yaw))
    front_amount = abs(math.cos(math.radians(yaw)))
    for index, position in enumerate(CREST_POSITIONS):
        azimuth = yaw if position >= 0.0 else yaw + 180.0
        direction = direction_vector(azimuth, 90.0 - abs(position) * 56.0)
        base_x, base_y, depth = project(direction, center_x, center_y, radius_x, radius_y)
        if (depth < 0.0) != behind:
            continue
        height = max(2, round(FLAME_HEIGHTS[index] + pose.tuft_lift))
        base_x += (index - 2) * 1.3 * front_amount
        for step in range(height + 1):
            progress = step / height
            sway = (
                math.sin(2.0 * math.pi * pose.tail_phase + index * 1.7 - step * 0.6)
                * 1.2
                * progress
            )
            lean = -facing_x * 1.1 * progress + (index - 2) * 0.7 * front_amount * progress
            column = round(base_x + lean + sway - 0.5)
            row = max(1, round(base_y - 0.5) + 1 - step)
            if progress > 0.88:
                canvas.set(column, row, 'Q')
            elif progress > 0.6 or step == height - 1:
                canvas.set(column, row, 'P')
            else:
                canvas.set(column, row, 'O')
                canvas.set(column + 1, row, 'P')


def draw_head(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """Head: scalloped crimson feathers, charcoal mask with glowing ember eyes, beak, flame crest."""
    # The head turns about 28 degrees toward the viewer so side views still show a cheek and a screen.
    head_yaw = yaw + pose.head_turn - 28.0 * math.sin(math.radians(yaw))
    radius_x, radius_y = HEAD_RADII
    origin_x, origin_y = round(center_x), round(center_y)
    _flames(canvas, head_yaw, pose, center_x=center_x, center_y=center_y, behind=True)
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
        tipped = scallop_cell(x, y, origin_x, origin_y - 1, period=3) and elevation > 18.0
        glyph = shade(FEATHER, normal, shift=-2 if tipped else -1)
        azimuth = math.degrees(math.atan2(world[0], world[2]))
        nape = abs(angle_difference(azimuth, head_yaw + 180.0)) < 62.0 and elevation < 52.0
        if nape and scallop_cell(x, y, origin_x, origin_y, period=3):
            glyph = (
                '7' if dot(normal, LIGHT) < 0.4 else '8'
            )  # a charcoal-scalloped nape, so the back of the head reads
        for index, side in enumerate((-1, 1)):
            offset_azimuth = angle_difference(azimuth, head_yaw + side * eye_azimuth) * math.cos(
                math.radians(elevation)
            )
            offset_elevation = elevation - eye_elevation
            # an ellipse socket with a charcoal mask around it
            distance = (offset_azimuth / EYE_HALF_WIDTH) ** 2 + (
                offset_elevation / EYE_HALF_HEIGHT
            ) ** 2
            if distance <= 1.0 and world[2] * math.cos(math.radians(head_yaw)) > -2:
                glyph = '6'
                sockets[index].add((x, y))
            elif distance <= 2.1:
                glyph = (
                    '9'
                    if dot(normal, LIGHT) > 0.35
                    else ('8' if dot(normal, LIGHT) > -0.1 else '7')
                )
        rim = normal[2] < 0.42
        if glyph in FEATHER and normal[2] < 0.3 and normal[0] > 0.3 and normal[1] < -0.1:
            glyph = 'h'
        elif glyph in FEATHER and rim and dot(normal, LIGHT) > 0.62 and normal[1] > 0.15:
            glyph = 'g'
        canvas.set(x, y, glyph)
    # eyes: the glowing ember shapes, clipped to the open part of each socket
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
                canvas.set(
                    x, y, '2' if y < lid_limit - 1 else '1'
                )  # the lid is crimson feather, not mask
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
    _flames(canvas, head_yaw, pose, center_x=center_x, center_y=center_y, behind=False)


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


EMBER_COLUMNS = (5.0, 26.0, 8.0, 24.0)


def draw_embers(canvas: Canvas, pose: Pose) -> None:
    """Sparks drifting up beside the owl. They loop with tail_phase, burn from yellow to dim red,
    and only land on empty or glow cells, so they never cover the owl.
    """
    if pose.embers <= 0.05:
        return
    count = 2 if pose.embers < 0.6 else 4
    for index in range(count):
        progress = (pose.tail_phase + index / 4.0) % 1.0
        x = round(EMBER_COLUMNS[index] + 1.5 * math.sin(2.0 * math.pi * (progress + index * 0.37)))
        y = round(27.0 - 22.0 * progress)
        glyph = 'P' if progress < 0.3 else ('O' if progress < 0.65 else 'R')
        if canvas.get(x, y) in (KEY, 'H', 'I'):
            canvas.set(x, y, glyph)


def finalize_canvas(canvas: Canvas, pose: Pose | None = None) -> None:
    """Outline, halo and ground shadow. Call once, after any props have been drawn."""
    pose = pose or Pose()
    canvas.outline()
    canvas.halo(pose.glow)
    draw_embers(canvas, pose)
    draw_shadow(canvas, center_x=16.0 + pose.shadow_dx, scale=pose.shadow)


def owl_rows(direction: str, pose: Pose | None = None) -> list[str]:
    """Convenience: the finished frame as 32 strings."""
    return draw_owl(direction, pose).rows()
