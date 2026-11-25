"""Tests for the lighting pipeline: the stages in order, the free output and the two caches."""

from __future__ import annotations

import numpy as np
import pydantic
import pygame
import pytest

from glitchygames.lighting import pipeline
from glitchygames.lighting.color import linear_to_srgb
from glitchygames.lighting.lights import (
    AmbientLight,
    DirectionalLight,
    SpriteSpaceLights,
    SpriteSpacePointLight,
)
from glitchygames.lighting.materials import MaterialParameters
from glitchygames.lighting.model import DEFAULT_LIGHT_MODEL, LightingParameters
from glitchygames.lighting.normals import DEFAULT_NORMAL_STRATEGY, NormalParameters
from glitchygames.lighting.parameters import LayeredParameters, ParameterLayer
from glitchygames.lighting.pipeline import (
    LIT_FRAME_CACHE,
    SHAPE_CACHE,
    CacheTraffic,
    LightingCache,
    LightingSettings,
    LitFrame,
    OutputMode,
    light_frame,
    light_frame_with_stages,
)
from glitchygames.lighting.shape import DEFAULT_SHAPE_STRATEGY, DistanceBevelParameters

MAGENTA = (255, 0, 255)
RED = (200, 40, 40)
BLUE = (40, 60, 200)
NO_SPECULAR = LayeredParameters(defaults=LightingParameters(specular_enabled=False))


def default_settings(
    *,
    normal_strategy: str = DEFAULT_NORMAL_STRATEGY,
    light_model: str = DEFAULT_LIGHT_MODEL,
    materials: LayeredParameters[MaterialParameters] | None = None,
    model_parameters: LayeredParameters[LightingParameters] | None = None,
) -> LightingSettings:
    """The engine's default strategies, free output.

    Returns:
        LightingSettings: The settings.

    """
    return LightingSettings(
        shape_strategy=DEFAULT_SHAPE_STRATEGY,
        shape_parameters=LayeredParameters(defaults=DistanceBevelParameters()),
        normal_strategy=normal_strategy,
        normal_parameters=LayeredParameters(defaults=NormalParameters()),
        materials=materials or LayeredParameters(defaults=MaterialParameters()),
        light_model=light_model,
        model_parameters=model_parameters or LayeredParameters(defaults=LightingParameters()),
    )


def disc_frame(*, size: int = 12) -> pygame.Surface:
    """A per-pixel-alpha frame: a red disc with a blue core, on transparent pixels.

    Returns:
        pygame.Surface: The frame.

    """
    surface = pygame.Surface((size, size), pygame.SRCALPHA, 32)
    surface.fill((10, 20, 30, 0))
    center = size / 2.0
    for row in range(size):
        for column in range(size):
            distance = np.hypot(column + 0.5 - center, row + 0.5 - center)
            if distance < size / 6.0:
                surface.set_at((column, row), (*BLUE, 255))
            elif distance < size / 2.5:
                surface.set_at((column, row), (*RED, 255))
    return surface


def keyed_frame(*, sprite_color: tuple[int, int, int] = RED) -> pygame.Surface:
    """A 32-bit frame without per-pixel alpha: a 2x2 sprite on the magenta key.

    Returns:
        pygame.Surface: The frame, its colorkey magenta.

    """
    surface = pygame.Surface((4, 4), 0, 32)
    surface.fill(MAGENTA)
    surface.fill(sprite_color, pygame.Rect(1, 1, 2, 2))
    surface.set_colorkey(MAGENTA)
    return surface


def four_lights(*, size: int = 12, point_x: float = 2.0) -> SpriteSpaceLights:
    """Ambient, a sun and two point lights around a frame.

    Returns:
        SpriteSpaceLights: The lights.

    """
    return SpriteSpaceLights(
        ambient=AmbientLight(intensity=0.2),
        directionals=(DirectionalLight(intensity=0.6),),
        points=(
            SpriteSpacePointLight(
                x=point_x,
                y=2.0,
                height=4.0,
                color=(255, 200, 120),
                intensity=1.0,
                minimum_distance=1.0,
            ),
            SpriteSpacePointLight(
                x=size - 2.0,
                y=size - 1.0,
                height=3.0,
                color=(120, 160, 255),
                intensity=0.8,
                minimum_distance=1.0,
            ),
        ),
        sprite_width=size,
        sprite_height=size,
    )


