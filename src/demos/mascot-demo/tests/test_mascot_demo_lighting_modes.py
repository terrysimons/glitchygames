"""Test the Mascot demo's lighting modes (mascot_demo.lighting_modes): Off, A and B on the L key.

The spec (the design's 5.3 and the plan's Task 5, plans/2026-11-24-engine-lighting-3-owl-forest*):

- **Off:** no lights at all; every sprite draws as stored, and every unlit forest piece carries
  the night tint (``NIGHT_TINT``, one dark blue ``Tint``).
- **A** (``LitPolicy.OPT_IN``): the owl, the firefly and the near pieces lit; the far trunks
  unlit, night-tinted.
- **B** (``LitPolicy.ALL_ANIMATED``): every piece lit, no tint.
- The backdrop is never lit and never tinted, nor is the floor light cut from it; the owl and the
  firefly never take the tint. The floor light is lit in A and B when its own setting is on, and
  never in Off; switching modes never changes its setting.
- L cycles Off, A, B, Off. ``--forest-lighting {off,a,b}`` (default ``a``) chooses the starting
  mode, and clashes with no tool option.
- A label in a corner names the mode, in the bundled font, sized like the demo's other text, and
  never over the help lines.
- Presentation (lighting master plan 5.8b): the modes change pixels only. The same served frames
  give every sprite the same record (rect, visibility, id, draw order) in every mode, and a
  recording made in one mode replays in another without a divergence.
- Review Focus 2: L pressed repeatedly mid-throb, then Tab, leaves nothing stale: every sprite's
  image equals what its mode draws from scratch.
"""

from __future__ import annotations

import argparse
import contextlib
import math
import sys
from typing import TYPE_CHECKING

import numpy as np
import pygame
import pytest

import mascot_demo
from glitchygames.display_mode import set_display_mode
from glitchygames.exit_codes import ExitCode
from glitchygames.fonts.font_manager import FontManager, bundled_font
from glitchygames.input.state import InputSnapshot, set_current_input
from glitchygames.lighting.scene import LitPolicy
from glitchygames.randomness import reset_streams
from glitchygames.replay.tools.registry import add_game_flags, tool_flags
from glitchygames.sprites import AnimatedSprite
from glitchygames.sprites.tint import Tint, tinted
from glitchygames.tracing import StableSpriteIds, read_trace_result, sample_scene_frame
from glitchygames.world import position_world_sprites
from mascot_demo.firefly import throb_levels_now
from mascot_demo.forest import ForestLayer, ForestPieceSprite
from mascot_demo.lighting_modes import (
    NIGHT_TINT,
    ForestLighting,
    apply_mode,
    mode_label,
)
from tests.demo_runs import (
    DEMO_RUN_ARGUMENTS,
    DemoRunEngine,
    ScriptedInput,
    engine_run_environment,
    serve_fixed_frame_time,
)
from tests.replay.replay_helpers import replay_through_engine, rewrite_recording
from tests.running_game_support import GameStart, key_event, running_game_from

if TYPE_CHECKING:
    from collections.abc import Generator
    from pathlib import Path

    from pytest_mock import MockerFixture

    from tests.running_game_support import RunningGame

DEMO_DISPLAY_SIZE = (1728, 972)
SMALL_DISPLAY_SIZE = (800, 480)
FRAME_SECONDS = 0.1
THROB_CYCLE_SECONDS = 1.6
THROB_LEVELS = 8
BRIGHTEST_LEVEL = THROB_LEVELS - 1
MODES = ('off', 'a', 'b')
# The labels, as the spec words them
LABELS = {
    'off': 'lighting: off',
    'a': 'lighting: A, near pieces lit',
    'b': 'lighting: B, the whole forest lit',
}
# Frames run in the modes' comparison, walking and flying
COMPARED_FRAMES = 40
# The window a recorded run opens (3x)
RECORDED_RESOLUTION = '800x480'
# The master seed every scene's streams are reset to
TEST_SEED = 20261125
# Native pixels between the firefly's body and the center of the piece it is put beside
BESIDE_NATIVE = 6
# Times L is pressed in the stale-state test, one press per frame across a throb
REPEATED_PRESSES = 7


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


