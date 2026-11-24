"""Kelvin: palette and drawing API for the 32x32 glyph-grid snowy owl.

Design: a big, round, frost-white snowy owl with sparse ice-blue barring, three ice-crystal
shards on the crown (Lucid-cyan tips), pale-gold eyes, feathered feet, and breath that fogs.
A small cyan snowflake sits on the chest and on the back.

Everything is a function of a yaw angle. The head, body and folded wings are shaded ellipsoids lit
from the upper left, and every feature (eyes, beak, shards, snowflake, barring) is placed on the
sphere by azimuth, so the eight directions come from one code path and west views are real
renders (nothing is mirrored, nothing can read backwards). Structure follows the pose model of
the sibling owls (Hertz, Triode); the drawing is Kelvin's own.

Conventions: x grows right, y grows down, a frame is a list of 32 strings of 32 glyphs.
"""

import math

from pydantic import BaseModel, ConfigDict

SIZE = 32
DIRECTIONS = ('s', 'se', 'e', 'ne', 'n', 'nw', 'w', 'sw')
# Facing angle in degrees. 0 faces the viewer; +90 faces screen right (east); 180 faces away.
YAW = {name: index * 45.0 for index, name in enumerate(DIRECTIONS)}
KEY = '@'

# glyph: (red, green, blue, alpha)
PALETTE: dict[str, tuple[int, int, int, int]] = {
    '@': (255, 0, 255, 255),  # transparency key
    'o': (28, 40, 88, 255),  # outline, deep frost navy
    # frost-white feather ramp, shadow to light
    '1': (84, 106, 156, 255),
    '2': (130, 156, 204, 255),
    '3': (176, 200, 232, 255),
    '4': (218, 234, 248, 255),
    '5': (248, 252, 255, 255),
    # ice-blue barring ramp, shadow to light
    'a': (46, 92, 156, 255),
    'b': (76, 130, 200, 255),
    'd': (114, 168, 228, 255),
    'e': (152, 204, 244, 255),
    'f': (192, 228, 250, 255),
    # Lucid cyan and crystal
    'c': (79, 227, 255, 255),
    'C': (206, 248, 255, 255),
    'h': (34, 132, 176, 255),
    # eyes
    'y': (244, 200, 64, 255),
    'Y': (198, 140, 34, 255),
    'p': (14, 18, 40, 255),
    'w': (255, 255, 255, 255),
    # beak and claws
    'k': (52, 60, 88, 255),
    'K': (112, 122, 150, 255),
    'j': (36, 40, 64, 255),
    # soft glyphs: breath fog and ground shadow
    # breath fog: translucent white (i l m n s) and pale ice blue (t A B D), alpha 235 down to 55
    'i': (255, 255, 255, 235),
    'l': (255, 255, 255, 185),
    'm': (252, 254, 255, 140),
    'n': (250, 253, 255, 95),
    's': (248, 252, 255, 55),
    't': (200, 230, 255, 190),
    'A': (196, 228, 255, 140),
    'B': (190, 224, 255, 95),
    'D': (186, 222, 255, 58),
    'z': (20, 30, 70, 90),
    'x': (20, 30, 70, 46),
    # emotes: heart, water, anger, bulb
    'L': (255, 122, 168, 255),
    'M': (255, 206, 222, 255),
    'N': (206, 62, 120, 255),
    'q': (96, 176, 255, 255),
    'Q': (186, 224, 255, 255),
    'r': (232, 72, 72, 255),
    'R': (150, 32, 48, 255),
    'u': (255, 226, 120, 255),
    'U': (255, 252, 214, 255),
    'v': (212, 168, 54, 255),
}
FOG_GLYPHS = 'ilmnstABD'
SOFT_GLYPHS = frozenset('zx' + FOG_GLYPHS)
FEATHER = '12345'
BAR = 'abdef'

BODY_CX = 16.0
BODY_CY = 21.0
BODY_RX = 9.5
BODY_RY = 7.6
HEAD_CX = 16.0
HEAD_CY = 12.5
HEAD_R = 8.1
LIGHT = (-0.42, -0.52, 0.74)
FRAMING_SHIFT = 1.5
WING_TILT = 0.45
TILT = 0.4  # how far toward-the-viewer things drop on screen (three-quarter top-down view)

