"""Tests for SceneManager class functionality."""

import contextlib
import re
import sys
import textwrap
import types
import weakref

import pygame
import pytest

from glitchygames import events
from glitchygames.audio import Instrument
from glitchygames.checks import MissingValueError, required
from glitchygames.engine_context import EngineContext
from glitchygames.recording import post_input_event
from glitchygames.replay.tools.golden_traces import FRAME_SECONDS, golden_game
from glitchygames.scenes import Scene, SceneManager
from glitchygames.sprites import Sprite
from glitchygames.testing.expected_logs import MACHINE_AUDIO_RECORDS
from glitchygames.transitions import FadeTransition

# Constants for magic values
FPS_REFRESH_RATE = 1000
# A game event subtype a test registers (register_game_event takes an int)
TEST_GAME_EVENT_SUBTYPE = 4242


def _take_events(event_type: int) -> list[pygame.event.Event]:
    """Remove and return the events of one type waiting in pygame's real event queue.

    Returns:
        list[pygame.event.Event]: The events, oldest first.

    """
    return pygame.event.get(eventtype=event_type)


class _QuietScene(Scene):
    """A stand-in game with nothing in it, for a run the golden-trace harness starts."""

    NAME = 'Quiet'
    VERSION = '1.0'


class TestSceneManager:
    """Test SceneManager class functionality."""

    def setup_method(self):
        """Set up test fixtures."""
        # Reset singleton state for clean test
        SceneManager._reset()

        # Create a simple scene manager for testing (centralized mocks handle pygame)
        self.scene_manager = SceneManager()

    def teardown_method(self):
        """Clean up test fixtures."""
        # Reset singleton state for clean test
        SceneManager._reset()

    def test_scene_manager_initialization(self):
        """Test SceneManager initialization."""
        # Reset singleton state for clean test
        SceneManager._reset()

        scene_manager = self.scene_manager

        # Reset any attributes that might have been set by previous tests
        scene_manager._game_engine = None
        scene_manager.active_scene = None

        # Check basic attributes
        assert scene_manager.screen is not None
        assert scene_manager.update_type == 'update'
        assert scene_manager.fps_log_interval_ms == FPS_REFRESH_RATE
        # target_fps may be 60 if game_engine was set in previous tests (singleton behavior)
        assert scene_manager.target_fps in {0, 60}
        assert scene_manager.dt == 0
        assert scene_manager.timer == 0
        assert scene_manager.active_scene is None
        assert scene_manager._game_engine is None

    def test_scene_manager_game_engine_property(self, mocker):
        """Test SceneManager game_engine property."""
        # Reset singleton state for clean test
        SceneManager._reset()

        scene_manager = self.scene_manager

        # Reset any attributes that might have been set by previous tests
        scene_manager._game_engine = None
        scene_manager.active_scene = None

        # Test getting game_engine
        assert scene_manager.game_engine is None

        # Test setting game_engine with the engine's own options it takes (engine.options)
        mock_engine = mocker.Mock()
        mock_engine.options = {
            'update_type': 'update',
            'fps_log_interval_ms': FPS_REFRESH_RATE,
            'target_fps': 60,
        }
        scene_manager.game_engine = mock_engine
        assert scene_manager.game_engine == mock_engine

    def test_scene_manager_all_sprites_property(self, mocker):
        """Test SceneManager all_sprites property."""
        scene_manager = self.scene_manager

        # Test with no active scene (clear any previous scene from singleton)
        scene_manager.active_scene = None
        assert scene_manager.all_sprites is None

        # Test with active scene
        mock_scene = mocker.Mock()
        mock_scene.all_sprites = mocker.Mock()
        scene_manager.active_scene = mock_scene
        assert scene_manager.all_sprites == mock_scene.all_sprites

    def test_scene_manager_switch_to_scene(self):
        """Test SceneManager switch_to_scene method."""
        scene_manager = self.scene_manager
        scene = Scene(options={})

        # Test switching to a scene
        scene_manager.switch_to_scene(scene)
        assert scene_manager.active_scene is scene

    def test_switch_to_scene_refuses_an_object_that_is_not_a_scene(self, mocker):
        """The active scene must be a Scene: anything else is refused, naming its type."""
        scene_manager = self.scene_manager
        scene_manager.active_scene = None

        with pytest.raises(TypeError, match='must be a Scene or None, not Mock'):
            scene_manager.switch_to_scene(mocker.Mock())

        assert scene_manager.active_scene is None

    def test_request_transition_refuses_an_object_that_is_not_a_scene(self, mocker):
        """A transition's next scene must be a Scene too: refused when requested."""
        scene_manager = self.scene_manager
        scene_manager.active_scene = None

        with pytest.raises(TypeError, match='must be a Scene or None, not Mock'):
            scene_manager.request_transition(mocker.Mock(), FadeTransition(duration=0.5))

        assert scene_manager._pending_transition is None

    def test_scene_manager_play(self):
        """Test SceneManager play method."""
        scene_manager = self.scene_manager

        # Set up scene manager to exit immediately to prevent infinite loop
        scene_manager.active_scene = None
        scene_manager.quit_requested = True

        # Test play method (should not raise exceptions)
        scene_manager.play()

    def test_scene_manager_start(self):
        """Test SceneManager start method."""
        scene_manager = self.scene_manager

        # Set up scene manager to exit immediately to prevent infinite loop
        scene_manager.active_scene = None
        scene_manager.quit_requested = True

        # Test start method (should not raise exceptions)
        scene_manager.start()

    def test_scene_manager_stop(self):
        """Test SceneManager stop method."""
        scene_manager = self.scene_manager

        # Test stop method (should not raise exceptions)
        scene_manager.stop()

    def test_scene_manager_terminate(self):
        """Test SceneManager terminate method."""
        scene_manager = self.scene_manager

        # Test terminate method (should not raise exceptions)
        scene_manager.terminate()

    def test_scene_manager_quit(self):
        """quit() posts one QUIT event to pygame's real event queue."""
        scene_manager = self.scene_manager
        _take_events(pygame.QUIT)

        scene_manager.quit()

        assert len(_take_events(pygame.QUIT)) == 1

    def test_scene_manager_quit_game(self):
        """quit_game() posts one QUIT event to pygame's real event queue."""
        scene_manager = self.scene_manager
        _take_events(pygame.QUIT)

        scene_manager.quit_game()

        assert len(_take_events(pygame.QUIT)) == 1

    def test_scene_manager_on_quit_event(self):
        """A QUIT event sets quit_requested."""
        scene_manager = self.scene_manager
        scene_manager.quit_requested = False

        scene_manager.on_quit_event(events.HashableEvent(pygame.QUIT))

        assert scene_manager.quit_requested is True

    def test_scene_manager_on_fps_event(self):
        """An FPS event reaches the active scene, which stores its FPS."""
        scene_manager = self.scene_manager
        scene = Scene()
        scene_manager.switch_to_scene(scene)

        scene_manager.on_fps_event(events.FpsEvent(events.FPSEVENT, fps=60.0))

        assert scene.fps == 60.0

    def test_scene_manager_on_game_event(self, mocker):
        """Test SceneManager on_game_event method."""
        scene_manager = self.scene_manager
        mock_event = mocker.Mock()
        mock_event.subtype = 'test_event'

        # Set up a mock game engine with registered_events and its options (engine.options)
        mock_engine = mocker.Mock()
        mock_engine.registered_events = {'test_event': mocker.Mock()}
        mock_engine.options = {
            'update_type': 'update',
            'fps_log_interval_ms': FPS_REFRESH_RATE,
            'target_fps': 60,
        }
        scene_manager.game_engine = mock_engine

        # Test game event handling: the registered callback gets the event
        scene_manager.on_game_event(mock_event)

        mock_engine.registered_events['test_event'].assert_called_once_with(mock_event)

    def test_scene_manager_register_game_event(self, mocker):
        """Test SceneManager register_game_event method."""
        scene_manager = self.scene_manager
        mock_callback = mocker.Mock()

        # register_game_event asserts game_engine is not None, so provide one
        mock_engine = mocker.Mock()
        mock_engine.options = {
            'update_type': 'update',
            'fps_log_interval_ms': FPS_REFRESH_RATE,
            'target_fps': 60,
        }
        scene_manager.game_engine = mock_engine

        # Test registering game event
        scene_manager.register_game_event(TEST_GAME_EVENT_SUBTYPE, mock_callback)
        mock_engine.register_game_event.assert_called_once_with(
            event_type=TEST_GAME_EVENT_SUBTYPE,
            callback=mock_callback,
        )

    def test_scene_manager_getattr(self):
        """Test SceneManager __getattr__ method."""
        scene_manager = self.scene_manager

        # Test getting non-existent attribute (should raise AttributeError)
        with pytest.raises(AttributeError):
            _ = scene_manager.nonexistent_method

    def test_scene_manager_handle_event(self, mocker):
        """Test SceneManager handle_event method."""
        scene_manager = self.scene_manager
        mock_event = mocker.Mock()
        mock_event.type = pygame.QUIT  # Set a valid event type

        # Test event handling with no active scene (clear any previous scene from singleton)
        scene_manager.active_scene = None
        scene_manager.handle_event(mock_event)

        # Test event handling with active scene
        mock_scene = mocker.Mock()
        mock_scene.all_sprites = []  # Empty list of sprites
        scene_manager.active_scene = mock_scene

        # This should work now that we've commented out the problematic calls
        scene_manager.handle_event(mock_event)

        # Test with a different event type that doesn't trigger the focused sprites logic
        mock_event.type = pygame.KEYUP
        scene_manager.handle_event(mock_event)


