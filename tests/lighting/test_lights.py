"""Tests for the lights, their sprite-space form and the quantized cache key."""

from __future__ import annotations

import math

import pydantic
import pytest

from glitchygames.lighting.lights import (
    DEFAULT_LIGHT_SET,
    AmbientLight,
    DirectionalLight,
    LightSet,
    LightSteps,
    PointLight,
    SpriteSpaceLights,
    SpriteSpacePointLight,
    lights_for_sprite,
)

SPRITE_SIZE = 16


def sprite_lights(
    *,
    x: float,
    y: float,
    height: float = 10.0,
    directionals: tuple[DirectionalLight, ...] = (),
) -> SpriteSpaceLights:
    """One point light relative to a 16x16 sprite (center at 8, 8).

    Returns:
        SpriteSpaceLights: The lights.

    """
    point = SpriteSpacePointLight(
        x=x, y=y, height=height, color=(255, 255, 255), intensity=1.0, minimum_distance=4.0
    )
    return SpriteSpaceLights(
        points=(point,),
        directionals=directionals,
        sprite_width=SPRITE_SIZE,
        sprite_height=SPRITE_SIZE,
    )


def angle_of(*, lights: SpriteSpaceLights) -> object:
    """The first point light's angle step in a key.

    Returns:
        object: The angle step (or None).

    """
    return point_key_of(lights=lights)[1]


def point_key_of(*, lights: SpriteSpaceLights) -> tuple[object, ...]:
    """The last point light's part of a key (points come last).

    Returns:
        tuple[object, ...]: ('point', angle, distance band, height band, color, intensity, clamp).

    """
    point_key = lights.key()[-1]
    assert isinstance(point_key, tuple)
    assert point_key[0] == 'point'
    return point_key


# The light at offset (30, 6) from the center: angle step 2 (2.01 steps, bands centered on whole
# steps), distance band 20 (19.74), height band 13 (13.29), so these nudges stay well inside every
# band.
BASE_X = 8.0 + 30.0
BASE_Y = 8.0 + 6.0


def test_the_default_light_set_is_one_sun_from_the_upper_left_over_ambient() -> None:
    """The baked look: one directional light, traveling down-right into the screen, plus ambient."""
    assert DEFAULT_LIGHT_SET.points == ()
    assert DEFAULT_LIGHT_SET.directionals == (DirectionalLight(),)
    assert DEFAULT_LIGHT_SET.directionals[0].direction == (1.0, 1.0, -1.0)
    assert DEFAULT_LIGHT_SET.ambient == AmbientLight(color=(255, 255, 255), intensity=0.15)


def test_a_directional_light_normalizes_its_direction() -> None:
    """unit_direction is the direction scaled to length one."""
    x, y, z = DirectionalLight(direction=(3.0, 0.0, -4.0)).unit_direction()
    assert (x, y, z) == pytest.approx((0.6, 0.0, -0.8))


def test_a_directional_light_refuses_the_zero_direction() -> None:
    """A zero vector has no direction."""
    with pytest.raises(pydantic.ValidationError, match='zero vector'):
        DirectionalLight(direction=(0.0, 0.0, 0.0))


@pytest.mark.parametrize(
    'values',
    [
        {'world_x': math.inf, 'world_y': 0.0},
        {'world_x': 0.0, 'world_y': 0.0, 'height': -1.0},
        {'world_x': 0.0, 'world_y': 0.0, 'intensity': -0.5},
        {'world_x': 0.0, 'world_y': 0.0, 'minimum_distance': 0.0},
        {'world_x': 0.0, 'world_y': 0.0, 'color': (256, 0, 0)},
    ],
)
def test_a_point_light_refuses_values_out_of_range(values: dict[str, object]) -> None:
    """Infinite positions, negative heights or intensities, a zero clamp or a bad color raise."""
    with pytest.raises(pydantic.ValidationError):
        PointLight.model_validate(values)


