"""Tests for the Mr. Muncher scene: the flow of a game, scoring, input, saves and the screens.

Real pygame and the real display (800x480, as the game runs by default); what is drawn is
checked by its pixels. Saves go to a temporary directory. Sound plays are recorded (the bank's
``play`` patched) only where a test is about which sound plays. The parts (maze, levels,
actors, pictures, autopilot) are tested in test_mr_muncher_maze_and_actors.py.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import TYPE_CHECKING

import pygame
import pytest

import mr_muncher
from glitchygames.audio.live import LiveAudio
from glitchygames.camera import Camera2D
from glitchygames.checks import required
from glitchygames.display_mode import set_display_mode
from glitchygames.events import (
    WindowEvent,
)
from glitchygames.exit_codes import ExitCode
from glitchygames.fonts import FontManager
from glitchygames.input.input_devices import InputMode
from glitchygames.randomness import reset_streams
from glitchygames.recording import post_input_event
from glitchygames.replay.tools.golden_traces import (
    GoldenTraceEngine,
    GoldenTraceSceneManager,
    command_line,
    discard_environment_events,
    golden_game,
    press,
    release,
)
from glitchygames.scenes import Scene
from glitchygames.scenes.builtin_scenes.pause_scene import PauseScene
from glitchygames.testing.full_repaint import (
    FullRepaintComparison,
    compare_each_frame_with_a_full_repaint,
    default_background,
)
from glitchygames.transitions import FadeTransition
from glitchygames.world import position_world_sprites
from mr_muncher import drawing
from mr_muncher import game as mr_muncher_game
from mr_muncher.actors import MuncherState
from mr_muncher.autopilot import Autopilot
from mr_muncher.game import (
    BONUS_POINTS_SHOW_SECONDS,
    BONUS_SECONDS,
    CAUGHT_SHAKE,
    CONTROL_HINTS,
    DEATH_AFTER_SECONDS,
    DEATH_ANIMATION_SECONDS,
    DEATH_FREEZE_SECONDS,
    EAT_PAUSE_SECONDS,
    EXTRA_LIFE_SCORE,
    GAME_OVER_SECONDS,
    INTRO_READY_SECONDS,
    LEVEL_CLEAR_FLASH_SECONDS,
    LEVEL_CLEAR_PAUSE_SECONDS,
    MESSAGE_COLOR,
    MINIMUM_TILE_SIZE,
    READY_SECONDS,
    STARTING_LIVES,
    THE_END_COLOR,
    TITLE_COLOR,
    GameProgress,
    MrMuncherGameOverScene,
    MrMuncherScene,
    Phase,
    maze_geometry,
)
from mr_muncher.levels import settings_for_level
from mr_muncher.maze import Direction, build_maze
from tests.input.stand_in_devices import STAND_IN_PAD
from tests.running_game_support import (
    RunningGame,
    pad_button,
    pad_button_handlers,
    running_game,
)
from tests.state.recording_saves import saves_holding

SCREEN_SIZE = (800, 480)
FRAME_SECONDS = 1.0 / 60.0
TEST_SEED = 20261023
# Screen pixels of the default layout: tiles of 20 pixels, the maze from x = 130
TILE_SIZE = 20
MAZE_LEFT = 130

if TYPE_CHECKING:
    import contextlib


# The member's golden replay, directly in its tests/fixtures/replays/
GOLDEN_REPLAY_PATH = Path(__file__).parent / 'fixtures' / 'replays' / 'golden.jsonl.gz'


@pytest.fixture(autouse=True)
def display():
    """The game's display: 800x480."""
    if not pygame.get_init():
        pygame.init()
    surface = pygame.display.get_surface()
    if surface is None or surface.get_size() != SCREEN_SIZE:
        set_display_mode(size=SCREEN_SIZE)


@pytest.fixture
def save_directory(tmp_path, mocker):
    """Keep the game's saves in a temporary directory.

    Returns:
        The directory saves go to.

    """
    mocker.patch(
        'glitchygames.state.manager.get_save_directory',
        side_effect=lambda app_name: tmp_path / app_name,
    )
    return tmp_path


@pytest.fixture
def scene(save_directory):
    """A new game's first level, its random streams seeded; its live voices released after.

    Yields:
        The scene.
    """
    reset_streams(seed=TEST_SEED)
    level = MrMuncherScene(options={'input_mode': 'joystick'})
    # One live voice, as a real run's pool has: the projector starts when play does (a test of
    # running without one empties it itself)
    level.scene_manager._live_audio = LiveAudio(channel_indices=(0,))
    yield level
    # The game never ends here (SceneManager.terminate releases them in a real run), so the
    # projector a test started, or stopped with a fade no frame finishes, is released, as the
    # test harness requires
    level.scene_manager.release_live_voices()


@pytest.fixture
def played(scene, mocker):
    """Record the sounds the scene plays."""
    return mocker.patch.object(scene, 'play_sound')


@pytest.fixture
def playing(scene):
    """The scene, its countdown over: in play."""
    _tick(scene, seconds=scene.ready_seconds + FRAME_SECONDS)
    assert scene.phase is Phase.PLAYING
    return scene


def _tick(scene: MrMuncherScene, *, seconds: float) -> None:
    """Run the scene's logic for some seconds, frame by frame, as the scene manager does."""
    for _ in range(round(seconds / FRAME_SECONDS)):
        scene.advance_game_time(seconds=FRAME_SECONDS)
        scene.dt_tick(FRAME_SECONDS)


def _running_muncher(
    *, input_mode: InputMode = InputMode.JOYSTICK
) -> contextlib.AbstractContextManager[tuple[RunningGame, MrMuncherScene]]:
    """Run a new game in the engine's frame harness (1/60 frames), a stand-in pad plugged in.

    Returns:
        The running game and its scene, for the context's length (``running_game``).

    """
    return running_game(
        scene_class=MrMuncherScene,
        random_seed=TEST_SEED,
        input_mode=input_mode,
        stand_in_devices=(STAND_IN_PAD,),
        frame_seconds=FRAME_SECONDS,
    )


def _rendered(scene: MrMuncherScene) -> pygame.Surface:
    """Place the world sprites (as the engine does each frame), then draw the scene."""
    assert scene.screen is not None
    position_world_sprites(sprites=scene.all_sprites, camera=scene.camera, screen_size=SCREEN_SIZE)
    scene.render(scene.screen)
    return scene.screen


def _rgb(surface: pygame.Surface, position: tuple[int, int]) -> tuple[int, int, int]:
    color = surface.get_at(position)
    return (color.r, color.g, color.b)


def _area_colors(surface: pygame.Surface, area: pygame.Rect) -> set[tuple[int, int, int]]:
    return {
        _rgb(surface, (x, y))
        for x in range(area.left, area.right)
        for y in range(area.top, area.bottom)
    }


def _tile_area(column: int, row: int) -> pygame.Rect:
    return pygame.Rect(MAZE_LEFT + column * TILE_SIZE, row * TILE_SIZE, TILE_SIZE, TILE_SIZE)


def _eat_all_but(scene: MrMuncherScene, *cells: tuple[int, int]) -> None:
    """Eat every sprocket except those on the given tiles (as if the player had)."""
    for cell, sprocket in scene.sprockets.items():
        if cell not in cells:
            sprocket.eat()
            scene.sprockets_eaten += 1


