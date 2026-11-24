"""Diode: palette and renderer for the 32x32 glyph-grid owl.

Design: a tall, upright burrowing owl on long legs, small-headed, with a near-black body, ONE silver band
around the belly (a diode's cathode stripe), an arrow-shaped silver crest pointing forward (the way the
diode faces) and red LED eyes under silver-white brows. Stubborn: it only ever goes forward.

Everything is a function of a yaw angle. Body and head are lit ellipsoids (light from the upper left),
and every surface feature (band, spots, wing scallops, face disc, brows, eyes, beak) is placed by its
longitude and latitude on that ellipsoid, so the eight directions come from one code path. West views are
re-lit, never mirrored. Drawing code is Diode's own; the sheet format and Pose idea follow the earlier owls.

Conventions: x grows right, y grows down, a frame is a list of 32 strings of 32 glyphs.
Yaw: 0 faces the viewer, +90 faces screen right (east), 180 faces away.
"""

import math

from pydantic import BaseModel, ConfigDict

SIZE = 32
DIRECTIONS = ('s', 'se', 'e', 'ne', 'n', 'nw', 'w', 'sw')
YAW = {name: index * 45.0 for index, name in enumerate(DIRECTIONS)}
KEY = '@'

PALETTE: dict[str, tuple[int, int, int, int]] = {
    '@': (255, 0, 255, 255),
    'o': (5, 6, 12, 255),  # outline
    # body ramp, near-black blue-black, dark to light
    '1': (18, 20, 34, 255),
    '2': (32, 37, 56, 255),
    '3': (50, 58, 84, 255),
    '4': (74, 84, 116, 255),
    '5': (112, 124, 158, 255),
    # folded wing / back ramp (slightly bluer, for scallops)
    'k': (16, 20, 38, 255),
    'K': (26, 34, 62, 255),
    'n': (44, 58, 98, 255),
    'N': (78, 98, 150, 255),
    # chest ramp and pale spots
    'a': (22, 25, 40, 255),
    'b': (34, 38, 58, 255),
    'e': (52, 58, 84, 255),
    'f': (78, 88, 120, 255),
    'Z': (178, 186, 206, 255),
    # face disc
    '7': (30, 33, 50, 255),
    '8': (46, 50, 72, 255),
    '9': (68, 74, 102, 255),
    # silver (band, crest, brows)
    'v': (58, 62, 80, 255),
    'y': (100, 106, 124, 255),
    'Y': (150, 158, 178, 255),
    'w': (198, 206, 222, 255),
    'W': (240, 244, 252, 255),
    # red LED eyes
    'r': (140, 10, 26, 255),
    'R': (232, 38, 48, 255),
    'S': (255, 128, 104, 255),
    'T': (255, 232, 220, 255),
    'H': (255, 40, 50, 70),
    # Lucid cyan
    'c': (79, 227, 255, 255),
    'C': (214, 252, 255, 255),
    'd': (24, 110, 140, 255),
    # beak (amber) and legs (sandy)
    'B': (232, 176, 62, 255),
    't': (150, 100, 30, 255),
    'l': (222, 198, 126, 255),
    'L': (150, 128, 74, 255),
    'm': (244, 230, 170, 255),
    # ground shadow
    'z': (0, 0, 0, 96),
    'x': (0, 0, 0, 48),
    # emote extras
    'p': (255, 96, 128, 255),  # heart
    'P': (255, 176, 192, 255),
    'u': (255, 214, 64, 255),  # bulb
    'U': (255, 248, 180, 255),
    'g': (140, 196, 255, 255),  # tear
    'G': (222, 240, 255, 255),
    'q': (255, 150, 30, 255),  # spark orange
    'h': (60, 120, 220, 255),  # tear dark
}
SOFT_GLYPHS = frozenset('Hzx')

