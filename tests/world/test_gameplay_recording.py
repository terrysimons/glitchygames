"""Gameplay recording through the real engine (``--record-trace``, ``--random-seed``).

The engine tests run ``GameEngine.start()`` and ``SceneManager.start()`` headless, with the
scene manager's clock replaced by a fake one and input posted into pygame's real event queue,
so every recorded value goes through the real frame loop and event dispatch. The golden test
runs a golden input script through the engine's golden-trace harness
(``glitchygames/replay/tools/golden_traces.py``) with recording on and checks the recording's
sprites against the harness's own frames.
"""

from __future__ import annotations

import contextlib
import errno
import gzip
import importlib.metadata
import itertools
import json
import logging
import os
import platform
import signal
import sys
import threading
from datetime import datetime
from typing import TYPE_CHECKING, Any, ClassVar, Self, override

import pygame
import pytest

from glitchygames import tracing as tracing_module
from glitchygames.effects.shake import Shake, ShakeStyle
from glitchygames.engine import game_engine as game_engine_module
from glitchygames.events import FPSEVENT
from glitchygames.events.controller import ControllerEventManager
from glitchygames.exit_codes import ExitCode
from glitchygames.host import HostSources
from glitchygames.input import devices as devices_module
from glitchygames.input.devices import MidiPortInfo
from glitchygames.input.stand_in_devices import StandInDeviceSources, stand_in_registry
from glitchygames.input.state import IDLE_INPUT, apply_snapshot_changes
from glitchygames.live_sources import LiveSources
from glitchygames.logical_names import logical_name
from glitchygames.output_files import partial_path
from glitchygames.process import OutputCapture, run_command
from glitchygames.randomness import engine_random
from glitchygames.recording import (
    CONTROL_EVENTS_FIELD,
    DEVICE_ENUMERATION_FIELD,
    DEVICES_OPENED_FIELD,
    DT_FIELD,
    EVENT_BATCHES_FIELD,
    EXTERNAL_ORIGIN,
    FONTS_HEADER_FIELD,
    GAME_HEADER_FIELD,
    INPUT_CHANGES_FIELD,
    INTERNAL_ORIGIN,
    MIDI_PORTS_HEADER_FIELD,
    RECORDING_SOURCE,
    SAVES_HEADER_FIELD,
    SAVES_OPENED_FIELD,
    SCENE_START_FIELD,
    RecordingSources,
    TraceRecordingAlreadyStartedError,
    UnrepresentableValue,
    event_from_record,
)
from glitchygames.recording_history import CONTENT_HASH_FIELD, PROCESSING_SECONDS_FIELD
from glitchygames.replay.tools.golden_traces import (
    FRAME_SECONDS,
    GoldenTraceEngine,
    GoldenTraceSceneManager,
    InputScript,
    command_line,
    record_trace,
)
from glitchygames.scene_start import SceneStart
from glitchygames.scenes import Scene, SceneManager
from glitchygames.sources import active_sources, install_sources
from glitchygames.sprites.root_sprite import RootSprite
from glitchygames.state import DiskSaveManager, MemorySaveManager
from glitchygames.state.sandbox import open_saves
from glitchygames.supervision import BREAKPOINT_KIND
from glitchygames.tracing import TraceWriter, read_trace_result
from glitchygames.transitions import FadeTransition
from tests.stand_in_harness_games import (
    TOWER_FIRST_HOP_FRAME,
    TOWER_RECORDED_FRAMES,
    TOWER_RIDE_HOP_FRAME,
    TOWER_WALK_RIGHT_FRAME,
    TowerFloorScene,
    tower_script,
)
from tests.unhandled_events_raise import UNHANDLED_EVENTS_FLAG

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Sequence
    from pathlib import Path

    from glitchygames.events.base import MouseButtonEvent, MouseMotionEvent

# Each perf_counter() read advances the fake clock by this much, so frame times differ by
# frame (a frame reads the clock a different number of times than the loop's first read)
FAKE_CLOCK_STEP_SECONDS = 0.004
RECORDING_RESOLUTION = '320x240'
RANDOM_SEED = 123

# The live door's frame times in test_recording_holds_header_dt_and_events, in turn: they differ,
# so the recording must hold each frame's own (exact binary fractions, near the fake clock's)
VARYING_LIVE_FRAME_SECONDS = (1 / 128, 1 / 64)

# The departure scene starts its transition in this frame; the transition runs this many frames
TRANSITION_START_FRAME = 3
TRANSITION_FRAME_COUNT = 4
# The arrival scene posts QUIT in its frame with this index (0 = its first frame)
ARRIVAL_QUIT_FRAME = 2

# Key and mouse events are the scripted input; the host environment posts others (window events)
# A type no handler takes: the engine reports it as unhandled
UNHANDLED_EVENT_TYPE = pygame.USEREVENT + 40

SCRIPTED_EVENT_TYPES = frozenset({
    UNHANDLED_EVENT_TYPE,
    pygame.KEYDOWN,
    pygame.KEYUP,
    pygame.MOUSEMOTION,
    pygame.MOUSEBUTTONDOWN,
    pygame.MOUSEBUTTONUP,
    pygame.QUIT,
})

# The fields a recording adds to each sprite frame (each format-3 field only where not empty)
RECORDING_FRAME_FIELDS = frozenset({
    DT_FIELD,
    EVENT_BATCHES_FIELD,
    INPUT_CHANGES_FIELD,
    CONTROL_EVENTS_FIELD,
    DEVICES_OPENED_FIELD,
    SAVES_OPENED_FIELD,
    DEVICE_ENUMERATION_FIELD,
    SCENE_START_FIELD,
    PROCESSING_SECONDS_FIELD,
    CONTENT_HASH_FIELD,
})

# The app name the save-opening stand-in opens its saves under (PaddleSlap opens 'paddleslap')
SAVE_OPENING_APP_NAME = 'stand-in-saves'


class FakePerfCounter:
    """A perf_counter() that advances a fixed step on every read."""

    def __init__(self) -> None:
        """Start at 100 seconds."""
        self.now_seconds = 100.0

    def __call__(self) -> float:
        """Advance, then return the time.

        Returns:
            The fake time in seconds.

        """
        self.now_seconds += FAKE_CLOCK_STEP_SECONDS
        return self.now_seconds


class Script:
    """Input and observations shared by the test scenes (reset by each test)."""

    # Logic frame number -> events the scene or transition posts at the start of that frame
    events_by_frame: ClassVar[dict[int, list[pygame.event.Event]]] = {}
    # The dt each frame's logic received, in frame order (Scene.dt_tick or Transition.update)
    logic_dts: ClassVar[list[float]] = []
    # Called by the departure scene in the frame with this number, if set
    action_frame: ClassVar[int | None] = None
    action: ClassVar[Callable[[], None] | None] = None

    @classmethod
    def reset(cls) -> None:
        """Clear the script and the observations."""
        cls.events_by_frame = {}
        cls.logic_dts = []
        cls.action_frame = None
        cls.action = None

    @classmethod
    def start_logic_frame(cls, dt: float) -> int:
        """Record the frame's dt and post its scripted events.

        Args:
            dt: The dt the frame's logic received.

        Returns:
            The frame number.

        """
        frame_number = len(cls.logic_dts)
        cls.logic_dts.append(dt)
        for event in cls.events_by_frame.get(frame_number, []):
            pygame.event.post(event)
        if cls.action is not None and cls.action_frame == frame_number:
            cls.action()
        return frame_number


class Marker(RootSprite):
    """A small sprite that moves one pixel right every logic frame."""

    def __init__(self, *, x: int) -> None:
        """Create the sprite at (x, 10)."""
        super().__init__()
        self.image = pygame.Surface((4, 4))
        self.rect = self.image.get_rect(topleft=(x, 10))

    def update_nested_sprites(self) -> None:
        """Do nothing: Scene.update() calls this on every sprite, and this one has none."""


def open_the_recording_tests_saves() -> None:
    """Open the recording test's save store, as a game's action does."""
    open_saves(app_name='recording-test')


class ScriptedTransition(FadeTransition):
    """A fade that lasts exactly TRANSITION_FRAME_COUNT frames and posts the script's events."""

    def __init__(self) -> None:
        """Create a fade long enough that only the frame count ends it."""
        super().__init__(duration=1000.0)
        self.updates = 0

    @override
    def update(self, dt: float) -> bool:
        """Record dt and post events like a scene frame; finish after the scripted frames.

        Returns:
            True on the last scripted frame.

        """
        Script.start_logic_frame(dt)
        super().update(dt)
        self.updates += 1
        return self.updates >= TRANSITION_FRAME_COUNT


