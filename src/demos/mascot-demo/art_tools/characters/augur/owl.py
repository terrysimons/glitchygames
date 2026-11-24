"""Augur's parts, palette and procedural renderer.

Augur is built from tarot-card shapes: every wing, tail and crest feather is a small rectangular
"card" (gold border, cream face or deep red back with a circuit trace). A frame is rendered from a
Pose (yaw angle, wing angles, eye symbols, extras) by painting parts in depth order, then adding a
one pixel dark outline around the whole silhouette.

Yaw model: theta 0 faces the viewer (s), 90 faces screen right (e), 180 faces away (n), 270 faces
screen left (w). A point on the owl at owl-frame angle alpha around the vertical axis lands at screen
x = radius * sin(theta + alpha) with depth cos(theta + alpha), so west views are real rotations,
never mirrors, and light always comes from the upper left.
"""

import math

from pydantic import BaseModel, ConfigDict

SIZE = 32
KEY = '@'
DIRECTIONS = ('s', 'se', 'e', 'ne', 'n', 'nw', 'w', 'sw')
DIRECTION_ANGLES = dict(zip(DIRECTIONS, (0, 45, 90, 135, 180, 225, 270, 315), strict=True))

PALETTE = {
    '@': (255, 0, 255, 255),
    'o': (44, 14, 38, 255),  # outline
    '1': (255, 247, 224, 255),  # cream ramp, light to dark
    '2': (240, 224, 188, 255),
    '3': (212, 186, 152, 255),
    '4': (170, 142, 122, 255),
    'g': (255, 214, 102, 255),  # gold ramp
    'G': (222, 164, 52, 255),
    'h': (150, 98, 38, 255),
    '5': (206, 56, 66, 255),  # red ramp, light to dark
    '6': (156, 34, 56, 255),
    '7': (112, 24, 50, 255),
    '8': (76, 18, 46, 255),
    't': (79, 227, 255, 255),  # Lucid cyan
    'T': (48, 150, 190, 255),  # dim trace cyan
    'b': (255, 178, 52, 255),  # beak and feet
    'B': (196, 116, 30, 255),
    'k': (26, 10, 34, 255),  # eye dark
    'z': (8, 12, 30, 110),  # ground shadow
    'L': (255, 104, 124, 255),  # heart
    'M': (204, 52, 92, 255),
    'S': (255, 238, 150, 255),  # sparkle
    'w': (120, 180, 255, 255),  # tear
    'W': (206, 232, 255, 255),
    'v': (255, 226, 92, 255),  # bulb glass
    'V': (255, 255, 206, 255),
    'u': (255, 92, 52, 255),  # anger
    'U': (255, 160, 70, 255),
}

CREAM_RAMP = '1234'
RED_RAMP = '5678'
LIGHT = (-0.55, -0.62)

SYMBOLS = {
    'plus': ('.t.', 'ttt', '.t.'),
    'dot': ('...', '.t.', '...'),
    'cross': ('t.t', '.t.', 't.t'),
    'moon': ('tt.', 't..', 'tt.'),
    'hourglass': ('ttt', '.t.', 'ttt'),
    'star': ('.t.', 'ttt', 't.t'),
    'heart': ('t.t', 'ttt', '.t.'),
    'bang': ('.t.', '.t.', '...'),
    'ring': ('ttt', 't.t', 'ttt'),
    'zig': ('t..', '.t.', '..t'),
    'zag': ('..t', '.t.', 't..'),
    'spiral_a': ('tt.', '..t', '.t.'),
    'spiral_b': ('.tt', 't..', '.t.'),
    'spiral_c': ('.t.', 't..', '.tt'),
    'spiral_d': ('.t.', '..t', 'tt.'),
    'question': ('tt.', '.t.', '.t.'),
    'eye': ('.t.', 'ttt', '.t.'),
    'none': ('...', '...', '...'),
}
SYMBOL_CYCLE = ('plus', 'star', 'moon', 'hourglass', 'cross', 'ring')