FEATHER = '12345'
WINGRAMP = 'kKnN'
CHEST = 'abef'
_LIGHT = (-0.55, -0.62, 0.56)
_LENGTH = math.sqrt(sum(component * component for component in _LIGHT))
LIGHT = tuple(component / _LENGTH for component in _LIGHT)
TILT = 0.28  # how far features curve down toward the viewer (top-down view)


class Pose(BaseModel):
    model_config = ConfigDict(frozen=True, extra='forbid')

    body_dx: float = 0.0
    body_dy: float = 0.0
    head_dx: float = 0.0
    head_dy: float = 0.0
    breath: float = 0.0
    eye_style: str = 'open'
    eye_phase: int = 0  # spinner position for 'spin'
    lid: float = 0.0  # >= 0.6 blinks open eyes shut
    brow_slant: int = 0  # +1 angry (inner ends low), -1 sad (inner ends high)
    brow_dy: int = 0
    beak_open: int = 0
    foot_step: float = 0.0  # signed forward offset of the left foot, right is the opposite
    left_lift: int = 0
    right_lift: int = 0
    legs: bool = True
    leg_tuck: int = 0
    wings: str = 'folded'  # folded or spread
    wing_angle: float = 0.0  # degrees, + up
    wing_span: float = 8.0
    wing_sweep: float = 1.0
    tail_sway: float = 0.0
    tail_spread: float = 0.0
    tail_lift: int = 0
    crest_lift: float = 0.0
    band_glow: float = 0.0
    chase: int = -1  # band cell that glows cyan (loading), -1 none
    mark: bool = True
    mark_glyph: str = 'c'
    shadow: float = 1.0
    shadow_dx: int = 0
    squash: float = 0.0  # + shorter and wider


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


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

    def line(self, x0: int, y0: int, x1: int, y1: int, glyph: str) -> None:
        steps = max(abs(x1 - x0), abs(y1 - y0), 1)
        for step in range(steps + 1):
            self.set(
                round(x0 + (x1 - x0) * step / steps), round(y0 + (y1 - y0) * step / steps), glyph
            )

    def bitmap(self, rows: list[str], x: int, y: int) -> None:
        for row_index, row in enumerate(rows):
            for column, glyph in enumerate(row):
                if glyph != '.':
                    self.set(x + column, y + row_index, glyph)

    def outline(self, glyph: str = 'o') -> None:
        solid = {
            (x, y)
            for y in range(SIZE)
            for x in range(SIZE)
            if self.grid[y][x] != KEY and self.grid[y][x] not in SOFT_GLYPHS
        }
        for x, y in solid:
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                neighbor = self.get(x + dx, y + dy)
                if neighbor == KEY or neighbor in SOFT_GLYPHS:
                    self.set(x + dx, y + dy, glyph)


def _normalize_angle(angle: float) -> float:
    while angle > 180.0:
        angle -= 360.0
    while angle <= -180.0:
        angle += 360.0
    return angle


class Surface:
    """A shaded ellipsoid whose features are addressed by (longitude from facing, tilted latitude)."""

    def __init__(
        self, center_x: float, center_y: float, radius_x: float, radius_y: float, yaw: float
    ) -> None:
        self.cx = center_x
        self.cy = center_y
        self.rx = radius_x
        self.ry = radius_y
        self.yaw = yaw

    def sample(self, x: int, y: int) -> dict | None:
        nx = (x - self.cx) / self.rx
        ny = (y - self.cy) / self.ry
        rim = nx * nx + ny * ny
        if rim > 1.0:
            return None
        nz = math.sqrt(1.0 - rim)
        azimuth = math.degrees(math.atan2(nx, nz))
        return {
            'nx': nx, 'ny': ny, 'nz': nz,
            'lon': _normalize_angle(azimuth - self.yaw),
            'lat': ny - TILT * nz,
            'shade': LIGHT[0] * nx + LIGHT[1] * ny + LIGHT[2] * nz,
            'rim': rim,
        }  # fmt: skip

    def project(self, longitude: float, latitude_ny: float) -> tuple[float, float, float]:
        """Screen x, y and visibility (cos of the view angle) of a surface point."""
        angle = math.radians(self.yaw + longitude)
        ring = math.sqrt(max(0.0, 1.0 - latitude_ny * latitude_ny))
        return (
            self.cx + self.rx * ring * math.sin(angle),
            self.cy + self.ry * latitude_ny,
            math.cos(angle) * ring,
        )