class ArrivalRecordedScene(Scene):
    """The scene after the transition: its sprite keeps moving; it quits when scripted."""

    NAME = 'Arrival'
    VERSION = '1.0'

    def __init__(self: Self, options: dict[str, Any] | None = None, groups: Any = None) -> None:
        """Add the marker sprite."""
        super().__init__(options=options, groups=groups)
        self.marker = Marker(x=100)
        self.all_sprites.add(self.marker)

    @override
    def dt_tick(self: Self, dt: float) -> None:
        """Run one logic frame, ignoring the engine's capture tick when a transition starts."""
        # SceneManager._start_transition ticks the incoming scene once (0.001 s) to capture its
        # screenshot, inside the frame that requested the transition: not a frame of its own
        if SceneManager()._pending_transition is not None:
            super().dt_tick(dt)
            return
        super().dt_tick(dt)
        Script.start_logic_frame(dt)
        self.marker.rect.x += 1
        self.marker.dirty = 1

    @override
    def on_mouse_motion_event(self: Self, event: MouseMotionEvent) -> None:
        """Ignore it: the script's mouse is there for the recording to hold."""

    @override
    def on_mouse_button_up_event(self: Self, event: MouseButtonEvent) -> None:
        """Ignore it: the script's mouse is there for the recording to hold."""


class DepartureRecordedScene(ArrivalRecordedScene):
    """The game scene: starts a transition to an ArrivalRecordedScene in a scripted frame."""

    NAME = 'Departure'

    def __init__(self: Self, options: dict[str, Any] | None = None, groups: Any = None) -> None:
        """Add the marker sprite at x=0."""
        super().__init__(options=options, groups=groups)
        self.marker.rect.x = 0

    @override
    def dt_tick(self: Self, dt: float) -> None:
        """Run one logic frame; start the transition in TRANSITION_START_FRAME."""
        super().dt_tick(dt)
        if len(Script.logic_dts) - 1 == TRANSITION_START_FRAME:
            self.transition_to(ArrivalRecordedScene(options=self.options), ScriptedTransition())


class SaveOpeningScene(Scene):
    """A stand-in game that opens its save store in ``__init__``, as PaddleSlap does.

    PaddleSlap opens ``open_saves(app_name='paddleslap')`` while it is built
    (src/games/paddleslap/src/paddleslap/__init__.py:167), before any recording starts.
    """

    NAME = 'Save Opening'
    VERSION = '1.0'

    def __init__(self: Self, options: dict[str, Any] | None = None, groups: Any = None) -> None:
        """Open the saves while the scene is built."""
        super().__init__(options=options, groups=groups)
        self.saves = open_saves(app_name=SAVE_OPENING_APP_NAME)


# A child game that sends itself SIGTERM in its third frame (a real signal, delivered by the OS)
SELF_TERMINATING_GAME_SOURCE = """\
import os
import signal

from glitchygames.engine import GameEngine
from glitchygames.scenes import Scene

SIGNAL_FRAME = 3


class SelfTerminatingGame(Scene):
    NAME = 'SelfTerminatingGame'

    def __init__(self, options=None, groups=None):
        super().__init__(options=options, groups=groups)
        self.frames = 0

    def dt_tick(self, dt):
        self.frames += 1
        if self.frames == SIGNAL_FRAME:
            os.kill(os.getpid(), signal.SIGTERM)


if __name__ == '__main__':
    GameEngine(game=SelfTerminatingGame).start()
"""
# Windows delivers no SIGTERM: os.kill(pid, SIGTERM) calls TerminateProcess with exit code 15,
# so no handler runs (only CTRL_C_EVENT and CTRL_BREAK_EVENT are delivered; SIGBREAK, its real
# external stop, has its own tests)
SKIP_WITHOUT_A_DELIVERABLE_SIGTERM = pytest.mark.skipif(
    sys.platform == 'win32',
    reason='os.kill(SIGTERM) is TerminateProcess on Windows: no handler can run',
)

# A child game that only runs a few frames is killed after this long
SIGNAL_CHILD_TIMEOUT_SECONDS = 120.0


def run_self_terminating_game(*, game_file: Path, extra_arguments: tuple[str, ...]):
    """Run SELF_TERMINATING_GAME_SOURCE --headless as a child, with no preset SDL signal hint.

    Returns:
        The finished process (subprocess.CompletedProcess, output captured).

    """
    environment = {
        name: value for name, value in os.environ.items() if name != 'SDL_NO_SIGNAL_HANDLERS'
    }
    return run_command(
        command=[
            sys.executable,
            str(game_file),
            '--target-fps',
            '0',
            '--log-level',
            'error',
            '--resolution',
            '320x240',
            '--headless',
            UNHANDLED_EVENTS_FLAG,
            *extra_arguments,
        ],
        environment=environment,
        timeout_seconds=SIGNAL_CHILD_TIMEOUT_SECONDS,
        capture_output=OutputCapture.TOGETHER,
    )


def call_signal_handler(*, signal_number: int) -> None:
    """Call the installed handler of a signal the way the delivered signal would."""
    handler = signal.getsignal(signal_number)
    assert callable(handler), f'No handler is installed for {signal_number} (found {handler!r})'
    handler(signal_number, None)


def platform_signal(signal_name: str) -> int:
    """Return a signal's number, skipping the test where this platform does not have it.

    Returns:
        The signal number.

    """
    if not hasattr(signal, signal_name):
        pytest.skip(f'signal.{signal_name} does not exist on this platform')
    return getattr(signal, signal_name)


def _key(event_type: int, key: int, *, unicode: str = '') -> pygame.event.Event:
    return pygame.event.Event(event_type, key=key, mod=0, unicode=unicode, scancode=0, window=None)


def _mouse_button(event_type: int, *, pos: tuple[int, int]) -> pygame.event.Event:
    return pygame.event.Event(event_type, pos=pos, button=1, touch=False, window=None)


@contextlib.contextmanager
def engine_run_environment(mocker) -> Generator[FakePerfCounter]:
    """Prepare a real engine run: fake clock, fresh singletons, pygame left initialized.

    Args:
        mocker: pytest-mock's fixture.

    Yields:
        The fake clock the scene manager reads.

    """
    Script.reset()
    fake_perf_counter = FakePerfCounter()
    mocker.patch('glitchygames.clock.raw_counter_seconds', new=fake_perf_counter)
    # GameEngine._shutdown quits pygame; later tests on this worker still need it
    mocker.patch.object(pygame, 'quit')
    real_display_quit = pygame.display.quit
    display_quit = mocker.patch.object(pygame.display, 'quit')
    # ...but --headless's restart of a display on a real video driver (SDL_VIDEODRIVER=cocoa)
    # must really close it, or the run stays on that driver
    enter_headless_mode = game_engine_module.GameEngine._enter_headless_mode

    def enter_headless_mode_closing_the_display(engine: game_engine_module.GameEngine) -> None:
        display_quit.side_effect = real_display_quit
        try:
            enter_headless_mode(engine)
        finally:
            display_quit.side_effect = None

    mocker.patch.object(
        game_engine_module.GameEngine,
        '_enter_headless_mode',
        enter_headless_mode_closing_the_display,
    )
    # --headless sets the SDL driver variables; the test's own values come back afterwards
    mocker.patch.dict(os.environ)
    GoldenTraceSceneManager.install()
    try:
        yield fake_perf_counter
    finally:
        # A refused --headless run on a real video driver closed the display and opened none:
        # no video system, no queued events (the next test's autouse fixture opens a display)
        if pygame.display.get_init():
            pygame.event.clear()
        GoldenTraceSceneManager.uninstall()


# The command line run_engine gives every engine before its own arguments
RUN_ENGINE_ARGUMENTS = (
    '--resolution',
    RECORDING_RESOLUTION,
    '--log-level',
    'warning',
    '--input-mode',
    'joystick',
    '--target-fps',
    '0',
    '--fps-log-interval-ms',
    '1000000000',
)


def build_engine(*, scene_class: type[Scene], arguments: Sequence[str]) -> GoldenTraceEngine:
    """Construct (not start) the engine with a game scene, on a given command line.

    Args:
        scene_class: The game scene.
        arguments: The whole command line (RUN_ENGINE_ARGUMENTS and any extra arguments).

    Returns:
        The engine, constructed.

    """
    with command_line(list(arguments)):
        return GoldenTraceEngine(game=scene_class)


