"""Test the Mascot demo's firefly (mascot_demo.firefly): its place, its glow, its throbbing light.

The spec (plans/2026-11-24-engine-lighting-3-owl-forest.md, 5.2 and 5.4; the implementation
plan's Global Constraints and Review Focus 3 and 4): one firefly, a 5x5 sprite at the owl's
scale with a ``PhysicsBody`` of no behaviors and no constraints, so it holds still. Its light is
one point light at the body, 48 native pixels above the ground at any scale (rendered at its
length band's representative, about 45.25), sRGB (200, 255, 120), over an ambient floor of 2/32
(the owner's values of 2026-11-24). The throb is a 1.6-second cycle between intensity 0.75 and
1.6875, rounded to 8 levels, each on a 1/32 intensity band's representative, so
it takes 8 light keys and no more. The body's glow colors stay as stored whatever the light. A
mirrored or left-facing owl is lit on the side facing the firefly. After the second cycle, with
nothing moving, the lit-frame cache gains nothing.
"""

from __future__ import annotations

import itertools
import math
from typing import TYPE_CHECKING

import numpy as np
import pygame
import pytest

import mascot_demo
from glitchygames.display_mode import set_display_mode
from glitchygames.input.state import InputSnapshot, set_current_input
from glitchygames.lighting.lights import LightSet, lights_for_sprite
from glitchygames.lighting.pipeline import LIT_FRAME_CACHE
from glitchygames.lighting.scene import LitPolicy
from glitchygames.sprites import AnimatedSprite
from mascot_demo import firefly, forest
from mascot_demo.firefly import (
    FIREFLY_GLOW_COLORS,
    FIREFLY_HOME_NATIVE,
    Firefly,
    firefly_light_set,
    throb_intensity,
    throb_level,
)
from mascot_demo.forest import ForestPieceSprite
from mascot_demo.lighting_modes import ForestLighting

if TYPE_CHECKING:
    from pytest_mock import MockerFixture

DEMO_DISPLAY_SIZE = (1728, 972)
SMALL_DISPLAY_SIZE = (800, 480)
FRAME_SECONDS = 0.1
# The spec's light and throb (Global Constraints)
LIGHT_HEIGHT_NATIVE = 48
RENDERED_LIGHT_HEIGHT_NATIVE = 2 ** (22 / 4)
LIGHT_MINIMUM_DISTANCE_NATIVE = 4
LIGHT_COLOR = (200, 255, 120)
AMBIENT_INTENSITY = 0.0625
THROB_CYCLE_SECONDS = 1.6
LOWEST_INTENSITY = 0.75
HIGHEST_INTENSITY = 1.6875
THROB_LEVELS = 8
INTENSITY_STEPS_PER_UNIT = 32
# Points sampled over one throb cycle
CYCLE_SAMPLES = 600
# Ticks the still firefly is run for
STILL_TICKS = 1000
# The frame rate the long run steps at, and how many cycles it runs
LONG_RUN_FRAMES_PER_SECOND = 60
LONG_RUN_CYCLES = 10
# How far beside the firefly the owl and the lit piece are put, in native pixels
BESIDE_NATIVE = 40
# The transparency key, which lighting never touches
MAGENTA = (255, 0, 255)


def hold() -> None:
    """Make the frame's polled input hold no key."""
    set_current_input(
        snapshot=InputSnapshot(
            pressed_scancodes=frozenset(),
            modifiers=0,
            mouse_position=(0, 0),
            mouse_buttons=(False, False, False),
            mouse_focused=True,
        )
    )


def scene_on(size: tuple[int, int]) -> mascot_demo.Game:
    """Return the demo's scene on a window of that size, nothing held.

    Returns:
        The scene.

    """
    set_display_mode(size=size)
    hold()
    return mascot_demo.Game(options={})


@pytest.fixture
def scene() -> mascot_demo.Game:
    """Return the demo's scene on its default 1728 by 972 window.

    Returns:
        The scene.

    """
    return scene_on(DEMO_DISPLAY_SIZE)


@pytest.fixture(
    params=[DEMO_DISPLAY_SIZE, SMALL_DISPLAY_SIZE],
    ids=[f'{width}x{height}' for width, height in (DEMO_DISPLAY_SIZE, SMALL_DISPLAY_SIZE)],
)
def scene_on_each_window(request: pytest.FixtureRequest) -> mascot_demo.Game:
    """Return the demo's scene at 6x (1728x972) and at 3x (800x480).

    Returns:
        The scene.

    """
    return scene_on(request.param)


