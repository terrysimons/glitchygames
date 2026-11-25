"""Shading: the rig's art bible grown into full 8-bit+ art (the NES's whole master palette).

The rigs draw every sprite with the cast's fifteen palette characters (the art bible's
colors, a SNES sprite's budget). This pass keeps that drawing, every pixel's place and every
silhouette, and re-lights it from the upper left with finer tones:

* each ramp (skin, clothes, trousers) gains half-step tones between its own, plus a warm
  highlight above the lightest and a cool deep shadow below the darkest;
* each single color (hair, shoes, white, the headset's gray) becomes a ramp of its own, lit
  by a bevel: the rim facing the light is brighter and the rim facing away is darker;
* the outline is selective: each outline pixel takes a dark tone of the material it borders,
  lighter on the lit rim, so the figure no longer sits in one flat black line.

The bevel comes from each pixel's distance to the edge of its material (a Manhattan distance
capped at ``BEVEL_REACH``): its slope toward the lower right is the surface turned toward the
light. Hue shifts run warm in the light and cool in the shadow.

Tones are keyed by (group, half-step level) while shading, and only turned into palette glyphs
once every frame of a sprite is shaded, so one sprite shares one palette across all its frames.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Final

from pydantic import BaseModel, ConfigDict

from glitchygames.sprites.constants import CORE_SPRITE_GLYPHS
from zombies_aint_my_neighbors.art.palettes import (
    CLOTHES_RAMP,
    HAIR,
    HEADSET,
    MAGENTA,
    OLD_TRANSPARENCY_KEY_GLYPH,
    OUTLINE,
    PANTS_RAMP,
    SHOES,
    SKIN_RAMP,
    TRANSPARENT,
    WHITE,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

type Color = tuple[int, int, int]
type Grid = tuple[str, ...]
# A tone while shading: (group character, half-step level); an outline tone is
# (OUTLINE, group character, lit)
type ToneKey = tuple[str, int] | tuple[str, str, bool]

# The ramps, lit to dark, then the single colors: each is a group, named by its first character
RAMPS: Final = (SKIN_RAMP, CLOTHES_RAMP, PANTS_RAMP)
SINGLES: Final = (HAIR, SHOES, WHITE, HEADSET)
GROUP_ORDER: Final = tuple(ramp[0] for ramp in RAMPS) + SINGLES
# How far from the edge the bevel reaches, in pixels
BEVEL_REACH: Final = 3
# A ramp's tones ahead of its lightest and past its darkest, in half steps; a single's both ways
RAMP_EXTENSION: Final = 1
SINGLE_EXTENSION: Final = 2
# The shaded rim darkens this much as the lit rim lightens (small features stay readable)
_SHADE_RIM_FACTOR: Final = 0.6
# How far each half step of extension leans toward the warm light or the cool shadow
_HIGHLIGHT_STEP: Final = 0.2
_SHADOW_STEP: Final = 0.3
_WARM_LIGHT: Final[Color] = (255, 244, 208)
# The outline's blend toward the material's darkest tone, on the lit rim and elsewhere
_LIT_OUTLINE_BLEND: Final = 0.45
_DARK_OUTLINE_BLEND: Final = 0.2
_FOUR_NEIGHBOURS: Final = ((-1, 0), (1, 0), (0, -1), (0, 1))
_NINE_NEIGHBOURS: Final = tuple((dx, dy) for dy in (-1, 0, 1) for dx in (-1, 0, 1))
_OUTLINE_KEY_LENGTH: Final = 3


class ShadingStyle(BaseModel):
    """How strongly one sprite is shaded.

    Attributes:
        ramp_bevel: How far the bevel moves a ramp's tone, in whole steps (a ramp is already
            lit by the rig, so this is a nudge).
        single_bevel: The same for a single color, which only the bevel lights.
        glow: Characters that give off light (a screen, a flame, a bulb): never shaded darker
            than their own tone.
        center_weight: The weight of a ramp pixel's own tone against each neighbour's when its
            tone is smoothed (high keeps noise, such as TV static, crisp).

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    ramp_bevel: float = 0.5
    single_bevel: float = 1.0
    glow: str = ''
    center_weight: float = 3.0