class TestPostFpsEvent:
    """SceneManager._post_fps_event posts the FPS from dt, which replays exactly."""

    @pytest.fixture
    def scene_manager(self):
        """A fresh SceneManager, reset afterwards.

        Yields:
            The scene manager.

        """
        SceneManager._reset()
        yield SceneManager()
        SceneManager._reset()

    def test_post_fps_event_reports_the_frame_time_fps(self, scene_manager):
        """The FPS event's value is 1 / dt (dt comes through the frame-time door)."""
        _take_events(events.FPSEVENT)
        scene_manager.dt = 0.02

        scene_manager._post_fps_event()

        (fps_event,) = _take_events(events.FPSEVENT)
        assert fps_event.fps == pytest.approx(50.0)

    def test_post_fps_event_with_zero_dt_reports_zero_without_the_pacing_clock(
        self, scene_manager, mocker
    ):
        """A zero dt gives 0.0, never pygame's real-time Clock.get_fps(), so a replay is exact."""
        _take_events(events.FPSEVENT)
        scene_manager.dt = 0.0

        scene_manager._post_fps_event()

        (fps_event,) = _take_events(events.FPSEVENT)
        assert fps_event.fps == 0.0


class TestSceneManagerInternals:
    """Test SceneManager internal methods."""

    def setup_method(self):
        """Set up test fixtures."""
        # Reset singleton state for clean test
        SceneManager._reset()

        # Create a simple scene manager for testing (centralized mocks handle pygame)
        self.scene_manager = SceneManager()

    def teardown_method(self):
        """Clean up test fixtures."""
        # Reset singleton state for clean test
        SceneManager._reset()

    def test_scene_manager_should_post_fps_event(self):
        """Test SceneManager _should_post_fps_event method."""
        scene_manager = self.scene_manager

        # Set up the manager's engine options (manager.engine_options)
        scene_manager.engine_options = {'fps_log_interval_ms': FPS_REFRESH_RATE}

        # Test FPS event posting logic
        current_time = 1.0
        previous_fps_time = 0.0
        with contextlib.suppress(AttributeError):
            result = scene_manager._should_post_fps_event(current_time, previous_fps_time)
            assert isinstance(result, bool)

    def test_scene_manager_post_fps_event(self):
        """_post_fps_event posts one FPS event to pygame's real event queue."""
        scene_manager = self.scene_manager
        _take_events(events.FPSEVENT)

        scene_manager._post_fps_event()

        assert len(_take_events(events.FPSEVENT)) == 1

    def test_scene_manager_update_scene(self, mocker):
        """Test SceneManager _update_scene method."""
        scene_manager = self.scene_manager

        # _update_scene asserts active_scene is not None, so provide a mock scene
        mock_scene = mocker.Mock()
        scene_manager.active_scene = mock_scene

        scene_manager._update_scene(scene_dt=0.025)
        mock_scene.dt_tick.assert_called_once_with(0.025)

    def test_scene_manager_process_events(self):
        """Test SceneManager _process_events method."""
        scene_manager = self.scene_manager

        # Test event processing
        with contextlib.suppress(AttributeError):
            scene_manager._process_events()

    def test_scene_manager_render_scene(self, mocker):
        """_render_scene updates the active scene, lights it, then renders it onto the display."""
        scene_manager = self.scene_manager

        # _render_scene asserts active_scene is not None, so provide a mock scene
        mock_scene = mocker.Mock()
        mock_scene.rects = []
        scene_manager.active_scene = mock_scene

        scene_manager._render_scene()
        # The lighting step runs after all of the frame's logic and movement, before the repaint
        assert [name for name, _, _ in mock_scene.mock_calls] == [
            'update',
            'light_sprites',
            'render',
        ]
        mock_scene.render.assert_called_once_with(pygame.display.get_surface())

    @pytest.mark.draws_frames
    def test_scene_manager_render_scene_draws_the_active_scene(self):
        """A real active scene's background and sprites reach the real display."""
        scene_manager = self.scene_manager
        display = required(pygame.display.get_surface(), what='the display')
        scene = Scene()
        scene.background_color = (10, 20, 30)
        sprite = Sprite(x=40, y=50, width=6, height=4)
        required(sprite.image, what="the sprite's image").fill((0, 255, 0))
        scene.all_sprites.add(sprite)
        scene_manager.switch_to_scene(scene)
        display.fill((123, 45, 67))

        scene_manager._render_scene()

        sprite_area = display.subsurface((40, 50, 6, 4))
        assert pygame.transform.average_color(sprite_area)[:3] == (0, 255, 0)
        assert tuple(display.get_at((5, 5)))[:3] == (10, 20, 30)

    @pytest.mark.draws_frames
    def test_scene_manager_update_display(self, mocker):
        """Test SceneManager _update_display method."""
        scene_manager = self.scene_manager

        # _update_display asserts active_scene is not None, so provide a mock scene
        mock_scene = mocker.Mock()
        mock_scene.rects = []
        scene_manager.active_scene = mock_scene

        scene_manager._update_display()

    def test_scene_manager_log_quit_info(self):
        """Test SceneManager _log_quit_info method."""
        scene_manager = self.scene_manager

        # Test quit info logging
        scene_manager._log_quit_info()

    def test_scene_manager_reset_scene_timers(self):
        """Test SceneManager _reset_scene_timers method."""
        scene_manager = self.scene_manager

        # Test scene timer reset
        scene_manager._reset_scene_timers()

    def test_scene_manager_log_scene_switch(self, mocker):
        """Test SceneManager _log_scene_switch method."""
        scene_manager = self.scene_manager
        mock_scene = mocker.Mock()

        # Test scene switch logging
        scene_manager._log_scene_switch(mock_scene)

    def test_scene_manager_cleanup_current_scene(self):
        """Test SceneManager _cleanup_current_scene method."""
        scene_manager = self.scene_manager

        # Test current scene cleanup
        scene_manager._cleanup_current_scene()

    def test_switch_to_scene_clears_screen_shake(self):
        """Review focus 3: pause and game over never inherit a running screen shake."""
        from glitchygames.effects.shake import Shake, ShakeStyle

        self.scene_manager.screen_shake.add(
            Shake(style=ShakeStyle.NOISE, strength=5.0, duration=1.0, frequency=5.0)
        )
        self.scene_manager.switch_to_scene(Scene())
        assert not self.scene_manager.screen_shake.is_active

    def test_switch_to_scene_keeps_pulse_but_clears_sustained_rumble(self, mocker):
        """Pause must never leave a controller buzzing, but a death pulse survives game over."""
        device = mocker.Mock()
        self.scene_manager.rumble.set_sustained(low_frequency=0.25, high_frequency=0.05)
        self.scene_manager.rumble.pulse(low_frequency=1.0, high_frequency=0.6, duration=0.8)
        self.scene_manager.switch_to_scene(Scene())
        assert self.scene_manager.rumble.sustained_levels == (0.0, 0.0)
        self.scene_manager.rumble.update(shakers=[], dt=0.0, devices=lambda: [device])
        device.rumble.assert_called_once_with(
            low_frequency=1.0, high_frequency=0.6, duration_milliseconds=800
        )

    def test_frame_services_advance_screen_shake(self):
        """Test the per-frame services advance the screen shake by the frame time."""
        from glitchygames.effects.shake import Shake, ShakeStyle

        self.scene_manager.screen_shake.add(
            Shake(style=ShakeStyle.NOISE, strength=5.0, duration=0.5, frequency=5.0)
        )
        self.scene_manager.dt = 1.0
        self.scene_manager._update_frame_services()
        assert not self.scene_manager.screen_shake.is_active

    def test_game_engine_options_set_shake_intensity(self, mocker):
        """Test the game engine setter applies the screen shake intensity option."""
        engine = mocker.Mock()
        engine.options = {
            'update_type': 'update',
            'fps_log_interval_ms': 1000,
            'screen_shake_intensity': 0.25,
            'rumble_intensity': 0.5,
        }
        self.scene_manager.game_engine = engine
        assert self.scene_manager.screen_shake.intensity == 0.25
        assert self.scene_manager.rumble.intensity == 0.5

    def test_frame_services_drive_rumble(self, mocker):
        """Test the per-frame services feed the screen shake to the rumble controller."""
        update = mocker.patch.object(self.scene_manager.rumble, 'update')
        scene = Scene()
        self.scene_manager.active_scene = scene
        self.scene_manager.dt = 0.0
        self.scene_manager._update_frame_services()
        assert update.call_args.kwargs['shakers'] == [
            self.scene_manager.screen_shake,
            scene.camera.shake_effect,
        ]

    def test_frame_services_rumble_active_scene_camera_shake(self, mocker):
        """Test a camera shake's rumble reaches the engine's input devices."""
        from glitchygames.camera import Camera2D
        from glitchygames.effects.shake import RumbleSettings, Shake, ShakeStyle

        device = mocker.Mock()
        engine = mocker.Mock()
        engine.input_devices = [device]
        self.scene_manager._game_engine = engine
        scene = Scene()
        scene.camera = Camera2D(screen_width=100, screen_height=100)
        scene.camera.shake_effect.add(
            Shake(
                style=ShakeStyle.NOISE,
                strength=5.0,
                duration=1.0,
                frequency=5.0,
                rumble=RumbleSettings(low_frequency=1.0, high_frequency=1.0),
            )
        )
        self.scene_manager.active_scene = scene
        self.scene_manager.dt = 0.0
        self.scene_manager._update_frame_services()
        device.rumble.assert_called_once()

    def test_the_live_pool_is_lazy_and_the_audio_update_gets_the_pending_transition(self, mocker):
        """A ride starts its motor before transition_to runs it: the pending one counts.

        The audio engine's update applies the live pool's owner rules too (since migration
        step 7b), so the scene manager hands it the pending transition.
        """
        manager = self.scene_manager
        manager._live_audio = None
        manager._update_frame_services()  # No pool created by merely running frames
        assert manager._live_audio is None
        audio_engine = mocker.Mock()
        mocker.patch('glitchygames.scenes.scene._existing_audio_engine', return_value=audio_engine)
        pending = mocker.Mock()
        manager._pending_transition = (mocker.Mock(), pending)
        manager._update_frame_services()
        assert audio_engine.update.call_args.kwargs['active_transitions'][1] is pending
        manager._pending_transition = None