def run_engine(*arguments: str) -> GoldenTraceEngine:
    """Construct and start the engine with DepartureRecordedScene until the game quits.

    Args:
        *arguments: Extra command-line arguments.

    Returns:
        The engine, after GameEngine.start() returned (shut down).

    """
    engine = build_engine(
        scene_class=DepartureRecordedScene, arguments=(*RUN_ENGINE_ARGUMENTS, *arguments)
    )
    engine.start()
    return engine


def _scripted_events(frame: dict[str, Any]) -> list[pygame.event.Event]:
    """Decode the scripted events of a frame's single batch (environment events left out)."""
    (batch,) = frame[EVENT_BATCHES_FIELD]
    return [event_from_record(record) for record in batch if record['type'] in SCRIPTED_EVENT_TYPES]


def _origins(frame: dict[str, Any], event_type: int) -> set[str]:
    return {
        record['origin']
        for batch in frame[EVENT_BATCHES_FIELD]
        for record in batch
        if record['type'] == event_type
    }


def _event_summary(events: list[pygame.event.Event]) -> list[tuple[int, dict[str, Any]]]:
    return [(event.type, event.dict) for event in events]


def _schedule_quit_in_arrival() -> None:
    quit_frame = TRANSITION_START_FRAME + TRANSITION_FRAME_COUNT + 1 + ARRIVAL_QUIT_FRAME
    Script.events_by_frame.setdefault(quit_frame, []).append(pygame.event.Event(pygame.QUIT))


def _assert_recording_header(header: dict[str, Any]) -> None:
    """Check a run_engine recording's header: seed, versions, screen size and options."""
    assert header['source'] == RECORDING_SOURCE
    assert header['frame_seconds'] is None
    assert header['random_seed'] == RANDOM_SEED
    assert header['game_class'] == 'DepartureRecordedScene'
    assert header['game_module'] == DepartureRecordedScene.__module__
    assert header['game'] == logical_name(scene_class=DepartureRecordedScene)
    assert header['scene_class'] == 'DepartureRecordedScene'
    assert header['engine_version'] == importlib.metadata.version('glitchygames')
    assert header['pygame_version'] == pygame.version.ver
    assert header['python_version'] == platform.python_version()
    assert header['screen_size'] == [320, 240]
    assert datetime.fromisoformat(header['recorded_at']).tzinfo is not None
    options = header['options']
    assert options['target_fps'] == 0.0
    assert options['timer_backend'] == 'auto'
    assert options['input_mode'] == 'joystick'
    assert options['resolution'] == RECORDING_RESOLUTION
    assert options['random_seed'] == RANDOM_SEED


class PayloadObject:
    """A Python object in an event payload, which a recording cannot store."""


PAYLOAD_TYPE_NAME = f'{PayloadObject.__module__}.PayloadObject'