def _clear_the_way(scene: MrMuncherScene) -> None:
    """Send every muncher far away into the house, where it waits harmlessly."""
    for muncher in scene.munchers:
        muncher.place_at(position=scene.maze.house_centre)
        muncher.state = MuncherState.WAITING
    scene.life_seconds = -1000.0  # Nobody is released


def _relative_luminance(color):
    """Return a color's relative luminance (WCAG 2.x).

    Returns:
        float: The luminance, 0 (black) to 1 (white).
    """

    def linear(channel):
        value = channel / 255
        return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4

    red, green, blue = (linear(channel) for channel in color[:3])
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


class TestPanelTextContrast:
    """Gap: nothing measured the panel's text colors against the film strip they are drawn on."""

    @pytest.mark.parametrize(
        'text_color',
        [mr_muncher_game.HINT_COLOR, mr_muncher_game.LABEL_COLOR],
        ids=['hint', 'label'],
    )
    def test_the_key_hints_are_easy_to_read_on_the_film_strip(self, text_color):
        """WCAG AAA (7:1) for small text, against the panel's film color."""
        light = _relative_luminance(text_color)
        dark = _relative_luminance(drawing.FILM_COLOR)

        assert (light + 0.05) / (dark + 0.05) >= 7


class TestTextFollowsTheFontSystem:
    """Gap: every engine text site drew with pygame.font whatever --font-system said."""

    @pytest.mark.parametrize('font_system', ['auto', 'freetype', 'pygame'])
    def test_every_font_of_the_game_is_in_the_selected_system(self, save_directory, font_system):
        FontManager.set_font_system(font_system=font_system)
        reset_streams(seed=TEST_SEED)

        scene = MrMuncherScene(options={'input_mode': 'joystick'})

        fonts = (
            scene.message_font,
            scene.popup_font,
            scene.title_font,
            scene.label_font,
            scene.value_font,
            scene.key_font,
            scene.hint_font,
        )
        assert all(font.is_freetype is (font_system == 'freetype') for font in fonts)


class TestLayout:
    """The maze fills the screen's height between two side panels."""

    def test_the_default_screen(self):
        geometry = maze_geometry(maze=build_maze(), screen_size=SCREEN_SIZE)
        assert (geometry.tile_size, geometry.left, geometry.top) == (TILE_SIZE, MAZE_LEFT, 0)

    def test_a_narrow_screen_keeps_room_for_the_panels(self):
        geometry = maze_geometry(maze=build_maze(), screen_size=(600, 480))
        assert geometry.tile_size == 14
        assert geometry.left >= 100

    def test_tiles_never_get_tiny(self):
        assert (
            maze_geometry(maze=build_maze(), screen_size=(100, 50)).tile_size == MINIMUM_TILE_SIZE
        )

    @pytest.mark.draws_frames
    def test_the_first_frame(self, scene, played):
        scene.setup()
        screen = _rendered(scene)
        assert _rgb(screen, (MAZE_LEFT + 4 * TILE_SIZE, 3 * TILE_SIZE)) == drawing.WALL_FILL_COLOR
        assert _rgb(screen, _tile_area(12, 16).center) == drawing.SPROCKET_COLOR
        # The player, a muncher, the countdown under the house, and the title in the left panel
        assert drawing.BUCKET_RED in _area_colors(screen, _tile_area(13, 18))
        assert scene.munchers[0].profile.color in _area_colors(screen, _tile_area(13, 8))
        assert MESSAGE_COLOR in _area_colors(screen, scene.message.rect)
        assert scene.message_shown == ('3', MESSAGE_COLOR)
        assert TITLE_COLOR in _area_colors(screen, pygame.Rect(0, 0, MAZE_LEFT, 80))

    def test_a_given_sprite_group_is_used(self, save_directory):
        group = pygame.sprite.LayeredDirty()
        scene = MrMuncherScene(options={}, groups=group)
        assert scene.all_sprites is group
        assert scene.player in group

    def test_every_effect_is_the_librarys_compiled_sound_shared_by_every_level(
        self, scene, save_directory
    ):
        """Built levels hold the library's sounds: compiled once per context, at their volume."""
        from mr_muncher.sounds import EFFECTS

        another_level = MrMuncherScene(options={})
        audio = scene.scene_manager.audio
        for effect in EFFECTS:
            sound = scene.sounds[effect.name]
            assert sound is audio.sound(effect)
            assert sound is another_level.sounds[effect.name]
            assert sound.is_compiled
            assert sound.playback_defaults.volume == effect.volume


class TestStartingALevel:
    """A new game counts down like a film leader; later reels and lives show their number."""

    def test_a_new_game_counts_down_then_calls_action(self, scene, played):
        scene.setup()
        _tick(scene, seconds=INTRO_READY_SECONDS - 0.1)
        assert scene.phase is Phase.READY
        assert scene.message_shown[0] == 'ACTION!'
        assert scene.player.position == (13.0, 18.0)
        assert [call.args[0] for call in played.call_args_list] == [
            'countdown_beep',
            'countdown_beep',
            'countdown_beep',
            'action',
        ]
        _tick(scene, seconds=0.2)
        assert scene.phase is Phase.PLAYING
        assert not scene.message.visible

    def test_a_later_reel_shows_its_number(self, save_directory, mocker):
        later = MrMuncherScene(options={}, progress=GameProgress(level=2, score=4000, lives=2))
        played = mocker.patch.object(later, 'play_sound')
        later.setup()
        assert later.message_shown[0] == 'REEL 2'
        played.assert_not_called()
        assert later.ready_seconds == READY_SECONDS
        assert (later.score, later.lives) == (4000, 2)
        _tick(later, seconds=READY_SECONDS - 0.1)
        played.assert_called_once_with('action')

    def test_setting_up_again_shows_no_message_in_play(self, playing):
        playing.setup()
        assert not playing.message.visible

    def test_replay_arguments_rebuild_the_reel_as_it_began(self, save_directory):
        progress = GameProgress(level=3, score=12000, lives=4, extra_life_awarded=True)
        reel = MrMuncherScene(options={}, progress=progress)
        reel.score += 500
        arguments = reel.replay_arguments()
        assert arguments == {'progress': progress.model_dump()}
        rebuilt = MrMuncherScene(options={}, **arguments)
        assert rebuilt.starting_progress == progress

    def test_the_best_saved_score_is_the_high_score(self, scene, save_directory):
        scene.saves.save('high_scores', {'scores': [{'score': 7777, 'level': 2}]})
        again = MrMuncherScene(options={})
        assert again.high_score == 7777
        assert again._saved_high_scores() == [{'score': 7777, 'level': 2}]

    def test_play_starts_the_projector(self, scene):
        _tick(scene, seconds=scene.ready_seconds + FRAME_SECONDS)
        assert scene.projector is not None
        assert scene.projector.is_playing
        scene.cleanup()
        assert scene.projector is None

    @pytest.mark.draws_frames
    def test_the_projector_is_kept_through_a_pause(self):
        """Pausing cleaned the reel up, which released its projector for the rest of play."""
        with golden_game(scene_class=MrMuncherScene, random_seed=TEST_SEED) as manager:
            reel = manager.active_scene
            assert isinstance(reel, MrMuncherScene)
            manager._live_audio = LiveAudio(channel_indices=(0,))
            for _ in range(round(reel.ready_seconds / FRAME_SECONDS) + 2):
                manager.dt = FRAME_SECONDS
                manager.run_frame()
            projector = reel.projector
            assert projector is not None
            for key in (pygame.K_p, pygame.K_SPACE):
                post_input_event(press(key))
                post_input_event(release(key))
                for _ in range(3):
                    manager.dt = FRAME_SECONDS
                    manager.run_frame()
                if key == pygame.K_p:
                    assert isinstance(manager.active_scene, PauseScene)
            assert manager.active_scene is reel
            assert reel.projector is projector
            assert projector.is_playing
            assert not projector.is_paused

    @pytest.mark.expected_log(
        'WARNING',
        'game',
        'No live voice or audio available; Mr. Muncher plays without its projector',
    )
    def test_without_a_free_voice_it_plays_without_its_projector(self, scene, caplog):
        scene.scene_manager._live_audio = LiveAudio(channel_indices=())
        _tick(scene, seconds=scene.ready_seconds + FRAME_SECONDS)
        assert scene.projector is None
        assert 'without its projector' in caplog.text


