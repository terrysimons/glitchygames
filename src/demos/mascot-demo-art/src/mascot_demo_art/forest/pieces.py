"""The forest's pieces: what each one is, the canvas it is drawn on and the art it gives.

A ``ForestPiece`` names a piece (its file stem), its size in native pixels, its layer in the
forest and whether mode A lights it (the design's 5.3: the backdrop is never lit, nor in mode A
the far trunk; the floor, the near pieces and the firefly are). ``FOREST_PIECES`` lists every
piece the build writes. Each piece is drawn on a ``PieceCanvas`` in its own coordinates, (0, 0)
its top-left pixel, and its drawing gives a ``PieceArt`` (its rows of glyphs and the color of each
glyph) or, for a piece that moves (the firefly), a ``PieceAnimation`` (its frames).

The colors are the NES palette's as the engine lists them (``glitchygames/color/resources/
nes.palette``), with the magenta transparency key: the forest is 8-bit+ art (the NES's 64-color
master palette), and a test keeps every piece's colors in that palette.
"""

from __future__ import annotations

import enum
from typing import Annotated, Final

from pydantic import BaseModel, ConfigDict, Field

from mascot_demo_art.drawing.canvas import Canvas, CanvasSettings
from mascot_demo_art.owl_sprite import FIGURE_SIZE, TRANSPARENCY_KEY, OwlFrame

type Cell = tuple[int, int]
type RGB = tuple[int, int, int]

# The magenta transparency key's color
KEY_COLOR: Final[RGB] = (255, 0, 255)

# The NES palette colors the forest paints with (nes.palette's entry number in each comment)
BLACK: Final[RGB] = (0, 0, 0)  # 11
DEEP_TEAL: Final[RGB] = (0, 64, 88)  # 27
DARK_GREEN: Final[RGB] = (0, 88, 0)  # 43
GREEN: Final[RGB] = (0, 104, 0)  # 8
MOSS_GREEN: Final[RGB] = (0, 184, 0)  # 35
TEAL: Final[RGB] = (0, 136, 136)  # 17
TAN: Final[RGB] = (252, 160, 68)  # 30
LIGHT_GRAY: Final[RGB] = (188, 188, 188)  # 31
GRAY: Final[RGB] = (124, 124, 124)  # 1
RED_BROWN: Final[RGB] = (168, 16, 0)  # 23
LEAF_GREEN: Final[RGB] = (0, 168, 0)  # 16
SEA_GREEN: Final[RGB] = (0, 168, 68)  # 18
YELLOW_GREEN: Final[RGB] = (184, 248, 24)  # 19
PALE_YELLOW_GREEN: Final[RGB] = (216, 248, 120)  # 20
LIGHT_GREEN: Final[RGB] = (88, 216, 84)  # 32


class ForestLayer(enum.StrEnum):
    """Where a piece is drawn, back to front (the design's 5.1)."""

    # The far trunks, canopy and mist, painted with their shading: never lit
    BACKDROP = 'backdrop'
    # The far trunks drawn in front of the backdrop
    FAR = 'far'
    # The clearing floor: moss, roots, stones
    FLOOR = 'floor'
    # The depth-sorted layer: the owl, the firefly and the near trunks, stump and ferns
    MIDDLE = 'middle'


