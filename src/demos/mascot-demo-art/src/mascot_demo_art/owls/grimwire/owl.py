"""Grimwire: the scholarly owl.  Palette and reusable drawing functions (glyph grids).

Everything is drawn in a canonical "facing east" frame.  West-facing directions set
``Canvas.mirror``: ``Canvas.put`` flips x on write and the shading light is flipped with it, so
the light stays at the upper left of the screen and nothing reads backwards.

Layers (bottom to top): shadow, body (outlined from its silhouette), effects (never outlined).
Call ``finish(canvas, halo=...)`` last: it composes the layers, adds the outline and the halo and
returns the frame as strings of glyphs.  See MODEL.md for the API and the glyph reservations.
"""

from __future__ import annotations

import math
import string
from types import MappingProxyType
from typing import TYPE_CHECKING, Final, Literal

from pydantic import BaseModel, ConfigDict

from mascot_demo_art.canvas_bounds import GlyphGrid
from mascot_demo_art.owl_sprite import DIRECTIONS, FIGURE_SIZE, TRANSPARENCY_KEY, OwlFrame

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping

__all__ = ['DIRECTIONS']

SIZE: Final = FIGURE_SIZE
KEY: Final = TRANSPARENCY_KEY
# This owl's frame: every frame's size, its figure (0 to 31 on both axes) at the center
FRAME: Final = OwlFrame(width=38, height=40)
OUTLINE: Final = 'o'

type Cell = tuple[int, int]
type Point = tuple[float, float]
# One spectacle lens: (center_x, center_y, half_width) in canonical coordinates
type Lens = tuple[float, float, float]
type GlyphSource = str | Callable[[int, int], str]

# glyph -> (red, green, blue, alpha).  Base palette: 27 entries including the key.
PALETTE: Final[Mapping[str, tuple[int, int, int, int]]] = MappingProxyType({
    KEY: (255, 0, 255, 255),  # transparency key
    'o': (27, 16, 48, 255),  # outline
    'v': (54, 32, 94, 255),  # violet shadow
    'V': (90, 58, 150, 255),  # violet
    'u': (128, 89, 196, 255),  # violet light
    'U': (168, 131, 230, 255),  # violet highlight
    'r': (85, 40, 15, 255),  # copper dark
    'R': (148, 69, 28, 255),  # copper
    'q': (207, 117, 54, 255),  # copper light
    'Q': (242, 165, 92, 255),  # copper highlight
    'p': (107, 90, 64, 255),  # parchment shade
    'P': (176, 154, 106, 255),  # parchment
    'h': (224, 205, 154, 255),  # parchment light
    'H': (247, 237, 203, 255),  # parchment highlight
    'y': (126, 94, 18, 255),  # brass dark
    'Y': (234, 194, 62, 255),  # brass
    'b': (240, 160, 48, 255),  # beak, feet
    'B': (176, 102, 28, 255),  # beak, feet dark
    'c': (79, 227, 255, 255),  # Lucid cyan
    'C': (214, 252, 255, 255),  # hot core
    'd': (24, 110, 140, 255),  # dim cyan
    'e': (47, 169, 204, 255),  # mid cyan
    'D': (13, 39, 51, 255),  # rune plate, eye socket
    'k': (199, 140, 255, 255),  # violet spark
    's': (0, 0, 0, 80),  # ground shadow
    'a': (79, 227, 255, 70),  # halo, inner
    'A': (79, 227, 255, 30),  # halo, outer
})
# The glyphs each module may add to the palette (none of them in PALETTE)
MODULE_GLYPHS: Final = MappingProxyType({
    'locomotion': string.octdigits,
    'emotes_a': '89fFgGiI',
    'emotes_b': 'jJlLmMnN',
})
# direction -> (view drawn in the canonical frame, mirrored?)
DIRECTION_VIEWS: Final = {
    's': ('s', False),
    'se': ('se', False),
    'e': ('e', False),
    'ne': ('ne', False),
    'n': ('n', False),
    'nw': ('ne', True),
    'w': ('e', True),
    'sw': ('se', True),
}
CENTER_X: Final = 15.5

# Intensity, brightness and halo levels run from 0 (off) up to this blazing level
STRONG_LEVEL: Final = 2
BLAZING_LEVEL: Final = 3

# Shading: the lit amount (surface normal against the light) at which the ramp steps up
LIGHT_HIGHLIGHT: Final = 0.5
LIGHT_LIGHT: Final = 0.1
LIGHT_BASE: Final = -0.35
# The two middle steps of a four glyph ramp: the ones that get a feather scallop
SCALLOPED_SHADES: Final = frozenset({1, 2})
# The nape's scallop pattern is offset from the body's by this many columns
NAPE_SCALLOP_PHASE: Final = 2

# The tail's rear view: the wide central feathers span these columns
TAIL_WIDE_FIRST_COLUMN: Final = 13
TAIL_WIDE_LAST_COLUMN: Final = 18

# The chest rune: a dark plate, a cyan ring around a core.  Radii are in cells from its center
RUNE_CORE_RADIUS: Final = 1.1
RUNE_RING_INNER_RADIUS: Final = 2.0
RUNE_RING_OUTER_RADIUS: Final = 3.2
RUNE_PLATE_RADIUS: Final = 4.3
# A rune squashed narrower than this (seen from the side) loses its inner glow
RUNE_FRONT_SQUASH: Final = 0.5

# A book cover wider than this gets rounded corners; at least this big it gets circuit etching
COVER_ROUNDED_MINIMUM_SPAN: Final = 3
COVER_ETCHED_MINIMUM_SPAN: Final = 5

# Spread wings: the depth (rows below the leading edge) where the pages begin, and the wing
# fractions (0 at the root, 1 at the tip) that bound the pages' brightness and etched traces
WING_PAGE_DEPTH: Final = 2
WING_BRIGHT_PAGE_FRACTION: Final = 0.25
WING_TRACE_START_FRACTION: Final = 0.15
WING_TRACE_END_FRACTION: Final = 0.9
WING_MIDDLE_FRACTION: Final = 0.5
# Wing covers (rear views): every fourth row of depth, this one, is a lighter band
WING_BACK_BAND_PERIOD: Final = 4
WING_BACK_BAND_ROW: Final = 3

# Ear tufts sway from this step of the wire on
TUFT_SWAY_FIRST_STEP: Final = 2

