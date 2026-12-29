"""Tests for the Clockwork Keep example game."""

import argparse
import contextlib
import logging
import math
import os
import types
from pathlib import Path
from typing import TYPE_CHECKING

import pygame
import pytest

from clockwork_keep import game as clockwork_game
from clockwork_keep import sounds as clockwork_sounds
from clockwork_keep.constants import (
    CLOCK_START_SECONDS,
    COG_SILVER_POINTS,
    COG_SIZE,
    ELEVATOR_ASCENT_RUMBLE_LOW,
    ELEVATOR_RIDE_DURATION,
    GRAVITY,
    GROUND_SNAP_TOLERANCE,
    HUD_TEXT_COLOR,
    JUMP_VELOCITY,
    JUMP_VELOCITY_RUNNING,
    LAYER_HUD,
    LAYER_TERRAIN,
    MAX_FALL_SPEED,
    PIT_DEATH_THRESHOLD,
    PLAYER_WIDTH,
    PLAYFIELD_LEFT,
    PLAYFIELD_RIGHT,
)
from clockwork_keep.drawing import (
    COG_TOOTH_STEP,
    PLATFORM_THEMES,
    TINKER_RUNNING_POSES,
    clock_hand_angles,
    draw_cog_collectible,
    draw_tinker,
)
from clockwork_keep.game import (
    ELEVATOR_STOP_BOUNCE,
    ELEVATOR_STOP_RATTLE,
    ClockworkKeepScene,
    ClockworkKeepVictoryScene,
    CogCollectible,
)
from clockwork_keep.levels import (
    ALL_FLOORS,
    FLOOR_BOILER_ROOM,
    FLOOR_CLOCK_FACE,
    FLOOR_GEAR_WORKS,
)
from clockwork_keep.player import Tinker
from clockwork_keep.sprite_art import fitted_surface, load_static_surface
from clockwork_keep.terrain import Elevator, MovingGear, Platform
from glitchygames.audio.exceptions import AudioUnavailableError
from glitchygames.audio.live import LiveAudio, LiveStream
from glitchygames.camera import FollowAxes, ParallaxLayer
from glitchygames.checks import required
from glitchygames.collision.layers import collision_rect_offset, get_sprite_collision_rect
from glitchygames.display_mode import set_display_mode
from glitchygames.effects.shake import Shake, ShakeStyle, ShakeTarget
from glitchygames.events import (
    KeyEvent,
    WindowEvent,
)
from glitchygames.exit_codes import ExitCode
from glitchygames.fonts import FontManager
from glitchygames.fonts.font_manager import bundled_font, bundled_font_path
from glitchygames.input.input_devices import InputMode
from glitchygames.pixel_snap import PixelSnapMode, snap_to_pixel
from glitchygames.recording import post_input_event
from glitchygames.replay.tools.golden_traces import (
    GoldenTraceEngine,
    GoldenTraceSceneManager,
    command_line,
    golden_game,
    press,
    release,
)
from glitchygames.scenes.builtin_scenes.game_over_scene import GameOverScene
from glitchygames.scenes.builtin_scenes.pause_scene import PauseScene
from glitchygames.sprites.hud_label import HudLabel
from glitchygames.state import DiskSaveManager
from glitchygames.testing.keys import qwerty_scancode
from glitchygames.transitions import FadeTransition
from glitchygames.world import CoordinateSpace, position_world_sprites
from tests.input.stand_in_devices import STAND_IN_PAD
from tests.mock_support import recorded_mock
from tests.running_game_support import (
    FOREIGN_SPRITE_SIZE,
    GHOST_SECOND_SAMPLE_SECONDS,
    GHOST_SECOND_SAMPLE_WORLD_X,
    RunningGame,
    add_a_remover_and_its_victim,
    add_sprites_without_engine_hooks,
    look_after_each_logic,
    pad_button,
    running_game,
)
from tests.state.recording_saves import saves_holding

if TYPE_CHECKING:
    from collections.abc import Generator

    from pytest_mock import MockType

FRAME_TIME = 1.0 / 60.0
# A ride's frames, with some to spare, and the frames 0.5 s and 3.5 s into it
ELEVATOR_RIDE_FRAME_LIMIT = round(ELEVATOR_RIDE_DURATION / FRAME_TIME) + 60
ELEVATOR_EARLY_FRAME = 30
ELEVATOR_LATE_FRAME = 210
SCREEN_SIZE = (800, 480)
# How long the held-key tests hold a key: 4 seconds, about 100 of SDL's repeats
HELD_KEY_FRAMES = 240
WORLD_SPRITE_CLASSES = (Tinker, Platform, Elevator, MovingGear, CogCollectible)


@pytest.fixture
def clockwork_scene(mocker) -> Generator[ClockworkKeepScene]:
    """A floor-0 scene, transition_to recorded instead of performed; its live voices released after.

    Yields:
        The scene.
    """
    if not pygame.get_init():
        pygame.init()
    if pygame.display.get_surface() is None:
        set_display_mode(size=(800, 480))
    scene = ClockworkKeepScene(options={'input_mode': 'joystick'})
    mocker.patch.object(scene, 'transition_to')
    yield scene
    # The game never ends here (SceneManager.terminate releases them in a real run), so the
    # elevator's live rumble a test started is released, as the test harness requires
    scene.scene_manager.release_live_voices()


def _stand_on_first_elevator(scene):
    elevator = scene.elevator_sprites[0]
    scene.player.world_x = elevator.world_x + 5
    scene.player.world_y = elevator.world_y - scene.player.rect.height
    for _ in range(5):
        scene.dt_tick(FRAME_TIME)


@contextlib.contextmanager
def _running_floor(
    *, input_mode: InputMode = InputMode.JOYSTICK
) -> Generator[tuple[RunningGame, ClockworkKeepScene]]:
    """Run floor 0 in the engine's frame harness (1/60 frames), a stand-in pad plugged in.

    Yields:
        The running game and its floor; its live voices are released after.

    """
    with running_game(
        scene_class=ClockworkKeepScene,
        input_mode=input_mode,
        stand_in_devices=(STAND_IN_PAD,),
        frame_seconds=FRAME_TIME,
    ) as (game, scene):
        try:
            yield game, scene
        finally:
            # The harness ends the run without terminate, which releases them in a real run
            scene.scene_manager.release_live_voices()


def _stand_on_the_first_elevator(game, scene):
    """Put the player on the first elevator, then let it settle there for five frames."""
    elevator = scene.elevator_sprites[0]
    scene.player.world_x = elevator.world_x + 5
    scene.player.world_y = elevator.world_y - scene.player.rect.height
    game.settle(frames=5)


class TestElevatorActivation:
    """BUGS.md #24: interact rides the elevator, jump always jumps."""

    @pytest.mark.draws_frames
    def test_interact_rides(self, mocker):
        with _running_floor() as (game, scene):
            transition_to = mocker.spy(scene, 'transition_to')
            _stand_on_the_first_elevator(game, scene)
            game.key_down(pygame.K_w)
            transition_to.assert_not_called()
            game.settle(frames=1)
            transition_to.assert_called_once()

    @pytest.mark.draws_frames
    def test_jump_jumps_and_does_not_ride(self, mocker):
        with _running_floor() as (game, scene):
            transition_to = mocker.spy(scene, 'transition_to')
            _stand_on_the_first_elevator(game, scene)
            game.key_down(pygame.K_SPACE)
            game.settle(frames=1)
            assert scene.player.velocity_y < 0
            transition_to.assert_not_called()

    @pytest.mark.draws_frames
    def test_interact_held_onto_the_elevator_does_not_ride(self, mocker):
        """Only the press rides: interact held from the spawn onto the elevator rides nothing."""
        with _running_floor() as (game, scene):
            transition_to = mocker.spy(scene, 'transition_to')
            game.settle(frames=5)  # Standing at the spawn, far from any elevator
            game.key_down(pygame.K_w)
            # The logic that reads the press runs at the spawn, then the player is carried
            game.settle(frames=1)
            _stand_on_the_first_elevator(game, scene)
            assert scene.actions.is_held('interact')
            assert scene.player.on_ground
            transition_to.assert_not_called()

    def test_jump_while_held_never_rides(self, clockwork_scene: ClockworkKeepScene):
        """Even if on_ground is restored before the check, jump alone never rides."""
        _stand_on_first_elevator(clockwork_scene)
        clockwork_scene.actions.handle_event(
            KeyEvent(
                pygame.KEYDOWN,
                key=pygame.K_SPACE,
                mod=0,
                unicode='',
                scancode=qwerty_scancode(key=pygame.K_SPACE),
            )
        )
        clockwork_scene._check_elevator()
        recorded_mock(clockwork_scene.transition_to).assert_not_called()


@pytest.fixture
def played(clockwork_scene: ClockworkKeepScene, mocker) -> MockType:
    """Record sound-bank plays without rendering audio."""
    return mocker.patch.object(clockwork_scene, 'play_sound')


class TestRecipes:
    """Every Clockwork Keep recipe renders."""

    @pytest.mark.parametrize('recipe', clockwork_sounds.EFFECTS, ids=lambda r: r.name)
    def test_every_recipe_renders(self, recipe):
        samples = recipe.render(sample_rate=44100)
        assert len(samples) > 0
        assert abs(samples).max() == pytest.approx(recipe.peak)


class TestGameplaySounds:
    """Gameplay events play their sounds exactly when they should."""

    @pytest.mark.draws_frames
    def test_jump_plays_once_when_jump_happens(self, mocker):
        with _running_floor() as (game, scene):
            _stand_on_the_first_elevator(game, scene)
            played = mocker.patch.object(scene, 'play_sound')
            pressed = mocker.spy(scene, 'on_key_down_event')
            game.key_down(pygame.K_SPACE)
            game.key_up(pygame.K_SPACE)
            game.key_down(pygame.K_SPACE)  # Airborne now: no second jump
            assert pressed.call_count == 2
            assert [call.args[0] for call in played.call_args_list].count('jump') == 1

    def test_land_plays_once_on_landing(
        self, clockwork_scene: ClockworkKeepScene, played: MockType
    ):
        _stand_on_first_elevator(clockwork_scene)
        played.reset_mock()
        clockwork_scene.player.velocity_y = 0.0
        clockwork_scene.player.world_y -= 40  # Lift into the air
        for _ in range(60):
            clockwork_scene.dt_tick(FRAME_TIME)
        assert [call.args[0] for call in played.call_args_list].count('land') == 1

    def test_first_tick_never_plays_land(
        self, clockwork_scene: ClockworkKeepScene, played: MockType
    ):
        """_start_transition runs one off-screen dt_tick(0.001) on the new scene."""
        clockwork_scene.dt_tick(0.001)
        assert 'land' not in [call.args[0] for call in played.call_args_list]

    def test_respawn_does_not_play_land(
        self, clockwork_scene: ClockworkKeepScene, played: MockType
    ):
        _stand_on_first_elevator(clockwork_scene)
        clockwork_scene.player.world_y -= 40
        clockwork_scene.dt_tick(FRAME_TIME)
        clockwork_scene._respawn_player()
        played.reset_mock()
        for _ in range(60):
            clockwork_scene.tweens.update(FRAME_TIME)
            clockwork_scene.dt_tick(FRAME_TIME)
        # Landing after the respawn tween can play once; the tween's direct on_ground=True can't
        assert [call.args[0] for call in played.call_args_list].count('land') <= 1

    def test_cog_pickup(self, clockwork_scene: ClockworkKeepScene, played: MockType):
        cog = clockwork_scene.collectible_sprites[0]
        clockwork_scene.player.world_x = cog.world_x
        clockwork_scene.player.world_y = cog.world_y
        clockwork_scene._check_collectibles()
        played.assert_any_call('cog_pickup')

    def test_death_with_lives_left(self, clockwork_scene: ClockworkKeepScene, played: MockType):
        clockwork_scene.player.lives = 2
        clockwork_scene._player_die()
        played.assert_any_call('death')

    def test_game_over_on_last_life(
        self, clockwork_scene: ClockworkKeepScene, played: MockType, mocker
    ):
        mocker.patch.object(clockwork_scene, '_save_high_score')
        mocker.patch.object(clockwork_scene, '_load_high_scores', return_value=[])
        clockwork_scene.player.lives = 1
        clockwork_scene._player_die()
        played.assert_any_call('game_over')

    def test_game_over_clears_screen_shake(
        self, clockwork_scene: ClockworkKeepScene, played: MockType, mocker
    ):
        """Spec revision 3: the game-over fade starts with no shake running."""
        mocker.patch.object(clockwork_scene, '_save_high_score')
        mocker.patch.object(clockwork_scene, '_load_high_scores', return_value=[])
        clockwork_scene.shake(
            Shake(style=ShakeStyle.NOISE, strength=5.0, duration=5.0, frequency=5.0),
            targets=ShakeTarget.SCREEN,
        )
        assert clockwork_scene.scene_manager.screen_shake.is_active
        clockwork_scene.player.lives = 1
        clockwork_scene._player_die()
        assert not clockwork_scene.scene_manager.screen_shake.is_active

    def test_setup_keeps_explicit_zero_target_fps_uncapped(
        self, clockwork_scene: ClockworkKeepScene
    ):
        clockwork_scene.target_fps = 0
        clockwork_scene.setup()
        assert math.isclose(clockwork_scene.target_fps, 0.0, abs_tol=1e-9)

    def test_every_effect_is_compiled_when_the_floor_is_built(
        self, clockwork_scene: ClockworkKeepScene
    ):
        """Each effect is the library's sound, compiled before the floor runs, at its volume.

        Compiled up front so the elevator clank never compiles on the slam frame.
        """
        audio = clockwork_scene.scene_manager.audio
        for effect in clockwork_sounds.EFFECTS:
            sound = clockwork_scene.sounds[effect.name]
            assert sound is audio.sound(effect)
            assert sound.is_compiled
            assert sound.playback_defaults.volume == effect.volume

    def test_play_sound_plays_the_named_effect(self, clockwork_scene: ClockworkKeepScene, mocker):
        play = mocker.patch.object(clockwork_scene.sounds['jump'], 'play')

        clockwork_scene.play_sound('jump')

        play.assert_called_once_with()


