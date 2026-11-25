"""The owls' forest: its pieces, where each stands, and the depth order of the middle layer.

The forest is authored at 320x180 native pixels (``NATIVE_FOREST_SIZE``) and drawn at the owl's
scale, centered in the window: at 1920x1080 (6x) it fills the window, at 800x480 (3x) the window
shows its middle 266x160, cropped at the edges (the design's 5.1,
plans/2026-11-24-engine-lighting-3-owl-forest.md). Where placement data is written it is in
native pixels: each piece's base, the bottom center of its frame (``FOREST_LAYOUT``).

Every piece is a world sprite (``ForestPieceSprite``, an ``AnimatedSprite`` with
``COORDINATE_SPACE = CoordinateSpace.WORLD``) the engine positions from the scene's camera. The
demo's camera never moves (no follow target, no ``camera_target``): it stays at the world's
origin, so a world position and a screen position are the same numbers
(``glitchygames.world.screen_position_for``: snapped world minus snapped camera, both 0). What
holds today, with that still camera, and only with it:

- the forest's world coordinates are screen pixels of the window, centered on it
  (``native_to_world``);
- the backdrop's margins are sized to the window as the still camera shows it
  (``backdrop_margins``);
- the owl is a screen sprite, and ``Game.owl_feet_world_y`` adds the camera's world y to its
  feet. That makes the depth comparison right for a camera at any fixed place, but it reads the
  camera's unsnapped position during ``dt_tick``, before the engine aims the camera, so a moving
  camera would leave it a frame stale.

All three wait for the part that makes the owl a world sprite and moves the camera (the larger
forest of the design's 5.1).

Layers, back to front (``LayeredDirty`` layers, ``FIXED_LAYER_OF`` then ``MIDDLE_FIRST_LAYER``):
the backdrop; the floor light cut from it where the fireflies fly (``FLOOR_LIGHT_LAYER``,
``mascot_demo.floor_light``); the far trunks; the clearing floor; then one depth-sorted layer
holding the owl, the fireflies (``mascot_demo.firefly``) and the near trunk, stump, ferns and leaf
cluster. ``depth_sort`` gives each sprite of that layer a layer of its own by the y of its base,
lowest base farthest back, run each frame after movement: the owl is drawn in front of a trunk
when its feet are below the trunk's foot, behind it when above. The engine has no depth sort;
the demo does it with the group's layers, until a second game needs one (the design's 5.1).

The demo never imports the art member (``mascot_demo_art``), which draws these pieces: it keeps
its own copy of what it needs of each (``ForestPiece``: name, layer, lit in mode A), and the art
member's tests check the copy against the art's ``FOREST_PIECES``.
"""

from __future__ import annotations

import enum
import math
import operator
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Final, Self

from pydantic import BaseModel, ConfigDict

from glitchygames.sprites import AnimatedSprite
from glitchygames.world import CoordinateSpace

if TYPE_CHECKING:
    from collections.abc import Iterable

    import pygame

# The forest's sprite files, package data read through the package's own path
FOREST_DIRECTORY: Final = Path(__file__).parent / 'sprites' / 'forest'
# The forest's size in native pixels (the 1920x1080 window at the owl's 6x)
NATIVE_FOREST_SIZE: Final = (320, 180)

# The line that opens a frame's pixels in a sprite file, and the one that closes them, as the
# engine's writer puts them (write_sprite_toml)
PIXELS_OPENING: Final = 'pixels = """'
PIXELS_CLOSING: Final = '"""'


class ForestLayer(enum.StrEnum):
    """Where a piece is drawn, back to front (the art member's ``ForestLayer``, copied)."""

    # The far trunks, canopy and mist, painted with their shading: never lit
    BACKDROP = 'backdrop'
    # The far trunks drawn in front of the backdrop
    FAR = 'far'
    # The clearing floor: moss, roots, stones
    FLOOR = 'floor'
    # The depth-sorted layer: the owl, the firefly and the near trunk, stump, ferns, leaves
    MIDDLE = 'middle'


