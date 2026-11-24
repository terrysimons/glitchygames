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

from __future__ import annotations

import math
import operator
from types import MappingProxyType
from typing import TYPE_CHECKING, Final, Literal

from pydantic import BaseModel, ConfigDict

from mascot_demo_art.canvas_bounds import GlyphGrid
from mascot_demo_art.drawing.canvas import NEIGHBOR_STEPS
from mascot_demo_art.owl_sprite import TRANSPARENCY_KEY, OwlFrame

if TYPE_CHECKING:
    from collections.abc import Mapping

DIRECTIONS: Final = ('s', 'se', 'e', 'ne', 'n', 'nw', 'w', 'sw')
KEY: Final = TRANSPARENCY_KEY
# This owl's frame: every frame's size, its figure (0 to 31 on both axes) at the center
FRAME: Final = OwlFrame(width=32, height=32)
RAMP: Final = '12345'  # dark brown ... cream; the tone glyphs the shading pass may shift
ORIGIN_X: Final = 4
ORIGIN_Y: Final = 6
SHADOW_ROW: Final = 14
# A logical cell x on the east half becomes MIRROR_SUM - x on the west half
MIRROR_SUM: Final = 14
# A frame pixel is this many to a logical cell
CELL_PIXELS: Final = 2
# Blink levels: 1 half (the eye's upper row becomes lid), 2 closed (its lower row a line)
HALF_BLINK: Final = 1
FULL_BLINK: Final = 2
# The body bitmap rows holding the eye's upper row and its lower row
EYE_UPPER_ROW: Final = 1
EYE_LOWER_ROW: Final = 2
# How far a side-view wing reaches in a cell per step, so it never thins to a line
WING_REACH_FACTOR: Final = 0.95
# Side-view wing length in cells
NEAR_WING_LENGTH: Final = 5
# The near side wing's shoulder cell, relative to the body origin
SIDE_WING_SHOULDER: Final = (4, 3)
# The ground shadow's half width by Pose.shadow (1 small, 2 wide)
SHADOW_HALF_WIDTH: Final = {1: 1, 2: 2}
# Directions drawn from the raw east half of the compass; west views mirror these
EAST_DIRECTIONS: Final = frozenset({'s', 'se', 'e', 'ne', 'n'})
MIRROR_OF: Final = {'nw': 'ne', 'w': 'e', 'sw': 'se'}
FRONT_WING_DIRECTIONS: Final = frozenset({'s', 'se', 'n', 'ne'})
FLARE_DIRECTIONS: Final = frozenset({'s', 'n'})

# Each glyph's color: (red, green, blue, alpha)
PALETTE: Final[Mapping[str, tuple[int, int, int, int]]] = MappingProxyType({
    KEY: (255, 0, 255, 255),  # transparency key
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
    # Emote glyphs (kept in this one table so the color count is visible in one place)
    'L': (240, 72, 104, 255),  # heart
    'M': (255, 170, 184, 255),  # heart light
    'R': (232, 48, 40, 255),  # anger
    'w': (120, 190, 255, 255),  # tear and sweat
    'Y': (255, 232, 90, 255),  # bulb glow
    'y': (255, 252, 190, 255),  # bulb white
    'N': (150, 156, 176, 255),  # bulb base, gray
})
SOFT_GLYPHS = frozenset('z')
# Cells the outline may fill: empty ones and soft ones
OUTLINE_FILLABLE: Final = frozenset({KEY, *SOFT_GLYPHS})


