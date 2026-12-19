"""Test the Mascot demo's floor light (mascot_demo.floor_light): the ground's pools of light.

The spec (the owner, 2026-11-24; with flight, 2026-11-25): the backdrop's floor within the
light's reach (100 native pixels) of where the fireflies fly, cut once from the backdrop the scene
draws (one source of truth), lit over an ambient of its own (white at 1.0: the art as stored, the
fireflies' light added), on a layer just above the backdrop and below the far trunks and the floor
pieces. Its edge does not show wherever a firefly flies: at the dimmest and the brightest level,
with a firefly at any corner of its flight area or its middle, its border is within 4 levels of
the backdrop beside it. Its center is visibly brighter at the brightest level. It is behind the
option ``--forest-floor-light {on,off}`` (default on) and the F key; off means not lit, not
absent: the patch stays in the scene, unlit, its pixels the backdrop's beneath it. Graphics only:
on and off, the same served frames give every sprite, the patch included, the same rect,
visibility and draw order (only pixels differ), so a recording made either way replays the
other way.
"""

from __future__ import annotations

import argparse
import contextlib
import math
import sys
from typing import TYPE_CHECKING, cast

import numpy as np
import pygame
import pytest

import mascot_demo
from glitchygames.checks import required
from glitchygames.exit_codes import ExitCode
from glitchygames.input.state import InputSnapshot, set_current_input
from glitchygames.lighting.lights import point_identity
from glitchygames.lighting.pipeline import LIT_FRAME_CACHE
from glitchygames.lighting.pools import LIGHT_POOL_CACHE, light_pool_reach, linear_light_color
from glitchygames.lighting.scene import LitPolicy
from glitchygames.randomness import reset_streams
from glitchygames.replay.tools.registry import add_game_flags, tool_flags
from glitchygames.tracing import StableSpriteIds, read_trace_result, sample_scene_frame
from glitchygames.world import position_world_sprites
from mascot_demo import floor_light
from mascot_demo.flight import FlightArea
from mascot_demo.floor_light import FloorLightPatch
from mascot_demo.forest import FLOOR_LIGHT_LAYER, ForestLayer, ForestPieceSprite
from mascot_demo.light_combine import LightCombine
from mascot_demo.lighting_modes import (
    FOREST_LIGHT_POOL_SETTINGS,
    ForestLighting,
    ForestLightPools,
)
from tests.demo_runs import (
    DEMO_RUN_ARGUMENTS,
    DemoRunEngine,
    ScriptedInput,
    engine_run_environment,
    serve_fixed_frame_time,
)
from tests.display_canvas import show_canvas_on_new_display
from tests.replay.replay_helpers import replay_through_engine, rewrite_recording
from tests.running_game_support import GameStart, running_game_from

if TYPE_CHECKING:
    from collections.abc import Generator
    from pathlib import Path

    from pytest_mock import MockerFixture

    from tests.running_game_support import RunningGame

DEMO_DISPLAY_SIZE = (1728, 972)
WINDOW_SIZES = [DEMO_DISPLAY_SIZE, (1366, 768), (800, 480)]
FRAME_SECONDS = 0.1
THROB_CYCLE_SECONDS = 1.6
THROB_LEVELS = 8
DIMMEST_LEVEL = 0
BRIGHTEST_LEVEL = THROB_LEVELS - 1
# The master seed every scene's streams are reset to
TEST_SEED = 20261125
# The spec's reach, in native pixels, and how far from the backdrop the edge may be
RADIUS_NATIVE = 100
# The reach with more than one firefly, whose lights add at the edge
MANY_RADIUS_NATIVE = 110
# The window between two scale steps (4x), whose grown backdrop leaves the reach an edge to show
# even with many fireflies
BETWEEN_STEPS_DISPLAY_SIZE = (1366, 768)
SEAM_TOLERANCE = 4
# The brightest level brightens the floor under the firefly by at least this much
CENTER_GAIN = 30
MAGENTA = (255, 0, 255)
# Frames run in the on-and-off comparison, walking and flying
COMPARED_FRAMES = 40
# The window a recorded run opens (3x)
RECORDED_RESOLUTION = '800x480'


def hold(*scancodes: int) -> None:
    """Make the frame's polled input hold exactly these keys."""
    set_current_input(
        snapshot=InputSnapshot(
            pressed_scancodes=frozenset(scancodes),
            modifiers=0,
            mouse_position=(0, 0),
            mouse_buttons=(False, False, False),
            mouse_focused=True,
        )
    )


def scene_on(
    size: tuple[int, int],
    *,
    floor_light_option: str | None = None,
    fireflies: int | None = 1,
    flight: bool | None = True,
    light_pools: str | None = None,
) -> mascot_demo.Game:
    """Return the demo's scene on a window, with the options given (None: left to its default).

    One firefly unless told otherwise, flying unless told otherwise, its streams seeded, so every
    scene a test makes flies the same paths.

    Returns:
        The scene.

    """
    # A display opened in a test body is black until the canvas is shown on it
    show_canvas_on_new_display(size=size)
    hold()
    reset_streams(seed=TEST_SEED)
    options: dict[str, object] = {}
    if floor_light_option is not None:
        options['forest_floor_light'] = floor_light_option
    if fireflies is not None:
        options['fireflies'] = fireflies
    if flight is not None:
        options['firefly_flight'] = flight
    if light_pools is not None:
        options['forest_light_pools'] = light_pools
    return mascot_demo.Game(options=options)