class ForestPiece(BaseModel):
    """What the demo needs of one forest piece (its copy of the art member's ``ForestPiece``).

    Attributes:
        name: The file stem (``moss``: ``sprites/forest/moss.toml``) and the ``[sprite]`` name.
        layer: Its layer in the forest.
        lit_in_mode_a: Whether lighting mode A (``LitPolicy.OPT_IN``) lights it.

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    name: str
    layer: ForestLayer
    lit_in_mode_a: bool


# Every piece the art member builds, back to front; the art member's tests keep this copy equal
# to its FOREST_PIECES. The firefly is here for the next part, which places it with its light;
# FOREST_LAYOUT does not place it yet
FOREST_PIECES: Final[tuple[ForestPiece, ...]] = (
    ForestPiece(name='backdrop', layer=ForestLayer.BACKDROP, lit_in_mode_a=False),
    ForestPiece(name='far_trunk', layer=ForestLayer.FAR, lit_in_mode_a=False),
    ForestPiece(name='moss', layer=ForestLayer.FLOOR, lit_in_mode_a=True),
    ForestPiece(name='roots', layer=ForestLayer.FLOOR, lit_in_mode_a=True),
    ForestPiece(name='stones', layer=ForestLayer.FLOOR, lit_in_mode_a=True),
    ForestPiece(name='near_trunk', layer=ForestLayer.MIDDLE, lit_in_mode_a=True),
    ForestPiece(name='stump', layer=ForestLayer.MIDDLE, lit_in_mode_a=True),
    ForestPiece(name='fern', layer=ForestLayer.MIDDLE, lit_in_mode_a=True),
    ForestPiece(name='leaf_cluster', layer=ForestLayer.MIDDLE, lit_in_mode_a=True),
    ForestPiece(name='firefly', layer=ForestLayer.MIDDLE, lit_in_mode_a=True),
)

# The group layers, back to front: the backdrop, the floor light cut from it (between the
# backdrop and everything standing on it), the far trunks and the floor pieces. Read-only:
# process state no code may change (tests/test_process_state_guard.py)
FLOOR_LIGHT_LAYER: Final = 1
FIXED_LAYER_OF: Final = MappingProxyType({
    ForestLayer.BACKDROP: 0,
    ForestLayer.FAR: 2,
    ForestLayer.FLOOR: 3,
})
# The depth-sorted layer's sprites take the group layers from this one up, one each, by base y
MIDDLE_FIRST_LAYER: Final = 4
# The text (the owl's name, the legend) is drawn over everything: far above any middle layer
# (the middle layer takes one group layer per sprite, a dozen today)
TEXT_LAYER: Final = 1000


class PlacedPiece(BaseModel):
    """One piece standing in the forest: which piece, and where its base is.

    Attributes:
        piece_name: The piece's name (a ``FOREST_PIECES`` name).
        native_x: The x of its base, the bottom center of its frame, in the 320x180 forest.
        native_y: The y of its base: the row just below its frame's last row.

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    piece_name: str
    native_x: int
    native_y: int


# The forest's pieces and where each stands, back to front within each layer, placed by hand to
# frame the owl, which starts near the clearing's center, just above the backdrop's moonlit
# oval (near (160, 110)): its feet at about (160, 102) at 6x. The far trunks stand on the
# backdrop's tree line (rows 38 to 77, lowest at the edges); the near trunk's foot is near the
# right edge, low enough that the owl can walk above it (behind the trunk) and below it (in
# front). Every middle piece is inside the 800x480 window's view (native x 27 to 293, y 10 to
# 170), so the smallest window keeps the composition
FOREST_LAYOUT: Final[tuple[PlacedPiece, ...]] = (
    PlacedPiece(piece_name='backdrop', native_x=160, native_y=180),
    PlacedPiece(piece_name='far_trunk', native_x=44, native_y=72),
    PlacedPiece(piece_name='far_trunk', native_x=124, native_y=62),
    PlacedPiece(piece_name='far_trunk', native_x=204, native_y=66),
    PlacedPiece(piece_name='far_trunk', native_x=300, native_y=78),
    PlacedPiece(piece_name='roots', native_x=96, native_y=80),
    PlacedPiece(piece_name='roots', native_x=236, native_y=146),
    PlacedPiece(piece_name='moss', native_x=92, native_y=126),
    PlacedPiece(piece_name='moss', native_x=196, native_y=156),
    PlacedPiece(piece_name='moss', native_x=62, native_y=160),
    PlacedPiece(piece_name='stones', native_x=182, native_y=128),
    PlacedPiece(piece_name='stones', native_x=68, native_y=136),
    PlacedPiece(piece_name='stones', native_x=274, native_y=166),
    PlacedPiece(piece_name='stones', native_x=150, native_y=162),
    PlacedPiece(piece_name='leaf_cluster', native_x=84, native_y=66),
    PlacedPiece(piece_name='fern', native_x=40, native_y=130),
    PlacedPiece(piece_name='fern', native_x=282, native_y=138),
    PlacedPiece(piece_name='stump', native_x=62, native_y=158),
    PlacedPiece(piece_name='near_trunk', native_x=252, native_y=146),
)


