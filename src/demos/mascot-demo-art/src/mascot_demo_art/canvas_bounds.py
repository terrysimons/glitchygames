"""Where an owl's canvas ends: the bounds every owl's canvas keeps, and its recorder.

Every owl keeps its frame's glyphs in a ``GlyphGrid``, and every read or write of a pixel goes
through it: ``get(x=..., y=...)`` gives the fill (the transparency key) outside the canvas, and
``set(x=..., y=..., glyph=...)`` throws a paint outside away, recording it while a measurement
runs. ``cells()`` walks the canvas row by row and ``rows()`` gives it as strings. Normally the
canvas is the frame, 0 to 32 on both axes, and nothing is recorded, so a build is exactly what it
was before the hook.

The triage tool (``python -m mascot_demo_art.triage clip``) turns the recorder on for
one build with ``measure_canvas()``: each dropped paint is kept with the drawing module and
function that drew it. ``measure_canvas(margin=N)`` also raises the canvas by N pixels on every
side (the frame keeps its coordinates, from -N to 32 + N), so the paints the frame would drop are
drawn instead and the union of everything a generator draws can be measured: the first step to
growing an owl's frame to fit it. That holds for a paint the drawing code makes; a fill or scan
must also loop over the grid's bounds (``cells()``, ``low`` and ``high``), not the frame's size,
or it stops at the frame and its overflow stays unseen. Every owl's fills and scans do (but two
regions drawn to the frame by design: Kelvin's breath fog, which fades out at the frame's edge,
and Tempest's clear outer ring), and a test keeps a fill past the edge drawn into the margin
(``tests/test_mascot_demo_art_sheet_and_triage.py``). A coordinate the drawing code clamps before
painting is beyond any check here: eight owls clamp some coordinates to the grid's bounds (Ohm,
Qubit, Kelvin, Cinder, Puca, Strix, Farad and Wyrd), so with a margin those shapes move out with
the bounds rather than overflowing, and what the frame would drop of them is not measured.

The recorder counts the grids made while it runs, so the tool can tell an owl whose canvas
bypasses this module (unmeasured) from a clean one.
"""

from __future__ import annotations

import inspect
from contextlib import contextmanager
from contextvars import ContextVar
from typing import TYPE_CHECKING, Final

from pydantic import BaseModel, ConfigDict

from mascot_demo_art.owl_sprite import FRAME_SIZE

if TYPE_CHECKING:
    from collections.abc import Generator, Iterator
    from types import FrameType

# The package every owl's drawing code is in, and this module's own name (skipped when looking
# for who drew a paint)
OWLS_PACKAGE: Final = 'mascot_demo_art.owls'
# What a paint is attributed to when no drawing module is on the stack
UNATTRIBUTED: Final = '(no drawing module)'

type Cell = tuple[int, int]