@pytest.fixture
def display_size() -> tuple[int, int]:
    """Return the window size a test runs on (a test parametrizes it to change it).

    Returns:
        The size.

    """
    return DEMO_DISPLAY_SIZE


@pytest.fixture(autouse=True)
def display(display_size: tuple[int, int]) -> None:
    """Open the test's window before the test body.

    Set in a fixture, so the test display rule shows its canvas on the new display first
    (tests/display_canvas.py).
    """
    set_display_mode(size=display_size)


def scene_on(
    *, mode: str | None = None, floor_light_option: str | None = None, fireflies: int | None = 1
) -> mascot_demo.Game:
    """Return the demo's scene on the test's window, with the options given (None: the default).

    Returns:
        The scene.

    """
    hold()
    # Seeded, so every scene a test makes flies its fireflies along the same paths
    reset_streams(seed=TEST_SEED)
    options: dict[str, object] = {}
    if mode is not None:
        options['forest_lighting'] = mode
    if floor_light_option is not None:
        options['forest_floor_light'] = floor_light_option
    # Flying, so the presentation knobs are compared with the fireflies in flight
    options['firefly_flight'] = True
    if fireflies is not None:
        options['fireflies'] = fireflies
    return mascot_demo.Game(options=options)


@contextlib.contextmanager
def running_on(
    *,
    mode: str | None = None,
    floor_light_option: str | None = None,
    size: tuple[int, int] = DEMO_DISPLAY_SIZE,
) -> Generator[tuple[RunningGame, mascot_demo.Game]]:
    """Run the demo on a window with the options given (None: the default), as ``scene_on``.

    One firefly, flying, its streams seeded; everything asked for as a player asks
    (``--resolution``, ``--fireflies``, ``--firefly-flight``, ``--forest-lighting``,
    ``--forest-floor-light``). A frame takes no game time unless the test runs it with
    ``run_frame_taking``.

    Yields:
        The running game and the demo's scene.

    """
    width, height = size
    arguments = ['--resolution', f'{width}x{height}', '--fireflies', '1', '--firefly-flight']
    if mode is not None:
        arguments.extend(['--forest-lighting', mode])
    if floor_light_option is not None:
        arguments.extend(['--forest-floor-light', floor_light_option])
    start = GameStart(random_seed=TEST_SEED, extra_arguments=tuple(arguments))
    with running_game_from(scene_class=mascot_demo.Game, start=start) as (game, scene):
        # The window asked for, checked: a case named for one window must never run on another
        assert (scene.screen_width, scene.screen_height) == (width, height)
        yield game, scene


def tap(key: int) -> tuple[pygame.event.Event, pygame.event.Event]:
    """Return a key's press and release, to post in one frame.

    Returns:
        The KEYDOWN and the KEYUP.

    """
    return (
        key_event(event_type=pygame.KEYDOWN, key=key),
        key_event(event_type=pygame.KEYUP, key=key),
    )


def seconds_of_level(level: int) -> float:
    """Return a time in the middle of a throb level's band, on the cycle's rising half.

    Returns:
        The seconds.

    """
    pulse = (level + 0.5) / THROB_LEVELS
    return math.acos(1 - 2 * pulse) / (2 * math.pi) * THROB_CYCLE_SECONDS


def frame(scene: mascot_demo.Game) -> None:
    """Run a frame: logic, update and the lighting step (the frame clock as patched)."""
    scene.dt_tick(FRAME_SECONDS)
    scene.update()
    scene.light_sprites()


def frame_at_level(scene: mascot_demo.Game, mocker: MockerFixture, *, level: int) -> None:
    """Run a frame at a throb level."""
    mocker.patch('glitchygames.clock.frame_clock_seconds', return_value=seconds_of_level(level))
    frame(scene)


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


def rgb(surface: pygame.Surface) -> np.ndarray:
    """Return a surface's red, green and blue, (width, height, 3).

    Returns:
        The array.

    """
    return pygame.surfarray.array3d(surface).astype(np.int64)


