"""The owls' shared canvas: a frame of glyphs to paint, outline and give a halo.

An owl makes one ``Canvas`` per frame from its ``CanvasSettings``: its frame and the glyphs that
are its own (its transparency key, its outline, its soft glyphs, its halo's two rings) come from
the settings, never from a module of the canvas's, so each owl's canvas is its own size and paints
in its own glyphs. The canvas's glyphs are a ``canvas_bounds.GlyphGrid``, which makes every bounds
check: the owl's frame, unless the triage tool's measurement grows the canvas past it on every
side (coordinates stay as they are), so every fill and scan here loops over the grid's cells, not
a size of its own.

This was a near-identical class in 25 owls (each with its own key and soft glyphs in module
constants). Six subclass it for what they add: Strix (a torn scanline), Henry (its coils' tips),
Kelvin (named stamps), Diode (an outline over soft glyphs too), Ferro (where the head is) and Wyrd
(its threads). An owl whose canvas works differently keeps a whole canvas of its own (Grimwire's
layers, Augur's, Retort's and Tempest's).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from pydantic import BaseModel, ConfigDict

from mascot_demo_art.canvas_bounds import GlyphGrid
from mascot_demo_art.owl_sprite import OwlFrame  # ruff: ignore[typing-only-first-party-import] - pydantic reads it at runtime

if TYPE_CHECKING:
    from mascot_demo_art.drawing.geometry import Cell

# The four pixels next to a pixel, which the outline and the halo grow into
NEIGHBOR_STEPS: Final[tuple[Cell, ...]] = ((1, 0), (-1, 0), (0, 1), (0, -1))
# Halo strengths: below the first nothing is drawn (the owls' ground shadows use it for their
# scale too); from the second the near ring is drawn and a far ring outside it
HALO_THRESHOLD: Final = 0.05
HALO_NEAR_RING: Final = 0.5


class CanvasSettings(BaseModel):
    """An owl's canvas: its frame and the glyphs it paints with, passed to each ``Canvas`` it makes.

    Attributes:
        frame: The owl's frame (its ``FRAME``, which its ``OwlCharacter`` gives the build too).
        transparency_key: What every pixel starts as, and what counts as empty.
        soft_glyphs: Glyphs that are not part of the silhouette (halos, glows, shadows): the
            outline is drawn around solid pixels only.
        outline_glyph: The outline ``outline()`` paints, and the ring ``halo()`` grows from.
        clear_glyph: In a bitmap stamped onto the canvas, this glyph leaves the canvas as it is.
        halo_near_glyph: The halo's ring next to the outline.
        halo_far_glyph: The halo's ring outside that one (alone, at a weak strength).

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    frame: OwlFrame
    transparency_key: str
    soft_glyphs: frozenset[str] = frozenset()
    outline_glyph: str = 'o'
    clear_glyph: str = '.'
    halo_near_glyph: str = 'H'
    halo_far_glyph: str = 'I'


class Canvas:
    """A frame's grid of glyphs. Out-of-range writes are dropped (and recorded while measured).

    Its bounds are its ``GlyphGrid``'s: the owl's frame (``CanvasSettings.frame``), or more while
    the triage tool's measurement grows it.
    """

    def __init__(self, *, settings: CanvasSettings) -> None:
        """Start with every pixel the transparency key.

        Args:
            settings: The owl's glyphs.

        """
        self.settings = settings
        self.grid = GlyphGrid(fill=settings.transparency_key, frame=settings.frame)

    def get(self, *, x: int, y: int) -> str:
        """Return the glyph at a pixel (the key outside the canvas).

        Args:
            x: The pixel's column.
            y: The pixel's row.

        Returns:
            The glyph.

        """
        return self.grid.get(x=x, y=y)

    def paint(self, *, x: int, y: int, glyph: str, only_empty: bool = False) -> None:
        """Paint a pixel; one outside the canvas is dropped.

        Args:
            x: The pixel's column.
            y: The pixel's row.
            glyph: The glyph to paint.
            only_empty: Paint only where the canvas is still the transparency key.

        """
        if not only_empty or self.grid.get(x=x, y=y) == self.settings.transparency_key:
            self.grid.set(x=x, y=y, glyph=glyph)

    def rows(self) -> list[str]:
        """Return the canvas as strings of glyphs, top to bottom (the owl's frame, or more).

        Returns:
            The rows.

        """
        return self.grid.rows()

    def line(self, *, start: Cell, end: Cell, glyph: str) -> None:
        """Paint a straight line of pixels from ``start`` to ``end``, both included.

        Args:
            start: The first pixel.
            end: The last pixel.
            glyph: The glyph to paint.

        """
        start_x, start_y = start
        end_x, end_y = end
        steps = max(abs(end_x - start_x), abs(end_y - start_y), 1)
        for step in range(steps + 1):
            self.paint(
                x=round(start_x + (end_x - start_x) * step / steps),
                y=round(start_y + (end_y - start_y) * step / steps),
                glyph=glyph,
            )

    def bitmap(self, *, rows: list[str], x: int, y: int, clip: set[Cell] | None = None) -> None:
        """Stamp rows of glyphs with top-left at (x, y); the clear glyph is transparent.

        Args:
            rows: The bitmap's rows.
            x: The column of its left edge.
            y: The row of its top edge.
            clip: Only these pixels are painted (None: all of them).

        """
        clear = self.settings.clear_glyph
        for row_index, row in enumerate(rows):
            for column, glyph in enumerate(row):
                if glyph != clear and (clip is None or (x + column, y + row_index) in clip):
                    self.paint(x=x + column, y=y + row_index, glyph=glyph)

    def outline(self) -> None:
        """Paint every empty pixel next to a solid one (soft glyphs are not solid)."""
        key = self.settings.transparency_key
        soft_glyphs = self.settings.soft_glyphs
        outline_glyph = self.settings.outline_glyph
        solid = {
            (x, y)
            for x, y in self.grid.cells()
            if self.get(x=x, y=y) != key and self.get(x=x, y=y) not in soft_glyphs
        }
        for x, y in self.grid.cells():
            if self.get(x=x, y=y) == key and any(
                (x + step_x, y + step_y) in solid for step_x, step_y in NEIGHBOR_STEPS
            ):
                self.grid.set(x=x, y=y, glyph=outline_glyph)

    def halo(self, *, strength: float) -> None:
        """Paint soft glow rings around the outline, on empty pixels only.

        Args:
            strength: 0 to 1: at ``HALO_THRESHOLD`` or less none, below ``HALO_NEAR_RING`` the far
                glyph next to the outline, from it the near glyph there and the far glyph outside.

        """
        if strength <= HALO_THRESHOLD:
            return
        key = self.settings.transparency_key
        near = self.settings.halo_near_glyph
        far = self.settings.halo_far_glyph
        outline_cells = [
            (x, y)
            for x, y in self.grid.cells()
            if self.get(x=x, y=y) == self.settings.outline_glyph
        ]
        ring_near: list[Cell] = []
        for x, y in outline_cells:
            for step_x, step_y in NEIGHBOR_STEPS:
                if self.get(x=x + step_x, y=y + step_y) == key:
                    ring_near.append((x + step_x, y + step_y))
        for x, y in ring_near:
            self.paint(x=x, y=y, glyph=far if strength < HALO_NEAR_RING else near, only_empty=True)
        if strength >= HALO_NEAR_RING:
            for x, y in set(ring_near):
                for step_x, step_y in NEIGHBOR_STEPS:
                    self.paint(x=x + step_x, y=y + step_y, glyph=far, only_empty=True)