class Pose(BaseModel):
    model_config = ConfigDict(frozen=True, extra='forbid')

    theta: float = 0
    lift: float = 0
    squash: float = 0
    head_dx: float = 0
    head_dy: float = 0
    body_dx: float = 0
    wing_left: float = -80
    wing_right: float = -80
    wing_back: float = 0.0
    wing_length: float = 8.0
    wing_spread: float = 8.0
    wing_cards: int = 2
    wing_width: float = 5.6
    wing_shoulder: float = 6.0
    wing_far_offset: float = 0.0
    wing_mode: str = 'red'
    wing_over_head: bool = False
    tail_swing: float = 0
    tail_length: float = 4.4
    tail_spread: float = 15.0
    crest_angle: float = 0
    crest_length: float = 5.2
    crest_spread: float = 38.0
    foot_left_lift: float = 0
    foot_right_lift: float = 0
    feet_tucked: bool = False
    shadow_width: float = 0
    symbol_left: str = 'plus'
    symbol_right: str = 'plus'
    symbol_color: str = 't'
    lid: float = 0.0
    eye_style: str = 'open'
    brow: str = ''
    beak_open: int = 0
    cheeks: bool = False
    chest_glow: bool = True
    extras: tuple = ()


class Canvas:
    def __init__(self) -> None:
        self.rows = [[KEY] * SIZE for _ in range(SIZE)]

    def put(self, x: float, y: float, glyph: str) -> None:
        column, row = round(x), round(y)
        if 0 <= column < SIZE and 0 <= row < SIZE:
            self.rows[row][column] = glyph

    def get(self, x: int, y: int) -> str:
        if 0 <= x < SIZE and 0 <= y < SIZE:
            return self.rows[y][x]
        return KEY

    def ellipse(
        self, cx, cy, rx, ry, ramp, exponent=2.0, rim=None, rim_from=0.72, mask=None
    ) -> None:
        for row in range(SIZE):
            for column in range(SIZE):
                nx = (column - cx) / rx
                ny = (row - cy) / ry
                radius = (abs(nx) ** exponent + abs(ny) ** exponent) ** (1 / exponent)
                if radius > 1.0 or (mask is not None and not mask(column, row)):
                    continue
                if rim is not None and radius > rim_from:
                    self.rows[row][column] = rim
                    continue
                shade = (nx * LIGHT[0] + ny * LIGHT[1]) * 0.5 + 0.5
                index = min(
                    len(ramp) - 1, max(0, int((1 - shade) * len(ramp) * 0.95 + 0.25 * radius))
                )
                self.rows[row][column] = ramp[index]

    def polygon(self, points, glyph) -> None:
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        for row in range(max(0, int(min(ys)) - 1), min(SIZE, int(max(ys)) + 2)):
            for column in range(max(0, int(min(xs)) - 1), min(SIZE, int(max(xs)) + 2)):
                if inside_polygon(column, row, points):
                    self.rows[row][column] = glyph

    def outline(self, glyph='o') -> None:
        solid = {KEY, 'z'}
        marks = []
        for row in range(SIZE):
            for column in range(SIZE):
                if self.rows[row][column] not in solid:
                    continue
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    if self.get(column + dx, row + dy) not in solid:
                        marks.append((column, row))
                        break
        for column, row in marks:
            self.rows[row][column] = glyph

    def lines(self) -> list[str]:
        return [''.join(row) for row in self.rows]