def _ride_the_first_elevator(game, scene):
    """Press interact on the first elevator, then run the frame whose logic asks for the ride.

    transition_to is recorded (the ``riding_floor`` fixture), so no frame runs the ride: the
    test drives the transition it is handed. The voice pool stops the motor of a ride no frame
    runs, so a test of the motor rides for real (test_motor_follows_car_speed_...).

    Returns:
        The ride's transition.

    """
    _stand_on_the_first_elevator(game, scene)
    game.key_down(pygame.K_w)
    game.settle(frames=1)
    return scene.transition_to.call_args.args[1]


@pytest.fixture
def riding_floor(mocker) -> Generator[tuple[RunningGame, ClockworkKeepScene]]:
    """Floor 0 running, its transition_to recorded instead of performed.

    Yields:
        The running game and its floor.

    """
    with _running_floor() as (game, scene):
        mocker.patch.object(scene, 'transition_to')
        yield game, scene


class TestElevatorRide:
    """The elevator motor, arrival shake and camera hook."""

    @pytest.mark.draws_frames
    def test_motor_follows_car_speed_then_arrival_shakes_and_stops(self, mocker):
        """A real ride, frame by frame: the motor speeds up, then is cut as the car lands."""
        with _running_floor() as (game, clockwork_scene):
            played = mocker.patch.object(clockwork_scene, 'play_sound')
            clockwork_scene.scene_manager._live_audio = LiveAudio(channel_indices=(0,))
            screen_shake = mocker.spy(clockwork_scene.scene_manager.screen_shake, 'add')
            transition_to = mocker.spy(clockwork_scene, 'transition_to')
            _stand_on_the_first_elevator(game, clockwork_scene)
            game.key_down(pygame.K_w)
            game.settle(frames=1)
            transition_to.assert_called_once()
            next_floor = transition_to.call_args.args[0]
            motor = clockwork_scene._elevator_motor
            assert motor is not None

            # Each frame of the ride: the ride owns the motor, which plays on behind the
            # next floor until the car lands
            speeds = []
            for _ in range(ELEVATOR_RIDE_FRAME_LIMIT):
                if clockwork_scene._elevator_motor is None:
                    break
                assert motor.is_playing
                speeds.append(motor.parameter_values['speed'])
                game.settle(frames=1)

            # 0.5 s in, then 3.5 s in: accelerating into the stop
            assert len(speeds) > ELEVATOR_LATE_FRAME
            assert speeds[ELEVATOR_EARLY_FRAME] < speeds[ELEVATOR_LATE_FRAME]
            assert not motor.is_playing  # cut as the car lands, queued chunk and all
            assert clockwork_scene._elevator_motor is None
            assert game.manager.active_scene is next_floor
            played.assert_any_call('elevator_clank')
            shakes = [call.args[0] for call in screen_shake.call_args_list]
            assert [shake.style for shake in shakes] == [ShakeStyle.BOUNCE, ShakeStyle.NOISE]
            assert all(shake.rumble is not None for shake in shakes)

    @pytest.mark.draws_frames
    def test_ride_without_free_voice_is_silent_not_fatal(
        self, riding_floor: tuple[RunningGame, ClockworkKeepScene], mocker
    ):
        """Review focus 2: --live-voice-pool 0 or a full pool still rides."""
        game, clockwork_scene = riding_floor
        played = mocker.patch.object(clockwork_scene, 'play_sound')
        clockwork_scene.scene_manager._live_audio = LiveAudio(channel_indices=())
        transition = _ride_the_first_elevator(game, clockwork_scene)
        transition.start(pygame.Surface((800, 480)), pygame.Surface((800, 480)))
        assert transition.update(5.0) is True
        played.assert_any_call('elevator_clank')

    @pytest.mark.draws_frames
    def test_ride_with_unavailable_audio_is_silent_not_fatal(
        self, riding_floor: tuple[RunningGame, ClockworkKeepScene], mocker
    ):
        game, clockwork_scene = riding_floor
        played = mocker.patch.object(clockwork_scene, 'play_sound')
        clockwork_scene.scene_manager._live_audio = LiveAudio(channel_indices=(0,))
        mocker.patch.object(LiveStream, 'start', side_effect=AudioUnavailableError('no mixer'))
        transition = _ride_the_first_elevator(game, clockwork_scene)
        transition.start(pygame.Surface((800, 480)), pygame.Surface((800, 480)))
        assert transition.update(5.0) is True
        played.assert_any_call('elevator_clank')

    def test_engine_positions_platforms_from_the_camera(self, clockwork_scene: ClockworkKeepScene):
        """The engine's positioning step places the floor's world sprites (no game loop)."""
        clockwork_scene.camera.world_y = 37.0
        position_world_sprites(
            sprites=clockwork_scene.all_sprites,
            camera=clockwork_scene.camera,
            screen_size=SCREEN_SIZE,
        )
        platform = clockwork_scene.platform_sprites[0]
        mode = PixelSnapMode.NEAREST_HALF_UP
        assert platform.rect.y == snap_to_pixel(platform.world_y, mode) - 37


class TestElevatorRumble:
    """Sustained ascent rumble and the stronger, absolute stop rumble."""

    @pytest.mark.draws_frames
    def test_sustained_low_level_rises_with_speed_and_is_capped(
        self, riding_floor: tuple[RunningGame, ClockworkKeepScene]
    ):
        game, clockwork_scene = riding_floor
        clockwork_scene.scene_manager._live_audio = LiveAudio(channel_indices=(0,))
        transition = _ride_the_first_elevator(game, clockwork_scene)
        rumble = clockwork_scene.scene_manager.rumble
        transition.start(pygame.Surface((800, 480)), pygame.Surface((800, 480)))
        transition.update(0.5)
        early_level = rumble.sustained_levels[0]
        transition.update(3.0)
        late_level = rumble.sustained_levels[0]
        assert 0.0 < early_level < late_level <= ELEVATOR_ASCENT_RUMBLE_LOW

    @pytest.mark.draws_frames
    def test_arrival_clears_sustained_rumble(
        self, riding_floor: tuple[RunningGame, ClockworkKeepScene], mocker
    ):
        game, clockwork_scene = riding_floor
        mocker.patch.object(clockwork_scene, 'play_sound')
        transition = _ride_the_first_elevator(game, clockwork_scene)
        transition.start(pygame.Surface((800, 480)), pygame.Surface((800, 480)))
        transition.update(3.0)
        assert clockwork_scene.scene_manager.rumble.sustained_levels[0] > 0.0
        transition.update(2.0)  # Arrives
        assert clockwork_scene.scene_manager.rumble.sustained_levels == (0.0, 0.0)

    @pytest.mark.draws_frames
    def test_ride_without_free_voice_still_rumbles(
        self, riding_floor: tuple[RunningGame, ClockworkKeepScene]
    ):
        game, clockwork_scene = riding_floor
        clockwork_scene.scene_manager._live_audio = LiveAudio(channel_indices=())
        transition = _ride_the_first_elevator(game, clockwork_scene)
        transition.start(pygame.Surface((800, 480)), pygame.Surface((800, 480)))
        transition.update(3.0)
        assert clockwork_scene.scene_manager.rumble.sustained_levels[0] > 0.0

    def test_stop_shakes_rumble_in_absolute_terms(self):
        for stop_shake in (ELEVATOR_STOP_BOUNCE, ELEVATOR_STOP_RATTLE):
            assert stop_shake.rumble is not None
            assert stop_shake.rumble.scale_with_strength is False
        bounce_rumble = required(ELEVATOR_STOP_BOUNCE.rumble, what="the bounce's rumble")
        assert bounce_rumble.low_frequency == 1.0


class TestFloorThreeClock:
    """The floor-3 clock: smooth sweep hands driven by game time."""

    def test_hand_angles_at_start_time(self):
        hour, minute, second = clock_hand_angles(CLOCK_START_SECONDS)
        assert second == pytest.approx(0.0)
        assert minute == pytest.approx(2 * math.pi * 58 / 60)
        assert hour == pytest.approx(2 * math.pi * (11 + 58 / 60) / 12)

    def test_second_hand_sweeps_half_turn_after_thirty_seconds(self):
        _hour, _minute, second = clock_hand_angles(CLOCK_START_SECONDS + 30.0)
        assert second == pytest.approx(math.pi)

    def test_second_hand_wraps_at_exactly_sixty_seconds(self):
        _hour, minute_before, _second = clock_hand_angles(CLOCK_START_SECONDS)
        _hour, minute_after, second = clock_hand_angles(CLOCK_START_SECONDS + 60.0)
        assert second == pytest.approx(0.0)
        assert minute_after - minute_before == pytest.approx(2 * math.pi / 60)

    def test_floor_elapsed_time_advances_and_stops_after_game_over(
        self, clockwork_scene: ClockworkKeepScene
    ):
        assert clockwork_scene.floor_elapsed_time == 0.0
        clockwork_scene.dt_tick(0.02)
        assert clockwork_scene.floor_elapsed_time == pytest.approx(0.02)
        clockwork_scene.game_over_triggered = True
        clockwork_scene.dt_tick(0.02)
        assert clockwork_scene.floor_elapsed_time == pytest.approx(0.02)

    def test_floor_caps_its_frame_time_through_the_engine(self):
        """The engine hands dt_tick (and the camera aim) at most 50 ms after a hitch."""
        assert math.isclose(
            required(ClockworkKeepScene.MAX_FRAME_SECONDS, what="the scene's frame cap"), 0.05
        )

    def test_floor_three_scene_renders_a_frame(self, mocker):
        if not pygame.get_init():
            pygame.init()
        if pygame.display.get_surface() is None:
            set_display_mode(size=(800, 480))
        scene = ClockworkKeepScene(floor_index=2, options={'input_mode': 'joystick'})
        scene.dt_tick(FRAME_TIME)
        surface = pygame.Surface((800, 480))
        scene.all_sprites.draw(surface)
        assert scene.floor_elapsed_time == pytest.approx(FRAME_TIME)

    @pytest.mark.parametrize(('floor_index', 'shows_clock'), [(0, False), (1, False), (2, True)])
    def test_only_the_clock_background_is_animated(self, floor_index, shows_clock):
        """The clock layer draws game time, so it redraws every frame; the walls do not."""
        if not pygame.get_init():
            pygame.init()
        if pygame.display.get_surface() is None:
            set_display_mode(size=(800, 480))
        scene = ClockworkKeepScene(floor_index=floor_index, options={'input_mode': 'joystick'})

        background_layers = [
            sprite for sprite in scene.all_sprites if isinstance(sprite, ParallaxLayer)
        ]

        assert [layer.animated for layer in background_layers] == [shows_clock]

    def test_clock_hands_move_on_a_still_camera(self):
        """The clock redraws with the floor's new elapsed time though the camera stood still."""
        if not pygame.get_init():
            pygame.init()
        if pygame.display.get_surface() is None:
            set_display_mode(size=(800, 480))
        scene = ClockworkKeepScene(floor_index=2, options={'input_mode': 'joystick'})
        (clock_layer,) = [
            sprite for sprite in scene.all_sprites if isinstance(sprite, ParallaxLayer)
        ]
        scene.camera.snap_to(target_x=0.0, target_y=200.0)
        pixels_before = pygame.image.tobytes(clock_layer.image, 'RGBA')

        scene.floor_elapsed_time += 15.0  # the second hand turns a quarter
        scene.camera.snap_to(target_x=0.0, target_y=200.0)

        assert pygame.image.tobytes(clock_layer.image, 'RGBA') != pixels_before

    def test_floor_replay_arguments_rebuild_the_floor(self):
        """replay_arguments() are the floor's constructor arguments as it began."""
        if not pygame.get_init():
            pygame.init()
        if pygame.display.get_surface() is None:
            set_display_mode(size=(800, 480))
        scene = ClockworkKeepScene(
            floor_index=2, player_score=1450, player_lives=2, options={'input_mode': 'joystick'}
        )
        # Scoring on the floor does not change how it began
        scene.player.score += 50
        scene.player.lives -= 1

        assert scene.replay_arguments() == {
            'floor_index': 2,
            'player_score': 1450,
            'player_lives': 2,
        }