def ramp_pick(ramp: str, shade: float, *, low: float = -0.45, high: float = 0.85) -> str:
    fraction = _clamp((shade - low) / (high - low), 0.0, 0.999)
    return ramp[int(fraction * len(ramp))]


# 3x3 LED matrices for the eyes (left, right).
EYES = {
    'open': (['rRr', 'RSR', 'rRr'], ['rRr', 'RSR', 'rRr']),
    'wide': (['RRR', 'RTR', 'RRR'], ['RRR', 'RTR', 'RRR']),
    'closed': (['...', 'RRR', '...'], ['...', 'RRR', '...']),
    'sleepy': (['...', 'rrr', '...'], ['...', 'rrr', '...']),
    'happy': (['.R.', 'R.R', '...'], ['.R.', 'R.R', '...']),
    'half': (['rrr', 'RSR', '...'], ['rrr', 'RSR', '...']),
    'sad': (['rrr', 'RSR', '..r'], ['rrr', 'RSR', 'r..']),
    'angry': (['RR.', 'RSR', '.rr'], ['.RR', 'RSR', 'rr.']),
    'love': (['p.p', 'PpP', '.p.'], ['p.p', 'PpP', '.p.']),
    'confused': (['rRr', 'RSR', 'rRr'], ['...', 'RRR', '...']),
}
SPIN_RING = ((0, 0), (1, 0), (2, 0), (2, 1), (2, 2), (1, 2), (0, 2), (0, 1))


def spinner_bitmap(phase: int) -> list[str]:
    cells = [['r' if (x, y) != (1, 1) else '.' for x in range(3)] for y in range(3)]
    for trail, glyph in ((0, 'T'), (1, 'S'), (2, 'R')):
        x, y = SPIN_RING[(phase - trail) % 8]
        cells[y][x] = glyph
    return [''.join(row) for row in cells]


def _fill_polygon(canvas: Canvas, points: list[tuple[float, float]], pick) -> None:
    min_y = int(math.floor(min(point[1] for point in points)))
    max_y = int(math.ceil(max(point[1] for point in points)))
    min_x = int(math.floor(min(point[0] for point in points)))
    max_x = int(math.ceil(max(point[0] for point in points)))
    count = len(points)
    for y in range(min_y, max_y + 1):
        for x in range(min_x, max_x + 1):
            inside = False
            j = count - 1
            for i in range(count):
                xi, yi = points[i]
                xj, yj = points[j]
                if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi + 1e-9) + xi:
                    inside = not inside
                j = i
            if inside:
                canvas.set(x, y, pick(x, y))


def draw_shadow(canvas: Canvas, pose: Pose) -> None:
    cx = 16 + pose.shadow_dx
    half_width = 7.0 * pose.shadow
    for x in range(int(cx - half_width - 2), int(cx + half_width + 3)):
        distance = abs(x - cx) / max(half_width, 0.1)
        if distance <= 1.0:
            canvas.set(x, 30, 'z')
        if distance <= 0.8:
            canvas.set(x, 29, 'x', only_empty=True)
            canvas.set(x, 31, 'x', only_empty=True)


def leg_geometry(pose: Pose, yaw: float, body_cx: float, body_bottom: float):
    s = math.sin(math.radians(yaw))
    c = math.cos(math.radians(yaw))
    legs = []
    for side, step, lift in (
        (-1, pose.foot_step, pose.left_lift),
        (1, -pose.foot_step, pose.right_lift),
    ):
        root_x = body_cx + side * 2.6 * max(abs(c), 0.30)
        foot_x = root_x + step * s
        foot_y = 29.0 + step * 0.55 * c - lift - pose.leg_tuck
        legs.append((round(root_x), round(body_bottom - 1), round(foot_x), round(foot_y), side))
    return legs


