"""How a sprite's cast-light grid becomes light: the grid's glyphs, and three ways to combine them.

The owner's model (2026-11-25; the lighting master plan's 6b, change 4, and the sprite light-data
plan's 2.9): a sprite's cast light is a grid the size of its frame, beside its pixels. Each cell
holds a brightness glyph, ``0`` to ``F`` (hexadecimal, case-insensitive), or ``█``
(``CASTS_NOTHING_GLYPH``) for a pixel that casts nothing. A glyph maps to level / 15 times
``brightness_scale`` (``BRIGHTNESS_SCALE``, 2.0 here: the headroom above plain white), so ``F``
is 2.0 and ``D`` 1.733. The engine derives the light sources from the lit pixels, so a light moves
and animates with its sprite; no light is placed by coordinates.

``0`` and ``█`` differ: ``0`` is a light that is off (it adds no brightness, but it is part of a
patch's shape, so it joins the lit cells on either side into one patch), and ``█`` is not a light
at all (it separates patches).

The three ways lit cells combine (``LightCombine``, the ``--light-combine`` option and the C key),
each turning one grid into emitters (``Emitter``: a sprite-space position and a brightness):

- ``per-pixel``: every lit cell is its own point light at its glyph's brightness, so they add: a
  3x3 bulb at ``D`` casts 9 times what one cell at ``D`` casts.
- ``per-patch`` (the default): each 4-connected patch of cells (lit or ``0``) is one point light,
  as bright as its highest glyph, at the patch's brightness-weighted center.
- ``patch-average``: each patch is one light whose brightness is the patch's mean glyph level
  (over all its cells, ``0`` included) times its cell count, so the patch's summed levels, at the
  brightness-weighted center: as bright in total as ``per-pixel``, gathered into one light.

Positions are in the sprite's native pixels from its frame's top-left, at cell centers (column +
0.5, row + 0.5), the light model's pixel centers. A patch whose cells are all ``0`` has no
weighted center and casts nothing, so it gives no emitter, as a ``0`` cell gives none in
``per-pixel``. Emitters come in reading order: cells, and patches by their first cell, row by row.

Presentation (the lighting master plan's 5.8b): the choice changes pixels only, never a sprite's
rect, visibility or draw order, so recordings never depend on it.
"""

from __future__ import annotations

import enum
import string
from types import MappingProxyType
from typing import Final, Self

from pydantic import BaseModel, ConfigDict


class LightCombine(enum.StrEnum):
    """How a cast-light grid's lit cells combine into lights; each value a ``--light-combine``."""

    PER_PIXEL = 'per-pixel'
    PER_PATCH = 'per-patch'
    PATCH_AVERAGE = 'patch-average'

    def next(self: Self) -> LightCombine:
        """Return the choice C switches to: per-pixel, per-patch, patch-average, then per-pixel.

        Returns:
            The next choice.

        """
        choices = list(LightCombine)
        return choices[(choices.index(self) + 1) % len(choices)]


# The option's default (the owner's brief, 2026-11-25)
LIGHT_COMBINE_DEFAULT: Final = LightCombine.PER_PATCH
# The glyph of a cell that casts nothing (the sprite format's transparency glyph, so a light grid
# reads like its frame's pixels: █ where nothing is)
CASTS_NOTHING_GLYPH: Final = '█'
# The highest brightness level, glyph F
HIGHEST_LEVEL: Final = 15
# The brightness of level 15: the headroom above plain white (the master plan's 6b, change 4,
# proposal 2.0; the owner's 2.0 for the forest)
BRIGHTNESS_SCALE: Final = 2.0
# The label naming each choice on screen
LABEL_OF_COMBINE: Final = MappingProxyType({
    LightCombine.PER_PIXEL: 'lamps: per pixel, each lit pixel a light',
    LightCombine.PER_PATCH: 'lamps: per patch, its brightest glyph',
    LightCombine.PATCH_AVERAGE: 'lamps: patch average, mean times size',
})
# The widest label as the demo's font draws it, patch-average's, which sizes the label's line once
# for every choice (the demo's tests check that every label fits in it). Named, not the label of
# most characters: per-pixel's has more characters but draws narrower (448 against 478 pixels at
# 24 points, measured 2026-11-25), and the line sized for it cut patch-average's short
LONGEST_COMBINE_LABEL: Final = LABEL_OF_COMBINE[LightCombine.PATCH_AVERAGE]


class LightGridError(ValueError):
    """A cast-light grid with a glyph not ``0``-``F`` or ``█``, or rows of unequal length."""