def pieces_named(scene: mascot_demo.Game, name: str) -> list[ForestPieceSprite]:
    """Return the scene's forest pieces of one name, in the layout's order.

    Returns:
        The pieces.

    """
    return [piece for piece in scene.forest_pieces if piece.forest_piece.name == name]


def tinted_pieces(scene: mascot_demo.Game) -> list[ForestPieceSprite]:
    """Return the pieces the spec tints when unlit: every piece but the backdrop.

    The firefly and the floor light are not in ``forest_pieces``.

    Returns:
        The pieces.

    """
    return [
        piece
        for piece in scene.forest_pieces
        if piece.forest_piece.layer is not ForestLayer.BACKDROP
    ]


def never_tinted(scene: mascot_demo.Game) -> list[AnimatedSprite]:
    """Return the animated sprites that never take the tint: owl, firefly, backdrop, floor light.

    Returns:
        The sprites.

    """
    (backdrop,) = pieces_named(scene, 'backdrop')
    return [scene.active_owl, scene.firefly, backdrop, scene.floor_light]


def lit_to_unlit_by_half(piece: AnimatedSprite) -> tuple[float, float]:
    """Return how bright the piece's left and right halves are drawn, against its stored pixels.

    Over its opaque pixels: the sum of the drawn red, green and blue over the stored sum.

    Returns:
        The left half's ratio and the right half's.

    """
    drawn = rgb(piece.image).sum(axis=2)
    stored = rgb(piece.unlit_frame_surface()).sum(axis=2)
    opaque = pygame.surfarray.array_alpha(piece.unlit_frame_surface()) > 0
    half = drawn.shape[0] // 2
    ratios = []
    for columns in (slice(0, half), slice(half, None)):
        mask = opaque[columns] & (stored[columns] > 0)
        ratios.append(drawn[columns][mask].sum() / stored[columns][mask].sum())
    return ratios[0], ratios[1]


def lit_to_unlit(piece: AnimatedSprite) -> float:
    """Return how bright the whole piece is drawn against its stored pixels.

    Returns:
        The drawn sum over the stored sum, over its opaque, non-black pixels.

    """
    drawn = rgb(piece.image).sum(axis=2)
    stored = rgb(piece.unlit_frame_surface()).sum(axis=2)
    mask = (pygame.surfarray.array_alpha(piece.unlit_frame_surface()) > 0) & (stored > 0)
    return float(drawn[mask].sum() / stored[mask].sum())


def put_firefly_beside(scene: mascot_demo.Game, piece: ForestPieceSprite) -> None:
    """Move the firefly's body just left of a piece's center and hold it there (no flight).

    Its left half then faces the light.
    """
    body = scene.firefly.body
    body.behaviors.clear()
    body.world_x = piece.world_x + piece.rect.width / 2 - BESIDE_NATIVE * scene.owl_scale
    body.world_y = piece.world_y + piece.rect.height / 2


def test_night_tint_is_one_dark_blue() -> None:
    """One tint for every unlit piece: dark (each channel under half) and bluer than anything."""
    red, green, blue = NIGHT_TINT.color

    assert isinstance(NIGHT_TINT, Tint)
    assert blue > red
    assert blue > green
    assert max(NIGHT_TINT.color) < 128
    assert 0 < NIGHT_TINT.strength <= 1


@pytest.mark.draws_frames
def test_off_draws_every_sprite_as_stored(mocker: MockerFixture) -> None:
    """Off: no lights; every sprite's image is its stored frame, the tinted pieces' tinted.

    Even at the brightest level: the owl, the firefly, the backdrop and the floor light (its
    setting on) draw their stored frames byte for byte, and every other piece its stored frame
    with the night tint.
    """
    scene = scene_on(mode='off')
    frame_at_level(scene, mocker, level=BRIGHTEST_LEVEL)

    assert scene.lighting.lights is None
    assert scene.floor_light_on is True
    for sprite in scene.all_sprites:
        if isinstance(sprite, AnimatedSprite):
            assert sprite.lighting is None, sprite
    for sprite in never_tinted(scene):
        assert sprite.tint is None
        assert np.array_equal(rgb(sprite.image), rgb(sprite.unlit_frame_surface()))
    for piece in tinted_pieces(scene):
        assert piece.tint == NIGHT_TINT
        expected = tinted(surface=piece.unlit_frame_surface(), tint=NIGHT_TINT)
        assert np.array_equal(rgb(piece.image), rgb(expected)), piece.forest_piece.name
    render(scene)


