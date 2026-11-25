"""The firefly: a glowing sprite in the clearing, its body, and its throbbing light.

The design's 5.2 and 5.4 (plans/2026-11-24-engine-lighting-3-owl-forest.md):

- **The sprite** (``Firefly``) is the forest's ``firefly`` piece, a 5x5 ``ForestPieceSprite``
  drawn at the owl's scale, playing its two-frame ``flicker``. Its body's colors and the halo
  of dimmer green around its lantern (``FIREFLY_GLOW_COLORS``) are declared emissive by the
  scene (``glitchygames.lighting.materials.set_emissive``), so they stay as stored whatever the
  light. Being a forest piece, it is not an owl, and it shares the middle layer's depth sort by
  the y of its base (its frame's bottom edge).
- **The body** is a ``PhysicsBody`` with no behaviors and no constraints, so it holds still at
  its home (``FIREFLY_HOME_NATIVE``: the center of that native pixel, so the sprite's top-left
  lands on the forest's grid of native pixels; ``firefly_home_world``). It ticks
  in ``dt_tick`` (the pose rule), and the sprite is centered on it after each tick. Flight later
  adds a drift behavior and a ``BoundsConstraint`` and changes nothing here.
- **The light** (``firefly_light_set``) is one ``PointLight`` at the body's world position,
  ``LIGHT_HEIGHT_NATIVE`` (48) native pixels above the play plane, sRGB ``LIGHT_COLOR``, over an
  ambient floor of ``AMBIENT_INTENSITY`` (2/32, 0.0625, on an intensity band). Lengths are given
  in world pixels, native pixels times the owl's scale (the sprite's ``scale``): the lighting
  core divides every length by the lit sprite's scale
  (``glitchygames.lighting.lights.lights_for_sprite``), so the light is 48 native pixels high,
  and its minimum distance 4, at every window size. As it renders, the height is its length
  band's representative, 2 ** (22 / 4), about 45.25 native pixels
  (``RENDERED_LIGHT_HEIGHT_NATIVE``; the quantization in ``glitchygames.lighting.lights``).
  The values are the owner's choice of 2026-11-24, made so the owl's two sides differ visibly
  and the light reaches about 100 native pixels; they replace the first proposal (24 high, 0.45
  to 1.0, ambient 0.08), which lit little beyond the firefly's neighbors.
- **The throb** is a smooth pulse (a raised cosine) over ``THROB_CYCLE_SECONDS``, read from the
  frame clock (``clock.frame_clock_seconds()``), rounded to ``THROB_LEVELS`` levels
  (``throb_level``). Each level's intensity is a representative of a ``LightSteps`` intensity
  band (1/32 by default) between ``LOWEST_INTENSITY`` and ``HIGHEST_INTENSITY`` (0.75 to
  1.6875, bands 24 to 54: the dimmest is 0.44 of the brightest; ``throb_intensity``), so the 8
  levels are 8 lit-frame cache keys, never more: a sprite's lit frames for every level are made
  in the first cycles and are cache hits from then on.
- **One light set per level, kept** (``Firefly.light_set``): the scene hands the lighting step
  the same ``LightSet`` object while the level holds, and the same one again when the level comes
  back, so each lit sprite's binding and quantized key are built once per level and position.
  A body that moved builds them again.

The demo never imports the art member (``mascot_demo_art``): ``FIREFLY_GLOW_COLORS`` is its copy
of ``mascot_demo_art.forest.firefly.FIREFLY_GLOW_COLORS``, and the art member's tests check the
copy (``test_the_demo_copy_of_the_glow_colors_matches``).
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any, Final, Self

from glitchygames import clock
from glitchygames.lighting.lights import AmbientLight, LightSet, LightSteps, PointLight
from glitchygames.physics import PhysicsBody
from mascot_demo.forest import (
    FOREST_DIRECTORY,
    ForestPieceSprite,
    forest_piece_named,
    native_to_world,
)

if TYPE_CHECKING:
    import pygame

# The firefly's sprite file, package data
FIREFLY_FILE: Final = FOREST_DIRECTORY / 'firefly.toml'
# Its wing flicker, the file's one animation (looping, as the file says)
FLICKER_ANIMATION: Final = 'flicker'
# The firefly's home: where its body (the sprite's center, and the light) is, in the 320x180
# forest. Up and left of the owl's starting place (its figure's center near (160, 86)), at the
# height of its upper body, so the owl starts lit from its left
FIREFLY_HOME_NATIVE: Final[tuple[int, int]] = (136, 78)
# The glowing colors, the head's, the lantern's, then the halo's: the art member's
# FIREFLY_GLOW_COLORS, copied
FIREFLY_GLOW_COLORS: Final[tuple[tuple[int, int, int], ...]] = (
    (184, 248, 24),
    (216, 248, 120),
    (88, 216, 84),
)

# The light (the implementation plan's Global Constraints): its height above the play plane and
# its minimum distance in native pixels, its sRGB color, and the ambient floor under it
LIGHT_HEIGHT_NATIVE: Final = 48
# The height the light renders at: its length band's representative, about 45.25 native pixels
# (band 22 of 4 per doubling: glitchygames.lighting.lights)
RENDERED_LIGHT_HEIGHT_NATIVE: Final = 2 ** (22 / 4)
LIGHT_MINIMUM_DISTANCE_NATIVE: Final = 4
LIGHT_COLOR: Final[tuple[int, int, int]] = (200, 255, 120)
AMBIENT_INTENSITY: Final = 2 / 32
# The quantization the light set is built with (the engine's defaults): the throb's intensities
# are this one's band representatives
LIGHT_STEPS: Final = LightSteps()

# The throb: one cycle's seconds, its intensity bounds, and how many levels it is rounded to
THROB_CYCLE_SECONDS: Final = 1.6
LOWEST_INTENSITY: Final = 0.75
HIGHEST_INTENSITY: Final = 1.6875
THROB_LEVELS: Final = 8
# The lowest and highest intensity bands inside the bounds (24 and 54 of 32 per unit)
LOWEST_BAND: Final = math.ceil(LOWEST_INTENSITY * LIGHT_STEPS.intensity_steps_per_unit)
HIGHEST_BAND: Final = math.floor(HIGHEST_INTENSITY * LIGHT_STEPS.intensity_steps_per_unit)


def throb_level(*, seconds: float) -> int:
    """Return the throb's level at a time: 0 (dimmest) to 7 (brightest).

    The pulse is a raised cosine, 0 at the start of each cycle and 1 half-way, cut into
    ``THROB_LEVELS`` equal bands of its value, so it rises one level at a time for half a cycle
    and falls back for the other half.

    Args:
        seconds: The frame clock's seconds (any: the cycle repeats).

    Returns:
        The level.

    """
    phase = (seconds % THROB_CYCLE_SECONDS) / THROB_CYCLE_SECONDS
    pulse = 0.5 - 0.5 * math.cos(2.0 * math.pi * phase)
    return min(THROB_LEVELS - 1, math.floor(pulse * THROB_LEVELS))


def throb_level_now() -> int:
    """Return the throb's level at the frame clock's time (``clock.frame_clock_seconds()``).

    Returns:
        The level.

    """
    return throb_level(seconds=clock.frame_clock_seconds())


def throb_intensity(*, level: int) -> float:
    """Return a throb level's light intensity, on an intensity band's representative value.

    The levels are spread evenly over the bands from ``LOWEST_BAND`` to ``HIGHEST_BAND``, each
    rounded to a whole band: the intensity is that band over the steps per unit (24/32 to 54/32),
    exactly what quantizing it gives back, so every level is one cache key.

    Args:
        level: 0 to 7.

    Returns:
        The intensity, in [0.75, 1.6875].

    Raises:
        ValueError: If the level is outside 0 to 7.

    """
    if not 0 <= level < THROB_LEVELS:
        message = f'a throb level is 0 to {THROB_LEVELS - 1}, not {level}'
        raise ValueError(message)
    band = LOWEST_BAND + round(level * (HIGHEST_BAND - LOWEST_BAND) / (THROB_LEVELS - 1))
    return band / LIGHT_STEPS.intensity_steps_per_unit


class Firefly(ForestPieceSprite):
    """The firefly: the forest's ``firefly`` piece, centered on a body that holds still.

    Attributes:
        body: Its ``PhysicsBody`` (no behaviors, no constraints): its world position, the
            sprite's center and the light's place.

    """

    def __init__(
        self: Self,
        *,
        body: PhysicsBody,
        groups: pygame.sprite.LayeredDirty[Any] | None = None,
    ) -> None:
        """Create the firefly on a body; ``load_firefly`` loads its sprite file and places it.

        Args:
            body: Its body, in world pixels.
            groups: Passed to ``AnimatedSprite`` (None: a group of its own).

        """
        super().__init__(forest_piece=forest_piece_named(name='firefly'), groups=groups)
        self.body = body
        # The light set of each throb level, for the body's position they were built at
        self._light_sets: dict[int, LightSet] = {}
        self._light_sets_position = (body.world_x, body.world_y)

    def tick(self: Self, *, dt: float) -> None:
        """Tick the body and center the sprite on it (in ``dt_tick``: the pose rule).

        Args:
            dt: The frame's seconds.

        """
        self.body.tick(dt)
        self.follow_body()

    def follow_body(self: Self) -> None:
        """Center the sprite on its body, and put its base on its frame's bottom edge."""
        self.world_x = self.body.world_x - self.rect.width / 2
        self.world_y = self.body.world_y - self.rect.height / 2
        self.base_world_y = self.world_y + self.rect.height

    def light_set(self: Self, *, level: int) -> LightSet:
        """Return the firefly's light set at a throb level, built once per level and position.

        Args:
            level: The throb level, 0 to 7.

        Returns:
            The same ``LightSet`` object for a level while the body stays where it is.

        """
        position = (self.body.world_x, self.body.world_y)
        if position != self._light_sets_position:
            self._light_sets = {}
            self._light_sets_position = position
        light_set = self._light_sets.get(level)
        if light_set is None:
            light_set = firefly_light_set(firefly=self, level=level)
            self._light_sets[level] = light_set
        return light_set