def inside_polygon(px, py, points) -> bool:
    inside = False
    count = len(points)
    for index in range(count):
        x1, y1 = points[index]
        x2, y2 = points[(index + 1) % count]
        if (y1 > py) != (y2 > py) and px < (x2 - x1) * (py - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def card(canvas, base_x, base_y, angle_degrees, length, width, face, trace=True) -> None:
    """A tarot card: gold border, face glyph '2' (cream) or '6' (red), hinged at its base.

    angle 0 points straight up on screen, positive turns clockwise.
    """
    angle = math.radians(angle_degrees)
    ux, uy = math.sin(angle), -math.cos(angle)
    px, py = -uy, ux

    def quad(start, span, half):
        sx, sy = base_x + ux * start, base_y + uy * start
        ex, ey = base_x + ux * (start + span), base_y + uy * (start + span)
        return [(sx + px * half, sy + py * half), (ex + px * half, ey + py * half),
                (ex - px * half, ey - py * half), (sx - px * half, sy - py * half)]  # fmt: skip

    if width < 5:
        canvas.polygon(quad(-0.3, length + 0.3, width / 2), face)
        canvas.put(base_x + ux * (length - 0.2), base_y + uy * (length - 0.2), 'g')
    else:
        canvas.polygon(quad(-0.3, length + 0.3, width / 2), 'G')
        canvas.polygon(quad(0.8, max(1.0, length - 1.8), max(0.5, width / 2 - 0.95)), face)
    if face == '6' and trace and length >= 5.5:
        canvas.put(base_x + ux * length * 0.45, base_y + uy * length * 0.45, 't')
        canvas.put(base_x + ux * length * 0.7, base_y + uy * length * 0.7, 'T')


def card_fan(
    canvas, base_x, base_y, center_angle, spread, length, width, faces, trace=True
) -> None:
    count = len(faces)
    for index, face in enumerate(faces):
        offset = (index - (count - 1) / 2) * spread
        shrink = 1.0 - 0.07 * abs(index - (count - 1) / 2)
        card(canvas, base_x, base_y, center_angle + offset, length * shrink, width, face, trace)


def wing_faces(mode, depth_sign, back_facing) -> str:
    if mode == 'cream':
        return '222'
    if mode == 'alternate':
        return '262' if depth_sign > 0 else '626'
    if mode == 'auto':
        return '666' if back_facing else '222'
    return '666'


def render(pose: Pose) -> list[str]:
    canvas = Canvas()
    theta = math.radians(pose.theta)
    sin_t, cos_t = math.sin(theta), math.cos(theta)
    back_facing = cos_t < -0.2
    center_x = 16 + pose.body_dx
    body_y = 21.4 + pose.lift
    body_ry = 6.4 + pose.squash
    body_rx = 6.6
    head_x = 16 + pose.head_dx + pose.body_dx
    head_y = 13.2 + pose.lift + pose.head_dy + pose.squash * -0.5
    head_radius = 6.6

    if pose.shadow_width:
        for column in range(SIZE):
            for row in (29, 30):
                nx = (column - 16) / pose.shadow_width
                ny = (row - 29.5) / 1.4
                if nx * nx + ny * ny <= 1:
                    canvas.rows[row][column] = 'z'

    def draw_tail() -> None:
        base_x = center_x - 2.5 * sin_t
        base_y = body_y + body_ry - 3.6
        direction = (
            math.degrees(math.atan2(-sin_t * 0.9, 1.0)) * 0 + 180 + (-sin_t * 38 if True else 0)
        )
        direction = 180 + pose.tail_swing + (-sin_t * 55)
        tail_back = max(0.0, -cos_t)
        length = pose.tail_length * (0.8 + 0.25 * tail_back + 0.0 * abs(sin_t))
        faces = '626' if back_facing else '262'
        card_fan(canvas, base_x, base_y, direction, pose.tail_spread, length, 5, faces)

    def draw_feet() -> None:
        if pose.feet_tucked:
            return
        for side, lift in ((1, pose.foot_left_lift), (-1, pose.foot_right_lift)):
            psi = theta + side * math.radians(30)
            x = center_x + 3.6 * math.sin(psi)
            y = body_y + body_ry - 0.4 - lift
            for dx in (-1, 0, 1):
                canvas.put(x + dx, y, 'b')
            canvas.put(x, y - 1, 'B')

    def draw_body() -> None:
        canvas.ellipse(center_x, body_y, body_rx, body_ry, RED_RAMP)
        if cos_t > 0.02:
            panel_x = center_x + 4.2 * sin_t
            panel_rx = max(1.2, 5.0 * cos_t)
            canvas.ellipse(
                panel_x, body_y + 0.8, panel_rx, body_ry - 0.9, CREAM_RAMP, exponent=3.0, rim='G', rim_from=0.72,
                mask=lambda column, row: ((column - center_x) / body_rx) ** 2 + ((row - body_y) / body_ry) ** 2 <= 0.96,
            )  # fmt: skip
            if panel_rx >= 2.4 and pose.chest_glow:
                # Diamond emblem: gold diamond with a Lucid cyan heart pip.
                for dx, dy, glyph in ((0, -2, 'G'), (-1, -1, 'G'), (1, -1, 'G'), (-1, 1, 'G'), (1, 1, 'G'),
                                      (0, 2, 'G'), (-2, 0, 'G'), (2, 0, 'G'), (0, 0, 't')):  # fmt: skip
                    if abs(dx) <= panel_rx - 1:
                        canvas.put(panel_x + dx, body_y + 1.5 + dy, glyph)
        if cos_t < 0.35:
            spine_x = center_x - 5.6 * sin_t
            strength = max(0.0, -cos_t + 0.15)
            if strength > 0.15:
                for offset in range(-4, 7):
                    canvas.put(spine_x, body_y + offset, 'T')
                reach = 1 + round(3 * strength)
                for step, offset in enumerate(range(-3, 6, 3)):
                    direction = 1 if step % 2 == 0 else -1
                    for extent in range(1, reach + 1):
                        canvas.put(spine_x + direction * extent, body_y + offset, 'T')
                    canvas.put(spine_x + direction * reach, body_y + offset, 't')
                canvas.put(spine_x, body_y - 4, 't')
                canvas.put(spine_x, body_y + 6, 't')

    def draw_head() -> None:
        canvas.ellipse(head_x, head_y, head_radius + 0.8, head_radius, RED_RAMP)
        if cos_t > -0.1:
            disc_x = head_x + 3.8 * sin_t
            disc_rx = max(1.6, 6.4 * cos_t + 3.4 * abs(sin_t))
            canvas.ellipse(
                disc_x, head_y + 1.3, disc_rx, 4.9, CREAM_RAMP, exponent=2.4, rim='G', rim_from=0.8,
                mask=lambda column, row: ((column - head_x) / (head_radius + 0.8)) ** 2
                + ((row - head_y) / head_radius) ** 2 <= 0.97,
            )  # fmt: skip
        else:
            spine_x = head_x - 5.0 * sin_t
            for offset in range(-3, 4):
                canvas.put(spine_x, head_y + offset, 'T')
            canvas.put(spine_x - 1, head_y - 1, 'T')
            canvas.put(spine_x + 1, head_y + 1, 'T')
            canvas.put(spine_x, head_y - 3, 't')
        draw_eyes()
        draw_beak()

    def eye_center(side):
        psi = theta + side * math.radians(33)
        return head_x + 6.2 * math.sin(psi), math.cos(psi)

    def draw_eyes() -> None:
        for side, symbol_name in ((1, pose.symbol_left), (-1, pose.symbol_right)):
            eye_x, facing = eye_center(side)
            if facing < 0.12:
                continue
            width = max(1, round(5 * facing))
            eye_y = head_y + 1.2
            symbol = SYMBOLS[symbol_name]
            half = width // 2
            left = round(eye_x - (width - 1) / 2)
            if pose.eye_style == 'arc':
                for dx in range(width):
                    arc = 1 if 0 < dx < width - 1 or width <= 2 else 2
                    canvas.put(left + dx, eye_y - 1 + arc - 0.0, 'k')
                continue
            for dy in range(-2, 3):
                for dx in range(width):
                    edge = dx in (0, width - 1) or dy in (-2, 2)
                    corner = abs(dy) == 2 and (dx in (0, width - 1)) and width >= 4
                    if corner:
                        continue
                    glyph = 'g' if edge else 'k'
                    if not edge and width >= 4 and 1 <= dx <= 3 and -1 <= dy <= 1:
                        mark = symbol[dy + 1][dx - 1]
                        if mark == 't':
                            glyph = pose.symbol_color
                    elif (
                        not edge and width == 3 and dx == 1 and dy == 0 and symbol_name != 'none'
                    ) or (
                        not edge
                        and width == 3
                        and dx == 1
                        and abs(dy) == 1
                        and symbol[dy + 1][1] == 't'
                    ):
                        glyph = pose.symbol_color
                    canvas.put(left + dx, eye_y + dy, glyph)
            covered = round(pose.lid * 5)
            if covered:
                for dy in range(-2, -2 + covered):
                    for dx in range(width):
                        canvas.put(left + dx, eye_y + dy, '3')
                for dx in range(width):
                    canvas.put(
                        left + dx,
                        eye_y
                        - 2
                        + covered
                        - 1
                        + (1 if covered < 5 else 0)
                        - (1 if covered < 5 else 0),
                        'k',
                    )
            if pose.brow:
                inner = -side * math.copysign(1, sin_t if abs(sin_t) > 0.3 else 1) * 0
                for dx in range(width):
                    # angry: inner end low; sad: inner end high. inner is toward the head center line.
                    toward_center = (
                        (eye_x < head_x + 5 * sin_t) if side == 1 else (eye_x > head_x + 5 * sin_t)
                    )
                    fraction = dx / max(1, width - 1)
                    near_center = fraction if (left + dx) < head_x + 5 * sin_t else 1 - fraction
                    near_center = (1 - fraction) if toward_center else fraction
                    if pose.brow == 'angry':
                        drop = 1 if near_center > 0.5 else 0
                        canvas.put(left + dx, eye_y - 3 + drop, 'k')
                        canvas.put(left + dx, eye_y - 2 + drop, 'h' if width > 2 else 'k')
                    elif pose.brow == 'sad':
                        drop = 0 if near_center > 0.5 else 1
                        canvas.put(left + dx, eye_y - 3 + drop, 'k')
                    elif pose.brow == 'raised':
                        canvas.put(left + dx, eye_y - 4, 'k')

    def draw_beak() -> None:
        if cos_t < -0.15:
            return
        x = head_x + 6.6 * sin_t
        y = head_y + 3.0
        if abs(sin_t) > 0.75:
            direction = 1 if sin_t > 0 else -1
            canvas.put(x + direction * 0.3, y, 'b')
            canvas.put(x + direction * 1.3, y + 0.0, 'B')
            canvas.put(x + direction * 0.3, y + 1, 'B')
            if pose.beak_open:
                canvas.put(x + direction * 0.3, y + 2, 'k')
            return
        width = 3 if cos_t > 0.85 else 2
        left = round(x - (width - 1) / 2)
        for dx in range(width):
            canvas.put(left + dx, y, 'b')
        canvas.put(round(x), y + 1, 'B')
        if pose.beak_open:
            for dx in range(width):
                canvas.put(left + dx, y + 1, 'k')
            canvas.put(round(x), y + 2, 'B')

    def draw_crest() -> None:
        base_y = head_y - head_radius + 1.2
        base_x = head_x - 1.2 * sin_t
        sweep = pose.crest_angle - sin_t * 24
        faces = '626' if back_facing else '262'
        card_fan(
            canvas,
            base_x,
            base_y,
            sweep,
            pose.crest_spread,
            pose.crest_length,
            3.0,
            faces,
            trace=False,
        )

    def draw_wing(side, angle) -> None:
        lateral = side * pose.wing_shoulder
        shoulder_x = center_x + lateral * cos_t
        depth = -lateral * sin_t
        shoulder_y = body_y - 3.2
        back_component = pose.wing_back * math.cos(math.radians(angle)) + 0.3
        dx = side * math.cos(math.radians(angle)) * cos_t - back_component * sin_t
        dy = -math.sin(math.radians(angle))
        direction = math.degrees(math.atan2(dx, -dy))
        faces = wing_faces(pose.wing_mode, 1 if depth >= 0 else -1, back_facing)
        card_fan(
            canvas,
            shoulder_x,
            shoulder_y,
            direction,
            pose.wing_spread,
            pose.wing_length,
            pose.wing_width,
            faces[: pose.wing_cards],
        )

    def wing_depth(side) -> float:
        return -side * pose.wing_shoulder * sin_t

    wings = sorted(((wing_depth(1), 1, pose.wing_left), (wing_depth(-1), -1, pose.wing_right)))
    far_wing, near_wing = wings
    far_wing = (far_wing[0], far_wing[1], far_wing[2] + pose.wing_far_offset)
    flying = pose.wing_mode != 'red' or pose.wing_left > -60 or pose.wing_right > -60

    if cos_t > 0.2:
        draw_tail()
    if far_wing[0] < -2.5:
        draw_wing(far_wing[1], far_wing[2])
    draw_body()
    draw_feet()
    if cos_t <= 0.2:
        draw_tail()
    draw_head()
    draw_crest()
    if far_wing[0] >= -2.5:
        draw_wing(far_wing[1], far_wing[2])
    draw_wing(near_wing[1], near_wing[2])
    if pose.cheeks:
        for side in (1, -1):
            x, facing = eye_center(side)
            if facing > 0.5:
                canvas.put(x + side * 0.0, head_y + 4.0, 'L')
                canvas.put(x + 1, head_y + 4.0, 'L')
    del flying
    canvas.outline()
    for stamp_rows, stamp_x, stamp_y in pose.extras:
        stamp(canvas, stamp_rows, stamp_x, stamp_y)
    return canvas.lines()


def stamp(canvas, rows, left, top) -> None:
    for dy, row in enumerate(rows):
        for dx, glyph in enumerate(row):
            if glyph != '.':
                canvas.put(left + dx, top + dy, glyph)


def facing_poses(base: Pose, directions=DIRECTIONS):
    return {name: base.model_copy(update={'theta': DIRECTION_ANGLES[name]}) for name in directions}