@pytest.mark.draws_frames
def test_a_lights_near_pieces_and_tints_far_trunks(mocker: MockerFixture) -> None:
    """A: the stump by the firefly is brighter on its side toward it; a far trunk is tinted, unlit.

    Every near piece and the owl and firefly are lit and untinted; every far trunk is unlit and
    drawn as its stored frame with the night tint.
    """
    scene = scene_on(mode='a')
    (stump,) = pieces_named(scene, 'stump')
    put_firefly_beside(scene, stump)
    frame_at_level(scene, mocker, level=BRIGHTEST_LEVEL)

    assert scene.lighting.policy is LitPolicy.OPT_IN
    left, right = lit_to_unlit_by_half(stump)
    assert left > right
    for piece in tinted_pieces(scene):
        if piece.forest_piece.lit_in_mode_a:
            assert piece.lighting is not None, piece.forest_piece.name
            assert piece.tint is None
    far_trunks = pieces_named(scene, 'far_trunk')
    assert far_trunks
    for trunk in far_trunks:
        assert trunk.lighting is None
        assert trunk.tint == NIGHT_TINT
        expected = tinted(surface=trunk.unlit_frame_surface(), tint=NIGHT_TINT)
        assert np.array_equal(rgb(trunk.image), rgb(expected))
    assert scene.active_owl.lighting is not None
    assert scene.firefly.lighting is not None
    for sprite in never_tinted(scene):
        assert sprite.tint is None
    render(scene)


@pytest.mark.draws_frames
def test_b_lights_every_piece_without_tint(mocker: MockerFixture) -> None:
    """B: every piece but the backdrop lit, none tinted; a piece far off darker than one near.

    The stump with the firefly beside it is drawn brighter, against its stored pixels, than the
    farthest far trunk.
    """
    scene = scene_on(mode='b')
    (stump,) = pieces_named(scene, 'stump')
    put_firefly_beside(scene, stump)
    frame_at_level(scene, mocker, level=BRIGHTEST_LEVEL)
    (backdrop,) = pieces_named(scene, 'backdrop')
    body = scene.firefly.body
    farthest = max(
        pieces_named(scene, 'far_trunk'),
        key=lambda trunk: math.hypot(
            trunk.world_x + trunk.rect.width / 2 - body.world_x,
            trunk.world_y + trunk.rect.height / 2 - body.world_y,
        ),
    )

    assert scene.lighting.policy is LitPolicy.ALL_ANIMATED
    assert backdrop.lighting is None
    for piece in tinted_pieces(scene):
        assert piece.lighting is not None, piece.forest_piece.name
        assert piece.tint is None
    for sprite in never_tinted(scene):
        assert sprite.tint is None
    assert lit_to_unlit(farthest) < lit_to_unlit(stump)
    render(scene)


@pytest.mark.draws_frames
def test_l_cycles_off_a_b_off() -> None:
    """From Off, L gives A, then B, then Off again, each applied to the scene at once.

    The press switches; its release changes nothing.
    """
    with running_on(mode='off') as (game, scene):
        seen = [scene.lighting_mode]
        for _ in range(3):
            game.key_down(pygame.K_l)
            seen.append(scene.lighting_mode)
            game.key_up(pygame.K_l)
            assert scene.lighting_mode is seen[-1]

    assert seen == [ForestLighting.OFF, ForestLighting.A, ForestLighting.B, ForestLighting.OFF]
    assert [mode.next() for mode in ForestLighting] == [
        ForestLighting.A,
        ForestLighting.B,
        ForestLighting.OFF,
    ]