def hold_fireflies_still(scene: mascot_demo.Game) -> None:
    """Take every firefly's wander behavior away, so its body stays where it is put."""
    for each in scene.fireflies:
        each.body.behaviors.clear()


def reach_area(scene: mascot_demo.Game) -> FlightArea:
    """Return where the scene's fireflies can be, in world pixels.

    Flying, every home area together; standing, the points where they stand.

    Returns:
        The area.

    """
    if scene.firefly_flight:
        return FlightArea.bounding(areas=[each.flight_area for each in scene.fireflies])
    return FlightArea.bounding(
        areas=[
            FlightArea(
                left=each.body.world_x,
                top=each.body.world_y,
                right=each.body.world_x,
                bottom=each.body.world_y,
            )
            for each in scene.fireflies
        ]
    )


def reach_radius(scene: mascot_demo.Game) -> int:
    """Return the spec's reach for the scene's count: 100 for one firefly, 110 for more.

    Returns:
        The reach in native pixels.

    """
    return RADIUS_NATIVE if len(scene.fireflies) == 1 else MANY_RADIUS_NATIVE


@pytest.fixture
def scene() -> mascot_demo.Game:
    """Return the demo's scene on its default window, the floor light on by default.

    Returns:
        The scene.

    """
    return scene_on(DEMO_DISPLAY_SIZE)


def seconds_of_level(level: int) -> float:
    """Return a time in the middle of a throb level's band, on the cycle's rising half.

    Returns:
        The seconds.

    """
    pulse = (level + 0.5) / THROB_LEVELS
    return math.acos(1 - 2 * pulse) / (2 * math.pi) * THROB_CYCLE_SECONDS


def light_at_level(scene: mascot_demo.Game, mocker: MockerFixture, *, level: int) -> None:
    """Run a frame at a throb level: logic, update and the lighting step."""
    mocker.patch('glitchygames.clock.frame_clock_seconds', return_value=seconds_of_level(level))
    scene.dt_tick(FRAME_SECONDS)
    scene.update()
    scene.light_sprites()


@contextlib.contextmanager
def running_on(size: tuple[int, int]) -> Generator[tuple[RunningGame, mascot_demo.Game]]:
    """Run the demo on a window of that size: one firefly, flying, its streams seeded.

    The floor light is at its default (on). Everything is asked for as a player asks
    (``--resolution``, ``--fireflies 1``, ``--firefly-flight``). A frame takes no game time
    unless the test runs it with ``run_frame_taking``.

    Yields:
        The running game and the demo's scene.

    """
    width, height = size
    start = GameStart(
        random_seed=TEST_SEED,
        extra_arguments=(
            '--resolution',
            f'{width}x{height}',
            '--fireflies',
            '1',
            '--firefly-flight',
        ),
    )
    with running_game_from(scene_class=mascot_demo.Game, start=start) as (game, scene):
        # The window asked for, checked: a case named for one window must never run on another
        assert (scene.screen_width, scene.screen_height) == (width, height)
        yield game, scene


def run_frame_at_level(game: RunningGame, mocker: MockerFixture, *, level: int) -> None:
    """Run a frame of the running game at a throb level (its logic, update and lighting step)."""
    mocker.patch('glitchygames.clock.frame_clock_seconds', return_value=seconds_of_level(level))
    game.run_frame_taking(FRAME_SECONDS)


def render(scene: mascot_demo.Game) -> pygame.Surface:
    """Place the world sprites from the camera and render the whole scene.

    Returns:
        The screen.

    """
    assert scene.screen is not None
    position_world_sprites(
        sprites=scene.all_sprites, camera=scene.camera, screen_size=scene.screen.get_size()
    )
    scene.all_sprites.repaint_rect(scene.screen.get_rect())
    scene.render(scene.screen)
    return scene.screen


def native_rgb(surface: pygame.Surface, *, scale: int) -> np.ndarray:
    """Return a scaled surface's native pixels' red, green and blue, (width, height, 3).

    Returns:
        The array.

    """
    return pygame.surfarray.array3d(surface)[::scale, ::scale].astype(np.int64)


def the_backdrop(scene: mascot_demo.Game) -> ForestPieceSprite:
    """Return the scene's backdrop.

    Returns:
        The backdrop.

    """
    (backdrop,) = [
        piece for piece in scene.forest_pieces if piece.forest_piece.layer is ForestLayer.BACKDROP
    ]
    return backdrop


def open_floor_point(scene: mascot_demo.Game) -> tuple[int, int]:
    """Return a screen point near the firefly where only the backdrop and the patch draw.

    The first, going out from just below the firefly, whose backdrop pixel is not black (the
    light only scales a color, so black stays black).

    Returns:
        The point.

    Raises:
        AssertionError: If there is none within 12 native pixels.

    """
    backdrop = the_backdrop(scene)
    others = [
        sprite
        for sprite in scene.all_sprites
        if sprite is not backdrop and not isinstance(sprite, FloorLightPatch)
    ]
    scale = scene.owl_scale
    for step in range(3, 13):
        point = (
            round(scene.firefly.body.world_x),
            round(scene.firefly.body.world_y + step * scale),
        )
        pixel = backdrop.image.get_at((point[0] - backdrop.rect.x, point[1] - backdrop.rect.y))
        if sum(pixel[:3]) and not any(sprite.rect.collidepoint(point) for sprite in others):
            return point
    message = 'no open, colored floor pixel below the firefly'
    raise AssertionError(message)


