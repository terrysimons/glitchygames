"""Where an owl's canvas ends: the bounds every owl's canvas keeps, and its recorder.

Every owl keeps its frame's glyphs in a ``GlyphGrid``, and every read or write of a pixel goes
through it: ``get(x=..., y=...)`` gives the fill (the transparency key) outside the canvas, and
``set(x=..., y=..., glyph=...)`` throws a paint outside away, recording it while a measurement
runs. ``cells()`` walks the canvas row by row and ``rows()`` gives it as strings. Coordinates are
the drawing code's own, its figure in the square from 0 to 31 (``owl_sprite.FIGURE_SIZE``).
Normally the canvas is the owl's frame (``owl_sprite.OwlFrame``, which holds that square at its
center: Wyrd's 50x48 frame runs from -9 to 40 across and -8 to 39 down), and nothing is recorded.

The triage tool (``python -m mascot_demo_art.triage clip``) turns the recorder on for
one build with ``measure_canvas()``: each dropped paint is kept with the drawing module and
function that drew it. ``measure_canvas(margin=N)`` also grows the canvas by N pixels past the
frame on every side (coordinates stay as they are), so the paints the frame would drop are drawn
instead and the union of everything a generator draws can be measured: how big the frame must be.
That holds for a paint the drawing code makes; a fill or scan must also loop over the grid's
bounds (``cells()``, ``low_x``, ``high_x``, ``low_y`` and ``high_y``), not the frame's size, or
it stops at the frame and its overflow stays unseen. Every owl's fills and scans do (but two
regions drawn to the figure's square by design: Kelvin's breath fog, which fades out at its
edge, and Tempest's clear outer ring), and a test keeps a fill past the edge drawn into the
margin (``tests/test_mascot_demo_art_sheet_and_triage.py``).

A coordinate the drawing code clamps before painting would be beyond any check here. Eight owls
(Ohm, Qubit, Kelvin, Cinder, Puca, Strix, Farad and Wyrd) clamped some to the canvas's bounds, so
a bigger canvas changed their art; the owner chose the grown look (2026-11-24), and each clamp
now reads the fixed bounds ``GROWN_LOOK_LOW`` and ``GROWN_LOOK_HIGH`` instead of the canvas's, so
neither a bigger frame nor a measurement's margin changes what they draw.

The recorder counts the grids made while it runs, so the tool can tell an owl whose canvas
bypasses this module (unmeasured) from a clean one.
"""

from __future__ import annotations

import inspect
from contextlib import contextmanager
from contextvars import ContextVar
from typing import TYPE_CHECKING, Final

from pydantic import BaseModel, ConfigDict

from mascot_demo_art.owl_sprite import FIGURE_SIZE, OwlFrame

if TYPE_CHECKING:
    from collections.abc import Generator, Iterator
    from types import FrameType

# The package every owl's drawing code is in, and this module's own name (skipped when looking
# for who drew a paint)
OWLS_PACKAGE: Final = 'mascot_demo_art.owls'
# What a paint is attributed to when no drawing module is on the stack
UNATTRIBUTED: Final = '(no drawing module)'

# The bounds the eight clamping owls' clamps read, on both axes (the owner, 2026-11-24): the canvas
# the triage tool grows at margin 16 around the figure, on which their grown look was approved.
# Fixed, never the canvas's bounds, so a bigger frame or a measurement only adds room
GROWN_LOOK_MARGIN: Final = 16
GROWN_LOOK_LOW: Final = -GROWN_LOOK_MARGIN
GROWN_LOOK_HIGH: Final = FIGURE_SIZE + GROWN_LOOK_MARGIN

type Cell = tuple[int, int]
# (first column, past-the-last column, first row, past-the-last row)
type Bounds = tuple[int, int, int, int]


