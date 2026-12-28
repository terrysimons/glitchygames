"""Test the Mascot demo's fireflies (mascot_demo.firefly): their flight, glow and throbbing light.

The spec (plans/2026-11-24-engine-lighting-3-owl-forest.md, 5.2 and 5.4; the implementation
plan's Global Constraints and Review Focus 3 and 4; the flight brief of 2026-11-25): fireflies,
each a 5x5 sprite at the owl's scale on a ``PhysicsBody`` that wanders its own home area of the
clearing (a wander behavior drawing targets from the firefly's own named stream, and the area's
bounds), deterministic for a seed, at speeds in native pixels per second times the scale.
``--fireflies N`` (default 6) sets how many. Each one's light is one point light at its body, 48
native pixels above the ground at any scale (rendered at its length band's representative, about
45.25), sRGB (200, 255, 120), over an ambient floor of 2/32 (the owner's values of 2026-11-24).
The throb is a 1.6-second cycle between intensity 0.75 and 1.6875, rounded to 8 levels, each on a
1/32 intensity band's representative, so one firefly takes 8 light keys and no more; each firefly
throbs at a phase of its own. The body's glow colors stay as stored whatever the light. A mirrored
or left-facing owl is lit on the side facing the firefly. After the second cycle, with nothing
moving (the fireflies held still), the lit-frame cache gains nothing.
"""

from __future__ import annotations

import argparse
import contextlib
import itertools
import math
import re
import sys
from typing import TYPE_CHECKING

import numpy as np
import pygame
import pytest

import mascot_demo
from glitchygames.exit_codes import ExitCode
from glitchygames.input.state import InputSnapshot, set_current_input
from glitchygames.lighting.lights import LightSet, lights_for_sprite
from glitchygames.lighting.pipeline import LIT_FRAME_CACHE
from glitchygames.lighting.scene import LitPolicy
from glitchygames.physics import BoundsConstraint
from glitchygames.randomness import reset_streams
from glitchygames.replay.tools.registry import add_game_flags, tool_flags
from glitchygames.sprites import AnimatedSprite
from glitchygames.testing import regressed_seeds
from glitchygames.tracing import read_trace_result
from mascot_demo import firefly, forest
from mascot_demo.firefly import (
    CLEARING_NATIVE,
    CRUISE_SPEED_NATIVE,
    FIREFLY_GLOW_COLORS,
    FIREFLY_HOME_NATIVE,
    STEERING_ACCELERATION_NATIVE,
    Firefly,
    firefly_point_light,
    home_areas_native,
    throb_intensity,
    throb_level,
    throb_levels_now,
    throb_phase_seconds,
    wander_stream_name,
)
from mascot_demo.flight import FlightArea, WanderBehavior
from mascot_demo.forest import ForestPieceSprite
from mascot_demo.lighting_modes import ForestLighting
from tests.demo_runs import (
    DEMO_RUN_ARGUMENTS,
    DemoRunEngine,
    ScriptedInput,
    engine_run_environment,
    serve_fixed_frame_time,
)
from tests.display_canvas import show_canvas_on_new_display
from tests.replay.replay_helpers import replay_through_engine
from tests.running_game_support import GameStart, running_game_from

if TYPE_CHECKING:
    from collections.abc import Generator
    from pathlib import Path

    from pytest_mock import MockerFixture

    from tests.running_game_support import RunningGame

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
# The fireflies a scene has by default, and the master seeds the flight tests fly from
DEFAULT_FIREFLIES = 6
TEST_SEED = 20261125
OTHER_SEED = 20261126
# Frames of flight the path tests compare: 20 seconds at 0.1 s
FLIGHT_FRAMES = 200
# The flight key, and its labels as the demo words them
FLYING_LABEL = 'G: fireflies flying'
STANDING_LABEL = 'G: fireflies still'
# The recorded run with the flight key: G on frame 2, an emote on the last scripted frame
RECORDED_RESOLUTION = '800x480'
RECORDED_LAST_FRAME = 60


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