def ambient_only(
    *, size: int, intensity: float = 1.0, color: tuple[int, int, int] = (255, 255, 255)
) -> SpriteSpaceLights:
    """One ambient light and nothing else.

    Returns:
        SpriteSpaceLights: The lights.

    """
    return SpriteSpaceLights(
        ambient=AmbientLight(intensity=intensity, color=color),
        sprite_width=size,
        sprite_height=size,
    )


def rgba_bytes(surface: pygame.Surface) -> bytes:
    """Read a surface's pixels as RGBA bytes.

    Returns:
        bytes: The pixels.

    """
    return pygame.image.tobytes(surface, 'RGBA')


def test_the_same_inputs_return_the_cached_lit_frame(mocker) -> None:
    """A second light of one frame under one key is the first lit frame, computed once."""
    spy = mocker.spy(pipeline, 'light_contributions')
    frame = disc_frame()

    first = light_frame(
        frame_surface=frame,
        frame_fingerprint='disc',
        lights=four_lights(),
        settings=default_settings(),
    )
    second = light_frame(
        frame_surface=frame,
        frame_fingerprint='disc',
        lights=four_lights(),
        settings=default_settings(),
    )

    assert second is first
    assert spy.call_count == 1


def test_a_moved_light_recomputes_but_reuses_the_shape(mocker) -> None:
    """A light crossing a band edge relights the frame from the cached shape-side maps."""
    shape_spy = mocker.spy(pipeline, 'compute_shape')
    normals_spy = mocker.spy(pipeline, 'compute_normals')
    lighting_spy = mocker.spy(pipeline, 'light_contributions')
    frame = disc_frame()

    before = light_frame(
        frame_surface=frame,
        frame_fingerprint='disc',
        lights=four_lights(point_x=2.0),
        settings=default_settings(),
    )
    after = light_frame(
        frame_surface=frame,
        frame_fingerprint='disc',
        lights=four_lights(point_x=10.0),
        settings=default_settings(),
    )

    assert after is not before
    assert rgba_bytes(after.surface) != rgba_bytes(before.surface)
    assert shape_spy.call_count == normals_spy.call_count == 1
    assert lighting_spy.call_count == 2
    assert len(SHAPE_CACHE) == 1
    assert len(LIT_FRAME_CACHE) == 2


def test_normal_strategies_with_equal_parameters_do_not_share_a_cache_entry(mocker) -> None:
    """Fingerprints hash values only, so the strategy names are in the shape-side key."""
    normals_spy = mocker.spy(pipeline, 'compute_normals')
    frame = disc_frame()

    central = light_frame_with_stages(
        frame_surface=frame,
        frame_fingerprint='disc',
        lights=four_lights(),
        settings=default_settings(normal_strategy='central-differences'),
    )
    sobel = light_frame_with_stages(
        frame_surface=frame,
        frame_fingerprint='disc',
        lights=four_lights(),
        settings=default_settings(normal_strategy='sobel'),
    )

    assert normals_spy.call_count == 2
    assert not np.array_equal(central.normals.normals, sobel.normals.normals)


def test_light_models_with_equal_parameters_do_not_share_a_lit_frame(mocker) -> None:
    """The light model's name is in the lit-frame key; the shape side is reused."""
    shape_spy = mocker.spy(pipeline, 'compute_shape')
    frame = disc_frame()

    lambert = light_frame(
        frame_surface=frame,
        frame_fingerprint='disc',
        lights=four_lights(),
        settings=default_settings(light_model='lambert'),
    )
    half_lambert = light_frame(
        frame_surface=frame,
        frame_fingerprint='disc',
        lights=four_lights(),
        settings=default_settings(light_model='half-lambert'),
    )

    assert rgba_bytes(lambert.surface) != rgba_bytes(half_lambert.surface)
    assert shape_spy.call_count == 1


