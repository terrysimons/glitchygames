"""Byte: palette and drawing API for a 16x16 logical owlet scaled 2x to a 32x32 frame.

Byte is the elf owl, the smallest and youngest of the family: about 16 px tall in the frame,
drawn on a 16x16 grid of chunky 2x2-pixel blocks with few colors. Everything is drawn on the
logical grid in a raw layer (tone glyphs plus unshaded detail glyphs), then one shared pass shades
it from the upper left, outlines it and doubles it. West views are the mirrored raw layer of the
east views, shaded afterwards, so the light always comes from the upper left and nothing in them
reads backwards (Byte has no text or asymmetric markings except the chest badge, which is
centered).

Conventions: x grows right, y grows down; logical cell (x, y) covers frame pixels (2x, 2y).
"""

import math

from pydantic import BaseModel, ConfigDict

SIZE = 32
LOGICAL = 16
DIRECTIONS = ('s', 'se', 'e', 'ne', 'n', 'nw', 'w', 'sw')
KEY = '@'
RAMP = '12345'  # dark brown ... cream; the tone glyphs the shading pass may shift
ORIGIN_X = 4
ORIGIN_Y = 6
SHADOW_ROW = 14

# glyph: (red, green, blue, alpha)
PALETTE: dict[str, tuple[int, int, int, int]] = {
    '@': (255, 0, 255, 255),  # transparency key
    'o': (46, 28, 30, 255),  # outline, warm near-black
    '1': (104, 70, 52, 255),  # feather dark (wings, tail)
    '2': (150, 108, 76, 255),  # feather mid (head, back)
    '3': (196, 156, 112, 255),  # feather light
    '4': (232, 204, 158, 255),  # belly buff
    '5': (250, 240, 214, 255),  # cream (brows, face disc)
    'E': (255, 204, 56, 255),  # eye gold
    'e': (220, 140, 24, 255),  # eye shade
    'P': (34, 20, 30, 255),  # pupil
    'b': (246, 152, 52, 255),  # beak
    'f': (236, 176, 76, 255),  # feet
    'c': (79, 227, 255, 255),  # Lucid cyan
    'C': (212, 250, 255, 255),  # cyan light
    'd': (28, 112, 140, 255),  # cyan dark
    'z': (0, 0, 0, 80),  # ground shadow
}
SOFT_GLYPHS = frozenset('z')

# Emote glyphs (kept in this one table so the color count is visible in one place).
PALETTE.update({
    'L': (240, 72, 104, 255),  # heart
    'M': (255, 170, 184, 255),  # heart light
    'R': (232, 48, 40, 255),  # anger
    'w': (120, 190, 255, 255),  # tear and sweat
    'Y': (255, 232, 90, 255),  # bulb glow
    'y': (255, 252, 190, 255),  # bulb white
    'N': (150, 156, 176, 255),  # bulb base, gray
})


class Pose(BaseModel):
    model_config = ConfigDict(frozen=True, extra='forbid')

    dx: int = 0
    dy: int = 0
    tail_dx: int = 0
    tail_dy: int = 0
    left_foot_lift: int = 0
    right_foot_lift: int = 0
    feet: bool = True
    blink: int = 0  # 0 open, 1 half, 2 closed (side and diagonal views)
    eyes: str = 'open'  # front view eye state, see EYE_STATES
    mouth: str = 'closed'  # closed, open, smile
    badge: str = 'c'  # chest badge glyph
    wing: int | None = None  # fly stroke index 0..5, or None for folded wings
    wing_flare: int = 0  # folded wings held out by this many cells (startle)
    shadow: int = 2  # 0 none, 1 small, 2 wide
    overlays: tuple[tuple[str, int, int], ...] = ()  # (shape name, logical x, logical y)


# 2x2 eye stamps for the left eye; the right eye is the horizontal mirror.
EYE_STATES = {
    'open': ('EE', 'EP'),
    'wide': ('PP', 'PP'),
    'closed': ('22', 'oo'),
    'squint': ('oo', 'EE'),
    'sad': ('2E', 'EP'),
    'angry': ('2o', 'EP'),
    'up': ('PE', 'EE'),
    'love': ('LM', 'LL'),
    'blank': ('EE', 'EE'),
    'sleepy': ('22', 'oE'),
}
RIGHT_EYE_OVERRIDE = {
    'confused_right': ('EE', 'EE'),
}