def firefly_light_set(*, firefly: Firefly, level: int) -> LightSet:
    """Build the scene's light set: the firefly's light at a throb level, over the night ambient.

    Args:
        firefly: The firefly; its body places the light, its scale (the owl's) sizes it.
        level: The throb level, 0 to 7.

    Returns:
        One ``PointLight`` at the body, 48 native pixels high (world pixels: times the scale),
        ``LIGHT_COLOR`` at ``throb_intensity(level=level)``; ambient ``AMBIENT_INTENSITY``.

    """
    return LightSet(
        points=(
            PointLight(
                world_x=firefly.body.world_x,
                world_y=firefly.body.world_y,
                height=LIGHT_HEIGHT_NATIVE * firefly.scale,
                color=LIGHT_COLOR,
                intensity=throb_intensity(level=level),
                minimum_distance=LIGHT_MINIMUM_DISTANCE_NATIVE * firefly.scale,
            ),
        ),
        ambient=AmbientLight(intensity=AMBIENT_INTENSITY),
        steps=LIGHT_STEPS,
    )


def firefly_home_world(*, scale: int, window_size: tuple[int, int]) -> tuple[float, float]:
    """Return the world position of the firefly's home: the center of its native pixel.

    The center, not the corner (``native_to_world`` gives the corner), so the 5x5 sprite
    centered on it has its top-left on a native pixel's corner, on the forest's grid.

    Args:
        scale: The owl's scale.
        window_size: The window's (width, height).

    Returns:
        The world (x, y).

    """
    corner_x, corner_y = native_to_world(
        native_x=FIREFLY_HOME_NATIVE[0],
        native_y=FIREFLY_HOME_NATIVE[1],
        scale=scale,
        window_size=window_size,
    )
    return corner_x + scale / 2, corner_y + scale / 2


def load_firefly(*, scale: int, window_size: tuple[int, int]) -> Firefly:
    """Load the firefly at the owl's scale, its body at its home, playing its flicker.

    Loaded from its file (not its text), so the sprite keeps the file's path, which the glow
    declaration matches (``set_emissive(source_name=str(FIREFLY_FILE), ...)``).

    Args:
        scale: The owl's scale.
        window_size: The window's (width, height).

    Returns:
        The firefly, in no scene yet.

    """
    home_x, home_y = firefly_home_world(scale=scale, window_size=window_size)
    firefly = Firefly(body=PhysicsBody(world_x=home_x, world_y=home_y))
    firefly.load(str(FIREFLY_FILE), require_sprite_content=True)
    firefly.scale = scale
    firefly.play(FLICKER_ANIMATION)
    firefly.follow_body()
    return firefly