def test_changed_materials_relight_the_frame() -> None:
    """The materials' fingerprint is in the lit-frame key."""
    frame = disc_frame()
    plain = LayeredParameters(defaults=MaterialParameters())
    glowing = plain.with_layer(layer=ParameterLayer.GAME, values={'emissive_colors': (BLUE,)})

    unlit_core = light_frame_with_stages(
        frame_surface=frame,
        frame_fingerprint='disc',
        lights=four_lights(),
        settings=default_settings(materials=plain),
    )
    glowing_core = light_frame_with_stages(
        frame_surface=frame,
        frame_fingerprint='disc',
        lights=four_lights(),
        settings=default_settings(materials=glowing),
    )

    assert glowing_core.lit is not unlit_core.lit
    assert len(LIT_FRAME_CACHE) == 2
    assert bool(glowing_core.materials.emissive.any())
    assert not unlit_core.materials.emissive.any()


def test_a_fully_transparent_frame_comes_back_unchanged() -> None:
    """No sprite pixel: every byte, the size and the format are the frame's."""
    frame = pygame.Surface((5, 3), pygame.SRCALPHA, 32)
    frame.fill((90, 80, 70, 0))
    frame.set_at((2, 1), (1, 2, 3, 0))

    lit = light_frame(
        frame_surface=frame,
        frame_fingerprint='empty',
        lights=SpriteSpaceLights(
            directionals=(DirectionalLight(),), sprite_width=5, sprite_height=3
        ),
        settings=default_settings(),
    )

    assert rgba_bytes(lit.surface) == rgba_bytes(frame)
    assert lit.surface.get_size() == frame.get_size()
    assert lit.surface.get_bitsize() == frame.get_bitsize()
    assert lit.surface.get_masks() == frame.get_masks()


def test_a_frame_of_only_the_key_comes_back_unchanged() -> None:
    """A colorkey frame of nothing but magenta keeps every pixel and its colorkey."""
    frame = pygame.Surface((4, 4), 0, 32)
    frame.fill(MAGENTA)
    frame.set_colorkey(MAGENTA)

    lit = light_frame(
        frame_surface=frame,
        frame_fingerprint='key',
        lights=four_lights(size=4),
        settings=default_settings(),
    )

    assert rgba_bytes(lit.surface) == rgba_bytes(frame)
    assert lit.surface.get_colorkey() == frame.get_colorkey()


def test_pixels_outside_the_sprite_keep_their_rgba_and_the_key() -> None:
    """Only sprite pixels are written; the magenta key and the format stay the frame's."""
    frame = keyed_frame()

    lit = light_frame(
        frame_surface=frame,
        frame_fingerprint='keyed',
        lights=four_lights(size=4),
        settings=default_settings(),
    )

    surface = lit.surface
    assert surface.get_size() == frame.get_size()
    assert surface.get_bitsize() == frame.get_bitsize()
    assert surface.get_flags() == frame.get_flags()
    assert surface.get_colorkey() == frame.get_colorkey()
    for row in range(4):
        for column in range(4):
            inside = 1 <= row <= 2 and 1 <= column <= 2
            if not inside:
                assert tuple(surface.get_at((column, row))) == (*MAGENTA, 255)
    assert tuple(surface.get_at((1, 1)))[:3] != RED


def test_every_alpha_is_kept_exactly() -> None:
    """Partly transparent sprite pixels are lit; their alpha, and every other, is the frame's."""
    frame = disc_frame()
    frame.set_at((6, 6), (*BLUE, 1))
    frame.set_at((3, 6), (*RED, 128))

    stages = light_frame_with_stages(
        frame_surface=frame,
        frame_fingerprint='partial',
        lights=four_lights(),
        settings=default_settings(),
    )

    assert np.array_equal(
        pygame.surfarray.array_alpha(stages.lit.surface), pygame.surfarray.array_alpha(frame)
    )
    assert np.array_equal(stages.albedo.alpha, pygame.surfarray.array_alpha(frame).T)