OVERLAY_SHAPES: dict[str, list[str]] = {
    'heart': ['L.L', 'LML', '.L.'],
    'heart_small': [
        'L',
    ],
    'sparkle': ['.C.', 'CcC', '.C.'],
    'dot': ['c'],
    'question': ['.cc', '..c', '.c.', '...', '.c.'],
    'exclaim': ['c', 'c', 'c', '.', 'c'],
    'anger': ['R.R', '.R.', 'R.R'],
    'tear': ['w', 'w'],
    'drop': ['w'],
    'zee': ['CCC', '.C.', 'CCC'],
    'zee_small': ['CC', 'C.'],
    'bulb': ['.Y.', 'YyY', '.N.'],
    'ray': ['Y'],
    'note': ['.cc', '.c.', 'cc.'],
}

# Body bitmaps (7 columns for front and back, wider for side views). Glyphs: tone digits, E/P eyes,
# b beak, c badge, w folded wing (dark tone), T tail, f feet. x marks an eye stamp area.
BODY: dict[str, list[str]] = {
    's': [
        '.22222.',
        'xx555xx',
        'xx5b5xx',
        'w44444w',
        'w44c44w',
        '.w444w.',
    ],
    'se': [
        '.22222.',
        '2E55EE2',
        '2E55PEb',
        '244444w',
        '24 4c4w'.replace(' ', '4'),
        '.2444w.',
    ],
    'e': [
        '...22222.',
        '..222EE5.',
        '..222EP5b',
        '..2www44.',
        '..wwwww4.',
        '...2444..',
    ],
    'ne': [
        '.22222.',
        '2333332',
        '222222E',
        '1512151',
        '1512151',
        '.12221.',
    ],
    'n': [
        '.22222.',
        '2222222',
        '2333332',
        '1512151',
        '1512151',
        '.12221.',
    ],
}
BODY_COLUMN_OFFSET = {'s': 0, 'se': 0, 'e': -1, 'ne': 0, 'n': 0}

# Tail cells (x, y) relative to the body origin, drawn behind the body.
TAIL: dict[str, list[tuple[int, int, str]]] = {
    's': [],
    'se': [(0, 6, '1'), (1, 6, '1'), (-1, 6, 'c')],
    'e': [(0, 4, '1'), (1, 5, '1'), (0, 5, '1'), (0, 6, 'c'), (1, 6, '1')],
    'ne': [(1, 6, '1'), (2, 6, '1'), (0, 7, 'c'), (1, 7, '1')],
    'n': [(2, 6, '1'), (3, 6, '1'), (4, 6, '1'), (2, 7, 'c'), (3, 7, '1'), (4, 7, 'c')],
}
FEET_CELLS: dict[str, tuple[int, int]] = {  # x of left foot and right foot, row 6 of the body
    's': (2, 4),
    'se': (2, 4),
    'e': (4, 6),
    'ne': (1, 5),
    'n': (1, 5),
}

# Fly strokes. Front/back wings: cells (dx, dy) relative to the shoulder cell, dx negative outward
# for the left wing (the right wing mirrors). Six frames: up high, up, level, down high, down, rising.
FRONT_WING: list[list[tuple[int, int]]] = [
    [(0, 0), (0, -1), (-1, -1), (-1, -2), (-2, -2), (-2, -3), (-1, 0), (-2, -4)],
    [(0, 0), (-1, 0), (0, -1), (-1, -1), (-2, -1), (-2, -2), (-2, -3)],
    [(0, 0), (-1, 0), (-2, 0), (-2, 1), (0, -1), (-1, -1), (-2, -1)],
    [(0, 0), (0, 1), (-1, 1), (-1, 2), (-2, 2), (-2, 3), (-1, 0), (-2, 4)],
    [(0, 0), (-1, 0), (0, 1), (-1, 1), (-2, 1), (-2, 2), (-2, 3)],
    [(0, 0), (-1, 0), (-2, 0), (-2, -2), (0, -1), (-1, -1), (-2, -1)],
]
SIDE_WING_ANGLE = (72.0, 40.0, 5.0, -38.0, -62.0, -10.0)