# Lenses: at least this half width is a wide lens (a glint, a full iris shift)
WIDE_LENS_HALF_WIDTH: Final = 3
LENS_HALF_HEIGHT: Final = 3.5
LENS_SOCKET_HALF_HEIGHT: Final = 2.5
# Brightness -> the iris distances where the glyph steps down from core, to cyan, to mid cyan
IRIS_THRESHOLDS: Final = {
    3: (1.0, 2.0, 2.4),
    2: (0.5, 1.5, 2.0),
    1: (-1.0, 0.5, 1.6),
    0: (-1.0, -1.0, 0.6),
}
# Openness -> how many rows of the lens the lid covers, and the count that covers it entirely
LID_ROWS: Final = {4: 0, 3: 1, 2: 2, 1: 4, 0: 6}
LID_FULLY_CLOSED_ROWS: Final = 6


class Ellipse(BaseModel):
    """An ellipse in canonical coordinates."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    center_x: float
    center_y: float
    radius_x: float
    radius_y: float


class ViewGeometry(BaseModel):
    """Per view: head and body shift, head and body half widths, face disc shift and half width."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    head_shift: float
    head_radius_x: float
    body_shift: float
    body_radius_x: float
    face_shift: float
    face_radius_x: float


VIEW_GEOMETRY: Final = {
    's': ViewGeometry(
        head_shift=0.0,
        head_radius_x=10.0,
        body_shift=0.0,
        body_radius_x=10.5,
        face_shift=0.0,
        face_radius_x=8.6,
    ),
    'se': ViewGeometry(
        head_shift=1.0,
        head_radius_x=9.6,
        body_shift=0.6,
        body_radius_x=10.2,
        face_shift=3.6,
        face_radius_x=7.2,
    ),
    'e': ViewGeometry(
        head_shift=1.5,
        head_radius_x=9.2,
        body_shift=1.0,
        body_radius_x=9.4,
        face_shift=7.5,
        face_radius_x=5.0,
    ),
    'ne': ViewGeometry(
        head_shift=1.0,
        head_radius_x=9.6,
        body_shift=0.6,
        body_radius_x=10.2,
        face_shift=0.0,
        face_radius_x=0.0,
    ),
    'n': ViewGeometry(
        head_shift=0.0,
        head_radius_x=10.0,
        body_shift=0.0,
        body_radius_x=10.5,
        face_shift=0.0,
        face_radius_x=0.0,
    ),
}


type Direction = Literal['s', 'se', 'e', 'ne', 'n', 'nw', 'w', 'sw']
# Wings folded to the body, or spread (with a flap)
type WingStyle = Literal['folded', 'spread']


class Pose(BaseModel):
    """Everything that varies between frames of the same direction."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    direction: Direction = 's'
    body_offset_y: int = 0  # whole body up (negative) or down: hops, flying lift
    head_offset_x: int = 0  # head tilt sideways, relative to the body
    head_offset_y: int = 0  # head up (negative) or down: breathing, nods
    tuft_wiggle: int = 0  # 0 or 1: the wire ear tufts sway
    left_foot_lift: int = 0  # pixels the screen-left foot is raised
    right_foot_lift: int = 0

    @property
    def view(self) -> str:
        """The view drawn in the canonical frame.

        Returns:
            The view name (``s``, ``se``, ``e``, ``ne`` or ``n``).

        """
        return DIRECTION_VIEWS[self.direction][0]

    @property
    def mirror(self) -> bool:
        """Whether the direction is the canonical view flipped left to right.

        Returns:
            True for the west-facing directions.

        """
        return DIRECTION_VIEWS[self.direction][1]


class Look(BaseModel):
    """The expression of one frame: eyes, rune, halo, brows and beak."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    openness: int = 4  # 4 open ... 0 closed
    brightness: int = 2  # eye brightness, 0 dark ... 3 blazing
    rune_intensity: int = 2  # 0 dim ... 3 blazing
    halo: int = 1  # 0 none, 1 soft, 2 strong
    glance: int = 0  # -1, 0 or 1 shifts the irises sideways
    beak_open: int = 0  # pixels the beak opens
    brows: tuple[int, int] = (0, 0)  # how far each brow is raised (screen-left first)
    slant: int = 1  # brow slant: 1 grumpy, 0 level, -1 worried
    glow_cells: dict[Cell, str] | None = None  # overrides for the rune ring (a chasing trail)


class Geometry(BaseModel):
    """Where the body, head and face discs sit for one pose."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    body_center_x: float
    body_center_y: float
    body_radius_x: float
    body_radius_y: float
    head_center_x: float
    head_center_y: float
    head_radius_x: float
    head_radius_y: float
    face_shift: float
    face_radius_x: float

    @property
    def body_ellipse(self) -> Ellipse:
        """The body's ellipse.

        Returns:
            The ellipse.

        """
        return Ellipse(
            center_x=self.body_center_x,
            center_y=self.body_center_y,
            radius_x=self.body_radius_x,
            radius_y=self.body_radius_y,
        )

    @property
    def head_ellipse(self) -> Ellipse:
        """The head's ellipse.

        Returns:
            The ellipse.

        """
        return Ellipse(
            center_x=self.head_center_x,
            center_y=self.head_center_y,
            radius_x=self.head_radius_x,
            radius_y=self.head_radius_y,
        )


class Panel(BaseModel):
    """A rectangle of cells, edges included."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    left: int
    top: int
    right: int
    bottom: int


class Canvas:
    """Three layers over the frame plus the mirror flag; ``put`` takes canonical coordinates."""

    def __init__(self, *, mirror: bool = False) -> None:
        """Make an empty canvas.

        Args:
            mirror: Whether ``put`` and ``get`` flip x (the west-facing directions).

        """
        self.mirror = mirror
        self.light_x = 1 if mirror else -1  # canonical x direction of the light
        # Each layer is a canvas_bounds.GlyphGrid, None where empty: it makes every bounds check
        self.layers: dict[str, GlyphGrid[str | None]] = {
            name: GlyphGrid[str | None](fill=None, frame=FRAME)
            for name in ('shadow', 'body', 'effects')
        }

    def screen_column(self, column: int) -> int:
        """Return the frame column a canonical column lands on (flipped in a mirrored view).

        Returns:
            The column.

        """
        return SIZE - 1 - column if self.mirror else column

    def cells(self) -> Iterator[Cell]:
        """Yield every canonical cell of the canvas, row by row (the frame, or more while measured).

        The mirror flips the frame's columns onto themselves, so the canonical cells are the
        grid's own.

        Returns:
            The cells.

        """
        return self.layers['body'].cells()

    def columns(self) -> range:
        """Return the canonical columns of the canvas (the frame's, or more while measured).

        Returns:
            The columns.

        """
        return self.layers['body'].columns()

    def put(self, *, x: float, y: float, glyph: str, layer: str = 'body') -> None:
        """Write a glyph at canonical coordinates (truncated to cells; off canvas is dropped)."""
        self.layers[layer].set(x=self.screen_column(int(x)), y=int(y), glyph=glyph)

    def get(self, *, x: float, y: float, layer: str = 'body') -> str | None:
        """Read the glyph at canonical coordinates.

        Returns:
            The glyph, or None when the cell is empty or off the canvas.

        """
        return self.layers[layer].get(x=self.screen_column(int(x)), y=int(y))


