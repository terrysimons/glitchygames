"""Scenes light their sprites: which ones, by a named policy, and each lit sprite's binding.

Every `Scene` has a `SceneLighting` (`Scene.lighting`), created with no lights: a scene that
declares none lights nothing, and every sprite in it draws exactly as before lighting existed.
A game turns lighting on by giving the scene a light set (`scene.lighting.lights = LightSet(...)`;
`DEFAULT_LIGHT_SET` is the baked look's sun). `lights` is None until then rather than an empty
`LightSet`, because a set holding only an ambient light is a real choice (a dark room), not
"no lights".

Which sprites are lit is a policy chosen by name (`LitPolicy`, lighting plan 5.6):

- `all-animated` (the default): every `AnimatedSprite` in the scene, except those the game
  excludes (`exclude(sprite=...)`: a HUD, a background);
- `opt-in`: only the sprites the game includes (`include(sprite=...)`).

A sprite that is not an `AnimatedSprite` is never lit.

The lighting step (the owner's decision, 2026-11-24). Lighting runs once per frame, in one
step after all of the frame's logic and movement and just before the repaint: SceneManager's
render phase runs `Scene.update()`, then `Scene.light_sprites()` (which calls `light_sprites`
here), then the scene's `render` (`LayeredDirty.draw`). The frame order is in
docs/architecture/playback/how-a-frame-runs.md. So a sprite is lit at most once per frame, from
where it is when it is drawn, whatever its logic, its `update()` or the game changed.

During frame logic (`dt_tick`, event handlers, `update()`), a sprite's `image` is its UNLIT frame
with its look (`AnimatedSprite.unlit_frame_with_look()`), rebuilt as before whenever the frame or
the look changes (a lit sprite's rebuild leaves out the tint, which keeps alpha, and the step
adds it). Lighting changes only a pixel's red, green and blue, never its alpha, and
hitboxes come from visible pixels, so collision and the pose rule (CLAUDE.md, World Space) never
need the lit image. Colors a game reads during frame logic are therefore unlit.

The step, for each lit sprite: it hands the sprite a `SpriteLighting`
(`AnimatedSprite.set_lighting`): the scene's lights, where the sprite is in the world, its scale,
its own ambient if it declared one (`glitchygames.lighting.ambient.ambient_for`: in place of the
scene's, presentation only) and its settings (the scene's, with the sprite's own glow from
`material_parameters_for` in the materials layer). Then the sprite shows it
(`AnimatedSprite.apply_lighting`): when its frame, its look or its quantized light key changed
since it was last lit (or image is no longer the
lit one: the game or a rebuild replaced it), its `image` becomes `lit_frame_with_look()`,
computed once, and it is marked dirty for the repaint (a sprite at dirty 2 stays at 2; a hidden
one is left unmarked, sparing one needless repaint of its area, and showing it marks it). A
sprite no longer lit (excluded, the lights removed, gone from the scene) is handed None and gets
its unlit image back. A binding is per-sprite state the step sets; nothing here is
module state. A Scene subclass whose `update()` skips `super().update()` is still lit: the step
is the engine's, not `update()`'s.

Where a sprite is, for lighting: a world sprite's `world_x`/`world_y` plus its `draw_offset`
(the drawn top-left in the world, as `world.screen_position_for` places it, so the camera never
changes the light), otherwise its `rect.topleft` (a screen-space sprite: the screen is its
world, the camera at the origin), read at the step, so a sprite moved in `update()` is lit where
it is drawn that frame.

Per-frame cost. The step keeps each sprite's binding and builds a new one only when what it is
made of changed: the light set or settings object, the glow or ambient declarations, the
sprite's position or scale, or its pool settings. A sprite whose binding, frame, look and image
are those it was last lit with does no work at all, so a still scene does no lighting work on
later frames. A new binding relights only when its quantized light key changed
(`SpriteLighting.change_key`), so a sprite moving within its light's bands keeps its lit frame.
Lighting never writes `rect` or `visible`: it draws pixels, not state, so recordings (which
compare sprite ids, rects and visibility) are unchanged.

A `mirrored` sprite (the engine draws it mirrored, `AnimatedSprite.mirrored`) is lit with its
lights mirrored about the frame's vertical center line, which is exactly lighting the mirrored
frame with `normals.flipped` (a pixel's normal x negated and the light's x mirrored give the same
n . l, and the view direction is straight out of the screen). Its look then mirrors the lit frame,
so light falls on the drawn image's side the light is on: a mirrored sprite lit from the left is
the mirror of the unmirrored sprite lit from the right. The frames share one shape-cache entry,
mirrored or not.

The look (`mirrored`, `tint`, `alpha`) is applied after lighting, in the step too, so a changed
light keeps it and an effect built from the sprite's colors (a hit flash: a white `tint`)
composes on the lit colors. A lit sprite's `image` is the engine's: one a game composes itself
(a silhouette, its own copy of a mirror) is replaced by the lit image at the next step; games set
the look instead, or exclude the sprite from lighting (`exclude`). A game that must compose from
colors in its own logic reads unlit colors (`unlit_frame_with_look()`); `lit_frame_with_look()`
gives the lit ones, as the step will show them.

Lit from light pools (`glitchygames.lighting.pools`; `SceneLighting.light_with_pools`): a game
may have a sprite lit from pools instead of by its quantized light key, for a large sprite under a
moving light (the Mascot demo's floor light). Its binding then carries the pool settings; its
change key is the pooled key (each point light's identity and the pixel corner its pool is placed
on), so it is relit whenever a light moves to another corner, each relight costing the pools'
composition rather than the light model's whole pass, and its lit frames are never put in
`LIT_FRAME_CACHE`. Presentation only: rects and visibility are never written, either way.

What the step reports (for the debug overlay's Lighting panel, and the benchmarks): each step
leaves a `LightingStepReport` in `SceneLighting.last_step_report`, read by the panel after the
frame is drawn: the step's time (two readings of `clock.measured_seconds()`, diagnostics only:
it never changes what is lit, drawn or recorded), the sprites lit, the relights (images
rebuilt), and the hits and misses of each cache during the step (`SHAPE_CACHE`,
`LIT_FRAME_CACHE`, `LIGHT_POOL_CACHE` and the lit sprites' own stores of frames as drawn). The
newest `STEP_HISTORY_LENGTH` step times are kept for the panel's mean and maximum. A step with no
lights and nothing to unbind reports nothing (None), forgets the step times, and costs no clock
reading.
"""

