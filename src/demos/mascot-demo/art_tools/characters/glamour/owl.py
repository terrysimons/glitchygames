"""Glamour: palette and drawing API for the 32x32 glyph-grid owl.

Design: Glamour is the illusion-magic owl, a plump show-off. Opaque, pearly feathers whose hue
sweeps through a rainbow (gold, green, teal, blue, violet and back) as a band that travels
across the body and around the loop; a heart-shaped pearl face with big dark eyes, Lucid-cyan
irises and long lashes; three curling plumes on the crown; a fan of five plume feathers for a
tail, each with a gold-and-cyan eyespot; a cyan jewel on the chest. A show-off's mirror-image
decoy can stand beside it (pose.decoy_gap).

Everything is a function of a yaw angle. Body and head are shaded ellipsoids lit from the upper
left; every part is placed on the sphere by angle, so the eight directions come from one code
path (west views are rendered, never mirrored, so lighting and the wink side stay right).
The structure follows Hertz's owl.py (same sheet format and pose model); the drawing is
Glamour's own.

Conventions: x grows right, y grows down, a frame is a list of 32 strings of 32 glyphs.
"""

import colorsys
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

# Iridescent hue states, in the order the sheen travels: gold, green, teal, blue, violet. The
# sheen ping-pongs through them (gold ... violet ... gold), so it never touches magenta.
HUE_DEGREES = (42.0, 135.0, 178.0, 222.0, 268.0)
IRIDESCENT = ('efgh', 'ijkl', 'mnpq', 'rstu', 'vwxy')  # glyphs per hue, dark to light
LEVEL_SATURATION_VALUE = ((0.78, 0.36), (0.68, 0.60), (0.52, 0.86), (0.28, 1.0))
SHEEN_CYCLE = 8.0  # sheen units for one full ping-pong (gold to violet and back)

PALETTE: dict[str, tuple[int, int, int, int]] = {
    '@': (255, 0, 255, 255),  # transparency key
    'o': (22, 12, 44, 255),  # outline and eye socket, deep indigo
    # pearl face disc, dark to light
    'A': (122, 112, 156, 255),
    'B': (178, 168, 208, 255),
    'D': (226, 220, 240, 255),
    'E': (252, 250, 255, 255),
    # belly, rose-cream pearl
    'F': (140, 104, 124, 255),
    'G': (200, 160, 172, 255),
    'H': (240, 212, 214, 255),
    'I': (255, 244, 236, 255),
    # Lucid cyan
    'c': (79, 227, 255, 255),
    'C': (214, 252, 255, 255),
    'd': (24, 110, 140, 255),
    'Z': (255, 255, 255, 255),  # sparkle white
    # gold: beak, feet, eyespots
    'K': (255, 214, 80, 255),
    'L': (196, 128, 24, 255),
    # halo and ground shadow
    'M': (226, 214, 255, 58),
    'N': (226, 214, 255, 26),
    'z': (0, 0, 0, 96),
    'x': (0, 0, 0, 48),
    # decoy mirror image: pale glass, dark to light
    'a': (92, 108, 160, 255),
    'b': (150, 170, 216, 255),
    '0': (214, 228, 252, 255),
    # emotes
    'P': (255, 92, 120, 255),  # heart rose
    'Q': (190, 36, 70, 255),  # heart shade
    'R': (255, 196, 206, 255),  # heart highlight
    'S': (150, 214, 255, 255),  # tear light
    'T': (64, 140, 214, 255),  # tear shade
    'U': (255, 64, 32, 255),  # anger red
    'V': (168, 24, 12, 255),  # anger dark red
    'W': (255, 228, 90, 255),  # bulb yellow
    'X': (214, 150, 28, 255),  # bulb amber
    'Y': (255, 251, 214, 255),  # bulb white-hot
}
for _hue, _glyphs in zip(HUE_DEGREES, IRIDESCENT, strict=True):
    for _glyph, (_saturation, _value) in zip(_glyphs, LEVEL_SATURATION_VALUE, strict=True):
        _red, _green, _blue = colorsys.hsv_to_rgb(_hue / 360.0, _saturation, _value)
        PALETTE[_glyph] = (round(_red * 255), round(_green * 255), round(_blue * 255), 255)