class TestInput:
    """Arrows, WASD, the D-pad, a hat and the stick steer; P pauses (never ESC); Q quits."""

    def test_the_map_follows_the_engines_input_settings(self):
        """--input-mode and --axis-deadzone reach the map (ActionMap.from_engine_options)."""
        actions = MrMuncherScene._create_action_map(
            options={'input_mode': 'joystick', 'axis_deadzone': 0.4}
        )

        assert actions.input_mode == 'joystick'
        assert actions.deadzone == 0.4

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        ('key', 'direction'),
        [
            (pygame.K_UP, Direction.UP),
            (pygame.K_DOWN, Direction.DOWN),
            (pygame.K_LEFT, Direction.LEFT),
            (pygame.K_RIGHT, Direction.RIGHT),
            (pygame.K_w, Direction.UP),
            (pygame.K_a, Direction.LEFT),
            (pygame.K_s, Direction.DOWN),
            (pygame.K_d, Direction.RIGHT),
        ],
    )
    def test_a_pressed_direction_is_wanted_from_the_next_frame(self, key, direction):
        with _running_muncher() as (game, scene):
            scene.player.wanted_direction = None
            game.key_down(key)
            assert scene.player.wanted_direction is None
            game.settle(frames=1)
            assert scene.player.wanted_direction is direction

    @pytest.mark.draws_frames
    def test_letting_go_of_the_wanted_way_returns_to_one_still_held(self):
        with _running_muncher() as (game, scene):
            game.run_frame(press(pygame.K_RIGHT), press(pygame.K_UP))
            game.settle(frames=1)
            assert scene.player.wanted_direction is Direction.UP
            game.key_up(pygame.K_UP)
            game.settle(frames=1)
            assert scene.player.wanted_direction is Direction.RIGHT

    @pytest.mark.draws_frames
    def test_letting_go_of_the_last_key_keeps_the_wanted_way(self, mocker):
        with _running_muncher() as (game, scene):
            game.key_down(pygame.K_UP)
            game.settle(frames=1)
            released = mocker.spy(scene, 'on_key_up_event')
            game.key_up(pygame.K_UP)
            game.settle(frames=1)
            assert released.call_count == 1
            assert scene.player.wanted_direction is Direction.UP

    @pytest.mark.draws_frames
    def test_letting_go_of_another_key_changes_nothing(self, mocker):
        with _running_muncher() as (game, scene):
            game.run_frame(press(pygame.K_UP), press(pygame.K_RIGHT))
            game.settle(frames=1)
            assert scene.player.wanted_direction is Direction.UP
            released = mocker.spy(scene, 'on_key_up_event')
            game.key_up(pygame.K_RIGHT)
            game.settle(frames=1)
            assert released.call_count == 1
            assert scene.player.wanted_direction is Direction.UP

    def test_the_panel_hint_names_the_pause_key_the_map_binds_and_never_esc(self):
        """The hint for pause is P, the one key the map binds to pause (the owner, 2026-12-19).

        ESC appears in no hint: it pauses nothing here and quits on the pause screen.
        """
        pause_keys = [keys for keys, meaning in CONTROL_HINTS if meaning == 'pause']
        bindings = MrMuncherScene._create_action_map(options={}).to_dict()['pause']
        pause_scancodes = {binding['scancode'] for binding in bindings if 'scancode' in binding}

        assert pause_keys == ['P']
        assert pause_scancodes == {pygame.KSCAN_P}
        assert not [keys for keys, _ in CONTROL_HINTS if 'ESC' in keys.upper()]

    @pytest.mark.draws_frames
    def test_p_pauses_through_scene_pause(self, mocker):
        """P pauses: the pause screen is active after the frame."""
        with _running_muncher() as (game, scene):
            pause = mocker.spy(scene, 'pause')
            game.key_down(pygame.K_p)
            pause.assert_called_once_with()
            assert isinstance(game.manager.active_scene, PauseScene)
            # The pause screen draws its first frame
            game.settle(frames=1)

    @pytest.mark.draws_frames
    def test_escape_does_not_pause(self, mocker):
        """Esc neither pauses nor quits: the pause screen quits on Esc (the owner, 2026-12-19).

        A player pressing Esc twice must not be paused, then quit. Esc's press and release each
        run a frame through the engine; Esc does nothing on the maze.
        """
        with _running_muncher() as (game, scene):
            pause = mocker.spy(scene, 'pause')
            game.key_down(pygame.K_ESCAPE)
            game.key_up(pygame.K_ESCAPE)
            pause.assert_not_called()
            assert game.manager.active_scene is scene
            assert not game.manager.quit_requested

    @pytest.mark.draws_frames
    def test_q_quits(self):
        """Q (by its position) ends the run through the engine's frame loop."""
        with golden_game(scene_class=MrMuncherScene, random_seed=TEST_SEED) as manager:
            post_input_event(press(pygame.K_q))
            post_input_event(release(pygame.K_q))
            for _ in range(3):
                manager.dt = FRAME_SECONDS
                manager.run_frame()
            assert manager.quit_requested

    @pytest.mark.draws_frames
    def test_a_held_q_asks_to_quit_once(self, mocker):
        """Q held, with key repeat on: one QUIT for its press, none for SDL's repeats of it.

        A repeat is a press of a key already down, each here in a frame of its own; a QUIT posted
        reaches the scene manager a frame later
        (bugs/2026-12-19-holding-esc-on-the-pause-screen-asks-to-quit-on-every-repeat.md).
        """
        with golden_game(scene_class=MrMuncherScene, random_seed=TEST_SEED) as manager:
            quit_events = mocker.spy(manager, 'on_quit_event')
            for event in (press(pygame.K_q), press(pygame.K_q), press(pygame.K_q), None):
                if event is not None:
                    post_input_event(event)
                manager.dt = FRAME_SECONDS
                manager.run_frame()
            assert quit_events.call_count == 1

    @pytest.mark.draws_frames
    def test_other_keys_go_to_the_base_scene(self, mocker):
        with _running_muncher() as (game, scene):
            base_scene_press = mocker.spy(Scene, 'on_key_down_event')
            game.run_frame(press(pygame.K_x), release(pygame.K_x))
            assert [call.args[0] for call in base_scene_press.call_args_list] == [scene]
            assert base_scene_press.call_args.args[1].key == pygame.K_x
            assert game.manager.active_scene is scene
            assert scene.next_scene is None
            assert not game.manager.quit_requested

    def test_losing_focus_pauses_but_not_once_the_game_is_over(self, scene, mocker):
        pause = mocker.spy(scene, 'pause')
        focus_lost = WindowEvent(pygame.WINDOWFOCUSLOST, window=None)
        scene.on_window_focus_lost_event(focus_lost)
        pause.assert_called_once_with()
        assert isinstance(scene.next_scene, PauseScene)
        scene.next_scene = None
        scene.phase = Phase.GAME_OVER
        scene.on_window_focus_lost_event(focus_lost)
        assert scene.next_scene is None

    @pytest.mark.draws_frames
    def test_joystick_buttons_steer_and_start_pauses(self, mocker):
        with _running_muncher() as (game, scene):
            scene.player.wanted_direction = None
            game.run_frame(
                pad_button(
                    input_mode=InputMode.JOYSTICK,
                    button=pygame.CONTROLLER_BUTTON_DPAD_UP,
                    pressed=True,
                )
            )
            game.settle(frames=1)
            assert scene.player.wanted_direction is Direction.UP
            _pressed_handler, released_handler = pad_button_handlers(input_mode=InputMode.JOYSTICK)
            released = mocker.spy(scene, released_handler)
            game.run_frame(
                pad_button(
                    input_mode=InputMode.JOYSTICK,
                    button=pygame.CONTROLLER_BUTTON_DPAD_UP,
                    pressed=False,
                )
            )
            assert released.call_count == 1
            assert game.manager.active_scene is scene
            game.run_frame(
                pad_button(
                    input_mode=InputMode.JOYSTICK,
                    button=pygame.CONTROLLER_BUTTON_START,
                    pressed=True,
                )
            )
            assert isinstance(game.manager.active_scene, PauseScene)
            # The pause screen draws its first frame
            game.settle(frames=1)

    @pytest.mark.draws_frames
    def test_a_joystick_stick_steers(self):
        with _running_muncher() as (game, scene):
            game.run_frame(
                pygame.event.Event(
                    pygame.JOYAXISMOTION,
                    instance_id=STAND_IN_PAD.instance_id,
                    joy=STAND_IN_PAD.instance_id,
                    axis=pygame.CONTROLLER_AXIS_LEFTX,
                    value=0.9,
                )
            )
            game.settle(frames=1)
            assert scene.player.wanted_direction is Direction.RIGHT

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        ('value', 'direction'),
        [
            ((1, 0), Direction.RIGHT),
            ((-1, 0), Direction.LEFT),
            ((0, 1), Direction.UP),
            ((0, -1), Direction.DOWN),
            ((0, 0), Direction.LEFT),
        ],
    )
    def test_a_joystick_hat_steers(self, value, direction, mocker):
        with _running_muncher() as (game, scene):
            # A new game wants LEFT: a hat let go of keeps it
            assert scene.player.wanted_direction is Direction.LEFT
            hat_moved = mocker.spy(scene, 'on_joy_hat_motion_event')
            game.run_frame(
                pygame.event.Event(
                    pygame.JOYHATMOTION,
                    instance_id=STAND_IN_PAD.instance_id,
                    joy=STAND_IN_PAD.instance_id,
                    hat=0,
                    value=value,
                )
            )
            assert hat_moved.call_count == 1
            assert scene.player.wanted_direction is direction

    @pytest.mark.draws_frames
    def test_controller_mode_steers_with_the_dpad_and_stick(self):
        pad = STAND_IN_PAD.instance_id
        with _running_muncher(input_mode=InputMode.CONTROLLER) as (game, scene):
            game.run_frame(
                pad_button(
                    input_mode=InputMode.CONTROLLER,
                    button=pygame.CONTROLLER_BUTTON_DPAD_DOWN,
                    pressed=True,
                )
            )
            game.settle(frames=1)
            assert scene.player.wanted_direction is Direction.DOWN
            assert scene.actions.is_held('move_down')
            game.run_frame(
                pad_button(
                    input_mode=InputMode.CONTROLLER,
                    button=pygame.CONTROLLER_BUTTON_DPAD_DOWN,
                    pressed=False,
                )
            )
            assert not scene.actions.is_held('move_down')
            game.run_frame(
                pygame.event.Event(
                    pygame.CONTROLLERAXISMOTION,
                    instance_id=pad,
                    axis=pygame.CONTROLLER_AXIS_LEFTY,
                    value=-30000,
                ),
            )
            game.settle(frames=1)
            assert scene.player.wanted_direction is Direction.UP
            game.run_frame(
                pad_button(
                    input_mode=InputMode.CONTROLLER,
                    button=pygame.CONTROLLER_BUTTON_START,
                    pressed=True,
                )
            )
            assert isinstance(game.manager.active_scene, PauseScene)
            # The pause screen draws its first frame
            game.settle(frames=1)