@pytest.mark.draws_frames
def test_each_mode_sets_the_policy_and_the_lights_at_once() -> None:
    """The key's mode is applied on the press: Off no lights, A opt-in, B all animated.

    In the press's own frame, before any later frame's logic; its release changes nothing.
    """
    with running_on(mode='off') as (game, scene):
        assert scene.lighting.lights is None

        game.key_down(pygame.K_l)
        assert scene.lighting.lights is not None
        assert scene.lighting.policy is LitPolicy.OPT_IN
        game.key_up(pygame.K_l)
        assert scene.lighting_mode is ForestLighting.A
        assert scene.lighting.policy is LitPolicy.OPT_IN

        game.key_down(pygame.K_l)
        assert scene.lighting.lights is not None
        assert scene.lighting.policy is LitPolicy.ALL_ANIMATED
        game.key_up(pygame.K_l)
        assert scene.lighting_mode is ForestLighting.B
        assert scene.lighting.policy is LitPolicy.ALL_ANIMATED

        game.key_down(pygame.K_l)
        assert scene.lighting.lights is None
        game.key_up(pygame.K_l)
        assert scene.lighting_mode is ForestLighting.OFF
        assert scene.lighting.lights is None


@pytest.mark.parametrize('mode', MODES)
def test_the_option_sets_the_starting_mode(mode: str) -> None:
    """``--forest-lighting off|a|b`` parses, and a scene given it starts in that mode."""
    parser = argparse.ArgumentParser()
    mascot_demo.Game.args(parser)

    assert parser.parse_args(['--forest-lighting', mode]).forest_lighting == mode
    assert scene_on(mode=mode).lighting_mode is ForestLighting(mode)


def test_the_option_defaults_to_b() -> None:
    """With no option, the parser and the scene both start in B; the help says graphics only.

    B, the whole forest lit, is the default (the owner, 2026-11-24: "I like the floor lighting
    and the full background the best"); Off and A are one L press away.
    """
    parser = argparse.ArgumentParser()
    mascot_demo.Game.args(parser)

    assert parser.parse_args([]).forest_lighting == 'b'
    assert scene_on().lighting_mode is ForestLighting.B
    help_text = ' '.join(parser.format_help().split())
    assert '--forest-lighting {off,a,b}' in help_text
    assert 'Graphics only' in help_text
    assert '(default: b)' in help_text


@pytest.mark.draws_frames
def test_a_demo_started_with_no_option_is_in_b_with_the_floor_light_lit(
    mocker: MockerFixture,
) -> None:
    """No options: mode B, its label, every piece lit untinted, and the floor light lit."""
    with running_on() as (game, scene):
        run_frame_at_level(game, mocker, level=BRIGHTEST_LEVEL)

        assert scene.lighting_mode is ForestLighting.B
        assert scene.lighting.policy is LitPolicy.ALL_ANIMATED
        assert scene.lighting_label.text == LABELS['b']
        assert scene.floor_light_on is True
        assert scene.floor_light.lighting is not None
        for piece in tinted_pieces(scene):
            assert piece.lighting is not None, piece.forest_piece.name
            assert piece.tint is None
        game.key_down(pygame.K_l)
        assert scene.lighting_mode is ForestLighting.OFF
        game.key_up(pygame.K_l)
        assert scene.lighting_mode is ForestLighting.OFF
        game.key_down(pygame.K_l)
        assert scene.lighting_mode is ForestLighting.A
        game.key_up(pygame.K_l)
        assert scene.lighting_mode is ForestLighting.A


def test_an_unknown_mode_is_refused(capsys: pytest.CaptureFixture[str]) -> None:
    """``--forest-lighting c``: argparse refuses it, with its usage error's status."""
    parser = argparse.ArgumentParser()
    mascot_demo.Game.args(parser)

    with pytest.raises(SystemExit) as exit_information:
        parser.parse_args(['--forest-lighting', 'c'])

    assert exit_information.value.code == ExitCode.ARGUMENT_PARSER_ERROR
    assert "invalid choice: 'c'" in capsys.readouterr().err


def test_the_option_clashes_with_no_tool_option() -> None:
    """No tool or tool option has the flag, and the game's parser builds with every tool flag.

    As the repository's clash check finds a clash (an argparse conflict building the parser).
    """
    parser = argparse.ArgumentParser()
    mascot_demo.Game.args(parser)

    add_game_flags(parser=parser)

    assert '--forest-lighting' not in tool_flags()
    assert '--forest-lighting' in parser.format_help()