def scene_on(
    size: tuple[int, int],
    *,
    fireflies: int | None = 1,
    seed: int = TEST_SEED,
    flight: bool | None = True,
) -> mascot_demo.Game:
    """Return the demo's scene on a window of that size, nothing held, its streams seeded.

    One firefly unless told otherwise (None: the option's default), so a test of one light sees
    one light; flying unless told otherwise (None: the option's default, standing).

    Returns:
        The scene.

    """
    # A display opened in a test body is black until the canvas is shown on it
    show_canvas_on_new_display(size=size)
    hold()
    reset_streams(seed=seed)
    options: dict[str, object] = {}
    if fireflies is not None:
        options['fireflies'] = fireflies
    if flight is not None:
        options['firefly_flight'] = flight
    return mascot_demo.Game(options=options)


@contextlib.contextmanager
def running_on(
    size: tuple[int, int], *, fireflies: int | None = None
) -> Generator[tuple[RunningGame, mascot_demo.Game]]:
    """Run the demo on a window of that size, its streams seeded, flight at its default.

    The size and the count are asked for as a player asks (``--resolution``, ``--fireflies``;
    None leaves the count at its default). A frame takes no game time unless the test runs it
    with ``run_frame_taking``.

    Yields:
        The running game and the demo's scene.

    """
    width, height = size
    count = () if fireflies is None else ('--fireflies', str(fireflies))
    start = GameStart(
        random_seed=TEST_SEED, extra_arguments=('--resolution', f'{width}x{height}', *count)
    )
    with running_game_from(scene_class=mascot_demo.Game, start=start) as (game, scene):
        # The window asked for, checked: a case named for one window must never run on another
        assert (scene.screen_width, scene.screen_height) == (width, height)
        yield game, scene


def fly_running(game: RunningGame, *, frames: int) -> list[list[tuple[float, float]]]:
    """Run frames of the running game and return each frame's firefly body positions.

    Returns:
        One list of (x, y) per frame, in index order.

    """
    scene = game.scene
    assert isinstance(scene, mascot_demo.Game)
    positions = []
    for _ in range(frames):
        game.run_frame_taking(FRAME_SECONDS)
        positions.append([(each.body.world_x, each.body.world_y) for each in scene.fireflies])
    return positions


def hold_fireflies_still(scene: mascot_demo.Game) -> None:
    """Take every firefly's wander behavior away, so its body stays where it is."""
    for fly in scene.fireflies:
        fly.body.behaviors.clear()


def fly(scene: mascot_demo.Game, *, frames: int = FLIGHT_FRAMES) -> list[list[tuple[float, float]]]:
    """Run frames of logic and return each frame's firefly body positions, in index order.

    Returns:
        One list of (x, y) per frame.

    """
    positions = []
    for _ in range(frames):
        scene.dt_tick(FRAME_SECONDS)
        positions.append([(each.body.world_x, each.body.world_y) for each in scene.fireflies])
    return positions