# A game whose machine's audio does not start: it plays a library sound and a live voice, runs
# frames and ends, logging the engine's warnings to stderr
GAME_WITHOUT_AUDIO = textwrap.dedent(
    """
    import logging

    import pygame

    from glitchygames.audio import Instrument
    from glitchygames.replay.tools.golden_traces import FRAME_SECONDS, golden_game
    from glitchygames.scenes import Scene

    logging.basicConfig(level=logging.WARNING, format='%(levelname)s %(name)s: %(message)s')


    class Quiet(Scene):
        NAME = 'Quiet'
        VERSION = '1.0'


    with golden_game(
        scene_class=Quiet, random_seed=1, extra_arguments=['--no-unhandled-events']
    ) as manager:
        manager.audio.sound(Instrument(wave='square'), pitch='A4', length=0.1).play()
        manager.audio.sound(Instrument(wave='sine', live=True), pitch=220.0).start(
            owner=manager.active_scene
        )
        for _ in range(3):
            manager.dt = FRAME_SECONDS
            manager.run_frame()
        manager.terminate()
    print('mixer', pygame.mixer.get_init())
    """
)


def test_a_game_whose_machine_has_no_audio_runs_silently_and_says_so(pytester, monkeypatch):
    """No audio device: the game runs and ends, each sound is silent, and each warning is logged.

    The warnings are exactly glitchygames.testing.expected_logs.MACHINE_AUDIO_RECORDS, the ones
    the warning guard allows when a run's audio does not start. A child process with an audio
    driver that cannot start is the machine without audio: in this process pygame.init() has
    already started the mixer.
    """
    monkeypatch.setenv('SDL_AUDIODRIVER', 'no_such_audio_driver')
    monkeypatch.setenv('SDL_VIDEODRIVER', 'dummy')

    finished = pytester.run(sys.executable, '-c', GAME_WITHOUT_AUDIO, timeout=120)

    assert finished.ret == 0, finished.errlines
    assert finished.outlines[-1] == 'mixer None'
    warnings = [line for line in finished.errlines if line.startswith('WARNING ')]
    assert len(warnings) == len(MACHINE_AUDIO_RECORDS)
    for machine in MACHINE_AUDIO_RECORDS:
        assert any(
            line.startswith(f'WARNING {machine.logger}: ') and machine.message_piece in line
            for line in warnings
        ), machine


