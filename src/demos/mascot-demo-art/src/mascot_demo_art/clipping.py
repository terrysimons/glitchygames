"""Where an owl meets the edge of its frame: edge-touching frames, dropped paints, drawn extent.

The triage tool's ``clip`` subcommand (``python -m mascot_demo_art.triage clip OWL``)
reports two kinds of clipping:

* **Edges**, read from the owl's sprite file: per side, the frames whose visible pixels (anything
  but the transparency key and fully transparent colors) touch it. Geometry placed or clamped
  exactly at the edge shows here (Grimwire's wingtips and tufts, say), and so does any drawing
  cut off there.
* **Dropped paints**, measured by building the owl from its drawing code with the canvas
  recorder on (``mascot_demo_art.canvas_bounds``): every paint thrown away outside the
  canvas, grouped by the drawing module and function that drew it (and the shapes that painted
  it), with how far past each side the dropped area reaches.

With a margin (``clip OWL --margin N``) the canvas grows by N pixels on every side while it is
measured, so what the frame would drop is drawn instead, and the report gives the union of
everything the generator draws: how big the frame would have to be. Coordinates are the drawing
code's own, the figure from 0 to 31 (``owl_sprite.FIGURE_SIZE``) and the owl's frame around it
(``OwlFrame.bounds()``): the report names the frame's bounds beside the extent.

Measuring needs the owl's canvas to keep its glyphs in ``canvas_bounds.GlyphGrid`` (every owl's
does), which takes its bounds when it is made and records each dropped paint; an owl whose canvas
did not would be refused by name rather than reported clean.

Grown from a local prototype (never committed) that patched scratch copies of the owls' raw
scripts; the recorder here is built into the canvas path instead, off unless measuring.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from enum import StrEnum
from typing import TYPE_CHECKING, Final

from pydantic import BaseModel, ConfigDict

from mascot_demo_art.canvas_bounds import DroppedPaint, measure_canvas
from mascot_demo_art.owl_sprite import OwlCharacter, OwlFrame, collect_animations
from mascot_demo_art.sheet_drawing import MAGENTA

if TYPE_CHECKING:
    from collections.abc import Sequence

    from glitchygames.sprites.sprite_file_schema import SpriteFile

# A color with this alpha is fully transparent: not visible, whatever its glyph
INVISIBLE_ALPHA: Final = 0
# How many painters a dropped-paint line names, most first
PAINTERS_SHOWN: Final = 3


class Side(StrEnum):
    """A side of the canvas."""

    LEFT = 'left'
    RIGHT = 'right'
    TOP = 'top'
    BOTTOM = 'bottom'


class ClipError(ValueError):
    """An owl cannot be measured: its canvas keeps no ``canvas_bounds.GlyphGrid``."""


def touched_sides(*, rows: Sequence[str], soft: frozenset[str], sides: Sequence[Side]) -> list[str]:
    """Return the sides of the canvas a frame's pixels touch, leaving out the soft glyphs.

    Args:
        rows: The frame's pixel rows, top to bottom.
        soft: The glyphs that do not count.
        sides: The sides to look at.

    Returns:
        Each touched side, in the order asked.

    """
    edges = {
        Side.LEFT: ''.join(row[0] for row in rows),
        Side.RIGHT: ''.join(row[-1] for row in rows),
        Side.TOP: rows[0],
        Side.BOTTOM: rows[-1],
    }
    return [str(side) for side in sides if set(edges[side]) - soft]


def invisible_glyphs(*, sprite_file: SpriteFile) -> frozenset[str]:
    """Return the glyphs that show nothing: the transparency key and fully transparent colors.

    Returns:
        The glyphs.

    """
    return frozenset(
        glyph
        for glyph, color in sprite_file.colors.items()
        if (color.red, color.green, color.blue) == MAGENTA or color.alpha == INVISIBLE_ALPHA
    )


def edge_report(*, sprite_file: SpriteFile) -> list[str]:
    """Return a line per side naming how many frames' visible pixels touch it, and in which.

    Args:
        sprite_file: The checked sprite file.

    Returns:
        One line per touched side, in left, right, top, bottom order (none: no edge touched).

    """
    invisible = invisible_glyphs(sprite_file=sprite_file)
    frames_touching: Counter[str] = Counter()
    animations_touching: defaultdict[str, list[str]] = defaultdict(list)
    for animation in sprite_file.animation:
        name = animation.namespace or ''
        for frame in animation.frame:
            rows: list[str] = [] if frame.pixels is None else frame.pixels.split()
            if not rows:
                continue
            for side in touched_sides(rows=rows, soft=invisible, sides=tuple(Side)):
                frames_touching[side] += 1
                if name not in animations_touching[side]:
                    animations_touching[side].append(name)
    return [
        f'edge {side}: {frames_touching[side]} frames touch it '
        f'({", ".join(animations_touching[side])})'
        for side in Side
        if frames_touching[side]
    ]


class DroppedArea(BaseModel):
    """The paints one drawing function dropped: how many, and how far past each side.

    Attributes:
        drawn_by: ``<module>:<function>``, the drawing module's function.
        count: How many paints it dropped.
        past_left: How many pixels past the left side the farthest dropped paint is (0: none).
        past_right: The same past the right side.
        past_top: The same above the top.
        past_bottom: The same below the bottom.
        painters: The shapes that painted them, ``<module>:<function>``, most first.

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    drawn_by: str
    count: int
    past_left: int
    past_right: int
    past_top: int
    past_bottom: int
    painters: tuple[str, ...]