def test_lights_for_sprite_divides_every_length_by_the_scale() -> None:
    """Positions become relative to the top-left; positions, heights and clamps are divided."""
    light_set = LightSet(
        points=(PointLight(world_x=110.0, world_y=60.0, height=48.0, minimum_distance=4.0),),
        directionals=(DirectionalLight(direction=(0.0, 1.0, -1.0)),),
        ambient=AmbientLight(intensity=0.3),
    )

    lights = lights_for_sprite(
        light_set=light_set,
        sprite_world_x=100.0,
        sprite_world_y=40.0,
        scale=2,
        sprite_size=(8, 6),
    )

    (point,) = lights.points
    assert (point.x, point.y, point.height, point.minimum_distance) == (5.0, 10.0, 24.0, 2.0)
    assert lights.directionals == light_set.directionals
    assert lights.ambient == light_set.ambient
    assert (lights.sprite_width, lights.sprite_height) == (8, 6)


def test_lights_for_sprite_refuses_a_scale_under_one() -> None:
    """A sprite is drawn at a whole scale of one or more."""
    with pytest.raises(ValueError, match='scale must be 1 or more'):
        lights_for_sprite(
            light_set=DEFAULT_LIGHT_SET,
            sprite_world_x=0.0,
            sprite_world_y=0.0,
            scale=0,
            sprite_size=(1, 1),
        )


def with_point(*, lights: SpriteSpaceLights, changes: dict[str, object]) -> SpriteSpaceLights:
    """The lights with their one point light changed.

    Returns:
        SpriteSpaceLights: A new set; the given one is unchanged.

    """
    point = SpriteSpacePointLight.model_validate({**lights.points[0].model_dump(), **changes})
    return lights.model_copy(update={'points': (point,)})


@pytest.mark.parametrize(
    'nudged',
    [
        {'x': BASE_X + 0.05, 'y': BASE_Y - 0.05},
        {'x': BASE_X - 0.05, 'y': BASE_Y + 0.05},
        {'height': 10.2},
        {'color': (253, 254, 252)},
        {'intensity': 1.01},
    ],
)
def test_the_key_ignores_moves_smaller_than_a_step(nudged: dict[str, object]) -> None:
    """A light nudged less than a step (position, height, color, intensity) keeps its key."""
    base = sprite_lights(x=BASE_X, y=BASE_Y)

    assert with_point(lights=base, changes=nudged).key() == base.key()


def test_the_key_ignores_a_sub_step_world_move_at_scale() -> None:
    """Through lights_for_sprite, a world move of a tenth of a pixel keeps the key."""

    def key_at(world_x: float) -> tuple[object, ...]:
        light_set = LightSet(points=(PointLight(world_x=world_x, world_y=25.0),))
        return lights_for_sprite(
            light_set=light_set,
            sprite_world_x=0.0,
            sprite_world_y=0.0,
            scale=2,
            sprite_size=(SPRITE_SIZE, SPRITE_SIZE),
        ).key()

    assert key_at(world_x=76.0) == key_at(world_x=76.1)


@pytest.mark.parametrize(
    'moved',
    [
        {'x': 8.0 - 30.0},  # to the other side: another angle
        {'x': 8.0 + 120.0},  # four times as far: another distance band
        {'height': 40.0},
        {'color': (255, 200, 255)},
        {'intensity': 1.5},
    ],
)
def test_the_key_changes_with_a_real_move(moved: dict[str, object]) -> None:
    """Moving, raising, recoloring or brightening a light by more than a step changes the key."""
    base = sprite_lights(x=BASE_X, y=BASE_Y)

    assert with_point(lights=base, changes=moved).key() != base.key()