class TestStartingFloor:
    """--floor picks the first floor; floors built by the game name theirs (BUGS.md #79)."""

    @pytest.fixture(autouse=True)
    def _display(self):
        if not pygame.get_init():
            pygame.init()
        if pygame.display.get_surface() is None:
            set_display_mode(size=(800, 480))

    def test_floor_option_picks_the_first_floor(self):
        """The engine builds the first scene from options alone, so --floor must reach it."""
        scene = ClockworkKeepScene(options={'input_mode': 'joystick', 'floor': 1})
        assert scene.floor_index == 1
        assert scene.replay_arguments()['floor_index'] == 1

    def test_no_floor_option_starts_on_the_boiler_room(self):
        scene = ClockworkKeepScene(options={'input_mode': 'joystick'})
        assert scene.floor_index == 0

    def test_explicit_floor_index_wins_over_the_option(self):
        """The elevator and playback rebuilds name the floor; --floor is only the first one."""
        scene = ClockworkKeepScene(floor_index=2, options={'input_mode': 'joystick', 'floor': 1})
        assert scene.floor_index == 2

    @pytest.mark.parametrize('floor_argument', ['-1', '3'])
    def test_floor_option_out_of_range_is_refused(self, floor_argument, capsys):
        parser = argparse.ArgumentParser()
        ClockworkKeepScene.args(parser)
        with pytest.raises(SystemExit):
            parser.parse_args(['--floor', floor_argument])
        assert f"invalid choice: '{floor_argument}'" in capsys.readouterr().err

    def test_floor_option_in_range_parses(self):
        parser = argparse.ArgumentParser()
        ClockworkKeepScene.args(parser)
        assert parser.parse_args(['--floor', '2']).floor == 2


class TestPlatformSupportUsesHitbox:
    """Platforms support the player by its collision rect (hitbox), not its drawn width.

    The tinker figure leaves a 4 px transparent margin on the left of its 28 px image, so
    the difference shows at a platform's right edge.
    """

    PLATFORM_LEFT = 300.0
    PLATFORM_WIDTH = 200
    PLATFORM_TOP = 300.0

    def _stand_past_platform_right_edge(self, scene, *, hitbox_left):
        """Put the drawn player level with a platform, hitbox left edge at hitbox_left."""
        scene.platform_sprites[:] = [
            types.SimpleNamespace(
                world_x=self.PLATFORM_LEFT,
                world_y=self.PLATFORM_TOP,
                rect=pygame.Rect(0, 0, self.PLATFORM_WIDTH, 12),
            )
        ]
        scene.elevator_sprites[:] = []
        player = scene.player
        player.dt_tick(0.0)  # draws the pose; collision rects trim to its visible pixels
        offset_x, offset_y = collision_rect_offset(player)
        player.world_x = float(hitbox_left - offset_x)
        # Hitbox bottom (the visible feet) level with the platform top
        player.world_y = self.PLATFORM_TOP - (offset_y + get_sprite_collision_rect(player).height)
        player.velocity_y = 0.0
        scene._resolve_ground_collision()
        return player

    def test_only_the_transparent_margin_over_the_platform_does_not_support(
        self, clockwork_scene: ClockworkKeepScene
    ):
        """Hitbox left edge exactly at the platform's right edge: standing on nothing."""
        platform_right = round(self.PLATFORM_LEFT) + self.PLATFORM_WIDTH
        player = self._stand_past_platform_right_edge(clockwork_scene, hitbox_left=platform_right)
        assert get_sprite_collision_rect(player).left == platform_right
        assert player.world_x < platform_right  # the image's transparent margin still overlaps
        assert not player.on_ground

    def test_one_hitbox_pixel_over_the_platform_supports(self, clockwork_scene: ClockworkKeepScene):
        """Hitbox one pixel over the platform: on the ground."""
        platform_right = round(self.PLATFORM_LEFT) + self.PLATFORM_WIDTH
        player = self._stand_past_platform_right_edge(
            clockwork_scene, hitbox_left=platform_right - 1
        )
        assert player.on_ground


class TestHitboxLooseEnds:
    """Side walls, standing height and cog pickups use collision rects (hitboxes)."""

    @staticmethod
    def _drawn_player(scene, *, facing_right=True):
        """Draw the tinker so its collision rect trims to its visible pixels.

        Returns:
            The player.

        """
        player = scene.player
        player.facing_right = facing_right
        player.dt_tick(0.0)  # dt_tick draws the pose
        return player

    def test_left_wall_stops_the_hitbox_not_the_image(self, clockwork_scene: ClockworkKeepScene):
        """Facing right the figure has a 4 px transparent left margin; no gap at the wall."""
        player = self._drawn_player(clockwork_scene, facing_right=True)
        player.world_x = float(PLAYFIELD_LEFT - 20)
        player.dt_tick(0.0)
        assert get_sprite_collision_rect(player).left == PLAYFIELD_LEFT

    def test_right_wall_stops_the_hitbox_not_the_image(self, clockwork_scene: ClockworkKeepScene):
        """Facing left the 4 px margin is on the right; no gap at the right wall."""
        player = self._drawn_player(clockwork_scene, facing_right=False)
        player.world_x = float(PLAYFIELD_RIGHT)
        player.dt_tick(0.0)
        assert get_sprite_collision_rect(player).right == PLAYFIELD_RIGHT

    def test_landing_puts_the_visible_feet_on_the_platform(
        self, clockwork_scene: ClockworkKeepScene
    ):
        """The hitbox bottom (the visible feet) rests on the platform top, no 2 px float."""
        scene = clockwork_scene
        platform_top = 300.0
        scene.platform_sprites[:] = [
            Platform(
                world_x=300.0,
                world_y=platform_top,
                width=200,
                theme='boiler',
                groups=pygame.sprite.LayeredDirty(),
            )
        ]
        scene.elevator_sprites[:] = []
        player = self._drawn_player(scene)
        _, offset_y = collision_rect_offset(player)
        hitbox_height = get_sprite_collision_rect(player).height
        player.world_x = 350.0
        player.world_y = platform_top - (offset_y + hitbox_height) + 3  # 3 px into the top
        player.velocity_y = 50.0

        scene._resolve_ground_collision()

        assert player.on_ground
        assert get_sprite_collision_rect(player).bottom == round(platform_top)
        visible = player.image.get_bounding_rect()
        assert round(player.world_y) + visible.bottom == round(platform_top)

    def test_cog_touching_only_the_transparent_margin_is_not_picked_up(
        self, clockwork_scene: ClockworkKeepScene, played: MockType
    ):
        """The cog overlaps the image's transparent left margin, not the hitbox."""
        scene = clockwork_scene
        player = self._drawn_player(scene, facing_right=True)
        player.world_x = 400.0
        player.world_y = 200.0
        cog = scene.collectible_sprites[0]
        cog.dt_tick(0.0)
        hitbox = get_sprite_collision_rect(player)
        cog.world_x = float(hitbox.left - cog.rect.width)  # right edge on the hitbox edge
        cog.world_y = float(hitbox.top + 10)
        cog._base_world_y = cog.world_y
        assert round(player.world_x) < round(cog.world_x) + cog.rect.width  # image overlaps

        scene._check_collectibles()

        assert cog in scene.collectible_sprites
        assert all(call.args[0] != 'cog_pickup' for call in played.call_args_list)

    def test_cog_overlapping_the_hitbox_is_picked_up(
        self, clockwork_scene: ClockworkKeepScene, played: MockType
    ):
        """One pixel of hitbox overlap collects the cog, through the collision layers."""
        scene = clockwork_scene
        player = self._drawn_player(scene, facing_right=True)
        player.world_x = 400.0
        player.world_y = 200.0
        cog = scene.collectible_sprites[0]
        cog.dt_tick(0.0)
        hitbox = get_sprite_collision_rect(player)
        cog.world_x = float(hitbox.left - cog.rect.width + 1)
        cog.world_y = float(hitbox.top + 10)
        cog._base_world_y = cog.world_y

        scene._check_collectibles()

        assert cog not in scene.collectible_sprites
        assert cog not in scene.collisions.get_layer('cogs').sprites
        played.assert_any_call('cog_pickup')

    def test_player_and_cogs_are_collision_layers(self, clockwork_scene: ClockworkKeepScene):
        """The overlay shows the same rects the pickups use."""
        assert clockwork_scene.collisions.get_layer('player').sprites == [clockwork_scene.player]
        assert clockwork_scene.collisions.get_layer('cogs').sprites == (
            clockwork_scene.collectible_sprites
        )


def test_two_overlapped_cogs_are_both_collected_in_one_frame(
    clockwork_scene: ClockworkKeepScene, played: MockType
):
    """Collecting one cog (removing it from the layer) must not skip the next one."""
    scene = clockwork_scene
    player = scene.player
    player.dt_tick(0.0)  # dt_tick draws the pose
    player.world_x = 400.0
    player.world_y = 200.0
    hitbox = get_sprite_collision_rect(player)
    first_cog, second_cog = scene.collectible_sprites[:2]
    for cog in (first_cog, second_cog):
        cog.dt_tick(0.0)
        cog.world_x = float(hitbox.left + 2)
        cog.world_y = float(hitbox.top + 10)
        cog._base_world_y = cog.world_y

    scene._check_collectibles()

    assert first_cog not in scene.collectible_sprites
    assert second_cog not in scene.collectible_sprites


class TestEngineWorldSpace:
    """Clockwork Keep's sprites live in world space; the engine aims the camera and places them."""

    @pytest.mark.parametrize('sprite_class', WORLD_SPRITE_CLASSES, ids=lambda cls: cls.__name__)
    def test_world_sprite_classes_declare_world_space(self, sprite_class):
        assert sprite_class.COORDINATE_SPACE is CoordinateSpace.WORLD

    @pytest.mark.parametrize('sprite_class', WORLD_SPRITE_CLASSES, ids=lambda cls: cls.__name__)
    def test_no_sprite_class_positions_itself_from_the_camera(self, sprite_class):
        assert not hasattr(sprite_class, 'apply_camera')

    def test_scene_has_no_camera_loop(self):
        assert 'apply_camera_to_sprites' not in vars(ClockworkKeepScene)

    def test_setup_follows_the_player_on_both_axes(self, clockwork_scene: ClockworkKeepScene):
        clockwork_scene.setup()
        assert clockwork_scene.camera.follow_target is clockwork_scene.player
        assert clockwork_scene.camera.follow_axes is FollowAxes.BOTH

    def test_dt_tick_leaves_the_camera_to_the_engine(self, clockwork_scene: ClockworkKeepScene):
        """The game no longer calls camera.update(); the engine aims the camera."""
        clockwork_scene.camera.begin_frame()
        camera_position = (clockwork_scene.camera.world_x, clockwork_scene.camera.world_y)
        clockwork_scene.dt_tick(FRAME_TIME)
        assert not clockwork_scene.camera.updated_by_game_this_frame
        assert (clockwork_scene.camera.world_x, clockwork_scene.camera.world_y) == camera_position

    def test_camera_aims_at_the_player(self, clockwork_scene: ClockworkKeepScene):
        clockwork_scene.setup()
        player = clockwork_scene.player
        assert clockwork_scene.camera_target() == (player.world_x, player.world_y)

    def test_camera_stops_following_at_game_over(self, clockwork_scene: ClockworkKeepScene, mocker):
        """dt_tick stops after game over, and so does the camera: it follows nothing."""
        mocker.patch.object(clockwork_scene, 'sounds')
        mocker.patch.object(clockwork_scene, '_save_high_score')
        mocker.patch.object(clockwork_scene, '_load_high_scores', return_value=[])
        clockwork_scene.setup()
        clockwork_scene.player.lives = 1
        clockwork_scene._player_die()
        assert clockwork_scene.game_over_triggered
        assert clockwork_scene.camera.follow_target is None
        assert clockwork_scene.camera_target() is None


