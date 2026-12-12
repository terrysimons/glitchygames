"""Light pools: a point light's light worked out once per light, then placed wherever it is.

**Why.** Keyed lighting (`glitchygames.lighting.pipeline`) caches a lit frame by its quantized
light key, the light's position included, so a still light is lit once and then hit. A light that
moves never comes back to the same key: each relight misses and runs the whole light model. For a
large sprite that costs a frame's budget: the Mascot demo's floor light, the backdrop's 320x180
floor lit at 1920x1080, missed on 992 of 1,304 lookups with one firefly flying, about 17 ms each,
and put 17.5% of frames over budget (the firefly flight triage, 2026-11-25). The key's position
bands also step the light up to 6 native pixels off a firefly that moves smoothly.

**What a pool is.** A point light's share of a sprite's light depends on the sprite only through
its albedo, its normals and its materials; everything else is the light's geometry around it. A
`LightPool` is that geometry, worked out once per light: for each pixel within the light's reach,
the vector toward the light (unit length) times the falloff, so its dot product with a pixel's
normal is the light model's ``max(0, n . l) * falloff`` (Lambert, `glitchygames.lighting.model`).
It is cached by what the light IS, never where it is (`LIGHT_POOL_CACHE`): its quantized height,
color, intensity and minimum distance (`lights.point_identity`, the same bands the light key
uses), and the pool settings. A moving light hits on every frame: one flying firefly needs only
one pool per throb level.

**Lighting a frame from pools** (`pool_lit_surface`). Per pixel, in linear light, as the light
model sums it:

    total = albedo * (ambient + suns' max(0, n . l) * color + pools' max(0, n . V) * color)

with the frame's own maps from `SHAPE_CACHE` (`pipeline.shape_stages`), emissive pixels taking
their albedo unchanged, written by the same free output (`pipeline.free_output`). Each pool is
placed at its light's position rounded to the nearest pixel corner (`pool_placement`): within half
a native pixel of where the light is, against the light key's bands (up to 6 native pixels with
the default steps at 100 pixels). The ambient and the suns are quantized as the light key
quantizes them. So within a pool's full light, a frame lit from pools is the keyed lit frame of a
light standing exactly there: `test_pools_light_a_frame_as_the_pipeline_does`.

What it does not do, and refuses rather than drawing something else: a light model other than
`lambert`, a specular highlight (materials with a specular strength under
`specular_enabled`), and a light in the play plane (height 0, whose reach on a surface facing the
viewer is nothing). A frame lit from pools is not kept in `LIT_FRAME_CACHE`: it is new whenever a
light moves to another pixel corner, so keeping it would only push out frames that are reused.

**The reach** (`light_pool_reach`). The inverse square never reaches zero, so a pool is cut where
the light's irradiance on a pixel facing the viewer, brightest channel, falls to
`LightPoolSettings.cutoff_irradiance`, and its outer `fade_fraction` of that reach fades smoothly
to zero (a smoothstep), so a moving pool shows no ring where it ends. A brighter light reaches
further; the cut and the fade are part of the pool's key. The lighting plan's bell-curve falloff
(5.3b, not built yet) reaches about zero at three radii and would need no fade.

**Presentation only** (lighting plan 5.8b): pools change a lit sprite's pixels, never its rect,
visibility or draw order, and nothing gameplay reads.

**The cache.** `LIGHT_POOL_CACHE` is a `pipeline.LightingCache`, shaped like the other two: one
per process, least recently used dropped past `DEFAULT_LIGHT_POOL_CACHE_LIMIT_BYTES` (32 MiB),
cleared by the test harness, its traffic in the scene's `LightingStepReport` and the debug
overlay's Lighting panel. A pool's arrays are non-writeable, so an entry never changes. A pool of
reach R pixels holds (2R)^2 vectors of three float64s: the Mascot demo's firefly at its brightest
throb reaches 165 native pixels, 2.6 MB; all eight throb levels together hold about 13 MB.

**Cost**, measured 2026-11-25 on an Apple M4 Max, the Mascot demo's 320x180 floor at 1920x1080
lit by one firefly and three lamps: a relight from pools about 3 ms (maps, materials, four pools,
the output), against about 17 ms for a keyed miss; the scaling to 1920x1080 after it about 0.7 ms.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Annotated, Final

import numpy as np
import pydantic

from glitchygames.lighting.color import srgb_to_linear
from glitchygames.lighting.lights import point_identity
from glitchygames.lighting.maps import fingerprint_arrays, frozen_copy
from glitchygames.lighting.materials import material_maps
from glitchygames.lighting.normals import VectorComponent
from glitchygames.lighting.pipeline import (
    LightingCache,
    check_frame,
    free_output,
    shape_stages,
)

if TYPE_CHECKING:
    import pygame

    from glitchygames.lighting.lights import LightSteps, SpriteSpaceLights, SpriteSpacePointLight
    from glitchygames.lighting.maps import NumpyArray
    from glitchygames.lighting.materials import SrgbColor
    from glitchygames.lighting.pipeline import LightingSettings

DEFAULT_LIGHT_POOL_CACHE_LIMIT_BYTES = 32 * 1024 * 1024
# The only light model pools light by: theirs is Lambert's max(0, n . l) (the module docstring)
POOL_LIGHT_MODEL: Final = 'lambert'
_BYTE_MAXIMUM = 255.0
_VECTOR_COMPONENTS = 3

type LightPoolKey = tuple[object, ...]


class LightPoolSettings(pydantic.BaseModel):
    """Where a pool ends: the irradiance its reach is cut at, and how much of its reach fades.

    Attributes:
        cutoff_irradiance (float): The linear irradiance, brightest channel, on a pixel facing the
            viewer, below which the light is treated as off (`light_pool_reach`).
        fade_fraction (float): The outer share of the reach over which the pool fades smoothly to
            zero, above 0 and at most 1.

    """

    model_config = pydantic.ConfigDict(frozen=True, extra='forbid')

    cutoff_irradiance: Annotated[float, pydantic.Field(gt=0.0, allow_inf_nan=False)]
    fade_fraction: Annotated[float, pydantic.Field(gt=0.0, le=1.0, allow_inf_nan=False)]

    @property
    def key_part(self) -> tuple[float, float]:
        """The settings in a pool's key: the cutoff and the fade."""
        return (self.cutoff_irradiance, self.fade_fraction)


