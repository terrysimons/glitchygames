"""The firefly: a glowing body seen from above, its wings flickering on two frames.

The design's 5.2: a 5x5 sprite, drawn at the owl's scale, with a two-frame wing flicker. Its body
is three pixels down the middle column, in light yellow-greens from the NES palette
(``FIREFLY_GLOW_COLORS``): the head in the deeper one, the lantern (the abdomen) in the paler,
brighter one. A halo of dimmer green (``HALO_COLOR``, darker than the body, lighter than the
wings) surrounds the lantern on its other three sides, so the glow spreads a pixel past the body
without making the firefly bigger (the owner, 2026-11-24: a halo, small, a firefly and not a
lamp). Halo around the lantern only, the part of a firefly that glows: a ring around the head
too would sit where the raised wings are. The demo declares the body's and the halo's colors
emissive (``glitchygames.lighting.materials.set_emissive``), so they stay bright whatever the
light; the demo holds its own copy of the constant, since it never imports this member. The
wings are one gray pixel each side of the body: raised above the head in a V in the first frame,
spread level with the lantern, past the halo, in the second. They are the darker gray
(124, 124, 124): a light gray goes near white under the firefly's own light and competes with
the glow.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from mascot_demo_art.forest.pieces import (
    GRAY,
    LIGHT_GREEN,
    PALE_YELLOW_GREEN,
    YELLOW_GREEN,
    PieceAnimation,
    PieceCanvas,
)

if TYPE_CHECKING:
    from mascot_demo_art.forest.pieces import Cell, ForestPiece

# The body's colors, head first, and the halo's dimmer green
FIREFLY_BODY_COLORS: Final[tuple[tuple[int, int, int], ...]] = (YELLOW_GREEN, PALE_YELLOW_GREEN)
HALO_COLOR: Final = LIGHT_GREEN
# Every glowing color, the body's then the halo's: what the demo declares emissive
FIREFLY_GLOW_COLORS: Final[tuple[tuple[int, int, int], ...]] = (*FIREFLY_BODY_COLORS, HALO_COLOR)
# The animation's name in the sprite file, and the seconds each frame shows
FLICKER_NAMESPACE: Final = 'flicker'
FLICKER_FRAME_INTERVAL: Final = 0.1
# The glyphs: the head, the lantern, the halo and the wings
HEAD_GLYPH: Final = 'h'
LANTERN_GLYPH: Final = 'l'
HALO_GLYPH: Final = 'g'
WING_GLYPH: Final = 'w'
# The body: the head above the two lantern pixels, down the middle column
HEAD_CELL: Final[Cell] = (2, 1)
LANTERN_CELLS: Final[tuple[Cell, ...]] = ((2, 2), (2, 3))
# The halo: the lantern's neighbors left, right and below (above it is the head)
HALO_CELLS: Final[tuple[Cell, ...]] = ((1, 2), (3, 2), (1, 3), (3, 3), (2, 4))
# Each frame's two wing pixels: raised above the head in a V, then spread level with the lantern
WING_CELLS_BY_FRAME: Final[tuple[tuple[Cell, ...], ...]] = (
    ((1, 0), (3, 0)),
    ((0, 2), (4, 2)),
)


def draw_firefly(*, piece: ForestPiece) -> PieceAnimation:
    """Draw the firefly's flicker: the same glowing body, the wings in a new place each frame.

    Args:
        piece: The firefly piece (5x5).

    Returns:
        Its animation.

    """
    frames: list[tuple[str, ...]] = []
    for wing_cells in WING_CELLS_BY_FRAME:
        canvas = PieceCanvas(piece=piece)
        canvas.paint(x=HEAD_CELL[0], y=HEAD_CELL[1], glyph=HEAD_GLYPH)
        for x, y in LANTERN_CELLS:
            canvas.paint(x=x, y=y, glyph=LANTERN_GLYPH)
        for x, y in HALO_CELLS:
            canvas.paint(x=x, y=y, glyph=HALO_GLYPH)
        for x, y in wing_cells:
            canvas.paint(x=x, y=y, glyph=WING_GLYPH)
        frames.append(tuple(canvas.rows()))
    palette = {
        HEAD_GLYPH: YELLOW_GREEN,
        LANTERN_GLYPH: PALE_YELLOW_GREEN,
        HALO_GLYPH: HALO_COLOR,
        WING_GLYPH: GRAY,
    }
    return PieceAnimation(
        namespace=FLICKER_NAMESPACE,
        frame_interval=FLICKER_FRAME_INTERVAL,
        frames=tuple(frames),
        palette=tuple(sorted(palette.items())),
    )