class TestPoseBeforeCollision:
    """The tinker's pose (its hitbox) is final before collision runs: no one-frame wall lag.

    Each frame runs as the engine runs it: scene logic (dt_tick), then input events, then
    the render phase (the sprite's update()). The hitbox is checked after logic (what
    collision used) and after the render phase (what is drawn and what the debug overlay
    shows).
    """

    @staticmethod
    def _stand_flush_against_wall(game, scene, *, wall, facing_right):
        """Stand the player on the floor with its hitbox flush against a side wall.

        Returns:
            The player.

        """
        player = scene.player
        game.settle(frames=30)  # settle onto the floor
        player.facing_right = facing_right
        player.dt_tick(0.0)
        player.update()
        offset_x, _ = collision_rect_offset(player)
        hitbox_width = get_sprite_collision_rect(player).width
        if wall == 'left':
            player.world_x = float(PLAYFIELD_LEFT - offset_x)
        else:
            player.world_x = float(PLAYFIELD_RIGHT - (offset_x + hitbox_width))
        game.settle(frames=1)
        hitbox = get_sprite_collision_rect(player)
        if wall == 'left':
            assert hitbox.left == PLAYFIELD_LEFT
        else:
            assert hitbox.right == PLAYFIELD_RIGHT
        assert player.on_ground
        return player

    @staticmethod
    def _hitbox_overlaps_a_wall(player):
        hitbox = get_sprite_collision_rect(player)
        return hitbox.left < PLAYFIELD_LEFT or hitbox.right > PLAYFIELD_RIGHT

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('wall', ['left', 'right'])
    @pytest.mark.parametrize('facing_right', [True, False], ids=['facing_right', 'facing_left'])
    @pytest.mark.parametrize('move_key', [pygame.K_LEFT, pygame.K_RIGHT], ids=['left', 'right'])
    def test_turning_and_jumping_at_a_wall_never_puts_the_hitbox_in_it(
        self, mocker, wall, facing_right, move_key
    ):
        with _running_floor() as (game, scene):
            player = self._stand_flush_against_wall(
                game, scene, wall=wall, facing_right=facing_right
            )
            game.key_down(move_key)
            overlapping_frames = []
            on_ground_by_frame = []

            def after_logic():
                on_ground_by_frame.append(player.on_ground)
                if self._hitbox_overlaps_a_wall(player):
                    overlapping_frames.append((len(on_ground_by_frame) - 1, 'collision'))

            look_after_each_logic(scene=scene, mocker=mocker, look=after_logic)
            for frame_number in range(20):
                if frame_number == 0:
                    game.key_down(pygame.K_SPACE)
                else:
                    game.settle(frames=1)
                if self._hitbox_overlaps_a_wall(player):
                    overlapping_frames.append((frame_number, 'drawn'))
            # Jump pressed during frame 0's events: airborne from frame 1's logic on
            assert on_ground_by_frame[0]
            assert not on_ground_by_frame[1]
            assert overlapping_frames == []

    @pytest.mark.draws_frames
    def test_dt_tick_draws_the_pose_collision_uses(self, mocker):
        """The image after dt_tick already shows this frame's facing; update() keeps it."""
        with _running_floor() as (game, scene):
            player = self._stand_flush_against_wall(game, scene, wall='left', facing_right=True)
            game.key_down(pygame.K_LEFT)
            bounds_after_logic = []
            look_after_each_logic(
                scene=scene,
                mocker=mocker,
                look=lambda: bounds_after_logic.append(player.image.get_bounding_rect()),
            )
            game.settle(frames=1)
            assert not player.facing_right
            assert player.image.get_bounding_rect() == bounds_after_logic[0]
            # Facing left: the transparent margin is on the right
            assert bounds_after_logic[0].left == 0


def test_world_shake_on_a_set_up_floor_does_not_warn(
    clockwork_scene: ClockworkKeepScene, mocker, caplog
):
    """The floor's sprites are world sprites: a WORLD shake moves them, so no misuse warning."""
    clockwork_scene.setup()
    mocker.patch.object(clockwork_scene.scene_manager, 'active_scene', clockwork_scene)
    with caplog.at_level(logging.WARNING):
        clockwork_scene.shake(ELEVATOR_STOP_BOUNCE, targets=ShakeTarget.WORLD)
    assert all('WORLD shake on' not in record.getMessage() for record in caplog.records)


def key_at(*, key: int, scancode: int) -> KeyEvent:
    """Return a key press reporting ``key`` at physical position ``scancode`` (another layout).

    Returns:
        The KEYDOWN event.

    """
    return KeyEvent(pygame.KEYDOWN, key=key, scancode=scancode, mod=0, unicode='')


class TestPositionalKeys:
    """Every control is a physical position (scancode bindings), pause and quit included."""

    @pytest.mark.parametrize(
        ('action', 'scancode', 'qwerty_key'),
        [
            ('move_right', pygame.KSCAN_RIGHT, pygame.K_RIGHT),
            ('move_left', pygame.KSCAN_LEFT, pygame.K_LEFT),
            ('jump', pygame.KSCAN_SPACE, pygame.K_SPACE),
            ('jump', pygame.KSCAN_UP, pygame.K_UP),
            ('interact', pygame.KSCAN_W, pygame.K_w),
            ('run', pygame.KSCAN_LSHIFT, pygame.K_LSHIFT),
        ],
    )
    def test_a_positional_control_is_its_position(
        self, clockwork_scene: ClockworkKeepScene, action, scancode, qwerty_key
    ):
        actions = clockwork_scene.actions
        assert actions.get_action(key_at(key=pygame.K_F13, scancode=scancode)) == action
        assert actions.get_action(key_at(key=qwerty_key, scancode=pygame.KSCAN_F13)) is None

    @pytest.mark.parametrize(
        ('action', 'scancode', 'qwerty_key'),
        [('pause', pygame.KSCAN_P, pygame.K_p), ('quit', pygame.KSCAN_Q, pygame.K_q)],
    )
    def test_pause_and_quit_are_positions_too(
        self, clockwork_scene: ClockworkKeepScene, action, scancode, qwerty_key
    ):
        actions = clockwork_scene.actions
        assert actions.get_action(key_at(key=pygame.K_F13, scancode=scancode)) == action
        assert actions.get_action(key_at(key=qwerty_key, scancode=pygame.KSCAN_F13)) is None


class TestMovingGear:
    """The moving gear platform: drawn with teeth, moving on a sine path about its centre."""

    @pytest.fixture(autouse=True)
    def _display(self):
        if not pygame.get_init():
            pygame.init()
        if pygame.display.get_surface() is None:
            set_display_mode(size=SCREEN_SIZE)

    def test_gear_is_drawn_with_teeth_along_its_top_edge(self):
        gear = MovingGear(world_x=100.0, world_y=200.0, groups=pygame.sprite.LayeredDirty())

        assert gear.image.get_size() == (40, 10)
        tile = load_static_surface(sprite_name='moving_gear')
        # A tooth every 8 px (4 px wide, 2 px tall) as the sprite file draws them, the tile
        # repeating across the width; teeth and the gaps between them are different pixels
        for gear_x, gear_y in [(0, 0), (3, 1), (32, 0), (5, 0), (0, 2), (39, 9)]:
            assert tuple(gear.image.get_at((gear_x, gear_y))) == tuple(
                tile.get_at((gear_x % 8, gear_y if gear_y < 3 else gear_y + 6))
            )
        assert tuple(gear.image.get_at((0, 0))) != tuple(gear.image.get_at((5, 0)))
        assert (gear.world_x, gear.world_y) == (100.0, 200.0)

    def test_gear_declares_its_image_fixed_and_never_draws_into_it(self):
        """The declaration holds: 600 frames of moving and collision leave its pixels as drawn.

        The harness's trap (GLITCHYGAMES_CHECK_FIXED_IMAGES) would raise on any change, and the
        gear's hitbox is the visible pixels at its snapped position, measured once.
        """
        gear = MovingGear(
            world_x=100.0, world_y=200.0, groups=pygame.sprite.LayeredDirty(), move_range_x=30.0
        )
        pixels_at_start = pygame.image.tobytes(gear.image, 'RGBA')

        rect = get_sprite_collision_rect(gear)
        for _ in range(600):
            gear.dt_tick(1 / 60)
            rect = get_sprite_collision_rect(gear)

        assert MovingGear.IMAGE_IS_FIXED is True
        assert pygame.image.tobytes(gear.image, 'RGBA') == pixels_at_start
        assert rect.size == gear.image.get_bounding_rect().size

    def test_gear_moves_on_a_sine_path_about_its_centre(self):
        gear = MovingGear(
            world_x=100.0,
            world_y=200.0,
            groups=pygame.sprite.LayeredDirty(),
            move_range_x=30.0,
            move_range_y=10.0,
            speed=2.0,
            size=24,
        )
        assert gear.image.get_size() == (24, 6)

        assert (gear.moved_x, gear.moved_y) == (0.0, 0.0)

        gear.dt_tick(0.25)
        assert gear.world_x == pytest.approx(100.0 + 30.0 * math.sin(0.5))
        assert gear.world_y == pytest.approx(200.0 + 10.0 * math.sin(0.5))
        # How far this tick moved it (from its centre, where it starts)
        assert gear.moved_x == pytest.approx(30.0 * math.sin(0.5))
        assert gear.moved_y == pytest.approx(10.0 * math.sin(0.5))

        # A quarter period after the start (timer * speed = pi / 2): the far end of the range
        gear.dt_tick(math.pi / 4 - 0.25)
        assert gear.world_x == pytest.approx(130.0)
        assert gear.world_y == pytest.approx(210.0)
        assert gear.moved_x == pytest.approx(30.0 - 30.0 * math.sin(0.5))


def _jump_height(*, jump_velocity):
    """Return how high a jump lifts the feet (pixels): v squared over 2g."""
    return jump_velocity**2 / (2.0 * GRAVITY)


class TestStaticTerrainDeclaresItsImageFixed:
    """Platforms and the elevator are drawn once when made: their hitbox is measured once."""

    @staticmethod
    def make_terrain(kind: str):
        """Build one platform or elevator.

        Args:
            kind: 'platform' or 'elevator'.

        Returns:
            The terrain sprite.
        """
        groups = pygame.sprite.LayeredDirty()
        if kind == 'platform':
            return Platform(world_x=100.0, world_y=200.0, width=120, theme='gear', groups=groups)
        return Elevator(world_x=100.0, world_y=200.0, groups=groups)

    @pytest.mark.parametrize('kind', ['platform', 'elevator'])
    def test_terrain_declares_a_fixed_image_and_is_measured_once(self, kind, mocker):
        """Many collision rects measure the image once, and it equals the visible pixels."""
        from glitchygames.sprites import root_sprite

        terrain = self.make_terrain(kind)
        measure_spy = mocker.spy(root_sprite, 'opaque_bounds')

        rects = [get_sprite_collision_rect(terrain) for _ in range(5)]

        assert type(terrain).IMAGE_IS_FIXED is True
        assert measure_spy.call_count == 1
        assert {rect.size for rect in rects} == {terrain.image.get_bounding_rect().size}

    @pytest.mark.parametrize('kind', ['platform', 'elevator'])
    def test_terrain_image_never_changes_over_frames(self, kind):
        """The declaration holds: 600 frames of ticking and collision never touch the pixels."""
        terrain = self.make_terrain(kind)
        pixels_at_start = pygame.image.tobytes(terrain.image, 'RGBA')

        for _ in range(600):
            terrain.dt_tick(1 / 60)
            terrain.update()
            get_sprite_collision_rect(terrain)  # the harness's trap would raise on a change

        assert pygame.image.tobytes(terrain.image, 'RGBA') == pixels_at_start