class LightPool(pydantic.BaseModel):
    """One light's geometry around it, what `LIGHT_POOL_CACHE` keeps (see the module docstring).

    Attributes:
        vectors (np.ndarray): (2R, 2R, 3) float64, read-only: per pixel, the unit vector toward
            the light times the falloff and the fade. Pixel (column i, row j) has its center at
            (i - R + 0.5, j - R + 0.5) from the light, which stands on a pixel corner.
        color (np.ndarray): (3,) float64, read-only: the light's linear color times its
            intensity, both at their bands' representatives.
        radius (int): R, the reach rounded up to whole pixels (0: the light reaches nothing).

    """

    model_config = pydantic.ConfigDict(frozen=True, extra='forbid', arbitrary_types_allowed=True)

    vectors: np.ndarray
    color: np.ndarray
    radius: Annotated[int, pydantic.Field(ge=0)]

    @pydantic.field_validator('vectors', mode='after')
    @classmethod
    def _check_vectors(cls, value: NumpyArray) -> np.ndarray:
        """Require float64 (2R, 2R, 3); keep a read-only copy.

        Returns:
            np.ndarray: The copy.

        Raises:
            ValueError: If the last axis is not 3 or the first two differ.

        """
        copied = frozen_copy(array=value, dtype=np.float64, dimensions=3, name='vectors')
        if copied.shape[2] != _VECTOR_COMPONENTS or copied.shape[0] != copied.shape[1]:
            message = f'vectors must be (2R, 2R, 3), not {copied.shape}'
            raise ValueError(message)
        return copied

    @pydantic.field_validator('color', mode='after')
    @classmethod
    def _check_color(cls, value: NumpyArray) -> np.ndarray:
        """Require float64 (3,); keep a read-only copy.

        Returns:
            np.ndarray: The copy.

        """
        return frozen_copy(array=value, dtype=np.float64, dimensions=1, name='color')

    @pydantic.model_validator(mode='after')
    def _check_radius_matches(self) -> LightPool:
        """Require the vectors to be 2R pixels a side.

        Returns:
            LightPool: This pool.

        Raises:
            ValueError: If they are not.

        """
        if self.vectors.shape[0] != 2 * self.radius:
            message = f'a pool of radius {self.radius} is {2 * self.radius} pixels a side'
            raise ValueError(message)
        return self

    @property
    def byte_count(self) -> int:
        """The bytes this pool counts against its cache's limit: its arrays."""
        return self.vectors.nbytes + self.color.nbytes

    def content_fingerprint(self) -> str:
        """A digest of the arrays (they are non-writeable, so it never changes).

        Returns:
            str: The SHA-256 hex digest.

        """
        return fingerprint_arrays(self.vectors, self.color)