# Soft glyphs are not part of the silhouette: no outline is drawn around them.
SOFT_GLYPHS = frozenset('MNzx')
# Glyphs the decoy never copies (outline, shadow, halo).
FACE_RAMP = 'ABDE'
BELLY_RAMP = 'FGHI'

EYE_HALF_WIDTH = 24.0  # degrees of azimuth
EYE_HALF_HEIGHT = 30.0  # degrees of elevation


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

    def halo(self, strength: float, *, near: str = 'M', far: str = 'N') -> None:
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
    return (x, y * math.cos(PITCH) - z * math.sin(PITCH), y * math.sin(PITCH) + z * math.cos(PITCH))


def view_to_world(x: float, y: float, z: float) -> Vector:
    return (
        x,
        y * math.cos(PITCH) + z * math.sin(PITCH),
        -y * math.sin(PITCH) + z * math.cos(PITCH),
    )


def dot(first: Vector, second: Vector) -> float:
    return sum(a * b for a, b in zip(first, second, strict=True))


def shade_level(normal_view: Vector, *, shift: int = 0) -> int:
    """Light level 0 (dark) to 3 (lit) for a view-space normal."""
    lambert = max(0.0, dot(normal_view, LIGHT))
    return min(3, max(0, int((0.08 + 0.8 * lambert) * 4) + shift))


def shade(ramp: str, normal_view: Vector, *, shift: int = 0) -> str:
    return ramp[shade_level(normal_view, shift=shift)]


def iridescent(sheen: float, level: int) -> str:
    """Glyph for a point on the sheen (units of SHEEN_CYCLE per loop) at light level 0..3."""
    wrapped = sheen % SHEEN_CYCLE
    hue = wrapped if wrapped <= 4.0 else SHEEN_CYCLE - wrapped
    return IRIDESCENT[min(4, int(hue + 0.5))][min(3, max(0, level))]


def sheen_at(x: float, y: float, pose: Pose, offset: float = 0.0) -> float:
    """The traveling rainbow band: a diagonal ramp across the screen plus the loop phase."""
    return (
        pose.hue_phase * SHEEN_CYCLE
        + pose.sheen_scale * (0.30 * (x - 16.0) + 0.22 * (y - 16.0))
        + offset
    )


def scallop_cell(x: int, y: int, origin_x: int, origin_y: int) -> bool:
    """True on the dark edge of each scale-like feather (a staggered scallop texture)."""
    return ((x - origin_x) + 2 * ((y - origin_y) % 2)) % 4 == 0 and (y - origin_y) % 2 == 0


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
    view_x, view_y, view_z = world_to_view(*point)
    return center_x + view_x * radius_x, center_y - view_y * radius_y, view_z


def angle_difference(first: float, second: float) -> float:
    return (first - second + 180.0) % 360.0 - 180.0


# --------------------------------------------------------------------------------------
# Eyes. Shapes are 3 wide, 5 tall, centered on a dark socket. 'c' iris, 'C' pale iris, 'd' dark
# iris, 'o' pupil/lid line, 'Z' glint; other glyphs are literal palette colors. EYE_FILL names
# the socket fill for shapes that are not a dark open eye (closed lids show pearl).
# --------------------------------------------------------------------------------------
EYE_GLYPHS: dict[str, list[str]] = {
    'open': ['.c.', 'cZc', 'coc', 'cdc', '.d.'],
    'wide': ['ccc', 'cZc', 'cdc', 'cdc', 'ccc'],
    'dot': ['...', '...', '.Z.', '...', '...'],
    'happy': ['...', '.o.', 'o.o', '...', '...'],
    'closed': ['...', '...', '...', 'ooo', '...'],
    'droop': ['...', '...', 'o.o', '.o.', '...'],
    'laugh_left': ['o..', '.o.', '..o', '.o.', 'o..'],
    'laugh_right': ['..o', '.o.', 'o..', '.o.', '..o'],
    'heart': ['...', 'PRP', 'PPP', '.P.', '...'],
    'star': ['...', '.K.', 'KZK', '.K.', '...'],
    'spiral': ['ccc', 'c.c', 'cZc', 'c..', 'ccc'],
    'sad': ['...', 'cZc', 'cdc', '.d.', '...'],
    'glare_left': ['ooo', 'UoU', 'cUc', 'cdc', '.d.'],
    'glare_right': ['ooo', 'UoU', 'cUc', 'cdc', '.d.'],
    'question': ['ccc', '..c', '.c.', '...', '.c.'],
    'half': ['...', '...', 'cZc', 'cdc', '.d.'],
}
EYE_FILL = dict.fromkeys((
    'happy',
    'closed',
    'droop',
    'laugh_left',
    'laugh_right',
))  # None keeps the pearl face