def test_the_key_changes_when_a_sun_turns() -> None:
    """A directional light's direction is part of the key."""
    from_upper_left = sprite_lights(x=BASE_X, y=BASE_Y, directionals=(DirectionalLight(),))
    from_upper_right = sprite_lights(
        x=BASE_X, y=BASE_Y, directionals=(DirectionalLight(direction=(-1.0, 1.0, -1.0)),)
    )

    assert from_upper_right.key() != from_upper_left.key()


def test_the_key_changes_when_the_ambient_light_changes() -> None:
    """The ambient light's color and intensity are part of the key."""
    lights = sprite_lights(x=BASE_X, y=BASE_Y)
    brighter = lights.model_copy(update={'ambient': AmbientLight(intensity=0.5)})

    assert brighter.key() != lights.key()


def test_a_light_at_the_sprites_center_has_one_stable_key() -> None:
    """At the center the angle is undefined: it keys as None, the lowest band, every time."""
    centered = sprite_lights(x=8.0, y=8.0)

    assert angle_of(lights=centered) is None
    assert centered.key() == sprite_lights(x=8.0, y=8.0).key()
    assert point_key_of(lights=centered)[2] == -4


@pytest.mark.parametrize(
    ('x', 'y', 'expected_step'),
    [
        (18.0, 8.0, 0),  # straight right
        (8.0, 18.0, 16),  # straight down the image
        (-2.0, 8.0, 32),  # straight left
        (8.0, -2.0, 48),  # straight up: atan2 gives -pi/2, which wraps to 48
        (18.0, -2.0, 56),  # up-right: -pi/4 wraps to 56
        (18.0, 8.0 - 1e-9, 0),  # a hair above straight right: still step 0 (steps are centered)
        (18.0, 8.0 - 0.5918, 63),  # 0.6 of a step above straight right: the last step, not -1
    ],
)
def test_angles_wrap_into_zero_to_sixty_three(x: float, y: float, expected_step: int) -> None:
    """Angles turn from +x toward +y; negative angles wrap into 0-63."""
    assert angle_of(lights=sprite_lights(x=x, y=y)) == expected_step


def test_straight_left_keys_alike_from_either_side_of_the_axis() -> None:
    """atan2 gives pi for +0.0 and -pi for -0.0; both are the same direction, step 32."""
    above = SpriteSpaceLights(
        points=(
            SpriteSpacePointLight(
                x=-2.0, y=0.0, height=1.0, color=(1, 1, 1), intensity=1.0, minimum_distance=1.0
            ),
        ),
        sprite_width=0,
        sprite_height=0,
    )
    below = above.model_copy(update={'points': (above.points[0].model_copy(update={'y': -0.0}),)})

    assert angle_of(lights=above) == angle_of(lights=below) == 32


def test_distances_fall_in_quarter_pixel_then_quarter_doubling_bands() -> None:
    """Quarter-pixel bands (-4 to -1) under 7/8 of a pixel; then n = round(4 * log2(distance))."""

    def band_at(offset: float) -> object:
        return point_key_of(lights=sprite_lights(x=8.0 + offset, y=8.0))[2]

    assert band_at(offset=0.0) == -4
    assert band_at(offset=0.1) == -4
    assert band_at(offset=0.3) == -3
    assert band_at(offset=0.5) == -2
    assert band_at(offset=0.8) == -1
    assert band_at(offset=0.9) == 0
    assert band_at(offset=1.0) == 0
    assert band_at(offset=2.0) == 4
    # Band 5 is centered on 2 ** 1.25; its lower edge is 2 ** 1.125
    assert band_at(offset=2.0**1.125 + 1e-6) == 5
    assert band_at(offset=2.0**1.125 - 1e-6) == 4


# ---- Lighting from the quantized lights ------------------------------------------------------


