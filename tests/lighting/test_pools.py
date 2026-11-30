"""Tests for light pools: each light's geometry cached by what the light is, placed where it is.

The spec (the light pool cache, 2026-11-25): a pool is keyed by the light's quantized identity
(height, color, intensity, minimum distance) and the pool settings, never by its position, so a
moving light hits and a changed brightness misses once. Placed on the pixel corner nearest its
light, pools light a frame exactly as the pipeline does for a light standing there. A pool ends
where the light's irradiance on a surface facing the viewer falls to the cutoff, fading smoothly
over its outer share. The cache keeps its pools within a byte budget.
"""

from __future__ import annotations

import math

import numpy as np
import pydantic
import pygame
import pytest

from glitchygames.lighting import pools
from glitchygames.lighting.color import linear_to_srgb, srgb_to_linear
from glitchygames.lighting.lights import (
    AmbientLight,
    DirectionalLight,
    LightSteps,
    SpriteSpaceLights,
    SpriteSpacePointLight,
    point_identity,
)
from glitchygames.lighting.materials import MaterialParameters
from glitchygames.lighting.model import LightingParameters
from glitchygames.lighting.parameters import LayeredParameters
from glitchygames.lighting.pipeline import LightingSettings, light_frame
from glitchygames.lighting.pools import (
    DEFAULT_LIGHT_POOL_CACHE_LIMIT_BYTES,
    LIGHT_POOL_CACHE,
    LightPool,
    LightPoolSettings,
    light_pool,
    light_pool_reach,
    pool_lit_surface,
    pool_placement,
    pooled_lights_key,
)
from glitchygames.lighting.scene import default_lighting_settings
from glitchygames.lighting.shape import FlatParameters
from tests.lighting.test_pipeline import disc_frame

STEPS = LightSteps()
# Reaching past every test frame, ending in a thin fade: the pools are whole on the frame
WHOLE_FRAME = LightPoolSettings(cutoff_irradiance=1e-4, fade_fraction=0.01)
DEMO_LIKE = LightPoolSettings(cutoff_irradiance=1 / 32, fade_fraction=1 / 3)
WHITE = (255, 255, 255)
GREY = (120, 120, 120)


# The light every test starts from, changed by keyword (`point`)
BASE_LIGHT = SpriteSpacePointLight(
    x=0.0, y=0.0, height=4.0, color=WHITE, intensity=1.0, minimum_distance=1.0
)


def point(**update: object) -> SpriteSpacePointLight:
    """A point light relative to a sprite: `BASE_LIGHT` with the given fields changed.

    Returns:
        SpriteSpacePointLight: The light, validated.

    """
    return SpriteSpacePointLight.model_validate(BASE_LIGHT.model_dump() | update)


def flat_settings() -> LightingSettings:
    """The engine's defaults with the flat shape: every normal faces the viewer.

    Returns:
        LightingSettings: The settings.

    """
    return default_lighting_settings().model_copy(
        update={
            'shape_strategy': 'flat',
            'shape_parameters': LayeredParameters(defaults=FlatParameters()),
        }
    )


def flat_frame(
    *, size: tuple[int, int] = (9, 7), color: tuple[int, int, int] = GREY
) -> pygame.Surface:
    """A fully opaque frame of one color: one region, so its normals face the viewer inside.

    Returns:
        pygame.Surface: The frame.

    """
    surface = pygame.Surface(size, pygame.SRCALPHA, 32)
    surface.fill((*color, 255))
    return surface


def lights_on(
    *,
    size: tuple[int, int],
    points: tuple[SpriteSpacePointLight, ...],
    ambient: AmbientLight | None = None,
) -> SpriteSpaceLights:
    """Lights relative to a frame of a size, over no ambient unless given.

    Returns:
        SpriteSpaceLights: The lights.

    """
    return SpriteSpaceLights(
        points=points,
        sprite_width=size[0],
        sprite_height=size[1],
        ambient=AmbientLight(intensity=0.0) if ambient is None else ambient,
    )