# The process's cache of light pools (LightingCache, as SHAPE_CACHE and LIT_FRAME_CACHE)
LIGHT_POOL_CACHE: Final[LightingCache[LightPoolKey, LightPool]] = LightingCache(
    limit_bytes=DEFAULT_LIGHT_POOL_CACHE_LIMIT_BYTES
)


def linear_light_color(*, color: SrgbColor, intensity: float) -> np.ndarray:
    """Decode an sRGB 0-255 light color to linear light, times its intensity.

    Args:
        color (SrgbColor): The color as the art writes it.
        intensity (float): The intensity.

    Returns:
        np.ndarray: The (3,) linear color.

    """
    return srgb_to_linear(values=np.array(color, dtype=np.float64) / _BYTE_MAXIMUM) * intensity


def light_pool_reach(
    *, height: float, minimum_distance: float, peak: float, cutoff_irradiance: float
) -> float:
    """Return how far in the play plane a light's irradiance stays above the cutoff.

    The irradiance on a pixel facing the viewer at play-plane distance d, with d3 the distance in
    space (d and the height), is ``peak * reference**2 * height / (max(d3, minimum_distance)**2 *
    d3)``, reference being ``max(height, minimum_distance)``: the light model's falloff times
    n . l for the normal (0, 0, 1). It falls as d grows, from ``peak`` under the light.

    Args:
        height (float): The light's height above the play plane, above 0.
        minimum_distance (float): Its minimum distance.
        peak (float): Its brightest channel's linear color times its intensity.
        cutoff_irradiance (float): The irradiance treated as off.

    Returns:
        float: The play-plane distance where the irradiance falls to the cutoff; 0 when it is at
            most the cutoff even under the light.

    """
    if peak <= cutoff_irradiance:
        return 0.0
    reference = max(height, minimum_distance)
    distance_in_space = (peak * reference**2 * height / cutoff_irradiance) ** (1 / 3)
    if distance_in_space < minimum_distance:
        # Inside the minimum distance the falloff holds still, and only n . l = height / d3 falls
        distance_in_space = peak * reference**2 * height / (minimum_distance**2 * cutoff_irradiance)
    return math.sqrt(max(distance_in_space**2 - height**2, 0.0))


def _fade(*, distance: np.ndarray, reach: float, fade_fraction: float) -> np.ndarray:
    """Return 1 within the reach's inner part, falling smoothly to 0 over its outer fade_fraction.

    Returns:
        np.ndarray: The weights, 0 at and beyond the reach.

    """
    fade_start = reach * (1.0 - fade_fraction)
    through = np.clip((distance - fade_start) / (reach - fade_start), 0.0, 1.0)
    return 1.0 - through * through * (3.0 - 2.0 * through)