def test_a_unit_white_ambient_light_returns_the_sprite_colors_exactly() -> None:
    """Lit by white ambient light of intensity 1 alone, the free output is the art, byte for byte.

    The output is encoded and rounded once: a second rounding or a missing encode would shift
    these colors.
    """
    frame = disc_frame()
    for column in range(12):
        frame.set_at((column, 5), (column * 21, 255 - column * 21, 7 * column + 1, 255))

    lit = light_frame(
        frame_surface=frame,
        frame_fingerprint='ramp',
        lights=ambient_only(size=12),
        settings=default_settings(model_parameters=NO_SPECULAR),
    )

    assert rgba_bytes(lit.surface) == rgba_bytes(frame)


def test_sprite_pixels_are_the_encoded_total_rounded_once() -> None:
    """Each sprite pixel is round-half-even(255 * linear_to_srgb(clip(total, 0, 1))), once."""
    frame = disc_frame()

    stages = light_frame_with_stages(
        frame_surface=frame,
        frame_fingerprint='disc',
        lights=four_lights(),
        settings=default_settings(),
    )

    total = np.clip(stages.contributions.total, 0.0, 1.0)
    expected = np.rint(linear_to_srgb(values=total) * 255.0).astype(np.uint8)
    written = pygame.surfarray.array3d(stages.lit.surface).transpose(1, 0, 2)
    sprite = stages.albedo.opaque
    assert bool(sprite.any())
    assert np.array_equal(written[sprite], expected[sprite])


def test_light_brighter_than_white_clips_to_full() -> None:
    """A total above 1 saturates at 255; a channel the art leaves at 0 stays 0."""
    frame = pygame.Surface((4, 4), pygame.SRCALPHA, 32)
    frame.fill((0, 0, 0, 0))
    frame.fill((128, 0, 200, 255), pygame.Rect(1, 1, 2, 2))

    lit = light_frame(
        frame_surface=frame,
        frame_fingerprint='bright',
        lights=ambient_only(size=4, intensity=8.0),
        settings=default_settings(model_parameters=NO_SPECULAR),
    )

    assert tuple(lit.surface.get_at((1, 1))) == (255, 0, 255, 255)


def test_a_lit_pixel_landing_on_the_key_color_stays_visible() -> None:
    """On a colorkey frame, a lit pixel rounding to magenta has its blue's lowest bit flipped."""
    frame = keyed_frame(sprite_color=(255, 255, 255))

    lit = light_frame(
        frame_surface=frame,
        frame_fingerprint='white',
        lights=ambient_only(size=4, color=MAGENTA),
        settings=default_settings(model_parameters=NO_SPECULAR),
    )

    assert tuple(lit.surface.get_at((1, 1))) == (255, 0, 254, 255)
    assert tuple(lit.surface.get_at((0, 0))) == (*MAGENTA, 255)


def test_lights_for_another_size_are_refused() -> None:
    """The lights must be relative to a frame of this size."""
    with pytest.raises(ValueError, match='12x12 sprite, not this 4x4 frame'):
        light_frame(
            frame_surface=keyed_frame(),
            frame_fingerprint='keyed',
            lights=four_lights(size=12),
            settings=default_settings(),
        )


def test_a_frame_under_24_bits_per_pixel_is_refused() -> None:
    """The output writes red, green and blue bytes, so 8- and 16-bit frames are refused."""
    frame = pygame.Surface((4, 4), 0, 8)

    with pytest.raises(ValueError, match='24 or 32 bits per pixel, not 8'):
        light_frame(
            frame_surface=frame,
            frame_fingerprint='palette',
            lights=four_lights(size=4),
            settings=default_settings(),
        )


def test_the_free_output_is_the_default_mode() -> None:
    """Settings left at their output default write free gradients."""
    assert default_settings().output is OutputMode.FREE
    assert OutputMode.FREE.value == 'free'


def _lit(*, point_x: float) -> LitFrame:
    """Light the disc with the near point light at point_x.

    Returns:
        LitFrame: The lit frame.

    """
    return light_frame(
        frame_surface=disc_frame(),
        frame_fingerprint='disc',
        lights=four_lights(point_x=point_x),
        settings=default_settings(),
    )