def draw_legs(canvas: Canvas, pose: Pose, yaw: float, body_cx: float, body_bottom: float) -> None:
    s = math.sin(math.radians(yaw))
    for root_x, root_y, foot_x, foot_y, side in sorted(
        leg_geometry(pose, yaw, body_cx, body_bottom), key=lambda leg: -leg[4] * s
    ):
        canvas.line(root_x, root_y, foot_x, foot_y, 'L' if side < 0 else 'l')
        canvas.set(root_x, root_y + 1, '2')
        canvas.set(root_x + (1 if side > 0 else -1), root_y, '2')
        canvas.set(root_x, root_y, '3')
        if abs(s) < 0.4:
            canvas.set(foot_x - 1, foot_y, 'm')
            canvas.set(foot_x, foot_y, 'l')
            canvas.set(foot_x + 1, foot_y, 'm')
        else:
            direction = 1 if s > 0 else -1
            canvas.set(foot_x, foot_y, 'l')
            canvas.set(foot_x + direction, foot_y, 'm')
            canvas.set(foot_x + 2 * direction, foot_y, 'm')


def draw_tail(canvas: Canvas, pose: Pose, yaw: float, body_cx: float, base_y: float) -> None:
    s = math.sin(math.radians(yaw))
    c = math.cos(math.radians(yaw))
    tip_x = body_cx - s * 6.5 + pose.tail_sway
    tip_y = base_y + 4.0 * (-c) + 1.0 * abs(s) - pose.tail_lift
    steps = 9
    for index in range(steps + 1):
        t = index / steps
        px = body_cx + (tip_x - body_cx) * t
        py = base_y + (tip_y - base_y) * t
        radius_x = 1.9 + 1.6 * abs(c) * t + pose.tail_spread * t
        radius_y = 1.3 + 1.1 * abs(s) * t
        for y in range(int(py - radius_y - 1), int(py + radius_y + 2)):
            for x in range(int(px - radius_x - 1), int(px + radius_x + 2)):
                if ((x - px) / radius_x) ** 2 + ((y - py) / radius_y) ** 2 <= 1.0:
                    barred = (index + (x if abs(c) > 0.5 else 0)) % 4 == 3 and t > 0.4
                    canvas.set(x, y, 'N' if barred else ('n' if t > 0.3 else 'K'))
    canvas.line(round(body_cx), round(base_y), round(tip_x), round(tip_y), 'k')