DEFAULT_STYLE: Final = ShadingStyle()


def blend(*, start: Color, end: Color, amount: float) -> Color:
    """Return the color a fraction of the way from one color to another.

    Returns:
        The blended color.

    """
    red, green, blue = (
        round(from_channel + (to_channel - from_channel) * amount)
        for from_channel, to_channel in zip(start, end, strict=True)
    )
    return (red, green, blue)


def highlight(*, color: Color, half_steps: int) -> Color:
    """Return a color lit warmer and lighter by some half steps.

    Returns:
        The highlight.

    """
    return blend(start=color, end=_WARM_LIGHT, amount=min(1.0, _HIGHLIGHT_STEP * half_steps))


def shadow(*, color: Color, half_steps: int) -> Color:
    """Return a color shaded darker and cooler (toward violet) by some half steps.

    Returns:
        The shadow.

    """
    red, green, blue = color
    deep = (round(red * 0.42), round(green * 0.40), min(255, round(blue * 0.55) + 26))
    return blend(start=color, end=deep, amount=min(1.0, _SHADOW_STEP * half_steps))


def _group_ramp(*, group: str) -> str:
    """Return the characters of a group, lit to dark (a single is its one character).

    Returns:
        The ramp's characters.

    """
    return next((ramp for ramp in RAMPS if ramp[0] == group), group)


def _group_of(*, character: str) -> str:
    """Return the group a palette character belongs to (a ramp's first character).

    Returns:
        The group character (an unknown character is its own group).

    """
    return next((ramp[0] for ramp in RAMPS if character in ramp), character)


def tone_color(
    *, key: ToneKey, palette: Mapping[str, Color], style: ShadingStyle = DEFAULT_STYLE
) -> Color:
    """Return the color of a tone key.

    Args:
        key: ``(group, level)`` (a level counts half steps from the group's lightest tone) or
            ``(OUTLINE, group, lit)``.
        palette: The sprite's fifteen palette colors.
        style: How the sprite is shaded.

    Returns:
        The color.

    """
    if len(key) == _OUTLINE_KEY_LENGTH:
        _, group, lit = key
        outline = palette[OUTLINE]
        if not group:
            return outline
        darkest = palette[_group_ramp(group=str(group))[-1]]
        return blend(
            start=outline, end=darkest, amount=_LIT_OUTLINE_BLEND if lit else _DARK_OUTLINE_BLEND
        )
    group, level = key
    tones = [palette[character] for character in _group_ramp(group=group)]
    deepest = 2 * (len(tones) - 1)
    if group in style.glow:
        level = min(level, deepest)
    if level < 0:
        return highlight(color=tones[0], half_steps=-level)
    if level > deepest:
        return shadow(color=tones[-1], half_steps=level - deepest)
    lower = level // 2
    if level % 2 == 0:
        return tones[lower]
    return blend(start=tones[lower], end=tones[lower + 1], amount=0.5)


def _edge_distances(*, groups: Sequence[Sequence[str]]) -> list[list[int]]:
    """Return each pixel's distance to the edge of its group, up to ``BEVEL_REACH``.

    A pixel next to a different group (or transparency, or the outline) is at distance 1; the
    frame's own border is not an edge.

    Returns:
        Distances by row and column.

    """
    height, width = len(groups), len(groups[0])
    distances = [[BEVEL_REACH] * width for _ in range(height)]
    for y in range(height):
        for x in range(width):
            for dx, dy in _FOUR_NEIGHBOURS:
                other_x, other_y = x + dx, y + dy
                if (
                    0 <= other_x < width
                    and 0 <= other_y < height
                    and groups[other_y][other_x] != groups[y][x]
                ):
                    distances[y][x] = 1
                    break
    for forward, steps in ((True, ((-1, 0), (0, -1))), (False, ((1, 0), (0, 1)))):
        rows = range(height) if forward else reversed(range(height))
        for y in rows:
            columns = range(width) if forward else reversed(range(width))
            for x in columns:
                for dx, dy in steps:
                    other_x, other_y = x + dx, y + dy
                    if (
                        0 <= other_x < width
                        and 0 <= other_y < height
                        and groups[other_y][other_x] == groups[y][x]
                    ):
                        distances[y][x] = min(distances[y][x], distances[other_y][other_x] + 1)
    return distances


