"""Triode: palette and drawing API for the 32x32 glyph-grid owl.

Design: a tall, slim owl shaped like a vacuum tube. Three stacked zones are the tube's parts: a
polished nickel plate as the head and crown (with a three-pronged crest, the three electrodes),
a fine wire-grid pattern on the chest, and a warm amber filament core glowing low in the belly.
Smoky glass gray feathers, nickel pins for feet, pale cyan eye glow, Lucid cyan pips.

Everything is a function of a yaw angle. The body and head are shaded ellipsoids lit from the
upper left, and every part (eyes, grid, filament, wings, beak, crest) is placed on the sphere by
angle, so the eight directions come from one code path and cannot drift apart.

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

# glyph: (red, green, blue, alpha). 39 entries, magenta key included.
PALETTE: dict[str, tuple[int, int, int, int]] = {
    '@': (255, 0, 255, 255),  # transparency key
    'o': (10, 12, 24, 255),  # outline
    # smoky glass feather ramp, dark to light (body)
    '1': (30, 30, 42, 255),
    '2': (50, 50, 66, 255),
    '3': (76, 76, 96, 255),
    '4': (108, 108, 130, 255),
    '5': (148, 150, 172, 255),
    # facial disc and eye sockets (dark steel)
    '6': (8, 12, 22, 255),  # eye socket, vacuum black
    '7': (22, 28, 42, 255),  # socket rim
    '8': (44, 52, 72, 255),  # facial disc shadow, eyelid
    '9': (74, 86, 110, 255),  # facial disc lit
    # amber filament ramp, dark to light (belly core)
    'a': (124, 56, 18, 255),
    'b': (204, 104, 24, 255),
    'e': (248, 168, 50, 255),
    'f': (255, 226, 140, 255),
    # steel wing plate ramp, dark to light
    'k': (38, 46, 66, 255),
    'K': (72, 84, 110, 255),
    'n': (114, 128, 154, 255),
    'N': (176, 190, 212, 255),
    # polished nickel ramp (head, crown, pins), dark to light, then specular
    'Y': (66, 74, 96, 255),
    'y': (108, 120, 144, 255),
    'Z': (156, 168, 190, 255),
    'g': (202, 212, 228, 255),
    'G': (246, 250, 255, 255),
    # glass rim
    'h': (92, 208, 232, 255),  # cyan reflected rim
    # eye glow: pale cyan filament
    'O': (96, 226, 255, 255),
    'P': (178, 246, 255, 255),
    'Q': (255, 255, 255, 255),
    'R': (24, 112, 146, 255),  # deep eye glow
    'S': (20, 52, 72, 255),  # unlit filament
    'H': (150, 230, 255, 56),  # halo near
    'I': (150, 230, 255, 26),  # halo far
    # Lucid cyan
    'c': (79, 227, 255, 255),
    'C': (214, 252, 255, 255),
    'd': (24, 110, 140, 255),
    # beak (brass)
    'B': (240, 178, 62, 255),
    't': (170, 110, 30, 255),
    # ground shadow
    'z': (0, 0, 0, 96),
    'x': (0, 0, 0, 48),
}

# Soft glyphs are not part of the silhouette: no outline is drawn around them.
SOFT_GLYPHS = frozenset('HIzx')

EYE_HALF_WIDTH = 24.0  # degrees of azimuth
EYE_HALF_HEIGHT = 33.0  # degrees of elevation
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
# Eye glyphs: 3 wide, 5 tall; 'O' filament, 'P' hot, 'Q' white hot, '.' unlit.
# --------------------------------------------------------------------------------------
EYE_GLYPHS: dict[str, list[str]] = {
    # the idle numeral: a zero with a hot heart
    '0': ['OPO', 'O.O', 'OQO', 'O.O', 'OPO'],
    'open': ['OPO', 'O.O', 'OQO', 'O.O', 'OPO'],
    'dot': ['...', '...', '.Q.', '...', '...'],
    'bar': ['...', '...', 'OPO', '...', '...'],
    'line': ['...', '...', '...', 'OOO', '...'],
    '1': ['.PO', '.O.', '.O.', '.O.', '.PO'],
    '8': ['OPO', 'O.O', 'OPO', 'O.O', 'OPO'],
    '7': ['OPO', '..O', '.O.', '.O.', '.O.'],
    '3': ['OPO', '..O', 'OPO', '..O', 'OPO'],
    'plus': ['...', '.O.', 'OQO', '.O.', '...'],
    'x': ['O.O', '.P.', '.Q.', '.P.', 'O.O'],
    'caret': ['...', '.P.', 'O.O', '...', '...'],
    'arc_up': ['...', '.O.', 'P.P', '...', '...'],
    'arc_down': ['...', '...', 'P.P', '.O.', '...'],
    'heart': ['...', 'PO.'[::-1] + '', 'OQO', '.O.', '...'],
    'bang': ['.O.', '.O.', '.P.', '...', '.Q.'],
    'question': ['OPO', '..O', '.O.', '...', '.Q.'],
    'spiral': ['OOO', 'O.O', 'OQ.', 'O..', 'OOO'],
    'star': ['.P.', 'OQO', '.P.', '...', '...'],
    'z': ['OOO', '.O.', 'O..', '...', '...'],
}
EYE_GLYPHS['heart'] = ['...', 'O.O', 'PQP', '.O.', '...']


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
    eye_left: str = '0'  # EYE_GLYPHS name, or '' for a dark socket
    eye_right: str = '0'
    eye_lid: float = 0.0  # 0 open .. 1 closed (lid comes down from the top)
    eye_look_azimuth: float = 0.0  # degrees the eyes glance
    eye_look_elevation: float = 0.0
    beak_open: int = 0  # pixels of lower beak shown
    wings: str = 'folded'  # 'folded', 'spread' or 'none'
    wing_angle: float = 20.0  # spread wings: degrees above horizontal (negative = down)
    wing_span: float = 12.0  # spread wings: length in pixels
    wing_chord: float = 6.0
    left_foot_lift: int = 0
    right_foot_lift: int = 0
    left_foot_step: float = 0.0  # foot offset along the facing direction (pixels)
    right_foot_step: float = 0.0
    feet: bool = True
    shadow: float = 1.0  # 0 none .. 1 full; smaller shadows read as height
    shadow_dx: int = 0
    glow: float = 0.6  # outer halo strength 0..1
    gem: float = 0.7  # chest gem brightness 0..1
    tuft_lift: float = 0.0  # ear tufts: pixels they are raised (negative lowers)


# --------------------------------------------------------------------------------------
# Parts
# --------------------------------------------------------------------------------------
BODY_CENTER = (16.0, 21.2)
BODY_RADII = (6.4, 7.6)
HEAD_CENTER = (16.0, 11.0)
HEAD_RADII = (7.2, 5.9)
NICKEL = 'YyZgG'


def draw_shadow(canvas: Canvas, *, center_x: float, scale: float = 1.0) -> None:
    """Soft two-ring ground shadow in the last rows. Paints empty pixels only."""
    if scale <= 0.05:
        return
    for x, y, normal in ellipsoid_pixels(center_x, 30.8, 6.5 * scale, 1.9 * scale):
        canvas.set(x, y, 'z' if normal[2] > 0.55 else 'x', only_empty=True)


def draw_feet(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, bottom: int = 29) -> None:
    """Two nickel tube pins with short toes pointing where the owl faces. Draw before the body."""
    facing = direction_vector(yaw, 0)
    lateral = (math.cos(math.radians(yaw)), 0.0, -math.sin(math.radians(yaw)))
    for side, lift, step in (
        (-1, pose.left_foot_lift, pose.left_foot_step),
        (1, pose.right_foot_lift, pose.right_foot_step),
    ):
        foot_x = center_x + lateral[0] * 2.4 * side + facing[0] * step
        foot_y = bottom - 0.2 - lift + lateral[2] * 0.9 * side + facing[2] * step * 0.5
        base_x, base_y = round(foot_x), round(foot_y)
        toe_x = round(foot_x + facing[0] * 2.0)
        toe_y = round(foot_y + facing[2] * 0.8)
        canvas.set(base_x, base_y, 'g')
        canvas.set(base_x - 1 if facing[0] <= 0.3 else base_x, base_y, 'Z')
        canvas.set(toe_x, toe_y, 'g')
        canvas.set(toe_x, toe_y, 'y')
        if abs(facing[0]) < 0.4:  # front or back view: a second toe
            canvas.set(base_x + 1, base_y, 'Z')


def draw_tail(canvas: Canvas, yaw: float, *, center_x: float, center_y: float) -> None:
    """Three tail feathers on the side away from the facing direction."""
    facing = direction_vector(yaw, 0)
    base_x = center_x - facing[0] * 4.0
    base_y = center_y + 5.5
    tip_x = base_x - facing[0] * 2.5
    tip_y = base_y + 1.8
    for offset, glyph in ((-1, '2'), (0, '3'), (1, '2')):
        canvas.line(
            round(base_x + offset), round(base_y), round(tip_x + offset * 1.4), round(tip_y), glyph
        )
    canvas.set(round(tip_x), round(tip_y), 'c')  # a drop of Lucid cyan at the tail tip


def body_pixels(
    center_x: float, center_y: float, radius_x: float, radius_y: float
) -> Iterator[tuple[int, int, Vector]]:
    """A tapering ellipsoid: widest at the shoulders, 22 percent narrower at the foot."""
    for y in range(math.floor(center_y - radius_y), math.ceil(center_y + radius_y) + 1):
        v = (center_y - (y + 0.5)) / radius_y
        if abs(v) > 1.0:
            continue
        effective_x = radius_x * (0.78 + 0.22 * (v + 1.0) / 2.0)
        for x in range(math.floor(center_x - effective_x), math.ceil(center_x + effective_x) + 1):
            u = (x + 0.5 - center_x) / effective_x
            squared = u * u + v * v
            if squared <= 1.0:
                yield x, y, (u, v, math.sqrt(1.0 - squared))


FILAMENT_CENTER_V = -0.42
FILAMENT_HALF_V = 0.34
FILAMENT_HALF_AZIMUTH = 40.0


def draw_body(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """The torso: smoky feathers, wire-grid chest, amber filament core, folded wings, cyan pip."""
    radius_x = BODY_RADII[0] + 0.45 * pose.breath
    radius_y = BODY_RADII[1] + 0.25 * pose.breath
    wing_centers = [yaw + 104.0, yaw - 104.0] if pose.wings == 'folded' else []
    origin_x, origin_y = round(center_x), round(center_y)
    for x, y, normal in body_pixels(center_x, center_y, radius_x, radius_y):
        world = view_to_world(*normal)
        meshed = -1 if mesh_cell(x, y, origin_x, origin_y) else 0
        glyph = shade(FEATHER, normal, shift=meshed - 1)
        azimuth = math.degrees(math.atan2(world[0], world[2]))
        elevation = math.degrees(math.asin(max(-1.0, min(1.0, world[1]))))
        facing_delta = angle_difference(azimuth, yaw)
        screen_v = (center_y - (y + 0.5)) / radius_y
        lit = dot(normal, LIGHT)
        # chest grid: wire mesh wrapped around the front of the body
        if abs(facing_delta) < 58.0 and -0.05 < screen_v < 0.82:
            lateral = math.sin(math.radians(facing_delta)) * radius_x
            column_wire = (lateral + 30.0) % 3.0 < 1.0
            row_wire = (y - origin_y) % 3 == 0
            if column_wire or row_wire:
                glyph = 'y' if lit > 0.35 else 'Y'
            else:
                glyph = shade('12', normal)
        # filament core: an amber oval low in the belly, hottest in the middle
        offset_v = (screen_v - FILAMENT_CENTER_V) / FILAMENT_HALF_V
        offset_a = facing_delta / FILAMENT_HALF_AZIMUTH
        radial = offset_v * offset_v + offset_a * offset_a
        if radial <= 1.0 and abs(facing_delta) < 70.0:
            heat = (1.0 - radial**0.8) * (0.55 + 0.7 * pose.gem) + 0.1
            glyph = pick('abef', heat)
            if abs(facing_delta) < 7.0 and pose.gem > 0.45 and radial < 0.8:
                glyph = 'f' if pose.gem > 0.75 else 'e'
        elif radial <= 1.55 and abs(facing_delta) < 80.0:
            glyph = 'Y' if lit < 0.4 else 'y'  # nickel frame around the glass window
        for wing_center in wing_centers:
            taper = (elevation + 64.0) / 118.0
            if (
                taper > 0.0
                and abs(angle_difference(azimuth, wing_center)) <= 46.0 * math.sqrt(taper)
                and elevation < 52.0
            ):
                feather_line = int((elevation + 64.0) / 10.0) % 2 == 0 and elevation < 20.0
                glyph = shade(WING, normal, shift=-1 if feather_line else 0)
                if elevation < -34.0 and (x + y) % 2 == 0:
                    glyph = 'e' if elevation < -48.0 else 'N'
        canvas.set(x, y, glyph)
    draw_chest_gem(canvas, yaw, pose, center_x=center_x, center_y=center_y)


def draw_chest_gem(
    canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float
) -> None:
    """A Lucid-cyan indicator pip at the top of the chest grid, shown when the chest faces the viewer."""
    gem_direction = direction_vector(yaw, 38)
    screen_x, screen_y, depth = project(
        gem_direction, center_x, center_y, BODY_RADII[0], BODY_RADII[1]
    )
    if depth < 0.55:
        return
    cell_x, cell_y = round(screen_x - 0.5), round(screen_y - 0.5)
    bright = pose.gem
    heart = 'C' if bright > 0.7 else ('c' if bright > 0.35 else 'd')
    arms = 'c' if bright > 0.35 else 'd'
    canvas.set(cell_x, cell_y, heart)
    if depth > 0.8:
        canvas.set(cell_x - 1, cell_y, arms)
        canvas.set(cell_x + 1, cell_y, arms)


def _spread_wing(
    canvas: Canvas, yaw: float, pose: Pose, side: int, *, center_x: float, center_y: float
) -> None:
    """One spread wing as a paddle in screen space, so it keeps its width from every direction.

    The leading edge runs from the shoulder to the tip (projected from 3D, so the stroke angle
    and sweep follow the facing direction); the chord is then laid perpendicular to that edge on
    the trailing side, at full width, instead of being foreshortened. The trailing edge has
    fingered primaries and amber feather tips.
    """
    radians = math.radians(yaw)
    facing = (math.sin(radians), 0.0, math.cos(radians))
    lateral = (math.cos(radians) * side, 0.0, -math.sin(radians) * side)
    angle = math.radians(pose.wing_angle)
    span, chord = pose.wing_span, pose.wing_chord
    shoulder = tuple(lateral[i] * 4.4 + (0.0, 3.4, 0.0)[i] for i in range(3))
    tip_direction = tuple(
        lateral[i] * math.cos(angle) + (0.0, 1.0, 0.0)[i] * math.sin(angle) for i in range(3)
    )
    sweep = 1.5 + 0.3 * span + 2.0 * abs(math.sin(radians))
    tip = tuple(shoulder[i] + tip_direction[i] * span - facing[i] * sweep for i in range(3))
    shoulder_x, shoulder_y, _ = world_to_view(*shoulder)
    tip_x, tip_y, _ = world_to_view(*tip)
    shoulder_screen = (center_x + shoulder_x, center_y - shoulder_y)
    edge = (tip_x - shoulder_x, -(tip_y - shoulder_y))
    # keep the whole wing inside the frame (one pixel of margin plus the outline)
    reach_x = shoulder_screen[0] + edge[0]
    if reach_x < 2.0 or reach_x > 29.0:
        limit = 2.0 if reach_x < 2.0 else 29.0
        factor = (limit - shoulder_screen[0]) / edge[0]
        edge = (edge[0] * factor, edge[1] * (0.5 + 0.5 * factor))
    edge_length = max(math.hypot(*edge), 1e-6)
    perpendicular = (-edge[1] / edge_length, edge[0] / edge_length)
    trailing = (-math.sin(radians), 0.8)
    if perpendicular[0] * trailing[0] + perpendicular[1] * trailing[1] < 0:
        perpendicular = (-perpendicular[0], -perpendicular[1])
    fingers = max(3, int(edge_length / 2.4))
    steps_u = max(10, int(edge_length * 3))
    steps_v = max(8, int(chord * 3))
    for step_u in range(steps_u + 1):
        u = step_u / steps_u
        finger_phase = (u * fingers) % 1.0
        reach = 1.0 if finger_phase < 0.6 or u < 0.3 else 0.72
        local_chord = chord * (1.0 - 0.5 * u * u)
        for step_v in range(steps_v + 1):
            v = step_v / steps_v
            if v > reach:
                continue
            along_x = shoulder_screen[0] + edge[0] * u + perpendicular[0] * local_chord * v
            along_y = shoulder_screen[1] + edge[1] * u + perpendicular[1] * local_chord * v
            if v < 0.16:
                glyph = 'N'
            elif v < 0.46:
                glyph = 'n'
            elif v < 0.78:
                glyph = 'K'
            else:
                glyph = 'k'
            if v > 0.5 and finger_phase > 0.52 and u > 0.3:
                glyph = 'k'  # shadow line between primaries
            if v > 0.86 and finger_phase < 0.5 and u > 0.3:
                glyph = 'e'  # amber feather tips
            canvas.set(round(along_x - 0.5), round(along_y - 0.5), glyph)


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
            _spread_wing(canvas, yaw, pose, side, center_x=center_x, center_y=center_y)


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
            _spread_wing(canvas, yaw, pose, side, center_x=center_x, center_y=center_y)


def _crest_prong(
    canvas: Canvas, yaw: float, side: int, pose: Pose, *, center_x: float, center_y: float
) -> None:
    """One of the three electrode prongs of the crest: side -1, 0 (center, tallest) or 1.

    Prongs stand on the crown at fixed screen heights; their spacing follows the head's yaw
    (wide from the front, stacked in profile). `pose.tuft_lift` shortens them (negative) or
    lengthens them (positive).
    """
    radians = math.radians(yaw)
    spread = math.cos(radians)
    column = round(
        center_x
        + side * 3.3 * spread
        + math.sin(radians) * (1.0 if side == 0 else 0.0) * 0.0
        + math.sin(radians) * side * 1.2
        - 0.5
    )
    if side == 0:
        column = round(center_x + math.sin(radians) * 0.6 - 0.5)
    offset = (column + 0.5 - center_x) / HEAD_RADII[0]
    crown_y = center_y - HEAD_RADII[1] * math.sqrt(max(0.0, 1.0 - offset * offset))
    height = max(1, round((3.0 if side == 0 else 3.0) + pose.tuft_lift))
    canvas.set(column, round(crown_y), 'Y')
    for step in range(1, height + 1):
        row = round(crown_y) - step
        lean = side * (step // 3) if spread > 0.3 else 0
        canvas.set(column + lean, row, 'Z' if step < height else 'e')
        canvas.set(column + lean + 1, row, 'y' if step < height else 'f')
    if side == 0 and height >= 3:
        canvas.set(column, round(crown_y) - height, 'f')


def draw_head(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """Nickel plate head: crest, seam, dark facial disc, cyan filament eyes, brass beak."""
    # The head turns about 28 degrees toward the viewer so side views still show a cheek and eye.
    head_yaw = yaw + pose.head_turn - 28.0 * math.sin(math.radians(yaw))
    radius_x, radius_y = HEAD_RADII
    for side in (-1, 0, 1):
        _crest_prong(canvas, head_yaw, side, pose, center_x=center_x, center_y=center_y)
    eye_azimuth = 28.0
    eye_elevation = 2.0 + pose.head_nod
    eye_directions = [
        direction_vector(
            head_yaw + side * eye_azimuth + pose.eye_look_azimuth,
            eye_elevation + pose.eye_look_elevation,
        )
        for side in (-1, 1)
    ]
    face_centers = [
        direction_vector(head_yaw + side * 24.0, 0.0 + pose.head_nod) for side in (-1, 1)
    ]
    face_centers.append(direction_vector(head_yaw, -12.0 + pose.head_nod))
    sockets: list[set[tuple[int, int]]] = [set(), set()]
    for x, y, normal in ellipsoid_pixels(center_x, center_y, radius_x, radius_y):
        world = view_to_world(*normal)
        elevation = math.degrees(math.asin(max(-1.0, min(1.0, world[1]))))
        light = dot(normal, LIGHT)
        glyph = shade(NICKEL, normal, shift=-1)
        if light > 0.9:
            glyph = 'G'
        if 51.0 < elevation < 57.0:
            glyph = 'Y' if light < 0.6 else 'Z'  # crown seam
        if elevation < -48.0:
            glyph = 'Y' if light < 0.5 else 'y'  # neck ring
        elif elevation > -48.0 and not (51.0 < elevation < 57.0):
            if (
                any(dot(world, center) > math.cos(math.radians(32.0)) for center in face_centers)
                and elevation < 50.0
            ):
                glyph = pick(FACE_DISC, 0.2 + 0.8 * max(0.0, light))
            azimuth = math.degrees(math.atan2(world[0], world[2]))
            for index, side in enumerate((-1, 1)):
                offset_azimuth = angle_difference(
                    azimuth, head_yaw + side * eye_azimuth
                ) * math.cos(math.radians(elevation))
                offset_elevation = elevation - eye_elevation
                distance = (offset_azimuth / EYE_HALF_WIDTH) ** 2 + (
                    offset_elevation / EYE_HALF_HEIGHT
                ) ** 2
                if distance <= 1.0 and world[2] * math.cos(math.radians(head_yaw)) > -2:
                    glyph = '6'
                    sockets[index].add((x, y))
                elif distance <= 1.45:
                    glyph = '7'
        canvas.set(x, y, glyph)
    # eyes: filament glyph squashed by foreshortening, clipped to the socket
    for index, glyph_name in enumerate((pose.eye_left, pose.eye_right)):
        center_screen = project(eye_directions[index], center_x, center_y, radius_x, radius_y)
        depth = center_screen[2]
        socket = sockets[index]
        if not socket or depth < 0.3:
            continue
        if pose.eye_lid > 0.0:
            ys = [y for _, y in socket]
            lid_limit = min(ys) + (max(ys) - min(ys) + 1) * pose.eye_lid
            for x, y in socket:
                if y < lid_limit:
                    canvas.set(x, y, '8')
        if glyph_name == '' or glyph_name not in EYE_GLYPHS:
            continue
        rows = EYE_GLYPHS[glyph_name]
        width = max(1, min(3, round(3 * depth * 1.1)))
        columns = {3: [0, 1, 2], 2: [0, 2], 1: [1]}[width]
        squashed = [''.join(row[column] for column in columns) for row in rows]
        left = round(center_screen[0] - width / 2.0)
        top = round(center_screen[1] - 2.5)
        open_cells = {
            cell for cell in socket if cell[1] >= (lid_limit if pose.eye_lid > 0.0 else -99)
        }
        canvas.bitmap(squashed, left, top, clip=open_cells)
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


def sound_rings(
    canvas: Canvas,
    phase: float,
    *,
    center_x: float = 16.0,
    center_y: float = 11.0,
    near: str = 'c',
    far: str = 'd',
    half_angle: float = 40.0,
    sides: tuple[int, ...] = (-1, 1),
) -> None:
    """Triode's amplification mark: two arcs of sound waves on each side of the head.

    phase 0..1 is how far the newest ring has traveled; a second ring trails it by half a cycle.
    Rings brighten (near) while young and dim (far) as they fade. Paints empty pixels only.
    """
    for offset in (0.0, 0.5):
        progress = (phase + offset) % 1.0
        radius = 9.0 + 4.5 * progress
        glyph = near if progress < 0.55 else far
        for degrees in range(-int(half_angle), int(half_angle) + 1, 3):
            for side in sides:
                x = round(center_x + side * radius * math.cos(math.radians(degrees)))
                y = round(center_y + radius * 0.8 * math.sin(math.radians(degrees)))
                canvas.set(x, y, glyph, only_empty=True)


def draw_owl(direction: str, pose: Pose | None = None, *, finalize: bool = True) -> Canvas:
    """Draw the whole owl facing `direction` ('s', 'se', ..., 'sw').

    With finalize=False the outline, halo and shadow are skipped so a module can add props first;
    then call finalize_canvas(canvas, pose, direction).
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
        draw_tail(canvas, yaw, center_x=body_x, center_y=body_y)
    if pose.feet:
        draw_feet(canvas, yaw, pose, center_x=body_x, bottom=round(body_y + BODY_RADII[1]))
    draw_body(canvas, yaw, pose, center_x=body_x, center_y=body_y)
    if facing_away:
        draw_tail(canvas, yaw, center_x=body_x, center_y=body_y)
    draw_wings_front(canvas, yaw, pose, center_x=body_x, center_y=body_y)
    draw_head(canvas, yaw, pose, center_x=head_x, center_y=head_y)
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
