"""Retort: palette and drawing API for the 32x32 glyph-grid owl.

Design: an alchemist's round-bottomed glass flask that is also an owl. The body is a glass bulb
half full of bubbling chartreuse liquid; the flask neck is the head, stoppered by a cork that is
the crest. Two copper spouts are the ear tufts, copper tubing wraps the neck and curls into a tail
coil, and the wings are copper feather fans. Big sarcastic eyes sit on the glass above the liquid:
heavy lids, one eyebrow always a little higher than the other. Lucid cyan (#4FE3FF) is the iris,
a cyan bubble in the liquid and the drop at the tail tip.

Everything is a function of the facing direction (a ground-plane vector). Wings, tail, tufts,
eyes and the back label are placed from that vector, so the eight directions come from one code
path. West views are drawn natively (not mirrored), so the light stays upper left.

Conventions: x grows right, y grows down, a frame is a list of 32 strings of 32 glyphs.
"""

import math

from pydantic import BaseModel, ConfigDict

SIZE = 32
KEY = '@'
DIRECTIONS = ('s', 'se', 'e', 'ne', 'n', 'nw', 'w', 'sw')
# Facing as a ground-plane vector (east, south). South faces the viewer.
FACING = {
    's': (0.0, 1.0),
    'se': (0.7, 0.7),
    'e': (1.0, 0.0),
    'ne': (0.7, -0.7),
    'n': (0.0, -1.0),
    'nw': (-0.7, -0.7),
    'w': (-1.0, 0.0),
    'sw': (-0.7, 0.7),
}
# Where the tail coil points on screen (dx, dy relative to its base) for each direction.
TAIL_VECTOR = {
    's': (8.0, 0.0),
    'se': (-9.0, -1.0),
    'e': (-10.0, 0.0),
    'ne': (-8.0, 3.0),
    'n': (0.0, 4.0),
    'nw': (8.0, 3.0),
    'w': (10.0, 0.0),
    'sw': (9.0, -1.0),
}

PALETTE: dict[str, tuple[int, int, int, int]] = {
    '@': (255, 0, 255, 255),  # transparency key
    'o': (30, 24, 42, 255),  # outline
    # glass ramp, light to dark
    'g': (226, 248, 242, 255),
    'G': (182, 228, 226, 255),
    'h': (138, 200, 210, 255),
    'H': (98, 164, 184, 255),
    'i': (68, 124, 152, 255),
    'I': (48, 92, 122, 255),
    # liquid ramp, light to dark (chartreuse)
    'l': (240, 255, 130, 255),
    'L': (204, 240, 64, 255),
    'm': (158, 208, 46, 255),
    'M': (114, 168, 42, 255),
    'n': (80, 128, 46, 255),
    'N': (54, 92, 50, 255),
    # copper ramp, light to dark
    'c': (255, 208, 154, 255),
    'C': (236, 152, 88, 255),
    'd': (196, 106, 54, 255),
    'D': (140, 68, 42, 255),
    'e': (96, 46, 38, 255),
    # cork ramp, light to dark
    'k': (234, 190, 134, 255),
    'K': (202, 152, 96, 255),
    'j': (160, 112, 70, 255),
    'J': (112, 74, 52, 255),
    # eyes: white, shaded white, pupil, Lucid cyan iris, dark cyan
    'w': (252, 250, 238, 255),
    'W': (206, 208, 220, 255),
    'p': (26, 22, 40, 255),
    'y': (79, 227, 255, 255),
    'Y': (34, 146, 194, 255),
    # beak and feet: amber
    'b': (255, 208, 72, 255),
    'B': (226, 148, 32, 255),
    'a': (168, 96, 30, 255),
    # ground shadow
    's': (16, 20, 36, 96),
    # emote colors
    'r': (232, 64, 56, 255),  # anger red
    'R': (160, 36, 48, 255),
    'q': (146, 204, 255, 255),  # tear blue
    'Q': (84, 144, 232, 255),
    't': (255, 232, 92, 255),  # bulb yellow
    'T': (255, 182, 42, 255),
    'u': (180, 144, 242, 255),  # confusion violet
    'U': (120, 90, 192, 255),
    'v': (255, 104, 112, 255),  # heart coral
    'V': (196, 48, 72, 255),
    'z': (244, 247, 252, 255),  # steam white
    'Z': (184, 194, 214, 255),
}

LIGHT = (-0.55, -0.6, 0.58)