def _bevel(
    *, distances: Sequence[Sequence[int]], groups: Sequence[Sequence[str]], x: int, y: int
) -> float:
    """Return how far a pixel faces the light: 1 on the upper-left rim, -1 on the lower-right.

    Returns:
        The bevel, between -1 and 1 (the shaded rim's side only reaches ``_SHADE_RIM_FACTOR``).

    """
    height, width = len(groups), len(groups[0])

    def reading(other_x: int, other_y: int) -> int:
        if not (0 <= other_x < width and 0 <= other_y < height):
            return distances[y][x]
        return distances[other_y][other_x] if groups[other_y][other_x] == groups[y][x] else 0

    across = (reading(x + 1, y) - reading(x - 1, y)) / 2
    down = (reading(x, y + 1) - reading(x, y - 1)) / 2
    bevel = max(-1.0, min(1.0, (across + down) / 2))
    return bevel if bevel > 0 else bevel * _SHADE_RIM_FACTOR


def _smoothed_tone(
    *, characters: Sequence[Sequence[str]], x: int, y: int, center_weight: float
) -> float:
    """Return a pixel's place in its ramp averaged with its neighbours of the same group.

    Returns:
        The tone index (0 is the lightest; a fraction lies between two tones).

    """
    height, width = len(characters), len(characters[0])
    group = _group_of(character=characters[y][x])
    total = 0.0
    weight_sum = 0.0
    for dx, dy in _NINE_NEIGHBOURS:
        other_x, other_y = x + dx, y + dy
        if not (0 <= other_x < width and 0 <= other_y < height):
            continue
        other = characters[other_y][other_x]
        if _group_of(character=other) != group:
            continue
        weight = center_weight if (dx, dy) == (0, 0) else 1.0
        total += weight * _group_ramp(group=group).index(other)
        weight_sum += weight
    return total / weight_sum


def _outline_key(*, characters: Sequence[Sequence[str]], x: int, y: int) -> ToneKey:
    """Return an outline pixel's tone: its bordering material's dark tone.

    The material is the commonest group among its four neighbours (the first in
    ``GROUP_ORDER`` on a tie); the pixel is on the lit rim when transparency lies above or
    to its left.

    Returns:
        The outline tone key.

    """
    height, width = len(characters), len(characters[0])
    votes: dict[str, int] = {}
    lit = False
    for dx, dy in _FOUR_NEIGHBOURS:
        other_x, other_y = x + dx, y + dy
        other = (
            characters[other_y][other_x]
            if 0 <= other_x < width and 0 <= other_y < height
            else TRANSPARENT
        )
        if other == TRANSPARENT:
            lit = lit or (dx, dy) in {(-1, 0), (0, -1)}
        elif other != OUTLINE:
            group = _group_of(character=other)
            votes[group] = votes.get(group, 0) + 1
    best = max(votes.values(), default=0)
    group = next((candidate for candidate in GROUP_ORDER if votes.get(candidate) == best), '')
    return (OUTLINE, group if best else '', lit)