class ForestPiece(BaseModel):
    """One of the forest's pieces: its file stem, size, layer and whether mode A lights it.

    Attributes:
        name: The file stem (``moss``: ``sprites/forest/moss.toml``) and the ``[sprite]`` name.
        width: Its width in native pixels.
        height: Its height in native pixels.
        lit_in_mode_a: Whether mode A (``LitPolicy.OPT_IN``) lights it.
        layer: Its layer in the forest.

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    name: str
    width: Annotated[int, Field(gt=0)]
    height: Annotated[int, Field(gt=0)]
    lit_in_mode_a: bool
    layer: ForestLayer


class PieceArt(BaseModel):
    """A piece's drawing: its rows of glyphs, top to bottom, and each glyph's color.

    Attributes:
        rows: The rows (the piece's ``height`` rows of ``width`` glyphs).
        palette: (glyph, (red, green, blue)) pairs, sorted by glyph (pairs, not a dict, so the
            frozen model holds nothing mutable). The writer adds the transparency key's magenta
            (``KEY_COLOR``), which every piece's file holds, used or not, as the owls' do.

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    rows: tuple[str, ...]
    palette: tuple[tuple[str, RGB], ...]


class PieceAnimation(BaseModel):
    """A moving piece's drawing: one looping animation's frames, and each glyph's color.

    Attributes:
        namespace: The animation's name in the sprite file (the firefly's ``flicker``).
        frame_interval: Seconds each frame shows.
        frames: The frames, each the piece's ``height`` rows of ``width`` glyphs.
        palette: (glyph, (red, green, blue)) pairs, sorted by glyph, as ``PieceArt``'s.

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    namespace: str
    frame_interval: Annotated[float, Field(gt=0)]
    frames: Annotated[tuple[tuple[str, ...], ...], Field(min_length=1)]
    palette: tuple[tuple[str, RGB], ...]


BACKDROP: Final = ForestPiece(
    name='backdrop', width=320, height=180, lit_in_mode_a=False, layer=ForestLayer.BACKDROP
)
MOSS: Final = ForestPiece(
    name='moss', width=32, height=12, lit_in_mode_a=True, layer=ForestLayer.FLOOR
)
ROOTS: Final = ForestPiece(
    name='roots', width=24, height=8, lit_in_mode_a=True, layer=ForestLayer.FLOOR
)
STONES: Final = ForestPiece(
    name='stones', width=8, height=6, lit_in_mode_a=True, layer=ForestLayer.FLOOR
)
# The full-height trunks stand in front of the backdrop's tree line. The far one is lit only in
# mode B (in mode A it carries the night tint); the near one stands among the owl and the props,
# as tall as the forest (180), so its top is above the window wherever its foot is
FAR_TRUNK: Final = ForestPiece(
    name='far_trunk', width=16, height=96, lit_in_mode_a=False, layer=ForestLayer.FAR
)
NEAR_TRUNK: Final = ForestPiece(
    name='near_trunk', width=16, height=180, lit_in_mode_a=True, layer=ForestLayer.MIDDLE
)
STUMP: Final = ForestPiece(
    name='stump', width=24, height=20, lit_in_mode_a=True, layer=ForestLayer.MIDDLE
)
FERN: Final = ForestPiece(
    name='fern', width=24, height=16, lit_in_mode_a=True, layer=ForestLayer.MIDDLE
)
LEAF_CLUSTER: Final = ForestPiece(
    name='leaf_cluster', width=32, height=24, lit_in_mode_a=True, layer=ForestLayer.MIDDLE
)
FIREFLY: Final = ForestPiece(
    name='firefly', width=5, height=5, lit_in_mode_a=True, layer=ForestLayer.MIDDLE
)
# Every piece the build writes, back to front (the middle layer is depth-sorted in the demo)
FOREST_PIECES: Final[tuple[ForestPiece, ...]] = (
    BACKDROP,
    FAR_TRUNK,
    MOSS,
    ROOTS,
    STONES,
    NEAR_TRUNK,
    STUMP,
    FERN,
    LEAF_CLUSTER,
    FIREFLY,
)


class PieceCanvas:
    """The shared owl ``Canvas``, addressed in a piece's own coordinates and cropped to it.

    The owls' canvas holds an ``OwlFrame``, at least ``FIGURE_SIZE`` (32) pixels each way with
    even sides, so a smaller or odd-sized piece (moss is 32x12, stones 8x6) is drawn on a frame
    grown to fit, its top-left at the frame's first pixel: (0, 0) is the piece's top-left, and
    ``rows()`` gives just the piece. A paint past the piece lands in the grown margin and is
    cropped away; ``get`` reads the key there, as the canvas does outside itself.
    """

    def __init__(self, *, piece: ForestPiece) -> None:
        """Start with every pixel the transparency key.

        Args:
            piece: The piece drawn on it.

        """
        self.piece = piece
        frame = OwlFrame(
            width=max(FIGURE_SIZE, piece.width + piece.width % 2),
            height=max(FIGURE_SIZE, piece.height + piece.height % 2),
        )
        self.canvas = Canvas(
            settings=CanvasSettings(frame=frame, transparency_key=TRANSPARENCY_KEY)
        )
        low_x, _, low_y, _ = frame.bounds()
        self.origin: Cell = (low_x, low_y)

    def contains(self, *, x: int, y: int) -> bool:
        """Return whether a pixel is in the piece.

        Returns:
            True for a pixel in the piece.

        """
        return 0 <= x < self.piece.width and 0 <= y < self.piece.height

    def get(self, *, x: int, y: int) -> str:
        """Return the glyph at a piece pixel (the key outside the piece).

        Returns:
            The glyph.

        """
        if not self.contains(x=x, y=y):
            return TRANSPARENCY_KEY
        origin_x, origin_y = self.origin
        return self.canvas.get(x=x + origin_x, y=y + origin_y)

    def paint(self, *, x: int, y: int, glyph: str) -> None:
        """Paint a piece pixel; one outside the piece is cropped away."""
        origin_x, origin_y = self.origin
        self.canvas.paint(x=x + origin_x, y=y + origin_y, glyph=glyph)

    def line(self, *, start: Cell, end: Cell, glyph: str) -> None:
        """Paint a straight line of pixels from ``start`` to ``end``, both included."""
        origin_x, origin_y = self.origin
        self.canvas.line(
            start=(start[0] + origin_x, start[1] + origin_y),
            end=(end[0] + origin_x, end[1] + origin_y),
            glyph=glyph,
        )

    def rows(self) -> list[str]:
        """Return the piece's rows of glyphs, top to bottom.

        Returns:
            The rows.

        """
        return [row[: self.piece.width] for row in self.canvas.rows()[: self.piece.height]]

    def art(self, *, palette: dict[str, RGB]) -> PieceArt:
        """Return the drawing as the piece's art.

        Args:
            palette: Each drawn glyph's color.

        Returns:
            The art.

        """
        return PieceArt(rows=tuple(self.rows()), palette=tuple(sorted(palette.items())))