def the_patch(scene: mascot_demo.Game) -> FloorLightPatch:
    """Return the scene's floor light, which must be on.

    Returns:
        The patch.

    """
    assert scene.floor_light is not None
    return scene.floor_light


def reach_masks(patch: FloorLightPatch, scene: mascot_demo.Game) -> tuple[np.ndarray, np.ndarray]:
    """Return the patch's pixels (not the key) and its border, in native pixels.

    Also checks the cut is exactly the backdrop's pixels within the reach of where the fireflies
    can be: a pixel is in the patch when its center is within the reach (100 native pixels for
    one firefly, 110 for more) of that area. The border
    is the reach's outermost ring (the last native pixel and a half inside it); the cut's sides
    where it reaches the backdrop's own edge are not border, as no backdrop lies beside them.

    Returns:
        The patch's pixels and the border, (width, height) booleans.

    """
    scale = patch.scale
    unlit = native_rgb(patch.unlit_frame_surface(), scale=scale)
    inside = np.any(unlit != np.array(MAGENTA), axis=2)
    area = reach_area(scene)
    radius = reach_radius(scene)
    left, right = (area.left - patch.world_x) / scale, (area.right - patch.world_x) / scale
    top, bottom = (area.top - patch.world_y) / scale, (area.bottom - patch.world_y) / scale
    columns, rows = np.meshgrid(
        np.arange(inside.shape[0]) + 0.5, np.arange(inside.shape[1]) + 0.5, indexing='ij'
    )
    outside_x = np.maximum(np.maximum(left - columns, 0.0), columns - right)
    outside_y = np.maximum(np.maximum(top - rows, 0.0), rows - bottom)
    distance = np.hypot(outside_x, outside_y)
    assert np.array_equal(inside, distance <= radius)
    return inside, inside & (distance > radius - 1.5)


@pytest.fixture(params=WINDOW_SIZES, ids=[f'{width}x{height}' for width, height in WINDOW_SIZES])
def scene_on_each_window(request: pytest.FixtureRequest) -> mascot_demo.Game:
    """Return the demo's scene on each window size.

    The display is set in a fixture, so the test display rule shows its canvas on the new
    display before the test body.

    Returns:
        The scene.

    """
    return scene_on(request.param)


def test_the_floor_light_is_cut_from_the_backdrop_the_scene_draws(
    scene_on_each_window: mascot_demo.Game,
) -> None:
    """Its pixels are the backdrop's at the same place, at every window size.

    Every pixel within 100 native pixels of the flight area, the rest of its rectangle the
    transparency key; the rectangle no larger than the area grown by the reach.
    """
    scene = scene_on_each_window
    patch = the_patch(scene)
    backdrop = the_backdrop(scene)
    scale = patch.scale
    offset_x = round((patch.world_x - backdrop.world_x) / scale)
    offset_y = round((patch.world_y - backdrop.world_y) / scale)
    patch_pixels = native_rgb(patch.unlit_frame_surface(), scale=scale)
    backdrop_pixels = native_rgb(backdrop.unlit_frame_surface(), scale=scale)
    width, height = patch_pixels.shape[:2]
    under = backdrop_pixels[offset_x : offset_x + width, offset_y : offset_y + height]
    inside, _ = reach_masks(patch, scene)
    area = reach_area(scene)

    assert (patch.world_x - backdrop.world_x) % scale == 0
    assert (patch.world_y - backdrop.world_y) % scale == 0
    assert np.array_equal(patch_pixels[inside], under[inside])
    assert (patch_pixels[~inside] == np.array(MAGENTA)).all()
    assert patch.scale == scene.owl_scale
    assert width <= (area.right - area.left) / scale + 2 * RADIUS_NATIVE + 1
    assert height <= (area.bottom - area.top) / scale + 2 * RADIUS_NATIVE + 1
    # Not the whole backdrop: some of it lies beyond the reach, so the patch has an edge
    assert not inside.all()