class TestSceneManagerLiveAudio:
    """The scene manager's live synth voices."""

    def setup_method(self):
        """Set up a fresh scene manager (centralized mocks handle pygame)."""
        SceneManager._reset()
        self.scene_manager = SceneManager()

    def teardown_method(self):
        """Reset the scene manager singleton."""
        SceneManager._reset()

    def test_the_live_pool_is_created_once_and_then_reused(self, mocker):
        """The first live sound's start creates the pool; later ones get the same one."""
        live_audio_class = mocker.patch('glitchygames.audio.live.LiveAudio')
        first = self.scene_manager._live_pool()
        second = self.scene_manager._live_pool()
        assert first is second is live_audio_class.return_value
        live_audio_class.assert_called_once()

    @pytest.mark.draws_frames
    def test_a_game_ended_with_a_live_voice_playing_leaves_nothing_on_its_channels(self):
        """``terminate`` releases the live voices: no channel busy, no chunk held by anything.

        A voice nobody releases plays on into whatever runs next in the process, and its stream
        is left to a finalizer (glitchygames/audio/live.py,
        bugs/2026-11-24-pygame-mixer-frees-a-queued-sound-twice.md).
        """
        if pygame.mixer.get_init() is None:
            pytest.skip("the machine's audio did not start: no mixer channels to check")
        with golden_game(scene_class=_QuietScene, random_seed=1) as manager:
            live_sine = Instrument(wave='sine', live=True)
            voice = manager.audio.sound(live_sine, pitch=220.0).start(owner=manager.active_scene)
            manager.dt = FRAME_SECONDS
            manager.run_frame()  # one chunk playing, one queued
            queued_chunks = [
                weakref.ref(queued)
                for index in range(pygame.mixer.get_num_channels())
                if (queued := pygame.mixer.Channel(index).get_queue()) is not None
            ]
            assert queued_chunks

            manager.terminate()

            assert not voice.is_playing
            assert not pygame.mixer.get_busy()
            assert [chunk() for chunk in queued_chunks] == [None] * len(queued_chunks)


class TestSceneManagerEngineAndQuit:
    """Detaching the engine, and QUIT while a sprite has keyboard focus."""

    def setup_method(self):
        """Set up a fresh scene manager (centralized mocks handle pygame)."""
        SceneManager._reset()
        self.scene_manager = SceneManager()

    def teardown_method(self):
        """Reset the singleton for the next test."""
        SceneManager._reset()

    def test_detaching_the_game_engine_keeps_its_settings(self, mocker):
        """Setting game_engine to None forgets the engine; the settings it gave stay."""
        engine = mocker.Mock()
        engine.options = {
            'update_type': 'flip',
            'fps_log_interval_ms': 250,
            'target_fps': 30.0,
        }
        self.scene_manager.game_engine = engine

        self.scene_manager.game_engine = None

        assert self.scene_manager.game_engine is None
        assert self.scene_manager.update_type == 'flip'
        assert self.scene_manager.fps_log_interval_ms == 250
        assert self.scene_manager.target_fps == 30.0

    def test_quit_is_handled_while_a_sprite_has_focus(self, mocker):
        """A focused sprite takes key presses, never QUIT: the manager still quits."""
        focused_sprite = mocker.Mock()
        focused_sprite.is_active = True
        scene = mocker.Mock()
        scene.all_sprites = [focused_sprite]
        self.scene_manager.active_scene = scene
        self.scene_manager.quit_requested = False

        self.scene_manager.handle_event(mocker.Mock(type=pygame.KEYDOWN))
        assert self.scene_manager.quit_requested is False
        self.scene_manager.handle_event(mocker.Mock(type=pygame.QUIT))
        assert self.scene_manager.quit_requested is True