from __future__ import annotations

import collections
import enum
import functools
import weakref
from typing import TYPE_CHECKING, Annotated, NamedTuple, cast

import pydantic

from glitchygames import clock
from glitchygames.lighting.ambient import AmbientDeclaration, ambient_declarations, ambient_for
from glitchygames.lighting.lights import (
    AmbientLight,
    DirectionalLight,
    LightSet,
    SpriteSpaceLights,
    SpriteSpacePointLight,
    lights_for_sprite,
)
from glitchygames.lighting.materials import (
    GlowDeclaration,
    MaterialParameters,
    glow_declarations,
    material_parameters_for,
)
from glitchygames.lighting.model import DEFAULT_LIGHT_MODEL, LightingParameters
from glitchygames.lighting.normals import DEFAULT_NORMAL_STRATEGY, NormalParameters
from glitchygames.lighting.parameters import LayeredParameters
from glitchygames.lighting.pipeline import (
    LIT_FRAME_CACHE,
    SHAPE_CACHE,
    CacheTraffic,
    LightingSettings,
    LightingStages,
    light_frame,
    light_frame_with_stages,
)
from glitchygames.lighting.pools import (
    LIGHT_POOL_CACHE,
    LightPoolSettings,
    pool_lit_surface,
    pooled_lights_key,
)
from glitchygames.lighting.revalidating_model import RevalidatingModel
from glitchygames.lighting.shape import DEFAULT_SHAPE_STRATEGY, DistanceBevelParameters
from glitchygames.sprite_calls import SpriteHandlerPlans
from glitchygames.sprites.animated import AnimatedSprite
from glitchygames.world import is_world_positioned

if TYPE_CHECKING:
    from collections.abc import Iterable

    import pygame

    from glitchygames.world import WorldPositioned


# The step times kept for the debug panel's mean and maximum: two seconds at 60 frames a second
STEP_HISTORY_LENGTH = 120


class LitPolicy(enum.StrEnum):
    """Which of a lit scene's sprites are lit (see the module docstring)."""

    ALL_ANIMATED = 'all-animated'
    OPT_IN = 'opt-in'