def frame_and_light(scene: mascot_demo.Game, *, seconds: float = FRAME_SECONDS) -> None:
    """Run one frame's logic, sprite update and lighting step, as the scene manager does."""
    scene.dt_tick(seconds)
    scene.update()
    scene.light_sprites()


def cycle_seconds(count: int = CYCLE_SAMPLES) -> list[float]:
    """Return evenly spaced times over one throb cycle, each in the middle of its slice of 1.6 s.

    Mid-slice, so no sample falls exactly on a level's edge (a quarter or a sixth of a cycle),
    where the float arithmetic of a time a cycle later may round to the next level.

    Returns:
        The times.

    """
    return [(index + 0.5) * THROB_CYCLE_SECONDS / count for index in range(count)]


def light_key(*, light_set: LightSet, sprite: AnimatedSprite) -> tuple[object, ...]:
    """Return the quantized light key a light set gives a sprite (the lit-frame cache's part).

    Returns:
        The key.

    """
    return lights_for_sprite(
        light_set=light_set,
        sprite_world_x=sprite.rect.x,
        sprite_world_y=sprite.rect.y,
        scale=sprite.scale,
        sprite_size=(sprite.rect.width // sprite.scale, sprite.rect.height // sprite.scale),
    ).key()


def lit_to_unlit_by_half(sprite: AnimatedSprite) -> tuple[float, float]:
    """Return how much brighter lighting made each half of a sprite's drawn image.

    The sum of the lit image's red, green and blue over the sprite's pixels (not the key, not
    transparent) divided by the unlit image's sum, for the left half and the right half. A ratio
    and not a brightness, so the owls' baked shading does not count.

    Returns:
        The left half's ratio and the right half's.

    """
    lit = pygame.surfarray.array3d(sprite.image).astype(np.float64)
    unlit_surface = sprite.unlit_frame_with_look()
    unlit = pygame.surfarray.array3d(unlit_surface).astype(np.float64)
    alpha = pygame.surfarray.array_alpha(unlit_surface)
    is_sprite = (alpha > 0) & np.any(unlit != np.array(MAGENTA), axis=2)
    middle = lit.shape[0] // 2
    ratios = []
    for columns in (slice(0, middle), slice(middle, None)):
        mask = is_sprite[columns]
        ratios.append(float(lit[columns][mask].sum() / unlit[columns][mask].sum()))
    return ratios[0], ratios[1]


def place_owl_center(scene: mascot_demo.Game, *, center_x: float, center_y: float) -> None:
    """Put the owl's center at a point, through the demo's own position, and run a lit frame."""
    scene.position_x = center_x
    scene.position_y = center_y
    frame_and_light(scene)


def test_the_throb_takes_exactly_eight_light_keys(scene: mascot_demo.Game) -> None:
    """Over one cycle sampled 600 times, the light set gives a lit sprite 8 keys, never more."""
    (stump,) = [piece for piece in scene.forest_pieces if piece.forest_piece.name == 'stump']

    keys = {
        light_key(
            light_set=firefly_light_set(firefly=scene.firefly, level=throb_level(seconds=seconds)),
            sprite=stump,
        )
        for seconds in cycle_seconds()
    }

    assert len(keys) == THROB_LEVELS


def test_the_throb_runs_between_its_bounds() -> None:
    """Every level's intensity is in [0.75, 1.6875], on a 1/32 band, and the cycle is 1.6 s.

    Both ends are reached (level 0 at the cycle's start, level 7 half-way), each level is
    brighter than the one before, and a time and the same time a cycle later have one level;
    half a cycle later does not (the cycle is not shorter).
    """
    intensities = [throb_intensity(level=level) for level in range(THROB_LEVELS)]
    seconds = cycle_seconds()

    assert all(LOWEST_INTENSITY <= intensity <= HIGHEST_INTENSITY for intensity in intensities)
    assert all((intensity * INTENSITY_STEPS_PER_UNIT).is_integer() for intensity in intensities)
    assert intensities == sorted(set(intensities))
    assert intensities[0] == LOWEST_INTENSITY
    assert intensities[-1] == HIGHEST_INTENSITY
    assert {throb_level(seconds=time) for time in seconds} == set(range(THROB_LEVELS))
    assert throb_level(seconds=0.0) == 0
    assert throb_level(seconds=THROB_CYCLE_SECONDS / 2) == THROB_LEVELS - 1
    for time in seconds:
        for cycles in (1, 2, 7):
            later = time + cycles * THROB_CYCLE_SECONDS
            assert throb_level(seconds=later) == throb_level(seconds=time)
    half_a_cycle_later = [throb_level(seconds=time + THROB_CYCLE_SECONDS / 2) for time in seconds]
    assert half_a_cycle_later != [throb_level(seconds=time) for time in seconds]


def test_the_firefly_stays_where_it_was_placed(scene: mascot_demo.Game) -> None:
    """1,000 ticks later its body is still at its home, with no behaviors or constraints.

    Its home is the center of its native pixel, so the sprite's top-left is on the forest's grid.
    """
    body = scene.firefly.body
    scale = scene.owl_scale
    corner = forest.native_to_world(
        native_x=FIREFLY_HOME_NATIVE[0],
        native_y=FIREFLY_HOME_NATIVE[1],
        scale=scale,
        window_size=DEMO_DISPLAY_SIZE,
    )
    home = (corner[0] + scale / 2, corner[1] + scale / 2)

    for _ in range(STILL_TICKS):
        scene.dt_tick(FRAME_SECONDS)

    assert body.behaviors == []
    assert body.constraints == []
    assert (body.world_x, body.world_y) == home
    # The sprite is centered on the body
    assert scene.firefly.world_x + scene.firefly.rect.width / 2 == home[0]
    assert scene.firefly.world_y + scene.firefly.rect.height / 2 == home[1]
    # Its top-left is a native pixel's corner: a whole number of native pixels from the forest's
    origin_x, origin_y = forest.forest_origin(scale=scale, window_size=DEMO_DISPLAY_SIZE)
    assert (scene.firefly.world_x - origin_x) % scale == 0
    assert (scene.firefly.world_y - origin_y) % scale == 0


def test_the_firefly_is_a_forest_piece_and_not_an_owl(scene: mascot_demo.Game) -> None:
    """It is the forest's ``firefly`` piece, on the middle layer, depth-sorted by its base."""
    fly = scene.firefly

    assert isinstance(fly, Firefly)
    assert isinstance(fly, ForestPieceSprite)
    assert fly.forest_piece.name == 'firefly'
    assert fly in scene.all_sprites
    assert fly.scale == scene.owl_scale
    assert fly.base_world_y == fly.world_y + fly.rect.height
    assert fly.current_animation == 'flicker'
    assert fly.is_playing
    # Behind the owl when its base is above the owl's feet, in front when below
    scene.position_y = (fly.base_world_y - scene.figure_size // 2) + scene.owl_scale
    scene.dt_tick(FRAME_SECONDS)
    layers = scene.all_sprites
    assert layers.get_layer_of_sprite(fly) < layers.get_layer_of_sprite(scene.active_owl)
    scene.position_y = (fly.base_world_y - scene.figure_size // 2) - scene.owl_scale
    scene.dt_tick(FRAME_SECONDS)
    assert layers.get_layer_of_sprite(fly) > layers.get_layer_of_sprite(scene.active_owl)


def test_the_light_is_48_native_pixels_high_at_every_scale(
    scene_on_each_window: mascot_demo.Game,
) -> None:
    """One point light at the body, the spec's color, over ambient 2/32: 48 native pixels high.

    Its minimum distance is 4 native pixels; as quantized for lighting, the height is its length
    band's representative, about 45.25, and the ambient stays 2/32 (exactly on a band).
    """
    scene = scene_on_each_window
    fly = scene.firefly

    for level in range(THROB_LEVELS):
        light_set = firefly_light_set(firefly=fly, level=level)
        (point,) = light_set.points
        assert (point.world_x, point.world_y) == (fly.body.world_x, fly.body.world_y)
        assert point.color == LIGHT_COLOR
        assert point.intensity == throb_intensity(level=level)
        assert point.height == LIGHT_HEIGHT_NATIVE * scene.owl_scale
        assert point.minimum_distance == LIGHT_MINIMUM_DISTANCE_NATIVE * scene.owl_scale
        assert light_set.directionals == ()
        assert light_set.ambient.intensity == AMBIENT_INTENSITY
        sprite_space = lights_for_sprite(
            light_set=light_set,
            sprite_world_x=0.0,
            sprite_world_y=0.0,
            scale=scene.owl_scale,
            sprite_size=(5, 5),
        )
        assert sprite_space.points[0].height == LIGHT_HEIGHT_NATIVE
        rendered = sprite_space.quantized()
        assert rendered.points[0].height == RENDERED_LIGHT_HEIGHT_NATIVE
        assert rendered.points[0].intensity == throb_intensity(level=level)
        assert rendered.ambient.intensity == AMBIENT_INTENSITY


def test_each_level_keeps_its_light_set(scene: mascot_demo.Game) -> None:
    """A level's light set is built once and kept, so its cached quantized key is reused.

    A new body position builds the sets again, from the new position.
    """
    fly = scene.firefly
    first = [fly.light_set(level=level) for level in range(THROB_LEVELS)]
    again = [fly.light_set(level=level) for level in reversed(range(THROB_LEVELS))]

    assert all(kept is built for kept, built in zip(first, reversed(again), strict=True))
    assert len({id(light_set) for light_set in first}) == THROB_LEVELS

    fly.body.world_x += scene.owl_scale
    moved = fly.light_set(level=0)

    assert moved is not first[0]
    assert moved.points[0].world_x == fly.body.world_x


def test_the_scene_is_lit_by_the_firefly_at_the_frame_clocks_level(
    scene: mascot_demo.Game, mocker: MockerFixture
) -> None:
    """Each frame's light set holds the firefly's light at the throb level of the frame clock.

    The firefly's light and ambient come first and unchanged, the lamps' lights after them
    (``Game.scene_light_set``). In lighting mode B every animated sprite is lit
    (``LitPolicy.ALL_ANIMATED``) but the backdrop, never lit; the set changes only when the
    level does.
    """
    frame_clock = mocker.patch('glitchygames.clock.frame_clock_seconds', return_value=0.0)
    scene.set_lighting_mode(mode=ForestLighting.B)
    scene.dt_tick(FRAME_SECONDS)
    at_start = scene.lighting.lights

    assert at_start is scene.scene_light_set(level=0)
    assert at_start.points[0] == scene.firefly.light_set(level=0).points[0]
    assert at_start.ambient == scene.firefly.light_set(level=0).ambient
    assert scene.lighting.policy is LitPolicy.ALL_ANIMATED
    (backdrop,) = [piece for piece in scene.forest_pieces if piece.forest_piece.name == 'backdrop']
    assert not scene.lighting.is_lit(sprite=backdrop)
    assert scene.lighting.is_lit(sprite=scene.active_owl)
    assert scene.lighting.is_lit(sprite=scene.firefly)
    assert all(
        scene.lighting.is_lit(sprite=piece)
        for piece in scene.forest_pieces
        if piece is not backdrop
    )

    frame_clock.return_value = 0.01
    scene.dt_tick(FRAME_SECONDS)
    assert scene.lighting.lights is at_start

    frame_clock.return_value = THROB_CYCLE_SECONDS / 2
    scene.dt_tick(FRAME_SECONDS)
    brightest = scene.lighting.lights
    assert brightest is scene.scene_light_set(level=THROB_LEVELS - 1)
    assert brightest is not None
    assert brightest.points[0] == scene.firefly.light_set(level=THROB_LEVELS - 1).points[0]


def test_apply_lighting_turns_the_lights_off_and_back_on(scene: mascot_demo.Game) -> None:
    """The one place the mode's policy and light set are put on the scene: Off, then B.

    Off has no lights, frame after frame; B has the scene's set (the firefly's light and the
    lamps') at once, before any frame, and the label names each mode.
    """
    scene.set_lighting_mode(mode=ForestLighting.OFF)
    scene.dt_tick(FRAME_SECONDS)

    assert scene.lighting.lights is None
    assert scene.lighting.policy is LitPolicy.OPT_IN

    assert scene.lighting_label.text == 'lighting: off'

    scene.set_lighting_mode(mode=ForestLighting.B)

    assert scene.lighting_label.text == 'lighting: B, the whole forest lit'
    assert scene.lighting.lights is scene.scene_light_set(level=firefly.throb_level_now())
    assert scene.lighting.policy is LitPolicy.ALL_ANIMATED


def test_the_light_follows_the_body(scene: mascot_demo.Game, mocker: MockerFixture) -> None:
    """The body left of the stump lights the stump's left half more; right of it, its right."""
    mocker.patch('glitchygames.clock.frame_clock_seconds', return_value=THROB_CYCLE_SECONDS / 2)
    (stump,) = [piece for piece in scene.forest_pieces if piece.forest_piece.name == 'stump']
    stump_center_x = stump.world_x + stump.rect.width / 2
    stump_center_y = stump.world_y + stump.rect.height / 2
    body = scene.firefly.body
    beside = BESIDE_NATIVE * scene.owl_scale

    body.world_x, body.world_y = stump_center_x - beside, stump_center_y
    frame_and_light(scene)
    left_when_left, right_when_left = lit_to_unlit_by_half(stump)
    body.world_x = stump_center_x + beside
    frame_and_light(scene)
    left_when_right, right_when_right = lit_to_unlit_by_half(stump)

    assert left_when_left > right_when_left
    assert right_when_right > left_when_right
    # The sprite and the light went together
    assert scene.lighting.lights is not None
    assert scene.lighting.lights.points[0].world_x == body.world_x
    assert scene.firefly.world_x + scene.firefly.rect.width / 2 == body.world_x


def test_the_firefly_glows_at_every_level(scene: mascot_demo.Game, mocker: MockerFixture) -> None:
    """At each of the 8 levels its body's pixels are its stored glow colors; its wings are lit."""
    frame_clock = mocker.patch('glitchygames.clock.frame_clock_seconds', return_value=0.0)
    fly = scene.firefly
    levels_seen = set()
    wing_colors_seen = set()
    for seconds in cycle_seconds(count=64):
        frame_clock.return_value = seconds
        frame_and_light(scene)
        levels_seen.add(throb_level(seconds=seconds))
        assert fly.lighting is not None
        lit = pygame.surfarray.array3d(fly.image)
        unlit = pygame.surfarray.array3d(fly.unlit_frame_with_look())
        is_glow = np.zeros(unlit.shape[:2], dtype=bool)
        for color in FIREFLY_GLOW_COLORS:
            is_glow |= np.all(unlit == np.array(color), axis=2)
        assert is_glow.any()
        assert np.array_equal(lit[is_glow], unlit[is_glow])
        is_wing = ~is_glow & np.any(unlit != np.array(MAGENTA), axis=2)
        assert not np.array_equal(lit[is_wing], unlit[is_wing])
        wing_colors_seen.add(tuple(lit[is_wing][0]))

    assert levels_seen == set(range(THROB_LEVELS))
    # The wings follow the throb: brighter levels, other colors
    assert len(wing_colors_seen) > 1


@pytest.mark.parametrize('how', ['facing_west', 'mirrored'])
def test_the_owl_facing_left_is_lit_on_the_firefly_side(
    scene: mascot_demo.Game, mocker: MockerFixture, how: str
) -> None:
    """An owl facing left, drawn so (its west frames) or mirrored, is lit on the firefly's side.

    Right of the firefly, the half of its drawn image toward the firefly (the left) gains more
    light than the other; left of the firefly, the right half does: never mirrored away.
    """
    mocker.patch('glitchygames.clock.frame_clock_seconds', return_value=THROB_CYCLE_SECONDS / 2)
    if how == 'facing_west':
        scene.facing = 'w'
    owl = scene.active_owl
    body = scene.firefly.body
    beside = BESIDE_NATIVE * scene.owl_scale

    for side in (1, -1):
        place_owl_center(scene, center_x=body.world_x + side * beside, center_y=body.world_y)
        if how == 'mirrored':
            owl.mirrored = True
            scene.light_sprites()
        assert owl.lighting is not None
        assert scene.animation_name == ('idle_w' if how == 'facing_west' else 'idle_s')
        left, right = lit_to_unlit_by_half(owl)
        if side == 1:
            assert left > right
        else:
            assert right > left


def run_throb_cycles(
    scene: mascot_demo.Game, mocker: MockerFixture
) -> tuple[dict[int, int], set[tuple[int, str, int]]]:
    """Run 10 throb cycles of lit frames at 60 frames a second, nothing held.

    Returns:
        The lit-frame cache's entry count after each cycle (1 to 10), and every frame lit during
        the run: (the sprite's id, its animation, its frame index).

    """
    now = 0.0
    mocker.patch('glitchygames.clock.frame_clock_seconds', side_effect=lambda: now)
    frame_seconds = 1 / LONG_RUN_FRAMES_PER_SECOND
    frames_per_cycle = round(THROB_CYCLE_SECONDS * LONG_RUN_FRAMES_PER_SECOND)
    entries_after_cycle = {}
    frames_lit = set()
    for cycle, _ in itertools.product(range(1, LONG_RUN_CYCLES + 1), range(frames_per_cycle)):
        frame_and_light(scene, seconds=frame_seconds)
        now += frame_seconds
        entries_after_cycle[cycle] = len(LIT_FRAME_CACHE)
        frames_lit |= {
            (id(sprite), sprite.current_animation, sprite.current_frame)
            for sprite in scene.all_sprites
            if isinstance(sprite, AnimatedSprite) and sprite.lighting is not None
        }
    return entries_after_cycle, frames_lit


@pytest.mark.parametrize('mode', [ForestLighting.A, ForestLighting.B], ids=['a', 'b'])
def test_many_cycles_add_no_lit_frames(
    scene: mascot_demo.Game, mocker: MockerFixture, mode: ForestLighting
) -> None:
    """With nothing moving, the lit-frame cache holds as many entries after 10 cycles as after 2.

    Review Focus 4, in modes A and B (B lights more: the far trunks too): the forest's pieces
    and the firefly (its flicker included) are lit at each of the 8 levels during the first
    cycles; after that every level is a cache hit, so a long run adds nothing. The owl is left
    out of the lighting here: its idle animation moves, out of step with the throb (the next
    test).
    """
    scene.set_lighting_mode(mode=mode)
    scene.lighting.exclude(sprite=scene.active_owl)

    entries_after_cycle, frames_lit = run_throb_cycles(scene, mocker)

    assert entries_after_cycle[1] > 0
    assert {entries_after_cycle[cycle] for cycle in range(2, LONG_RUN_CYCLES + 1)} == {
        entries_after_cycle[2]
    }
    assert entries_after_cycle[LONG_RUN_CYCLES] == THROB_LEVELS * len(frames_lit)


def test_an_idling_owl_adds_lit_frames_only_until_each_frame_met_each_level(
    scene: mascot_demo.Game, mocker: MockerFixture
) -> None:
    """The idling owl's frames meet the 8 levels over a few cycles, then the cache stops growing.

    Its idle loop (6 frames of 0.2 s) is out of step with the 1.6-second throb, so some of its
    frames meet a level for the first time after the second cycle; but the cache never holds more
    than 8 entries per frame lit, never drops one, and holds the bound by the tenth cycle. When
    the bound is first reached depends on how the owl's frames fall against the throb (cycle 5
    here: ``AnimatedSprite.update`` starts each frame's timer again from 0 rather than carrying
    the remainder, so at 60 frames a second each 0.2 s frame lasts 13 frames), so only the bound
    and the tenth cycle are checked.
    """
    entries_after_cycle, frames_lit = run_throb_cycles(scene, mocker)

    bound = THROB_LEVELS * len(frames_lit)
    assert all(entries <= bound for entries in entries_after_cycle.values())
    counts = [entries_after_cycle[cycle] for cycle in range(1, LONG_RUN_CYCLES + 1)]
    assert counts == sorted(counts)
    assert entries_after_cycle[LONG_RUN_CYCLES] == bound


def test_the_throb_level_reads_the_frame_clock(mocker: MockerFixture) -> None:
    """The scene's level now is the throb level of the frame clock's seconds."""
    frame_clock = mocker.patch(
        'glitchygames.clock.frame_clock_seconds', return_value=THROB_CYCLE_SECONDS / 2
    )

    assert firefly.throb_level_now() == THROB_LEVELS - 1
    frame_clock.assert_called_once_with()


def test_the_intensity_of_a_level_outside_the_throb_is_refused() -> None:
    """Only levels 0 to 7 have an intensity."""
    for level in (-1, THROB_LEVELS):
        with pytest.raises(ValueError, match=str(level)):
            throb_intensity(level=level)


def test_the_cycle_is_a_smooth_pulse() -> None:
    """The level rises for half a cycle and falls for the other half, one step at a time."""
    levels = [throb_level(seconds=time) for time in cycle_seconds()]
    half = len(levels) // 2

    assert levels[:half] == sorted(levels[:half])
    assert levels[half:] == sorted(levels[half:], reverse=True)
    assert all(abs(after - before) <= 1 for before, after in itertools.pairwise(levels))
    assert math.isclose(THROB_CYCLE_SECONDS, firefly.THROB_CYCLE_SECONDS)