class TestRecordingThroughTheEngine:
    """--record-trace records the real loop: header, dt and the raw event batches."""

    @pytest.mark.draws_frames
    def test_recording_holds_header_dt_and_events(self, mocker, tmp_path):
        """A run with a transition and scripted input is recorded frame by frame."""
        path = tmp_path / 'session.jsonl.gz'
        with engine_run_environment(mocker):
            first_frame_events = [
                _key(pygame.KEYDOWN, pygame.K_a, unicode='é'),
                _key(pygame.KEYUP, pygame.K_a, unicode='é'),
            ]
            motion = pygame.event.Event(
                pygame.MOUSEMOTION,
                pos=(10, 20),
                rel=(1, 2),
                buttons=(0, 0, 0),
                touch=False,
                window=None,
            )
            # Transition frames: presses and motion are discarded, releases delivered
            first_transition_frame = TRANSITION_START_FRAME + 1
            transition_presses = [
                _key(pygame.KEYDOWN, pygame.K_b),
                _mouse_button(pygame.MOUSEBUTTONDOWN, pos=(5, 6)),
            ]
            transition_releases = [
                _key(pygame.KEYUP, pygame.K_b),
                _mouse_button(pygame.MOUSEBUTTONUP, pos=(5, 6)),
            ]
            unhandled = pygame.event.Event(UNHANDLED_EVENT_TYPE, payload=PayloadObject())
            Script.events_by_frame = {
                1: first_frame_events,
                2: [motion, unhandled],
                first_transition_frame + 1: [
                    transition_presses[0],
                    transition_releases[0],
                    transition_presses[1],
                    transition_releases[1],
                ],
            }
            _schedule_quit_in_arrival()
            # The live door answers with frame times that differ from frame to frame (the
            # harness would serve each the same FRAME_SECONDS), so the recording must hold
            # each frame's own
            scripted_frame_seconds = itertools.cycle(VARYING_LIVE_FRAME_SECONDS)
            mocker.patch.object(
                LiveSources,
                'frame_seconds',
                side_effect=lambda *, measured: next(scripted_frame_seconds),
            )

            engine = run_engine('--record-trace', str(path), '--random-seed', str(RANDOM_SEED))

            result = read_trace_result(path=path)

        assert result.is_complete
        header = result.trace
        _assert_recording_header(header)

        frames = header['frames']
        # One recorded frame per logic frame, each with the dt that logic received
        assert [frame[DT_FIELD] for frame in frames] == Script.logic_dts
        assert len({frame[DT_FIELD] for frame in frames}) > 1
        assert [frame['frame'] for frame in frames] == list(range(len(frames)))

        # The engine reads SDL's queue once per frame, transition frames included
        assert all(len(frame[EVENT_BATCHES_FIELD]) == 1 for frame in frames)
        assert _event_summary(_scripted_events(frames[1])) == _event_summary(first_frame_events)
        # The unhandled event is in its raw batch; its payload object is marked, not dropped
        assert _event_summary(_scripted_events(frames[2])) == [
            (pygame.MOUSEMOTION, motion.dict),
            (UNHANDLED_EVENT_TYPE, {'payload': UnrepresentableValue(type_name=PAYLOAD_TYPE_NAME)}),
        ]
        assert UNHANDLED_EVENT_TYPE in engine.unhandled_events
        # The transition frame's drained batch is recorded raw, in queue order: the presses the
        # transition discarded and the releases it delivered
        transition_frame = frames[first_transition_frame + 1]
        assert _event_summary(_scripted_events(transition_frame)) == _event_summary([
            transition_presses[0],
            transition_releases[0],
            transition_presses[1],
            transition_releases[1],
        ])
        assert [event.type for event in _scripted_events(frames[-1])] == [pygame.QUIT]
        # Posted here as stand-ins for SDL input: external (except the custom type)
        assert _origins(frames[1], pygame.KEYDOWN) == {EXTERNAL_ORIGIN}
        assert _origins(frames[-1], pygame.QUIT) == {EXTERNAL_ORIGIN}
        assert _origins(frames[2], UNHANDLED_EVENT_TYPE) == {INTERNAL_ORIGIN}

        # The departure scene is recorded up to the frame that started the transition; the
        # arrival scene (already active during the transition) from then on
        scenes = [frame['scene'] for frame in frames]
        assert scenes[:TRANSITION_START_FRAME] == ['DepartureRecordedScene'] * 3
        assert set(scenes[TRANSITION_START_FRAME:]) == {'ArrivalRecordedScene'}
        marker_x = [frame['sprites'][0]['rect'][0] for frame in frames]
        assert marker_x[:TRANSITION_START_FRAME] == [1, 2, 3]
        assert marker_x[-1] == 100 + ARRIVAL_QUIT_FRAME + 1

    @pytest.mark.draws_frames
    def test_engine_posted_events_are_internal(self, mocker, tmp_path):
        """FPS events and quit_game()'s QUIT, posted by the engine, are recorded as internal."""
        path = tmp_path / 'session.jsonl.gz'
        with engine_run_environment(mocker):
            Script.action_frame = 2
            Script.action = lambda: SceneManager().quit_game()
            # A 1 ms FPS interval posts an FPS event almost every frame
            run_engine('--record-trace', str(path), '--fps-log-interval-ms', '1')

        frames = read_trace_result(path=path).trace['frames']
        fps_origins = set().union(*(_origins(frame, FPSEVENT) for frame in frames))
        assert fps_origins == {INTERNAL_ORIGIN}
        # quit_game() posts from frame 2's logic, before that frame's pump, which returns it;
        # the game ends after frame 2
        assert _origins(frames[-1], pygame.QUIT) == {INTERNAL_ORIGIN}
        assert len(frames) == 3

    @pytest.mark.draws_frames
    def test_scene_change_starts_a_keyframe(self, mocker, tmp_path):
        """The frame whose scene differs from the one before is a keyframe on disk."""
        path = tmp_path / 'session.jsonl.gz'
        with engine_run_environment(mocker):
            _schedule_quit_in_arrival()
            run_engine('--record-trace', str(path))

        with gzip_lines(path) as lines:
            kinds = [line['kind'] for line in lines[1:]]

        expected_keyframes = {0, TRANSITION_START_FRAME}
        assert [index for index, kind in enumerate(kinds) if kind == 'keyframe'] == sorted(
            expected_keyframes
        )

    @pytest.mark.draws_frames
    def test_teardown_logs_path_and_frame_count(self, mocker, tmp_path, caplog):
        """The recorder logs where it wrote and how many frames, once, at teardown."""
        path = tmp_path / 'session.jsonl.gz'
        with engine_run_environment(mocker), caplog.at_level('INFO', logger='game.recording'):
            _schedule_quit_in_arrival()
            run_engine('--record-trace', str(path))

        frame_count = len(read_trace_result(path=path).trace['frames'])
        recording_messages = [
            record.getMessage() for record in caplog.records if record.name == 'game.recording'
        ]
        assert recording_messages == [f'Recorded {frame_count} frames to {path}']

    @pytest.mark.draws_frames
    def test_off_by_default(self, mocker, tmp_path, monkeypatch):
        """Without --record-trace no recorder is constructed and no file is written."""
        monkeypatch.chdir(tmp_path)
        recorder_class = mocker.patch.object(game_engine_module, 'GameplayRecorder')
        with engine_run_environment(mocker):
            _schedule_quit_in_arrival()
            engine = run_engine()

        recorder_class.assert_not_called()
        assert engine.trace_recorder is None
        assert list(tmp_path.iterdir()) == []
        assert len(Script.logic_dts) == TRANSITION_START_FRAME + TRANSITION_FRAME_COUNT + 4

    @pytest.mark.draws_frames
    def test_frame_ending_with_no_scene_is_still_recorded(self, mocker, tmp_path):
        """A transition to None ends the game; that last frame is written with no scene."""
        path = tmp_path / 'session.jsonl.gz'

        def transition_to_nothing() -> None:
            active_scene = SceneManager().active_scene
            assert active_scene is not None
            active_scene.transition_to(None, ScriptedTransition())

        with engine_run_environment(mocker):
            Script.action_frame = 1
            Script.action = transition_to_nothing
            run_engine('--record-trace', str(path))

        result = read_trace_result(path=path)
        frames = result.trace['frames']
        assert result.is_complete
        assert [frame['frame'] for frame in frames] == [0, 1]
        assert frames[1]['scene'] is None
        assert frames[1]['sprites'] == []

    # Every case draws where it runs (SIGBREAK only on Windows, never judged on macOS)
    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        ('signal_name', 'expected_exit_code'),
        [
            ('SIGTERM', ExitCode.TERMINATED),
            ('SIGHUP', ExitCode.HANGUP),
            ('SIGBREAK', ExitCode.BREAK),
        ],
    )
    def test_a_terminating_signal_ends_the_run_and_closes_the_recording(
        self, mocker, tmp_path, signal_name, expected_exit_code
    ):
        """The signal while recording unwinds through the shutdown path; the file is complete."""
        signal_number = platform_signal(signal_name)
        path = tmp_path / 'session.jsonl.gz'
        previous_handler = signal.signal(signal_number, signal.SIG_DFL)
        try:
            with engine_run_environment(mocker):
                # Call the installed handler as the signal would (a real signal with no
                # handler installed would kill the test worker)
                Script.action_frame = 2
                Script.action = lambda: call_signal_handler(signal_number=signal_number)
                with pytest.raises(SystemExit) as exit_info:
                    run_engine('--record-trace', str(path))
            handler_after_run = signal.getsignal(signal_number)
        finally:
            signal.signal(signal_number, previous_handler)

        result = read_trace_result(path=path)
        assert exit_info.value.code == expected_exit_code
        assert result.is_complete
        # Frames 0 and 1 finished; frame 2 was interrupted inside its logic
        assert [frame['frame'] for frame in result.trace['frames']] == [0, 1]
        assert handler_after_run == signal.SIG_DFL

    @pytest.mark.draws_frames
    def test_sigint_ends_the_run_and_closes_the_recording(self, mocker, tmp_path):
        """Ctrl-C (KeyboardInterrupt) while recording still closes the file at teardown."""
        path = tmp_path / 'session.jsonl.gz'

        def interrupt() -> None:
            raise KeyboardInterrupt

        with engine_run_environment(mocker):
            Script.action_frame = 1
            Script.action = interrupt
            with pytest.raises(SystemExit) as exit_info:
                run_engine('--record-trace', str(path))

        result = read_trace_result(path=path)
        assert exit_info.value.code == ExitCode.INTERRUPTED
        assert result.is_complete
        assert [frame['frame'] for frame in result.trace['frames']] == [0]

    @pytest.mark.expected_log(
        'ERROR', 'game.recording', 'could not be written: No space left on device'
    )
    @pytest.mark.draws_frames
    def test_a_recording_that_fails_part_way_ends_the_run_cannot_write_output(
        self, mocker, tmp_path, caplog
    ):
        """The disk fills on frame 2: one error line, the frames before kept (BUGS.md #82)."""
        path = tmp_path / 'session.jsonl.gz'
        real_write_frame = TraceWriter.write_frame
        frames_written: list[int] = []

        def write_until_the_disk_fills(writer: TraceWriter, **arguments: Any) -> None:
            # Frames 0 and 1 fit
            if len(frames_written) == 2:
                raise OSError(errno.ENOSPC, 'No space left on device')
            frames_written.append(len(frames_written))
            real_write_frame(writer, **arguments)

        mocker.patch.object(
            TraceWriter, 'write_frame', autospec=True, side_effect=write_until_the_disk_fills
        )
        with engine_run_environment(mocker), pytest.raises(SystemExit) as exit_info:
            run_engine('--record-trace', str(path))

        assert exit_info.value.code == ExitCode.CANNOT_WRITE_OUTPUT
        result = read_trace_result(path=path)
        assert result.is_complete
        assert [frame['frame'] for frame in result.trace['frames']] == [0, 1]
        failures = [
            record for record in caplog.records if 'could not be written' in record.getMessage()
        ]
        assert len(failures) == 1
        assert 'No space left on device' in failures[0].getMessage()
        # One line, not a traceback
        assert failures[0].exc_info is None

    @pytest.mark.expected_log('ERROR', 'game.recording', 'could not be written: Input/output error')
    @pytest.mark.draws_frames
    def test_a_recording_that_fails_to_close_ends_the_run_cannot_write_output(
        self, mocker, tmp_path
    ):
        """The last write (the gzip trailer, at teardown) fails: the teardown still finishes."""
        path = tmp_path / 'session.jsonl.gz'
        real_close = TraceWriter.close

        def close_then_fail(writer: TraceWriter) -> None:
            real_close(writer)
            raise OSError(errno.EIO, 'Input/output error')

        mocker.patch.object(TraceWriter, 'close', autospec=True, side_effect=close_then_fail)
        with engine_run_environment(mocker):
            _schedule_quit_in_arrival()
            with pytest.raises(SystemExit) as exit_info:
                run_engine('--record-trace', str(path))

        assert exit_info.value.code == ExitCode.CANNOT_WRITE_OUTPUT

    # Every case draws where it runs (SIGBREAK only on Windows, never judged on macOS)
    @pytest.mark.draws_frames
    @pytest.mark.parametrize('signal_name', ['SIGTERM', 'SIGHUP', 'SIGBREAK'])
    def test_existing_signal_handler_is_left_alone(self, mocker, tmp_path, signal_name):
        """A game that installed its own handler for a signal (Bitmappy) keeps it."""
        signal_number = platform_signal(signal_name)
        path = tmp_path / 'session.jsonl.gz'
        observed_handlers: list[object] = []

        def game_handler(_signal_number: int, _frame: object) -> None:
            return None

        previous_handler = signal.signal(signal_number, game_handler)
        try:
            with engine_run_environment(mocker):
                Script.events_by_frame = {2: [pygame.event.Event(pygame.QUIT)]}
                Script.action_frame = 1
                Script.action = lambda: observed_handlers.append(signal.getsignal(signal_number))
                run_engine('--record-trace', str(path))
            handler_after_run = signal.getsignal(signal_number)
        finally:
            signal.signal(signal_number, previous_handler)

        assert observed_handlers == [game_handler]
        assert handler_after_run is game_handler

    @pytest.mark.draws_frames
    def test_recording_holds_input_changes_and_control_events(self, mocker, tmp_path):
        """Control events land in their frame; polled input is recorded as changes."""
        recording_path = tmp_path / 'session.jsonl.gz'
        served_snapshots = mocker.spy(LiveSources, 'input_snapshot')
        # engine_run_environment resets Script, so the script is set inside it
        with engine_run_environment(mocker):
            Script.events_by_frame = {
                1: [_key(pygame.KEYDOWN, pygame.K_a, unicode='a')],
                2: [_key(pygame.KEYUP, pygame.K_a)],
            }
            Script.action_frame = 1
            Script.action = lambda: SceneManager().record_control_event(
                kind=BREAKPOINT_KIND, data={'label': 'scripted'}
            )
            _schedule_quit_in_arrival()
            run_engine('--record-trace', str(recording_path), '--random-seed', str(RANDOM_SEED))
        trace = read_trace_result(path=recording_path).trace
        frames = trace['frames']
        assert frames[1][CONTROL_EVENTS_FIELD] == [{'kind': 'breakpoint', 'label': 'scripted'}]
        assert all(CONTROL_EVENTS_FIELD not in frame for frame in frames if frame['frame'] != 1)
        # Folding each frame's input_changes onto the previous frame's snapshot (IDLE_INPUT
        # before the first) rebuilds exactly the snapshot the doors served in that frame.
        # (Posted keys do not change the dummy driver's key state, so which fields change is
        # up to the environment, e.g. mouse focus in frame 0; the fold must hold either way.)
        rebuilt_snapshot = IDLE_INPUT
        for frame, served_snapshot in zip(
            frames, served_snapshots.spy_return_list[: len(frames)], strict=True
        ):
            rebuilt_snapshot = apply_snapshot_changes(
                previous=rebuilt_snapshot, changes=frame.get(INPUT_CHANGES_FIELD, {})
            )
            assert rebuilt_snapshot == served_snapshot

    @pytest.mark.draws_frames
    def test_saves_opened_after_recording_started_are_snapshotted_in_their_frame(
        self, mocker, tmp_path
    ):
        """A save namespace first opened during the run is recorded in that frame."""
        save_directory = tmp_path / 'saves'
        mocker.patch(
            'glitchygames.state.manager.get_save_directory',
            side_effect=lambda app_name: save_directory / app_name,
        )
        DiskSaveManager(app_name='recording-test').save('high_scores', {'scores': [{'score': 900}]})
        recording_path = tmp_path / 'session.jsonl.gz'
        with engine_run_environment(mocker):
            Script.action_frame = 0
            Script.action = open_the_recording_tests_saves
            _schedule_quit_in_arrival()
            run_engine('--record-trace', str(recording_path), '--random-seed', str(RANDOM_SEED))
        frames = read_trace_result(path=recording_path).trace['frames']
        # Opened in frame 0, after recording started: snapshotted into that frame
        (opened,) = [frame[SAVES_OPENED_FIELD] for frame in frames if SAVES_OPENED_FIELD in frame]
        assert opened['recording-test']['high_scores']['data'] == {'scores': [{'score': 900}]}
        assert frames[0]['frame'] == 0
        assert SAVES_OPENED_FIELD in frames[0]

    @pytest.mark.draws_frames
    def test_recording_holds_each_scene_start(self, mocker, tmp_path):
        """Frame 0 holds the first scene's start, and each start is on its first logic frame."""
        recording_path = tmp_path / 'session.jsonl.gz'
        with engine_run_environment(mocker):
            _schedule_quit_in_arrival()
            run_engine('--record-trace', str(recording_path), '--random-seed', str(RANDOM_SEED))
        frames = read_trace_result(path=recording_path).trace['frames']
        first_start = SceneStart.from_json(frames[0][SCENE_START_FIELD])
        assert first_start.scene_class == 'DepartureRecordedScene'
        assert first_start.construction_random_states['seed'] == RANDOM_SEED
        starts_by_frame = {
            frame['frame']: frame[SCENE_START_FIELD]['scene_class']
            for frame in frames
            if SCENE_START_FIELD in frame
        }
        # The arriving scene is set up in the frame that starts the transition; its logic
        # begins on the first frame after the ride, where its start is written
        assert starts_by_frame == {
            0: 'DepartureRecordedScene',
            TRANSITION_START_FRAME + TRANSITION_FRAME_COUNT + 1: 'ArrivalRecordedScene',
        }
        arrival_start = SceneStart.from_json(
            frames[TRANSITION_START_FRAME + TRANSITION_FRAME_COUNT + 1][SCENE_START_FIELD]
        )
        assert arrival_start.first_logic_frame is not None
        assert arrival_start.first_logic_frame.arrived_by_transition is True
        assert first_start.first_logic_frame is not None
        assert first_start.first_logic_frame.arrived_by_transition is False

    @pytest.mark.draws_frames
    def test_saves_opened_before_recording_are_in_the_header(self, tmp_path):
        """A store the game opened before recording started is snapshotted into the header."""
        recording_path = tmp_path / 'session.jsonl.gz'

        def write_a_score(scene: Scene) -> None:
            # The stand-in opened its saves in __init__, before recording starts
            assert isinstance(scene, SaveOpeningScene)
            scene.saves.save('high_scores', {'scores': [{'score': 7}]})

        record_trace(
            scene_class=SaveOpeningScene,
            script=InputScript(),
            frame_count=2,
            recording_path=recording_path,
            before_recording=write_a_score,
        )
        header = read_trace_result(path=recording_path).trace
        assert header[SAVES_HEADER_FIELD][SAVE_OPENING_APP_NAME]['high_scores']['data'] == {
            'scores': [{'score': 7}]
        }
        assert all(SAVES_OPENED_FIELD not in frame for frame in header['frames'])

    @pytest.mark.draws_frames
    def test_devices_opened_are_recorded(self, mocker, tmp_path):
        """A device opened during the run: its descriptor, its open answer and its positions."""
        fake_device = mocker.Mock(**{
            'get_instance_id.return_value': 5,
            'get_name.return_value': 'Fake Pad',
            'get_guid.return_value': 'guid',
            'get_numaxes.return_value': 2,
            'get_numbuttons.return_value': 4,
            'get_numhats.return_value': 1,
            'get_numballs.return_value': 0,
            # Polled into the input snapshot every frame from the frame it was opened
            'get_axis.return_value': 0.5,
            'get_button.return_value': False,
            'get_hat.return_value': (0, 1),
        })
        # Only the scripted open gets the fake: a pad attached to this machine (a DualSense on the
        # developer's Mac) is opened at startup from SDL's added event, and would otherwise be
        # recorded as the fake in frame 0; it fails as an absent device instead
        scripted_open = {'now': False}

        def joystick(device_index):
            if not scripted_open['now']:
                message = f'Invalid joystick device number {device_index}'
                raise pygame.error(message)
            return fake_device

        def open_the_fake():
            scripted_open['now'] = True
            try:
                return active_sources().devices().open_joystick(device_index=0)
            finally:
                scripted_open['now'] = False

        mocker.patch.object(devices_module.pygame.joystick, 'Joystick', side_effect=joystick)
        recording_path = tmp_path / 'session.jsonl.gz'
        with engine_run_environment(mocker):
            Script.action_frame = 1
            Script.action = open_the_fake
            _schedule_quit_in_arrival()
            run_engine('--record-trace', str(recording_path), '--random-seed', str(RANDOM_SEED))
        frames = read_trace_result(path=recording_path).trace['frames']
        assert frames[1][DEVICES_OPENED_FIELD] == [
            {
                'kind': 'joystick',
                'device_index': 0,
                'instance_id': 5,
                'name': 'Fake Pad',
                'guid': 'guid',
                'axis_count': 2,
                'button_count': 4,
                'hat_count': 1,
                'ball_count': 0,
            }
        ]
        assert frames[1][DEVICE_ENUMERATION_FIELD] == [
            {'call': 'open_joystick', 'device_index': 0, 'value': 5, 'error': None}
        ]
        assert all(DEVICES_OPENED_FIELD not in frame for frame in frames if frame['frame'] != 1)
        # Opened in frame 1's logic, before its pump: frame 1's snapshot holds its positions,
        # and later frames, where nothing changed, record no change
        frame_one_changes = frames[1][INPUT_CHANGES_FIELD]
        assert frame_one_changes['device_axes'] == {'5': [0.5, 0.5]}
        assert frame_one_changes['device_hats'] == {'5': [[0, 1]]}
        assert all('device_axes' not in frame.get(INPUT_CHANGES_FIELD, {}) for frame in frames[2:])