def default_lighting_settings() -> LightingSettings:
    """Return the engine's default strategies and parameters, free output.

    Returns:
        LightingSettings: The distance bevel, central-difference normals, the default materials
            and the Lambert model with its defaults.

    """
    return LightingSettings(
        shape_strategy=DEFAULT_SHAPE_STRATEGY,
        shape_parameters=LayeredParameters(defaults=DistanceBevelParameters()),
        normal_strategy=DEFAULT_NORMAL_STRATEGY,
        normal_parameters=LayeredParameters(defaults=NormalParameters()),
        materials=LayeredParameters(defaults=MaterialParameters()),
        light_model=DEFAULT_LIGHT_MODEL,
        model_parameters=LayeredParameters(defaults=LightingParameters()),
    )


def mirrored_lights(*, lights: SpriteSpaceLights) -> SpriteSpaceLights:
    """Mirror sprite-space lights about the frame's vertical center line.

    A point light's x becomes width - x (pixel edges are whole numbers, so the frame's center
    line is width / 2), and a sun's direction has its x negated; the ambient light is unchanged.

    Args:
        lights (SpriteSpaceLights): The lights relative to the frame.

    Returns:
        SpriteSpaceLights: The mirrored lights, a new set of the same size and steps.

    """
    width = lights.sprite_width
    points = tuple(
        SpriteSpacePointLight(
            x=width - point.x,
            y=point.y,
            height=point.height,
            color=point.color,
            intensity=point.intensity,
            minimum_distance=point.minimum_distance,
        )
        for point in lights.points
    )
    directionals = tuple(
        DirectionalLight(
            direction=(-sun.direction[0], sun.direction[1], sun.direction[2]),
            color=sun.color,
            intensity=sun.intensity,
        )
        for sun in lights.directionals
    )
    return lights.model_copy(update={'points': points, 'directionals': directionals})