def test_moving_a_light_hits_its_pool_and_a_new_brightness_misses_once() -> None:
    """The key is what the light is: anywhere, the same pool; brighter, one new pool, then hits."""
    first = light_pool(light=point(x=1.0, y=2.0), steps=STEPS, settings=DEMO_LIKE)
    moved = light_pool(light=point(x=40.5, y=-7.25), steps=STEPS, settings=DEMO_LIKE)
    assert moved is first
    assert LIGHT_POOL_CACHE.traffic() == (1, 1)

    brighter = light_pool(light=point(intensity=1.5), steps=STEPS, settings=DEMO_LIKE)
    brighter_moved = light_pool(light=point(x=3.0, intensity=1.5), steps=STEPS, settings=DEMO_LIKE)

    assert brighter is not first
    assert brighter_moved is brighter
    assert LIGHT_POOL_CACHE.traffic() == (2, 2)
    assert len(LIGHT_POOL_CACHE) == 2


@pytest.mark.parametrize(
    'change',
    [
        {'intensity': 1.25},
        {'color': (200, 255, 120)},
        {'height': 8.0},
        {'minimum_distance': 2.0},
    ],
    ids=['brightness', 'color', 'height', 'minimum distance'],
)
def test_each_part_of_what_a_light_is_makes_its_own_pool(change: dict[str, object]) -> None:
    """Brightness (a throb level), color, height and minimum distance each miss once."""
    base = light_pool(light=point(), steps=STEPS, settings=DEMO_LIKE)
    changed = light_pool(light=point(**change), steps=STEPS, settings=DEMO_LIKE)
    again = light_pool(light=point(x=9.0, **change), steps=STEPS, settings=DEMO_LIKE)

    assert changed is not base
    assert again is changed
    assert LIGHT_POOL_CACHE.traffic() == (1, 2)


def test_lights_within_one_band_share_a_pool_and_other_settings_do_not() -> None:
    """The identity is quantized as the light key is; the settings are in the key."""
    pool = light_pool(light=point(intensity=1.0), steps=STEPS, settings=DEMO_LIKE)

    assert light_pool(light=point(intensity=1.01), steps=STEPS, settings=DEMO_LIKE) is pool
    assert light_pool(light=point(), steps=STEPS, settings=WHOLE_FRAME) is not pool


def test_a_pool_is_read_only_and_its_bytes_are_its_arrays() -> None:
    """Its arrays are frozen, so a kept entry never changes; it counts their bytes."""
    pool = light_pool(light=point(), steps=STEPS, settings=DEMO_LIKE)

    assert not pool.vectors.flags.writeable
    assert not pool.color.flags.writeable
    assert pool.byte_count == pool.vectors.nbytes + pool.color.nbytes
    assert pool.vectors.shape == (2 * pool.radius, 2 * pool.radius, 3)
    assert LIGHT_POOL_CACHE.changed_entries() == []


def test_the_cache_keeps_its_pools_within_its_byte_budget(mocker) -> None:
    """32 MiB by default; past the budget the least recently used pools are dropped."""
    assert DEFAULT_LIGHT_POOL_CACHE_LIMIT_BYTES == 32 * 1024 * 1024
    assert LIGHT_POOL_CACHE.limit_bytes == DEFAULT_LIGHT_POOL_CACHE_LIMIT_BYTES
    one_pool = light_pool(light=point(intensity=0.5), steps=STEPS, settings=DEMO_LIKE).byte_count
    LIGHT_POOL_CACHE.clear()
    # Room for about two pools of the brightest kept here
    mocker.patch.object(LIGHT_POOL_CACHE, 'limit_bytes', 3 * one_pool)

    for intensity in (0.5, 0.75, 1.0, 1.25, 1.5):
        light_pool(light=point(intensity=intensity), steps=STEPS, settings=DEMO_LIKE)
        assert LIGHT_POOL_CACHE.bytes_held <= LIGHT_POOL_CACHE.limit_bytes

    assert len(LIGHT_POOL_CACHE) < 5
    # The newest is kept; the oldest was dropped and is pooled again
    light_pool(light=point(intensity=1.5), steps=STEPS, settings=DEMO_LIKE)
    light_pool(light=point(intensity=0.5), steps=STEPS, settings=DEMO_LIKE)
    assert LIGHT_POOL_CACHE.traffic().hits == 1


def test_a_pool_is_placed_on_the_pixel_corner_nearest_its_light() -> None:
    """Within half a pixel each way."""
    assert pool_placement(light=point(x=3.49, y=-0.51)) == (3, -1)
    assert pool_placement(light=point(x=3.5, y=2.0)) == (4, 2)
    for x, y in ((0.2, 7.8), (12.5, 3.3), (-4.7, 0.0)):
        column, row = pool_placement(light=point(x=x, y=y))
        assert abs(column - x) <= 0.5
        assert abs(row - y) <= 0.5