@contextlib.contextmanager
def gzip_lines(path: Path) -> Generator[list[dict[str, Any]]]:
    """Read a trace file's raw JSON lines (header first).

    Args:
        path: The trace file.

    Yields:
        The decoded lines.

    """
    with gzip.open(path, 'rt', encoding='utf-8') as trace_file:
        yield [json.loads(line) for line in trace_file]


class TestRandomSeed:
    """--random-seed seeds engine_random(); the seed is the engine's random_seed."""

    def test_same_seed_reproduces_engine_random(self):
        """Two engines started with --random-seed 123 draw the same numbers."""
        draws = []
        for _ in range(2):
            GoldenTraceSceneManager.install()
            try:
                with command_line(['--log-level', 'warning', '--random-seed', '123']):
                    engine = GoldenTraceEngine(game=DepartureRecordedScene)
                assert engine.random_seed == RANDOM_SEED
                draws.append([engine_random().random() for _ in range(10)])
            finally:
                GoldenTraceSceneManager.uninstall()

        assert draws[0] == draws[1]

    def test_no_seed_comes_from_secrets(self, mocker):
        """Without --random-seed the engine draws a 64-bit seed from secrets."""
        mocker.patch('glitchygames.randomness.secrets.randbits', return_value=55)
        GoldenTraceSceneManager.install()
        try:
            with command_line(['--log-level', 'warning']):
                engine = GoldenTraceEngine(game=DepartureRecordedScene)
        finally:
            GoldenTraceSceneManager.uninstall()

        assert engine.random_seed == 55