class SpriteLighting(RevalidatingModel):
    """One sprite's lighting for now: what the scene's lighting step hands it (`set_lighting`).

    Holds the scene's lights in the world, the world top-left and scale of the sprite, its own
    ambient (None: the scene's), its settings (glow included) and, for a sprite lit from light
    pools, the pool settings (None: lit by its quantized light key). The lights relative to a
    frame are worked out on first use per frame size and flip, and kept with the binding.
    """

    model_config = pydantic.ConfigDict(frozen=True, extra='forbid')

    light_set: LightSet
    sprite_world_x: float
    sprite_world_y: float
    scale: Annotated[int, pydantic.Field(ge=1)]
    settings: LightingSettings
    ambient: AmbientLight | None = None
    pools: LightPoolSettings | None = None

    @functools.cached_property
    def _lights_by_frame(self) -> dict[tuple[tuple[int, int], bool], SpriteSpaceLights]:
        """The lights relative to a frame, by (frame size, flipped), filled on first use.

        Returns:
            dict: Empty at first; `lights_for` fills it.

        """
        return {}

    def lights_for(self, *, sprite_size: tuple[int, int], flipped: bool) -> SpriteSpaceLights:
        """Return the lights relative to a frame of this size, mirrored when drawn flipped.

        Args:
            sprite_size (tuple[int, int]): The frame's native width and height.
            flipped (bool): Whether the sprite is drawn mirrored (`AnimatedSprite.mirrored`).

        Returns:
            SpriteSpaceLights: The lights, worked out once per size and flip.

        """
        lights = self._lights_by_frame.get((sprite_size, flipped))
        if lights is None:
            # The sprite's own ambient, when it declared one, in place of the scene's
            light_set = (
                self.light_set
                if self.ambient is None
                else self.light_set.model_copy(update={'ambient': self.ambient})
            )
            lights = lights_for_sprite(
                light_set=light_set,
                sprite_world_x=self.sprite_world_x,
                sprite_world_y=self.sprite_world_y,
                scale=self.scale,
                sprite_size=sprite_size,
            )
            if flipped:
                lights = mirrored_lights(lights=lights)
            self._lights_by_frame[sprite_size, flipped] = lights
        return lights

    def _lights_key(self, *, lights: SpriteSpaceLights) -> tuple[object, ...]:
        """Return the lights' part of the keys: the quantized light key, or the pooled key.

        Returns:
            tuple[object, ...]: `lights.key()`, or `pools.pooled_lights_key` for a pool-lit
                sprite.

        """
        if self.pools is None:
            return lights.key()
        return pooled_lights_key(lights=lights, settings=self.pools)

    def change_key(self, *, sprite_size: tuple[int, int]) -> tuple[object, ...]:
        """Return what decides how a frame of this size is lit: its light key and settings.

        The light key is the pooled key for a sprite lit from pools. The mirror is not in it:
        setting `AnimatedSprite.mirrored` rebuilds `image` itself.

        Args:
            sprite_size (tuple[int, int]): The frame's native width and height.

        Returns:
            tuple[object, ...]: The light key and the settings' key parts.

        """
        lights = self.lights_for(sprite_size=sprite_size, flipped=False)
        return (
            self._lights_key(lights=lights),
            *self.settings.shape_key_part,
            *self.settings.lit_key_part,
        )

    def draw_key(self, *, sprite_size: tuple[int, int], flipped: bool) -> tuple[object, ...]:
        """Return what decides a frame's lit surface, the flip included (the sprite's cache key).

        Args:
            sprite_size (tuple[int, int]): The frame's native width and height.
            flipped (bool): Whether the sprite is drawn mirrored.

        Returns:
            tuple[object, ...]: The flip, the (mirrored when flipped) light key and the settings.

        """
        lights = self.lights_for(sprite_size=sprite_size, flipped=flipped)
        return (
            flipped,
            self._lights_key(lights=lights),
            *self.settings.shape_key_part,
            *self.settings.lit_key_part,
        )

    def lit_surface(
        self, *, frame_surface: pygame.Surface, frame_fingerprint: str, flipped: bool
    ) -> pygame.Surface:
        """Light a frame at its native size (`light_frame`), from the caches when lit before.

        A sprite lit from pools is lit by `pools.pool_lit_surface` instead: from the cached pools,
        each placed at its light, never kept in `LIT_FRAME_CACHE`.

        Args:
            frame_surface (pygame.Surface): The frame at native size, 24 or 32 bits per pixel.
            frame_fingerprint (str): A digest standing for the frame's pixels.
            flipped (bool): Whether the sprite is drawn mirrored.

        Returns:
            pygame.Surface: The lit frame, shared through the cache: never change it in place.

        """
        lights = self.lights_for(sprite_size=frame_surface.get_size(), flipped=flipped)
        if self.pools is not None:
            return pool_lit_surface(
                frame_surface=frame_surface,
                frame_fingerprint=frame_fingerprint,
                lights=lights,
                settings=self.settings,
                pools=self.pools,
            )
        return light_frame(
            frame_surface=frame_surface,
            frame_fingerprint=frame_fingerprint,
            lights=lights,
            settings=self.settings,
        ).surface

    def stages(
        self, *, frame_surface: pygame.Surface, frame_fingerprint: str, flipped: bool
    ) -> LightingStages:
        """Light a frame as `lit_surface` does, with every stage map (`light_frame_with_stages`).

        For a sprite lit from pools these are the keyed lighting's stages (pools keep no stage
        maps): the same albedo, regions, height, normals and materials, with each light's share
        and the lit frame from its lights at their bands, not placed exactly.

        Args:
            frame_surface (pygame.Surface): The frame at native size, 24 or 32 bits per pixel.
            frame_fingerprint (str): A digest standing for the frame's pixels.
            flipped (bool): Whether the sprite is drawn mirrored.

        Returns:
            LightingStages: The lit frame (the cached one) and its stage maps.

        """
        lights = self.lights_for(sprite_size=frame_surface.get_size(), flipped=flipped)
        return light_frame_with_stages(
            frame_surface=frame_surface,
            frame_fingerprint=frame_fingerprint,
            lights=lights,
            settings=self.settings,
        )


class LightingStepReport(pydantic.BaseModel):
    """What one lighting step did, for the debug overlay's Lighting panel (see the docstring).

    Attributes:
        step_seconds (float): The step's time, from the diagnostic clock.
        lit_sprite_count (int): The sprites the step lit.
        relight_count (int): The lit sprites whose image the step rebuilt.
        shape_cache (CacheTraffic): `SHAPE_CACHE`'s hits and misses during the step.
        lit_frame_cache (CacheTraffic): `LIT_FRAME_CACHE`'s hits and misses during the step.
        light_pool_cache (CacheTraffic): `LIGHT_POOL_CACHE`'s hits and misses during the step.
        scaled_store (CacheTraffic): The lit sprites' stores of frames as drawn, summed.

    """

    model_config = pydantic.ConfigDict(frozen=True, extra='forbid')

    step_seconds: float
    lit_sprite_count: int
    relight_count: int
    shape_cache: CacheTraffic
    lit_frame_cache: CacheTraffic
    light_pool_cache: CacheTraffic
    scaled_store: CacheTraffic