@pytest.mark.parametrize(
    ('height', 'minimum_distance', 'peak', 'cutoff'),
    [(4.0, 1.0, 1.0, 1 / 32), (45.25, 4.0, 1.6875, 1 / 32), (1.0, 8.0, 1.0, 0.5)],
    ids=['inverse square', 'the firefly at its brightest', 'inside the minimum distance'],
)
def test_the_reach_is_where_the_light_on_a_surface_facing_the_viewer_falls_to_the_cutoff(
    height: float, minimum_distance: float, peak: float, cutoff: float
) -> None:
    """At the reach the irradiance on a normal (0, 0, 1) is the cutoff, the light model's way."""
    reach = light_pool_reach(
        height=height, minimum_distance=minimum_distance, peak=peak, cutoff_irradiance=cutoff
    )
    in_space = math.hypot(reach, height)
    reference = max(height, minimum_distance)
    irradiance = peak * reference**2 / max(in_space, minimum_distance) ** 2 * (height / in_space)

    assert reach > 0.0
    assert irradiance == pytest.approx(cutoff)


def test_the_firefly_at_its_brightest_reaches_165_native_pixels() -> None:
    """The demo's figure: height 45.25 (its band), intensity 1.6875, green at 255, cutoff 1/32."""
    reach = light_pool_reach(
        height=2 ** (22 / 4), minimum_distance=4.0, peak=1.6875, cutoff_irradiance=1 / 32
    )

    assert 164 < reach < 166


def test_a_light_no_brighter_than_the_cutoff_reaches_nothing() -> None:
    """Its pool is empty, and it adds nothing to a frame."""
    assert (
        light_pool_reach(height=4.0, minimum_distance=1.0, peak=0.01, cutoff_irradiance=0.02) == 0
    )
    dim = point(x=4.0, y=3.0, intensity=1 / 64)
    pool = light_pool(
        light=dim, steps=STEPS, settings=LightPoolSettings(cutoff_irradiance=0.5, fade_fraction=0.5)
    )
    assert pool.radius == 0
    assert pool.vectors.shape == (0, 0, 3)


def unfaded_vectors(*, radius: int, height: float) -> tuple[np.ndarray, np.ndarray]:
    """The light model's vectors around a light on a corner, minimum distance 1, never faded.

    Returns:
        tuple[np.ndarray, np.ndarray]: Each pixel's play-plane distance, and its vector.

    """
    offsets = radius - np.arange(2 * radius) - 0.5
    toward_x, toward_y = np.meshgrid(offsets, offsets)
    in_plane = np.hypot(toward_x, toward_y)
    in_space = np.sqrt(in_plane**2 + height**2)
    falloff = height**2 / np.maximum(in_space, 1.0) ** 2
    vectors = np.stack((toward_x, toward_y, np.full_like(in_plane, height)), axis=2)
    vectors *= (falloff / in_space)[:, :, None]
    return in_plane, vectors


def test_a_pool_fades_smoothly_to_nothing_at_its_reach() -> None:
    """Full inside the fade's start, exactly the light model's vectors; zero from the reach on."""
    light = point(height=4.0, intensity=1.0)
    pool = light_pool(light=light, steps=STEPS, settings=DEMO_LIKE)
    identity = point_identity(light=light, steps=STEPS)
    reach = light_pool_reach(
        height=identity.height,
        minimum_distance=1.0,
        peak=float(pool.color.max()),
        cutoff_irradiance=DEMO_LIKE.cutoff_irradiance,
    )
    in_plane, unfaded = unfaded_vectors(radius=pool.radius, height=identity.height)
    inside = in_plane <= reach * (1 - DEMO_LIKE.fade_fraction)
    beyond = in_plane >= reach
    fading = ~inside & ~beyond

    assert np.allclose(pool.vectors[inside], unfaded[inside])
    assert (pool.vectors[beyond] == 0.0).all()
    ratio = pool.vectors[fading][:, 2] / unfaded[fading][:, 2]
    assert ((ratio > 0.0) & (ratio < 1.0)).all()
    # Farther out, a smaller share of the light is kept
    order = np.argsort(in_plane[fading])
    assert (np.diff(ratio[order]) <= 1e-12).all()


