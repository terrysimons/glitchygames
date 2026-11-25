"""The floor light: the backdrop's floor around the firefly, lit, so the ground shows its pool.

Graphics only: turning it off (``--forest-floor-light off``, or the F key) changes how the floor
looks and what lighting costs, never the game. Nothing the game reads comes from it. Off means
not lit, not absent: the patch stays in the scene, excluded from the lighting, so it draws its
stored pixels, exactly the backdrop's beneath it. The scene's sprites, their ids and every
recorded frame therefore never depend on the option; a replay shows the floor light as the
recording's option says (a replay applies the recorded options).

The backdrop is never lit (the design's 5.3: one large image, the costliest to light), so on its
own the ground never shows the firefly's light. The floor light is a circle cut from the backdrop
around the firefly (``floor_light_text``), loaded at load time from the same grown backdrop text
the backdrop itself is loaded from (``mascot_demo.forest.backdrop_text``: one source of truth,
never a second copy of the floor), and drawn exactly over it on ``FLOOR_LIGHT_LAYER``, above the
backdrop and below everything standing on it.

The backdrop is painted as it looks at night: lit over the scene's low ambient, a cut of it would
be far darker than the backdrop beside it (measured: (0, 26, 0) against (0, 88, 0) 100 native
pixels from the firefly). So the patch declares its own ambient (``FLOOR_LIGHT_AMBIENT``, white
at 1.0, through ``glitchygames.lighting.ambient.set_ambient``): where no light reaches it shows
the backdrop exactly as stored, and the firefly's light only adds. Its radius,
``FLOOR_LIGHT_RADIUS_NATIVE``, is where the added light has faded to within a few levels at the
brightest throb, so its edge never shows (``test_the_floor_light_has_no_seam``).

The patch is one more lit sprite: its single frame is lit once per throb level and then hit in
the lit-frame cache (8 entries); it is cut once, at the firefly's place, so it does not follow a
firefly that flies (a later part, with flight).
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Final

from glitchygames.lighting.lights import AmbientLight
from glitchygames.sprites.animated import TRANSPARENCY_KEY_GLYPH
from mascot_demo.forest import ForestPieceSprite, forest_piece_named, pixel_block

if TYPE_CHECKING:
    from mascot_demo.firefly import Firefly

# The patch's radius in native pixels around the firefly. At its edge the firefly's light adds
# at most 3 levels to the floor at the brightest throb and 1 at the dimmest (measured at 1728x972,
# 1366x768 and 800x480, 2026-11-24; 80 left 6, 60 left 12), so the edge does not show
FLOOR_LIGHT_RADIUS_NATIVE: Final = 100
# The name the patch's text is loaded under (it comes from no file of its own), which its ambient
# declaration matches exactly
FLOOR_LIGHT_SOURCE_NAME: Final = 'backdrop.toml, the floor light'
# The patch's own ambient: the backdrop's art as stored, the firefly's light added
FLOOR_LIGHT_AMBIENT: Final = AmbientLight(intensity=1.0)
# The option's choices and its default
FLOOR_LIGHT_CHOICES: Final = ('on', 'off')
FLOOR_LIGHT_DEFAULT: Final = 'on'


class FloorLightPatch(ForestPieceSprite):
    """The floor light: a lit circle of the backdrop, drawn over it (a forest piece, not an owl).

    Its ``forest_piece`` is the backdrop's, as its pixels are.
    """


def floor_light_text(
    *, text: str, center_column: float, center_row: float, radius: float
) -> tuple[str, int, int]:
    """Cut a circle of pixels out of a static sprite file's text, the rest made transparent.

    The circle's pixels are those whose centers are within ``radius`` of the center; the cut is
    the square around it, clipped to the art, every pixel outside the circle the transparency
    key glyph.

    Args:
        text: The sprite file's text (static: the grown backdrop's).
        center_column: The circle's center, in pixels from the art's left edge.
        center_row: The circle's center, in pixels from the art's top edge.
        radius: The circle's radius in pixels.

    Returns:
        The cut's text, and the column and row of its top-left pixel in the art.

    """
    lines, first_row, end_row = pixel_block(text=text)
    rows = lines[first_row:end_row]
    left = max(0, math.floor(center_column - radius))
    right = min(len(rows[0]), math.ceil(center_column + radius))
    top = max(0, math.floor(center_row - radius))
    bottom = min(len(rows), math.ceil(center_row + radius))
    cut_rows = [
        ''.join(
            rows[row][column]
            if math.hypot(column + 0.5 - center_column, row + 0.5 - center_row) <= radius
            else TRANSPARENCY_KEY_GLYPH
            for column in range(left, right)
        )
        for row in range(top, bottom)
    ]
    return '\n'.join([*lines[:first_row], *cut_rows, *lines[end_row:]]), left, top


def load_floor_light(
    *, backdrop: ForestPieceSprite, backdrop_text: str, firefly: Firefly
) -> FloorLightPatch:
    """Cut the floor light from the backdrop around the firefly and place it over the backdrop.

    Args:
        backdrop: The scene's backdrop sprite, placed (its world position and scale).
        backdrop_text: The text the backdrop was loaded from
            (``mascot_demo.forest.backdrop_text``).
        firefly: The firefly, whose body is the circle's center.

    Returns:
        The patch, at the backdrop's scale, in no scene yet.

    """
    scale = backdrop.scale
    text, left, top = floor_light_text(
        text=backdrop_text,
        center_column=(firefly.body.world_x - backdrop.world_x) / scale,
        center_row=(firefly.body.world_y - backdrop.world_y) / scale,
        radius=FLOOR_LIGHT_RADIUS_NATIVE,
    )
    # The backdrop's piece, as its pixels are: a loop picking the backdrop by its forest_piece
    # (its name or layer) over all_sprites would catch the patch too, so look the backdrop up
    # in Game.forest_pieces, which the patch is not in
    patch = FloorLightPatch(forest_piece=forest_piece_named(name='backdrop'))
    patch.load_text(text=text, source_name=FLOOR_LIGHT_SOURCE_NAME, require_sprite_content=True)
    patch.scale = scale
    patch.world_x = backdrop.world_x + left * scale
    patch.world_y = backdrop.world_y + top * scale
    patch.base_world_y = patch.world_y + patch.rect.height
    return patch