SPRITES: dict[str, tuple[str, ...]] = {
    'heart': ('.vv.vv.', 'vvvvvvv', 'vVvvvvV', '.vvvvv.', '..vvv..', '...v...'),
    'heart_small': ('.v.v.', 'vvvvv', '.vvv.', '..v..'),
    'question': ('.uuu.', 'u...u', '...uu', '..uu.', '..u..', '.....', '..u..'),
    'exclaim': ('rr', 'rr', 'rr', 'rr', '..', 'rr'),
    'exclaim_yellow': ('tt', 'tt', 'tt', 'tt', '..', 'tt'),
    'sparkle': ('..t..', '..t..', 'ttwtt', '..t..', '..t..'),
    'sparkle_small': ('.t.', 'twt', '.t.'),
    'zed_big': ('zzzz', '..zZ', '.zZ.', 'zzzz'),
    'zed_small': ('zzz', '.zZ', 'zzz'),
    'tear': ('q', 'q', 'Q'),
    'drop': ('.q.', 'qqq', 'qQq', '.Q.'),
    'anger': ('r.r.r', '.rrr.', 'r.r.r', '.rrr.', 'r.r.r'),
    'dot': ('yy', 'yY'),
    'dot_dim': ('II', 'II'),
    'puff': ('.zz.', 'zzzz', 'zZZz', '.zz.'),
    'puff_small': ('zz', 'zZ'),
    'bulb': ('.ttt.', 'tt.tt', 't.t.t', 'ttttt', '.tTt.', '.TTT.', '.eee.', '..e..'),
    'ray': ('t', 't'),
    'bubble_big': ('.Gg.', 'g..H', 'g..H', '.HH.'),
    'cyan_spark': ('.y.', 'yYy', '.y.'),
}


class Pose(BaseModel):
    model_config = ConfigDict(frozen=True, extra='forbid')

    body_dx: int = 0
    body_dy: int = 0
    squash: float = 0.0  # bulb gets shorter (and a little wider) by this many pixels
    tilt: int = 0  # cork and neck lean, pixels
    cork_dy: int = 0  # cork pops up (negative)
    lid: float = 0.35  # 0 open ... 1 closed
    lid_slant: float = 0.0  # + angry (inner corners lower), - sad
    eye_mode: str = 'open'  # open, happy, squeeze, closed, heart, wide, spiral
    look: tuple[float, float] = (0.0, 0.0)
    brow_left: int = 0  # + raises
    brow_right: int = 1
    brow_color: str = 'e'
    beak_open: int = 0
    wing_angle: float = -1.35  # radians above horizontal; about -1.4 is folded
    wing_length: float = 7.5
    wing_left_angle: float | None = None  # overrides wing_angle for the screen-left (or west) wing
    feet: tuple[int, int] = (0, 0)  # lift in pixels, left foot then right
    tuck_feet: bool = False
    shadow: int = 2  # 0 none, 1 small, 2 normal, 3 wide
    tail_phase: float = 0.0
    bubble_phase: float = 0.0
    bubble_speed: int = 1
    slosh: float = 0.0
    level: float = 0.0  # liquid surface offset, negative is fuller
    glow: int = 0  # brightens the liquid by this many ramp steps
    stamps: tuple[tuple[str, int, int], ...] = ()
    cyan_bubble_phase: float = 0.0
    wings_behind: bool = False  # draw spread wings behind the body (keeps the face clear)
    spout_lift: int = 0  # ear spouts lift (negative) or droop (positive)


class Canvas:
    def __init__(self) -> None:
        self.grid = [[KEY] * SIZE for _ in range(SIZE)]

    def put(self, x: int, y: int, glyph: str) -> None:
        if 0 <= x < SIZE and 0 <= y < SIZE:
            self.grid[y][x] = glyph

    def paint(self, shape: dict[tuple[int, int], str]) -> None:
        for (x, y), glyph in shape.items():
            self.put(x, y, glyph)

    def stamp(self, name: str, x: int, y: int) -> None:
        for row_index, row in enumerate(SPRITES[name]):
            for column_index, glyph in enumerate(row):
                if glyph != '.':
                    self.put(x + column_index, y + row_index, glyph)

    def rows(self) -> list[str]:
        return [''.join(row) for row in self.grid]


Shape = dict[tuple[int, int], str]