class UnknownForestPieceError(ValueError):
    """A placed piece names no piece in ``FOREST_PIECES``."""


class ForestPieceSprite(AnimatedSprite):
    """A forest piece in the scene: an ``AnimatedSprite`` the engine positions in the world.

    Attributes:
        forest_piece: Which piece it is (its name, layer and lighting in mode A).
        world_x: The world x of its top-left (the engine places its rect from it).
        world_y: The world y of its top-left.
        base_world_y: The world y of its base (its frame's bottom edge), its depth.
        hidden: Hidden by the game (the engine's culling reads it); never set ``visible``.

    """

    COORDINATE_SPACE = CoordinateSpace.WORLD

    def __init__(
        self: Self,
        *,
        forest_piece: ForestPiece,
        groups: pygame.sprite.LayeredDirty[Any] | None = None,
    ) -> None:
        """Create an empty piece at the world's origin; ``load_forest`` loads and places it.

        Args:
            forest_piece: Which piece it is.
            groups: Passed to ``AnimatedSprite`` (None: a group of its own).

        """
        super().__init__(None, groups=groups)
        self.forest_piece = forest_piece
        self.world_x = 0.0
        self.world_y = 0.0
        self.base_world_y = 0.0
        self.hidden = False


def forest_origin(*, scale: int, window_size: tuple[int, int]) -> tuple[int, int]:
    """Return the world position of the native forest's top-left pixel, centered in the window.

    Whole pixels: when the window and the scaled forest differ by an odd number of pixels, the
    forest sits half a pixel left of (or above) the exact center.

    Args:
        scale: The owl's scale, screen pixels per native pixel.
        window_size: The window's (width, height).

    Returns:
        The (x, y) of native (0, 0).

    """
    native_width, native_height = NATIVE_FOREST_SIZE
    window_width, window_height = window_size
    return (window_width - native_width * scale) // 2, (window_height - native_height * scale) // 2


def native_to_world(
    *, native_x: int, native_y: int, scale: int, window_size: tuple[int, int]
) -> tuple[float, float]:
    """Return the world position of a point of the native forest, centered and cropped.

    The forest's center, native (160, 90), lands on the window's center (to half a pixel,
    ``forest_origin``); a window smaller than the scaled forest shows its middle, a larger one
    shows the backdrop's mirrored margins around it (``backdrop_margins``).

    Args:
        native_x: The point's x in the 320x180 forest.
        native_y: The point's y.
        scale: The owl's scale.
        window_size: The window's (width, height).

    Returns:
        The point's world (x, y); with the demo's still camera, its screen position too.

    """
    origin_x, origin_y = forest_origin(scale=scale, window_size=window_size)
    return float(origin_x + native_x * scale), float(origin_y + native_y * scale)


def backdrop_margins(*, scale: int, window_size: tuple[int, int]) -> tuple[int, int]:
    """Return the native columns and rows the backdrop needs on each side to cover the window.

    The forest is drawn at the owl's scale, the window height // 160, so a window between two
    steps shows more than 320x180 native pixels: 1366x768 is 4x, 341.5x192 native visible
    (Review Focus 1 of plans/2026-11-24-engine-lighting-3-owl-forest-implementation.md). The
    backdrop is grown by these margins, each a mirror image of the backdrop's own edge
    (``mirrored_backdrop_text``), so no column or row of the window is left uncovered and
    nothing repeats. A window the scaled forest covers needs none.

    Args:
        scale: The owl's scale.
        window_size: The window's (width, height).

    Returns:
        The (columns, rows) to add on each side.

    """
    native_width, native_height = NATIVE_FOREST_SIZE
    window_width, window_height = window_size
    origin_x, origin_y = forest_origin(scale=scale, window_size=window_size)
    # The uncovered screen pixels on each side; the right and bottom ones are the larger when
    # the difference is odd (forest_origin rounds down)
    uncovered_right = window_width - origin_x - native_width * scale
    uncovered_bottom = window_height - origin_y - native_height * scale
    return max(0, math.ceil(uncovered_right / scale)), max(0, math.ceil(uncovered_bottom / scale))