def dropped_areas(*, dropped: Sequence[DroppedPaint], frame: OwlFrame) -> list[DroppedArea]:
    """Group dropped paints by the function that drew them, most paints first.

    Args:
        dropped: The paints.
        frame: The owl's frame, whose sides the distances are measured from.

    Returns:
        One area per drawing function.

    """
    low_x, high_x, low_y, high_y = frame.bounds()
    groups: defaultdict[str, list[DroppedPaint]] = defaultdict(list)
    for paint in dropped:
        groups[paint.drawn_by].append(paint)
    areas = [
        DroppedArea(
            drawn_by=drawn_by,
            count=len(paints),
            past_left=max(0, low_x - min(paint.x for paint in paints)),
            past_right=max(0, max(paint.x for paint in paints) - (high_x - 1)),
            past_top=max(0, low_y - min(paint.y for paint in paints)),
            past_bottom=max(0, max(paint.y for paint in paints) - (high_y - 1)),
            painters=tuple(
                painter for painter, _ in Counter(paint.painter for paint in paints).most_common()
            ),
        )
        for drawn_by, paints in groups.items()
    ]
    return sorted(areas, key=lambda area: (-area.count, area.drawn_by))


def describe_area(*, area: DroppedArea) -> str:
    """Return one report line for a drawing function's dropped paints.

    Returns:
        The line.

    """
    past = ', '.join(
        f'{side} {distance}'
        for side, distance in (
            (Side.LEFT, area.past_left),
            (Side.RIGHT, area.past_right),
            (Side.TOP, area.past_top),
            (Side.BOTTOM, area.past_bottom),
        )
        if distance
    )
    painters = ', '.join(area.painters[:PAINTERS_SHOWN])
    more = (
        f' and {len(area.painters) - PAINTERS_SHOWN} more'
        if len(area.painters) > PAINTERS_SHOWN
        else ''
    )
    return f'dropped {area.count} paints in {area.drawn_by}: past {past} (by {painters}{more})'


class DrawnExtent(BaseModel):
    """The union of everything an owl's frames hold, in the drawing code's coordinates.

    Attributes:
        left: The leftmost column drawn.
        right: The rightmost column drawn.
        top: The topmost row drawn.
        bottom: The bottommost row drawn.

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    left: int
    right: int
    top: int
    bottom: int


class ClipMeasurement(BaseModel):
    """One measured build of an owl: its dropped paints and what its frames hold.

    Attributes:
        dropped: Every paint its canvases dropped.
        extent: The union of its frames' drawn pixels (None: nothing drawn).

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    dropped: tuple[DroppedPaint, ...]
    extent: DrawnExtent | None


def measure_owl(*, character: OwlCharacter, margin: int = 0) -> ClipMeasurement:
    """Build an owl's animations with the canvas recorder on (nothing is written).

    Args:
        character: The owl.
        margin: Grow its canvas by this many pixels on every side while measuring.

    Returns:
        Its dropped paints and the extent its frames hold.

    Raises:
        ClipError: If no ``GlyphGrid`` was made (the owl's canvas is not hooked), or its grids
            start at different pixels (its frames' coordinates would be ambiguous).

    """
    drawing_modules = frozenset(
        str(getattr(module.animations, '__module__', '')) for module in character.modules
    )
    with measure_canvas(drawing_modules=drawing_modules, margin=margin) as measurement:
        animations, _palette = collect_animations(character=character)
    if measurement.canvases_made == 0:
        message = (
            f'{character.stem}: its canvas keeps no canvas_bounds.GlyphGrid, '
            'so its clipping cannot be measured'
        )
        raise ClipError(message)
    # A frame's first row and column are its canvas's first pixel: the frame's less the margin,
    # or for an owl drawn in larger cells the first whole cell's pixel (Byte's 2x2 cells at
    # margin 3 start at -2)
    if len(measurement.canvas_origins) != 1:
        message = (
            f'{character.stem}: its canvases start at different pixels '
            f'{sorted(measurement.canvas_origins)}, so its frames cannot be placed'
        )
        raise ClipError(message)
    ((origin_x, origin_y),) = measurement.canvas_origins
    drawn = [
        (column + origin_x, row_index + origin_y)
        for _name, _interval, frames in animations
        for rows in frames
        for row_index, row in enumerate(rows)
        for column, glyph in enumerate(row)
        if glyph != character.transparency_key
    ]
    extent = (
        DrawnExtent(
            left=min(x for x, _ in drawn),
            right=max(x for x, _ in drawn),
            top=min(y for _, y in drawn),
            bottom=max(y for _, y in drawn),
        )
        if drawn
        else None
    )
    return ClipMeasurement(dropped=tuple(measurement.dropped), extent=extent)


def drop_report(*, measurement: ClipMeasurement, margin: int, frame: OwlFrame) -> list[str]:
    """Return the dropped-paint lines, and with a margin the extent the frames hold.

    Args:
        measurement: The measured build.
        margin: The margin it was measured with.
        frame: The owl's frame.

    Returns:
        The lines (none: nothing dropped, and no margin asked).

    """
    lines = [
        describe_area(area=area) for area in dropped_areas(dropped=measurement.dropped, frame=frame)
    ]
    if margin and measurement.extent is not None:
        extent = measurement.extent
        low_x, high_x, low_y, high_y = frame.bounds()
        lines.append(
            f'with a {margin}-pixel margin, the frames hold x {extent.left}..{extent.right}, '
            f'y {extent.top}..{extent.bottom} (the {frame.width}x{frame.height} frame is '
            f'x {low_x}..{high_x - 1}, y {low_y}..{high_y - 1})'
        )
    return lines