class TestClockFaceMovingGear:
    """The Clock Face's final approach rides a moving gear platform from the centre step."""

    # Section 5 of FLOOR_CLOCK_FACE (levels.py): the centre step and the last step
    CENTRE_STEP = (320, 470)
    LAST_STEP = (520, 290)

    @pytest.fixture
    def clock_face_scene(self, mocker) -> ClockworkKeepScene:
        """A Clock Face scene with transition_to recorded instead of performed."""
        if not pygame.get_init():
            pygame.init()
        if pygame.display.get_surface() is None:
            set_display_mode(size=SCREEN_SIZE)
        scene = ClockworkKeepScene(floor_index=2, options={'input_mode': 'joystick'})
        mocker.patch.object(scene, 'transition_to')
        return scene

    @pytest.fixture
    def clock_face_played(self, clock_face_scene: ClockworkKeepScene, mocker) -> MockType:
        """Record the Clock Face's sound-bank plays without rendering audio."""
        return mocker.patch.object(clock_face_scene, 'play_sound')

    @pytest.fixture
    def running_clock_face(self, mocker) -> Generator[tuple[RunningGame, ClockworkKeepScene]]:
        """The Clock Face running (floor 0's run switched to it), transition_to recorded.

        Yields:
            The running game and the Clock Face, its sound-bank plays recorded.

        """
        with _running_floor() as (game, floor):
            scene = ClockworkKeepScene(floor_index=2, options=floor.options)
            game.manager.switch_to_scene(scene)
            assert game.manager.active_scene is scene
            mocker.patch.object(scene, 'transition_to')
            mocker.patch.object(scene, 'play_sound')
            try:
                yield game, scene
            finally:
                scene.scene_manager.release_live_voices()

    @staticmethod
    def _platform_at(scene, position):
        (platform,) = [
            platform
            for platform in scene.platform_sprites
            if (platform.world_x, platform.world_y) == position
        ]
        return platform

    @staticmethod
    def _stand_player(scene, *, hitbox_left, surface_top):
        """Stand the drawn player at rest, hitbox left at hitbox_left, feet on surface_top."""
        player = scene.player
        player.dt_tick(0.0)  # draws the pose; collision rects trim to its visible pixels
        offset_x, offset_y = collision_rect_offset(player)
        player.world_x = float(hitbox_left - offset_x)
        player.world_y = surface_top - (offset_y + get_sprite_collision_rect(player).height)
        player.velocity_x = 0.0
        player.velocity_y = 0.0
        player.on_ground = True
        return player

    @staticmethod
    def _feet(player):
        return get_sprite_collision_rect(player).bottom

    def test_only_the_clock_face_has_moving_gears(self):
        """The golden recordings reach floors 0 and 1 only, so their sprites stay unchanged."""
        assert FLOOR_BOILER_ROOM.moving_gears == []
        assert FLOOR_GEAR_WORKS.moving_gears == []
        assert len(FLOOR_CLOCK_FACE.moving_gears) == 1
        assert ALL_FLOORS[2] is FLOOR_CLOCK_FACE

    def test_floor_builds_its_gears_from_the_level_data(self, clock_face_scene: ClockworkKeepScene):
        (gear_data,) = FLOOR_CLOCK_FACE.moving_gears
        (gear,) = clock_face_scene.moving_gear_sprites

        assert isinstance(gear, MovingGear)
        assert gear in clock_face_scene.all_sprites
        assert clock_face_scene.all_sprites.get_layer_of_sprite(gear) == LAYER_TERRAIN
        assert (gear.world_x, gear.world_y) == (gear_data.world_x, gear_data.world_y)
        assert gear.image.get_size() == (gear_data.size, gear_data.size // 4)

        # A quarter period in, the gear is at the right end of its sweep
        clock_face_scene.dt_tick(math.pi / (2.0 * gear_data.speed))
        assert gear.world_x == pytest.approx(gear_data.world_x + gear_data.move_range_x)
        assert gear.world_y == pytest.approx(gear_data.world_y)

    def test_floors_without_gears_build_none(self, clockwork_scene: ClockworkKeepScene):
        assert clockwork_scene.moving_gear_sprites == []
        assert not any(isinstance(sprite, MovingGear) for sprite in clockwork_scene.all_sprites)

    def test_the_route_is_within_a_walking_jump(self):
        """Centre step to gear and gear to last step are each within a walking jump's height.

        The centre step to the last step directly is beyond even a running jump, so the gear
        is the way up; at the right end of its sweep the gear stops just short of the last step.
        """
        (gear_data,) = FLOOR_CLOCK_FACE.moving_gears
        walking_jump = _jump_height(jump_velocity=JUMP_VELOCITY)
        running_jump = _jump_height(jump_velocity=JUMP_VELOCITY_RUNNING)
        centre_step_top = self.CENTRE_STEP[1]
        last_step_left, last_step_top = self.LAST_STEP

        assert centre_step_top - gear_data.world_y < walking_jump
        assert gear_data.world_y - last_step_top < walking_jump
        assert centre_step_top - last_step_top > running_jump
        gear_right_at_its_right_end = gear_data.world_x + gear_data.move_range_x + gear_data.size
        assert 0 < last_step_left - gear_right_at_its_right_end <= gear_data.size // 4
        # The left end of the sweep stays clear of the wall: a rider is never carried into it
        assert gear_data.world_x - gear_data.move_range_x - PLAYFIELD_LEFT >= PLAYER_WIDTH

    def test_a_rider_is_carried_and_stays_on_the_gear(
        self, clock_face_scene: ClockworkKeepScene, clock_face_played: MockType
    ):
        scene = clock_face_scene
        (gear,) = scene.moving_gear_sprites
        player = self._stand_player(
            scene, hitbox_left=round(gear.world_x) + 20, surface_top=gear.world_y
        )
        scene._resolve_ground_collision()
        assert scene.riding_gear is gear
        player_x_from_gear = player.world_x - gear.world_x

        for _ in range(60):
            scene.dt_tick(FRAME_TIME)
            assert player.on_ground
            assert scene.riding_gear is gear
            assert self._feet(player) == get_sprite_collision_rect(gear).top

        # A second's ride moved the gear (and its rider with it) well to the right
        assert gear.world_x > FLOOR_CLOCK_FACE.moving_gears[0].world_x + 100
        assert player.world_x - gear.world_x == pytest.approx(player_x_from_gear)
        # Never left it, so never landed again
        assert [call.args for call in clock_face_played.call_args_list] == []

    @pytest.mark.draws_frames
    def test_jumping_off_leaves_the_gear_behind(
        self, running_clock_face: tuple[RunningGame, ClockworkKeepScene]
    ):
        game, scene = running_clock_face
        (gear,) = scene.moving_gear_sprites
        player = self._stand_player(
            scene, hitbox_left=round(gear.world_x) + 20, surface_top=gear.world_y
        )
        scene._resolve_ground_collision()
        game.settle(frames=1)
        assert scene.riding_gear is gear

        # The press frame's logic carries the rider once more: it takes off from there
        game.key_down(pygame.K_UP)
        player_x_at_takeoff = player.world_x
        game.settle(frames=1)

        assert not player.on_ground
        assert scene.riding_gear is None
        # Standing still in the air: no horizontal input, and the gear no longer carries it
        assert player.world_x == pytest.approx(player_x_at_takeoff)
        assert gear.moved_x != 0.0

    def test_respawning_from_the_gear_rides_nothing(
        self, clock_face_scene: ClockworkKeepScene, clock_face_played: MockType
    ):
        scene = clock_face_scene
        (gear,) = scene.moving_gear_sprites
        self._stand_player(scene, hitbox_left=round(gear.world_x) + 20, surface_top=gear.world_y)
        scene._resolve_ground_collision()
        scene._respawn_player()

        for _ in range(30):  # the 0.2 s fade out, then the move to the spawn point
            scene.dt_tick(FRAME_TIME)

        assert scene.riding_gear is None
        assert not scene.player.is_respawning

    @pytest.mark.draws_frames
    def test_climbing_the_final_approach_on_the_gear(
        self, running_clock_face: tuple[RunningGame, ClockworkKeepScene]
    ):
        """Centre step, hop onto the gear, ride its sweep (the silver cog), hop to the last step."""
        game, scene = running_clock_face
        (gear,) = scene.moving_gear_sprites
        centre_step = self._platform_at(scene, self.CENTRE_STEP)
        last_step = self._platform_at(scene, self.LAST_STEP)
        player = self._stand_player(
            scene, hitbox_left=round(centre_step.world_x) + 110, surface_top=centre_step.world_y
        )
        score_before = player.score

        def run_until(condition, *, most_frames):
            for _ in range(most_frames):
                game.settle(frames=1)
                if condition():
                    return
            pytest.fail('the condition never held')

        # Wait for the gear to turn back at the right end of its sweep, then hop up onto it
        run_until(lambda: gear.moved_x < 0.0, most_frames=120)
        assert self._feet(player) == round(centre_step.world_y)
        game.press_key(pygame.K_UP)
        run_until(lambda: scene.riding_gear is gear, most_frames=60)

        # Ride it to the left end and back to the right end: the silver cog is on the way
        run_until(lambda: gear.moved_x > 0.0, most_frames=240)
        run_until(lambda: gear.moved_x < 0.0, most_frames=240)
        assert scene.riding_gear is gear
        assert player.score == score_before + COG_SILVER_POINTS

        # Hop right onto the last step as the gear pauses
        game.run_frame(press(pygame.K_RIGHT), press(pygame.K_UP), release(pygame.K_UP))
        run_until(lambda: not player.on_ground, most_frames=5)
        run_until(lambda: player.on_ground, most_frames=60)
        game.key_up(pygame.K_RIGHT)

        assert scene.riding_gear is None
        assert self._feet(player) == round(last_step.world_y)
        hitbox = get_sprite_collision_rect(player)
        assert hitbox.right > last_step.world_x
        assert hitbox.left < last_step.world_x + last_step.rect.width

    def test_the_gear_is_drawn_where_the_camera_puts_it(self, clock_face_scene: ClockworkKeepScene):
        scene = clock_face_scene
        (gear,) = scene.moving_gear_sprites
        scene.dt_tick(0.5)  # off its starting point, at a sub-pixel position
        scene.camera.snap_to(target_x=0.0, target_y=gear.world_y - 200.0)
        position_world_sprites(
            sprites=scene.all_sprites, camera=scene.camera, screen_size=SCREEN_SIZE
        )
        screen = pygame.Surface(SCREEN_SIZE, depth=32)
        scene.render(screen)

        gear_left = snap_to_pixel(gear.world_x, PixelSnapMode.NEAREST_HALF_UP) - snap_to_pixel(
            scene.camera.world_x, PixelSnapMode.NEAREST_HALF_UP
        )
        gear_top = snap_to_pixel(gear.world_y, PixelSnapMode.NEAREST_HALF_UP) - snap_to_pixel(
            scene.camera.world_y, PixelSnapMode.NEAREST_HALF_UP
        )
        assert gear.visible
        assert gear.rect.topleft == (gear_left, gear_top)
        tile = load_static_surface(sprite_name='moving_gear')
        tooth_color = tuple(tile.get_at((0, 0)))[:3]
        gap_color = tuple(tile.get_at((5, 0)))[:3]
        gear_width, gear_height = gear.image.get_size()
        # Teeth on its top edge, the gap between them, the sprite's own bottom-right pixel,
        # and nothing just outside it
        assert tuple(screen.get_at((gear_left, gear_top)))[:3] == tooth_color
        assert tuple(screen.get_at((gear_left + 5, gear_top)))[:3] == gap_color
        assert (
            tuple(screen.get_at((gear_left + gear_width - 1, gear_top + gear_height - 1)))[:3]
            == tuple(tile.get_at((7, 15)))[:3]
        )
        assert tuple(screen.get_at((gear_left - 1, gear_top + 5)))[:3] != tooth_color
        assert tuple(screen.get_at((gear_left, gear_top + gear_height)))[:3] != tooth_color


class TestTinkerControls:
    """Tinker's own jump and velocity controls."""

    def test_an_airborne_tinker_does_not_jump_again(self, clockwork_scene: ClockworkKeepScene):
        player = clockwork_scene.player
        player.on_ground = False
        player.velocity_y = 50.0

        player.jump()

        assert player.velocity_y == pytest.approx(50.0)

    def test_velocity_x_is_the_physics_body_velocity(self, clockwork_scene: ClockworkKeepScene):
        player = clockwork_scene.player
        player.velocity_x = 123.0
        assert player.physics.velocity_x == pytest.approx(123.0)

    @pytest.mark.parametrize(('move', 'expected_sign'), [('move_right', 1.0), ('move_left', -1.0)])
    def test_moving_accelerates_the_tinker(
        self, clockwork_scene: ClockworkKeepScene, move, expected_sign
    ):
        player = clockwork_scene.player
        getattr(player, move)(running=True)
        player.physics.tick(0.1)
        assert math.copysign(1.0, player.velocity_x) == expected_sign
        assert player.facing_right is (expected_sign > 0)

        player.stop_horizontal()
        for _ in range(60):
            player.physics.tick(0.1)
        assert player.velocity_x == pytest.approx(0.0)


def test_floor_uses_the_sprite_group_it_is_given(clockwork_scene: ClockworkKeepScene):
    """A floor built with a sprite group draws its sprites in that group."""
    groups = pygame.sprite.LayeredDirty()
    scene = ClockworkKeepScene(options={'input_mode': 'joystick'}, groups=groups)
    assert scene.all_sprites is groups
    assert scene.player in groups


class TestDeathAndHighScores:
    """Falling into the pit, game over, and the saved high scores (real files in tmp_path)."""

    @pytest.fixture
    def saving_scene(self, clockwork_scene: ClockworkKeepScene, tmp_path) -> ClockworkKeepScene:
        clockwork_scene.saves = DiskSaveManager('clockwork-keep', save_dir=tmp_path)
        return clockwork_scene

    def test_falling_below_the_floor_costs_a_life(
        self, clockwork_scene: ClockworkKeepScene, played: MockType
    ):
        lives_before = clockwork_scene.player.lives
        clockwork_scene.player.world_y = float(
            clockwork_scene.floor_data.height + PIT_DEATH_THRESHOLD + 100
        )

        clockwork_scene.dt_tick(FRAME_TIME)

        assert clockwork_scene.player.lives == lives_before - 1
        assert clockwork_scene.player.is_respawning
        played.assert_any_call('death')

    def test_dying_after_game_over_changes_nothing(
        self, clockwork_scene: ClockworkKeepScene, played: MockType
    ):
        clockwork_scene.game_over_triggered = True
        lives_before = clockwork_scene.player.lives

        clockwork_scene._player_die()

        assert clockwork_scene.player.lives == lives_before
        played.assert_not_called()

    def test_first_game_over_saves_its_score_and_shows_it(
        self, saving_scene: ClockworkKeepScene, played: MockType
    ):
        saving_scene.player.score = 250
        saving_scene.player.lives = 1

        saving_scene._player_die()

        expected_scores = [{'score': 250, 'floor': 0}]
        assert saving_scene.saves.load('high_scores') == {'scores': expected_scores}
        (game_over, _transition), _keywords = recorded_mock(saving_scene.transition_to).call_args
        assert isinstance(game_over, GameOverScene)
        assert game_over.final_score == 250
        assert game_over.high_scores == expected_scores

    def test_game_over_keeps_the_ten_best_scores_best_first(
        self, saving_scene: ClockworkKeepScene, played: MockType
    ):
        earlier_scores = [{'score': score, 'floor': 1} for score in range(100, 1100, 100)]
        saving_scene.saves.save('high_scores', {'scores': earlier_scores})
        saving_scene.player.score = 550
        saving_scene.player.lives = 1

        saving_scene._player_die()

        saved_scores = saving_scene.saves.load('high_scores')['scores']
        assert [entry['score'] for entry in saved_scores] == [
            1000,
            900,
            800,
            700,
            600,
            550,
            500,
            400,
            300,
            200,
        ]
        assert {'score': 550, 'floor': 0} in saved_scores

    def test_no_saved_scores_load_as_none(self, saving_scene: ClockworkKeepScene):
        assert saving_scene._load_high_scores() == []


class TestHud:
    """The score, lives and floor name are sprites in the scene's group, on top of everything."""

    def test_before_setup_the_scene_has_no_hud_labels(self, clockwork_scene: ClockworkKeepScene):
        assert clockwork_scene.score_label is None
        assert not [s for s in clockwork_scene.all_sprites if isinstance(s, HudLabel)]

    def test_every_label_is_in_the_bundled_vera_bold_at_16(
        self, clockwork_scene: ClockworkKeepScene
    ):
        """A font with its own hinting measures the same on every platform (PR #328).

        pygame's default font has none, so Windows laid it out a pixel narrower than macOS and
        Linux, and the recordings' HUD sprites differed there.
        """
        clockwork_scene.setup()
        labels = [s for s in clockwork_scene.all_sprites if isinstance(s, HudLabel)]
        assert labels
        for label in labels:
            font = label.style.font
            # The engine's font, scaled by --font-size too (relative): one cached TextFont
            assert font is bundled_font(bold=True, size=16, relative=True)
            assert (font.font.name, font.font.style_name, font.point_size) == (
                'Bitstream Vera Sans',
                'Bold',
                16,
            )

    def test_after_setup_the_labels_are_on_the_top_layer_in_the_huds_order(
        self, clockwork_scene: ClockworkKeepScene
    ):
        clockwork_scene.setup()
        score = clockwork_scene.score_label
        lives = clockwork_scene.lives_label
        floor = clockwork_scene.floor_label
        assert score is not None
        assert lives is not None
        assert floor is not None
        labels = [s for s in clockwork_scene.all_sprites if isinstance(s, HudLabel)]
        assert labels == [score.shadow, score, lives.shadow, lives, floor.shadow, floor]
        assert {clockwork_scene.all_sprites.get_layer_of_sprite(label) for label in labels} == {
            LAYER_HUD
        }
        assert clockwork_scene.all_sprites.get_top_layer() == LAYER_HUD
        assert floor.text == f'Floor: {clockwork_scene.floor_data.name}'

    @pytest.mark.draws_frames
    def test_pausing_and_unpausing_keeps_one_set_of_labels(self):
        """A second set of labels would draw the HUD twice (it once did, on resuming)."""
        with golden_game(scene_class=ClockworkKeepScene, random_seed=1) as manager:
            scene = manager.active_scene
            assert isinstance(scene, ClockworkKeepScene)
            manager.dt = 1 / 60
            manager.run_frame()
            labels = [s for s in scene.all_sprites if isinstance(s, HudLabel)]
            assert labels
            scene.pause()
            for _ in range(2):
                manager.dt = 1 / 60
                manager.run_frame()
            assert isinstance(manager.active_scene, PauseScene)
            scene.unpause()
            manager.dt = 1 / 60
            manager.run_frame()
            assert manager.active_scene is scene
            assert [s for s in scene.all_sprites if isinstance(s, HudLabel)] == labels

    def test_the_floor_name_is_centred_as_before(self, clockwork_scene: ClockworkKeepScene):
        """(screen width - text width) // 2, the shadow a pixel right and down."""
        clockwork_scene.setup()
        floor = clockwork_scene.floor_label
        assert floor is not None
        assert floor.shadow is not None
        floor_x = (clockwork_scene.screen_width - floor.rect.width) // 2
        assert floor.rect.topleft == (floor_x, 10)
        assert floor.shadow.rect.topleft == (floor_x + 1, 11)

    def test_each_frame_shows_that_frames_score_and_lives(
        self, clockwork_scene: ClockworkKeepScene
    ):
        clockwork_scene.setup()
        clockwork_scene.player.score = 4200
        clockwork_scene.player.lives = 2
        clockwork_scene.render(pygame.Surface((800, 480)))
        assert clockwork_scene.score_label is not None
        assert clockwork_scene.lives_label is not None
        assert clockwork_scene.score_label.text == 'Score: 4200'
        assert clockwork_scene.lives_label.text == 'Lives: 2'


class TestPausingAsTheElevatorLeaves:
    """A pause in the frame the ride is asked for: the elevator waits for the resume.

    bugs/2026-12-16-a-pause-in-the-frame-the-game-ends-loses-the-game-over.md
    """

    @staticmethod
    def _run_frame_with(manager, *posted):
        for event in posted:
            post_input_event(event)
        manager.dt = FRAME_TIME
        manager.run_frame()

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        'pausing',
        [
            (press(pygame.K_p), release(pygame.K_p)),
            (pygame.event.Event(pygame.WINDOWFOCUSLOST),),
        ],
        ids=['P', 'the window loses focus'],
    )
    def test_the_pause_shows_and_the_ride_follows_the_resume(self, pausing):
        """The pause was lost: the next floor played on with the player away."""
        with golden_game(scene_class=ClockworkKeepScene, random_seed=1) as manager:
            floor = manager.active_scene
            assert isinstance(floor, ClockworkKeepScene)
            _stand_on_first_elevator(floor)
            # Held now, so the next frame's logic asks for the ride
            self._run_frame_with(manager, press(pygame.K_w))

            self._run_frame_with(manager, *pausing)

            motor = floor._elevator_motor
            assert motor is not None
            assert isinstance(manager.active_scene, PauseScene)
            _next_floor, ride = required(
                floor.change_after_takeover, what='the change kept for after the takeover'
            )
            for _ in range(10):
                self._run_frame_with(manager)
            assert isinstance(manager.active_scene, PauseScene)
            assert motor.is_playing
            assert motor.is_paused
            self._run_frame_with(manager, press(pygame.K_SPACE))
            self._run_frame_with(manager, release(pygame.K_SPACE))
            next_floor = manager.active_scene
            assert isinstance(next_floor, ClockworkKeepScene)
            assert next_floor.floor_index == floor.floor_index + 1
            assert manager._active_transition is ride
            self._run_frame_with(manager)
            assert not motor.is_paused


