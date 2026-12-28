"""Replays through the real engine: record a session, replay it, compare every frame."""

from __future__ import annotations

import argparse
import asyncio
import collections
import errno
import gzip
import importlib.metadata
import itertools
import json
import logging
import os
import re
import signal
import sys
import zlib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, override

import pygame
import pytest
from pydantic import ValidationError

from glitchygames import logical_names, recording_history
from glitchygames import tracing as tracing_module
from glitchygames.build_info import RevisionSource, engine_source_revision
from glitchygames.checks import MissingValueError, required
from glitchygames.debug import DebugPanel
from glitchygames.engine import GameEngine
from glitchygames.engine import game_engine as game_engine_module
from glitchygames.engine_context import EngineContext
from glitchygames.events import (
    FPSEVENT,
    JOYBATTERYUPDATED,
    SDL_ONLY_EVENT_TYPE_NAMES,
    allow_every_event_type,
)
from glitchygames.events.base import UnhandledEventError
from glitchygames.events.sprite_spawn import SpriteSpawn, post_sprite_spawn
from glitchygames.exit_codes import ExitCode
from glitchygames.fonts.font_manager import (
    FONT_SYSTEM_MEANING_HEADER_FIELD,
    FONT_SYSTEM_THREE_VALUE_MEANING,
)
from glitchygames.input.action_map import DEFAULT_DEADZONE, ActionMap
from glitchygames.input.devices import (
    JOYSTICK_KIND,
    MIDI_INPUT_KIND,
    MIDI_OUTPUT_KIND,
    DeviceDescriptor,
    MidiPortDescriptor,
)
from glitchygames.live_sources import LiveSources
from glitchygames.logical_names import logical_module_name, logical_name
from glitchygames.machine_state import current_machine_state
from glitchygames.opacity import OPAQUE
from glitchygames.process import OutputCapture, run_command
from glitchygames.recording import (
    EXTERNAL_ORIGIN,
    INTERNAL_ORIGIN,
    RECORDING_FORMAT_THREE_FIELDS,
    SCENE_START_FIELD,
    GameplayRecorder,
    RecordingSources,
    RecordingWriteError,
    UnrepresentableValue,
    event_to_record,
    json_safe_value,
    pending_internal_posts,
    post_event,
    post_input_event,
    private_event_queue,
)
from glitchygames.recording_history import (
    CONTENT_HASH_FIELD,
    CONTENT_HASH_SCHEME,
    MEASUREMENT_FRAME_FIELDS,
    MEASUREMENT_RUNS_HEADER_FIELD,
    PROCESSING_SECONDS_FIELD,
    MeasurementRun,
    budget_seconds_for,
    frame_content_hash,
    latest_measurement_run,
    recording_content_hash,
    recording_run_summaries,
    run_summary,
)
from glitchygames.replay import audit
from glitchygames.replay import driver as driver_module
from glitchygames.replay import viewer as viewer_module
from glitchygames.replay.audit import (
    AUDIT_HASH_SEEDS,
    AuditRunError,
    ReplayDigestRun,
    audit_command,
    compare_runs,
    environment_reaches_children,
    frame_digest,
    read_digest_file,
    write_digest_file,
)
from glitchygames.replay.controls import CONTROL_TICK_SECONDS, FIRST_PAUSED_FRAME
from glitchygames.replay.driver import (
    DEFAULT_REPLAY_OPTIONS,
    DRAW_ORDER_FIELD,
    EVENT_DIVERGENCE,
    LENGTH_DIVERGENCE,
    REAL_REPLAY_FPS,
    RECORDED_REPLAY_FPS,
    REPLAY_LOCAL_OPTIONS,
    REPORT_HISTORY_FRAMES,
    SCENE_DIVERGENCE,
    SPRITE_DIVERGENCE,
    WATCHED_REAL_KEY_EVENT_TYPES,
    Divergence,
    DrawOrderPair,
    RecordedFrames,
    ReplayExitPolicy,
    ReplayOptions,
    ReplayRefusedError,
    ReplayResult,
    ReplaySources,
    apply_recorded_options,
    apply_recorded_screen_size,
    bookmarked_copy_path,
    check_recorded_game,
    display_size_refusal,
    write_bookmarked_copy,
)
from glitchygames.replay.input_blocking import REAL_INPUT_EVENT_TYPES, EventTypeBlock
from glitchygames.replay.playback import PLAYBACK_HELD_EVENT_TYPES
from glitchygames.replay.processing import machine_description
from glitchygames.replay.rebuild import REBUILD_PROGRESS_INTERVAL_SECONDS, Rebuild, ViewerState
from glitchygames.replay.tools.golden_traces import (
    GoldenTraceEngine,
    GoldenTraceSceneManager,
    InputScript,
)
from glitchygames.replay.tools.scripted_sessions import record_scripted_session
from glitchygames.replay.viewer import MAX_OWED_INNER_FRAMES
from glitchygames.scenes import Scene, SceneManager
from glitchygames.sources import (
    active_sources,
    frame_clock_seconds,
    install_sources,
    reset_sources,
)
from glitchygames.state import DiskSaveManager
from glitchygames.state.sandbox import open_saves
from glitchygames.timing import DEFAULT_SLEEP_GRANULARITY_NS, FastTimer, PacingTimer, SleepModel
from glitchygames.tracing import (
    GZIP_WINDOW_BITS,
    TraceFormatError,
    read_trace,
    read_trace_result,
    write_trace,
)
from tests.atomic_publish import PUBLISH_FILE_SOURCE
from tests.display_canvas import display_looks_entirely_black, real_display_surface
from tests.harness import TEST_WINDOWS_HIDDEN, imported_engine_is_the_checkouts
from tests.input.stand_in_devices import STAND_IN_STICK
from tests.leaked_state_guard import environment_holds
from tests.replay.replay_helpers import (
    failing_the_test,
    replay_through_engine,
    rewrite_recording,
    tamper_first_sprite_rect,
)
from tests.sdl_defaults import SDL_DRIVER_ENVIRONMENT_FOR_RUN
from tests.sdl_driver_isolation import live_sdl_driver_state, restore_run_sdl_drivers
from tests.stand_in_games import record_stand_in_game, use_stand_in_game, write_stand_in_game
from tests.unhandled_events_raise import UNHANDLED_EVENTS_FLAG
from tests.world import test_gameplay_recording as recording_test_module
from tests.world.test_gameplay_recording import (
    FAKE_CLOCK_STEP_SECONDS,
    RANDOM_SEED,
    RUN_ENGINE_ARGUMENTS,
    ArrivalRecordedScene,
    DepartureRecordedScene,
    Marker,
    Script,
    _key,
    _schedule_quit_in_arrival,
    build_engine,
    constructed_engine,
    engine_run_environment,
    run_engine,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from glitchygames.events.base import JoyAxisEvent

# Part 1's replay: stops at the first divergence or the last frame (a watched replay pauses)
HEADLESS_REPLAY_OPTIONS = ReplayOptions(headless=True)

# The departure scene's marker is placed from the clocks in this frame; the scene is still
# active at the frame's end (its transition starts in frame 3), so the placement is compared
CLOCK_ACTION_FRAME = 2

# Child processes of the end-to-end audit tests are killed if they hang
RECORD_TIMEOUT_SECONDS = 120.0
AUDIT_TIMEOUT_SECONDS = 240.0

# A game whose sprite moves by an unseeded random amount (the guard test forbids this inside the
# package; a game file outside it can still do it, which is what --audit is for). It quits
# itself after FRAMES_BEFORE_QUIT frames.
UNSEEDED_GAME_SOURCE = """\
import random

import pygame

from glitchygames.engine import GameEngine
from glitchygames.scenes import Scene

FRAMES_BEFORE_QUIT = 20


class Mover(pygame.sprite.DirtySprite):
    def __init__(self):
        super().__init__()
        self.image = pygame.Surface((4, 4))
        self.rect = self.image.get_rect()
        self.dirty = 2

    def update_nested_sprites(self):
        pass


class UnseededGame(Scene):
    NAME = 'UnseededGame'

    def __init__(self, options=None, groups=None):
        super().__init__(options=options, groups=groups)
        self.mover = Mover()
        self.all_sprites.add(self.mover)
        self.frames = 0

    def dt_tick(self, dt):
        self.frames += 1
        self.mover.rect.x += int(random.SystemRandom().random() * 10)
        if self.frames == FRAMES_BEFORE_QUIT:
            GameEngine.quit_game()


if __name__ == '__main__':
    GameEngine(game=UnseededGame).start()
"""

# A stand-in replay child for _run_replay_subprocess: writes its PYTHONHASHSEED as its one
# digest to the --replay-digest path (the last argument), then a clean summary line
DIGEST_WRITING_CHILD_SOURCE = (
    PUBLISH_FILE_SOURCE
    + """\
import json
import logging
import os
import sys

publish_file(
    sys.argv[-1],
    json.dumps({'frame': 0, 'digest': os.environ['PYTHONHASHSEED']})
    + '\\n'
    + json.dumps({'divergence': None})
    + '\\n',
)
"""
)


def digest_writing_child_source(*, divergence: str | None, exit_status: int) -> str:
    """Python source for a child that writes a one-frame digest file and exits with a status.

    Returns:
        The source, run with ``python -c``; the digest file is its last argument.

    """
    return (
        PUBLISH_FILE_SOURCE + 'import json, sys\n'
        'publish_file(\n'
        '    sys.argv[-1],\n'
        "    json.dumps({'frame': 0, 'digest': 'a'})\n"
        "    + '\\n'\n"
        f"    + json.dumps({{'divergence': {divergence!r}}})\n"
        "    + '\\n',\n"
        ')\n'
        f'raise SystemExit({exit_status})\n'
    )


# The live wall clock's reading when a paced recording starts (clocks_paced_by_frames)
PACED_RECORDING_START = datetime(2026, 10, 19, 12, 0, 0, 250000, tzinfo=UTC)

# Post an FPS event every frame (the interval is halved, and every frame is longer than 0.5 ms)
EVERY_FRAME_FPS_ARGUMENTS = ('--fps-log-interval-ms', '1')
# A replay machine whose fake clock runs at another speed than the recording's, so its measured
# frame times (and FPS) differ from the recorded ones
REPLAY_MACHINE_CLOCK_STEP_SECONDS = FAKE_CLOCK_STEP_SECONDS * 2.5
# A recorded FPS value the replay never posts
TAMPERED_FPS = 12345.0
# The frame of the scripted session a test action runs in
ACTION_FRAME = 2
# An exit status no engine path uses, for fake children that fail in a way the audit cannot read
UNLISTED_EXIT_STATUS = 9
# The status a probe child exits with when its interpreter ignores the environment
ENVIRONMENT_IGNORED_EXIT_STATUS = 7
# A saved ghost track: one sample per recorded frame time, moving this far each sample
GHOST_TRACK_SAMPLES = 30
GHOST_STEP_PIXELS = 10
# SetupCountingScene's save namespace and slot
SETUP_COUNT_NAMESPACE = 'setup-count'
SETUP_COUNT_SLOT = 'count'


def record_session(
    *,
    tmp_path: Path,
    mocker,
    action: Callable[[], None] | None = None,
    action_frame: int = 1,
    extra_arguments: Sequence[str] = (),
) -> Path:
    """Record the departure/arrival scripted session (with an optional scripted action).

    `extra_arguments` are added to the recording run's command line.

    Returns:
        The recording's path.

    """
    recording_path = tmp_path / 'session.jsonl.gz'
    # engine_run_environment resets Script, so the script is set inside it
    with engine_run_environment(mocker):
        Script.events_by_frame = {
            1: [_key(pygame.KEYDOWN, pygame.K_a, unicode='a')],
            2: [_key(pygame.KEYUP, pygame.K_a)],
        }
        Script.action, Script.action_frame = action, action_frame
        _schedule_quit_in_arrival()
        run_engine(
            '--record-trace',
            str(recording_path),
            '--random-seed',
            str(RANDOM_SEED),
            *extra_arguments,
        )
    return recording_path


# A watched replay of a session this test recorded live shows the debug overlay's camera panel,
# whose mouse line appears only while the recorded window had mouse focus: the dummy driver
# always reports focus, a real window in the background has none (tests/driver_comparison.py)
LIVE_MOUSE_FOCUS_FRAMES_VARY = pytest.mark.frames_vary(
    reason="the recording holds the live window's mouse focus, which the dummy driver always has"
)


def replay_session(
    *,
    recording_path: Path,
    mocker,
    events_by_frame: dict[int, list[pygame.event.Event]] | None = None,
    action: Callable[[], None] | None = None,
    action_frame: int = 1,
) -> GoldenTraceEngine:
    """Replay headless (``--headless``) through the real engine.

    The test scenes post their scripted input with raw pygame.event.post, so the recording holds
    it as external events and the replay serves it from the recording: by default the scenes post
    nothing during the replay. `events_by_frame` makes them post real events anyway (they must be
    dropped); `action` repeats a scripted action that is not input (a save write, a clock read).

    Every replay ends GameEngine.start() with SystemExit carrying its own exit code
    (``ReplayResult.exit_code`` under its exit policy); that exit is expected here. Any other
    exit (a crash's ``ExitCode.INTERNAL_ERROR``, a refusal in ``__init__``) propagates.

    Returns:
        The engine, after the replay ran.

    Raises:
        SystemExit: A refusal, or an exit other than the replay's own.

    """
    with engine_run_environment(mocker):
        Script.events_by_frame = events_by_frame or {}
        Script.action, Script.action_frame = action, action_frame
        engine = build_engine(
            scene_class=DepartureRecordedScene,
            arguments=(*RUN_ENGINE_ARGUMENTS, '--replay-trace', str(recording_path), '--headless'),
        )
        try:
            engine.start()
        except SystemExit as exit_request:
            assert engine.replay_sources is not None
            sources = engine.replay_sources
            if exit_request.code != sources.result.exit_code(policy=sources.options.exit_policy):
                raise
        else:
            pytest.fail('A replay must end GameEngine.start() with SystemExit')
    return engine


def replay_session_with_arguments(
    *,
    recording_path: Path,
    mocker,
    arguments: tuple[str, ...],
    action: Callable[[], None] | None = None,
    action_frame: int = 1,
) -> GoldenTraceEngine:
    """Replay through the real engine with extra command-line arguments; the exit propagates.

    Returns:
        The engine (only if start() returned, which a replay never does).

    """
    with engine_run_environment(mocker):
        Script.action, Script.action_frame = action, action_frame
        return run_engine('--replay-trace', str(recording_path), *arguments)


def add_recorded_internal_event(*, recording_path: Path, frame_number: int) -> None:
    """Add an internal event the replayed code never posts to the frame's first batch."""

    def add(trace: dict[str, Any]) -> None:
        trace['frames'][frame_number]['event_batches'][0].append({
            'type': pygame.USEREVENT + 41,
            'name': 'UserEvent',
            'origin': 'internal',
            'attributes': {},
        })

    rewrite_recording(recording_path=recording_path, change=add)


def add_recorded_external_event(
    *, recording_path: Path, frame_number: int, record: dict[str, Any]
) -> None:
    """Append an external event record to the frame's first batch."""

    def add(trace: dict[str, Any]) -> None:
        trace['frames'][frame_number]['event_batches'][0].append(record)

    rewrite_recording(recording_path=recording_path, change=add)


def tamper_first_recorded_fps(*, recording_path: Path) -> None:
    """Change the value of the first recorded FPS event to TAMPERED_FPS."""

    def tamper(trace: dict[str, Any]) -> None:
        for frame in trace['frames']:
            for batch in frame['event_batches']:
                for record in batch:
                    if record['type'] == FPSEVENT:
                        record['attributes']['fps'] = TAMPERED_FPS
                        return
        message = 'The recording has no FPS event'
        raise AssertionError(message)

    rewrite_recording(recording_path=recording_path, change=tamper)


def recorded_fps_values(*, recording_path: Path) -> list[float]:
    """Return every recorded FPS event's value, in order.

    Returns:
        The values.

    """
    frames = read_trace_result(path=recording_path).trace['frames']
    return [
        record['attributes']['fps']
        for frame in frames
        for batch in frame['event_batches']
        for record in batch
        if record['type'] == FPSEVENT
    ]


def delivered_events(*, pump_spy) -> list[pygame.event.Event]:
    """Return every event the engine's pump returned, in order.

    Returns:
        The events.

    """
    return [event for batch in pump_spy.spy_return_list for event in batch]


def blocked_states() -> dict[int, bool]:
    """Return whether SDL blocks each of REAL_INPUT_EVENT_TYPES now.

    Returns:
        Event type -> blocked.

    """
    return {
        event_type: pygame.event.get_blocked(event_type) for event_type in REAL_INPUT_EVENT_TYPES
    }


def gzip_lines(*, recording_path: Path) -> list[bytes]:
    """Return the recording's decompressed lines (header first).

    Returns:
        The lines, each with its newline.

    """
    with gzip.open(recording_path, 'rb') as recording_file:
        return recording_file.readlines()


def cut_off_after_frame(*, recording_path: Path, frame_number: int) -> None:
    """Keep the header and frames 0..frame_number, then half of the next line.

    With no gzip end-of-stream: what a killed recorder leaves.
    """
    lines = gzip_lines(recording_path=recording_path)
    partial_line = lines[frame_number + 2]
    kept = b''.join(lines[: frame_number + 2]) + partial_line[: len(partial_line) // 2]
    compressor = zlib.compressobj(wbits=GZIP_WINDOW_BITS)
    recording_path.write_bytes(compressor.compress(kept) + compressor.flush(zlib.Z_SYNC_FLUSH))


def downgrade_to_version_two(*, recording_path: Path) -> None:
    """Drop the format-3 fields and write the file as format version 2."""
    trace = read_trace_result(path=recording_path).trace
    for frame in trace['frames']:
        for field_name in RECORDING_FORMAT_THREE_FIELDS:
            frame.pop(field_name, None)
    write_trace(trace=trace, path=recording_path)
    lines = gzip_lines(recording_path=recording_path)
    header = json.loads(lines[0])
    header['format_version'] = 2
    for field_name in ('saves', 'devices', 'device_enumeration'):
        header.pop(field_name, None)
    with gzip.open(recording_path, 'wb') as recording_file:
        recording_file.write((json.dumps(header) + '\n').encode('utf-8'))
        recording_file.writelines(lines[1:])


def clocks_paced_by_frames(mocker) -> None:
    """Make the live clocks read as a perfectly paced run (what a replay serves).

    A recording made with the real wall clock reads real time, which no replay can serve (the
    replay's wall clock is the recording's start plus the frame clock). With the live wall clock
    at PACED_RECORDING_START plus the frame clock, a session that reads the clocks is replayable
    exactly (elapsed seconds are the frame clock live too, so they need no pacing).
    """
    mocker.patch('glitchygames.clock.raw_wall_clock_time', return_value=PACED_RECORDING_START)

    def paced_wall_clock_time(_sources: LiveSources) -> datetime:
        return PACED_RECORDING_START + timedelta(seconds=frame_clock_seconds())

    mocker.patch.object(LiveSources, 'wall_clock_time', new=paced_wall_clock_time)


def minimal_sources(
    *,
    frames: list[dict[str, Any]],
    is_truncated: bool = False,
    options: ReplayOptions = HEADLESS_REPLAY_OPTIONS,
) -> ReplaySources:
    """Build replay sources over in-memory frames (no file), headless unless told otherwise.

    Returns:
        The sources.

    """
    header = {
        'game_class': 'SomeGame',
        'random_seed': RANDOM_SEED,
        'recorded_at': '2026-10-19T12:00:00',
        'options': {},
    }
    return ReplaySources(
        header=header,
        frames=frames,
        format_version=3,
        is_truncated=is_truncated,
        options=options,
    )


def start_replay_in_harness(
    *, recording_path: Path, extra_arguments: tuple[str, ...] = ()
) -> GoldenTraceSceneManager:
    """Build the replay engine in the harness and return the manager, without start().

    A watched replay unless ``extra_arguments`` say ``--headless``. The caller steps frames
    (``run_frame``) or starts the loop, and uninstalls the manager afterwards. The test scenes'
    script is reset first: a recording made just before leaves its frame count in it.

    Returns:
        The scene manager, with the game scene active and the replay's sources installed.

    """
    Script.reset()
    manager = GoldenTraceSceneManager.install()
    engine = build_engine(
        scene_class=DepartureRecordedScene,
        arguments=(
            *RUN_ENGINE_ARGUMENTS,
            '--replay-trace',
            str(recording_path),
            *extra_arguments,
        ),
    )
    engine.install_game(scene_class=DepartureRecordedScene)
    return manager


def harness_replay_sources(*, manager: GoldenTraceSceneManager) -> ReplaySources:
    """Return the replay sources of a harness started by ``start_replay_in_harness``.

    Returns:
        The sources.

    """
    engine = manager.game_engine
    assert engine is not None
    assert engine.replay_sources is not None
    return engine.replay_sources


class FakeMeasuredClock:
    """The watched replay's measured clock, advanced only by its sleeps or by the test.

    Patches ``glitchygames.replay.viewer.measured_seconds``, ``sleep_for`` and
    ``sleep_coarsely`` (the viewer's sleeps until its next outer tick), so a watched replay's
    outer ticks run in no real time.

    Attributes:
        now: The measured time, in seconds.

    """

    def __init__(self, *, mocker, on_wait: Callable[[], None] | None = None) -> None:
        """Install the fake clock (undone with the test's mocker).

        Args:
            mocker: pytest-mock's fixture.
            on_wait: Called after each sleep has advanced the clock.

        """
        self.now = 1000.0
        self._on_wait = on_wait
        mocker.patch('glitchygames.clock.measured_seconds', side_effect=self.read)
        # The sleeps run inside the replay: a failure in on_wait fails the test, not as 70
        mocker.patch.object(viewer_module, 'sleep_for', side_effect=failing_the_test(self.wait))
        mocker.patch.object(
            viewer_module, 'sleep_coarsely', side_effect=failing_the_test(self.wait)
        )

    def read(self) -> float:
        """Return the fake time.

        Returns:
            Seconds.

        """
        return self.now

    def advance(self, *, seconds: float) -> None:
        """Move the fake time on."""
        self.now += seconds

    def wait(self, *, seconds: float) -> None:
        """Sleep: move the fake time on by ``seconds`` (sleep_for's signature)."""
        self.now += seconds
        if self._on_wait is not None:
            self._on_wait()


def press_keys_while_held(
    *,
    mocker,
    keys: Sequence[int],
    before_each_press: Callable[[], None] | None = None,
) -> FakeMeasuredClock:
    """Act as a watched replay's viewer: press the next key whenever the replay waits for one.

    Installs a ``FakeMeasuredClock``. Each time the replay sleeps while it waits for the viewer
    (at its start screen, or paused), one real key press (KEYDOWN, then KEYUP) is posted, which
    the next control tick reads. Sleeps until a frame is due press nothing. A replay that waits
    for the viewer after every key was pressed fails the test instead of waiting forever.

    Args:
        mocker: pytest-mock's fixture.
        keys: The keys, in order.
        before_each_press: Called before each press (to note what the viewer sees).

    Returns:
        The fake clock.

    """
    remaining_keys = list(keys)

    def press_next_key() -> None:
        sources = active_sources()
        assert isinstance(sources, ReplaySources)
        if not (sources.controls.awaiting_start or sources.controls.paused):
            return
        if before_each_press is not None:
            before_each_press()
        if not remaining_keys:
            # Named with why it waits: a replay paused at a divergence shows it in its banner
            message = (
                'the replay waited for the viewer after every key was pressed (end reason '
                f'{sources.result.end_reason!r}, banner {sources.controls.banner!r})'
            )
            raise AssertionError(message)
        key = remaining_keys.pop(0)
        pygame.event.post(_key(pygame.KEYDOWN, key))
        pygame.event.post(_key(pygame.KEYUP, key))

    return FakeMeasuredClock(mocker=mocker, on_wait=press_next_key)


def run_next_viewer_tick(*, sources: ReplaySources) -> None:
    """Close the viewer's open outer tick, if any, then run the next tick until it closes.

    The inner frames the ticks would run are not run (the frame index stays), so this only
    reads the viewer's keys once more.

    """
    while not sources.hold_frame():
        pass
    while not sources.hold_frame():
        pass


def inner_frames_per_tick(
    *, sources: ReplaySources, clock: FakeMeasuredClock, status_spy, seconds: float
) -> list[int]:
    """Run a watched replay's outer loop as the scene manager would, on the fake clock.

    Each inner frame ends at the doors (compared) and takes a tenth of a millisecond of real
    time.

    Args:
        sources: The watched replay.
        clock: Its fake measured clock.
        status_spy: A spy on ``sources.controls.update_status`` (called once per outer tick).
        seconds: How long to run, in fake measured seconds.

    Returns:
        How many inner frames each outer tick opened meanwhile ran, in order.

    """
    first_tick = status_spy.call_count + 1
    frames_by_tick: collections.Counter[int] = collections.Counter()
    end_seconds = clock.now + seconds
    while clock.now < end_seconds:
        if sources.hold_frame():
            continue
        frames_by_tick[status_spy.call_count] += 1
        sources.end_frame(frame_number=0, dt=0.0, scene=None, control_events=[])
        clock.advance(seconds=0.0001)
    return [frames_by_tick[tick] for tick in range(first_tick, status_spy.call_count + 1)]


def watched_minimal_sources(*, recorded_dt: float, frame_count: int = 5000) -> ReplaySources:
    """Installed watched replay sources over in-memory frames of one recorded dt.

    Returns:
        The sources.

    """
    sources = minimal_sources(
        frames=[recorded_frame(frame_number=index, dt=recorded_dt) for index in range(frame_count)],
        options=DEFAULT_REPLAY_OPTIONS,
    )
    install_sources(sources=sources)
    return sources


def recorded_frame(*, frame_number: int, dt: float = 0.25) -> dict[str, Any]:
    """Return a recorded frame with no scene, no sprites and no event batch (never pumped).

    Returns:
        The frame record.

    """
    return {
        'frame': frame_number,
        'scene': None,
        'sprites': [],
        'dt': dt,
        'event_batches': [],
    }


def add_second_marker(*, visible: bool, drawn_behind: bool) -> Callable[[], None]:
    """Return a scripted action that adds a second marker to the active scene.

    Args:
        visible: Whether the second marker is visible.
        drawn_behind: True to move it to the back of the scene's group (drawn before the first
            marker), False to leave it where ``add`` puts it (drawn after).

    Returns:
        The action.

    """

    def add() -> None:
        scene = required(SceneManager().active_scene, what='the running scene')
        second_marker = Marker(x=50)
        second_marker.visible = int(visible)
        scene.all_sprites.add(second_marker)
        if drawn_behind:
            scene.all_sprites.move_to_back(second_marker)

    return add


def visible_sprite_ids(*, recording_path: Path, frame_number: int) -> list[str]:
    """Return a recorded frame's visible sprites' ids, in recorded (draw) order.

    Returns:
        The ids.

    """
    frame = read_trace_result(path=recording_path).trace['frames'][frame_number]
    return [sprite['id'] for sprite in frame['sprites'] if sprite['visible']]


def post_supervisor_goal(*, as_input: bool) -> Callable[[], None]:
    """Return a scripted action that posts a user event, as input or as the game's own post.

    Returns:
        The action.

    """
    poster = post_input_event if as_input else post_event

    def post_goal() -> None:
        poster(pygame.event.Event(pygame.USEREVENT, {'supervisor_goal': 1}))

    return post_goal


class TestInputPosts:
    """post_input_event is input to the game: a replay serves it whether or not it posts it."""

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('replay_posts_it_again', [True, False])
    def test_an_input_post_replays_with_or_without_its_poster(
        self, mocker, tmp_path, replay_posts_it_again
    ):
        """A poster the replay runs again has its copy dropped; one it lacks is served."""
        action = post_supervisor_goal(as_input=True)
        recording_path = record_session(
            tmp_path=tmp_path, mocker=mocker, action=action, action_frame=ACTION_FRAME
        )
        recorded_origins = [
            record['origin']
            for frame in read_trace_result(path=recording_path).trace['frames']
            for batch in frame['event_batches']
            for record in batch
            if record['attributes'].get('supervisor_goal') == 1
        ]
        assert recorded_origins == [EXTERNAL_ORIGIN]
        engine = replay_session(
            recording_path=recording_path,
            mocker=mocker,
            action=action if replay_posts_it_again else None,
            action_frame=ACTION_FRAME,
        )
        assert engine.replay_sources is not None
        result = engine.replay_sources.result
        assert result.divergence is None, result.report()
        assert result.end_reason == 'end_of_recording'

    @pytest.mark.draws_frames
    def test_a_code_post_the_replay_never_makes_still_diverges(self, mocker, tmp_path):
        """post_event stays the game's own post (BUGS.md #84's case without post_input_event)."""
        recording_path = record_session(
            tmp_path=tmp_path,
            mocker=mocker,
            action=post_supervisor_goal(as_input=False),
            action_frame=ACTION_FRAME,
        )
        engine = replay_session(recording_path=recording_path, mocker=mocker)
        assert engine.replay_sources is not None
        divergence = engine.replay_sources.result.divergence
        assert divergence is not None
        assert divergence.kind == EVENT_DIVERGENCE


# A four-by-two sprite the console's /sprite could have made (plans/2026-11-17-sprite-command.md)
SPAWNED_BAR_TEXT = """\
[sprite]
name = "bar"
pixels = \"\"\"
####
####
\"\"\"

[colors."#"]
red = 0
green = 0
blue = 255
"""


def post_bar_spawn() -> None:
    """Post a spawn of the bar centered at world (100, 50), as /sprite does."""
    post_sprite_spawn(
        spawn=SpriteSpawn(
            toml_text=SPAWNED_BAR_TEXT, sprite_name='bar', world_x=100.0, world_y=50.0
        )
    )


def spawned_sprite_records(*, recording_path: Path) -> list[tuple[int, dict[str, Any]]]:
    """Return the recorded spawned sprites, with the frame each is in.

    Returns:
        (frame number, sprite record) pairs.

    """
    return [
        (frame_number, sprite)
        for frame_number, frame in enumerate(read_trace_result(path=recording_path).trace['frames'])
        for sprite in frame['sprites']
        if str(sprite['id']).startswith('SpawnedSprite')
    ]


class TestSpriteSpawns:
    """A /sprite spawn is recorded with its text, so a replay adds the same sprite, AI-free."""

    @pytest.mark.draws_frames
    def test_a_spawn_replays_at_its_frame_and_place(self, mocker, tmp_path):
        """Recorded in the frame it was posted, at its point; the replay matches it."""
        recording_path = record_session(
            tmp_path=tmp_path, mocker=mocker, action=post_bar_spawn, action_frame=ACTION_FRAME
        )

        recorded = spawned_sprite_records(recording_path=recording_path)
        assert [frame_number for frame_number, _sprite in recorded] == [ACTION_FRAME]
        assert recorded[0][1]['rect'] == [98, 49, 4, 2]
        engine = replay_session(recording_path=recording_path, mocker=mocker)
        assert engine.replay_sources is not None
        result = engine.replay_sources.result
        assert result.divergence is None, result.report()
        assert result.end_reason == 'end_of_recording'


# The frame the device dispatch scene's scripted presses are posted in, and the frame it quits
DEVICE_PRESS_FRAME = 1
DEVICE_QUIT_FRAME = 4
# The fake hardware of the device dispatch recording: an unmapped stick and a mapped pad
FAKE_STICK_INSTANCE_ID = 5
FAKE_PAD_INSTANCE_ID = 9


class DeviceDispatchScene(Scene):
    """A game whose marker moves by the handler each gamepad press reaches, and by polling.

    A joystick-layer press moves the marker right, a controller-layer press down; a frame in
    which the pad's controller layer holds button A moves it right one pixel. So a replay that
    dispatched a press from another layer, or read another position, moves the marker elsewhere
    and diverges.
    """

    NAME = 'DeviceDispatch'
    VERSION = '1.0'
    # (layer, instance id) of every press handled, in order (reset by each run)
    presses_handled: ClassVar[list[tuple[str, int]]] = []

    def __init__(self, options=None, groups=None):
        """Add the marker."""
        super().__init__(options=options, groups=groups)
        self.marker = Marker(x=0)
        self.all_sprites.add(self.marker)

    def dt_tick(self, dt):
        """Post the scripted presses, poll the pad, and quit after DEVICE_QUIT_FRAME."""
        frame_number = Script.start_logic_frame(dt)
        pad = self.input_devices.get(instance_id=FAKE_PAD_INSTANCE_ID)
        assert pad is not None
        assert pad.controller is not None
        if pad.controller.button(button=pygame.CONTROLLER_BUTTON_A):
            self.marker.rect.x += 1
        if frame_number == DEVICE_QUIT_FRAME:
            GameEngine.quit_game()

    def on_joy_button_down_event(self, event):
        """Move right for a joystick-layer press."""
        DeviceDispatchScene.presses_handled.append(('joystick', event.instance_id))
        self.marker.rect.x += 10

    def on_controller_button_down_event(self, event):
        """Move down for a controller-layer press."""
        DeviceDispatchScene.presses_handled.append(('controller', event.instance_id))
        self.marker.rect.y += 10


def fake_device_hardware(mocker):
    """Fake SDL's devices under the real live devices door: an unmapped stick, a mapped pad.

    The stick (device index 0) and the pad's joystick view (index 1) answer pygame's Joystick
    surface; the pad's controller holds button A on its controller layer.
    """

    def joystick_view(*, instance_id, name):
        return mocker.Mock(**{
            'get_instance_id.return_value': instance_id,
            'get_name.return_value': name,
            'get_guid.return_value': f'guid-{instance_id}',
            'get_numaxes.return_value': 2,
            'get_numbuttons.return_value': 2,
            'get_numhats.return_value': 0,
            'get_numballs.return_value': 0,
            'get_axis.return_value': 0.0,
            'get_button.return_value': False,
            'get_init.return_value': True,
            'get_power_level.return_value': 'full',
        })

    stick = joystick_view(instance_id=FAKE_STICK_INSTANCE_ID, name='Fake Stick')
    pad_view = joystick_view(instance_id=FAKE_PAD_INSTANCE_ID, name='Fake Pad')
    pad_controller = mocker.Mock(**{
        'name': 'Fake Pad',
        'as_joystick.return_value': pad_view,
        'attached.return_value': True,
        'get_init.return_value': True,
        'get_mapping.return_value': {},
        'get_axis.return_value': 0,
        'get_button.side_effect': lambda button: button == pygame.CONTROLLER_BUTTON_A,
    })
    mocker.patch('pygame.joystick.get_count', return_value=2)
    mocker.patch('pygame.joystick.Joystick', side_effect=[stick, pad_view].__getitem__)
    mocker.patch('pygame._sdl2.controller.get_count', return_value=2)
    mocker.patch('pygame._sdl2.controller.is_controller', side_effect=lambda index: index == 1)
    mocker.patch('pygame._sdl2.controller.Controller', return_value=pad_controller)


class TestDeviceDispatchReplays:
    """Which layer dispatches each device's events is recorded and replayed identically."""

    @pytest.mark.draws_frames
    def test_a_session_with_a_stick_and_a_pad_replays_with_the_same_dispatch(
        self, mocker, tmp_path
    ):
        """Auto mode: the pad's presses arrive once (controller layer), the stick's on its own.

        The recording holds the devices, the door's answers (which say the pad is mapped), both
        layers' events and the polled positions; the replay rebuilds the registry from them,
        drops the pad's joystick-layer copy again and polls the same positions, without
        touching hardware.
        """
        recording_path = tmp_path / 'devices.jsonl.gz'
        DeviceDispatchScene.presses_handled = []
        with engine_run_environment(mocker):
            fake_device_hardware(mocker)
            Script.events_by_frame = {
                DEVICE_PRESS_FRAME: [
                    # SDL sends a mapped pad's press on both layers
                    pygame.event.Event(
                        pygame.JOYBUTTONDOWN, instance_id=FAKE_PAD_INSTANCE_ID, button=0
                    ),
                    pygame.event.Event(
                        pygame.CONTROLLERBUTTONDOWN, instance_id=FAKE_PAD_INSTANCE_ID, button=0
                    ),
                    pygame.event.Event(
                        pygame.JOYBUTTONDOWN, instance_id=FAKE_STICK_INSTANCE_ID, button=1
                    ),
                ]
            }
            recording_engine = build_engine(
                scene_class=DeviceDispatchScene,
                arguments=(
                    *RUN_ENGINE_ARGUMENTS,
                    '--input-mode',
                    'auto',
                    '--record-trace',
                    str(recording_path),
                    '--random-seed',
                    str(RANDOM_SEED),
                ),
            )
            recording_engine.start()
        recorded_presses = list(DeviceDispatchScene.presses_handled)
        # The recording holds both layers' events (the dispatch choice is made again on replay)
        recorded_press_types = [
            (record['type'], record['attributes']['instance_id'])
            for frame in read_trace_result(path=recording_path).trace['frames']
            for batch in frame['event_batches']
            for record in batch
            if record['type'] in {pygame.JOYBUTTONDOWN, pygame.CONTROLLERBUTTONDOWN}
        ]
        assert recorded_press_types == [
            (pygame.JOYBUTTONDOWN, FAKE_PAD_INSTANCE_ID),
            (pygame.CONTROLLERBUTTONDOWN, FAKE_PAD_INSTANCE_ID),
            (pygame.JOYBUTTONDOWN, FAKE_STICK_INSTANCE_ID),
        ]

        # Tripwires: a replay never opens or enumerates real hardware
        for hardware_entry_point in (
            'pygame.joystick.get_count',
            'pygame.joystick.Joystick',
            'pygame._sdl2.controller.get_count',
            'pygame._sdl2.controller.is_controller',
            'pygame._sdl2.controller.Controller',
        ):
            mocker.patch(hardware_entry_point, side_effect=AssertionError('hardware reached'))
        DeviceDispatchScene.presses_handled = []
        with engine_run_environment(mocker):
            replay_engine = build_engine(
                scene_class=DeviceDispatchScene,
                arguments=(
                    *RUN_ENGINE_ARGUMENTS,
                    '--replay-trace',
                    str(recording_path),
                    '--headless',
                ),
            )
            with pytest.raises(SystemExit) as exit_info:
                replay_engine.start()

        assert recorded_presses == [
            ('controller', FAKE_PAD_INSTANCE_ID),
            ('joystick', FAKE_STICK_INSTANCE_ID),
        ]
        assert DeviceDispatchScene.presses_handled == recorded_presses
        assert exit_info.value.code == ExitCode.SUCCESS
        assert replay_engine.replay_sources is not None
        result = replay_engine.replay_sources.result
        assert result.divergence is None
        assert result.end_reason == 'end_of_recording'
        # The recorded options hold the input mode, so the replay ran in auto mode too
        assert replay_engine.input_devices.input_mode == 'auto'


class TestRoundTrip:
    """A recorded session replays without divergence."""

    @pytest.mark.draws_frames
    def test_scripted_session_replays_without_divergence(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        engine = replay_session(recording_path=recording_path, mocker=mocker)
        assert engine.replay_sources is not None
        result = engine.replay_sources.result
        assert result.divergence is None
        assert result.end_reason == 'end_of_recording'
        assert result.frames_replayed == len(read_trace_result(path=recording_path).trace['frames'])

    @pytest.mark.draws_frames
    def test_clock_reads_replay_exactly(self, mocker, tmp_path):
        # This file's own `clock` names are fake clocks: the engine's is engine_clock here
        from glitchygames import clock as engine_clock

        def place_marker_from_clocks() -> None:
            scene = SceneManager().active_scene
            assert isinstance(scene, ArrivalRecordedScene)
            marker = scene.marker
            marker.rect.x = int(engine_clock.wall_clock_epoch_seconds() * 1000) % 1000
            marker.rect.y = int(engine_clock.elapsed_seconds() * 1000) % 1000

        clocks_paced_by_frames(mocker)
        recording_path = record_session(
            tmp_path=tmp_path,
            mocker=mocker,
            action=place_marker_from_clocks,
            action_frame=CLOCK_ACTION_FRAME,
        )
        mocker.stopall()
        # The replay must not read real time: the live wall clock is a mock from here on
        mocker.patch('glitchygames.clock.raw_wall_clock_time')
        engine = replay_session(
            recording_path=recording_path,
            mocker=mocker,
            action=place_marker_from_clocks,
            action_frame=CLOCK_ACTION_FRAME,
        )
        assert engine.replay_sources is not None
        assert engine.replay_sources.result.divergence is None
        assert engine.replay_sources.result.end_reason == 'end_of_recording'


# The display, clipboard, locale and keymap events, as SDL posts them (pygame-ce's own fields)
DISPLAY_CLIPBOARD_LOCALE_KEYMAP_EVENTS = (
    pygame.event.Event(pygame.WINDOWDISPLAYCHANGED, display_index=1, window=None),
    pygame.event.Event(pygame.CLIPBOARDUPDATE),
    pygame.event.Event(pygame.LOCALECHANGED),
    pygame.event.Event(pygame.KEYMAPCHANGED),
)
DISPLAY_CLIPBOARD_LOCALE_KEYMAP_TYPES = {
    event.type for event in DISPLAY_CLIPBOARD_LOCALE_KEYMAP_EVENTS
}


def post_display_clipboard_locale_keymap_events() -> None:
    """Post the four events into SDL's queue, as the window system would during a frame."""
    for event in DISPLAY_CLIPBOARD_LOCALE_KEYMAP_EVENTS:
        pygame.event.post(event)


class TestDisplayClipboardLocaleKeymapEvents:
    """The four routed environment events are recorded, served and handled like their siblings.

    Recording is generic by type (no format change): the replay serves them from the recording
    and the engine routes them to the game's hooks again, so neither run counts them unhandled.
    """

    @pytest.mark.draws_frames
    def test_they_are_recorded_and_replayed_to_the_game(self, mocker, tmp_path):
        recording_path = record_session(
            tmp_path=tmp_path,
            mocker=mocker,
            action=post_display_clipboard_locale_keymap_events,
            action_frame=ACTION_FRAME,
        )
        recorded_types = set(_recorded_event_types(recording_path=recording_path))
        assert recorded_types >= DISPLAY_CLIPBOARD_LOCALE_KEYMAP_TYPES
        pump_spy = mocker.spy(GoldenTraceEngine, '_pump_events')

        engine = replay_session(recording_path=recording_path, mocker=mocker)

        assert engine.replay_sources is not None
        assert engine.replay_sources.result.divergence is None
        served = [
            event
            for event in delivered_events(pump_spy=pump_spy)
            if event.type in DISPLAY_CLIPBOARD_LOCALE_KEYMAP_TYPES
        ]
        assert [(event.type, event.dict) for event in served] == [
            (event.type, event.dict) for event in DISPLAY_CLIPBOARD_LOCALE_KEYMAP_EVENTS
        ]
        assert not DISPLAY_CLIPBOARD_LOCALE_KEYMAP_TYPES & set(engine.unhandled_events)


class TestDivergence:
    """The first difference is found, reported and logged."""

    @pytest.mark.draws_frames
    def test_a_one_pixel_change_is_reported_at_its_frame(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        tamper_first_sprite_rect(recording_path=recording_path, frame_number=3)
        engine = replay_session(recording_path=recording_path, mocker=mocker)
        assert engine.replay_sources is not None
        result = engine.replay_sources.result
        divergence = result.divergence
        assert divergence is not None
        assert (divergence.frame_number, divergence.kind, divergence.field) == (
            3,
            SPRITE_DIVERGENCE,
            'rect',
        )
        assert result.end_reason == 'diverged'
        assert result.frames_replayed == 4

    @pytest.mark.expected_log('ERROR', 'game.engine', 'Replay diverged at frame')
    @pytest.mark.draws_frames
    @LIVE_MOUSE_FOCUS_FRAMES_VARY
    def test_a_watched_divergence_is_logged_and_exits_as_diverged(
        self, mocker, tmp_path, caplog, capsys
    ):
        """A replay without --headless logs its report (stdout stays clean) and still exits."""
        # INFO records: the level is the run's (--log-cli-level, WARNING in CI), never a module's
        # (BUGS.md #236: it passed in CI only while a script imported at collection set game
        # to INFO)
        caplog.set_level(logging.INFO)
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        tamper_first_sprite_rect(recording_path=recording_path, frame_number=3)
        shutdown_spy = mocker.spy(GoldenTraceEngine, '_shutdown')
        # Space starts the replay; it pauses at the divergence, and Esc ends it
        press_keys_while_held(mocker=mocker, keys=(pygame.K_SPACE, pygame.K_ESCAPE))
        with pytest.raises(SystemExit) as exit_info:
            replay_session_with_arguments(
                recording_path=recording_path, mocker=mocker, arguments=()
            )
        assert exit_info.value.code == ExitCode.REPLAY_DIVERGED
        engine = shutdown_spy.call_args.args[0]
        assert engine.replay_sources is not None
        divergence = engine.replay_sources.result.divergence
        assert divergence is not None
        assert divergence.describe().startswith('frame 3: sprite ')
        assert engine.replay_sources.result.report() in caplog.text
        assert f'Replay diverged at {divergence.describe()}' in caplog.text
        assert f'Exiting with {ExitCode.REPLAY_DIVERGED.describe()}' in caplog.text
        assert 'Replay diverged' not in capsys.readouterr().out

    @pytest.mark.draws_frames
    def test_a_watched_match_is_logged_and_exits_as_success(self, mocker, tmp_path, caplog):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        recorded_frame_count = len(read_trace_result(path=recording_path).trace['frames'])
        caplog.set_level('INFO', logger='game.engine')
        # The recorded game quits itself in its last frame, so Space is the only key needed
        press_keys_while_held(mocker=mocker, keys=(pygame.K_SPACE,))
        with pytest.raises(SystemExit) as exit_info:
            replay_session_with_arguments(
                recording_path=recording_path, mocker=mocker, arguments=()
            )
        assert exit_info.value.code == ExitCode.SUCCESS
        assert f'Replay matched {recorded_frame_count} frames (end of recording)' in caplog.text

    def test_describe_format(self):
        divergence = Divergence(
            frame_number=6120,
            kind=SPRITE_DIVERGENCE,
            subject='Ball#2',
            field='rect',
            expected=[412, 300, 16, 16],
            actual=[412, 301, 16, 16],
        )
        assert divergence.describe() == (
            'frame 6120: sprite Ball#2 rect expected [412, 300, 16, 16], got [412, 301, 16, 16]'
        )

    @pytest.mark.draws_frames
    def test_a_live_run_drawing_two_sprites_the_other_way_round_diverges_naming_both(
        self, mocker, tmp_path
    ):
        recording_path = record_session(
            tmp_path=tmp_path,
            mocker=mocker,
            action=add_second_marker(visible=True, drawn_behind=False),
            action_frame=CLOCK_ACTION_FRAME,
        )
        assert visible_sprite_ids(
            recording_path=recording_path, frame_number=CLOCK_ACTION_FRAME
        ) == [
            'Marker#0',
            'Marker#1',
        ]
        engine = replay_session(
            recording_path=recording_path,
            mocker=mocker,
            action=add_second_marker(visible=True, drawn_behind=True),
            action_frame=CLOCK_ACTION_FRAME,
        )
        assert engine.replay_sources is not None
        result = engine.replay_sources.result
        divergence = result.divergence
        assert divergence is not None
        assert (divergence.frame_number, divergence.kind, divergence.field) == (
            CLOCK_ACTION_FRAME,
            SPRITE_DIVERGENCE,
            DRAW_ORDER_FIELD,
        )
        assert divergence.expected == DrawOrderPair(
            first_id='Marker#0', first_place=0, second_id='Marker#1', second_place=1
        )
        assert divergence.actual == DrawOrderPair(
            first_id='Marker#1', first_place=0, second_id='Marker#0', second_place=1
        )
        assert divergence.describe() == (
            f'frame {CLOCK_ACTION_FRAME}: sprite Marker#0 draw order expected Marker#0 before '
            'Marker#1 (visible places 0, 1), got Marker#1 before Marker#0 (visible places 0, 1)'
        )
        assert result.affected_sprite_ids == ['Marker#0', 'Marker#1']
        assert result.end_reason == 'diverged'

    @pytest.mark.draws_frames
    def test_a_replay_drawing_its_sprites_in_the_recorded_order_matches(self, mocker, tmp_path):
        add_marker = add_second_marker(visible=True, drawn_behind=False)
        recording_path = record_session(
            tmp_path=tmp_path, mocker=mocker, action=add_marker, action_frame=CLOCK_ACTION_FRAME
        )
        # Two visible sprites in a frame: their order is compared, not vacuously equal
        assert visible_sprite_ids(
            recording_path=recording_path, frame_number=CLOCK_ACTION_FRAME
        ) == [
            'Marker#0',
            'Marker#1',
        ]
        engine = replay_session(
            recording_path=recording_path,
            mocker=mocker,
            action=add_second_marker(visible=True, drawn_behind=False),
            action_frame=CLOCK_ACTION_FRAME,
        )
        assert engine.replay_sources is not None
        result = engine.replay_sources.result
        assert result.divergence is None
        assert result.end_reason == 'end_of_recording'

    @pytest.mark.draws_frames
    def test_an_invisible_sprite_drawn_elsewhere_in_the_group_does_not_diverge(
        self, mocker, tmp_path
    ):
        """An invisible sprite draws nothing, so its place in the draw order shows nothing."""
        recording_path = record_session(
            tmp_path=tmp_path,
            mocker=mocker,
            action=add_second_marker(visible=False, drawn_behind=False),
            action_frame=CLOCK_ACTION_FRAME,
        )
        recorded_frame_record = read_trace_result(path=recording_path).trace['frames'][
            CLOCK_ACTION_FRAME
        ]
        assert [sprite['id'] for sprite in recorded_frame_record['sprites']] == [
            'Marker#0',
            'Marker#1',
        ]
        engine = replay_session(
            recording_path=recording_path,
            mocker=mocker,
            action=add_second_marker(visible=False, drawn_behind=True),
            action_frame=CLOCK_ACTION_FRAME,
        )
        assert engine.replay_sources is not None
        result = engine.replay_sources.result
        assert result.divergence is None
        assert result.end_reason == 'end_of_recording'

    def test_only_the_visible_sprites_order_is_compared(self):
        def frame_record(order: list[tuple[str, bool]]) -> dict[str, Any]:
            return {
                'scene': 'Game',
                'sprites': [
                    {'id': sprite_id, 'rect': [0, 0, 4, 4], 'visible': visible}
                    for sprite_id, visible in order
                ],
            }

        recorded = frame_record([('Ball#0', True), ('Hidden#0', False), ('Ball#1', True)])
        for replayed_order in (
            [('Hidden#0', False), ('Ball#0', True), ('Ball#1', True)],
            [('Ball#0', True), ('Ball#1', True), ('Hidden#0', False)],
        ):
            replayed = frame_record(replayed_order)
            assert (
                driver_module.first_frame_difference(
                    frame_index=0, recorded=recorded, replayed=replayed
                )
                is None
            )
            assert driver_module.differing_sprite_ids(recorded=recorded, replayed=replayed) == []
        swapped = frame_record([('Ball#1', True), ('Hidden#0', False), ('Ball#0', True)])
        divergence = driver_module.first_frame_difference(
            frame_index=0, recorded=recorded, replayed=swapped
        )
        assert divergence is not None
        assert divergence.field == DRAW_ORDER_FIELD
        assert driver_module.differing_sprite_ids(recorded=recorded, replayed=swapped) == [
            'Ball#0',
            'Ball#1',
        ]

    def test_a_sprite_that_differs_otherwise_is_reported_before_the_draw_order(self):
        recorded = {
            'scene': 'Game',
            'sprites': [
                {'id': 'Ball#0', 'rect': [0, 0, 4, 4], 'visible': True},
                {'id': 'Ball#1', 'rect': [8, 0, 4, 4], 'visible': True},
            ],
        }
        replayed = {
            'scene': 'Game',
            'sprites': [
                {'id': 'Ball#1', 'rect': [8, 1, 4, 4], 'visible': True},
                {'id': 'Ball#0', 'rect': [0, 0, 4, 4], 'visible': True},
            ],
        }
        divergence = driver_module.first_frame_difference(
            frame_index=0, recorded=recorded, replayed=replayed
        )
        assert divergence is not None
        assert (divergence.subject, divergence.field) == ('Ball#1', 'rect')
        assert driver_module.differing_sprite_ids(recorded=recorded, replayed=replayed) == [
            'Ball#1'
        ]

    def test_a_different_scene_is_a_scene_divergence(self, mocker):
        frame = recorded_frame(frame_number=0)
        frame['scene'] = 'TitleScene'
        sources = minimal_sources(frames=[frame])
        scene = mocker.Mock()
        scene.all_sprites.sprites.return_value = []
        sources.end_frame(frame_number=0, dt=0.25, scene=scene, control_events=[])
        divergence = sources.result.divergence
        assert divergence is not None
        assert divergence.kind == SCENE_DIVERGENCE
        assert divergence.describe() == 'frame 0: scene expected TitleScene, got Mock'

    def test_missing_and_extra_sprites_diverge_as_present(self, mocker):
        frame = recorded_frame(frame_number=0)
        # The scene stand-in below is a Mock, so its class name is 'Mock'
        frame['scene'] = 'Mock'
        sources = minimal_sources(frames=[frame])
        assert sources.recording.recorded_frame_fields(frame_index=0) == {}
        scene = mocker.Mock()
        scene.all_sprites.sprites.return_value = [
            mocker.Mock(rect=pygame.Rect(1, 2, 3, 4), visible=True)
        ]
        sources.end_frame(frame_number=0, dt=0.25, scene=scene, control_events=[])
        divergence = sources.result.divergence
        assert divergence is not None
        assert (divergence.kind, divergence.field, divergence.expected, divergence.actual) == (
            SPRITE_DIVERGENCE,
            'present',
            False,
            True,
        )

    def test_a_run_that_ends_early_is_a_length_divergence(self):
        sources = minimal_sources(
            frames=[recorded_frame(frame_number=0), recorded_frame(frame_number=1)]
        )
        sources.end_frame(frame_number=0, dt=0.25, scene=None, control_events=[])
        sources.finish_run()
        divergence = sources.result.divergence
        assert divergence is not None
        assert (divergence.kind, divergence.expected, divergence.actual) == (
            LENGTH_DIVERGENCE,
            2,
            1,
        )
        assert sources.result.end_reason == 'diverged'


class TestReplayDoors:
    """What each replay door serves."""

    def test_frame_time_serves_each_recorded_dt_then_the_measurement(self):
        sources = minimal_sources(
            frames=[recorded_frame(frame_number=0, dt=0.5), recorded_frame(frame_number=1, dt=0.75)]
        )
        assert sources.frame_seconds(measured=9.0) == 0.5
        sources.end_frame(frame_number=0, dt=0.5, scene=None, control_events=[])
        assert sources.frame_seconds(measured=9.0) == 0.75
        sources.end_frame(frame_number=1, dt=0.75, scene=None, control_events=[])
        assert sources.frame_seconds(measured=9.0) == 9.0
        assert sources.stop_requested
        assert sources.result.end_reason == 'end_of_recording'

    def test_frames_are_indexed_by_the_sources_own_count(self):
        """The scene manager's frame numbers (a playback scope's) never pick a recorded frame."""
        sources = minimal_sources(
            frames=[recorded_frame(frame_number=0, dt=0.5), recorded_frame(frame_number=1, dt=0.75)]
        )
        sources.end_frame(frame_number=500, dt=0.5, scene=None, control_events=[])
        assert sources.frame_seconds(measured=9.0) == 0.75

    def test_wall_clock_is_recorded_start_plus_frame_clock(self):
        from glitchygames.sources import advance_frame_clock

        sources = minimal_sources(frames=[recorded_frame(frame_number=0)])
        advance_frame_clock(seconds=1.5)
        assert sources.wall_clock_time() == datetime(2026, 10, 19, 12, 0, 1, 500000, tzinfo=UTC)

    def test_recorded_frame_fields_for_a_rebaseline(self):
        frame = recorded_frame(frame_number=0)
        frame['saves_opened'] = {'game': {}}
        frame['device_enumeration'] = [
            {'call': 'joystick_count', 'device_index': None, 'value': 0, 'error': None}
        ]
        sources = minimal_sources(frames=[frame])
        assert sources.recording.recorded_frame_fields(frame_index=0) == {
            'saves_opened': {'game': {}},
            'device_enumeration': frame['device_enumeration'],
        }

    def test_a_frame_past_the_recordings_end_hands_a_rebaseline_nothing(self):
        """A frame the recording does not have took no saves, devices or histories from it."""
        frame = recorded_frame(frame_number=0)
        frame['saves_opened'] = {'game': {}}
        frame['content_hash'] = ['0123456789abcdef']
        frame['processing_seconds'] = [0.002]
        sources = minimal_sources(frames=[frame])
        assert sources.recording.recorded_frame_histories(frame_index=0) == {
            'content_hash': ['0123456789abcdef'],
            'processing_seconds': [0.002],
        }
        assert sources.recording.recorded_frame_fields(frame_index=1) == {}
        assert sources.recording.recorded_frame_histories(frame_index=1) == {}

    def test_recorded_options_override_all_but_the_local_ones(self):
        options = {'resolution': '640x480', 'log_level': 'debug', 'replay_trace': 'here'}
        apply_recorded_options(
            options=options,
            recorded={
                'resolution': '320x240',
                'log_level': 'warning',
                'replay_trace': None,
                'input_mode': 'joystick',
                'pair': [1, 2],
            },
        )
        assert options == {
            'resolution': '320x240',
            'log_level': 'debug',
            'replay_trace': 'here',
            'input_mode': 'joystick',
            'pair': (1, 2),
        }
        assert {'replay_trace', 'record_trace', 'log_level'} <= REPLAY_LOCAL_OPTIONS

    def test_a_replay_opens_the_ports_its_recording_named(self):
        """--midi-input and --midi-output are the recording's, not the replay command's."""
        options = {'midi_input': ['Other'], 'midi_output': []}
        # As a header holds them: argparse's lists, tagged
        recorded = {'midi_input': json_safe_value(['Keys']), 'midi_output': json_safe_value([])}
        assert recorded['midi_input'] == {'__list__': ['Keys']}
        apply_recorded_options(options=options, recorded=json.loads(json.dumps(recorded)))
        assert options == {'midi_input': ['Keys'], 'midi_output': []}
        assert not {'midi_input', 'midi_output'} & REPLAY_LOCAL_OPTIONS

    def test_malformed_recorded_port_names_are_refused_and_change_no_option(self):
        options = {'midi_input': ['Other'], 'resolution': '640x480'}
        with pytest.raises(TraceFormatError, match='midi_input'):
            apply_recorded_options(
                options=options, recorded={'resolution': '320x240', 'midi_input': 5}
            )
        assert options == {'midi_input': ['Other'], 'resolution': '640x480'}

    def test_debug_events_stays_local(self):
        """debug_events follows this run's --debug-events, never the recording's."""
        options = {'debug_events': True}
        apply_recorded_options(options=options, recorded={'debug_events': False})
        assert options == {'debug_events': True}

    @pytest.mark.parametrize(
        ('recorded_system', 'meaning', 'replayed_system'),
        [
            ('freetype', None, 'auto'),
            ('freetype', FONT_SYSTEM_THREE_VALUE_MEANING, 'freetype'),
            ('pygame', None, 'pygame'),
            ('pygame', FONT_SYSTEM_THREE_VALUE_MEANING, 'pygame'),
            ('auto', FONT_SYSTEM_THREE_VALUE_MEANING, 'auto'),
        ],
        ids=[
            'old-freetype-is-auto',
            'new-freetype-is-freetype',
            'old-pygame',
            'new-pygame',
            'new-auto',
        ],
    )
    def test_the_recorded_font_system_replays_by_what_its_header_says_it_means(
        self, recorded_system, meaning, replayed_system
    ):
        """Gap: every recording made before `auto` says freetype, its then default.

        Applied as the explicit freetype that now forces every text site, it moved the text
        sprites' rects and every golden diverged. A recording without the
        ``font_system_meaning`` field is old: its freetype replays as auto. One with it replays
        its font_system as recorded.
        """
        options = {'font_system': 'auto'}

        apply_recorded_options(
            options=options,
            recorded={'font_system': recorded_system},
            font_system_meaning=meaning,
        )

        assert options == {'font_system': replayed_system}

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        ('marked', 'replayed_system'), [(True, 'freetype'), (False, 'auto')], ids=['new', 'old']
    )
    def test_a_recorded_freetype_replays_by_its_headers_marker(
        self, mocker, tmp_path, marked, replayed_system
    ):
        """The header field reaches the replay: the real recording path, then the real replay.

        Gap: ``apply_recorded_options`` was tested alone, so the replay could pass it no marker.
        """
        recording_path = record_session(
            tmp_path=tmp_path, mocker=mocker, extra_arguments=('--font-system', 'freetype')
        )
        assert read_trace_result(path=recording_path).trace['options']['font_system'] == 'freetype'
        if not marked:
            # An older recording: the field is not there
            rewrite_recording(
                recording_path=recording_path,
                change=lambda trace: trace.pop(FONT_SYSTEM_MEANING_HEADER_FIELD),
            )

        engine = replay_session(recording_path=recording_path, mocker=mocker)

        assert engine.options['font_system'] == replayed_system

    @pytest.mark.draws_frames
    def test_a_new_recording_writes_the_font_system_meaning(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)

        header = read_trace_result(path=recording_path).trace

        assert header[FONT_SYSTEM_MEANING_HEADER_FIELD] == FONT_SYSTEM_THREE_VALUE_MEANING

    def test_a_rebaseline_carries_the_header_as_it_is(self, tmp_path):
        """An old golden stays old (NEW was replayed as auto); a marked one stays marked."""
        from glitchygames.replay.rebaseline import rebaseline_header

        def rebaselined(original_header):
            return rebaseline_header(
                original_header=original_header,
                original_path=tmp_path / 'old.jsonl.gz',
                measurement_run=rebaseline_measurement_run(),
                game_class=DepartureRecordedScene,
                original_recording=None,
            )

        old = rebaselined({'random_seed': 5})
        new = rebaselined({
            'random_seed': 5,
            FONT_SYSTEM_MEANING_HEADER_FIELD: FONT_SYSTEM_THREE_VALUE_MEANING,
        })

        assert FONT_SYSTEM_MEANING_HEADER_FIELD not in old
        assert new[FONT_SYSTEM_MEANING_HEADER_FIELD] == FONT_SYSTEM_THREE_VALUE_MEANING

    @pytest.mark.draws_frames
    def test_the_real_queue_is_drained_with_the_engines_fastevents_setting(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        mocker.patch.object(GameEngine, 'USE_FASTEVENTS', new=True)
        live_sources_spy = mocker.spy(LiveSources, '__init__')
        replay_session(recording_path=recording_path, mocker=mocker)
        assert live_sources_spy.call_args_list
        assert all(
            call.kwargs['use_fastevents'] is True for call in live_sources_spy.call_args_list
        )

    def test_tracking_survives_a_recording_wrapping_the_replay(self, tmp_path):
        """install_sources tells the replay it is replaced, then installed again inside."""
        sources = minimal_sources(frames=[recorded_frame(frame_number=0)])
        install_sources(sources=sources)
        recorder = GameplayRecorder(path=tmp_path / 'rebaseline.jsonl.gz', header={})
        try:
            install_sources(sources=RecordingSources(inner=sources, recorder=recorder))
            recorder.close()
            # The recorder gave up its ownership; the replay, installed inside, still holds one
            post_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_z))
            assert len(pending_internal_posts()) == 1
            batch = sources.pump_events()
        finally:
            recorder.close()
        assert [(event.type, event.key) for event in batch] == [(pygame.KEYDOWN, pygame.K_z)]
        assert sources.last_batch_origins() == [INTERNAL_ORIGIN]

    def test_a_recording_over_a_replay_copies_its_origins_and_frame_fields(self, mocker, tmp_path):
        """Over a replay, origins come from its merge and saves/device fields from its frames."""
        enumeration = [{'call': 'joystick_count', 'device_index': None, 'value': 0, 'error': None}]
        frame = {
            **recorded_frame(frame_number=0),
            'saves_opened': {'game': {}},
            'device_enumeration': enumeration,
        }
        sources = minimal_sources(frames=[frame])
        install_sources(sources=sources)
        key_press = pygame.event.Event(pygame.KEYDOWN, key=pygame.K_z)
        mocker.patch.object(sources, 'pump_events', return_value=[key_press])
        # The replay served the press as a recorded external event
        mocker.patch.object(sources, 'last_batch_origins', return_value=['external'])
        recording_path = tmp_path / 'rebaseline.jsonl.gz'
        recorder = GameplayRecorder(path=recording_path, header={})
        recording_sources = RecordingSources(inner=sources, recorder=recorder, replayed=sources)
        try:
            # The live tracker would call it internal
            post_event(key_press)
            recording_sources.pump_events()
            # Not snapshotted: the frame's recorded saves_opened is copied instead
            recording_sources.saves(namespace='other')
            recording_sources.end_frame(frame_number=0, dt=0.25, scene=None, control_events=[])
        finally:
            recorder.close()
            pygame.event.clear()
        (recorded,) = read_trace_result(path=recording_path).trace['frames']
        assert [record['origin'] for record in recorded['event_batches'][0]] == ['external']
        assert recorded['saves_opened'] == {'game': {}}
        assert recorded['device_enumeration'] == enumeration
        assert 'devices_opened' not in recorded


class TestPrivateEventQueue:
    """An inner context posts to and drains a queue of its own, never SDL's (audit rows S5, S6)."""

    def test_a_post_in_an_inner_context_never_reaches_sdls_queue(self):
        pygame.event.clear()
        probe_type = pygame.event.custom_type()
        inner_context = EngineContext(name='inner')
        with inner_context.active():
            private_event_queue().enabled = True
            assert post_event(pygame.event.Event(probe_type, value=1))
            assert post_input_event(pygame.event.Event(probe_type, value=2))
            private_events = list(private_event_queue().events)
        assert pygame.event.get(eventtype=probe_type) == []
        assert [event.dict for event in private_events] == [{'value': 1}, {'value': 2}]
        assert not private_event_queue().enabled
        assert private_event_queue().events == []

    def test_an_inner_replays_pump_leaves_an_owners_event_in_sdls_queue(self):
        pygame.event.clear()
        owner_type = pygame.event.custom_type()
        post_event(pygame.event.Event(owner_type, value='owner'))
        sources = minimal_sources(frames=[recorded_frame(frame_number=0)])
        with EngineContext(name='inner').active():
            private_event_queue().enabled = True
            install_sources(sources=sources)
            sources.pump_events()
        left_in_sdl = pygame.event.get(eventtype=owner_type)
        assert [event.dict for event in left_in_sdl] == [{'value': 'owner'}]
        pygame.event.clear()

    def test_an_inner_replay_serves_its_own_posts_as_internal(self):
        pygame.event.clear()
        probe_type = pygame.event.custom_type()
        sources = minimal_sources(frames=[recorded_frame(frame_number=0)])
        with EngineContext(name='inner').active():
            private_event_queue().enabled = True
            install_sources(sources=sources)
            post_event(pygame.event.Event(probe_type, value=3))
            batch = sources.pump_events()
            assert [event.dict for event in batch if event.type == probe_type] == [{'value': 3}]
            assert sources.last_batch_origins() == [INTERNAL_ORIGIN]
            assert private_event_queue().events == []

    def test_an_inner_replay_never_blocks_input_at_sdl(self):
        pygame.event.clear()
        watched_types = (pygame.KEYDOWN, pygame.MOUSEMOTION, pygame.JOYAXISMOTION)
        blocked_before = {
            event_type: pygame.event.get_blocked(event_type) for event_type in watched_types
        }
        sources = minimal_sources(frames=[recorded_frame(frame_number=0)])
        with EngineContext(name='inner').active():
            private_event_queue().enabled = True
            install_sources(sources=sources)
            sources.pump_events()
            sources.pump_events()
        blocked_after = {
            event_type: pygame.event.get_blocked(event_type) for event_type in watched_types
        }
        assert blocked_after == blocked_before


# A custom event type no game in this file posts: an earlier run's event left in SDL's queue
LEFT_OVER_EVENT_TYPE = pygame.event.custom_type()


def _recorded_event_types(*, recording_path: Path) -> list[int]:
    """Return the type of every event the recording's frames hold, in order."""
    return [
        record['type']
        for frame in read_trace_result(path=recording_path).trace['frames']
        for batch in frame.get('event_batches', [])
        for record in batch
    ]


class TestCustomEventsQueuedBeforeTheRun:
    """A run takes none of the custom events an earlier run left in SDL's queue (BUGS.md #276).

    A custom type is internal by type alone, so a left-over one was recorded as the run's own
    internal event, or taken by a replay for one its code posted: a divergence at frame 0.
    """

    @pytest.mark.draws_frames
    def test_a_recording_holds_none_of_them(self, mocker, tmp_path):
        pygame.event.post(pygame.event.Event(LEFT_OVER_EVENT_TYPE, left='over'))
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        assert LEFT_OVER_EVENT_TYPE not in _recorded_event_types(recording_path=recording_path)

    @pytest.mark.draws_frames
    def test_a_watched_replay_started_with_one_queued_does_not_diverge(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        pygame.event.post(pygame.event.Event(LEFT_OVER_EVENT_TYPE, left='over'))
        digest_path = tmp_path / 'digests.jsonl'
        press_keys_while_held(mocker=mocker, keys=(pygame.K_SPACE,))
        with pytest.raises(SystemExit) as exit_info:
            replay_session_with_arguments(
                recording_path=recording_path,
                mocker=mocker,
                arguments=('--replay-digest', str(digest_path)),
            )
        _, divergence = read_digest_file(path=digest_path)
        assert (divergence, exit_info.value.code) == (None, ExitCode.SUCCESS)


class TestReplayFps:
    """--replay-fps: FPS events from the recorded frame times (default) or this machine's."""

    @pytest.mark.draws_frames
    def test_the_default_is_recorded(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        engine = replay_session(recording_path=recording_path, mocker=mocker)
        assert engine.replay_sources is not None
        assert engine.replay_sources.options.fps_source == RECORDED_REPLAY_FPS
        assert minimal_sources(frames=[recorded_frame(frame_number=0)]).options.fps_source == (
            RECORDED_REPLAY_FPS
        )

    def test_the_performance_frame_time_door_serves_each_mode(self):
        recorded_sources = minimal_sources(frames=[recorded_frame(frame_number=0)])
        real_sources = minimal_sources(
            frames=[recorded_frame(frame_number=0)],
            options=ReplayOptions(fps_source=REAL_REPLAY_FPS),
        )
        assert recorded_sources.performance_frame_seconds(measured=9.0, frame_seconds=0.5) == 0.5
        assert real_sources.performance_frame_seconds(measured=9.0, frame_seconds=0.5) == 9.0
        live_sources = LiveSources(random_seed=RANDOM_SEED)
        assert live_sources.performance_frame_seconds(measured=9.0, frame_seconds=0.5) == 0.5

    @pytest.mark.draws_frames
    def test_recorded_posts_the_recorded_fps_on_another_machine(self, mocker, tmp_path):
        recording_path = record_session(
            tmp_path=tmp_path, mocker=mocker, extra_arguments=EVERY_FRAME_FPS_ARGUMENTS
        )
        expected_fps_values = recorded_fps_values(recording_path=recording_path)
        assert expected_fps_values
        mocker.patch.object(
            recording_test_module, 'FAKE_CLOCK_STEP_SECONDS', REPLAY_MACHINE_CLOCK_STEP_SECONDS
        )
        pump_spy = mocker.spy(GoldenTraceEngine, '_pump_events')
        engine = replay_session(recording_path=recording_path, mocker=mocker)
        assert engine.replay_sources is not None
        assert engine.replay_sources.result.divergence is None
        delivered_fps_values = [
            event.fps for event in delivered_events(pump_spy=pump_spy) if event.type == FPSEVENT
        ]
        assert delivered_fps_values == expected_fps_values

    @pytest.mark.draws_frames
    def test_recorded_compares_the_fps_events(self, mocker, tmp_path):
        recording_path = record_session(
            tmp_path=tmp_path, mocker=mocker, extra_arguments=EVERY_FRAME_FPS_ARGUMENTS
        )
        tamper_first_recorded_fps(recording_path=recording_path)
        engine = replay_session(recording_path=recording_path, mocker=mocker)
        assert engine.replay_sources is not None
        divergence = engine.replay_sources.result.divergence
        assert divergence is not None
        assert (divergence.kind, divergence.field) == (EVENT_DIVERGENCE, 'missing internal event')
        assert isinstance(divergence.expected, dict)
        assert divergence.expected['attributes']['fps'] == TAMPERED_FPS

    @pytest.mark.expected_log(
        'WARNING',
        'game.replay',
        '--replay-fps real: FPS events follow this machine and are not compared',
    )
    @pytest.mark.draws_frames
    def test_real_posts_measured_fps_and_does_not_compare_it(self, mocker, tmp_path, caplog):
        recording_path = record_session(
            tmp_path=tmp_path, mocker=mocker, extra_arguments=EVERY_FRAME_FPS_ARGUMENTS
        )
        tamper_first_recorded_fps(recording_path=recording_path)
        recorded_dts = {
            frame['dt'] for frame in read_trace_result(path=recording_path).trace['frames']
        }
        mocker.patch.object(
            recording_test_module, 'FAKE_CLOCK_STEP_SECONDS', REPLAY_MACHINE_CLOCK_STEP_SECONDS
        )
        pump_spy = mocker.spy(GoldenTraceEngine, '_pump_events')
        performance_spy = mocker.spy(ReplaySources, 'performance_frame_seconds')
        shutdown_spy = mocker.spy(GoldenTraceEngine, '_shutdown')
        press_keys_while_held(mocker=mocker, keys=(pygame.K_SPACE,))
        with pytest.raises(SystemExit) as exit_info:
            replay_session_with_arguments(
                recording_path=recording_path,
                mocker=mocker,
                arguments=('--replay-fps', REAL_REPLAY_FPS),
            )
        assert exit_info.value.code == ExitCode.SUCCESS
        engine = shutdown_spy.call_args.args[0]
        assert engine.replay_sources is not None
        assert engine.replay_sources.options.fps_source == REAL_REPLAY_FPS
        assert engine.replay_sources.result.divergence is None
        assert engine.replay_sources.result.end_reason == 'end_of_recording'
        measured_frame_seconds = [
            call.kwargs['measured'] for call in performance_spy.call_args_list
        ]
        assert measured_frame_seconds
        assert not recorded_dts & set(measured_frame_seconds)
        delivered_fps_values = [
            event.fps for event in delivered_events(pump_spy=pump_spy) if event.type == FPSEVENT
        ]
        assert delivered_fps_values
        measured_fps_values = {1.0 / seconds for seconds in measured_frame_seconds}
        assert set(delivered_fps_values) <= measured_fps_values
        # The debug overlay's performance panel follows the measured frame times too
        overlay_frame_times = engine.scene_manager.debug_overlay.frame_times()
        assert overlay_frame_times
        assert set(overlay_frame_times) <= set(measured_frame_seconds)
        notices = [
            record
            for record in caplog.records
            if record.getMessage().startswith('--replay-fps real: FPS events follow this machine')
        ]
        assert len(notices) == 1

    @pytest.mark.expected_log(
        'WARNING', 'game.engine', '--replay-fps is ignored without --replay-trace'
    )
    def test_without_replay_trace_it_warns_and_is_ignored(self, caplog):
        with constructed_engine('--replay-fps', REAL_REPLAY_FPS) as engine:
            assert engine.replay_sources is None
        warnings_logged = [
            record
            for record in caplog.records
            if '--replay-fps is ignored without --replay-trace' in record.getMessage()
        ]
        assert len(warnings_logged) == 1

    def test_a_recording_cannot_override_it(self):
        assert 'replay_fps' in REPLAY_LOCAL_OPTIONS
        options = {'replay_fps': REAL_REPLAY_FPS}
        apply_recorded_options(options=options, recorded={'replay_fps': RECORDED_REPLAY_FPS})
        assert options == {'replay_fps': REAL_REPLAY_FPS}


def as_another_game(trace: dict[str, Any]) -> None:
    """Rewrite a recording's header as another game's: its logical name gone, another class."""
    trace.pop('game')
    trace['game_class'] = 'SomeOtherGame'


def as_a_game_from_another_module(trace: dict[str, Any]) -> None:
    """Rewrite a recording's header as a same-named game's from another module."""
    trace.pop('game')
    trace['game_module'] = 'some_other_package.game'


def stand_in_game(*, name: str, module: str) -> type:
    """A plain class standing in for a game class (not a Scene: no subclass walk finds it)."""
    return type(name, (), {'__module__': module})


class TestRecordedGameCheck:
    """check_recorded_game: a recording of another game is refused, the same game accepted."""

    def test_the_recorded_games_module_and_name_are_accepted(self):
        check_recorded_game(
            header={'game_class': 'Game', 'game_module': 'paddleslap'},
            game_class=stand_in_game(name='Game', module='paddleslap'),
        )

    def test_another_game_of_the_same_name_is_refused(self):
        with pytest.raises(ReplayRefusedError, match=r'glitchygames\.examples\.joystick_demo'):
            check_recorded_game(
                header={'game_class': 'Game', 'game_module': 'glitchygames.examples.joystick_demo'},
                game_class=stand_in_game(name='Game', module='paddleslap'),
            )

    def test_a_recording_naming_the_games_logical_name_is_accepted(self):
        game = stand_in_game(name='Game', module='paddleslap')
        check_recorded_game(
            header={'game_class': 'Game', 'game': 'games.paddleslap:Game'}, game_class=game
        )

    def test_a_logical_name_of_another_game_is_refused(self):
        game = stand_in_game(name='Game', module='paddleslap')
        with pytest.raises(ReplayRefusedError, match=r'demos\.joystick_demo:Game'):
            check_recorded_game(
                header={'game_class': 'Game', 'game': 'demos.joystick_demo:Game'}, game_class=game
            )

    def test_a_game_that_moved_still_matches_its_logical_name(self, mocker):
        """The same game reported in a member package (after a move) is the same game."""
        # A stand-in game the real table does not list, moved into a member package of its own
        mocker.patch.dict(logical_names.MEMBER_LAYERS, {'space_game': 'games'})
        moved = stand_in_game(name='Game', module='space_game')
        check_recorded_game(
            header={'game_class': 'Game', 'game': 'games.space_game:Game'}, game_class=moved
        )

    def test_an_old_format_recording_is_compared_by_its_exact_module(self):
        """No `game` field (recorded before logical names): the module must match exactly."""
        game = stand_in_game(name='Game', module='glitchygames.examples.paddleslap')
        check_recorded_game(
            header={'game_class': 'Game', 'game_module': 'glitchygames.examples.paddleslap'},
            game_class=game,
        )
        moved = stand_in_game(name='Game', module='paddleslap')
        with pytest.raises(ReplayRefusedError, match=r'glitchygames\.examples\.paddleslap'):
            check_recorded_game(
                header={'game_class': 'Game', 'game_module': 'glitchygames.examples.paddleslap'},
                game_class=moved,
            )

    def test_a_plain_replay_of_an_old_format_recording_of_a_moved_game_names_the_remedy(self):
        """Recorded before logical names, the game since moved: convert it with --rebaseline."""
        moved = stand_in_game(name='Game', module='paddleslap')
        with pytest.raises(ReplayRefusedError) as refusal:
            check_recorded_game(
                header={'game_class': 'Game', 'game_module': 'glitchygames.examples.paddleslap'},
                game_class=moved,
            )
        message = str(refusal.value)
        assert 'before logical names' in message
        assert 'has since moved' in message
        assert '--replay-trace OLD --rebaseline NEW --headless' in message

    def test_a_rebaseline_accepts_an_old_format_recording_of_a_moved_game(self):
        """Under --rebaseline the qualified names decide: the module may differ (it moved)."""
        moved = stand_in_game(name='Game', module='paddleslap')
        check_recorded_game(
            header={'game_class': 'Game', 'game_module': 'glitchygames.examples.paddleslap'},
            game_class=moved,
            is_rebaseline=True,
        )

    def test_a_rebaseline_still_refuses_an_old_format_recording_of_another_game(self):
        moved = stand_in_game(name='Game', module='paddleslap')
        with pytest.raises(ReplayRefusedError, match='not '):
            check_recorded_game(
                header={'game_class': 'Other', 'game_module': 'glitchygames.examples.paddleslap'},
                game_class=moved,
                is_rebaseline=True,
            )

    @pytest.mark.parametrize(
        ('header', 'game_module'),
        [
            # Recorded before headers held the module
            ({'game_class': 'Game'}, 'paddleslap'),
            # The module defining the game run as the script itself, either way round (python
            # some_game.py; not python -m paddleslap, whose __main__.py imports paddleslap)
            ({'game_class': 'Game', 'game_module': '__main__'}, 'paddleslap'),
            ({'game_class': 'Game', 'game_module': 'paddleslap'}, '__main__'),
        ],
    )
    def test_without_both_modules_the_name_alone_is_checked(self, header, game_module):
        check_recorded_game(
            header=header, game_class=stand_in_game(name='Game', module=game_module)
        )
        with pytest.raises(ReplayRefusedError):
            check_recorded_game(
                header=header, game_class=stand_in_game(name='Other', module=game_module)
            )


class TestRefusals:
    """Recordings that cannot be replayed, or only in part."""

    @pytest.mark.expected_log('ERROR', 'game.engine', 'Cannot replay')
    @pytest.mark.draws_frames
    def test_wrong_game_is_refused(self, mocker, tmp_path, caplog):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        rewrite_recording(
            recording_path=recording_path,
            change=as_another_game,
        )
        with pytest.raises(SystemExit) as exit_info:
            replay_session(recording_path=recording_path, mocker=mocker)
        assert exit_info.value.code == ExitCode.UNUSABLE_INPUT
        assert 'SomeOtherGame' in caplog.text

    @pytest.mark.expected_log('ERROR', 'game.engine', 'Cannot replay')
    @pytest.mark.draws_frames
    def test_a_same_named_game_from_another_module_is_refused(self, mocker, tmp_path, caplog):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        rewrite_recording(
            recording_path=recording_path,
            change=as_a_game_from_another_module,
        )
        with pytest.raises(SystemExit) as exit_info:
            replay_session(recording_path=recording_path, mocker=mocker)
        assert exit_info.value.code == ExitCode.UNUSABLE_INPUT
        assert 'some_other_package.game' in caplog.text

    @pytest.mark.expected_log('ERROR', 'game.engine', 'Cannot replay')
    @pytest.mark.draws_frames
    def test_a_recording_naming_another_logical_name_is_refused(self, mocker, tmp_path, caplog):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        rewrite_recording(
            recording_path=recording_path,
            change=lambda trace: trace.update(game='games.some_other_game:DepartureRecordedScene'),
        )
        with pytest.raises(SystemExit) as exit_info:
            replay_session(recording_path=recording_path, mocker=mocker)
        assert exit_info.value.code == ExitCode.UNUSABLE_INPUT
        assert 'games.some_other_game:DepartureRecordedScene' in caplog.text

    @pytest.mark.draws_frames
    def test_a_recording_made_through_the_engine_holds_logical_names_and_replays(
        self, mocker, tmp_path
    ):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        trace = read_trace_result(path=recording_path).trace
        starts = [
            frame[SCENE_START_FIELD] for frame in trace['frames'] if SCENE_START_FIELD in frame
        ]

        assert trace['game'] == logical_name(scene_class=DepartureRecordedScene)
        assert starts
        for start in starts:
            module = logical_module_name(module=start['scene_module'])
            assert start['scene'] == f'{module}:{start["scene_class"]}'
        engine = replay_session(recording_path=recording_path, mocker=mocker)
        assert engine.replay_sources is not None
        assert engine.replay_sources.result.divergence is None

    @pytest.mark.expected_log('ERROR', 'game.engine', 'Cannot replay')
    def test_missing_file_is_refused(self, mocker, tmp_path):
        with pytest.raises(SystemExit) as exit_info:
            replay_session(recording_path=tmp_path / 'missing.jsonl.gz', mocker=mocker)
        assert exit_info.value.code == ExitCode.MISSING_INPUT

    @pytest.mark.expected_log('ERROR', 'game.engine', 'Cannot replay')
    @pytest.mark.parametrize('kind', ['plain text', 'directory'])
    def test_a_file_that_is_not_a_readable_recording_is_unusable_data(
        self, mocker, tmp_path, caplog, kind
    ):
        """A path that exists but is not a gzip recording is unusable data, not missing input."""
        recording_path = tmp_path / 'not-a-recording.jsonl.gz'
        if kind == 'directory':
            recording_path.mkdir()
        else:
            recording_path.write_text('this is not a recording\n', encoding='utf-8')
        with pytest.raises(SystemExit) as exit_info:
            replay_session(recording_path=recording_path, mocker=mocker)
        assert exit_info.value.code == ExitCode.UNUSABLE_INPUT
        assert f'Cannot replay {recording_path}' in caplog.text

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        'change',
        [
            pytest.param(
                lambda trace: trace.update(devices=[{'kind': 'joystick'}]), id='device descriptor'
            ),
            pytest.param(
                lambda trace: trace.update(device_enumeration=['not an answer']),
                id='enumeration answer',
            ),
            pytest.param(lambda trace: trace.update(saves='not a mapping'), id='saves'),
            pytest.param(
                lambda trace: trace['frames'][0].update(input_changes={'pressed_scancodes': 5}),
                id='input changes',
            ),
        ],
    )
    @pytest.mark.expected_log('ERROR', 'game.engine', 'Cannot replay')
    def test_a_malformed_header_or_first_frame_is_unusable_input(
        self, mocker, tmp_path, caplog, change
    ):
        """Fields the replay decodes as it starts are refused like an unreadable file, not 1."""
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        rewrite_recording(recording_path=recording_path, change=change)
        caplog.clear()
        with pytest.raises(SystemExit) as exit_info:
            replay_session(recording_path=recording_path, mocker=mocker)
        assert exit_info.value.code == ExitCode.UNUSABLE_INPUT
        refusals = [record for record in caplog.records if 'Cannot replay' in record.getMessage()]
        assert len(refusals) == 1
        assert 'The recording is malformed' in refusals[0].getMessage()

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        ('change', 'reason'),
        [
            pytest.param(
                lambda trace: trace.update(recorded_at='yesterday'),
                "recorded_at 'yesterday' is not ISO 8601",
                id='unreadable start time',
            ),
            pytest.param(
                lambda trace: trace.pop('recorded_at'),
                'has no recorded_at start time (found None)',
                id='no start time',
            ),
        ],
    )
    @pytest.mark.expected_log('ERROR', 'game.engine', 'Cannot replay')
    def test_a_header_without_a_readable_start_time_is_unusable_input(
        self, mocker, tmp_path, caplog, change, reason
    ):
        """The replay's wall clock starts at recorded_at: without it the recording is refused."""
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        rewrite_recording(recording_path=recording_path, change=change)
        caplog.clear()
        with pytest.raises(SystemExit) as exit_info:
            replay_session(recording_path=recording_path, mocker=mocker)
        assert exit_info.value.code == ExitCode.UNUSABLE_INPUT
        refusals = [record for record in caplog.records if 'Cannot replay' in record.getMessage()]
        assert len(refusals) == 1
        assert reason in refusals[0].getMessage()

    @pytest.mark.expected_log('ERROR', 'game.engine', 'Cannot replay')
    @pytest.mark.draws_frames
    def test_unsupported_format_version_is_refused_without_a_traceback(
        self, mocker, tmp_path, caplog
    ):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        lines = gzip_lines(recording_path=recording_path)
        header = json.loads(lines[0])
        header['format_version'] = 99
        with gzip.open(recording_path, 'wb') as recording_file:
            recording_file.write((json.dumps(header) + '\n').encode('utf-8'))
            recording_file.writelines(lines[1:])
        caplog.clear()
        with pytest.raises(SystemExit) as exit_info:
            replay_session(recording_path=recording_path, mocker=mocker)
        assert exit_info.value.code == ExitCode.UNUSABLE_INPUT
        refusals = [record for record in caplog.records if 'Cannot replay' in record.getMessage()]
        assert len(refusals) == 1
        assert 'format_version 99' in refusals[0].getMessage()
        assert refusals[0].exc_info is None

    @pytest.mark.expected_log('ERROR', 'game.engine', 'Cannot replay')
    @pytest.mark.draws_frames
    def test_recording_over_a_replay_is_refused(self, mocker, tmp_path, caplog):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        with engine_run_environment(mocker), pytest.raises(SystemExit) as exit_info:
            run_engine(
                '--replay-trace',
                str(recording_path),
                '--record-trace',
                str(tmp_path / 'over-the-replay.jsonl.gz'),
            )
        assert exit_info.value.code == ExitCode.OPTIONS_REFUSED
        assert 'record over a replay with --rebaseline NEW --headless' in caplog.text
        assert not (tmp_path / 'over-the-replay.jsonl.gz').exists()

    @pytest.mark.expected_log('WARNING', 'game.replay', 'is cut off after')
    @pytest.mark.draws_frames
    def test_truncated_recording_replays_to_the_cut_off(self, mocker, tmp_path, caplog):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        cut_off_after_frame(recording_path=recording_path, frame_number=2)
        engine = replay_session(recording_path=recording_path, mocker=mocker)
        assert engine.replay_sources is not None
        assert engine.replay_sources.result.end_reason == 'truncated'
        assert engine.replay_sources.result.frames_replayed == 3
        assert engine.replay_sources.result.divergence is None
        assert f'{recording_path} is cut off after 3 complete frames; replaying up to there' in (
            caplog.text
        )

    @pytest.mark.expected_log(
        'WARNING',
        'game.input.devices',
        'Device enumeration joystick_count(None) is not in the recording; answe',
    )
    @pytest.mark.expected_log('WARNING', 'game.replay', 'The recording is format version')
    @pytest.mark.draws_frames
    def test_version_two_recording_replays_every_frame_with_the_pump_count_check(
        self, mocker, tmp_path
    ):
        """Version-2 frames have event batches but no input or control fields: still exact."""
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        downgrade_to_version_two(recording_path=recording_path)
        frames = read_trace_result(path=recording_path).trace['frames']
        assert all('event_batches' in frame for frame in frames)
        assert not any(
            field_name in frame for frame in frames for field_name in RECORDING_FORMAT_THREE_FIELDS
        )
        engine = replay_session(recording_path=recording_path, mocker=mocker)
        assert engine.replay_sources is not None
        result = engine.replay_sources.result
        assert result.divergence is None
        assert result.end_reason == 'end_of_recording'
        assert result.frames_replayed == len(frames)

    @pytest.mark.expected_log(
        'WARNING',
        'game.input.devices',
        'Device enumeration joystick_count(None) is not in the recording; answe',
    )
    @pytest.mark.expected_log('WARNING', 'game.replay', 'The recording is format version')
    @pytest.mark.draws_frames
    def test_version_two_recording_replays_with_a_warning(self, mocker, tmp_path, caplog):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        downgrade_to_version_two(recording_path=recording_path)
        engine = replay_session(recording_path=recording_path, mocker=mocker)
        assert engine.replay_sources is not None
        assert engine.replay_sources.result.divergence is None
        warnings = [
            record
            for record in caplog.records
            if 'polled input will read as idle' in record.getMessage()
        ]
        assert len(warnings) == 1

    @pytest.mark.expected_log(
        'WARNING', 'game.replay', 'The recording was made with engine version'
    )
    @pytest.mark.draws_frames
    def test_different_engine_version_warns_once(self, mocker, tmp_path, caplog):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        rewrite_recording(
            recording_path=recording_path,
            change=lambda trace: trace.update(engine_version='0.0.1'),
        )
        engine = replay_session(recording_path=recording_path, mocker=mocker)
        assert engine.replay_sources is not None
        assert engine.replay_sources.result.divergence is None
        warnings = [record for record in caplog.records if '0.0.1' in record.getMessage()]
        assert len(warnings) == 1


# A live headless run's target: a period of exactly 15_625_000 ns
LIVE_HEADLESS_TARGET_FPS = 64

# SDL driver names no SDL has: what the driver variables hold before the engine starts, in tests
# whose pygame.init is a stub (pygame is already started on the worker, so nothing reads them)
UNUSED_VIDEO_DRIVER = 'unused-video-driver'
UNUSED_AUDIO_DRIVER = 'unused-audio-driver'


# The window size the stand-in window manager gives a window asked for at the golden scripts'
# 800x480, and one no recording here has
WINDOW_MANAGER_SIZE = (800, 600)
UNRECORDED_WINDOW_SIZE = (640, 400)
# Enough frames to compare the display-height stand-in's sprite place (set from the screen height
# when it is built), as PaddleSlap's paddles were compared
DISPLAY_SIZE_FRAME_COUNT = 10


def window_manager_choosing_size(*, mocker, size: tuple[int, int]):
    """Make every window open at `size`, whatever size is asked for (BUGS.md #191).

    A stand-in for a window manager that widens, tiles or resizes a new window: the display
    simply has another size than requested, with no warning (pygame's set_mode answers at the
    size the window got).

    Returns:
        The patch, for ``mocker.stop`` once the window manager should step aside.

    """
    real_set_mode = pygame.display.set_mode

    def set_mode_at_the_chosen_size(requested_size, flags=0, *more_arguments):
        del requested_size
        return real_set_mode(size, flags, *more_arguments)

    return mocker.patch('pygame.display.set_mode', side_effect=set_mode_at_the_chosen_size)


class DisplayHeightScene(Scene):
    """A stand-in game that places its sprite from the display's height, as PaddleSlap does.

    PaddleSlap centers its paddles vertically from ``screen_height`` when it is built
    (src/games/paddleslap/src/paddleslap/__init__.py:142-151), so a replay on a display of
    another height would place them elsewhere.
    """

    NAME = 'Display Height'
    VERSION = '1.0'

    def __init__(self, options: dict[str, Any] | None = None, groups: Any = None) -> None:
        """Center the marker vertically on the display."""
        super().__init__(options=options, groups=groups)
        self.marker = Marker(x=20)
        self.marker.rect.y = self.screen_height // 2
        self.all_sprites.add(self.marker)


def record_on_a_window_of_another_size(*, mocker, path: Path) -> None:
    """Record a game asking for 800x480 on a window the window manager makes 800x600."""
    # GameEngine._shutdown quits pygame; later tests on this worker still need it
    mocker.patch('pygame.quit')
    mocker.patch('pygame.display.quit')
    window_manager = window_manager_choosing_size(mocker=mocker, size=WINDOW_MANAGER_SIZE)
    try:
        record_scripted_session(
            scene_class=DisplayHeightScene,
            script=InputScript(),
            frame_count=DISPLAY_SIZE_FRAME_COUNT,
            path=path,
        )
    finally:
        mocker.stop(window_manager)


# The stick-drift session: the stand-in stick's axis 0 rests at STICK_DRIFT, a drift inside a
# wide deadzone and outside the default one, from frame STICK_DRIFT_FRAME of
# STICK_DRIFT_SESSION_FRAMES
STICK_DRIFT_SESSION_FRAMES = 12
STICK_DRIFT_FRAME = 4
STICK_DRIFT = 0.2
# The drift action's threshold: any position past the deadzone holds it
STICK_DRIFT_THRESHOLD = 0.1
# A deadzone that swallows STICK_DRIFT (the default, DEFAULT_DEADZONE 0.15, does not)
WIDE_AXIS_DEADZONE = 0.3
# Where the drift marker stands, and how far right it steps while the drift action is held
STICK_DRIFT_MARKER_X = 20
STICK_DRIFT_MARKER_STEP = 10


class StickDriftScene(Scene):
    """A stand-in game whose ``ActionMap`` follows ``--axis-deadzone``, as every game's should.

    It builds its map with ``ActionMap.from_engine_options`` and feeds it the stand-in stick's
    axis events; its marker steps right while ``drift_right`` (axis 0 past
    ``STICK_DRIFT_THRESHOLD``, after the deadzone) is held, so a replay compares what the
    deadzone decided.
    """

    NAME = 'Stick Drift'
    VERSION = '1.0'

    def __init__(self, options: dict[str, Any] | None = None, groups: Any = None) -> None:
        """Build the action map from the run's options and add the marker."""
        super().__init__(options=options, groups=groups)
        self.actions = ActionMap.from_engine_options(self.options)
        self.actions.bind('drift_right', controller_axis=(0, STICK_DRIFT_THRESHOLD))
        self.marker = Marker(x=STICK_DRIFT_MARKER_X)
        self.all_sprites.add(self.marker)

    @override
    def dt_tick(self, dt: float) -> None:
        """Place the marker by whether the drift action is held."""
        super().dt_tick(dt)
        held = self.actions.is_held('drift_right')
        self.marker.rect.x = STICK_DRIFT_MARKER_X + (STICK_DRIFT_MARKER_STEP if held else 0)
        self.marker.dirty = 1
        self.actions.begin_frame()

    @override
    def on_joy_axis_motion_event(self, event: JoyAxisEvent) -> None:
        """Feed the stick's motion to the action map."""
        self.actions.handle_event(event)


def record_stick_drift(*, mocker, path: Path) -> None:
    """Record the stick-drift session under the default deadzone, on the stand-in stick."""
    # GameEngine._shutdown quits pygame; later tests on this worker still need it
    mocker.patch('pygame.quit')
    mocker.patch('pygame.display.quit')
    script = InputScript()
    script.at(
        STICK_DRIFT_FRAME,
        pygame.event.Event(
            pygame.JOYAXISMOTION,
            instance_id=STAND_IN_STICK.instance_id,
            axis=0,
            value=STICK_DRIFT,
        ),
    )
    record_scripted_session(
        scene_class=StickDriftScene,
        script=script,
        frame_count=STICK_DRIFT_SESSION_FRAMES,
        path=path,
        stand_in_devices=[STAND_IN_STICK],
        random_seed=RANDOM_SEED,
    )


# The session TestUnhandledEventsRaiseByTheReplaysOwnFlag records: one mouse motion, on frame
# UNHANDLED_MOUSE_MOTION_FRAME of UNHANDLED_MOUSE_MOTION_SESSION_FRAMES
UNHANDLED_MOUSE_MOTION_SESSION_FRAMES = 6
UNHANDLED_MOUSE_MOTION_FRAME = 2


class MouseIgnoringScene(Scene):
    """A stand-in game that declares no handler for the mouse's motion, which it is sent once."""

    NAME = 'Mouse Ignoring'
    VERSION = '1.0'


def record_unhandled_mouse_motion(*, path: Path) -> None:
    """Record a session in which one mouse motion reaches a scene with no handler for it."""
    script = InputScript()
    script.at(
        UNHANDLED_MOUSE_MOTION_FRAME,
        pygame.event.Event(pygame.MOUSEMOTION, pos=(8, 8), rel=(1, 0), buttons=(0, 0, 0)),
    )
    record_scripted_session(
        scene_class=MouseIgnoringScene,
        script=script,
        frame_count=UNHANDLED_MOUSE_MOTION_SESSION_FRAMES,
        path=path,
        stand_in_devices=[],
        random_seed=RANDOM_SEED,
    )


@pytest.mark.unhandled_events_allowed(
    reason='each run has the flag, or does not, by its own command line'
)
class TestUnhandledEventsRaiseByTheReplaysOwnFlag:
    """``--no-unhandled-events`` checks a run: a replay follows its own, never the recording's."""

    @pytest.mark.expected_log(
        'ERROR', 'game.engine', "Runtime error during game execution @ scene 'Mouse Ignoring'"
    )
    @pytest.mark.expected_log('ERROR', 'game.engine', 'To report this, run the game again')
    @pytest.mark.draws_frames
    def test_the_flag_makes_the_replay_of_an_unchecked_recording_raise(
        self, mocker, tmp_path, caplog
    ):
        mocker.patch('pygame.quit')
        mocker.patch('pygame.display.quit')
        recording_path = tmp_path / 'unchecked.jsonl.gz'
        record_unhandled_mouse_motion(path=recording_path)
        recorded_options = read_trace_result(path=recording_path).trace['options']
        assert recorded_options['no_unhandled_events'] is False

        replay = replay_through_engine(
            mocker=mocker,
            scene_class=MouseIgnoringScene,
            path=recording_path,
            extra_arguments=('--no-unhandled-events',),
        )

        assert replay.exit_status == ExitCode.INTERNAL_ERROR
        raised = [record.exc_info[1] for record in caplog.records if record.exc_info]
        assert [type(error) for error in raised] == [UnhandledEventError]

    @pytest.mark.draws_frames
    def test_a_recording_made_with_the_flag_replays_unchecked_without_it(self, mocker, tmp_path):
        mocker.patch('pygame.quit')
        mocker.patch('pygame.display.quit')
        recording_path = tmp_path / 'checked.jsonl.gz'
        record_unhandled_mouse_motion(path=recording_path)

        def store_the_flag(trace: dict[str, Any]) -> None:
            trace['options']['no_unhandled_events'] = True

        rewrite_recording(recording_path=recording_path, change=store_the_flag)

        replay = replay_through_engine(
            mocker=mocker, scene_class=MouseIgnoringScene, path=recording_path
        )

        assert replay.exit_status == ExitCode.SUCCESS


class TestRecordedAxisDeadzone:
    """``--axis-deadzone`` decides gameplay, so a replay plays the recording's, never its own.

    The recording holds the stick's raw position (a JOYAXISMOTION's value), not the action the
    deadzone resolved it to: the deadzone is applied again on replay. It is a recorded option
    (not in ``REPLAY_LOCAL_OPTIONS``), so the replay restores it (``apply_recorded_options``).
    The 2026-11-24 quantity inventory (row 51) could not tell which, by grep.
    """

    @pytest.mark.draws_frames
    @pytest.mark.frames_vary(
        reason='the session runs the real frame loop: each frame moves by its measured frame time'
    )
    def test_the_recording_holds_the_raw_stick_position_and_the_deadzone(self, mocker, tmp_path):
        recording_path = tmp_path / 'stick-drift.jsonl.gz'
        record_stick_drift(mocker=mocker, path=recording_path)

        trace = read_trace_result(path=recording_path).trace
        recorded_axis_values = [
            record['attributes']['value']
            for frame in trace['frames']
            for batch in frame.get('event_batches', [])
            for record in batch
            if record['type'] == pygame.JOYAXISMOTION
        ]
        assert recorded_axis_values == [STICK_DRIFT]
        assert trace['options']['axis_deadzone'] == DEFAULT_DEADZONE
        assert 'axis_deadzone' not in REPLAY_LOCAL_OPTIONS
        # Under the default deadzone the drift held the action: the marker stepped right
        marker_x_values = {
            sprite['rect'][0] for frame in trace['frames'] for sprite in frame['sprites']
        }
        assert marker_x_values == {
            STICK_DRIFT_MARKER_X,
            STICK_DRIFT_MARKER_X + STICK_DRIFT_MARKER_STEP,
        }

    @pytest.mark.draws_frames
    @pytest.mark.frames_vary(
        reason='the session runs the real frame loop: each frame moves by its measured frame time'
    )
    def test_a_replay_given_another_deadzone_plays_the_recorded_one(self, mocker, tmp_path):
        """Replayed with a deadzone that would swallow the drift, it still matches every frame."""
        recording_path = tmp_path / 'stick-drift.jsonl.gz'
        record_stick_drift(mocker=mocker, path=recording_path)

        replay = replay_through_engine(
            mocker=mocker,
            scene_class=StickDriftScene,
            path=recording_path,
            extra_arguments=('--axis-deadzone', str(WIDE_AXIS_DEADZONE)),
        )

        assert replay.exit_status == ExitCode.SUCCESS, replay.result.divergence
        assert replay.result.frames_replayed == STICK_DRIFT_SESSION_FRAMES

    @pytest.mark.draws_frames
    @pytest.mark.frames_vary(
        reason='the session runs the real frame loop: each frame moves by its measured frame time'
    )
    def test_without_the_recorded_deadzone_another_one_diverges(self, mocker, tmp_path):
        """The control: the deadzone really changes gameplay, so the header field is what holds it.

        With ``axis_deadzone`` taken out of the header, the replay's own wide deadzone swallows the
        drift and the marker never steps: a sprite divergence.
        """
        recording_path = tmp_path / 'stick-drift.jsonl.gz'
        record_stick_drift(mocker=mocker, path=recording_path)
        rewrite_recording(
            recording_path=recording_path,
            change=lambda trace: trace['options'].pop('axis_deadzone'),
        )

        replay = replay_through_engine(
            mocker=mocker,
            scene_class=StickDriftScene,
            path=recording_path,
            extra_arguments=('--axis-deadzone', str(WIDE_AXIS_DEADZONE)),
        )

        assert replay.result.divergence is not None
        assert replay.result.divergence.kind == SPRITE_DIVERGENCE


class TestRecordedDisplaySize:
    """A replay opens its window at the recorded display size, or refuses (BUGS.md #191)."""

    @pytest.mark.draws_frames
    @pytest.mark.frames_vary(
        reason='the session runs the real frame loop: each frame moves by its measured frame time'
    )
    def test_a_recording_on_a_window_of_another_size_replays_at_that_size(self, mocker, tmp_path):
        """The game places its sprite from the display height, so the size must be the same."""
        recording_path = tmp_path / 'display-height.jsonl.gz'
        record_on_a_window_of_another_size(mocker=mocker, path=recording_path)
        header = read_trace_result(path=recording_path).trace
        assert header['options']['resolution'] == '800x480'
        assert header['screen_size'] == list(WINDOW_MANAGER_SIZE)

        replay = replay_through_engine(
            mocker=mocker, scene_class=DisplayHeightScene, path=recording_path
        )

        assert replay.exit_status == ExitCode.SUCCESS, replay.result.divergence
        assert replay.result.frames_replayed == DISPLAY_SIZE_FRAME_COUNT

    @pytest.mark.expected_log('ERROR', 'game.engine', 'Cannot replay')
    @pytest.mark.draws_frames
    def test_a_window_that_does_not_open_at_the_recorded_size_is_refused(
        self, mocker, tmp_path, caplog
    ):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        recorded_size = read_trace_result(path=recording_path).trace['screen_size']
        window_manager_choosing_size(mocker=mocker, size=UNRECORDED_WINDOW_SIZE)
        caplog.clear()

        with pytest.raises(SystemExit) as exit_info:
            replay_session(recording_path=recording_path, mocker=mocker)

        assert exit_info.value.code == ExitCode.UNUSABLE_INPUT
        refusals = [record for record in caplog.records if 'Cannot replay' in record.getMessage()]
        assert len(refusals) == 1
        assert refusals[0].getMessage() == (
            f'Cannot replay {recording_path}: it was recorded on a '
            f'{recorded_size[0]}x{recorded_size[1]} display, but the window opened at 640x400 '
            f'(the window manager chose another size); refusing to replay it'
        )

    @pytest.mark.draws_frames
    @pytest.mark.expected_log(
        'WARNING',
        'game.replay',
        'The recording does not hold the size of the display it was made on',
    )
    @pytest.mark.parametrize(
        'format_version',
        [
            # A version 2 recording also predates input-state capture and device answers
            pytest.param(
                2,
                marks=[
                    pytest.mark.expected_log(
                        'WARNING', 'game.replay', 'recorded before input-state capture'
                    ),
                    pytest.mark.expected_log(
                        'WARNING', 'game.input.devices', 'is not in the recording'
                    ),
                ],
            ),
            3,
        ],
    )
    def test_a_recording_without_a_size_replays_at_its_resolution_with_a_warning(
        self, mocker, tmp_path, caplog, format_version
    ):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        if format_version == 2:
            downgrade_to_version_two(recording_path=recording_path)
        lines = gzip_lines(recording_path=recording_path)
        header = json.loads(lines[0])
        del header['screen_size']
        with gzip.open(recording_path, 'wb') as recording_file:
            recording_file.write((json.dumps(header) + '\n').encode('utf-8'))
            recording_file.writelines(lines[1:])
        caplog.clear()

        engine = replay_session(recording_path=recording_path, mocker=mocker)

        assert engine.replay_sources is not None
        assert engine.replay_sources.result.divergence is None
        assert engine.screen.get_size() == (320, 240)
        warnings = [
            record.getMessage()
            for record in caplog.records
            if 'does not hold the size of the display' in record.getMessage()
        ]
        assert warnings == [
            (
                'The recording does not hold the size of the display it was made on (no '
                'screen_size in its header); the replay opens its window at the recorded '
                '--resolution 320x240 and diverges if the recorded window had another size'
            )
        ]

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        'screen_size',
        [[800], [800, 0], [800, '480'], [True, 480], '800x480', {'width': 800}],
        ids=['one number', 'zero height', 'text height', 'boolean width', 'text', 'mapping'],
    )
    @pytest.mark.expected_log('ERROR', 'game.engine', 'Cannot replay')
    def test_a_malformed_size_is_unusable_input(self, mocker, tmp_path, caplog, screen_size):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        rewrite_recording(
            recording_path=recording_path,
            change=lambda trace: trace.update(screen_size=screen_size),
        )
        caplog.clear()

        with pytest.raises(SystemExit) as exit_info:
            replay_session(recording_path=recording_path, mocker=mocker)

        assert exit_info.value.code == ExitCode.UNUSABLE_INPUT
        refusals = [record for record in caplog.records if 'Cannot replay' in record.getMessage()]
        assert len(refusals) == 1
        assert (
            f'The recording header screen_size is not a positive [width, height] (found '
            f'{screen_size!r})'
        ) in refusals[0].getMessage()

    def test_the_recorded_size_replaces_the_recorded_resolution(self):
        options = {'resolution': '800x480'}

        apply_recorded_screen_size(options=options, screen_size=WINDOW_MANAGER_SIZE)

        assert options == {'resolution': '800x600'}

    @pytest.mark.parametrize(
        ('header', 'display_size', 'refused'),
        [
            ({'screen_size': [800, 600]}, (800, 600), False),
            ({}, (800, 600), False),
            ({'screen_size': [800, 600]}, (800, 480), True),
        ],
        ids=['same size', 'no recorded size', 'another size'],
    )
    def test_only_another_size_than_recorded_is_refused(self, header, display_size, refused):
        refusal = display_size_refusal(header=header, display_size=display_size)

        assert (refusal is not None) is refused


def pygame_init_noting_drivers(mocker) -> list[tuple[str | None, str | None]]:
    """Replace pygame.init with a stub that notes the SDL driver variables when called.

    pygame is already started on the test worker (tests/harness.py), so the stub starts nothing:
    the variables it notes are never read by SDL.

    Returns:
        The (SDL_VIDEODRIVER, SDL_AUDIODRIVER) pairs seen, one per call, filled in as it is called.

    """
    drivers_at_init: list[tuple[str | None, str | None]] = []

    def init_noting_drivers() -> tuple[int, int]:
        drivers_at_init.append((
            os.environ.get('SDL_VIDEODRIVER'),
            os.environ.get('SDL_AUDIODRIVER'),
        ))
        return (0, 0)

    mocker.patch.object(pygame, 'init', side_effect=init_noting_drivers)
    return drivers_at_init


class QuittingSupervisor:
    """Quits the game at frame ``quit_frame``'s supervisor slot, noting the video driver.

    A glitchygames.supervision.Supervisor.
    """

    def __init__(self, *, quit_frame: int) -> None:
        """Quit at the slot of frame ``quit_frame``."""
        self.quit_frame = quit_frame
        self.frames_seen: list[int] = []
        self.video_drivers: set[str] = set()

    def on_frame(self, *, frame_number: int, scene: object) -> None:
        """Note the frame and the video driver; post QUIT at ``quit_frame``."""
        del scene
        self.frames_seen.append(frame_number)
        self.video_drivers.add(pygame.display.get_driver())
        if frame_number == self.quit_frame:
            GameEngine.quit_game()


class TestHeadless:
    """--headless: dummy SDL drivers for any run; replays then run unpaced and print a report."""

    @pytest.mark.draws_frames
    def test_matching_replay_exits_zero_and_reports(self, mocker, tmp_path, capsys):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        recorded_frame_count = len(read_trace_result(path=recording_path).trace['frames'])
        with pytest.raises(SystemExit) as exit_info:
            replay_session_with_arguments(
                recording_path=recording_path, mocker=mocker, arguments=('--headless',)
            )
        assert exit_info.value.code == ExitCode.SUCCESS
        assert capsys.readouterr().out == (
            f'Replay matched {recorded_frame_count} frames (end of recording)\n'
        )

    @pytest.mark.draws_frames
    def test_divergence_exits_one_with_the_sprite_history(self, mocker, tmp_path, capsys):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        tamper_first_sprite_rect(recording_path=recording_path, frame_number=3)
        with pytest.raises(SystemExit) as exit_info:
            replay_session_with_arguments(
                recording_path=recording_path, mocker=mocker, arguments=('--headless',)
            )
        output_lines = capsys.readouterr().out.splitlines()
        assert exit_info.value.code == ExitCode.REPLAY_DIVERGED
        assert output_lines[0].startswith('Replay diverged at frame 3: sprite ')
        sprite_id = output_lines[0].split()[6]
        assert output_lines[1] == (
            f'{sprite_id}, last {REPORT_HISTORY_FRAMES} frames (expected | got):'
        )
        # Frames 0 to 3 (fewer than REPORT_HISTORY_FRAMES were replayed); the last one differs
        assert [line.split(':')[0] for line in output_lines[2:]] == ['  0', '  1', '  2', '  3']
        expected_part, got_part = output_lines[-1].split(': ', 1)[1].split(' | ')
        assert expected_part != got_part
        for line in output_lines[2:-1]:
            expected_part, got_part = line.split(': ', 1)[1].split(' | ')
            assert expected_part == got_part

    @pytest.mark.expected_log('WARNING', 'game.replay', 'is cut off after')
    @pytest.mark.draws_frames
    def test_truncated_recording_exits_as_unusable_input(self, mocker, tmp_path, capsys):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        cut_off_after_frame(recording_path=recording_path, frame_number=2)
        with pytest.raises(SystemExit) as exit_info:
            replay_session_with_arguments(
                recording_path=recording_path, mocker=mocker, arguments=('--headless',)
            )
        assert exit_info.value.code == ExitCode.UNUSABLE_INPUT
        assert capsys.readouterr().out == (
            'Replay ended early at frame 3: the recording is truncated\n'
        )

    @pytest.mark.draws_frames
    def test_headless_never_sleeps(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        engine_sources = ReplaySources.from_path(
            path=recording_path, options=ReplayOptions(headless=True)
        )
        assert engine_sources.paced_frame_seconds() == 0.0
        # A watched replay paces itself by holding the loop (TestWatched)
        assert ReplaySources.from_path(path=recording_path).paced_frame_seconds() == 0.0
        assert LiveSources(random_seed=RANDOM_SEED).paced_frame_seconds() is None

    @pytest.mark.draws_frames
    def test_a_headless_replay_runs_every_frame_unpaced(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        pacing_spy = mocker.spy(SceneManager, '_handle_frame_pacing')
        engine = replay_session(recording_path=recording_path, mocker=mocker)
        assert engine.replay_sources is not None
        assert engine.replay_sources.options.headless
        paced_seconds = {call.kwargs['paced_seconds'] for call in pacing_spy.call_args_list}
        assert paced_seconds == {0.0}
        assert len(pacing_spy.call_args_list) == engine.replay_sources.result.frames_replayed

    @pytest.mark.draws_frames
    def test_a_live_headless_run_starts_runs_paced_and_quits(self, mocker, tmp_path, capsys):
        """--headless without a replay: dummy drivers, normal pacing, and the game's own end."""
        pacing_spy = mocker.spy(SceneManager, '_handle_frame_pacing')
        deadline_spy = mocker.spy(FastTimer, 'compute_deadline')
        sleep_spy = mocker.spy(FastTimer, 'sleep_until_next')
        supervisor = QuittingSupervisor(quit_frame=3)
        with engine_run_environment(mocker):
            engine = build_engine(
                scene_class=DepartureRecordedScene,
                # The last --target-fps wins over RUN_ENGINE_ARGUMENTS' uncapped 0
                arguments=(
                    *RUN_ENGINE_ARGUMENTS,
                    '--target-fps',
                    str(LIVE_HEADLESS_TARGET_FPS),
                    '--headless',
                ),
            )
            assert (os.environ['SDL_VIDEODRIVER'], os.environ['SDL_AUDIODRIVER']) == (
                'dummy',
                'dummy',
            )
            engine.scene_manager.add_supervisor(supervisor=supervisor)
            # A live run ends however the game ends: here start() returns
            engine.start()
        assert engine.replay_sources is None
        assert supervisor.frames_seen[:4] == [0, 1, 2, 3]
        assert supervisor.video_drivers == {'dummy'}
        paced_seconds = {call.kwargs['paced_seconds'] for call in pacing_spy.call_args_list}
        assert paced_seconds == {None}
        # Every frame waited for its deadline on the timer backend, one target period apart
        assert len(deadline_spy.call_args_list) == len(pacing_spy.call_args_list)
        assert {call.args[2] for call in deadline_spy.call_args_list} == {
            round(1_000_000_000 / LIVE_HEADLESS_TARGET_FPS)
        }
        assert len(sleep_spy.call_args_list) == len(pacing_spy.call_args_list)
        assert not capsys.readouterr().out

    def test_the_scene_manager_draws_on_the_display_the_engine_opens(self, mocker):
        """A scene manager made before the engine never keeps a display the engine replaced.

        With pygame started first on a real video driver, --headless closes that display and
        the engine opens a new one on the dummy driver; a scene manager installed before then
        held the closed display's surface, and the first scene's background blit failed with
        "Surface is not initialized". Closing the display here does what that restart does,
        on any driver.
        """
        close_display = pygame.display.quit
        with engine_run_environment(mocker):
            close_display()
            engine = build_engine(
                scene_class=DepartureRecordedScene, arguments=RUN_ENGINE_ARGUMENTS
            )

            assert engine.scene_manager.screen is pygame.display.get_surface()

    def test_headless_sets_the_dummy_drivers_before_pygame_starts(self, mocker, monkeypatch):
        monkeypatch.setenv('SDL_VIDEODRIVER', UNUSED_VIDEO_DRIVER)
        monkeypatch.setenv('SDL_AUDIODRIVER', UNUSED_AUDIO_DRIVER)
        drivers_at_init = pygame_init_noting_drivers(mocker)
        with constructed_engine('--headless'):
            pass
        assert drivers_at_init == [('dummy', 'dummy')]

    def test_without_headless_the_drivers_are_left_alone(self, mocker, monkeypatch):
        monkeypatch.setenv('SDL_VIDEODRIVER', UNUSED_VIDEO_DRIVER)
        monkeypatch.setenv('SDL_AUDIODRIVER', UNUSED_AUDIO_DRIVER)
        drivers_at_init = pygame_init_noting_drivers(mocker)
        with constructed_engine():
            pass
        assert drivers_at_init == [(UNUSED_VIDEO_DRIVER, UNUSED_AUDIO_DRIVER)]

    def test_headless_restarts_a_display_and_mixer_pygame_already_started(
        self, mocker, monkeypatch, caplog
    ):
        """Pygame started before the engine on real drivers: both restart on the dummy ones."""
        monkeypatch.setenv('SDL_VIDEODRIVER', UNUSED_VIDEO_DRIVER)
        monkeypatch.setenv('SDL_AUDIODRIVER', UNUSED_AUDIO_DRIVER)
        pygame_init_noting_drivers(mocker)
        mocker.patch.object(pygame.display, 'get_init', return_value=True)
        mocker.patch.object(pygame.display, 'get_driver', return_value='cocoa')
        display_quit = mocker.patch.object(pygame.display, 'quit')
        mocker.patch.object(pygame.mixer, 'get_init', return_value=(22050, 8, 1))
        mocker.patch.object(pygame.mixer, 'get_num_channels', return_value=16)
        mocker.patch.object(pygame.mixer, 'get_driver', return_value='coreaudio')
        mixer_calls = mocker.Mock()
        mocker.patch.object(pygame.mixer, 'quit', new=mixer_calls.quit)
        mocker.patch.object(pygame.mixer, 'init', new=mixer_calls.init)
        mocker.patch.object(pygame.mixer, 'set_num_channels', new=mixer_calls.set_num_channels)
        with constructed_engine('--headless'):
            pass
        display_quit.assert_called_once_with()
        # The mixer comes back on the dummy driver with the game's format and channel count
        assert mixer_calls.mock_calls == [
            mocker.call.quit(),
            mocker.call.init(frequency=22050, size=8, channels=1),
            mocker.call.set_num_channels(16),
        ]
        restarts = [
            record.getMessage()
            for record in caplog.records
            if record.getMessage().startswith('--headless: pygame was started before the engine')
        ]
        assert len(restarts) == 1
        assert "video driver 'cocoa'" in restarts[0]
        assert "audio driver 'coreaudio'" in restarts[0]
        assert '22050 Hz, size 8, 1 output channels, 16 mixing channels' in restarts[0]

    @pytest.mark.expected_log(
        'ERROR', 'game.engine', "Runtime error during game execution @ scene 'Departure"
    )
    @pytest.mark.expected_log(
        'ERROR',
        'game.engine',
        'To report this, run the game again with --log-level info and include t',
    )
    @pytest.mark.draws_frames
    def test_a_crashed_headless_replay_reports_where_it_stopped(self, mocker, tmp_path, capsys):
        """A crash ends the replay early: the report says so, not that the replay diverged."""

        def fail() -> None:
            message = 'game code failed mid-replay'
            raise RuntimeError(message)

        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        with pytest.raises(SystemExit) as exit_info:
            replay_session_with_arguments(
                recording_path=recording_path,
                mocker=mocker,
                arguments=('--headless',),
                action=fail,
                action_frame=ACTION_FRAME,
            )
        assert exit_info.value.code == ExitCode.INTERNAL_ERROR
        assert capsys.readouterr().out == (
            f'Replay stopped at frame {ACTION_FRAME}: the run ended with '
            f'{ExitCode.INTERNAL_ERROR.describe()}\n'
        )

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('exit_status', [0, None])
    def test_a_games_own_successful_exit_before_the_result_is_a_divergence(
        self, mocker, tmp_path, capsys, exit_status
    ):
        """The game's sys.exit(0) cut the replay short: never SUCCESS, which means it matched."""

        def exit_successfully() -> None:
            raise SystemExit(exit_status)

        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        with pytest.raises(SystemExit) as exit_info:
            replay_session_with_arguments(
                recording_path=recording_path,
                mocker=mocker,
                arguments=('--headless',),
                action=exit_successfully,
                action_frame=ACTION_FRAME,
            )
        assert exit_info.value.code == ExitCode.REPLAY_DIVERGED
        assert capsys.readouterr().out.startswith(
            f'Replay stopped at frame {ACTION_FRAME}: the run ended with '
        )

    @pytest.mark.draws_frames
    def test_a_games_own_failing_exit_before_the_result_keeps_its_status(self, mocker, tmp_path):
        """A game's own failure status is kept: it already says the run did not succeed."""

        def exit_with_failure() -> None:
            raise SystemExit(ExitCode.CANNOT_WRITE_OUTPUT)

        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        with pytest.raises(SystemExit) as exit_info:
            replay_session_with_arguments(
                recording_path=recording_path,
                mocker=mocker,
                arguments=('--headless',),
                action=exit_with_failure,
                action_frame=ACTION_FRAME,
            )
        assert exit_info.value.code == ExitCode.CANNOT_WRITE_OUTPUT

    @pytest.mark.expected_log('ERROR', 'game.engine', 'Replay diverged at frame')
    @pytest.mark.draws_frames
    def test_start_async_drives_a_watched_replay_with_its_viewer(self, mocker, tmp_path):
        """In a browser a watched replay's outer ticks are the page's (run_watched_replay_async)."""
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        driven: list[dict[str, Any]] = []

        async def record_the_driver(**arguments: Any) -> None:
            await asyncio.sleep(0)
            driven.append(arguments)

        async def wait_for_tick() -> float:
            await asyncio.sleep(0)
            message = 'the stand-in driver never waits'
            raise AssertionError(message)

        mocker.patch.object(game_engine_module, 'run_watched_replay_async', new=record_the_driver)
        with constructed_engine('--replay-trace', str(recording_path)) as engine:
            mocker.patch.object(engine, '_build_game')
            # Ending without replaying a frame, the replay exits with its own code
            with pytest.raises(SystemExit):
                asyncio.run(engine.start_async(wait_for_tick=wait_for_tick))
            assert engine.replay_sources is not None
            assert driven == [
                {
                    'scene_manager': engine.scene_manager,
                    'viewer': engine.replay_sources.viewer,
                    'wait_for_tick': wait_for_tick,
                }
            ]

    @pytest.mark.draws_frames
    def test_start_async_refuses_a_headless_replay(self, mocker, tmp_path):
        """A headless replay never holds between frames, so it would never give control back."""
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)

        async def wait_for_tick() -> float:
            await asyncio.sleep(0)
            message = 'never reached'
            raise AssertionError(message)

        with constructed_engine('--replay-trace', str(recording_path), '--headless') as engine:
            with pytest.raises(RuntimeError, match='a headless replay never gives control back'):
                asyncio.run(engine.start_async(wait_for_tick=wait_for_tick))
            assert engine.replay_sources is not None
            engine.replay_sources.lifecycle.uninstalled()

    @pytest.mark.draws_frames
    def test_a_recording_that_fails_to_close_still_settles_the_replay(
        self, mocker, tmp_path, capsys
    ):
        """_shutdown reports the replay (and restores blocked input) even if closing fails."""
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        mocker.patch.object(pygame, 'quit')
        mocker.patch.object(pygame.display, 'quit')
        mocker.patch.dict(os.environ)
        with constructed_engine('--replay-trace', str(recording_path), '--headless') as engine:
            sources = engine.replay_sources
            assert sources is not None
            finish_run = mocker.spy(sources, 'finish_run')
            mocker.patch.object(
                engine, 'stop_trace_recording', side_effect=OSError('the disk is full')
            )
            with pytest.raises(OSError, match='the disk is full'):
                engine._shutdown(run_ended_by=ExitCode.INTERNAL_ERROR.describe())
            sources.lifecycle.uninstalled()
        finish_run.assert_called_once_with()
        assert capsys.readouterr().out.startswith('Replay stopped at frame 0')

    def test_the_diagnostic_options_share_one_group(self):
        """--headless and the other ways of watching or diagnosing a run; game settings stay put."""
        parser = argparse.ArgumentParser()
        GameEngine.args(parser)
        groups_by_option = {
            action.dest: group.title
            for group in parser._action_groups
            for action in group._group_actions
        }
        diagnostic_options = {
            'headless',
            'debug_overlay',
            'record_trace',
            'replay_trace',
            'replay_fps',
            'audit',
            'replay_digest',
            'log_timer_jitter',
            'fps_histogram',
            'perf_trim_percent',
            # Listed by record-trace in the tools' table (glitchygames/replay/tools/registry.py),
            # whose flags are all in this group
            'random_seed',
        }
        assert {option: groups_by_option[option] for option in diagnostic_options} == dict.fromkeys(
            diagnostic_options, 'Diagnostics Options'
        )
        for option in ('target_fps', 'timer_backend', 'live_voice_pool'):
            assert groups_by_option[option] == 'Graphics Options'

    @pytest.mark.draws_frames
    def test_a_late_end_after_the_replay_finished_reports_its_result_first(
        self, mocker, tmp_path, capsys
    ):
        """The replay reached its result, then something else ended the run: both are said."""
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        recorded_frame_count = len(read_trace_result(path=recording_path).trace['frames'])
        with constructed_engine('--replay-trace', str(recording_path), '--headless') as engine:
            sources = engine.replay_sources
            assert sources is not None
            sources.result.frames_replayed = recorded_frame_count
            sources.result.end_reason = 'end_of_recording'
            engine._report_replay_result(run_ended_by=ExitCode.TERMINATED.describe())
            sources.lifecycle.uninstalled()
        assert capsys.readouterr().out == (
            f'Replay matched {recorded_frame_count} frames (end of recording)\n'
            f'then the run ended with {ExitCode.TERMINATED.describe()}\n'
        )

    @pytest.mark.expected_log(
        'WARNING',
        'game.engine',
        '--headless: the mixer could not start on the dummy audio driver (no au',
    )
    def test_headless_runs_without_audio_when_the_dummy_mixer_cannot_start(
        self, mocker, monkeypatch, caplog
    ):
        monkeypatch.setenv('SDL_VIDEODRIVER', UNUSED_VIDEO_DRIVER)
        monkeypatch.setenv('SDL_AUDIODRIVER', UNUSED_AUDIO_DRIVER)
        pygame_init_noting_drivers(mocker)
        mocker.patch.object(pygame.mixer, 'get_init', return_value=(22050, 8, 1))
        mocker.patch.object(pygame.mixer, 'get_num_channels', return_value=16)
        mocker.patch.object(pygame.mixer, 'get_driver', return_value='coreaudio')
        mocker.patch.object(pygame.mixer, 'quit')
        mocker.patch.object(pygame.mixer, 'init', side_effect=pygame.error('no audio device'))
        set_num_channels = mocker.patch.object(pygame.mixer, 'set_num_channels')
        with constructed_engine('--headless'):
            pass
        set_num_channels.assert_not_called()
        assert (
            '--headless: the mixer could not start on the dummy audio driver (no audio device); '
            'running without audio'
        ) in caplog.text

    def test_headless_leaves_a_display_and_mixer_already_on_dummy_drivers(self, mocker, caplog):
        # --headless sets the SDL driver variables; the test's own values come back afterwards
        caplog.set_level('WARNING', logger='game.engine')
        mocker.patch.dict(os.environ)
        mocker.patch.object(pygame.display, 'get_init', return_value=True)
        mocker.patch.object(pygame.display, 'get_driver', return_value='dummy')
        display_quit = mocker.patch.object(pygame.display, 'quit')
        mocker.patch.object(pygame.mixer, 'get_init', return_value=(44100, -16, 2))
        mocker.patch.object(pygame.mixer, 'get_driver', return_value='dummy')
        mixer_quit = mocker.patch.object(pygame.mixer, 'quit')
        with constructed_engine('--headless'):
            pass
        display_quit.assert_not_called()
        mixer_quit.assert_not_called()
        assert '--headless: pygame was started before the engine' not in caplog.text


class TestHeadlessDriverRestore:
    """--headless sets the SDL driver variables to 'dummy'; they come back when the run ends."""

    @pytest.mark.draws_frames
    def test_a_headless_run_puts_the_driver_variables_back_when_it_ends(self, mocker, monkeypatch):
        """A process that goes on after a headless run starts pygame on its own drivers again.

        The run sets both variables to 'dummy'; when it ends they are what they were before: a
        set one gets its value back and an unset one is removed (the names are not drivers
        pygame starts: the run started it on 'dummy').
        """
        with engine_run_environment(mocker):
            monkeypatch.setenv('SDL_VIDEODRIVER', UNUSED_VIDEO_DRIVER)
            monkeypatch.delenv('SDL_AUDIODRIVER')
            engine = build_engine(
                scene_class=DepartureRecordedScene, arguments=(*RUN_ENGINE_ARGUMENTS, '--headless')
            )
            assert (os.environ['SDL_VIDEODRIVER'], os.environ['SDL_AUDIODRIVER']) == (
                'dummy',
                'dummy',
            )
            engine.scene_manager.add_supervisor(supervisor=QuittingSupervisor(quit_frame=1))
            engine.start()

            assert os.environ['SDL_VIDEODRIVER'] == UNUSED_VIDEO_DRIVER
            assert environment_holds(name='SDL_AUDIODRIVER', value=None)

    @pytest.mark.expected_log('ERROR', 'game.engine', 'The teardown failed')
    @pytest.mark.expected_log(
        'ERROR',
        'game.engine',
        'To report this, run the game again with --log-level info and include t',
    )
    def test_a_failed_teardown_still_puts_the_driver_variables_back(self, mocker, monkeypatch):
        """The variables come back even when _shutdown raises (logged; the run's exit is 70)."""
        with engine_run_environment(mocker):
            monkeypatch.setenv('SDL_VIDEODRIVER', UNUSED_VIDEO_DRIVER)
            monkeypatch.setenv('SDL_AUDIODRIVER', UNUSED_AUDIO_DRIVER)
            engine = build_engine(
                scene_class=DepartureRecordedScene, arguments=(*RUN_ENGINE_ARGUMENTS, '--headless')
            )
            mocker.patch.object(
                engine, '_shutdown', side_effect=RuntimeError('teardown failed for the test')
            )

            teardown_error = engine._tear_down_run(profiler=None, run_ended_by=None)

            assert isinstance(teardown_error, RuntimeError)
            assert (os.environ['SDL_VIDEODRIVER'], os.environ['SDL_AUDIODRIVER']) == (
                UNUSED_VIDEO_DRIVER,
                UNUSED_AUDIO_DRIVER,
            )

    @pytest.mark.draws_frames
    def test_a_run_that_is_not_headless_leaves_the_driver_variables_alone(
        self, mocker, monkeypatch
    ):
        """Only --headless changed them, so only a headless run puts anything back."""
        with engine_run_environment(mocker):
            engine = build_engine(
                scene_class=DepartureRecordedScene, arguments=RUN_ENGINE_ARGUMENTS
            )
            # Set after construction: a run that put back what it saw then would undo these
            monkeypatch.setenv('SDL_VIDEODRIVER', UNUSED_VIDEO_DRIVER)
            monkeypatch.setenv('SDL_AUDIODRIVER', UNUSED_AUDIO_DRIVER)
            engine.scene_manager.add_supervisor(supervisor=QuittingSupervisor(quit_frame=1))
            engine.start()

            assert (os.environ['SDL_VIDEODRIVER'], os.environ['SDL_AUDIODRIVER']) == (
                UNUSED_VIDEO_DRIVER,
                UNUSED_AUDIO_DRIVER,
            )

    @pytest.mark.frames_vary(
        reason=(
            "it puts the run's driver back mid-test: a real-driver run ends on the canvas, a "
            "dummy run on the engine's display"
        )
    )
    def test_the_harness_puts_a_constructed_headless_engine_back_on_the_runs_drivers(
        self, run_sdl_driver_state
    ):
        """A headless engine that never runs leaves 'dummy' behind; the harness undoes it.

        This is what moved later tests onto the dummy drivers on a real-driver run (cocoa):
        constructing the engine sets the variables and restarts the display and mixer on
        'dummy', and nothing ends the run to put them back. The autouse fixture's check
        (tests/sdl_driver_isolation.py), run here directly, puts back the run's variables,
        display (showing the canvas) and mixer. On a dummy run the run's drivers are 'dummy'
        already; tests/test_sdl_driver_defaults.py moves them off on any run.
        """
        with constructed_engine('--headless'):
            assert (os.environ['SDL_VIDEODRIVER'], os.environ['SDL_AUDIODRIVER']) == (
                'dummy',
                'dummy',
            )
            assert pygame.display.get_driver() == 'dummy'

        restore_run_sdl_drivers(
            run_environment=SDL_DRIVER_ENVIRONMENT_FOR_RUN,
            run_state=run_sdl_driver_state,
            hides_windows=TEST_WINDOWS_HIDDEN,
        )

        # The drivers only: the engine reserved its live voice channels on the mixer
        assert live_sdl_driver_state().driver_names() == run_sdl_driver_state.driver_names()
        for name, run_value in SDL_DRIVER_ENVIRONMENT_FOR_RUN.items():
            assert os.environ[name] == run_value
        display = real_display_surface()
        assert display is not None
        assert not display_looks_entirely_black(display)


def sprite_frame(*, frame_number: int, rect: list[int]) -> dict[str, Any]:
    """Return a recorded frame of a Mock scene holding one sprite, Mock#0, at ``rect``.

    Returns:
        The frame record.

    """
    frame = recorded_frame(frame_number=frame_number)
    frame['scene'] = 'Mock'
    frame['sprites'] = [{'id': 'Mock#0', 'rect': rect, 'visible': True}]
    return frame


class TestReplayReport:
    """ReplayResult.report() and exit_code(), and ReplayOptions."""

    def test_a_sprite_divergence_lists_the_last_frames_of_that_sprite(self, mocker):
        diverging_frame = REPORT_HISTORY_FRAMES + 5
        frames = [
            sprite_frame(frame_number=frame_number, rect=[frame_number, 0, 4, 4])
            for frame_number in range(diverging_frame + 1)
        ]
        sources = minimal_sources(frames=frames)
        sprite = mocker.Mock(visible=True)
        scene = mocker.Mock()
        scene.all_sprites.sprites.return_value = [sprite]
        for frame_number in range(diverging_frame + 1):
            # One pixel down in the last frame only
            sprite.rect = pygame.Rect(frame_number, int(frame_number == diverging_frame), 4, 4)
            sources.end_frame(frame_number=frame_number, dt=0.25, scene=scene, control_events=[])
        result = sources.result
        first_history_frame = diverging_frame - REPORT_HISTORY_FRAMES
        assert result.report().splitlines() == [
            (
                f'Replay diverged at frame {diverging_frame}: sprite Mock#0 rect expected '
                f'[{diverging_frame}, 0, 4, 4], got [{diverging_frame}, 1, 4, 4]'
            ),
            f'Mock#0, last {REPORT_HISTORY_FRAMES} frames (expected | got):',
            *[
                f'  {frame_number}: [{frame_number}, 0, 4, 4] visible | '
                f'[{frame_number}, 0, 4, 4] visible'
                for frame_number in range(first_history_frame, diverging_frame)
            ],
            (
                f'  {diverging_frame}: [{diverging_frame}, 0, 4, 4] visible | '
                f'[{diverging_frame}, 1, 4, 4] visible'
            ),
        ]
        assert result.exit_code(policy=ReplayExitPolicy.RESULT) == ExitCode.REPLAY_DIVERGED

    def test_hidden_and_absent_sprites_are_named_in_the_history(self, mocker):
        frames = [
            sprite_frame(frame_number=0, rect=[0, 0, 4, 4]),
            sprite_frame(frame_number=1, rect=[0, 0, 4, 4]),
        ]
        frames[0]['sprites'][0]['visible'] = False
        sources = minimal_sources(frames=frames)
        scene = mocker.Mock()
        scene.all_sprites.sprites.return_value = [
            mocker.Mock(rect=pygame.Rect(0, 0, 4, 4), visible=False)
        ]
        sources.end_frame(frame_number=0, dt=0.25, scene=scene, control_events=[])
        scene.all_sprites.sprites.return_value = []
        sources.end_frame(frame_number=1, dt=0.25, scene=scene, control_events=[])
        assert sources.result.report().splitlines()[2:] == [
            '  0: [0, 0, 4, 4] hidden | [0, 0, 4, 4] hidden',
            '  1: [0, 0, 4, 4] visible | absent',
        ]

    def test_a_divergence_that_is_not_a_sprite_has_no_history(self):
        sources = minimal_sources(
            frames=[recorded_frame(frame_number=0), recorded_frame(frame_number=1)]
        )
        sources.end_frame(frame_number=0, dt=0.25, scene=None, control_events=[])
        sources.finish_run()
        assert sources.result.report() == (
            'Replay diverged at frame 1: length recording frames expected 2, got 1'
        )
        assert sources.result.exit_code(policy=ReplayExitPolicy.RESULT) == (
            ExitCode.REPLAY_DIVERGED
        )

    @pytest.mark.parametrize(
        ('end_reason', 'report', 'exit_code'),
        [
            ('end_of_recording', 'Replay matched 7 frames (end of recording)', ExitCode.SUCCESS),
            ('quit', 'Replay matched 7 frames (quit before the end)', ExitCode.SUCCESS),
            (
                'truncated',
                'Replay ended early at frame 7: the recording is truncated',
                ExitCode.UNUSABLE_INPUT,
            ),
            (
                'running',
                'Replay still running after 7 frames',
                ExitCode.REPLAY_DIVERGED,
            ),
        ],
    )
    def test_each_ending_without_a_divergence(self, end_reason, report, exit_code):
        result = ReplayResult(frames_replayed=7, end_reason=end_reason)
        assert result.report() == report
        assert result.exit_code(policy=ReplayExitPolicy.RESULT) == exit_code
        # A rebaseline exits SUCCESS once it has written, whatever the result, unless input
        # was lost (test_a_rebaseline_that_lost_input_exits_input_lost)
        assert result.exit_code(policy=ReplayExitPolicy.SUCCESS_AFTER_WRITING) == (ExitCode.SUCCESS)

    @pytest.mark.parametrize(
        ('frames_replayed', 'undelivered_input_count'),
        [(7, 3), (5, 0)],
        ids=['undelivered_events', 'ended_early'],
    )
    def test_a_rebaseline_that_lost_input_exits_input_lost(
        self, frames_replayed, undelivered_input_count
    ):
        """The summary's lost input (rebaseline.py rule 2) is in the exit status too."""
        result = ReplayResult(
            frames_replayed=frames_replayed,
            frames_recorded=7,
            undelivered_input_count=undelivered_input_count,
            end_reason='end_of_recording',
        )
        assert result.has_lost_input
        assert result.exit_code(policy=ReplayExitPolicy.SUCCESS_AFTER_WRITING) == (
            ExitCode.REBASELINE_INPUT_LOST
        )
        # A plain replay's exit is its result's, as before
        assert result.exit_code(policy=ReplayExitPolicy.RESULT) == ExitCode.SUCCESS

    def test_undelivered_inputs_add_up_and_keep_the_first_frame(self):
        """Each frame's unpumped events add to the count; the first frame noted stays first."""
        result = ReplayResult(frames_replayed=9, frames_recorded=9)
        result.note_undelivered_inputs(frame_index=2, count=0)
        assert result.first_undelivered_input_frame is None
        result.note_undelivered_inputs(frame_index=3, count=2)
        result.note_undelivered_inputs(frame_index=6, count=1)
        assert result.undelivered_input_count == 3
        assert result.first_undelivered_input_frame == 3
        assert result.has_lost_input

    def test_a_rebaseline_whose_frames_differ_still_succeeds(self):
        """Differing frames are the point of a rebaseline; only lost input is reported."""
        result = ReplayResult(
            frames_replayed=7,
            frames_recorded=7,
            differing_frame_count=4,
            end_reason='end_of_recording',
        )
        assert not result.has_lost_input
        assert result.exit_code(policy=ReplayExitPolicy.SUCCESS_AFTER_WRITING) == ExitCode.SUCCESS

    def test_the_options_are_read_only_typed_and_closed(self):
        options = ReplayOptions(headless=True, digest_path='digests.jsonl')
        assert options.digest_path == Path('digests.jsonl')
        assert options.exit_policy is ReplayExitPolicy.RESULT
        assert ReplayOptions.model_config.get('frozen') is True
        # Built from parsed command-line values (untyped), so a bad or unknown option is real input,
        # reached here only by writing it (ty suppressions, the owner's yes, 2026-11-29)
        with pytest.raises(ValidationError):
            ReplayOptions(fps_source='sometimes')  # ty: ignore[invalid-argument-type]
        with pytest.raises(ValidationError):
            ReplayOptions(no_such_option=3)  # pyright: ignore[reportCallIssue]  # ty: ignore[unknown-argument]

    @pytest.mark.draws_frames
    def test_the_sources_keep_the_options_they_were_given(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        options = ReplayOptions(exit_policy=ReplayExitPolicy.SUCCESS_AFTER_WRITING)
        sources = ReplaySources.from_path(path=recording_path, options=options)
        assert sources.options is options
        assert sources.recording.frame_count == len(
            read_trace_result(path=recording_path).trace['frames']
        )
        assert ReplaySources.from_path(path=recording_path).options == ReplayOptions()

    @pytest.mark.draws_frames
    def test_the_sources_hold_an_unchanged_sprite_record_once(self, mocker, tmp_path):
        """A recording read for a replay shares its unchanged sprite records between frames.

        Held as independent copies, a whole recording was most of a replay child's memory
        (Mr. Muncher's golden: about 135 MiB). The frames are the same values either way.
        """
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        frames = ReplaySources.from_path(path=recording_path).recording.frames
        assert list(frames) == read_trace_result(path=recording_path).trace['frames']
        # A sprite that did not change from one frame of a scene to the next is one record (the
        # arrival scene's marker stands still for a while)
        unchanged_pairs = [
            (sprite, following_sprite)
            for frame, following_frame in itertools.pairwise(frames)
            if frame['scene'] == following_frame['scene']
            for sprite, following_sprite in zip(
                frame['sprites'], following_frame['sprites'], strict=False
            )
            if sprite == following_sprite
        ]
        assert unchanged_pairs
        assert all(sprite is following_sprite for sprite, following_sprite in unchanged_pairs)


class TestRealInput:
    """Real input during a replay: dropped, except the window's close button."""

    @pytest.mark.draws_frames
    def test_real_input_during_replay_never_reaches_the_game(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        pump_spy = mocker.spy(GoldenTraceEngine, '_pump_events')
        real_events = [
            _key(pygame.KEYDOWN, pygame.K_b, unicode='b'),
            # Marked: on a real windowing driver (x11) the recording holds the window's own
            # pointer motion and focus changes too, which the replay serves; only the injected
            # ones must not arrive
            pygame.event.Event(
                pygame.MOUSEMOTION,
                pos=(5, 5),
                rel=(1, 1),
                buttons=(0, 0, 0),
                injected_during_replay=True,
            ),
            pygame.event.Event(pygame.WINDOWFOCUSLOST, window=None, injected_during_replay=True),
        ]
        engine = replay_session(
            recording_path=recording_path,
            mocker=mocker,
            events_by_frame={frame_number: list(real_events) for frame_number in range(6)},
        )
        assert engine.replay_sources is not None
        assert engine.replay_sources.result.divergence is None
        delivered = [event for batch in pump_spy.spy_return_list for event in batch]
        # The recorded key press reached the game; none of the real events did
        assert any(event.type == pygame.KEYDOWN and event.key == pygame.K_a for event in delivered)
        assert not any(
            event.type == pygame.KEYDOWN and event.key == pygame.K_b for event in delivered
        )
        assert not any(getattr(event, 'injected_during_replay', False) for event in delivered)

    @pytest.mark.draws_frames
    def test_closing_the_window_ends_the_replay(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        engine = replay_session(
            recording_path=recording_path,
            mocker=mocker,
            events_by_frame={1: [pygame.event.Event(pygame.QUIT)]},
        )
        assert engine.replay_sources is not None
        result = engine.replay_sources.result
        assert result.end_reason == 'quit'
        assert result.divergence is None
        assert result.frames_replayed == 2


class TestRealInputBlocking:
    """Real input is blocked at SDL while a replay drains the queue; the prior state comes back."""

    def test_the_blocked_types_are_real_input_device_and_window_events(self):
        blocked_types = set(REAL_INPUT_EVENT_TYPES)
        assert {
            pygame.KEYDOWN,
            pygame.TEXTINPUT,
            pygame.TEXTEDITING,
            pygame.MOUSEMOTION,
            pygame.MOUSEWHEEL,
            pygame.FINGERDOWN,
            pygame.MULTIGESTURE,
            pygame.JOYAXISMOTION,
            pygame.JOYDEVICEADDED,
            pygame.CONTROLLERDEVICEREMAPPED,
            pygame.CONTROLLERSENSORUPDATE,
            JOYBATTERYUPDATED,
            pygame.AUDIODEVICEADDED,
            pygame.DROPFILE,
            pygame.WINDOWFOCUSLOST,
            pygame.WINDOWRESIZED,
        } <= blocked_types
        assert pygame.QUIT not in blocked_types
        assert pygame.WINDOWCLOSE not in blocked_types
        # Every SDL type the engine names itself is blocked too (pygame-ce gives it no name)
        assert set(SDL_ONLY_EVENT_TYPE_NAMES) <= blocked_types
        assert all(event_type < pygame.USEREVENT for event_type in blocked_types)
        assert len(blocked_types) == len(REAL_INPUT_EVENT_TYPES)

    def test_the_engines_sdl_only_device_events_are_held_for_the_live_game_during_a_scope(self):
        assert set(SDL_ONLY_EVENT_TYPE_NAMES) <= PLAYBACK_HELD_EVENT_TYPES

    @pytest.mark.draws_frames
    def test_real_input_is_blocked_during_the_replay(self, mocker, tmp_path):
        custom_event_type = pygame.event.custom_type()
        observed: dict[str, Any] = {}

        def observe_blocking() -> None:
            observed['blocked'] = {
                event_type: pygame.event.get_blocked(event_type)
                for event_type in (
                    pygame.KEYDOWN,
                    pygame.MOUSEMOTION,
                    pygame.JOYAXISMOTION,
                    pygame.QUIT,
                    pygame.WINDOWCLOSE,
                    FPSEVENT,
                    custom_event_type,
                )
            }
            observed['posted'] = [
                pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_q)),
                # Marked: a recording made on a real windowing driver (x11) holds the window's
                # own pointer motion, which the replay serves
                pygame.event.post(
                    pygame.event.Event(
                        pygame.MOUSEMOTION,
                        pos=(1, 1),
                        rel=(1, 1),
                        buttons=(0, 0, 0),
                        injected_during_replay=True,
                    )
                ),
                pygame.event.post(
                    pygame.event.Event(pygame.JOYAXISMOTION, instance_id=0, axis=0, value=0.5)
                ),
            ]

        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        pump_spy = mocker.spy(GoldenTraceEngine, '_pump_events')
        engine = replay_session(
            recording_path=recording_path,
            mocker=mocker,
            action=observe_blocking,
            action_frame=ACTION_FRAME,
        )
        assert engine.replay_sources is not None
        assert engine.replay_sources.result.divergence is None
        assert observed['blocked'] == {
            pygame.KEYDOWN: True,
            pygame.MOUSEMOTION: True,
            pygame.JOYAXISMOTION: True,
            pygame.QUIT: False,
            pygame.WINDOWCLOSE: False,
            FPSEVENT: False,
            custom_event_type: False,
        }
        # SDL refused the posts: nothing of those types entered the queue
        assert observed['posted'] == [False, False, False]
        delivered = delivered_events(pump_spy=pump_spy)
        assert not any(
            event.type == pygame.KEYDOWN and event.key == pygame.K_q for event in delivered
        )
        assert not any(event.type == pygame.JOYAXISMOTION for event in delivered)
        assert not any(getattr(event, 'injected_during_replay', False) for event in delivered)

    @pytest.mark.draws_frames
    def test_the_blocked_state_comes_back_after_the_replay(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        states_before = blocked_states()
        engine = replay_session(recording_path=recording_path, mocker=mocker)
        assert engine.replay_sources is not None
        assert engine.replay_sources.result.end_reason == 'end_of_recording'
        assert blocked_states() == states_before

    @pytest.mark.expected_log(
        'ERROR', 'game.engine', "Runtime error during game execution @ scene 'Departure"
    )
    @pytest.mark.expected_log(
        'ERROR',
        'game.engine',
        'To report this, run the game again with --log-level info and include t',
    )
    @pytest.mark.draws_frames
    def test_the_blocked_state_comes_back_after_an_error_mid_replay(self, mocker, tmp_path):
        observed: dict[str, bool] = {}

        def fail() -> None:
            observed['keys_blocked'] = pygame.event.get_blocked(pygame.KEYDOWN)
            message = 'game code failed mid-replay'
            raise RuntimeError(message)

        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        states_before = blocked_states()
        # The crash ends start() with SystemExit, so the engine is taken from its teardown call
        shutdown_spy = mocker.spy(GoldenTraceEngine, '_shutdown')
        with pytest.raises(SystemExit) as exit_info:
            replay_session(
                recording_path=recording_path,
                mocker=mocker,
                action=fail,
                action_frame=ACTION_FRAME,
            )
        assert exit_info.value.code == ExitCode.INTERNAL_ERROR
        engine = shutdown_spy.call_args.args[0]
        assert observed == {'keys_blocked': True}
        assert engine.replay_sources is not None
        assert engine.replay_sources.result.divergence is not None
        assert blocked_states() == states_before

    @pytest.mark.draws_frames
    def test_an_event_manager_made_mid_replay_does_not_unblock_input(self, mocker, tmp_path):
        """Event managers call set_allowed when made (a scene's widgets make them mid-run)."""
        from glitchygames.events.joystick import JoystickEventManager

        class MidRunJoystickEventManager(JoystickEventManager):
            """A manager class with no instance yet, so constructing it runs its __init__.

            Constructing JoystickEventManager itself would return the engine's shared
            instance without initializing it again (BUGS.md #198).
            """

        observed: dict[str, Any] = {'after_pumps': []}
        original_pump_events = ReplaySources.pump_events

        def observing_pump_events(
            sources: ReplaySources, *, real_events: list[pygame.event.Event] | None = None
        ) -> list[pygame.event.Event]:
            batch = original_pump_events(sources, real_events=real_events)
            observed['after_pumps'].append(pygame.event.get_blocked(pygame.JOYAXISMOTION))
            return batch

        def make_event_manager() -> None:
            MidRunJoystickEventManager(game=SceneManager().active_scene)
            observed['right_after_manager'] = pygame.event.get_blocked(pygame.JOYAXISMOTION)
            observed['pumps_before_manager'] = len(observed['after_pumps'])

        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        states_before = blocked_states()
        mocker.patch.object(ReplaySources, 'pump_events', new=observing_pump_events)
        engine = replay_session(
            recording_path=recording_path,
            mocker=mocker,
            action=make_event_manager,
            action_frame=ACTION_FRAME,
        )
        assert engine.replay_sources is not None
        assert engine.replay_sources.result.divergence is None
        # The manager allowed joystick events again; the next pump blocked them again
        assert observed['right_after_manager'] is False
        pumps_after_manager = observed['after_pumps'][observed['pumps_before_manager'] :]
        assert pumps_after_manager
        assert all(pumps_after_manager)
        assert blocked_states() == states_before

    def test_a_type_blocked_before_the_replay_stays_blocked(self):
        pygame.event.set_blocked(pygame.MOUSEWHEEL)
        try:
            states_before = blocked_states()
            assert states_before[pygame.MOUSEWHEEL]
            assert not states_before[pygame.KEYDOWN]
            sources = minimal_sources(frames=[recorded_frame(frame_number=0)])
            install_sources(sources=sources)
            sources.pump_events()
            assert all(blocked_states().values())
            sources.finish_run()
            assert blocked_states() == states_before
        finally:
            pygame.event.set_allowed(pygame.MOUSEWHEEL)

    def test_native_window_messages_stay_blocked_after_the_replay(self):
        """The engine keeps SYSWMEVENT blocked; the replay's block and restore keep it so."""
        allow_every_event_type(native_window_messages=False)
        sources = minimal_sources(frames=[recorded_frame(frame_number=0)])
        install_sources(sources=sources)
        sources.pump_events()
        assert pygame.event.get_blocked(pygame.SYSWMEVENT)
        sources.finish_run()

        assert pygame.event.get_blocked(pygame.SYSWMEVENT)
        assert not pygame.event.get_blocked(pygame.KEYDOWN)

    def test_uninstalling_the_replay_restores_the_blocked_state(self):
        states_before = blocked_states()
        sources = minimal_sources(frames=[recorded_frame(frame_number=0)])
        install_sources(sources=sources)
        sources.pump_events()
        assert pygame.event.get_blocked(pygame.KEYDOWN)
        reset_sources()
        assert blocked_states() == states_before

    def test_a_pump_given_the_real_batch_does_not_block(self):
        """A playback scope's pump filters the base pump's batch; it does not own SDL's queue."""
        sources = minimal_sources(frames=[recorded_frame(frame_number=0)])
        install_sources(sources=sources)
        sources.pump_events(real_events=[])
        assert not pygame.event.get_blocked(pygame.KEYDOWN)

    def test_the_block_restores_exactly_the_recorded_prior_state(self):
        block = EventTypeBlock(event_types=(pygame.KEYDOWN, pygame.KEYUP))
        pygame.event.set_blocked(pygame.KEYUP)
        try:
            block.block()
            assert block.is_active
            assert pygame.event.get_blocked(pygame.KEYDOWN)
            assert pygame.event.get_blocked(pygame.KEYUP)
            block.restore()
            assert not block.is_active
            assert not pygame.event.get_blocked(pygame.KEYDOWN)
            assert pygame.event.get_blocked(pygame.KEYUP)
            # A second restore changes nothing
            pygame.event.set_blocked(pygame.KEYDOWN)
            block.restore()
            assert pygame.event.get_blocked(pygame.KEYDOWN)
        finally:
            pygame.event.set_allowed([pygame.KEYDOWN, pygame.KEYUP])

    def test_reasserting_blocks_again_and_keeps_the_first_snapshot(self):
        block = EventTypeBlock(event_types=(pygame.KEYDOWN, pygame.KEYUP))
        pygame.event.set_blocked(pygame.KEYUP)
        try:
            block.block()
            # Something allows both in between (an event manager made mid-replay)
            pygame.event.set_allowed([pygame.KEYDOWN, pygame.KEYUP])
            block.reassert()
            assert pygame.event.get_blocked(pygame.KEYDOWN)
            assert pygame.event.get_blocked(pygame.KEYUP)
            block.restore()
            # The state at block() time: KEYUP was blocked then, KEYDOWN was not
            assert not pygame.event.get_blocked(pygame.KEYDOWN)
            assert pygame.event.get_blocked(pygame.KEYUP)
            # Not active: reassert changes nothing
            block.reassert()
            assert not pygame.event.get_blocked(pygame.KEYDOWN)
        finally:
            pygame.event.set_allowed([pygame.KEYDOWN, pygame.KEYUP])

    def test_blocking_again_while_active_keeps_the_first_snapshot(self):
        """A second block() takes no new snapshot, so restore() still gives the original state."""
        block = EventTypeBlock(event_types=(pygame.KEYDOWN,))
        try:
            block.block()
            # Blocked by the first block(): a fresh snapshot now would say it was blocked
            block.block()
            block.restore()
            assert not pygame.event.get_blocked(pygame.KEYDOWN)
        finally:
            pygame.event.set_allowed([pygame.KEYDOWN])


class TestWatched:
    """A watched replay: recorded pacing, the viewer's keys, pauses and the start screen."""

    @pytest.mark.draws_frames
    def test_escape_ends_a_watched_replay_as_quit(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        manager = start_replay_in_harness(recording_path=recording_path)
        sources = harness_replay_sources(manager=manager)
        manager.dt = sources.frame_seconds(measured=0.0)
        manager.run_frame()
        sources.controls.handle_key(key=pygame.K_ESCAPE)
        manager.dt = sources.frame_seconds(measured=0.0)
        manager.run_frame()
        assert sources.stop_requested
        assert sources.result.end_reason == 'quit'
        assert sources.result.divergence is None
        GoldenTraceSceneManager.uninstall()

    @pytest.mark.parametrize(
        ('speed', 'allowed_per_tick'),
        [(1.0, {1, 2}), (8.0, {13, 14}), (0.25, {0, 1})],
        ids=['normal', 'eight_times', 'quarter_speed'],
    )
    def test_inner_frames_follow_the_accumulator(self, mocker, speed, allowed_per_tick):
        """Real time times speed, consumed by each inner frame's recorded duration (0.01 s)."""
        clock = FakeMeasuredClock(mocker=mocker)
        sources = watched_minimal_sources(recorded_dt=0.01)
        sources.controls.speed = speed
        assert sources.paced_frame_seconds() == 0.0
        assert not sources.presents_frames
        status_spy = mocker.spy(sources.controls, 'update_status')
        frames_per_tick = inner_frames_per_tick(
            sources=sources, clock=clock, status_spy=status_spy, seconds=2.0
        )
        # The first tick owes nothing yet (no time has passed) and the run stops part way
        # through the last; exact over time
        assert set(frames_per_tick[1:-1]) <= allowed_per_tick
        # Within one tick of frames: the owed remainder of the run's last tick
        assert abs(sum(frames_per_tick) - 2.0 * speed / 0.01) <= (
            speed * CONTROL_TICK_SECONDS / 0.01 + 2
        )
        assert sources.result.divergence is None

    def test_a_stall_runs_one_bounded_burst_and_drops_the_rest(self, mocker):
        clock = FakeMeasuredClock(mocker=mocker)
        sources = watched_minimal_sources(recorded_dt=0.01)
        status_spy = mocker.spy(sources.controls, 'update_status')
        inner_frames_per_tick(sources=sources, clock=clock, status_spy=status_spy, seconds=0.1)
        clock.advance(seconds=2.0)  # a two-second stall: 200 frames owed at 1x
        frames_per_tick = inner_frames_per_tick(
            sources=sources, clock=clock, status_spy=status_spy, seconds=0.5
        )
        # The owed limit (32.5 frames of 10 ms) is kept and the rest dropped. Up to 1x the
        # burst stops once the replay owes less than a frame plus a tick (rule 2 of
        # glitchygames/replay/viewer.py): 30 frames run at once, 25 ms carried
        assert frames_per_tick[0] == MAX_OWED_INNER_FRAMES - 2
        assert max(frames_per_tick[1:]) <= 2
        assert abs(sum(frames_per_tick) - (MAX_OWED_INNER_FRAMES + 0.5 / 0.01)) <= 3
        assert sources.viewer.is_behind

    @pytest.mark.parametrize(
        ('speed', 'recorded_dt', 'paused'),
        [(8.0, 0.002, False), (0.25, 0.01, False), (1.0, 0.25, True)],
        ids=['eight_times', 'quarter_speed', 'paused'],
    )
    def test_the_controls_tick_sixty_times_a_second_at_any_speed(
        self, mocker, speed, recorded_dt, paused
    ):
        clock = FakeMeasuredClock(mocker=mocker)
        sources = watched_minimal_sources(recorded_dt=recorded_dt)
        sources.controls.speed = speed
        sources.controls.paused = paused
        tick_spy = mocker.spy(sources.controls, 'update_status')
        end_seconds = clock.now + 1.0
        while clock.now < end_seconds:
            if not sources.hold_frame():
                sources.end_frame(frame_number=0, dt=recorded_dt, scene=None, control_events=[])
                # Each frame takes a tenth of a millisecond of real time
                clock.advance(seconds=0.0001)
        # 60 a second; the one-second window can catch a tick at each end
        assert 59 <= tick_spy.call_count <= 62
        assert sources.result.divergence is None

    @pytest.mark.draws_frames
    def test_paused_replay_holds_until_a_step(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        sources = ReplaySources.from_path(path=recording_path)
        # Installed (over the recording run's doors), so the reset after the test restores the
        # input hold_frame blocks
        reset_sources()
        install_sources(sources=sources)
        FakeMeasuredClock(mocker=mocker)
        sources.controls.handle_key(key=pygame.K_SPACE)
        assert sources.hold_frame()
        assert sources.hold_frame()  # paused: no inner frame, tick after tick
        sources.controls.handle_key(key=pygame.K_PERIOD)
        assert not sources.hold_frame()  # one frame runs
        assert sources.hold_frame()  # then it holds again

    @pytest.mark.draws_frames
    def test_watched_replay_pauses_at_the_divergence_with_the_overlay_on(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        tamper_first_sprite_rect(recording_path=recording_path, frame_number=3)
        manager = start_replay_in_harness(recording_path=recording_path)
        sources = harness_replay_sources(manager=manager)
        for _ in range(4):
            manager.dt = sources.frame_seconds(measured=0.0)
            manager.run_frame()
        assert sources.controls.paused
        assert not sources.stop_requested
        assert manager.debug_overlay.is_visible
        assert sources.controls.banner is not None
        assert sources.controls.banner.startswith('Diverged at frame 3')
        assert sources.result.end_reason == 'diverged'
        GoldenTraceSceneManager.uninstall()

    @pytest.mark.draws_frames
    def test_frames_stepped_past_a_divergence_run_but_are_not_compared(self, mocker, tmp_path):
        """Paused at the divergence, a step runs the next frame; the result stays the first one."""
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        tamper_first_sprite_rect(recording_path=recording_path, frame_number=3)
        manager = start_replay_in_harness(recording_path=recording_path)
        sources = harness_replay_sources(manager=manager)
        for _ in range(4):
            manager.dt = sources.frame_seconds(measured=0.0)
            manager.run_frame()
        assert sources.controls.paused
        divergence = sources.result.divergence
        frame_number_before_step = manager.frame_number
        FakeMeasuredClock(mocker=mocker)
        # The harness ran the frames without the start screen's Space: leave it now
        sources.controls.handle_key(key=pygame.K_SPACE)
        assert sources.controls.paused
        assert sources.hold_frame()  # paused: the tick closes with no inner frame
        sources.controls.handle_key(key=pygame.K_PERIOD)
        assert not sources.hold_frame()  # the step runs one inner frame
        manager.dt = sources.frame_seconds(measured=0.0)
        manager.run_frame()
        assert manager.frame_number == frame_number_before_step + 1
        assert sources.result.end_reason == 'diverged'
        assert sources.result.divergence is divergence
        assert sources.result.frames_replayed == 4
        GoldenTraceSceneManager.uninstall()

    @pytest.mark.draws_frames
    def test_watched_replay_pauses_at_the_end(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        manager = start_replay_in_harness(recording_path=recording_path)
        sources = harness_replay_sources(manager=manager)
        while not sources.controls.paused:
            manager.dt = sources.frame_seconds(measured=0.0)
            manager.run_frame()
        assert sources.controls.banner == 'End of recording'
        assert not sources.stop_requested
        assert sources.result.end_reason == 'end_of_recording'
        assert sources.result.frames_replayed == sources.recording.frame_count
        GoldenTraceSceneManager.uninstall()

    @pytest.mark.draws_frames
    def test_stepping_or_resuming_past_the_end_does_nothing(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        manager = start_replay_in_harness(recording_path=recording_path)
        sources = harness_replay_sources(manager=manager)
        while not sources.controls.paused:
            manager.dt = sources.frame_seconds(measured=0.0)
            manager.run_frame()
        sources.controls.handle_key(key=pygame.K_PERIOD)
        assert sources.hold_frame()
        sources.controls.handle_key(key=pygame.K_SPACE)
        assert sources.hold_frame()
        sources.controls.handle_key(key=pygame.K_ESCAPE)
        assert sources.hold_frame()
        assert sources.stop_requested
        # Quitting after the end keeps the end reason
        assert sources.result.end_reason == 'end_of_recording'
        GoldenTraceSceneManager.uninstall()

    @pytest.mark.draws_frames
    def test_a_headless_replay_never_holds_and_keeps_keys_blocked(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        sources = ReplaySources.from_path(
            path=recording_path, options=ReplayOptions(headless=True, wait_for_start=True)
        )
        reset_sources()
        install_sources(sources=sources)
        assert not sources.controls.awaiting_start
        assert not sources.draws_overlay
        sources.controls.handle_key(key=pygame.K_SPACE)
        assert not sources.hold_frame()
        sources.pump_events()
        assert pygame.event.get_blocked(pygame.KEYDOWN)

    @pytest.mark.draws_frames
    def test_only_a_watched_replay_waits_for_start(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        manager = start_replay_in_harness(recording_path=recording_path)
        assert harness_replay_sources(manager=manager).options.wait_for_start
        GoldenTraceSceneManager.uninstall()
        manager = start_replay_in_harness(
            recording_path=recording_path, extra_arguments=('--headless',)
        )
        assert not harness_replay_sources(manager=manager).options.wait_for_start
        GoldenTraceSceneManager.uninstall()

    @pytest.mark.draws_frames
    @LIVE_MOUSE_FOCUS_FRAMES_VARY
    def test_a_watched_replay_waits_at_the_start_screen_until_space(self, mocker, tmp_path):
        """Only frame 0 runs before Space (its picture behind the message); F3 works while held."""
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        manager = start_replay_in_harness(recording_path=recording_path)
        sources = harness_replay_sources(manager=manager)
        assert sources.controls.awaiting_start
        run_frame_spy = mocker.spy(manager, '_run_frame')
        status_spy = mocker.spy(sources.controls, 'update_status')
        seen_while_held: list[tuple[int, int, bool]] = []
        status_lines_while_held: list[str] = []

        def note_what_the_viewer_sees() -> None:
            seen_while_held.append((
                run_frame_spy.call_count,
                sources.result.frames_replayed,
                manager.debug_overlay.is_visible,
            ))
            status_lines_while_held.append(status_spy.call_args.kwargs['status_line'])

        press_keys_while_held(
            mocker=mocker,
            keys=(pygame.K_F3, pygame.K_SPACE),
            before_each_press=note_what_the_viewer_sees,
        )
        manager.start()
        # Held twice after frame 0 (F3, then Space); the recorded game quits itself at its end
        assert seen_while_held == [(1, 1, False), (1, 1, True)]
        assert status_lines_while_held[0].startswith('frame 1 / ')
        assert not sources.controls.awaiting_start
        assert sources.result.divergence is None
        assert sources.result.frames_replayed == sources.recording.frame_count
        GoldenTraceSceneManager.uninstall()

    @pytest.mark.draws_frames
    @LIVE_MOUSE_FOCUS_FRAMES_VARY
    def test_a_watched_replay_runs_on_outer_ticks_without_sleeping(self, mocker, tmp_path):
        """The browser's driver: one viewer tick per awaited tick, the viewer never sleeping.

        Space at the second tick (frame 0 ran at the first, behind the start screen) leaves the
        start screen; each tick advances the measured clock one control tick, so the recorded
        game runs to its end (it quits itself), exact.
        """
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        manager = start_replay_in_harness(recording_path=recording_path)
        sources = harness_replay_sources(manager=manager)
        assert sources.controls.awaiting_start
        sleeps: list[str] = []
        clock = FakeMeasuredClock(mocker=mocker, on_wait=lambda: sleeps.append('slept'))
        ticks: list[float] = []

        async def wait_for_tick() -> float:
            await asyncio.sleep(0)
            if len(ticks) == 1:
                pygame.event.post(_key(pygame.KEYDOWN, pygame.K_SPACE))
                pygame.event.post(_key(pygame.KEYUP, pygame.K_SPACE))
            clock.advance(seconds=CONTROL_TICK_SECONDS)
            ticks.append(clock.now)
            assert len(ticks) < sources.recording.frame_count * 4, 'the replay never ended'
            return clock.now

        asyncio.run(
            viewer_module.run_watched_replay_async(
                scene_manager=manager, viewer=sources.viewer, wait_for_tick=wait_for_tick
            )
        )

        assert sources.viewer.ticks_externally
        assert not sleeps
        assert not sources.controls.awaiting_start
        assert sources.result.divergence is None
        assert sources.result.frames_replayed == sources.recording.frame_count
        GoldenTraceSceneManager.uninstall()

    @pytest.mark.draws_frames
    def test_closing_the_window_while_held_quits(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        sources = ReplaySources.from_path(
            path=recording_path, options=ReplayOptions(wait_for_start=True)
        )
        reset_sources()
        install_sources(sources=sources)
        pygame.event.post(pygame.event.Event(pygame.QUIT))
        assert sources.hold_frame()
        assert sources.stop_requested
        assert sources.result.end_reason == 'quit'

    @pytest.mark.draws_frames
    def test_internal_events_found_while_held_reach_the_next_pump(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        sources = ReplaySources.from_path(path=recording_path)
        reset_sources()
        install_sources(sources=sources)
        custom_event_type = pygame.event.custom_type()
        post_event(pygame.event.Event(custom_event_type, value=7))
        FakeMeasuredClock(mocker=mocker)
        sources.controls.handle_key(key=pygame.K_SPACE)
        assert sources.hold_frame()
        sources.controls.handle_key(key=pygame.K_SPACE)
        # Running again: ticks pass until the accumulator owes the next frame
        while sources.hold_frame():
            pass
        batch = sources.pump_events()
        assert [event.dict for event in batch if event.type == custom_event_type] == [{'value': 7}]

    def test_a_one_frame_recording_reaches_its_end_at_the_start_screen(self):
        sources = minimal_sources(
            frames=[recorded_frame(frame_number=0)], options=ReplayOptions(wait_for_start=True)
        )
        install_sources(sources=sources)
        assert not sources.hold_frame()  # frame 0 runs before the start screen holds
        sources.end_frame(frame_number=0, dt=0.25, scene=None, control_events=[])
        assert sources.hold_frame()
        assert sources.controls.awaiting_start
        assert sources.controls.banner == 'End of recording'
        assert sources.result.end_reason == 'end_of_recording'

    @pytest.mark.draws_frames
    def test_mid_run_controls_keep_the_replay_exact(self, mocker, tmp_path):
        """Pause at a pump, step, change speed and resume: nothing changes what is replayed."""
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        manager = start_replay_in_harness(recording_path=recording_path)
        sources = harness_replay_sources(manager=manager)
        # The viewer presses Space during logic frame 2: the next frame's pump reads it
        Script.events_by_frame = {
            2: [_key(pygame.KEYDOWN, pygame.K_SPACE), _key(pygame.KEYUP, pygame.K_SPACE)]
        }
        seen_while_held: list[tuple[int, float, float, float]] = []

        def note_what_the_viewer_sees() -> None:
            scene = manager.active_scene
            assert scene is not None
            seen_while_held.append((
                sources.result.frames_replayed,
                frame_clock_seconds(),
                scene.game_time,
                sources.controls.speed,
            ))

        press_keys_while_held(
            mocker=mocker,
            keys=(
                pygame.K_SPACE,
                pygame.K_PERIOD,
                pygame.K_PERIOD,
                pygame.K_RIGHTBRACKET,
                pygame.K_LEFTBRACKET,
                pygame.K_SPACE,
            ),
            before_each_press=note_what_the_viewer_sees,
        )
        manager.start()
        frames_seen = [seen[0] for seen in seen_while_held]
        paused_at = frames_seen[1]
        assert frames_seen == [
            1,
            paused_at,
            paused_at + 1,
            paused_at + 2,
            paused_at + 2,
            paused_at + 2,
        ]
        # Held iterations of one frame leave the clocks alone
        assert len({seen[1:3] for seen in seen_while_held[3:]}) == 1
        assert [seen[3] for seen in seen_while_held[3:]] == [1.0, 2.0, 1.0]
        assert sources.result.divergence is None
        assert sources.result.frames_replayed == sources.recording.frame_count
        GoldenTraceSceneManager.uninstall()

    @pytest.mark.draws_frames
    def test_the_status_bar_is_drawn_on_the_presented_frame_only(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        manager = start_replay_in_harness(recording_path=recording_path)
        sources = harness_replay_sources(manager=manager)
        assert sources.draws_overlay
        assert manager.screen is not None
        draw_spy = mocker.spy(ReplaySources, 'draw_overlay')
        clean_frame = pygame.image.tobytes(manager.screen, 'RGB')
        # Inner frames are not presented; the viewer's outer tick presents the latest
        manager._present_frame(full_update=False)
        assert draw_spy.call_count == 0
        manager._present_held_frame()
        assert draw_spy.call_count == 1
        assert pygame.image.tobytes(manager.screen, 'RGB') == clean_frame
        assert not LiveSources(random_seed=RANDOM_SEED).draws_overlay
        GoldenTraceSceneManager.uninstall()

    @pytest.mark.draws_frames
    def test_the_clean_frame_comes_back_exactly_on_a_display_with_per_pixel_alpha(
        self, mocker, tmp_path
    ):
        """The frame under the status bar is copied back, never blended back over it.

        Real video drivers (cocoa) give the display surface per-pixel alpha, and a scene's
        pixels can hold alpha below 255 (a background Surface starts at alpha 0): blending the
        clean copy back then left the status bar in the frame screenshots and dirty-rect
        updates use. A per-pixel alpha screen with alpha-0 pixels shows it on any driver. The
        frame comes back with its colours, opaque: every presented frame is made opaque first,
        since the window shows alpha 0 as black (glitchygames/opacity.py).
        """
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        manager = start_replay_in_harness(recording_path=recording_path)
        assert manager.screen is not None
        alpha_screen = pygame.Surface(manager.screen.get_size(), pygame.SRCALPHA)
        alpha_screen.fill((10, 20, 30, 0))
        manager.screen = alpha_screen
        clean_frame_colours = pygame.image.tobytes(alpha_screen, 'RGB')

        manager._present_held_frame()

        assert pygame.image.tobytes(alpha_screen, 'RGB') == clean_frame_colours
        assert (pygame.surfarray.array_alpha(alpha_screen) == OPAQUE).all()
        GoldenTraceSceneManager.uninstall()


class TestWatchedViewerKeys:
    """A watched replay's real keys: read by the viewer, once per press, never by the game."""

    @pytest.mark.draws_frames
    def test_the_viewers_keys_reach_the_controls_never_the_game(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        manager = start_replay_in_harness(recording_path=recording_path)
        sources = harness_replay_sources(manager=manager)
        FakeMeasuredClock(mocker=mocker)
        pump_spy = mocker.spy(GoldenTraceEngine, '_pump_events')
        # The first drain (a control tick) drops presses queued before the replay
        assert not sources.hold_frame()
        pygame.event.post(_key(pygame.KEYDOWN, pygame.K_RIGHTBRACKET))
        pygame.event.post(_key(pygame.KEYUP, pygame.K_RIGHTBRACKET))
        manager.dt = sources.frame_seconds(measured=0.0)
        manager.run_frame()
        # The frame's pump read the keys; the viewer's next tick acts on them
        run_next_viewer_tick(sources=sources)
        assert sources.controls.speed == 2.0
        # The viewer's keys stay unblocked at SDL; the rest of real input is blocked
        assert not pygame.event.get_blocked(pygame.KEYDOWN)
        assert not pygame.event.get_blocked(pygame.KEYUP)
        assert pygame.event.get_blocked(pygame.MOUSEMOTION)
        for key in (pygame.K_LEFTBRACKET, pygame.K_F3, pygame.K_F4):
            assert pygame.event.post(_key(pygame.KEYDOWN, key))
            assert pygame.event.post(_key(pygame.KEYUP, key))
        manager.dt = sources.frame_seconds(measured=0.0)
        manager.run_frame()
        run_next_viewer_tick(sources=sources)
        assert sources.controls.speed == 1.0
        assert manager.debug_overlay.is_visible
        assert manager.debug_overlay.panel is DebugPanel.COLLISION
        viewer_keys = {pygame.K_RIGHTBRACKET, pygame.K_LEFTBRACKET, pygame.K_F3, pygame.K_F4}
        assert not any(
            event.type in WATCHED_REAL_KEY_EVENT_TYPES and event.key in viewer_keys
            for event in delivered_events(pump_spy=pump_spy)
        )
        assert sources.result.divergence is None
        GoldenTraceSceneManager.uninstall()

    @pytest.mark.draws_frames
    def test_a_repeating_viewer_key_acts_once_per_press(self, mocker, tmp_path):
        """Games turn key repeat on (PaddleSlap: set_repeat(1)): a held key acts once."""
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        FakeMeasuredClock(mocker=mocker)
        sources = ReplaySources.from_path(path=recording_path)
        reset_sources()
        install_sources(sources=sources)
        sources.hold_frame()  # the first tick: the first drain
        for key in (pygame.K_SPACE, pygame.K_F3):
            pygame.event.post(_key(pygame.KEYDOWN, key))
            pygame.event.post(_key(pygame.KEYDOWN, key))  # a repeat
            pygame.event.post(_key(pygame.KEYUP, key))
        run_next_viewer_tick(sources=sources)
        assert sources.controls.paused
        assert sources.controls.debug_overlay.is_visible
        # Released, so the next press acts again
        pygame.event.post(_key(pygame.KEYDOWN, pygame.K_SPACE))
        run_next_viewer_tick(sources=sources)
        assert not sources.controls.paused

    @pytest.mark.draws_frames
    def test_presses_queued_before_the_replay_are_dropped(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        sources = ReplaySources.from_path(path=recording_path)
        reset_sources()
        install_sources(sources=sources)
        pygame.event.post(_key(pygame.KEYDOWN, pygame.K_SPACE))
        sources.hold_frame()
        assert not sources.controls.paused

    @pytest.mark.draws_frames
    def test_a_key_held_when_the_replay_starts_acts_only_after_its_release(self, mocker, tmp_path):
        """Its queued press is dropped and its OS repeats are not new presses."""
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        FakeMeasuredClock(mocker=mocker)
        sources = ReplaySources.from_path(path=recording_path)
        reset_sources()
        install_sources(sources=sources)
        pygame.event.post(_key(pygame.KEYDOWN, pygame.K_SPACE))
        sources.hold_frame()  # the first drain
        pygame.event.post(_key(pygame.KEYDOWN, pygame.K_SPACE))  # the OS repeating it
        run_next_viewer_tick(sources=sources)
        assert not sources.controls.paused
        pygame.event.post(_key(pygame.KEYUP, pygame.K_SPACE))
        pygame.event.post(_key(pygame.KEYDOWN, pygame.K_SPACE))
        run_next_viewer_tick(sources=sources)
        assert sources.controls.paused

    @pytest.mark.draws_frames
    def test_a_press_release_press_in_the_first_drain_leaves_the_key_held(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        FakeMeasuredClock(mocker=mocker)
        sources = ReplaySources.from_path(path=recording_path)
        reset_sources()
        install_sources(sources=sources)
        for event_type in (pygame.KEYDOWN, pygame.KEYUP, pygame.KEYDOWN):
            pygame.event.post(_key(event_type, pygame.K_SPACE))
        sources.hold_frame()  # the first drain
        pygame.event.post(_key(pygame.KEYDOWN, pygame.K_SPACE))  # the OS repeating it
        run_next_viewer_tick(sources=sources)
        assert not sources.controls.paused

    @pytest.mark.draws_frames
    def test_the_debug_overlay_is_the_scene_managers(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        manager = start_replay_in_harness(recording_path=recording_path)
        sources = harness_replay_sources(manager=manager)
        assert sources.controls.debug_overlay is manager.debug_overlay
        GoldenTraceSceneManager.uninstall()


def run_until_paused(*, sources: ReplaySources) -> int:
    """Run a watched replay's loop as the scene manager would until it pauses.

    Returns:
        How many times the loop was held (each hold presents a frame).

    """
    holds = 0
    while not sources.controls.paused:
        if sources.hold_frame():
            holds += 1
            continue
        sources.end_frame(frame_number=0, dt=0.0, scene=None, control_events=[])
    return holds


class TestStepBack:
    """Step back, Home and D: the replay restarts and rebuilds up to a pause frame."""

    @pytest.mark.draws_frames
    def test_pause_at_frame_fast_forwards_without_presenting(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        manager = start_replay_in_harness(
            recording_path=recording_path, extra_arguments=('--replay-pause-at-frame', '3')
        )
        sources = harness_replay_sources(manager=manager)
        assert sources.options.pause_at_frame == 3
        shown = mocker.spy(manager, '_show_frame')
        for _ in range(3):
            manager.dt = sources.frame_seconds(measured=0.0)
            manager.run_frame()
        assert shown.call_count == 0  # frames 0-2 fast-forwarded
        assert sources.controls.paused  # paused on arriving at frame 3
        # The viewer had already started this replay before the restart
        assert not sources.controls.awaiting_start
        assert sources.controls.rebuild_target_frame is None
        assert sources.result.divergence is None
        GoldenTraceSceneManager.uninstall()

    @pytest.mark.expected_log(
        'WARNING',
        'game.replay',
        '--replay-pause-at-frame is ignored with --headless: nobody could unpau',
    )
    @pytest.mark.draws_frames
    def test_headless_pause_at_frame_does_not_pause(self, mocker, tmp_path, caplog):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        with pytest.raises(SystemExit) as exit_info:
            replay_session_with_arguments(
                recording_path=recording_path,
                mocker=mocker,
                arguments=('--replay-pause-at-frame', '3', '--headless'),
            )
        # Nobody can unpause a headless replay
        assert exit_info.value.code == ExitCode.SUCCESS
        assert '--replay-pause-at-frame is ignored with --headless' in caplog.text

    @pytest.mark.expected_log(
        'WARNING', 'game.engine', '--replay-pause-at-frame is ignored without --replay-trace'
    )
    def test_pause_at_frame_without_a_replay_is_ignored_with_a_warning(self, caplog):
        with constructed_engine('--replay-pause-at-frame', '3'):
            pass
        assert '--replay-pause-at-frame is ignored without --replay-trace' in caplog.text

    def test_a_negative_pause_frame_is_refused(self):
        with pytest.raises(ValidationError):
            ReplayOptions(pause_at_frame=-1)

    def test_a_rebuild_shows_its_progress_by_real_time_then_pauses_silently(self, mocker, capsys):
        FakeMeasuredClock(mocker=mocker)
        silence = mocker.spy(Rebuild, 'silence_frame')
        finish = mocker.spy(Rebuild, 'finish')
        sources = minimal_sources(
            frames=[recorded_frame(frame_number=index, dt=0.01) for index in range(200)],
            options=ReplayOptions(pause_at_frame=130),
        )
        install_sources(sources=sources)
        # Each rebuild frame takes 0.025 s of real time
        mocker.patch(
            'glitchygames.clock.measured_seconds',
            side_effect=lambda: sources.controls.current_frame * 0.025,
        )
        assert sources.controls.rebuild_target_frame == 130
        holds = run_until_paused(sources=sources)
        # Held (presented) every REBUILD_PROGRESS_INTERVAL_SECONDS, never paced
        rebuild_seconds = 129 * 0.025
        assert abs(holds - rebuild_seconds / REBUILD_PROGRESS_INTERVAL_SECONDS) <= 1
        assert sources.paced_frame_seconds() == 0.0
        assert not sources.presents_frames
        assert sources.controls.current_frame == 130
        assert sources.controls.rebuild_target_frame is None
        printed = capsys.readouterr().out.splitlines()
        assert len(printed) == 3  # once a second
        assert all(re.fullmatch(r'Rebuilding: frame \d+ / 130', line) for line in printed)
        # Every rebuild frame's sounds are stopped after it
        assert silence.call_count == 130
        assert finish.call_count == 1
        # Arrived: held while paused, as a paused replay is
        assert sources.hold_frame()
        assert sources.hold_frame()
        assert sources.controls.current_frame == 130

    @pytest.mark.draws_frames
    def test_a_rebuilt_replay_resumes_exactly_to_the_end(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        manager = start_replay_in_harness(
            recording_path=recording_path, extra_arguments=('--replay-pause-at-frame', '3')
        )
        sources = harness_replay_sources(manager=manager)
        while not sources.controls.paused:
            manager.dt = sources.frame_seconds(measured=0.0)
            manager.run_frame()
        assert sources.controls.current_frame == 3
        sources.controls.handle_key(key=pygame.K_SPACE)  # resume
        while not sources.controls.paused:
            manager.dt = sources.frame_seconds(measured=0.0)
            manager.run_frame()
        assert sources.result.divergence is None
        assert sources.result.end_reason == 'end_of_recording'
        assert sources.result.frames_replayed == sources.recording.frame_count
        GoldenTraceSceneManager.uninstall()

    @pytest.mark.draws_frames
    def test_the_viewer_state_is_restored(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        viewer_state = ViewerState(speed=4.0, debug_panel=DebugPanel.CAMERA, divergence_frame=3)
        manager = start_replay_in_harness(
            recording_path=recording_path,
            extra_arguments=(
                '--replay-pause-at-frame',
                '5',
                '--replay-viewer-state',
                viewer_state.model_dump_json(),
            ),
        )
        sources = harness_replay_sources(manager=manager)
        assert sources.controls.speed == 4.0
        assert manager.debug_overlay.panel is DebugPanel.CAMERA
        while not sources.controls.paused:
            manager.dt = sources.frame_seconds(measured=0.0)
            manager.run_frame()
        # D works at once: the divergence the earlier run found
        sources.controls.handle_key(key=pygame.K_d)
        assert sources.controls.restart_request == 3
        GoldenTraceSceneManager.uninstall()

    def test_a_pause_frame_of_zero_still_runs_frame_zero(self, mocker):
        FakeMeasuredClock(mocker=mocker)
        sources = minimal_sources(
            frames=[recorded_frame(frame_number=index, dt=0.01) for index in range(5)],
            options=ReplayOptions(pause_at_frame=0),
        )
        install_sources(sources=sources)
        run_until_paused(sources=sources)
        assert sources.controls.current_frame == FIRST_PAUSED_FRAME

    def test_a_run_that_ends_during_its_rebuild_gives_the_music_controls_back(self, mocker):
        """Uninstalled mid-rebuild (the run ended), pygame's music pause and unpause return."""
        FakeMeasuredClock(mocker=mocker)
        pygame_pause = pygame.mixer.music.pause
        pygame_unpause = pygame.mixer.music.unpause
        sources = minimal_sources(
            frames=[recorded_frame(frame_number=index, dt=0.01) for index in range(20)],
            options=ReplayOptions(pause_at_frame=10),
        )
        install_sources(sources=sources)
        assert not sources.hold_frame()  # rebuilding: frame 0 runs unheld
        # The rebuild follows the game's music calls through its own wrappers
        assert pygame.mixer.music.pause is not pygame_pause
        reset_sources()
        assert pygame.mixer.music.pause is pygame_pause
        assert pygame.mixer.music.unpause is pygame_unpause

    def test_step_back_ends_the_run_with_a_restart_at_the_previous_frame(self, mocker):
        FakeMeasuredClock(mocker=mocker)
        sources = minimal_sources(
            frames=[recorded_frame(frame_number=index, dt=0.01) for index in range(20)],
            options=ReplayOptions(pause_at_frame=10),
        )
        install_sources(sources=sources)
        run_until_paused(sources=sources)
        sources.hold_frame()  # the first drain
        pygame.event.post(_key(pygame.KEYDOWN, pygame.K_COMMA))
        pygame.event.post(_key(pygame.KEYUP, pygame.K_COMMA))
        run_next_viewer_tick(sources=sources)
        assert sources.stop_requested
        assert sources.result.restart_frame == 9
        assert sources.result.end_reason == 'restart'
        sources.finish_run()
        assert sources.result.divergence is None
        assert sources.result.exit_code(policy=sources.options.exit_policy) == ExitCode.SUCCESS
        assert sources.result.report() == 'Replay matched 10 frames (restarting at frame 9)'

    def test_a_held_step_back_restarts_once_on_release(self, mocker):
        FakeMeasuredClock(mocker=mocker)
        sources = minimal_sources(
            frames=[recorded_frame(frame_number=index, dt=0.01) for index in range(20)],
            options=ReplayOptions(pause_at_frame=10),
        )
        install_sources(sources=sources)
        run_until_paused(sources=sources)
        sources.hold_frame()  # the first drain
        pygame.event.post(_key(pygame.KEYDOWN, pygame.K_COMMA))
        for _ in range(3):
            run_next_viewer_tick(sources=sources)
        assert not sources.stop_requested
        pygame.event.post(_key(pygame.KEYUP, pygame.K_COMMA))
        run_next_viewer_tick(sources=sources)
        assert sources.stop_requested
        assert sources.result.restart_frame == 9

    @pytest.mark.expected_log('ERROR', 'game.engine', 'Replay diverged at frame')
    @pytest.mark.draws_frames
    @LIVE_MOUSE_FOCUS_FRAMES_VARY
    def test_step_back_from_a_divergence_relaunches_the_replay(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        tamper_first_sprite_rect(recording_path=recording_path, frame_number=3)
        shutdown_spy = mocker.spy(GoldenTraceEngine, '_shutdown')
        unhandled_report = mocker.spy(GoldenTraceEngine, '_log_unhandled_event_report')
        installed_while_relaunching: list[object] = []

        def relaunch_replay(*, command, handoff_path, result_exit_code):
            del command, handoff_path, result_exit_code
            installed_while_relaunching.append(signal.getsignal(signal.SIGTERM))
            return ExitCode.REPLAY_DIVERGED

        relaunch = mocker.patch.object(
            game_engine_module, 'relaunch_replay', side_effect=relaunch_replay
        )
        # Space starts the replay; it pauses after the divergent frame 3, and , steps back
        press_keys_while_held(mocker=mocker, keys=(pygame.K_SPACE, pygame.K_COMMA))
        with pytest.raises(SystemExit) as exit_info:
            replay_session_with_arguments(
                recording_path=recording_path, mocker=mocker, arguments=()
            )
        # The run exits with the status of the restarted replays
        assert exit_info.value.code == ExitCode.REPLAY_DIVERGED
        engine = shutdown_spy.call_args.args[0]
        assert engine.replay_sources is not None
        assert engine.replay_sources.controls.divergence_frame == 3
        assert engine.replay_sources.result.restart_frame == 3
        command = relaunch.call_args.kwargs['command']
        # The debug overlay was on (the divergence shows it), so the restart shows it too, with
        # the viewer's speed, panel and the divergence found
        assert command[-7:] == [
            '--debug-overlay',
            '--replay-viewer-state',
            ViewerState(
                speed=1.0, debug_panel=DebugPanel.ALL, divergence_frame=3
            ).model_dump_json(),
            '--replay-trace',
            str(recording_path),
            '--replay-pause-at-frame',
            '3',
        ]
        assert relaunch.call_args.kwargs['handoff_path'] is None
        # This run diverged: the supervisor keeps that status
        assert relaunch.call_args.kwargs['result_exit_code'] == ExitCode.REPLAY_DIVERGED
        # A signal while supervising ends the run through the engine's handler
        assert installed_while_relaunching == [game_engine_module.exit_on_signal]
        assert signal.getsignal(signal.SIGTERM) == signal.SIG_DFL
        # A restart is not the end of a run: no end-of-run reports
        unhandled_report.assert_not_called()

    @pytest.mark.draws_frames
    def test_a_supervised_replay_hands_over_its_handoff_path(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        handoff_path = tmp_path / 'restart.json'
        manager = start_replay_in_harness(
            recording_path=recording_path,
            extra_arguments=('--replay-restart-handoff', str(handoff_path)),
        )
        sources = harness_replay_sources(manager=manager)
        assert sources.options.restart_handoff_path == handoff_path
        GoldenTraceSceneManager.uninstall()


BOOKMARK_RECORD = {'kind': 'breakpoint', 'label': 'bookmark'}


class TestBookmarkedCopy:
    """S saves the bookmarks as breakpoints in a copy that replays as its source does."""

    @pytest.mark.draws_frames
    def test_saving_with_no_bookmarks_writes_nothing_and_says_so(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        sources = ReplaySources.from_path(path=recording_path)
        assert sources.bookmarks.save() is None
        assert not bookmarked_copy_path(recording_path=recording_path).exists()
        assert sources.controls.message_for_control_tick() == 'no bookmarks to save'

    @pytest.mark.parametrize(
        ('name', 'copy_name'),
        [
            ('session.jsonl.gz', 'session.bookmarked.jsonl.gz'),
            ('my.session.jsonl.gz', 'my.session.bookmarked.jsonl.gz'),
            ('session.trace', 'session.bookmarked.trace'),
            # Only a file marked as a copy is its own copy, never one merely named like one
            ('session.bookmarked.jsonl.gz', 'session.bookmarked.bookmarked.jsonl.gz'),
        ],
    )
    def test_the_bookmarked_copy_path(self, tmp_path, name, copy_name):
        assert bookmarked_copy_path(recording_path=tmp_path / name) == tmp_path / copy_name

    @pytest.mark.draws_frames
    def test_a_bookmarked_frames_hash_describes_its_breakpoint(self, mocker, tmp_path):
        """The breakpoint is the frame's content now; older runs' hashes stay (final review #2).

        Without it, a rebaseline of the copy (which re-applies the breakpoint) would show every
        bookmarked frame as changed behaviour.
        """
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        destination = bookmarked_copy_path(recording_path=recording_path)
        write_bookmarked_copy(recording_path=recording_path, bookmarks=[3], destination=destination)
        original = read_trace_result(path=recording_path).trace['frames']
        copy = read_trace_result(path=destination).trace['frames']
        assert all(
            frame[CONTENT_HASH_FIELD][0] == frame_content_hash(frame_record=frame) for frame in copy
        )
        assert copy[2][CONTENT_HASH_FIELD][0] != original[2][CONTENT_HASH_FIELD][0]
        assert copy[1][CONTENT_HASH_FIELD] == original[1][CONTENT_HASH_FIELD]
        rebaselined = tmp_path / 'rebaselined.jsonl.gz'
        rebaseline_session(recording_path=destination, new_path=rebaselined, mocker=mocker)
        assert all(
            frame[CONTENT_HASH_FIELD][0] == frame[CONTENT_HASH_FIELD][1]
            for frame in read_trace_result(path=rebaselined).trace['frames']
        )

    @pytest.mark.draws_frames
    def test_bookmarked_copy_adds_breakpoints(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        original_bytes = recording_path.read_bytes()
        destination = bookmarked_copy_path(recording_path=recording_path)
        # Bookmark 3 pauses with frame 3 next: the breakpoint is in frame 2, the one shown
        write_bookmarked_copy(recording_path=recording_path, bookmarks=[3], destination=destination)
        original = read_trace_result(path=recording_path).trace
        copy = read_trace_result(path=destination).trace
        # The session records no control events of its own
        assert 'control_events' not in original['frames'][2]
        assert copy['frames'][2].pop('control_events') == [BOOKMARK_RECORD]
        # The bookmarked frame's newest hash describes its breakpoint now; nothing else changes
        copy_hashes = copy['frames'][2].pop(CONTENT_HASH_FIELD)
        original_hashes = original['frames'][2].pop(CONTENT_HASH_FIELD)
        assert copy_hashes[0] != original_hashes[0]
        assert copy_hashes[1:] == original_hashes[1:]
        assert copy.pop('bookmarked_copy_of') == 'session.jsonl.gz'
        assert copy == original
        assert destination.name == 'session.bookmarked.jsonl.gz'
        # The original recording is never written
        assert recording_path.read_bytes() == original_bytes

    @pytest.mark.draws_frames
    def test_a_copy_is_marked_and_is_its_own_copy(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        destination = bookmarked_copy_path(recording_path=recording_path)
        write_bookmarked_copy(recording_path=recording_path, bookmarks=[3], destination=destination)
        header = read_trace_result(path=destination).trace
        assert header['bookmarked_copy_of'] == 'session.jsonl.gz'
        # Saving again from the copy (a restart replays it) updates it in place
        assert bookmarked_copy_path(recording_path=destination) == destination
        write_bookmarked_copy(recording_path=destination, bookmarks=[4], destination=destination)
        assert read_trace_result(path=destination).trace['bookmarked_copy_of'] == (
            'session.jsonl.gz'
        )

    @pytest.mark.draws_frames
    def test_an_original_named_like_a_copy_is_never_written(self, mocker, tmp_path):
        recorded_path = record_session(tmp_path=tmp_path, mocker=mocker)
        original_path = tmp_path / 'mine.bookmarked.jsonl.gz'
        original_path.write_bytes(recorded_path.read_bytes())
        original_bytes = original_path.read_bytes()
        destination = bookmarked_copy_path(recording_path=original_path)
        assert destination == tmp_path / 'mine.bookmarked.bookmarked.jsonl.gz'
        with pytest.raises(ValueError, match='not a bookmarked copy'):
            write_bookmarked_copy(
                recording_path=original_path, bookmarks=[3], destination=original_path
            )
        assert original_path.read_bytes() == original_bytes

    @pytest.mark.expected_log('WARNING', 'game.replay', 'is cut off after')
    @pytest.mark.draws_frames
    def test_a_truncated_recordings_copy_still_ends_truncated(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        cut_off_after_frame(recording_path=recording_path, frame_number=2)
        destination = bookmarked_copy_path(recording_path=recording_path)
        write_bookmarked_copy(recording_path=recording_path, bookmarks=[2], destination=destination)
        assert read_trace_result(path=destination).trace['source_truncated'] is True
        engine = replay_session(recording_path=destination, mocker=mocker)
        assert engine.replay_sources is not None
        result = engine.replay_sources.result
        assert result.end_reason == 'truncated'
        assert result.frames_replayed == 3
        assert result.exit_code(policy=ReplayExitPolicy.RESULT) == ExitCode.UNUSABLE_INPUT
        # ...and a copy of the copy too
        write_bookmarked_copy(recording_path=destination, bookmarks=[3], destination=destination)
        assert read_trace_result(path=destination).trace['source_truncated'] is True

    @pytest.mark.expected_log('WARNING', 'game.replay', 'is cut off after')
    @pytest.mark.draws_frames
    def test_a_restart_onto_a_truncated_recordings_copy_keeps_the_banner(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        cut_off_after_frame(recording_path=recording_path, frame_number=2)
        destination = bookmarked_copy_path(recording_path=recording_path)
        write_bookmarked_copy(recording_path=recording_path, bookmarks=[2], destination=destination)
        manager = start_replay_in_harness(
            recording_path=destination, extra_arguments=('--replay-pause-at-frame', '2')
        )
        sources = harness_replay_sources(manager=manager)
        while not sources.controls.paused:
            manager.dt = sources.frame_seconds(measured=0.0)
            manager.run_frame()
        sources.controls.handle_key(key=pygame.K_SPACE)  # resume to the end
        while not sources.controls.paused:
            manager.dt = sources.frame_seconds(measured=0.0)
            manager.run_frame()
        assert sources.controls.banner == 'End of recording (the file is truncated)'
        assert sources.result.end_reason == 'truncated'
        GoldenTraceSceneManager.uninstall()

    @pytest.mark.expected_log(
        'WARNING',
        'game.input.devices',
        'Device enumeration joystick_count(None) is not in the recording; answe',
    )
    @pytest.mark.expected_log('WARNING', 'game.replay', 'The recording is format version')
    @pytest.mark.draws_frames
    def test_a_version_two_recordings_copy_replays_as_version_two(self, mocker, tmp_path, caplog):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        downgrade_to_version_two(recording_path=recording_path)
        destination = bookmarked_copy_path(recording_path=recording_path)
        write_bookmarked_copy(recording_path=recording_path, bookmarks=[3], destination=destination)
        assert read_trace_result(path=destination).trace['input_capture_format_version'] == 2
        engine = replay_session(recording_path=destination, mocker=mocker)
        assert engine.replay_sources is not None
        assert engine.replay_sources.result.divergence is None
        warnings = [
            record
            for record in caplog.records
            if 'polled input will read as idle' in record.getMessage()
        ]
        assert len(warnings) == 1

    @pytest.mark.expected_log('WARNING', 'game.replay', 'The recording is format version')
    def test_a_version_two_copy_compares_no_markers(self):
        frame = recorded_frame(frame_number=0)
        frame['control_events'] = [{'kind': 'playback', 'scope': 'demo'}]
        sources = ReplaySources(
            header={
                'game_class': 'SomeGame',
                'random_seed': RANDOM_SEED,
                'recorded_at': '2026-10-19T12:00:00',
                'input_capture_format_version': 2,
            },
            frames=[frame, recorded_frame(frame_number=1)],
            format_version=3,
            options=HEADLESS_REPLAY_OPTIONS,
        )
        # The marker is not recorded again by the replayed code, yet nothing diverges
        sources.end_frame(frame_number=0, dt=0.0, scene=None, control_events=[])
        assert sources.result.divergence is None

    @pytest.mark.draws_frames
    def test_a_copys_bookmarks_are_loaded_and_count_as_saved(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        destination = bookmarked_copy_path(recording_path=recording_path)
        write_bookmarked_copy(
            recording_path=recording_path, bookmarks=[2, 4], destination=destination
        )
        write = mocker.spy(driver_module, 'write_bookmarked_copy')
        sources = ReplaySources.from_path(
            path=destination, options=ReplayOptions(recording_path=destination)
        )
        assert sources.controls.bookmarks == [2, 4]
        assert sources.bookmarks.save() == destination
        write.assert_not_called()
        sources.controls.current_frame = 3
        sources.controls.handle_key(key=pygame.K_b)
        assert sources.bookmarks.save() == destination
        assert write.call_count == 1
        breakpoint_frames = [
            index
            for index, frame in enumerate(read_trace_result(path=destination).trace['frames'])
            if BOOKMARK_RECORD in frame.get('control_events', [])
        ]
        assert breakpoint_frames == [1, 2, 3]

    @pytest.mark.draws_frames
    def test_saving_unchanged_bookmarks_again_writes_nothing(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        write = mocker.spy(driver_module, 'write_bookmarked_copy')
        sources = ReplaySources.from_path(
            path=recording_path, options=ReplayOptions(recording_path=recording_path)
        )
        sources.controls.current_frame = 3
        sources.controls.handle_key(key=pygame.K_b)
        copy_path = sources.bookmarks.save()
        assert copy_path == bookmarked_copy_path(recording_path=recording_path)
        sources.controls.message_for_control_tick()
        assert sources.bookmarks.save() == copy_path
        assert write.call_count == 1
        assert sources.controls.message_for_control_tick() == (
            'bookmarks already saved to session.bookmarked.jsonl.gz'
        )

    @pytest.mark.draws_frames
    def test_an_earlier_sessions_copy_keeps_its_bookmarks(self, mocker, tmp_path):
        """Saving from the original again merges the copy's bookmarks instead of dropping them."""
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        destination = bookmarked_copy_path(recording_path=recording_path)
        write_bookmarked_copy(recording_path=recording_path, bookmarks=[2], destination=destination)
        # A later session of the original bookmarks another frame and saves
        sources = ReplaySources.from_path(
            path=recording_path, options=ReplayOptions(recording_path=recording_path)
        )
        sources.controls.current_frame = 4
        sources.controls.handle_key(key=pygame.K_b)
        assert sources.bookmarks.save() == destination
        frames = read_trace_result(path=destination).trace['frames']
        assert driver_module.recorded_bookmarks(frames=frames) == [2, 4]

    @pytest.mark.draws_frames
    def test_a_copy_of_another_recording_is_never_written_over(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        destination = bookmarked_copy_path(recording_path=recording_path)
        write_bookmarked_copy(recording_path=recording_path, bookmarks=[2], destination=destination)
        rewrite_recording(
            recording_path=destination,
            change=lambda trace: trace.update(bookmarked_copy_of='another.jsonl.gz'),
        )
        copy_bytes = destination.read_bytes()
        with pytest.raises(ValueError, match=r'a bookmarked copy of another\.jsonl\.gz'):
            write_bookmarked_copy(
                recording_path=recording_path, bookmarks=[3], destination=destination
            )
        assert destination.read_bytes() == copy_bytes

    def test_a_rebaselined_bookmarked_copy_is_not_a_copy(self, tmp_path):
        """NEW is an original: S on it never rewrites it in place (its bookmarks still load)."""
        from glitchygames.replay.rebaseline import rebaseline_header

        header = rebaseline_header(
            original_header={'random_seed': 5, 'bookmarked_copy_of': 'session.jsonl.gz'},
            original_path=tmp_path / 'session.bookmarked.jsonl.gz',
            measurement_run=rebaseline_measurement_run(),
            game_class=DepartureRecordedScene,
        )
        assert 'bookmarked_copy_of' not in header

    @pytest.mark.draws_frames
    def test_a_deleted_copy_is_saved_again(self, mocker, tmp_path):
        """The same bookmarks are written again when the copy saved before is gone."""
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        sources = ReplaySources.from_path(
            path=recording_path, options=ReplayOptions(recording_path=recording_path)
        )
        sources.controls.current_frame = 3
        sources.controls.handle_key(key=pygame.K_b)
        copy_path = sources.bookmarks.save()
        assert copy_path is not None
        copy_path.unlink()
        assert sources.bookmarks.save() == copy_path
        assert copy_path.is_file()

    def test_existing_control_events_are_kept_and_a_bookmark_is_added_once(self, tmp_path):
        recording_path = tmp_path / 'session.jsonl.gz'
        marker = {'kind': 'playback', 'scope': 'demo'}
        frames = [recorded_frame(frame_number=index) for index in range(4)]
        frames[1]['control_events'] = [marker]
        write_trace(trace={'game_class': 'SomeGame', 'frames': frames}, path=recording_path)
        destination = bookmarked_copy_path(recording_path=recording_path)
        write_bookmarked_copy(
            recording_path=recording_path, bookmarks=[2, 4], destination=destination
        )
        # The copy saved again from itself, with one more bookmark
        write_bookmarked_copy(
            recording_path=destination, bookmarks=[1, 2, 4], destination=destination
        )
        copy_frames = read_trace_result(path=destination).trace['frames']
        assert [frame.get('control_events') for frame in copy_frames] == [
            [BOOKMARK_RECORD],
            [marker, BOOKMARK_RECORD],
            None,
            [BOOKMARK_RECORD],
        ]
        assert not list(tmp_path.glob('*.partial'))

    @pytest.mark.parametrize('bookmark', [0, 5])
    def test_a_bookmark_outside_the_recording_is_refused(self, tmp_path, bookmark):
        recording_path = tmp_path / 'session.jsonl.gz'
        frames = [recorded_frame(frame_number=index) for index in range(4)]
        write_trace(trace={'game_class': 'SomeGame', 'frames': frames}, path=recording_path)
        destination = bookmarked_copy_path(recording_path=recording_path)
        with pytest.raises(ValueError, match='outside the recording'):
            write_bookmarked_copy(
                recording_path=recording_path, bookmarks=[bookmark], destination=destination
            )
        assert not destination.exists()

    @pytest.mark.draws_frames
    def test_a_bookmarked_copy_replays_without_divergence(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        frame_count = len(read_trace_result(path=recording_path).trace['frames'])
        destination = bookmarked_copy_path(recording_path=recording_path)
        write_bookmarked_copy(
            recording_path=recording_path,
            bookmarks=[1, 3, frame_count],
            destination=destination,
        )
        engine = replay_session(recording_path=destination, mocker=mocker)
        assert engine.replay_sources is not None
        result = engine.replay_sources.result
        assert result.divergence is None
        assert result.end_reason == 'end_of_recording'
        assert result.frames_replayed == frame_count


class TestBookmarks:
    """B and S in a watched replay, breakpoints pausing it, and restarts keeping bookmarks."""

    @pytest.mark.draws_frames
    def test_watched_replay_pauses_at_a_recorded_breakpoint(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        bookmarked_path = tmp_path / 'bookmarked.jsonl.gz'
        write_bookmarked_copy(
            recording_path=recording_path, bookmarks=[3], destination=bookmarked_path
        )
        manager = start_replay_in_harness(recording_path=bookmarked_path)
        sources = harness_replay_sources(manager=manager)
        frame_number = 0
        while not sources.controls.paused:
            manager.dt = sources.frame_seconds(measured=0.0)
            manager.run_frame()
            frame_number += 1
        # Frame 2 ran and its breakpoint paused the replay: paused at bookmark 3
        assert frame_number == 3
        assert sources.controls.current_frame == 3
        assert sources.result.divergence is None
        GoldenTraceSceneManager.uninstall()

    @pytest.mark.draws_frames
    def test_a_rebuild_runs_past_a_recorded_breakpoint(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        bookmarked_path = tmp_path / 'bookmarked.jsonl.gz'
        write_bookmarked_copy(
            recording_path=recording_path, bookmarks=[2], destination=bookmarked_path
        )
        manager = start_replay_in_harness(
            recording_path=bookmarked_path, extra_arguments=('--replay-pause-at-frame', '4')
        )
        sources = harness_replay_sources(manager=manager)
        while not sources.controls.paused:
            manager.dt = sources.frame_seconds(measured=0.0)
            manager.run_frame()
        assert sources.controls.current_frame == 4
        GoldenTraceSceneManager.uninstall()

    @pytest.mark.draws_frames
    def test_b_then_s_writes_the_copy_and_says_where(self, mocker, tmp_path, caplog):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        FakeMeasuredClock(mocker=mocker)
        sources = ReplaySources.from_path(
            path=recording_path, options=ReplayOptions(recording_path=recording_path)
        )
        reset_sources()
        install_sources(sources=sources)
        sources.hold_frame()  # the first drain
        sources.controls.current_frame = 3
        for key in (pygame.K_b, pygame.K_s):
            pygame.event.post(_key(pygame.KEYDOWN, key))
            pygame.event.post(_key(pygame.KEYUP, key))
        caplog.set_level('INFO', logger='game.replay')
        run_next_viewer_tick(sources=sources)
        copy_path = bookmarked_copy_path(recording_path=recording_path)
        assert read_trace_result(path=copy_path).trace['frames'][2]['control_events'] == [
            BOOKMARK_RECORD
        ]
        assert f'Saved bookmarks [3] to {copy_path}' in caplog.text
        assert sources.controls.message_for_control_tick() == (
            'bookmarks saved to session.bookmarked.jsonl.gz'
        )

    @pytest.mark.draws_frames
    def test_without_a_recording_file_nothing_is_saved(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        sources = ReplaySources.from_path(path=recording_path)
        sources.controls.current_frame = 3
        sources.controls.handle_key(key=pygame.K_b)
        sources.controls.message_for_control_tick()
        assert sources.bookmarks.save() is None
        assert not bookmarked_copy_path(recording_path=recording_path).exists()
        assert sources.controls.message_for_control_tick() == (
            'no recording file to copy the bookmarks into'
        )

    @pytest.mark.expected_log('ERROR', 'game.replay', 'Could not save bookmarks')
    @pytest.mark.draws_frames
    def test_a_save_that_cannot_be_written_says_so(self, mocker, tmp_path, caplog):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        mocker.patch.object(
            driver_module, 'write_bookmarked_copy', side_effect=OSError('disk full')
        )
        sources = ReplaySources.from_path(
            path=recording_path, options=ReplayOptions(recording_path=recording_path)
        )
        sources.controls.current_frame = 3
        sources.controls.handle_key(key=pygame.K_b)
        sources.controls.message_for_control_tick()
        assert sources.bookmarks.save() is None
        assert sources.controls.message_for_control_tick() == (
            'could not save bookmarks: disk full'
        )
        assert 'Could not save bookmarks' in caplog.text

    @pytest.mark.expected_log('ERROR', 'game.engine', 'Replay diverged at frame')
    @pytest.mark.draws_frames
    @LIVE_MOUSE_FOCUS_FRAMES_VARY
    def test_restart_carries_unsaved_bookmarks(self, mocker, tmp_path):
        relaunch = mocker.patch.object(
            game_engine_module, 'relaunch_replay', return_value=ExitCode.SUCCESS
        )
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        tamper_first_sprite_rect(recording_path=recording_path, frame_number=3)
        # Space starts; paused after the divergent frame 3, B bookmarks frame 4, , steps back
        press_keys_while_held(mocker=mocker, keys=(pygame.K_SPACE, pygame.K_b, pygame.K_COMMA))
        with pytest.raises(SystemExit):
            replay_session_with_arguments(
                recording_path=recording_path, mocker=mocker, arguments=()
            )
        copy_path = bookmarked_copy_path(recording_path=recording_path)
        assert read_trace_result(path=copy_path).trace['frames'][3]['control_events'] == [
            BOOKMARK_RECORD
        ]
        command = relaunch.call_args.kwargs['command']
        assert command[-4:] == ['--replay-trace', str(copy_path), '--replay-pause-at-frame', '3']

    @pytest.mark.expected_log('ERROR', 'game.engine', 'Replay diverged at frame')
    @pytest.mark.expected_log('ERROR', 'game.replay', 'Could not save bookmarks')
    @pytest.mark.expected_log('WARNING', 'game.engine', 'Restarting without the bookmarks')
    @pytest.mark.draws_frames
    @LIVE_MOUSE_FOCUS_FRAMES_VARY
    def test_a_restart_whose_copy_cannot_be_saved_warns_about_the_lost_bookmarks(
        self, mocker, tmp_path, caplog
    ):
        relaunch = mocker.patch.object(
            game_engine_module, 'relaunch_replay', return_value=ExitCode.SUCCESS
        )
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        tamper_first_sprite_rect(recording_path=recording_path, frame_number=3)
        mocker.patch.object(
            driver_module, 'write_bookmarked_copy', side_effect=OSError('disk full')
        )
        press_keys_while_held(mocker=mocker, keys=(pygame.K_SPACE, pygame.K_b, pygame.K_COMMA))
        with pytest.raises(SystemExit):
            replay_session_with_arguments(
                recording_path=recording_path, mocker=mocker, arguments=()
            )
        command = relaunch.call_args.kwargs['command']
        assert command[-4:] == [
            '--replay-trace',
            str(recording_path),
            '--replay-pause-at-frame',
            '3',
        ]
        warnings = [
            record.getMessage() for record in caplog.records if record.levelname == 'WARNING'
        ]
        assert any('without the bookmarks [4]' in message for message in warnings)


class SetupCountingScene(DepartureRecordedScene):
    """Counts its runs in its saves as it is set up (read, add one, write) and draws the count."""

    @override
    def setup(self) -> None:
        """Add one to the saved count and move the marker down by the new count."""
        super().setup()
        saves = open_saves(app_name=SETUP_COUNT_NAMESPACE)
        count = saves.load(SETUP_COUNT_SLOT)['count'] if saves.exists(SETUP_COUNT_SLOT) else 0
        saves.save(SETUP_COUNT_SLOT, {'count': count + 1})
        self.marker.rect.y = 10 + count + 1


class TestSaves:
    """A replay reads recorded saves and never writes real ones."""

    @pytest.mark.draws_frames
    def test_saves_the_first_scene_writes_in_setup_replay_as_they_were_before(
        self, mocker, tmp_path
    ):
        """The header holds the saves as first opened, not as the first scene's setup left them."""
        save_directory = tmp_path / 'saves'
        mocker.patch(
            'glitchygames.state.manager.get_save_directory',
            side_effect=lambda app_name: save_directory / app_name,
        )
        DiskSaveManager(app_name=SETUP_COUNT_NAMESPACE).save(SETUP_COUNT_SLOT, {'count': 4})
        recording_path = tmp_path / 'session.jsonl.gz'
        with engine_run_environment(mocker):
            _schedule_quit_in_arrival()
            build_engine(
                scene_class=SetupCountingScene,
                arguments=(
                    *RUN_ENGINE_ARGUMENTS,
                    '--record-trace',
                    str(recording_path),
                    '--random-seed',
                    str(RANDOM_SEED),
                ),
            ).start()
        header = read_trace_result(path=recording_path).trace
        assert header['saves'][SETUP_COUNT_NAMESPACE][SETUP_COUNT_SLOT]['data'] == {'count': 4}
        with engine_run_environment(mocker):
            engine = build_engine(
                scene_class=SetupCountingScene,
                arguments=(
                    *RUN_ENGINE_ARGUMENTS,
                    '--replay-trace',
                    str(recording_path),
                    '--headless',
                ),
            )
            with pytest.raises(SystemExit) as exit_info:
                engine.start()
        assert engine.replay_sources is not None
        assert engine.replay_sources.result.divergence is None
        assert exit_info.value.code == ExitCode.SUCCESS

    @pytest.mark.draws_frames
    def test_replay_never_writes_real_saves(self, mocker, tmp_path):
        save_directory = tmp_path / 'saves'
        mocker.patch(
            'glitchygames.state.manager.get_save_directory',
            side_effect=lambda app_name: save_directory / app_name,
        )
        DiskSaveManager(app_name='replay-test').save('slot', {'value': 1})

        def write_slot() -> None:
            open_saves(app_name='replay-test').save('slot', {'value': 2})

        recording_path = record_session(tmp_path=tmp_path, mocker=mocker, action=write_slot)
        DiskSaveManager(app_name='replay-test').save('slot', {'value': 1})  # undo the live write
        slot_file = next((save_directory / 'replay-test').iterdir())
        bytes_before = slot_file.read_bytes()
        engine = replay_session(recording_path=recording_path, mocker=mocker, action=write_slot)
        assert engine.replay_sources is not None
        assert engine.replay_sources.result.divergence is None
        assert slot_file.read_bytes() == bytes_before
        replayed_store = engine.replay_sources.opened_save_namespaces['replay-test']
        assert replayed_store.load('slot') == {'value': 2}


class TestGhosts:
    """A ghost is a sampled sprite like any other: a session with one replays exactly."""

    @pytest.mark.draws_frames
    def test_a_session_with_a_ghost_replays_without_divergence(self, mocker, tmp_path):
        from glitchygames.replay.ghosts import GhostSample, GhostSprite, GhostTrack
        from glitchygames.state import DiskSaveManager
        from glitchygames.state.sandbox import open_saves

        save_directory = tmp_path / 'saves'
        mocker.patch(
            'glitchygames.state.manager.get_save_directory',
            side_effect=lambda app_name: save_directory / app_name,
        )
        track = GhostTrack(
            samples=tuple(
                GhostSample(
                    game_seconds=index * FAKE_CLOCK_STEP_SECONDS,
                    world_x=float(index * GHOST_STEP_PIXELS),
                    world_y=5.0,
                    appearance={},
                    visible=True,
                )
                for index in range(GHOST_TRACK_SAMPLES)
            )
        )
        DiskSaveManager(app_name='ghost-test').save('best_run', track.to_json())

        def add_ghost_from_saves() -> None:
            scene = SceneManager().active_scene
            assert scene is not None
            saved = GhostTrack.from_json(open_saves(app_name='ghost-test').load('best_run'))
            ghost = GhostSprite(track=saved, image_for=lambda _sample: pygame.Surface((4, 4)))
            ghost.scene = scene
            scene.all_sprites.add(ghost)

        recording_path = record_session(
            tmp_path=tmp_path, mocker=mocker, action=add_ghost_from_saves, action_frame=1
        )
        ghost_rects = [
            sprite['rect']
            for frame in read_trace(path=recording_path)['frames']
            for sprite in frame['sprites']
            if sprite['id'].startswith('GhostSprite')
        ]
        # The ghost was drawn, and moved with the scene's game time
        assert len({tuple(rect) for rect in ghost_rects}) > 1
        # The replay reads the recording's copy of the saves, not the real slot
        DiskSaveManager(app_name='ghost-test').delete('best_run')
        engine = replay_session(
            recording_path=recording_path, mocker=mocker, action=add_ghost_from_saves
        )
        assert engine.replay_sources is not None
        assert engine.replay_sources.result.divergence is None


class TestEventMerge:
    """Recorded external events plus the replayed code's own posts, checked against the record."""

    @pytest.mark.draws_frames
    def test_missing_internal_event_is_a_divergence(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        add_recorded_internal_event(recording_path=recording_path, frame_number=2)
        engine = replay_session(recording_path=recording_path, mocker=mocker)
        assert engine.replay_sources is not None
        divergence = engine.replay_sources.result.divergence
        assert divergence is not None
        assert (divergence.kind, divergence.field, divergence.frame_number) == (
            EVENT_DIVERGENCE,
            'missing internal event',
            2,
        )
        assert divergence.subject == 'UserEvent'
        assert divergence.actual is None

    @pytest.mark.draws_frames
    def test_extra_internal_event_is_a_divergence(self, mocker, tmp_path):
        def post_extra() -> None:
            post_event(pygame.event.Event(pygame.USEREVENT + 42, {}))

        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        engine = replay_session(
            recording_path=recording_path, mocker=mocker, action=post_extra, action_frame=2
        )
        assert engine.replay_sources is not None
        divergence = engine.replay_sources.result.divergence
        assert divergence is not None
        # The scripted action runs in frame 2's dt_tick, before that frame's pump returns it
        assert (divergence.kind, divergence.field, divergence.frame_number) == (
            EVENT_DIVERGENCE,
            'unexpected internal event',
            2,
        )
        assert divergence.expected is None
        assert isinstance(divergence.actual, dict)
        assert divergence.actual['type'] == pygame.USEREVENT + 42

    @pytest.mark.draws_frames
    def test_internal_events_posted_again_match(self, mocker, tmp_path):
        def post_marker_event() -> None:
            post_event(pygame.event.Event(pygame.USEREVENT + 43, {'pair': (1, 2)}))

        recording_path = record_session(
            tmp_path=tmp_path, mocker=mocker, action=post_marker_event, action_frame=2
        )
        pump_spy = mocker.spy(GoldenTraceEngine, '_pump_events')
        engine = replay_session(
            recording_path=recording_path, mocker=mocker, action=post_marker_event, action_frame=2
        )
        assert engine.replay_sources is not None
        assert engine.replay_sources.result.divergence is None
        delivered = [event for batch in pump_spy.spy_return_list for event in batch]
        assert [event.pair for event in delivered if event.type == pygame.USEREVENT + 43] == [
            (1, 2)
        ]

    @pytest.mark.parametrize(
        ('recorded_pump_count', 'replayed_pump_count'), [(1, 2), (2, 1)], ids=['more', 'fewer']
    )
    def test_a_different_pump_count_is_a_length_divergence(
        self, recorded_pump_count, replayed_pump_count
    ):
        frame = recorded_frame(frame_number=0)
        frame['event_batches'] = [[] for _ in range(recorded_pump_count)]
        sources = minimal_sources(frames=[frame])
        for _ in range(replayed_pump_count):
            sources.pump_events(real_events=[])
        sources.end_frame(frame_number=0, dt=0.25, scene=None, control_events=[])
        divergence = sources.result.divergence
        assert divergence is not None
        assert (divergence.kind, divergence.field, divergence.expected, divergence.actual) == (
            LENGTH_DIVERGENCE,
            'pump count',
            recorded_pump_count,
            replayed_pump_count,
        )
        assert sources.result.end_reason == 'diverged'

    @pytest.mark.draws_frames
    def test_real_input_during_replay_never_reaches_the_game(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        pump_spy = mocker.spy(GoldenTraceEngine, '_pump_events')
        # A real key press, and the window losing focus, arrive during the replay: both dropped
        engine = replay_session(
            recording_path=recording_path,
            mocker=mocker,
            events_by_frame={
                1: [
                    _key(pygame.KEYDOWN, pygame.K_z, unicode='z'),
                    # Marked: a real windowing driver's recording holds real focus changes
                    pygame.event.Event(pygame.WINDOWFOCUSLOST, injected_during_replay=True),
                ]
            },
        )
        assert engine.replay_sources is not None
        assert engine.replay_sources.result.divergence is None
        delivered = [event for batch in pump_spy.spy_return_list for event in batch]
        assert not any(
            event.type == pygame.KEYDOWN and event.key == pygame.K_z for event in delivered
        )
        assert not any(getattr(event, 'injected_during_replay', False) for event in delivered)


# A recorded external joystick button press of a device instance, by reference
def joystick_button_record(*, instance_id: int) -> dict[str, Any]:
    """Return a recorded external JOYBUTTONDOWN whose ``joy`` references a joystick instance.

    Returns:
        The event record.

    """
    return {
        'type': pygame.JOYBUTTONDOWN,
        'name': 'JoyButtonDown',
        'origin': EXTERNAL_ORIGIN,
        'attributes': {
            'instance_id': instance_id,
            'button': 0,
            'joy': {'__ref__': 'joystick', 'instance_id': instance_id},
        },
    }


def resume_bridge_record() -> dict[str, Any]:
    """Return a recorded resume bridge: the scene resumed in its frame after a playback scope.

    Returns:
        The bridge record (``ResumeBridge``'s fields).

    """
    return {
        'frame_clock_seconds': 0.25,
        'fps_event_seconds': 0.0,
        'earlier_internal_event_count': 0,
        'input_before': {},
    }


class TestRecordedBatchMerging:
    """Each pump's batch: the recording's events merged with the replayed code's posts."""

    def test_under_real_fps_a_recorded_fps_event_with_no_live_one_is_not_a_divergence(self):
        """--replay-fps real does not compare FPS events: a recorded one may go unposted."""
        fps_record = event_to_record(
            event=pygame.event.Event(FPSEVENT, {'fps': 60.0}), origin=INTERNAL_ORIGIN
        )
        frame = {**recorded_frame(frame_number=0), 'event_batches': [[fps_record]]}
        sources = minimal_sources(
            frames=[frame], options=ReplayOptions(headless=True, fps_source=REAL_REPLAY_FPS)
        )
        install_sources(sources=sources)

        batch = sources.pump_events()
        sources.end_frame(frame_number=0, dt=0.25, scene=None, control_events=[])

        assert batch == []
        assert sources.result.divergence is None

    def test_under_real_fps_a_live_fps_event_the_recording_lacks_is_delivered(self):
        """A live FPS event left over is delivered, and is not a divergence under real FPS."""
        frame = {**recorded_frame(frame_number=0), 'event_batches': [[]]}
        sources = minimal_sources(
            frames=[frame], options=ReplayOptions(headless=True, fps_source=REAL_REPLAY_FPS)
        )
        install_sources(sources=sources)
        post_event(pygame.event.Event(FPSEVENT, {'fps': 59.0}))

        batch = sources.pump_events()
        sources.end_frame(frame_number=0, dt=0.25, scene=None, control_events=[])

        assert [(event.type, event.fps) for event in batch] == [(FPSEVENT, 59.0)]
        assert sources.last_batch_origins() == [INTERNAL_ORIGIN]
        assert sources.result.divergence is None

    def test_a_recording_without_midi_fields_loads_with_no_ports(self, caplog):
        """A recording made before MIDI ports existed has neither field: no ports, no warning."""
        caplog.set_level('WARNING')
        sources = minimal_sources(frames=[recorded_frame(frame_number=0)])
        install_sources(sources=sources)

        assert sources.devices().take_opened_midi_ports() == []
        assert sources.devices().midi_input_for_port(port_id=0) is None
        assert sources.recording.recorded_frame_fields(frame_index=0) == {}
        assert caplog.records == []

    def test_the_headers_midi_ports_open_in_the_replay(self):
        """A port opened before the first frame is in the header's midi_ports."""
        descriptor = MidiPortDescriptor(
            kind=MIDI_INPUT_KIND, port_id=1, name='Keys', interface='CoreMIDI'
        )
        sources = ReplaySources(
            header={
                'game_class': 'SomeGame',
                'random_seed': RANDOM_SEED,
                'recorded_at': '2026-10-19T12:00:00',
                'options': {},
                'midi_ports': [descriptor.to_json()],
            },
            frames=[recorded_frame(frame_number=0)],
            format_version=3,
            is_truncated=False,
            options=HEADLESS_REPLAY_OPTIONS,
        )
        install_sources(sources=sources)

        assert sources.devices().open_midi_input(port_id=1).descriptor == descriptor

    def test_a_frames_midi_ports_open_in_the_replay_and_a_rebaseline_copies_them(self):
        """midi_ports_opened teaches the replay a port; a rebaseline copies it from the frame."""
        descriptor = MidiPortDescriptor(
            kind=MIDI_OUTPUT_KIND, port_id=2, name='Synth', interface='CoreMIDI'
        )
        frame = {**recorded_frame(frame_number=0), 'midi_ports_opened': [descriptor.to_json()]}
        sources = minimal_sources(frames=[frame])
        install_sources(sources=sources)

        midi_output = sources.devices().open_midi_output(port_id=2)

        assert midi_output.descriptor == descriptor
        assert sources.recording.recorded_frame_fields(frame_index=0) == {
            'midi_ports_opened': [descriptor.to_json()]
        }

    def test_a_recorded_joystick_reference_maps_to_the_opened_stand_in(self):
        """A served joystick event carries the stand-in the replayed code opened for it."""
        descriptor = DeviceDescriptor(
            kind=JOYSTICK_KIND,
            device_index=0,
            instance_id=5,
            name='Recorded pad',
            guid=None,
            axis_count=2,
            button_count=4,
            hat_count=0,
            ball_count=0,
        )
        frame = {
            **recorded_frame(frame_number=0),
            'devices_opened': [descriptor.to_json()],
            'event_batches': [[joystick_button_record(instance_id=5)]],
        }
        sources = minimal_sources(frames=[frame])
        install_sources(sources=sources)
        joystick = sources.devices().open_joystick(device_index=0)

        (event,) = sources.pump_events()

        assert event.type == pygame.JOYBUTTONDOWN
        assert event.joy is joystick
        assert event.button == 0
        assert sources.last_batch_origins() == [EXTERNAL_ORIGIN]

    def test_an_unrepresentable_recorded_value_is_injected_as_recorded_and_noted_once(self, caplog):
        """A value the recording could not hold is delivered as its marker, logged once a type."""
        record = {
            'type': pygame.USEREVENT,
            'name': 'UserEvent',
            'origin': EXTERNAL_ORIGIN,
            'attributes': {'sprite': {'__unrepresentable__': 'game.Sprite'}},
        }
        frame = {**recorded_frame(frame_number=0), 'event_batches': [[record], [record]]}
        sources = minimal_sources(frames=[frame])
        install_sources(sources=sources)

        with caplog.at_level(logging.DEBUG, logger=driver_module.LOG.name):
            batches = [sources.pump_events(), sources.pump_events()]

        assert [event.sprite for batch in batches for event in batch] == [
            UnrepresentableValue(type_name='game.Sprite'),
            UnrepresentableValue(type_name='game.Sprite'),
        ]
        notes = [
            record
            for record in caplog.records
            if 'unrepresentable game.Sprite' in record.getMessage()
        ]
        assert len(notes) == 1

    @pytest.mark.expected_log('WARNING', 'game.replay', 'recorded joystick event for instance')
    def test_a_start_frames_redelivered_event_without_its_device_is_dropped(self, caplog):
        """A playback's held joystick event whose device was never opened is not delivered."""
        frame = {
            **recorded_frame(frame_number=0),
            'redelivered_events': [joystick_button_record(instance_id=7)],
            'event_batches': [[]],
        }
        sources = minimal_sources(
            frames=[frame], options=ReplayOptions(headless=True, serves_redelivered_events=True)
        )
        install_sources(sources=sources)

        batch = sources.pump_events()

        assert batch == []
        assert 'instance 7 has no device; dropped' in caplog.text

    @pytest.mark.expected_log('WARNING', 'game.replay', 'recorded joystick event for instance')
    def test_a_resumed_frames_redelivered_events_are_served_and_matched(self, caplog):
        """After a scope the held events come first; a held post not made again diverges.

        The held external event is served from the recording (dropped here: its device was
        never opened); the held internal post must be posted again by the replayed code.
        """
        user_post = pygame.event.Event(pygame.USEREVENT, {'goal': 1})
        resumed_frame = {
            **recorded_frame(frame_number=1),
            'resume_bridge': resume_bridge_record(),
            'redelivered_events': [
                joystick_button_record(instance_id=7),
                event_to_record(event=user_post, origin=INTERNAL_ORIGIN),
            ],
            'event_batches': [[]],
        }
        sources = minimal_sources(frames=[recorded_frame(frame_number=0), resumed_frame])
        install_sources(sources=sources)
        sources.end_frame(frame_number=0, dt=0.25, scene=None, control_events=[])
        assert sources.frame_bridge is not None

        batch = sources.pump_events()
        sources.end_frame(frame_number=1, dt=0.25, scene=None, control_events=[])

        assert batch == []
        assert 'instance 7 has no device; dropped' in caplog.text
        divergence = sources.result.divergence
        assert divergence is not None
        assert (divergence.frame_number, divergence.kind, divergence.field) == (
            1,
            EVENT_DIVERGENCE,
            'missing internal event',
        )

    def test_a_resumed_frames_held_post_made_again_is_delivered_first(self):
        """The held internal post, posted again by the replayed code, comes before the batch."""
        user_post = pygame.event.Event(pygame.USEREVENT, {'goal': 1})
        resumed_frame = {
            **recorded_frame(frame_number=1),
            'resume_bridge': resume_bridge_record(),
            'redelivered_events': [event_to_record(event=user_post, origin=INTERNAL_ORIGIN)],
            'event_batches': [[]],
        }
        sources = minimal_sources(frames=[recorded_frame(frame_number=0), resumed_frame])
        install_sources(sources=sources)
        sources.end_frame(frame_number=0, dt=0.25, scene=None, control_events=[])
        post_event(user_post)

        batch = sources.pump_events()
        sources.end_frame(frame_number=1, dt=0.25, scene=None, control_events=[])

        assert [(event.type, event.goal) for event in batch] == [(pygame.USEREVENT, 1)]
        assert sources.last_batch_origins() == [INTERNAL_ORIGIN]
        assert sources.result.divergence is None


class TestReferences:
    """Recorded references to pygame objects map back to live objects."""

    @pytest.mark.draws_frames
    def test_window_reference_maps_to_none_like_live_display_window_events(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        add_recorded_external_event(
            recording_path=recording_path,
            frame_number=1,
            record={
                'type': pygame.WINDOWFOCUSGAINED,
                'name': 'WindowFocusGained',
                'origin': 'external',
                'attributes': {'window': {'__ref__': 'window', 'id': 1}, 'test_marker': 1},
            },
        )
        # Window events reach the game through GameEngine.process_window_event (EVENT_HANDLERS
        # binds it when the engine starts), not SceneManager.handle_event
        delivered = mocker.spy(GameEngine, 'process_window_event')
        engine = replay_session(recording_path=recording_path, mocker=mocker)
        # Live display-window events carry window=None (the engine never makes a pygame.Window
        # of the display), so the injected event's reference is delivered as None
        windows = [
            call.args[1].window
            for call in delivered.call_args_list
            if call.args[1].type == pygame.WINDOWFOCUSGAINED
            and getattr(call.args[1], 'test_marker', None) == 1
        ]
        assert windows == [None]
        assert engine.replay_sources is not None
        assert engine.replay_sources.result.divergence is None

    @pytest.mark.expected_log('WARNING', 'game.replay', 'recorded joystick event for instance')
    @pytest.mark.draws_frames
    def test_unmappable_joystick_event_is_dropped_with_a_warning(self, mocker, tmp_path, caplog):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        for frame_number in (1, 2):
            add_recorded_external_event(
                recording_path=recording_path,
                frame_number=frame_number,
                record={
                    'type': pygame.JOYBUTTONDOWN,
                    'name': 'JoyButtonDown',
                    'origin': 'external',
                    'attributes': {
                        'instance_id': 5,
                        'button': 0,
                        'joy': {'__ref__': 'joystick', 'instance_id': 5},
                    },
                },
            )
        pump_spy = mocker.spy(GoldenTraceEngine, '_pump_events')
        engine = replay_session(recording_path=recording_path, mocker=mocker)
        warnings_logged = [
            record
            for record in caplog.records
            if 'instance 5 has no device; dropped' in record.getMessage()
        ]
        assert len(warnings_logged) == 1
        delivered = [event for batch in pump_spy.spy_return_list for event in batch]
        assert not any(event.type == pygame.JOYBUTTONDOWN for event in delivered)
        assert engine.replay_sources is not None
        assert engine.replay_sources.result.divergence is None


class TestControlEventMarkers:
    """Markers the replayed code records again are compared with the recording's."""

    @pytest.mark.draws_frames
    def test_markers_recorded_again_by_the_code_match(self, mocker, tmp_path):
        def mark() -> None:
            SceneManager().record_control_event(kind='test-marker', data={'note': 'n'})

        recording_path = record_session(tmp_path=tmp_path, mocker=mocker, action=mark)
        engine = replay_session(recording_path=recording_path, mocker=mocker, action=mark)
        assert engine.replay_sources is not None
        assert engine.replay_sources.result.divergence is None

    @pytest.mark.draws_frames
    def test_a_marker_with_integer_keys_matches_its_recording(self, mocker, tmp_path):
        """JSON turns integer keys into strings; the replayed marker is compared in that form."""

        def mark() -> None:
            SceneManager().record_control_event(
                kind='test-marker', data={'scores': {1: 'first'}, 'pair': (1, 2)}
            )

        recording_path = record_session(tmp_path=tmp_path, mocker=mocker, action=mark)
        engine = replay_session(recording_path=recording_path, mocker=mocker, action=mark)
        assert engine.replay_sources is not None
        assert engine.replay_sources.result.divergence is None

    @pytest.mark.draws_frames
    def test_a_missing_marker_is_a_divergence(self, mocker, tmp_path):
        def mark() -> None:
            SceneManager().record_control_event(kind='test-marker', data={'note': 'n'})

        recording_path = record_session(tmp_path=tmp_path, mocker=mocker, action=mark)
        engine = replay_session(recording_path=recording_path, mocker=mocker)  # no marker now
        assert engine.replay_sources is not None
        divergence = engine.replay_sources.result.divergence
        assert divergence is not None
        assert (divergence.kind, divergence.field, divergence.frame_number) == (
            EVENT_DIVERGENCE,
            'control event',
            1,
        )
        assert (divergence.expected, divergence.actual) == (
            {'kind': 'test-marker', 'note': 'n'},
            None,
        )


def fake_run(*, digests: list[str], divergence: str | None) -> ReplayDigestRun:
    """A finished replay subprocess, without running one."""
    return ReplayDigestRun(digests=digests, divergence=divergence)


def run_child(*, command: list[str], timeout_seconds: float):
    """Run a command through the audit's launcher, capturing stdout and stderr together.

    Commands that start the engine pass ``--headless`` themselves.

    Returns:
        The finished process (subprocess.CompletedProcess).

    """
    return run_command(
        command=command,
        environment=os.environ,
        timeout_seconds=timeout_seconds,
        capture_output=OutputCapture.TOGETHER,
    )


def sampled_part(*, frame: dict[str, Any]) -> dict[str, Any]:
    """Return the fields of a recorded frame that the replay samples (sample_scene_frame)."""
    return {'frame': frame['frame'], 'scene': frame['scene'], 'sprites': frame['sprites']}


class TestAudit:
    """--audit's comparison: per-frame digests of two replays, and their summaries."""

    def test_frame_digest_is_canonical(self):
        first = frame_digest(frame_record={'b': 1, 'a': [1, 2]})
        second = frame_digest(frame_record={'a': [1, 2], 'b': 1})
        assert first == second
        assert first != frame_digest(frame_record={'a': [2, 1], 'b': 1})

    def test_identical_runs_are_deterministic(self, tmp_path, mocker):
        mocker.patch.object(
            audit,
            '_run_replay_subprocess',
            side_effect=[
                fake_run(digests=['a', 'b'], divergence=None),
                fake_run(digests=['a', 'b'], divergence=None),
            ],
        )
        result = audit.audit_recording(command=['game'], path=tmp_path / 'r.jsonl.gz')
        assert result.is_deterministic()
        assert result.first_mismatch_frame is None
        assert result.summary().startswith('Audit passed')

    def test_runs_that_differ_report_the_first_frame(self, tmp_path, mocker):
        mocker.patch.object(
            audit,
            '_run_replay_subprocess',
            side_effect=[
                fake_run(digests=['a', 'b', 'c'], divergence=None),
                fake_run(digests=['a', 'x', 'c'], divergence=None),
            ],
        )
        result = audit.audit_recording(command=['game'], path=tmp_path / 'r.jsonl.gz')
        assert result.first_mismatch_frame == 1
        assert not result.is_deterministic()
        assert 'differ first at frame 1' in result.summary()

    def test_runs_of_different_lengths_differ_where_the_shorter_one_ends(self):
        result = compare_runs(
            first_run=fake_run(digests=['a', 'b'], divergence=None),
            second_run=fake_run(digests=['a'], divergence=None),
        )
        assert result.first_mismatch_frame == 1
        assert not result.is_deterministic()

    def test_a_run_that_diverged_from_the_recording_fails_the_audit(self, tmp_path, mocker):
        diverged = 'frame 1: sprite Marker#0 rect expected [0, 0, 4, 4], got [3, 0, 4, 4]'
        mocker.patch.object(
            audit,
            '_run_replay_subprocess',
            side_effect=[
                fake_run(digests=['a', 'b'], divergence=diverged),
                fake_run(digests=['a', 'b'], divergence=diverged),
            ],
        )
        result = audit.audit_recording(command=['game'], path=tmp_path / 'r.jsonl.gz')
        assert result.first_mismatch_frame is None
        assert not result.is_deterministic()
        assert 'diverged' in result.summary()
        assert diverged in result.summary()


class TestAuditReplayRuns:
    """The audit's replay children: their command, environment and digest files."""

    def test_each_run_gets_its_own_hash_seed_and_digest_file(self, tmp_path, mocker):
        run_spy = mocker.patch.object(
            audit,
            '_run_replay_subprocess',
            side_effect=[
                fake_run(digests=['a'], divergence=None),
                fake_run(digests=['a'], divergence=None),
            ],
        )
        audit.audit_recording(command=['game'], path=tmp_path / 'r.jsonl.gz')
        calls = run_spy.call_args_list
        assert [call.kwargs['hash_seed'] for call in calls] == list(AUDIT_HASH_SEEDS)
        assert [call.kwargs['command'] for call in calls] == [['game'], ['game']]
        assert calls[0].kwargs['digest_path'] != calls[1].kwargs['digest_path']

    def test_a_replay_subprocess_runs_with_its_hash_seed(self, tmp_path):
        """The child's environment is set before its interpreter starts (PYTHONHASHSEED)."""
        run = audit._run_replay_subprocess(
            command=[sys.executable, '-c', DIGEST_WRITING_CHILD_SOURCE],
            hash_seed='7',
            digest_path=tmp_path / 'digests.jsonl',
        )
        assert run == ReplayDigestRun(digests=['7'], divergence=None)

    @pytest.mark.parametrize(
        'exit_status',
        [ExitCode.INTERNAL_ERROR, UNLISTED_EXIT_STATUS, ExitCode.REPLAY_DIVERGED],
        ids=['internal error', 'unlisted status', 'diverged without a divergence'],
    )
    def test_a_replay_subprocess_that_crashed_after_its_digests_is_an_audit_error(
        self, tmp_path, exit_status
    ):
        """A child that wrote its digests but then failed did not finish its replay cleanly."""
        expected_message = f'exited with status {ExitCode.describe_status(exit_status)}'
        with pytest.raises(AuditRunError, match=re.escape(expected_message)):
            audit._run_replay_subprocess(
                command=[
                    sys.executable,
                    '-c',
                    digest_writing_child_source(divergence=None, exit_status=exit_status),
                ],
                hash_seed='1',
                digest_path=tmp_path / 'digests.jsonl',
            )

    def test_a_replay_subprocess_that_diverged_may_exit_as_replay_diverged(self, tmp_path):
        """A replay that diverged exits ExitCode.REPLAY_DIVERGED; the audit reads its divergence."""
        run = audit._run_replay_subprocess(
            command=[
                sys.executable,
                '-c',
                digest_writing_child_source(
                    divergence='frame 1: sprite moved', exit_status=ExitCode.REPLAY_DIVERGED
                ),
            ],
            hash_seed='1',
            digest_path=tmp_path / 'digests.jsonl',
        )
        assert run.divergence == 'frame 1: sprite moved'

    def test_a_replay_subprocess_that_writes_no_digests_is_an_audit_error(self, tmp_path):
        with pytest.raises(AuditRunError, match=f'status {UNLISTED_EXIT_STATUS}'):
            audit._run_replay_subprocess(
                command=[sys.executable, '-c', f'raise SystemExit({UNLISTED_EXIT_STATUS})'],
                hash_seed='1',
                digest_path=tmp_path / 'digests.jsonl',
            )

    def test_a_replay_subprocess_that_runs_too_long_is_killed_and_an_audit_error(self, tmp_path):
        with pytest.raises(AuditRunError, match=r'still running after 0\.5 seconds'):
            audit._run_replay_subprocess(
                command=[sys.executable, '-c', 'import time; time.sleep(60)'],
                hash_seed='1',
                digest_path=tmp_path / 'digests.jsonl',
                timeout_seconds=0.5,
            )

    def test_a_replay_subprocess_that_cannot_start_is_an_audit_error(self, tmp_path):
        with pytest.raises(AuditRunError, match='could not be started'):
            audit._run_replay_subprocess(
                command=[str(tmp_path / 'no-such-program')],
                hash_seed='1',
                digest_path=tmp_path / 'digests.jsonl',
            )

    def test_an_audit_run_error_names_the_recording(self, tmp_path, mocker):
        mocker.patch.object(
            audit, '_run_replay_subprocess', side_effect=AuditRunError('the replay hung')
        )
        with pytest.raises(AuditRunError, match=r'r\.jsonl\.gz: the replay hung'):
            audit.audit_recording(command=['game'], path=tmp_path / 'r.jsonl.gz')

    @pytest.mark.parametrize(
        'lines',
        [
            ['{"frame": 0, "digest": "a"}'],
            ['{"frame": 1, "digest": "a"}', '{"divergence": null}'],
            ['{"frame": 0}', '{"divergence": null}'],
            ['not json', '{"divergence": null}'],
            [],
            None,
        ],
        ids=[
            'no divergence line',
            'frames out of order',
            'no digest',
            'not JSON',
            'empty',
            'missing file',
        ],
    )
    def test_an_incomplete_digest_file_is_refused(self, tmp_path, lines):
        digest_path = tmp_path / 'digests.jsonl'
        if lines is not None:
            digest_path.write_text(''.join(f'{line}\n' for line in lines), encoding='utf-8')
        with pytest.raises(ValueError, match=r'digests\.jsonl'):
            read_digest_file(path=digest_path)

    @pytest.mark.parametrize(
        ('interpreter_options', 'reaches'),
        [((), True), (('-E',), False), (('-I',), False)],
        ids=['plain', '-E', '-I'],
    )
    def test_the_environment_reaches_children_unless_python_ignores_it(
        self, interpreter_options, reaches
    ):
        """Asked in a real interpreter started with each option (sys.flags cannot be faked)."""
        child = run_child(
            command=[
                sys.executable,
                *interpreter_options,
                '-c',
                (
                    'from glitchygames.replay.audit import environment_reaches_children; '
                    f'raise SystemExit({ExitCode.SUCCESS} if environment_reaches_children() '
                    f'else {ENVIRONMENT_IGNORED_EXIT_STATUS})'
                ),
            ],
            timeout_seconds=RECORD_TIMEOUT_SECONDS,
        )
        expected_status = ExitCode.SUCCESS if reaches else ENVIRONMENT_IGNORED_EXIT_STATUS
        assert child.returncode == expected_status, child.stdout
        assert environment_reaches_children()

    def test_the_audit_command_is_the_same_command_replayed_headless_without_the_audit(self):
        command = audit_command(
            original_argv=['python3', 'game.py', '--replay-trace', 'r.jsonl.gz', '--audit']
        )
        assert command == [
            sys.executable,
            'game.py',
            '--replay-trace',
            'r.jsonl.gz',
            '--audit',
            '--no-audit',
            '--headless',
        ]

    def test_the_audit_options_go_before_a_bare_double_dash(self, tmp_path, mocker):
        """After ``--`` nothing is an option: the child's options are added before it."""
        command = audit_command(
            original_argv=['python3', 'game.py', '--replay-trace', 'r.jsonl.gz', '--', 'extra']
        )
        assert command == [
            sys.executable,
            'game.py',
            '--replay-trace',
            'r.jsonl.gz',
            '--no-audit',
            '--headless',
            '--',
            'extra',
        ]
        run = mocker.patch.object(
            audit, 'run_command', return_value=mocker.Mock(returncode=ExitCode.SUCCESS)
        )
        mocker.patch.object(audit, 'read_digest_file', return_value=([], None))
        digest_path = tmp_path / 'digests.jsonl'
        audit._run_replay_subprocess(command=command, hash_seed='1', digest_path=digest_path)
        assert run.call_args.kwargs['command'][-4:] == [
            '--replay-digest',
            str(digest_path),
            '--',
            'extra',
        ]

    @pytest.mark.draws_frames
    def test_the_digest_file_lists_every_replayed_frame_then_no_divergence(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        digest_path = tmp_path / 'digests.jsonl'
        press_keys_while_held(mocker=mocker, keys=(pygame.K_SPACE,))
        with pytest.raises(SystemExit) as exit_info:
            replay_session_with_arguments(
                recording_path=recording_path,
                mocker=mocker,
                arguments=('--replay-digest', str(digest_path)),
            )
        digests, divergence = read_digest_file(path=digest_path)
        # Together, so a failed run names its divergence, not only its exit (BUGS.md #276)
        assert (divergence, exit_info.value.code) == (None, ExitCode.SUCCESS)
        recorded_frames = read_trace_result(path=recording_path).trace['frames']
        assert digests == [
            frame_digest(frame_record=sampled_part(frame=frame)) for frame in recorded_frames
        ]

    @pytest.mark.expected_log('ERROR', 'game.engine', 'Cannot write --replay-digest')
    @pytest.mark.draws_frames
    def test_an_unwritable_digest_file_is_refused_before_the_run(self, mocker, tmp_path, caplog):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        digest_path = tmp_path / 'digests.jsonl'
        digest_path.mkdir()
        caplog.clear()
        with pytest.raises(SystemExit) as exit_info:
            replay_session_with_arguments(
                recording_path=recording_path,
                mocker=mocker,
                arguments=('--headless', '--replay-digest', str(digest_path)),
            )
        assert exit_info.value.code == ExitCode.CANNOT_WRITE_OUTPUT
        refusals = [record for record in caplog.records if 'Cannot write' in record.getMessage()]
        assert len(refusals) == 1
        assert '--replay-digest' in refusals[0].getMessage()
        assert refusals[0].exc_info is None

    @pytest.mark.expected_log('ERROR', 'game.replay', 'Could not write the digest file')
    @pytest.mark.draws_frames
    def test_a_digest_file_that_cannot_be_written_at_the_end_still_reports(
        self, mocker, tmp_path, capsys, caplog
    ):
        """The replay's report comes first; then the run exits CANNOT_WRITE_OUTPUT."""
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        digest_path = tmp_path / 'digests.jsonl'
        mocker.patch.object(
            driver_module, 'write_digest_file', side_effect=OSError('the disk is full')
        )
        with pytest.raises(SystemExit) as exit_info:
            replay_session_with_arguments(
                recording_path=recording_path,
                mocker=mocker,
                arguments=('--headless', '--replay-digest', str(digest_path)),
            )
        assert exit_info.value.code == ExitCode.CANNOT_WRITE_OUTPUT
        assert 'Replay matched' in capsys.readouterr().out
        failures = [
            record for record in caplog.records if 'the disk is full' in record.getMessage()
        ]
        assert len(failures) == 1
        assert failures[0].exc_info is None

    @pytest.mark.expected_log('ERROR', 'game.engine', 'Replay diverged at frame')
    @pytest.mark.draws_frames
    @LIVE_MOUSE_FOCUS_FRAMES_VARY
    def test_the_digest_file_of_a_diverged_replay_ends_with_its_divergence(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        tamper_first_sprite_rect(recording_path=recording_path, frame_number=1)
        digest_path = tmp_path / 'digests.jsonl'
        shutdown_spy = mocker.spy(GoldenTraceEngine, '_shutdown')
        # The replay pauses at the divergence; Esc ends it
        press_keys_while_held(mocker=mocker, keys=(pygame.K_SPACE, pygame.K_ESCAPE))
        with pytest.raises(SystemExit) as exit_info:
            replay_session_with_arguments(
                recording_path=recording_path,
                mocker=mocker,
                arguments=('--replay-digest', str(digest_path)),
            )
        assert exit_info.value.code == ExitCode.REPLAY_DIVERGED
        engine = shutdown_spy.call_args.args[0]
        assert engine.replay_sources is not None
        expected_divergence = engine.replay_sources.result.divergence
        assert expected_divergence is not None
        digests, divergence = read_digest_file(path=digest_path)
        assert len(digests) == expected_divergence.frame_number + 1
        assert divergence == expected_divergence.describe()


class TestAuditOption:
    """--audit on the engine's command line, unit and end to end."""

    @pytest.mark.draws_frames
    def test_the_audit_option_runs_the_audit_instead_of_the_replay(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        audit_spy = mocker.patch.object(
            game_engine_module,
            'audit_recording',
            return_value=compare_runs(
                first_run=fake_run(digests=['a'], divergence=None),
                second_run=fake_run(digests=['a'], divergence=None),
            ),
        )
        with (
            pytest.raises(SystemExit) as exit_info,
            constructed_engine('--replay-trace', str(recording_path), '--audit'),
        ):
            pass
        assert exit_info.value.code == ExitCode.SUCCESS
        audit_spy.assert_called_once_with(
            command=audit_command(original_argv=sys.orig_argv), path=recording_path
        )

    @pytest.mark.draws_frames
    def test_a_terminating_signal_during_the_audit_ends_it_through_systemexit(
        self, mocker, tmp_path
    ):
        """While the children run, SIGTERM raises SystemExit, so subprocess.run kills them."""
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        handlers_while_auditing: list[object] = []

        def audit_while_noting_the_handler(*, command, path):
            del command, path
            handlers_while_auditing.append(signal.getsignal(signal.SIGTERM))
            return compare_runs(
                first_run=fake_run(digests=['a'], divergence=None),
                second_run=fake_run(digests=['a'], divergence=None),
            )

        mocker.patch.object(
            game_engine_module, 'audit_recording', side_effect=audit_while_noting_the_handler
        )
        with (
            pytest.raises(SystemExit),
            constructed_engine('--replay-trace', str(recording_path), '--audit'),
        ):
            pass
        assert handlers_while_auditing == [game_engine_module.exit_on_signal]
        assert signal.getsignal(signal.SIGTERM) == signal.SIG_DFL

    @pytest.mark.expected_log(
        'ERROR', 'game.engine', 'Audit failed: the two replays differ first at frame'
    )
    @pytest.mark.draws_frames
    def test_a_nondeterministic_audit_exits_as_audit_nondeterministic_and_logs_why(
        self, mocker, tmp_path, caplog
    ):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        mocker.patch.object(
            game_engine_module,
            'audit_recording',
            return_value=compare_runs(
                first_run=fake_run(digests=['a', 'b'], divergence=None),
                second_run=fake_run(digests=['a', 'c'], divergence=None),
            ),
        )
        with (
            pytest.raises(SystemExit) as exit_info,
            constructed_engine('--replay-trace', str(recording_path), '--audit'),
        ):
            pass
        assert exit_info.value.code == ExitCode.AUDIT_NONDETERMINISTIC
        assert 'differ first at frame 1' in caplog.text

    @pytest.mark.expected_log('ERROR', 'game.engine', 'Audit could not run: replay run')
    @pytest.mark.draws_frames
    def test_an_audit_run_error_exits_with_an_internal_error_and_logs_it(
        self, mocker, tmp_path, caplog
    ):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        mocker.patch.object(
            game_engine_module,
            'audit_recording',
            side_effect=AuditRunError('replay run 1 crashed without its digests'),
        )
        with (
            pytest.raises(SystemExit) as exit_info,
            constructed_engine('--replay-trace', str(recording_path), '--audit'),
        ):
            pass
        assert exit_info.value.code == ExitCode.INTERNAL_ERROR
        assert 'without its digests' in caplog.text

    @pytest.mark.expected_log(
        'ERROR', 'game.engine', '--audit needs --replay-trace PATH: the recording to audit'
    )
    def test_audit_without_replay_trace_is_refused(self, caplog):
        with pytest.raises(SystemExit) as exit_info, constructed_engine('--audit'):
            pass
        assert exit_info.value.code == ExitCode.OPTIONS_REFUSED
        assert '--audit needs --replay-trace' in caplog.text

    @pytest.mark.expected_log('ERROR', 'game.engine', 'Cannot audit')
    @pytest.mark.draws_frames
    def test_audit_with_real_replay_fps_is_refused(self, mocker, tmp_path, caplog):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        audit_spy = mocker.patch.object(game_engine_module, 'audit_recording')
        with (
            pytest.raises(SystemExit) as exit_info,
            constructed_engine(
                '--replay-trace', str(recording_path), '--audit', '--replay-fps', REAL_REPLAY_FPS
            ),
        ):
            pass
        assert exit_info.value.code == ExitCode.OPTIONS_REFUSED
        assert '--audit compares recorded FPS events' in caplog.text
        audit_spy.assert_not_called()

    @pytest.mark.expected_log(
        'WARNING', 'game.engine', '--replay-digest is ignored without --replay-trace'
    )
    def test_replay_digest_without_replay_trace_warns_and_is_ignored(self, caplog):
        with constructed_engine('--replay-digest', 'digests.jsonl') as engine:
            assert engine.replay_sources is None
        assert '--replay-digest is ignored without --replay-trace' in caplog.text

    def test_a_recording_cannot_override_the_audit_options(self):
        assert {'audit', 'replay_digest', 'headless'} <= REPLAY_LOCAL_OPTIONS

    @pytest.mark.expected_log('ERROR', 'game.engine', 'Cannot audit')
    @pytest.mark.draws_frames
    def test_a_truncated_recording_is_refused_before_the_audit_starts(
        self, mocker, tmp_path, caplog
    ):
        """An audit needs the whole recording: its children would only replay to the cut-off."""
        caplog.set_level('INFO', logger='game.replay')
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        cut_off_after_frame(recording_path=recording_path, frame_number=2)
        audit_spy = mocker.patch.object(game_engine_module, 'audit_recording')
        with (
            pytest.raises(SystemExit) as exit_info,
            constructed_engine('--replay-trace', str(recording_path), '--audit'),
        ):
            pass
        assert exit_info.value.code == ExitCode.UNUSABLE_INPUT
        assert (
            f'Cannot audit {recording_path}: the recording is truncated after 3 complete frames'
            in caplog.text
        )
        # Nothing announces a replay that will not happen
        assert 'replaying up to there' not in caplog.text
        assert f'Replaying {recording_path}' not in caplog.text
        audit_spy.assert_not_called()

    @pytest.mark.expected_log('ERROR', 'game.engine', 'Cannot audit')
    @pytest.mark.draws_frames
    def test_audit_under_an_interpreter_that_ignores_the_environment_is_refused(
        self, mocker, tmp_path, caplog
    ):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        mocker.patch.object(game_engine_module, 'environment_reaches_children', return_value=False)
        audit_spy = mocker.patch.object(game_engine_module, 'audit_recording')
        with (
            pytest.raises(SystemExit) as exit_info,
            constructed_engine('--replay-trace', str(recording_path), '--audit'),
        ):
            pass
        assert exit_info.value.code == ExitCode.OPTIONS_REFUSED
        assert 'started with -E or -I' in caplog.text
        audit_spy.assert_not_called()

    def test_a_golden_recording_passes_the_real_audit(self, tmp_path, monkeypatch):
        """End to end: a deterministic game's recording passes --audit (two child replays).

        The stand-in game (tests/stand_in_games.py) is seeded and deterministic: its mover steps
        by amounts drawn from the engine's seeded random stream, so both audit replays match.
        """
        install_directory = tmp_path / 'site-packages'
        game = write_stand_in_game(directory=install_directory)
        use_stand_in_game(install_directory=install_directory, monkeypatch=monkeypatch)
        recording_path = record_stand_in_game(game=game, path=tmp_path / 'golden.jsonl.gz')
        audit_run = run_child(
            command=[
                sys.executable,
                '-c',
                f'import {game.package}; {game.package}.main()',
                '--log-level',
                'error',
                '--replay-trace',
                str(recording_path),
                '--audit',
                '--headless',
            ],
            timeout_seconds=AUDIT_TIMEOUT_SECONDS,
        )
        assert audit_run.returncode == ExitCode.SUCCESS, audit_run.stdout

    def test_unseeded_randomness_makes_the_real_audit_fail(self, tmp_path):
        """End to end: a game drawing from an unseeded source is caught by --audit."""
        game_file = tmp_path / 'unseeded_game.py'
        game_file.write_text(UNSEEDED_GAME_SOURCE, encoding='utf-8')
        recording_path = tmp_path / 'unseeded.jsonl.gz'
        common = [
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
        ]
        record_run = run_child(
            command=[*common, '--record-trace', str(recording_path)],
            timeout_seconds=RECORD_TIMEOUT_SECONDS,
        )
        assert record_run.returncode == ExitCode.SUCCESS, record_run.stdout
        audit_run = run_child(
            command=[*common, '--replay-trace', str(recording_path), '--audit'],
            timeout_seconds=AUDIT_TIMEOUT_SECONDS,
        )
        assert audit_run.returncode == ExitCode.AUDIT_NONDETERMINISTIC, audit_run.stdout
        assert 'diverged' in audit_run.stdout


def rebaseline_measurement_run() -> MeasurementRun:
    """Return a rebaseline's provenance for header tests (``rebaseline_header``).

    Returns:
        The run.

    """
    return MeasurementRun(
        machine=machine_description(),
        processing_paced=False,
        engine_version='1.0.0',
        pygame_version='2.5.8',
        python_version='3.14.8',
        measured_at='2026-10-21T12:00:00+00:00',
        rebaselined_from='old.jsonl.gz',
        hash_scheme=CONTENT_HASH_SCHEME,
    )


def rebaseline_session(
    *,
    recording_path: Path,
    new_path: Path,
    mocker,
    action: Callable[[], None] | None = None,
    action_frame: int = 1,
) -> object:
    """Rebaseline the scripted session (``--rebaseline NEW --headless``) through the engine.

    Returns:
        The status the run exited with.

    """
    with pytest.raises(SystemExit) as exit_info:
        replay_session_with_arguments(
            recording_path=recording_path,
            mocker=mocker,
            arguments=('--rebaseline', str(new_path), '--headless'),
            action=action,
            action_frame=action_frame,
        )
    return exit_info.value.code


class FakeProcessingClock:
    """Stands in for the scene manager's ``measured_seconds``: each reading ``step`` later."""

    def __init__(self, *, step: float) -> None:
        """Start at 0.

        Args:
            step: Seconds between readings.

        """
        self.step = step
        self.now = 0.0

    def __call__(self) -> float:
        """Return the next reading.

        Returns:
            Seconds.

        """
        self.now += self.step
        return self.now


def with_processing_step(mocker, *, step: float) -> None:
    """Make every measured processing time a fixed multiple of ``step`` (record and replay)."""
    mocker.patch('glitchygames.clock.measured_seconds', new=FakeProcessingClock(step=step))


def recorded_processing_times(*, path: Path) -> list[float | None]:
    """Return each recorded frame's newest processing time (None where it has none).

    Returns:
        The times, in frame order.

    """
    return [
        (frame.get(PROCESSING_SECONDS_FIELD) or [None])[0]
        for frame in read_trace_result(path=path).trace['frames']
    ]


# What an unpaced run with the default --timer-backend auto names: the fast backend, never measured
UNCALIBRATED_FAST_TIMER = PacingTimer(
    backend='fast', sleep_granularity_ns=DEFAULT_SLEEP_GRANULARITY_NS, sleep_model=None
)


class TestProcessingComparison:
    """--compare-processing: this machine's processing time against the recording's."""

    @pytest.mark.draws_frames
    def test_a_recording_holds_each_frames_processing_time_and_its_machine(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        times = recorded_processing_times(path=recording_path)
        assert times
        assert all(isinstance(seconds, float) and seconds >= 0.0 for seconds in times)
        header = read_trace_result(path=recording_path).trace
        run = latest_measurement_run(header=header)
        assert run is not None
        assert run.machine == machine_description()
        # The harness runs uncapped (--target-fps 0): its frames are not paced
        assert header['options']['target_fps'] == 0.0
        assert run.processing_paced is False
        # Every run names its timer; nothing paced this one, so auto never measured
        assert run.pacing_timer == UNCALIBRATED_FAST_TIMER
        assert run.rebaselined_from is None
        # The engine's commit (glitchygames/build_info.py): from git when the imported engine is
        # the checkout's source, from the build stamp nox's test session installs it with
        assert run.source_revision == engine_source_revision()
        assert run.source_revision is not None
        assert run.source_revision.source is (
            RevisionSource.GIT_CHECKOUT
            if imported_engine_is_the_checkouts()
            else RevisionSource.BUILD_STAMP
        )
        # The game's revision beside it (glitchygames/replay/tools/identity.py): the harness's
        # game is in this checkout's tests package, so it names the engine's commit
        assert run.game_source_revision is not None
        assert run.game_source_revision.source is RevisionSource.GIT_CHECKOUT
        assert run.game_source_revision.commit == run.source_revision.commit
        # The machine's state as the run started (glitchygames/machine_state.py)
        assert run.machine_state is not None
        assert run.machine_state == current_machine_state()

    @pytest.mark.draws_frames
    def test_a_run_with_a_target_fps_says_its_frames_are_paced(self, mocker, tmp_path):
        recording_path = record_session(
            tmp_path=tmp_path, mocker=mocker, extra_arguments=('--target-fps', '60')
        )
        run = latest_measurement_run(header=read_trace_result(path=recording_path).trace)
        assert run is not None
        assert run.processing_paced is True
        # The default --timer-backend auto: a FastTimer with this machine's sleep model
        assert run.pacing_timer is not None
        assert run.pacing_timer.backend == 'fast'
        assert run.pacing_timer.sleep_granularity_ns == DEFAULT_SLEEP_GRANULARITY_NS
        assert run.pacing_timer.sleep_model is not None

    @pytest.mark.draws_frames
    def test_a_paced_game_calibrates_its_timer_as_it_starts(self, mocker, tmp_path):
        """Measured at engine start, before the first frame, so no frame pays for it."""
        measure = mocker.patch(
            'glitchygames.timing.measure_sleep_model',
            return_value=SleepModel(constant_ns=0, fraction=0.25),
        )
        record_session(tmp_path=tmp_path, mocker=mocker, extra_arguments=('--target-fps', '60'))
        # On the engine timer's own counter and sleep: its defaults (None), the raw ones
        # (glitchygames/clock.py) looked up when called
        measure.assert_called_once_with(read_counter_ns=None, sleep=None)

    @pytest.mark.draws_frames
    def test_an_uncapped_run_and_a_replay_never_measure_the_sleep_model(self, mocker, tmp_path):
        """Nothing paces them, so calibrating would only delay their start."""
        recording_path = record_session(
            tmp_path=tmp_path, mocker=mocker, extra_arguments=('--target-fps', '60')
        )
        measure = mocker.patch('glitchygames.timing.measure_sleep_model')
        record_session(tmp_path=tmp_path / 'uncapped', mocker=mocker)
        with pytest.raises(SystemExit):
            replay_session_with_arguments(
                recording_path=recording_path, mocker=mocker, arguments=('--headless',)
            )
        measure.assert_not_called()

    @pytest.mark.draws_frames
    def test_the_comparison_is_reported_after_the_replay(self, mocker, tmp_path, capsys):
        with_processing_step(mocker, step=0.001)
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        capsys.readouterr()
        with_processing_step(mocker, step=0.002)
        with pytest.raises(SystemExit) as exit_info:
            replay_session_with_arguments(
                recording_path=recording_path,
                mocker=mocker,
                arguments=('--headless', '--compare-processing'),
            )
        assert exit_info.value.code == ExitCode.SUCCESS
        report_line, processing_line = capsys.readouterr().out.splitlines()[-2:]
        assert report_line.startswith('Replay matched')
        assert processing_line.startswith('Processing: the replay took ')
        assert 'longer than the recording' in processing_line

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        ('replay_step', 'exit_code'),
        [(0.002, ExitCode.PROCESSING_SLOWER), (0.0005, ExitCode.SUCCESS)],
        ids=['slower', 'faster'],
    )
    def test_the_allowed_slowdown_is_a_check(self, mocker, tmp_path, replay_step, exit_code):
        with_processing_step(mocker, step=0.001)
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        with_processing_step(mocker, step=replay_step)
        with pytest.raises(SystemExit) as exit_info:
            replay_session_with_arguments(
                recording_path=recording_path,
                mocker=mocker,
                arguments=('--headless', '--max-processing-slowdown', '10'),
            )
        assert exit_info.value.code == exit_code

    @pytest.mark.draws_frames
    def test_a_divergence_still_exits_diverged(self, mocker, tmp_path):
        with_processing_step(mocker, step=0.001)
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        tamper_first_sprite_rect(recording_path=recording_path, frame_number=3)
        with_processing_step(mocker, step=0.002)
        with pytest.raises(SystemExit) as exit_info:
            replay_session_with_arguments(
                recording_path=recording_path,
                mocker=mocker,
                arguments=('--headless', '--max-processing-slowdown', '10'),
            )
        assert exit_info.value.code == ExitCode.REPLAY_DIVERGED

    @pytest.mark.draws_frames
    def test_a_recording_without_processing_times_cannot_be_checked(self, mocker, tmp_path, capsys):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)

        def drop_processing_times(trace: dict[str, Any]) -> None:
            for frame in trace['frames']:
                frame.pop(PROCESSING_SECONDS_FIELD, None)

        rewrite_recording(recording_path=recording_path, change=drop_processing_times)
        capsys.readouterr()
        with pytest.raises(SystemExit) as exit_info:
            replay_session_with_arguments(
                recording_path=recording_path,
                mocker=mocker,
                arguments=('--headless', '--max-processing-slowdown', '10'),
            )
        assert exit_info.value.code == ExitCode.UNUSABLE_INPUT
        assert 'Processing: nothing to compare' in capsys.readouterr().out

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        ('arguments', 'message'),
        [
            (('--compare-processing',), '--compare-processing needs --headless'),
            (('--headless', '--compare-processing', '--audit'), 'not with --audit'),
            (
                ('--headless', '--compare-processing', '--rebaseline', '{new}'),
                'not with --rebaseline',
            ),
            (('--max-processing-slowdown', '5'), '--compare-processing needs --headless'),
        ],
    )
    @pytest.mark.expected_log('ERROR', 'game.engine', 'Cannot compare the processing times of')
    def test_unsound_comparisons_are_refused(self, mocker, tmp_path, caplog, arguments, message):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        new_path = tmp_path / 'rebaselined.jsonl.gz'
        filled_arguments = tuple(argument.format(new=new_path) for argument in arguments)
        with pytest.raises(SystemExit) as exit_info:
            replay_session_with_arguments(
                recording_path=recording_path, mocker=mocker, arguments=filled_arguments
            )
        assert exit_info.value.code == ExitCode.OPTIONS_REFUSED
        assert message in caplog.text
        assert not new_path.exists()

    @pytest.mark.draws_frames
    @pytest.mark.expected_log('WARNING', 'game.engine', 'is ignored without --replay-trace')
    @pytest.mark.parametrize(
        'arguments', [('--compare-processing',), ('--max-processing-slowdown', '5')]
    )
    def test_without_a_replay_the_options_are_ignored_with_a_warning(
        self, mocker, tmp_path, caplog, arguments
    ):
        record_session(tmp_path=tmp_path, mocker=mocker, extra_arguments=arguments)
        assert f'{arguments[0]} is ignored without --replay-trace' in caplog.text

    @pytest.mark.draws_frames
    def test_a_rebaseline_records_its_own_processing_times(self, mocker, tmp_path):
        """NEW's times are the current code's, measured as it ran, never OLD's copied over."""
        with_processing_step(mocker, step=0.001)
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        with_processing_step(mocker, step=0.003)
        new_path = tmp_path / 'rebaselined.jsonl.gz'
        rebaseline_session(recording_path=recording_path, new_path=new_path, mocker=mocker)
        old_times = recorded_processing_times(path=recording_path)
        new_times = recorded_processing_times(path=new_path)
        assert len(new_times) == len(old_times)
        assert sum(time or 0.0 for time in new_times) > sum(time or 0.0 for time in old_times)
        # Measured unpaced (a headless replay), as a later replay of NEW will be: a fair baseline
        new_run = latest_measurement_run(header=read_trace_result(path=new_path).trace)
        assert new_run is not None
        assert new_run.processing_paced is False
        assert new_run.pacing_timer == UNCALIBRATED_FAST_TIMER
        assert new_run.machine == machine_description()
        # Outside the project (a pytest directory): its file name only (stored_path)
        assert new_run.rebaselined_from == recording_path.name
        # OLD's run gets its summary now, from OLD's frames; NEW's own is computed when asked
        old_frames = read_trace_result(path=recording_path).trace['frames']
        new_trace = read_trace_result(path=new_path).trace
        old_run = new_trace[MEASUREMENT_RUNS_HEADER_FIELD][1]
        expected_old_summary = run_summary(
            frames=old_frames,
            run_index=0,
            budget_seconds=budget_seconds_for(header=new_trace),
            live_run=True,
        )
        assert expected_old_summary is not None
        assert expected_old_summary.frame_time is not None
        assert old_run['summary'] == expected_old_summary.model_dump(mode='json')
        assert new_trace[MEASUREMENT_RUNS_HEADER_FIELD][0]['summary'] is None
        summaries = recording_run_summaries(header=new_trace, frames=new_trace['frames'])
        assert summaries[1] == expected_old_summary
        assert summaries[0] is not None
        assert summaries[0].frame_time is None


class TestRebaselinedHeader:
    """NEW's header: one name for its source, no unreleased fields."""

    def test_rebaselined_header_names_the_source_one_way(self, tmp_path):
        """The run's rebaselined_from is the header's, however the path was written."""
        from glitchygames.replay.rebaseline import rebaseline_header

        written_path = f'{tmp_path}/./old.jsonl.gz'
        header = rebaseline_header(
            original_header={'random_seed': 5},
            original_path=Path(written_path),
            measurement_run=rebaseline_measurement_run().model_copy(
                update={'rebaselined_from': written_path}
            ),
            game_class=DepartureRecordedScene,
        )
        run = header[MEASUREMENT_RUNS_HEADER_FIELD][0]
        assert run['rebaselined_from'] == header['rebaselined_from']
        # Outside the project (a pytest directory): its file name only (stored_path)
        assert header['rebaselined_from'] == 'old.jsonl.gz'

    def test_a_rebaseline_names_this_processs_custom_event_types(self, tmp_path):
        """NEW records the replay's events in this process's ids, not OLD's (BUGS.md #211.1)."""
        from glitchygames.recording import (
            CUSTOM_EVENT_TYPES_HEADER_FIELD,
            custom_event_types_header,
        )
        from glitchygames.replay.rebaseline import rebaseline_header

        header = rebaseline_header(
            original_header={
                'random_seed': 5,
                CUSTOM_EVENT_TYPES_HEADER_FIELD: {'FPSEVENT': 40001},
            },
            original_path=tmp_path / 'old.jsonl.gz',
            measurement_run=rebaseline_measurement_run(),
            game_class=DepartureRecordedScene,
        )

        assert header[CUSTOM_EVENT_TYPES_HEADER_FIELD] == custom_event_types_header()

    def test_a_replay_serves_the_recorded_events_in_this_processs_ids(self, mocker):
        """decoded_replay_sources moves the frames' records before the sources read them."""
        from glitchygames.events import FPSEVENT
        from glitchygames.recording import CUSTOM_EVENT_TYPES_HEADER_FIELD, EVENT_BATCHES_FIELD
        from glitchygames.replay import driver

        made = mocker.patch.object(driver, 'ReplaySources')
        header = {'random_seed': 5, CUSTOM_EVENT_TYPES_HEADER_FIELD: {'FPSEVENT': 40001}}
        frames = [{EVENT_BATCHES_FIELD: [[{'type': 40001, 'attributes': {}}]]}]

        driver.decoded_replay_sources(header=header, frames=frames, format_version=3)

        served_frames = made.call_args.kwargs['frames']
        assert served_frames[0][EVENT_BATCHES_FIELD] == [[{'type': FPSEVENT, 'attributes': {}}]]

    def test_a_replay_refuses_malformed_custom_event_types(self):
        """The header's field is checked like the rest of it: a format error, not a crash."""
        from glitchygames.recording import CUSTOM_EVENT_TYPES_HEADER_FIELD
        from glitchygames.replay import driver

        with pytest.raises(TraceFormatError, match='custom_event_types must map'):
            driver.decoded_replay_sources(
                header={'random_seed': 5, CUSTOM_EVENT_TYPES_HEADER_FIELD: ['FPSEVENT']},
                frames=[],
                format_version=3,
            )

    def test_rebaselined_header_drops_the_unreleased_top_level_fields(self, tmp_path):
        """2026-10-20's unreleased format named the machine and pacing at the top level."""
        from glitchygames.replay.rebaseline import rebaseline_header

        header = rebaseline_header(
            original_header={'random_seed': 5, 'machine': 'old', 'processing_paced': True},
            original_path=tmp_path / 'old.jsonl.gz',
            measurement_run=rebaseline_measurement_run(),
            game_class=DepartureRecordedScene,
        )
        assert 'machine' not in header
        assert 'processing_paced' not in header

    def test_a_rebaseline_writes_the_current_games_logical_name(self, tmp_path):
        """NEW names the game that ran, not OLD's header: how old recordings are converted."""
        from glitchygames.replay.rebaseline import rebaseline_header

        game = stand_in_game(name='Game', module='paddleslap')
        header = rebaseline_header(
            original_header={'random_seed': 5, 'game_class': 'Game', 'game_module': 'old.module'},
            original_path=tmp_path / 'old.jsonl.gz',
            measurement_run=rebaseline_measurement_run(),
            game_class=game,
        )

        assert header['game'] == 'games.paddleslap:Game'
        assert header['game_module'] == 'paddleslap'


class TestARebaselinesPartialFile:
    """Where a rebaseline's frames go while it runs, and what NEW is when it ends."""

    @pytest.mark.draws_frames
    def test_a_rebaseline_streams_into_new_dot_partial_and_replaces_new_when_it_ends(
        self, mocker, tmp_path
    ):
        """The frames stream into ``NEW.partial``, never ``NEW.partial.partial``.

        NEW is as it was while the run goes on; when it ends, NEW is replaced through the one
        publish step and nothing is left.
        """
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        new_path = tmp_path / 'rebaselined.jsonl.gz'
        new_path.write_bytes(b'the old NEW')
        partial_path = new_path.with_name(new_path.name + '.partial')
        seen_during_the_run: list[object] = []

        def look_mid_run() -> None:
            seen_during_the_run.append((
                partial_path.is_file(),
                partial_path.with_name(partial_path.name + '.partial').exists(),
                new_path.read_bytes(),
            ))

        exit_status = rebaseline_session(
            recording_path=recording_path, new_path=new_path, mocker=mocker, action=look_mid_run
        )

        assert exit_status == ExitCode.SUCCESS
        assert seen_during_the_run == [(True, False, b'the old NEW')]
        assert read_trace_result(path=new_path).is_complete
        assert sorted(entry.name for entry in tmp_path.glob('*.partial')) == []

    @pytest.mark.draws_frames
    @pytest.mark.expected_log('WARNING', 'game.replay.rebaseline', 'ended early')
    @pytest.mark.expected_log('ERROR', 'game.engine', 'Runtime error during game execution')
    @pytest.mark.expected_log('ERROR', 'game.engine', 'To report this')
    def test_a_rebaseline_that_ends_early_leaves_the_old_new_and_no_partial_file(
        self, mocker, tmp_path, capsys
    ):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        new_path = tmp_path / 'rebaselined.jsonl.gz'
        new_path.write_bytes(b'the old NEW')

        def crash() -> None:
            message = 'the game broke'
            raise RuntimeError(message)

        exit_status = rebaseline_session(
            recording_path=recording_path, new_path=new_path, mocker=mocker, action=crash
        )

        assert exit_status == ExitCode.INTERNAL_ERROR
        assert new_path.read_bytes() == b'the old NEW'
        assert not list(tmp_path.glob('*.partial'))
        assert f'{new_path} was not written' in capsys.readouterr().out

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        ('ending', 'expected_status'),
        [
            (KeyboardInterrupt(), ExitCode.INTERRUPTED),
            (SystemExit(ExitCode.TERMINATED), ExitCode.TERMINATED),
            (SystemExit(1), 1),
            (
                RecordingWriteError(path=Path('x'), cause=OSError(errno.ENOSPC, 'No space left')),
                ExitCode.CANNOT_WRITE_OUTPUT,
            ),
        ],
        ids=['ctrl-c', 'sigterm', 'sys-exit-1', 'recording-write-error'],
    )
    @pytest.mark.expected_log('WARNING', 'game.replay.rebaseline', 'ended early')
    def test_a_rebaseline_cut_short_any_way_leaves_the_old_new_and_no_partial_file(
        self, mocker, tmp_path, ending, expected_status
    ):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        new_path = tmp_path / 'rebaselined.jsonl.gz'
        new_path.write_bytes(b'the old NEW')

        def end_the_run() -> None:
            raise ending

        exit_status = rebaseline_session(
            recording_path=recording_path, new_path=new_path, mocker=mocker, action=end_the_run
        )

        assert exit_status == expected_status
        assert new_path.read_bytes() == b'the old NEW'
        assert not list(tmp_path.glob('*.partial'))

    @pytest.mark.draws_frames
    def test_a_read_only_new_in_a_writable_folder_is_replaced(self, mocker, tmp_path):
        """The rename needs the folder's permission only: the check does not open NEW."""
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        new_path = tmp_path / 'rebaselined.jsonl.gz'
        new_path.write_bytes(b'the old NEW')
        new_path.chmod(0o444)

        exit_status = rebaseline_session(
            recording_path=recording_path, new_path=new_path, mocker=mocker
        )

        assert exit_status == ExitCode.SUCCESS
        assert read_trace_result(path=new_path).is_complete
        assert not list(tmp_path.glob('*.partial'))

    @pytest.mark.expected_log('ERROR', 'game.engine', 'Cannot write --rebaseline')
    @pytest.mark.draws_frames
    def test_a_new_that_is_a_directory_is_refused_before_the_run(self, mocker, tmp_path, caplog):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        new_path = tmp_path / 'rebaselined.jsonl.gz'
        new_path.mkdir()

        exit_status = rebaseline_session(
            recording_path=recording_path, new_path=new_path, mocker=mocker
        )

        assert exit_status == ExitCode.CANNOT_WRITE_OUTPUT
        assert f'{new_path} is a directory' in caplog.text
        assert not list(tmp_path.glob('*.partial'))

    @pytest.mark.expected_log('ERROR', 'game.recording', 'could not be written')
    @pytest.mark.draws_frames
    def test_a_failed_final_move_leaves_the_old_new_and_no_partial_file(
        self, mocker, tmp_path, capsys
    ):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        new_path = tmp_path / 'rebaselined.jsonl.gz'
        new_path.write_bytes(b'the old NEW')
        mocker.patch.object(
            tracing_module, 'publish_aside', side_effect=OSError(errno.EIO, 'Input/output error')
        )

        exit_status = rebaseline_session(
            recording_path=recording_path, new_path=new_path, mocker=mocker
        )

        assert exit_status == ExitCode.CANNOT_WRITE_OUTPUT
        assert new_path.read_bytes() == b'the old NEW'
        assert not list(tmp_path.glob('*.partial'))
        assert f'{new_path} could not be written' in capsys.readouterr().out


class TestRebaselineHistory:
    """Each rebaseline puts its run in front: frames' histories and the header's runs align."""

    def rebaselined(self, *, mocker, tmp_path, source: Path, name: str) -> Path:
        """Rebaseline ``source`` to ``tmp_path / name`` and return it (exit SUCCESS expected).

        Returns:
            NEW's path.

        """
        new_path = tmp_path / name
        exit_status = rebaseline_session(recording_path=source, new_path=new_path, mocker=mocker)
        assert exit_status == ExitCode.SUCCESS
        return new_path

    @pytest.mark.draws_frames
    def test_two_rebaselines_stack_three_aligned_runs(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        first = self.rebaselined(
            mocker=mocker, tmp_path=tmp_path, source=recording_path, name='a.jsonl.gz'
        )
        second = self.rebaselined(mocker=mocker, tmp_path=tmp_path, source=first, name='b.jsonl.gz')
        trace = read_trace_result(path=second).trace
        runs = trace[MEASUREMENT_RUNS_HEADER_FIELD]
        # Outside the project (a pytest directory): file names only (stored_path)
        assert [run['rebaselined_from'] for run in runs] == [first.name, recording_path.name, None]
        for frame in trace['frames']:
            assert len(frame[CONTENT_HASH_FIELD]) == 3
            assert len(frame[PROCESSING_SECONDS_FIELD]) == 3
            # Unchanged code: every run's hash is the same
            assert len(set(frame[CONTENT_HASH_FIELD])) == 1
        assert recording_content_hash(frames=trace['frames'], run_index=0) == (
            recording_content_hash(frames=trace['frames'], run_index=2)
        )

    @pytest.mark.draws_frames
    def test_a_recording_from_before_histories_starts_one(self, mocker, tmp_path):
        """Today's golden fixtures: no histories and no runs; NEW gets one of each, aligned."""
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)

        def forget_the_history(trace: dict[str, Any]) -> None:
            trace.pop(MEASUREMENT_RUNS_HEADER_FIELD, None)
            for frame in trace['frames']:
                for name in (CONTENT_HASH_FIELD, PROCESSING_SECONDS_FIELD):
                    frame.pop(name, None)

        rewrite_recording(recording_path=recording_path, change=forget_the_history)
        new_path = self.rebaselined(
            mocker=mocker, tmp_path=tmp_path, source=recording_path, name='a.jsonl.gz'
        )
        trace = read_trace_result(path=new_path).trace
        assert len(trace[MEASUREMENT_RUNS_HEADER_FIELD]) == 1
        assert all(len(frame[CONTENT_HASH_FIELD]) == 1 for frame in trace['frames'])
        assert all(len(frame[PROCESSING_SECONDS_FIELD]) == 1 for frame in trace['frames'])

    @pytest.mark.draws_frames
    def test_depths_tuned_apart_keep_the_indexes_aligned(self, mocker, tmp_path):
        mocker.patch.object(recording_history, 'PROCESSING_SECONDS_HISTORY_DEPTH', 3)
        mocker.patch.object(recording_history, 'CONTENT_HASH_HISTORY_DEPTH', 2)
        mocker.patch.object(recording_history, 'MEASUREMENT_RUNS_HISTORY_DEPTH', 1)
        path = record_session(tmp_path=tmp_path, mocker=mocker)
        for name in ('a.jsonl.gz', 'b.jsonl.gz', 'c.jsonl.gz'):
            path = self.rebaselined(mocker=mocker, tmp_path=tmp_path, source=path, name=name)
        trace = read_trace_result(path=path).trace
        assert len(trace[MEASUREMENT_RUNS_HEADER_FIELD]) == 1
        frame = trace['frames'][0]
        assert len(frame[PROCESSING_SECONDS_FIELD]) == 3
        assert len(frame[CONTENT_HASH_FIELD]) == 2
        # Index 0 is the newest run everywhere, and index 1 the run before: b's newest entries
        # Outside the project (a pytest directory): its file name only (stored_path)
        assert trace[MEASUREMENT_RUNS_HEADER_FIELD][0]['rebaselined_from'] == 'b.jsonl.gz'
        before = read_trace_result(path=tmp_path / 'b.jsonl.gz').trace['frames']
        for frame, frame_before in zip(trace['frames'], before, strict=True):
            assert frame[PROCESSING_SECONDS_FIELD][1] == frame_before[PROCESSING_SECONDS_FIELD][0]
            assert frame[CONTENT_HASH_FIELD][1] == frame_before[CONTENT_HASH_FIELD][0]

    @pytest.mark.draws_frames
    def test_changed_behaviour_changes_exactly_the_frames_it_touched(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)

        def move_the_marker() -> None:
            # The current code draws the departure scene's marker elsewhere from this frame on
            scene = SceneManager().active_scene
            assert isinstance(scene, DepartureRecordedScene)
            scene.marker.rect.y = 99

        rebaseline_session(
            recording_path=recording_path,
            new_path=tmp_path / 'changed.jsonl.gz',
            mocker=mocker,
            action=move_the_marker,
            action_frame=ACTION_FRAME,
        )
        frames = read_trace_result(path=tmp_path / 'changed.jsonl.gz').trace['frames']
        changed = [
            index
            for index, frame in enumerate(frames)
            if frame[CONTENT_HASH_FIELD][0] != frame[CONTENT_HASH_FIELD][1]
        ]
        old_frames = read_trace_result(path=recording_path).trace['frames']
        drawn_differently = [
            index
            for index, (old_frame, new_frame) in enumerate(zip(old_frames, frames, strict=True))
            if old_frame['sprites'] != new_frame['sprites']
        ]
        assert changed[0] == ACTION_FRAME
        # Exactly the frames drawn differently, and no others
        assert changed == drawn_differently

    @pytest.mark.expected_log(
        'WARNING', 'game.replay.rebaseline', 'The rebaseline lost recorded input: ended at frame'
    )
    @pytest.mark.draws_frames
    def test_a_rebaseline_that_ends_early_stacks_only_the_frames_it_ran(self, mocker, tmp_path):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        new_path = tmp_path / 'short.jsonl.gz'
        rebaseline_session(
            recording_path=recording_path,
            new_path=new_path,
            mocker=mocker,
            action=lambda: SceneManager().quit_game(),
            action_frame=1,
        )
        old_frames = read_trace_result(path=recording_path).trace['frames']
        new_frames = read_trace_result(path=new_path).trace['frames']
        assert len(new_frames) < len(old_frames)
        assert all(len(frame[CONTENT_HASH_FIELD]) == 2 for frame in new_frames)
        assert recording_content_hash(frames=new_frames, run_index=1) != recording_content_hash(
            frames=old_frames
        )
        # The file says how long the run before was (its newest run's count is the file's)
        runs = read_trace_result(path=new_path).trace[MEASUREMENT_RUNS_HEADER_FIELD]
        assert runs[1]['frame_count'] == len(old_frames)
        assert runs[0]['frame_count'] is None


class TestRebaselineEndedByTheGamesOwnExit:
    """A game's own sys.exit during --rebaseline: success ends it early, failure writes nothing."""

    @pytest.mark.expected_log(
        'WARNING', 'game.replay.rebaseline', 'The rebaseline lost recorded input: ended at frame'
    )
    @pytest.mark.draws_frames
    @pytest.mark.parametrize('exit_status', [0, None])
    def test_a_games_own_successful_exit_ends_the_rebaseline_early(
        self, mocker, tmp_path, capsys, exit_status
    ):
        """Like quit_game(): NEW holds the frames that ran, and the lost input is reported."""

        def exit_successfully() -> None:
            raise SystemExit(exit_status)

        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        frame_count = len(read_trace_result(path=recording_path).trace['frames'])
        new_path = tmp_path / 'rebaselined.jsonl.gz'
        exit_status_seen = rebaseline_session(
            recording_path=recording_path,
            new_path=new_path,
            mocker=mocker,
            action=exit_successfully,
            action_frame=ACTION_FRAME,
        )
        assert exit_status_seen == ExitCode.REBASELINE_INPUT_LOST
        assert not new_path.with_name(new_path.name + '.partial').exists()
        new_frame_count = len(read_trace_result(path=new_path).trace['frames'])
        # The frames before the one the game left part way through
        assert new_frame_count == ACTION_FRAME
        output = capsys.readouterr().out
        assert f'; ended at frame {new_frame_count} of {frame_count}' in output
        # NEW replays clean on the code that exits there: it ends before the exit is reached
        engine = replay_session(
            recording_path=new_path,
            mocker=mocker,
            action=exit_successfully,
            action_frame=ACTION_FRAME,
        )
        assert engine.replay_sources is not None
        assert engine.replay_sources.result.divergence is None
        assert engine.replay_sources.result.end_reason == 'end_of_recording'

    @pytest.mark.expected_log('WARNING', 'game.replay.rebaseline', 'The rebaseline ended early;')
    @pytest.mark.draws_frames
    def test_a_games_own_failing_exit_writes_nothing(self, mocker, tmp_path, capsys):
        """A failure status says the run did not succeed: it is kept, and NEW is not written."""

        def exit_with_failure() -> None:
            raise SystemExit(ExitCode.CANNOT_WRITE_OUTPUT)

        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        new_path = tmp_path / 'rebaselined.jsonl.gz'
        exit_status = rebaseline_session(
            recording_path=recording_path,
            new_path=new_path,
            mocker=mocker,
            action=exit_with_failure,
            action_frame=ACTION_FRAME,
        )
        assert exit_status == ExitCode.CANNOT_WRITE_OUTPUT
        assert not new_path.exists()
        assert f'{new_path} was not written' in capsys.readouterr().out


class TestRebaseline:
    """--replay-trace OLD --rebaseline NEW: OLD's inputs on the current code, written to NEW."""

    @pytest.mark.draws_frames
    def test_rebaseline_writes_a_recording_that_then_matches(self, mocker, tmp_path, capsys):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        tamper_first_sprite_rect(recording_path=recording_path, frame_number=3)
        new_path = tmp_path / 'rebaselined.jsonl.gz'
        exit_status = rebaseline_session(
            recording_path=recording_path, new_path=new_path, mocker=mocker
        )
        assert exit_status == ExitCode.SUCCESS
        output = capsys.readouterr().out
        frames = read_trace_result(path=recording_path).trace['frames']
        frame_count = len(frames)
        assert output.startswith(f'Rebaselined {frame_count} frames to {new_path}: ')
        # Every tampered frame differs: those from frame 3 on that have a sprite to move
        tampered_frame_count = sum(1 for frame in frames[3:] if frame['sprites'])
        assert f'{tampered_frame_count} frames differ (first at 3: sprite ' in output
        assert 'sprites affected: ' in output
        assert not new_path.with_name(new_path.name + '.partial').exists()
        engine = replay_session(recording_path=new_path, mocker=mocker)
        assert engine.replay_sources is not None
        assert engine.replay_sources.result.divergence is None
        assert engine.replay_sources.result.end_reason == 'end_of_recording'

    @pytest.mark.draws_frames
    def test_an_unchanged_recording_rebaselines_to_the_same_frames(self, mocker, tmp_path, capsys):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        new_path = tmp_path / 'rebaselined.jsonl.gz'
        exit_status = rebaseline_session(
            recording_path=recording_path, new_path=new_path, mocker=mocker
        )
        assert exit_status == ExitCode.SUCCESS
        assert capsys.readouterr().out.rstrip().endswith(': no frames differ')
        old_trace = read_trace_result(path=recording_path).trace
        new_trace = read_trace_result(path=new_path).trace

        # Same inputs (batches with their origins, dt, input changes, control events), sprites
        # and scene starts (the replayed code captures its own, frame 0's included); only the
        # measurements differ: NEW holds this run's own in front of OLD's (recording_history.py)
        def without_measurements(frames: list[dict[str, Any]]) -> list[dict[str, Any]]:
            return [
                {
                    name: value
                    for name, value in frame.items()
                    if name not in MEASUREMENT_FRAME_FIELDS
                }
                for frame in frames
            ]

        assert without_measurements(new_trace['frames']) == without_measurements(
            old_trace['frames']
        )
        # Unchanged behaviour: this run's hash equals OLD's, now one entry deeper
        assert all(
            frame[CONTENT_HASH_FIELD][0] == frame[CONTENT_HASH_FIELD][1]
            for frame in new_trace['frames']
        )
        assert SCENE_START_FIELD in new_trace['frames'][0]
        # Outside the project (a pytest directory): its file name only (stored_path)
        assert new_trace['rebaselined_from'] == recording_path.name
        for field_name in ('random_seed', 'recorded_at', 'options', 'saves', 'devices'):
            assert new_trace[field_name] == old_trace[field_name]

    def test_rebaselined_header_keeps_the_seed_and_names_the_original(self, tmp_path):
        from glitchygames.replay.rebaseline import rebaseline_header

        header = rebaseline_header(
            original_header={'random_seed': 5, 'engine_version': 'old'},
            original_path=tmp_path / 'old.jsonl.gz',
            measurement_run=rebaseline_measurement_run(),
            game_class=DepartureRecordedScene,
        )
        assert header['random_seed'] == 5
        assert header[MEASUREMENT_RUNS_HEADER_FIELD] == [
            {
                **rebaseline_measurement_run().to_json(),
                # Outside the project (a pytest directory): its file name only (stored_path)
                'rebaselined_from': 'old.jsonl.gz',
            }
        ]

        assert header['rebaselined_from'] == 'old.jsonl.gz'
        assert header['engine_version'] == importlib.metadata.version('glitchygames')
        assert 'source_truncated' not in header

    def test_a_rebaselined_header_marks_a_cut_off_source_and_drops_the_v2_marker(self, tmp_path):
        from glitchygames.replay.rebaseline import rebaseline_header

        header = rebaseline_header(
            original_header={'random_seed': 5, 'input_capture_format_version': 2},
            original_path=tmp_path / 'old.jsonl.gz',
            measurement_run=rebaseline_measurement_run(),
            game_class=DepartureRecordedScene,
            original_recording=RecordedFrames(frames=[], is_truncated=True),
        )
        assert header['source_truncated'] is True
        # The new recording captures polled input and markers itself (format 3)
        assert 'input_capture_format_version' not in header

    @pytest.mark.draws_frames
    def test_rebaseline_keeps_internal_origins_and_late_saves(self, mocker, tmp_path):
        from glitchygames.state.sandbox import open_saves

        save_directory = tmp_path / 'saves'
        mocker.patch(
            'glitchygames.state.manager.get_save_directory',
            side_effect=lambda app_name: save_directory / app_name,
        )

        def post_and_save() -> None:
            post_event(pygame.event.Event(pygame.USEREVENT + 43, {}))
            open_saves(app_name='rebaseline-late').save('slot', {'value': 1})

        recording_path = record_session(
            tmp_path=tmp_path, mocker=mocker, action=post_and_save, action_frame=1
        )
        new_path = tmp_path / 'rebaselined.jsonl.gz'
        exit_status = rebaseline_session(
            recording_path=recording_path,
            new_path=new_path,
            mocker=mocker,
            action=post_and_save,
            action_frame=1,
        )
        assert exit_status == ExitCode.SUCCESS
        old_frames = read_trace_result(path=recording_path).trace['frames']
        new_frames = read_trace_result(path=new_path).trace['frames']
        assert old_frames[1].get('saves_opened') is not None
        assert new_frames[1].get('saves_opened') == old_frames[1].get('saves_opened')

        def posted_origins(frames: list[dict[str, Any]]) -> list[tuple[int, str]]:
            return [
                (frame_index, record['origin'])
                for frame_index, frame in enumerate(frames)
                for batch in frame['event_batches']
                for record in batch
                if record['type'] == pygame.USEREVENT + 43
            ]

        # Posted by the action in frame 1, before that frame's pump
        assert posted_origins(old_frames) == [(1, 'internal')]
        assert posted_origins(new_frames) == [(1, 'internal')]
        engine = replay_session(
            recording_path=new_path, mocker=mocker, action=post_and_save, action_frame=1
        )
        assert engine.replay_sources is not None
        assert engine.replay_sources.result.divergence is None

    @pytest.mark.expected_log(
        'ERROR', 'game.engine', "Runtime error during game execution @ scene 'Departure"
    )
    @pytest.mark.expected_log(
        'ERROR',
        'game.engine',
        'To report this, run the game again with --log-level info and include t',
    )
    @pytest.mark.expected_log('WARNING', 'game.replay.rebaseline', 'The rebaseline ended early;')
    @pytest.mark.draws_frames
    def test_a_crashed_rebaseline_writes_nothing(self, mocker, tmp_path, capsys):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        new_path = tmp_path / 'rebaselined.jsonl.gz'

        def crash() -> None:
            message = 'the game broke'
            raise RuntimeError(message)

        exit_status = rebaseline_session(
            recording_path=recording_path, new_path=new_path, mocker=mocker, action=crash
        )
        assert exit_status == ExitCode.INTERNAL_ERROR
        assert not new_path.exists()
        assert not new_path.with_name(new_path.name + '.partial').exists()
        output = capsys.readouterr().out
        assert 'Replay stopped at frame 1' in output
        assert f'{new_path} was not written' in output

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        ('arguments', 'message'),
        [
            (('--rebaseline', '{new}'), 'needs --headless'),
            (('--rebaseline', '{old}', '--headless'), 'would overwrite the recording'),
            (
                ('--rebaseline', '{new}', '--headless', '--record-trace', '{other}'),
                'not with --record-trace',
            ),
            (('--rebaseline', '{new}', '--headless', '--audit'), 'not with --audit'),
            (
                ('--rebaseline', '{new}', '--headless', '--replay-fps', 'real'),
                'not with --replay-fps real',
            ),
            (
                ('--rebaseline', '{new}', '--headless', '--replay-digest', '{other}'),
                'not with --replay-digest',
            ),
        ],
    )
    @pytest.mark.expected_log('ERROR', 'game.engine', 'Cannot rebaseline')
    def test_an_unsound_rebaseline_is_refused(self, mocker, tmp_path, caplog, arguments, message):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        recording_bytes = recording_path.read_bytes()
        new_path = tmp_path / 'rebaselined.jsonl.gz'
        other_path = tmp_path / 'other.jsonl.gz'
        filled_arguments = tuple(
            argument.format(new=new_path, old=recording_path, other=other_path)
            for argument in arguments
        )
        with pytest.raises(SystemExit) as exit_info:
            replay_session_with_arguments(
                recording_path=recording_path, mocker=mocker, arguments=filled_arguments
            )
        assert exit_info.value.code == ExitCode.OPTIONS_REFUSED
        assert message in caplog.text
        assert not new_path.exists()
        assert not other_path.exists()
        assert recording_path.read_bytes() == recording_bytes

    @pytest.mark.expected_log(
        'ERROR', 'game.engine', '--rebaseline needs --replay-trace OLD: the recording to rebaseline'
    )
    def test_rebaseline_needs_a_recording_to_replay(self, mocker, tmp_path, caplog):
        new_path = tmp_path / 'rebaselined.jsonl.gz'
        with engine_run_environment(mocker), pytest.raises(SystemExit) as exit_info:
            run_engine('--rebaseline', str(new_path), '--headless')
        assert exit_info.value.code == ExitCode.OPTIONS_REFUSED
        assert '--rebaseline needs --replay-trace' in caplog.text
        assert not new_path.exists()

    @pytest.mark.expected_log('ERROR', 'game.engine', 'Cannot replay')
    def test_an_unusable_recording_is_refused(self, mocker, tmp_path):
        recording_path = tmp_path / 'not-a-recording.jsonl.gz'
        recording_path.write_text('nonsense', encoding='utf-8')
        new_path = tmp_path / 'rebaselined.jsonl.gz'
        exit_status = rebaseline_session(
            recording_path=recording_path, new_path=new_path, mocker=mocker
        )
        assert exit_status == ExitCode.UNUSABLE_INPUT
        assert not new_path.exists()

    def test_a_replay_that_does_not_stop_compares_every_frame(self):
        frames = [{**recorded_frame(frame_number=index), 'scene': 'Recorded'} for index in range(3)]
        sources = minimal_sources(
            frames=frames, options=ReplayOptions(headless=True, stop_on_divergence=False)
        )
        for frame_number in range(3):
            sources.end_frame(frame_number=frame_number, dt=0.25, scene=None, control_events=[])
            assert not sources.stop_requested or frame_number == 2
        result = sources.result
        assert result.frames_replayed == 3
        assert result.differing_frame_count == 3
        assert result.divergence is not None
        assert result.divergence.frame_number == 0
        assert result.divergence.kind == SCENE_DIVERGENCE
        assert result.end_reason == 'end_of_recording'

    def test_a_run_that_ends_early_keeps_the_first_divergence(self):
        frames = [
            {**recorded_frame(frame_number=0), 'scene': 'Recorded'},
            recorded_frame(frame_number=1),
            recorded_frame(frame_number=2),
        ]
        sources = minimal_sources(
            frames=frames, options=ReplayOptions(headless=True, stop_on_divergence=False)
        )
        sources.end_frame(frame_number=0, dt=0.25, scene=None, control_events=[])
        sources.finish_run()
        divergence = sources.result.divergence
        assert divergence is not None
        assert divergence.kind == SCENE_DIVERGENCE
        assert sources.result.end_reason == 'diverged'

    def test_every_differing_sprite_of_a_frame_is_named(self):
        recorded = {
            'scene': 'Game',
            'sprites': [
                {'id': 'Ball#1', 'rect': [0, 0, 4, 4], 'visible': True},
                {'id': 'Ball#2', 'rect': [8, 0, 4, 4], 'visible': True},
                {'id': 'Paddle#1', 'rect': [0, 9, 4, 4], 'visible': True},
            ],
        }
        replayed = {
            'scene': 'Game',
            'sprites': [
                {'id': 'Ball#1', 'rect': [0, 1, 4, 4], 'visible': True},
                {'id': 'Paddle#1', 'rect': [0, 9, 4, 4], 'visible': False},
                {'id': 'Spark#1', 'rect': [3, 3, 1, 1], 'visible': True},
            ],
        }
        assert driver_module.differing_sprite_ids(recorded=recorded, replayed=replayed) == [
            'Ball#1',
            'Ball#2',
            'Paddle#1',
            'Spark#1',
        ]

    def test_the_summary_describes_what_changed(self, tmp_path):
        from glitchygames.replay.rebaseline import RebaselineSummary

        new_path = tmp_path / 'new.jsonl.gz'
        divergence = Divergence(
            frame_number=6120,
            kind=SPRITE_DIVERGENCE,
            subject='Ball#2',
            field='rect',
            expected=[412, 300, 16, 16],
            actual=[412, 301, 16, 16],
        )
        summary = RebaselineSummary(
            path=new_path,
            first_divergence=divergence,
            frames_differing=412,
            sprites_affected=['Ball#2', 'Ball#3'],
            frames_replayed=9800,
            frames_recorded=9800,
            undelivered_input_count=0,
            first_undelivered_input_frame=None,
        )
        assert summary.describe() == (
            f'Rebaselined 9800 frames to {new_path}: 412 frames differ (first at 6120: sprite '
            'Ball#2 rect expected [412, 300, 16, 16], got [412, 301, 16, 16]); sprites '
            'affected: Ball#2, Ball#3'
        )
        one_frame = summary.model_copy(update={'frames_differing': 1})
        assert '1 frame differs (first at 6120' in one_frame.describe()
        unchanged = RebaselineSummary(
            path=new_path,
            first_divergence=None,
            frames_differing=0,
            sprites_affected=[],
            frames_replayed=9800,
            frames_recorded=9800,
            undelivered_input_count=0,
            first_undelivered_input_frame=None,
        )
        assert unchanged.describe() == f'Rebaselined 9800 frames to {new_path}: no frames differ'
        ended_early = RebaselineSummary(
            path=new_path,
            first_divergence=Divergence(
                frame_number=7,
                kind=LENGTH_DIVERGENCE,
                subject='recording',
                field='frames',
                expected=10,
                actual=7,
            ),
            frames_differing=0,
            sprites_affected=[],
            frames_replayed=7,
            frames_recorded=7,
            undelivered_input_count=0,
            first_undelivered_input_frame=None,
        )
        assert ended_early.describe() == (
            f'Rebaselined 7 frames to {new_path}: the run differs (at 7: length recording '
            'frames expected 10, got 7)'
        )
        assert type(summary).model_config.get('frozen') is True

    @pytest.mark.expected_log('ERROR', 'game.engine', 'Cannot rebaseline')
    @pytest.mark.draws_frames
    def test_a_partial_file_that_is_the_recording_is_refused(self, mocker, tmp_path, caplog):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        new_path = tmp_path / 'x.jsonl.gz'
        old_path = tmp_path / 'x.jsonl.gz.partial'
        recording_path.rename(old_path)
        recording_bytes = old_path.read_bytes()
        exit_status = rebaseline_session(recording_path=old_path, new_path=new_path, mocker=mocker)
        assert exit_status == ExitCode.OPTIONS_REFUSED
        assert 'its partial file' in caplog.text
        assert old_path.read_bytes() == recording_bytes
        assert not new_path.exists()

    @pytest.mark.expected_log('ERROR', 'game.engine', 'Cannot write --rebaseline')
    @pytest.mark.draws_frames
    def test_an_unwritable_new_recording_is_refused_before_the_run(
        self, mocker, tmp_path, caplog, capsys
    ):
        """NEW's partial file cannot be made: CANNOT_WRITE_OUTPUT with one line, nothing run."""
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        not_a_directory = tmp_path / 'a-file'
        not_a_directory.write_text('', encoding='utf-8')
        new_path = not_a_directory / 'rebaselined.jsonl.gz'
        caplog.clear()
        exit_status = rebaseline_session(
            recording_path=recording_path, new_path=new_path, mocker=mocker
        )
        assert exit_status == ExitCode.CANNOT_WRITE_OUTPUT
        refusals = [record for record in caplog.records if 'Cannot write' in record.getMessage()]
        assert len(refusals) == 1
        assert refusals[0].exc_info is None
        assert '--rebaseline' in refusals[0].getMessage()
        # Refused before the replay ran: no report, no summary
        assert not capsys.readouterr().out

    @pytest.mark.expected_log(
        'WARNING', 'game.replay.rebaseline', 'The rebaseline lost recorded input'
    )
    @pytest.mark.draws_frames
    def test_recorded_input_the_run_never_pumped_is_reported(
        self, mocker, tmp_path, capsys, caplog
    ):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        frame_count = len(read_trace_result(path=recording_path).trace['frames'])

        def add_unpumped_batch(trace: dict[str, Any]) -> None:
            # A second batch in frame 2, which the run pumps once: its press is never served
            trace['frames'][2]['event_batches'].append([
                {
                    'type': pygame.KEYDOWN,
                    'name': 'KeyDown',
                    'origin': 'external',
                    'attributes': {'key': pygame.K_b, 'mod': 0, 'unicode': 'b', 'scancode': 5},
                }
            ])

        rewrite_recording(recording_path=recording_path, change=add_unpumped_batch)
        new_path = tmp_path / 'rebaselined.jsonl.gz'
        exit_status = rebaseline_session(
            recording_path=recording_path, new_path=new_path, mocker=mocker
        )
        # The rebaseline is still written, but a script sees the input it lost
        assert exit_status == ExitCode.REBASELINE_INPUT_LOST
        output = capsys.readouterr().out
        assert '; 1 recorded input event not delivered (first at frame 2)' in output
        assert 'ended at frame' not in output
        assert '1 recorded input event not delivered' in caplog.text
        assert len(read_trace_result(path=new_path).trace['frames']) == frame_count

    @pytest.mark.expected_log(
        'WARNING', 'game.replay.rebaseline', 'The rebaseline lost recorded input: ended at frame'
    )
    @pytest.mark.draws_frames
    def test_a_run_that_ends_before_the_recording_does_is_reported(
        self, mocker, tmp_path, capsys, caplog
    ):
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        frame_count = len(read_trace_result(path=recording_path).trace['frames'])
        new_path = tmp_path / 'rebaselined.jsonl.gz'
        exit_status = rebaseline_session(
            recording_path=recording_path,
            new_path=new_path,
            mocker=mocker,
            # The current code ends the game early
            action=lambda: SceneManager().quit_game(),
            action_frame=1,
        )
        assert exit_status == ExitCode.REBASELINE_INPUT_LOST
        output = capsys.readouterr().out
        new_frame_count = len(read_trace_result(path=new_path).trace['frames'])
        assert new_frame_count < frame_count
        assert f'; ended at frame {new_frame_count} of {frame_count}' in output
        assert f'ended at frame {new_frame_count} of {frame_count}' in caplog.text

    def test_the_report_history_ends_at_the_first_divergence(self):
        matching_frames = [recorded_frame(frame_number=index) for index in range(25)]
        differing_frames = [
            {**recorded_frame(frame_number=index), 'scene': 'Recorded'} for index in range(25, 40)
        ]
        sources = minimal_sources(
            frames=[*matching_frames, *differing_frames],
            options=ReplayOptions(headless=True, stop_on_divergence=False),
        )
        for frame_number in range(40):
            sources.end_frame(frame_number=frame_number, dt=0.25, scene=None, control_events=[])
        result = sources.result
        assert result.differing_frame_count == 15
        assert [frame_index for frame_index, _ in result.recorded_history] == list(range(5, 26))
        assert [frame_index for frame_index, _ in result.replayed_history] == list(range(5, 26))

    def test_the_summary_names_undelivered_input_and_an_early_end(self, tmp_path):
        from glitchygames.replay.rebaseline import RebaselineSummary

        new_path = tmp_path / 'new.jsonl.gz'
        summary = RebaselineSummary(
            path=new_path,
            first_divergence=None,
            frames_differing=0,
            sprites_affected=[],
            frames_replayed=500,
            frames_recorded=9800,
            undelivered_input_count=3,
            first_undelivered_input_frame=812,
        )
        assert summary.describe() == (
            f'Rebaselined 500 frames to {new_path}: no frames differ; 3 recorded input events '
            'not delivered (first at frame 812); ended at frame 500 of 9800'
        )


class TestAReplayInAStateItsCodeNeverReaches:
    """A replay that breaks its own invariants raises MissingValueError, never a refusal."""

    def test_the_error_is_not_a_refusal(self):
        assert not issubclass(MissingValueError, ReplayRefusedError)

    def test_every_step_that_needs_the_recorded_frame_names_its_absence(self):
        """A recording with no frame at the replay's position is named, not asserted."""
        sources = minimal_sources(frames=[])

        with pytest.raises(MissingValueError, match=r'^recorded frame 0 is missing$'):
            sources.control_events_for_frame(frame_number=0)
        with pytest.raises(MissingValueError, match=r'^recorded frame 0 is missing$'):
            sources.end_frame(frame_number=0, dt=0.0, scene=None, control_events=[])
        with pytest.raises(MissingValueError, match=r'^recorded frame 0 is missing$'):
            sources._merged_batch(live_internal_events=[])
        with pytest.raises(MissingValueError, match=r'^recorded frame 0 is missing$'):
            sources._resumed_frame_redelivered_events(live_internal_events=[])

    def test_a_frame_handed_to_a_missing_frame_sink_is_named(self):
        sources = minimal_sources(frames=[recorded_frame(frame_number=0)])
        surface = pygame.Surface((1, 1))

        with pytest.raises(MissingValueError, match=r"^the replay's frame sink is missing$"):
            sources._hand_frame_to_sink(surface=surface)

    def test_a_game_frame_that_shows_no_game_frame_is_named(self, mocker):
        sources = minimal_sources(frames=[recorded_frame(frame_number=0)])
        sources.frame_sink = mocker.Mock()
        mocker.patch.object(
            driver_module,
            'game_frame_clock',
            return_value=mocker.Mock(is_game_frame=True, shown_game_frame=None),
        )

        with pytest.raises(MissingValueError, match=r'^the shown game frame is missing$'):
            sources._hand_frame_to_sink(surface=pygame.Surface((1, 1)))


def test_a_digest_file_replaces_the_one_there_whole(tmp_path):
    """``--replay-digest`` over a file that is there replaces it, through a side file."""
    digest_path = tmp_path / 'digests.jsonl'
    digest_path.write_text('the old digests\n', encoding='utf-8')

    write_digest_file(path=digest_path, digests=['a', 'b'], divergence=None)

    assert read_digest_file(path=digest_path) == (['a', 'b'], None)
    assert sorted(entry.name for entry in tmp_path.iterdir()) == [digest_path.name]


def test_a_digest_write_that_fails_part_way_leaves_the_old_file_whole(tmp_path, mocker):
    """A failure while writing: the old digests keep their bytes, no side file is left."""
    digest_path = tmp_path / 'digests.jsonl'
    digest_path.write_text('the old digests\n', encoding='utf-8')

    def write_text_then_fail(target, text, encoding=None):
        # The disk fills after the file was opened for writing: whatever it names is cut short
        target.write_bytes(text.encode(encoding or 'utf-8')[:3])
        raise OSError(errno.ENOSPC, 'No space left')

    mocker.patch.object(Path, 'write_text', new=write_text_then_fail)

    with pytest.raises(OSError, match='No space left'):
        write_digest_file(path=digest_path, digests=['a'], divergence=None)

    assert digest_path.read_text(encoding='utf-8') == 'the old digests\n'
    assert sorted(entry.name for entry in tmp_path.iterdir()) == [digest_path.name]


@pytest.mark.expected_log('WARNING', 'game.replay', 'is cut off after')
@pytest.mark.draws_frames
def test_a_partial_file_a_killed_run_left_replays_to_its_cut_off(mocker, tmp_path, capsys):
    """``--replay-trace PATH.partial``: a cut-short recording replays to its cut-off, exit 65."""
    recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
    cut_off_after_frame(recording_path=recording_path, frame_number=2)
    partial_file = recording_path.with_name(recording_path.name + '.partial')
    recording_path.rename(partial_file)

    with pytest.raises(SystemExit) as exit_info:
        replay_session_with_arguments(
            recording_path=partial_file, mocker=mocker, arguments=('--headless',)
        )

    assert exit_info.value.code == ExitCode.UNUSABLE_INPUT
    assert capsys.readouterr().out == 'Replay ended early at frame 3: the recording is truncated\n'