def test_the_caches_drop_the_least_recently_used_past_their_limit(mocker) -> None:
    """Past the limit the least recently used lit frame goes; a read makes one most recent."""
    first = _lit(point_x=0.0)
    mocker.patch.object(LIT_FRAME_CACHE, 'limit_bytes', 2 * first.byte_count)
    second = _lit(point_x=11.0)
    assert len(LIT_FRAME_CACHE) == 2

    assert _lit(point_x=0.0) is first  # now the most recently used
    third = _lit(point_x=6.0)

    assert len(LIT_FRAME_CACHE) == 2
    assert LIT_FRAME_CACHE.bytes_held == first.byte_count + third.byte_count
    assert _lit(point_x=0.0) is first
    assert _lit(point_x=6.0) is third
    assert _lit(point_x=11.0) is not second


def test_a_value_bigger_than_the_limit_is_still_kept(mocker) -> None:
    """The value just kept is never the one dropped, even alone past the limit."""
    mocker.patch.object(SHAPE_CACHE, 'limit_bytes', 1)
    mocker.patch.object(LIT_FRAME_CACHE, 'limit_bytes', 1)

    lit = _lit(point_x=0.0)

    assert len(SHAPE_CACHE) == len(LIT_FRAME_CACHE) == 1
    assert _lit(point_x=0.0) is lit


def test_keep_gives_the_first_value_kept_under_a_key() -> None:
    """Two computations of one key at once: both callers get the first one kept."""
    cache: LightingCache[str, LitFrame] = LightingCache(limit_bytes=10**9)
    first = _lit(point_x=0.0)
    other = _lit(point_x=11.0)

    assert cache.keep(key='frame', value=first) is first
    assert cache.keep(key='frame', value=other) is first
    assert cache.kept(key='frame') is first
    assert cache.kept(key='missing') is None


def test_a_change_to_a_cached_surface_is_reported() -> None:
    """Drawing on a shared lit surface is a bug the harness catches through changed_entries."""
    lit = _lit(point_x=0.0)
    assert LIT_FRAME_CACHE.changed_entries() == []
    assert SHAPE_CACHE.changed_entries() == []

    lit.surface.set_at((0, 0), (1, 2, 3, 4))
    changed = LIT_FRAME_CACHE.changed_entries()
    LIT_FRAME_CACHE.clear()  # or the harness fails this test, as intended for a real change

    assert len(changed) == 1


def test_a_cached_lit_frame_holds_only_its_surface() -> None:
    """The lit-frame cache counts only surfaces; the shape side counts its four maps."""
    stages = light_frame_with_stages(
        frame_surface=disc_frame(),
        frame_fingerprint='disc',
        lights=four_lights(),
        settings=default_settings(),
    )
    surface_bytes = 12 * 12 * stages.lit.surface.get_bytesize()
    shape_bytes = (
        stages.albedo.color.nbytes
        + stages.albedo.alpha.nbytes
        + stages.albedo.opaque.nbytes
        + stages.regions.labels.nbytes
        + stages.height.height.nbytes
        + stages.normals.normals.nbytes
    )

    assert set(LitFrame.model_fields) == {'surface'}
    assert stages.lit.byte_count == surface_bytes
    assert LIT_FRAME_CACHE.bytes_held == surface_bytes
    assert SHAPE_CACHE.bytes_held == shape_bytes


def test_the_stages_come_with_the_cached_lit_frame(mocker) -> None:
    """Asking for the stages keeps and reuses the same lit frame light_frame returns."""
    lighting_spy = mocker.spy(pipeline, 'light_contributions')
    frame = disc_frame()

    stages = light_frame_with_stages(
        frame_surface=frame,
        frame_fingerprint='disc',
        lights=four_lights(),
        settings=default_settings(),
    )
    lit = light_frame(
        frame_surface=frame,
        frame_fingerprint='disc',
        lights=four_lights(),
        settings=default_settings(),
    )
    again = light_frame_with_stages(
        frame_surface=frame,
        frame_fingerprint='disc',
        lights=four_lights(),
        settings=default_settings(),
    )

    assert lit is stages.lit
    assert again.lit is lit
    assert again.normals is stages.normals
    # The stages are recomputed for each request, never kept whole: light_frame's hit adds none
    assert lighting_spy.call_count == 2
    assert np.array_equal(again.contributions.total, stages.contributions.total)
    assert len(LIT_FRAME_CACHE) == len(SHAPE_CACHE) == 1