@pytest.mark.parametrize('combine', list(LightCombine))
@pytest.mark.parametrize('level', [DIMMEST_LEVEL, BRIGHTEST_LEVEL], ids=['dimmest', 'brightest'])
def test_the_floor_light_has_no_seam(
    scene_on_each_window: mascot_demo.Game,
    mocker: MockerFixture,
    level: int,
    combine: LightCombine,
) -> None:
    """Lit, its border is within 4 levels of the unlit backdrop beside it, wherever it flies.

    The firefly at each corner of its flight area and its middle, at both ends of the throb, at
    every window size (1728x972, 1366x768 with its mirrored margins, 800x480), and with the
    lamps' lights combined each way (``mascot_demo.lamps``: their pools fall inside the reach,
    so the brightest, ``patch-average``'s lamp, still fades out before its edge).
    """
    scene = scene_on_each_window
    scene.set_light_combine(combine=combine)
    hold_fireflies_still(scene)
    area = scene.firefly.flight_area
    body = scene.firefly.body
    patch = the_patch(scene)
    unlit = native_rgb(patch.unlit_frame_surface(), scale=patch.scale)
    _, border = reach_masks(patch, scene)
    # The edge inside the art: only where the reach falls short of the backdrop's bottom right
    assert border.sum() > 0

    for world_x, world_y in (
        (area.left, area.top),
        (area.right, area.top),
        (area.left, area.bottom),
        (area.right, area.bottom),
        ((area.left + area.right) / 2, (area.top + area.bottom) / 2),
    ):
        body.world_x, body.world_y = world_x, world_y
        light_at_level(scene, mocker, level=level)
        lit = native_rgb(patch.image, scale=patch.scale)

        assert patch.lighting is not None
        assert np.abs(lit - unlit)[border].max() <= SEAM_TOLERANCE, (world_x, world_y)


def test_the_floor_light_has_no_seam_with_six_fireflies_at_its_nearest_corners(
    mocker: MockerFixture,
) -> None:
    """Six fireflies, each at its area's corner nearest the patch's edge, at the brightest level.

    At 1366x768, where the grown backdrop leaves the reach an edge: it is nearest the clearing's
    right corners, so every firefly is put at its own area's top-right corner, then its
    bottom-right one. Their lights add, and the 110-pixel reach keeps the border within 4 levels
    (at 100 it showed by 7).
    """
    scene = scene_on(BETWEEN_STEPS_DISPLAY_SIZE, fireflies=None)
    hold_fireflies_still(scene)
    patch = the_patch(scene)
    unlit = native_rgb(patch.unlit_frame_surface(), scale=patch.scale)
    _, border = reach_masks(patch, scene)
    assert len(scene.fireflies) == 6
    assert border.sum() > 0

    for corner in ('top', 'bottom'):
        for each in scene.fireflies:
            each.body.world_x = each.flight_area.right
            each.body.world_y = getattr(each.flight_area, corner)
        light_at_level(scene, mocker, level=BRIGHTEST_LEVEL)
        lit = native_rgb(patch.image, scale=patch.scale)

        assert np.abs(lit - unlit)[border].max() <= SEAM_TOLERANCE, corner


def test_standing_the_floor_light_is_the_pre_flight_circle() -> None:
    """One standing firefly: the circle of 100 native pixels around it, as before flight.

    Its square is at most 201 native pixels a side, and the circle is whole where the backdrop
    reaches: it spans 200 native pixels across.
    """
    scene = scene_on(DEMO_DISPLAY_SIZE, flight=False)
    patch = the_patch(scene)
    inside, _ = reach_masks(patch, scene)
    width, height = inside.shape

    assert reach_area(scene).left == reach_area(scene).right == scene.firefly.body.world_x
    assert max(width, height) <= 2 * RADIUS_NATIVE + 1
    assert inside.sum(axis=0).max() >= 2 * RADIUS_NATIVE - 1


def test_the_floor_light_is_brighter_at_its_center_at_the_brightest_level(
    scene: mascot_demo.Game, mocker: MockerFixture
) -> None:
    """Under the firefly the floor gains at least 30 levels at the brightest level, less dim."""
    gains = {}
    for level in (DIMMEST_LEVEL, BRIGHTEST_LEVEL):
        light_at_level(scene, mocker, level=level)
        patch = the_patch(scene)
        lit = native_rgb(patch.image, scale=patch.scale)
        unlit = native_rgb(patch.unlit_frame_surface(), scale=patch.scale)
        gains[level] = int((lit - unlit).max())
        # The light only adds
        assert (lit >= unlit).all()

    assert gains[BRIGHTEST_LEVEL] >= CENTER_GAIN
    assert gains[DIMMEST_LEVEL] < gains[BRIGHTEST_LEVEL]


@pytest.mark.draws_frames
def test_on_the_floor_light_is_drawn_over_the_backdrop_below_what_stands_on_it(
    scene: mascot_demo.Game, mocker: MockerFixture
) -> None:
    """It is drawn above the backdrop and below the far trunks and floor pieces, lit.

    On screen, the floor beside the firefly is the patch's lit pixel, brighter than the backdrop's.
    """
    light_at_level(scene, mocker, level=BRIGHTEST_LEVEL)
    patch = the_patch(scene)
    layers = scene.all_sprites
    backdrop = the_backdrop(scene)
    standing = [
        piece
        for piece in scene.forest_pieces
        if piece.forest_piece.layer in {ForestLayer.FAR, ForestLayer.FLOOR, ForestLayer.MIDDLE}
    ]

    assert layers.get_layer_of_sprite(patch) == FLOOR_LIGHT_LAYER
    assert layers.get_layer_of_sprite(backdrop) < FLOOR_LIGHT_LAYER
    assert all(layers.get_layer_of_sprite(piece) > FLOOR_LIGHT_LAYER for piece in standing)
    screen = render(scene)
    point = open_floor_point(scene)
    patch_pixel = patch.image.get_at((point[0] - patch.rect.x, point[1] - patch.rect.y))
    backdrop_pixel = backdrop.image.get_at((point[0] - backdrop.rect.x, point[1] - backdrop.rect.y))
    assert screen.get_at(point)[:3] == patch_pixel[:3]
    assert sum(patch_pixel[:3]) > sum(backdrop_pixel[:3])