class TestFloorInput:
    """Pause, quit, focus loss and gamepad input on a floor."""

    def test_losing_window_focus_pauses_through_scene_pause(
        self, clockwork_scene: ClockworkKeepScene, mocker
    ):
        pause = mocker.spy(clockwork_scene, 'pause')
        clockwork_scene.on_window_focus_lost_event(WindowEvent(pygame.WINDOWFOCUSLOST))
        pause.assert_called_once_with()
        assert isinstance(clockwork_scene.next_scene, PauseScene)

    def test_losing_window_focus_after_game_over_does_not_pause(
        self, clockwork_scene: ClockworkKeepScene
    ):
        clockwork_scene.game_over_triggered = True
        clockwork_scene.on_window_focus_lost_event(WindowEvent(pygame.WINDOWFOCUSLOST))
        assert clockwork_scene.next_scene is None

    @pytest.mark.draws_frames
    def test_the_pause_key_pauses_through_scene_pause(self, mocker):
        """P pauses: the pause screen is active after the frame."""
        with _running_floor() as (game, scene):
            pause = mocker.spy(scene, 'pause')
            game.key_down(pygame.K_p)
            pause.assert_called_once_with()
            assert isinstance(game.manager.active_scene, PauseScene)
            # The pause screen draws its first frame
            game.settle(frames=1)

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('with_repeats', [True, False], ids=['repeats', 'no repeats'])
    def test_a_held_jump_key_jumps_once(self, with_repeats):
        """Up held for 4 seconds jumps once, with SDL's key repeat on or off.

        bugs/2026-12-19-a-held-key-repeats-its-action.md: each repeat was a new jump, so a held
        Up took off again on every landing (6 takeoffs in 240 frames). The Tinker lands during
        the hold, so a repeat could jump again.
        """
        with _running_floor() as (game, scene):
            game.settle(frames=60)  # onto the ground at the spawn
            player = scene.player
            assert player.on_ground
            takeoffs: list[int] = []
            landings: list[int] = []
            was_on_ground = player.on_ground

            def note_takeoffs_and_landings(frame: int) -> None:
                nonlocal was_on_ground
                if was_on_ground and not player.on_ground:
                    takeoffs.append(frame)
                if not was_on_ground and player.on_ground:
                    landings.append(frame)
                was_on_ground = player.on_ground

            game.hold_key(
                pygame.K_UP,
                frames=HELD_KEY_FRAMES,
                with_repeats=with_repeats,
                after_each_frame=note_takeoffs_and_landings,
            )
            assert takeoffs == [0]
            assert landings, 'the Tinker never landed during the hold'

    @pytest.mark.draws_frames
    def test_a_held_pause_key_pauses_once(self, mocker):
        """P held for 4 seconds with SDL's key repeat on: one pause.

        A guard, not a test of ActionMap: the pause screen is active from P's press on, so P's
        repeats reach the pause screen, never the game's map. The test that can fail is
        ``test_p_held_through_the_resume_does_not_pause_again``.
        """
        with _running_floor() as (game, scene):
            pause = mocker.spy(scene, 'pause')
            game.hold_key(pygame.K_p, frames=HELD_KEY_FRAMES)
            pause.assert_called_once_with()
            assert isinstance(game.manager.active_scene, PauseScene)

    @pytest.mark.draws_frames
    def test_p_held_through_the_resume_does_not_pause_again(self, mocker):
        """P held, Space resumes, P's repeats then reach the game: no second pause.

        bugs/2026-12-19-a-held-key-repeats-its-action.md: a repeat named 'pause' as a press did,
        so the game paused again on P's first repeat after the resume.
        """
        with _running_floor() as (game, scene):
            pause = mocker.spy(scene, 'pause')
            game.key_down(pygame.K_p)
            game.settle(frames=2)
            game.key_down(pygame.K_p)  # SDL's repeat of the held P, on the pause screen
            game.key_down(pygame.K_SPACE)
            game.key_up(pygame.K_SPACE)  # the pause screen resumes on Space's release
            assert game.manager.active_scene is scene
            for _ in range(3):
                game.key_down(pygame.K_p)  # P's repeats, now the game's
            game.key_up(pygame.K_p)
            game.settle(frames=2)
            pause.assert_called_once_with()
            assert game.manager.active_scene is scene

    @pytest.mark.draws_frames
    def test_escape_does_not_pause(self, mocker):
        """Esc neither pauses nor quits: the pause screen quits on Esc (the owner, 2026-12-19).

        A player pressing Esc twice must not be paused, then quit. Esc's press and release each
        run a frame through the engine; Esc does nothing on a floor.
        """
        with _running_floor() as (game, scene):
            pause = mocker.spy(scene, 'pause')
            game.key_down(pygame.K_ESCAPE)
            game.key_up(pygame.K_ESCAPE)
            pause.assert_not_called()
            assert game.manager.active_scene is scene
            assert not game.manager.quit_requested

    @pytest.mark.draws_frames
    def test_the_quit_key_ends_the_run(self):
        """Through the engine's frame loop (next_scene = None never ended it)."""
        with golden_game(scene_class=ClockworkKeepScene, random_seed=1) as manager:
            post_input_event(press(pygame.K_q))
            post_input_event(release(pygame.K_q))
            for _ in range(3):
                manager.dt = 1 / 60
                manager.run_frame()
            assert manager.quit_requested

    @pytest.mark.draws_frames
    def test_a_held_quit_key_asks_to_quit_once(self, mocker):
        """Q held, with key repeat on: one QUIT for its press, none for SDL's repeats of it.

        A repeat is a press of a key already down, each here in a frame of its own; a QUIT posted
        reaches the scene manager a frame later
        (bugs/2026-12-19-holding-esc-on-the-pause-screen-asks-to-quit-on-every-repeat.md).
        """
        with golden_game(scene_class=ClockworkKeepScene, random_seed=1) as manager:
            quit_events = mocker.spy(manager, 'on_quit_event')
            for event in (press(pygame.K_q), press(pygame.K_q), press(pygame.K_q), None):
                if event is not None:
                    post_input_event(event)
                manager.dt = 1 / 60
                manager.run_frame()
            assert quit_events.call_count == 1

    @pytest.mark.draws_frames
    def test_an_unbound_key_goes_to_the_scene_and_changes_nothing(self, mocker):
        with _running_floor() as (game, scene):
            game.settle(frames=5)  # standing at the spawn
            pressed = mocker.spy(scene, 'on_key_down_event')
            game.key_down(pygame.K_F13)
            assert pressed.call_count == 1
            assert game.manager.active_scene is scene
            assert scene.next_scene is None
            assert scene.player.velocity_y == pytest.approx(0.0)

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('input_mode', [InputMode.JOYSTICK, InputMode.CONTROLLER])
    def test_the_interact_button_is_held_and_does_not_jump(self, input_mode):
        with _running_floor(input_mode=input_mode) as (game, scene):
            _stand_on_the_first_elevator(game, scene)
            game.run_frame(
                pad_button(input_mode=input_mode, button=pygame.CONTROLLER_BUTTON_Y, pressed=True)
            )
            assert scene.actions.is_held('interact')
            assert scene.player.velocity_y >= 0

    @pytest.mark.draws_frames
    def test_interact_away_from_the_elevators_does_not_ride(self, mocker):
        with _running_floor() as (game, scene):
            transition_to = mocker.spy(scene, 'transition_to')
            game.settle(frames=5)  # Standing at the spawn, far from any elevator
            assert scene.player.on_ground
            game.key_down(pygame.K_w)
            game.settle(frames=1)
            assert scene.actions.is_held('interact')
            transition_to.assert_not_called()
            game.key_up(pygame.K_w)
            assert not scene.actions.is_held('interact')

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('input_mode', [InputMode.JOYSTICK, InputMode.CONTROLLER])
    def test_button_a_jumps_and_its_release_lets_go(self, input_mode, mocker):
        with _running_floor(input_mode=input_mode) as (game, scene):
            played = mocker.patch.object(scene, 'play_sound')
            _stand_on_the_first_elevator(game, scene)
            button = pygame.CONTROLLER_BUTTON_A

            game.run_frame(pad_button(input_mode=input_mode, button=button, pressed=True))
            assert scene.player.velocity_y < 0
            assert scene.actions.is_held('jump')
            played.assert_any_call('jump')

            game.run_frame(pad_button(input_mode=input_mode, button=button, pressed=False))
            assert not scene.actions.is_held('jump')

    @pytest.mark.draws_frames
    def test_joystick_axis_motion_moves_nothing(self, mocker):
        """The floor binds no stick axis: the D-pad and keys move the Tinker."""
        with _running_floor() as (game, scene):
            game.settle(frames=5)  # standing at the spawn
            tilted = mocker.spy(scene, 'on_joy_axis_motion_event')
            game.run_frame(
                pygame.event.Event(
                    pygame.JOYAXISMOTION,
                    axis=0,
                    value=1.0,
                    joy=STAND_IN_PAD.instance_id,
                    instance_id=STAND_IN_PAD.instance_id,
                )
            )
            game.settle(frames=1)
            assert tilted.call_count == 1
            assert not scene.actions.is_held('move_right')
            assert scene.player.velocity_x == pytest.approx(0.0)