# Stamp bitmaps use palette glyphs directly; '.' is transparent.
STAMPS: dict[str, tuple[str, ...]] = {
    'heart': ('LL.LL', 'LMLLL', 'LLLLL', '.LLL.', '..L..'),
    'heart_small': ('L.L', 'LLL', '.L.'),
    'spark5': ('..c..', '..C..', 'cCwCc', '..C..', '..c..'),
    'spark3': ('.c.', 'cCc', '.c.'),
    'spark1': ('C',),
    'exclaim': ('cc', 'cc', 'cc', 'cc', '..', 'cc'),
    'question': ('.cc.', 'c..c', '...c', '..c.', '.c..', '....', '.c..'),
    'z_big': ('cccc', '..c.', '.c..', 'cccc'),
    'z_small': ('ccc', '.c.', 'ccc'),
    'dot': ('c',),
    'dot_big': ('cc', 'cc'),
    'drop': ('q', 'Q'),
    'icicle': ('f', 'C', 'c'),
    'icicle_long': ('f', 'f', 'C', 'C', 'c'),
    'cloud': ('.bdd.', 'bdeeb', 'abdda'),
    'flake': ('Q',),
    'bulb': ('.uUu.', 'uUUUu', 'uUUUu', '.uUu.', '..v..', '..k..'),
    'ray_up': ('u', 'u'),
    'ray_side': ('uu',),
    'steam': ('n', 'm'),
    'puddle': ('qQQQq', '.qqq.'),
    'frost_spike': ('.f.', 'fCf', 'fff'),
    'anger': ('r.r', '.r.', 'r.r'),
    'bubble_small': ('.Q.', 'Q.Q', '.Q.'),
    'bubble': ('.QQ.', 'Qw.Q', 'Q..Q', '.QQ.'),
}
STAMP_OPAQUE_OUTLINE = True


class Pose(BaseModel):
    model_config = ConfigDict(frozen=True, extra='forbid')

    body_dx: float = 0.0
    body_dy: float = 0.0
    head_dx: float = 0.0
    head_dy: float = 0.0
    breath: float = 0.0  # 0..1, belly swell
    squash: float = 0.0  # +: body flatter and wider
    eye_left: str = 'open'
    eye_right: str = 'open'
    eye_look_x: int = 0
    eye_look_y: int = 0
    brow: str = ''  # '', 'angry', 'sad', 'raised'
    beak_open: int = 0
    wings: str = 'folded'  # 'folded' or 'spread'
    wing_raise: float = 0.0  # folded wings lift away from the body (px)
    wing_angle: float = 0.0  # spread: degrees above horizontal
    wing_span: float = 9.0
    wing_chord: float = 8.0
    wing_sweep: float = 0.0
    feet: bool = True
    left_foot_step: float = 0.0
    right_foot_step: float = 0.0
    left_foot_lift: int = 0
    right_foot_lift: int = 0
    shadow: float = 1.0
    shadow_dx: float = 0.0
    tail_swing: float = 0.0
    tail_lift: float = 0.0
    crystal: float = 0.0  # crown shard height change in px
    bristle: float = 0.0  # crown shards splay outward (px)
    fog_age: int = -1  # frames since the exhale began (0..6 visible), -1 none
    fog_scale: float = 1.0
    stamps: tuple[tuple[str, int, int], ...] = ()


class Canvas:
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

    def stamp(self, name: str, x: int, y: int) -> None:
        height = len(STAMPS[name])
        width = len(STAMPS[name][0])
        x = max(2, min(x, SIZE - 2 - width))
        y = max(2, min(y, SIZE - 2 - height))
        for dy, row in enumerate(STAMPS[name]):
            for dx, glyph in enumerate(row):
                if glyph != '.':
                    self.set(x + dx, y + dy, glyph)

    def outline(self) -> None:
        marks = []
        for y in range(SIZE):
            for x in range(SIZE):
                if self.grid[y][x] != KEY:
                    continue
                for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                    neighbor = self.get(nx, ny)
                    if neighbor != KEY and neighbor not in SOFT_GLYPHS:
                        marks.append((x, y))
                        break
        for x, y in marks:
            self.grid[y][x] = 'o'


def shade_level(nx: float, ny: float, nz: float) -> int:
    dot = LIGHT[0] * nx + LIGHT[1] * ny + LIGHT[2] * nz
    level = 0 if dot < -0.15 else 1 if dot < 0.15 else 2 if dot < 0.45 else 3 if dot < 0.75 else 4
    if nx * nx + ny * ny > 0.78 and (nx > 0.1 or ny > 0.35):
        level = max(0, level - 1)
    return level