@pytest.mark.draws_frames
def test_off_the_floor_light_is_there_unlit_and_shows_the_backdrop(mocker: MockerFixture) -> None:
    """``--forest-floor-light off``: the patch is in the scene, unlit, showing the backdrop.

    Its drawn pixels are its stored ones, exactly the backdrop's beneath it, and the screen
    beside the firefly is the backdrop's pixel, even at the brightest level.
    """
    scene = scene_on(DEMO_DISPLAY_SIZE, floor_light_option='off')
    light_at_level(scene, mocker, level=BRIGHTEST_LEVEL)
    backdrop = the_backdrop(scene)
    patch = the_patch(scene)
    scale = patch.scale

    assert patch in scene.all_sprites
    assert scene.all_sprites.get_layer_of_sprite(patch) == FLOOR_LIGHT_LAYER
    assert patch.lighting is None
    assert not scene.lighting.is_lit(sprite=patch)
    drawn = native_rgb(patch.image, scale=scale)
    offset_x = round((patch.world_x - backdrop.world_x) / scale)
    offset_y = round((patch.world_y - backdrop.world_y) / scale)
    width, height = drawn.shape[:2]
    beneath = native_rgb(backdrop.image, scale=scale)[
        offset_x : offset_x + width, offset_y : offset_y + height
    ]
    inside, _ = reach_masks(patch, scene)
    assert np.array_equal(drawn[inside], beneath[inside])
    screen = render(scene)
    point = open_floor_point(scene)
    backdrop_pixel = backdrop.image.get_at((point[0] - backdrop.rect.x, point[1] - backdrop.rect.y))
    assert screen.get_at(point)[:3] == backdrop_pixel[:3]


@pytest.mark.draws_frames
def test_the_f_key_turns_the_floor_light_off_and_on(mocker: MockerFixture) -> None:
    """F leaves the patch in place but unlit (its stored pixels), F again lights it again.

    Each press acts; its release changes nothing.
    """
    with running_on(DEMO_DISPLAY_SIZE) as (game, scene):
        patch = the_patch(scene)
        run_frame_at_level(game, mocker, level=BRIGHTEST_LEVEL)
        assert patch.lighting is not None

        game.key_down(pygame.K_f)
        run_frame_at_level(game, mocker, level=BRIGHTEST_LEVEL)

        assert scene.floor_light_on is False
        assert scene.floor_light is patch
        assert patch in scene.all_sprites
        assert patch.lighting is None
        assert not scene.lighting.is_lit(sprite=patch)
        game.key_up(pygame.K_f)
        assert scene.floor_light_on is False
        assert patch.lighting is None

        game.key_down(pygame.K_f)
        run_frame_at_level(game, mocker, level=BRIGHTEST_LEVEL)

        assert scene.floor_light_on is True
        assert scene.floor_light is patch
        assert scene.all_sprites.get_layer_of_sprite(patch) == FLOOR_LIGHT_LAYER
        assert scene.lighting.is_lit(sprite=patch)
        assert patch.lighting is not None
        game.key_up(pygame.K_f)
        assert scene.floor_light_on is True
        assert patch.lighting is not None


def test_the_floor_light_is_lit_under_either_policy(scene: mascot_demo.Game) -> None:
    """Included in the lighting, so the opt-in policy (mode A) lights it too; no lights, none."""
    patch = the_patch(scene)

    scene.set_lighting_mode(mode=ForestLighting.A)
    assert scene.lighting.policy is LitPolicy.OPT_IN
    assert scene.lighting.is_lit(sprite=patch)
    scene.set_lighting_mode(mode=ForestLighting.B)
    assert scene.lighting.policy is LitPolicy.ALL_ANIMATED
    assert scene.lighting.is_lit(sprite=patch)
    scene.set_lighting_mode(mode=ForestLighting.OFF)
    assert not scene.lighting.is_lit(sprite=patch)


def test_the_option_takes_on_or_off_defaults_to_on_and_says_graphics_only() -> None:
    """``--forest-floor-light`` is on or off, on by default; its help says it never changes play."""
    parser = argparse.ArgumentParser()
    mascot_demo.Game.args(parser)

    assert parser.parse_args([]).forest_floor_light == 'on'
    assert parser.parse_args(['--forest-floor-light', 'off']).forest_floor_light == 'off'
    with pytest.raises(SystemExit):
        parser.parse_args(['--forest-floor-light', 'dim'])
    help_text = ' '.join(parser.format_help().split())
    assert '--forest-floor-light {on,off}' in help_text
    assert 'Graphics only: turning it off changes how the floor looks and the cost' in help_text
    assert 'never the game' in help_text