def test_frames_of_equal_pixels_but_different_formats_do_not_share_an_entry() -> None:
    """The frame's format is in the keys, whatever the caller's fingerprint covers."""
    with_alpha = pygame.Surface((4, 4), pygame.SRCALPHA, 32)
    with_alpha.fill((*RED, 255))
    without_alpha = pygame.Surface((4, 4), 0, 32)
    without_alpha.fill(RED)
    keyed = without_alpha.copy()
    keyed.set_colorkey(MAGENTA)
    frames = (with_alpha, without_alpha, keyed)

    lit_frames = [
        light_frame(
            frame_surface=frame,
            frame_fingerprint='same pixels',
            lights=four_lights(size=4),
            settings=default_settings(),
        )
        for frame in frames
    ]

    assert len({id(lit) for lit in lit_frames}) == len(frames)
    assert len(LIT_FRAME_CACHE) == len(SHAPE_CACHE) == len(frames)
    for frame, lit in zip(frames, lit_frames, strict=True):
        assert lit.surface.get_flags() == frame.get_flags()
        assert lit.surface.get_masks() == frame.get_masks()
        assert lit.surface.get_colorkey() == frame.get_colorkey()


def test_a_missed_light_quantizes_the_lights_once(mocker) -> None:
    """The key and the light model's quantized set come from one quantization."""
    spy = mocker.spy(SpriteSpaceLights, '_quantize')

    _lit(point_x=0.0)

    assert spy.call_count == 1


class _SizedValue(pydantic.BaseModel):
    """A cache value of a given size (LightingCache's CachedValue protocol)."""

    model_config = pydantic.ConfigDict(frozen=True, extra='forbid')

    byte_count: int

    def content_fingerprint(self) -> str:
        """Its size, which never changes.

        Returns:
            str: The digest.

        """
        return str(self.byte_count)


def test_bytes_held_follows_every_keep_eviction_and_clear() -> None:
    """The running total is always the sum of the values still kept; the oldest goes first."""
    cache: LightingCache[str, _SizedValue] = LightingCache(limit_bytes=25)

    cache.keep(key='first', value=_SizedValue(byte_count=10))
    cache.keep(key='second', value=_SizedValue(byte_count=10))
    assert cache.bytes_held == 20
    assert cache.kept(key='first') is not None  # now the most recently used
    cache.keep(key='third', value=_SizedValue(byte_count=10))  # 'second' goes
    assert cache.bytes_held == 20
    assert cache.kept(key='second') is None
    assert cache.kept(key='first') is not None
    cache.keep(key='third', value=_SizedValue(byte_count=99))  # already kept: nothing added
    assert cache.bytes_held == 20
    cache.keep(key='fourth', value=_SizedValue(byte_count=30))  # alone past the limit
    assert cache.bytes_held == 30
    assert len(cache) == 1
    cache.clear()
    assert cache.bytes_held == 0
    cache.keep(key='fifth', value=_SizedValue(byte_count=7))
    assert cache.bytes_held == 7


@pytest.mark.parametrize('test_order', ['first', 'second'])
def test_the_harness_empties_the_lighting_caches(test_order) -> None:
    """The harness empties both caches around each test, so tests stay independent."""
    assert len(SHAPE_CACHE) == 0
    assert len(LIT_FRAME_CACHE) == 0

    _lit(point_x=0.0)

    assert len(SHAPE_CACHE) == len(LIT_FRAME_CACHE) == 1, test_order


SETTINGS_UPDATES = {
    'light_model': 'half-lambert',
    'model_parameters': LayeredParameters(defaults=LightingParameters()).with_layer(
        layer=ParameterLayer.GAME, values={'specular_enabled': False}
    ),
    'materials': LayeredParameters(defaults=MaterialParameters()).with_layer(
        layer=ParameterLayer.GAME, values={'specular_strength': 0.5}
    ),
    'shape_strategy': 'flat',
    # One output mode exists so far: the copy must still recompute rather than read the cache
    'output': OutputMode.FREE,
}