class _SceneThatKeepsRunning(Scene):
    """A stand-in game whose scene answers no to every quit, and notes each one it was asked."""

    NAME = 'KeepsRunning'
    VERSION = '1.0'

    def __init__(self, options=None, groups=None):
        super().__init__(options=options, groups=groups)
        self.quit_requests_asked: list[int] = []

    def agrees_to_quit(self, event: events.HashableEvent) -> bool:
        """Note the request and refuse it.

        Returns:
            bool: Always False.

        """
        self.quit_requests_asked.append(event.type)
        return False


def _quit_key_press_and_release(key: int) -> list[pygame.event.Event]:
    """A key's press and release, as SDL reports them, with no modifier held.

    Returns:
        list[pygame.event.Event]: The KEYDOWN, then the KEYUP.

    """
    return [
        pygame.event.Event(event_type, key=key, mod=0, unicode='', scancode=0)
        for event_type in (pygame.KEYDOWN, pygame.KEYUP)
    ]


class TestTheActiveSceneAgreesToQuit:
    """Every QUIT asks the active scene first (Scene.agrees_to_quit); the default agrees."""

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('route', ['window close', 'escape', 'q'])
    def test_a_scene_that_keeps_the_default_quits_as_before(self, route):
        """A window close (QUIT), and Esc's or Q's release, end a game that keeps the default."""
        quit_events = {
            'window close': [pygame.event.Event(pygame.QUIT)],
            'escape': _quit_key_press_and_release(pygame.K_ESCAPE),
            'q': _quit_key_press_and_release(pygame.K_q),
        }[route]
        with golden_game(scene_class=_QuietScene, random_seed=1) as manager:
            for event in quit_events:
                post_input_event(event)
            # The key's release posts QUIT, which the next frame's pump takes
            for _ in range(2):
                manager.dt = FRAME_SECONDS
                manager.run_frame()

            assert manager.quit_requested is True

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('route', ['window close', 'escape', 'q'])
    def test_a_scene_that_disagrees_keeps_the_game_running(self, route):
        """The scene is asked once per QUIT, with the QUIT event, and its no keeps it running."""
        quit_events = {
            'window close': [pygame.event.Event(pygame.QUIT)],
            'escape': _quit_key_press_and_release(pygame.K_ESCAPE),
            'q': _quit_key_press_and_release(pygame.K_q),
        }[route]
        with golden_game(scene_class=_SceneThatKeepsRunning, random_seed=1) as manager:
            for event in quit_events:
                post_input_event(event)
            for _ in range(2):
                manager.dt = FRAME_SECONDS
                manager.run_frame()

            scene = manager.active_scene
            assert isinstance(scene, _SceneThatKeepsRunning)
            assert scene.quit_requests_asked == [pygame.QUIT]
            assert manager.quit_requested is False
            assert manager.should_run_frames() is True

    def test_the_base_scene_agrees_to_every_quit(self):
        """Scene.agrees_to_quit, the default every game keeps, says yes."""
        scene = _QuietScene()

        assert scene.agrees_to_quit(events.HashableEvent(pygame.QUIT)) is True


class _SceneThatIgnoresKeyReleases(_SceneThatKeepsRunning):
    """A stand-in whose key releases do nothing (the base scene's Q and ESC release ask too)."""

    NAME = 'IgnoresKeyReleases'

    def on_key_up_event(self, event: events.KeyEvent) -> None:
        """Do nothing."""


class _SceneThatAsksToQuitOnEveryKeyPress(_SceneThatIgnoresKeyReleases):
    """A stand-in whose key-down handler asks to quit for every key, repeats included."""

    NAME = 'AsksToQuitOnEveryKeyPress'

    def on_key_down_event(self, event: events.KeyEvent) -> None:
        """Ask to quit, whatever the key, press or repeat."""
        self.scene_manager.quit()


class _SceneThatAsksToQuitOnEveryKeyChord(_SceneThatIgnoresKeyReleases):
    """A stand-in that asks to quit from the chord handler, a key-down's second handler."""

    NAME = 'AsksToQuitOnEveryKeyChord'

    def on_key_chord_down_event(
        self, event: events.KeyEvent, keys: tuple[events.KeyEvent, ...]
    ) -> None:
        """Ask to quit, whatever the key, press or repeat."""
        self.scene_manager.quit()


class _SceneThatAsksToQuitFromItsLogic(_SceneThatKeepsRunning):
    """A stand-in whose logic asks to quit in the frame after any key-down, repeats included."""

    NAME = 'AsksToQuitFromItsLogic'

    def __init__(self, options=None, groups=None):
        super().__init__(options=options, groups=groups)
        self.asks_to_quit_next_tick = False

    def on_key_down_event(self, event: events.KeyEvent) -> None:
        """Have the next frame's logic ask to quit."""
        self.asks_to_quit_next_tick = True

    def dt_tick(self, dt: float) -> None:
        """Ask to quit if a key-down came in the frame before."""
        super().dt_tick(dt)
        if self.asks_to_quit_next_tick:
            self.asks_to_quit_next_tick = False
            self.scene_manager.quit()


class _RepeatHandlerError(RuntimeError):
    """What ``_SceneWhoseRepeatHandlerRaises`` raises for a key's repeat."""


class _SceneWhoseRepeatHandlerRaises(_SceneThatIgnoresKeyReleases):
    """A stand-in whose key-down handler raises for a key's repeat (its press does nothing)."""

    NAME = 'RepeatHandlerRaises'

    def on_key_down_event(self, event: events.KeyEvent) -> None:
        """Raise for a repeat.

        Raises:
            _RepeatHandlerError: For a press of a key already down.

        """
        if self.scene_manager.is_key_repeat(event=event):
            raise _RepeatHandlerError(event.key)


# The key a nested delivery lets go of: no other key is pressed in that test
NESTED_RELEASE_KEY = pygame.K_b


class _SceneThatDeliversAnEventDuringARepeat(_SceneThatKeepsRunning):
    """A stand-in that asks to quit for a press, and has a repeat's delivery hold another event.

    For a repeat, the engine delivers a release of ``NESTED_RELEASE_KEY`` in the middle (its handler
    asks to quit), then the scene asks to quit itself.
    """

    NAME = 'DeliversAnEventDuringARepeat'

    def on_key_down_event(self, event: events.KeyEvent) -> None:
        """Ask for a press; deliver the nested release, then ask, for a repeat."""
        if self.scene_manager.is_key_repeat(event=event):
            game_engine = required(self.scene_manager.game_engine, what='the game engine')
            game_engine.deliver_pygame_event(
                pygame_event=_key_event(event_type=pygame.KEYUP, key=NESTED_RELEASE_KEY)
            )
        self.scene_manager.quit()

    def on_key_up_event(self, event: events.KeyEvent) -> None:
        """Ask to quit for the nested release; nothing for the held key's own release."""
        if event.key == NESTED_RELEASE_KEY:
            self.scene_manager.quit()