@pytest.mark.draws_frames
def test_the_floor_light_changes_only_pixels(mocker: MockerFixture) -> None:
    """The same served frames, on and off: every sprite's record is the same; pixels differ.

    The recording's frame sample (rect, visibility, draw order) of every sprite, the patch
    included, is identical frame for frame, walking, flying and through the throb, with the six
    fireflies flying (their streams reset to one seed for each scene); only the screens differ.
    """
    frame_clock = mocker.patch('glitchygames.clock.frame_clock_seconds', return_value=0.0)
    records = {}
    screens = {}
    for option in ('on', 'off'):
        scene = scene_on(DEMO_DISPLAY_SIZE, floor_light_option=option, fireflies=None)
        ids = StableSpriteIds()
        frames = []
        for frame_number in range(COMPARED_FRAMES):
            frame_clock.return_value = frame_number * FRAME_SECONDS
            hold(pygame.KSCAN_LEFT, *([pygame.KSCAN_SPACE] if frame_number % 2 else []))
            scene.dt_tick(FRAME_SECONDS)
            scene.update()
            scene.light_sprites()
            assert scene.screen is not None
            position_world_sprites(
                sprites=scene.all_sprites, camera=scene.camera, screen_size=scene.screen.get_size()
            )
            frames.append(
                sample_scene_frame(frame_number=frame_number, scene=scene, sprite_ids=ids)
            )
        records[option] = frames
        screens[option] = pygame.surfarray.array3d(render(scene)).copy()

    assert records['on'] == records['off']
    assert any(
        sprite['id'] == 'FloorLightPatch#0' and sprite['visible']
        for sprite in records['off'][0]['sprites']
    )
    assert not np.array_equal(screens['on'], screens['off'])


def test_a_floor_light_cut_keeps_the_reach_and_keys_the_rest() -> None:
    """A cut of a small art: the pixels within the reach of a rectangle, the rest keyed.

    A rectangle of no size cuts a circle; a wider one, its rounded rectangle, clipped to the art.
    """
    text = 'header\npixels = """\nabcde\nfghij\nklmno\npqrst\n"""\nfooter'

    circle, left, top = floor_light.floor_light_text(
        text=text, area=(1.5, 1.5, 1.5, 1.5), radius=1.2
    )
    rounded, rounded_left, rounded_top = floor_light.floor_light_text(
        text=text, area=(1.5, 1.5, 3.5, 1.5), radius=1.2
    )

    assert (left, top) == (0, 0)
    assert circle == 'header\npixels = """\n█b█\nfgh\n█l█\n"""\nfooter'
    assert (rounded_left, rounded_top) == (0, 0)
    assert rounded == 'header\npixels = """\n█bcd█\nfghij\n█lmn█\n"""\nfooter'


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


def record_a_run(*, mocker: MockerFixture, path: Path, option: str) -> None:
    """Record a short real engine run with the floor light on or off.

    An emote, the floor light's own key twice (off, then on again, or the other way) and Tab,
    then the quit: the floor light's lit state changes mid-run, its sprite does not.
    """
    script = ScriptedInput(
        events_by_frame={
            0: [key_down_event(key=pygame.K_3, scancode=pygame.KSCAN_3, unicode='3')],
            2: [key_down_event(key=pygame.K_f, scancode=pygame.KSCAN_F, unicode='f')],
            4: [key_down_event(key=pygame.K_TAB, scancode=pygame.KSCAN_TAB, unicode='\t')],
            6: [key_down_event(key=pygame.K_f, scancode=pygame.KSCAN_F, unicode='f')],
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
            '--forest-floor-light',
            option,
            '--record-trace',
            str(path),
        ],
    )
    mascot_demo.main()


@pytest.mark.draws_frames
@pytest.mark.usefixtures('engine_run')
@pytest.mark.parametrize(
    ('recorded', 'replayed'), [('on', 'off'), ('off', 'on')], ids=['on-to-off', 'off-to-on']
)
def test_a_recording_made_either_way_replays_the_other_way(
    mocker: MockerFixture, tmp_path: Path, recorded: str, replayed: str
) -> None:
    """A run recorded with the floor light on replays with it off without a divergence, and back.

    The replay applies the recording's options, so the recording's own option is changed to the
    other value before it is replayed: the same inputs then run with the floor light the other
    way, and every recorded frame (each sprite's rect, visibility and draw order) still matches.
    """
    path = tmp_path / f'floor-light-{recorded}.jsonl.gz'
    record_a_run(mocker=mocker, path=path, option=recorded)
    assert read_trace_result(path=path).trace['options']['forest_floor_light'] == recorded

    def replay_the_other_way(trace: dict) -> None:
        trace['options']['forest_floor_light'] = replayed

    rewrite_recording(recording_path=path, change=replay_the_other_way)
    replay = replay_through_engine(mocker=mocker, scene_class=mascot_demo.Game, path=path)

    assert replay.result.divergence is None
    assert replay.result.frames_replayed == replay.result.frames_recorded
    assert replay.result.frames_replayed > 0
    assert replay.exit_status == ExitCode.SUCCESS


# Beyond this many native pixels from a lamp's light, its own pool adds nothing to the floor (the
# brightest lamp light here, per-patch, reaches about 30)
LAMP_POOL_CLEARANCE_NATIVE = 40
# The most a pool's border may add: it fades to nothing there, where a pool cut off hard at its
# reach would add the cutoff's light, about 2 levels on this floor
POOL_BORDER_TOLERANCE = 1


