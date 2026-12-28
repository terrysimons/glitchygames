"""The forest's three lamps: a candle, a lamp and an ember, each lit by its own cast-light grid.

They show how a sprite's per-pixel cast-light grid becomes light (``mascot_demo.light_combine``),
side by side on the clearing floor below the owl's starting place, so the three ways of combining
lit pixels (the ``--light-combine`` option, the C key) can be compared on one screen:

- **The candle** (3x5): one lit pixel, its flame, at ``D``. One light in every way of combining.
- **The lamp** (5x7): a 3x3 bulb, every pixel at ``D``. ``per-pixel`` makes 9 lights, adding to
  9 times the candle's; ``per-patch`` one light as bright as the candle's; ``patch-average`` one
  light as bright as all nine together.
- **The ember** (5x5): a white-hot core at ``D`` in a ring of four at ``4``. ``per-pixel`` makes
  5 lights; ``per-patch`` one at ``D``; ``patch-average`` one at the five's sum (29 levels).

Each lamp's art and light grid are kept here, in code (``LampDesign``): the sprite format does
not carry a ``light`` grid yet (the sprite light-data plan, 2.9), so the art is built from the
design as sprite-file text (``lamp_sprite_text``) and loaded through the engine's text loader,
and the light grid stays beside it. The grid is the frame's size (checked at load).

**The lights.** Each emitter of a lamp's grid (``light_combine.emitters_of_grid``, brightness
scale ``BRIGHTNESS_SCALE``) is a ``PointLight`` at the lamp's world position plus the emitter's
sprite-space position times the scale (``lamp_point_lights``), so the lights follow the sprite
wherever it is; the scene rebuilds them whenever a lamp moves (``Game.scene_light_set``). Each
light is ``LAMP_LIGHT_HEIGHT_NATIVE`` (8) native pixels above the play plane, with a minimum
distance of ``LAMP_LIGHT_MINIMUM_DISTANCE_NATIVE`` (4, the firefly's), in the warm
``LAMP_LIGHT_COLOR``, and falls off by today's inverse square. 8 is a sixth of the firefly's 48:
a lamp standing on the floor lights a tight pool around itself, not the whole clearing (on the
flat floor, the falloff times the angle goes as (height / distance) cubed).

**The floor light.** The ground shows light only through the floor light, the backdrop lit
within 100 native pixels of the clearing the fireflies fly in (``mascot_demo.floor_light``), so
the lamps stand inside it, below the owl's starting place, and their pools land on its ground.
Its edge must not show (``test_the_floor_light_has_no_seam``, within 4 levels): the inverse
square never reaches zero, so each lamp's light is low and the lamps stand near enough to the
clearing that even the brightest light, the lamp's under ``patch-average`` (all nine bulb pixels
in one light, 15.6), has faded out before the edge. At height 12, with the lamps lower and
farther apart (bases at native x 112 to 208, y 136 to 140), the edge of the floor light of then
(a circle around one still firefly at (136, 78)) showed by up to 58 levels (measured
2026-11-25); at 8, where they stand now, it stays within the 4. The glowing
pixels (the flame, the bulb, the ember) are declared emissive by the scene, so they show as drawn
whatever the light.

Presentation (the lighting master plan's 5.8b): the lamps are always in the scene, and the way of
combining changes their lights only, so no sprite's rect, visibility or draw order depends on it.
They stand on the floor layer, under everything standing on it, and take the lighting mode like
the owl: lit in A and B, drawn as stored in Off (which has no lights, so they cast none).
"""

from __future__ import annotations

from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Final, Self

from pydantic import BaseModel, ConfigDict