class _Binding(NamedTuple):
    """A sprite's binding and what it was made from, to tell whether it is still current."""

    lighting: SpriteLighting
    scene_settings: LightingSettings
    declarations: tuple[GlowDeclaration, ...]
    ambient_declarations: tuple[AmbientDeclaration, ...]


def _process_cache_traffic() -> tuple[CacheTraffic, CacheTraffic, CacheTraffic]:
    """Read the process caches' traffic so far, as the lighting step does before and after itself.

    Returns:
        tuple[CacheTraffic, CacheTraffic, CacheTraffic]: `SHAPE_CACHE`'s, `LIT_FRAME_CACHE`'s and
            `LIGHT_POOL_CACHE`'s.

    """
    return (SHAPE_CACHE.traffic(), LIT_FRAME_CACHE.traffic(), LIGHT_POOL_CACHE.traffic())


def _step_report(
    *,
    step_seconds: float,
    lit_sprite_count: int,
    relight_count: int,
    cache_traffic_before: tuple[CacheTraffic, CacheTraffic, CacheTraffic],
    scaled_store: CacheTraffic,
) -> LightingStepReport:
    """Return a step's report, each process cache's traffic since the step's first reading.

    Returns:
        LightingStepReport: The report.

    """
    shape_cache, lit_frame_cache, light_pool_cache = (
        after - before
        for after, before in zip(_process_cache_traffic(), cache_traffic_before, strict=True)
    )
    return LightingStepReport(
        step_seconds=step_seconds,
        lit_sprite_count=lit_sprite_count,
        relight_count=relight_count,
        shape_cache=shape_cache,
        lit_frame_cache=lit_frame_cache,
        light_pool_cache=light_pool_cache,
        scaled_store=scaled_store,
    )


def sprite_world_top_left(*, sprite: AnimatedSprite) -> tuple[float, float]:
    """Return where a sprite's drawn top-left is in the world, for lighting.

    Args:
        sprite (AnimatedSprite): The sprite.

    Returns:
        tuple[float, float]: A world sprite's world_x and world_y plus its draw_offset, otherwise
            its rect's top-left (a screen-space sprite: the camera at the origin).

    """
    if is_world_positioned(sprite):
        offset_x, offset_y = sprite.draw_offset
        positioned = cast('WorldPositioned', sprite)
        return (positioned.world_x + offset_x, positioned.world_y + offset_y)
    left, top = sprite.rect.topleft
    return (float(left), float(top))