def test_the_light_pools_option_is_floor_or_off_defaults_to_floor_and_says_graphics_only() -> None:
    """``--forest-light-pools {floor,off}``, floor by default, graphics only, no tool's flag."""
    parser = argparse.ArgumentParser()
    mascot_demo.Game.args(parser)

    assert parser.parse_args([]).forest_light_pools == 'floor'
    assert parser.parse_args(['--forest-light-pools', 'off']).forest_light_pools == 'off'
    with pytest.raises(SystemExit):
        parser.parse_args(['--forest-light-pools', 'all'])
    help_text = ' '.join(parser.format_help().split())
    assert '--forest-light-pools {floor,off}' in help_text
    assert (
        'Graphics only: it changes how the forest looks and the cost, never the game' in help_text
    )
    assert '--forest-light-pools' not in tool_flags()
    add_game_flags(parser=parser)


@pytest.mark.parametrize(
    ('option', 'pooled'),
    [(None, True), ('floor', True), ('off', False)],
    ids=['default', 'floor', 'off'],
)
def test_floor_pools_only_the_floor_light_through_modes_and_tab(
    option: str | None, *, pooled: bool
) -> None:
    """Floor (the default) lights the floor light from pools and nothing else; off, nothing.

    The choice holds through the lighting modes and Tab, whose new owl is lit by its key.
    """
    scene = scene_on(DEMO_DISPLAY_SIZE, light_pools=option)

    def pooled_sprites() -> list[object]:
        return [
            sprite
            for sprite in scene.all_sprites
            if scene.lighting.pools_for(sprite=sprite) is not None
        ]

    expected = [scene.floor_light] if pooled else []
    assert scene.light_pools is (ForestLightPools.FLOOR if pooled else ForestLightPools.OFF)
    assert pooled_sprites() == expected
    for mode in (ForestLighting.OFF, ForestLighting.A, ForestLighting.B):
        scene.set_lighting_mode(mode=mode)
        assert pooled_sprites() == expected
    scene.switch_owl(step=1)
    assert pooled_sprites() == expected
    if pooled:
        assert scene.lighting.pools_for(sprite=scene.floor_light) is FOREST_LIGHT_POOL_SETTINGS


def test_a_flying_firefly_never_misses_the_pool_cache_once_each_level_is_pooled(
    mocker: MockerFixture,
) -> None:
    """After a throb cycle has met every level, a second cycle of flight only hits.

    The floor light is relit as the firefly moves (each relight a hit per light), and it never
    puts a lit frame in the lit-frame cache: the root cause of the flying jitter (a miss there of
    about 17 ms at 1920x1080 for each relight) is gone.
    """
    frame_clock = mocker.patch('glitchygames.clock.frame_clock_seconds', return_value=0.0)
    scene = scene_on(DEMO_DISPLAY_SIZE)
    patch = the_patch(scene)
    frame_seconds = 1 / 60
    frames_per_cycle = round(THROB_CYCLE_SECONDS / frame_seconds)
    now = 0.0

    def fly(frames: int) -> tuple[int, int, int]:
        nonlocal now
        hits = misses = relights = 0
        for _ in range(frames):
            now += frame_seconds
            frame_clock.return_value = now
            image = patch.image
            scene.dt_tick(frame_seconds)
            scene.update()
            scene.light_sprites()
            report = scene.lighting.last_step_report
            assert report is not None
            hits += report.light_pool_cache.hits
            misses += report.light_pool_cache.misses
            relights += patch.image is not image
        return hits, misses, relights

    _, first_misses, _ = fly(frames_per_cycle)
    hits, misses, relights = fly(frames_per_cycle)

    # One pool per throb level for the firefly, and the lamps' own
    assert first_misses >= THROB_LEVELS
    assert misses == 0
    assert relights > THROB_LEVELS
    assert hits >= relights
    assert patch.lighting is not None
    assert patch.lighting.pools is FOREST_LIGHT_POOL_SETTINGS
    # No lit frame of the patch's size was ever put in the lit-frame cache (each key begins with
    # the lights' key, which begins with the frame's size)
    frame = required(patch.get_current_frame(), what="the patch's frame")
    patch_size = ('size', *frame.read_only_image.get_size())
    assert len(LIT_FRAME_CACHE) > 0
    lights_keys = [cast('tuple[object, ...]', key[0]) for key in LIT_FRAME_CACHE._values]
    assert all(lights_key[0] != patch_size for lights_key in lights_keys)


def firefly_pool_reach(scene: mascot_demo.Game) -> float:
    """Return the first firefly's pool reach now, in native pixels, by the engine's rule.

    Where its light on a pixel facing the viewer falls to the cutoff
    (``glitchygames.lighting.pools.light_pool_reach``), from its light's bands.

    Returns:
        The reach.

    """
    patch = the_patch(scene)
    assert patch.lighting is not None
    frame = required(patch.get_current_frame(), what="the patch's frame")
    lights = patch.lighting.lights_for(sprite_size=frame.read_only_image.get_size(), flipped=False)
    light = lights.points[0]
    identity = point_identity(light=light, steps=lights.steps)
    return light_pool_reach(
        height=identity.height,
        minimum_distance=light.minimum_distance,
        peak=float(linear_light_color(color=identity.color, intensity=identity.intensity).max()),
        cutoff_irradiance=FOREST_LIGHT_POOL_SETTINGS.cutoff_irradiance,
    )