def new_canvas(direction: str) -> Canvas:
    """Return an empty canvas mirrored as the direction needs.

    Returns:
        The canvas.

    """
    return Canvas(mirror=DIRECTION_VIEWS[direction][1])


# ---------------------------------------------------------------- primitives


def inside_ellipse(*, x: float, y: float, ellipse: Ellipse) -> bool:
    """Return whether a point lies inside an ellipse.

    Returns:
        True when it does.

    """
    return ((x - ellipse.center_x) / ellipse.radius_x) ** 2 + (
        (y - ellipse.center_y) / ellipse.radius_y
    ) ** 2 <= 1.0


def shade_index(canvas: Canvas, *, x: float, y: float, ellipse: Ellipse) -> int:
    """Return the shade step of a cell on an ellipsoid lit from the upper left.

    The step runs from 0 (darkest) to 3 (lightest), from the surface normal.

    Returns:
        The step on a four glyph ramp.

    """
    normal_x = (x - ellipse.center_x) / ellipse.radius_x
    normal_y = (y - ellipse.center_y) / ellipse.radius_y
    lit = normal_x * canvas.light_x * 0.55 - normal_y * 0.75
    return 3 if lit > LIGHT_HIGHLIGHT else 2 if lit > LIGHT_LIGHT else 1 if lit > LIGHT_BASE else 0


def _glyph_at(glyph: GlyphSource, *, x: int, y: int) -> str:
    """Return the glyph for a cell: the glyph itself, or what the painter says for the cell."""
    if isinstance(glyph, str):
        return glyph
    return glyph(x, y)


def fill_ellipse(
    canvas: Canvas,
    ellipse: Ellipse,
    glyph: GlyphSource,
    *,
    layer: str = 'body',
    clip: Callable[[int, int], bool] | None = None,
) -> None:
    """Fill an ellipse with a glyph, or with what a painter says for each cell."""
    for x, y in canvas.cells():
        if inside_ellipse(x=x, y=y, ellipse=ellipse) and (clip is None or clip(x, y)):
            canvas.put(x=x, y=y, glyph=_glyph_at(glyph, x=x, y=y), layer=layer)


def _crossings(*, x: int, y: int, points: list[Point]) -> int:
    """Return how many polygon edges a ray from the cell crosses (odd means inside)."""
    crossings = 0
    for index, (start_x, start_y) in enumerate(points):
        end_x, end_y = points[(index + 1) % len(points)]
        if (start_y > y) != (end_y > y) and x < start_x + (y - start_y) * (end_x - start_x) / (
            end_y - start_y
        ):
            crossings += 1
    return crossings


def fill_polygon(
    canvas: Canvas, points: list[Point], glyph: GlyphSource, layer: str = 'body'
) -> None:
    """Fill a polygon with a glyph, or with what a painter says for each cell."""
    for x, y in canvas.cells():
        if _crossings(x=x, y=y, points=points) % 2:
            canvas.put(x=x, y=y, glyph=_glyph_at(glyph, x=x, y=y), layer=layer)


def draw_line(canvas: Canvas, *, start: Cell, end: Cell, glyph: str, layer: str = 'body') -> None:
    """Draw a line of one glyph between two cells."""
    steps = max(abs(end[0] - start[0]), abs(end[1] - start[1]), 1)
    for step in range(steps + 1):
        canvas.put(
            x=round(start[0] + (end[0] - start[0]) * step / steps),
            y=round(start[1] + (end[1] - start[1]) * step / steps),
            glyph=glyph,
            layer=layer,
        )


# ---------------------------------------------------------------- geometry


def geometry(pose: Pose) -> Geometry:
    """Return where the body, head and face discs sit for a pose.

    Returns:
        The geometry.

    """
    base = VIEW_GEOMETRY[pose.view]
    return Geometry(
        body_center_x=CENTER_X + base.body_shift,
        body_center_y=19.5 + pose.body_offset_y,
        body_radius_x=base.body_radius_x,
        body_radius_y=9.0,
        head_center_x=CENTER_X + base.head_shift + pose.head_offset_x,
        head_center_y=10.5 + pose.body_offset_y + pose.head_offset_y,
        head_radius_x=base.head_radius_x,
        head_radius_y=7.0,
        face_shift=base.face_shift,
        face_radius_x=base.face_radius_x,
    )


# ---------------------------------------------------------------- parts


def draw_shadow(
    canvas: Canvas,
    *,
    center_x: float = CENTER_X,
    center_y: float = 30.4,
    radius_x: float = 10.0,
    radius_y: float = 1.7,
) -> None:
    """Ground shadow (translucent).  Flyers pass a smaller radius_x and a lower center_y."""
    fill_ellipse(
        canvas,
        Ellipse(center_x=center_x, center_y=center_y, radius_x=radius_x, radius_y=radius_y),
        's',
        layer='shadow',
    )


def _tail_paint(shift: int) -> Callable[[int, int], str]:
    """Return the painter for the copper tail feathers of a body shifted down by ``shift``."""

    def paint(x: int, y: int) -> str:
        return 'q' if (x + y) % 4 == 0 else 'R' if y < 29 + shift else 'r'

    return paint


def draw_tail(canvas: Canvas, pose: Pose) -> None:
    """Copper tail feathers behind the body (every view but south)."""
    shift = pose.body_offset_y
    view = pose.view
    shapes: dict[str, list[Point]] = {
        'se': [(8, 26), (9, 29), (4, 31), (3, 28)],
        'e': [(10, 23), (10, 27), (4, 30), (1, 26)],
        'ne': [(10, 26), (15, 30), (13, 32), (5, 31), (4, 28)],
    }
    if view in shapes:
        fill_polygon(canvas, [(x, y + shift) for x, y in shapes[view]], _tail_paint(shift))
    elif view == 'n':
        for x in range(12, 20):
            wide = TAIL_WIDE_FIRST_COLUMN <= x <= TAIL_WIDE_LAST_COLUMN
            length = 3 if wide else 2
            for step in range(length):
                canvas.put(x=x, y=28 + shift + step, glyph='q' if x % 2 else 'R')
            canvas.put(x=x, y=28 + shift + length - 1, glyph='r')