@pytest.fixture
def scene() -> mascot_demo.Game:
    """Return the demo's scene on its default 1728 by 972 window, with one firefly.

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
        sprite_world_x=int(sprite.rect.x),
        sprite_world_y=int(sprite.rect.y),
        scale=sprite.scale,
        sprite_size=(
            int(sprite.rect.width) // sprite.scale,
            int(sprite.rect.height) // sprite.scale,
        ),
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

    hold_fireflies_still(scene)
    keys = {
        light_key(
            light_set=scene.scene_light_set(levels=(throb_level(seconds=seconds),)),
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


def test_each_firefly_starts_at_its_home_areas_center_and_flies_by_wandering(
    scene_on_each_window: mascot_demo.Game,
) -> None:
    """Its body has the wander behavior and its area's bounds, on its own stream, and it moves.

    Its area is its home area of the clearing in world pixels (one firefly: the whole clearing);
    it starts at its home (the pre-flight home, which the clearing holds; the sprite centered on
    the body), and frames later it has left it.
    """
    scene = scene_on_each_window
    fly_0 = scene.firefly
    scale = scene.owl_scale
    origin_x, origin_y = forest.forest_origin(
        scale=scale, window_size=(scene.screen_width, scene.screen_height)
    )
    left, top, right, bottom = CLEARING_NATIVE
    expected_area = FlightArea(
        left=origin_x + left * scale,
        top=origin_y + top * scale,
        right=origin_x + right * scale,
        bottom=origin_y + bottom * scale,
    )
    center = (
        origin_x + (FIREFLY_HOME_NATIVE[0] + 0.5) * scale,
        origin_y + (FIREFLY_HOME_NATIVE[1] + 0.5) * scale,
    )

    assert fly_0.flight_area == expected_area
    assert (fly_0.body.world_x, fly_0.body.world_y) == center
    assert fly_0.world_x + fly_0.rect.width / 2 == center[0]
    (behavior,) = fly_0.body.behaviors
    assert isinstance(behavior, WanderBehavior)
    assert behavior.area == expected_area
    assert behavior.stream_name == 'mascot_demo.firefly.0.wander'
    assert behavior.settings.cruise_speed == CRUISE_SPEED_NATIVE * scale
    assert behavior.settings.steering_acceleration == STEERING_ACCELERATION_NATIVE * scale
    (bounds,) = fly_0.body.constraints
    assert isinstance(bounds, BoundsConstraint)
    assert (bounds.min_x, bounds.min_y, bounds.max_x, bounds.max_y) == (
        expected_area.left,
        expected_area.top,
        expected_area.right,
        expected_area.bottom,
    )

    fly(scene, frames=20)

    assert (fly_0.body.world_x, fly_0.body.world_y) != center
    # The sprite follows the body
    assert fly_0.world_x + fly_0.rect.width / 2 == fly_0.body.world_x
    assert fly_0.world_y + fly_0.rect.height / 2 == fly_0.body.world_y


def test_the_path_is_the_same_for_the_same_seed_and_differs_for_another() -> None:
    """Two scenes from one master seed fly every firefly along the same path; another seed not.

    Six fireflies, 200 frames: positions equal exactly, frame for frame.
    """
    first = fly(scene_on(DEMO_DISPLAY_SIZE, fireflies=None, seed=TEST_SEED))
    again = fly(scene_on(DEMO_DISPLAY_SIZE, fireflies=None, seed=TEST_SEED))
    other = fly(scene_on(DEMO_DISPLAY_SIZE, fireflies=None, seed=OTHER_SEED))

    assert len(first[0]) == DEFAULT_FIREFLIES
    assert first == again
    assert first != other
    # Every firefly differs under the other seed: each has a stream of its own
    for index in range(DEFAULT_FIREFLIES):
        assert [frame[index] for frame in first] != [frame[index] for frame in other]


@pytest.mark.parametrize('seed', regressed_seeds.seed_cases(saved=[TEST_SEED]))
def test_every_firefly_stays_inside_its_home_area(seed: int | str, request) -> None:
    """Over 200 frames each body stays in its own area, and the areas lie inside the clearing.

    The ``random`` case draws a fresh master seed each run and names it on failure.
    """
    chosen_seed = regressed_seeds.resolve_seed(
        seed,
        node=request.node,
        saved_in="beside TEST_SEED in this test's cases (test_mascot_demo_firefly.py)",
        bits=64,
    )
    scene = scene_on(DEMO_DISPLAY_SIZE, fireflies=None, seed=chosen_seed)
    clearing = FlightArea.bounding(areas=[each.flight_area for each in scene.fireflies])

    for frame in fly(scene):
        for each, (world_x, world_y) in zip(scene.fireflies, frame, strict=True):
            assert each.flight_area.contains(world_x=world_x, world_y=world_y), chosen_seed
            assert clearing.contains(world_x=world_x, world_y=world_y), chosen_seed


def test_the_path_in_native_pixels_is_the_same_at_every_scale() -> None:
    """At 6x and 3x, a firefly crosses the same native pixels in the same time.

    Its speeds are native pixels per second times the scale, and its targets the same fractions
    of its area, so its offset from its area's corner over the scale is the same path.
    """
    paths = []
    for size in (DEMO_DISPLAY_SIZE, SMALL_DISPLAY_SIZE):
        scene = scene_on(size, fireflies=None)
        positions = fly(scene, frames=50)
        area = scene.firefly.flight_area
        paths.append([
            ((x - area.left) / scene.owl_scale, (y - area.top) / scene.owl_scale)
            for x, y in (frame[0] for frame in positions)
        ])

    for at_six, at_three in zip(*paths, strict=True):
        assert at_six == pytest.approx(at_three, abs=1e-9)


def test_each_firefly_wanders_independently() -> None:
    """Holding firefly 0 still leaves every other firefly's path exactly as it was.

    Each draws from its own stream (``mascot_demo.firefly.<index>.wander``), so no firefly's
    draws shift another's.
    """
    flying = fly(scene_on(DEMO_DISPLAY_SIZE, fireflies=None))
    scene = scene_on(DEMO_DISPLAY_SIZE, fireflies=None)
    scene.firefly.body.behaviors.clear()
    one_still = fly(scene)

    assert [frame[1:] for frame in flying] == [frame[1:] for frame in one_still]
    assert {frame[0] for frame in one_still} == {one_still[0][0]}
    wanders = [each.body.behaviors[0] for each in scene.fireflies[1:]]
    assert all(isinstance(wander, WanderBehavior) for wander in wanders)
    assert len({
        wander.stream_name for wander in wanders if isinstance(wander, WanderBehavior)
    }) == (DEFAULT_FIREFLIES - 1)
    assert [wander_stream_name(index=index) for index in range(2)] == [
        'mascot_demo.firefly.0.wander',
        'mascot_demo.firefly.1.wander',
    ]


def test_the_home_areas_cut_the_clearing_into_a_grid() -> None:
    """6 fireflies: 2 rows of 3 equal cells; 1: the whole clearing; 0 is refused.

    The cells never overlap and lie inside the clearing, at any count.
    """
    left, top, right, bottom = CLEARING_NATIVE
    six = home_areas_native(count=6)
    width, height = (right - left) / 3, (bottom - top) / 2

    assert home_areas_native(count=1) == (tuple(float(edge) for edge in CLEARING_NATIVE),)
    assert six == tuple(
        (
            left + column * width,
            top + row * height,
            left + (column + 1) * width,
            top + (row + 1) * height,
        )
        for row in range(2)
        for column in range(3)
    )
    for count in (1, 2, 3, 5, 6, 10, 16, 40):
        areas = home_areas_native(count=count)
        assert len(areas) == count
        for area in areas:
            assert left <= area[0] < area[2] <= right
            assert top <= area[1] < area[3] <= bottom
        for first, second in itertools.combinations(areas, 2):
            assert (
                first[2] <= second[0]
                or second[2] <= first[0]
                or first[3] <= second[1]
                or second[3] <= first[1]
            )
    with pytest.raises(ValueError, match='at least one firefly'):
        home_areas_native(count=0)


def test_each_firefly_throbs_at_a_phase_of_its_own(mocker: MockerFixture) -> None:
    """Firefly 0's phase is 0; the six phases differ, so their levels are not all one level."""
    phases = [throb_phase_seconds(index=index) for index in range(DEFAULT_FIREFLIES)]
    scene = scene_on(DEMO_DISPLAY_SIZE, fireflies=None)
    mocker.patch('glitchygames.clock.frame_clock_seconds', return_value=THROB_CYCLE_SECONDS / 4)

    assert phases[0] == 0.0
    assert len(set(phases)) == DEFAULT_FIREFLIES
    assert all(0.0 <= phase < THROB_CYCLE_SECONDS for phase in phases)
    levels = throb_levels_now(fireflies=scene.fireflies)
    assert levels == tuple(throb_level(seconds=THROB_CYCLE_SECONDS / 4 + phase) for phase in phases)
    assert levels[0] == firefly.throb_level_now()
    assert len(set(levels)) > 1