from glitchygames.lighting.lights import PointLight
from glitchygames.sprites import AnimatedSprite
from glitchygames.sprites.sprite_toml import toml_basic_string
from glitchygames.world import CoordinateSpace
from mascot_demo.forest import native_to_world
from mascot_demo.light_combine import (
    BRIGHTNESS_SCALE,
    CASTS_NOTHING_GLYPH,
    Emitter,
    LightCombine,
    emitters_of_grid,
    grid_levels,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    import pygame

# The lights' height above the play plane and their minimum distance, in native pixels (world
# pixels: times the scale), and their sRGB color: a warm lamplight
LAMP_LIGHT_HEIGHT_NATIVE: Final = 8
LAMP_LIGHT_MINIMUM_DISTANCE_NATIVE: Final = 4
LAMP_LIGHT_COLOR: Final[tuple[int, int, int]] = (255, 196, 120)
# The sprite format's transparency key, drawn where a lamp's art has nothing
TRANSPARENT_COLOR: Final[tuple[int, int, int]] = (255, 0, 255)


class LampGridError(ValueError):
    """A lamp's light grid is not the size of its frame, or its art uses an undeclared glyph."""


class LampDesign(BaseModel):
    """One lamp: its art, its cast-light grid, the colors that glow, and where it stands.

    Attributes:
        name: Its name, the ``[sprite]`` name and the source its text is loaded as.
        pixels: Its frame's rows, one glyph per pixel (``█``: nothing).
        colors: Each glyph with its sRGB color (``█`` is the transparency key, added for every
            lamp).
        light: Its cast-light grid, the frame's size: ``0``-``F`` per pixel, ``█`` casts nothing.
        glowing: The glyphs whose colors glow (declared emissive).
        native_x: The x of its base, the bottom center of its frame, in the 320x180 forest.
        native_y: The y of its base: the row just below its frame's last row.

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    name: str
    pixels: tuple[str, ...]
    colors: tuple[tuple[str, tuple[int, int, int]], ...]
    light: str
    glowing: tuple[str, ...]
    native_x: int
    native_y: int


# The three lamps, left to right below the owl's starting place (its feet near native (160,
# 102), its name below them), 26 and 36 native pixels apart (the candle just right of the moss
# at (92, 126)), each 4 native pixels below the fireflies' clearing (its bottom edge at y 120),
# so their pools fall inside the floor light (the module's docstring)
LAMPS: Final[tuple[LampDesign, ...]] = (
    LampDesign(
        name='candle',
        pixels=('█f█', '█w█', '█w█', '█w█', 'bbb'),
        colors=(('f', (255, 200, 64)), ('w', (236, 228, 200)), ('b', (120, 96, 72))),
        light='█D█\n███\n███\n███\n███',
        glowing=('f',),
        native_x=110,
        native_y=124,
    ),
    LampDesign(
        name='lamp',
        pixels=('██h██', '█yyy█', '█yyy█', '█yyy█', '██h██', '██p██', '█ppp█'),
        colors=(('h', (60, 60, 72)), ('y', (255, 232, 140)), ('p', (88, 88, 104))),
        light='█████\n█DDD█\n█DDD█\n█DDD█\n█████\n█████\n█████',
        glowing=('y',),
        native_x=136,
        native_y=124,
    ),
    LampDesign(
        name='ember',
        pixels=('██o██', '█oyo█', 'oyWyo', '█oyo█', '██o██'),
        colors=(('o', (232, 96, 24)), ('y', (255, 200, 48)), ('W', (255, 248, 224))),
        light='█████\n██4██\n█4D4█\n██4██\n█████',
        glowing=('o', 'y', 'W'),
        native_x=172,
        native_y=124,
    ),
)


def lamp_sprite_text(*, design: LampDesign) -> str:
    """Return a lamp's art as the text of a static sprite file (the format the engine loads).

    Args:
        design: The lamp.

    Returns:
        The text: the version header, ``[sprite]`` with its pixels, and each glyph's color.

    Raises:
        LampGridError: If the light grid is not the frame's size, or a pixel's glyph has no
            color.

    """
    light_rows = grid_levels(grid=design.light)
    if (len(light_rows), len(light_rows[0]) if light_rows else 0) != (
        len(design.pixels),
        len(design.pixels[0]),
    ):
        message = f'{design.name}: its light grid is not the size of its frame'
        raise LampGridError(message)
    colors = {**dict(design.colors), CASTS_NOTHING_GLYPH: TRANSPARENT_COLOR}
    undeclared = {glyph for row in design.pixels for glyph in row} - colors.keys()
    if undeclared:
        message = f'{design.name}: no color for {"".join(sorted(undeclared))}'
        raise LampGridError(message)
    lines = [
        '[glitchygames]',
        'kind = "sprite"',
        'version = 1',
        '',
        '[sprite]',
        f'name = {toml_basic_string(design.name)}',
        'profile = "8-bit+"',
        'pixels = """',
        *design.pixels,
        '"""',
        '',
        '[colors]',
    ]
    for glyph, (red, green, blue) in colors.items():
        lines.extend([
            f'[colors.{toml_basic_string(glyph)}]',
            f'red = {red}',
            f'green = {green}',
            f'blue = {blue}',
        ])
    return '\n'.join(lines) + '\n'