def side_wing_cells(angle_degrees: float, length: int = 5) -> list[tuple[int, int]]:
    """A lever pivoting at the shoulder, pointing back (left); thick, so it never thins to a line."""
    angle = math.radians(angle_degrees)
    cells = []
    for step in range(length):
        x = -round(step * math.cos(angle) * 0.95)
        y = -round(step * math.sin(angle) * 0.95)
        cells += [(x, y), (x, y - 1), (x + 1, y)]
    return cells


class Layer:
    """A 16x16 grid of glyphs; out-of-range writes are ignored."""

    def __init__(self) -> None:
        self.grid = [[KEY] * LOGICAL for _ in range(LOGICAL)]

    def get(self, x: int, y: int) -> str:
        return self.grid[y][x] if 0 <= x < LOGICAL and 0 <= y < LOGICAL else KEY

    def set(self, x: int, y: int, glyph: str, *, only_empty: bool = False) -> None:
        if 0 <= x < LOGICAL and 0 <= y < LOGICAL and (not only_empty or self.grid[y][x] == KEY):
            self.grid[y][x] = glyph

    def stamp(self, rows: list[str], x: int, y: int, *, only_empty: bool = False) -> None:
        for row_index, row in enumerate(rows):
            for column, glyph in enumerate(row):
                if glyph != '.':
                    self.set(x + column, y + row_index, glyph, only_empty=only_empty)

    def mirrored(self) -> Layer:
        result = Layer()
        for y in range(LOGICAL):
            for x in range(LOGICAL):
                result.grid[y][14 - x] = self.grid[y][x] if 0 <= 14 - x < LOGICAL else KEY
        return result

    def solid(self, x: int, y: int) -> bool:
        glyph = self.get(x, y)
        return glyph != KEY and glyph not in SOFT_GLYPHS

    def shade(self) -> None:
        """Light from the upper left: lighten top/left edge cells, darken bottom/right edge cells."""
        result = [row[:] for row in self.grid]
        for y in range(LOGICAL):
            for x in range(LOGICAL):
                glyph = self.grid[y][x]
                if glyph not in RAMP:
                    continue
                index = RAMP.index(glyph)
                if not self.solid(x, y - 1) or not self.solid(x - 1, y):
                    index = min(index + 1, 4)
                elif not self.solid(x, y + 1) or not self.solid(x + 1, y):
                    index = max(index - 1, 0)
                result[y][x] = RAMP[index]
        self.grid = result

    def outline(self) -> None:
        cells = [(x, y) for y in range(LOGICAL) for x in range(LOGICAL) if self.solid(x, y)]
        solid = set(cells)
        for x, y in cells:
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                if (
                    self.get(x + dx, y + dy) in (KEY, *SOFT_GLYPHS)
                    and 0 <= x + dx < LOGICAL
                    and 0 <= y + dy < LOGICAL
                ) and (x + dx, y + dy) not in solid:
                    self.grid[y + dy][x + dx] = 'o'

    def pixels(self) -> list[str]:
        rows = []
        for row in self.grid:
            doubled = ''.join(glyph * 2 for glyph in row)
            rows += [doubled, doubled]
        return rows


def blink_rows(rows: list[str], blink: int) -> list[str]:
    """Half or full blink for side/diagonal bitmaps: the eye's upper row becomes lid, lower a line."""
    if blink == 0:
        return rows
    result = []
    for index, row in enumerate(rows):
        if index == 1 and blink >= 1:
            row = row.replace('E', '2').replace('P', '2')
        if index == 2 and blink >= 2:
            row = row.replace('E', 'o')
        result.append(row)
    return result


def stamp_eyes(rows: list[str], pose: Pose) -> list[str]:
    if pose.eyes == 'confused':
        left, right = EYE_STATES['open'], tuple(row[::-1] for row in EYE_STATES['squint'])
    else:
        left = EYE_STATES[pose.eyes]
        right = tuple(row[::-1] for row in left)
    result = [list(row) for row in rows]
    for offset in range(2):
        result[1 + offset][0:2] = list(left[offset])
        result[1 + offset][5:7] = list(right[offset])
    if pose.mouth == 'open':
        result[3][3] = 'P'
    elif pose.mouth == 'smile':
        result[2][2] = '5'
    return [''.join(row) for row in result]