def test_the_lights_follow_every_flying_body(mocker: MockerFixture) -> None:
    """Frame after frame, light i is at firefly i's body, the sprite centered on it.

    Six fireflies in flight: the scene's light set holds one light per firefly first, in index
    order, each at its body's position this frame, at its own throb level's intensity.
    """
    frame_clock = mocker.patch('glitchygames.clock.frame_clock_seconds', return_value=0.0)
    scene = scene_on(DEMO_DISPLAY_SIZE, fireflies=None)
    scene.set_lighting_mode(mode=ForestLighting.B)

    for frame_number in range(30):
        frame_clock.return_value = frame_number * FRAME_SECONDS
        frame_and_light(scene)
        lights = scene.lighting.lights
        assert lights is not None
        levels = throb_levels_now(fireflies=scene.fireflies)
        for index, each in enumerate(scene.fireflies):
            point = lights.points[index]
            assert (point.world_x, point.world_y) == (each.body.world_x, each.body.world_y)
            assert point.intensity == throb_intensity(level=levels[index])
            assert each.world_x + each.rect.width / 2 == each.body.world_x
            assert each.world_y + each.rect.height / 2 == each.body.world_y
            assert each.lighting is not None


def test_the_count_option_defaults_to_six_and_takes_another() -> None:
    """``--fireflies`` parses to 6 by default and a scene given nothing has 6; 3 gives 3.

    Each count's fireflies are indexed 0 up, each in the scene and in the middle layer's sort.
    """
    parser = argparse.ArgumentParser()
    mascot_demo.Game.args(parser)

    assert parser.parse_args([]).fireflies == DEFAULT_FIREFLIES
    assert parser.parse_args(['--fireflies', '3']).fireflies == 3
    for count, scene in (
        (DEFAULT_FIREFLIES, scene_on(DEMO_DISPLAY_SIZE, fireflies=None)),
        (3, scene_on(DEMO_DISPLAY_SIZE, fireflies=3)),
    ):
        assert [each.index for each in scene.fireflies] == list(range(count))
        assert scene.firefly is scene.fireflies[0]
        in_scene = [sprite for sprite in scene.all_sprites if isinstance(sprite, Firefly)]
        assert {id(sprite) for sprite in in_scene} == {id(each) for each in scene.fireflies}
        assert len(in_scene) == count
        lights = scene.scene_light_set(levels=throb_levels_now(fireflies=scene.fireflies))
        assert len(lights.points) == count + len(scene.lamps)
    help_text = ' '.join(parser.format_help().split())
    assert '--fireflies N' in help_text
    assert 'Gameplay' in help_text
    assert '(default: 6)' in help_text