class DroppedPaint(BaseModel):
    """One paint a canvas threw away, and who drew it.

    Attributes:
        x: Its column, in the drawing code's coordinates (the figure is 0..31).
        y: Its row, in the drawing code's coordinates.
        drawn_by: ``<module>:<function>``: the drawing module's function on the stack (the one
            ``DrawingModule.animations`` names, or a helper it called in that module).
        painter: ``<module>:<function>``: the innermost owl function that painted it (the shape
            drawn, such as ``owl:draw_wing``).

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    x: int
    y: int
    drawn_by: str
    painter: str


class CanvasMeasurement:
    """What one measured build recorded: its canvases and every paint they dropped."""

    def __init__(self, *, margin: int, drawing_modules: frozenset[str]) -> None:
        """Start an empty measurement.

        Args:
            margin: How many pixels the canvas grows past the frame on every side.
            drawing_modules: The modules whose functions a dropped paint is attributed to (the
                owl's drawing modules, by their qualified names).

        """
        self.margin = margin
        self.drawing_modules = drawing_modules
        self.canvases_made = 0
        # The coordinates of each canvas's first pixel column and row (the frame's less the
        # margin, or for a grid of larger cells the first whole cell's pixel: ``-2`` for Byte's
        # 32x32 frame at margin 3)
        self.canvas_origins: set[Cell] = set()
        self.dropped: list[DroppedPaint] = []

    def record(self, *, x: int, y: int, caller: FrameType | None) -> None:
        """Keep one dropped paint, attributed by walking the stack up from ``caller``."""
        drawn_by = UNATTRIBUTED
        painter = UNATTRIBUTED
        frame = caller
        while frame is not None:
            module = str(frame.f_globals.get('__name__', ''))
            # A canvas method (paint, line, bitmap, or one an owl adds) is the brush, neither the
            # shape nor the drawing function, even when its canvas is defined in a drawing module
            # (idle.py, emotes_a.py): step past it before naming either
            if module.startswith(OWLS_PACKAGE) and _is_canvas_method(frame=frame):
                frame = frame.f_back
                continue
            where = f'{module.rsplit(".", 1)[-1]}:{frame.f_code.co_name}'
            if painter == UNATTRIBUTED and module.startswith(OWLS_PACKAGE):
                painter = where
            if module in self.drawing_modules:
                drawn_by = where
                break
            frame = frame.f_back
        self.dropped.append(DroppedPaint(x=x, y=y, drawn_by=drawn_by, painter=painter))


def _is_canvas_method(*, frame: FrameType) -> bool:
    """Return whether a stack frame is a method of an owl's canvas.

    The shared ``drawing.canvas.Canvas`` is outside the owls package, so its own methods never
    reach this check; a subclass's methods do (Strix's ``glitch``, Kelvin's ``stamp``), whatever
    the subclass is named. An owl with a whole canvas of its own (Grimwire's, Augur's, Retort's,
    Tempest's) is told by its class's name, ``Canvas``.

    Args:
        frame: The stack frame.

    Returns:
        True for a method whose ``self`` is an owl's canvas.

    """
    # Imported here, not at the top: drawing.canvas imports this module (for GlyphGrid)
    from mascot_demo_art.drawing.canvas import Canvas

    if 'self' not in frame.f_code.co_varnames[:1]:
        return False
    receiver = frame.f_locals.get('self')
    return isinstance(receiver, Canvas) or type(receiver).__name__ == 'Canvas'


_ACTIVE_MEASUREMENT: ContextVar[CanvasMeasurement | None] = ContextVar(
    'canvas_measurement', default=None
)


def canvas_extent(*, frame: OwlFrame) -> Bounds:
    """Return a canvas's bounds: the owl's frame, grown by a running measurement's margin.

    A canvas calls this once, when it is made: ``frame.bounds()`` normally, each side N pixels
    further out while ``measure_canvas(margin=N)`` runs.

    Args:
        frame: The owl's frame.

    Returns:
        (first column, past-the-last column, first row, past-the-last row), in the drawing
        code's coordinates.

    """
    low_x, high_x, low_y, high_y = frame.bounds()
    measurement = _ACTIVE_MEASUREMENT.get()
    if measurement is None:
        return (low_x, high_x, low_y, high_y)
    measurement.canvases_made += 1
    margin = measurement.margin
    return (low_x - margin, high_x + margin, low_y - margin, high_y + margin)


def record_canvas_origin(*, origin: Cell) -> None:
    """Note where a canvas made while measuring starts (nothing happens unless one runs).

    Args:
        origin: The coordinates of the canvas's first pixel column and row.

    """
    measurement = _ACTIVE_MEASUREMENT.get()
    if measurement is not None:
        measurement.canvas_origins.add(origin)


def record_dropped_paint(*, x: int, y: int) -> None:
    """Note a paint a canvas threw away (nothing happens unless a measurement runs).

    Args:
        x: Its column, in the drawing code's coordinates.
        y: Its row, in the drawing code's coordinates.

    """
    measurement = _ACTIVE_MEASUREMENT.get()
    if measurement is not None:
        here = inspect.currentframe()
        measurement.record(x=x, y=y, caller=None if here is None else here.f_back)


@contextmanager
def measure_canvas(
    *, drawing_modules: frozenset[str], margin: int = 0
) -> Generator[CanvasMeasurement]:
    """Record every canvas made and every paint dropped while the block runs.

    Args:
        drawing_modules: The modules a dropped paint is attributed to, by qualified name.
        margin: Grow each canvas made inside by this many pixels on every side.

    Yields:
        The measurement, filled in as the block runs.

    """
    measurement = CanvasMeasurement(margin=margin, drawing_modules=drawing_modules)
    token = _ACTIVE_MEASUREMENT.set(measurement)
    try:
        yield measurement
    finally:
        _ACTIVE_MEASUREMENT.reset(token)


class GlyphGrid[Glyph: str | None = str]:
    """An owl canvas's glyphs, over the bounds ``canvas_extent()`` gives when it is made.

    Coordinates are the drawing code's (its figure is 0..31 on both axes, whatever the bounds); a
    pixel is on the canvas when ``low_x <= x < high_x`` and ``low_y <= y < high_y``. A glyph is a
    palette character, or None for an owl whose layers mark empty pixels so (Grimwire's).

    An owl drawn in cells larger than a pixel (Byte's 2x2) gives ``cell_pixels``: coordinates
    are then cells, the bounds the cells the canvas holds whole (a measurement's odd margin loses
    its outer pixel), and a dropped paint is recorded at its cell's top-left pixel.
    """

    __slots__ = ('_glyphs', 'cell_pixels', 'fill', 'high_x', 'high_y', 'low_x', 'low_y')

    def __init__(self, *, fill: Glyph, frame: OwlFrame, cell_pixels: int = 1) -> None:
        """Start with every pixel ``fill`` (the owl's transparency key, or None).

        Args:
            fill: What every pixel starts as.
            frame: The owl's frame (its ``FRAME``), which the canvas covers.
            cell_pixels: How many pixels wide and tall each of the grid's cells is.

        Raises:
            ValueError: If the frame does not split into whole cells.

        """
        low_x, high_x, low_y, high_y = canvas_extent(frame=frame)
        if any(bound % cell_pixels for bound in frame.bounds()):
            message = f'a {frame.width}x{frame.height} frame is not whole {cell_pixels}-pixel cells'
            raise ValueError(message)
        self.low_x = -(-low_x // cell_pixels)
        self.high_x = high_x // cell_pixels
        self.low_y = -(-low_y // cell_pixels)
        self.high_y = high_y // cell_pixels
        self.cell_pixels = cell_pixels
        record_canvas_origin(origin=(self.low_x * cell_pixels, self.low_y * cell_pixels))
        self.fill: Glyph = fill
        width = self.high_x - self.low_x
        self._glyphs: list[list[Glyph]] = [[fill] * width for _ in range(self.high_y - self.low_y)]

    def bounds(self) -> Bounds:
        """Return the canvas's bounds.

        Returns:
            (first column, past-the-last column, first row, past-the-last row).

        """
        return (self.low_x, self.high_x, self.low_y, self.high_y)

    def columns(self) -> range:
        """Return the canvas's columns, left to right.

        Returns:
            The columns.

        """
        return range(self.low_x, self.high_x)

    def row_numbers(self) -> range:
        """Return the canvas's rows, top to bottom.

        Returns:
            The rows.

        """
        return range(self.low_y, self.high_y)

    def contains(self, *, x: int, y: int) -> bool:
        """Return whether a pixel is on the canvas.

        Returns:
            True for a pixel on the canvas.

        """
        return self.low_x <= x < self.high_x and self.low_y <= y < self.high_y

    def cells(self) -> Iterator[Cell]:
        """Yield every pixel of the canvas, row by row, top to bottom and left to right.

        Yields:
            Each (x, y).

        """
        for y in range(self.low_y, self.high_y):
            for x in range(self.low_x, self.high_x):
                yield (x, y)

    def get(self, *, x: int, y: int) -> Glyph:
        """Return the glyph at a pixel (the fill outside the canvas).

        Returns:
            The glyph.

        """
        if self.low_x <= x < self.high_x and self.low_y <= y < self.high_y:
            return self._glyphs[y - self.low_y][x - self.low_x]
        return self.fill

    def set(self, *, x: int, y: int, glyph: Glyph) -> None:
        """Paint a pixel; one outside the canvas is thrown away (recorded while measured)."""
        if self.low_x <= x < self.high_x and self.low_y <= y < self.high_y:
            self._glyphs[y - self.low_y][x - self.low_x] = glyph
        else:
            record_dropped_paint(x=x * self.cell_pixels, y=y * self.cell_pixels)

    def copy_from(self, *, other: GlyphGrid[Glyph]) -> None:
        """Make every pixel the one ``other`` holds there (both grids made over the same bounds).

        Raises:
            ValueError: If the two grids have different bounds.

        """
        if other.bounds() != self.bounds():
            message = f'bounds differ: {other.bounds()} and {self.bounds()}'
            raise ValueError(message)
        for x, y in self.cells():
            self.set(x=x, y=y, glyph=other.get(x=x, y=y))

    def rows(self, *, empty: str = '') -> list[str]:
        """Return the canvas as strings of glyphs, top to bottom (the frame, unless measured).

        Args:
            empty: What a None pixel is written as (only a grid of ``str | None`` holds one).

        Returns:
            The rows.

        """
        return [''.join(empty if glyph is None else glyph for glyph in row) for row in self._glyphs]