def _body_glyph(pose: Pose, point: dict) -> str:
    longitude = abs(point['lon'])
    lat = point['lat']
    shade = point['shade']
    if -0.02 <= lat <= 0.36:  # the cathode band: a silver ring all the way round
        edge = lat < 0.07 or lat > 0.29
        inner = 0.05 <= lat <= 0.31
        if pose.chase >= 0 and inner:
            cell = int((point['lon'] + 180.0) / 360.0 * 12) % 12
            if cell == pose.chase % 12:
                return 'C'
            if cell == (pose.chase - 1) % 12:
                return 'c'
        elif pose.band_glow > 0 and inner and (int(point['lon'] + 180.0) // 30) % 2 == 0:
            return 'c' if pose.band_glow > 0.5 else 'd'
        return ramp_pick('vyYwW', shade - (0.35 if edge else 0.0), low=-0.5, high=0.9)
    if point['rim'] > 0.80 and point['nx'] > 0.55 and point['ny'] > -0.1:
        return 'd'  # cool cyan rim light, lower right
    if longitude < 62.0:  # chest: pale flecks on charcoal
        if lat < -0.02:
            cell_lon = point['lon'] / 24.0
            cell_lat = (lat + 1.0) * 5.0
            row = round(cell_lat)
            col = round(cell_lon - 0.5 * (row % 2))
            u = cell_lon - 0.5 * (row % 2) - col
            v = cell_lat - row
            if abs(u) < 0.2 and abs(v) < 0.2 and lat > -0.75:
                return 'Z' if shade > -0.1 else 'f'
        return ramp_pick(CHEST, shade, high=1.15)
    row_float = (lat + 1.0) * 5.2  # back and folded wings: scalloped feathers
    row = int(row_float)
    scallop = row_float - row
    offset = (point['lon'] / 22.0) + (0.5 if row % 2 else 0.0)
    fraction = offset - math.floor(offset)
    edge = scallop > 0.78 or fraction < 0.12
    if scallop < 0.18 and not edge:
        return ramp_pick(WINGRAMP, shade - 0.4, low=-0.5, high=1.1)
    return ramp_pick(WINGRAMP, shade + (0.35 if edge else 0.0), low=-0.5, high=1.1)


def draw_body(
    canvas: Canvas, pose: Pose, yaw: float, cx: float, cy: float, rx: float, ry: float
) -> None:
    surface = Surface(cx, cy, rx, ry, yaw)
    for y in range(SIZE):
        for x in range(SIZE):
            point = surface.sample(x, y)
            if point is not None:
                canvas.set(x, y, _body_glyph(pose, point))


def _head_glyph(point: dict) -> str:
    shade = point['shade']
    longitude = point['lon']
    ny = point['ny']
    absolute = abs(longitude)
    if absolute < 66.0 and -0.62 < ny < 0.82:
        edge = absolute > 54.0 or ny > 0.7
        return ramp_pick('789', shade - (0.5 if edge else 0.0), low=-0.2, high=0.9)
    if absolute > 120.0 and -0.55 < ny < -0.05:  # nape chevrons, readable from behind
        offset = abs(abs(longitude) - 150.0)
        if offset < 11.0 and abs(ny + 0.3 + (offset / 11.0) * 0.12) < 0.13:
            return ramp_pick('vyYw', shade, low=-0.4, high=0.9)
    return ramp_pick(FEATHER, shade, low=-0.45, high=0.9)


def draw_head(
    canvas: Canvas, pose: Pose, yaw: float, cx: float, cy: float, rx: float, ry: float
) -> None:
    surface = Surface(cx, cy, rx, ry, yaw)
    for y in range(SIZE):  # dark seam where the head meets the body
        for x in range(SIZE):
            if (
                (
                    surface.sample(x, y) is None
                    and ((x - cx) / (rx + 1.0)) ** 2 + ((y - cy) / (ry + 1.0)) ** 2 <= 1.0
                )
                and canvas.get(x, y) != KEY
                and y > cy
            ):
                canvas.set(x, y, '1')
    for y in range(SIZE):
        for x in range(SIZE):
            point = surface.sample(x, y)
            if point is not None:
                canvas.set(x, y, _head_glyph(point))
    _draw_face(canvas, pose, surface, yaw)


def _draw_face(canvas: Canvas, pose: Pose, surface: Surface, yaw: float) -> None:
    s = math.sin(math.radians(yaw))
    for side in (-1, 1):  # silver-white brows; the ends slope with the expression
        for step in range(7):
            fraction = step / 6.0  # 0 inner .. 1 outer
            longitude = side * (14.0 + 38.0 * fraction)
            slant = pose.brow_slant * (1.0 - fraction) * 0.22
            latitude = -0.80 + slant - 0.10 * fraction + pose.brow_dy * 0.25
            x, y, visible = surface.project(longitude, latitude)
            if visible > 0.18:
                canvas.set(round(x), round(y), 'W' if side * s <= 0.2 else 'w')
    spin = pose.eye_style == 'spin'
    for index, side in enumerate((-1, 1)):
        x, y, visible = surface.project(side * 34.0, 0.10)
        if visible < 0.22:
            continue
        style = pose.eye_style
        if pose.lid >= 0.6 and style in ('open', 'half', 'wide'):
            style = 'closed'
        bitmap = spinner_bitmap(pose.eye_phase + 4 * index) if spin else EYES[style][index]
        width = 3 if visible > 0.62 else (2 if visible > 0.38 else 1)
        columns = (
            [0, 1, 2]
            if width == 3
            else ([1, 2] if x > surface.cx else [0, 1])
            if width == 2
            else [1]
        )
        left = round(x) - (1 if width == 3 else 0 if width == 2 else 0)
        if width == 2 and x <= surface.cx:
            left = round(x) - 1
        for column_index, column in enumerate(columns):
            for row in range(3):
                glyph = bitmap[row][column]
                if glyph != '.':
                    canvas.set(left + column_index, round(y) - 1 + row, glyph)
    x, y, visible = surface.project(0.0, 0.46)
    if visible > 0.12:
        bx, by = round(x), round(y)
        if abs(s) < 0.4:
            canvas.set(bx, by, 'B')
            if pose.beak_open:
                canvas.bitmap(['rrr', '.B.'], bx - 1, by + 1)
            else:
                canvas.set(bx, by + 1, 't')
        else:
            direction = 1 if s > 0 else -1
            canvas.set(bx, by, 'B')
            canvas.set(bx + direction, by, 'B')
            canvas.set(bx + direction, by + 1 + pose.beak_open, 't')
            if pose.beak_open:
                canvas.set(bx, by + 1, 'r')
                canvas.set(bx + direction, by + 1, 'r')


def draw_crest(canvas: Canvas, pose: Pose, yaw: float, head_cx: float, head_top: float) -> None:
    """A silver arrowhead lying on the crown, its tip pointing the way the owl faces."""
    s = math.sin(math.radians(yaw))
    c = math.cos(math.radians(yaw))

    def to_screen(lateral: float, forward: float) -> tuple[float, float]:
        return (
            head_cx + lateral * c + forward * s,
            head_top - 1.0 - pose.crest_lift + 0.5 * (forward * c - lateral * s),
        )

    points = [to_screen(0.0, 4.4), to_screen(3.3, -0.6), to_screen(0.0, 0.9), to_screen(-3.3, -0.6)]

    def pick(x: int, y: int) -> str:
        shade = LIGHT[0] * (x - head_cx) * 0.2 + LIGHT[1] * (y - head_top) * 0.4
        return ramp_pick('yYwW', shade, low=-1.0, high=0.8) if (x + y) % 5 else 'Y'

    _fill_polygon(canvas, points, pick)
    canvas.set(round(points[0][0]), round(points[0][1]), 'W')


def draw_chest_mark(
    canvas: Canvas, pose: Pose, yaw: float, cx: float, cy: float, rx: float
) -> None:
    """The diode symbol, a triangle over a bar, on the chest of front-facing views."""
    s = math.sin(math.radians(yaw))
    c = math.cos(math.radians(yaw))
    if not pose.mark or c < 0.5:
        return
    glyph = pose.mark_glyph
    x = round(cx + rx * s * 0.8)
    y = round(cy + 1.5)
    if c > 0.9:
        canvas.bitmap([glyph * 5, '.' + glyph * 3 + '.', '..' + glyph + '..', glyph * 5], x - 2, y)
    else:
        canvas.bitmap([glyph * 3, '.' + glyph + '.', glyph * 3], x - 1, y)


def draw_wing(
    canvas: Canvas, pose: Pose, yaw: float, cx: float, shoulder_y: float, side: int
) -> None:
    s = math.sin(math.radians(yaw))
    c = math.cos(math.radians(yaw))
    angle = math.radians(pose.wing_angle)
    span = pose.wing_span
    root_lateral = 5.0

    def project(lateral: float, forward: float, height: float) -> tuple[float, float]:
        return (
            cx + lateral * c + forward * s,
            shoulder_y - height + 0.55 * (forward * c - lateral * s),
        )

    outward = side * (root_lateral + span * math.cos(angle))
    lift = span * math.sin(angle)
    sweep = pose.wing_sweep
    chord = 4.6
    front_root = project(side * root_lateral, 1.8, 0.0)
    back_root = project(side * root_lateral, -2.6, -0.5)
    tip = project(outward, -sweep, lift)
    trailing = project(outward - side * 1.2, -sweep - chord, lift - 1.0)
    mid_back = project(
        side * (root_lateral + span * 0.5 * math.cos(angle)), -chord * 0.9 - 1.0, lift * 0.5 - 0.8
    )
    points = [front_root, tip, trailing, mid_back, back_root]
    length_squared = max((tip[0] - front_root[0]) ** 2 + (tip[1] - front_root[1]) ** 2, 1.0)

    def pick(x: int, y: int) -> str:
        along = _clamp(
            (
                (x - front_root[0]) * (tip[0] - front_root[0])
                + (y - front_root[1]) * (tip[1] - front_root[1])
            )
            / length_squared,
            0.0,
            1.0,
        )
        return ramp_pick(
            WINGRAMP, 0.15 + 0.9 * along - (0.3 if side > 0 else 0.0), low=-0.3, high=0.9
        )

    _fill_polygon(canvas, points, pick)
    for index in range(1, 4):  # feather ribs fanning to the trailing edge
        t = index / 4.0
        start = (
            front_root[0] + (tip[0] - front_root[0]) * t * 0.35,
            front_root[1] + (tip[1] - front_root[1]) * t * 0.35,
        )
        end = (tip[0] + (trailing[0] - tip[0]) * t, tip[1] + (trailing[1] - tip[1]) * t)
        canvas.line(round(start[0]), round(start[1]), round(end[0]), round(end[1]), 'k')
    canvas.line(round(front_root[0]), round(front_root[1]), round(tip[0]), round(tip[1]), 'N')
    canvas.line(round(tip[0]), round(tip[1]), round(trailing[0]), round(trailing[1]), 'o')
    canvas.line(round(trailing[0]), round(trailing[1]), round(mid_back[0]), round(mid_back[1]), 'o')


def render(direction: str, pose: Pose, extras=None) -> list[str]:
    yaw = YAW[direction]
    s = math.sin(math.radians(yaw))
    c = math.cos(math.radians(yaw))
    canvas = Canvas()
    draw_shadow(canvas, pose)
    body_cx = 16.0 + pose.body_dx
    ry = 6.8 + 0.5 * pose.breath - 0.9 * pose.squash
    rx = 6.4 + 0.9 * pose.squash
    body_cy = 16.5 + pose.body_dy + 0.9 * pose.squash
    body_bottom = body_cy + ry
    flying = pose.wings == 'spread'
    shoulder_y = body_cy - 2.0
    far_side, near_side = (-1, 1) if s > 0 else (1, -1)
    if abs(s) < 0.2:
        far_side, near_side = (-1, 1) if c > 0 else (1, -1)
    if flying:
        draw_wing(canvas, pose, yaw, body_cx, shoulder_y, far_side)
    if c >= 0:
        draw_tail(canvas, pose, yaw, body_cx, body_cy + ry - 3.0)
    if pose.legs:
        draw_legs(canvas, pose, yaw, body_cx, body_bottom)
    draw_body(canvas, pose, yaw, body_cx, body_cy, rx, ry)
    if c < 0:
        draw_tail(canvas, pose, yaw, body_cx, body_cy + ry - 3.0)
    draw_chest_mark(canvas, pose, yaw, body_cx, body_cy, rx)
    head_cx = body_cx + pose.head_dx + s * 0.9
    head_cy = body_cy - ry + 0.3 + pose.head_dy + 0.9 * pose.squash
    head_ry = 3.9
    draw_head(canvas, pose, yaw, head_cx, head_cy, 4.7, head_ry)
    draw_crest(canvas, pose, yaw, head_cx, head_cy - head_ry)
    if flying:
        draw_wing(canvas, pose, yaw, body_cx, shoulder_y, near_side)
    if extras is not None:
        extras(canvas)
    canvas.outline()
    return canvas.rows()
