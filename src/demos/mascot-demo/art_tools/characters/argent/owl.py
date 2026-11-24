"""Argent: palette and drawing API for the 32x32 glyph-grid owl.

Design: a small, wiry owl, the lightest of the family. Deep navy feathers striped with sine
waves, a zigzag crest of spikes, spiky cheek feathers, a long wave-shaped tail, and two eyes that
are tiny oscilloscope screens in which phosphor-green waveforms show the mood (calm sine, jittery
spikes and squares, a flat line when sad or asleep). Teal-green wings with sawtooth feather tips
and a Lucid-cyan sine wave on the chest.

Everything is a function of a yaw angle. The body and head are shaded ellipsoids lit from the
upper left, and every part (screens, belly, wings, beak, crest) is placed on the sphere by angle,
so the eight directions come from one code path and cannot drift apart. The structure follows
Nixie's owl.py (same sheet format and pose model); the drawing is Argent's own.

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
    'o': (8, 12, 34, 255),  # outline
    # chrome environment bands: sky (3 4 5 6), dark horizon (1 2), ground (7 8 9 a)
    '1': (10, 18, 46, 255),
    '2': (24, 44, 96, 255),
    '3': (52, 92, 160, 255),
    '4': (110, 156, 210, 255),
    '5': (176, 208, 236, 255),
    '6': (240, 248, 255, 255),
    '7': (58, 64, 90, 255),
    '8': (112, 122, 146, 255),
    '9': (176, 186, 206, 255),
    'a': (214, 208, 200, 255),
    # eye glass and its chrome rim
    'b': (3, 6, 16, 255),
    'e': (66, 78, 112, 255),
    'f': (196, 208, 230, 255),
    # blue-steel wing ramp
    'k': (10, 20, 58, 255),
    'K': (28, 56, 126, 255),
    'n': (58, 104, 190, 255),
    'N': (132, 190, 244, 255),
    # specular and rim lights
    'g': (170, 208, 255, 255),
    'G': (255, 255, 255, 255),
    'h': (72, 168, 240, 255),
    # nickel (idea bulb base)
    'y': (176, 182, 202, 255),
    'Y': (100, 106, 132, 255),
    'Z': (232, 236, 248, 255),
    # eye iris (Lucid cyan family): trace, hot, white-hot
    'O': (79, 227, 255, 255),
    'P': (170, 244, 255, 255),
    'Q': (255, 255, 255, 255),
    # cool-white halo
    'H': (190, 220, 255, 56),
    'I': (190, 220, 255, 24),
    # Lucid cyan
    'c': (79, 227, 255, 255),
    'C': (214, 252, 255, 255),
    'd': (24, 110, 140, 255),
    # beak and talons (warm brass, the one warm note)
    'B': (240, 196, 98, 255),
    't': (156, 102, 40, 255),
    # ground shadow / mercury puddle
    'z': (0, 0, 0, 96),
    'x': (0, 0, 0, 48),
    'R': (150, 190, 240, 150),  # puddle gleam
}

# Soft glyphs are not part of the silhouette: no outline is drawn around them.
SOFT_GLYPHS = frozenset('HIzxR')

EYE_HALF_WIDTH = 25.0  # degrees of azimuth
EYE_HALF_HEIGHT = 30.0  # degrees of elevation
WING = 'kKnN'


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


# Mood names the shared pose modules use for the eyes, mapped to iris shapes.
EYE_ALIAS = {
    'sine': 'iris',
    'sine_fast': 'iris',
    'sine_slow': 'iris_half',
    'sine_low': 'sad_small',
    'flat': 'line',
    'square': 'plus',
    'square_fast': 'plus',
    'spike': 'star',
    'spike_fast': 'star',
    'blip': 'dot',
}
EYE_GLYPHS['iris'] = ['.O.', 'OPO', 'OQO', 'OPO', '.O.']
EYE_GLYPHS['iris_half'] = ['...', '.O.', 'OPO', 'OQO', '.O.']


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
    eye_left: str = 'sine'  # an EYE_ALIAS or EYE_GLYPHS name, or '' for dark glass
    eye_right: str = 'sine'
    eye_phase: float = 0.0  # kept for the shared pose modules; unused by the chrome eyes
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
    beads: int = 2  # floating mercury beads orbiting the owl
    bead_phase: float = 0.0  # 0..1 is one full orbit
    ripple: float = -1.0  # puddle ripple ring radius 0..1 (negative: none)


# --------------------------------------------------------------------------------------
# Parts
# --------------------------------------------------------------------------------------
BODY_CENTER = (16.0, 20.2)
BODY_RADII = (5.8, 6.0)
HEAD_CENTER = (16.0, 11.4)
HEAD_RADII = (8.8, 7.0)

# Chrome bands, by reflected elevation (top of the environment first): (threshold, glyph).
CHROME_BANDS = (
    (0.7, '6'),
    (0.45, '5'),
    (0.2, '4'),
    (0.02, '3'),
    (-0.12, '1'),
    (-0.3, '7'),
    (-0.55, '8'),
    (-0.8, '9'),
)
DARKER = {
    '6': '5',
    '5': '4',
    '4': '3',
    '3': '2',
    '2': '1',
    '1': '1',
    'a': '9',
    '9': '8',
    '8': '7',
    '7': '7',
}


def chrome(normal: Vector, *, offset: float = 0.0) -> str:
    """Mirror-chrome shading: reflect the view ray off the surface and look up a stylized
    environment (white sky, blue gradient, a dark horizon band, a pale ground), plus one hard
    highlight toward the upper-left light. The reflection ripples a little, like liquid metal.
    """
    normal_x, normal_y, normal_z = normal
    if dot(normal, LIGHT) > 0.93:
        return '6'
    reflected_x = 2.0 * normal_z * normal_x
    reflected_y = 2.0 * normal_z * normal_y + offset + 0.1 * math.sin(reflected_x * 5.0)
    for threshold, glyph in CHROME_BANDS:
        if reflected_y > threshold:
            return glyph
    return 'a'


def scallop_cell(x: int, y: int, origin_x: int, origin_y: int) -> bool:
    """Chevron rows of the back feathers (a V pointing down), anchored to the body."""
    return ((y - origin_y) + abs(x - origin_x) // 2) % 4 == 0


def draw_shadow(canvas: Canvas, pose: Pose, *, center_x: float) -> None:
    """A mercury puddle on the ground in the last rows, with an optional ripple ring."""
    scale = pose.shadow
    if scale <= 0.05:
        return
    for x, y, normal in ellipsoid_pixels(center_x, 30.8, 7.0 * scale, 1.9 * scale):
        canvas.set(x, y, 'z' if normal[2] > 0.55 else 'x', only_empty=True)
    if pose.ripple >= 0.0:
        radius = 2.0 + pose.ripple * 5.0 * scale
        for step in range(24):
            angle = step / 24.0 * 2.0 * math.pi
            x = round(center_x + math.cos(angle) * radius - 0.5)
            y = round(30.8 + math.sin(angle) * radius * 0.27 - 0.5)
            if canvas.get(x, y) in ('z', 'x', '@'):
                canvas.set(x, y, 'R')
    else:  # a small gleam of the sky on the puddle
        gleam_x = round(center_x - 2.5 * scale)
        if canvas.get(gleam_x, 30) in ('z', 'x'):
            canvas.set(gleam_x, 30, 'R')


def draw_feet(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, bottom: int = 27) -> None:
    """Two gunmetal talons. Toes point where the owl faces. Draw before the body."""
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
    """Three rounded chrome tail feathers that fan out and ripple, the middle one longest and
    ending in a bead of mercury.
    """
    facing = direction_vector(yaw, 0)
    base_x = center_x - facing[0] * 2.6
    base_y = center_y + 3.4
    side_view = abs(facing[0])
    front_view = 1.0 - side_view
    travel = (-facing[0] * 0.75, 0.85 + 0.15 * front_view)
    ripple = (front_view, side_view)
    reach = 0.7 + 0.3 * side_view
    for strand, length in ((-1, 6.5 * reach), (0, 8.5 * reach), (1, 6.5 * reach)):
        spread = strand * (1.0 + 1.4 * front_view)
        steps = int(length * 2)
        for step in range(steps + 1):
            along = step / steps
            wave = (
                1.2
                * math.sin(2.0 * math.pi * (0.8 * along + pose.tail_phase))
                * (0.3 + 0.7 * along)
            )
            x = base_x + travel[0] * length * along + ripple[0] * (wave + spread * along)
            y = (
                base_y
                + travel[1] * length * along
                + ripple[1] * (wave + strand * 1.1 * along)
                - pose.tail_lift * along
            )
            cell_x, cell_y = round(x - 0.5), round(y - 0.5)
            half_width = 1.3 * (1.0 - 0.6 * along) + 0.3
            for dx in range(-1, 2):
                for dy in range(-1, 2):
                    if dx * dx + dy * dy <= half_width * half_width + 0.3:
                        u, v = dx / (half_width + 0.5), -dy / (half_width + 0.5)
                        canvas.set(
                            cell_x + dx,
                            cell_y + dy,
                            shade(
                                WING,
                                (u, v, math.sqrt(max(0.0, 1.0 - u * u - v * v))),
                                shift=1 if v > 0.3 else 0,
                            ),
                        )
        tip_x = (
            base_x
            + travel[0] * length
            + ripple[0] * (1.2 * math.sin(2.0 * math.pi * (0.8 + pose.tail_phase)) + spread)
        )
        tip_y = base_y + travel[1] * length + ripple[1] * strand * 1.1 - pose.tail_lift
        if strand == 0:
            canvas.set(round(tip_x - 0.5), round(tip_y - 0.5), 'N')


def draw_body(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """The torso: a mirror-chrome drop, back chevrons, folded blue-steel wings, chest bead."""
    radius_x = BODY_RADII[0] + 0.5 * pose.breath
    radius_y = BODY_RADII[1] + 0.25 * pose.breath
    wing_centers = [yaw + 122.0, yaw - 122.0] if pose.wings == 'folded' else []
    origin_x, origin_y = round(center_x), round(center_y)
    back = direction_vector(yaw + 180.0, 0)
    for x, y, normal in ellipsoid_pixels(center_x, center_y, radius_x, radius_y):
        world = view_to_world(*normal)
        glyph = chrome(normal, offset=-0.1)
        if dot(world, back) > 0.2 and scallop_cell(x, y, origin_x, origin_y):
            glyph = DARKER[glyph]
        azimuth = math.degrees(math.atan2(world[0], world[2]))
        elevation = math.degrees(math.asin(max(-1.0, min(1.0, world[1]))))
        if (
            dot(world, direction_vector(yaw, -10)) > 0.55
            and (x - origin_x + 2 * (y - origin_y)) % 5 == 0
        ):
            glyph = DARKER[glyph]  # breast feather flecks
        for wing_center in wing_centers:
            taper = (elevation + 64.0) / 118.0
            if (
                taper > 0.0
                and abs(angle_difference(azimuth, wing_center)) <= 50.0 * math.sqrt(taper)
                and elevation < 56.0
            ):
                feather_line = int((elevation + 64.0) / 10.0) % 2 == 0 and elevation < 20.0
                glyph = shade(WING, normal, shift=-1 if feather_line else 0)
                if elevation < -34.0 and (x + y) % 2 == 0:
                    glyph = 'N'
        canvas.set(x, y, glyph)
    draw_chest_bead(canvas, yaw, pose, center_x=center_x, center_y=center_y)


def draw_chest_bead(
    canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float
) -> None:
    """A Lucid-cyan drop of light on the chest with a ripple ring, shown when the chest faces the viewer."""
    direction = direction_vector(yaw, -2)
    screen_x, screen_y, depth = project(
        direction, center_x, center_y + 0.5, BODY_RADII[0], BODY_RADII[1]
    )
    if depth < 0.45:
        return
    cell_x, cell_y = round(screen_x - 0.5), round(screen_y - 0.5)
    bright = pose.gem
    body = 'c' if bright > 0.35 else 'd'
    peak = 'C' if bright > 0.7 else body
    if depth < 0.8:
        canvas.set(cell_x, cell_y - 1, peak)
        canvas.set(cell_x, cell_y, body)
        canvas.set(cell_x + 1, cell_y, body)
        canvas.set(cell_x, cell_y + 1, 'd')
    else:
        canvas.bitmap(['.P.', 'cCc', 'ccc', '.d.'], cell_x - 1, cell_y - 2, clip=None)
        canvas.set(cell_x, cell_y - 2, peak)
        for side in (-3, 3):
            canvas.set(cell_x + side, cell_y + 1, 'd' if bright > 0.35 else '7')


def _spread_wing(
    canvas: Canvas, yaw: float, pose: Pose, side: int, *, center_x: float, center_y: float
) -> None:
    radians = math.radians(yaw)
    facing = (math.sin(radians), 0.0, math.cos(radians))
    lateral = (math.cos(radians) * side, 0.0, -math.sin(radians) * side)
    angle = math.radians(pose.wing_angle)
    up = (0.0, 1.0, 0.0)
    span, chord = pose.wing_span, pose.wing_chord
    shoulder = tuple(
        lateral[i] * (4.0 + 3.4 * max(0.0, math.sin(angle)) * (1.0 - abs(math.sin(radians))))
        + up[i] * 1.6
        for i in range(3)
    )
    tip_direction = tuple(lateral[i] * math.cos(angle) + up[i] * math.sin(angle) for i in range(3))
    tip = tuple(
        shoulder[i] + tip_direction[i] * span + facing[i] * pose.wing_sweep for i in range(3)
    )

    def point(base: Vector, along: float) -> Vector:
        return tuple(base[i] + facing[i] * along for i in range(3))

    leading_root, trailing_root = point(shoulder, 1.2), point(shoulder, -chord)
    leading_tip, trailing_tip = point(tip, 0.4), point(tip, -chord * 0.55)
    span_steps = max(20, int(span * 8))
    chord_steps = max(16, int(chord * 8))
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
                glyph = 'N'  # bright feather tips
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
    steps_along = max(24, int(span * 9))
    steps_across = max(16, int(chord * 9))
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
                glyph = 'N' if near else 'n'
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


def _soft_disc(
    canvas: Canvas, center_x: float, center_y: float, radius: float, *, offset: float
) -> None:
    for x, y, normal in ellipsoid_pixels(center_x, center_y, radius, radius):
        canvas.set(x, y, shade(WING, normal, shift=2 if normal[1] > 0.1 else 1))


def _plume(
    canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float, behind: bool
) -> None:
    """The crest: one long lock of liquid chrome that rises off the brow, sweeps back and ends
    in a bead. It is a 3D curve in head space, so it reads from every direction (from behind it
    hangs down the nape). Samples behind the head are drawn first, those in front last.
    """
    radius_x, radius_y = HEAD_RADII
    facing = direction_vector(yaw, 0)
    steps = 26
    for step in range(steps + 1):
        t = step / steps
        sway = 0.1 * math.sin(2.0 * math.pi * (pose.tail_phase + t * 0.7)) * t
        forward = 0.5 - 1.75 * t + sway
        height = (
            0.8
            + 0.2 * pose.tuft_lift / 2.0
            + 0.72 * math.sin(math.pi * min(1.0, t * 0.9))
            - 0.1 * t
        )
        world = (facing[0] * forward, height, facing[2] * forward)
        view_x, view_y, depth = world_to_view(*world)
        if (depth < 0.0) != behind:
            continue
        screen_x = center_x + view_x * radius_x
        radius = 0.9 + 2.5 * (1.0 - t) ** 0.7
        screen_y = max(
            2.4 + radius, center_y - view_y * radius_y
        )  # keep the outline inside the frame
        if step == steps:
            radius = 1.1
        _soft_disc(canvas, screen_x, screen_y, max(radius, 0.9), offset=0.15)


def draw_head(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """Head: smooth chrome with a dark horizon mask, big glossy black eyes with cyan irises, a
    gunmetal beak and the flowing plume.
    """
    head_yaw = yaw + pose.head_turn - 28.0 * math.sin(math.radians(yaw))
    radius_x, radius_y = HEAD_RADII
    origin_x, origin_y = round(center_x), round(center_y)
    _plume(canvas, head_yaw, pose, center_x=center_x, center_y=center_y, behind=True)
    eye_azimuth = 38.0
    eye_elevation = 3.0 + pose.head_nod
    eye_directions = [
        direction_vector(
            head_yaw + side * eye_azimuth + pose.eye_look_azimuth,
            eye_elevation + pose.eye_look_elevation,
        )
        for side in (-1, 1)
    ]
    sockets: list[set[tuple[int, int]]] = [set(), set()]
    back = direction_vector(head_yaw + 180.0, 0)
    for x, y, normal in ellipsoid_pixels(center_x, center_y, radius_x, radius_y):
        world = view_to_world(*normal)
        elevation = math.degrees(math.asin(max(-1.0, min(1.0, world[1]))))
        glyph = chrome(normal, offset=0.3)
        if dot(world, back) > 0.25 and scallop_cell(x, y, origin_x, origin_y):
            glyph = DARKER[glyph]
        azimuth = math.degrees(math.atan2(world[0], world[2]))
        for index, side in enumerate((-1, 1)):
            offset_azimuth = angle_difference(azimuth, head_yaw + side * eye_azimuth) * math.cos(
                math.radians(elevation)
            )
            offset_elevation = elevation - eye_elevation
            distance = (
                abs(offset_azimuth / EYE_HALF_WIDTH) ** 2.6
                + abs(offset_elevation / EYE_HALF_HEIGHT) ** 2.6
            )
            if distance <= 1.0 and world[2] * math.cos(math.radians(head_yaw)) > -2:
                glyph = 'b'
                sockets[index].add((x, y))
            elif distance <= 1.55:
                glyph = 'f' if dot(normal, LIGHT) > 0.2 else 'e'
        canvas.set(x, y, glyph)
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
                canvas.set(x, y, 'e' if y >= lid_limit - 1 else '9')
        name = EYE_ALIAS.get(glyph_name, glyph_name)
        if name in EYE_GLYPHS:
            rows = EYE_GLYPHS[name]
            width = max(1, min(3, round(3 * depth * 1.1)))
            columns = {3: [0, 1, 2], 2: [0, 2], 1: [1]}[width]
            squashed = [''.join(row[column] for column in columns) for row in rows]
            left = round(center_screen[0] - width / 2.0)
            top_row = round(center_screen[1] - 2.5)
            canvas.bitmap(squashed, left, top_row, clip=open_cells)
    beak_direction = direction_vector(head_yaw, -17.0 + pose.head_nod)
    base_x, base_y, depth = project(beak_direction, center_x, center_y, radius_x, radius_y)
    if depth > 0.15:
        cell_x, cell_y = round(base_x - 0.5), round(base_y - 0.5)
        if depth > 0.7:
            canvas.set(cell_x, cell_y, 'B')
            canvas.set(cell_x - 1, cell_y, 'B')
            canvas.set(cell_x, cell_y + 1, 't')
            canvas.set(cell_x - 1, cell_y + 1, 't')
        else:
            outward = 1 if base_x >= center_x else -1
            canvas.set(cell_x, cell_y, 'B')
            canvas.set(cell_x + outward, cell_y, 'B')
            canvas.set(cell_x, cell_y + 1, 't')
            if depth < 0.45:
                canvas.set(cell_x + outward * 2, cell_y + 1, 't')
        for gap in range(pose.beak_open):
            canvas.set(cell_x, cell_y + 2 + gap, 'o')
            canvas.set(cell_x - 1, cell_y + 2 + gap, 'o')
    _plume(canvas, head_yaw, pose, center_x=center_x, center_y=center_y, behind=False)


def draw_beads(canvas: Canvas, pose: Pose, *, center_x: float, center_y: float) -> None:
    """Loose beads of mercury orbiting the owl; the near ones are bigger."""
    for index in range(pose.beads):
        angle = 2.0 * math.pi * (pose.bead_phase + index / max(1, pose.beads))
        x = center_x + 10.0 * math.cos(angle)
        y = center_y - 1.0 + 4.0 * math.sin(angle) - 3.0 * index
        cell_x, cell_y = round(x - 0.5), round(y - 0.5)
        if math.sin(angle) > 0.0:
            canvas.bitmap(['56', '43'], cell_x, cell_y)
        else:
            canvas.set(cell_x, cell_y, '5')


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
    draw_beads(canvas, pose, center_x=body_x, center_y=body_y)
    if finalize:
        finalize_canvas(canvas, pose)
    return canvas


def finalize_canvas(canvas: Canvas, pose: Pose | None = None) -> None:
    """Outline, halo and ground shadow. Call once, after any props have been drawn."""
    pose = pose or Pose()
    canvas.outline()
    canvas.halo(pose.glow)
    draw_shadow(canvas, pose, center_x=16.0 + pose.shadow_dx)


def owl_rows(direction: str, pose: Pose | None = None) -> list[str]:
    """Convenience: the finished frame as 32 strings."""
    return draw_owl(direction, pose).rows()