@pytest.mark.draws_frames
def test_recording_matches_the_golden_harness_frames(mocker, tmp_path):
    """Recording a golden script gives the harness's own sprite frames, plus dt and events.

    The stand-in tower session (tests/stand_in_harness_games.py, after Clockwork Keep's golden
    script) runs 900 frames with an elevator ride (a transition) and a pause: the recording
    holds exactly one frame per main-loop frame, numbered 0..899. A ride frame drains a press
    and a release queued together.
    """
    path = tmp_path / 'tower.jsonl.gz'
    transition_frames = mocker.spy(SceneManager, '_process_transition_events')
    ride_frames: set[int] = set()

    def note_ride_frames(*, frame_number: int, scene: Scene | None, sprite_ids: object) -> None:
        del scene, sprite_ids
        # A transition still active after the frame ran: that frame was a ride frame
        if SceneManager()._active_transition is not None:
            ride_frames.add(frame_number)

    golden = record_trace(
        scene_class=TowerFloorScene,
        script=tower_script(),
        frame_count=TOWER_RECORDED_FRAMES,
        recording_path=path,
        frame_observer=note_ride_frames,
    )
    result = read_trace_result(path=path)

    assert result.is_complete
    recorded_frames = result.trace['frames']
    assert [frame['frame'] for frame in recorded_frames] == list(range(TOWER_RECORDED_FRAMES))
    # The run really contains transition frames and paused frames
    assert transition_frames.call_count > 0
    assert 'PauseScene' in {frame['scene'] for frame in recorded_frames}
    assert 'UpperTowerFloorScene' in {frame['scene'] for frame in recorded_frames}
    sprite_frames = [
        {field: value for field, value in frame.items() if field not in RECORDING_FRAME_FIELDS}
        for frame in recorded_frames
    ]
    assert sprite_frames == golden['frames']
    assert {frame[DT_FIELD] for frame in recorded_frames} == {FRAME_SECONDS}
    # The script taps K_UP before frame 10 and presses K_RIGHT before frame 70
    assert [
        (event.type, event.dict['key'])
        for event in _scripted_events(recorded_frames[TOWER_FIRST_HOP_FRAME])
    ] == [(pygame.KEYDOWN, pygame.K_UP)]
    assert [
        (event.type, event.dict['key'])
        for event in _scripted_events(recorded_frames[TOWER_WALK_RIGHT_FRAME])
    ] == [(pygame.KEYDOWN, pygame.K_RIGHT)]
    # A ride frame drained the hop's press and release, queued together
    assert TOWER_RIDE_HOP_FRAME in ride_frames
    assert [
        (event.type, event.dict['key'])
        for event in _scripted_events(recorded_frames[TOWER_RIDE_HOP_FRAME])
    ] == [(pygame.KEYDOWN, pygame.K_UP), (pygame.KEYUP, pygame.K_UP)]


class FontDeclaringDepartureScene(DepartureRecordedScene):
    """DepartureRecordedScene declaring one engine face, so a header's fonts name it."""

    NAME = 'Font-declaring departure'
    FONTS: ClassVar[Sequence[str]] = ('lexend-regular',)


@contextlib.contextmanager
def constructed_engine(
    *arguments: str, game: type[Scene] = DepartureRecordedScene
) -> Generator[GoldenTraceEngine]:
    """Construct (not start) an engine with DepartureRecordedScene, or the given game, as its game.

    Args:
        *arguments: Extra command-line arguments.
        game: The engine's game; its scene is not built.

    Yields:
        The engine.

    """
    GoldenTraceSceneManager.install()
    try:
        with command_line(['--log-level', 'warning', *arguments]):
            yield GoldenTraceEngine(game=game)
    finally:
        GoldenTraceSceneManager.uninstall()


class TestTheRecordingHeader:
    """What a recording's header says about its game."""

    def test_a_constructed_engines_header_names_its_game_and_the_fonts_it_declares(self):
        """The header describes the game from its class, known before the scene is built.

        It read ``type(running_game.instance)``, which is ``NoneType`` until the scene is
        built: an engine recording before its build named ``builtins:NoneType`` as its game,
        and once the header listed declared fonts it stopped on ``NoneType.FONTS``.
        """
        with constructed_engine(game=FontDeclaringDepartureScene) as engine:
            assert engine.running_game.instance is None
            header = engine.trace_recording_header()

        assert header['game_class'] == FontDeclaringDepartureScene.__name__
        assert header['game_module'] == FontDeclaringDepartureScene.__module__
        assert header[GAME_HEADER_FIELD] == logical_name(scene_class=FontDeclaringDepartureScene)
        # Its own declared face (the engine's default face is listed too)
        recorded_font_ids = [entry['font_id'] for entry in header[FONTS_HEADER_FIELD]]
        assert 'lexend-regular' in recorded_font_ids


class TestARecordingIsANewFile:
    """--record-trace writes a new file: one already there is refused, never replaced."""

    @pytest.mark.expected_log('ERROR', 'game.engine', 'Cannot write --record-trace')
    def test_a_recording_over_a_file_already_there_is_refused_and_leaves_it_as_it_was(
        self, mocker, tmp_path, caplog
    ):
        """--record-trace PATH with PATH there: CANNOT_WRITE_OUTPUT, one line, no byte changed."""
        recording_path = tmp_path / 'earlier.jsonl.gz'
        recording_path.write_bytes(b'an earlier recording')
        caplog.clear()
        with engine_run_environment(mocker), pytest.raises(SystemExit) as exit_info:
            run_engine('--record-trace', str(recording_path))
        assert exit_info.value.code == ExitCode.CANNOT_WRITE_OUTPUT
        refusals = [record for record in caplog.records if 'Cannot write' in record.getMessage()]
        assert len(refusals) == 1
        assert f'{recording_path}: already exists; not replacing it' in refusals[0].getMessage()
        assert refusals[0].exc_info is None
        assert recording_path.read_bytes() == b'an earlier recording'
        assert Script.logic_dts == []

    @pytest.mark.draws_frames
    @pytest.mark.expected_log('ERROR', 'game.recording', 'already exists; not replacing it')
    @pytest.mark.parametrize('appears_as', ['file', 'dangling-link'])
    def test_a_file_that_appears_during_the_run_is_kept_and_the_recording_is_not_lost(
        self, mocker, tmp_path, caplog, appears_as
    ):
        """A name taken between the pre-run check and the end of the run is never replaced.

        The recording streams into ``PATH.partial`` and is linked into place only when the run
        ends: the run exits CANNOT_WRITE_OUTPUT, the file (or the dangling link, not followed)
        stays as it was, and the finished recording is kept as the partial file.
        """
        recording_path = tmp_path / 'appears.jsonl.gz'
        link_target = tmp_path / 'link-target'
        real_publish = tracing_module.publish_aside

        def publish_after_the_name_is_taken(**arguments):
            if appears_as == 'file':
                recording_path.write_bytes(b'made in between')
            else:
                recording_path.symlink_to(link_target)
            return real_publish(**arguments)

        mocker.patch.object(tracing_module, 'publish_aside', publish_after_the_name_is_taken)
        with engine_run_environment(mocker):
            _schedule_quit_in_arrival()
            with pytest.raises(SystemExit) as exit_info:
                run_engine('--record-trace', str(recording_path))
        assert exit_info.value.code == ExitCode.CANNOT_WRITE_OUTPUT
        assert f'{recording_path}: already exists; not replacing it' in caplog.text
        assert not link_target.exists()
        if appears_as == 'file':
            assert recording_path.read_bytes() == b'made in between'
        else:
            assert recording_path.is_symlink()
        assert read_trace_result(path=tmp_path / 'appears.jsonl.gz.partial').is_complete

    @pytest.mark.draws_frames
    def test_the_engine_logs_where_the_partial_recording_is_when_it_starts(
        self, mocker, tmp_path, caplog
    ):
        """A killed run leaves ``PATH.partial``: the start says so, naming it."""
        recording_path = tmp_path / 'logged.jsonl.gz'
        caplog.set_level(logging.INFO, logger='game.engine')
        with engine_run_environment(mocker):
            _schedule_quit_in_arrival()
            run_engine('--record-trace', str(recording_path))
        assert f'{recording_path}.partial' in caplog.text
        assert 'where a killed run leaves it' in caplog.text

    @pytest.mark.draws_frames
    def test_a_recording_to_a_new_path_is_written_as_before(self, mocker, tmp_path):
        """--record-trace to a path that is not there writes the recording."""
        recording_path = tmp_path / 'new.jsonl.gz'
        with engine_run_environment(mocker):
            _schedule_quit_in_arrival()
            run_engine('--record-trace', str(recording_path))
        assert read_trace_result(path=recording_path).is_complete