def outline_of(shape: Shape, glyph: str = 'o') -> Shape:
    ring: Shape = {}
    for x, y in shape:
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            neighbor = (x + dx, y + dy)
            if neighbor not in shape:
                ring[neighbor] = glyph
    return ring


def with_outline(shape: Shape, glyph: str = 'o') -> Shape:
    combined = dict(shape)
    combined.update(outline_of(shape, glyph))
    return combined


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def pick(ramp: str, brightness: float) -> str:
    """Brightness -1 (dark) to 1 (light) to a glyph from a light-to-dark ramp."""
    index = int((1.0 - clamp(brightness, -1.0, 1.0)) / 2.0 * len(ramp))
    return ramp[min(index, len(ramp) - 1)]


def capsule(
    start: tuple[float, float], end: tuple[float, float], start_radius: float, end_radius: float
) -> dict[tuple[int, int], tuple[float, float, float]]:
    """Pixels of a tapered capsule: (x, y) -> (along 0..1, offset toward light, offset ratio)."""
    result: dict[tuple[int, int], tuple[float, float, float]] = {}
    sx, sy = start
    ex, ey = end
    length = math.hypot(ex - sx, ey - sy) or 1.0
    ux, uy = (ex - sx) / length, (ey - sy) / length
    reach = int(max(start_radius, end_radius) + 2)
    for y in range(int(min(sy, ey)) - reach, int(max(sy, ey)) + reach + 1):
        for x in range(int(min(sx, ex)) - reach, int(max(sx, ex)) + reach + 1):
            px, py = x + 0.5 - sx, y + 0.5 - sy
            along = clamp((px * ux + py * uy) / length, 0.0, 1.0)
            radius = start_radius + (end_radius - start_radius) * along
            cx_, cy_ = sx + ux * length * along, sy + uy * length * along
            offset_x, offset_y = x + 0.5 - cx_, y + 0.5 - cy_
            if math.hypot(offset_x, offset_y) <= radius:
                toward_light = (offset_x * LIGHT[0] + offset_y * LIGHT[1]) / (radius or 1.0)
                result[x, y] = (along, toward_light, math.hypot(offset_x, offset_y) / radius)
    return result


def draw_wing(
    canvas: Canvas,
    base: tuple[float, float],
    tip: tuple[float, float],
    fan: float,
    width: float,
    front: bool,
) -> None:
    """A copper feather fan from base to tip: five tapered capsules, outlined as one piece."""
    del front
    direction = math.atan2(tip[1] - base[1], tip[0] - base[0])
    length = math.hypot(tip[0] - base[0], tip[1] - base[1])
    lengths = (0.74, 0.88, 1.0, 0.9, 0.78)
    shape: Shape = {}
    order = (0, 4, 1, 3, 2)
    for feather in order:
        angle = direction + (feather - 2) * fan
        reach = length * lengths[feather]
        end = (base[0] + math.cos(angle) * reach, base[1] + math.sin(angle) * reach)
        start = (base[0] + math.cos(angle) * 1.2, base[1] + math.sin(angle) * 1.2)
        mid_glyph = 'd' if feather % 2 else 'C'
        for pixel, (along, toward_light, _ratio) in capsule(
            start, end, width * 0.5, width * 0.28
        ).items():
            if toward_light > 0.3 and along < 0.75:
                glyph = 'c'
            elif toward_light < -0.45 or along > 0.88:
                glyph = 'D'
            else:
                glyph = mid_glyph
            shape[pixel] = glyph
    canvas.paint(with_outline(shape))


def tail_coil(
    canvas: Canvas,
    base: tuple[float, float],
    vector: tuple[float, float],
    phase: float,
    draw_cyan_tip: bool = True,
) -> None:
    """Copper tubing as a curly tail: a helix of 2x2 blocks along the vector, cyan drop at the tip."""
    shape: Shape = {}
    length = math.hypot(*vector) or 1.0
    ux, uy = vector[0] / length, vector[1] / length
    perpendicular = (-uy, ux)
    samples = 18
    last = (0, 0)
    for step in range(samples + 1):
        along = step / samples
        swing = math.sin(math.tau * (along * 1.5 + phase)) * 2.6 * (0.35 + 0.65 * along)
        x = base[0] + vector[0] * along + perpendicular[0] * swing
        y = base[1] + vector[1] * along + perpendicular[1] * swing
        last = (int(math.floor(x)), int(math.floor(y)))
        highlight = step % 5 in (0, 1)
        for ox in (0, 1):
            for oy in (0, 1):
                glyph = 'c' if (ox == 0 and oy == 0) else ('d' if (ox == 1 and oy == 1) else 'C')
                if not highlight and glyph == 'c':
                    glyph = 'C'
                shape[last[0] + ox, last[1] + oy] = glyph
    if draw_cyan_tip:
        shape[last[0] + 1, last[1] + 1] = 'y'
        shape[last[0] + 1, last[1]] = 'y'
    canvas.paint(with_outline(shape))