class Pose(BaseModel):
    """One frame's pose: where the owl is, what its face and wings do, and its overlays."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    offset_x: int = 0
    offset_y: int = 0
    tail_offset_x: int = 0
    tail_offset_y: int = 0
    left_foot_lift: int = 0
    right_foot_lift: int = 0
    feet: bool = True
    blink: int = 0  # 0 open, 1 half, 2 closed (side and diagonal views)
    # The front view's eye state: an EYE_STATES name, or 'confused' (one open, one squinting)
    eyes: Literal[
        'open',
        'wide',
        'closed',
        'squint',
        'sad',
        'angry',
        'up',
        'love',
        'blank',
        'sleepy',
        'confused',
    ] = 'open'
    mouth: Literal['closed', 'open', 'smile'] = 'closed'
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

# Fly strokes. Front/back wings: cells (offset_x, offset_y) relative to the shoulder cell,
# offset_x negative outward for the left wing (the right wing mirrors). Six frames: up high,
# up, level, down high, down, rising.
FRONT_WING: list[list[tuple[int, int]]] = [
    [(0, 0), (0, -1), (-1, -1), (-1, -2), (-2, -2), (-2, -3), (-1, 0), (-2, -4)],
    [(0, 0), (-1, 0), (0, -1), (-1, -1), (-2, -1), (-2, -2), (-2, -3)],
    [(0, 0), (-1, 0), (-2, 0), (-2, 1), (0, -1), (-1, -1), (-2, -1)],
    [(0, 0), (0, 1), (-1, 1), (-1, 2), (-2, 2), (-2, 3), (-1, 0), (-2, 4)],
    [(0, 0), (-1, 0), (0, 1), (-1, 1), (-2, 1), (-2, 2), (-2, 3)],
    [(0, 0), (-1, 0), (-2, 0), (-2, -2), (0, -1), (-1, -1), (-2, -1)],
]
SIDE_WING_ANGLE = (72.0, 40.0, 5.0, -38.0, -62.0, -10.0)


def side_wing_cells(
    *, angle_degrees: float, length: int = NEAR_WING_LENGTH
) -> list[tuple[int, int]]:
    """Return a lever pivoting at the shoulder, pointing back (left), thick enough to stay a wing.

    Args:
        angle_degrees: The lever's angle.
        length: The lever's length in cells.

    Returns:
        The wing's cells, relative to the shoulder.

    """
    angle = math.radians(angle_degrees)
    cells: list[tuple[int, int]] = []
    for step in range(length):
        x = -round(step * math.cos(angle) * WING_REACH_FACTOR)
        y = -round(step * math.sin(angle) * WING_REACH_FACTOR)
        cells += [(x, y), (x, y - 1), (x + 1, y)]
    return cells


class Layer:
    """A 16x16 grid of 2x2-pixel cells (a ``canvas_bounds.GlyphGrid``); off-grid paints drop."""

    def __init__(self) -> None:
        """Start with every cell empty."""
        self.grid = GlyphGrid(fill=KEY, frame=FRAME, cell_pixels=CELL_PIXELS)

    def get(self, *, x: int, y: int) -> str:
        """Return a cell's glyph (empty outside the grid).

        Args:
            x: The cell's column.
            y: The cell's row.

        Returns:
            The glyph.

        """
        return self.grid.get(x=x, y=y)

    def paint(self, *, x: int, y: int, glyph: str, only_empty: bool = False) -> None:
        """Put a glyph in a cell, ignoring cells outside the grid.

        Args:
            x: The cell's column.
            y: The cell's row.
            glyph: The glyph to put.
            only_empty: Leave a cell that already has a glyph as it is.

        """
        if not only_empty or self.grid.get(x=x, y=y) == KEY:
            self.grid.set(x=x, y=y, glyph=glyph)

    def stamp(self, *, rows: list[str], x: int, y: int, only_empty: bool = False) -> None:
        """Stamp a bitmap onto the layer; ``.`` leaves a cell as it is.

        Args:
            rows: The bitmap's rows.
            x: The column of its top left cell.
            y: The row of its top left cell.
            only_empty: Leave cells that already have a glyph as they are.

        """
        for row_index, row in enumerate(rows):
            for column, glyph in enumerate(row):
                if glyph != '.':
                    self.paint(x=x + column, y=y + row_index, glyph=glyph, only_empty=only_empty)

    def mirrored(self) -> Layer:
        """Return the layer flipped left to right.

        Returns:
            The mirrored layer.

        """
        result = Layer()
        # Each cell takes its mirror image's glyph (the key where that falls off the grid)
        for x, y in result.grid.cells():
            result.grid.set(x=x, y=y, glyph=self.get(x=MIRROR_SUM - x, y=y))
        return result

    def solid(self, *, x: int, y: int) -> bool:
        """Return whether a cell is part of the silhouette.

        Args:
            x: The cell's column.
            y: The cell's row.

        Returns:
            True for a glyph that is neither empty nor a soft one.

        """
        glyph = self.get(x=x, y=y)
        return glyph != KEY and glyph not in SOFT_GLYPHS

    def shade(self) -> None:
        """Light from the upper left: lighten top and left edge cells, darken bottom and right."""
        shaded: list[tuple[int, int, str]] = []
        for x, y in self.grid.cells():
            glyph = self.get(x=x, y=y)
            if glyph not in RAMP:
                continue
            index = RAMP.index(glyph)
            if not self.solid(x=x, y=y - 1) or not self.solid(x=x - 1, y=y):
                index = min(index + 1, 4)
            elif not self.solid(x=x, y=y + 1) or not self.solid(x=x + 1, y=y):
                index = max(index - 1, 0)
            shaded.append((x, y, RAMP[index]))
        for x, y, glyph in shaded:
            self.grid.set(x=x, y=y, glyph=glyph)

    def outline(self) -> None:
        """Put an outline glyph in every empty cell next to the silhouette."""
        cells = [(x, y) for x, y in self.grid.cells() if self.solid(x=x, y=y)]
        solid = set(cells)
        for x, y in cells:
            for offset_x, offset_y in NEIGHBOR_STEPS:
                if (
                    self.get(x=x + offset_x, y=y + offset_y) in OUTLINE_FILLABLE
                    and self.grid.contains(x=x + offset_x, y=y + offset_y)
                ) and (x + offset_x, y + offset_y) not in solid:
                    self.grid.set(x=x + offset_x, y=y + offset_y, glyph='o')

    def pixels(self) -> list[str]:
        """Return the layer as frame rows, each logical cell doubled in both directions.

        Returns:
            The frame's rows.

        """
        rows: list[str] = []
        for row in self.grid.rows():
            doubled = ''.join(glyph * CELL_PIXELS for glyph in row)
            rows += [doubled, doubled]
        return rows


def blink_rows(*, rows: list[str], blink: int) -> list[str]:
    """Half or full blink for side and diagonal bitmaps: the eye's upper row becomes lid.

    Args:
        rows: The body bitmap's rows.
        blink: 0 open, 1 half, 2 closed (the lower row of the eye becomes a line).

    Returns:
        The rows with the blink applied.

    """
    if blink == 0:
        return rows
    result: list[str] = []
    for index, row in enumerate(rows):
        blinked = row
        if index == EYE_UPPER_ROW and blink >= HALF_BLINK:
            blinked = blinked.replace('E', '2').replace('P', '2')
        if index == EYE_LOWER_ROW and blink >= FULL_BLINK:
            blinked = blinked.replace('E', 'o')
        result.append(blinked)
    return result


def stamp_eyes(*, rows: list[str], pose: Pose) -> list[str]:
    """Stamp the pose's eyes and mouth onto the front view's bitmap.

    Args:
        rows: The front body bitmap's rows.
        pose: The pose.

    Returns:
        The rows with the eyes and mouth stamped.

    """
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


def body_rows(*, direction: str, pose: Pose) -> list[str]:
    """Return the body bitmap for a direction, with the pose's face, badge and wings applied.

    Args:
        direction: The east-half direction.
        pose: The pose.

    Returns:
        The body's rows.

    """
    rows = BODY[direction]
    rows = (
        stamp_eyes(rows=rows, pose=pose)
        if direction == 's'
        else blink_rows(rows=rows, blink=pose.blink)
    )
    folded = '1' if pose.wing is None else '2'
    result: list[str] = []
    for row in rows:
        with_badge = row.replace('c', pose.badge) if pose.badge != 'c' else row
        result.append(with_badge.replace('w', folded))
    return result


def draw_raw(*, direction: str, pose: Pose) -> Layer:
    """Draw the east half of the compass (s, se, e, ne, n); west views mirror these.

    Args:
        direction: The east-half direction.
        pose: The pose.

    Returns:
        The raw layer, before shading and outlining.

    """
    layer = Layer()
    base_x = ORIGIN_X + pose.offset_x + BODY_COLUMN_OFFSET[direction]
    base_y = ORIGIN_Y + pose.offset_y
    stroke = pose.wing
    flying = stroke is not None
    # tail first, so the body covers its root
    for x, y, glyph in TAIL[direction]:
        layer.paint(
            x=base_x + x + pose.tail_offset_x, y=base_y + y + pose.tail_offset_y, glyph=glyph
        )
    # far wing peeks out on the diagonals while flying
    body = body_rows(direction=direction, pose=pose)
    if stroke is not None and direction in FRONT_WING_DIRECTIONS:
        _front_wings(layer=layer, stroke=stroke, base=(base_x, base_y))
    layer.stamp(rows=body, x=base_x, y=base_y)
    if stroke is not None and direction == 'e':
        shoulder = (base_x + SIDE_WING_SHOULDER[0], base_y + SIDE_WING_SHOULDER[1])
        _side_wing(layer=layer, stroke=stroke, shoulder=shoulder)
    if pose.feet:
        feet_y = base_y + 6
        left_x, right_x = FEET_CELLS[direction]
        if flying:
            layer.paint(x=base_x + left_x, y=feet_y, glyph='f')
            layer.paint(x=base_x + right_x, y=feet_y, glyph='f')
        else:
            layer.paint(x=base_x + left_x, y=feet_y - pose.left_foot_lift, glyph='f')
            layer.paint(x=base_x + right_x, y=feet_y - pose.right_foot_lift, glyph='f')
    if pose.wing_flare and not flying and direction in FLARE_DIRECTIONS:
        for side in (-1, 1):
            shoulder_x = base_x - 1 if side < 0 else base_x + 7
            for step in range(pose.wing_flare):
                layer.paint(x=shoulder_x + side * step, y=base_y + 3 - (step // 2), glyph='1')
                layer.paint(x=shoulder_x + side * step, y=base_y + 4 - (step // 2), glyph='1')
    return layer


def _front_wings(*, layer: Layer, stroke: int, base: tuple[int, int]) -> None:
    """Draw both wings of a front, back or three-quarter view, mirrored about the body.

    Every FRONT_WING cell is within two cells of the shoulder, so a three-quarter view's far wing
    needs no foreshortening: it is drawn whole.
    """
    base_x, base_y = base
    cells = FRONT_WING[stroke]
    shoulder_y = base_y + 3
    far = max(abs(offset_x) for offset_x, _ in cells)
    for offset_x, offset_y in cells:
        glyph = '3' if abs(offset_x) == far or (offset_x, offset_y) == cells[-1] else '1'
        layer.paint(x=base_x + offset_x, y=shoulder_y + offset_y, glyph=glyph)
        layer.paint(x=base_x + 6 - offset_x, y=shoulder_y + offset_y, glyph=glyph)


def _side_wing(*, layer: Layer, stroke: int, shoulder: tuple[int, int]) -> None:
    """Draw the side view's wing, a lever from the shoulder."""
    cells = side_wing_cells(angle_degrees=SIDE_WING_ANGLE[stroke], length=NEAR_WING_LENGTH)
    tip = min(cells, key=operator.itemgetter(0))
    for offset_x, offset_y in cells:
        layer.paint(
            x=shoulder[0] + offset_x,
            y=shoulder[1] + offset_y,
            glyph='4' if offset_x == tip[0] else '3',
        )