class Pose(BaseModel):
    """Everything a frame may vary. All defaults give the neutral standing owl."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    body_dx: int = 0
    body_dy: int = 0
    breath: float = 0.0  # 0..1, fattens the body slightly
    head_dx: int = 0
    head_dy: int = 0
    head_turn: float = 0.0  # degrees the head turns away from the body yaw
    head_nod: float = 0.0  # degrees of pitch added to eye/beak elevation
    eye_left: str = 'open'  # an EYE_GLYPHS name, or '' for a dark socket
    eye_right: str = 'open'
    eye_lid: float = 0.0  # 0 open .. 1 closed (lid comes down from the top)
    eye_look_azimuth: float = 0.0
    eye_look_elevation: float = 0.0
    lashes: bool = True
    beak_open: int = 0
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
    glow: float = 0.5
    gem: float = 0.7  # chest jewel brightness 0..1
    tuft_lift: float = 0.0  # plumes: pixels added to their height (negative lowers)
    sheen_scale: float = 1.0  # spatial spread of the rainbow band (small = nearly one hue)
    hue_phase: float = 0.0  # 0..1 is one full rainbow ping-pong around the loop
    tail_phase: float = 0.0  # tail sway (0..1 is one cycle)
    tail_sway: float = 0.12  # radians of sway amplitude
    tail_spread: float = 0.0  # 0 closed fan .. 1 wide flaunted fan
    tail_lift: float = 0.0
    decoy_gap: int = 0  # >0 draws a mirror-image decoy this many pixels to the right


# --------------------------------------------------------------------------------------
# Parts
# --------------------------------------------------------------------------------------
BODY_CENTER = (16.0, 20.8)
BODY_RADII = (6.0, 5.8)
HEAD_CENTER = (16.0, 12.2)
HEAD_RADII = (8.4, 6.8)


def draw_shadow(canvas: Canvas, *, center_x: float, scale: float = 1.0) -> None:
    if scale <= 0.05:
        return
    for x, y, normal in ellipsoid_pixels(center_x, 30.8, 7.0 * scale, 1.9 * scale):
        canvas.set(x, y, 'z' if normal[2] > 0.55 else 'x', only_empty=True)


def draw_feet(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, bottom: int) -> None:
    """Two thin gold feet. Toes point where the owl faces. Draw before the body."""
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
        canvas.set(base_x, base_y, 'K')
        canvas.set(base_x, base_y + 1, 'K')
        canvas.set(toe_x, toe_y + 1, 'K')
        canvas.set(toe_x, toe_y + 2, 'L')
        if abs(facing[0]) < 0.4:
            canvas.set(base_x + 1, base_y + 1, 'K')
            canvas.set(base_x - 1, base_y + 1, 'K')


def draw_tail(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """A fan of five plume feathers, each a different point on the rainbow, with an eyespot tip.

    Seen from behind the fan hangs over the lower back like a peacock's; from the side it
    streams back; from the front a few tips peek out below the belly.
    """
    facing = direction_vector(yaw, 0)
    side_view = abs(facing[0])
    front_view = 1.0 - side_view
    away = math.cos(math.radians(yaw)) < -0.2
    base_x = center_x - facing[0] * 3.0
    base_y = center_y + (-1.0 if away else 3.0)
    if away:
        # hangs over the rump like a peacock's train, so the back shows a rainbow fan
        center_angle = math.atan2(1.0, -facing[0] * 0.5)
        spread = math.radians(
            130.0 + 30.0 * pose.tail_spread - (40.0 if pose.wings == 'spread' else 0.0)
        )
        reach = 9.5 + 1.0 * pose.tail_spread - (1.5 if pose.wings == 'spread' else 0.0)
    else:
        center_angle = math.atan2(0.55 + 0.45 * front_view, -facing[0] * 0.95)
        spread = math.radians(52.0 + 36.0 * pose.tail_spread)
        reach = (6.5 + 3.5 * side_view) * (1.0 + 0.25 * pose.tail_spread)
    order = sorted(range(5), key=lambda index: -abs(index - 2))
    for index in order:
        offset = (index - 2) / 2.0
        sway = pose.tail_sway * math.sin(2.0 * math.pi * (pose.tail_phase + index * 0.12))
        angle = center_angle + offset * spread / 2.0 + sway
        length = reach * (1.0 - 0.22 * abs(offset))
        direction = (math.cos(angle), math.sin(angle))
        normal = (-direction[1], direction[0])
        steps = max(4, int(length * 2))
        previous: tuple[int, int] | None = None
        for step in range(steps + 1):
            along = step / steps
            px = base_x + direction[0] * length * along
            py = base_y + direction[1] * length * along - pose.tail_lift * along
            cell = (round(px - 0.5), round(py - 0.5))
            if cell == previous:
                continue
            previous = cell
            sheen = sheen_at(px, py, pose, offset=index * 1.1 + 2.0)
            width_pixels = 2 if along < 0.8 else 1
            canvas.set(cell[0], cell[1], iridescent(sheen, 1 if along < 0.5 else 2))
            if away and 0.2 < along < 0.85:
                canvas.set(
                    round(px - normal[0] * 0.9 - 0.5),
                    round(py - normal[1] * 0.9 - 0.5),
                    iridescent(sheen, 2),
                )
            if width_pixels == 2:
                canvas.set(
                    round(px + normal[0] * 0.9 - 0.5),
                    round(py + normal[1] * 0.9 - 0.5),
                    iridescent(sheen, 0),
                )
            if along >= 0.99:
                canvas.set(cell[0], cell[1], 'c')
            elif along >= 0.82:
                canvas.set(cell[0], cell[1], 'K')


def draw_body(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """The torso: scalloped iridescent feathers, rose-cream belly, folded wings, chest jewel."""
    radius_x = BODY_RADII[0] + 0.4 * pose.breath
    radius_y = BODY_RADII[1] + 0.25 * pose.breath
    belly_direction = direction_vector(yaw, -6)
    belly_cos = math.cos(math.radians(38))
    wing_centers = [yaw + 104.0, yaw - 104.0] if pose.wings == 'folded' else []
    origin_x, origin_y = round(center_x), round(center_y)
    for x, y, normal in ellipsoid_pixels(center_x, center_y, radius_x, radius_y):
        world = view_to_world(*normal)
        scalloped = -1 if scallop_cell(x, y, origin_x, origin_y) else 0
        level = shade_level(normal, shift=scalloped)
        glyph = iridescent(sheen_at(x, y, pose), level)
        if dot(world, belly_direction) > belly_cos:
            glyph = BELLY_RAMP[shade_level(normal, shift=scalloped)]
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
                glyph = iridescent(
                    sheen_at(x, y, pose, offset=2.4),
                    shade_level(normal, shift=-1 if feather_line else 0),
                )
                if elevation < -38.0 and (x + y) % 2 == 0:
                    glyph = (
                        'K'
                        if elevation < -50.0
                        else iridescent(sheen_at(x, y, pose, offset=2.4), 3)
                    )
        canvas.set(x, y, glyph)
    # a scalloped hem of rounded feathers along the bottom edge
    bottom = round(center_y + radius_y) - 1
    for column in range(round(center_x - radius_x) + 1, round(center_x + radius_x)):
        if (column - origin_x) % 2 == 0:
            canvas.set(column, bottom + 1, iridescent(sheen_at(column, bottom, pose), 0))
    draw_chest_jewel(canvas, yaw, pose, center_x=center_x, center_y=center_y)


def draw_chest_jewel(
    canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float
) -> None:
    """A Lucid-cyan diamond on the chest, shown when the chest turns toward the viewer."""
    direction = direction_vector(yaw, 4)
    screen_x, screen_y, depth = project(
        direction, center_x, center_y + 0.5, BODY_RADII[0], BODY_RADII[1]
    )
    if depth < 0.45:
        return
    cell_x, cell_y = round(screen_x - 0.5), round(screen_y - 0.5)
    bright = pose.gem
    body = 'c' if bright > 0.35 else 'd'
    heart = 'C' if bright > 0.6 else body
    if depth < 0.8:
        canvas.set(cell_x, cell_y - 1, body)
        canvas.set(cell_x, cell_y, heart)
        canvas.set(cell_x, cell_y + 1, 'd')
    else:
        canvas.set(cell_x, cell_y - 1, body)
        canvas.set(cell_x - 1, cell_y, body)
        canvas.set(cell_x, cell_y, heart)
        canvas.set(cell_x + 1, cell_y, 'd')
        canvas.set(cell_x, cell_y + 1, 'd')


def _wing_glyph(pose: Pose, x: float, y: float, level: int, offset: float = 2.4) -> str:
    return iridescent(sheen_at(x, y, pose, offset=offset), level)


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
            level = 3 if v < 0.12 else 2 if v < 0.45 else 1 if v < 0.78 else 0
            glyph = _wing_glyph(pose, pixel_x, pixel_y, level, offset=2.4 + u * 1.6)
            if v > edge - 0.12 and v > 0.5:
                glyph = 'K'  # gold feather tips
            canvas.set(pixel_x, pixel_y, glyph)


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
            level = 3 if v < 0.14 else 2 if v < 0.45 else 1 if v < 0.78 else 0
            if not near:
                level = max(0, level - 1)
            glyph = _wing_glyph(pose, x, y, level, offset=2.4 + u * 1.6)
            if v > edge - 0.12 and v > 0.5:
                glyph = 'K' if near else 'L'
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
    if pose.wings != 'spread':
        return
    for side in (-1, 1):
        if -math.sin(math.radians(yaw)) * side <= 0.3:
            _wing(canvas, yaw, pose, side, center_x=center_x, center_y=center_y)


def draw_wings_front(
    canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float
) -> None:
    if pose.wings != 'spread':
        return
    for side in (-1, 1):
        if -math.sin(math.radians(yaw)) * side > 0.3:
            _wing(canvas, yaw, pose, side, center_x=center_x, center_y=center_y)


def _plumes(
    canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float, behind: bool
) -> None:
    """Three curling crown plumes (two outer, one center), each ending in a cyan dot."""
    radius_x, radius_y = HEAD_RADII
    facing_x = math.sin(math.radians(yaw))
    front_amount = abs(math.cos(math.radians(yaw)))
    for side in (-1, 0, 1):
        azimuth = yaw + side * 70.0
        elevation = 84.0 if side == 0 else 66.0
        base_x, base_y, depth = project(
            direction_vector(azimuth, elevation), center_x, center_y, radius_x, radius_y
        )
        if (depth < 0.0) != behind:
            continue
        height = (6.0 if side == 0 else 5.0) + pose.tuft_lift
        lean = side * 3.0 * front_amount - facing_x * 2.0
        curl = side * 2.2 * front_amount - facing_x * 2.6
        previous: tuple[int, int] | None = None
        steps = 10
        for step in range(steps + 1):
            t = step / steps
            x = base_x + lean * t + curl * t * t
            y = base_y + 1.0 - height * t + 1.2 * t * t * height / 5.0
            cell = (round(x - 0.5), max(1, round(y - 0.5)))
            if cell == previous:
                continue
            previous = cell
            sheen = sheen_at(x, y, pose, offset=1.0 + side * 0.8)
            canvas.set(cell[0], cell[1], iridescent(sheen, 2 if t < 0.8 else 3))
            canvas.set(cell[0] + 1, cell[1], iridescent(sheen, 1), only_empty=True)
            if step == steps:
                canvas.set(cell[0], cell[1], 'c')


def draw_head(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """Head: iridescent crown, heart-shaped pearl face, big cyan-iris eyes with lashes, gold beak."""
    head_yaw = yaw + pose.head_turn - 28.0 * math.sin(math.radians(yaw))
    radius_x, radius_y = HEAD_RADII
    origin_x, origin_y = round(center_x), round(center_y)
    _plumes(canvas, head_yaw, pose, center_x=center_x, center_y=center_y, behind=True)
    eye_azimuth = 34.0
    eye_elevation = 3.0 + pose.head_nod
    eye_directions = [
        direction_vector(
            head_yaw + side * eye_azimuth + pose.eye_look_azimuth,
            eye_elevation + pose.eye_look_elevation,
        )
        for side in (-1, 1)
    ]
    names = (pose.eye_left, pose.eye_right)
    sockets: list[set[tuple[int, int]]] = [set(), set()]
    for x, y, normal in ellipsoid_pixels(center_x, center_y, radius_x, radius_y):
        world = view_to_world(*normal)
        elevation = math.degrees(math.asin(max(-1.0, min(1.0, world[1]))))
        azimuth = math.degrees(math.atan2(world[0], world[2]))
        scalloped = -1 if scallop_cell(x, y, origin_x, origin_y) else 0
        glyph = iridescent(sheen_at(x, y, pose), shade_level(normal, shift=scalloped))
        in_disc = False
        relative_elevation = elevation - eye_elevation
        relative_azimuth = angle_difference(azimuth, head_yaw) * math.cos(math.radians(elevation))
        for side in (-1, 1):
            offset_azimuth = angle_difference(azimuth, head_yaw + side * eye_azimuth) * math.cos(
                math.radians(elevation)
            )
            if (offset_azimuth / (EYE_HALF_WIDTH * 1.5)) ** 2 + (
                relative_elevation / (EYE_HALF_HEIGHT * 1.25)
            ) ** 2 <= 1.0:
                in_disc = True
        if -36.0 <= relative_elevation <= 0.0 and abs(relative_azimuth) <= 46.0 * (
            1.0 + relative_elevation / 38.0
        ):
            in_disc = True
        if in_disc and normal[2] > 0.18:
            glyph = shade(
                FACE_RAMP, normal, shift=scalloped if scalloped and shade_level(normal) > 1 else 0
            )
        for index, side in enumerate((-1, 1)):
            offset_azimuth = angle_difference(azimuth, head_yaw + side * eye_azimuth) * math.cos(
                math.radians(elevation)
            )
            distance = (
                abs(offset_azimuth / EYE_HALF_WIDTH) ** 3
                + abs(relative_elevation / EYE_HALF_HEIGHT) ** 3
            )
            if distance <= 1.0:
                fill = EYE_FILL.get(names[index], 'o') if names[index] else 'o'
                glyph = fill or shade(FACE_RAMP, normal)
                sockets[index].add((x, y))
        canvas.set(x, y, glyph)
    for index, name in enumerate(names):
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
                canvas.set(x, y, 'B')
        if name in EYE_GLYPHS:
            rows = EYE_GLYPHS[name]
            if name == 'glare_right':
                rows = rows
            width = max(1, min(3, round(3 * depth * 1.1)))
            columns = {3: [0, 1, 2], 2: [0, 2], 1: [1]}[width]
            squashed = [''.join(row[column] for column in columns) for row in rows]
            left = round(center_screen[0] - width / 2.0)
            top_row = round(center_screen[1] - 2.5)
            canvas.bitmap(squashed, left, top_row, clip=open_cells)
        if pose.lashes and depth > 0.5 and name not in ('closed',):
            outward = -1 if index == 0 else 1
            edge_x = max(xs) if outward > 0 else min(xs)
            canvas.set(edge_x + outward, top - 1, 'o')
            canvas.set(edge_x + 2 * outward, top - 2 if depth > 0.75 else top - 1, 'o')
    beak_direction = direction_vector(head_yaw, -14.0 + pose.head_nod)
    base_x, base_y, depth = project(beak_direction, center_x, center_y, radius_x, radius_y)
    if depth > 0.15:
        cell_x, cell_y = round(base_x - 0.5), round(base_y - 0.5)
        if depth > 0.7:
            canvas.set(cell_x, cell_y, 'K')
            canvas.set(cell_x - 1, cell_y, 'K')
            canvas.set(cell_x, cell_y + 1, 'L')
            canvas.set(cell_x - 1, cell_y + 1, 'L')
        else:
            outward = 1 if base_x >= center_x else -1
            canvas.set(cell_x, cell_y, 'K')
            canvas.set(cell_x + outward, cell_y, 'K')
            canvas.set(cell_x, cell_y + 1, 'L')
            if depth < 0.45:
                canvas.set(cell_x + outward * 2, cell_y + 1, 'L')
        for gap in range(pose.beak_open):
            canvas.set(cell_x, cell_y + 2 + gap, 'o')
            canvas.set(cell_x - 1, cell_y + 2 + gap, 'o')
    # nape jewel: from behind the head shows a gold-and-cyan gem so the back reads
    nape_x, nape_y, nape_depth = project(
        direction_vector(head_yaw + 180.0, 18.0), center_x, center_y, radius_x, radius_y
    )
    if nape_depth > 0.5:
        cell_x, cell_y = round(nape_x - 0.5), round(nape_y - 0.5)
        canvas.set(cell_x, cell_y - 1, 'K')
        canvas.set(cell_x - 1, cell_y, 'K')
        canvas.set(cell_x + 1, cell_y, 'L')
        canvas.set(cell_x, cell_y, 'c')
        canvas.set(cell_x, cell_y + 1, 'L')
    _plumes(canvas, head_yaw, pose, center_x=center_x, center_y=center_y, behind=False)


def _luminance(glyph: str) -> float:
    red, green, blue, _ = PALETTE[glyph]
    return 0.3 * red + 0.59 * green + 0.11 * blue


def stamp_decoy(canvas: Canvas, source: Canvas, *, center_x: float, gap: int) -> None:
    """Mirror `source` about a vertical line gap/2 right of center and stamp it as pale glass.

    Edges alternate cyan and white (a mirror's bright rim) and a diagonal glint crosses it.
    """
    mirror = center_x + gap / 2.0
    cells = set()
    for y in range(SIZE):
        for x in range(SIZE):
            glyph = source.grid[y][x]
            if glyph == KEY or glyph in SOFT_GLYPHS or glyph == 'o':
                continue
            target_x = round(2.0 * mirror - 1.0 - x)
            luminance = _luminance(glyph)
            decoy_glyph = 'a' if luminance < 70 else 'b' if luminance < 150 else '0'
            canvas.set(target_x, y, decoy_glyph)
            cells.add((target_x, y))
    for x, y in cells:
        if any((x + dx, y + dy) not in cells for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))):
            canvas.set(x, y, 'c')
        elif (x + y) % 9 == 0 or (x + y) % 9 == 1:
            canvas.set(x, y, 'Z')


def draw_owl(direction: str, pose: Pose | None = None, *, finalize: bool = True) -> Canvas:
    """Draw the whole owl facing `direction`. finalize=False skips outline, halo and shadow."""
    pose = pose or Pose()
    yaw = YAW[direction]
    canvas = Canvas()
    body_x = BODY_CENTER[0] + pose.body_dx
    body_y = BODY_CENTER[1] + pose.body_dy
    head_x = HEAD_CENTER[0] + pose.body_dx + pose.head_dx
    head_y = HEAD_CENTER[1] + pose.body_dy + pose.head_dy
    draw_wings_behind(canvas, yaw, pose, center_x=body_x, center_y=body_y)
    facing_away = math.cos(math.radians(yaw)) < -0.2
    if not facing_away:
        draw_tail(canvas, yaw, pose, center_x=body_x, center_y=body_y)
    if pose.feet:
        draw_feet(canvas, yaw, pose, center_x=body_x, bottom=round(body_y + BODY_RADII[1]))
    draw_body(canvas, yaw, pose, center_x=body_x, center_y=body_y)
    if facing_away:
        draw_tail(canvas, yaw, pose, center_x=body_x, center_y=body_y)
    draw_head(canvas, yaw, pose, center_x=head_x, center_y=head_y)
    draw_wings_front(canvas, yaw, pose, center_x=body_x, center_y=body_y)
    if pose.decoy_gap > 0:
        decoy_canvas = Canvas()
        stamp_decoy(decoy_canvas, canvas, center_x=body_x, gap=pose.decoy_gap)
        for y in range(SIZE):
            for x in range(SIZE):
                if canvas.grid[y][x] == KEY and decoy_canvas.grid[y][x] != KEY:
                    canvas.grid[y][x] = decoy_canvas.grid[y][x]
    if finalize:
        finalize_canvas(canvas, pose)
    return canvas


def finalize_canvas(canvas: Canvas, pose: Pose | None = None) -> None:
    pose = pose or Pose()
    canvas.outline()
    canvas.halo(pose.glow)
    draw_shadow(canvas, center_x=16.0 + pose.shadow_dx, scale=pose.shadow)


def owl_rows(direction: str, pose: Pose | None = None) -> list[str]:
    return draw_owl(direction, pose).rows()