class _RawEventSceneThatAsksToQuitOnEveryKeyPress(_QuietScene):
    """A raw-event scene (``process_event``) asking to quit for every key-down, repeats included.

    It notes each QUIT, which comes to it rather than to the scene manager.
    """

    NAME = 'RawEventAsksToQuitOnEveryKeyPress'

    def __init__(self, options=None, groups=None):
        super().__init__(options=options, groups=groups)
        self.quit_events_taken = 0

    def process_event(self, event: pygame.event.Event) -> None:
        """Ask to quit for a key-down; count a QUIT."""
        if event.type == pygame.KEYDOWN:
            self.scene_manager.quit()
        elif event.type == pygame.QUIT:
            self.quit_events_taken += 1


def _key_event(*, event_type: int, key: int) -> pygame.event.Event:
    """A key's press or release, as SDL reports them, with no modifier held.

    Returns:
        pygame.event.Event: The event.

    """
    return pygame.event.Event(event_type, key=key, mod=0, unicode='', scancode=0)


def _held_presses(*, key: int, presses: int, repeats: int) -> list[pygame.event.Event]:
    """Each press of a key held through SDL's repeats (presses with no release between), let go.

    Returns:
        list[pygame.event.Event]: Per press: its KEYDOWN, a KEYDOWN per repeat, the KEYUP.

    """
    one_press = [
        _key_event(event_type=pygame.KEYDOWN, key=key),
        *(_key_event(event_type=pygame.KEYDOWN, key=key) for _ in range(repeats)),
        _key_event(event_type=pygame.KEYUP, key=key),
    ]
    return one_press * presses


def _run_with_each_event_in_a_frame_of_its_own(
    manager: SceneManager, *, frame_events: list[pygame.event.Event], all_in_one_frame: bool
) -> None:
    """Post the events through the engine, a frame each or all in one, then run two more frames.

    The two after: a QUIT posted in the last event's frame reaches the manager in the next.
    """
    batches = [frame_events] if all_in_one_frame else [[event] for event in frame_events]
    for batch in [*batches, [], []]:
        for event in batch:
            post_input_event(event)
        manager.dt = FRAME_SECONDS
        manager.run_frame()


class TestAHeldKeyAsksToQuitOncePerPress:
    """A quit asked for by a key's press is asked once per press, however long it is held.

    The invariant of the defect class in
    bugs/2026-12-19-holding-esc-on-the-pause-screen-asks-to-quit-on-every-repeat.md: SDL's key
    repeat is a press of a key already down (``HeldPresses``), no new press, so a quit asked for
    while one is delivered posts no QUIT (``SceneManager.deliver_event``). Each stand-in declines
    every QUIT (``agrees_to_quit``) and notes it, so the run goes on and each one is counted, as
    a scene that asks the player first would ask again.
    """

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('all_in_one_frame', [False, True], ids=['frame each', 'one frame'])
    @pytest.mark.parametrize('repeats', [0, 1, 4])
    @pytest.mark.parametrize(
        'key',
        [pygame.K_ESCAPE, pygame.K_q, pygame.K_SPACE, pygame.K_a],
        ids=['Esc', 'Q', 'SPACE', 'A'],
    )
    @pytest.mark.parametrize(
        'scene_class',
        [_SceneThatAsksToQuitOnEveryKeyPress, _SceneThatAsksToQuitOnEveryKeyChord],
        ids=['key-down handler', 'chord handler'],
    )
    def test_each_press_asks_once_whatever_its_repeats(
        self, scene_class, key, repeats, all_in_one_frame
    ):
        """Two presses of a key, each held through its repeats: two QUITs, one per press."""
        with golden_game(scene_class=scene_class, random_seed=1) as manager:
            _run_with_each_event_in_a_frame_of_its_own(
                manager,
                frame_events=_held_presses(key=key, presses=2, repeats=repeats),
                all_in_one_frame=all_in_one_frame,
            )

            scene = manager.active_scene
            assert isinstance(scene, scene_class)
            assert scene.quit_requests_asked == [pygame.QUIT, pygame.QUIT]

    @pytest.mark.draws_frames
    def test_a_quit_the_game_logic_asks_for_while_a_key_repeats_is_posted(self):
        """Only a quit asked during a repeat's delivery is held back, not one from dt_tick.

        Each key-down, repeats included, has the next frame's logic ask: three QUITs.
        """
        with golden_game(scene_class=_SceneThatAsksToQuitFromItsLogic, random_seed=1) as manager:
            _run_with_each_event_in_a_frame_of_its_own(
                manager,
                frame_events=_held_presses(key=pygame.K_a, presses=1, repeats=2),
                all_in_one_frame=False,
            )

            scene = manager.active_scene
            assert isinstance(scene, _SceneThatAsksToQuitFromItsLogic)
            assert scene.quit_requests_asked == [pygame.QUIT] * 3

    @pytest.mark.draws_frames
    def test_a_quit_asked_after_a_repeat_was_delivered_is_posted(self):
        """The repeat's delivery is over: a quit asked for after it, outside any event, posts.

        The held key's press and repeat are delivered in frames of their own; then the test asks,
        as a supervisor or a game's logic would, and the next frame takes the QUIT.
        """
        with golden_game(scene_class=_SceneThatIgnoresKeyReleases, random_seed=1) as manager:
            for event in _held_presses(key=pygame.K_a, presses=1, repeats=1)[:-1]:
                post_input_event(event)
                manager.dt = FRAME_SECONDS
                manager.run_frame()

            manager.quit()
            manager.dt = FRAME_SECONDS
            manager.run_frame()

            scene = manager.active_scene
            assert isinstance(scene, _SceneThatIgnoresKeyReleases)
            assert scene.quit_requests_asked == [pygame.QUIT]

    @pytest.mark.draws_frames
    def test_a_quit_asked_after_a_repeats_handler_raised_is_posted(self):
        """A repeat's handler raised, and the run went on: a later quit still posts.

        The engine goes on after an error in a handler (``deliver_event`` leaves nothing of the
        event for the next one), so the repeat's delivery ends with the error.
        """
        with golden_game(scene_class=_SceneWhoseRepeatHandlerRaises, random_seed=1) as manager:
            press, repeat, _release = _held_presses(key=pygame.K_a, presses=1, repeats=1)
            post_input_event(press)
            manager.dt = FRAME_SECONDS
            manager.run_frame()
            post_input_event(repeat)
            with pytest.raises(_RepeatHandlerError):
                manager.run_frame()

            manager.quit()
            manager.run_frame()

            scene = manager.active_scene
            assert isinstance(scene, _SceneWhoseRepeatHandlerRaises)
            assert scene.quit_requests_asked == [pygame.QUIT]

    @pytest.mark.draws_frames
    def test_an_event_delivered_during_a_repeat_is_judged_on_its_own(self):
        """A release delivered inside a repeat's delivery is judged on its own.

        Its quit posts; the repeat's own quit, asked after it, still posts nothing. Press: one
        QUIT. Repeat: the nested release's QUIT, and none for the repeat. Two in all.
        """
        with golden_game(
            scene_class=_SceneThatDeliversAnEventDuringARepeat, random_seed=1
        ) as manager:
            _run_with_each_event_in_a_frame_of_its_own(
                manager,
                frame_events=_held_presses(key=pygame.K_a, presses=1, repeats=1),
                all_in_one_frame=False,
            )

            scene = manager.active_scene
            assert isinstance(scene, _SceneThatDeliversAnEventDuringARepeat)
            assert scene.quit_requests_asked == [pygame.QUIT, pygame.QUIT]

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('repeats', [0, 2])
    def test_a_raw_event_scene_asks_once_per_press(self, repeats):
        """A ``process_event`` scene's key-down asks once per press, whatever its repeats."""
        with golden_game(
            scene_class=_RawEventSceneThatAsksToQuitOnEveryKeyPress, random_seed=1
        ) as manager:
            _run_with_each_event_in_a_frame_of_its_own(
                manager,
                frame_events=_held_presses(key=pygame.K_a, presses=1, repeats=repeats),
                all_in_one_frame=False,
            )

            scene = manager.active_scene
            assert isinstance(scene, _RawEventSceneThatAsksToQuitOnEveryKeyPress)
            assert scene.quit_events_taken == 1