def test_a_pool_adds_its_light_at_a_known_place() -> None:
    """One pool on a flat grey frame (the flat shape): each lit pixel is the model's sum, by hand.

    The light stands on the corner (4, 3); a pixel's center is half a pixel off a corner, so the
    pixel at column c, row r gets ``color * intensity * height**3 / d**3`` (falloff times n . l
    for the normal (0, 0, 1), the light 4 high, outside its minimum distance), over the albedo.
    """
    size = (9, 7)
    light = point(x=4.2, y=2.9, height=4.0, intensity=0.5)
    lights = lights_on(size=size, points=(light,), ambient=AmbientLight(intensity=1.0))

    lit = pool_lit_surface(
        frame_surface=flat_frame(size=size),
        frame_fingerprint='flat grey',
        lights=lights,
        settings=flat_settings(),
        pools=WHOLE_FRAME,
    )

    albedo = srgb_to_linear(values=np.array(GREY, dtype=np.float64) / 255)
    for column, row in ((3, 2), (4, 3), (0, 0), (8, 6), (6, 1)):
        offset = math.hypot(4 - (column + 0.5), 3 - (row + 0.5))
        distance = math.hypot(offset, 4.0)
        irradiance = 1.0 + 0.5 * 4.0**3 / distance**3
        expected = np.rint(linear_to_srgb(values=np.clip(albedo * irradiance, 0, 1)) * 255)
        assert tuple(lit.get_at((column, row)))[:3] == tuple(int(value) for value in expected), (
            column,
            row,
        )


def test_a_pool_off_the_frame_adds_only_where_it_overlaps() -> None:
    """A light off the frame's top-left corner lights its near pixels; one far away, none."""
    size = (6, 6)
    frame = flat_frame(size=size)
    unlit = pool_lit_surface(
        frame_surface=frame,
        frame_fingerprint='flat',
        lights=lights_on(size=size, points=(), ambient=AmbientLight(intensity=1.0)),
        settings=default_lighting_settings(),
        pools=DEMO_LIKE,
    )
    small = LightPoolSettings(cutoff_irradiance=0.2, fade_fraction=0.5)

    def lit_by(x: float, y: float) -> pygame.Surface:
        return pool_lit_surface(
            frame_surface=frame,
            frame_fingerprint='flat',
            lights=lights_on(
                size=size, points=(point(x=x, y=y),), ambient=AmbientLight(intensity=1.0)
            ),
            settings=default_lighting_settings(),
            pools=small,
        )

    near = lit_by(-1.0, -1.0)
    far = lit_by(-60.0, 40.0)

    assert tuple(near.get_at((0, 0))) != tuple(unlit.get_at((0, 0)))
    assert tuple(near.get_at((5, 5))) == tuple(unlit.get_at((5, 5)))
    assert pygame.image.tobytes(far, 'RGBA') == pygame.image.tobytes(unlit, 'RGBA')


def test_pools_light_a_frame_as_the_pipeline_does() -> None:
    """Lights on pixel corners that are their bands' own values: the keyed lit frame, to a level.

    A beveled disc (its normals tilt at the region edges), the ambient, a sun and two point
    lights: one at the frame's center (the key puts it exactly there), one 4 pixels to its right
    (angle band 0, distance band 8: exactly 4). Pools reaching past the frame.
    """
    frame = disc_frame(size=16)
    lights = SpriteSpaceLights(
        ambient=AmbientLight(intensity=0.2),
        directionals=(DirectionalLight(intensity=0.6),),
        points=(
            point(x=8.0, y=8.0, height=4.0, color=(255, 200, 120), intensity=1.0),
            point(x=12.0, y=8.0, height=2.0, color=(120, 160, 255), intensity=0.75),
        ),
        sprite_width=16,
        sprite_height=16,
    )
    settings = default_lighting_settings()

    keyed = light_frame(
        frame_surface=frame, frame_fingerprint='disc', lights=lights, settings=settings
    ).surface
    pooled = pool_lit_surface(
        frame_surface=frame,
        frame_fingerprint='disc',
        lights=lights,
        settings=settings,
        pools=WHOLE_FRAME,
    )

    keyed_pixels = pygame.surfarray.array3d(keyed).astype(np.int64)
    pooled_pixels = pygame.surfarray.array3d(pooled).astype(np.int64)
    assert np.abs(keyed_pixels - pooled_pixels).max() <= 1
    assert np.array_equal(pygame.surfarray.array_alpha(keyed), pygame.surfarray.array_alpha(pooled))
    # The quantized lights' positions are where these stand, so the test compares like with like
    assert [(light.x, light.y) for light in lights.quantized().points] == [(8.0, 8.0), (12.0, 8.0)]