@pytest.mark.draws_frames
@pytest.mark.parametrize(('floor_light_option', 'lit'), [('on', True), ('off', False)])
def test_the_floor_light_keeps_its_own_setting_across_modes(
    mocker: MockerFixture, floor_light_option: str, *, lit: bool
) -> None:
    """Off never lights the patch; back in A or B it is lit exactly when its own setting is on.

    F pressed in Off changes the setting there, and A then shows the new setting.
    """
    with running_on(mode='a', floor_light_option=floor_light_option) as (game, scene):
        patch = scene.floor_light
        seen = {}
        for _ in range(4):
            run_frame_at_level(game, mocker, level=BRIGHTEST_LEVEL)
            seen[scene.lighting_mode] = patch.lighting is not None
            assert scene.floor_light_on is lit
            game.press_key(pygame.K_l)

        assert seen == {ForestLighting.A: lit, ForestLighting.B: lit, ForestLighting.OFF: False}
        # Now in B; on to Off, F there, then on to A
        assert scene.lighting_mode is ForestLighting.B
        game.run_frame(*tap(pygame.K_l), *tap(pygame.K_f))
        assert scene.lighting_mode is ForestLighting.OFF
        run_frame_at_level(game, mocker, level=BRIGHTEST_LEVEL)
        assert patch.lighting is None
        game.press_key(pygame.K_l)
        run_frame_at_level(game, mocker, level=BRIGHTEST_LEVEL)
        assert scene.lighting_mode is ForestLighting.A
        assert scene.floor_light_on is not lit
        assert (patch.lighting is not None) is not lit


def frame_images(scene: mascot_demo.Game) -> list[tuple[str, bytes, object]]:
    """Return every sprite's name, drawn image and tint, in draw order.

    Returns:
        One row per sprite.

    """
    return [
        (
            type(sprite).__name__,
            pygame.image.tobytes(sprite.image, 'RGB'),
            getattr(sprite, 'tint', None),
        )
        for sprite in scene.all_sprites.sprites()
    ]


@pytest.mark.draws_frames
@pytest.mark.parametrize('start', MODES)
def test_repeated_switching_leaves_nothing_stale(mocker: MockerFixture, start: str) -> None:
    """L pressed 7 times across a throb, then Tab: every sprite as its mode draws it from scratch.

    One scene starts in a mode and has L pressed once a frame, 7 times, each frame at another
    throb level; a fresh scene starts in the mode those presses end in and runs the same frames
    without them. After the last press, and again after a Tab on the very next frame and one
    more frame, every sprite's drawn image and tint are the same in both, so no lit image,
    cleared tint or relit frame is left stale, before Tab or after it.
    """
    frame_clock = mocker.patch('glitchygames.clock.frame_clock_seconds', return_value=0.0)
    end = ForestLighting(start)
    for _ in range(REPEATED_PRESSES):
        end = end.next()
    images: dict[bool, list[list[tuple[str, bytes, object]]]] = {True: [], False: []}
    final: dict[bool, tuple[ForestLighting, int]] = {}
    tab_frame = REPEATED_PRESSES
    # Each run is seeded the same (--random-seed), so its fireflies fly the same paths
    for mode, presses in ((start, True), (end.value, False)):
        with running_on(mode=mode) as (game, scene):
            for frame_number in range(tab_frame + 2):
                frame_clock.return_value = frame_number * THROB_CYCLE_SECONDS / REPEATED_PRESSES / 2
                frame_events: list[pygame.event.Event] = []
                if presses and frame_number < REPEATED_PRESSES:
                    frame_events.extend(tap(pygame.K_l))
                if frame_number == tab_frame:
                    frame_events.extend(tap(pygame.K_TAB))
                game.run_frame_taking(FRAME_SECONDS, *frame_events)
                if frame_number in {REPEATED_PRESSES - 1, tab_frame + 1}:
                    images[presses].append(frame_images(scene))
            final[presses] = (scene.lighting_mode, scene.active_index)

    assert final[True] == final[False] == (end, 1)
    before_tab, after_tab = images[True]
    assert before_tab == images[False][0]
    assert after_tab == images[False][1]


