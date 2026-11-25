"""The forest's three lighting modes: Off, A and B, cycled by the L key.

The design's 5.3 (plans/2026-11-24-engine-lighting-3-owl-forest.md):

======  ===================  ==========================================  ====================
Mode    The backdrop         The forest pieces                           The owl and firefly
======  ===================  ==========================================  ====================
Off     painted              night-tinted                                drawn as stored
A       painted, never lit   the near pieces lit; the far trunks tinted  lit
B       painted, never lit   every piece lit, no tint                    lit
======  ===================  ==========================================  ====================

- **Off** gives the scene no lights: the lighting step lights nothing, and every sprite shows its
  stored art (the engine restores a sprite's unlit image when it stops being lit). The cost
  baseline.
- **A** uses ``LitPolicy.OPT_IN``: the owl, the firefly and the near pieces (each piece whose
  ``forest_piece.lit_in_mode_a`` is set) are included; the far trunks are not, so they are unlit.
- **B** uses ``LitPolicy.ALL_ANIMATED``: every animated sprite the scene has not excluded is lit.
  The backdrop is excluded by the scene at load (never lit: one large image, the costliest to
  light).
- **The night tint** (``NIGHT_TINT``, one dark blue ``Tint`` for every piece): the pieces are
  stored flat and bright, for lighting, so an unlit piece shown as stored would be a bright flat
  shape against the night. Every forest piece unlit in the mode carries it (in Off every piece, in
  A the far trunks); B clears it. The backdrop-layer sprites (the backdrop, painted as night, and
  the floor light cut from it) never take it, nor do the owl and the firefly: ``apply_mode``
  leaves their tints alone, so a game's own tint on the owl (a hit flash) survives a mode change.

Presentation (the lighting master plan's 5.8b): a mode changes pixels only. It never adds, removes,
moves or hides a sprite, so the scene's sprites, their ids and every recorded frame are the same
in every mode, and a recording made in one replays in another (a replay applies the recorded
``--forest-lighting``, a known engine to-do for presentation options).

The floor light keeps its own setting (``--forest-floor-light``, the F key): it is included in
the lighting when on and excluded when off, which this module never changes. So A and B light it
exactly when it is on, Off (no lights) never does, and switching modes back restores it as it was.

**Light pools** (``--forest-light-pools {floor,off}``, ``ForestLightPools``; the light pool
cache, 2026-11-25): which lit sprites are lit from light pools (``glitchygames.lighting.pools``:
each light's pool cached by what the light is, drawn at the pixel corner nearest where it is)
rather than by their quantized light key. ``floor`` (the default) pools the floor light, the fix
for the flying fireflies' jitter: lit by key, the patch missed the lit-frame cache at each relight
while a firefly flew, about 17 ms at 1920x1080. ``off`` lights everything by key, as before. Like
a mode, it changes pixels only (``apply_light_pools``).

Not offered (measured 2026-11-25, the light pool cache report): pooling every lit sprite. It
brought frames over budget to none with one firefly flying, but the pools end where the light on
a surface facing the viewer (the floor) falls to the cutoff, and an upright sprite facing the
light takes several times that there, so it showed up to 66 levels darker than keyed lighting
where a pool fades. It needs a reach measured on a surface facing the light first.
"""

from __future__ import annotations

import enum
from types import MappingProxyType
from typing import TYPE_CHECKING, Final, Self, cast

from glitchygames.lighting.pools import LightPoolSettings
from glitchygames.lighting.scene import LitPolicy
from glitchygames.sprites import AnimatedSprite
from glitchygames.sprites.tint import Tint
from mascot_demo.firefly import Firefly
from mascot_demo.forest import ForestLayer, ForestPieceSprite

if TYPE_CHECKING:
    from glitchygames.lighting.lights import LightSet
    from glitchygames.scenes import Scene


class ForestLighting(enum.StrEnum):
    """How much of the forest the lights reach: none (Off), the near pieces (A), all of it (B).

    Each value is the ``--forest-lighting`` choice that starts in that mode.
    """

    OFF = 'off'
    A = 'a'
    B = 'b'

    def next(self: Self) -> ForestLighting:
        """Return the mode L switches to: Off, A, B, then Off again.

        Returns:
            The next mode.

        """
        modes = list(ForestLighting)
        return modes[(modes.index(self) + 1) % len(modes)]


# The option's default: B, the whole forest lit (the owner, 2026-11-24: "I like the floor lighting
# and the full background the best"; the design's 5.3 had proposed A). Off and A are one L away
FOREST_LIGHTING_DEFAULT: Final = ForestLighting.B
# The night tint every unlit forest piece carries in Off and A: a dark night blue, strong enough
# that a flat, bright piece reads as night beside the painted backdrop (the stump's stored
# (252, 160, 68) is drawn (81, 59, 54)), weak enough that its own colors still tell it apart
NIGHT_TINT: Final = Tint(color=(8, 16, 48), strength=0.7)
# The policy of each mode. Off has no lights, so its policy lights nothing whatever it is; it
# keeps the narrowest, opt-in
POLICY_OF_MODE: Final = MappingProxyType({
    ForestLighting.OFF: LitPolicy.OPT_IN,
    ForestLighting.A: LitPolicy.OPT_IN,
    ForestLighting.B: LitPolicy.ALL_ANIMATED,
})
# The label naming each mode on screen
LABEL_OF_MODE: Final = MappingProxyType({
    ForestLighting.OFF: 'lighting: off',
    ForestLighting.A: 'lighting: A, near pieces lit',
    ForestLighting.B: 'lighting: B, the whole forest lit',
})
# The longest label, B's, which sizes the label's line once for every mode (the demo's tests check
# that every label fits in it)
LONGEST_LABEL: Final = LABEL_OF_MODE[ForestLighting.B]


