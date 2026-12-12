"""Drawing a lit forest piece flat: its two glyphs, its outline, and the shapes the pieces share.

A piece the light may reach is stored flat (the design's 5.6): its base color, and the outline
the rule picks (``outline.outline_color``) for its rim and inner lines, with no light direction
baked in. Every flat piece is drawn through this module, so one rule decides what a flat piece is:

- ``BASE_GLYPH`` and ``OUTLINE_GLYPH``, a flat piece's two glyphs;
- ``outline_edges`` recolors every solid pixel on a shape's rim, the same on every side;
- ``two_color_art`` gives the canvas as art in the base and its outline color, and ``flat_art``
  outlines the rim first. Every flat piece takes ``flat_art`` but one: the fern
  (``trees.draw_fern``) takes ``two_color_art`` alone, unrimmed, because its leaflets are a pixel
  wide and a rim would turn the whole fern the outline color; its midribs carry the outline color
  instead (the tests name it in ``UNRIMMED_PIECES``);
- ``ellipse_distance`` is the one ellipse test (a pixel's center, 1 on the edge), and
  ``paint_ragged_oval_with_clumps`` the one ragged oval with darker clumps inside: the moss
  patch, the leaf cluster and (smooth, with no clumps) the stone. The backdrop's crowns use the
  same ellipse test.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Annotated, Final

from pydantic import BaseModel, ConfigDict, Field

from mascot_demo_art.forest.noise import value_noise
from mascot_demo_art.forest.outline import outline_color
from mascot_demo_art.owl_sprite import TRANSPARENCY_KEY

if TYPE_CHECKING:
    from mascot_demo_art.forest.pieces import RGB, PieceArt, PieceCanvas

# Every flat piece's two glyphs: its base and its outline
BASE_GLYPH: Final = 'a'
OUTLINE_GLYPH: Final = 'd'
# The four pixels next to a pixel: a solid pixel with an empty one among them is on the rim
NEIGHBOR_STEPS: Final = ((1, 0), (-1, 0), (0, 1), (0, -1))


class OvalEdge(BaseModel):
    """A ragged oval's edge: pulled in by up to ``raggedness`` of its radius, over noise cells.

    Attributes:
        raggedness: The most the edge is pulled in, as a share of the radius (0: smooth).
        cell_size: How many pixels one cell of the edge's noise spans.
        seed: Which noise.

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    raggedness: Annotated[float, Field(ge=0, lt=1)]
    cell_size: Annotated[float, Field(gt=0)]
    seed: int


class OvalClumps(BaseModel):
    """The darker clumps inside an oval: a pixel whose noise is above ``threshold`` is one.

    Attributes:
        cell_size: How many pixels one cell of the clumps' noise spans (smaller: finer flecks).
        threshold: The noise above which a pixel is a clump (0 to 1; higher: fewer).
        seed: Which noise.

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    cell_size: Annotated[float, Field(gt=0)]
    threshold: Annotated[float, Field(ge=0, le=1)]
    seed: int


def ellipse_distance(
    *, x: float, y: float, center: tuple[float, float], radii: tuple[float, float]
) -> float:
    """Return how far a pixel's center is from an ellipse's center, 1 on its edge.

    Returns:
        The normalized distance (below 1 inside).

    """
    across = (x + 0.5 - center[0]) / radii[0]
    down = (y + 0.5 - center[1]) / radii[1]
    return math.hypot(across, down)


def paint_ragged_oval_with_clumps(
    *, canvas: PieceCanvas, edge: OvalEdge, clumps: OvalClumps | None
) -> None:
    """Paint an oval filling the piece in the base glyph, its edge ragged, clumps inside it.

    A pixel is in the oval when its ``ellipse_distance`` from the piece's center is at most
    ``1 - edge.raggedness * noise``; a pixel in it whose clump noise is above the threshold is
    painted in the outline glyph.

    Args:
        canvas: The piece's canvas.
        edge: The oval's edge.
        clumps: The darker clumps inside it (None: none).

    """
    piece = canvas.piece
    center = (piece.width / 2, piece.height / 2)
    for y in range(piece.height):
        for x in range(piece.width):
            ragged = value_noise(x=x, y=y, cell_size=edge.cell_size, seed=edge.seed)
            if ellipse_distance(x=x, y=y, center=center, radii=center) > (
                1 - edge.raggedness * ragged
            ):
                continue
            canvas.paint(x=x, y=y, glyph=BASE_GLYPH)
            if clumps is not None and (
                value_noise(x=x, y=y, cell_size=clumps.cell_size, seed=clumps.seed)
                > clumps.threshold
            ):
                canvas.paint(x=x, y=y, glyph=OUTLINE_GLYPH)


def outline_edges(*, canvas: PieceCanvas) -> None:
    """Recolor every solid pixel on a shape's rim (an empty pixel beside it) as the outline.

    The same on every side, so the outline carries no light direction.

    Args:
        canvas: The piece's canvas: every pixel not the transparency key is solid.

    """
    piece = canvas.piece
    solid = {
        (x, y)
        for y in range(piece.height)
        for x in range(piece.width)
        if canvas.get(x=x, y=y) != TRANSPARENCY_KEY
    }
    for x, y in sorted(solid):
        if any((x + step_x, y + step_y) not in solid for step_x, step_y in NEIGHBOR_STEPS):
            canvas.paint(x=x, y=y, glyph=OUTLINE_GLYPH)


def two_color_art(*, canvas: PieceCanvas, base: RGB) -> PieceArt:
    """Return a canvas drawn in the two glyphs as its piece's art: the base and its outline.

    Args:
        canvas: The piece's canvas, painted in ``BASE_GLYPH`` and ``OUTLINE_GLYPH``.
        base: The material's color; its outline is ``outline_color(base=base)``.

    Returns:
        The art.

    """
    return canvas.art(palette={BASE_GLYPH: base, OUTLINE_GLYPH: outline_color(base=base)})


def flat_art(*, canvas: PieceCanvas, base: RGB) -> PieceArt:
    """Outline a flat shape's rim and return it as its piece's art in its two colors.

    Args:
        canvas: The piece's canvas, its solid pixels painted in ``BASE_GLYPH`` (and any inner
            detail already in ``OUTLINE_GLYPH``).
        base: The material's color.

    Returns:
        The art.

    """
    outline_edges(canvas=canvas)
    return two_color_art(canvas=canvas, base=base)