class TestEating:
    """Sprockets, snacks, the bonus, extra lives and clearing the level."""

    @pytest.mark.draws_frames
    def test_the_player_eats_the_sprockets_it_passes(self, playing, played):
        _clear_the_way(playing)
        _tick(playing, seconds=0.38)
        assert 10.0 < playing.player.tile_x < 10.5
        eaten = [cell for cell in [(12, 18), (11, 18), (10, 18)] if playing.sprockets[cell].eaten]
        assert len(eaten) == 3
        assert playing.score == 30
        assert [call.args[0] for call in played.call_args_list] == [
            'crunch_one',
            'crunch_two',
            'crunch_one',
        ]
        assert drawing.SPROCKET_COLOR not in _area_colors(_rendered(playing), _tile_area(11, 18))

    def test_a_snack_frightens_the_munchers(self, playing, played):
        playing.mode_seconds = 3.0
        playing.player.place_at(position=(2, 18))
        playing.player.direction = Direction.LEFT
        playing.munchers[1].state = MuncherState.EATEN
        _tick(playing, seconds=0.25)
        assert playing.sprockets[1, 18].eaten
        assert playing.score == 10 + 50  # The sprocket it stood on, then the snack
        played.assert_any_call('sugar_rush')
        assert playing.frightened_seconds_left > 6.0
        assert playing.munchers[0].frightened
        assert not playing.munchers[1].frightened  # Already eaten: only eyes
        # The scatter/chase clock stops while they are frightened
        assert playing.mode_seconds == pytest.approx(3.0, abs=0.1)
        _tick(playing, seconds=playing.settings.frightened_seconds)
        assert playing.frightened_seconds_left == 0.0
        assert not playing.munchers[0].frightened

    def test_a_fright_turns_the_roaming_munchers_round(self, playing):
        playing._start_fright()
        assert playing.munchers[0].reverse_soon
        assert not playing.munchers[1].reverse_soon  # Still waiting in the house

    def test_frightened_munchers_flash_before_they_recover(self, playing):
        playing._start_fright()
        playing.frightened_seconds_left = 1.9
        playing._pose_sprites()
        chomper_image = playing.munchers[0].image
        assert drawing.FLASHING_COLOR in _area_colors(chomper_image, chomper_image.get_rect())

    def test_the_bonus_appears_after_seventy_sprockets_and_is_worth_eating(self, playing, played):
        _clear_the_way(playing)
        playing.sprockets_eaten = 69
        playing.player.place_at(position=(12, 16))
        playing._eat_at_player()
        assert playing.bonus.visible
        playing.player.place_at(position=playing.message_cell)
        playing._eat_at_player()
        assert not playing.bonus.visible
        assert playing.bonus_points.visible
        played.assert_any_call('eat_bonus')
        assert playing.score == 10 + playing.settings.bonus_points
        _tick(playing, seconds=BONUS_POINTS_SHOW_SECONDS + 0.1)
        assert not playing.bonus_points.visible

    def test_an_uneaten_bonus_goes_away(self, playing):
        _clear_the_way(playing)
        playing.bonus.visible = 1
        playing.bonus_seconds_left = BONUS_SECONDS
        playing.player.place_at(position=(1, 1))
        playing.player.direction = None
        playing.player.wanted_direction = None
        _tick(playing, seconds=BONUS_SECONDS + 0.1)
        assert not playing.bonus.visible

    @pytest.mark.draws_frames
    def test_ten_thousand_points_give_one_extra_life(self, playing, played):
        playing.score = EXTRA_LIFE_SCORE - 10
        playing._add_points(10)
        assert playing.lives == STARTING_LIVES + 1
        assert playing.extra_life_awarded
        played.assert_any_call('extra_life')
        playing._add_points(EXTRA_LIFE_SCORE)
        assert playing.lives == STARTING_LIVES + 1
        assert playing.high_score == playing.score
        # The spare lives show in the right panel
        right_panel_top = pygame.Rect(670, 30, 130, 30)
        assert drawing.BUCKET_RED in _area_colors(_rendered(playing), right_panel_top)

    def test_the_last_sprocket_clears_the_reel(self, playing, played):
        _eat_all_but(playing, (12, 18))
        _tick(playing, seconds=0.2)
        assert playing.phase is Phase.LEVEL_CLEAR
        assert all(muncher.hidden for muncher in playing.munchers)
        assert playing.message_shown == ('CUT!', MESSAGE_COLOR)
        played.assert_any_call('level_clear')
        _tick(playing, seconds=LEVEL_CLEAR_PAUSE_SECONDS + LEVEL_CLEAR_FLASH_SECONDS)
        next_level = playing.next_scene
        assert isinstance(next_level, MrMuncherScene)
        assert next_level is not playing
        assert next_level.starting_progress == GameProgress(
            level=2, score=playing.score, lives=STARTING_LIVES
        )
        _tick(playing, seconds=FRAME_SECONDS)
        assert playing.next_scene is next_level  # Asked for once

    @pytest.mark.draws_frames
    def test_the_cleared_maze_flashes(self, playing):
        _eat_all_but(playing, (12, 18))
        _tick(playing, seconds=0.2)
        playing.phase_seconds = LEVEL_CLEAR_PAUSE_SECONDS + 0.1
        flashing = _area_colors(_rendered(playing), pygame.Rect(MAZE_LEFT, 0, 540, 40))
        assert drawing.WALL_FLASH_EDGE_COLOR in flashing
        playing.phase_seconds = LEVEL_CLEAR_PAUSE_SECONDS + 0.3
        plain = _area_colors(_rendered(playing), pygame.Rect(MAZE_LEFT, 0, 540, 40))
        assert drawing.WALL_FLASH_EDGE_COLOR not in plain