def shadow_cells(*, layer: Layer, pose: Pose) -> None:
    """Draw the ground shadow under the owl (none, small or wide by ``pose.shadow``)."""
    if pose.shadow <= 0:
        return
    half = SHADOW_HALF_WIDTH[pose.shadow]
    center = ORIGIN_X + 3 + pose.offset_x
    for x in range(center - half, center + half + 1):
        layer.paint(x=x, y=SHADOW_ROW, glyph='z', only_empty=True)


def finish(*, layer: Layer, pose: Pose) -> list[str]:
    """Shade, outline and shadow a raw layer, add the overlays and double it to frame rows.

    Args:
        layer: The raw layer.
        pose: The pose.

    Returns:
        The frame's rows.

    """
    layer.shade()
    layer.outline()
    shadow_cells(layer=layer, pose=pose)
    for name, x, y in pose.overlays:
        layer.stamp(rows=OVERLAY_SHAPES[name], x=x, y=y)
    return layer.pixels()


def owl_rows(*, direction: str, pose: Pose) -> list[str]:
    """Return a frame of the owl facing a direction.

    Args:
        direction: One of ``DIRECTIONS``.
        pose: The pose.

    Returns:
        The frame's rows of glyphs.

    """
    if direction in EAST_DIRECTIONS:
        return finish(layer=draw_raw(direction=direction, pose=pose), pose=pose)
    mirror_of = MIRROR_OF[direction]
    return finish(layer=draw_raw(direction=mirror_of, pose=pose).mirrored(), pose=pose)