def eye(
    canvas: Canvas,
    center_x: float,
    center_y: float,
    radius: float,
    side: int,
    pose: Pose,
    lid: float,
    mode: str,
) -> None:
    """Draw one eye. side is -1 for the screen-left eye, +1 for the screen-right eye."""
    ring: Shape = {}
    fill: Shape = {}
    reach = int(radius) + 2
    for y in range(int(center_y) - reach, int(center_y) + reach + 1):
        for x in range(int(center_x) - reach, int(center_x) + reach + 1):
            distance = math.hypot(x + 0.5 - center_x, y + 0.5 - center_y)
            if distance <= radius:
                fill[x, y] = (
                    'W'
                    if (x + 0.5 - center_x) * 0.6 + (y + 0.5 - center_y) * 0.8 > radius * 0.55
                    else 'w'
                )
            elif distance <= radius + 1.0:
                ring[x, y] = 'o'
    if mode == 'open' and lid >= 0.9:
        mode = 'closed'
    if mode == 'heart':
        canvas.stamp('heart_small', int(round(center_x - 2.5)), int(round(center_y - 2.0)))
        return
    if mode in ('happy', 'squeeze', 'closed'):
        cx_, cy_ = int(round(center_x)), int(round(center_y))
        if mode == 'happy':  # ^ shape arc, cyan underline glint
            for dx, dy in ((-2, 1), (-1, 0), (0, -1), (1, 0), (2, 1)):
                canvas.put(cx_ + dx, cy_ + dy, 'p')
            canvas.put(cx_, cy_, 'y')
        elif mode == 'squeeze':  # > or < pointing inward
            inward = -side
            for dx, dy in ((0, -2), (1, -1), (2, 0), (1, 1), (0, 2)):
                canvas.put(cx_ + inward * dx - (1 if inward < 0 else 0), cy_ + dy, 'p')
        else:
            for dx, dy in ((-3, 0), (-2, 1), (-1, 1), (0, 1), (1, 1), (2, 0)):
                canvas.put(cx_ + dx, cy_ + dy, 'p')
        return
    canvas.paint(ring)
    canvas.paint(fill)
    look_x = clamp(pose.look[0], -1.5, 1.5)
    look_y = clamp(pose.look[1], -1.5, 1.5)
    iris_radius = 1.6 if mode != 'wide' else 1.4
    iris_x = center_x + look_x * radius * 0.45
    iris_y = center_y + look_y * radius * 0.45 + 0.3
    for x, y in fill:
        distance = math.hypot(x + 0.5 - iris_x, y + 0.5 - iris_y)
        if distance <= iris_radius:
            canvas.put(x, y, 'p' if distance <= 0.75 and mode != 'wide' else 'y')
    # spiral mode: a dark swirl in place of the iris
    if mode == 'spiral':
        cx_, cy_ = int(round(center_x)), int(round(center_y))
        for dx, dy in ((0, -1), (1, -1), (1, 0), (0, 0)):
            canvas.put(cx_ + dx - 1, cy_ + dy, 'p')
    if mode == 'wide':
        canvas.put(int(iris_x), int(iris_y), 'p')
    # specular glint
    glint = (int(round(iris_x - 0.9)), int(round(iris_y - 1.0)))
    if glint in fill and mode != 'wide':
        canvas.put(glint[0], glint[1], 'w')
    # lid, with an angry or sad slant
    if lid > 0.02 or pose.lid_slant:
        for x, y in fill:
            relative_x, relative_y = x + 0.5 - center_x, y + 0.5 - center_y
            threshold = -radius + lid * 2 * radius + pose.lid_slant * relative_x * (-side)
            if relative_y < threshold:
                canvas.put(x, y, 'D')
        for x, y in fill:
            relative_x, relative_y = x + 0.5 - center_x, y + 0.5 - center_y
            threshold = -radius + lid * 2 * radius + pose.lid_slant * relative_x * (-side)
            if (
                threshold - 1.0 <= relative_y < threshold
                and (x, y + 1) in fill
                and canvas.grid[y + 1][x] not in ('D', 'o')
            ):
                canvas.put(x, y, 'e')