class TestRecordingEdgeCases:
    """Recording set-up that the normal run does not reach."""

    @pytest.mark.expected_log(
        'WARNING',
        'game.engine',
        'pygame was initialized before the engine, so SDL may own SIGINT and SI',
    )
    def test_the_engine_turns_off_sdls_signal_handlers(self, monkeypatch):
        """SDL must not turn SIGINT/SIGTERM into QUIT events: the engine owns the signals."""
        monkeypatch.delenv('SDL_NO_SIGNAL_HANDLERS', raising=False)
        with constructed_engine():
            assert os.environ['SDL_NO_SIGNAL_HANDLERS'] == '1'

    @pytest.mark.expected_log(
        'WARNING',
        'game.engine',
        'pygame was initialized before the engine, so SDL may own SIGINT and SI',
    )
    def test_a_preset_sdl_signal_handler_hint_is_kept(self, monkeypatch):
        monkeypatch.setenv('SDL_NO_SIGNAL_HANDLERS', '0')
        with constructed_engine():
            assert os.environ['SDL_NO_SIGNAL_HANDLERS'] == '0'

    @pytest.mark.expected_log(
        'WARNING',
        'game.engine',
        'pygame was initialized before the engine, so SDL may own SIGINT and SI',
    )
    @pytest.mark.parametrize('hint', [None, '0'], ids=['hint unset', 'hint 0'])
    def test_pygame_initialized_before_the_engine_is_warned_about(
        self, mocker, caplog, monkeypatch, hint
    ):
        """Pygame already running without SDL's signal handlers turned off: SDL may own them."""
        if hint is None:
            monkeypatch.delenv('SDL_NO_SIGNAL_HANDLERS', raising=False)
        else:
            monkeypatch.setenv('SDL_NO_SIGNAL_HANDLERS', hint)
        mocker.patch.object(game_engine_module.pygame, 'get_init', return_value=True)
        with constructed_engine():
            pass
        assert 'SDL may own SIGINT and SIGTERM' in caplog.text

    def test_pygame_initialized_with_sdls_signal_handlers_off_is_not_warned_about(
        self, mocker, caplog, monkeypatch
    ):
        """Pygame started with SDL_NO_SIGNAL_HANDLERS=1: SDL installed no handlers, no warning.

        The test harness's pygame, or a second engine's in one process.
        """
        caplog.set_level('WARNING', logger='game.engine')
        monkeypatch.setenv('SDL_NO_SIGNAL_HANDLERS', '1')
        mocker.patch.object(game_engine_module.pygame, 'get_init', return_value=True)
        with constructed_engine():
            pass
        assert 'SDL may own SIGINT and SIGTERM' not in caplog.text

    @pytest.mark.expected_log(
        'WARNING',
        'game.engine',
        'pygame was initialized before the engine, so SDL may own SIGINT and SI',
        count=2,
    )
    def test_a_second_engine_still_warns_about_a_pygame_started_without_the_hint(
        self, mocker, caplog, monkeypatch
    ):
        """The hint the first engine set does not make a host's earlier pygame safe.

        A host called pygame.init() without the hint (SDL installed its handlers); the first
        engine warns and sets the hint for later inits. pygame was not restarted, so a second
        engine must warn too. Once pygame is stopped, an engine finds nothing to warn about.
        """
        caplog.set_level('WARNING', logger='game.engine')
        monkeypatch.delenv('SDL_NO_SIGNAL_HANDLERS', raising=False)
        pygame_running = mocker.patch.object(
            game_engine_module.pygame, 'get_init', return_value=True
        )
        with constructed_engine():
            pass
        assert os.environ['SDL_NO_SIGNAL_HANDLERS'] == '1'
        caplog.clear()

        with constructed_engine():
            pass
        assert 'SDL may own SIGINT and SIGTERM' in caplog.text
        caplog.clear()

        pygame_running.return_value = False
        with constructed_engine():
            pass
        pygame_running.return_value = True
        with constructed_engine():
            pass
        assert 'SDL may own SIGINT and SIGTERM' not in caplog.text

    @pytest.mark.draws_frames
    def test_controller_input_mode_runs_with_a_controller_manager(self, mocker):
        """--input-mode controller: SDL's Game Controller API, its events left unblocked."""
        controller_events_blocked: list[bool] = []

        def note_blocked_state() -> None:
            controller_events_blocked.append(pygame.event.get_blocked(pygame.CONTROLLERBUTTONDOWN))

        with engine_run_environment(mocker):
            Script.action, Script.action_frame = note_blocked_state, 1
            _schedule_quit_in_arrival()
            engine = run_engine('--input-mode', 'controller')

        assert isinstance(engine.controller_manager, ControllerEventManager)
        assert controller_events_blocked == [False]

    def test_pygame_not_yet_initialized_is_not_warned_about(self, mocker, caplog):
        """The engine initializes pygame itself: SDL then installs no signal handlers."""
        caplog.set_level('WARNING', logger='game.engine')
        mocker.patch.object(game_engine_module.pygame, 'get_init', return_value=False)
        with constructed_engine():
            pass
        assert 'SDL may own SIGINT and SIGTERM' not in caplog.text
        assert os.environ['SDL_NO_SIGNAL_HANDLERS'] == '1'

    @SKIP_WITHOUT_A_DELIVERABLE_SIGTERM
    def test_a_real_sigterm_ends_a_live_run_as_terminated_not_as_a_quit(self, tmp_path):
        """End to end, without recording: the engine's handler, not SDL's QUIT, ends the run."""
        game_file = tmp_path / 'self_terminating_game.py'
        game_file.write_text(SELF_TERMINATING_GAME_SOURCE, encoding='utf-8')
        process = run_self_terminating_game(game_file=game_file, extra_arguments=())
        assert process.returncode == ExitCode.TERMINATED, process.stdout

    @SKIP_WITHOUT_A_DELIVERABLE_SIGTERM
    def test_a_real_sigterm_ends_a_recording_run_as_terminated_not_as_a_quit(self, tmp_path):
        """End to end: a delivered SIGTERM is never an SDL QUIT event, in the run or the file."""
        game_file = tmp_path / 'self_terminating_game.py'
        game_file.write_text(SELF_TERMINATING_GAME_SOURCE, encoding='utf-8')
        recording_path = tmp_path / 'terminated.jsonl.gz'
        process = run_self_terminating_game(
            game_file=game_file, extra_arguments=('--record-trace', str(recording_path))
        )

        assert process.returncode == ExitCode.TERMINATED, process.stdout
        result = read_trace_result(path=recording_path)
        assert result.is_complete
        recorded_events = [
            event
            for frame in result.trace['frames']
            for batch in frame['event_batches']
            for event in batch
        ]
        assert all(event['type'] != pygame.QUIT for event in recorded_events)

    def test_signal_handlers_are_skipped_off_the_main_thread(self):
        """signal.signal only works on the main thread; elsewhere recording goes on without it."""
        with constructed_engine() as engine:
            original_handlers = {
                signal_number: signal.getsignal(signal_number)
                for signal_number in game_engine_module.terminating_signals()
            }
            install_thread = threading.Thread(target=engine._install_signal_handlers)
            install_thread.start()
            install_thread.join()

            assert engine._installed_signal_handlers == []
            assert {
                signal_number: signal.getsignal(signal_number)
                for signal_number in original_handlers
            } == original_handlers

    def test_header_without_installed_package_metadata(self, mocker):
        """Running from a source tree without package metadata records engine_version null."""
        mocker.patch.object(
            importlib.metadata,
            'version',
            side_effect=importlib.metadata.PackageNotFoundError('glitchygames'),
        )
        with constructed_engine() as engine:
            assert engine.trace_recording_header()['engine_version'] is None

    def test_header_names_the_custom_event_types_it_records_with(self):
        """A replay in a process that allocated them otherwise moves them (BUGS.md #211.1)."""
        from glitchygames.recording import (
            CUSTOM_EVENT_TYPES_HEADER_FIELD,
            custom_event_types_header,
        )

        with constructed_engine() as engine:
            header = engine.trace_recording_header()

        assert header[CUSTOM_EVENT_TYPES_HEADER_FIELD] == custom_event_types_header()

    def test_signal_handler_ignores_repeats_until_restored(self):
        """After the first SIGTERM, more SIGTERMs are ignored so teardown can finish."""
        previous_handler = signal.signal(signal.SIGTERM, game_engine_module.exit_on_signal)
        try:
            with pytest.raises(SystemExit) as exit_info:
                game_engine_module.exit_on_signal(signal.SIGTERM, None)
            handler_after_signal = signal.getsignal(signal.SIGTERM)
        finally:
            signal.signal(signal.SIGTERM, previous_handler)

        assert exit_info.value.code == ExitCode.TERMINATED
        assert handler_after_signal == signal.SIG_IGN

    def test_starting_a_second_recording_is_refused(self, tmp_path):
        """A second start_trace_recording would wrap the doors twice: it raises instead."""
        with constructed_engine() as engine:
            engine.start_trace_recording(path=tmp_path / 'first.jsonl.gz')
            try:
                with pytest.raises(TraceRecordingAlreadyStartedError):
                    engine.start_trace_recording(path=tmp_path / 'second.jsonl.gz')
                installed_sources = active_sources()
            finally:
                engine.stop_trace_recording()

        # One recording around the host's doors, around the live doors (glitchygames/host.py)
        assert isinstance(installed_sources, RecordingSources)
        assert isinstance(installed_sources.inner, HostSources)
        assert isinstance(installed_sources.inner.inner, LiveSources)
        assert not (tmp_path / 'second.jsonl.gz').exists()

    def test_recording_records_saves_opened_by_any_doors(self, tmp_path, mocker):
        """Header saves come from the doors' opened_save_namespaces, whatever doors they are."""
        # Doors that are not LiveSources (a replay's hand out memory stores)
        store = MemorySaveManager(app_name='other-doors', snapshot={})
        store.save('progress', {'level': 4})
        live_sources = LiveSources(random_seed=RANDOM_SEED)
        other_sources = mocker.Mock(
            wraps=live_sources,
            random_seed=RANDOM_SEED,
            opened_save_namespaces={'other-doors': store},
        )
        path = tmp_path / 'session.jsonl.gz'
        with constructed_engine() as engine:
            install_sources(sources=other_sources)
            engine.start_trace_recording(path=path)
            engine.stop_trace_recording()

        header = read_trace_result(path=path).trace
        assert header[SAVES_HEADER_FIELD]['other-doors']['progress']['data'] == {'level': 4}

    def test_midi_ports_opened_before_recording_are_in_the_header_only_when_there_are_any(
        self, tmp_path
    ):
        """A port opened before the first frame is in the header's midi_ports; none, no field."""
        keys = MidiPortInfo(interface='CoreMIDI', name='Keys', is_input=True, is_output=False)
        with_port = tmp_path / 'with-port.jsonl.gz'
        without_port = tmp_path / 'without-port.jsonl.gz'
        for path, midi_ports in ((with_port, [keys]), (without_port, [])):
            with constructed_engine() as engine:
                registry = stand_in_registry(descriptors=[], midi_ports=midi_ports)
                install_sources(
                    sources=StandInDeviceSources(registry=registry, random_seed=RANDOM_SEED)
                )
                if midi_ports:
                    registry.open_midi_input(port_id=0)
                engine.start_trace_recording(path=path)
                engine.stop_trace_recording()

        assert read_trace_result(path=with_port).trace[MIDI_PORTS_HEADER_FIELD] == [
            {'kind': 'midi_input', 'port_id': 0, 'name': 'Keys', 'interface': 'CoreMIDI'}
        ]
        assert MIDI_PORTS_HEADER_FIELD not in read_trace_result(path=without_port).trace

    @pytest.mark.expected_log('ERROR', 'game.engine', 'Cannot write --record-trace')
    def test_an_unwritable_recording_is_refused_before_the_game_runs(
        self, mocker, tmp_path, caplog
    ):
        """--record-trace into a directory: CANNOT_WRITE_OUTPUT with one line, no frame run."""
        recording_path = tmp_path / 'a-directory.jsonl.gz'
        recording_path.mkdir()
        caplog.clear()
        with engine_run_environment(mocker), pytest.raises(SystemExit) as exit_info:
            run_engine('--record-trace', str(recording_path))
        assert exit_info.value.code == ExitCode.CANNOT_WRITE_OUTPUT
        refusals = [record for record in caplog.records if 'Cannot write' in record.getMessage()]
        assert len(refusals) == 1
        assert '--record-trace' in refusals[0].getMessage()
        assert refusals[0].exc_info is None
        assert Script.logic_dts == []

    def test_a_recording_check_leaves_no_file_behind(self, tmp_path):
        """Checking that the recording can be written does not leave an empty file."""
        recording_path = tmp_path / 'new-directory' / 'session.jsonl.gz'
        with constructed_engine('--record-trace', str(recording_path)):
            assert not recording_path.exists()
            assert recording_path.parent.is_dir()

    def test_a_new_engine_begins_a_fresh_run_on_the_singleton_scene_manager(self, mocker):
        """Nothing an earlier run left on the scene manager carries into the next run."""
        manager = GoldenTraceSceneManager.install()
        try:
            manager.frame_number = 7
            manager.quit_requested = True
            manager._timer_prev_deadline_ns = 123
            manager._display_is_stale = True
            manager._last_playback_result = mocker.Mock()
            manager._last_playback_outcome = mocker.Mock()
            manager.screen_shake.add(
                Shake(style=ShakeStyle.JITTER, strength=4.0, duration=10.0, frequency=30.0)
            )
            manager.add_supervisor(supervisor=mocker.Mock())
            with command_line(['--log-level', 'warning']):
                GoldenTraceEngine(game=DepartureRecordedScene)
            assert manager.frame_number == 0
            assert manager.quit_requested is False
            assert manager._timer_prev_deadline_ns is None
            assert manager._display_is_stale is False
            assert manager.last_playback_result is None
            assert manager.last_playback_outcome is None
            assert not manager.screen_shake.is_active
            assert manager._supervisors == []
        finally:
            GoldenTraceSceneManager.uninstall()

    def test_stop_without_a_recording_does_nothing(self):
        """stop_trace_recording is safe to call when nothing is recording (every teardown)."""
        with constructed_engine() as engine:
            engine.stop_trace_recording()

            assert engine.trace_recorder is None


class TestGivingARecordingUp:
    """A run that must write nothing gives its recording up instead of closing it."""

    def test_giving_a_recording_up_publishes_nothing_and_leaves_no_partial_file(self, tmp_path):
        """``stop_trace_recording(publish=False)``: what a rebaseline that ended early does."""
        path = tmp_path / 'session.jsonl.gz'
        with constructed_engine() as engine:
            engine.start_trace_recording(path=path)
            assert partial_path(destination=path).is_file()
            engine.stop_trace_recording(publish=False)

            assert engine.trace_recorder is None
            assert engine.recording_write_failed is False

        assert list(tmp_path.iterdir()) == []