def light_pool(
    *, light: SpriteSpacePointLight, steps: LightSteps, settings: LightPoolSettings
) -> LightPool:
    """Return a light's pool, from `LIGHT_POOL_CACHE` when a light like it was pooled before.

    Keyed by what the light is (`lights.point_identity`) and the settings, never by where it is:
    the light's position is ignored here and placed by the caller (`pool_placement`).

    Args:
        light (SpriteSpacePointLight): The light, relative to a sprite, in its native pixels.
        steps (LightSteps): How coarsely its height, color and intensity are quantized.
        settings (LightPoolSettings): Where the pool ends.

    Returns:
        LightPool: The pool, read-only: shared through the cache.

    Raises:
        ValueError: If the light's height quantizes to 0 (in the play plane: no reach).

    """
    identity = point_identity(light=light, steps=steps)
    key: LightPoolKey = (identity.key, settings.key_part)
    kept = LIGHT_POOL_CACHE.kept(key=key)
    if kept is not None:
        return kept
    height = identity.height
    if height <= 0.0:
        message = 'a light pool needs a light above the play plane (height above 0)'
        raise ValueError(message)
    color = linear_light_color(color=identity.color, intensity=identity.intensity)
    reach = light_pool_reach(
        height=height,
        minimum_distance=light.minimum_distance,
        peak=float(color.max()),
        cutoff_irradiance=settings.cutoff_irradiance,
    )
    radius = math.ceil(reach)
    vectors = _pool_vectors(
        radius=radius,
        height=height,
        minimum_distance=light.minimum_distance,
        reach=reach,
        fade_fraction=settings.fade_fraction,
    )
    return LIGHT_POOL_CACHE.keep(
        key=key, value=LightPool(vectors=vectors, color=color, radius=radius)
    )


def _pool_vectors(
    *, radius: int, height: float, minimum_distance: float, reach: float, fade_fraction: float
) -> np.ndarray:
    """Work out a pool's vectors: toward the light, times the falloff and the fade.

    Exactly the light model's point light (`model._point_share`): the offset from each pixel's
    center to the light, made unit length, and ``max(height, minimum_distance) ** 2 /
    max(distance, minimum_distance) ** 2``.

    Returns:
        np.ndarray: (2 * radius, 2 * radius, 3), the light on the corner at (radius, radius).

    """
    side = 2 * radius
    toward = radius - np.arange(side, dtype=np.float64) - 0.5
    toward_x = np.broadcast_to(toward[None, :], (side, side))
    toward_y = np.broadcast_to(toward[:, None], (side, side))
    in_plane = np.hypot(toward_x, toward_y)
    in_space = np.sqrt(in_plane * in_plane + height * height)
    reference = max(height, minimum_distance)
    falloff = reference**2 / np.maximum(in_space, minimum_distance) ** 2
    weight = falloff * _fade(distance=in_plane, reach=reach, fade_fraction=fade_fraction)
    vectors = np.stack((toward_x, toward_y, np.full_like(in_plane, height)), axis=2)
    vectors *= (weight / in_space)[:, :, None]
    return vectors


def pool_placement(*, light: SpriteSpacePointLight) -> tuple[int, int]:
    """Return the pixel corner a light's pool is placed on: the one nearest the light.

    Args:
        light (SpriteSpacePointLight): The light, relative to a sprite.

    Returns:
        tuple[int, int]: The corner's column and row, within half a pixel of the light each way.

    """
    return (math.floor(light.x + 0.5), math.floor(light.y + 0.5))


def pooled_lights_key(
    *, lights: SpriteSpaceLights, settings: LightPoolSettings
) -> tuple[object, ...]:
    """Return what decides how lights light a frame from pools: a pool-lit sprite's light key.

    The keyed lights' uniform part (size, steps, ambient, suns), the settings, and each point
    light's identity and placement: equal exactly when `pool_lit_surface` would draw the same.

    Args:
        lights (SpriteSpaceLights): The lights relative to the frame.
        settings (LightPoolSettings): Where the pools end.

    Returns:
        tuple[object, ...]: Hashable, marked as a pooled key so it never equals a keyed one.

    """
    return (
        'light pools',
        lights.uniform_key(),
        settings.key_part,
        *(
            (point_identity(light=light, steps=lights.steps).key, pool_placement(light=light))
            for light in lights.points
        ),
    )