@pytest.mark.draws_frames
@pytest.mark.parametrize('mode', MODES)
def test_tab_keeps_the_mode_and_lights_the_new_owl_at_once(
    mocker: MockerFixture, mode: str
) -> None:
    """Tab in each mode keeps the mode; the new owl is lit on its first frame (in A and B).

    In Off it draws its stored frame. It never takes the tint.
    """
    with running_on(mode=mode) as (game, scene):
        run_frame_at_level(game, mocker, level=BRIGHTEST_LEVEL)
        game.key_down(pygame.K_TAB)
        owl = scene.active_owl

        assert owl.name == 'Grimwire'
        assert scene.lighting_mode is ForestLighting(mode)
        assert scene.lighting.is_lit(sprite=owl) is (mode != 'off')
        game.key_up(pygame.K_TAB)
        assert scene.active_owl is owl
        assert scene.lighting_mode is ForestLighting(mode)
        run_frame_at_level(game, mocker, level=BRIGHTEST_LEVEL)
        assert owl.tint is None
        if mode == 'off':
            assert owl.lighting is None
            assert np.array_equal(rgb(owl.image), rgb(owl.unlit_frame_surface()))
        else:
            assert owl.lighting is not None
            assert not np.array_equal(rgb(owl.image), rgb(owl.unlit_frame_surface()))


@pytest.mark.draws_frames
@pytest.mark.parametrize('display_size', [DEMO_DISPLAY_SIZE, SMALL_DISPLAY_SIZE], ids=['6x', '3x'])
def test_the_label_names_the_mode(display_size: tuple[int, int]) -> None:
    """A line names the mode, follows L, sits in the bottom right corner, clear of the help.

    Drawn in the bundled font at the demo's text size (4 points per scale step), its text the
    font's own render at the line's left; its rect is the same in every mode (sized for the
    longest label), so the recording's records never depend on the mode.
    """
    with running_on(mode='off', size=display_size) as (game, scene):
        label = scene.lighting_label
        points = 4 * scene.owl_scale
        font = bundled_font(bold=False, size=points, relative=True)
        rects = []
        for mode in MODES:
            assert label.text == LABELS[mode]
            assert mode_label(mode=ForestLighting(mode)) == LABELS[mode]
            rendered = font.render(
                label.text, antialias=FontManager.antialias(), color=label.text_color
            )
            drawn = label.image.subsurface(pygame.Rect((0, 0), rendered.get_size()))
            assert pygame.image.tobytes(drawn, 'RGBA') == pygame.image.tobytes(rendered, 'RGBA')
            assert font.size(label.text)[0] <= label.rect.width
            rects.append(label.rect.copy())
            game.press_key(pygame.K_l)

        assert label in scene.all_sprites
        assert all(rect == rects[0] for rect in rects)
        screen = pygame.Rect((0, 0), display_size)
        assert screen.contains(rects[0])
        assert screen.right - rects[0].right == screen.bottom - rects[0].bottom
        assert screen.right - rects[0].right <= scene.owl_scale * 2
        assert all(not rects[0].colliderect(line.rect) for line in scene.legend_lines)
        assert scene.all_sprites.get_layer_of_sprite(
            label
        ) == scene.all_sprites.get_layer_of_sprite(scene.legend_lines[0])


def test_apply_mode_touches_no_tint_but_the_forest_pieces() -> None:
    """A game's own tint on the owl (a hit flash) survives every mode; pieces follow the mode."""
    scene = scene_on(mode='b')
    flash = Tint(color=(255, 255, 255))
    scene.active_owl.tint = flash
    light_set = scene.scene_light_set(levels=throb_levels_now(fireflies=scene.fireflies))

    for mode in ForestLighting:
        apply_mode(mode=mode, scene=scene, light_set=light_set)
        assert scene.active_owl.tint == flash
        assert scene.firefly.tint is None
        assert scene.floor_light.tint is None