def test_emissive_pixels_keep_their_color_under_pools() -> None:
    """A glowing color takes no light: drawn as stored, as the pipeline draws it."""
    size = (5, 5)
    frame = flat_frame(size=size, color=GREY)
    settings = default_lighting_settings().model_copy(
        update={
            'materials': LayeredParameters(defaults=MaterialParameters(emissive_colors=(GREY,)))
        }
    )

    lit = pool_lit_surface(
        frame_surface=frame,
        frame_fingerprint='glowing grey',
        lights=lights_on(size=size, points=(point(x=2.0, y=2.0, intensity=2.0),)),
        settings=settings,
        pools=WHOLE_FRAME,
    )

    assert pygame.image.tobytes(lit, 'RGBA') == pygame.image.tobytes(frame, 'RGBA')


def test_pools_refuse_what_they_cannot_draw() -> None:
    """Another light model, a specular highlight, a light in the play plane, a wrong size."""
    size = (5, 5)
    frame = flat_frame(size=size)
    lights = lights_on(size=size, points=(point(x=2.0, y=2.0),))
    settings = default_lighting_settings()

    with pytest.raises(ValueError, match="'lambert' model only, not 'toon'"):
        pool_lit_surface(
            frame_surface=frame,
            frame_fingerprint='flat',
            lights=lights,
            settings=settings.model_copy(update={'light_model': 'toon'}),
            pools=DEMO_LIKE,
        )
    shiny = settings.model_copy(
        update={'materials': LayeredParameters(defaults=MaterialParameters(specular_strength=0.5))}
    )
    with pytest.raises(ValueError, match='no specular highlight'):
        pool_lit_surface(
            frame_surface=frame,
            frame_fingerprint='flat',
            lights=lights,
            settings=shiny,
            pools=DEMO_LIKE,
        )
    # The same shine with the highlight switched off is drawn
    pool_lit_surface(
        frame_surface=frame,
        frame_fingerprint='flat',
        lights=lights,
        settings=shiny.model_copy(
            update={
                'model_parameters': LayeredParameters(
                    defaults=LightingParameters(specular_enabled=False)
                )
            }
        ),
        pools=DEMO_LIKE,
    )
    with pytest.raises(ValueError, match='above the play plane'):
        light_pool(light=point(height=0.0), steps=STEPS, settings=DEMO_LIKE)
    with pytest.raises(ValueError, match='lights are for a 6x5 sprite'):
        pool_lit_surface(
            frame_surface=frame,
            frame_fingerprint='flat',
            lights=lights_on(size=(6, 5), points=()),
            settings=settings,
            pools=DEMO_LIKE,
        )


def test_the_pooled_key_follows_placements_and_identities_only() -> None:
    """Equal while every light stays on its corner; new when one moves corner or changes."""
    size = (16, 16)

    def key(*lights: SpriteSpacePointLight) -> tuple[object, ...]:
        return pooled_lights_key(lights=lights_on(size=size, points=lights), settings=DEMO_LIKE)

    still = key(point(x=4.0, y=4.0))

    assert key(point(x=4.3, y=3.6)) == still
    assert key(point(x=4.6, y=4.0)) != still
    assert key(point(x=4.0, y=4.0, intensity=1.5)) != still
    assert still[0] == 'light pools'
    assert key() != still


def test_pool_settings_and_pools_refuse_bad_values() -> None:
    """A cutoff above 0, a fade above 0 and at most 1; a pool's vectors square, 2R a side."""
    with pytest.raises(pydantic.ValidationError):
        LightPoolSettings(cutoff_irradiance=0.0, fade_fraction=0.5)
    with pytest.raises(pydantic.ValidationError):
        LightPoolSettings(cutoff_irradiance=0.1, fade_fraction=1.5)
    color = np.ones(3)
    with pytest.raises(pydantic.ValidationError, match=r'\(2R, 2R, 3\)'):
        LightPool(vectors=np.zeros((2, 3, 3)), color=color, radius=1)
    with pytest.raises(pydantic.ValidationError, match=r'\(2R, 2R, 3\)'):
        LightPool(vectors=np.zeros((2, 2, 2)), color=color, radius=1)
    with pytest.raises(pydantic.ValidationError, match='2 pixels a side'):
        LightPool(vectors=np.zeros((4, 4, 3)), color=color, radius=1)
    assert pools.POOL_LIGHT_MODEL == 'lambert'