class TestMunchers:
    """Munchers leave the house on time, change mode, are eaten when blue, and catch the player."""

    def test_munchers_leave_the_house_one_by_one(self, playing):
        release_seconds = playing.settings.release_seconds
        _tick(playing, seconds=release_seconds[0] + 0.05)
        states = [muncher.state for muncher in playing.munchers[1:]]
        assert states[0] is not MuncherState.WAITING
        assert states[1:] == [MuncherState.WAITING, MuncherState.WAITING]

    def test_a_change_of_mode_turns_roaming_munchers_round(self, playing):
        playing.mode_seconds = playing.settings.mode_schedule[0] - 0.001
        playing._advance_timers(seconds=0.01)
        assert playing.munchers[0].reverse_soon

    def test_eating_frightened_munchers_doubles_their_points(self, playing, played):
        _clear_the_way(playing)
        playing._start_fright()
        for points, muncher in zip((200, 400, 800, 1600), playing.munchers, strict=True):
            muncher.state = MuncherState.ROAMING
            muncher.frightened = True
            muncher.place_at(position=playing.player.position)
            score = playing.score
            assert playing._check_contacts()
            assert playing.score - score == points
            assert playing.phase is Phase.MUNCHER_EATEN
            assert muncher.state is MuncherState.EATEN
            assert muncher.hidden and playing.player.hidden
            assert playing.muncher_points.visible
            _tick(playing, seconds=EAT_PAUSE_SECONDS + FRAME_SECONDS)
            assert playing.phase is Phase.PLAYING
            assert not muncher.hidden and not playing.player.hidden
            assert not playing.muncher_points.visible
            muncher.place_at(position=playing.maze.house_centre)
            muncher.state = MuncherState.WAITING
        played.assert_any_call('camera_flash')

    def test_a_muncher_can_walk_into_a_player_standing_still(self, playing):
        _clear_the_way(playing)
        playing.mode_seconds = playing.settings.mode_schedule[0] + 1.0  # Chasing
        playing.player.place_at(position=(3, 1))  # Standing still
        playing.player.wanted_direction = None
        chomper = playing.munchers[0]
        chomper.state = MuncherState.ROAMING
        chomper.place_at(position=(4.7, 1))
        chomper.direction = Direction.LEFT
        _tick(playing, seconds=0.2)
        assert playing.phase is Phase.DYING
        assert playing.player.position == (3.0, 1.0)

    def test_a_waiting_muncher_cannot_touch_the_player(self, playing):
        snapper = playing.munchers[1]
        snapper.place_at(position=playing.player.position)
        assert not playing._check_contacts()

    def test_a_catch_shakes_the_screen_and_the_player_dies(self, playing, played, mocker):
        shake = mocker.spy(playing, 'shake')
        playing.mode_seconds = playing.settings.mode_schedule[0] + 1.0  # Chasing
        chomper = playing.munchers[0]
        chomper.place_at(position=(12, 18))
        chomper.direction = Direction.RIGHT
        for _ in range(12):
            if playing.phase is Phase.DYING:
                break
            _tick(playing, seconds=FRAME_SECONDS)
        assert playing.phase is Phase.DYING
        shake.assert_called_once_with(CAUGHT_SHAKE, targets=mr_muncher_game.ShakeTarget.SCREEN)
        _tick(playing, seconds=DEATH_FREEZE_SECONDS - 0.1)
        assert not chomper.hidden
        assert playing.player.dying_progress is None
        _tick(playing, seconds=DEATH_ANIMATION_SECONDS / 2)
        assert chomper.hidden
        assert playing.player.dying_progress == pytest.approx(0.5, abs=0.1)
        played.assert_any_call('film_snap')
        # The rest of the freeze (0.1 s), the animation's second half and the empty moment
        _tick(playing, seconds=0.1 + DEATH_ANIMATION_SECONDS / 2 + DEATH_AFTER_SECONDS + 0.02)
        assert playing.phase is Phase.READY
        assert playing.lives == STARTING_LIVES - 1
        assert playing.player.position == (13.0, 18.0)
        assert chomper.position == (13.0, 8.0)
        assert playing.message_shown[0] == 'TAKE 2'
        assert playing.ready_seconds == READY_SECONDS

    def test_losing_the_last_life_ends_the_game(self, playing, played, save_directory, mocker):
        transition_to = mocker.patch.object(playing, 'transition_to')
        playing.lives = 1
        playing.score = 1230
        playing._catch_player()
        _tick(
            playing,
            seconds=DEATH_FREEZE_SECONDS + DEATH_ANIMATION_SECONDS + DEATH_AFTER_SECONDS + 0.02,
        )
        assert playing.phase is Phase.GAME_OVER
        assert playing.player.hidden
        assert playing.message_shown == ('THE END', THE_END_COLOR)
        played.assert_any_call('the_end')
        assert playing._saved_high_scores() == [{'score': 1230, 'level': 1}]
        _tick(playing, seconds=GAME_OVER_SECONDS + FRAME_SECONDS)
        game_over, fade = transition_to.call_args.args
        assert isinstance(game_over, MrMuncherGameOverScene)
        assert isinstance(fade, FadeTransition)
        assert game_over.final_score == 1230
        _tick(playing, seconds=FRAME_SECONDS)
        transition_to.assert_called_once()

    @pytest.mark.draws_frames
    def test_pausing_after_game_over_is_not_possible(self, mocker):
        with _running_muncher() as (game, scene):
            scene.phase = Phase.GAME_OVER
            pressed = mocker.spy(scene, 'on_key_down_event')
            game.key_down(pygame.K_p)
            assert pressed.call_count == 1
            assert game.manager.active_scene is scene
            assert scene.next_scene is None

    def test_the_high_score_table_keeps_the_best_ten(self, playing):
        playing.saves.save(
            'high_scores',
            {'scores': [{'score': 100 * rank, 'level': 1} for rank in range(10, 0, -1)]},
        )
        playing.score = 550
        playing._save_high_score()
        scores = [entry['score'] for entry in playing._saved_high_scores()]
        assert scores == [1000, 900, 800, 700, 600, 550, 500, 400, 300, 200]