class TestFloorRendering:
    """The floor's frame: the world, then the HUD once setup() has loaded its font."""

    # The score text's place: top left, (10, 10), one line of the 17 px bold Vera
    SCORE_AREA = pygame.Rect(10, 10, 100, 20)

    @staticmethod
    def _hud_text_pixel_count(surface, area):
        return sum(
            1
            for x in range(area.left, area.right)
            for y in range(area.top, area.bottom)
            if tuple(surface.get_at((x, y)))[:3] == HUD_TEXT_COLOR
        )

    def _rendered_frame(self, scene):
        position_world_sprites(
            sprites=scene.all_sprites, camera=scene.camera, screen_size=SCREEN_SIZE
        )
        screen = pygame.Surface(SCREEN_SIZE, depth=32)
        scene.render(screen)
        return screen

    def test_the_hud_is_drawn_in_the_engines_bold_vera(self, clockwork_scene: ClockworkKeepScene):
        """Gap: nothing named the HUD's font; it was pygame's default (freesansbold)."""
        clockwork_scene.setup()

        assert clockwork_scene.hud_font is bundled_font(bold=True, size=16, relative=True)

    @pytest.mark.parametrize('font_system', ['auto', 'freetype', 'pygame'])
    def test_the_hud_follows_the_font_system(
        self, clockwork_scene: ClockworkKeepScene, font_system
    ):
        """Gap: every engine text site drew with pygame.font whatever --font-system said."""
        FontManager.set_font_system(font_system=font_system)
        clockwork_scene.setup()

        screen = self._rendered_frame(clockwork_scene)

        assert required(clockwork_scene.hud_font, what='the HUD font').is_freetype is (
            font_system == 'freetype'
        )
        assert self._hud_text_pixel_count(screen, self.SCORE_AREA) > 0

    def test_floor_draws_the_hud_after_setup(self, clockwork_scene: ClockworkKeepScene):
        clockwork_scene.setup()
        screen = self._rendered_frame(clockwork_scene)
        assert self._hud_text_pixel_count(screen, self.SCORE_AREA) > 0
        assert clockwork_scene.rects is None  # The whole screen is presented

    def test_floor_rendered_before_setup_draws_no_hud(self, clockwork_scene: ClockworkKeepScene):
        screen = self._rendered_frame(clockwork_scene)
        assert self._hud_text_pixel_count(screen, self.SCORE_AREA) == 0


GOLDEN_REPLAY_PATH = Path(__file__).parent / 'fixtures' / 'replays' / 'golden.jsonl.gz'


@pytest.mark.draws_frames
def test_main_runs_the_game_through_the_engine(mocker, capsys):
    """main() starts Clockwork Keep in the engine: here a headless replay of the golden run.

    GoldenTraceEngine is the GameEngine without the SCALED display flag, which SDL's dummy
    video driver cannot honour; pygame.quit is patched because later tests on this worker
    need pygame (as tests/replay/replay_helpers.replay_through_engine does).
    """
    mocker.patch('pygame.quit')
    mocker.patch('pygame.display.quit')
    mocker.patch.dict(os.environ)  # --headless sets the SDL driver variables
    mocker.patch.object(clockwork_game, 'GameEngine', GoldenTraceEngine)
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
            clockwork_game.main()
    finally:
        pygame.event.clear()
        GoldenTraceSceneManager.uninstall()

    assert exit_info.value.code == ExitCode.SUCCESS
    assert 'Replay matched' in capsys.readouterr().out


def _drop_onto(scene, *, surface_left, surface_top, feet_above, fall_speed):
    """Put the drawn Tinker over a surface, its feet feet_above px above it, falling.

    Returns:
        The player.

    """
    player = scene.player
    player.dt_tick(0.0)  # draws the pose; collision rects trim to its visible pixels
    offset_x, offset_y = collision_rect_offset(player)
    player.world_x = float(surface_left + 10 - offset_x)
    player.world_y = (
        surface_top - feet_above - (offset_y + get_sprite_collision_rect(player).height)
    )
    player.velocity_x = 0.0
    player.velocity_y = fall_speed
    player.on_ground = False
    return player


class TestNoFallThroughAfterASlowFrame:
    """BUGS.md #205: a long tick at terminal speed lands on the support it crossed.

    At 800 px/s a 50 ms tick (MAX_FRAME_SECONDS) moves the feet 40 px, past the 20 px a
    support used to catch them in; the fall is now swept from where the feet were.
    """

    SLOW_FRAME_SECONDS = required(
        ClockworkKeepScene.MAX_FRAME_SECONDS, what="the scene's frame cap"
    )

    def test_a_slow_frame_lands_on_the_platform_it_crossed(
        self, clockwork_scene: ClockworkKeepScene, played: MockType
    ):
        platform = clockwork_scene.platform_sprites[0]
        player = _drop_onto(
            clockwork_scene,
            surface_left=platform.world_x,
            surface_top=platform.world_y,
            feet_above=5.0,
            fall_speed=MAX_FALL_SPEED,
        )

        clockwork_scene.dt_tick(self.SLOW_FRAME_SECONDS)

        assert player.on_ground
        assert get_sprite_collision_rect(player).bottom == round(platform.world_y)

    def test_a_slow_frame_lands_on_the_elevator_it_crossed(
        self, clockwork_scene: ClockworkKeepScene, played: MockType
    ):
        elevator = clockwork_scene.elevator_sprites[0]
        player = _drop_onto(
            clockwork_scene,
            surface_left=elevator.world_x,
            surface_top=elevator.world_y,
            feet_above=5.0,
            fall_speed=MAX_FALL_SPEED,
        )

        clockwork_scene.dt_tick(self.SLOW_FRAME_SECONDS)

        assert player.on_ground
        assert get_sprite_collision_rect(player).bottom == round(elevator.world_y)

    def test_feet_already_below_the_catch_band_fall_on(
        self, clockwork_scene: ClockworkKeepScene, played: MockType
    ):
        """A support catches only feet that were above its top plus GROUND_SNAP_TOLERANCE."""
        platform = clockwork_scene.platform_sprites[0]
        player = _drop_onto(
            clockwork_scene,
            surface_left=platform.world_x,
            surface_top=platform.world_y,
            feet_above=-(GROUND_SNAP_TOLERANCE + 5.0),
            fall_speed=MAX_FALL_SPEED,
        )

        clockwork_scene.dt_tick(FRAME_TIME)

        assert not player.on_ground


class TestClockFaceVictory:
    """Reaching the Clock Face's top platform wins the game (BUGS.md #209 item 8)."""

    @pytest.fixture
    def clock_face_scene(self, mocker, tmp_path) -> ClockworkKeepScene:
        """The Clock Face, saving to tmp_path, with transition_to recorded instead of performed."""
        if not pygame.get_init():
            pygame.init()
        if pygame.display.get_surface() is None:
            set_display_mode(size=SCREEN_SIZE)
        scene = ClockworkKeepScene(
            floor_index=2, player_score=300, options={'input_mode': 'joystick'}
        )
        scene.saves = DiskSaveManager('clockwork-keep', save_dir=tmp_path)
        mocker.patch.object(scene, 'transition_to')
        mocker.patch.object(scene, 'play_sound')
        return scene

    @staticmethod
    def _top_platform(scene):
        return min(scene.platform_sprites, key=lambda platform: platform.world_y)

    def test_landing_on_the_top_platform_shows_the_victory_screen(
        self, clock_face_scene: ClockworkKeepScene
    ):
        top_platform = self._top_platform(clock_face_scene)
        _drop_onto(
            clock_face_scene,
            surface_left=top_platform.world_x + 100,
            surface_top=top_platform.world_y,
            feet_above=2.0,
            fall_speed=100.0,
        )

        clock_face_scene.dt_tick(FRAME_TIME)

        assert clock_face_scene.game_over_triggered
        (victory, transition), _keywords = recorded_mock(clock_face_scene.transition_to).call_args
        assert isinstance(victory, ClockworkKeepVictoryScene)
        assert isinstance(transition, FadeTransition)
        assert victory.final_score == clock_face_scene.player.score
        expected_scores = [{'score': clock_face_scene.player.score, 'floor': 2}]
        assert clock_face_scene.saves.load('high_scores') == {'scores': expected_scores}
        assert victory.high_scores == expected_scores
        assert clock_face_scene.camera.follow_target is None

    def test_the_victory_plays_its_own_fanfare(self, clock_face_scene: ClockworkKeepScene):
        """The win plays the victory chime once, not a borrowed sound such as the elevator's."""
        top_platform = self._top_platform(clock_face_scene)
        _drop_onto(
            clock_face_scene,
            surface_left=top_platform.world_x + 100,
            surface_top=top_platform.world_y,
            feet_above=2.0,
            fall_speed=100.0,
        )

        clock_face_scene.dt_tick(FRAME_TIME)

        played = [
            call.args[0] for call in recorded_mock(clock_face_scene.play_sound).call_args_list
        ]
        assert played.count('victory') == 1
        assert 'elevator_clank' not in played

    def test_standing_on_a_lower_platform_is_no_victory(self, clock_face_scene: ClockworkKeepScene):
        top_platform = self._top_platform(clock_face_scene)
        lower_platform = next(
            platform
            for platform in clock_face_scene.platform_sprites
            if platform is not top_platform
        )
        _drop_onto(
            clock_face_scene,
            surface_left=lower_platform.world_x,
            surface_top=lower_platform.world_y,
            feet_above=2.0,
            fall_speed=100.0,
        )

        clock_face_scene.dt_tick(FRAME_TIME)

        assert clock_face_scene.player.on_ground
        assert not clock_face_scene.game_over_triggered
        recorded_mock(clock_face_scene.transition_to).assert_not_called()

    def test_the_top_of_a_lower_floor_is_no_victory(
        self, clockwork_scene: ClockworkKeepScene, played: MockType
    ):
        """Floors with an elevator go on upward: only the Clock Face's top wins."""
        top_platform = min(clockwork_scene.platform_sprites, key=lambda platform: platform.world_y)
        _drop_onto(
            clockwork_scene,
            surface_left=top_platform.world_x,
            surface_top=top_platform.world_y,
            feet_above=2.0,
            fall_speed=100.0,
        )

        clockwork_scene.dt_tick(FRAME_TIME)

        assert not clockwork_scene.game_over_triggered

    def test_the_victory_screen_reads_victory(self):
        if not pygame.get_init():
            pygame.init()
        if pygame.display.get_surface() is None:
            set_display_mode(size=SCREEN_SIZE)
        victory = ClockworkKeepVictoryScene(final_score=420, high_scores=[], options={})

        victory.setup()

        # The title is bold Vera at 30 (it was pygame's default font at 48: as wide), measured
        # by pygame.font itself, not by the code under test
        title_size = pygame.font.Font(bundled_font_path(font_name='VeraBd'), 30).size('VICTORY!')
        assert victory.text_sprite is not None
        assert victory.text_sprite.image.get_size() == title_size
        assert victory.text_sprite in victory.all_sprites
        assert (
            len([sprite for sprite in victory.all_sprites if sprite.rect.width == title_size[0]])
            == 1
        )


def test_building_a_floor_compiles_nothing_the_game_did_not_declare():
    """Every sound a floor asks for is in ClockworkKeepScene.SOUNDS, compiled at start."""
    from glitchygames.audio.startup import StartupSounds
    from glitchygames.scenes import SceneManager

    if pygame.display.get_surface() is None:
        set_display_mode(size=(800, 480))
    audio = SceneManager().audio
    StartupSounds(audio=audio, sources=ClockworkKeepScene.SOUNDS).finish()
    declared = audio.sounds.statistics().compiles

    ClockworkKeepScene(options={'input_mode': 'joystick'})

    assert audio.sounds.statistics().compiles == declared