class SceneLighting:
    """A scene's lights, which sprites they light, and the settings they are lit with.

    `light_sprites` is the frame's lighting step, run by the engine (`Scene.light_sprites()`)
    after `Scene.update()` and before the repaint, so each lit sprite is lit at most once per
    frame, after all logic and movement (see the module docstring).
    """

    def __init__(
        self,
        *,
        lights: LightSet | None = None,
        policy: LitPolicy = LitPolicy.ALL_ANIMATED,
        settings: LightingSettings | None = None,
    ) -> None:
        """Start with the given lights (none: nothing is lit), policy and settings.

        Args:
            lights (LightSet | None): The scene's lights in world coordinates; None lights nothing.
            policy (LitPolicy): Which sprites are lit.
            settings (LightingSettings | None): The strategies and their parameters; None is
                `default_lighting_settings()`.

        """
        self.lights: LightSet | None = lights
        self.policy: LitPolicy = policy
        self.settings: LightingSettings = (
            default_lighting_settings() if settings is None else settings
        )
        # The sprites the game excluded (all-animated) or included (opt-in); weak, so a sprite
        # the game drops is not kept for the scene's life
        self._excluded: weakref.WeakSet[AnimatedSprite] = weakref.WeakSet()
        self._included: weakref.WeakSet[AnimatedSprite] = weakref.WeakSet()
        # The sprites lit from light pools, with their pool settings (light_with_pools); weak too
        self._pooled: weakref.WeakKeyDictionary[AnimatedSprite, LightPoolSettings] = (
            weakref.WeakKeyDictionary()
        )
        # Each sprite this scene lit at its last lighting step, with what its binding came from
        self._bindings: dict[AnimatedSprite, _Binding] = {}
        # Whether a sprite's class is an AnimatedSprite, decided once per class (not per sprite
        # per frame; this scene's own, never module state)
        self._sprite_kinds = SpriteHandlerPlans()
        # What the last step did, and the newest steps' times (the debug panel's)
        self.last_step_report: LightingStepReport | None = None
        self._step_seconds: collections.deque[float] = collections.deque(maxlen=STEP_HISTORY_LENGTH)

    @property
    def shape_parameters(self) -> LayeredParameters[pydantic.BaseModel]:
        """The scene's shape strategy parameters (part of `settings`)."""
        return self.settings.shape_parameters

    @shape_parameters.setter
    def shape_parameters(self, value: LayeredParameters[pydantic.BaseModel]) -> None:
        self.settings = self.settings.model_copy(update={'shape_parameters': value})

    @property
    def normal_parameters(self) -> LayeredParameters[pydantic.BaseModel]:
        """The scene's normal strategy parameters (part of `settings`)."""
        return self.settings.normal_parameters

    @normal_parameters.setter
    def normal_parameters(self, value: LayeredParameters[pydantic.BaseModel]) -> None:
        self.settings = self.settings.model_copy(update={'normal_parameters': value})

    @property
    def model_parameters(self) -> LayeredParameters[pydantic.BaseModel]:
        """The scene's light model parameters (part of `settings`)."""
        return self.settings.model_parameters

    @model_parameters.setter
    def model_parameters(self, value: LayeredParameters[pydantic.BaseModel]) -> None:
        self.settings = self.settings.model_copy(update={'model_parameters': value})

    def exclude(self, *, sprite: AnimatedSprite) -> None:
        """Never light this sprite under `all-animated` (and take it out of the included).

        Args:
            sprite (AnimatedSprite): The sprite.

        """
        self._excluded.add(sprite)
        self._included.discard(sprite)

    def include(self, *, sprite: AnimatedSprite) -> None:
        """Light this sprite under `opt-in` (and take it out of the excluded).

        Args:
            sprite (AnimatedSprite): The sprite.

        """
        self._included.add(sprite)
        self._excluded.discard(sprite)

    def light_with_pools(
        self, *, sprite: AnimatedSprite, settings: LightPoolSettings | None
    ) -> None:
        """Light this sprite from light pools (settings), or by its quantized light key (None).

        Only how a lit sprite is lit: whether it is lit stays the policy's, `include` and
        `exclude`. Presentation only (see the module docstring).

        Args:
            sprite (AnimatedSprite): The sprite.
            settings (LightPoolSettings | None): Where its pools end; None lights it by its light
                key again.

        """
        if settings is None:
            self._pooled.pop(sprite, None)
        else:
            self._pooled[sprite] = settings

    def pools_for(self, *, sprite: AnimatedSprite) -> LightPoolSettings | None:
        """Return the pool settings a sprite is lit from pools with, or None (by its light key).

        Args:
            sprite (AnimatedSprite): The sprite.

        Returns:
            LightPoolSettings | None: The settings given to `light_with_pools`, or None.

        """
        return self._pooled.get(sprite)

    def step_seconds_history(self) -> tuple[float, ...]:
        """Return the newest lighting steps' times (at most `STEP_HISTORY_LENGTH`), oldest first.

        Returns:
            tuple[float, ...]: The times in seconds, from the diagnostic clock.

        """
        return tuple(self._step_seconds)

    def is_lit(self, *, sprite: object) -> bool:
        """Say whether this scene lights a sprite: an AnimatedSprite, lights, and the policy.

        Args:
            sprite (object): Any sprite in the scene.

        Returns:
            bool: True when the sprite is an AnimatedSprite, the scene has lights, and the
                policy says so (not excluded under all-animated; included under opt-in).

        """
        if self.lights is None or not self._sprite_kinds.is_kind_of(sprite, AnimatedSprite):
            return False
        if self.policy is LitPolicy.OPT_IN:
            return sprite in self._included
        return sprite not in self._excluded

    def light_sprites(self, *, sprites: Iterable[object]) -> None:
        """The lighting step: bind, unbind and relight the scene's sprites, once per frame.

        Run by the engine (``Scene.light_sprites``) after all of the frame's logic and movement
        and just before the repaint. Every lit sprite gets its binding (rebuilt only when what it
        is made from changed) and then shows it (``AnimatedSprite.apply_lighting``: relit only
        when its frame, look or quantized light key changed); every sprite this scene lit that no
        longer is gets its unlit image back. See the module docstring.

        Args:
            sprites (Iterable[object]): The scene's sprites (`all_sprites`).

        """
        light_set = self.lights
        if light_set is None and not self._bindings:
            self.last_step_report = None
            self._step_seconds.clear()
            return
        started = clock.measured_seconds()
        cache_traffic_before = _process_cache_traffic()
        store_hits = store_misses = relight_count = 0
        bindings: dict[AnimatedSprite, _Binding] = {}
        if light_set is not None:
            declarations = glow_declarations()
            ambients = ambient_declarations()
            is_kind_of = self._sprite_kinds.is_kind_of
            for sprite in sprites:
                if (
                    not is_kind_of(sprite, AnimatedSprite)
                    or not self.is_lit(sprite=sprite)
                    or sprite.get_current_frame() is None
                ):
                    continue
                binding = self._binding_for(
                    sprite=sprite,
                    light_set=light_set,
                    declarations=declarations,
                    ambients=ambients,
                )
                bindings[sprite] = binding
                if sprite.lighting is not binding.lighting:
                    sprite.set_lighting(lighting=binding.lighting)
                hits_before, misses_before = sprite.lit_surface_store_traffic
                relight_count += sprite.apply_lighting()
                hits_after, misses_after = sprite.lit_surface_store_traffic
                store_hits += hits_after - hits_before
                store_misses += misses_after - misses_before
        for sprite, binding in self._bindings.items():
            # Only a binding this scene gave is taken back: another scene may have bound it since
            if sprite not in bindings and sprite.lighting is binding.lighting:
                sprite.set_lighting(lighting=None)
                sprite.apply_lighting()
        self._bindings = bindings
        step_seconds = clock.measured_seconds() - started
        self._step_seconds.append(step_seconds)
        self.last_step_report = _step_report(
            step_seconds=step_seconds,
            lit_sprite_count=len(bindings),
            relight_count=relight_count,
            cache_traffic_before=cache_traffic_before,
            scaled_store=CacheTraffic(hits=store_hits, misses=store_misses),
        )

    def _binding_for(
        self,
        *,
        sprite: AnimatedSprite,
        light_set: LightSet,
        declarations: tuple[GlowDeclaration, ...],
        ambients: tuple[AmbientDeclaration, ...],
    ) -> _Binding:
        """Return the sprite's current binding: its last one when nothing it came from changed.

        Returns:
            _Binding: The binding and what it came from.

        """
        world_x, world_y = sprite_world_top_left(sprite=sprite)
        pools = self._pooled.get(sprite)
        last = self._bindings.get(sprite)
        if (
            last is not None
            and last.scene_settings is self.settings
            and last.declarations is declarations
            and last.ambient_declarations is ambients
        ):
            placement = (last.lighting.sprite_world_x, last.lighting.sprite_world_y)
            if (
                last.lighting.light_set is light_set
                and placement == (world_x, world_y)
                and last.lighting.scale == sprite.scale
                and last.lighting.pools is pools
            ):
                return last
            settings = last.lighting.settings
        else:
            settings = self._settings_for(sprite=sprite)
        lighting = SpriteLighting(
            light_set=light_set,
            sprite_world_x=world_x,
            sprite_world_y=world_y,
            scale=sprite.scale,
            settings=settings,
            ambient=ambient_for(sprite=sprite),
            pools=pools,
        )
        return _Binding(
            lighting=lighting,
            scene_settings=self.settings,
            declarations=declarations,
            ambient_declarations=ambients,
        )

    def _settings_for(self, *, sprite: AnimatedSprite) -> LightingSettings:
        """Return the scene's settings with the sprite's own glow in the materials layer.

        Returns:
            LightingSettings: The scene's settings object itself when the sprite has no glow of
                its own (sprites then share its worked-out fingerprints), else a copy.

        """
        glow = material_parameters_for(sprite=sprite)
        glow_sources = glow.sources()
        if not glow_sources:
            return self.settings
        # The glow's layer goes onto the scene's own materials, keeping the scene's settings
        resolved_glow = glow.resolve()
        materials = self.settings.materials
        for name, layer in glow_sources.items():
            materials = materials.with_layer(
                layer=layer, values={name: getattr(resolved_glow, name)}
            )
        return self.settings.model_copy(update={'materials': materials})