def render(direction: str, pose: Pose) -> list[str]:
    facing_x, facing_y = FACING[direction]
    lateral = (-facing_y, facing_x)  # ground vector to the owl's right-hand side
    canvas = Canvas()
    face_visible = facing_y > 0.3 or facing_y == 0.0
    profile = abs(facing_x)
    center_x = 16 + pose.body_dx
    rest_bottom = 28.5 + pose.body_dy
    radius_y = 7.5 - pose.squash
    radius_x = 8.6 + pose.squash * 0.6
    center_y = rest_bottom - radius_y
    body_top = center_y - radius_y

    # ground shadow
    if pose.shadow:
        half = {1: 4, 2: 6, 3: 8}[pose.shadow]
        shadow: Shape = {}
        for dx in range(-half, half):
            shadow[16 + dx, 30] = 's'
            if abs(dx + 0.5) < half - 2:
                shadow[16 + dx, 31] = 's'
        canvas.paint(shadow)

    # tail coil: behind the bulb when it points away from the viewer, over it otherwise
    tail_vector = TAIL_VECTOR[direction]
    tail_base = (
        center_x
        - 1
        + (
            0
            if direction == 'n'
            else (3 if tail_vector[0] < 0 else -3) * (1 if direction != 's' else -1)
        ),
        rest_bottom - 5,
    )
    if direction == 's':
        tail_base = (center_x + 3, rest_bottom - 4)
    tail_in_front = tail_vector[1] > 1.5

    def draw_tail() -> None:
        tail_coil(canvas, tail_base, tail_vector, pose.tail_phase)

    if not tail_in_front:
        draw_tail()

    # wings behind the body
    folded = pose.wing_angle < -1.0
    wing_specs = []
    for sign in (-1, 1):
        wing_lateral = (lateral[0] * sign, lateral[1] * sign)
        angle = pose.wing_angle
        if sign == -1 and pose.wing_left_angle is not None:
            angle = pose.wing_left_angle
        spread = pose.wing_length * math.cos(angle)
        open_amount = clamp((angle + 1.35) / 0.5, 0.0, 1.0)
        sweep = (0.35 + 0.4 * open_amount * abs(facing_x)) * pose.wing_length * abs(
            math.cos(angle)
        ) + 0.1 * open_amount * pose.wing_length
        ground_x = wing_lateral[0] * spread - facing_x * sweep
        ground_y = wing_lateral[1] * spread - facing_y * sweep
        base = (
            center_x
            - facing_x * 1.5
            + wing_lateral[0] * (radius_x - 0.8 - 2.6 * clamp((angle + 1.35) / 0.5, 0.0, 1.0)),
            center_y - 2.5 - 1.8 * clamp((angle + 1.35) / 0.5, 0.0, 1.0) + wing_lateral[1] * 3.0,
        )
        tip = (base[0] + ground_x, base[1] + ground_y * 0.5 - pose.wing_length * math.sin(angle))
        tip = (tip[0], min(tip[1], 28.0 + pose.body_dy))
        near = wing_lateral[1] > 0.2
        in_front = (near or abs(wing_lateral[1]) < 0.2) and not pose.wings_behind
        wing_specs.append((base, tip, in_front, angle))
    for base, tip, in_front, angle in wing_specs:
        if not in_front:
            draw_wing(
                canvas,
                base,
                tip,
                0.34 if angle > -1.0 else 0.05,
                3.0 if angle > -1.0 else 2.5,
                False,
            )

    # feet
    if not pose.tuck_feet:
        for index, offset in enumerate((-3.5, 2.5)):
            lift = pose.feet[index]
            foot_x = int(round(center_x + offset))
            foot_y = int(rest_bottom) - lift
            shape = {
                (foot_x, foot_y): 'B', (foot_x + 1, foot_y): 'B', (foot_x + 2, foot_y): 'B',
                (foot_x - 1, foot_y + 1): 'a', (foot_x + 1, foot_y + 1): 'a', (foot_x + 3, foot_y + 1): 'a',
            }  # fmt: skip
            canvas.paint(with_outline(shape))
    else:
        for offset in (-2, 1):
            canvas.paint(
                with_outline({
                    (int(center_x) + offset, int(rest_bottom) - 1): 'B',
                    (int(center_x) + offset + 1, int(rest_bottom) - 1): 'B',
                })
            )

    # neck and bulb: one glass body with a cone shoulder, then liquid on top
    neck_top = int(body_top) - 6
    cone_start = int(body_top) + 1
    body_bottom = rest_bottom
    shape_rows: dict[int, float] = {}
    for y in range(neck_top, int(body_bottom) + 1):
        vertical = (y + 0.5 - center_y) / radius_y
        ellipse_half = (
            radius_x * math.sqrt(max(0.0, 1.0 - vertical * vertical))
            if abs(vertical) <= 1.0
            else 0.0
        )
        shape_rows[y] = max(ellipse_half, 3.4)
    glass: Shape = {}
    for y, half_width in shape_rows.items():
        for x in range(int(center_x - half_width - 1), int(center_x + half_width + 2)):
            if abs(x + 0.5 - center_x) <= half_width:
                glass[x, y] = 'h'
    edge = {
        (x, y)
        for (x, y) in glass
        if any((x + dx, y + dy) not in glass for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)))
    }
    surface_level = center_y + 1.8 + pose.level
    for x, y in list(glass):
        half_width = shape_rows[y]
        u = (x + 0.5 - center_x) / (half_width or 1.0)
        z = math.sqrt(max(0.0, 1.0 - u * u))
        vertical = clamp((y - body_top) / (body_bottom - body_top) * 2 - 1, -1, 1)
        brightness = -0.7 * u * 0.9 - 0.25 * vertical + 0.25 * z - 0.2
        wave = math.sin(math.tau * pose.bubble_phase + x * 0.7) * 0.6 if pose.bubble_speed else 0.0
        surface = surface_level + pose.slosh * u * 2.0 + wave * 0.7
        is_liquid = y + 0.5 >= surface and y > cone_start + 1
        if is_liquid and (x, y) not in edge:
            ramp_brightness = -0.6 * u - 0.3 * vertical + 0.15 * z
            index = int((1.0 - clamp(ramp_brightness, -1, 1)) / 2.0 * 5.0) - pose.glow
            glass[x, y] = 'lLmMnN'[max(0, min(5, index + 1))]
            if y < surface + 1.0:
                glass[x, y] = 'l'
        elif is_liquid:
            glass[x, y] = 'i' if u > 0 else 'H'
        else:
            glyph = pick('gGhHiI', brightness * 0.8 - 0.05)
            if (x, y) in edge:
                glyph = 'i' if u > 0.2 else ('H' if u < -0.2 else 'h')
            glass[x, y] = glyph
    # glass specular streak, upper left
    streak_x = int(center_x - radius_x * 0.62)
    for y in range(int(center_y - 4), int(center_y - 0)):
        if glass.get((streak_x, y), 'x') in 'gGhH':
            glass[streak_x, y] = 'g'
    canvas.paint(with_outline(glass))

    # liquid bubbles
    liquid_bottom = int(body_bottom) - 2
    liquid_top = int(surface_level) + 2
    bubble_specs = ((-4.0, 0.0, 1), (2.0, 0.33, 1), (5.0, 0.66, 0), (-1.0, 0.5, 0), (-6.0, 0.8, 0))
    for offset, start, big in bubble_specs:
        progress = (start + pose.bubble_phase * pose.bubble_speed) % 1.0
        by = int(liquid_bottom - progress * (liquid_bottom - liquid_top))
        bx = int(center_x + offset + (1 if progress > 0.5 else 0) * (1 if offset > 0 else -1) * 0)
        if (bx, by) in glass and glass[bx, by] in 'lLmMnN' and abs(offset) < radius_x - 2:
            canvas.put(bx, by, 'l')
            if big:
                canvas.put(bx + 1, by, 'L')
                canvas.put(bx, by + 1, 'n')
    cyan_progress = (0.2 + pose.cyan_bubble_phase) % 1.0
    cyan_x = int(
        center_x + 5 + math.sin(math.tau * cyan_progress * 2) * 1.2 - (3 if facing_y < 0 else 0) * 0
    )
    cyan_y = int(liquid_bottom - cyan_progress * (liquid_bottom - liquid_top))
    if (cyan_x, cyan_y) in glass and glass[cyan_x, cyan_y] in 'lLmMnN':
        canvas.put(cyan_x, cyan_y, 'y')
        canvas.put(cyan_x + 1, cyan_y, 'Y')
    # graduation ticks on the right of the liquid
    for tick_y in (int(surface_level) + 3, int(surface_level) + 5):
        for tick_x in (
            int(center_x + shape_rows.get(tick_y, 0) - 4),
            int(center_x + shape_rows.get(tick_y, 0) - 3),
        ):
            if glass.get((tick_x, tick_y), 'x') in 'lLmMnN':
                canvas.put(tick_x, tick_y, 'N')

    # neck copper rings (the front arc dips)
    ring_rows = (neck_top + 3,)
    for ring_index, ring_y in enumerate(ring_rows):
        for x in range(int(center_x - 4), int(center_x + 4)):
            u = (x + 0.5 - center_x) / 3.6
            if abs(u) <= 1.1:
                y = ring_y + int(round(1.2 * (1 - u * u)))
                canvas.put(x, y, 'c' if u < -0.3 else ('D' if u > 0.5 else 'C'))
                canvas.put(x, y + 1, 'd' if ring_index == 0 else 'D')
        canvas.put(int(center_x - 4), ring_y, 'o')
        canvas.put(int(center_x + 3), ring_y, 'o')

    # ear spouts: small copper tubes, one each side of the neck
    for sign in (-1, 1):
        side_lateral = (lateral[0] * sign, lateral[1] * sign)
        spout_x = center_x - facing_x * 1.2 + side_lateral[0] * 3.9
        spout_y = (
            neck_top
            + 3
            + pose.spout_lift
            - (side_lateral[1] * 0.6)
            + (0 if side_lateral[1] <= 0 else 1)
        )
        lean = side_lateral[0] if abs(side_lateral[0]) > 0.3 else (sign * 0.6)
        spout: Shape = {}
        sx, sy = int(round(spout_x)), int(round(spout_y))
        direction_sign = 1 if lean > 0 else -1
        spout[sx, sy + 1] = 'd'
        spout[sx, sy] = 'C'
        spout[sx + direction_sign, sy - 1] = 'c'
        spout[sx + direction_sign * 2, sy - 2] = 'C'
        spout[sx + direction_sign * 2, sy - 3] = 'c'
        canvas.paint(with_outline(spout))

    # rim and cork (the crest)
    rim_y = neck_top
    cork_center = center_x + pose.tilt
    rim: Shape = {}
    for x in range(int(center_x - 4), int(center_x + 4)):
        rim[x, rim_y] = 'g' if x < center_x else 'G'
    canvas.paint(with_outline(rim))
    cork: Shape = {}
    cork_top = rim_y - 3 + pose.cork_dy
    for row in range(3):
        half = 2.5 if row == 0 else 3.3
        for x in range(int(cork_center - half - 1), int(cork_center + half + 1)):
            if abs(x + 0.5 - cork_center) <= half:
                shade = (
                    'k'
                    if (x + 0.5 - cork_center) < -half * 0.4
                    else ('j' if (x + 0.5 - cork_center) > half * 0.5 else 'K')
                )
                if row == 2:
                    shade = 'j' if shade == 'K' else ('J' if shade == 'j' else 'K')
                cork[x, cork_top + row] = shade
    speckle = (int(cork_center) + 1, cork_top + 1)
    if speckle in cork:
        cork[speckle] = 'J'
    canvas.paint(with_outline(cork))

    # face or back markings
    if face_visible:
        shift = facing_x * 4.2
        half_spacing = 4.5 * math.sqrt(max(0.15, 1.0 - 0.8 * facing_x * facing_x))
        eye_y = center_y - 2.3
        face_x = center_x + shift
        eye_radius = 2.5
        if profile > 0.5:
            near_x, far_x = (
                face_x - half_spacing * 0.4 - 0.5 * abs(facing_x),
                face_x + half_spacing * 1.4,
            )
            eye(canvas, near_x, eye_y, eye_radius, -1, pose, pose.lid, pose.eye_mode)
            eye(canvas, far_x, eye_y + 0.5, eye_radius - 0.9, 1, pose, pose.lid, pose.eye_mode)
        else:
            far_shrink = 0.6 * abs(facing_x)
            left_x, right_x = face_x - half_spacing, face_x + half_spacing
            if facing_x > 0:
                eye(canvas, left_x, eye_y, eye_radius, -1, pose, pose.lid, pose.eye_mode)
                eye(
                    canvas,
                    right_x,
                    eye_y,
                    eye_radius - far_shrink,
                    1,
                    pose,
                    pose.lid,
                    pose.eye_mode,
                )
            else:
                eye(
                    canvas,
                    left_x,
                    eye_y,
                    eye_radius - far_shrink,
                    -1,
                    pose,
                    pose.lid,
                    pose.eye_mode,
                )
                eye(canvas, right_x, eye_y, eye_radius, 1, pose, pose.lid, pose.eye_mode)
        # eyebrows: left flat, right raised and arched
        for side, raise_amount in ((-1, pose.brow_left), (1, pose.brow_right)):
            if profile > 0.5 and side == -1:
                brow_x = face_x - half_spacing * 0.4 - 1.5
            elif profile > 0.5:
                brow_x = face_x + half_spacing * 1.4 - 1.0
            else:
                brow_x = face_x + side * half_spacing - 1.5
            brow_y = int(eye_y - eye_radius - 1.2) - raise_amount
            for dx in range(3):
                dy = -1 if (raise_amount > 0 and dx == 1) else 0
                brow_pixel = (int(round(brow_x)) + dx, brow_y + dy)
                if canvas.grid[brow_pixel[1]][brow_pixel[0]] != KEY:
                    canvas.put(brow_pixel[0], brow_pixel[1], pose.brow_color)
        # beak
        beak_x = int(round(face_x + facing_x * 3.2))
        beak_y = int(eye_y + 3.2)
        beak: Shape
        if profile > 0.5:
            direction_sign = 1 if facing_x > 0 else -1
            start_x = beak_x - (1 if direction_sign < 0 else 0)
            beak = {(start_x, beak_y): 'b', (start_x + direction_sign, beak_y): 'b', (start_x + direction_sign * 2, beak_y): 'B',
                    (start_x, beak_y + 1): 'B', (start_x + direction_sign, beak_y + 1): 'B', (start_x, beak_y + 2): 'a'}  # fmt: skip
        else:
            beak = {(beak_x - 1, beak_y): 'b', (beak_x, beak_y): 'b', (beak_x + 1, beak_y): 'B',
                    (beak_x, beak_y + 1): 'B', (beak_x - 1, beak_y + 1): 'b', (beak_x + 1, beak_y + 1): 'B'}  # fmt: skip
        if pose.beak_open:
            beak[beak_x, beak_y + 1] = 'p'
            beak[beak_x, beak_y + 2] = 'B'
            beak[beak_x - 1, beak_y + 2] = 'a'
            beak[beak_x + 1, beak_y + 2] = 'a'
            if pose.beak_open > 1:
                beak[beak_x, beak_y + 3] = 'a'
        canvas.paint(with_outline(beak))
    else:
        # back: a parchment label with graduation ticks and a cyan dot, plus a coiled tube spine
        label_x = int(round(center_x + facing_x * -3.0 * 0 + facing_x * 3.0)) - 3
        label_y = int(center_y) - 6
        label: Shape = {}
        for dy in range(6):
            for dx in range(7):
                label[label_x + dx, label_y + dy] = 'k' if dx < 2 else ('j' if dx > 5 else 'K')
        for dy in (1, 3):
            for dx in range(2, 5):
                label[label_x + dx, label_y + dy] = 'J'
        label[label_x + 5, label_y + 2] = 'y'
        label[label_x + 5, label_y + 3] = 'Y'
        canvas.paint(with_outline(label))
        spine_x = center_x + facing_x * 3.5
        for y in range(label_y + 7, int(body_bottom) - 1):
            wobble = math.sin((y - label_y) * 1.1 + pose.tail_phase * math.tau) * 2.4
            x = int(round(spine_x + wobble))
            canvas.put(x, y, 'C')
            canvas.put(x + 1, y, 'd')
            if (y - label_y) % 3 == 0:
                canvas.put(x - 1, y, 'c')

    # wings in front (folded or on the near side)
    for base, tip, in_front, angle in wing_specs:
        if in_front:
            draw_wing(
                canvas,
                base,
                tip,
                0.34 if angle > -1.0 else 0.05,
                3.0 if angle > -1.0 else 2.5,
                True,
            )

    if tail_in_front:
        draw_tail()

    for name, x, y in pose.stamps:
        canvas.stamp(name, x, y)
    return canvas.rows()