@pytest.mark.parametrize('typed', ['0', '-2', 'many', '2.5'])
def test_a_count_under_one_or_not_whole_is_refused(
    typed: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """The parser refuses it with its usage error's status, naming what was typed."""
    parser = argparse.ArgumentParser()
    mascot_demo.Game.args(parser)

    with pytest.raises(SystemExit) as exit_information:
        parser.parse_args(['--fireflies', typed])

    assert exit_information.value.code == ExitCode.ARGUMENT_PARSER_ERROR
    assert f"a firefly count is a whole number, 1 or more, not '{typed}'" in capsys.readouterr().err


def test_the_count_option_clashes_with_no_tool_option() -> None:
    """No tool or tool option has the flag, and the game's parser builds with every tool flag."""
    parser = argparse.ArgumentParser()
    mascot_demo.Game.args(parser)

    add_game_flags(parser=parser)

    assert '--fireflies' not in tool_flags()
    assert '--fireflies' in parser.format_help()


def test_the_firefly_is_a_forest_piece_and_not_an_owl(scene: mascot_demo.Game) -> None:
    """It is the forest's ``firefly`` piece, on the middle layer, depth-sorted by its base."""
    hold_fireflies_still(scene)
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
    hold_fireflies_still(scene)
    fly = scene.firefly

    for level in range(THROB_LEVELS):
        light_set = scene.scene_light_set(levels=(level,))
        point = light_set.points[0]
        assert point == firefly_point_light(firefly=fly, level=level)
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


def test_each_set_of_levels_keeps_its_light_set(scene: mascot_demo.Game) -> None:
    """While nothing moves, a level's light set is built once and kept, so its key is reused.

    A body that moved builds the sets again, from the new position.
    """
    hold_fireflies_still(scene)
    fly = scene.firefly
    first = [scene.scene_light_set(levels=(level,)) for level in range(THROB_LEVELS)]
    again = [scene.scene_light_set(levels=(level,)) for level in reversed(range(THROB_LEVELS))]

    assert all(kept is built for kept, built in zip(first, reversed(again), strict=True))
    assert len({id(light_set) for light_set in first}) == THROB_LEVELS

    fly.body.world_x += scene.owl_scale
    moved = scene.scene_light_set(levels=(0,))

    assert moved is not first[0]
    assert moved.points[0].world_x == fly.body.world_x


def test_the_scene_is_lit_by_the_firefly_at_the_frame_clocks_level(
    scene: mascot_demo.Game, mocker: MockerFixture
) -> None:
    """Each frame's light set holds the firefly's light at the throb level of the frame clock.

    The firefly's light comes first, the lamps' lights after it, over the night ambient
    (``Game.scene_light_set``). In lighting mode B every animated sprite is lit
    (``LitPolicy.ALL_ANIMATED``) but the backdrop, never lit; with the firefly still, the set
    changes only when the level does.
    """
    hold_fireflies_still(scene)
    frame_clock = mocker.patch('glitchygames.clock.frame_clock_seconds', return_value=0.0)
    scene.set_lighting_mode(mode=ForestLighting.B)
    scene.dt_tick(FRAME_SECONDS)
    at_start = scene.lighting.lights

    assert at_start is scene.scene_light_set(levels=(0,))
    assert at_start.points[0] == firefly_point_light(firefly=scene.firefly, level=0)
    assert at_start.ambient.intensity == AMBIENT_INTENSITY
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
    assert brightest is scene.scene_light_set(levels=(THROB_LEVELS - 1,))
    assert brightest is not None
    assert brightest.points[0] == firefly_point_light(firefly=scene.firefly, level=THROB_LEVELS - 1)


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
    assert scene.lighting.lights is scene.scene_light_set(
        levels=throb_levels_now(fireflies=scene.fireflies)
    )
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
    hold_fireflies_still(scene)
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
        The lit-frame cache's entry count after each cycle (1 to 10), and every frame lit by its
        light key during the run: (the sprite's id, its animation, its frame index). A sprite lit
        from light pools (the floor light) keeps no lit frames, so it is left out.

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
            if isinstance(sprite, AnimatedSprite)
            and sprite.lighting is not None
            and sprite.lighting.pools is None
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
    hold_fireflies_still(scene)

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
    hold_fireflies_still(scene)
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
        with pytest.raises(ValueError, match=re.escape(str(level))):
            throb_intensity(level=level)


def test_the_cycle_is_a_smooth_pulse() -> None:
    """The level rises for half a cycle and falls for the other half, one step at a time."""
    levels = [throb_level(seconds=time) for time in cycle_seconds()]
    half = len(levels) // 2

    assert levels[:half] == sorted(levels[:half])
    assert levels[half:] == sorted(levels[half:], reverse=True)
    assert all(abs(after - before) <= 1 for before, after in itertools.pairwise(levels))
    assert math.isclose(THROB_CYCLE_SECONDS, firefly.THROB_CYCLE_SECONDS)


def test_the_flight_option_defaults_to_standing_and_takes_both_forms() -> None:
    """``--firefly-flight`` / ``--no-firefly-flight``, standing by default; its help says gameplay.

    A scene given nothing stands every firefly (no behavior on its body) and names it on the
    label; the flag clashes with no tool option.
    """
    parser = argparse.ArgumentParser()
    mascot_demo.Game.args(parser)

    assert parser.parse_args([]).firefly_flight is False
    assert parser.parse_args(['--firefly-flight']).firefly_flight is True
    assert parser.parse_args(['--no-firefly-flight']).firefly_flight is False
    help_text = ' '.join(parser.format_help().split())
    assert '--firefly-flight, --no-firefly-flight' in help_text
    assert 'the G key switches it while playing. Gameplay' in help_text
    add_game_flags(parser=parser)
    assert '--firefly-flight' not in tool_flags()
    scene = scene_on(DEMO_DISPLAY_SIZE, fireflies=None, flight=None)
    assert scene.firefly_flight is False
    assert all(each.body.behaviors == [] and not each.flying for each in scene.fireflies)
    assert scene.firefly_flight_label.text == STANDING_LABEL
    assert scene.firefly_flight_label in scene.all_sprites


@pytest.mark.parametrize(
    'size', [DEMO_DISPLAY_SIZE, SMALL_DISPLAY_SIZE], ids=['1728x972', '800x480']
)
def test_a_standing_firefly_stays_at_the_pre_flight_home(size: tuple[int, int]) -> None:
    """Standing, the one firefly is at the center of native pixel (136, 78), as before flight.

    1,000 ticks later its body is still there, the sprite centered on it with its top-left on
    the forest's grid of native pixels.
    """
    scene = scene_on(size, flight=False)
    body = scene.firefly.body
    scale = scene.owl_scale
    corner = forest.native_to_world(
        native_x=FIREFLY_HOME_NATIVE[0],
        native_y=FIREFLY_HOME_NATIVE[1],
        scale=scale,
        window_size=size,
    )
    home = (corner[0] + scale / 2, corner[1] + scale / 2)

    for _ in range(STILL_TICKS):
        scene.dt_tick(FRAME_SECONDS)

    assert FIREFLY_HOME_NATIVE == (136, 78)
    assert (body.world_x, body.world_y) == home
    assert body.behaviors == []
    assert scene.firefly.world_x + scene.firefly.rect.width / 2 == home[0]
    assert scene.firefly.world_y + scene.firefly.rect.height / 2 == home[1]
    origin_x, origin_y = forest.forest_origin(scale=scale, window_size=size)
    assert (scene.firefly.world_x - origin_x) % scale == 0
    assert (scene.firefly.world_y - origin_y) % scale == 0


@pytest.mark.draws_frames
def test_g_lets_the_fireflies_fly_and_stops_them_where_they_are() -> None:
    """G: every firefly flies and the label says so; G again: each stops where it is and holds.

    Stopped, a firefly has no behavior and no velocity, and the label says so. Each press acts;
    its release changes nothing.
    """
    with running_on(DEMO_DISPLAY_SIZE) as (game, scene):
        starts = [(each.body.world_x, each.body.world_y) for each in scene.fireflies]
        assert scene.firefly_flight is False

        game.key_down(pygame.K_g)
        assert scene.firefly_flight is True
        game.key_up(pygame.K_g)
        flown = fly_running(game, frames=20)

        assert scene.firefly_flight is True
        assert scene.firefly_flight_label.text == FLYING_LABEL
        assert all(each.flying for each in scene.fireflies)
        assert flown[-1] != starts

        game.key_down(pygame.K_g)
        assert scene.firefly_flight is False
        stopped_at = [(each.body.world_x, each.body.world_y) for each in scene.fireflies]
        game.key_up(pygame.K_g)
        assert scene.firefly_flight is False
        held = fly_running(game, frames=20)

        assert scene.firefly_flight is False
        assert scene.firefly_flight_label.text == STANDING_LABEL
        assert all(
            each.body.behaviors == [] and (each.body.velocity_x, each.body.velocity_y) == (0.0, 0.0)
            for each in scene.fireflies
        )
        assert held[-1] == stopped_at
        # A firefly told what it already does changes nothing
        scene.firefly.set_flying(flying=False)
        assert scene.firefly.body.behaviors == []


@pytest.mark.draws_frames
def test_g_cuts_the_floor_light_again_in_the_same_sprite() -> None:
    """One firefly: standing, the circle around it; flying, the clearing's reach; then again.

    The patch stays one sprite (one id, one layer); its rect follows where the firefly can be:
    larger while it flies, and the circle around where it stopped once it stands.
    """
    with running_on(DEMO_DISPLAY_SIZE, fireflies=1) as (game, scene):
        patch = scene.floor_light
        layer = scene.all_sprites.get_layer_of_sprite(patch)
        standing_size = patch.rect.size

        game.key_down(pygame.K_g)
        flying_size = patch.rect.size
        game.key_up(pygame.K_g)
        assert patch.rect.size == flying_size
        fly_running(game, frames=20)
        game.key_down(pygame.K_g)
        stopped_size = patch.rect.size
        game.key_up(pygame.K_g)
        assert patch.rect.size == stopped_size

        assert scene.floor_light is patch
        assert scene.all_sprites.get_layer_of_sprite(patch) == layer
        assert flying_size[0] > standing_size[0]
        assert flying_size[1] > standing_size[1]
        assert patch.rect.size[0] < flying_size[0]


def test_the_flight_label_keeps_one_size() -> None:
    """Both states' labels fit the one rect, which the recording compares, so it never changes."""
    scene = scene_on(DEMO_DISPLAY_SIZE)
    rect = scene.firefly_flight_label.rect.copy()

    for flying in (False, True, False):
        scene.set_firefly_flight(flying=flying)
        assert scene.firefly_flight_label.rect == rect
        assert scene.font.size(scene.firefly_flight_label.text)[0] <= rect.width


@pytest.fixture
def engine_run(mocker: MockerFixture) -> Generator[None]:
    """Let the test start real engines (see demo_runs.engine_run_environment).

    Yields:
        None, while the environment is in place.

    """
    yield from engine_run_environment(mocker)


def key_down_event(*, key: int, scancode: int, unicode: str = '') -> pygame.event.Event:
    """Return a key press as the engine's queue holds it.

    Returns:
        The event.

    """
    return pygame.event.Event(
        pygame.KEYDOWN, key=key, mod=0, unicode=unicode, scancode=scancode, window=None
    )


@pytest.mark.draws_frames
@pytest.mark.usefixtures('engine_run')
def test_a_recorded_flight_replays_the_same_path(mocker: MockerFixture, tmp_path: Path) -> None:
    """A real run that starts standing and presses G replays every frame without a divergence.

    The firefly's recorded rect moves after G (it flew), and the replay, under the recording's
    seed and frame times, draws it in the same place on every frame.
    """
    path = tmp_path / 'flight.jsonl.gz'
    script = ScriptedInput(
        events_by_frame={
            2: [key_down_event(key=pygame.K_g, scancode=pygame.KSCAN_G, unicode='g')],
            RECORDED_LAST_FRAME: [
                key_down_event(key=pygame.K_3, scancode=pygame.KSCAN_3, unicode='3')
            ],
        }
    )
    # The throb follows the frame clock: a fixed frame time, so every driver draws the same
    serve_fixed_frame_time(mocker=mocker)
    mocker.patch.object(DemoRunEngine, 'SCRIPT', script)
    mocker.patch.object(mascot_demo.game, 'GameEngine', DemoRunEngine)
    mocker.patch.object(
        sys,
        'argv',
        [
            mascot_demo.game.__name__,
            '--resolution',
            RECORDED_RESOLUTION,
            *DEMO_RUN_ARGUMENTS,
            '--fireflies',
            '1',
            '--record-trace',
            str(path),
        ],
    )
    mascot_demo.main()
    trace = read_trace_result(path=path).trace
    assert trace['options']['firefly_flight'] is False
    firefly_rects = [
        sprite['rect']
        for frame in trace['frames']
        for sprite in frame['sprites']
        if sprite['id'] == 'Firefly#0'
    ]
    assert len(set(map(tuple, firefly_rects))) > 1

    replay = replay_through_engine(mocker=mocker, scene_class=mascot_demo.Game, path=path)

    assert replay.result.divergence is None
    assert replay.result.frames_replayed == replay.result.frames_recorded
    assert replay.exit_status == ExitCode.SUCCESS