class Emitter(BaseModel):
    """One light derived from a cast-light grid.

    Attributes:
        x: Its x in the sprite's native pixels, from the frame's left edge (a cell's center is
            its column + 0.5).
        y: Its y, from the frame's top edge (a cell's center is its row + 0.5).
        brightness: Its intensity: summed or highest levels / 15 times the brightness scale.

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    x: float
    y: float
    brightness: float


def combine_label(*, combine: LightCombine) -> str:
    """Return the on-screen label naming a choice (``lamps: per patch, its brightest glyph``).

    Args:
        combine: The choice.

    Returns:
        The label.

    """
    return LABEL_OF_COMBINE[combine]


def glyph_level(*, glyph: str) -> int | None:
    """Return a cast-light glyph's brightness level: 0 to 15, or None for ``█`` (casts nothing).

    Args:
        glyph: One cell of a grid.

    Returns:
        The level, or None.

    Raises:
        LightGridError: If the glyph is neither a hexadecimal digit nor ``█``.

    """
    if glyph == CASTS_NOTHING_GLYPH:
        return None
    if len(glyph) != 1 or glyph not in string.hexdigits:
        message = f'a cast-light glyph is 0-F or {CASTS_NOTHING_GLYPH}, not {glyph!r}'
        raise LightGridError(message)
    return int(glyph, 16)


def grid_levels(*, grid: str) -> list[list[int | None]]:
    """Read a cast-light grid's text into its rows of levels (None where it casts nothing).

    Args:
        grid: The grid's text, one row per line; blank lines and surrounding spaces are ignored.

    Returns:
        The rows, top to bottom (none for an empty grid).

    Raises:
        LightGridError: If a glyph is not ``0``-``F`` or ``█``, or the rows differ in length.

    """
    rows = [row.strip() for row in grid.splitlines() if row.strip()]
    if len({len(row) for row in rows}) > 1:
        message = 'every row of a cast-light grid is one length'
        raise LightGridError(message)
    return [[glyph_level(glyph=glyph) for glyph in row] for row in rows]


def _brightness(*, levels: int, brightness_scale: float) -> float:
    """Return the brightness of a number of levels: levels / 15 times the scale.

    Returns:
        The brightness.

    """
    return levels / HIGHEST_LEVEL * brightness_scale


def grid_patches(*, levels: list[list[int | None]]) -> list[list[tuple[int, int, int]]]:
    """Find a grid's 4-connected patches of cells that are lights (``0`` included).

    Args:
        levels: The grid's rows of levels (``grid_levels``).

    Returns:
        Each patch's cells as (column, row, level), patches in the reading order of their first
        cell, each patch's cells in the order the fill reached them.

    """
    seen: set[tuple[int, int]] = set()
    patches: list[list[tuple[int, int, int]]] = []
    for row_index, row in enumerate(levels):
        for column_index, level in enumerate(row):
            if level is None or (column_index, row_index) in seen:
                continue
            seen.add((column_index, row_index))
            patch: list[tuple[int, int, int]] = []
            waiting = [(column_index, row_index)]
            while waiting:
                column, row_number = waiting.pop()
                patch.append((column, row_number, levels[row_number][column] or 0))
                for neighbor_column, neighbor_row in (
                    (column + 1, row_number),
                    (column - 1, row_number),
                    (column, row_number + 1),
                    (column, row_number - 1),
                ):
                    if (
                        0 <= neighbor_row < len(levels)
                        and 0 <= neighbor_column < len(row)
                        and levels[neighbor_row][neighbor_column] is not None
                        and (neighbor_column, neighbor_row) not in seen
                    ):
                        seen.add((neighbor_column, neighbor_row))
                        waiting.append((neighbor_column, neighbor_row))
            patches.append(patch)
    return patches


def emitters_of_grid(
    *, grid: str, combine: LightCombine, brightness_scale: float
) -> tuple[Emitter, ...]:
    """Turn a cast-light grid into its emitters, combined one of the three ways.

    Args:
        grid: The grid's text: ``0``-``F`` or ``█`` per cell, one row per line.
        combine: How lit cells combine (``LightCombine``).
        brightness_scale: The brightness of level 15 (``BRIGHTNESS_SCALE`` in the forest).

    Returns:
        The emitters in reading order (none for a grid that casts nothing).

    """
    levels = grid_levels(grid=grid)
    if combine is LightCombine.PER_PIXEL:
        return tuple(
            Emitter(
                x=column + 0.5,
                y=row_index + 0.5,
                brightness=_brightness(levels=level, brightness_scale=brightness_scale),
            )
            for row_index, row in enumerate(levels)
            for column, level in enumerate(row)
            if level
        )
    emitters: list[Emitter] = []
    for patch in grid_patches(levels=levels):
        total = sum(level for _, _, level in patch)
        if not total:
            continue
        highest = max(level for _, _, level in patch)
        emitters.append(
            Emitter(
                x=sum((column + 0.5) * level for column, _, level in patch) / total,
                y=sum((row + 0.5) * level for _, row, level in patch) / total,
                brightness=_brightness(
                    levels=highest if combine is LightCombine.PER_PATCH else total,
                    brightness_scale=brightness_scale,
                ),
            )
        )
    return tuple(emitters)