class TestProjector:
    """The projector flutters faster as sprockets go and changes for frights and eyes."""

    @pytest.fixture
    def projector_scene(self, playing):
        # Play started the projector on the scene fixture's live voice
        assert playing.projector is not None
        return playing

    def test_it_speeds_up_as_sprockets_go(self, projector_scene):
        projector_scene._update_projector()
        cutoff, flutter = projector_scene.projector_settings
        assert projector_scene.projector.parameter_values == {'cutoff': cutoff, 'flutter': flutter}
        _eat_all_but(projector_scene, (1, 1))
        projector_scene._update_projector()
        later_cutoff, later_flutter = projector_scene.projector_settings
        assert later_cutoff > cutoff
        assert later_flutter > flutter
        assert projector_scene.projector.parameter_values == {
            'cutoff': later_cutoff,
            'flutter': later_flutter,
        }

    def test_it_wobbles_while_munchers_are_frightened_and_races_for_eyes(self, projector_scene):
        projector_scene._start_fright()
        projector_scene._update_projector()
        assert projector_scene.projector_settings == (
            mr_muncher_game.FRIGHTENED_PROJECTOR_CUTOFF_HZ,
            mr_muncher_game.FRIGHTENED_PROJECTOR_FLUTTER_HZ,
        )
        projector_scene.munchers[0].state = MuncherState.EATEN
        projector_scene._update_projector()
        assert projector_scene.projector_settings == (
            mr_muncher_game.EYES_PROJECTOR_CUTOFF_HZ,
            mr_muncher_game.EYES_PROJECTOR_FLUTTER_HZ,
        )
        # Every setting the game gives is inside its parameter's range: none is clamped
        assert projector_scene.projector.clamp_count == 0

    def test_a_catch_stops_the_projector(self, projector_scene):
        projector_scene._catch_player()
        assert projector_scene.projector is None
        projector_scene._update_projector()  # Without a projector nothing happens
        projector_scene._stop_projector()


class TestDebugOverlay:
    """The debug overlay marks each roaming muncher's target tile in its colour."""

    def test_targets_are_marked(self, playing):
        surface = pygame.Surface(SCREEN_SIZE)
        chomper = playing.munchers[0]
        chomper.target = (1, 1)
        playing.debug_draw(surface, Camera2D(screen_width=800, screen_height=480))
        assert chomper.profile.color in _area_colors(surface, _tile_area(1, 1))
        # A waiting muncher's target is not drawn
        playing.munchers[1].target = (25, 22)
        playing.debug_draw(surface, Camera2D(screen_width=800, screen_height=480))
        assert _area_colors(surface, _tile_area(25, 22)) == {(0, 0, 0)}


class TestGameOverScreen:
    """The game-over screen shows the level reached and starts a new game."""

    def _screen(self, *, final_score: int, best: int) -> MrMuncherGameOverScene:
        screen = MrMuncherGameOverScene(
            final_score=final_score,
            high_scores=[{'score': best, 'level': 2}],
            level_reached=2,
            options={},
        )
        screen.setup()
        return screen

    def test_replay_arguments(self, save_directory):
        screen = self._screen(final_score=500, best=900)
        assert screen.replay_arguments() == {
            'final_score': 500,
            'high_scores': [{'score': 900, 'level': 2}],
            'level_reached': 2,
        }

    def test_a_new_best_is_announced(self, save_directory):
        headlines = {}
        for final_score in (900, 500):
            screen = self._screen(final_score=final_score, best=900)
            headline = screen.all_sprites.sprites()[-1]
            assert TITLE_COLOR in _area_colors(headline.image, headline.image.get_rect())
            headlines[final_score] = headline.rect.width
        assert headlines[900] > headlines[500]  # NEW HIGH SCORE! is the longer line

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('input_mode', [InputMode.JOYSTICK, InputMode.CONTROLLER])
    @pytest.mark.parametrize(
        ('button', 'restarts'),
        [
            (pygame.CONTROLLER_BUTTON_A, True),
            (pygame.CONTROLLER_BUTTON_START, True),
            (pygame.CONTROLLER_BUTTON_B, False),
        ],
    )
    def test_a_gamepad_starts_a_new_game(self, input_mode, button, restarts, mocker):
        handler, _released_handler = pad_button_handlers(input_mode=input_mode)
        with _running_muncher(input_mode=input_mode) as (game, scene):
            screen = MrMuncherGameOverScene(
                final_score=500,
                high_scores=[{'score': 900, 'level': 2}],
                level_reached=2,
                options=scene.options,
            )
            game.manager.switch_to_scene(screen)
            assert game.manager.active_scene is screen
            pressed = mocker.spy(screen, handler)
            game.run_frame(pad_button(input_mode=input_mode, button=button, pressed=True))
            assert pressed.call_count == 1
            active = required(game.manager.active_scene, what='the active scene')
            assert isinstance(active, MrMuncherScene) is restarts
            assert active is not scene
            # The scene now active draws its first frame
            game.settle(frames=1)