QUANTIZED_CASES = {
    'base': sprite_lights(x=BASE_X, y=BASE_Y),
    'center': sprite_lights(x=8.0, y=8.0),
    'sub-pixel offset': sprite_lights(x=8.3, y=8.1, height=0.6),
    'in the plane': sprite_lights(x=1.0, y=30.0, height=0.0),
    'hair above right': sprite_lights(x=18.0, y=8.0 - 1e-9),
    'far up-left': sprite_lights(x=-500.0, y=-300.0, height=200.0),
    'default sun': sprite_lights(x=BASE_X, y=BASE_Y, directionals=(DirectionalLight(),)),
    'sun straight in': sprite_lights(
        x=BASE_X, y=BASE_Y, directionals=(DirectionalLight(direction=(0.0, 0.0, -1.0)),)
    ),
    'sun nearly straight in': sprite_lights(
        x=BASE_X, y=BASE_Y, directionals=(DirectionalLight(direction=(0.01, 0.0, -1.0)),)
    ),
    'sun from below': sprite_lights(
        x=BASE_X, y=BASE_Y, directionals=(DirectionalLight(direction=(-0.3, -2.0, 0.7)),)
    ),
}


@pytest.mark.parametrize('lights', QUANTIZED_CASES.values(), ids=QUANTIZED_CASES.keys())
def test_quantizing_is_idempotent(lights: SpriteSpaceLights) -> None:
    """The quantized lights key as the originals do, and quantize to themselves.

    Checked on a fresh copy of the quantized set, which recomputes rather than reading the key
    and representative the quantized set was handed when made.
    """
    quantized = lights.quantized()
    fresh = SpriteSpaceLights.model_validate(quantized.model_dump())

    assert quantized.key() == lights.key()
    assert quantized.quantized() is quantized
    assert fresh.key() == lights.key()
    assert fresh.quantized() == quantized


def test_a_light_set_quantizes_once(mocker) -> None:
    """The key and the representatives come from one quantization, cached on the light set."""
    lights = sprite_lights(x=BASE_X, y=BASE_Y)
    spy = mocker.spy(SpriteSpaceLights, '_quantize')

    key = lights.key()
    quantized = lights.quantized()

    assert lights.key() == key
    assert lights.quantized() is quantized
    assert quantized.key() == key
    assert quantized.quantized() is quantized
    assert spy.call_count == 1


@pytest.mark.parametrize('copy_depth', ['shallow', 'deep'])
def test_a_copy_never_inherits_the_cached_key(copy_depth: str) -> None:
    """A copy with a moved light keys afresh, though the original's key was already cached."""
    deep = copy_depth == 'deep'
    lights = sprite_lights(x=BASE_X, y=BASE_Y)
    original_key = lights.key()
    moved = lights.model_copy(update={'sprite_width': 64}, deep=deep)

    assert moved.key() != original_key
    assert moved.key() == SpriteSpaceLights.model_validate(moved.model_dump()).key()
    assert lights.model_copy(deep=deep) == lights


def test_lights_with_one_key_quantize_to_the_same_lights() -> None:
    """Two lights a sub-step apart become the very same representative lights."""
    nudged = with_point(
        lights=sprite_lights(x=BASE_X, y=BASE_Y),
        changes={'x': BASE_X + 0.05, 'height': 10.2, 'intensity': 1.01, 'color': (253, 254, 252)},
    )

    assert nudged.quantized() == sprite_lights(x=BASE_X, y=BASE_Y).quantized()


def test_representatives_keep_axes_powers_of_two_and_whole_values() -> None:
    """Bands are centered so straight lines, powers of two, zero and full values stay exact."""
    lights = SpriteSpaceLights(
        points=(
            SpriteSpacePointLight(
                x=8.0 + 16.0,
                y=8.0,
                height=0.0,
                color=(0, 128, 255),
                intensity=0.75,
                minimum_distance=4.0,
            ),
        ),
        directionals=(DirectionalLight(direction=(0.0, 0.0, -1.0)),),
        ambient=AmbientLight(color=(64, 64, 64), intensity=0.0),
        sprite_width=SPRITE_SIZE,
        sprite_height=SPRITE_SIZE,
    )

    quantized = lights.quantized()

    (point,) = quantized.points
    assert (point.x, point.y, point.height) == (24.0, 8.0, 0.0)
    assert (point.color, point.intensity) == ((0, 128, 255), 0.75)
    assert quantized.directionals[0].unit_direction() == (0.0, 0.0, -1.0)
    assert quantized.ambient == AmbientLight(color=(64, 64, 64), intensity=0.0)