class BackdropTextError(ValueError):
    """The backdrop's sprite file lacks one frame of pixels laid out as the engine writes it."""


def mirrored_index(*, index: int, length: int) -> int:
    """Return which pixel of a row (or column) of art an index reads, reflected at its edges.

    Inside the art, the index itself; outside it, the art mirrored at each edge, then mirrored
    again at the mirror image's far edge, and so on (period ``2 * length``): with art ``abc``,
    indices -3 to 5 read ``cba abc cba``.

    Args:
        index: Any index, negative before the art, ``length`` or more after it.
        length: The art's length, at least 1.

    Returns:
        An index from 0 to ``length - 1``.

    """
    folded = index % (2 * length)
    return folded if folded < length else 2 * length - 1 - folded


def pixel_block(*, text: str) -> tuple[list[str], int, int]:
    """Find a static sprite file's pixel rows, laid out as the engine's writer lays them out.

    Args:
        text: The sprite file's text (static: its pixels in ``[sprite]``).

    Returns:
        The text's lines, the index of the first pixel row and the index just past the last.

    Raises:
        BackdropTextError: If the text has no pixels block laid out as the engine's writer
            lays it out (an opening line ``pixels = \"\"\"`` and a closing line of quotes).

    """
    lines = text.split('\n')
    if PIXELS_OPENING not in lines or PIXELS_CLOSING not in lines:
        message = 'backdrop: no pixels block laid out as the engine writes it'
        raise BackdropTextError(message)
    first_row = lines.index(PIXELS_OPENING) + 1
    return lines, first_row, lines.index(PIXELS_CLOSING, first_row)


def mirrored_backdrop_text(*, text: str, columns: int, rows: int) -> str:
    """Return the backdrop's sprite file text grown by mirror images of its own edges.

    Each row gains ``columns`` glyphs on each side and the rows gain ``rows`` rows above and
    below, read from the art reflected at its edges: the first glyph left of the art is its first
    column, the next its second, and so on. A mirror, not a repeat, so the edge of the art
    continues without a seam and nothing is seen twice side by side. A margin wider than the art
    (a 1x window far wider or taller than 16:9) reflects again at the mirror image's far edge,
    and so on, so any margin is filled and no window shows a gap (``mirrored_index``).

    Args:
        text: The backdrop's sprite file text (static: its pixels in ``[sprite]``).
        columns: Columns to add on each side (any number).
        rows: Rows to add on each side (any number).

    Returns:
        The grown text (the same text when both are 0); ``pixel_block`` refuses text with no
        pixels block laid out as the engine's writer lays it out (``BackdropTextError``).

    """
    lines, first_row, end_row = pixel_block(text=text)
    pixel_rows = lines[first_row:end_row]
    width = len(pixel_rows[0])
    pixel_rows = [
        ''.join(
            row[mirrored_index(index=index, length=width)]
            for index in range(-columns, width + columns)
        )
        for row in pixel_rows
    ]
    height = len(pixel_rows)
    pixel_rows = [
        pixel_rows[mirrored_index(index=index, length=height)]
        for index in range(-rows, height + rows)
    ]
    return '\n'.join([*lines[:first_row], *pixel_rows, *lines[end_row:]])


def forest_piece_named(*, name: str) -> ForestPiece:
    """Return the piece of that name.

    Returns:
        The piece.

    Raises:
        UnknownForestPieceError: If no piece in ``FOREST_PIECES`` has that name.

    """
    for piece in FOREST_PIECES:
        if piece.name == name:
            return piece
    message = f'no forest piece is named {name!r}'
    raise UnknownForestPieceError(message)