class DroppedPaint(BaseModel):
    """One paint a canvas threw away, and who drew it.

    Attributes:
        x: Its column, in frame coordinates (negative: left of the frame).
        y: Its row, in frame coordinates (negative: above the frame).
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
        # The frame coordinate of each canvas's first pixel column and row (``-margin``, or for
        # a grid of larger cells the first whole cell's pixel: ``-2`` for Byte at margin 3)
        self.canvas_origins: set[int] = set()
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


def canvas_extent() -> tuple[int, int]:
    """Return the canvas's first and past-the-last coordinate, the same on both axes.

    A canvas calls this once, when it is made: ``(0, 32)`` normally, ``(-N, 32 + N)`` while
    ``measure_canvas(margin=N)`` runs.

    Returns:
        (low, high): a pixel is on the canvas when ``low <= x < high`` and ``low <= y < high``.

    """
    measurement = _ACTIVE_MEASUREMENT.get()
    if measurement is None:
        return (0, FRAME_SIZE)
    measurement.canvases_made += 1
    return (-measurement.margin, FRAME_SIZE + measurement.margin)


def record_canvas_origin(*, origin: int) -> None:
    """Note where a canvas made while measuring starts (nothing happens unless one runs).

    Args:
        origin: The frame coordinate of the canvas's first pixel, on both axes.

    """
    measurement = _ACTIVE_MEASUREMENT.get()
    if measurement is not None:
        measurement.canvas_origins.add(origin)


def record_dropped_paint(*, x: int, y: int) -> None:
    """Note a paint a canvas threw away (nothing happens unless a measurement runs).

    Args:
        x: Its column, in frame coordinates.
        y: Its row, in frame coordinates.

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

    Coordinates are the frame's (the frame is 0..31 on both axes, whatever the bounds); a pixel
    is on the canvas when ``low <= x < high`` and ``low <= y < high``. A glyph is a palette
    character, or None for an owl whose layers mark empty pixels so (Grimwire's).

    An owl drawn in cells larger than a pixel (Byte's 2x2) gives ``cell_pixels``: coordinates
    are then cells, the bounds the cells the canvas holds whole (a measurement's odd margin loses
    its outer pixel), and a dropped paint is recorded at its cell's top-left pixel.
    """

    __slots__ = ('_glyphs', 'cell_pixels', 'fill', 'high', 'low')

    def __init__(self, *, fill: Glyph, cell_pixels: int = 1) -> None:
        """Start with every pixel ``fill`` (the owl's transparency key, or None).

        Args:
            fill: What every pixel starts as.
            cell_pixels: How many pixels wide and tall each of the grid's cells is.

        """
        frame_low, frame_high = canvas_extent()
        self.low = -(-frame_low // cell_pixels)
        self.high = frame_high // cell_pixels
        self.cell_pixels = cell_pixels
        record_canvas_origin(origin=self.low * cell_pixels)
        self.fill: Glyph = fill
        span = self.high - self.low
        self._glyphs: list[list[Glyph]] = [[fill] * span for _ in range(span)]

    def contains(self, *, x: int, y: int) -> bool:
        """Return whether a pixel is on the canvas.

        Returns:
            True for a pixel on the canvas.

        """
        return self.low <= x < self.high and self.low <= y < self.high

    def cells(self) -> Iterator[Cell]:
        """Yield every pixel of the canvas, row by row, top to bottom and left to right.

        Yields:
            Each (x, y).

        """
        for y in range(self.low, self.high):
            for x in range(self.low, self.high):
                yield (x, y)

    def get(self, *, x: int, y: int) -> Glyph:
        """Return the glyph at a pixel (the fill outside the canvas).

        Returns:
            The glyph.

        """
        if self.low <= x < self.high and self.low <= y < self.high:
            return self._glyphs[y - self.low][x - self.low]
        return self.fill

    def set(self, *, x: int, y: int, glyph: Glyph) -> None:
        """Paint a pixel; one outside the canvas is thrown away (recorded while measured)."""
        if self.low <= x < self.high and self.low <= y < self.high:
            self._glyphs[y - self.low][x - self.low] = glyph
        else:
            record_dropped_paint(x=x * self.cell_pixels, y=y * self.cell_pixels)

    def copy_from(self, *, other: GlyphGrid[Glyph]) -> None:
        """Make every pixel the one ``other`` holds there (both grids made over the same bounds).

        Raises:
            ValueError: If the two grids have different bounds.

        """
        if (other.low, other.high) != (self.low, self.high):
            message = f'bounds differ: {(other.low, other.high)} and {(self.low, self.high)}'
            raise ValueError(message)
        for x, y in self.cells():
            self.set(x=x, y=y, glyph=other.get(x=x, y=y))

    def rows(self, *, empty: str = '') -> list[str]:
        """Return the canvas as strings of glyphs, top to bottom (32 of 32 unless measured).

        Args:
            empty: What a None pixel is written as (only a grid of ``str | None`` holds one).

        Returns:
            The rows.

        """
        return [''.join(empty if glyph is None else glyph for glyph in row) for row in self._glyphs]