class TestWholeGames:
    """Whole games through the engine's frame loop (the golden harness, fixed 1/60 frames)."""

    def _run(self, manager, *, frames: int, steering=None) -> None:
        for _ in range(frames):
            manager.dt = FRAME_SECONDS
            discard_environment_events()
            if steering is not None:
                for event in steering(manager.active_scene):
                    post_input_event(event)
            manager.run_frame()

    @pytest.mark.draws_frames
    def test_a_cleared_level_leads_to_the_next(self):
        with golden_game(scene_class=MrMuncherScene, random_seed=TEST_SEED) as manager:
            first = manager.active_scene
            assert isinstance(first, MrMuncherScene)
            _eat_all_but(first, (12, 18))
            self._run(manager, frames=round((INTRO_READY_SECONDS + 3.4) * 60))
            second = manager.active_scene
            assert isinstance(second, MrMuncherScene)
            assert second.settings.level == 2
            assert second.phase is Phase.READY
            assert second.score == first.score
            assert second.message_shown[0] == 'REEL 2'

    @pytest.mark.draws_frames
    def test_a_game_over_leads_to_a_new_game(self):
        with golden_game(scene_class=MrMuncherScene, random_seed=TEST_SEED) as manager:
            last_life = MrMuncherScene(options=manager.OPTIONS, progress=GameProgress(lives=1))
            manager.switch_to_scene(last_life)
            autopilot = Autopilot(seek_capture_after_seconds=0.0)

            def steering(scene):
                """Steer by setting the wanted way directly (no keys).

                Returns:
                    No events.

                """
                if not isinstance(scene, MrMuncherScene):
                    return []
                direction = autopilot.choose_direction(scene=scene)
                scene.player.wanted_direction = direction
                return []

            self._run(manager, frames=60 * 25, steering=steering)
            game_over = manager.active_scene
            assert isinstance(game_over, MrMuncherGameOverScene)
            post_input_event(press(pygame.K_SPACE))
            post_input_event(release(pygame.K_SPACE))
            self._run(manager, frames=2)
            assert isinstance(manager.active_scene, MrMuncherScene)
            assert manager.active_scene.lives == STARTING_LIVES


def _muncher_background(scene: Scene) -> pygame.Surface:
    """The background a scene shows: Mr. Muncher's flashing maze, or a scene's own.

    Returns:
        The background surface.

    """
    if isinstance(scene, MrMuncherScene):
        return scene.frame_background()
    return default_background(scene)


def _on_the_flashing_maze(scene: Scene) -> bool:
    """Whether the scene is Mr. Muncher showing its flashing maze.

    Returns:
        True on the flashing maze.

    """
    return isinstance(scene, MrMuncherScene) and scene.frame_background() is scene.flash_background


def _compare_with_a_full_repaint() -> contextlib.AbstractContextManager[FullRepaintComparison]:
    """Compare each frame with a full repaint, counting the frames on the flashing maze.

    Returns:
        The comparison's context manager (glitchygames.testing.full_repaint).

    """
    return compare_each_frame_with_a_full_repaint(
        background_of=_muncher_background, buckets={'flashing': _on_the_flashing_maze}
    )


class TestDrawingOnlyWhatChanged:
    """Only what changed is redrawn, and every frame still shows what a full repaint would.

    The maze's sprockets, its pictures and the side panels are still: they are drawn again
    only when they are shown, hidden or swapped. The actors move, so they are drawn every frame.
    """

    @pytest.mark.draws_frames
    def test_in_play_a_still_sprite_is_drawn_again_only_when_it_changed(self, mocker):
        """Each frame in play, a sprite other than an actor is redrawn only if it changed.

        Changed means its picture, place or visibility differs from the frame before: a snack
        blinking, a sprocket eaten, a panel's score redrawn. A sprite marked dirty without a
        change (always dirty, or left dirty while hidden) fails, and so does a frame that
        redraws every sprite. The actors move, so they are redrawn every frame.
        """
        actors = {'Player', 'Muncher'}
        unchanged_but_redrawn: list[str] = []
        redrawn_still_sprites = 0
        last_state: dict[int, tuple[int, tuple[int, int, int, int], bool]] = {}
        original_draw = pygame.sprite.LayeredDirty.draw

        def draw_and_note(group, surface, bgd=None, special_flags=None):
            nonlocal redrawn_still_sprites
            scene = manager.active_scene
            in_play = isinstance(scene, MrMuncherScene) and scene.phase is Phase.PLAYING
            for sprite in group.sprites():
                state = (id(sprite.image), tuple(sprite.rect), bool(sprite.visible))
                before = last_state.get(id(sprite))
                last_state[id(sprite)] = state
                if not in_play or before is None or type(sprite).__name__ in actors:
                    continue
                if sprite.dirty > 0:
                    redrawn_still_sprites += 1
                    if state == before:
                        unchanged_but_redrawn.append(
                            f'{type(sprite).__name__}(dirty={sprite.dirty})'
                        )
            return original_draw(group, surface, bgd, special_flags)

        with golden_game(scene_class=MrMuncherScene, random_seed=TEST_SEED) as manager:
            scene = manager.active_scene
            assert isinstance(scene, MrMuncherScene)
            # Into play, past the first frames (which draw everything once)
            TestWholeGames()._run(manager, frames=round((scene.ready_seconds + 0.5) * 60))
            assert scene.phase is Phase.PLAYING
            mocker.patch.object(pygame.sprite.LayeredDirty, 'draw', draw_and_note)
            TestWholeGames()._run(manager, frames=120)
            assert scene.phase is Phase.PLAYING

        assert unchanged_but_redrawn == []
        assert redrawn_still_sprites > 0  # Snacks blinked: the check saw changes to allow

    @pytest.mark.draws_frames
    def test_every_golden_frame_equals_a_full_repaint(self, mocker):
        """Each frame of the golden, drawn as the game draws it, equals a full repaint.

        The golden has a catch, whose SCREEN shake must leave nothing stale behind it.
        """
        mocker.patch('pygame.quit')
        mocker.patch('pygame.display.quit')
        mocker.patch.dict(os.environ)  # --headless sets the SDL driver variables
        mocker.patch.object(mr_muncher_game, 'GameEngine', GoldenTraceEngine)
        GoldenTraceSceneManager.install()
        try:
            with (
                _compare_with_a_full_repaint() as comparison,
                command_line([
                    '--log-level',
                    'warning',
                    '--replay-trace',
                    str(GOLDEN_REPLAY_PATH),
                    '--headless',
                ]),
                pytest.raises(SystemExit) as exit_info,
            ):
                mr_muncher_game.main()
        finally:
            pygame.event.clear()
            GoldenTraceSceneManager.uninstall()

        assert exit_info.value.code == ExitCode.SUCCESS
        assert comparison.compared > 1000
        assert comparison.shaken > 0

    @pytest.mark.draws_frames
    def test_a_cleared_level_flashing_equals_a_full_repaint(self):
        """Each frame of a level's end, the maze flashing, equals a full repaint."""
        with (
            golden_game(scene_class=MrMuncherScene, random_seed=TEST_SEED) as manager,
            _compare_with_a_full_repaint() as comparison,
        ):
            first = manager.active_scene
            assert isinstance(first, MrMuncherScene)
            _eat_all_but(first, (12, 18))
            TestWholeGames()._run(manager, frames=round((INTRO_READY_SECONDS + 3.4) * 60))
            assert manager.active_scene is not first  # The next reel began

        # The maze flashed on and off: both backgrounds drawn several times
        flashing = comparison.bucket_counts['flashing']
        assert flashing > 1
        assert comparison.compared - flashing > 1

    @pytest.mark.draws_frames
    def test_the_frames_after_a_pause_equal_a_full_repaint(self):
        """After the pause screen drew over the game, the resumed game's frames are whole."""
        with (
            golden_game(scene_class=MrMuncherScene, random_seed=TEST_SEED) as manager,
            _compare_with_a_full_repaint() as comparison,
        ):
            scene = manager.active_scene
            assert isinstance(scene, MrMuncherScene)
            TestWholeGames()._run(manager, frames=round((scene.ready_seconds + 0.5) * 60))
            post_input_event(press(pygame.K_p))
            post_input_event(release(pygame.K_p))
            TestWholeGames()._run(manager, frames=10)
            assert isinstance(manager.active_scene, PauseScene)
            post_input_event(press(pygame.K_SPACE))
            post_input_event(release(pygame.K_SPACE))
            TestWholeGames()._run(manager, frames=10)
            assert manager.active_scene is scene

        assert comparison.after_a_gap == 1