def backdrop_text(*, scale: int, window_size: tuple[int, int]) -> str:
    """Return the backdrop's sprite file text grown by its mirrored margins for the window.

    The one source of the backdrop's pixels in the scene: the backdrop is loaded from it, and
    the floor light is cut from it (``mascot_demo.floor_light``).

    Args:
        scale: The owl's scale.
        window_size: The window's (width, height).

    Returns:
        The text (the committed file's when the scaled forest covers the window).

    """
    columns, rows = backdrop_margins(scale=scale, window_size=window_size)
    text = (FOREST_DIRECTORY / 'backdrop.toml').read_text(encoding='utf-8')
    return mirrored_backdrop_text(text=text, columns=columns, rows=rows)


def load_forest(*, scale: int, window_size: tuple[int, int]) -> list[ForestPieceSprite]:
    """Load every piece of ``FOREST_LAYOUT`` as a world sprite at the owl's scale, placed.

    Each piece is loaded from its sprite file and stands with its base on its native base,
    mapped by ``native_to_world``. The backdrop is grown by its mirrored margins first
    (``backdrop_margins``), so it covers the whole window at any size. Every piece draws as
    stored: nothing is lit or tinted here.

    Args:
        scale: The owl's scale.
        window_size: The window's (width, height).

    Returns:
        The pieces in ``FOREST_LAYOUT``'s order, in no scene yet; each carries its
        ``forest_piece``, and the caller puts it on its layer (``group_layer_of``).

    """
    _, margin_rows = backdrop_margins(scale=scale, window_size=window_size)
    pieces: list[ForestPieceSprite] = []
    for placed in FOREST_LAYOUT:
        forest_piece = forest_piece_named(name=placed.piece_name)
        path = FOREST_DIRECTORY / f'{forest_piece.name}.toml'
        below_base = 0
        if forest_piece.layer is ForestLayer.BACKDROP:
            text = backdrop_text(scale=scale, window_size=window_size)
            # The bottom margin hangs below the backdrop's base
            below_base = margin_rows * scale
        else:
            text = path.read_text(encoding='utf-8')
        sprite = ForestPieceSprite(forest_piece=forest_piece)
        sprite.load_text(text=text, source_name=path.name, require_sprite_content=True)
        sprite.scale = scale
        base_x, base_y = native_to_world(
            native_x=placed.native_x,
            native_y=placed.native_y,
            scale=scale,
            window_size=window_size,
        )
        sprite.world_x = base_x - sprite.rect.width // 2
        sprite.world_y = base_y + below_base - sprite.rect.height
        sprite.base_world_y = base_y
        pieces.append(sprite)
    return pieces


def group_layer_of(*, forest_piece: ForestPiece) -> int:
    """Return the group layer a piece is added on.

    A middle piece starts on the middle layer's first layer; ``depth_sort`` then gives it its
    own.

    Returns:
        The layer: its fixed layer's (``FIXED_LAYER_OF``), or ``MIDDLE_FIRST_LAYER``.

    """
    if forest_piece.layer is ForestLayer.MIDDLE:
        return MIDDLE_FIRST_LAYER
    return FIXED_LAYER_OF[forest_piece.layer]


def depth_sort(
    *,
    group: pygame.sprite.LayeredDirty[Any],
    sprites_and_base_y: Iterable[tuple[AnimatedSprite, float]],
) -> None:
    """Give each sprite of the middle layer its own group layer, by the world y of its base.

    The lowest base (the farthest back) takes ``MIDDLE_FIRST_LAYER``, the next the layer above,
    and so on, so a sprite whose base is lower on the screen is drawn in front. Sprites with the
    same base keep the order given: the later is in front (the demo gives the owl last, so the
    owl standing exactly on a trunk's foot line is drawn in front of it). A sprite already on
    its layer is left alone (``change_layer`` moves it in the group's list and marks it dirty).

    Args:
        group: The scene's sprite group, holding every sprite given.
        sprites_and_base_y: Each middle-layer sprite with the world y of its base (its feet,
            a trunk's foot: the bottom edge of what stands on the ground).

    """
    ordered = sorted(sprites_and_base_y, key=operator.itemgetter(1))
    for rank, (sprite, _) in enumerate(ordered):
        layer = MIDDLE_FIRST_LAYER + rank
        if group.get_layer_of_sprite(sprite) != layer:
            group.change_layer(sprite, layer)