def test_the_elevator_motor_is_a_live_instrument_the_game_declares():
    """Speed moves its pitch 45-110 Hz and its level 0.15-0.6 as heard; a saw, low-passed.

    Heard at centre, its level route is raised by the square root of 2: the constant-power pan
    law puts a centred sound 3 dB down on each side.
    """
    from glitchygames.audio.live_controls import Route
    from glitchygames.audio.voices import constant_power_gains

    motor = clockwork_sounds.ELEVATOR_MOTOR

    assert motor.live
    assert motor in ClockworkKeepScene.SOUNDS
    assert motor.routes == (
        Route(source='speed', destination='pitch', output=(45.0, 110.0)),
        Route(
            source='speed', destination='level', output=(0.15 * math.sqrt(2), 0.6 * math.sqrt(2))
        ),
    )
    left, right = constant_power_gains(pan=0.0, gain=1.0)
    heard = [end * left for end in motor.routes[1].output]
    assert heard == pytest.approx([0.15, 0.6])
    assert right == pytest.approx(left)
    motor_filter = required(motor.filter, what="the motor's filter")
    motor_tremolo = required(motor.tremolo, what="the motor's tremolo")
    assert (motor_filter.kind, motor_filter.cutoff_hz) == ('low_pass', 600.0)
    assert (motor_tremolo.rate_hz, motor_tremolo.depth) == (8.0, 0.4)


def test_a_refused_high_score_table_still_shows_this_climb_and_saves_nothing(caplog):
    """Refused (the default): one error, no save, and the game-over table is this climb alone."""
    saves = saves_holding({'scores': [{'score': 50, 'floor': 1}, {'score': 9}]})
    scene = object.__new__(clockwork_game.ClockworkKeepScene)
    scene.saves, scene.options, scene.floor_index = saves, {}, 4
    scene.player = Tinker(world_x=0.0, world_y=0.0, groups=pygame.sprite.LayeredDirty())
    scene.player.score = 70

    with caplog.at_level(logging.ERROR, logger='glitchygames.state.high_scores'):
        scene._save_high_score()
        shown = scene._load_high_scores()

    assert shown == [{'score': 70, 'floor': 4}]
    assert [call[0] for call in saves.calls] == ['load', 'load']
    assert len([record for record in caplog.records if record.levelno == logging.ERROR]) == 1


# Every object's visible footprint is what the primitive drawing it replaced had, so the
# hitbox (the image's visible pixels) and every collision are unchanged. These are the old
# drawing's measured bounding rects: running (x, width) by (leg, arm) offset, facing right;
# every pose is 3 down from the top and 39 tall.
OLD_RUNNING_TINKER_FOOTPRINT = {
    (-3, 2): (2, 26),
    (-2, 2): (2, 26),
    (-2, 1): (3, 25),
    (-1, 1): (3, 25),
    (-1, 0): (4, 24),
    (0, 0): (4, 24),
    (1, 0): (4, 24),
    (1, -1): (5, 23),
    (2, -1): (5, 23),
    (2, -2): (6, 22),
    (3, -2): (5, 23),
}
OLD_STANDING_TINKER_FOOTPRINT = (4, 24)
# The sprite loader leaves the key color in a frame's pixels and skips it when blitting
TRANSPARENCY_KEY = (255, 0, 255)


class TestSpriteFootprints:
    """The sprites' visible pixels cover exactly the rects the drawn objects had."""

    @pytest.fixture(autouse=True)
    def _display(self):
        if not pygame.get_init():
            pygame.init()
        if pygame.display.get_surface() is None:
            set_display_mode(size=SCREEN_SIZE)

    @staticmethod
    def _tinker_bounds(*, state, facing_right, animation_timer):
        image = pygame.Surface((28, 44), pygame.SRCALPHA)
        draw_tinker(image, state, facing_right=facing_right, animation_timer=animation_timer)
        return tuple(image.get_bounding_rect())

    @staticmethod
    def _expected_tinker_bounds(*, footprint, facing_right):
        left, width = footprint
        return (left if facing_right else 28 - left - width, 3, width, 39)

    @pytest.mark.parametrize('facing_right', [True, False])
    @pytest.mark.parametrize('state', ['idle', 'jumping', 'falling'])
    def test_a_standing_or_airborne_tinker_covers_the_old_rect(self, state, facing_right):
        assert self._tinker_bounds(
            state=state, facing_right=facing_right, animation_timer=1.3
        ) == self._expected_tinker_bounds(
            footprint=OLD_STANDING_TINKER_FOOTPRINT, facing_right=facing_right
        )

    @pytest.mark.parametrize('facing_right', [True, False])
    def test_a_running_tinker_covers_the_old_rect_at_every_instant_of_the_swing(self, facing_right):
        reached = set()
        for step in range(2000):
            timer = step * 0.0007
            swing = math.sin(timer * 8.0)
            pose = (round(swing * 3), round(-swing * 2))
            reached.add(pose)
            assert self._tinker_bounds(
                state='running', facing_right=facing_right, animation_timer=timer
            ) == self._expected_tinker_bounds(
                footprint=OLD_RUNNING_TINKER_FOOTPRINT[pose], facing_right=facing_right
            )
        # The running frames are exactly the poses a swing makes, in the sprite file's order
        assert reached == set(OLD_RUNNING_TINKER_FOOTPRINT)
        assert set(TINKER_RUNNING_POSES) == reached
        assert len(set(TINKER_RUNNING_POSES)) == len(TINKER_RUNNING_POSES)

    @pytest.mark.parametrize('cog_type', ['bronze', 'silver', 'gold'])
    def test_a_cog_fills_its_whole_square_at_every_angle(self, cog_type):
        for step in range(64):
            image = pygame.Surface((COG_SIZE, COG_SIZE), pygame.SRCALPHA)
            draw_cog_collectible(image, cog_type, rotation=step * COG_TOOTH_STEP / 16)
            assert tuple(image.get_bounding_rect()) == (0, 0, COG_SIZE, COG_SIZE)
            # The axle hole stays open: a cog is not a solid disc
            assert image.get_at((COG_SIZE // 2, COG_SIZE // 2)).a == 0

    def test_a_cog_turns_through_its_frames_and_back_to_the_first(self):
        def drawn(rotation):
            image = pygame.Surface((COG_SIZE, COG_SIZE), pygame.SRCALPHA)
            draw_cog_collectible(image, 'gold', rotation=rotation)
            return pygame.image.tobytes(image, 'RGBA')

        views = {drawn(step * COG_TOOTH_STEP / 8) for step in range(8)}
        assert len(views) == 8
        assert drawn(COG_TOOTH_STEP) == drawn(0.0)

    @pytest.mark.parametrize('theme', PLATFORM_THEMES)
    @pytest.mark.parametrize('width', [20, 37, 100, 600])
    def test_a_platform_is_a_solid_rect_of_its_width(self, theme, width):
        platform = Platform(
            world_x=0.0, world_y=0.0, width=width, theme=theme, groups=pygame.sprite.LayeredDirty()
        )

        assert platform.image.get_size() == (width, 12)
        assert tuple(platform.image.get_bounding_rect()) == (0, 0, width, 12)
        assert all(platform.image.get_at((x, y)).a == 255 for x in range(width) for y in range(12))

    def test_the_elevator_car_is_a_solid_rect(self):
        car = Elevator(world_x=0.0, world_y=0.0, groups=pygame.sprite.LayeredDirty())

        assert car.image.get_size() == (60, 8)
        assert all(car.image.get_at((x, y)).a == 255 for x in range(60) for y in range(8))

    @pytest.mark.parametrize('size', [24, 40, 64])
    def test_a_moving_gear_is_a_solid_rect_of_its_size(self, size):
        gear = MovingGear(world_x=0.0, world_y=0.0, groups=pygame.sprite.LayeredDirty(), size=size)

        assert gear.image.get_size() == (size, size // 4)
        assert all(
            gear.image.get_at((x, y)).a == 255 for x in range(size) for y in range(size // 4)
        )

    def test_a_fitted_surface_repeats_the_tile_and_keeps_its_edge_rows(self):
        tile = pygame.Surface((2, 5), pygame.SRCALPHA)
        for row in range(5):
            for column in range(2):
                tile.set_at((column, row), (row * 10, column, 0, 255))

        fitted = fitted_surface(tile=tile, size=(5, 8), top_rows=1, bottom_rows=1)

        # Wide: the tile repeats and its last copy is cropped at the right edge
        assert [fitted.get_at((x, 0)).g for x in range(5)] == [0, 1, 0, 1, 0]
        # Tall: the top row and the bottom row stay, the rows between repeat
        assert [fitted.get_at((0, y)).r for y in range(8)] == [0, 10, 20, 30, 10, 20, 30, 40]

    def test_the_background_gears_and_the_dial_are_blits_of_their_sprite_files(self):
        gear_surface = pygame.Surface((800, 480), pygame.SRCALPHA)
        clockwork_game.draw_gear_background(gear_surface, 0.0, 0.0)
        gear = load_static_surface(sprite_name='background_gear')
        # The gear centered at (250, 200), wholly on the surface: each visible pixel is the
        # sprite's own
        left, top = 250 - gear.get_width() // 2, 200 - gear.get_height() // 2
        visible = [
            (x, y)
            for x in range(gear.get_width())
            for y in range(gear.get_height())
            if tuple(gear.get_at((x, y)))[:3] != TRANSPARENCY_KEY
        ]
        assert visible
        assert all(
            tuple(gear_surface.get_at((left + x, top + y))) == tuple(gear.get_at((x, y)))
            for x, y in visible
        )

        clock_surface = pygame.Surface((800, 480), pygame.SRCALPHA)
        clockwork_game.draw_clock_background(clock_surface, 0.0, 0.0)
        dial = load_static_surface(sprite_name='clock_face')
        center_x, center_y = 400, 240
        assert dial.get_size() == (241, 241)
        # The dial's ring (radius 120, 3 wide) is where the sprite puts it
        ring_pixel = clock_surface.get_at((center_x, center_y - 120))
        assert tuple(ring_pixel) == tuple(dial.get_at((120, 0)))


@pytest.mark.draws_frames
def test_p_pauses_and_one_escape_asks_to_quit_once(mocker):
    """P pauses and asks for no quit; on the pause screen, one Esc asks to quit once.

    The game pauses on P, never Esc (the owner, 2026-12-19). Each half of each press counts
    (``RunningGame.quits_asked_for_by``): the pause screen quits on Esc's press and keeps its
    release (bugs/2026-12-19-escape-on-the-pause-or-game-over-screen-asks-to-quit-twice.md).
    """
    with _running_floor() as (game, _scene):
        releases = mocker.spy(PauseScene, 'on_key_up_event')

        if not isinstance(game.manager.active_scene, ClockworkKeepScene):
            pytest.fail(f'The floor is not up: {game.manager.active_scene}')

        assert game.quits_asked_for_by(pygame.K_p) == (0, 0)
        # P's release arrived, on the pause screen its press brought up
        assert releases.call_count == 1
        assert isinstance(game.manager.active_scene, PauseScene)

        assert game.quits_asked_for_by(pygame.K_ESCAPE) == (1, 0)


class TestSpritesWithoutEngineHooks:
    """A scene's group may hold sprites the game did not make: its tick asks each one first.

    bugs/2026-12-19-games-tick-every-sprite-of-their-scene-unasked.md: the scene's logic called
    ``dt_tick`` on every sprite of ``all_sprites``, so a replay's ghost added as its docstring
    says, or a plain pygame sprite, ended the game at the next frame.
    """

    @pytest.mark.draws_frames
    def test_a_ghost_and_a_plain_pygame_sprite_in_the_scene_play_along(self):
        """The frames run on, the ghost follows the scene's game time, the plain sprite stays."""
        with _running_floor() as (game, scene):
            sprites = add_sprites_without_engine_hooks(scene=scene)
            game_time_before = scene.game_time

            game.settle(frames=3)

            assert scene.game_time >= game_time_before + GHOST_SECOND_SAMPLE_SECONDS
            assert isinstance(game.manager.active_scene, ClockworkKeepScene)
            assert sprites.ghost.alive()
            assert sprites.ghost.world_x == GHOST_SECOND_SAMPLE_WORLD_X
            ghost_rect = required(sprites.ghost.rect, what="the ghost's rect")
            assert ghost_rect.size == (FOREIGN_SPRITE_SIZE, FOREIGN_SPRITE_SIZE)
            assert sprites.plain in scene.all_sprites
            plain_rect = required(sprites.plain.rect, what="the plain sprite's rect")
            assert plain_rect.topleft == (FOREIGN_SPRITE_SIZE, FOREIGN_SPRITE_SIZE)

    @pytest.mark.draws_frames
    def test_a_sprite_removed_by_an_earlier_sprites_tick_gets_no_tick_that_frame(self):
        """The first sprite's tick removes the second: the second is not ticked that frame."""
        with _running_floor() as (game, scene):
            pair = add_a_remover_and_its_victim(scene=scene)

            game.settle(frames=2)

            assert pair.remover.ticks >= 1
            assert pair.victim.ticks == 0
            assert not pair.victim.alive()
