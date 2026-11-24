"""Hertz: palette and drawing API for the 32x32 glyph-grid owl.

Design: a small, wiry owl, the lightest of the family. Deep navy feathers striped with sine
waves, a zigzag crest of spikes, spiky cheek feathers, a long wave-shaped tail, and two eyes that
are tiny oscilloscope screens in which phosphor-green waveforms show the mood (calm sine, jittery
spikes and squares, a flat line when sad or asleep). Teal-green wings with sawtooth feather tips
and a Lucid-cyan sine wave on the chest.

Everything is a function of a yaw angle. The body and head are shaded ellipsoids lit from the
upper left, and every part (screens, belly, wings, beak, crest) is placed on the sphere by angle,
so the eight directions come from one code path and cannot drift apart. The structure follows
Nixie's owl.py (same sheet format and pose model); the drawing is Hertz's own.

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

# glyph: (red, green, blue, alpha). Navy body, phosphor-green screens and accents.
PALETTE: dict[str, tuple[int, int, int, int]] = {
    '@': (255, 0, 255, 255),  # transparency key
    'o': (10, 6, 12, 255),  # outline
    # feather ramp, dark to light (dusky umber brown, streaked)
    '1': (30, 22, 26, 255),
    '2': (56, 44, 46, 255),
    '3': (88, 72, 66, 255),
    '4': (122, 102, 90, 255),
    '5': (162, 142, 124, 255),
    # hollow eye sockets: sunken dark rings (7 darkest) and the black hollow itself (6)
    '6': (4, 2, 8, 255),
    '7': (22, 14, 22, 255),
    '8': (44, 34, 42, 255),
    '9': (80, 66, 70, 255),
    # belly ramp, dark to light (pale gray-tan, thin)
    'a': (74, 62, 62, 255),
    'b': (108, 94, 86, 255),
    'e': (148, 134, 118, 255),
    'f': (190, 178, 158, 255),
    # wing ramp (ash gray, cooler than the body so wings separate from it)
    'k': (52, 54, 64, 255),
    'K': (82, 86, 98, 255),
    'n': (116, 120, 132, 255),
    'N': (160, 164, 176, 255),
    # small highlights
    'g': (208, 202, 190, 255),  # warm pale (specular fringe, tears)
    'G': (242, 240, 232, 255),  # specular
    'h': (110, 122, 154, 255),  # cool rim
    # nickel (bulb base)
    'y': (176, 182, 202, 255),
    'Y': (100, 106, 132, 255),
    'Z': (232, 236, 248, 255),
    # hollow eye glow (sickly pale yellow-green)
    'O': (214, 240, 120, 255),  # glow
    'P': (242, 255, 172, 255),  # hot
    'Q': (255, 255, 228, 255),  # white-hot
    'R': (118, 150, 52, 255),  # deep glow
    'S': (46, 56, 30, 255),  # dim ember
    'H': (176, 150, 214, 52),  # aura near (faint violet)
    'I': (176, 150, 214, 24),  # aura far
    # Lucid cyan
    'c': (79, 227, 255, 255),
    'C': (214, 252, 255, 255),
    'd': (24, 110, 140, 255),
    # beak and feet (bone)
    'B': (224, 208, 168, 255),
    't': (150, 132, 98, 255),
    # ground shadow
    'z': (0, 0, 0, 96),
    'x': (0, 0, 0, 48),
}

# Soft glyphs are not part of the silhouette: no outline is drawn around them.
SOFT_GLYPHS = frozenset('HIzx')

EYE_HALF_WIDTH = 27.0  # degrees of azimuth
EYE_HALF_HEIGHT = 32.0  # degrees of elevation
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

    def glitch(self, first_row: int, shift: int) -> None:
        """Slide two rows sideways (a torn scanline) and leave a stray cyan pixel at the tear."""
        if first_row <= 0 or shift == 0:
            return
        for y in (first_row, first_row + 1):
            row = self.grid[y]
            filled = [x for x in range(SIZE) if row[x] != KEY]
            if not filled:
                continue
            moved = [KEY] * SIZE
            for x in filled:
                if 2 <= x + shift < SIZE - 2:
                    moved[x + shift] = row[x]
            self.grid[y] = moved
        edge_row = self.grid[first_row]
        filled = [x for x in range(SIZE) if edge_row[x] != KEY]
        if filled:
            self.set((max(filled) + 1) if shift > 0 else (min(filled) - 1), first_row, 'c')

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
# Eye shapes drawn on the screens (3 wide, 5 tall, centered): 'O' trace, 'P' hot, 'Q' white-hot.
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


# Oscilloscope waveforms: name -> (kind, cycles across the screen, amplitude 0..1). The trace is
# always sampled left to right on screen and every kind is symmetric, so nothing reads mirrored.
WAVES: dict[str, tuple[str, float, float]] = {
    'sine': ('sine', 1.0, 0.8),
    'sine_slow': ('sine', 0.75, 0.6),
    'sine_fast': ('sine', 1.75, 0.9),
    'square': ('square', 1.0, 0.8),
    'square_fast': ('square', 1.75, 0.9),
    'spike': ('triangle', 2.0, 1.0),
    'spike_fast': ('triangle', 3.0, 1.0),
    'blip': ('blip', 1.0, 1.0),
    'flat': ('flat', 1.0, 0.0),
    'sine_low': ('sine', 1.0, 0.3),
}


def wave_value(kind: str, position: float, cycles: float, phase: float) -> float:
    """Waveform height -1..1 at position 0..1 across the screen."""
    cycle = position * cycles + phase
    if kind == 'sine':
        return math.sin(2.0 * math.pi * cycle)
    if kind == 'square':
        return 1.0 if math.sin(2.0 * math.pi * cycle) >= 0.0 else -1.0
    if kind == 'triangle':
        return 1.0 - 4.0 * abs((cycle % 1.0) - 0.5)
    if kind == 'blip':  # a heartbeat: flat, a spike, a dip, flat
        offset = (position + phase * 0.5) % 1.0
        if abs(offset - 0.5) < 0.1:
            return 1.0
        return -0.7 if abs(offset - 0.65) < 0.08 else 0.0
    return 0.0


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
    eye_left: str = 'sine'  # a WAVES or EYE_GLYPHS name, or '' for a dark screen
    eye_right: str = 'sine'
    eye_phase: float = 0.0  # scrolls the waveform (0..1 is one full cycle)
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
    gem: float = 0.7  # chest wave brightness 0..1
    tuft_lift: float = 0.0  # crest: pixels added to the spike height (negative lowers)
    tail_phase: float = 0.0  # the tail wave scrolls with this (0..1 is one full cycle)
    tail_lift: float = 0.0  # tail pixels raised at the tip
    glitch_row: int = 0  # first of two rows torn sideways (0 = no glitch)
    glitch_shift: int = 0  # pixels the torn rows slide (sign = direction)


# --------------------------------------------------------------------------------------
# Parts
# --------------------------------------------------------------------------------------
BODY_CENTER = (16.0, 20.6)
BODY_RADII = (4.6, 6.6)
HEAD_CENTER = (16.0, 11.6)
HEAD_RADII = (7.6, 6.4)


def stripe_cell(x: int, y: int, origin_x: int, origin_y: int, *, period: int = 4) -> bool:
    """True on the vertical, broken streaks of a scops owl's plumage (a gap every few rows)."""
    column = x - origin_x
    return column % 3 == 0 and ((y - origin_y) + (column // 3) * 2) % period != 0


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
    """Three long wave-shaped tail strands trailing away from the facing direction.

    The strands ripple like a travelling sine wave (pose.tail_phase scrolls it). The middle
    strand is the longest and ends in a drop of Lucid cyan.
    """
    facing = direction_vector(yaw, 0)
    base_x = center_x - facing[0] * 2.6
    base_y = center_y + 3.6
    side_view = abs(facing[0])
    front_view = 1.0 - side_view
    # direction of travel along the strand and the sideways direction of the ripple
    travel = (-facing[0] * 0.95, 0.5 + 0.5 * front_view)
    ripple = (front_view, side_view)
    reach = 0.6 + 0.4 * side_view  # seen from the front the tail is foreshortened
    if math.cos(math.radians(yaw)) < -0.2:
        reach = 1.0  # from behind the tail hangs toward the viewer: show it fully
    for strand, length, tip_glyph in (
        (-1, 6.0 * reach, '2'),
        (0, 9.0 * reach, 'c'),
        (1, 6.0 * reach, '2'),
    ):
        spread = strand * (1.2 + 1.4 * front_view)
        previous: tuple[int, int] | None = None
        steps = int(length * 2)
        for step in range(steps + 1):
            along = step / steps
            wave = (
                0.9
                * math.sin(2.0 * math.pi * (1.1 * along + pose.tail_phase))
                * (0.3 + 0.7 * along)
            )
            x = base_x + travel[0] * length * along + ripple[0] * (wave + spread * along)
            y = (
                base_y
                + travel[1] * length * along
                + ripple[1] * (wave + strand * 1.1 * along)
                - pose.tail_lift * along
            )
            cell = (round(x - 0.5), round(y - 0.5))
            if along > 0.7 and step % 2 == 1:
                continue  # frayed tip: every other pixel missing
            if cell != previous:
                glyph = '3' if along < 0.5 else '2'
                if 0.3 < along < 0.75 and step % 4 == 2:
                    glyph = 'e'  # pale tail bars
                if along > 0.9:
                    glyph = tip_glyph
                canvas.set(*cell, glyph)
                previous = cell


def draw_body(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """The torso: sine-striped feathers, belly patch, folded wings, chest wave."""
    radius_x = BODY_RADII[0] + 0.4 * pose.breath
    radius_y = BODY_RADII[1] + 0.25 * pose.breath
    belly_direction = direction_vector(yaw, -6)
    belly_cos = math.cos(math.radians(40))
    wing_centers = [yaw + 104.0, yaw - 104.0] if pose.wings == 'folded' else []
    origin_x, origin_y = round(center_x), round(center_y)
    for x, y, normal in ellipsoid_pixels(center_x, center_y, radius_x, radius_y):
        world = view_to_world(*normal)
        striped = -1 if stripe_cell(x, y, origin_x, origin_y) else 0
        glyph = shade(FEATHER, normal, shift=striped)
        if dot(world, belly_direction) > belly_cos:
            glyph = shade(BELLY, normal, shift=striped)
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
                glyph = shade(WING, normal, shift=-1 if feather_line else 0)
                if 14.0 < elevation < 26.0 and (x + y) % 3 == 0:
                    glyph = 'g'  # pale scapular spots: the back's markings
                if elevation < -34.0 and (x + y) % 2 == 0:
                    glyph = 'k' if elevation < -48.0 else 'N'
        canvas.set(x, y, glyph)
    # a zigzag hem of pointed feathers along the bottom edge
    bottom = round(center_y + radius_y) - 1
    for column in range(round(center_x - radius_x), round(center_x + radius_x) + 1):
        raggedness = (column * 7 + 3) % 5  # uneven tatters, always the same for a column
        if raggedness >= 1:
            canvas.set(column, bottom + 1, '2')
        if raggedness == 4:
            canvas.set(column, bottom + 2, '1')
    draw_chest_wave(canvas, yaw, pose, center_x=center_x, center_y=center_y)


def draw_chest_wave(
    canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float
) -> None:
    """A little Lucid-cyan sine wave on the chest, shown when the chest turns toward the viewer."""
    direction = direction_vector(yaw, -4)
    screen_x, screen_y, depth = project(
        direction, center_x, center_y + 1.0, BODY_RADII[0], BODY_RADII[1]
    )
    if depth < 0.45:
        return
    cell_x, cell_y = round(screen_x - 0.5), round(screen_y - 0.5)
    bright = pose.gem
    body = 'c' if bright > 0.35 else 'd'
    peak = 'C' if bright > 0.7 else body
    if depth < 0.8:
        canvas.set(cell_x - 1, cell_y, body)
        canvas.set(cell_x, cell_y - 1, peak)
        canvas.set(cell_x + 1, cell_y, body)
    else:
        for offset, rise in ((-2, 0), (-1, -1), (0, 0), (1, 1), (2, 0)):
            canvas.set(cell_x + offset, cell_y + rise, peak if rise < 0 else body)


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
        # sawtooth trailing edge: each feather ends in a point toward the wing tip
        edge = (
            (
                0.42
                + 0.58 * ((u * feathers) % 1.0)
                - (0.2 if int(u * feathers * 2) % 5 == 3 else 0.0)
            )
            if u < 0.96
            else 0.4
        )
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
                glyph = 'N'  # frosted feather tips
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
    feathers = 5
    for along_index in range(steps_along + 1):
        u = along_index / steps_along
        edge = (
            (
                0.42
                + 0.58 * ((u * feathers) % 1.0)
                - (0.2 if int(u * feathers * 2) % 5 == 3 else 0.0)
            )
            if u < 0.95
            else 0.4
        )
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
                glyph = 'N' if near else 'K'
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


def _spikes(
    canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float, behind: bool
) -> None:
    """Two short, tattered scops-owl ear tufts, plus two ragged cheek feathers that droop."""
    radius_x, radius_y = HEAD_RADII
    height = 4.0 + pose.tuft_lift
    for side in (-1, 1):
        direction = direction_vector(yaw + side * 62.0, 64.0)
        base_x, base_y, depth = project(direction, center_x, center_y, radius_x, radius_y)
        if (depth < 0.0) != behind:
            continue
        outward = 1 if side * math.cos(math.radians(yaw)) >= 0 else -1
        if abs(math.cos(math.radians(yaw))) < 0.25:
            outward = 1 if base_x >= center_x else -1
        start = (round(base_x - 0.5), round(base_y - 0.5) + 1)
        end = (start[0] + outward, max(1, start[1] - round(height)))
        canvas.line(start[0], start[1], end[0], end[1], '4')
        canvas.line(start[0] - outward, start[1], end[0] - outward, end[1] + 1, '3')
        canvas.set(end[0] + outward, end[1], '5')  # a stray, glitching tip pixel
        canvas.set(end[0], end[1] - 1 if end[1] > 1 else end[1], '2')
    for cheek in (-1, 1):
        direction = direction_vector(yaw + cheek * 88.0, -6.0)
        base_x, base_y, depth = project(direction, center_x, center_y, radius_x, radius_y)
        if (depth < 0.0) != behind:
            continue
        outward = 1 if base_x >= center_x else -1
        start = (round(base_x - 0.5) - outward, round(base_y - 0.5))
        canvas.line(start[0], start[1], start[0] + outward * 2, start[1] + 4, '3')
        canvas.line(start[0] - outward, start[1] + 1, start[0] + outward, start[1] + 3, '2')
        canvas.set(start[0] + outward * 2, start[1] + 4, '1')


def draw_head(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """Head: striped navy feathers, oscilloscope-screen eyes with waveforms, beak, crest."""
    # The head turns about 28 degrees toward the viewer so side views still show a cheek and a screen.
    head_yaw = yaw + pose.head_turn - 28.0 * math.sin(math.radians(yaw))
    radius_x, radius_y = HEAD_RADII
    origin_x, origin_y = round(center_x), round(center_y)
    _spikes(canvas, head_yaw, pose, center_x=center_x, center_y=center_y, behind=True)
    eye_azimuth = 36.0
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
        striped = -1 if stripe_cell(x, y, origin_x, origin_y, period=5) else 0
        glyph = shade(FEATHER, normal, shift=striped)
        azimuth = math.degrees(math.atan2(world[0], world[2]))
        for index, side in enumerate((-1, 1)):
            offset_azimuth = angle_difference(azimuth, head_yaw + side * eye_azimuth) * math.cos(
                math.radians(elevation)
            )
            offset_elevation = elevation - eye_elevation
            # a superellipse: a rounded-rectangle screen with a steel bezel around it
            distance = (
                abs(offset_azimuth / EYE_HALF_WIDTH) ** 3
                + abs(offset_elevation / EYE_HALF_HEIGHT) ** 3
            )
            if distance <= 1.0 and world[2] * math.cos(math.radians(head_yaw)) > -2:
                glyph = '6'
                sockets[index].add((x, y))
            elif distance <= 1.9:
                glyph = (
                    '9'
                    if dot(normal, LIGHT) > 0.35
                    else ('8' if dot(normal, LIGHT) > -0.1 else '7')
                )
        for nape in (-1, 1):  # false eyes on the back of the head, seen in the back views
            nape_offset = angle_difference(azimuth, head_yaw + 180.0 + nape * 32.0) * math.cos(
                math.radians(elevation)
            )
            nape_distance = (nape_offset / 20.0) ** 2 + ((elevation - 6.0) / 20.0) ** 2
            if nape_distance <= 1.0 and math.cos(math.radians(head_yaw)) < -0.2:
                glyph = '1' if nape_distance < 0.25 else ('g' if nape_distance < 0.8 else 'e')
        rim = normal[2] < 0.42
        if glyph in FEATHER and normal[2] < 0.3 and normal[0] > 0.3 and normal[1] < -0.1:
            glyph = 'h'
        elif glyph in FEATHER and rim and dot(normal, LIGHT) > 0.62 and normal[1] > 0.15:
            glyph = 'g'
        canvas.set(x, y, glyph)
    # screens: a dim center line, then the trace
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
        if glyph_name in WAVES:
            _draw_glow(canvas, open_cells, glyph_name, pose.eye_phase)
        elif glyph_name in EYE_GLYPHS:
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
    _spikes(canvas, head_yaw, pose, center_x=center_x, center_y=center_y, behind=False)


GLOW_SIZE = {
    'sine_low': 0.3, 'sine_slow': 0.5, 'sine': 0.62, 'square': 0.6, 'blip': 0.45,
    'sine_fast': 0.8, 'square_fast': 0.75, 'spike': 0.9, 'spike_fast': 1.0, 'flat': 0.0,
}  # fmt: skip


def _draw_glow(canvas: Canvas, cells: set[tuple[int, int]], wave_name: str, phase: float) -> None:
    """A hollow eye: a pale glow floating in the dark socket. Its size shows the mood.

    The glow pulses once per eye_phase cycle; 'flat' is a closed slit.
    """
    if not cells:
        return
    xs = [x for x, _ in cells]
    ys = [y for _, y in cells]
    center_x = (min(xs) + max(xs) + 1) / 2.0
    center_y = (min(ys) + max(ys) + 1) / 2.0
    half_width = (max(xs) - min(xs) + 1) / 2.0
    half_height = (max(ys) - min(ys) + 1) / 2.0
    size = GLOW_SIZE[wave_name]
    if size == 0.0:
        for x, y in cells:
            if y == round(center_y - 0.5) + 1:
                canvas.set(x, y, 'R')
        return
    size *= 1.0 + 0.12 * math.sin(2.0 * math.pi * phase)
    for x, y in cells:
        u = (x + 0.5 - center_x) / max(0.6, half_width)
        v = (y + 0.5 - center_y) / max(0.6, half_height)
        distance = math.hypot(u, v)
        if distance <= size * 1.05:
            canvas.set(
                x, y, 'Q' if distance < 0.3 * size else ('P' if distance < 0.62 * size else 'O')
            )
        elif distance <= size * 1.3:
            canvas.set(x, y, 'S')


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
    canvas.glitch(pose.glitch_row, pose.glitch_shift)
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