def is_bar(azimuth: float, row: int, percent: int) -> bool:
    column = math.floor((azimuth + 180.0) / 15.0)
    if (row + (column & 1)) % 4 != 0:
        return False
    return (column * 37 + (row // 4) * 61 + 11) % 100 < percent


def world_axes(nx: float, nz: float, yaw: float) -> tuple[float, float]:
    radians = math.radians(yaw)
    forward = nx * math.sin(radians) + nz * math.cos(radians)
    lateral = nx * math.cos(radians) - nz * math.sin(radians)
    return forward, lateral


def project(
    cx: float, cy: float, rx: float, ry: float, yaw: float, azimuth: float, elevation: float
):
    """Screen position and depth (toward the viewer) of a point on an ellipsoid surface."""
    radians = math.radians(yaw)
    az = math.radians(azimuth)
    el = math.radians(elevation)
    forward = math.cos(el) * math.cos(az)
    lateral = math.cos(el) * math.sin(az)
    world_x = forward * math.sin(radians) + lateral * math.cos(radians)
    depth = forward * math.cos(radians) - lateral * math.sin(radians)
    return cx + rx * world_x, cy + ry * math.sin(el), depth


def paint_ellipsoid(
    canvas: Canvas, cx: float, cy: float, rx: float, ry: float, yaw: float, pick
) -> None:
    for y in range(math.floor(cy - ry) - 1, math.ceil(cy + ry) + 2):
        for x in range(math.floor(cx - rx) - 1, math.ceil(cx + rx) + 2):
            nx = (x + 0.5 - cx) / rx
            ny = (y + 0.5 - cy) / ry
            distance = nx * nx + ny * ny
            if distance > 1.0:
                continue
            nz = math.sqrt(1.0 - distance)
            forward, lateral = world_axes(nx, nz, yaw)
            azimuth = math.degrees(math.atan2(lateral, forward))
            glyph = pick(x, y, nx, ny, nz, shade_level(nx, ny, nz), azimuth, forward)
            if glyph:
                canvas.set(x, y, glyph)


def feather_or_bar(level: int, azimuth: float, y: int, percent: int) -> str:
    return BAR[level] if is_bar(azimuth, y, percent) else FEATHER[level]


# ---------------------------------------------------------------------------------- eyes
def open_eye(pupil_x: int, pupil_y: int) -> tuple[str, ...]:
    rows = [list('.yy.'), list('yyyy'), list('yyyy'), list('.yy.')]
    rows[0][1] = 'w'
    column = max(0, min(2, 1 + pupil_x))
    row = max(0, min(2, 1 + pupil_y))
    for dy in (0, 1):
        for dx in (0, 1):
            rows[row + dy][column + dx] = 'p'
    rows[3][1] = 'Y'
    rows[3][2] = 'Y'
    return tuple(''.join(r) for r in rows)


EYE_FIXED: dict[str, tuple[str, ...]] = {
    'wide': ('.yyy.', 'ywyyy', 'yyppy', 'yyppy', '.yyy.'),
    'happy': ('....', '.oo.', 'o..o', '....'),
    'squeeze': ('....', 'o..o', '.oo.', '....'),
    'closed': ('....', '....', 'oooo', '....'),
    'half': ('....', 'oooo', 'yppy', '.YY.'),
    'love': ('LL.LL', 'LMLLL', 'LLLLL', '.LLL.', '..L..'),
    'glow': ('.cc.', 'cCCc', 'cCCc', '.cc.'),
}


def eye_bitmap(state: str, look_x: int, look_y: int) -> tuple[str, ...]:
    if state == 'open':
        return open_eye(look_x, look_y)
    return EYE_FIXED[state]


# ---------------------------------------------------------------------------------- parts
def draw_shadow(canvas: Canvas, pose: Pose, yaw: float) -> None:
    if pose.shadow <= 0:
        return
    half_width = 7.5 * (0.6 + 0.4 * pose.shadow)
    center = 16.0 + pose.shadow_dx + pose.body_dx * 0.5
    for dy, glyph, scale in ((30, 'z', 0.7), (31, 'x', 1.0)):
        reach = half_width * scale
        for x in range(math.floor(center - reach), math.ceil(center + reach) + 1):
            if abs(x + 0.5 - center) <= reach:
                canvas.set(x, dy, glyph, only_empty=True)


def draw_feet(canvas: Canvas, pose: Pose, yaw: float) -> None:
    radians = math.radians(yaw)
    for side, step, lift in (
        (1, pose.left_foot_step, pose.left_foot_lift),
        (-1, pose.right_foot_step, pose.right_foot_lift),
    ):
        x = 16.0 + pose.body_dx + side * 3.7 * math.cos(radians) + step * math.sin(radians)
        y = 28.0 + TILT * (-side * 3.7 * math.sin(radians)) + TILT * step * math.cos(radians) - lift
        left = round(x - 1.5)
        top = min(round(y - 1), 28)
        for dy, glyph_row in enumerate(('3444', '2333')):
            for dx in range(3):
                canvas.set(left + dx, top + dy, glyph_row[dx])
        canvas.set(left, top + 2, 'j')
        canvas.set(left + 2, top + 2, 'j')


def draw_tail(canvas: Canvas, pose: Pose, yaw: float) -> None:
    radians = math.radians(yaw)
    by = BODY_CY + pose.body_dy
    cx = 16.0 + pose.body_dx
    tip_x = cx - math.sin(radians) * 8.0 + pose.tail_swing
    tip_y = by + 8.0 - pose.tail_lift * 1.3 - abs(math.sin(radians)) * 1.0
    root_x = cx - math.sin(radians) * 3.0
    root_y = by + 4.0
    half = 1.4 + 1.6 * abs(math.cos(radians))
    steps = 14
    for step in range(steps + 1):
        t = step / steps
        px = root_x + (tip_x - root_x) * t
        py = root_y + (tip_y - root_y) * t
        width = half * (1.0 - 0.25 * t)
        for x in range(math.floor(px - width), math.ceil(px + width) + 1):
            if abs(x + 0.5 - px) > width:
                continue
            y = round(py)
            level = 3 if x + 0.5 < px else 2
            row = int(t * 12)
            glyph = BAR[level - 1] if row % 4 == 2 else FEATHER[level]
            if t > 0.9:
                glyph = 'C' if abs(x + 0.5 - px) < 0.8 and half > 2.2 else 'f'
            canvas.set(x, y, glyph)
    if half > 2.4:
        canvas.set(round(tip_x), round(tip_y), 'c')


def draw_body(canvas: Canvas, pose: Pose, yaw: float) -> None:
    cx = BODY_CX + pose.body_dx
    ry = BODY_RY * (1.0 - 0.1 * pose.squash) + 1.4 * pose.breath
    rx = BODY_RX * (1.0 + 0.1 * pose.squash) + 1.1 * pose.breath
    cy = BODY_CY + pose.body_dy + (0.4 * pose.squash * 3.0) - 1.1 * pose.breath

    def pick(x, y, nx, ny, nz, level, azimuth, forward):
        percent = 7 if forward > 0.35 else 40
        return feather_or_bar(level, azimuth, y, percent)

    paint_ellipsoid(canvas, cx, cy, rx, ry, yaw, pick)
    for azimuth, elevation in ((0.0, 12.0), (180.0, -14.0)):
        px, py, depth = project(cx, cy, rx, ry, yaw, azimuth, elevation)
        if depth > 0.45:
            x, y = round(px - 0.5), round(py - 0.5)
            canvas.set(x, y, 'c')
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                canvas.set(x + dx, y + dy, 'C')


def draw_folded_wing(
    canvas: Canvas, pose: Pose, yaw: float, side: int, *, near_only: bool | None = None
) -> None:
    radians = math.radians(yaw)
    depth = -side * math.sin(radians)  # toward the viewer
    back_factor = max(0.0, -math.cos(radians))
    cx = (
        BODY_CX
        + pose.body_dx
        + side * (0.9 - 0.22 * back_factor) * (BODY_RX + 1.1 * pose.breath) * math.cos(radians)
        - 2.2 * math.sin(radians) * 0.8
    )
    cy = BODY_CY + pose.body_dy + 0.8 - pose.wing_raise * 0.5 - 1.0 * pose.breath
    rx = 2.5 + 2.6 * abs(math.sin(radians)) + 1.6 * back_factor
    ry = 7.0 + 0.6 * back_factor
    cx += side * pose.wing_raise * 0.9 * math.cos(radians)
    for y in range(math.floor(cy - ry) - 1, math.ceil(cy + ry) + 2):
        for x in range(math.floor(cx - rx) - 1, math.ceil(cx + rx) + 2):
            nx = (x + 0.5 - cx) / rx
            ny = (y + 0.5 - cy) / ry
            scallop = 0.9 if (x % 2 == 0 and ny > 0) else 1.0
            distance = nx * nx + (ny / scallop) ** 2
            if distance > 1.0:
                continue
            nz = math.sqrt(max(0.0, 1.0 - distance))
            level = shade_level(nx, ny, nz)
            edge = distance > 0.72
            if edge:
                level = max(0, level - 2)
            else:
                level = min(4, level)
            tip = ny > 0.55 and x % 2 == 0 and (1.0 - distance) < 0.22
            if tip:
                glyph = 'f'
            elif not edge and (y + (x // 3)) % 3 == 1 and ny > -0.45 and (x * 7 + y * 3) % 5 < 3:
                glyph = BAR[level]
            else:
                glyph = FEATHER[level]
            canvas.set(x, y, glyph)


def wing_visible_behind(side: int, yaw: float) -> bool:
    return -side * math.sin(math.radians(yaw)) < 0.3 and math.cos(math.radians(yaw)) > -0.3


def draw_spread_wing(canvas: Canvas, pose: Pose, yaw: float, side: int) -> None:
    radians = math.radians(yaw)
    raised = (
        pose.wing_angle * (1.0 - 0.45 * abs(math.sin(radians)))
        if pose.wing_angle > 0
        else pose.wing_angle
    )
    angle = math.radians(raised)
    span = pose.wing_span * (1.0 + 0.2 * abs(math.sin(radians)))
    chord = pose.wing_chord * (1.0 + 0.1 * abs(math.sin(radians)))
    by = BODY_CY + pose.body_dy - 3.5
    base_x = 16.0 + pose.body_dx
    cells: dict[tuple[int, int], tuple[float, float]] = {}
    u = 0.0
    while u <= span + 0.01:
        fraction = u / span
        feather_cut = 1.0 - 0.16 * (int(u * 1.3) % 2)
        chord_here = chord * (1.0 - 0.38 * fraction) * feather_cut + 1.0
        v = 0.0
        while v <= chord_here:
            lateral = side * (5.2 + u * math.cos(angle) + v * math.sin(angle) * 0.35)
            up = (
                by
                - u * math.sin(angle)
                + v
                * (
                    0.95 * math.cos(angle) * math.cos(radians) ** 2
                    + 0.3 * abs(math.cos(angle)) * abs(math.cos(radians))
                    - 0.6 * math.sin(radians) ** 2
                )
            )
            forward = (
                1.6
                - (0.3 + 0.8 * abs(math.sin(radians))) * v
                - (pose.wing_sweep + 0.8 * abs(math.sin(radians))) * fraction
            )
            world_x = forward * math.sin(radians) + lateral * math.cos(radians)
            depth = forward * math.cos(radians) - lateral * math.sin(radians)
            x = round(base_x + world_x - 0.5)
            y = round(up - WING_TILT * lateral * math.sin(radians) - 0.5)
            cells[x, y] = (fraction, v / chord_here)
            v += 0.3
        u += 0.3
    for (x, y), (fraction, across) in cells.items():
        edge = any((x + dx, y + dy) not in cells for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)))
        band = int(fraction * span / 1.2) % 2
        if edge:
            glyph = (
                'C'
                if (across > 0.8 and int(fraction * 10) % 3 == 0)
                else 'b'
                if across > 0.5
                else 'a'
            )
        elif across < 0.28:
            glyph = '4' if band else '3'
        else:
            glyph = 'e' if band else 'd'
            if across > 0.7:
                glyph = 'd' if band else 'b'
        canvas.set(x, y, glyph)


def draw_head(canvas: Canvas, pose: Pose, yaw: float) -> None:
    cx = HEAD_CX + pose.body_dx + pose.head_dx
    cy = HEAD_CY + pose.body_dy + pose.head_dy + 0.4 * pose.squash * 3.0 - 1.2 * pose.breath
    radius = HEAD_R + 0.15 * pose.squash

    def pick(x, y, nx, ny, nz, level, azimuth, forward):
        if ny > 0.62:
            level = max(0, level - 1)
        if ny < -0.42 or forward < 0.0:
            percent = 38 if forward < 0 else 22
            return feather_or_bar(level, azimuth, y, percent)
        return FEATHER[level]

    paint_ellipsoid(canvas, cx, cy, radius, radius, yaw, pick)
    # beak
    bx, by, depth = project(cx, cy, radius * 1.04, radius, yaw, 0.0, 14.0)
    if depth > -0.05:
        sign = 1 if math.sin(math.radians(yaw)) > 0 else -1
        width = 2 + round(1.5 * (1.0 - max(depth, 0.0)))
        left = (
            round(bx - width / 2.0)
            if depth > 0.5
            else round(bx - 0.5) + (0 if sign > 0 else -(width - 1))
        )
        top = round(by - 0.5)
        for dx in range(width):
            canvas.set(left + dx, top, 'K' if dx == 0 else 'k')
            canvas.set(left + dx, top + 1, 'k')
        if pose.beak_open:
            for dx in range(width):
                canvas.set(left + dx, top + 2, 'p')
                canvas.set(left + dx, top + 3, 'k')
    # eyes
    for side, state in ((-1, pose.eye_left), (1, pose.eye_right)):
        ex, ey, depth = project(cx, cy, radius, radius, yaw, side * 26.0, 2.0)
        if depth < 0.12:
            continue
        bitmap = eye_bitmap(state, pose.eye_look_x, pose.eye_look_y)
        scale = max(depth, 0.34)
        width = len(bitmap[0])
        for dy, row in enumerate(bitmap):
            for dx, glyph in enumerate(row):
                if glyph == '.':
                    continue
                canvas.set(
                    round(ex + (dx - (width - 1) / 2.0) * scale - 0.5),
                    round(ey - 0.5) + dy - 2,
                    glyph,
                )
        if pose.brow and depth > 0.3:
            for index in range(3):
                inner = side * -1  # direction toward the face centre on screen
                if pose.brow == 'angry':
                    dy = -3 + (2 - index) * 0 + (index if inner > 0 else 2 - index)
                    dy = -4 + (index if inner > 0 else 2 - index)
                elif pose.brow == 'sad':
                    dy = -2 - (index if inner > 0 else 2 - index)
                else:
                    dy = -4
                canvas.set(round(ex - 0.5 + (index - 1) * scale * 1.3), round(ey - 0.5) + dy, 'o')
    # crown ice crystals
    for azimuth, height in ((-48.0, 2), (0.0, 3), (48.0, 2)):
        sx, sy, _ = project(cx, cy, radius, radius, yaw, azimuth, -66.0)
        splay = pose.bristle * (azimuth / 48.0)
        x = round(sx - 0.5 + splay)
        top = round(sy - 0.5) - 1
        total = max(1, min(height + round(pose.crystal), top - 1))
        for index in range(total):
            glyph = 'c' if index == total - 1 else 'C' if index == total - 2 else 'e'
            canvas.set(x, top - index, glyph)


def fog_noise(x: int, y: int, age: int) -> float:
    return ((x * 73 + y * 151 + age * 37) % 17) / 17.0 - 0.5


def draw_fog(canvas: Canvas, pose: Pose, yaw: float) -> None:
    """A cold-morning breath cloud with per-pixel alpha: dense near the beak, wispy at the edges.

    Soft density (a few drifting, growing gaussian puffs plus a little noise) is quantised to the
    translucent fog glyphs. The cloud never replaces the outline or the owl, except that a dense
    patch over the white body is tinted pale ice blue (a translucent pixel over the body would
    punch a hole through it).
    """
    age = pose.fog_age
    if age < 0 or age > 6:
        return
    radians = math.radians(yaw)
    cx = HEAD_CX + pose.body_dx + pose.head_dx
    cy = HEAD_CY + pose.body_dy + pose.head_dy - 1.2 * pose.breath
    bx, by, depth = project(cx, cy, HEAD_R * 1.04, HEAD_R, yaw, 0.0, 14.0)
    facing = math.sin(radians)
    back_view = depth < -0.05
    if back_view:
        # beak hidden: a wisp rises past the head on the side the owl faces (right when facing straight away)
        side = 1.0 if facing >= -0.01 else -1.0
        origin_x, origin_y = cx + side * 5.6, cy - 5.0
        along_x, up_gain, scale = side * 0.7, 1.3, 0.8
    else:
        side_bias = (
            1.4 if abs(facing) < 0.3 else 0.0
        )  # facing the viewer: drift outward to the right
        origin_x, origin_y = bx + (1.2 * facing), by + 0.4
        along_x, up_gain, scale = (facing if abs(facing) >= 0.3 else side_bias / 1.4), 1.0, 1.0
    scale *= pose.fog_scale
    amplitude = (1.0, 1.2, 1.25, 1.1, 0.9, 0.62, 0.34)[age] * scale
    sigma = 1.3 + 0.37 * age
    travel = (2.2 if abs(facing) >= 0.3 or back_view else 6.6) * (1.0 - math.exp(-age / 2.2))
    rise = 1.0 * age * up_gain
    toward_viewer = 0.5 * max(0.0, math.cos(radians)) * travel
    puffs = ((1.0, 0.4, 1.0), (0.5, 1.2, 0.85), (1.4, 0.0, 0.75), (0.8, 0.7, 0.7))
    centers = [
        (
            origin_x + along_x * travel * a,
            origin_y - rise * u + toward_viewer * a,
            amplitude * w,
            sigma * (0.75 + 0.25 * a),
        )
        for a, u, w in puffs
    ]
    for y in range(2, 30):
        for x in range(2, 30):
            density = 0.0
            for px, py, weight, spread in centers:
                distance_squared = (x + 0.5 - px) ** 2 + (y + 0.5 - py) ** 2
                density += weight * 1.15 * math.exp(-distance_squared / (2.0 * spread * spread))
            density += 0.16 * fog_noise(x, y, age) * min(1.0, density * 2.0)
            density *= max(
                0.0, min(1.0, (x - 1.5) / 1.6, (30.5 - x) / 1.6, (y - 1.5) / 1.6, (30.5 - y) / 1.6)
            )
            if density < 0.12:
                continue
            existing = canvas.get(x, y)
            if existing != KEY and existing not in SOFT_GLYPHS:
                if density > 0.7 and existing in FEATHER + BAR and existing not in '123':
                    canvas.set(x, y, 'f' if existing in '45' else existing)
                continue
            white = (x * 3 + y * 5) % 3 != 0
            if density >= 0.9:
                glyph = 'i'
            elif density >= 0.72:
                glyph = 'l'
            elif density >= 0.56:
                glyph = 'm'
            elif density >= 0.42:
                glyph = 'n' if white else 't'
            elif density >= 0.3:
                glyph = 'n' if white else 'A'
            elif density >= 0.2:
                glyph = 's' if white else 'B'
            else:
                glyph = 's' if white else 'D'
            canvas.set(x, y, glyph)


def owl_rows(direction: str, pose: Pose) -> list[str]:
    yaw = YAW[direction]
    radians = math.radians(yaw)
    # Framing: side views sit a little toward the back of the frame so the breath cloud has room in front.
    if pose.wings == 'folded':
        pose = pose.model_copy(update={'body_dx': pose.body_dx - FRAMING_SHIFT * math.sin(radians)})
    canvas = Canvas()
    draw_shadow(canvas, pose, yaw)
    spread = pose.wings == 'spread'
    tail_in_front = math.cos(radians) < -0.3
    sides = (1, -1)
    if spread:
        behind = [s for s in sides if wing_visible_behind(s, yaw)]
        front = [s for s in sides if s not in behind]
        for s in behind:
            draw_spread_wing(canvas, pose, yaw, s)
    else:
        behind = [s for s in sides if wing_visible_behind(s, yaw) and -s * math.sin(radians) < -0.3]
        front = [s for s in sides if s not in behind]
        for s in behind:
            draw_folded_wing(canvas, pose, yaw, s)
    if not tail_in_front:
        draw_tail(canvas, pose, yaw)
    if pose.feet:
        draw_feet(canvas, pose, yaw)
    draw_body(canvas, pose, yaw)
    for s in front:
        if spread:
            draw_spread_wing(canvas, pose, yaw, s)
        else:
            draw_folded_wing(canvas, pose, yaw, s)
    if tail_in_front:
        draw_tail(canvas, pose, yaw)
    draw_head(canvas, pose, yaw)
    for name, x, y in pose.stamps:
        canvas.stamp(name, x, y)
    canvas.outline()
    draw_fog(canvas, pose, yaw)
    return canvas.rows()