def draw_body(canvas: Canvas, pose: Pose) -> None:
    """Round torso: violet feathers with a faint scallop, shaded from the upper left."""
    body = geometry(pose).body_ellipse

    def feather(x: int, y: int) -> str:
        index = shade_index(canvas, x=x, y=y, ellipse=body)
        if index in SCALLOPED_SHADES and (x + 2 * (y // 2)) % 4 == 0 and y % 2 == 1:
            index -= 1
        return 'vVuU'[index]

    fill_ellipse(canvas, body, feather)


def draw_chest(canvas: Canvas, pose: Pose) -> None:
    """Parchment chest patch (front views).  The rune plate sits on it."""
    owl_geometry = geometry(pose)
    if pose.view in {'ne', 'n'}:
        return
    offset = {'s': 0.0, 'se': 3.2, 'e': 7.4}[pose.view]
    center_x = owl_geometry.body_center_x + offset
    center_y = owl_geometry.body_center_y + 2.2
    radius_x = {'s': 7.2, 'se': 5.6, 'e': 3.2}[pose.view]
    shading = Ellipse(center_x=center_x, center_y=center_y, radius_x=radius_x + 1, radius_y=7.5)
    inner_body = Ellipse(
        center_x=owl_geometry.body_center_x,
        center_y=owl_geometry.body_center_y,
        radius_x=owl_geometry.body_radius_x - 0.8,
        radius_y=owl_geometry.body_radius_y - 0.8,
    )

    def parchment(x: int, y: int) -> str:
        return 'pPhH'[shade_index(canvas, x=x, y=y, ellipse=shading)]

    def within_body(x: int, y: int) -> bool:
        return inside_ellipse(x=x, y=y, ellipse=inner_body)

    fill_ellipse(
        canvas,
        Ellipse(center_x=center_x, center_y=center_y, radius_x=radius_x, radius_y=6.8),
        parchment,
        clip=within_body,
    )


def rune_projection(pose: Pose) -> tuple[float, float, float]:
    """Return where the chest rune sits and how squashed it looks from this view.

    Returns:
        The center x, the center y and the horizontal squash (1.0 facing the viewer).

    """
    owl_geometry = geometry(pose)
    squash = {'s': 1.0, 'se': 0.72, 'e': 0.28}[pose.view]
    offset = {'s': 0.0, 'se': 3.2, 'e': 7.6}[pose.view]
    return owl_geometry.body_center_x + offset, owl_geometry.body_center_y + 2.3, squash


def rune_ring_positions(pose: Pose, *, canvas: Canvas) -> list[Cell]:
    """Return the ring cells in clockwise order from the top (for chasing-light animations).

    Returns:
        The cells.

    """
    center_x, center_y, squash = rune_projection(pose)
    cells: list[tuple[float, int, int]] = []
    for x, y in canvas.cells():
        distance = math.hypot((x - center_x) / squash, y - center_y)
        if RUNE_RING_INNER_RADIUS < distance <= RUNE_RING_OUTER_RADIUS:
            cells.append((math.atan2(x - center_x, -(y - center_y)) % (2 * math.pi), x, y))
    return [(x, y) for _, x, y in sorted(cells)]


def _rune_glyph(*, distance: float, squash: float, intensity: int) -> str:
    """Return the glyph of a rune plate cell at a distance from its center."""
    ring_glyph = 'deccc'[intensity]
    core_glyph = 'deCCC'[intensity]
    glyph = 'D'
    if RUNE_RING_INNER_RADIUS < distance <= RUNE_RING_OUTER_RADIUS:
        glyph = ring_glyph
    elif distance <= RUNE_CORE_RADIUS:
        glyph = core_glyph
    elif distance <= RUNE_RING_INNER_RADIUS and intensity >= STRONG_LEVEL:
        glyph = 'd' if squash > RUNE_FRONT_SQUASH else 'D'
    elif RUNE_RING_OUTER_RADIUS < distance <= RUNE_PLATE_RADIUS and intensity == BLAZING_LEVEL:
        glyph = 'd'
    return glyph


def draw_rune(
    canvas: Canvas,
    pose: Pose,
    *,
    intensity: int = 2,
    glow_cells: dict[Cell, str] | None = None,
) -> None:
    """Draw the chest rune: dark plate, cyan ring and core.  intensity 0 (dim) to 3 (blazing).

    glow_cells: optional {(x, y): glyph} overriding ring cells (a chasing trail).
    """
    if pose.view in {'ne', 'n'}:
        return
    center_x, center_y, squash = rune_projection(pose)
    for x, y in canvas.cells():
        distance = math.hypot((x - center_x) / squash, y - center_y)
        if distance <= RUNE_PLATE_RADIUS:
            glyph = _rune_glyph(distance=distance, squash=squash, intensity=intensity)
            canvas.put(x=x, y=y, glyph=(glow_cells or {}).get((x, y), glyph))
    if pose.view == 's' and intensity >= 1:  # four rune ticks in the plate margin
        for tick_x, tick_y in ((center_x - 0.5, center_y - 4), (center_x + 0.5, center_y - 4)):
            canvas.put(x=math.floor(tick_x), y=tick_y, glyph='d')


def spine_position(pose: Pose) -> int:
    """Return the column of the book's spine in the rear views.

    Returns:
        The column.

    """
    return math.floor(geometry(pose).body_center_x - (3 if pose.view == 'ne' else 0))


def draw_back_gem(canvas: Canvas, pose: Pose, *, intensity: int = 2) -> None:
    """North-facing views: a small cyan gem set in the book's spine so the cyan still shows."""
    if pose.view not in {'ne', 'n'}:
        return
    spine_x = spine_position(pose)
    y = int(geometry(pose).body_center_y - 1)
    canvas.put(x=spine_x, y=y, glyph='C' if intensity >= STRONG_LEVEL else 'e')
    canvas.put(x=spine_x, y=y - 1, glyph='c' if intensity >= 1 else 'd')
    canvas.put(x=spine_x, y=y + 1, glyph='c' if intensity >= 1 else 'd')
    for offset_x in (-1, 1):
        canvas.put(x=spine_x + offset_x, y=y, glyph='Y')


def draw_cover_panel(
    canvas: Canvas, panel: Panel, *, caps: tuple[Cell, ...] = (), etch: bool = True
) -> None:
    """A book cover seen flat: copper binding border, violet leather, brass corner caps."""
    left, top, right, bottom = panel.left, panel.top, panel.right, panel.bottom
    leather = Ellipse(
        center_x=(left + right) / 2,
        center_y=(top + bottom) / 2,
        radius_x=(right - left) / 2,
        radius_y=(bottom - top) / 2,
    )

    def paint(x: int, y: int) -> str:
        if x in {left, right} or y in {top, bottom}:
            return 'q' if (x + y) % 4 else 'Q'
        return 'vVuU'[shade_index(canvas, x=x, y=y, ellipse=leather)]

    for y in range(top, bottom + 1):
        for x in range(left, right + 1):
            if (
                x in {left, right}
                and y in {top, bottom}
                and right - left > COVER_ROUNDED_MINIMUM_SPAN
            ):
                continue  # rounded corners
            canvas.put(x=x, y=y, glyph=paint(x, y))
    if (
        etch
        and right - left >= COVER_ETCHED_MINIMUM_SPAN
        and bottom - top >= COVER_ETCHED_MINIMUM_SPAN
    ):  # circuit-etched cover: a trace with pads
        draw_line(canvas, start=(left + 2, top + 2), end=(right - 2, top + 2), glyph='U')
        draw_line(canvas, start=(right - 2, top + 2), end=(right - 2, bottom - 2), glyph='U')
        canvas.put(x=left + 2, y=top + 2, glyph='k')
    for corner_x, corner_y in caps:
        canvas.put(x=corner_x, y=corner_y, glyph='Y')
        canvas.put(x=corner_x + (1 if corner_x == left else -1), y=corner_y, glyph='y')
        canvas.put(x=corner_x, y=corner_y + (1 if corner_y == top else -1), glyph='y')


def _draw_spine(canvas: Canvas, *, spine_x: int, top: int, bottom: int, width: int = 1) -> None:
    """Draw the book's spine: copper with brass bands."""
    for y in range(top, bottom + 1):
        for x in range(spine_x, spine_x + width):
            canvas.put(x=x, y=y, glyph='R' if y % 3 else 'Q')
    for band in range(top + 2, bottom, 4):
        for x in range(spine_x, spine_x + width):
            canvas.put(x=x, y=band, glyph='Y')


def _draw_front_folded_wing(
    canvas: Canvas, *, owl_geometry: Geometry, side: int, top: int, bottom: int
) -> None:
    """Draw one side cover of the folded wings seen from the front (side -1 left, 1 right)."""
    body = owl_geometry.body_ellipse
    outer = round(CENTER_X + side * 10.4 + (-0.5 if side < 0 else 0.5))
    outer_x = 5 if side < 0 else 26
    inner_x = 9 if side < 0 else 22
    cover = Ellipse(center_x=outer, center_y=owl_geometry.body_center_y, radius_x=6, radius_y=9)
    for y in range(top + 1, bottom):
        for x in range(min(outer_x, inner_x), max(outer_x, inner_x) + 1):
            if not inside_ellipse(x=x, y=y, ellipse=body):
                continue
            outermost = not inside_ellipse(x=x + side, y=y, ellipse=body)
            if x == inner_x:
                glyph = 'h' if top + 2 <= y <= bottom - 2 else 'V'
            elif outermost:
                glyph = 'q'
            else:
                glyph = 'vVuU'[shade_index(canvas, x=x, y=y, ellipse=cover)]
            canvas.put(x=x, y=y, glyph=glyph)
    cap_x = 7 if side < 0 else 24
    canvas.put(x=cap_x, y=bottom - 1, glyph='Y')
    canvas.put(x=cap_x - side, y=bottom - 1, glyph='y')


def draw_wings_folded(canvas: Canvas, pose: Pose) -> None:
    """Wings folded like closed book covers.

    Front views show side covers; rear views show a book back.
    """
    owl_geometry = geometry(pose)
    top = int(owl_geometry.body_center_y - 5)
    bottom = int(owl_geometry.body_center_y + 7)
    view = pose.view
    if view == 's':
        for side in (-1, 1):
            _draw_front_folded_wing(
                canvas, owl_geometry=owl_geometry, side=side, top=top, bottom=bottom
            )
    elif view == 'se':
        draw_cover_panel(
            canvas, Panel(left=4, top=top + 1, right=11, bottom=bottom), caps=((4, bottom),)
        )
        for y in range(
            top + 2, bottom - 1
        ):  # the far wing: a sliver of cover and page edge at the right
            canvas.put(x=25, y=y, glyph='h')
            canvas.put(x=26, y=y, glyph='q')
    elif view == 'e':
        draw_cover_panel(
            canvas,
            Panel(left=6, top=top + 1, right=18, bottom=bottom),
            caps=((6, bottom), (18, bottom)),
        )
    else:
        _draw_rear_folded_wings(canvas, pose=pose, top=top, bottom=bottom)


def _draw_rear_folded_wings(canvas: Canvas, *, pose: Pose, top: int, bottom: int) -> None:
    """Draw the book back seen from behind: two covers around a spine (views ne and n)."""
    spine_x = spine_position(pose)
    draw_cover_panel(
        canvas, Panel(left=5, top=top + 1, right=spine_x - 1, bottom=bottom), caps=((5, bottom),)
    )
    if pose.view == 'ne':
        draw_cover_panel(
            canvas,
            Panel(left=spine_x + 1, top=top + 1, right=25, bottom=bottom),
            caps=((25, bottom),),
        )
        _draw_spine(canvas, spine_x=spine_x, top=top + 1, bottom=bottom)
    else:
        draw_cover_panel(
            canvas,
            Panel(left=spine_x + 2, top=top + 1, right=26, bottom=bottom),
            caps=((26, bottom),),
        )
        _draw_spine(canvas, spine_x=spine_x, top=top + 1, bottom=bottom, width=2)


class SpreadWing(BaseModel):
    """One open wing: its root and tip columns, the shoulder it springs from and its flap."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    root_x: int
    tip_x: int
    near: bool  # the near wing's tip is two rows higher than the far wing's
    shoulder_y: float
    flap: float
    show_pages: bool  # front views show circuit-etched pages, rear views the covers


def _page_glyph(*, depth: int, step: int, fraction: float, last_row: bool) -> str:
    """Return the glyph of a cell of an open wing's circuit-etched page."""
    glyph = 'H' if fraction < WING_BRIGHT_PAGE_FRACTION else 'h'
    traced = depth % 3 == 0 and WING_TRACE_START_FRACTION < fraction < WING_TRACE_END_FRACTION
    if traced:
        glyph = 'R'  # etched trace
    if traced and step % 4 == 1:
        glyph = 'c'  # pad node
    if last_row:
        glyph = 'P'
    return glyph


def _spread_wing_glyph(
    *, wing: SpreadWing, depth: int, step: int, fraction: float, last_row: bool
) -> str:
    """Return the glyph of a cell of an open wing, ``depth`` rows below its leading edge."""
    if depth == 0:
        return 'Q'
    if depth == 1:
        return 'q'
    if wing.show_pages:
        if depth == WING_PAGE_DEPTH:
            return 'V'
        return _page_glyph(depth=depth, step=step, fraction=fraction, last_row=last_row)
    if depth % WING_BACK_BAND_PERIOD == WING_BACK_BAND_ROW:
        return 'u'
    return 'vVuU'[max(0, min(3, 2 - depth // 3 + (1 if fraction > WING_MIDDLE_FRACTION else 0)))]


def _draw_spread_wing(canvas: Canvas, *, wing: SpreadWing) -> None:
    """Draw one open wing, column by column from its root to its tip."""
    direction = 1 if wing.tip_x > wing.root_x else -1
    tip_y = wing.shoulder_y - 9 * wing.flap - (0 if wing.near else 2)
    span = abs(wing.tip_x - wing.root_x)
    for step in range(span + 1):
        x = wing.root_x + direction * step
        fraction = step / max(span, 1)
        top = round((wing.shoulder_y - 2) * (1 - fraction) + tip_y * fraction)
        bottom = round((wing.shoulder_y + 7) * (1 - fraction) + (tip_y + 6) * fraction) + (
            1 if step % 3 == 0 else 0
        )
        for y in range(top, bottom + 1):
            glyph = _spread_wing_glyph(
                wing=wing, depth=y - top, step=step, fraction=fraction, last_row=y == bottom
            )
            canvas.put(x=x, y=y, glyph=glyph)


def draw_wings_spread(canvas: Canvas, pose: Pose, *, flap: float = 0.0) -> None:
    """Wings open like a book.  flap: +1 tips up, 0 level, -1 tips down.

    Front views show the circuit-etched pages (cyan nodes); rear views show the covers.  Draw after
    the body and before the head.
    """
    shoulder_y = geometry(pose).body_center_y - 3
    show_pages = pose.view in {'s', 'se', 'e'}
    view = pose.view
    if view in {'s', 'n'}:
        columns = ((8, 0, True), (23, 31, True))
    elif view in {'se', 'ne'}:
        columns = ((12, 0, True), (21, 29, False))
    else:
        columns = ((14, 0, True), (17, 26, False))
    for root_x, tip_x, near in columns:
        wing = SpreadWing(
            root_x=root_x,
            tip_x=tip_x,
            near=near,
            shoulder_y=shoulder_y,
            flap=flap,
            show_pages=show_pages,
        )
        _draw_spread_wing(canvas, wing=wing)


def draw_feet(canvas: Canvas, pose: Pose) -> None:
    """Two feet (south: side by side; profile: one behind the other).  Hidden in back views."""
    if pose.view == 'n':
        return
    base_y = 29
    spec = {
        's': ((9, 'left'), (19, 'right')),
        'se': ((9, 'left'), (18, 'right')),
        'e': ((11, 'left'), (17, 'right')),
        'ne': ((10, 'left'), (17, 'right')),
    }[pose.view]
    for x, side in spec:
        lift = pose.left_foot_lift if side == 'left' else pose.right_foot_lift
        y = base_y - lift
        for offset_x in range(4):
            canvas.put(x=x + offset_x, y=y, glyph='b')
        canvas.put(x=x, y=y + 1, glyph='B')
        canvas.put(x=x + 2, y=y + 1, glyph='B')
        canvas.put(x=x + 3, y=y + 1, glyph='B')
        if lift:
            canvas.put(x=x + 1, y=y + 1, glyph='B')


def _draw_head_contact_shadow(canvas: Canvas, head: Ellipse) -> None:
    """Darken the body where the head overhangs it."""
    overhang = Ellipse(
        center_x=head.center_x,
        center_y=head.center_y + 0.6,
        radius_x=head.radius_x + 0.6,
        radius_y=head.radius_y + 1.4,
    )
    for x, y in canvas.cells():
        if (
            not inside_ellipse(x=x, y=y, ellipse=head)
            and inside_ellipse(x=x, y=y, ellipse=overhang)
            and y > head.center_y
            and canvas.get(x=x, y=y) is not None
        ):
            canvas.put(x=x, y=y, glyph='v')


def draw_head(canvas: Canvas, pose: Pose, *, face: bool = True) -> None:
    """Head: violet, merged into the body with a contact shadow.

    Front views show a parchment face disc.
    """
    owl_geometry = geometry(pose)
    head = owl_geometry.head_ellipse
    _draw_head_contact_shadow(canvas, head)

    def head_feather(x: int, y: int) -> str:
        index = shade_index(canvas, x=x, y=y, ellipse=head)
        if (
            not owl_geometry.face_radius_x
            and index in SCALLOPED_SHADES
            and (x + 2 * (y // 2)) % 4 == NAPE_SCALLOP_PHASE
            and y % 2 == 0
        ):
            index -= 1  # nape feather scallops (rear views)
        return 'vVuU'[index]

    fill_ellipse(canvas, head, head_feather)
    if face and owl_geometry.face_radius_x > 0:
        face_disc = Ellipse(
            center_x=CENTER_X + owl_geometry.face_shift + pose.head_offset_x,
            center_y=head.center_y + 1.6,
            radius_x=owl_geometry.face_radius_x,
            radius_y=5.6,
        )
        inner_head = Ellipse(
            center_x=head.center_x,
            center_y=head.center_y,
            radius_x=head.radius_x - 1.1,
            radius_y=head.radius_y - 0.9,
        )

        def face_glyph(x: int, y: int) -> str:
            return 'pPhh'[min(3, shade_index(canvas, x=x, y=y, ellipse=face_disc) + 1)]

        def within_head(x: int, y: int) -> bool:
            return inside_ellipse(x=x, y=y, ellipse=inner_head)

        fill_ellipse(canvas, face_disc, face_glyph, clip=within_head)


def _draw_ear_tuft(canvas: Canvas, *, head: Ellipse, side: int, spread: float, sway: int) -> None:
    """Draw one wire tuft curling up and out of the head (side -1 left, 1 right)."""
    base_x = head.center_x + side * spread + (0.5 if side > 0 else -0.5)
    for step in range(4):
        x = base_x + side * (step * 0.9) + (sway if step >= TUFT_SWAY_FIRST_STEP else 0)
        y = head.center_y - 5.5 - step
        canvas.put(x=round(x), y=round(y), glyph='Q' if step % 2 else 'q')
        canvas.put(x=round(x) - side, y=round(y), glyph='R')
    tip_x = base_x + side * 3.6 + sway
    tip_y = max(round(head.center_y - 5.5 - 4), 0)
    canvas.put(x=round(tip_x), y=tip_y, glyph='k', layer='effects')
    canvas.put(x=round(tip_x), y=tip_y + 1, glyph='k', layer='effects')


def draw_ear_tufts(canvas: Canvas, pose: Pose) -> None:
    """Wire tufts: two-pixel copper wires curling up and out, tipped with a violet spark."""
    head = geometry(pose).head_ellipse
    sides = {'e': (-1, 0)}.get(pose.view, (-1, 1))
    spread = {'s': 6, 'n': 6, 'se': 5.5, 'ne': 5.5, 'e': 3}[pose.view]
    for listed_side in sides:
        profile_far_tuft = pose.view == 'e' and listed_side == 0
        side = 1 if profile_far_tuft else listed_side
        spread_here = 0.5 if profile_far_tuft else spread
        sway = pose.tuft_wiggle if side > 0 else -pose.tuft_wiggle
        _draw_ear_tuft(canvas, head=head, side=side, spread=spread_here, sway=sway)


def lens_layout(pose: Pose) -> list[Lens]:
    """Return the spectacle lenses as (center_x, center_y, half_width) in canonical coordinates.

    Returns:
        The lenses, screen-left first; none when they are hidden.

    """
    center_y = geometry(pose).head_center_y + 1.5
    offset_x = pose.head_offset_x
    lenses: dict[str, list[Lens]] = {
        's': [(11 + offset_x, center_y, 3.5), (20 + offset_x, center_y, 3.5)],
        'se': [(13 + offset_x, center_y, 3.5), (22.5 + offset_x, center_y, 2.1)],
        'e': [(21 + offset_x, center_y, 3.5)],
        'ne': [(25.2 + offset_x, center_y, 1.2)],
        'n': [],
    }
    return lenses[pose.view]


def _iris_glyph(*, distance: float, brightness: int) -> str:
    """Return the glyph of an eye cell at a distance from the iris center."""
    core, cyan, mid = IRIS_THRESHOLDS[brightness]
    if distance <= core:
        return 'C'
    if distance <= cyan:
        return 'c'
    if distance <= mid:
        return 'e'
    return 'd' if brightness else 'D'


def _draw_iris(
    canvas: Canvas, *, lens: Lens, socket: Ellipse, brightness: int, glance: int
) -> None:
    """Draw the glowing iris inside a lens socket."""
    center_x, center_y, half_width = lens
    iris_x = center_x + glance * (0.5 if half_width < WIDE_LENS_HALF_WIDTH else 1)
    for x, y in canvas.cells():
        if inside_ellipse(x=x, y=y, ellipse=socket):
            distance = math.hypot(
                (x - iris_x) * (LENS_SOCKET_HALF_HEIGHT / socket.radius_x), y - center_y
            )
            glyph = _iris_glyph(distance=distance, brightness=brightness)
            if (
                x == int(iris_x) - 1
                and y == int(center_y) - 1
                and brightness >= STRONG_LEVEL
                and half_width >= WIDE_LENS_HALF_WIDTH
            ):
                glyph = 'C'  # specular glint
            canvas.put(x=x, y=y, glyph=glyph)


def _draw_lids(canvas: Canvas, *, lens: Lens, socket: Ellipse, openness: int) -> None:
    """Draw the lids: rows coming down from the top of the socket."""
    center_y = lens[1]
    closed_rows = LID_ROWS[openness]
    top = math.floor(center_y - 2.5)
    for row in range(closed_rows):
        for x in canvas.columns():
            if inside_ellipse(x=x, y=top + row, ellipse=socket):
                lid_edge = row < closed_rows - 1 or closed_rows >= LID_FULLY_CLOSED_ROWS
                canvas.put(x=x, y=top + row, glyph='V' if lid_edge else 'v')


def draw_lens(
    canvas: Canvas, lens: Lens, *, openness: int = 4, brightness: int = 2, glance: int = 0
) -> None:
    """One brass-rimmed lens with a glowing cyan eye.

    openness: 4 open ... 0 closed (lid rows come down from the top).
    brightness: 0 dark ... 3 blazing.
    glance: -1/0/1 shifts the iris sideways.
    """
    center_x, center_y, half_width = lens
    rim = Ellipse(
        center_x=center_x, center_y=center_y, radius_x=half_width, radius_y=LENS_HALF_HEIGHT
    )
    socket = Ellipse(
        center_x=center_x,
        center_y=center_y,
        radius_x=max(half_width - 1.0, 0.6),
        radius_y=LENS_SOCKET_HALF_HEIGHT,
    )

    def ring(x: int, y: int) -> str:
        return 'Y' if shade_index(canvas, x=x, y=y, ellipse=rim) >= STRONG_LEVEL else 'y'

    fill_ellipse(canvas, rim, ring)
    fill_ellipse(canvas, socket, 'D')
    _draw_iris(canvas, lens=lens, socket=socket, brightness=brightness, glance=glance)
    _draw_lids(canvas, lens=lens, socket=socket, openness=openness)
    if openness == 0:  # closed: a soft cyan line where the lids meet
        for x in canvas.columns():
            if inside_ellipse(x=x, y=center_y + 0.5, ellipse=socket):
                canvas.put(x=x, y=int(center_y), glyph='d' if brightness < STRONG_LEVEL else 'e')


def draw_eyes(
    canvas: Canvas, pose: Pose, *, openness: int = 4, brightness: int = 2, glance: int = 0
) -> None:
    """Spectacles plus eyes for the current view: bridge, temple arms and lenses."""
    layout = lens_layout(pose)
    center_y = geometry(pose).head_center_y + 1.5
    if pose.view == 'n':  # temple-arm ends behind the head
        for side in (-1, 1):
            canvas.put(
                x=int(CENTER_X + side * 9.4 + (0.5 if side > 0 else -0.5)),
                y=int(center_y - 0.5),
                glyph='y',
            )
        return
    if pose.view in {'s', 'se'}:  # bridge
        first_x, _, first_half = layout[0]
        second_x, _, second_half = layout[1]
        for x in range(int(first_x + first_half) + 1, int(second_x - second_half) + 1):
            canvas.put(x=x, y=int(center_y) - 1, glyph='Y')
    if pose.view in {'e', 'ne'}:  # temple arm running back toward the ear tuft
        lens_x, _, lens_half = layout[0]
        for x in range(
            int(lens_x - lens_half) - (5 if pose.view == 'e' else 6), int(lens_x - lens_half) + 1
        ):
            canvas.put(x=x, y=int(center_y) - 2, glyph='y')
    for lens in layout:
        draw_lens(canvas, lens, openness=openness, brightness=brightness, glance=glance)


def draw_brows(
    canvas: Canvas, pose: Pose, *, left_raise: int = 0, right_raise: int = 0, slant: int = 1
) -> None:
    """Bushy copper brows slanting down toward the beak (the scholarly grump).

    raise lifts a brow (screen-left lens first); slant 1 grumpy, 0 level, -1 worried.
    """
    if pose.view in {'n', 'ne'}:
        return
    layout = lens_layout(pose)
    for index, (lens_x, lens_y, half_width) in enumerate(layout):
        outer = -1 if (index == 0 and len(layout) > 1) or len(layout) == 1 else 1
        raise_by = left_raise if index == 0 else right_raise
        out_x = lens_x + outer * (half_width + 0.5)
        in_x = lens_x - outer * (half_width - 1)
        out_y = int(lens_y) - 5 - raise_by
        draw_line(canvas, start=(round(out_x), out_y), end=(round(in_x), out_y + slant), glyph='r')
        draw_line(
            canvas, start=(round(out_x), out_y + 1), end=(round(in_x), out_y + 1 + slant), glyph='R'
        )
        canvas.put(x=round(out_x), y=out_y - 1, glyph='R')  # the bushy outer tuft of the brow


def _beak_cells(*, view: str, head_offset_x: int, center_y: int) -> tuple[list[Cell], list[Cell]]:
    """Return the beak's cells and its tip cells for a view that shows it."""
    if view == 's':
        x = 15 + head_offset_x
        cells = [
            (x, center_y + 1),
            (x + 1, center_y + 1),
            (x, center_y + 2),
            (x + 1, center_y + 2),
            (x, center_y + 3),
            (x + 1, center_y + 3),
        ]
        tip_y = center_y + 4
        return cells, [(x, tip_y), (x + 1, tip_y)]
    if view == 'se':
        x = 18 + head_offset_x
        cells = [
            (x, center_y + 1),
            (x + 1, center_y + 1),
            (x, center_y + 2),
            (x + 1, center_y + 2),
            (x + 1, center_y + 3),
        ]
        return cells, [(x + 1, center_y + 4)]
    x = 25 + head_offset_x
    cells = [
        (x, center_y + 1),
        (x + 1, center_y + 1),
        (x + 2, center_y + 1),
        (x, center_y + 2),
        (x + 1, center_y + 2),
    ]
    return cells, [(x + 2, center_y + 2), (x + 2, center_y + 3)]


def draw_beak(canvas: Canvas, pose: Pose, *, open_pixels: int = 0) -> None:
    """Small hooked beak between and below the lenses.

    open_pixels > 0 opens it (talking, gasping).
    """
    view = pose.view
    if view in {'n', 'ne'}:
        return
    center_y = int(geometry(pose).head_center_y + 1.5)
    cells, tip = _beak_cells(view=view, head_offset_x=pose.head_offset_x, center_y=center_y)
    for index, (cell_x, cell_y) in enumerate(cells):
        canvas.put(x=cell_x, y=cell_y, glyph='Q' if index == 0 else 'b')
    for tip_x, tip_y in tip:
        canvas.put(x=tip_x, y=tip_y + open_pixels, glyph='B')
    if open_pixels:
        for tip_x, tip_y in tip:
            for fill in range(1, open_pixels + 1):
                canvas.put(x=tip_x, y=tip_y + fill - 1, glyph='D')


# ---------------------------------------------------------------- composition


def _within_diamond(cells: set[Cell], *, x: int, y: int, distance: int) -> bool:
    """Return whether any flagged cell lies within ``distance`` steps (not diagonals) of a cell."""
    return any(
        (x + offset_x, y + offset_y) in cells
        for offset_x in range(-distance, distance + 1)
        for offset_y in range(-distance, distance + 1)
        if abs(offset_x) + abs(offset_y) <= distance
    )


def _halo_rings(*, halo: int) -> Iterator[tuple[int, str]]:
    """Yield the halo's rings as (distance from the outline, glyph), innermost first."""
    strong = halo >= STRONG_LEVEL
    yield 1, 'a' if strong else 'A'
    if strong:
        yield 2, 'A'


def _add_outline(grid: GlyphGrid[str | None], *, body: GlyphGrid[str | None]) -> set[Cell]:
    """Copy the body into the grid and ring it with the outline glyph.

    Returns:
        The cells of the grid that are outline.
    """
    solid = {(x, y) for x, y in body.cells() if body.get(x=x, y=y) is not None}
    for x, y in grid.cells():
        if (x, y) in solid:
            grid.set(x=x, y=y, glyph=body.get(x=x, y=y))
        elif _within_diamond(solid, x=x, y=y, distance=1):
            grid.set(x=x, y=y, glyph=OUTLINE)
    return {(x, y) for x, y in grid.cells() if grid.get(x=x, y=y) == OUTLINE}


def _add_halo(grid: GlyphGrid[str | None], *, outline: set[Cell], halo: int) -> None:
    """Glow around the outline, over empty cells and the ground shadow."""
    for x, y in grid.cells():
        if grid.get(x=x, y=y) not in {None, 's'}:
            continue
        for distance, glyph in _halo_rings(halo=halo):
            if _within_diamond(outline, x=x, y=y, distance=distance):
                grid.set(x=x, y=y, glyph=glyph)
                break


def finish(canvas: Canvas, *, halo: int = 1) -> list[str]:
    """Compose layers, add the outline and halo, and return the frame as strings of glyphs.

    Returns:
        The frame's rows of glyphs.

    """
    grid = GlyphGrid[str | None](fill=None, frame=FRAME)
    grid.copy_from(other=canvas.layers['shadow'])
    outline = _add_outline(grid, body=canvas.layers['body'])
    if halo:
        _add_halo(grid, outline=outline, halo=halo)
    effects = canvas.layers['effects']
    for x, y in effects.cells():
        glyph = effects.get(x=x, y=y)
        if glyph is not None:
            grid.set(x=x, y=y, glyph=glyph)
    return grid.rows(empty=KEY)


def draw_owl(
    pose: Pose,
    *,
    look: Look,
    wings: WingStyle = 'folded',
    flap: float = 0.0,
    shadow: bool = True,
) -> list[str]:
    """Draw the whole owl for one pose, in the standard layer order.

    Returns:
        The frame's rows of glyphs.

    """
    canvas = new_canvas(pose.direction)
    if shadow:
        draw_shadow(canvas)
    draw_tail(canvas, pose)
    draw_body(canvas, pose)
    draw_chest(canvas, pose)
    draw_rune(canvas, pose, intensity=look.rune_intensity, glow_cells=look.glow_cells)
    draw_back_gem(canvas, pose, intensity=look.rune_intensity)
    draw_feet(canvas, pose)
    if wings == 'folded':
        draw_wings_folded(canvas, pose)
    else:
        draw_wings_spread(canvas, pose, flap=flap)
    draw_head(canvas, pose)
    draw_eyes(canvas, pose, openness=look.openness, brightness=look.brightness, glance=look.glance)
    draw_brows(canvas, pose, left_raise=look.brows[0], right_raise=look.brows[1])
    draw_beak(canvas, pose, open_pixels=look.beak_open)
    draw_ear_tufts(canvas, pose)
    return finish(canvas, halo=look.halo)