def test_a_light_at_the_center_quantizes_to_the_center() -> None:
    """A light within the lowest distance band of the center sits exactly on it."""
    (point,) = sprite_lights(x=8.05, y=7.97).quantized().points

    assert (point.x, point.y) == (8.0, 8.0)


def test_sub_pixel_heights_have_their_own_bands() -> None:
    """Under one pixel, heights fall in quarter-pixel steps: 0.75 and 0 key differently."""
    in_the_plane = sprite_lights(x=BASE_X, y=BASE_Y, height=0.0)
    raised = sprite_lights(x=BASE_X, y=BASE_Y, height=0.75)

    assert point_key_of(lights=raised)[3] != point_key_of(lights=in_the_plane)[3]
    assert raised.quantized().points[0].height == 0.75
    assert in_the_plane.quantized().points[0].height == 0.0


def test_the_key_holds_the_sprite_size() -> None:
    """Two sprites of different sizes never share a key, whatever their lights."""
    lights = sprite_lights(x=BASE_X, y=BASE_Y)
    wider = lights.model_copy(update={'sprite_width': SPRITE_SIZE + 2})

    assert wider.key() != lights.key()


def test_finer_steps_change_the_key_and_split_a_band() -> None:
    """The step sizes are part of the key, and finer bands tell apart lights coarse ones merge."""
    fine = LightSteps(
        angle_steps=256, distance_bands_per_doubling=16, color_step=2, intensity_steps_per_unit=128
    )
    first = sprite_lights(x=BASE_X, y=BASE_Y)
    second = with_point(lights=first, changes={'x': BASE_X + 1.5})

    assert first.key() == second.key()
    fine_first = first.model_copy(update={'steps': fine})
    fine_second = second.model_copy(update={'steps': fine})
    assert fine_first.key() != first.key()
    assert fine_first.key() != fine_second.key()


@pytest.mark.parametrize(
    'steps',
    [
        LightSteps(angle_steps=128),
        LightSteps(distance_bands_per_doubling=8),
        LightSteps(color_step=16),
        LightSteps(intensity_steps_per_unit=64),
    ],
)
def test_the_key_holds_the_steps(steps: LightSteps) -> None:
    """Dark, empty light sets differ only in their steps, and that alone changes the key."""
    dark = SpriteSpaceLights(
        ambient=AmbientLight(color=(0, 0, 0), intensity=0.0), sprite_width=4, sprite_height=4
    )

    assert dark.model_copy(update={'steps': steps}).key() != dark.key()


def test_lights_for_sprite_carries_the_light_sets_steps() -> None:
    """The scene's step sizes travel with its lights into sprite space."""
    steps = LightSteps(angle_steps=128)
    lights = lights_for_sprite(
        light_set=LightSet(steps=steps),
        sprite_world_x=0.0,
        sprite_world_y=0.0,
        scale=1,
        sprite_size=(4, 4),
    )

    assert lights.steps == steps


@pytest.mark.parametrize(
    'values',
    [
        {'angle_steps': 62},
        {'angle_steps': 0},
        {'distance_bands_per_doubling': 0},
        {'color_step': 0},
        {'color_step': 256},
        {'intensity_steps_per_unit': 0},
    ],
)
def test_light_steps_refuse_unusable_sizes(values: dict[str, object]) -> None:
    """Angle steps must be a positive multiple of 4; every other size at least 1, color to 255."""
    with pytest.raises(pydantic.ValidationError):
        LightSteps.model_validate(values)