@pytest.mark.parametrize('copy_depth', ['shallow', 'deep'])
@pytest.mark.parametrize('field_name', SETTINGS_UPDATES)
def test_a_copied_settings_object_keys_from_its_own_fields(field_name, copy_depth) -> None:
    """A copy with a changed field never reuses the original's cached key parts."""
    settings = default_settings()
    key_parts = (settings.shape_key_part, settings.lit_key_part)
    copied = settings.model_copy(
        update={field_name: SETTINGS_UPDATES[field_name]}, deep=copy_depth == 'deep'
    )
    carried = {'shape_key_part', 'lit_key_part'} & set(vars(copied))
    fresh = LightingSettings.model_validate({
        name: getattr(copied, name) for name in LightingSettings.model_fields
    })

    assert carried == set()
    assert (copied.shape_key_part, copied.lit_key_part) == (
        fresh.shape_key_part,
        fresh.lit_key_part,
    )
    if field_name != 'output':
        assert (copied.shape_key_part, copied.lit_key_part) != key_parts


def test_frames_of_equal_bytes_but_different_sizes_do_not_share_shape_stages() -> None:
    """A 4x8 and an 8x4 frame with the same bytes and fingerprint keep separate entries."""
    pixels = bytes((*RED, 255)) * 12 + bytes(4) * 20
    tall = pygame.image.frombytes(pixels, (4, 8), 'RGBA')
    wide = pygame.image.frombytes(pixels, (8, 4), 'RGBA')
    assert tall.get_masks() == wide.get_masks()
    assert tall.get_bitsize() == wide.get_bitsize()

    for frame in (tall, wide):
        width, height = frame.get_size()
        lit = light_frame(
            frame_surface=frame,
            frame_fingerprint='same bytes',
            lights=SpriteSpaceLights(sprite_width=width, sprite_height=height),
            settings=default_settings(),
        )
        assert lit.surface.get_size() == frame.get_size()

    assert len(SHAPE_CACHE) == 2


def test_each_lookup_counts_once_as_a_hit_or_a_miss() -> None:
    """Gap: the caches kept no counts, so the debug panel could not show hits and misses.

    A cold light misses both caches once each (not twice: light_frame looks the lit frame up
    once), a repeat hits the lit frame only, a moved light misses the lit frame and hits the
    shape side, and clear() starts the counts again.
    """
    frame = disc_frame()

    def light(*, point_x: float) -> None:
        light_frame(
            frame_surface=frame,
            frame_fingerprint='disc',
            lights=four_lights(point_x=point_x),
            settings=default_settings(),
        )

    light(point_x=2.0)
    assert (SHAPE_CACHE.traffic(), LIT_FRAME_CACHE.traffic()) == (
        CacheTraffic(hits=0, misses=1),
        CacheTraffic(hits=0, misses=1),
    )
    light(point_x=2.0)
    assert (SHAPE_CACHE.traffic(), LIT_FRAME_CACHE.traffic()) == (
        CacheTraffic(hits=0, misses=1),
        CacheTraffic(hits=1, misses=1),
    )
    light(point_x=10.0)
    assert (SHAPE_CACHE.traffic(), LIT_FRAME_CACHE.traffic()) == (
        CacheTraffic(hits=1, misses=1),
        CacheTraffic(hits=1, misses=2),
    )
    SHAPE_CACHE.clear()
    LIT_FRAME_CACHE.clear()
    assert SHAPE_CACHE.traffic() == LIT_FRAME_CACHE.traffic() == CacheTraffic(hits=0, misses=0)


def test_traffic_since_an_earlier_reading_is_the_difference() -> None:
    """A reading minus an earlier one is the traffic between them (the lighting step's figures)."""
    assert CacheTraffic(hits=5, misses=3) - CacheTraffic(hits=2, misses=1) == CacheTraffic(
        hits=3, misses=2
    )