class TestSceneShake:
    """Test Scene.shake targeting."""

    def setup_method(self):
        """Reset the singleton so each test starts clean."""
        SceneManager._reset()

    def teardown_method(self):
        """Reset the singleton so no shake leaks between tests."""
        SceneManager._reset()

    @staticmethod
    def _shake():
        from glitchygames.effects.shake import Shake, ShakeStyle

        return Shake(style=ShakeStyle.NOISE, strength=5.0, duration=1.0, frequency=5.0)

    def test_default_camera_is_identity(self):
        scene = Scene()
        assert scene.camera.apply(5.0, 7.0) == (5, 7)

    @pytest.mark.expected_log(
        'WARNING',
        'game.scenes',
        'WORLD shake on Scene has no effect: no sprites are positioned through',
    )
    def test_world_shake_on_unapplied_camera_warns_once(self, caplog):
        scene = Scene()
        scene.scene_manager.active_scene = scene
        with caplog.at_level('WARNING', logger='game.scenes'):
            scene.shake(self._shake())
            scene.shake(self._shake())
        warnings = [record for record in caplog.records if 'WORLD shake' in record.getMessage()]
        assert len(warnings) == 1
        assert 'use ShakeTarget.SCREEN' in warnings[0].getMessage()

    def test_world_shake_on_applied_camera_does_not_warn(self, caplog):
        scene = Scene()
        scene.scene_manager.active_scene = scene
        scene.camera.apply(0.0, 0.0)
        with caplog.at_level('WARNING', logger='game.scenes'):
            scene.shake(self._shake())
        assert not [record for record in caplog.records if 'WORLD shake' in record.getMessage()]

    def test_world_on_inactive_scene_raises(self):
        """Cue callbacks run on a cleaned-up scene; WORLD must fail loudly there."""
        from glitchygames.camera import Camera2D

        scene = Scene()
        scene.camera = Camera2D(screen_width=100, screen_height=100)
        scene.scene_manager.active_scene = None
        with pytest.raises(RuntimeError, match='active'):
            scene.shake(self._shake())

    @pytest.mark.expected_log(
        'WARNING',
        'game.scenes',
        'WORLD shake on Scene has no effect: no sprites are positioned through',
    )
    def test_world_on_active_scene_shakes_camera(self):
        from glitchygames.camera import Camera2D

        scene = Scene()
        scene.camera = Camera2D(screen_width=100, screen_height=100)
        scene.scene_manager.active_scene = scene
        scene.shake(self._shake())
        assert scene.camera.shake_effect.is_active

    def test_screen_works_from_any_scene(self):
        from glitchygames.effects.shake import ShakeTarget

        scene = Scene()
        scene.scene_manager.active_scene = None
        scene.shake(self._shake(), targets=ShakeTarget.SCREEN)
        assert scene.scene_manager.screen_shake.is_active
        scene.scene_manager.screen_shake.clear()


class InputDeviceNoticeScene(Scene):
    """A scene that keeps the device notices the scene manager passes on."""

    def __init__(self):
        """Start with no notices."""
        super().__init__()
        self.notices = []

    def on_input_device_added(self, *, device):
        self.notices.append(('added', device.instance_id))

    def on_input_device_removed(self, *, device):
        self.notices.append(('removed', device.instance_id))


class TestInputDeviceNotices:
    """The scene manager passes device notices on to the active scene, if there is one."""

    @staticmethod
    def _device():
        """Return a connected stand-in joystick (a replay's, which needs no hardware).

        Returns:
            The device.

        """
        from glitchygames.input.devices import ReplayJoystick
        from glitchygames.input.input_devices import ConnectedInputDevice
        from tests.input.stand_in_devices import STAND_IN_STICK

        return ConnectedInputDevice(
            descriptor=STAND_IN_STICK,
            joystick=ReplayJoystick(descriptor=STAND_IN_STICK),
            controller=None,
        )

    def test_the_active_scene_hears_of_devices_added_and_removed(self):
        scene = InputDeviceNoticeScene()
        scene.scene_manager.active_scene = scene

        scene.scene_manager.on_input_device_added(device=self._device())
        scene.scene_manager.on_input_device_removed(device=self._device())

        assert scene.notices == [('added', 5), ('removed', 5)]

    def test_without_an_active_scene_nobody_hears_of_them(self):
        scene = InputDeviceNoticeScene()
        scene.scene_manager.active_scene = None

        scene.scene_manager.on_input_device_added(device=self._device())
        scene.scene_manager.on_input_device_removed(device=self._device())

        assert scene.notices == []

    def test_without_an_engine_a_scene_sees_no_devices(self):
        scene = Scene()
        scene.scene_manager.game_engine = None

        assert list(scene.input_devices) == []
        # The default notices do nothing
        scene.on_input_device_added(device=self._device())
        scene.on_input_device_removed(device=self._device())