def _add_pool(
    *,
    irradiance: np.ndarray,
    normals: np.ndarray,
    pool: LightPool,
    placement: tuple[int, int],
) -> None:
    """Add one pool's light, placed with its light on a pixel corner, where it overlaps the frame.

    Args:
        irradiance (np.ndarray): (H, W, 3) linear irradiance so far, added to in place.
        normals (np.ndarray): (H, W, 3) the frame's unit normals.
        pool (LightPool): The pool.
        placement (tuple[int, int]): The corner its light stands on (`pool_placement`).

    """
    rows, columns = normals.shape[:2]
    corner_column, corner_row = placement
    # The frame's pixel under the pool's first pixel
    left, top = corner_column - pool.radius, corner_row - pool.radius
    first_column, end_column = max(left, 0), min(left + 2 * pool.radius, columns)
    first_row, end_row = max(top, 0), min(top + 2 * pool.radius, rows)
    if first_column >= end_column or first_row >= end_row:
        return
    vectors = pool.vectors[first_row - top : end_row - top, first_column - left : end_column - left]
    under = normals[first_row:end_row, first_column:end_column]
    weight = under[:, :, VectorComponent.X] * vectors[:, :, VectorComponent.X]
    weight += under[:, :, VectorComponent.Y] * vectors[:, :, VectorComponent.Y]
    weight += under[:, :, VectorComponent.Z] * vectors[:, :, VectorComponent.Z]
    np.maximum(weight, 0.0, out=weight)
    irradiance[first_row:end_row, first_column:end_column] += weight[:, :, None] * pool.color


def pool_lit_surface(
    *,
    frame_surface: pygame.Surface,
    frame_fingerprint: str,
    lights: SpriteSpaceLights,
    settings: LightingSettings,
    pools: LightPoolSettings,
) -> pygame.Surface:
    """Light one frame from light pools, each placed at its light (see the module docstring).

    Args:
        frame_surface (pygame.Surface): The frame, 24 or 32 bits per pixel.
        frame_fingerprint (str): A digest standing for the frame's pixels.
        lights (SpriteSpaceLights): The lights relative to the frame, of the frame's size; the
            point lights' positions are used as given, everything else at its bands.
        settings (LightingSettings): The strategies and parameters (the light model must be
            `lambert`).
        pools (LightPoolSettings): Where the pools end.

    Returns:
        pygame.Surface: The lit frame, a new surface of the frame's size and format.

    Raises:
        ValueError: If the light model is not `lambert`, or the frame has a specular highlight to
            draw (see the module docstring); `check_frame`'s refusals too.

    """
    check_frame(frame_surface=frame_surface, lights=lights)
    if settings.light_model != POOL_LIGHT_MODEL:
        message = (
            f'light pools light by the {POOL_LIGHT_MODEL!r} model only, '
            f'not {settings.light_model!r}'
        )
        raise ValueError(message)
    stages = shape_stages(
        frame_surface=frame_surface, frame_fingerprint=frame_fingerprint, settings=settings
    )
    materials = material_maps(regions=stages.regions, parameters=settings.materials.resolve())
    if getattr(settings.model_parameters.resolve(), 'specular_enabled', False) and bool(
        materials.specular_strength.any()
    ):
        message = 'light pools draw no specular highlight: give the frame no specular strength'
        raise ValueError(message)
    albedo = stages.albedo.color
    normals = stages.normals.normals
    uniform = lights.quantized()
    irradiance = np.empty_like(albedo)
    irradiance[:] = linear_light_color(
        color=uniform.ambient.color, intensity=uniform.ambient.intensity
    )
    for sun in uniform.directionals:
        toward_sun = -np.array(sun.unit_direction(), dtype=np.float64)
        cosine = np.maximum(normals @ toward_sun, 0.0)
        irradiance += cosine[:, :, None] * linear_light_color(
            color=sun.color, intensity=sun.intensity
        )
    for light in lights.points:
        _add_pool(
            irradiance=irradiance,
            normals=normals,
            pool=light_pool(light=light, steps=lights.steps, settings=pools),
            placement=pool_placement(light=light),
        )
    total = np.where(materials.emissive[:, :, None], albedo, albedo * irradiance)
    return free_output(frame_surface=frame_surface, albedo=stages.albedo, total=total)
