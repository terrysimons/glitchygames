"""Ogham: palette and drawing API for the 32x32 glyph-grid owl.

Design: an owl like a carved standing stone or birch stave. A tall, slab-sided body of weathered
gray stone on the back and birch-white on the belly (with birch bark's dark horizontal dashes),
a flat-topped head with a heavy brow ridge, two twig ear tufts with a moss leaf, and glowing
lichen-gold eyes sunk in dark hollows. A vertical stem line runs down the chest (and the back)
carrying the ogham letters of OGAM (onn, gort, ailm, muin) in glowing Lucid cyan, read bottom
to top. See NOTES.md for how the strokes were verified.

Everything is a function of a yaw angle. The body and head are shaded slabs (superellipses)
lit from the upper left, and every part (eyes, beak, tufts, stem) is placed by angle, so the
eight directions come from one code path and cannot drift apart. The structure follows Hertz's
owl.py (same sheet format and pose model); the drawing is Ogham's own.

Conventions: x grows right, y grows down, a frame is a list of 32 strings of 32 glyphs.
The ogham strokes are drawn in screen space with one fixed handedness and are never mirrored.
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

# glyph: (red, green, blue, alpha). Same glyph letters as the other owls' palettes so the
# emote modules' reserved glyphs line up; the colors are Ogham's own.
PALETTE: dict[str, tuple[int, int, int, int]] = {
    '@': (255, 0, 255, 255),  # transparency key
    'o': (18, 16, 24, 255),  # outline
    # stone/feather ramp, dark to light
    '1': (46, 44, 54, 255),
    '2': (84, 84, 90, 255),
    '3': (128, 128, 126, 255),
    '4': (176, 174, 164, 255),
    '5': (226, 222, 206, 255),
    # eye hollow and the brow ridge around it
    '6': (12, 12, 18, 255),  # hollow
    '7': (50, 50, 58, 255),  # brow dark
    '8': (96, 96, 100, 255),  # brow mid
    '9': (150, 148, 138, 255),  # brow lit
    # belly ramp, dark to light (birch white)
    'a': (150, 146, 134, 255),
    'b': (190, 186, 172, 255),
    'e': (224, 220, 204, 255),
    'f': (248, 246, 234, 255),
    # wing ramp (slate with a lichen tint)
    'k': (34, 42, 48, 255),
    'K': (62, 74, 76, 255),
    'n': (98, 114, 104, 255),
    'N': (146, 164, 134, 255),
    # small highlights
    'g': (206, 214, 208, 255),  # pale specular, tears
    'G': (250, 250, 244, 255),  # specular
    'h': (130, 152, 164, 255),  # cool rim
    # nickel (idea bulb base)
    'y': (176, 182, 190, 255),
    'Y': (100, 104, 114, 255),
    'Z': (232, 236, 240, 255),
    # lichen gold (eyes) and moss
    'O': (232, 190, 60, 255),  # eye glow
    'P': (255, 226, 130, 255),  # hot
    'Q': (255, 250, 215, 255),  # white-hot
    'R': (84, 132, 64, 255),  # moss
    'S': (72, 52, 20, 255),  # unlit eye
    'H': (79, 227, 255, 60),  # cyan halo near
    'I': (79, 227, 255, 28),  # cyan halo far
    # Lucid cyan
    'c': (79, 227, 255, 255),
    'C': (214, 252, 255, 255),
    'd': (24, 74, 92, 255),  # stem groove, dim stroke
    # beak and feet (aged bone and amber)
    'B': (214, 170, 78, 255),
    't': (140, 100, 44, 255),
    # ground shadow
    'z': (0, 0, 0, 96),
    'x': (0, 0, 0, 48),
}

# Soft glyphs are not part of the silhouette: no outline is drawn around them.
SOFT_GLYPHS = frozenset('HIzx')

EYE_HALF_WIDTH = 22.0  # degrees of azimuth
EYE_HALF_HEIGHT = 24.0  # degrees of elevation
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
# Eye shapes drawn in the hollows (3 wide, 5 tall, centered): 'O' glow, 'P' hot, 'Q' white-hot.
# Other letters are literal palette colors (hearts, anger red, ...).
# --------------------------------------------------------------------------------------
EYE_GLYPHS: dict[str, list[str]] = {
    'open': ['.O.', 'OPO', 'PQP', 'OPO', '.O.'],
    'low': ['...', '.O.', 'OPO', '.O.', '...'],
    'ring': ['OOO', 'O.O', 'O.O', 'O.O', 'OOO'],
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

# Names the emote modules inherited from the oscilloscope owl, mapped to eye shapes.
EYE_ALIASES: dict[str, str] = {
    'sine': 'open',
    'sine_fast': 'open',
    'sine_slow': 'open',
    'sine_low': 'low',
    'square': 'ring',
    'square_fast': 'ring',
    'spike': 'caret',
    'spike_fast': 'caret',
    'blip': 'dot',
    'flat': 'line',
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
    eye_left: str = 'open'  # an EYE_GLYPHS name (or alias), or '' for a dark hollow
    eye_right: str = 'open'
    eye_phase: float = 0.0  # unused by the stone eyes, kept for the shared module API
    eye_lid: float = 0.0  # 0 open .. 1 closed (lid comes down from the top)
    eye_look_azimuth: float = 0.0  # degrees the eyes glance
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
    glow: float = 0.0  # outer cyan halo strength 0..1
    gem: float = 0.6  # ogham stroke brightness 0..1 (below 0.3 the strokes are dim)
    tuft_lift: float = 0.0  # twig tufts: pixels added to the height (negative lowers)
    tail_phase: float = 0.0  # unused sway phase kept for the shared module API
    tail_lift: float = 0.0  # tail pixels raised at the tip
    reading: int = -1  # -1: all strokes lit alike; 0..5: strokes lit up to this one, bottom to top


# --------------------------------------------------------------------------------------
# Parts
# --------------------------------------------------------------------------------------
BODY_CENTER = (16.0, 20.5)
BODY_RADII = (6.2, 8.0)
BODY_POWER = 3.2
HEAD_CENTER = (16.0, 7.4)
HEAD_RADII = (8.0, 5.6)
HEAD_POWER = 3.0


def slab_pixels(
    center_x: float, center_y: float, radius_x: float, radius_y: float, power: float
) -> Iterator[tuple[int, int, Vector]]:
    """Like ellipsoid_pixels, but the outline is a superellipse: a slab with rounded corners.

    The corners outside the inscribed ellipse get an edge-on normal so they shade like a rim.
    """
    for y in range(math.floor(center_y - radius_y), math.ceil(center_y + radius_y) + 1):
        for x in range(math.floor(center_x - radius_x), math.ceil(center_x + radius_x) + 1):
            u = (x + 0.5 - center_x) / radius_x
            v = (center_y - (y + 0.5)) / radius_y
            if abs(u) ** power + abs(v) ** power > 1.0:
                continue
            squared = u * u + v * v
            if squared <= 1.0:
                yield x, y, (u, v, math.sqrt(1.0 - squared))
            else:
                length = math.sqrt(squared)
                yield x, y, (u / length, v / length, 0.0)


def bark_dash(x: int, y: int, origin_x: int, origin_y: int) -> bool:
    """Birch bark's dark horizontal dashes (lenticels): short, in staggered rows."""
    row = y - origin_y
    if row % 3 != 0:
        return False
    return ((x - origin_x) + (row // 3) * 5) % 7 in (0, 1)


def weather(x: int, y: int) -> int:
    """Stone weathering: -1 for a pit, +1 for a chip, 0 elsewhere (fixed in screen space)."""
    if (x * 5 + y * 11) % 13 == 0:
        return -1
    if (x * 3 + y * 7) % 17 == 0:
        return 1
    return 0


def draw_shadow(canvas: Canvas, *, center_x: float, scale: float = 1.0) -> None:
    """Soft two-ring ground shadow in the last rows. Paints empty pixels only."""
    if scale <= 0.05:
        return
    for x, y, normal in ellipsoid_pixels(center_x, 30.8, 7.0 * scale, 1.9 * scale):
        canvas.set(x, y, 'z' if normal[2] > 0.55 else 'x', only_empty=True)


def draw_feet(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, bottom: int = 28) -> None:
    """Two short bone-colored feet. Toes point where the owl faces. Draw before the body."""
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
    """A short fan of five barred tail feathers (stone gray with one birch-white band)."""
    facing = direction_vector(yaw, 0)
    side_view = abs(facing[0])
    front_view = 1.0 - side_view
    away = facing[2] < -0.2
    base_x = center_x - facing[0] * 3.0
    base_y = center_y + 3.5 + (5.2 if away else 3.0) * front_view
    travel = (-facing[0] * 0.95, 0.3 + 0.7 * front_view)
    spread_axis = (front_view, side_view)
    reach = 0.5 + 0.5 * side_view
    if away:
        reach = max(reach, 0.6)
    for strand, length in ((-2, 4.0), (-1, 6.0), (0, 7.5), (1, 6.0), (2, 4.0)):
        length *= reach
        steps = max(2, int(length * 2))
        previous: tuple[int, int] | None = None
        for step in range(steps + 1):
            along = step / steps
            fan = strand * (0.7 + 0.5 * front_view) * along * 1.4
            x = base_x + travel[0] * length * along + spread_axis[0] * fan
            y = (
                base_y
                + travel[1] * length * along
                + spread_axis[1] * fan * 0.8
                - pose.tail_lift * along
            )
            cell = (round(x - 0.5), round(y - 0.5))
            if cell == previous:
                continue
            previous = cell
            glyph = '3'
            if 0.45 <= along < 0.65:
                glyph = '5'
            elif along >= 0.85:
                glyph = '2'
            canvas.set(*cell, glyph)


# The ogham letters of OGAM, top to bottom on the body (they read bottom to top):
# muin (1 slanted stroke), ailm (1 short crossing stroke), gort (2 slanted strokes), onn (2 short
# crossing strokes). Offsets are in rows from the body's nominal center row (20).
# 'slant' is the muin-group stroke: on a vertical stem read bottom to top it leans like a
# backslash (see NOTES.md); 'cross' is the vowel stroke, perpendicular to the stem.
OGHAM_STROKES = (
    (-6, 'slant'),  # M, muin
    (-3, 'cross'),  # A, ailm
    (0, 'slant'),  # G, gort (first stroke)
    (2, 'slant'),  # G, gort (second stroke)
    (5, 'cross'),  # O, onn (first stroke)
    (7, 'cross'),  # O, onn (second stroke)
)
STEM_TOP_ROW_OFFSET = -7
STEM_BOTTOM_ROW_OFFSET = 8
OGHAM_MIN_DEPTH = 0.5


def stem_column(azimuth: float, row: int, *, center_x: float, center_y: float) -> tuple[int, float]:
    """Screen column and depth of the body meridian at `azimuth` where it crosses screen `row`."""
    best = (999.0, 0, 0.0)
    for elevation_tenths in range(-850, 851, 5):
        direction = direction_vector(azimuth, elevation_tenths / 10.0)
        screen_x, screen_y, depth = project(
            direction, center_x, center_y, BODY_RADII[0], BODY_RADII[1]
        )
        distance = abs(screen_y - (row + 0.5))
        if distance < best[0]:
            best = (distance, round(screen_x - 0.5), depth)
    return best[1], best[2]


def draw_ogham_stem(
    canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float
) -> None:
    """The stem line with the strokes of OGAM, on the chest and, identically, on the back.

    Strokes are placed in screen space and always have the same handedness: the stroke shapes
    are never mirrored, whichever way the owl faces.
    """
    base_row = round(center_y - 0.5)

    def set_on_body(x: int, y: int, glyph: str) -> None:
        if canvas.get(x, y) != KEY:  # strokes never spill past the silhouette
            canvas.set(x, y, glyph)

    bright = 'c' if pose.gem >= 0.3 else 'd'
    hot = 'C' if pose.gem >= 0.75 else bright
    for azimuth in (yaw, yaw + 180.0):
        facing = math.cos(
            math.radians(azimuth)
        )  # 1 square to the viewer, 0 edge-on, negative hidden
        if facing < OGHAM_MIN_DEPTH:
            continue
        # the chest is a flat face, so the stem is a straight vertical line at the meridian's column
        column, _ = stem_column(azimuth, base_row, center_x=center_x, center_y=center_y)
        for row in range(base_row + STEM_TOP_ROW_OFFSET, base_row + STEM_BOTTOM_ROW_OFFSET + 1):
            set_on_body(column, row, 'd')
        for list_index, (offset, kind) in enumerate(OGHAM_STROKES):
            row = base_row + offset
            bottom_to_top = len(OGHAM_STROKES) - 1 - list_index
            lit = pose.reading < 0 or bottom_to_top <= pose.reading
            bright = ('c' if pose.gem >= 0.3 else 'd') if lit else 'd'
            hot = ('C' if pose.gem >= 0.75 or pose.reading >= 0 else bright) if lit else 'd'
            if pose.reading == bottom_to_top:
                bright = hot = 'C'
            if kind == 'cross':
                half = 2 if facing > 0.6 else 1
                for step in range(-half, half + 1):
                    set_on_body(column + step, row, bright)
            else:
                for step in (-1, 0, 1):  # backslash: left end up, right end down
                    set_on_body(column + step, row + step, bright)
            set_on_body(column, row, hot)


def draw_body(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """The torso: weathered stone back, birch belly with bark dashes, folded wings, ogham stem."""
    radius_x = BODY_RADII[0] + 0.4 * pose.breath
    radius_y = BODY_RADII[1] + 0.25 * pose.breath
    belly_direction = direction_vector(yaw, -6)
    belly_cos = math.cos(math.radians(46))
    wing_centers = [yaw + 104.0, yaw - 104.0] if pose.wings == 'folded' else []
    origin_x, origin_y = round(center_x), round(center_y)
    for x, y, normal in slab_pixels(center_x, center_y, radius_x, radius_y, BODY_POWER):
        world = view_to_world(*normal)
        glyph = shade(FEATHER, normal, shift=weather(x, y))
        if dot(world, belly_direction) > belly_cos:
            dash = -3 if bark_dash(x, y, origin_x, origin_y) else 0
            glyph = shade(BELLY, normal, shift=dash)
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
                if elevation < -34.0 and (x + y) % 2 == 0:
                    glyph = 'R' if elevation < -48.0 else 'N'
        canvas.set(x, y, glyph)
    draw_ogham_stem(canvas, yaw, pose, center_x=center_x, center_y=center_y)


def _spread_wing(
    canvas: Canvas, yaw: float, pose: Pose, side: int, *, center_x: float, center_y: float
) -> None:
    radians = math.radians(yaw)
    facing = (math.sin(radians), 0.0, math.cos(radians))
    lateral = (math.cos(radians) * side, 0.0, -math.sin(radians) * side)
    angle = math.radians(pose.wing_angle)
    up = (0.0, 1.0, 0.0)
    span, chord = pose.wing_span, pose.wing_chord
    shoulder = tuple(lateral[i] * 4.4 + up[i] * 3.4 for i in range(3))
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
        # blunt, stepped trailing edge: each feather ends square, like split slate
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
                glyph = '5'  # birch-white feather tips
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
        center_y - 3.4 - (0.0 if near else 1.5),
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


def _tufts(
    canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float, behind: bool
) -> None:
    """Two twig ear tufts, each ending in a moss leaf. They sit on the head's shoulders."""
    radius_x, radius_y = HEAD_RADII
    height = 3.0 + pose.tuft_lift
    for side in (-1, 1):
        direction = direction_vector(yaw + side * 62.0, 38.0)
        base_x, base_y, depth = project(direction, center_x, center_y, radius_x, radius_y)
        if (depth < 0.0) != behind:
            continue
        outward = 1 if base_x >= center_x else -1
        length = max(1.0, height)
        start = (round(base_x - 0.5), round(base_y - 0.5))
        tip = (start[0] + outward * 1, max(1, start[1] - round(length)))
        canvas.line(start[0], start[1], tip[0], tip[1], '4')
        canvas.line(start[0] - outward, start[1], tip[0] - outward, tip[1] + 1, '3')
        canvas.set(tip[0], tip[1], 'R')
        canvas.set(tip[0] + outward, tip[1], 'R')
        canvas.set(tip[0] + outward, tip[1] + 1, 'R')


def _false_eyes(canvas: Canvas, head_yaw: float, *, center_x: float, center_y: float) -> None:
    """Pale 'false eyes' on the nape: markings that make the back of the head read as a head."""
    radius_x, radius_y = HEAD_RADII
    for x, y, normal in slab_pixels(center_x, center_y, radius_x, radius_y, HEAD_POWER):
        world = view_to_world(*normal)
        azimuth = math.degrees(math.atan2(world[0], world[2]))
        elevation = math.degrees(math.asin(max(-1.0, min(1.0, world[1]))))
        for side in (-1, 1):
            offset = angle_difference(azimuth, head_yaw + 180.0 + side * 30.0) * math.cos(
                math.radians(elevation)
            )
            distance = (offset / 16.0) ** 2 + ((elevation - 6.0) / 22.0) ** 2
            if distance <= 0.22:
                canvas.set(x, y, '1')
            elif distance <= 1.0:
                canvas.set(x, y, '5')


def draw_head(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """Head: flat-topped stone with a brow ridge, glowing eyes in dark hollows, beak, twig tufts."""
    # The head turns about 28 degrees toward the viewer so side views still show a cheek and an eye.
    head_yaw = yaw + pose.head_turn - 28.0 * math.sin(math.radians(yaw))
    radius_x, radius_y = HEAD_RADII
    _tufts(canvas, head_yaw, pose, center_x=center_x, center_y=center_y, behind=True)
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
    for x, y, normal in slab_pixels(center_x, center_y, radius_x, radius_y, HEAD_POWER):
        world = view_to_world(*normal)
        elevation = math.degrees(math.asin(max(-1.0, min(1.0, world[1]))))
        glyph = shade(FEATHER, normal, shift=weather(x, y))
        azimuth = math.degrees(math.atan2(world[0], world[2]))
        for index, side in enumerate((-1, 1)):
            offset_azimuth = angle_difference(azimuth, head_yaw + side * eye_azimuth) * math.cos(
                math.radians(elevation)
            )
            offset_elevation = elevation - eye_elevation
            # a superellipse: a rounded hollow with a stone brow ridge around it
            distance = (
                abs(offset_azimuth / EYE_HALF_WIDTH) ** 3
                + abs(offset_elevation / EYE_HALF_HEIGHT) ** 3
            )
            if distance <= 1.0:
                glyph = '6'
                sockets[index].add((x, y))
            elif distance <= 1.55:
                glyph = (
                    '9'
                    if dot(normal, LIGHT) > 0.35
                    else ('8' if dot(normal, LIGHT) > -0.1 else '7')
                )
        rim = normal[2] < 0.42
        if glyph in FEATHER and rim and dot(normal, LIGHT) > 0.62 and normal[1] > 0.15:
            glyph = 'g'
        canvas.set(x, y, glyph)
    if math.cos(math.radians(head_yaw)) < -0.2:
        _false_eyes(canvas, head_yaw, center_x=center_x, center_y=center_y)
    # eyes: the glowing shape sits in the hollow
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
        glyph_name = EYE_ALIASES.get(glyph_name, glyph_name)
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
    _tufts(canvas, head_yaw, pose, center_x=center_x, center_y=center_y, behind=False)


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
    canvas.halo(pose.glow * 0.55)
    draw_shadow(canvas, center_x=16.0 + pose.shadow_dx, scale=pose.shadow)


def owl_rows(direction: str, pose: Pose | None = None) -> list[str]:
    """Convenience: the finished frame as 32 strings."""
    return draw_owl(direction, pose).rows()