def test_the_package_runs_the_games_main():
    """``uv run mr-muncher`` (the package's main) is the game module's main."""
    assert mr_muncher.main is mr_muncher_game.main


@pytest.mark.draws_frames
def test_main_runs_the_game_through_the_engine(mocker, capsys):
    """main() starts Mr. Muncher in the engine: here a headless replay of the golden run.

    GoldenTraceEngine is the GameEngine without the SCALED display flag, which SDL's dummy
    video driver cannot honour; pygame.quit is patched because later tests on this worker
    need pygame (as tests/replay/replay_helpers.replay_through_engine does).
    """
    mocker.patch('pygame.quit')
    mocker.patch('pygame.display.quit')
    mocker.patch.dict(os.environ)  # --headless sets the SDL driver variables
    mocker.patch.object(mr_muncher_game, 'GameEngine', GoldenTraceEngine)
    GoldenTraceSceneManager.install()
    try:
        with (
            command_line([
                '--log-level',
                'warning',
                '--replay-trace',
                str(GOLDEN_REPLAY_PATH),
                '--headless',
            ]),
            pytest.raises(SystemExit) as exit_info,
        ):
            mr_muncher_game.main()
    finally:
        pygame.event.clear()
        GoldenTraceSceneManager.uninstall()

    assert exit_info.value.code == ExitCode.SUCCESS
    assert 'Replay matched' in capsys.readouterr().out


def test_building_a_level_compiles_nothing_the_game_did_not_declare(save_directory):
    """Every sound a level asks for is in MrMuncherScene.SOUNDS, compiled when the game starts."""
    from glitchygames.audio.startup import StartupSounds
    from glitchygames.scenes import SceneManager

    audio = SceneManager().audio
    StartupSounds(audio=audio, sources=MrMuncherScene.SOUNDS).finish()
    declared = audio.sounds.statistics().compiles

    MrMuncherScene(options={'input_mode': 'joystick'})

    assert audio.sounds.statistics().compiles == declared


def test_the_projector_is_a_live_instrument_the_game_declares():
    """Noise, low-passed and fluttering; cutoff and flutter move them one to one."""
    from glitchygames.audio.live_controls import Route
    from mr_muncher import sounds as mr_muncher_sounds

    projector = mr_muncher_sounds.PROJECTOR

    assert projector.live
    assert projector in MrMuncherScene.SOUNDS
    assert projector.routes == (
        Route(source='cutoff', destination='filter.cutoff', output=(300.0, 2000.0)),
        Route(source='flutter', destination='tremolo.rate', output=(8.0, 40.0)),
    )
    assert {name: parameter.range for name, parameter in projector.parameters.items()} == {
        'cutoff': (300.0, 2000.0),
        'flutter': (8.0, 40.0),
    }


def test_the_projector_is_heard_at_its_chosen_volume_when_centred():
    """0.10 on each side, chosen by ear (the owner, 2026-11-25): raised for the centred 3 dB."""
    from glitchygames.audio.voices import constant_power_gains

    left, right = constant_power_gains(pan=0.0, gain=1.0)

    assert mr_muncher_game.PROJECTOR_VOLUME * left == pytest.approx(0.10)
    assert right == pytest.approx(left)


@pytest.mark.expected_log(
    'ERROR',
    'glitchygames.state.high_scores',
    'High score not saved, the saved table was left as it is: The high_scores save holds an inv',
)
@pytest.mark.expected_log(
    'ERROR',
    'glitchygames.state.high_scores',
    'The saved high scores are refused, the best is 0 for now: The high_scores save holds an in',
)
def test_a_refused_high_score_table_still_starts_the_game_and_shows_this_score(caplog):
    """Refused (the default): the best is 0 at start, no save at the end, this game is shown."""
    saves = saves_holding({'scores': [{'score': 50, 'level': 1}, {'score': 40, 'lvl': 2}]})
    scene = object.__new__(mr_muncher_game.MrMuncherScene)
    scene.saves, scene.options, scene.score = saves, {}, 70
    scene.settings = settings_for_level(5)

    with caplog.at_level(logging.ERROR, logger='glitchygames.state.high_scores'):
        best = scene._best_saved_score()
        scene._save_high_score()
        shown = scene._saved_high_scores()

    assert best == 0
    assert shown == [{'score': 70, 'level': 5}]
    assert [call[0] for call in saves.calls] == ['load', 'load', 'load']
    assert len([record for record in caplog.records if record.levelno == logging.ERROR]) == 2


@pytest.mark.draws_frames
def test_p_pauses_and_one_escape_asks_to_quit_once(mocker):
    """P pauses and asks for no quit; on the pause screen, one Esc asks to quit once.

    The game pauses on P, never Esc (the owner, 2026-12-19). Each half of each press counts
    (``RunningGame.quits_asked_for_by``): the pause screen quits on Esc's press and keeps its
    release (bugs/2026-12-19-escape-on-the-pause-or-game-over-screen-asks-to-quit-twice.md).
    """
    with _running_muncher() as (game, _scene):
        releases = mocker.spy(PauseScene, 'on_key_up_event')

        if not isinstance(game.manager.active_scene, MrMuncherScene):
            pytest.fail(f'The maze is not up: {game.manager.active_scene}')

        assert game.quits_asked_for_by(pygame.K_p) == (0, 0)
        # P's release arrived, on the pause screen its press brought up
        assert releases.call_count == 1
        assert isinstance(game.manager.active_scene, PauseScene)

        assert game.quits_asked_for_by(pygame.K_ESCAPE) == (1, 0)