def glowing_colors(*, design: LampDesign) -> tuple[tuple[int, int, int], ...]:
    """Return the colors of a lamp's glowing glyphs, for its emissive declaration.

    Args:
        design: The lamp.

    Returns:
        The sRGB colors, in ``glowing``'s order.

    """
    colors = dict(design.colors)
    return tuple(colors[glyph] for glyph in design.glowing)


class ForestLamp(AnimatedSprite):
    """A lamp in the scene: a world sprite standing on the clearing floor, with its emitters.

    Attributes:
        design: Which lamp it is (its art, light grid and base).
        emitters: Its grid's emitters for each way of combining, in its native pixels.
        world_x: The world x of its top-left (the engine places its rect from it).
        world_y: The world y of its top-left.
        hidden: Hidden by the game (the engine's culling reads it); never set ``visible``.

    """

    COORDINATE_SPACE = CoordinateSpace.WORLD

    def __init__(
        self: Self,
        *,
        design: LampDesign,
        groups: pygame.sprite.LayeredDirty[Any] | None = None,
    ) -> None:
        """Create a lamp at the world's origin, its art loaded; ``load_lamps`` places it.

        Args:
            design: Which lamp.
            groups: Passed to ``AnimatedSprite`` (None: a group of its own).

        """
        super().__init__(None, groups=groups)
        self.design = design
        self.load_text(
            text=lamp_sprite_text(design=design),
            source_name=design.name,
            require_sprite_content=True,
        )
        self.emitters: Mapping[LightCombine, tuple[Emitter, ...]] = MappingProxyType({
            combine: emitters_of_grid(
                grid=design.light, combine=combine, brightness_scale=BRIGHTNESS_SCALE
            )
            for combine in LightCombine
        })
        self.world_x = 0.0
        self.world_y = 0.0
        self.hidden = False


def load_lamps(*, scale: int, window_size: tuple[int, int]) -> list[ForestLamp]:
    """Load the three lamps at the owl's scale, each standing on its base.

    Args:
        scale: The owl's scale.
        window_size: The window's (width, height).

    Returns:
        The lamps in ``LAMPS``' order, in no scene yet.

    """
    lamps: list[ForestLamp] = []
    for design in LAMPS:
        lamp = ForestLamp(design=design)
        lamp.scale = scale
        base_x, base_y = native_to_world(
            native_x=design.native_x, native_y=design.native_y, scale=scale, window_size=window_size
        )
        lamp.world_x = base_x - lamp.rect.width // 2
        lamp.world_y = base_y - lamp.rect.height
        lamps.append(lamp)
    return lamps


def lamp_point_lights(
    *, lamps: Iterable[ForestLamp], combine: LightCombine
) -> tuple[PointLight, ...]:
    """Return every lamp's lights in the world, combined one way, where each lamp is now.

    Args:
        lamps: The lamps (their world positions and scales place and size the lights).
        combine: How each grid's lit pixels combine.

    Returns:
        One ``PointLight`` per emitter, lamp by lamp, each at the lamp's top-left plus the
        emitter's position times the scale, ``LAMP_LIGHT_HEIGHT_NATIVE`` native pixels high,
        ``LAMP_LIGHT_COLOR`` at the emitter's brightness.

    """
    return tuple(
        PointLight(
            world_x=lamp.world_x + emitter.x * lamp.scale,
            world_y=lamp.world_y + emitter.y * lamp.scale,
            height=LAMP_LIGHT_HEIGHT_NATIVE * lamp.scale,
            color=LAMP_LIGHT_COLOR,
            intensity=emitter.brightness,
            minimum_distance=LAMP_LIGHT_MINIMUM_DISTANCE_NATIVE * lamp.scale,
        )
        for lamp in lamps
        for emitter in lamp.emitters[combine]
    )