def clear_of_the_lamps(scene: mascot_demo.Game, *, inside: np.ndarray) -> np.ndarray:
    """Return the patch's pixels farther than the lamps' own pools reach from every lamp light.

    Returns:
        The pixels, (width, height) booleans.

    """
    patch = the_patch(scene)
    assert scene.lighting.lights is not None
    columns, rows = native_centers(inside)
    clear = inside.copy()
    for lamp_light in scene.lighting.lights.points[1:]:
        clear &= (
            np.hypot(
                columns - (lamp_light.world_x - patch.world_x) / patch.scale,
                rows - (lamp_light.world_y - patch.world_y) / patch.scale,
            )
            > LAMP_POOL_CLEARANCE_NATIVE
        )
    return clear


def native_centers(pixels: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Return each native pixel's center, column and row, for a (width, height) array.

    Returns:
        The columns and the rows.

    """
    return np.meshgrid(
        np.arange(pixels.shape[0]) + 0.5, np.arange(pixels.shape[1]) + 0.5, indexing='ij'
    )


@pytest.mark.parametrize('level', [DIMMEST_LEVEL, BRIGHTEST_LEVEL], ids=['dimmest', 'brightest'])
def test_a_firefly_pool_ends_without_a_seam_anywhere_it_flies(
    mocker: MockerFixture, level: int
) -> None:
    """Across its flight area, the pool's border gains at most a level and beyond it, nothing.

    The firefly at each corner of its flight area and its middle, flying (the patch is the whole
    backdrop but its far corner), at both ends of the throb. Its pool ends at its reach (165
    native pixels at the brightest), fading over the outer third, so the floor in the pool's
    outermost native pixel and a half gains at most a level, and none beyond: a pool
    moving with the firefly shows no ring. The lamps' own small pools are left out.
    """
    scene = scene_on(BETWEEN_STEPS_DISPLAY_SIZE)
    hold_fireflies_still(scene)
    patch = the_patch(scene)
    unlit = native_rgb(patch.unlit_frame_surface(), scale=patch.scale)
    inside, _ = reach_masks(patch, scene)
    columns, rows = native_centers(inside)
    light_at_level(scene, mocker, level=level)
    clear = clear_of_the_lamps(scene, inside=inside)
    area = scene.firefly.flight_area
    beyond_seen = False

    for world_x, world_y in (
        (area.left, area.top),
        (area.right, area.top),
        (area.left, area.bottom),
        (area.right, area.bottom),
        ((area.left + area.right) / 2, (area.top + area.bottom) / 2),
    ):
        scene.firefly.body.world_x, scene.firefly.body.world_y = world_x, world_y
        light_at_level(scene, mocker, level=level)
        reach = firefly_pool_reach(scene)
        gain = (native_rgb(patch.image, scale=patch.scale) - unlit).max(axis=2)
        distance = np.hypot(
            columns - (world_x - patch.world_x) / patch.scale,
            rows - (world_y - patch.world_y) / patch.scale,
        )
        border = clear & (distance > reach - 1.5) & (distance < reach)
        beyond = clear & (distance >= reach + 1)
        beyond_seen |= bool(beyond.any())

        assert border.any()
        assert gain[border].max() <= POOL_BORDER_TOLERANCE, (world_x, world_y)
        assert (gain[beyond] == 0).all(), (world_x, world_y)
    assert beyond_seen
    assert (level == BRIGHTEST_LEVEL) == (164 < reach < 166)


@pytest.mark.draws_frames
def test_light_pools_change_only_pixels(mocker: MockerFixture) -> None:
    """The same served frames with the floor light pooled and keyed: every record is the same.

    The recording's frame sample (rect, visibility, draw order) of every sprite is identical
    frame for frame, walking, flying and through the throb, with the six fireflies flying (their
    streams reset to one seed for each scene); only the screens differ.
    """
    frame_clock = mocker.patch('glitchygames.clock.frame_clock_seconds', return_value=0.0)
    records = {}
    screens = {}
    for option in ('floor', 'off'):
        scene = scene_on(DEMO_DISPLAY_SIZE, fireflies=None, light_pools=option)
        ids = StableSpriteIds()
        frames = []
        for frame_number in range(COMPARED_FRAMES):
            frame_clock.return_value = frame_number * FRAME_SECONDS
            hold(pygame.KSCAN_LEFT, *([pygame.KSCAN_SPACE] if frame_number % 2 else []))
            scene.dt_tick(FRAME_SECONDS)
            scene.update()
            scene.light_sprites()
            assert scene.screen is not None
            position_world_sprites(
                sprites=scene.all_sprites, camera=scene.camera, screen_size=scene.screen.get_size()
            )
            frames.append(
                sample_scene_frame(frame_number=frame_number, scene=scene, sprite_ids=ids)
            )
        records[option] = frames
        screens[option] = pygame.surfarray.array3d(render(scene)).copy()

    assert records['floor'] == records['off']
    assert not np.array_equal(screens['floor'], screens['off'])
    assert len(LIGHT_POOL_CACHE) > 0