def body_rows(direction: str, pose: Pose) -> list[str]:
    rows = BODY[direction]
    rows = stamp_eyes(rows, pose) if direction == 's' else blink_rows(rows, pose.blink)
    folded = '1' if pose.wing is None else '2'
    result = []
    for row in rows:
        row = row.replace('c', pose.badge) if pose.badge != 'c' else row
        result.append(row.replace('w', folded))
    return result


def draw_raw(direction: str, pose: Pose) -> Layer:
    """Draw the east half of the compass (s, se, e, ne, n); west views mirror these."""
    layer = Layer()
    base_x = ORIGIN_X + pose.dx + BODY_COLUMN_OFFSET[direction]
    base_y = ORIGIN_Y + pose.dy
    flying = pose.wing is not None
    # tail first, so the body covers its root
    for x, y, glyph in TAIL[direction]:
        layer.set(base_x + x + pose.tail_dx, base_y + y + pose.tail_dy, glyph)
    # far wing peeks out on the diagonals while flying
    body = body_rows(direction, pose)
    if flying and direction in ('s', 'se', 'n', 'ne'):
        _front_wings(layer, direction, pose, base_x, base_y)
    layer.stamp(body, base_x, base_y)
    if flying and direction == 'e':
        _side_wing(layer, pose, (base_x + 4, base_y + 3), far=False)
    if pose.feet:
        feet_y = base_y + 6
        left_x, right_x = FEET_CELLS[direction]
        if pose.wing is not None:
            layer.set(base_x + left_x, feet_y, 'f')
            layer.set(base_x + right_x, feet_y, 'f')
        else:
            layer.set(base_x + left_x, feet_y - pose.left_foot_lift, 'f')
            layer.set(base_x + right_x, feet_y - pose.right_foot_lift, 'f')
    if pose.wing_flare and not flying and direction in ('s', 'n'):
        for side in (-1, 1):
            shoulder_x = base_x - 1 if side < 0 else base_x + 7
            for step in range(pose.wing_flare):
                layer.set(shoulder_x + side * step, base_y + 3 - (step // 2), '1')
                layer.set(shoulder_x + side * step, base_y + 4 - (step // 2), '1')
    return layer


def _front_wings(layer: Layer, direction: str, pose: Pose, base_x: int, base_y: int) -> None:
    cells = FRONT_WING[pose.wing]
    shoulder_y = base_y + 3
    far = max(abs(dx) for dx, _ in cells)
    for dx, dy in cells:
        glyph = '3' if abs(dx) == far or (dx, dy) == cells[-1] else '1'
        if (
            direction != 'se' or abs(dx) <= 2
        ):  # the far wing of a three-quarter view is foreshortened
            layer.set(base_x + dx, shoulder_y + dy, glyph)
        layer.set(base_x + 6 - dx, shoulder_y + dy, glyph)


def _side_wing(layer: Layer, pose: Pose, shoulder: tuple[int, int], *, far: bool) -> None:
    angle = SIDE_WING_ANGLE[pose.wing]
    cells = side_wing_cells(angle, length=4 if far else 5)
    tip = min(cells, key=lambda cell: cell[0])
    for dx, dy in cells:
        layer.set(shoulder[0] + dx, shoulder[1] + dy, '4' if dx == tip[0] else '3')


def shadow_cells(layer: Layer, pose: Pose) -> None:
    if pose.shadow <= 0:
        return
    half = {1: 1, 2: 2}[pose.shadow]
    center = ORIGIN_X + 3 + pose.dx
    for x in range(center - half, center + half + 1):
        layer.set(x, SHADOW_ROW, 'z', only_empty=True)


def finish(layer: Layer, pose: Pose) -> list[str]:
    layer.shade()
    layer.outline()
    shadow_cells(layer, pose)
    for name, x, y in pose.overlays:
        layer.stamp(OVERLAY_SHAPES[name], x, y)
    return layer.pixels()


def owl_rows(direction: str, pose: Pose) -> list[str]:
    if direction in ('s', 'se', 'e', 'ne', 'n'):
        return finish(draw_raw(direction, pose), pose)
    mirror_of = {'nw': 'ne', 'w': 'e', 'sw': 'se'}[direction]
    return finish(draw_raw(mirror_of, pose).mirrored(), pose)