@pytest.mark.draws_frames
def test_the_modes_change_only_pixels(mocker: MockerFixture) -> None:
    """The same served frames in Off, A and B: every sprite's record is the same; pixels differ.

    The recording's frame sample (id, rect, visibility, draw order) of every sprite, the label
    included, is identical frame for frame, walking, flying and through the throb, with the six
    fireflies flying (their streams reset to one seed for each scene); only the screens differ.
    """
    frame_clock = mocker.patch('glitchygames.clock.frame_clock_seconds', return_value=0.0)
    records = {}
    screens = {}
    for mode in MODES:
        scene = scene_on(mode=mode, fireflies=None)
        ids = StableSpriteIds()
        frames = []
        for frame_number in range(COMPARED_FRAMES):
            frame_clock.return_value = frame_number * FRAME_SECONDS
            hold(pygame.KSCAN_LEFT, *([pygame.KSCAN_SPACE] if frame_number % 2 else []))
            frame(scene)
            assert scene.screen is not None
            position_world_sprites(
                sprites=scene.all_sprites, camera=scene.camera, screen_size=scene.screen.get_size()
            )
            frames.append(
                sample_scene_frame(frame_number=frame_number, scene=scene, sprite_ids=ids)
            )
        records[mode] = frames
        screens[mode] = pygame.surfarray.array3d(render(scene)).copy()

    assert records['off'] == records['a'] == records['b']
    assert not np.array_equal(screens['off'], screens['a'])
    assert not np.array_equal(screens['a'], screens['b'])
    assert not np.array_equal(screens['off'], screens['b'])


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


def record_a_run(*, mocker: MockerFixture, path: Path, mode: str) -> None:
    """Record a short real engine run starting in a mode.

    An emote, L twice (the mode changes mid-run), Tab right after the second, then the quit.
    """
    l_press = key_down_event(key=pygame.K_l, scancode=pygame.KSCAN_L, unicode='l')
    script = ScriptedInput(
        events_by_frame={
            0: [key_down_event(key=pygame.K_3, scancode=pygame.KSCAN_3, unicode='3')],
            2: [l_press],
            4: [l_press, key_down_event(key=pygame.K_TAB, scancode=pygame.KSCAN_TAB, unicode='\t')],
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
            '--forest-lighting',
            mode,
            '--record-trace',
            str(path),
        ],
    )
    mascot_demo.main()


@pytest.mark.draws_frames
@pytest.mark.usefixtures('engine_run')
@pytest.mark.parametrize(
    ('recorded', 'replayed'),
    [('off', 'b'), ('a', 'off'), ('b', 'a')],
    ids=['off-to-b', 'a-to-off', 'b-to-a'],
)
def test_a_recording_made_in_one_mode_replays_in_another(
    mocker: MockerFixture, tmp_path: Path, recorded: str, replayed: str
) -> None:
    """A run recorded in one mode replays in another without a divergence.

    The replay applies the recording's options (a known engine to-do: a presentation option
    given on the replay's command line is not applied), so the recording's own option is changed
    before it is replayed: the same inputs then run in the other mode (the modes the scene
    applies are checked), and every recorded frame still matches.
    """
    path = tmp_path / f'forest-lighting-{recorded}.jsonl.gz'
    record_a_run(mocker=mocker, path=path, mode=recorded)
    assert read_trace_result(path=path).trace['options']['forest_lighting'] == recorded

    def replay_in_the_other_mode(trace: dict) -> None:
        trace['options']['forest_lighting'] = replayed

    rewrite_recording(recording_path=path, change=replay_in_the_other_mode)
    modes_applied = mocker.spy(mascot_demo.game, 'apply_mode')
    replay = replay_through_engine(mocker=mocker, scene_class=mascot_demo.Game, path=path)

    # The replay ran in the rewritten mode: the scene's first mode is the replayed one, and L
    # (pressed twice, Tab between) took it on from there
    first = ForestLighting(replayed)
    applied = [call.kwargs['mode'] for call in modes_applied.call_args_list]
    assert applied == [first, first.next(), first.next().next(), first.next().next()]
    assert replay.result.divergence is None
    assert replay.result.frames_replayed == replay.result.frames_recorded
    assert replay.result.frames_replayed > 0
    assert replay.exit_status == ExitCode.SUCCESS