def tone_keys(*, grid: Grid, style: ShadingStyle = DEFAULT_STYLE) -> list[list[ToneKey | None]]:
    """Return a frame's tone key for every pixel (None where it is transparent).

    Returns:
        Tone keys by row and column.

    """
    characters = [list(row) for row in grid]
    groups = [[_group_of(character=character) for character in row] for row in characters]
    distances = _edge_distances(groups=groups)
    keys: list[list[ToneKey | None]] = []
    for y, row in enumerate(characters):
        key_row: list[ToneKey | None] = []
        for x, character in enumerate(row):
            if character == TRANSPARENT:
                key_row.append(None)
            elif character == OUTLINE:
                key_row.append(_outline_key(characters=characters, x=x, y=y))
            else:
                group = groups[y][x]
                ramp = _group_ramp(group=group)
                is_ramp = len(ramp) > 1
                strength = style.ramp_bevel if is_ramp else style.single_bevel
                bevel = _bevel(distances=distances, groups=groups, x=x, y=y)
                base = _smoothed_tone(
                    characters=characters, x=x, y=y, center_weight=style.center_weight
                )
                extension = RAMP_EXTENSION if is_ramp else SINGLE_EXTENSION
                level = math.floor((base - strength * bevel) * 2 + 0.5)
                key_row.append((
                    group,
                    max(-extension, min(2 * (len(ramp) - 1) + extension, level)),
                ))
        keys.append(key_row)
    return keys


def _key_order(key: ToneKey) -> tuple[int, int, int]:
    """Return a sort position for a tone key: groups in order, light to dark, then outlines.

    Returns:
        The sort key.

    """
    if len(key) == _OUTLINE_KEY_LENGTH:
        _, group, lit = key
        return (2, GROUP_ORDER.index(str(group)) if group else -1, int(lit))
    group, level = key
    return (1, GROUP_ORDER.index(group), int(level))


def shade_frames(
    *,
    frames: Mapping[str, Sequence[Grid]],
    palette: Mapping[str, Color],
    style: ShadingStyle = DEFAULT_STYLE,
) -> tuple[dict[str, tuple[Grid, ...]], dict[str, Color]]:
    """Return a sprite's frames re-lit and the one palette they now share.

    The frames keep their sizes and every transparent pixel; the palette's first glyph is the
    transparency key, and the rest are the tones used, in group and light-to-dark order (two
    tones that come out as the same color share a glyph).

    Args:
        frames: Namespace -> its frames, drawn with the fifteen palette characters.
        palette: Palette character -> color, the sprite's art bible.
        style: How strongly the sprite is shaded.

    Returns:
        The shaded frames by namespace, and the palette (glyph -> color).

    Raises:
        ValueError: If the shaded art needs more colors than the glyphs the format offers.

    """
    keyed = {
        namespace: [tone_keys(grid=grid, style=style) for grid in grids]
        for namespace, grids in frames.items()
    }
    used = sorted(
        {key for grids in keyed.values() for rows in grids for row in rows for key in row if key},
        key=_key_order,
    )
    glyphs = iter(
        character
        for character in CORE_SPRITE_GLYPHS
        if character not in {TRANSPARENT, OLD_TRANSPARENCY_KEY_GLYPH}
    )
    glyph_of_color: dict[Color, str] = {}
    glyph_of_key: dict[ToneKey, str] = {}
    for key in used:
        color = tone_color(key=key, palette=palette, style=style)
        if color not in glyph_of_color:
            glyph = next(glyphs, None)
            if glyph is None:
                message = f'the shaded art needs more colors than {len(CORE_SPRITE_GLYPHS)} glyphs'
                raise ValueError(message)
            glyph_of_color[color] = glyph
        glyph_of_key[key] = glyph_of_color[color]
    shaded = {
        namespace: tuple(
            tuple(
                ''.join(TRANSPARENT if key is None else glyph_of_key[key] for key in row)
                for row in rows
            )
            for rows in grids
        )
        for namespace, grids in keyed.items()
    }
    shaded_palette = {TRANSPARENT: MAGENTA} | {
        glyph: color for color, glyph in glyph_of_color.items()
    }
    return shaded, shaded_palette