class ForestLightPools(enum.StrEnum):
    """Which lit sprites are lit from light pools: the floor light, or none.

    Each value is the ``--forest-light-pools`` choice (see the module docstring).
    """

    FLOOR = 'floor'
    OFF = 'off'


# The option's default: the floor light from pools, the flying fireflies' jitter fix (the owner,
# 2026-11-25: "we could probably do this as a caching layer")
FOREST_LIGHT_POOLS_DEFAULT: Final = ForestLightPools.FLOOR
# Where the floor light's pools end: a light is treated as off where its irradiance on a pixel
# facing the viewer falls to 1/32 (a firefly at its brightest throb: 165 native pixels out, where
# a floor pixel as painted gains about a level), fading smoothly over the outer third of that, so
# a moving pool shows no ring. At the brightest throb the fade begins beyond the floor light's
# 100-pixel reach (floor_light.FLOOR_LIGHT_RADIUS_NATIVE), at the dimmest at 81 pixels; ending the
# pools changes the floor by at most 4 levels anywhere, the seam tolerance (measured 2026-11-25:
# the light pool cache report)
FOREST_LIGHT_POOL_SETTINGS: Final = LightPoolSettings(cutoff_irradiance=1 / 32, fade_fraction=1 / 3)


def apply_light_pools(
    *, pools: ForestLightPools, scene: Scene, floor_light: AnimatedSprite
) -> None:
    """Light the chosen sprites from light pools and every other one by its light key.

    Run with ``apply_mode`` (at load, on L, C and Tab, whose new owl takes it at once) and when
    the choice changes. Only how a lit sprite is lit: whether it is lit stays the mode's and the
    floor light's own setting, and no sprite's rect, visibility or place changes.

    Args:
        pools: The choice.
        scene: The scene (its ``all_sprites`` and ``lighting``).
        floor_light: The floor light, pooled under ``floor``.

    """
    for sprite in scene.all_sprites:
        if not isinstance(sprite, AnimatedSprite):
            continue
        pooled = pools is ForestLightPools.FLOOR and sprite is floor_light
        scene.lighting.light_with_pools(
            sprite=sprite, settings=FOREST_LIGHT_POOL_SETTINGS if pooled else None
        )


def mode_label(*, mode: ForestLighting) -> str:
    """Return the on-screen label naming a mode (``lighting: A, near pieces lit``).

    Args:
        mode: The mode.

    Returns:
        The label.

    """
    return LABEL_OF_MODE[mode]


def mode_lights(*, mode: ForestLighting, light_set: LightSet | None) -> LightSet | None:
    """Return the scene's lights in a mode: the scene's light set, or none in Off.

    Args:
        mode: The mode.
        light_set: The scene's light set: the fireflies' lights at this frame's throb levels
            and the lamps' (``Game.scene_light_set``; None: no light).

    Returns:
        The light set, or None in Off.

    """
    return None if mode is ForestLighting.OFF else light_set


def is_tinted_piece(*, sprite: object) -> bool:
    """Say whether a sprite is a forest piece that takes the night tint when it is unlit.

    Every forest piece but the backdrop layer's (the backdrop and the floor light cut from it,
    both painted as night) and the firefly (it glows).

    Args:
        sprite: Any sprite in the scene.

    Returns:
        True for a tintable forest piece.

    """
    return (
        isinstance(sprite, ForestPieceSprite)
        and not isinstance(sprite, Firefly)
        and sprite.forest_piece.layer is not ForestLayer.BACKDROP
    )


def apply_mode(*, mode: ForestLighting, scene: Scene, light_set: LightSet | None) -> None:
    """Put a scene's lighting in a mode: its lights, its policy, what is included, the tints.

    Run whenever the mode changes and whenever a sprite joins the scene (Tab's new owl), so
    every sprite takes the mode at once; the lighting step then relights or restores each sprite
    on the same frame. It changes no sprite's rect, visibility or place in the scene.

    - The lights: the scene's light set (the fireflies' and the lamps'), or none in Off
      (``mode_lights``).
    - The policy: ``POLICY_OF_MODE``.
    - Included (lit under opt-in): every animated sprite that is not a forest piece (the owl),
      the fireflies, and every tintable piece lit in mode A. The far trunks are never included, so
      A leaves them unlit and B, which lights all but the excluded, lights them. Nothing is
      excluded here: the backdrop (excluded at load) and the floor light (its own setting) keep
      their state.
    - The tints: each tintable piece (``is_tinted_piece``) carries ``NIGHT_TINT`` while the mode
      leaves it unlit and none while it lights it. No other sprite's tint is touched.

    Args:
        mode: The mode.
        scene: The scene (its ``all_sprites`` and ``lighting``).
        light_set: The scene's light set: the fireflies' lights at this frame's throb levels
            and the lamps' (``Game.scene_light_set``; None: no light).

    """
    lighting = scene.lighting
    lighting.policy = POLICY_OF_MODE[mode]
    lighting.lights = mode_lights(mode=mode, light_set=light_set)
    for sprite in scene.all_sprites:
        if is_tinted_piece(sprite=sprite):
            piece = cast('ForestPieceSprite', sprite)
            if piece.forest_piece.lit_in_mode_a:
                lighting.include(sprite=piece)
            lit = mode is ForestLighting.B or (
                mode is ForestLighting.A and piece.forest_piece.lit_in_mode_a
            )
            piece.tint = None if lit else NIGHT_TINT
        elif isinstance(sprite, Firefly) or (
            isinstance(sprite, AnimatedSprite) and not isinstance(sprite, ForestPieceSprite)
        ):
            lighting.include(sprite=sprite)
