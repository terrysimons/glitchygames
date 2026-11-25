"""The floor light: the backdrop's floor where the fireflies fly, lit, to show their pools.

Graphics only: turning it off (``--forest-floor-light off``, or the F key) changes how the floor
looks and what lighting costs, never the game. Nothing the game reads comes from it. Off means
not lit, not absent: the patch stays in the scene, excluded from the lighting, so it draws its
stored pixels, exactly the backdrop's beneath it. The scene's sprites, their ids and every
recorded frame therefore never depend on the option; a replay shows the floor light as the
recording's option says (a replay applies the recorded options).

The backdrop is never lit (the design's 5.3: one large image, the costliest to light), so on its
own the ground never shows the fireflies' light. The floor light is cut from the backdrop: every
pixel within ``FLOOR_LIGHT_RADIUS_NATIVE`` of the area the fireflies fly in (the clearing,
``mascot_demo.firefly.CLEARING_NATIVE``; ``floor_light_text``), loaded at load time from the same
grown backdrop text
the backdrop itself is loaded from (``mascot_demo.forest.backdrop_text``: one source of truth,
never a second copy of the floor), and drawn exactly over it on ``FLOOR_LIGHT_LAYER``, above the
backdrop and below everything standing on it.

The backdrop is painted as it looks at night: lit over the scene's low ambient, a cut of it would
be far darker than the backdrop beside it (measured: (0, 26, 0) against (0, 88, 0) 100 native
pixels from the firefly). So the patch declares its own ambient (``FLOOR_LIGHT_AMBIENT``, white
at 1.0, through ``glitchygames.lighting.ambient.set_ambient``): where no light reaches it shows
the backdrop exactly as stored, and the fireflies' light only adds. Its reach,
``FLOOR_LIGHT_RADIUS_NATIVE``, is where one firefly's added light has faded to within a few levels
at the brightest throb, so its edge never shows wherever a firefly flies
(``test_the_floor_light_has_no_seam``).

**Following flying fireflies: one fixed cut, as large as their reach** (chosen 2026-11-25, with
flight). The cut is made once, at load, around the whole flight area, not around a firefly: its
pixels never change and its rect never moves, and the light moving over it is all the lighting
step sees. The alternatives cost more for the same picture:

- re-cutting a circle around each firefly as it moves loads a new sprite from text (parsing,
  building and scaling its frame) every frame it moves, for each firefly, and moves a recorded
  rect with it;
- one circle per firefly lights about 31,000 native pixels per firefly (6 fireflies: 188,000),
  each by every light (overlapping circles must agree), while the fixed cut lights its pixels
  once for every firefly together (at most the 320x180 backdrop's 57,600);
- the nearest firefly only would leave the others' pools dark.

With the fireflies flying, the lights move every frame, so the patch is relit nearly every frame
(its light key changes), at a cost that grows with its pixels times the lights. Measured at
1920x1080, mode B, per-patch lamps (2026-11-25): it adds about 3.5 ms to the lighting step's mean
with one firefly and 30 ms with six, and holds 7.9 MiB of scaled frames; turning it off
(``--forest-floor-light off``, F) is the demo's largest single saving. Flying, with the clearing as
it is, the cut is all of the 320x180 backdrop but 48 pixels in its bottom right corner for one
firefly (reach 100), and all of it for more (reach 110), so the patch is (nearly) the backdrop lit
over its own ambient, drawn over the unlit one. Standing, it is cut around the points where the
fireflies stand: for one, the pre-flight circle exactly. The jitter triage of 2026-11-25 (the
firefly flight report) found this patch's relights, each a lit-frame cache miss of about 17 ms
while a firefly flies, the cause of the frames over budget.

**Lit from light pools** (the light pool cache, 2026-11-25; ``--forest-light-pools``,
``mascot_demo.lighting_modes``): the patch is still one lit sprite in the lighting step, but by
default it is lit from light pools (``glitchygames.lighting.pools``) instead of by its quantized
light key. Each light's pool is cached by what the light is, never where it is, and placed at the
pixel corner nearest the light, so a flying firefly hits on every relight (one pool per throb
level), a relight costs about 3 ms instead of 17, and the pool follows the firefly within half a
native pixel instead of stepping up to 6 at each light-key change. Why it was relit by key before
(7474af831, "the floor light around the firefly"): the patch was one more lit sprite, its single
frame lit once per throb level and then hit in the lit-frame cache (8 entries) while the firefly
stood still. That reason holds for still lights only: a flying firefly never repeats a key.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Final

from glitchygames.lighting.lights import AmbientLight
from glitchygames.sprites.animated import TRANSPARENCY_KEY_GLYPH
from mascot_demo.forest import ForestPieceSprite, forest_piece_named, pixel_block

if TYPE_CHECKING:
    from mascot_demo.flight import FlightArea

# The patch's reach in native pixels around where the fireflies can be. One firefly: at its edge
# its light adds at most 3 levels to the floor at the brightest throb and 1 at the dimmest
# (measured at 1728x972, 1366x768 and 800x480, 2026-11-24; 80 left 6, 60 left 12), so the edge
# does not show
FLOOR_LIGHT_RADIUS_NATIVE: Final = 100
# More than one firefly: their lights add at the edge. Six fireflies, each at its home area's
# corner nearest the edge, at the brightest throb, added 7 levels at 100 and 5 at 105, and 3 at
# 110 (measured at 1366x768, 2026-11-25), so the reach is 110 for them
FLOOR_LIGHT_MANY_RADIUS_NATIVE: Final = 110
# The name the patch's text is loaded under (it comes from no file of its own), which its ambient
# declaration matches exactly
FLOOR_LIGHT_SOURCE_NAME: Final = 'backdrop.toml, the floor light'
# The patch's own ambient: the backdrop's art as stored, the firefly's light added
FLOOR_LIGHT_AMBIENT: Final = AmbientLight(intensity=1.0)
# The option's choices and its default
FLOOR_LIGHT_CHOICES: Final = ('on', 'off')
FLOOR_LIGHT_DEFAULT: Final = 'on'


def floor_light_radius(*, firefly_count: int) -> int:
    """Return the floor light's reach for a count of fireflies, in native pixels.

    Args:
        firefly_count: How many fireflies the scene has.

    Returns:
        ``FLOOR_LIGHT_RADIUS_NATIVE`` for one (the pre-flight floor light's),
        ``FLOOR_LIGHT_MANY_RADIUS_NATIVE`` for more.

    """
    return FLOOR_LIGHT_RADIUS_NATIVE if firefly_count == 1 else FLOOR_LIGHT_MANY_RADIUS_NATIVE


class FloorLightPatch(ForestPieceSprite):
    """The floor light: a lit circle of the backdrop, drawn over it (a forest piece, not an owl).

    Its ``forest_piece`` is the backdrop's, as its pixels are.
    """


def floor_light_text(
    *, text: str, area: tuple[float, float, float, float], radius: float
) -> tuple[str, int, int]:
    """Cut the pixels within a reach of a rectangle out of a static sprite file's text.

    A pixel is kept when its center is within ``radius`` of the rectangle (inside it, or that
    near its nearest edge or corner); the cut is the square around them, clipped to the art,
    every other pixel the transparency key glyph. A rectangle of no size cuts a circle.

    Args:
        text: The sprite file's text (static: the grown backdrop's).
        area: The rectangle, (left, top, right, bottom) in pixels from the art's top-left.
        radius: The reach in pixels.

    Returns:
        The cut's text, and the column and row of its top-left pixel in the art.

    """
    lines, first_row, end_row = pixel_block(text=text)
    rows = lines[first_row:end_row]
    area_left, area_top, area_right, area_bottom = area
    left = max(0, math.floor(area_left - radius))
    right = min(len(rows[0]), math.ceil(area_right + radius))
    top = max(0, math.floor(area_top - radius))
    bottom = min(len(rows), math.ceil(area_bottom + radius))

    def within_reach(*, column: int, row: int) -> bool:
        center_x, center_y = column + 0.5, row + 0.5
        outside_x = max(area_left - center_x, 0.0, center_x - area_right)
        outside_y = max(area_top - center_y, 0.0, center_y - area_bottom)
        return math.hypot(outside_x, outside_y) <= radius

    cut_rows = [
        ''.join(
            rows[row][column] if within_reach(column=column, row=row) else TRANSPARENCY_KEY_GLYPH
            for column in range(left, right)
        )
        for row in range(top, bottom)
    ]
    return '\n'.join([*lines[:first_row], *cut_rows, *lines[end_row:]]), left, top


def load_floor_light(
    *, backdrop: ForestPieceSprite, backdrop_text: str, reach_area: FlightArea, radius: float
) -> FloorLightPatch:
    """Cut the floor light from the backdrop around an area and place it over the backdrop.

    Args:
        backdrop: The scene's backdrop sprite, placed (its world position and scale).
        backdrop_text: The text the backdrop was loaded from
            (``mascot_demo.forest.backdrop_text``).
        reach_area: Where the fireflies can be, in world pixels: every flying firefly's home
            area together, or the points where they stand.
        radius: The reach around it, in native pixels (``floor_light_radius``).

    Returns:
        The patch, at the backdrop's scale, in no scene yet.

    """
    # The backdrop's piece, as its pixels are: a loop picking the backdrop by its forest_piece
    # (its name or layer) over all_sprites would catch the patch too, so look the backdrop up
    # in Game.forest_pieces, which the patch is not in
    patch = FloorLightPatch(forest_piece=forest_piece_named(name='backdrop'))
    cut_floor_light(
        patch=patch,
        backdrop=backdrop,
        backdrop_text=backdrop_text,
        reach_area=reach_area,
        radius=radius,
    )
    return patch


def cut_floor_light(
    *,
    patch: FloorLightPatch,
    backdrop: ForestPieceSprite,
    backdrop_text: str,
    reach_area: FlightArea,
    radius: float,
) -> None:
    """Cut the patch's pixels from the backdrop around an area, and place it over the backdrop.

    At load, and again in the same sprite when the fireflies start or stop flying
    (``Game.set_firefly_flight``), so its id and layer never change; only its pixels and rect do,
    as the recorded key press that caused it says.

    Args:
        patch: The patch to (re)load.
        backdrop: The scene's backdrop sprite, placed (its world position and scale).
        backdrop_text: The text the backdrop was loaded from.
        reach_area: Where the fireflies can be, in world pixels.
        radius: The reach around it, in native pixels (``floor_light_radius``).

    """
    scale = backdrop.scale
    text, left, top = floor_light_text(
        text=backdrop_text,
        area=(
            (reach_area.left - backdrop.world_x) / scale,
            (reach_area.top - backdrop.world_y) / scale,
            (reach_area.right - backdrop.world_x) / scale,
            (reach_area.bottom - backdrop.world_y) / scale,
        ),
        radius=radius,
    )
    patch.load_text(text=text, source_name=FLOOR_LIGHT_SOURCE_NAME, require_sprite_content=True)
    patch.scale = scale
    patch.world_x = backdrop.world_x + left * scale
    patch.world_y = backdrop.world_y + top * scale
    patch.base_world_y = patch.world_y + patch.rect.height