class SubclassedSceneManager(SceneManager):
    """A scene manager subclass (tests/world/test_finish_frame.py makes one too)."""


def test_each_engine_context_has_its_own_scene_manager():
    """SceneManager() is one per context; resetting one never touches another's (audit C6)."""
    second = EngineContext(name='second')
    default_manager = SceneManager()
    default_manager.frame_number = 7

    with second.active():
        second_manager = SceneManager()
        assert second_manager is not default_manager
        assert second_manager.frame_number == 0
        assert SceneManager() is second_manager
        SceneManager._reset()
        assert SceneManager() is not second_manager

    assert SceneManager() is default_manager
    assert default_manager.frame_number == 7
    assert default_manager._initialized


def test_a_subclass_made_in_one_context_is_not_another_contexts_scene_manager():
    """A subclass's manager made in one context is never SceneManager() in another (BUGS.md #228).

    Item 16: the per-class entries are per context, so the other context makes its own.
    """
    first = EngineContext(name='first')
    second = EngineContext(name='second')

    with first.active():
        subclass_manager = SubclassedSceneManager()
        assert type(subclass_manager) is SubclassedSceneManager

    with second.active():
        second_manager = SceneManager()
        assert second_manager is not subclass_manager
        assert type(second_manager) is SceneManager
        # With no entry of its own here, the subclass answers with this context's base manager
        assert SubclassedSceneManager() is second_manager

    with first.active():
        assert SubclassedSceneManager() is subclass_manager


def test_a_scene_manager_subclass_keeps_the_singleton_rules_of_the_class_attribute():
    """Review Focus 4: the class attribute's inherited lookup, kept exactly.

    A subclass with no entry of its own answers with its base class's manager; its _reset()
    uninitializes the manager it answered with and gives it an entry of its own (None).
    """
    base_manager = SceneManager()
    assert SubclassedSceneManager() is base_manager

    SubclassedSceneManager._reset()
    assert not base_manager._initialized
    subclass_manager = SubclassedSceneManager()
    assert type(subclass_manager) is SubclassedSceneManager
    assert SceneManager() is base_manager
    assert base_manager._initialized

    SubclassedSceneManager._reset()
    assert not subclass_manager._initialized
    assert base_manager._initialized
    assert SceneManager() is base_manager
    assert SubclassedSceneManager() is not subclass_manager
    SubclassedSceneManager._reset()


# What a scene manager raises when a value its own code always sets is missing
# (glitchygames.checks.required: "<what> is missing")
NO_ACTIVE_SCENE = "the scene manager's active scene is missing"
NO_GAME_ENGINE = "the scene manager's game engine is missing"

# The scene manager's steps that work on the active scene: each with the keyword arguments it takes
STEPS_ON_THE_ACTIVE_SCENE = (
    ('_run_scene_frame', {}),
    ('_aim_active_camera', {'scene_dt': 0.0}),
    ('_update_scene', {'scene_dt': 0.0}),
    ('_render_scene', {}),
    ('_update_display', {}),
    ('_set_display_caption', {}),
    ('_configure_scene_fps', {}),
    ('_log_scene_rendering_info', {}),
    ('_force_scene_redraw', {}),
    ('_redraw_scene_background', {}),
)


class TestMissingValuesStopTheSceneManager:
    """A step that needs a value the scene manager always has stops when that value is missing.

    Each of these is a bug, never a game's mistake (frames run only while a scene is active; a
    running game has an engine; a presenting frame has a display surface), so the step stops
    with an error instead of failing later on None.
    """

    @pytest.fixture
    def scene_manager(self):
        """Give each test a fresh scene manager with no active scene and no game engine.

        Yields:
            SceneManager: The fresh scene manager.

        """
        SceneManager._reset()
        scene_manager = SceneManager()
        scene_manager.active_scene = None
        scene_manager.game_engine = None
        yield scene_manager
        SceneManager._reset()

    @pytest.mark.parametrize(
        ('step', 'keyword_arguments'),
        STEPS_ON_THE_ACTIVE_SCENE,
        ids=[step for step, _ in STEPS_ON_THE_ACTIVE_SCENE],
    )
    def test_a_step_on_the_active_scene_stops_without_one(
        self, scene_manager, step, keyword_arguments
    ):
        """Each step that works on the active scene stops when no scene is active."""
        with pytest.raises(MissingValueError, match=f'^{re.escape(NO_ACTIVE_SCENE)}$'):
            getattr(scene_manager, step)(**keyword_arguments)

    def test_a_game_event_stops_without_a_game_engine(self, scene_manager):
        """A game event is dispatched through the engine's registry, so it needs an engine."""
        with pytest.raises(MissingValueError, match=f'^{re.escape(NO_GAME_ENGINE)}$'):
            scene_manager.on_game_event(events.HashableEvent(events.GAMEEVENT, subtype=1))

    def test_registering_a_game_event_stops_without_a_game_engine(self, scene_manager):
        """Registering a game event writes the engine's registry, so it needs an engine."""
        with pytest.raises(MissingValueError, match=f'^{re.escape(NO_GAME_ENGINE)}$'):
            scene_manager.register_game_event(event_type=1, callback=lambda event: None)

    def test_a_transition_frame_stops_without_a_display_surface(self, scene_manager, mocker):
        """A transition frame draws its effect on the display surface, so it needs one."""
        transition = mocker.Mock(**{'update.return_value': False})
        scene_manager._active_transition = transition
        mocker.patch.object(scene_manager, '_update_frame_services')
        scene_manager.screen = None

        with pytest.raises(
            MissingValueError, match=f'^{re.escape("the scene manager's screen is missing")}$'
        ):
            scene_manager._run_frame_contents()

        transition.render.assert_not_called()

    def test_a_playback_frame_time_stops_when_the_scope_never_asked_its_doors(self, scene_manager):
        """A playback scope's frame time is asked as each frame ends, so it is never missing."""
        scene_manager._playback_session = types.SimpleNamespace(
            sources=types.SimpleNamespace(installed_frame_seconds=None)
        )

        missing = 'the frame time the playback scope asked its doors for is missing'
        with pytest.raises(MissingValueError, match=f'^{re.escape(missing)}$'):
            scene_manager._installed_doors_frame_seconds(frame_dt=0.0)
