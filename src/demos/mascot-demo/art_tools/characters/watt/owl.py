"""Watt: palette and drawing API for the 32x32 glyph-grid owl.

Design: a little owl (the small, round, flat-headed species): stocky, warm cream and butter yellow,
a broad flat-topped head with no ear tufts, big round yellow eyes under white brow stripes, and a
lightbulb-glass chest with a tungsten filament shaped like a W. Brown, cream-spotted wings, a short
barred tail with Lucid-cyan tips, and a pair of pale nape spots (a false face) on the back of the
head so the back views read. Where owls ask "who?", Watt asks "watt?".

Everything is a function of a yaw angle. Body and head are shaded ellipsoids lit from the upper
left, and every part (bulb, eyes, beak, nape spots, wings) is placed on the shape by angle, so the
eight directions come from one code path and cannot drift apart. The pipeline shape (Pose, Canvas,
yaw model, wing code) follows the earlier owls (Nixie, Hertz); the drawing is Watt's own.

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

# glyph: (red, green, blue, alpha). Cream and butter feathers, brown wings, glass and filament.
PALETTE: dict[str, tuple[int, int, int, int]] = {
    '@': (255, 0, 255, 255),  # transparency key
    'o': (58, 34, 20, 255),  # outline, warm dark brown
    # feather ramp, dark to light (amber shadow, butter, cream)
    '1': (112, 72, 36, 255),
    '2': (176, 128, 64, 255),
    '3': (232, 196, 110, 255),
    '4': (250, 232, 170, 255),
    '5': (255, 248, 224, 255),
    # eye white and the brown ring around each eye
    '6': (255, 250, 236, 255),
    '7': (88, 54, 28, 255),
    '8': (150, 98, 48, 255),
    '9': (206, 150, 76, 255),
    # bulb glass ramp: rim, body, light, highlight
    'a': (104, 160, 176, 255),
    'b': (196, 226, 226, 255),
    'e': (232, 246, 240, 255),
    'f': (255, 255, 252, 255),
    # wing ramp (brown to amber)
    'k': (60, 36, 24, 255),
    'K': (104, 64, 36, 255),
    'n': (148, 96, 52, 255),
    'N': (190, 134, 72, 255),
    # highlights
    'g': (255, 246, 214, 255),  # warm glass tint / pale highlight
    'G': (255, 255, 248, 255),  # white (brows, specular)
    'h': (255, 214, 150, 255),  # warm rim light
    # nickel (bulb base)
    'y': (190, 196, 206, 255),
    'Y': (104, 110, 126, 255),
    'Z': (236, 240, 248, 255),
    # tungsten filament: orange, hot, white-hot, dim, unlit
    'O': (255, 168, 32, 255),
    'P': (255, 216, 96, 255),
    'Q': (255, 250, 220, 255),
    'R': (196, 98, 24, 255),
    'S': (130, 78, 40, 255),
    # warm glow halo near and far
    'H': (255, 214, 90, 60),
    'I': (255, 214, 90, 28),
    # Lucid cyan
    'c': (79, 227, 255, 255),
    'C': (214, 252, 255, 255),
    'd': (24, 110, 140, 255),
    # eyes: iris dark, iris bright, pupil
    'E': (214, 128, 24, 255),
    'F': (255, 200, 40, 255),
    'D': (34, 20, 12, 255),
    # beak and feet
    'B': (238, 170, 44, 255),
    't': (160, 100, 30, 255),
    # bulb blaze
    'v': (255, 228, 90, 255),
    'V': (214, 150, 28, 255),
    'W': (255, 251, 214, 255),
    # ground shadow
    'z': (0, 0, 0, 96),
    'x': (0, 0, 0, 48),
}

# Soft glyphs are not part of the silhouette: no outline is drawn around them.
SOFT_GLYPHS = frozenset('HIzx')

WING = 'kKnN'
MODULE_GLYPHS: dict[str, str] = {
    'locomotion': '',
    'emotes_a': 'LmMpqrsT',  # hearts, tears, sparkle, confusion
    'emotes_b': 'uU',  # anger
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
# Eye shapes (5 wide, 5 tall, centered on each socket). E ring, F bright iris, D pupil, G glint.
# --------------------------------------------------------------------------------------
EYE_GLYPHS: dict[str, list[str]] = {
    'open': ['.EEE.', 'EGFFE', 'EFDFE', 'EFFFE', '.EEE.'],
    'look_left': ['.EEE.', 'EGFFE', 'DDFFE', 'EFFFE', '.EEE.'],
    'look_right': ['.EEE.', 'EGFFE', 'EFFDD', 'EFFFE', '.EEE.'],
    'look_up': ['.EEE.', 'EDDDE', 'EFFFE', 'EFFFE', '.EEE.'],
    'look_down': ['.EEE.', 'EGFFE', 'EFFFE', 'EFDFE', '.EEE.'],
    'wide': ['.EEE.', 'E666E', 'E6D6E', 'E666E', '.EEE.'],  # a tiny pupil in a huge eye
    'small': ['.....', '.EEE.', '.EDE.', '.EEE.', '.....'],
    'dot': ['.....', '.....', '..D..', '.....', '.....'],
    'line': ['.....', '.....', 'DDDDD', '.....', '.....'],
    'closed': ['.....', '.....', '.DDD.', '.....', '.....'],
    'joy': ['.....', '.DDD.', 'D...D', '.....', '.....'],
    'sad': ['.EEE.', 'EGGFE', 'EFDFE', 'EFFFE', '.EEE.'],
    'laugh_left': ['D....', '.D...', '..D..', '.D...', 'D....'],
    'laugh_right': ['....D', '...D.', '..D..', '...D.', '....D'],
    'glare_left': ['uU...', '.uUU.', 'EFDFE', 'EFFFE', '.EEE.'],
    'glare_right': ['...Uu', '.UUu.', 'EFDFE', 'EFFFE', '.EEE.'],
    'star': ['..Q..', '.QPQ.', 'QPPPQ', '.QPQ.', '..Q..'],
    'spiral': ['EEEE.', 'E...E', 'E.E.E', 'E..EE', '.EEE.'],
    'heart': ['.....', 'L.L..', '.....', '.....', '.....'],  # replaced by emotes_a
}


FACE_BACKGROUND = frozenset({'joy', 'laugh_left', 'laugh_right', 'closed', 'line'})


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
    eye_left: str = 'open'
    eye_right: str = 'open'
    eye_lid: float = 0.0  # 0 open .. 1 closed (lid comes down from the top)
    brow_raise: int = 0  # pixels the white brow stripes sit higher (negative lowers)
    brow_tilt: int = 0  # pixels the inner end of each brow drops (negative: worried, raised)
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
    glow: float = 0.0  # warm outer halo strength 0..1
    gem: float = 0.4  # bulb brightness 0..1 (0 unlit, 0.4 dim, 0.7 warm, 1 blaze)
    tail_sway: float = 0.0  # pixels the tail tip swings sideways
    tail_lift: float = 0.0  # pixels the tail tip is raised


# --------------------------------------------------------------------------------------
# Parts
# --------------------------------------------------------------------------------------
BODY_CENTER = (16.0, 19.6)
BODY_RADII = (7.0, 5.8)
HEAD_CENTER = (16.0, 11.6)
HEAD_RADII = (9.0, 6.3)
EYE_AZIMUTH = 33.0
EYE_ELEVATION = 2.0
EYE_HALF_WIDTH = 15.0
EYE_HALF_HEIGHT = 21.0


def draw_shadow(canvas: Canvas, *, center_x: float, scale: float = 1.0) -> None:
    """Soft two-ring ground shadow in the last rows. Paints empty pixels only."""
    if scale <= 0.05:
        return
    for x, y, normal in ellipsoid_pixels(center_x, 30.8, 7.5 * scale, 1.9 * scale):
        canvas.set(x, y, 'z' if normal[2] > 0.55 else 'x', only_empty=True)


def draw_feet(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, bottom: int) -> None:
    """Two short feet. Toes point where the owl faces. Draw before the body."""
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
    """A short fan of five barred tail feathers trailing away from the facing direction.

    Seen from behind it hangs below the body, fully visible; from the front only a stub shows
    under the belly. The two outer feathers end in Lucid cyan. tail_sway swings the tip.
    """
    facing = direction_vector(yaw, 0)
    side_view = abs(facing[0])
    away = max(0.0, -facing[2])
    toward = max(0.0, facing[2])
    reach = 5.0 + 3.5 * away + 1.0 * side_view - 2.0 * toward
    base_x = center_x - facing[0] * 3.0
    base_y = center_y + 3.4 - 0.8 * away
    travel_x = -facing[0] * 0.8
    travel_y = 0.6 + 0.4 * (1.0 - side_view)
    spread = 1.0 + 1.0 * (1.0 - side_view)
    for strand in (-2, -1, 1, 2, 0):
        outer = abs(strand) == 2
        length = reach * (0.82 if outer else (1.0 if strand == 0 else 0.92))
        steps = max(4, int(length * 2))
        for step in range(steps + 1):
            along = step / steps
            sway = pose.tail_sway * along
            x = (
                base_x
                + travel_x * length * along
                + (strand * spread * along + sway) * (1.0 - side_view * 0.6)
            )
            y = (
                base_y
                + travel_y * length * along
                - pose.tail_lift * along
                + strand * 0.35 * along * side_view
            )
            if along < 0.34:
                glyph = 'n'
            elif along < 0.5:
                glyph = 'k'
            elif along < 0.78:
                glyph = 'K'
            else:
                glyph = '5'
            if along > 0.9 and outer:
                glyph = 'c'
            cell_x, cell_y = round(x - 0.5), round(y - 0.5)
            canvas.set(cell_x, cell_y, glyph)
            canvas.set(cell_x + 1, cell_y, glyph if along < 0.9 else canvas.get(cell_x + 1, cell_y))


GLOBE_CENTER_ELEVATION = 6.0
GLOBE_HALF_AZIMUTH = 42.0
GLOBE_HALF_ELEVATION = 42.0
FILAMENT_POINTS = ((-20.0, 12.0), (-10.0, -6.0), (0.0, 8.0), (10.0, -6.0), (20.0, 12.0))  # a W
POST_LEFT = ((-6.0, -36.0), (-20.0, 12.0))
POST_RIGHT = ((6.0, -36.0), (20.0, 12.0))


def _glass_glyph(normal: Vector, ratio: float, azimuth: float, elevation: float, gem: float) -> str:
    """The glass of the bulb: pale rim, light body, specular at the upper left, warm when lit."""
    if ratio > 0.74:
        return 'a'
    if azimuth < -10.0 and elevation > GLOBE_CENTER_ELEVATION + 8.0 and ratio > 0.34:
        return 'f'
    if gem > 0.8:
        return 'W' if ratio < 0.46 else 'v'
    if gem > 0.5:
        return 'g' if ratio < 0.5 else 'e'
    return 'e' if dot(normal, LIGHT) > 0.2 else 'b'


def draw_body(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """The torso: cream chest with flecks, amber back, brown spotted folded wings, bulb."""
    radius_x = BODY_RADII[0] + 0.4 * pose.breath
    radius_y = BODY_RADII[1] + 0.25 * pose.breath
    chest_direction = direction_vector(yaw, 0)
    wing_centers = [yaw + 132.0, yaw - 132.0] if pose.wings == 'folded' else []
    origin_x, origin_y = round(center_x), round(center_y)
    for x, y, normal in ellipsoid_pixels(center_x, center_y, radius_x, radius_y):
        world = view_to_world(*normal)
        azimuth = math.degrees(math.atan2(world[0], world[2]))
        elevation = math.degrees(math.asin(max(-1.0, min(1.0, world[1]))))
        facing_amount = dot(world, chest_direction)
        fleck = (x - origin_x) * 5 + (y - origin_y) * 3
        flecked = fleck % 7 == 0
        if facing_amount > 0.25:
            glyph = shade(
                '345', normal, shift=-1 if flecked and elevation < 30 and facing_amount < 0.9 else 0
            )
        elif facing_amount > -0.35:
            glyph = shade('2345', normal)
        else:
            glyph = shade('1223', normal)
            if (fleck * 3) % 11 == 0:
                glyph = '4'
        for wing_center in wing_centers:
            taper = (elevation + 64.0) / 118.0
            if (
                taper > 0.0
                and abs(angle_difference(azimuth, wing_center)) <= 50.0 * math.sqrt(taper)
                and elevation < 52.0
            ):
                feather_line = int((elevation + 64.0) / 10.0) % 2 == 0 and elevation < 20.0
                glyph = shade(WING, normal, shift=-1 if feather_line else 0)
                if (x * 3 + y * 2) % 5 == 0 and -34.0 < elevation < 30.0:
                    glyph = '5'
                if elevation < -34.0 and (x + y) % 2 == 0:
                    glyph = '5' if elevation < -48.0 else 'N'
        # the glass bulb on the chest, placed by angle so it foreshortens with the turn
        relative = angle_difference(azimuth, yaw)
        if abs(relative) < 85.0:
            ratio = (relative / GLOBE_HALF_AZIMUTH) ** 2 + (
                (elevation - GLOBE_CENTER_ELEVATION) / GLOBE_HALF_ELEVATION
            ) ** 2
            if ratio <= 1.0:
                glyph = _glass_glyph(normal, ratio, relative, elevation, pose.gem)
            elif (
                abs(relative) <= 15.0
                and -50.0 < elevation <= GLOBE_CENTER_ELEVATION - GLOBE_HALF_ELEVATION + 3.0
            ):
                glyph = 'a'  # glass neck
            elif abs(relative) <= 17.0 and -68.0 < elevation <= -50.0:
                glyph = (
                    'c'
                    if elevation < -57.0 and elevation > -62.0
                    else ('y' if dot(normal, LIGHT) > 0.2 else 'Y')
                )
        canvas.set(x, y, glyph)
    _draw_filament(
        canvas,
        yaw,
        pose,
        center_x=center_x,
        center_y=center_y,
        radius_x=radius_x,
        radius_y=radius_y,
    )
    bottom = round(center_y + radius_y) - 1
    for column in range(round(center_x - radius_x) + 1, round(center_x + radius_x)):
        if (column - origin_x) % 3 == 0 and canvas.get(column, bottom + 1) == KEY:
            canvas.set(column, bottom + 1, '2')


def _project_chest(
    yaw: float,
    azimuth: float,
    elevation: float,
    *,
    center_x: float,
    center_y: float,
    radius_x: float,
    radius_y: float,
) -> tuple[int, int, float]:
    direction = direction_vector(yaw + azimuth, elevation)
    screen_x, screen_y, depth = project(direction, center_x, center_y, radius_x, radius_y)
    return round(screen_x - 0.5), round(screen_y - 0.5), depth


def _draw_filament(
    canvas: Canvas,
    yaw: float,
    pose: Pose,
    *,
    center_x: float,
    center_y: float,
    radius_x: float,
    radius_y: float,
) -> None:
    """The tungsten filament: a W between two posts, dim when idle, hot and white at a blaze."""
    gem = pose.gem
    if gem < 0.2:
        glow, hot, post = 'S', 'S', 'S'
    elif gem < 0.5:
        glow, hot, post = 'R', 'O', 'S'
    elif gem < 0.8:
        glow, hot, post = 'O', 'P', 'R'
    else:
        glow, hot, post = 'O', 'R', 'R'
    kwargs = {
        'center_x': center_x,
        'center_y': center_y,
        'radius_x': radius_x,
        'radius_y': radius_y,
    }
    for path, glyph in ((POST_LEFT, post), (POST_RIGHT, post)):
        start = _project_chest(yaw, *path[0], **kwargs)
        end = _project_chest(yaw, *path[1], **kwargs)
        if start[2] > 0.3 and end[2] > 0.3:
            _line_over_glass(canvas, start, end, glyph)
    points = [
        _project_chest(yaw, azimuth, elevation, **kwargs) for azimuth, elevation in FILAMENT_POINTS
    ]
    for first, second in zip(points, points[1:], strict=False):
        if first[2] > 0.25 and second[2] > 0.25:
            _line_over_glass(canvas, first, second, glow)
    for point in points[1:4]:
        if point[2] > 0.25 and gem >= 0.2:
            canvas.set(point[0], point[1], hot)


def _line_over_glass(
    canvas: Canvas, start: tuple[int, int, float], end: tuple[int, int, float], glyph: str
) -> None:
    steps = max(abs(end[0] - start[0]), abs(end[1] - start[1]), 1)
    for step in range(steps + 1):
        x = round(start[0] + (end[0] - start[0]) * step / steps)
        y = round(start[1] + (end[1] - start[1]) * step / steps)
        if canvas.get(x, y) in 'abefgWvQS':
            canvas.set(x, y, glyph)


def _spread_wing(
    canvas: Canvas, yaw: float, pose: Pose, side: int, *, center_x: float, center_y: float
) -> None:
    radians = math.radians(yaw)
    facing = (math.sin(radians), 0.0, math.cos(radians))
    lateral = (math.cos(radians) * side, 0.0, -math.sin(radians) * side)
    angle = math.radians(pose.wing_angle)
    up = (0.0, 1.0, 0.0)
    span, chord = pose.wing_span, pose.wing_chord
    shoulder = tuple(lateral[i] * 5.0 + up[i] * 2.2 for i in range(3))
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
                glyph = '5'  # cream feather tips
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
                glyph = '5' if near else '3'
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


def head_pixels(
    center_x: float, center_y: float, radius_x: float, radius_y: float
) -> Iterator[tuple[int, int, Vector]]:
    """Yield (x, y, view normal) for a broad flat-topped head: a squarish ellipse, flat above."""
    for y in range(math.floor(center_y - radius_y), math.ceil(center_y + radius_y) + 1):
        for x in range(math.floor(center_x - radius_x), math.ceil(center_x + radius_x) + 1):
            u = (x + 0.5 - center_x) / radius_x
            v = (center_y - (y + 0.5)) / radius_y
            shape = abs(u) ** 2.5 + (abs(v) ** 3.4 if v > 0 else v * v)
            if shape <= 1.0:
                flat = max(0.05, 1.0 - u * u - v * v)
                length = math.sqrt(u * u + v * v + flat)
                yield x, y, (u / length, v / length, math.sqrt(flat) / length)


def draw_head(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """Head: cream face, amber crown with flecks, big round eyes, white brows, beak, nape spots."""
    # The head turns about 28 degrees toward the viewer so side views still show a cheek and an eye.
    head_yaw = yaw + pose.head_turn - 28.0 * math.sin(math.radians(yaw))
    radius_x, radius_y = HEAD_RADII
    origin_x, origin_y = round(center_x), round(center_y)
    eye_elevation = EYE_ELEVATION + pose.head_nod
    eye_directions = [
        direction_vector(head_yaw + side * EYE_AZIMUTH, eye_elevation) for side in (-1, 1)
    ]
    sockets: list[set[tuple[int, int]]] = [set(), set()]
    for x, y, normal in head_pixels(center_x, center_y, radius_x, radius_y):
        world = view_to_world(*normal)
        elevation = math.degrees(math.asin(max(-1.0, min(1.0, world[1]))))
        azimuth = math.degrees(math.atan2(world[0], world[2]))
        relative = angle_difference(azimuth, head_yaw)
        facing_amount = math.cos(math.radians(relative)) * math.cos(math.radians(elevation))
        fleck = (x - origin_x) * 7 + (y - origin_y) * 4
        if elevation > 52.0 or facing_amount < -0.2:
            glyph = shade('1223', normal)  # amber crown and nape
            if fleck % 9 == 0:
                glyph = '4'
        elif facing_amount > 0.3 and elevation < 46.0:
            glyph = shade('345', normal)  # the cream face
        else:
            glyph = shade('2345', normal)
            if fleck % 9 == 0:
                glyph = '3'
        for index, side in enumerate((-1, 1)):
            offset_azimuth = angle_difference(azimuth, head_yaw + side * EYE_AZIMUTH) * math.cos(
                math.radians(elevation)
            )
            offset_elevation = elevation - eye_elevation
            distance = (
                abs(offset_azimuth / EYE_HALF_WIDTH) ** 3
                + abs(offset_elevation / EYE_HALF_HEIGHT) ** 3
            )
            if distance <= 1.0 and facing_amount > 0.0:
                glyph = '7'
                sockets[index].add((x, y))
            elif distance <= 1.8 and facing_amount > 0.0:
                glyph = '8' if dot(normal, LIGHT) > 0.3 else '7'
        canvas.set(x, y, glyph)
    # the nape spots: a false face on the back of the head, seen from behind
    for side in (-1, 1):
        direction = direction_vector(head_yaw + 180.0 + side * 24.0, 6.0)
        spot_x, spot_y, depth = project(direction, center_x, center_y, radius_x, radius_y)
        if depth > 0.25:
            cell_x, cell_y = round(spot_x - 0.5), round(spot_y - 0.5)
            squeeze = depth < 0.55
            pattern = ['.ooo.', 'oGGGo', 'oGGGo', '.ooo.'] if not squeeze else ['o', 'G', 'G', 'o']
            canvas.bitmap(pattern, cell_x - (0 if squeeze else 2), cell_y - 1)
    # eyes: ring, glass and the shape of the mood
    for index, name in enumerate((pose.eye_left, pose.eye_right)):
        center_screen = project(eye_directions[index], center_x, center_y, radius_x, radius_y)
        depth = center_screen[2]
        socket = sockets[index]
        if not socket or depth < 0.3:
            continue
        ys = [y for _, y in socket]
        top, bottom = min(ys), max(ys)
        lid_limit = top + (bottom - top + 1) * pose.eye_lid if pose.eye_lid > 0.0 else -99
        open_cells = {cell for cell in socket if cell[1] >= lid_limit}
        if name in FACE_BACKGROUND:  # closed or arched eyes show face feathers, not a dark socket
            for x, y in socket:
                canvas.set(x, y, '4')
        for x, y in socket:
            if y < lid_limit:
                canvas.set(x, y, '4')
        if pose.eye_lid > 0.0 and lid_limit > top:
            for x, y in socket:
                if y == math.ceil(lid_limit):
                    canvas.set(x, y, '1')
        if name in EYE_GLYPHS:
            rows = EYE_GLYPHS[name]
            width = max(1, min(5, round(5 * depth * 1.1)))
            columns = {5: [0, 1, 2, 3, 4], 4: [0, 1, 3, 4], 3: [0, 2, 4], 2: [1, 3], 1: [2]}[width]
            squashed = [''.join(row[column] for column in columns) for row in rows]
            left = round(center_screen[0] - width / 2.0)
            top_row = round(center_screen[1] - 2.5)
            canvas.bitmap(squashed, left, top_row, clip=open_cells)
    # white brow stripes above each eye
    for index, side in enumerate((-1, 1)):
        socket = sockets[index]
        if (
            not socket
            or project(eye_directions[index], center_x, center_y, radius_x, radius_y)[2] < 0.3
        ):
            continue
        xs = [x for x, _ in socket]
        low, high = min(xs), max(xs)
        top = min(y for _, y in socket)
        for x in range(low - 1, high + 2):
            inner = (
                ((x - low) / max(1, high - low)) if side < 0 else ((high - x) / max(1, high - low))
            )
            row = top - 2 - pose.brow_raise + round(pose.brow_tilt * max(0.0, min(1.0, inner)))
            if canvas.get(x, row) in '2345':
                canvas.set(x, row, 'G')
    # beak
    beak_direction = direction_vector(head_yaw, -14.0 + pose.head_nod)
    base_x, base_y, depth = project(beak_direction, center_x, center_y, radius_x, radius_y)
    if depth > 0.15:
        cell_x, cell_y = round(base_x - 0.5), round(base_y - 0.5)
        if depth > 0.7:  # facing the viewer: a small hooked beak
            canvas.set(cell_x, cell_y - 1, 'B')
            canvas.set(cell_x - 1, cell_y - 1, 'B')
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
        for gap in range(pose.beak_open):  # the gape: dark mouth, an orange tongue at the bottom
            glyph = 'R' if gap == pose.beak_open - 1 and gap > 0 else 'S'
            canvas.set(cell_x, cell_y + 2 + gap, glyph)
            canvas.set(cell_x - 1, cell_y + 2 + gap, glyph)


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
