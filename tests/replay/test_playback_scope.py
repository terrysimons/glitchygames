"""The playback scope (glitchygames/replay/playback.py).

A rebuilt scene plays a recording on scoped sources while the live game waits untouched.
"""

from __future__ import annotations

import contextlib
import dataclasses
import gc
import logging
import random
import sys
from typing import TYPE_CHECKING, Any, ClassVar, Protocol, Self, override

import numpy as np
import pygame
import pytest

from glitchygames import logical_names
from glitchygames.audio.instrument import Instrument
from glitchygames.audio.live import take_unreleased_live_stream_reports
from glitchygames.audio.synth import mixer_sample_rate
from glitchygames.checks import required
from glitchygames.events import FPSEVENT, GAMEEVENT, SDL_ONLY_EVENT_TYPE_NAMES
from glitchygames.exit_codes import BUG_REPORT_HINT
from glitchygames.feature_flags import (
    FlagAnswers,
    FlagReason,
    FlagState,
    current_flag_answers,
    flag_state,
    option_name,
    replace_flag_answers,
)
from glitchygames.input import ActionMap
from glitchygames.input.devices import (
    JOYSTICK_COUNT_CALL,
    MIDI_INPUT_KIND,
    MidiPortInfo,
    ReplayDeviceRegistry,
    ReplayMidiInput,
)
from glitchygames.input.input_devices import InputMode
from glitchygames.input.state import IDLE_INPUT, current_input
from glitchygames.logical_names import logical_name
from glitchygames.randomness import random_stream
from glitchygames.recording import (
    EVENT_BATCHES_FIELD,
    EVENT_ORIGIN_FIELD,
    EVENT_TYPE_FIELD,
    EXTERNAL_ORIGIN,
    REDELIVERED_EVENTS_FIELD,
    SCENE_START_FIELD,
    event_to_record,
    post_event,
    post_input_event,
)
from glitchygames.replay.driver import DEFAULT_REPLAY_OPTIONS, ReplaySources
from glitchygames.replay.playback import (
    DEMO_PLAYBACK,
    INSTANT_PLAYBACK,
    PLAYBACK_EXIT_EVENT_TYPES,
    PLAYBACK_HELD_EVENT_TYPES,
    PLAYBACK_LATEST_HELD_EVENT_TYPES,
    PlaybackOptions,
    PlaybackSources,
    find_scene_class,
    start_playback,
    start_playback_from_recording,
)
from glitchygames.replay.tools.golden_traces import FRAME_SECONDS, press, release
from glitchygames.scene_start import SceneStart
from glitchygames.scenes import Scene, SceneManager
from glitchygames.scenes.builtin_scenes.game_over_scene import GameOverScene
from glitchygames.scenes.builtin_scenes.pause_scene import PauseScene
from glitchygames.sources import (
    active_sources,
    has_scoped_sources,
    install_sources,
    redeliver_events,
    take_redelivered_events,
)
from glitchygames.state import open_saves
from glitchygames.supervision import PLAYBACK_KIND
from glitchygames.tracing import read_trace_result
from glitchygames.transitions import FadeTransition
from glitchygames.ui.input_settings import (
    gain_input_focus,
    held_input_focus_names,
    release_every_input_focus,
    release_input_focus,
)
from tests.engine.test_game_engine import DELIBERATELY_IGNORED_EVENT_TYPES, DISPATCH_FIELDS
from tests.input.stand_in_devices import STAND_IN_PAD, STAND_IN_STICK, install_stand_in_devices
from tests.replay.playback_fixtures import (
    COUNTING_SAVE_NAMESPACE,
    COUNTING_SAVE_SLOT,
    COUNTING_STREAM_NAME,
    MALFORMED_PORT_NAMES,
    MARKER_TRAVEL,
    SAVING_TICK,
    SWITCHING_TICK,
    CountingScene,
    DemoLoopScene,
    InputReadingScene,
    KeyReleaseCountingScene,
    PausingAsItLeavesCountingScene,
    PostingCountingScene,
    QuittingCountingScene,
    SavingCountingScene,
    SwitchingCountingScene,
    TransitioningCountingScene,
    active_counting_scene,
    record_counting_scene,
    step_finishing,
    tamper_sprite_in_frame,
    use_stand_in_midi_ports,
)
from tests.replay.replay_helpers import rewrite_recording
from tests.test_feature_flags import catalog, gameplay
from tests.world.test_frame_integration import (
    TEST_FADE_SECONDS,
    CameraFreeScene,
    running_scene,
    step,
)
from tests.world.test_gameplay_replay import (
    FakeMeasuredClock,
    cut_off_after_frame,
    minimal_sources,
    recorded_frame,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Sequence
    from pathlib import Path

    from pytest_mock import MockerFixture

    from glitchygames.events.base import (
        ControllerAxisEvent,
        ControllerButtonEvent,
        HashableEvent,
        JoyAxisEvent,
        JoyButtonEvent,
        JoyHatEvent,
        KeyEvent,
    )
    from glitchygames.replay.playback import PlaybackKind

RECORDED_FRAMES = 10
SHORT_RECORDED_FRAMES = 6
LIVE_FRAMES_BEFORE = 3
LIVE_FRAMES_AFTER = 2
FAR_FROM_ZERO_FRAMES = 40
# The frame of a tampered recording whose marker moved
TAMPERED_FRAME = 3
# The live scene's slot, which a playback must never change
LIVE_SAVE_VALUE = 1
# The stand-in packages for a game and a demo whose scenes share the name Game (PaddleSlap's and
# the joystick demo's, games.paddleslap:Game and demos.joystick_demo:Game)
STAND_IN_GAME_PACKAGE = 'stand_in_paddle_game'
STAND_IN_DEMO_PACKAGE = 'stand_in_joystick_demo'
# The frame a second recorded scene begins on
LATER_SCENE_FRAME = 4
# What the live doors' scripted polled input says the mouse is at
SCRIPTED_MOUSE_POSITION = (123, 45)
# FPS events every other frame at 60 FPS (posted each half interval: 25 ms)
FPS_EVENT_INTERVAL_MILLISECONDS = 50
# A live frame longer than half the default FPS log interval (an FPS event after it), as on a
# loaded machine (BUGS.md #196)
LONG_LIVE_FRAME_SECONDS = 0.75


@contextlib.contextmanager
def two_loaded_scenes_named_game() -> Generator[None]:
    """Hold two loaded stand-in scenes named Game, a game's and a demo's, then collect them.

    The refusals of a shared name need several loaded scenes of that name. They are held here,
    rather than borrowed from whichever games and demos happen to be loaded (PaddleSlap's and the
    joystick demo's are both named Game).

    Yields:
        None, while both are loaded.

    """
    game_scene = type('Game', (Scene,), {'__module__': STAND_IN_GAME_PACKAGE})
    demo_scene = type('Game', (Scene,), {'__module__': STAND_IN_DEMO_PACKAGE})
    try:
        yield
    finally:
        # The stand-ins stay in Scene.__subclasses__() until collected: remove them now, so no
        # other test sees them (as test_rebaseline_across_logical_modules.py does)
        del game_scene, demo_scene
        gc.collect()


def recorded_trace(*, path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Return a recording's header fields and frames.

    Returns:
        The header (without the frames) and the decoded frames.

    """
    trace = read_trace_result(path=path).trace
    return {name: value for name, value in trace.items() if name != 'frames'}, trace['frames']


def record_later_scene(*, tmp_path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Record a scene, then a second one switched to between frames at LATER_SCENE_FRAME.

    Returns:
        The recording's header fields and frames.

    """
    recording_path = tmp_path / 'later.jsonl.gz'
    with running_scene(CountingScene) as manager:
        engine = manager.game_engine
        assert engine is not None
        engine.start_trace_recording(path=recording_path)
        # Built while recording: it captures its start, which the frame it begins holds
        manager.switch_to_scene(CountingScene(options=engine.OPTIONS))
        step(manager, frames=LATER_SCENE_FRAME)
        # Switched to between frames: its first whole frame is LATER_SCENE_FRAME
        manager.switch_to_scene(CountingScene(options=engine.OPTIONS))
        step(manager, frames=SHORT_RECORDED_FRAMES)
        engine.stop_trace_recording()
    return recorded_trace(path=recording_path)


def outcome_reason(manager: Any) -> str:
    """Return why the last playback scope ended.

    Returns:
        The outcome's reason.

    """
    outcome = manager.last_playback_outcome
    assert outcome is not None
    return outcome.reason


class TestPlaybackScope:
    """Entering, playing and leaving a playback scope."""

    @pytest.mark.draws_frames
    def test_playback_returns_to_the_untouched_live_scene(self, tmp_path):
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=RECORDED_FRAMES)
        with running_scene(CountingScene) as manager:
            step(manager, frames=LIVE_FRAMES_BEFORE)
            live_scene = active_counting_scene(manager)
            live_frames_ticked = live_scene.frames_ticked
            live_marker_rect = live_scene.marker.rect.copy()
            assert start_playback_from_recording(
                manager=manager, path=recording_path, then=live_scene
            )
            # Entered at the start of the next frame: the frame that asked ends live
            assert manager.playback_session is None
            step(manager)
            playback_scene = active_counting_scene(manager)
            assert playback_scene is not live_scene
            assert isinstance(active_sources(), PlaybackSources)
            step(manager, frames=RECORDED_FRAMES - 1)
            # The recording played to its end, then the scope ended with that frame
            assert manager.playback_session is None
            assert manager.active_scene is live_scene
            assert live_scene.frames_ticked == live_frames_ticked
            assert live_scene.setup_calls == 1
            assert live_scene.marker.rect == live_marker_rect
            assert playback_scene.frames_ticked == RECORDED_FRAMES
            result = manager.last_playback_result
            assert result is not None
            assert result.divergence is None
            assert result.end_reason == 'end_of_recording'
            assert outcome_reason(manager) == 'end_of_recording'
            assert result.frames_replayed == RECORDED_FRAMES
            assert not has_scoped_sources()
            # The live game goes on where it was
            step(manager, frames=LIVE_FRAMES_AFTER)
            assert live_scene.frames_ticked == live_frames_ticked + LIVE_FRAMES_AFTER

    @pytest.mark.draws_frames
    def test_random_streams_are_unchanged_by_a_playback(self, tmp_path):
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=RECORDED_FRAMES)
        with running_scene(CountingScene) as manager:
            step(manager, frames=2)
            expected_state = random_stream(COUNTING_STREAM_NAME).getstate()
            start_playback_from_recording(
                manager=manager, path=recording_path, then=active_counting_scene(manager)
            )
            step(manager, frames=RECORDED_FRAMES)
            assert manager.playback_session is None
            assert random_stream(COUNTING_STREAM_NAME).getstate() == expected_state

    @pytest.mark.draws_frames
    def test_any_key_ends_a_demo(self, tmp_path):
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=RECORDED_FRAMES)
        with running_scene(CountingScene) as manager:
            live_scene = active_counting_scene(manager)
            start_playback_from_recording(
                manager=manager,
                path=recording_path,
                then=live_scene,
                options=PlaybackOptions(exit_on_input=True),
            )
            step(manager, frames=2)
            assert manager.playback_session is not None
            step(manager, press(pygame.K_SPACE))
            assert manager.playback_session is None
            assert manager.active_scene is live_scene
            # Left early: the comparison was still running, and matched so far
            result = manager.last_playback_result
            assert result is not None
            assert result.end_reason == 'running'
            assert outcome_reason(manager) == 'exit_input'
            assert result.divergence is None
            # The release reaches the live scene
            step(manager, release(pygame.K_SPACE))
            assert manager.active_scene is live_scene

    @pytest.mark.draws_frames
    def test_input_never_reaches_the_playback_scene(self, tmp_path, mocker: MockerFixture):
        """Without exit_on_input a key press neither ends the scope nor reaches its scene."""
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=RECORDED_FRAMES)
        key_down = mocker.spy(CountingScene, 'on_key_down_event')
        with running_scene(CountingScene) as manager:
            start_playback_from_recording(
                manager=manager, path=recording_path, then=active_counting_scene(manager)
            )
            step(manager)
            step(manager, press(pygame.K_SPACE))
            step(manager, release(pygame.K_SPACE))
            assert manager.playback_session is not None
            key_down.assert_not_called()
            step(manager, frames=RECORDED_FRAMES)
            result = manager.last_playback_result
            assert result is not None
            assert result.divergence is None

    @pytest.mark.draws_frames
    def test_then_another_scene_is_switched_to(self, tmp_path):
        """A demo can return to a scene other than the live one, which is then cleaned up."""
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
        with running_scene(CountingScene) as manager:
            live_scene = active_counting_scene(manager)
            title_scene = CameraFreeScene(options=live_scene.options)
            start_playback_from_recording(manager=manager, path=recording_path, then=title_scene)
            step(manager, frames=SHORT_RECORDED_FRAMES)
            assert manager.active_scene is title_scene
            assert manager.previous_scene is live_scene

    @pytest.mark.draws_frames
    def test_a_playback_requested_during_a_transition_waits_for_its_end(self, tmp_path):
        """The transition belongs to the live game: the scope begins once it is over."""
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
        with running_scene(CountingScene) as manager:
            departing_scene = active_counting_scene(manager)
            arriving_scene = CountingScene(options=departing_scene.options)
            departing_scene.transition_to(
                arriving_scene, FadeTransition(duration=TEST_FADE_SECONDS)
            )
            step(manager)
            assert start_playback_from_recording(
                manager=manager, path=recording_path, then=arriving_scene
            )
            transition_frames = 0
            while manager.playback_session is None:
                step(manager)
                transition_frames += 1
                assert transition_frames <= TEST_FADE_SECONDS / FRAME_SECONDS + 2
            # The transition ran to its end first, then the scope began on its own frame
            assert transition_frames > 1
            assert active_counting_scene(manager) is not arriving_scene
            step(manager, frames=SHORT_RECORDED_FRAMES - 1)
            assert manager.active_scene is arriving_scene
            result = manager.last_playback_result
            assert result is not None
            assert result.divergence is None

    @pytest.mark.draws_frames
    def test_playback_frames_index_the_recording_from_its_start(self, tmp_path):
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
        with running_scene(CountingScene) as manager:
            # Session frame numbers are far from 0
            step(manager, frames=FAR_FROM_ZERO_FRAMES)
            start_playback_from_recording(
                manager=manager, path=recording_path, then=active_counting_scene(manager)
            )
            step(manager, frames=SHORT_RECORDED_FRAMES + LIVE_FRAMES_AFTER)
            result = manager.last_playback_result
            assert result is not None
            assert result.divergence is None
            assert result.frames_replayed == SHORT_RECORDED_FRAMES

    @pytest.mark.draws_frames
    def test_a_scene_that_began_on_a_later_frame_plays_from_there(self, tmp_path):
        """start_frame: the frames before are learned, not served; sprite ids continue."""
        header, frames = record_later_scene(tmp_path=tmp_path)
        assert SCENE_START_FIELD in frames[LATER_SCENE_FRAME]
        with running_scene(CountingScene) as manager:
            assert start_playback(
                manager=manager,
                header=header,
                frames=frames,
                then=active_counting_scene(manager),
                options=PlaybackOptions(start_frame=LATER_SCENE_FRAME),
            )
            step(manager, frames=SHORT_RECORDED_FRAMES)
            result = manager.last_playback_result
            assert result is not None
            assert result.divergence is None
            assert result.end_reason == 'end_of_recording'
            assert result.frames_replayed == LATER_SCENE_FRAME + SHORT_RECORDED_FRAMES

    @pytest.mark.expected_log('WARNING', 'game.scenes', 'demo diverged: frame')
    @pytest.mark.draws_frames
    def test_a_divergence_ends_the_scope(self, tmp_path):
        """The recording no longer matches (the game changed): the scope ends there."""
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=RECORDED_FRAMES)
        header, frames = recorded_trace(path=recording_path)
        marker = next(
            sprite
            for sprite in frames[TAMPERED_FRAME]['sprites']
            if sprite['id'].startswith('ScreenSprite')
        )
        marker['rect'][0] += 1
        with running_scene(CountingScene) as manager:
            live_scene = active_counting_scene(manager)
            start_playback(manager=manager, header=header, frames=frames, then=live_scene)
            step(manager, frames=TAMPERED_FRAME + 1)
            assert manager.playback_session is None
            assert manager.active_scene is live_scene
            result = manager.last_playback_result
            assert result is not None
            assert result.divergence is not None
            assert result.divergence.frame_number == TAMPERED_FRAME
            assert result.end_reason == 'diverged'
            assert outcome_reason(manager) == 'diverged'


class FocusTakingCountingScene(CountingScene):
    """A counting scene whose setup() takes the input focus and then raises, when asked to."""

    FAILS_SETUP = False

    @override
    def setup(self: Self) -> None:
        """Set up; when asked to, take the focus (as a dialog does), then fail.

        Raises:
            RuntimeError: While ``FAILS_SETUP`` is True.

        """
        super().setup()
        if self.FAILS_SETUP:
            gain_input_focus(holder=self, delay=200, text_input=True)
            message = 'the played scene could not set up'
            raise RuntimeError(message)

    @override
    def cleanup(self: Self) -> None:
        """Let go of the focus, as a scene that takes it must."""
        release_input_focus(holder=self)
        super().cleanup()


class TestAPlayedSceneWhoseSetupFails:
    """It never became active, so nothing cleans it up: what it took must be given back."""

    @pytest.mark.xfail(
        strict=True,
        raises=AssertionError,
        reason='a scene whose setup() raises is never cleaned up (record: the docstring)',
    )
    @pytest.mark.expected_log(
        'ERROR', 'game.scenes', 'The demo playback could not start; the live game goes on'
    )
    @pytest.mark.expected_log(
        'ERROR',
        'game.scenes',
        'To report this, run the game again with --log-level info and include t',
    )
    @pytest.mark.draws_frames
    def test_a_played_scene_whose_setup_fails_leaves_the_live_game_its_input_settings(
        self, tmp_path, mocker: MockerFixture
    ):
        """The half-built scene took the focus: the live game gets its key repeat back.

        Not fixed yet: bugs/2026-12-15-a-playback-scene-whose-setup-fails-keeps-the-input-focus.md.
        """
        recording_path = record_counting_scene(
            tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES, scene_class=FocusTakingCountingScene
        )
        with running_scene(FocusTakingCountingScene) as manager:
            live_scene = active_counting_scene(manager)
            repeat_before = pygame.key.get_repeat()
            start_playback_from_recording(manager=manager, path=recording_path, then=live_scene)
            mocker.patch.object(FocusTakingCountingScene, 'FAILS_SETUP', new=True)
            step(manager)
            # Not an AssertionError, so the mark above excuses only what the record describes
            if manager.playback_session is not None or manager.active_scene is not live_scene:
                pytest.fail('the scope did not end into the live game')
            held = held_input_focus_names()
            repeat_after = pygame.key.get_repeat()
            release_every_input_focus()
            assert held == []
            assert repeat_after == repeat_before


class TestPlaybackErrors:
    """An error inside the scope ends it and restores the live game; bad requests start nothing."""

    @pytest.mark.expected_log('ERROR', 'game.scenes', 'Playback failed; returning to the live game')
    @pytest.mark.expected_log(
        'ERROR',
        'game.scenes',
        'To report this, run the game again with --log-level info and include t',
    )
    @pytest.mark.draws_frames
    def test_error_inside_scope_restores_the_live_game(
        self, tmp_path, mocker: MockerFixture, caplog
    ):
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=RECORDED_FRAMES)
        with running_scene(CountingScene) as manager:
            step(manager, frames=2)
            live_scene = active_counting_scene(manager)
            expected_state = random_stream(COUNTING_STREAM_NAME).getstate()
            sources_before = active_sources()
            start_playback_from_recording(manager=manager, path=recording_path, then=live_scene)
            step(manager)
            playback_scene = active_counting_scene(manager)
            mocker.patch.object(playback_scene, 'dt_tick', side_effect=RuntimeError('boom'))
            step(manager)
            assert manager.playback_session is None
            assert manager.active_scene is live_scene
            assert active_sources() is sources_before
            assert random_stream(COUNTING_STREAM_NAME).getstate() == expected_state
            assert 'boom' in caplog.text
            # The player saw the playback stop: told how to report it
            assert BUG_REPORT_HINT in caplog.messages
            assert outcome_reason(manager) == 'error'
            # The live game goes on
            step(manager)
            assert live_scene.frames_ticked == 3

    @pytest.mark.expected_log(
        'ERROR', 'game.scenes', 'The demo playback could not start; the live game goes on'
    )
    @pytest.mark.expected_log(
        'ERROR',
        'game.scenes',
        'To report this, run the game again with --log-level info and include t',
    )
    @pytest.mark.draws_frames
    def test_error_while_entering_restores_the_live_game(
        self, tmp_path, mocker: MockerFixture, caplog
    ):
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=RECORDED_FRAMES)
        with running_scene(CountingScene) as manager:
            live_scene = active_counting_scene(manager)
            expected_state = random_stream(COUNTING_STREAM_NAME).getstate()
            start_playback_from_recording(manager=manager, path=recording_path, then=live_scene)
            mocker.patch.object(CountingScene, 'setup', side_effect=RuntimeError('no setup'))
            step(manager)
            assert manager.playback_session is None
            assert manager.active_scene is live_scene
            assert not has_scoped_sources()
            # The frame ran live, its tick drawing from the streams as they were saved
            assert live_scene.frames_ticked == 1
            # Any seed: setstate replaces it (an unseeded Random would read the system's entropy)
            expected_stream = random.Random(0)
            expected_stream.setstate(expected_state)
            assert live_scene.marker.rect.x == int(expected_stream.random() * MARKER_TRAVEL)
            assert 'no setup' in caplog.text
            assert BUG_REPORT_HINT in caplog.messages
            assert outcome_reason(manager) == 'error'

    @pytest.mark.expected_log('WARNING', 'game.replay.playback', 'No demo: frame')
    @pytest.mark.expected_log(
        'WARNING', 'game.replay.playback', 'No demo: the recording has no frame'
    )
    @pytest.mark.draws_frames
    def test_a_recording_without_a_scene_start_starts_nothing(self, tmp_path, caplog):
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
        header, frames = recorded_trace(path=recording_path)
        del frames[0][SCENE_START_FIELD]
        with running_scene(CountingScene) as manager:
            assert not start_playback(
                manager=manager,
                header=header,
                frames=frames,
                then=required(manager.active_scene, what='the running scene'),
            )
            assert not start_playback(
                manager=manager,
                header=header,
                frames=frames,
                then=required(manager.active_scene, what='the running scene'),
                options=PlaybackOptions(start_frame=len(frames)),
            )
            step(manager)
            assert manager.playback_session is None
        assert 'holds no scene start' in caplog.text
        assert f'has no frame {len(frames)}' in caplog.text

    @pytest.mark.expected_log(
        'WARNING',
        'game.replay.playback',
        'No demo: no loaded scene class matches NoSuchScene (logical name tests',
    )
    @pytest.mark.draws_frames
    def test_an_unknown_scene_class_starts_nothing(self, tmp_path, caplog):
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
        header, frames = recorded_trace(path=recording_path)
        frames[0][SCENE_START_FIELD]['scene_class'] = 'NoSuchScene'
        with running_scene(CountingScene) as manager:
            assert not start_playback(
                manager=manager,
                header=header,
                frames=frames,
                then=required(manager.active_scene, what='the running scene'),
            )
        assert 'no loaded scene class matches NoSuchScene' in caplog.text

    @pytest.mark.expected_log(
        'WARNING',
        'game.replay.playback',
        'No demo: no loaded scene class matches CountingScene (logical name no-',
    )
    @pytest.mark.draws_frames
    def test_a_loaded_class_under_another_logical_name_is_named_in_full(self, tmp_path, caplog):
        """The warning names the logical name it looked for (BUGS.md #224 item 46).

        CountingScene is loaded, so "no scene class named CountingScene is loaded" was wrong.
        """
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
        header, frames = recorded_trace(path=recording_path)
        frames[0][SCENE_START_FIELD]['scene'] = 'no-such-game.counting'
        with running_scene(CountingScene) as manager:
            assert not start_playback(
                manager=manager,
                header=header,
                frames=frames,
                then=required(manager.active_scene, what='the running scene'),
            )
        assert 'no loaded scene class matches CountingScene' in caplog.text
        assert 'logical name no-such-game.counting' in caplog.text

    @pytest.mark.expected_log('WARNING', 'game.replay.playback', 'No demo', count=2)
    def test_an_unreadable_recording_starts_nothing(self, tmp_path, caplog):
        not_a_recording = tmp_path / 'not-a-recording.jsonl.gz'
        not_a_recording.write_text('not gzip', encoding='utf-8')
        with running_scene(CountingScene) as manager:
            assert not start_playback_from_recording(
                manager=manager,
                path=tmp_path / 'missing.jsonl.gz',
                then=required(manager.active_scene, what='the running scene'),
            )
            assert not start_playback_from_recording(
                manager=manager,
                path=not_a_recording,
                then=required(manager.active_scene, what='the running scene'),
            )
        assert 'cannot be read' in caplog.text

    @pytest.mark.expected_log(
        'WARNING',
        'game.replay.playback',
        'No demo: the recording cannot be replayed: The recording header has no',
    )
    @pytest.mark.draws_frames
    def test_a_header_without_a_seed_starts_nothing(self, tmp_path, caplog):
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
        header, frames = recorded_trace(path=recording_path)
        del header['random_seed']
        with running_scene(CountingScene) as manager:
            assert not start_playback(
                manager=manager,
                header=header,
                frames=frames,
                then=required(manager.active_scene, what='the running scene'),
            )
        assert 'cannot be replayed' in caplog.text

    @pytest.mark.expected_log(
        'WARNING',
        'game.scenes',
        'A playback is already starting or playing; demo not started',
        count=2,
    )
    @pytest.mark.draws_frames
    def test_scopes_do_not_nest(self, tmp_path, caplog):
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=RECORDED_FRAMES)
        with running_scene(CountingScene) as manager:
            live_scene = active_counting_scene(manager)
            assert start_playback_from_recording(
                manager=manager, path=recording_path, then=live_scene
            )
            assert not start_playback_from_recording(
                manager=manager, path=recording_path, then=live_scene
            )
            step(manager)
            assert not start_playback_from_recording(
                manager=manager, path=recording_path, then=live_scene
            )
        assert 'already starting or playing' in caplog.text

    def test_scene_classes_are_found_by_unique_name(self):
        assert find_scene_class(name='CountingScene') is CountingScene
        assert find_scene_class(name='NoSuchScene') is None

    def test_the_module_picks_one_of_two_loaded_scenes_named_alike(self, mocker: MockerFixture):
        """A game's and a demo's scenes both named Game resolve while both are loaded.

        Stand-ins for PaddleSlap's and the joystick demo's (``games.paddleslap:Game`` and
        ``demos.joystick_demo:Game``): one stand-in package in each layer, so the engine's tests
        import neither member.
        """
        mocker.patch.dict(
            logical_names.MEMBER_LAYERS,
            {STAND_IN_GAME_PACKAGE: 'games', STAND_IN_DEMO_PACKAGE: 'demos'},
        )
        game_scene = type('Game', (Scene,), {'__module__': STAND_IN_GAME_PACKAGE})
        demo_scene = type('Game', (Scene,), {'__module__': STAND_IN_DEMO_PACKAGE})
        try:
            logical_scene_names = (
                logical_names.logical_name(scene_class=game_scene),
                logical_names.logical_name(scene_class=demo_scene),
            )
            # Each lookup must find its own class while both are loaded together
            each_found_by_module = (
                find_scene_class(name='Game', module=STAND_IN_GAME_PACKAGE) is game_scene,
                find_scene_class(name='Game', module=STAND_IN_DEMO_PACKAGE) is demo_scene,
            )
            each_found_by_logical_name = (
                find_scene_class(name='Game', logical=logical_scene_names[0]) is game_scene,
                find_scene_class(name='Game', logical=logical_scene_names[1]) is demo_scene,
            )
        finally:
            # The stand-ins stay in Scene.__subclasses__() until collected: remove them now, so
            # no other test sees them (as test_rebaseline_across_logical_modules.py does)
            del game_scene, demo_scene
            gc.collect()

        assert logical_scene_names == (
            f'games.{STAND_IN_GAME_PACKAGE}:Game',
            f'demos.{STAND_IN_DEMO_PACKAGE}:Game',
        )
        assert each_found_by_module == (True, True)
        assert each_found_by_logical_name == (True, True)

    def test_a_scene_start_naming_a_logical_name_finds_its_scene(self):
        assert (
            find_scene_class(
                name='CountingScene',
                module='somewhere.else',
                logical=logical_name(scene_class=CountingScene),
            )
            is CountingScene
        )

    def test_a_scene_start_naming_another_logical_name_is_refused(self):
        assert (
            find_scene_class(name='CountingScene', module=None, logical='games.other:CountingScene')
            is None
        )

    def test_without_an_exact_match_a_unique_name_is_used(self):
        """A start without a module (older recordings), or from a game run as __main__."""
        assert find_scene_class(name='CountingScene', module=None) is CountingScene
        assert find_scene_class(name='CountingScene', module='__main__') is CountingScene

    def test_a_unique_name_from_another_recorded_module_is_refused(self):
        """A recorded module that is neither absent nor __main__ must match: another game's."""
        assert find_scene_class(name='CountingScene', module='some_other_game.scenes') is None

    def test_a_rebaseline_finds_an_old_format_start_of_a_moved_scene_by_qualified_name(self):
        """Without a logical name, a rebaseline lets the module differ: the scene moved."""
        assert (
            find_scene_class(
                name='CountingScene', module='some_other_game.scenes', is_rebaseline=True
            )
            is CountingScene
        )

    @pytest.mark.expected_log(
        'WARNING',
        'game.replay.playback',
        'Several scene classes are named Game; which to rebuild is unknown',
    )
    def test_a_rebaseline_still_refuses_a_qualified_name_several_loaded_scenes_share(self, caplog):
        with two_loaded_scenes_named_game():
            found = find_scene_class(name='Game', module='a_moved_game.scenes', is_rebaseline=True)

        assert found is None
        assert 'Several scene classes are named Game' in caplog.text

    def test_a_loaded_scene_run_as_main_matches_its_recorded_module_by_name(self):
        """The loaded class defined in __main__ (a game file run as a script) matches by name."""
        main_scene = type('MainModuleOnlyScene', (CountingScene,), {'__module__': '__main__'})
        assert find_scene_class(name='MainModuleOnlyScene', module='a_game.scenes') is main_scene

    @pytest.mark.expected_log(
        'WARNING',
        'game.replay.playback',
        'Several scene classes are named Game; which to rebuild is unknown',
        count=2,
    )
    def test_without_an_exact_match_a_shared_name_is_refused(self, caplog):
        with two_loaded_scenes_named_game():
            found_without_a_module = find_scene_class(name='Game', module=None)
            found_from_main = find_scene_class(name='Game', module='__main__')

        assert found_without_a_module is None
        assert found_from_main is None
        assert 'Several scene classes are named Game' in caplog.text

    @pytest.mark.draws_frames
    def test_a_recorded_start_names_the_scenes_module_and_qualified_name(self, tmp_path):
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
        _header, frames = recorded_trace(path=recording_path)
        start = SceneStart.from_json(frames[0][SCENE_START_FIELD])
        assert start.scene_module == CountingScene.__module__
        assert start.scene_class == CountingScene.__qualname__
        assert start.scene == logical_name(scene_class=CountingScene)

    @pytest.mark.draws_frames
    def test_a_start_recorded_without_a_module_still_reads(self, tmp_path):
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
        _header, frames = recorded_trace(path=recording_path)
        start_record = dict(frames[0][SCENE_START_FIELD])
        del start_record['scene_module']
        del start_record['scene']
        old_start = SceneStart.from_json(start_record)
        assert old_start.scene_module is None
        assert old_start.scene is None


class TestThePressesDroppedBeforeAScene:
    """A scene's start holds the keys still down whose press a ride dropped, if there are any."""

    @pytest.mark.draws_frames
    def test_a_start_with_no_dropped_press_does_not_write_the_field(self, tmp_path):
        """An engine from before the field refuses a start that has it, so it is seldom written.

        A recording made before the field is the same, and reads as one with no press dropped.
        """
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
        _header, frames = recorded_trace(path=recording_path)
        start_record = frames[0][SCENE_START_FIELD]
        assert 'presses_dropped_before' not in start_record['first_logic_frame']
        start = SceneStart.from_json(start_record)
        assert start.first_logic_frame is not None
        assert start.first_logic_frame.presses_dropped_before == ()

    @pytest.mark.draws_frames
    def test_a_start_with_a_dropped_press_round_trips_through_the_file(self, tmp_path):
        recording_path = tmp_path / 'key-pressed-in-the-ride.jsonl.gz'
        with running_scene(CameraFreeScene) as manager:
            engine = manager.game_engine
            assert engine is not None
            engine.start_trace_recording(path=recording_path)
            manager.switch_to_scene(TransitioningCountingScene(options=engine.OPTIONS))
            step(manager, frames=SWITCHING_TICK)
            step(manager, press(pygame.K_RIGHT))
            step(manager, frames=round(TEST_FADE_SECONDS / FRAME_SECONDS) + 1)
            live_start = manager.active_scene_start
            engine.stop_trace_recording()
        _header, frames = recorded_trace(path=recording_path)
        start_record = [frame[SCENE_START_FIELD] for frame in frames if SCENE_START_FIELD in frame][
            -1
        ]
        assert start_record['first_logic_frame']['presses_dropped_before'] == [
            ['key', None, pygame.K_RIGHT]
        ]
        start = SceneStart.from_json(start_record)
        assert start.first_logic_frame is not None
        assert start.first_logic_frame.presses_dropped_before == (('key', None, pygame.K_RIGHT),)
        assert start == live_start


class TestPlaybackSourcesDefersToTheInstalledDoors:
    """The scope's doors leave holds, stops, the overlay and the frame's end to the base."""

    @staticmethod
    def _scope_over_a_watched_replay(
        *, mocker: MockerFixture
    ) -> tuple[PlaybackSources, ReplaySources, ReplaySources]:
        """Return a scope's doors over a watched replay (the base), and both replays.

        Returns:
            The scope's doors, the installed watched replay and the replay the scope plays.

        """
        FakeMeasuredClock(mocker=mocker)
        base = minimal_sources(
            frames=[recorded_frame(frame_number=index) for index in range(3)],
            options=DEFAULT_REPLAY_OPTIONS,
        )
        install_sources(sources=base)
        played = minimal_sources(frames=[recorded_frame(frame_number=0)])
        scope = PlaybackSources(base=base, replay=played, exit_on_input=False)
        return scope, base, played

    def test_holds_stops_and_the_overlay_are_the_installed_doors(self, mocker: MockerFixture):
        scope, base, _played = self._scope_over_a_watched_replay(mocker=mocker)
        base.controls.paused = True
        # Paused, the watched replay holds the loop: the scope says so too
        assert scope.hold_frame()
        surface = pygame.Surface((320, 240))
        base_surface = pygame.Surface((320, 240))
        scope.draw_under_overlays(surface=surface)
        scope.draw_overlay(surface=surface)
        base.draw_under_overlays(surface=base_surface)
        base.draw_overlay(surface=base_surface)
        assert pygame.image.tobytes(surface, 'RGB') == pygame.image.tobytes(base_surface, 'RGB')
        assert not scope.stop_requested
        base.controls.handle_key(key=pygame.K_ESCAPE)
        assert scope.hold_frame()
        assert base.stop_requested
        assert scope.stop_requested

    def test_retiring_after_a_build_drops_its_own_state_and_calls_nothing_of_sdl(
        self, mocker: MockerFixture
    ):
        """The scope and its replay are retired late: no SDL flag, no music, own claim only."""
        scope, _base, played = self._scope_over_a_watched_replay(mocker=mocker)
        played.lifecycle.real_input_block.block()
        set_allowed = mocker.spy(pygame.event, 'set_allowed')
        retire_silencer = mocker.spy(scope._silencer, 'retire')
        finish_silencer = mocker.spy(scope._silencer, 'finish')

        scope.lifecycle.retired_after_a_build()

        retire_silencer.assert_called_once_with()
        finish_silencer.assert_not_called()
        assert not played.lifecycle.real_input_block.is_active
        set_allowed.assert_not_called()

    def test_retiring_a_replay_with_a_rebuild_stops_the_rebuild_following_the_music(
        self, mocker: MockerFixture
    ):
        FakeMeasuredClock(mocker=mocker)
        replay = minimal_sources(
            frames=[recorded_frame(frame_number=index) for index in range(3)],
            options=DEFAULT_REPLAY_OPTIONS.model_copy(update={'pause_at_frame': 2}),
        )
        assert replay._rebuild is not None
        stop_following = mocker.spy(replay._rebuild, 'stop_following_music')

        replay.lifecycle.retired_after_a_build()

        stop_following.assert_called_once_with()

    def test_returning_after_a_failed_build_blocks_real_input_at_sdl_again(
        self, mocker: MockerFixture
    ):
        scope, _base, played = self._scope_over_a_watched_replay(mocker=mocker)
        played.lifecycle.real_input_block.block()
        pygame.event.set_allowed(list(played.lifecycle.real_input_block.event_types))

        scope.lifecycle.returned_after_a_failed_build()

        assert played.lifecycle.real_input_block.is_active
        assert pygame.event.get_blocked(pygame.MOUSEMOTION)
        played.lifecycle.real_input_block.restore()

    def test_end_frame_compares_then_lets_the_installed_doors_end_the_frame(
        self, mocker: MockerFixture
    ):
        scope, base, played = self._scope_over_a_watched_replay(mocker=mocker)
        scope.end_frame(frame_number=0, dt=0.25, scene=None, control_events=[])
        assert scope.frames_played == 1
        assert played.result.frames_replayed == 1
        assert base.result.frames_replayed == 1

    def test_the_installed_doors_end_the_frame_even_when_the_comparison_fails(
        self, mocker: MockerFixture
    ):
        scope, base, _played = self._scope_over_a_watched_replay(mocker=mocker)
        mocker.patch.object(scope, 'compare_frame', side_effect=RuntimeError('comparison failed'))
        with pytest.raises(RuntimeError, match='comparison failed'):
            scope.end_frame(frame_number=0, dt=0.25, scene=None, control_events=[])
        assert base.result.frames_replayed == 1


class TestPlaybackSourcesServeTheRecording:
    """Saves are sandboxed and the playback scene's own posts are matched by the replay."""

    @pytest.mark.draws_frames
    def test_real_saves_untouched_by_a_playback(self, tmp_path):
        recording_path = record_counting_scene(
            tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES, scene_class=SavingCountingScene
        )
        with running_scene(CountingScene) as manager:
            live_store = open_saves(app_name=COUNTING_SAVE_NAMESPACE)
            live_store.save(COUNTING_SAVE_SLOT, {'value': LIVE_SAVE_VALUE})
            slot_path = live_store.find_slot_path(COUNTING_SAVE_SLOT)
            bytes_before = slot_path.read_bytes()
            start_playback_from_recording(
                manager=manager, path=recording_path, then=active_counting_scene(manager)
            )
            step(manager, frames=SAVING_TICK)
            # The playback scene wrote its slot into the sandbox
            sandbox = active_sources().saves(namespace=COUNTING_SAVE_NAMESPACE)
            assert sandbox is not live_store
            assert sandbox.load(COUNTING_SAVE_SLOT) == {'value': 2}
            step(manager, frames=SHORT_RECORDED_FRAMES)
            assert manager.playback_session is None
            assert open_saves(app_name=COUNTING_SAVE_NAMESPACE) is live_store
            assert live_store.load(COUNTING_SAVE_SLOT) == {'value': LIVE_SAVE_VALUE}
            assert slot_path.read_bytes() == bytes_before
            result = manager.last_playback_result
            assert result is not None
            assert result.divergence is None

    @pytest.mark.draws_frames
    def test_playback_scene_posts_reach_the_replay_merge(self, tmp_path):
        """The playback scene's posts are matched with the recording's (no missing event)."""
        recording_path = record_counting_scene(
            tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES, scene_class=PostingCountingScene
        )
        with running_scene(CountingScene) as manager:
            start_playback_from_recording(
                manager=manager, path=recording_path, then=active_counting_scene(manager)
            )
            step(manager, frames=SHORT_RECORDED_FRAMES)
            result = manager.last_playback_result
            assert result is not None
            assert result.divergence is None
            assert result.frames_replayed == SHORT_RECORDED_FRAMES

    @pytest.mark.draws_frames
    def test_live_posts_queued_before_the_scope_are_dropped(self, tmp_path):
        """The live game's post still queued when the scope begins is not the recording's."""
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
        with running_scene(CountingScene) as manager:
            start_playback_from_recording(
                manager=manager, path=recording_path, then=active_counting_scene(manager)
            )
            post_event(pygame.event.Event(pygame.USEREVENT, {'live': True}))
            step(manager, frames=SHORT_RECORDED_FRAMES)
            result = manager.last_playback_result
            assert result is not None
            assert result.divergence is None


class TestRecordingDuringAPlayback:
    """A session recorded through a playback holds what the live session did, and replays."""

    @pytest.mark.draws_frames
    def test_the_session_recording_holds_the_scope_and_replays(self, tmp_path):
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
        session_path = tmp_path / 'session.jsonl.gz'
        with running_scene(CountingScene) as manager:
            engine = manager.game_engine
            assert engine is not None
            engine.start_trace_recording(path=session_path)
            self._play_in_the_session(manager=manager, recording_path=recording_path)
            engine.stop_trace_recording()
        _header, session_frames = recorded_trace(path=session_path)
        scope_frames = session_frames[2 : 2 + SHORT_RECORDED_FRAMES]
        assert scope_frames[0]['control_events'] == [
            {'kind': PLAYBACK_KIND, 'source': 'demo', 'frames': SHORT_RECORDED_FRAMES}
        ]
        # The player's press (only the exit check saw it), with no scene start or saves
        assert [record['type'] for record in scope_frames[1]['event_batches'][0]] == [
            pygame.KEYDOWN
        ]
        for frame in scope_frames:
            assert SCENE_START_FIELD not in frame
            assert 'saves_opened' not in frame
        with running_scene(
            CountingScene, extra_arguments=['--replay-trace', str(session_path), '--headless']
        ) as manager:
            engine = manager.game_engine
            assert engine is not None
            replay_sources = engine.replay_sources
            assert replay_sources is not None
            self._play_in_the_session(manager=manager, recording_path=recording_path)
            replay_sources.finish_run()
            assert replay_sources.result.divergence is None
            assert replay_sources.result.frames_replayed == len(session_frames)

    @pytest.mark.draws_frames
    def test_a_session_whose_scope_began_after_a_long_frame_replays_exactly(self, tmp_path):
        """The scope's first frame records the live frame time, which ended the frame before.

        The live frame that asks for the playback ends on the live doors: its frame time
        advances the frame clock and posts an FPS event (a long frame, as on a loaded machine),
        before the next frame enters the scope and takes the played recording's dt. A replay of
        the session asks the recording for that frame time as the frame before the scope ends,
        so the recording must hold the live one (BUGS.md #196: it held the played recording's,
        and the replay missed the FPS event and its frame clock fell behind the session's).
        """
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
        session_path = tmp_path / 'session.jsonl.gz'
        with running_scene(CountingScene) as manager:
            engine = manager.game_engine
            assert engine is not None
            engine.start_trace_recording(path=session_path)
            self._play_after_a_long_frame(manager=manager, recording_path=recording_path)
            engine.stop_trace_recording()
        _header, session_frames = recorded_trace(path=session_path)
        scope_start_frame = LIVE_FRAMES_BEFORE
        assert session_frames[scope_start_frame]['control_events'] == [
            {'kind': PLAYBACK_KIND, 'source': 'demo', 'frames': SHORT_RECORDED_FRAMES}
        ]
        assert session_frames[scope_start_frame]['dt'] == LONG_LIVE_FRAME_SECONDS
        # The long frame posted the FPS event the scope's first pump drained
        assert {'type': FPSEVENT, 'fps': 1.0 / LONG_LIVE_FRAME_SECONDS} in [
            {'type': record['type'], **record['attributes']}
            for batch in session_frames[scope_start_frame]['event_batches']
            for record in batch
        ]
        with running_scene(
            CountingScene, extra_arguments=['--replay-trace', str(session_path), '--headless']
        ) as manager:
            engine = manager.game_engine
            assert engine is not None
            replay_sources = engine.replay_sources
            assert replay_sources is not None
            self._play_after_a_long_frame(manager=manager, recording_path=recording_path)
            replay_sources.finish_run()
            assert replay_sources.result.divergence is None
            assert replay_sources.result.frames_replayed == len(session_frames)

    @staticmethod
    def _play_after_a_long_frame(*, manager: Any, recording_path: Path) -> None:
        """Run live frames, the last of them long, then a playback and live frames after it.

        Frames run as start() runs them (``step_finishing``), so the frame clock advances and
        FPS events are posted from each frame's time. The long frame's time is read as it ends
        (the start of the scope's first frame), so the scope begins right after it. The live
        door is pinned to the long time for that frame and for the scope's first frame, which
        asks it again on entering.
        """
        step_finishing(manager, frames=LIVE_FRAMES_BEFORE - 1)
        step_finishing(manager, live_frame_seconds=LONG_LIVE_FRAME_SECONDS)
        start_playback_from_recording(
            manager=manager, path=recording_path, then=active_counting_scene(manager)
        )
        step_finishing(manager, live_frame_seconds=LONG_LIVE_FRAME_SECONDS)
        step_finishing(manager, frames=SHORT_RECORDED_FRAMES - 1 + LIVE_FRAMES_AFTER)
        assert manager.playback_session is None
        result = manager.last_playback_result
        assert result is not None
        assert result.divergence is None

    @staticmethod
    def _play_in_the_session(*, manager: Any, recording_path: Path) -> None:
        """Run two live frames, a playback with a key press in it, then two live frames."""
        step(manager, frames=2)
        start_playback_from_recording(
            manager=manager, path=recording_path, then=active_counting_scene(manager)
        )
        step(manager)
        step(manager, press(pygame.K_SPACE))
        step(manager, release(pygame.K_SPACE))
        step(manager, frames=SHORT_RECORDED_FRAMES - 3 + LIVE_FRAMES_AFTER)
        assert manager.playback_session is None
        result = manager.last_playback_result
        assert result is not None
        assert result.divergence is None


class StoppingSupervisor:
    """Ends the run on its first call while a playback plays."""

    def on_frame(self: Self, *, frame_number: int, scene: Scene | None) -> None:
        """Stop (implements glitchygames.supervision.Supervisor)."""
        del frame_number, scene
        if SceneManager().in_playback_scope:
            SceneManager().stop()


class StoppingCountingScene(PostingCountingScene):
    """Ends its run in each of ``stops_in`` by ``stop``; records as a CountingScene does."""

    stops_in: ClassVar[frozenset[str]] = frozenset()
    stop: ClassVar[Callable[[], None]] = lambda: None

    def stop_in(self: Self, place: str) -> None:
        """Stop, when this is a place to, and only in the played scene (never the live one)."""
        if place in self.stops_in and SceneManager().in_playback_scope:
            type(self).stop()

    @override
    def setup(self: Self) -> None:
        """Stop as the playback enters, or have a supervisor do it."""
        super().setup()
        self.stop_in('setup')
        if 'own supervisor' in self.stops_in and SceneManager().in_playback_scope:
            SceneManager().add_supervisor(supervisor=StoppingSupervisor())

    @override
    def cleanup(self: Self) -> None:
        """Stop as the playback ends."""
        super().cleanup()
        self.stop_in('cleanup')

    @override
    def dt_tick(self: Self, dt: float) -> None:
        """Stop in the frame's logic."""
        super().dt_tick(dt)
        self.stop_in('dt_tick')

    @override
    def on_user_event(self: Self, event: HashableEvent) -> None:
        """Stop in an event handler: the event its own tick posted."""
        super().on_user_event(event)
        self.stop_in('event handler')

    @override
    def update(self: Self) -> None:
        """Stop in the frame's drawing."""
        super().update()
        self.stop_in('update')


# A control event kind only ControlEventRaisingScene raises
RAISED_CONTROL_EVENT_KIND = 'test.raised_by_a_played_scene'


class ControlEventRaisingScene(PostingCountingScene):
    """Raises a control event as it handles its own posted event, only while it is played."""

    @override
    def on_user_event(self: Self, event: HashableEvent) -> None:
        """Raise it."""
        super().on_user_event(event)
        if SceneManager().in_playback_scope:
            SceneManager().record_control_event(kind=RAISED_CONTROL_EVENT_KIND, data={})


def play_stopping_scene(
    *, manager: Any, tmp_path: Path, kind: PlaybackKind = DEMO_PLAYBACK
) -> None:
    """Record a StoppingCountingScene with nothing to stop it, then ask to play it.

    Args:
        manager: The running scene manager.
        tmp_path: Where the recording is (``record_counting_scene`` made it before the run).
        kind: The kind of playback to start.

    """
    header, frames = recorded_trace(path=tmp_path / f'{StoppingCountingScene.__name__}.jsonl.gz')
    assert start_playback(
        manager=manager,
        header=header,
        frames=frames,
        then=active_counting_scene(manager),
        options=PlaybackOptions(kind=kind),
    )


class TestQuitDuringAPlayback:
    """Only the player's real QUIT quits the game; the recording's ends the scope."""

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('kind', [DEMO_PLAYBACK, INSTANT_PLAYBACK])
    @pytest.mark.parametrize('way', ['stop', 'switch to None'])
    @pytest.mark.parametrize(
        'stops_in',
        [
            ('setup',),
            ('event handler',),
            ('dt_tick',),
            ('update',),
            ('own supervisor',),
            ('dt_tick', 'update'),
            ('event handler', 'update'),
        ],
        ids=' and '.join,
    )
    def test_the_playback_scenes_own_stop_ends_the_scope_not_the_game(
        self, tmp_path, mocker: MockerFixture, kind, way, stops_in
    ):
        """As its quit does: the live game goes on, untouched, and nothing is torn down twice."""
        record_counting_scene(
            tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES, scene_class=StoppingCountingScene
        )
        with running_scene(CountingScene) as manager:
            live_scene = active_counting_scene(manager)
            live_cleanup = mocker.spy(live_scene, 'cleanup')
            release_live_voices = mocker.spy(manager, 'release_live_voices')
            mocker.patch.multiple(
                StoppingCountingScene,
                stops_in=frozenset(stops_in),
                stop=staticmethod(
                    manager.stop if way == 'stop' else lambda: manager.switch_to_scene(None)
                ),
            )
            played_cleanup = mocker.spy(StoppingCountingScene, 'cleanup')
            play_stopping_scene(manager=manager, tmp_path=tmp_path, kind=kind)
            step(manager)

            assert outcome_reason(manager) == 'recording_quit'
            assert manager.playback_session is None
            assert manager.active_scene is live_scene
            assert manager.should_run_frames() is True
            played_cleanup.assert_called_once()
            live_cleanup.assert_not_called()
            release_live_voices.assert_not_called()

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('way', ['stop', 'switch to None'])
    def test_a_stop_in_the_playback_scenes_cleanup_changes_nothing(
        self, tmp_path, mocker: MockerFixture, way
    ):
        """The scope is ending already: its scene is cleaned up once, the live game goes on."""
        record_counting_scene(
            tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES, scene_class=StoppingCountingScene
        )
        with running_scene(CountingScene) as manager:
            live_scene = active_counting_scene(manager)
            release_live_voices = mocker.spy(manager, 'release_live_voices')
            mocker.patch.multiple(
                StoppingCountingScene,
                stops_in=frozenset({'cleanup'}),
                stop=staticmethod(
                    manager.stop if way == 'stop' else lambda: manager.switch_to_scene(None)
                ),
            )
            played_cleanup = mocker.spy(StoppingCountingScene, 'cleanup')
            play_stopping_scene(manager=manager, tmp_path=tmp_path)
            step(manager, frames=SHORT_RECORDED_FRAMES + LIVE_FRAMES_AFTER)

            assert outcome_reason(manager) == 'end_of_recording'
            assert manager.active_scene is live_scene
            assert manager.should_run_frames() is True
            played_cleanup.assert_called_once()
            release_live_voices.assert_not_called()

    @pytest.mark.draws_frames
    def test_a_stop_after_the_players_exit_press_keeps_exit_input(
        self, tmp_path, mocker: MockerFixture
    ):
        """The first reason found wins, as everywhere a scope ends."""
        recording_path = record_counting_scene(
            tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES, scene_class=StoppingCountingScene
        )
        with running_scene(CountingScene) as manager:
            mocker.patch.multiple(
                StoppingCountingScene, stop=staticmethod(manager.stop), stops_in=frozenset()
            )
            manager.play_recording(path=recording_path, then=active_counting_scene(manager))
            step(manager)
            mocker.patch.object(StoppingCountingScene, 'stops_in', frozenset({'update'}))
            step(manager, press(pygame.K_SPACE))

            assert outcome_reason(manager) == 'exit_input'

    # Raised only while played, so the recording holds none
    @pytest.mark.expected_log(
        'WARNING', 'game.scenes', 'demo diverged: frame 0: event test.raised_by_a_played_scene'
    )
    @pytest.mark.draws_frames
    def test_a_stop_by_the_live_games_handler_ends_the_run_from_a_played_event(self, tmp_path):
        """A control event a played scene raises as it handles an event: the handler is live."""
        recording_path = record_counting_scene(
            tmp_path=tmp_path,
            frames=SHORT_RECORDED_FRAMES,
            scene_class=ControlEventRaisingScene,
        )
        with running_scene(CountingScene) as manager:
            live_scene = active_counting_scene(manager)
            # Added before the playback: the live game's, not the scope's (rule 4)
            manager.add_control_event_handler(
                kind=RAISED_CONTROL_EVENT_KIND, handler=lambda control_event: manager.stop()
            )
            start_playback_from_recording(manager=manager, path=recording_path, then=live_scene)
            step(manager, frames=SHORT_RECORDED_FRAMES)

            assert manager.should_run_frames() is False

    @pytest.mark.draws_frames
    def test_a_stop_by_the_live_games_supervisor_ends_the_run(
        self, tmp_path, mocker: MockerFixture
    ):
        """It is the live game's code, whatever plays: the run ends after the frame."""
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=RECORDED_FRAMES)
        with running_scene(CountingScene) as manager:
            live_scene = active_counting_scene(manager)
            live_cleanup = mocker.spy(live_scene, 'cleanup')
            # Added before the playback: the live game's, not the scope's (rule 4)
            manager.add_supervisor(supervisor=StoppingSupervisor())
            step(manager)
            start_playback_from_recording(manager=manager, path=recording_path, then=live_scene)
            step(manager)

            assert manager.should_run_frames() is False
            manager.end_frames()
            assert outcome_reason(manager) == 'quit'
            assert manager.active_scene is None
            live_cleanup.assert_called_once()

    @pytest.mark.draws_frames
    def test_the_playback_scenes_own_quit_ends_the_scope_not_the_game(self, tmp_path):
        recording_path = record_counting_scene(
            tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES, scene_class=QuittingCountingScene
        )
        with running_scene(CountingScene) as manager:
            live_scene = active_counting_scene(manager)
            start_playback_from_recording(manager=manager, path=recording_path, then=live_scene)
            step(manager, frames=SHORT_RECORDED_FRAMES)
            assert manager.quit_requested is False
            assert manager.playback_session is None
            assert manager.active_scene is live_scene
            assert outcome_reason(manager) == 'recording_quit'

    @pytest.mark.draws_frames
    def test_a_recorded_window_quit_ends_the_scope_not_the_game(self, tmp_path):
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
        header, frames = recorded_trace(path=recording_path)
        frames[2]['event_batches'][0].append({
            'type': pygame.QUIT,
            'name': 'Quit',
            'origin': 'external',
            'attributes': {},
        })
        with running_scene(CountingScene) as manager:
            live_scene = active_counting_scene(manager)
            start_playback(manager=manager, header=header, frames=frames, then=live_scene)
            step(manager, frames=3)
            assert manager.quit_requested is False
            assert manager.playback_session is None
            assert manager.active_scene is live_scene
            assert outcome_reason(manager) == 'recording_quit'

    @pytest.mark.draws_frames
    def test_a_real_quit_during_a_scope_tears_the_live_game_down(
        self, tmp_path, mocker: MockerFixture
    ):
        """The player's QUIT quits; the run's end ends the scope first.

        So the live scene is the one cleaned up, and the doors, streams and clock come back.
        """
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=RECORDED_FRAMES)
        with running_scene(CountingScene) as manager:
            live_scene = active_counting_scene(manager)
            expected_state = random_stream(COUNTING_STREAM_NAME).getstate()
            live_cleanup = mocker.spy(live_scene, 'cleanup')
            start_playback_from_recording(manager=manager, path=recording_path, then=live_scene)
            step(manager)
            playback_cleanup = mocker.spy(active_counting_scene(manager), 'cleanup')
            step(manager, pygame.event.Event(pygame.QUIT, {}))
            assert manager.quit_requested is True
            manager.terminate()
            assert manager.playback_session is None
            assert manager.active_scene is None
            assert not has_scoped_sources()
            assert random_stream(COUNTING_STREAM_NAME).getstate() == expected_state
            playback_cleanup.assert_called_once()
            live_cleanup.assert_called_once()
            assert outcome_reason(manager) == 'quit'

    @pytest.mark.draws_frames
    def test_the_runs_end_drops_a_requested_playback(self, tmp_path):
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=RECORDED_FRAMES)
        with running_scene(CountingScene) as manager:
            start_playback_from_recording(
                manager=manager, path=recording_path, then=active_counting_scene(manager)
            )
            manager.terminate()
            assert manager._requested_playback is None
            assert manager.playback_session is None


class TestPolledInputInAPlayback:
    """The playback scene polls the recording's input; the live scene gets its own back."""

    @pytest.mark.draws_frames
    def test_polled_input_does_not_leak_either_way(self, tmp_path, mocker: MockerFixture):
        recording_path = record_counting_scene(
            tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES, scene_class=InputReadingScene
        )
        with running_scene(InputReadingScene) as manager:
            live_input = dataclasses.replace(IDLE_INPUT, mouse_position=SCRIPTED_MOUSE_POSITION)
            mocker.patch.object(active_sources(), 'input_snapshot', return_value=live_input)
            live_scene = required(manager.active_scene, what='the running scene')
            assert isinstance(live_scene, InputReadingScene)
            step(manager, frames=2)
            assert live_scene.mouse_positions[-1] == SCRIPTED_MOUSE_POSITION
            start_playback_from_recording(manager=manager, path=recording_path, then=live_scene)
            step(manager)
            playback_scene = required(manager.active_scene, what='the running scene')
            assert isinstance(playback_scene, InputReadingScene)
            # Its first tick reads the input before the recording's first frame: idle
            assert playback_scene.mouse_positions == [IDLE_INPUT.mouse_position]
            step(manager, frames=SHORT_RECORDED_FRAMES - 1)
            assert manager.active_scene is live_scene
            assert current_input() == live_input
            step(manager)
            assert live_scene.mouse_positions[-1] == SCRIPTED_MOUSE_POSITION


def midi_message(
    *, status: int, data1: int = 60, data2: int = 0, vice_id: int = 0
) -> pygame.event.Event:
    """Return a MIDIIN event as ``pygame.midi.midis2events`` builds it.

    Returns:
        The event.

    """
    return pygame.event.Event(
        pygame.MIDIIN,
        status=status,
        data1=data1,
        data2=data2,
        data3=0,
        timestamp=7,
        vice_id=vice_id,
    )


# (status, velocity) of what lets a note go: note-offs, on two channels, and a note-on at velocity
# 0, which is one (the MIDI 1.0 specification)
MIDI_NOTE_RELEASES = [(0x80, 64), (0x8F, 0), (0x90, 0)]
# (controller, value) of the control changes that let something go: a switch pedal off (64-69,
# below 64) and the channel mode messages that silence a channel or reset its controllers
MIDI_CONTROL_RELEASES = [(64, 0), (69, 63), (120, 0), (121, 0), (123, 0), (127, 0)]
# (status, data1, data2) of where a continuous control was left: the live game gets the latest
MIDI_CONTROLS = [
    (0xB0, 1, 30),  # The modulation wheel
    (0xB0, 64, 64),  # The sustain pedal, pressed and held
    (0xB0, 0, 5),
    (0xB0, 119, 0),
    (0xA0, 60, 20),  # Polyphonic pressure
    (0xD0, 20, 0),  # Channel pressure
    (0xE0, 0, 64),  # Pitch bend
]
# (status, data1, data2) of what is no press, release or control: it reaches nothing
MIDI_MOTION = [
    (0xB0, 122, 0),  # Local control
    # Registered and other parameters: data entry and their numbers
    *((0xB0, control, 1) for control in (6, 38, 96, 97, 98, 99, 100, 101)),
    (0xC0, 5, 0),  # A program change
    (0xF0, 0, 0),  # A system-exclusive message
    (0xF8, 0, 0),  # The MIDI clock
    (0xFF, 0, 0),  # A system reset
]


class MidiMarkerScene(CountingScene):
    """Keeps the MIDI messages it hears; each moves its marker by its values."""

    def __init__(
        self: Self,
        options: dict[str, Any] | None = None,
        groups: pygame.sprite.LayeredDirty[Any] | None = None,
    ) -> None:
        """Start with nothing heard.

        Args:
            options: The game's options.
            groups: The sprite group.

        """
        super().__init__(options=options, groups=groups)
        self.messages: list[tuple[int, int, int]] = []

    @override
    def on_midi_in_event(self: Self, event: HashableEvent) -> None:
        """Keep the message and move the marker (a lost or extra one diverges)."""
        self.messages.append((event.status, event.data1, event.data2))
        self.marker.rect.y += 1 + event.data2


# (messages pumped during a scope, one frame each; what the live game hears after it)
MIDI_CONTROL_SEQUENCES = {
    'a wheel that springs back': (
        [(0xE0, 0, 90), (0xE0, 0, 100), (0xE0, 0, 64)],
        [(0xE0, 0, 64)],
    ),
    'each in the order of its latest message': (
        [(0xE0, 0, 90), (0x80, 60, 0), (0xB0, 1, 9), (0xE0, 0, 64), (0x80, 61, 0)],
        [(0x80, 60, 0), (0xB0, 1, 9), (0xE0, 0, 64), (0x80, 61, 0)],
    ),
    'channels and controls apart': (
        [(0xE0, 0, 1), (0xE1, 0, 2), (0xB0, 1, 3), (0xB0, 2, 4), (0xA0, 60, 5), (0xA0, 61, 6)],
        [(0xE0, 0, 1), (0xE1, 0, 2), (0xB0, 1, 3), (0xB0, 2, 4), (0xA0, 60, 5), (0xA0, 61, 6)],
    ),
    'the first and last controllers': (
        [(0xB0, 0, 1), (0xB0, 119, 2), (0xB0, 119, 3)],
        [(0xB0, 0, 1), (0xB0, 119, 3)],
    ),
    'the last pedal let go and pressed': (
        [(0xB0, 69, 0), (0xB0, 69, 127)],
        [(0xB0, 69, 0), (0xB0, 69, 127)],
    ),
    'past the last pedal only the latest': (
        [(0xB0, 70, 0), (0xB0, 70, 127), (0xB0, 63, 0), (0xB0, 63, 127)],
        [(0xB0, 70, 127), (0xB0, 63, 127)],
    ),
    'a pedal pressed and held': (
        [(0xB0, 64, 127)],
        [(0xB0, 64, 127)],
    ),
    'a pedal let go': (
        [(0xB0, 64, 127), (0xB0, 64, 0)],
        [(0xB0, 64, 0)],
    ),
    'a pedal let go and pressed again keeps both': (
        [(0xB0, 64, 0), (0xB0, 64, 100), (0xB0, 64, 127)],
        [(0xB0, 64, 0), (0xB0, 64, 127)],
    ),
    'a pedal pumped': (
        [(0xB0, 64, 0), (0xB0, 64, 127), (0xB0, 64, 10), (0xB0, 64, 127)],
        [(0xB0, 64, 10), (0xB0, 64, 127)],
    ),
    'a pedal pressed further keeps its place before a note-off': (
        [(0xB0, 64, 70), (0x80, 60, 0), (0xB0, 64, 127)],
        [(0xB0, 64, 127), (0x80, 60, 0)],
    ),
    'a pedal pressed again after a release goes after it': (
        [(0xB0, 64, 70), (0xB0, 64, 0), (0x80, 60, 0), (0xB0, 64, 80), (0xB0, 64, 90)],
        [(0xB0, 64, 0), (0x80, 60, 0), (0xB0, 64, 90)],
    ),
    'the controllers beside the parameter numbers and data': (
        [(0xB0, control, 1) for control in (5, 7, 37, 39, 95, 102)],
        [(0xB0, control, 1) for control in (5, 7, 37, 39, 95, 102)],
    ),
    'two pedals pressed': (
        [(0xB0, 64, 70), (0xB0, 66, 80)],
        [(0xB0, 64, 70), (0xB0, 66, 80)],
    ),
    'a reset then a move': (
        [(0xB0, 1, 9), (0xB0, 121, 0), (0xB0, 2, 4)],
        [(0xB0, 1, 9), (0xB0, 121, 0), (0xB0, 2, 4)],
    ),
    'pressure let up': (
        [(0xD0, 90, 0), (0xD0, 0, 0)],
        [(0xD0, 0, 0)],
    ),
}


class TestContinuousMidiControlsDuringAScope:
    """MIDI has no polled state: the live game gets where each control was left (Ruling J)."""

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        ('messages', 'heard'),
        MIDI_CONTROL_SEQUENCES.values(),
        ids=MIDI_CONTROL_SEQUENCES.keys(),
    )
    def test_the_latest_of_each_control_reaches_the_live_game_after_the_scope(
        self, tmp_path, messages, heard
    ):
        frames = len(messages) + 2
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=frames)
        with running_scene(MidiMarkerScene) as manager:
            live_scene = required(manager.active_scene, what='the running scene')
            assert isinstance(live_scene, MidiMarkerScene)
            assert start_playback_from_recording(
                manager=manager, path=recording_path, then=live_scene
            )
            step(manager)
            for status, data1, data2 in messages:
                step(manager, midi_message(status=status, data1=data1, data2=data2))
            step(manager)
            assert outcome_reason(manager) == 'end_of_recording'
            assert live_scene.messages == []
            step(manager, frames=2)
            assert live_scene.messages == heard

    @pytest.mark.draws_frames
    def test_ports_are_kept_apart(self, tmp_path):
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
        with running_scene(MidiMarkerScene) as manager:
            live_scene = required(manager.active_scene, what='the running scene')
            assert isinstance(live_scene, MidiMarkerScene)
            assert start_playback_from_recording(
                manager=manager, path=recording_path, then=live_scene
            )
            step(manager)
            step(
                manager,
                midi_message(status=0xE0, data1=0, data2=1, vice_id=0),
                midi_message(status=0xE0, data1=0, data2=2, vice_id=3),
            )
            step(manager, frames=SHORT_RECORDED_FRAMES)
            assert [data2 for _status, _data1, data2 in live_scene.messages] == [1, 2]

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        ('status', 'control'), [(0xE0, 0), (0xB0, 64)], ids=['wheel', 'pedal pressed']
    )
    def test_the_live_games_own_post_is_never_taken_for_the_players(
        self, tmp_path, status: int, control: int
    ):
        """A MIDIIN the live game posted before the scope stays held beside a later one."""
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
        with running_scene(MidiMarkerScene) as manager:
            live_scene = required(manager.active_scene, what='the running scene')
            assert isinstance(live_scene, MidiMarkerScene)
            assert start_playback_from_recording(
                manager=manager, path=recording_path, then=live_scene
            )
            post_event(midi_message(status=status, data1=control, data2=101))
            step(manager)
            step(manager, midi_message(status=status, data1=control, data2=102))
            step(manager, frames=SHORT_RECORDED_FRAMES)
            assert [data2 for _status, _data1, data2 in live_scene.messages] == [101, 102]

    @pytest.mark.draws_frames
    def test_a_session_recorded_across_a_scope_with_a_wheel_replays_exactly(self, tmp_path):
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)

        def play_in_the_session(manager: Any, *, is_live: bool) -> None:
            live_scene = required(manager.active_scene, what='the running scene')
            assert isinstance(live_scene, MidiMarkerScene)

            def step_with(*events: pygame.event.Event) -> None:
                step(manager, *(events if is_live else ()))

            step(manager, frames=LIVE_FRAMES_BEFORE)
            start_playback_from_recording(manager=manager, path=recording_path, then=live_scene)
            step_with(midi_message(status=0xE0, data1=0, data2=100))
            step_with(
                midi_message(status=0x80),
                midi_message(status=0xE0, data1=0, data2=64),
                midi_message(status=0xF8),
            )
            step(manager, frames=SHORT_RECORDED_FRAMES - 2)
            assert outcome_reason(manager) == 'end_of_recording'
            assert live_scene.messages == []
            step(manager, frames=LIVE_FRAMES_AFTER)
            assert live_scene.messages == [(0x80, 60, 0), (0xE0, 0, 64)]

        session_path = record_a_session_then_replay_it(
            tmp_path=tmp_path,
            play_in_the_session=play_in_the_session,
            scene_class=MidiMarkerScene,
        )
        _header, frames = recorded_trace(path=session_path)
        (redelivered,) = [
            frame[REDELIVERED_EVENTS_FIELD] for frame in frames if REDELIVERED_EVENTS_FIELD in frame
        ]
        assert [
            (record[EVENT_TYPE_FIELD], record[EVENT_ORIGIN_FIELD]) for record in redelivered
        ] == [(pygame.MIDIIN, 'external')] * 2


class TestMidiPortsOfAPlayedFile:
    """A recording file's scope opens the ports its run named, read from its real header."""

    @pytest.mark.expected_log(
        'WARNING', 'game.replay.playback', 'No demo: the recording cannot be replayed'
    )
    @pytest.mark.draws_frames
    @pytest.mark.parametrize('malformed', MALFORMED_PORT_NAMES)
    def test_a_file_with_malformed_port_names_is_refused(self, tmp_path, caplog, malformed):
        """As a replay refuses it (tests/replay/test_midi_port_replays.py): no scope begins."""
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
        rewrite_recording(
            recording_path=recording_path,
            change=lambda trace: trace['options'].update(midi_input=malformed),
        )
        with running_scene(CountingScene) as manager:
            assert not start_playback_from_recording(
                manager=manager, path=recording_path, then=active_counting_scene(manager)
            )
            step(manager)
            assert manager.playback_session is None
        assert 'cannot be replayed' in caplog.text

    PORTS = (
        MidiPortInfo(interface='CoreMIDI', name='Keys', is_input=True, is_output=False),
        MidiPortInfo(interface='CoreMIDI', name='Pads', is_input=True, is_output=False),
    )

    @pytest.mark.draws_frames
    # The recording holds its ports but no enumeration answers: each question asked is answered
    # from the recorded ports, with one warning per question (two ports asked about twice; one once)
    @pytest.mark.parametrize(
        'recorded_name',
        [
            pytest.param(
                'Pads',
                marks=pytest.mark.expected_log(
                    'WARNING', 'game.input.devices', 'is not in the recording', count=5
                ),
            ),
            pytest.param(
                None,
                marks=pytest.mark.expected_log(
                    'WARNING', 'game.input.devices', 'is not in the recording', count=2
                ),
            ),
        ],
    )
    def test_the_scope_holds_the_recorded_runs_ports(
        self, tmp_path, mocker: MockerFixture, caplog, recorded_name: str | None
    ):
        """Pads recorded, Keys live; or none recorded: then its door is asked nothing of MIDI."""
        caplog.set_level('WARNING')
        use_stand_in_midi_ports(mocker=mocker, midi_ports=self.PORTS)
        recording_path = record_counting_scene(
            tmp_path=tmp_path,
            frames=SHORT_RECORDED_FRAMES,
            extra_arguments=[] if recorded_name is None else ['--midi-input', recorded_name],
        )
        use_stand_in_midi_ports(mocker=mocker, midi_ports=self.PORTS)
        with running_scene(CountingScene, extra_arguments=['--midi-input', 'Keys']) as manager:
            engine = manager.game_engine
            assert engine is not None
            live_ports = engine.midi_manager.ports
            caplog.clear()
            asked = [
                mocker.spy(ReplayDeviceRegistry, name)
                for name in ('midi_port_count', 'midi_port_info', 'open_midi_input')
            ]
            assert start_playback_from_recording(
                manager=manager, path=recording_path, then=active_counting_scene(manager)
            )
            step(manager)
            assert manager.playback_session is not None
            assert [proxy.descriptor.name for proxy in engine.midi_manager.ports.values()] == (
                [] if recorded_name is None else [recorded_name]
            )
            assert all(
                type(proxy.port) is ReplayMidiInput for proxy in engine.midi_manager.ports.values()
            )
            assert [spy.call_count > 0 for spy in asked] == [recorded_name is not None] * 3
            step(manager, frames=SHORT_RECORDED_FRAMES)
            assert outcome_reason(manager) == 'end_of_recording'
            assert engine.midi_manager.ports is live_ports
            assert list(live_ports) == [(MIDI_INPUT_KIND, 0)]
        assert [
            record.getMessage() for record in caplog.records if record.levelno >= logging.WARNING
        ] == []


class TestLiveMidiInputDuringAScope:
    """MIDI input is the player's, as a joystick's: presses end a demo, motion reaches nothing."""

    @pytest.mark.draws_frames
    def test_a_note_ends_a_demo_as_a_button_press_does(self, tmp_path):
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=RECORDED_FRAMES)
        with running_scene(CountingScene) as manager:
            assert start_playback_from_recording(
                manager=manager,
                path=recording_path,
                then=active_counting_scene(manager),
                options=PlaybackOptions(exit_on_input=True),
            )
            step(manager)
            # A pedal or another control, motion and releases are not a press
            step(
                manager,
                *(
                    midi_message(status=status, data1=data1, data2=data2)
                    for status, data1, data2 in [*MIDI_CONTROLS, *MIDI_MOTION]
                ),
            )
            step(manager, midi_message(status=0x80))
            assert manager.playback_session is not None
            step(manager, midi_message(status=0x9F, data2=1))
            assert outcome_reason(manager) == 'exit_input'

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('message', [(0x90, 60, 100), *MIDI_MOTION])
    def test_presses_and_motion_reach_nothing(
        self, tmp_path, mocker: MockerFixture, message: tuple[int, int, int]
    ):
        """Not the played scene (no divergence), and not the live game afterwards."""
        status, data1, data2 = message
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
        with running_scene(CountingScene) as manager:
            engine = manager.game_engine
            assert engine is not None
            handled = mocker.spy(engine.midi_manager, 'on_midi_in_event')
            assert start_playback_from_recording(
                manager=manager, path=recording_path, then=active_counting_scene(manager)
            )
            step(manager)
            step(manager, midi_message(status=status, data1=data1, data2=data2))
            step(manager, frames=SHORT_RECORDED_FRAMES - 2)
            assert outcome_reason(manager) == 'end_of_recording'
            step(manager, frames=2)
            handled.assert_not_called()
            # The live game hears the port again, so the silence above is measured
            step(manager, midi_message(status=0x90, data2=100))
            handled.assert_called_once()

    @pytest.mark.draws_frames
    def test_a_midi_event_with_no_message_is_motion(self, tmp_path):
        """A tool's input post may hold no status: neither a press nor a release."""
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
        with running_scene(CountingScene) as manager:
            assert start_playback_from_recording(
                manager=manager,
                path=recording_path,
                then=active_counting_scene(manager),
                options=PlaybackOptions(exit_on_input=True),
            )
            step(manager)
            step(manager, pygame.event.Event(pygame.MIDIIN, {}))
            session = manager.playback_session
            assert session is not None
            assert session.sources.held_live_events == []


class TestLiveEventsKeptThroughAPlayback:
    """The live game's events that arrive during a scope reach it after the scope."""

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        'held_event',
        [
            pygame.event.Event(pygame.KEYUP, key=pygame.K_SPACE, mod=0, unicode='', scancode=0),
            pygame.event.Event(pygame.AUDIODEVICEADDED, which=0, iscapture=0),
            pygame.event.Event(pygame.WINDOWRESIZED, x=640, y=480),
            *(midi_message(status=status, data2=data2) for status, data2 in MIDI_NOTE_RELEASES),
            *(
                midi_message(status=0xB0, data1=control, data2=value)
                for control, value in MIDI_CONTROL_RELEASES
            ),
        ],
        ids=[
            'release',
            'device',
            'window',
            *(f'midi-note-{status:x}-{data2}' for status, data2 in MIDI_NOTE_RELEASES),
            *(f'midi-control-{control}-{value}' for control, value in MIDI_CONTROL_RELEASES),
        ],
    )
    def test_held_external_events_are_delivered_after_the_scope(
        self, tmp_path, mocker: MockerFixture, held_event
    ):
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
        with running_scene(CountingScene) as manager:
            engine = manager.game_engine
            assert engine is not None
            start_playback_from_recording(
                manager=manager, path=recording_path, then=active_counting_scene(manager)
            )
            step(manager)
            step(manager, held_event)
            step(manager, frames=SHORT_RECORDED_FRAMES - 2)
            assert manager.playback_session is None
            pump = mocker.spy(engine, '_pump_events')
            step(manager)
            assert [event.type for event in pump.spy_return] == [held_event.type]
            assert pump.spy_return[0].dict == held_event.dict

    @pytest.mark.draws_frames
    def test_live_posts_queued_before_the_scope_are_posted_again_after_it(
        self, tmp_path, mocker: MockerFixture
    ):
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
        with running_scene(CountingScene) as manager:
            engine = manager.game_engine
            assert engine is not None
            start_playback_from_recording(
                manager=manager, path=recording_path, then=active_counting_scene(manager)
            )
            post_event(pygame.event.Event(pygame.USEREVENT, {'live': True}))
            step(manager, frames=SHORT_RECORDED_FRAMES)
            assert manager.playback_session is None
            pump = mocker.spy(engine, '_pump_events')
            step(manager)
            assert [(event.type, event.dict) for event in pump.spy_return] == [
                (pygame.USEREVENT, {'live': True})
            ]


# The actions HeldInputScene binds, one per input path a release can take
STICK_ACTION = 'move_right'
# Two players' joysticks of the same type, each its own action on the same axis
PLAYER_ONE_ACTION = 'player_one_right'
PLAYER_TWO_ACTION = 'player_two_right'
TRIGGER_ACTION = 'accelerate'
KEY_ACTION = 'jump'
JOYSTICK_BUTTON_ACTION = 'fire'
CONTROLLER_BUTTON_ACTION = 'block'
STICK_ACTION_THRESHOLD = 0.3
TRIGGER_ACTION_THRESHOLD = 0.5
STAND_IN_JOYSTICK_BUTTON = 1
STICK_FULL_RIGHT = 1.0
STICK_AT_REST = 0.05  # Inside DEFAULT_DEADZONE (0.15): a joystick-layer stick at rest
# Past the deadzone and short of STICK_ACTION_THRESHOLD: a drifting stick let go
STICK_SETTLED_SHORT_OF_THE_THRESHOLD = 0.2
STICK_PART_DOWN = 0.8
CONTROLLER_STICK_FULL_RIGHT = 32767  # A raw SDL controller axis value
CONTROLLER_STICK_AT_REST = 0
# On the joystick layer a trigger rests at -1.0 and is fully pressed at 1.0 (0.0 is half way)
JOYSTICK_TRIGGER_AT_REST = -1.0
JOYSTICK_TRIGGER_FULLY_PRESSED = 1.0
HAT_PUSHED_RIGHT = (1, 0)
HAT_PUSHED_UP = (0, 1)
HAT_CENTERED = (0, 0)
# A second stand-in joystick of STAND_IN_STICK's make: device index 2, instance id 6
SECOND_STAND_IN_STICK = dataclasses.replace(STAND_IN_STICK, device_index=2, instance_id=6)
JITTER_SAMPLES = 500
JITTER_AMPLITUDE = 0.02  # A stick at rest wavering, well inside the deadzone


def held_input_actions() -> ActionMap:
    """Build an ActionMap with one action on each input path: stick, trigger, key and buttons.

    Returns:
        The ActionMap ('auto': both the joystick and controller families).

    """
    actions = ActionMap(input_mode='auto')
    actions.bind(
        STICK_ACTION, controller_axis=(pygame.CONTROLLER_AXIS_LEFTX, STICK_ACTION_THRESHOLD)
    )
    actions.bind(
        TRIGGER_ACTION,
        controller_axis=(pygame.CONTROLLER_AXIS_TRIGGERRIGHT, TRIGGER_ACTION_THRESHOLD),
        trigger=True,
    )
    actions.bind(KEY_ACTION, keyboard=pygame.K_SPACE)
    for action, device in (
        (PLAYER_ONE_ACTION, STAND_IN_STICK),
        (PLAYER_TWO_ACTION, SECOND_STAND_IN_STICK),
    ):
        actions.bind(
            action,
            controller_axis=(pygame.CONTROLLER_AXIS_LEFTX, STICK_ACTION_THRESHOLD),
            instance_id=device.instance_id,
        )
    actions.bind(JOYSTICK_BUTTON_ACTION, joystick_button=STAND_IN_JOYSTICK_BUTTON)
    actions.bind(CONTROLLER_BUTTON_ACTION, controller_layer_button=pygame.CONTROLLER_BUTTON_B)
    return actions


class HeldInputScene(CountingScene):
    """A live game that keeps held input as a game does: an ActionMap fed from its events.

    It also keeps each hat's position from its events, as a game that reads no ActionMap for
    the hat does (ActionMap binds no hat), and every stick and hat motion it receives
    (``motions``: its type, device, axis or hat, and value).
    """

    def __init__(
        self: Self,
        options: dict[str, Any] | None = None,
        groups: pygame.sprite.LayeredDirty[Any] | None = None,
    ) -> None:
        """Start with nothing held."""
        super().__init__(options=options, groups=groups)
        self.actions = held_input_actions()
        self.hat_positions: dict[int, tuple[int, int]] = {}
        self.motions: list[tuple[int, int, int, Any]] = []

    @override
    def on_key_down_event(self: Self, event: KeyEvent) -> None:
        """Feed the press to the ActionMap, then to the base Scene."""
        self.actions.handle_event(event)
        super().on_key_down_event(event)

    @override
    def on_key_up_event(self: Self, event: KeyEvent) -> None:
        """Feed the release to the ActionMap, then to the base Scene."""
        self.actions.handle_event(event)
        super().on_key_up_event(event)

    @override
    def on_joy_button_down_event(self: Self, event: JoyButtonEvent) -> None:
        """Feed the press to the ActionMap."""
        self.actions.handle_event(event)

    @override
    def on_joy_button_up_event(self: Self, event: JoyButtonEvent) -> None:
        """Feed the release to the ActionMap."""
        self.actions.handle_event(event)

    @override
    def on_controller_button_down_event(self: Self, event: ControllerButtonEvent) -> None:
        """Feed the press to the ActionMap."""
        self.actions.handle_event(event)

    @override
    def on_controller_button_up_event(self: Self, event: ControllerButtonEvent) -> None:
        """Feed the release to the ActionMap."""
        self.actions.handle_event(event)

    def on_joy_axis_motion_event(self: Self, event: JoyAxisEvent) -> None:
        """Feed the stick's motion to the ActionMap."""
        self.motions.append((event.type, event.instance_id, event.axis, event.value))
        self.actions.handle_event(event)

    def on_controller_axis_motion_event(self: Self, event: ControllerAxisEvent) -> None:
        """Feed the stick's motion to the ActionMap."""
        self.motions.append((event.type, event.instance_id, event.axis, event.value))
        self.actions.handle_event(event)

    def on_joy_hat_motion_event(self: Self, event: JoyHatEvent) -> None:
        """Keep the hat's position."""
        self.motions.append((event.type, event.instance_id, event.hat, tuple(event.value)))
        self.hat_positions[event.hat] = tuple(event.value)


def run_a_scope_between(
    *,
    tmp_path: Path,
    before: pygame.event.Event | None,
    during: Sequence[pygame.event.Event],
    is_pushed: Callable[[HeldInputScene], bool],
) -> HeldInputScene:
    """Run a live HeldInputScene: ``before`` live, then a real scope with ``during`` in it.

    The scope plays a recording, as a demo or instant replay does; ``during`` arrives live in its
    second frame, in order. One live frame runs after the scope, so anything held for the live
    game has been delivered; the scene's ``motions`` are then only those delivered in it.

    Args:
        tmp_path: Where the recording goes.
        before: The live event before the scope (a press, a pushed stick or hat), or None for
            nothing.
        during: The live events during the scope (a release, a press, motion).
        is_pushed: Whether the live scene holds the input; checked after ``before`` (True after
            an event, False after None), so a press that never reached the live game cannot
            pass for a release that did.

    Returns:
        The live scene, after the scope.

    """
    recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
    with running_scene(HeldInputScene) as manager:
        # Plugged in once the game runs: SDL announces each, as it does a hot plug
        install_stand_in_devices(descriptors=[STAND_IN_STICK, STAND_IN_PAD, SECOND_STAND_IN_STICK])
        step(
            manager,
            *(
                pygame.event.Event(
                    pygame.JOYDEVICEADDED, device_index=device.device_index, guid=device.guid
                )
                for device in (STAND_IN_STICK, SECOND_STAND_IN_STICK)
            ),
            pygame.event.Event(
                pygame.CONTROLLERDEVICEADDED,
                device_index=STAND_IN_PAD.device_index,
                guid=STAND_IN_PAD.guid,
            ),
        )
        live_scene = manager.active_scene
        assert isinstance(live_scene, HeldInputScene)
        step(manager, *([] if before is None else [before]))
        # pytest.fail, not assert: a broken set-up is told apart from the result asserted
        if is_pushed(live_scene) is (before is None):
            pytest.fail(f'After {before} the live game holds the wrong input')
        if not start_playback_from_recording(manager=manager, path=recording_path, then=live_scene):
            pytest.fail('The scope never started')
        step(manager)
        step(manager, *during)
        step(manager, frames=SHORT_RECORDED_FRAMES - 2)
        if manager.playback_session is not None or manager.active_scene is not live_scene:
            pytest.fail('The scope never ended back in the live scene')
        live_scene.motions.clear()
        step(manager)
    return live_scene


def stand_in_stick_x(value: float) -> pygame.event.Event:
    """Build the stand-in joystick's left-stick x motion.

    Args:
        value: The normalized stick position.

    Returns:
        The JOYAXISMOTION event.

    """
    return stand_in_joystick_axis(axis=pygame.CONTROLLER_AXIS_LEFTX, value=value)


def stand_in_joystick_axis(*, axis: int, value: float) -> pygame.event.Event:
    """Build a motion of one of the stand-in joystick's axes (the joystick layer).

    Args:
        axis: The axis number (a trigger's too: the joystick layer numbers them alike).
        value: The normalized position, -1.0 to 1.0.

    Returns:
        The JOYAXISMOTION event.

    """
    return pygame.event.Event(
        pygame.JOYAXISMOTION, instance_id=STAND_IN_STICK.instance_id, axis=axis, value=value
    )


def stand_in_hat(position: tuple[int, int]) -> pygame.event.Event:
    """Build a motion of the stand-in joystick's hat 0.

    Returns:
        The JOYHATMOTION event.

    """
    return pygame.event.Event(
        pygame.JOYHATMOTION, instance_id=STAND_IN_STICK.instance_id, hat=0, value=position
    )


def jittering_at_rest() -> list[pygame.event.Event]:
    """Build JITTER_SAMPLES left-stick x motions of the stand-in joystick wavering at rest.

    Returns:
        The events, the last at +JITTER_AMPLITUDE.

    """
    return [
        stand_in_stick_x(JITTER_AMPLITUDE if sample % 2 else -JITTER_AMPLITUDE)
        for sample in range(JITTER_SAMPLES)
    ]


def key_event(event_type: int) -> pygame.event.Event:
    """Build a space key press or release, with the fields SDL gives it.

    Returns:
        The event.

    """
    return pygame.event.Event(event_type, key=pygame.K_SPACE, mod=0, unicode='', scancode=0)


class TestHeldInputLetGoDuringAScope:
    """After a demo or instant replay the live game's held input is the devices' real state.

    Releases (key up, button up) are held through the scope for the live game; presses are
    dropped. Each stick axis and hat is held as its latest value during the scope
    (``PLAYBACK_LATEST_HELD_EVENT_TYPES``), at rest or not, and delivered once after it. Before,
    all motion was dropped and an ActionMap stick action stayed held after a demo; then only
    motion back to rest was held, which missed triggers, re-pushes and drifting sticks
    (bugs/2026-12-13-a-stick-let-go-during-a-playback-scope-stays-held.md).
    """

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        ('action', 'pressed', 'released'),
        [
            pytest.param(KEY_ACTION, key_event(pygame.KEYDOWN), key_event(pygame.KEYUP), id='key'),
            pytest.param(
                JOYSTICK_BUTTON_ACTION,
                pygame.event.Event(
                    pygame.JOYBUTTONDOWN,
                    instance_id=STAND_IN_STICK.instance_id,
                    button=STAND_IN_JOYSTICK_BUTTON,
                ),
                pygame.event.Event(
                    pygame.JOYBUTTONUP,
                    instance_id=STAND_IN_STICK.instance_id,
                    button=STAND_IN_JOYSTICK_BUTTON,
                ),
                id='joystick-button',
            ),
            pytest.param(
                CONTROLLER_BUTTON_ACTION,
                pygame.event.Event(
                    pygame.CONTROLLERBUTTONDOWN,
                    instance_id=STAND_IN_PAD.instance_id,
                    button=pygame.CONTROLLER_BUTTON_B,
                ),
                pygame.event.Event(
                    pygame.CONTROLLERBUTTONUP,
                    instance_id=STAND_IN_PAD.instance_id,
                    button=pygame.CONTROLLER_BUTTON_B,
                ),
                id='controller-button',
            ),
            pytest.param(
                STICK_ACTION,
                pygame.event.Event(
                    pygame.JOYAXISMOTION,
                    instance_id=STAND_IN_STICK.instance_id,
                    axis=pygame.CONTROLLER_AXIS_LEFTX,
                    value=STICK_FULL_RIGHT,
                ),
                pygame.event.Event(
                    pygame.JOYAXISMOTION,
                    instance_id=STAND_IN_STICK.instance_id,
                    axis=pygame.CONTROLLER_AXIS_LEFTX,
                    value=STICK_AT_REST,
                ),
                id='joystick-stick',
            ),
            pytest.param(
                STICK_ACTION,
                pygame.event.Event(
                    pygame.CONTROLLERAXISMOTION,
                    instance_id=STAND_IN_PAD.instance_id,
                    axis=pygame.CONTROLLER_AXIS_LEFTX,
                    value=CONTROLLER_STICK_FULL_RIGHT,
                ),
                pygame.event.Event(
                    pygame.CONTROLLERAXISMOTION,
                    instance_id=STAND_IN_PAD.instance_id,
                    axis=pygame.CONTROLLER_AXIS_LEFTX,
                    value=CONTROLLER_STICK_AT_REST,
                ),
                id='controller-stick',
            ),
        ],
    )
    def test_an_action_held_before_and_let_go_during_is_not_held_after(
        self, tmp_path, action, pressed, released
    ):
        live_scene = run_a_scope_between(
            tmp_path=tmp_path,
            before=pressed,
            during=[released],
            is_pushed=lambda scene: scene.actions.is_held(action),
        )

        assert not live_scene.actions.is_held(action)

    @pytest.mark.draws_frames
    def test_a_hat_pushed_before_and_centered_during_is_centered_after(self, tmp_path):
        live_scene = run_a_scope_between(
            tmp_path=tmp_path,
            before=stand_in_hat(HAT_PUSHED_RIGHT),
            during=[stand_in_hat(HAT_CENTERED)],
            is_pushed=lambda scene: scene.hat_positions == {0: HAT_PUSHED_RIGHT},
        )

        assert live_scene.hat_positions == {0: HAT_CENTERED}

    @pytest.mark.draws_frames
    def test_a_hat_moved_through_center_ends_where_it_was_left(self, tmp_path):
        live_scene = run_a_scope_between(
            tmp_path=tmp_path,
            before=stand_in_hat(HAT_PUSHED_RIGHT),
            during=[stand_in_hat(HAT_CENTERED), stand_in_hat(HAT_PUSHED_UP)],
            is_pushed=lambda scene: scene.hat_positions == {0: HAT_PUSHED_RIGHT},
        )

        assert live_scene.hat_positions == {0: HAT_PUSHED_UP}
        assert live_scene.motions == [
            (pygame.JOYHATMOTION, STAND_IN_STICK.instance_id, 0, HAT_PUSHED_UP)
        ]

    @pytest.mark.draws_frames
    def test_a_stick_let_go_and_pushed_again_ends_pushed(self, tmp_path):
        live_scene = run_a_scope_between(
            tmp_path=tmp_path,
            before=stand_in_stick_x(STICK_FULL_RIGHT),
            during=[stand_in_stick_x(STICK_AT_REST), stand_in_stick_x(STICK_FULL_RIGHT)],
            is_pushed=lambda scene: scene.actions.is_held(STICK_ACTION),
        )

        assert live_scene.actions.is_held(STICK_ACTION)

    @pytest.mark.draws_frames
    def test_a_stick_settling_short_of_the_threshold_ends_where_the_action_map_puts_it(
        self, tmp_path
    ):
        """A drifting stick left past the deadzone but short of the binding's threshold.

        The game's own ActionMap decides (released below its threshold): the scope delivers the
        value the stick was left at, not a judgment of its own on where rest is.
        """
        live_scene = run_a_scope_between(
            tmp_path=tmp_path,
            before=stand_in_stick_x(STICK_FULL_RIGHT),
            during=[stand_in_stick_x(0.6), stand_in_stick_x(STICK_SETTLED_SHORT_OF_THE_THRESHOLD)],
            is_pushed=lambda scene: scene.actions.is_held(STICK_ACTION),
        )

        assert not live_scene.actions.is_held(STICK_ACTION)
        assert live_scene.actions.axis_value(STICK_ACTION) == pytest.approx(
            STICK_SETTLED_SHORT_OF_THE_THRESHOLD
        )

    @pytest.mark.draws_frames
    def test_a_joystick_layer_trigger_let_go_during_a_scope_ends_released(self, tmp_path):
        """A trigger rests at -1.0 on the joystick layer: its half-way 0.1 is not a release."""
        live_scene = run_a_scope_between(
            tmp_path=tmp_path,
            before=stand_in_joystick_axis(
                axis=pygame.CONTROLLER_AXIS_TRIGGERRIGHT, value=JOYSTICK_TRIGGER_FULLY_PRESSED
            ),
            during=[
                stand_in_joystick_axis(axis=pygame.CONTROLLER_AXIS_TRIGGERRIGHT, value=value)
                for value in (0.6, 0.1, -0.5, JOYSTICK_TRIGGER_AT_REST)
            ],
            is_pushed=lambda scene: scene.actions.is_held(TRIGGER_ACTION),
        )

        assert not live_scene.actions.is_held(TRIGGER_ACTION)
        assert live_scene.actions.axis_value(TRIGGER_ACTION) == 0.0

    @pytest.mark.draws_frames
    def test_a_joystick_layer_trigger_pressed_during_a_scope_ends_fully_pressed(self, tmp_path):
        """Its real state: pressed all the way, not a half-way sample taken for a release."""
        live_scene = run_a_scope_between(
            tmp_path=tmp_path,
            before=None,
            during=[
                stand_in_joystick_axis(axis=pygame.CONTROLLER_AXIS_TRIGGERRIGHT, value=value)
                for value in (-0.4, 0.05, 0.7, JOYSTICK_TRIGGER_FULLY_PRESSED)
            ],
            is_pushed=lambda scene: scene.actions.is_held(TRIGGER_ACTION),
        )

        assert live_scene.actions.is_held(TRIGGER_ACTION)
        assert live_scene.actions.axis_value(TRIGGER_ACTION) == 1.0

    @pytest.mark.draws_frames
    def test_each_device_and_axis_keeps_its_own_latest_value(self, tmp_path):
        """Two devices and two axes: each is held apart, in the order of its latest motion."""
        live_scene = run_a_scope_between(
            tmp_path=tmp_path,
            before=None,
            during=[
                stand_in_stick_x(STICK_FULL_RIGHT),
                stand_in_joystick_axis(axis=pygame.CONTROLLER_AXIS_LEFTY, value=STICK_PART_DOWN),
                pygame.event.Event(
                    pygame.CONTROLLERAXISMOTION,
                    instance_id=STAND_IN_PAD.instance_id,
                    axis=pygame.CONTROLLER_AXIS_LEFTX,
                    value=CONTROLLER_STICK_FULL_RIGHT,
                ),
                stand_in_stick_x(STICK_AT_REST),
            ],
            is_pushed=lambda scene: scene.actions.is_held(STICK_ACTION),
        )

        assert live_scene.motions == [
            (
                pygame.JOYAXISMOTION,
                STAND_IN_STICK.instance_id,
                pygame.CONTROLLER_AXIS_LEFTY,
                STICK_PART_DOWN,
            ),
            (
                pygame.CONTROLLERAXISMOTION,
                STAND_IN_PAD.instance_id,
                pygame.CONTROLLER_AXIS_LEFTX,
                CONTROLLER_STICK_FULL_RIGHT,
            ),
            (
                pygame.JOYAXISMOTION,
                STAND_IN_STICK.instance_id,
                pygame.CONTROLLER_AXIS_LEFTX,
                STICK_AT_REST,
            ),
        ]

    @pytest.mark.draws_frames
    @pytest.mark.expected_log(
        'WARNING',
        'game.input.devices',
        'Device enumeration controller_count(None) is not in the recording; answering 0',
    )
    @pytest.mark.expected_log(
        'WARNING',
        'game.input.devices',
        'Device enumeration joystick_count(None) is not in the recording; answering 1',
    )
    def test_a_stick_jittering_during_a_scope_is_one_delivered_and_recorded_event(self, tmp_path):
        """500 samples of a stick let go and wavering at rest become one held event.

        Only the latest is delivered after the scope, once, and a session recorded across the
        scope holds it as one record of the frame's ``redelivered_events``, as the player's
        (external); a replay of the session sorts the scope's recorded batches again and matches
        every frame. The session's recording starts after the game did, so its start-up device
        counts are not in it, and the replay's warns of each once.
        """
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
        held_after: dict[bool, bool] = {}
        delivered_after: dict[bool, list[tuple[int, int, int, Any]]] = {}
        jitter = jittering_at_rest()

        def play_in_the_session(manager: Any, *, is_live: bool) -> None:
            def step_with(*events: pygame.event.Event) -> None:
                step(manager, *(events if is_live else ()))

            step_with(
                pygame.event.Event(
                    pygame.JOYDEVICEADDED,
                    device_index=STAND_IN_STICK.device_index,
                    guid=STAND_IN_STICK.guid,
                )
            )
            live_scene = required(manager.active_scene, what='the running scene')
            assert isinstance(live_scene, HeldInputScene)
            step_with(stand_in_stick_x(STICK_FULL_RIGHT))
            assert live_scene.actions.is_held(STICK_ACTION)
            assert start_playback_from_recording(
                manager=manager, path=recording_path, then=live_scene
            )
            step(manager)
            step_with(*jitter)
            step(manager, frames=SHORT_RECORDED_FRAMES - 2)
            assert manager.playback_session is None
            live_scene.motions.clear()
            step(manager)
            held_after[is_live] = live_scene.actions.is_held(STICK_ACTION)
            delivered_after[is_live] = list(live_scene.motions)

        session_path = record_a_session_then_replay_it(
            tmp_path=tmp_path,
            play_in_the_session=play_in_the_session,
            scene_class=HeldInputScene,
            before_recording=lambda: install_stand_in_devices(descriptors=[STAND_IN_STICK]),
        )

        assert held_after == {True: False, False: False}
        latest = jitter[-1]
        assert delivered_after == {
            is_live: [(pygame.JOYAXISMOTION, latest.instance_id, latest.axis, latest.value)]
            for is_live in (True, False)
        }
        _header, frames = recorded_trace(path=session_path)
        (redelivered,) = [
            frame[REDELIVERED_EVENTS_FIELD] for frame in frames if REDELIVERED_EVENTS_FIELD in frame
        ]
        assert [
            (record[EVENT_TYPE_FIELD], record[EVENT_ORIGIN_FIELD]) for record in redelivered
        ] == [(pygame.JOYAXISMOTION, 'external')]

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        'pushed',
        [
            pygame.event.Event(
                pygame.JOYAXISMOTION,
                instance_id=STAND_IN_STICK.instance_id,
                axis=pygame.CONTROLLER_AXIS_LEFTX,
                value=STICK_FULL_RIGHT,
            ),
            pygame.event.Event(
                pygame.CONTROLLERAXISMOTION,
                instance_id=STAND_IN_PAD.instance_id,
                axis=pygame.CONTROLLER_AXIS_LEFTX,
                value=CONTROLLER_STICK_FULL_RIGHT,
            ),
            pygame.event.Event(
                pygame.JOYHATMOTION,
                instance_id=STAND_IN_STICK.instance_id,
                hat=0,
                value=HAT_PUSHED_RIGHT,
            ),
        ],
        ids=['joystick-stick', 'controller-stick', 'hat'],
    )
    def test_a_stick_or_hat_pushed_during_a_scope_ends_pushed(self, tmp_path, pushed):
        """Its real state: still pushed when the scope ends, so pushed in the live game."""

        def is_pushed(scene: HeldInputScene) -> bool:
            return scene.actions.is_held(STICK_ACTION) or bool(scene.hat_positions)

        live_scene = run_a_scope_between(
            tmp_path=tmp_path, before=None, during=[pushed], is_pushed=is_pushed
        )

        is_hat = pushed.type == pygame.JOYHATMOTION
        assert (
            live_scene.actions.is_held(STICK_ACTION),
            live_scene.actions.axis_value(STICK_ACTION),
            live_scene.hat_positions,
        ) == ((False, 0.0, {0: HAT_PUSHED_RIGHT}) if is_hat else (True, 1.0, {}))

    @pytest.mark.draws_frames
    def test_two_joysticks_of_one_make_moving_the_same_axis_each_end_at_their_own_value(
        self, tmp_path
    ):
        """Two players: the device is part of the held control, so one never replaces the other."""
        live_scene = run_a_scope_between(
            tmp_path=tmp_path,
            before=None,
            during=[
                stand_in_stick_x(STICK_FULL_RIGHT),
                pygame.event.Event(
                    pygame.JOYAXISMOTION,
                    instance_id=SECOND_STAND_IN_STICK.instance_id,
                    axis=pygame.CONTROLLER_AXIS_LEFTX,
                    value=STICK_FULL_RIGHT,
                ),
                stand_in_stick_x(STICK_AT_REST),
            ],
            is_pushed=lambda scene: scene.actions.is_held(PLAYER_TWO_ACTION),
        )

        assert (
            live_scene.actions.is_held(PLAYER_ONE_ACTION),
            live_scene.actions.is_held(PLAYER_TWO_ACTION),
        ) == (False, True)
        assert live_scene.motions == [
            (
                pygame.JOYAXISMOTION,
                SECOND_STAND_IN_STICK.instance_id,
                pygame.CONTROLLER_AXIS_LEFTX,
                STICK_FULL_RIGHT,
            ),
            (
                pygame.JOYAXISMOTION,
                STAND_IN_STICK.instance_id,
                pygame.CONTROLLER_AXIS_LEFTX,
                STICK_AT_REST,
            ),
        ]

    @pytest.mark.draws_frames
    def test_an_axis_and_a_hat_of_one_number_on_one_device_each_end_at_their_own_value(
        self, tmp_path
    ):
        """The type is part of the held control: axis 0 and hat 0 of one joystick stay apart."""
        live_scene = run_a_scope_between(
            tmp_path=tmp_path,
            before=None,
            during=[stand_in_stick_x(STICK_FULL_RIGHT), stand_in_hat(HAT_PUSHED_RIGHT)],
            is_pushed=lambda scene: scene.actions.is_held(STICK_ACTION),
        )

        assert live_scene.actions.is_held(STICK_ACTION)
        assert live_scene.hat_positions == {0: HAT_PUSHED_RIGHT}
        assert live_scene.motions == [
            (
                pygame.JOYAXISMOTION,
                STAND_IN_STICK.instance_id,
                pygame.CONTROLLER_AXIS_LEFTX,
                STICK_FULL_RIGHT,
            ),
            (pygame.JOYHATMOTION, STAND_IN_STICK.instance_id, 0, HAT_PUSHED_RIGHT),
        ]

    @pytest.mark.draws_frames
    def test_a_motion_naming_no_device_is_never_taken_for_device_zero(self, tmp_path, mocker):
        """A motion with no device field (a post, never SDL's) is held apart from instance 0."""
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
        device_zero = pygame.event.Event(
            pygame.JOYAXISMOTION, instance_id=0, axis=pygame.CONTROLLER_AXIS_LEFTX, value=0.5
        )
        naming_no_device = pygame.event.Event(
            pygame.JOYAXISMOTION, axis=pygame.CONTROLLER_AXIS_LEFTX, value=STICK_FULL_RIGHT
        )
        with running_scene(CountingScene) as manager:
            engine = required(manager.game_engine, what='the running engine')
            assert start_playback_from_recording(
                manager=manager, path=recording_path, then=active_counting_scene(manager)
            )
            step(manager)
            step(manager, device_zero, naming_no_device)
            step(manager, frames=SHORT_RECORDED_FRAMES - 2)
            assert manager.playback_session is None
            pump = mocker.spy(engine, '_pump_events')
            step(manager)

        assert [(event.type, event.dict) for event in pump.spy_return] == [
            (device_zero.type, device_zero.dict),
            (naming_no_device.type, naming_no_device.dict),
        ]


# The releases among the held types: the rest of PLAYBACK_HELD_EVENT_TYPES are notifications (a
# device, the window, the app, the clipboard, the locale or the keyboard layout changed)
HELD_RELEASE_TYPES = frozenset({
    pygame.KEYUP,
    pygame.MOUSEBUTTONUP,
    pygame.JOYBUTTONUP,
    pygame.CONTROLLERBUTTONUP,
    pygame.CONTROLLERTOUCHPADUP,
    pygame.FINGERUP,
})
# The player's actions that reach nothing while a scope plays, with why: a press ends a scope
# only when it exits on input (PLAYBACK_EXIT_EVENT_TYPES), and the rest act on the moment they
# happen in. Polled input (InputSnapshot: where the pointer is) is read again after the scope;
# state a game keeps from events is not, so a release is held, never dropped, and so is where
# each stick and hat was left (SCOPE_LATEST_HELD_EVENT_TYPES)
SCOPE_DROPPED_EVENT_TYPES = {
    pygame.MOUSEMOTION: 'motion: the polled pointer is read again after the scope',
    pygame.MOUSEWHEEL: 'a scroll acts when it happens, as a press does',
    pygame.JOYBALLMOTION: 'motion of a trackball',
    pygame.CONTROLLERTOUCHPADDOWN: 'a press on a touchpad',
    pygame.CONTROLLERTOUCHPADMOTION: 'motion on a touchpad',
    pygame.CONTROLLERSENSORUPDATE: 'a stream of sensor readings, like motion',
    pygame.FINGERDOWN: 'a press on a touch screen',
    pygame.FINGERMOTION: 'motion on a touch screen',
    pygame.TEXTINPUT: 'typing acts when it happens, as a press does',
    pygame.TEXTEDITING: 'typing (an input method composition) acts when it happens',
    pygame.DROPBEGIN: 'a drop onto the playback acts on nothing the live game shows',
    pygame.DROPFILE: 'a drop onto the playback acts on nothing the live game shows',
    pygame.DROPTEXT: 'a drop onto the playback acts on nothing the live game shows',
    pygame.DROPCOMPLETE: 'a drop onto the playback acts on nothing the live game shows',
    pygame.MIDIIN: 'sorted by its message: releases and controls held, presses and motion not',
    pygame.MIDIOUT: 'sorted by its message, as MIDIIN',
    pygame.SYSWMEVENT: "the window system's raw messages, a stream the game opted into",
}
# The player's stick and hat motion during a scope, with why: the latest value of each axis or
# hat of each device is held (PLAYBACK_LATEST_HELD_EVENT_TYPES; the owner, 2026-12-13: it
# replaces holding only motion back to rest), so the live game ends in the device's real state
SCOPE_LATEST_HELD_EVENT_TYPES = {
    pygame.JOYAXISMOTION: (
        "where each axis was left, a trigger's too: the game's ActionMap judges it, as live"
    ),
    pygame.CONTROLLERAXISMOTION: 'as JOYAXISMOTION',
    pygame.JOYHATMOTION: 'where each hat was left, centered or pushed',
}
# What happens to the player's QUIT during a scope: it is kept, and quits the game
SCOPE_KEPT_EVENT_TYPES = frozenset({pygame.QUIT})
# Fields the engine reads, for the notification types whose events need them (pygame-ce's own
# field names, from its event documentation)
NOTIFICATION_FIELDS = {
    **DISPATCH_FIELDS,
    pygame.AUDIODEVICEADDED: {'which': 0, 'iscapture': 0},
    pygame.AUDIODEVICEREMOVED: {'which': 0, 'iscapture': 0},
    pygame.ACTIVEEVENT: {'gain': 1, 'state': pygame.APPMOUSEFOCUS},
    pygame.VIDEORESIZE: {'size': (800, 480), 'w': 800, 'h': 480},
    pygame.WINDOWMOVED: {'x': 10, 'y': 20, 'window': None},
    pygame.WINDOWRESIZED: {'x': 800, 'y': 480, 'window': None},
    pygame.WINDOWSIZECHANGED: {'x': 800, 'y': 480, 'window': None},
}


def sdl_event_types() -> set[int]:
    """Return every SDL event type the engine can receive: pygame's named ones and its own.

    Returns:
        The types below USEREVENT that pygame names, and the SDL types the engine names itself.

    """
    return {
        event_type
        for event_type in range(pygame.USEREVENT)
        if pygame.event.event_name(event_type) != 'Unknown'
    } | set(SDL_ONLY_EVENT_TYPE_NAMES)


class TestEveryLiveEventHasARuleDuringAScope:
    """Every event type the engine routes is held, ends the scope, is kept or is dropped.

    The conservation invariant for playback scopes: a type routed to a game's hook that has no
    rule here was dropped during demos and instant replays without anyone deciding it
    (CLIPBOARDUPDATE, LOCALECHANGED and KEYMAPCHANGED, routed 2026-12-13, were). A type the
    engine routes nowhere (DELIBERATELY_IGNORED_EVENT_TYPES) needs no rule.
    """

    def test_every_routed_type_has_exactly_one_rule(self):
        rules = {
            'held': PLAYBACK_HELD_EVENT_TYPES,
            'exits': PLAYBACK_EXIT_EVENT_TYPES,
            'kept': SCOPE_KEPT_EVENT_TYPES,
            'dropped': frozenset(SCOPE_DROPPED_EVENT_TYPES),
            'latest held': PLAYBACK_LATEST_HELD_EVENT_TYPES,
        }
        routed_types = sdl_event_types() - set(DELIBERATELY_IGNORED_EVENT_TYPES)

        rules_by_type = {
            pygame.event.event_name(event_type): [
                name for name, event_types in rules.items() if event_type in event_types
            ]
            for event_type in routed_types
        }

        assert {
            event_name: names for event_name, names in rules_by_type.items() if len(names) != 1
        } == {}

    def test_the_latest_held_reasons_name_the_engines_latest_held_types(self):
        """The table's reasons are for exactly the types the scope holds as their latest value."""
        assert set(SCOPE_LATEST_HELD_EVENT_TYPES) == PLAYBACK_LATEST_HELD_EVENT_TYPES

    def test_no_notification_is_among_the_dropped(self):
        """The dropped are the player's actions: no device, window or app notification."""
        assert not set(SCOPE_DROPPED_EVENT_TYPES) & PLAYBACK_HELD_EVENT_TYPES

    @pytest.mark.draws_frames
    @pytest.mark.expected_log(
        'WARNING', 'game.controllers', 'Controller at device index 77 vanished before it could'
    )
    def test_every_notification_reaches_the_live_game_after_the_scope(
        self, tmp_path, mocker: MockerFixture
    ):
        """One live event of every routed notification type, during a demo, reaches the live game.

        The notifications are every routed type that is not the player's action (a press, a
        release, motion, QUIT), so a newly routed one is in the list whatever the held set says.
        Run through a real scope: each is held as it arrives and delivered, in order and with its
        fields, in the first frame after the scope. The stand-in controller arrival names no
        device, so the engine warns that it vanished.
        """
        notification_types = (
            sdl_event_types()
            - set(DELIBERATELY_IGNORED_EVENT_TYPES)
            - set(SCOPE_DROPPED_EVENT_TYPES)
            - PLAYBACK_LATEST_HELD_EVENT_TYPES
            - PLAYBACK_EXIT_EVENT_TYPES
            - SCOPE_KEPT_EVENT_TYPES
            - HELD_RELEASE_TYPES
        )
        notifications = [
            pygame.event.Event(event_type, **NOTIFICATION_FIELDS.get(event_type, {}))
            for event_type in sorted(notification_types)
        ]
        assert {pygame.CLIPBOARDUPDATE, pygame.LOCALECHANGED, pygame.KEYMAPCHANGED} <= {
            event.type for event in notifications
        }
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
        with running_scene(CountingScene) as manager:
            engine = manager.game_engine
            assert engine is not None
            start_playback_from_recording(
                manager=manager, path=recording_path, then=active_counting_scene(manager)
            )
            step(manager)
            step(manager, *notifications)
            step(manager, frames=SHORT_RECORDED_FRAMES - 2)
            assert manager.playback_session is None
            pump = mocker.spy(engine, '_pump_events')
            step(manager)

        assert [(event.type, event.dict) for event in pump.spy_return] == [
            (event.type, event.dict) for event in notifications
        ]


# The live machine's displays in the display-follow test: the window (800x480) is wider than
# display 0 and fits display 1
LIVE_DESKTOP_SIZES = [(640, 480), (1920, 1080)]
# The recorded frame that holds the recording machine's WINDOWDISPLAYCHANGED
DISPLAY_CHANGE_FRAME = 2


def add_recorded_display_change(*, recording_path: Path, display_index: int) -> None:
    """Add the recording machine's WINDOWDISPLAYCHANGED to a recorded frame, as SDL's.

    A recorder stores it as any external event (``event_to_record``): its window as None.
    """
    record = event_to_record(
        event=pygame.event.Event(
            pygame.WINDOWDISPLAYCHANGED, display_index=display_index, window=None
        ),
        origin=EXTERNAL_ORIGIN,
    )

    def add(trace: dict[str, Any]) -> None:
        trace['frames'][DISPLAY_CHANGE_FRAME][EVENT_BATCHES_FIELD][0].append(record)

    rewrite_recording(recording_path=recording_path, change=add)


class TestTheWindowsDisplayFollowsTheLiveWindowOnly:
    """A scope's served WINDOWDISPLAYCHANGED never moves the live engine's window display.

    The engine checks the window against the desktop of the display the window is on, followed
    by the live window system's WINDOWDISPLAYCHANGED. A demo or instant replay serves the
    recording machine's: taken for the live window's, it outlived the scope, and the live run
    checked its window against a display it was not on (or one this machine does not have).
    """

    @pytest.mark.draws_frames
    @pytest.mark.expected_log(
        'WARNING', 'game.engine', 'The window (800x480) is larger than the desktop (640x480)'
    )
    def test_after_a_scope_the_window_is_still_checked_against_its_own_display(
        self, tmp_path, mocker: MockerFixture, caplog
    ):
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
        add_recorded_display_change(recording_path=recording_path, display_index=1)
        with running_scene(CountingScene) as manager:
            engine = manager.game_engine
            assert engine is not None
            start_playback_from_recording(
                manager=manager, path=recording_path, then=active_counting_scene(manager)
            )
            step(manager, frames=SHORT_RECORDED_FRAMES)
            assert manager.playback_session is None
            assert manager.last_playback_result is not None
            assert manager.last_playback_result.divergence is None
            # The live window (never moved) is on display 0, which it does not fit
            mocker.patch('glitchygames.screen_fit.video_driver_name', return_value='cocoa')
            mocker.patch('pygame.display.get_desktop_sizes', return_value=LIVE_DESKTOP_SIZES)
            with caplog.at_level(logging.WARNING):
                step(manager, pygame.event.Event(pygame.WINDOWSIZECHANGED, x=800, y=480))

        warned_desktops = [
            record.getMessage().split('larger than the desktop ')[1].split(' ')[0]
            for record in caplog.records
            if 'is larger than the desktop' in record.getMessage()
        ]
        # Display 0's desktop, never the recording's display 1 (which the window fits)
        assert warned_desktops == ['(640x480)']

    @pytest.mark.draws_frames
    def test_a_live_move_during_a_scope_counts_after_it(
        self, tmp_path, mocker: MockerFixture, caplog
    ):
        """The live window moved to display 1 during the demo: held, delivered, then followed."""
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
        with running_scene(CountingScene) as manager:
            start_playback_from_recording(
                manager=manager, path=recording_path, then=active_counting_scene(manager)
            )
            step(manager)
            step(
                manager,
                pygame.event.Event(pygame.WINDOWDISPLAYCHANGED, display_index=1, window=None),
            )
            step(manager, frames=SHORT_RECORDED_FRAMES - 2)
            assert manager.playback_session is None
            # The held move is delivered in this frame
            step(manager)
            mocker.patch('glitchygames.screen_fit.video_driver_name', return_value='cocoa')
            mocker.patch('pygame.display.get_desktop_sizes', return_value=LIVE_DESKTOP_SIZES)
            with caplog.at_level(logging.WARNING):
                step(manager, pygame.event.Event(pygame.WINDOWSIZECHANGED, x=800, y=480))

        # Checked against display 1 (1920x1080), which the window fits
        assert not [
            record
            for record in caplog.records
            if 'is larger than the desktop' in record.getMessage()
        ]


class UpdatePostingScene(CountingScene):
    """Posts an internal event in update(): the render phase, after the frame's pump."""

    @override
    def update(self) -> None:
        """Post this tick's event after the frame's pump."""
        super().update()
        post_event(pygame.event.Event(pygame.USEREVENT, {'from_update': self.frames_ticked}))


class SetupInputPostingSupervisor:
    """Posts one user event as input (``post_input_event``) on its second call."""

    def __init__(self) -> None:
        """Post nothing yet."""
        self.calls = 0

    def on_frame(self, *, frame_number: int, scene: Any) -> None:
        """Post on the second call (implements glitchygames.supervision.Supervisor)."""
        del frame_number, scene
        self.calls += 1
        if self.calls == 2:
            post_input_event(pygame.event.Event(pygame.USEREVENT, {'from_setup_supervisor': 1}))


class InputSupervisingCountingScene(CountingScene):
    """Adds an input-posting supervisor in every setup(): a played scene adds it again."""

    @override
    def setup(self) -> None:
        """Add the supervisor, which the scope owns when the played scene adds it."""
        super().setup()
        SceneManager().add_supervisor(supervisor=SetupInputPostingSupervisor())


class QuitOnItsOwnEventScene(CountingScene):
    """On its last recorded tick posts an event whose handler asks the game to quit.

    The QUIT is posted by an event handler, after the frame's pump, in the frame the recording
    ends: the scope ends with it still queued.
    """

    @override
    def dt_tick(self, dt: float) -> None:
        """Post the event on the last recorded tick."""
        super().dt_tick(dt)
        if self.frames_ticked == SHORT_RECORDED_FRAMES:
            post_event(pygame.event.Event(pygame.USEREVENT, {'quit_please': True}))

    @override
    def on_user_event(self, event: Any) -> None:
        """Ask the game to quit, as a game's menu would."""
        if getattr(event, 'quit_please', False):
            SceneManager().quit_game()


class LiveUserEventScene(CountingScene):
    """The live scene: keeps every user event it is handed."""

    def __init__(self, options: dict[str, Any] | None = None, groups: Any = None) -> None:
        """Start with no user events.

        Args:
            options: The game's options.
            groups: The sprite group.

        """
        super().__init__(options=options, groups=groups)
        self.user_events: list[dict[str, Any]] = []

    @override
    def on_user_event(self, event: Any) -> None:
        """Keep the event's own attributes (not its type or the wrapper's hash)."""
        self.user_events.append({
            name: value
            for name, value in event.dict.items()
            if name != 'type' and not name.startswith('_')
        })


class LivePostingSupervisor:
    """A live game's supervisor: posts once in the scope's first frame, and may end the scope.

    Ending the scope then posting for the live game is the documented way to end an instant
    replay early (glitchygames/replay/playback.py, rule 7).
    """

    def __init__(
        self,
        *,
        ends_the_scope: bool,
        poster: Callable[[pygame.event.Event], bool] = post_event,
    ) -> None:
        """Post nothing yet.

        Args:
            ends_the_scope: True to call ``end_playback()`` before posting.
            poster: How it posts: ``post_event`` (the game's own post) or ``post_input_event``.

        """
        self.ends_the_scope = ends_the_scope
        self.poster = poster
        self.posted_frame_number: int | None = None

    def on_frame(self, *, frame_number: int, scene: Any) -> None:
        """Post (after ending the scope, if asked) in the first frame a scope plays."""
        manager = SceneManager()
        if manager.playback_session is None or self.posted_frame_number is not None:
            return
        self.posted_frame_number = frame_number
        if self.ends_the_scope:
            manager.end_playback()
        self.poster(pygame.event.Event(pygame.USEREVENT, {'from_live_supervisor': frame_number}))


class TestScopePostsNeverReachTheLiveGame:
    """A playback scene's posts still queued when its scope ends are dropped (never live)."""

    @pytest.mark.draws_frames
    def test_a_live_supervisors_post_in_the_exit_frame_reaches_the_live_game(self, tmp_path):
        """A supervisor ends the scope, then posts for the live game: the post is the live one's."""
        recording_path = record_counting_scene(
            tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES, scene_class=UpdatePostingScene
        )
        with running_scene(LiveUserEventScene) as manager:
            live_scene = required(manager.active_scene, what='the running scene')
            assert isinstance(live_scene, LiveUserEventScene)
            supervisor = LivePostingSupervisor(ends_the_scope=True)
            manager.add_supervisor(supervisor=supervisor)
            assert start_playback_from_recording(
                manager=manager, path=recording_path, then=live_scene
            )
            step(manager)
            assert manager.playback_session is None
            assert outcome_reason(manager) == 'ended_by_game'
            step(manager, frames=LIVE_FRAMES_AFTER)
            manager.remove_supervisor(supervisor=supervisor)
            # Only the supervisor's post: the playback scene's update() post is still dropped
            assert live_scene.user_events == [
                {'from_live_supervisor': supervisor.posted_frame_number}
            ]

    @pytest.mark.draws_frames
    def test_a_live_supervisors_post_during_the_scope_reaches_the_live_game_after_it(
        self, tmp_path
    ):
        """It is not the played recording's (no divergence): it is held and delivered after."""
        recording_path = record_counting_scene(
            tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES, scene_class=UpdatePostingScene
        )
        with running_scene(LiveUserEventScene) as manager:
            live_scene = required(manager.active_scene, what='the running scene')
            assert isinstance(live_scene, LiveUserEventScene)
            supervisor = LivePostingSupervisor(ends_the_scope=False)
            manager.add_supervisor(supervisor=supervisor)
            assert start_playback_from_recording(
                manager=manager, path=recording_path, then=live_scene
            )
            step(manager, frames=SHORT_RECORDED_FRAMES)
            assert manager.playback_session is None
            assert outcome_reason(manager) == 'end_of_recording'
            assert manager.last_playback_result is not None
            assert manager.last_playback_result.divergence is None
            assert live_scene.user_events == []
            step(manager, frames=LIVE_FRAMES_AFTER)
            manager.remove_supervisor(supervisor=supervisor)
            assert live_scene.user_events == [
                {'from_live_supervisor': supervisor.posted_frame_number}
            ]

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('poster', [post_event, post_input_event])
    @pytest.mark.parametrize('ends_the_scope', [True, False])
    def test_a_session_with_a_live_supervisors_scope_post_replays_exactly(
        self, tmp_path, ends_the_scope, poster
    ):
        """The replay runs the supervisor again; an input post is re-posted as input after.

        The post is a user event, a type SDL never generates: never the player's, so even as an
        input post it stays the live game's. An input post of an SDL type is the player's
        input instead (``TestALiveSupervisorsInputIsThePlayers``, BUGS.md #196).
        """
        recording_path = record_counting_scene(
            tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES, scene_class=UpdatePostingScene
        )
        session_path = tmp_path / 'session.jsonl.gz'

        def play_in_the_session(manager: Any) -> list[dict[str, Any]]:
            live_scene = required(manager.active_scene, what='the running scene')
            assert isinstance(live_scene, LiveUserEventScene)
            supervisor = LivePostingSupervisor(ends_the_scope=ends_the_scope, poster=poster)
            manager.add_supervisor(supervisor=supervisor)
            step(manager, frames=LIVE_FRAMES_BEFORE)
            start_playback_from_recording(manager=manager, path=recording_path, then=live_scene)
            step(manager, frames=SHORT_RECORDED_FRAMES + LIVE_FRAMES_AFTER)
            assert manager.playback_session is None
            manager.remove_supervisor(supervisor=supervisor)
            return live_scene.user_events

        with running_scene(LiveUserEventScene) as manager:
            engine = manager.game_engine
            assert engine is not None
            engine.start_trace_recording(path=session_path)
            live_user_events = play_in_the_session(manager)
            engine.stop_trace_recording()
        assert len(live_user_events) == 1
        _header, session_frames = recorded_trace(path=session_path)
        with running_scene(
            LiveUserEventScene,
            extra_arguments=['--replay-trace', str(session_path), '--headless'],
        ) as manager:
            engine = manager.game_engine
            assert engine is not None
            replay_sources = engine.replay_sources
            assert replay_sources is not None
            replayed_user_events = play_in_the_session(manager)
            replay_sources.finish_run()
            assert replay_sources.result.divergence is None
            assert replay_sources.result.frames_replayed == len(session_frames)
        assert replayed_user_events == live_user_events

    @pytest.mark.draws_frames
    def test_a_session_whose_played_scene_posts_input_replays_exactly(self, tmp_path):
        """The played scene's own supervisor posts input again; each run drops its copy."""
        recording_path = record_counting_scene(
            tmp_path=tmp_path,
            frames=SHORT_RECORDED_FRAMES,
            scene_class=InputSupervisingCountingScene,
        )
        session_path = tmp_path / 'session.jsonl.gz'

        def play_in_the_session(manager: Any) -> None:
            live_scene = required(manager.active_scene, what='the running scene')
            assert isinstance(live_scene, LiveUserEventScene)
            step(manager, frames=LIVE_FRAMES_BEFORE)
            start_playback_from_recording(manager=manager, path=recording_path, then=live_scene)
            step(manager, frames=SHORT_RECORDED_FRAMES + LIVE_FRAMES_AFTER)
            assert manager.playback_session is None
            assert outcome_reason(manager) == 'end_of_recording'
            assert manager.last_playback_result is not None
            assert manager.last_playback_result.divergence is None
            # The played scene's input never reaches the live scene
            assert live_scene.user_events == []

        with running_scene(LiveUserEventScene) as manager:
            engine = manager.game_engine
            assert engine is not None
            engine.start_trace_recording(path=session_path)
            play_in_the_session(manager)
            engine.stop_trace_recording()
        _header, session_frames = recorded_trace(path=session_path)
        with running_scene(
            LiveUserEventScene,
            extra_arguments=['--replay-trace', str(session_path), '--headless'],
        ) as manager:
            engine = manager.game_engine
            assert engine is not None
            replay_sources = engine.replay_sources
            assert replay_sources is not None
            play_in_the_session(manager)
            replay_sources.finish_run()
            assert replay_sources.result.divergence is None
            assert replay_sources.result.frames_replayed == len(session_frames)

    @pytest.mark.draws_frames
    def test_a_post_made_in_update_in_the_last_frame_is_dropped(self, tmp_path):
        recording_path = record_counting_scene(
            tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES, scene_class=UpdatePostingScene
        )
        with running_scene(LiveUserEventScene) as manager:
            live_scene = required(manager.active_scene, what='the running scene')
            assert isinstance(live_scene, LiveUserEventScene)
            assert start_playback_from_recording(
                manager=manager, path=recording_path, then=live_scene
            )
            step(manager, frames=SHORT_RECORDED_FRAMES)
            assert manager.playback_session is None
            assert outcome_reason(manager) == 'end_of_recording'
            # Every post the playback scene made was matched by its recording but the last
            assert manager.last_playback_result is not None
            assert manager.last_playback_result.divergence is None
            step(manager, frames=LIVE_FRAMES_AFTER)
            assert live_scene.user_events == []

    @pytest.mark.draws_frames
    def test_a_quit_its_event_handler_asked_for_as_the_scope_ends_is_dropped(self, tmp_path):
        recording_path = record_counting_scene(
            tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES, scene_class=QuitOnItsOwnEventScene
        )
        with running_scene(CountingScene) as manager:
            live_scene = active_counting_scene(manager)
            assert start_playback_from_recording(
                manager=manager, path=recording_path, then=live_scene
            )
            step(manager, frames=SHORT_RECORDED_FRAMES)
            assert manager.playback_session is None
            step(manager, frames=LIVE_FRAMES_AFTER)
            assert manager.quit_requested is False
            assert manager.active_scene is live_scene

    @pytest.mark.draws_frames
    def test_a_session_with_dropped_scope_posts_replays_exactly(self, tmp_path):
        """The live doors drop the posts before the recorder sees them; a replay drops them too."""
        recording_path = record_counting_scene(
            tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES, scene_class=UpdatePostingScene
        )
        session_path = tmp_path / 'session.jsonl.gz'

        def play_in_the_session(manager: Any) -> None:
            step(manager, frames=LIVE_FRAMES_BEFORE)
            start_playback_from_recording(
                manager=manager,
                path=recording_path,
                then=required(manager.active_scene, what='the running scene'),
            )
            step(manager, frames=SHORT_RECORDED_FRAMES + LIVE_FRAMES_AFTER)
            assert manager.playback_session is None

        with running_scene(LiveUserEventScene) as manager:
            engine = manager.game_engine
            assert engine is not None
            engine.start_trace_recording(path=session_path)
            play_in_the_session(manager)
            engine.stop_trace_recording()
        _header, session_frames = recorded_trace(path=session_path)
        with running_scene(
            LiveUserEventScene,
            extra_arguments=['--replay-trace', str(session_path), '--headless'],
        ) as manager:
            engine = manager.game_engine
            assert engine is not None
            replay_sources = engine.replay_sources
            assert replay_sources is not None
            play_in_the_session(manager)
            replay_sources.finish_run()
            assert replay_sources.result.divergence is None
            assert replay_sources.result.frames_replayed == len(session_frames)

    @pytest.mark.draws_frames
    def test_a_live_post_made_after_the_scope_still_arrives(self, tmp_path, mocker: MockerFixture):
        """Only the scope's own posts are dropped, once: the live game's next posts arrive."""
        recording_path = record_counting_scene(
            tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES, scene_class=UpdatePostingScene
        )
        with running_scene(LiveUserEventScene) as manager:
            live_scene = required(manager.active_scene, what='the running scene')
            assert isinstance(live_scene, LiveUserEventScene)
            start_playback_from_recording(manager=manager, path=recording_path, then=live_scene)
            step(manager, frames=SHORT_RECORDED_FRAMES)
            assert manager.playback_session is None
            # The live game posts the very event the playback scene's last post was
            post_event(pygame.event.Event(pygame.USEREVENT, {'from_update': SHORT_RECORDED_FRAMES}))
            step(manager)
            assert live_scene.user_events == [{'from_update': SHORT_RECORDED_FRAMES}]


# The scope frame (1 = its first) in whose supervisor slot a ScopeInputPostingSupervisor posts
SUPERVISOR_SCOPE_FRAME = 2


class ScopeInputPostingSupervisor:
    """A live supervisor standing in for the player: posts input once while a scope plays.

    Like scripts/record_scripted_session.py's ``ScriptedInputSupervisor``, it posts with
    ``post_input_event``, so a recording holds its events as the player's (external) and a
    replay of the session, run without it, serves them (BUGS.md #196).
    """

    def __init__(self: Self, *, events: list[pygame.event.Event]) -> None:
        """Post nothing yet.

        Args:
            events: What to post, in order, in the scope's ``SUPERVISOR_SCOPE_FRAME``th frame.

        """
        self.events = events
        self.scope_frames_seen = 0

    def on_frame(self: Self, *, frame_number: int, scene: Any) -> None:
        """Post in the chosen scope frame (implements glitchygames.supervision.Supervisor)."""
        del frame_number, scene
        if SceneManager().playback_session is None:
            return
        self.scope_frames_seen += 1
        if self.scope_frames_seen == SUPERVISOR_SCOPE_FRAME:
            for event in self.events:
                post_input_event(event)


class SessionPlayer(Protocol):
    """Plays a session: live (with its supervisor) or in the replay (without it)."""

    def __call__(self, manager: Any, *, is_live: bool) -> None:
        """Play the session on ``manager``; ``is_live`` is False in the replay."""


def record_a_session_then_replay_it(
    *,
    tmp_path: Path,
    play_in_the_session: SessionPlayer,
    scene_class: type[CountingScene] = KeyReleaseCountingScene,
    before_recording: Callable[[], object] | None = None,
) -> Path:
    """Record ``play_in_the_session`` with its supervisor, then replay it headless without it.

    The replay is the one ``--replay-trace`` makes of a live session: the supervisor that
    drove it is not run again, so its input posts are served from the recording as the
    player's (BUGS.md #196).

    Args:
        tmp_path: Where the session is recorded.
        play_in_the_session: Plays the session; its ``is_live`` is True in the live session
            (with the supervisor), False in the replay (without it).
        scene_class: The live scene, in the session and in its replay.
        before_recording: Run in the live session before its recording starts (install
            stand-in devices, whose doors the recording then stands on; its answer is unused),
            or None.

    Returns:
        The session's recording.

    """
    session_path = tmp_path / 'session.jsonl.gz'
    with running_scene(scene_class) as manager:
        engine = manager.game_engine
        assert engine is not None
        if before_recording is not None:
            before_recording()
        engine.start_trace_recording(path=session_path)
        try:
            play_in_the_session(manager, is_live=True)
        finally:
            # A failing session's open file would be blamed on a later test
            engine.stop_trace_recording()
    _header, session_frames = recorded_trace(path=session_path)
    with running_scene(
        scene_class,
        extra_arguments=['--replay-trace', str(session_path), '--headless'],
    ) as manager:
        engine = manager.game_engine
        assert engine is not None
        replay_sources = engine.replay_sources
        assert replay_sources is not None
        play_in_the_session(manager, is_live=False)
        replay_sources.finish_run()
        assert replay_sources.result.divergence is None, replay_sources.result.report()
        assert replay_sources.result.frames_replayed == len(session_frames)
    return session_path


class TestALiveSupervisorsInputIsThePlayers:
    """A live supervisor's input posts pumped by a scope are the player's input (BUGS.md #196).

    A press reaches the scope's exit check (it ends a demo); releases, device and window
    events are held for the live game and delivered after the scope. Live play and a replay
    of the session without the supervisor agree.
    """

    @pytest.mark.draws_frames
    def test_a_supervisors_press_ends_a_demo(self, tmp_path):
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=RECORDED_FRAMES)
        with running_scene(CountingScene) as manager:
            title_scene = required(manager.active_scene, what='the running scene')
            supervisor = ScopeInputPostingSupervisor(events=[press(pygame.K_SPACE)])
            manager.add_supervisor(supervisor=supervisor)
            manager.play_recording(path=recording_path, then=title_scene)
            # The press is posted in the scope's second frame, pumped in its third
            step(manager, frames=SUPERVISOR_SCOPE_FRAME + 1)
            manager.remove_supervisor(supervisor=supervisor)
            assert manager.playback_session is None
            assert manager.active_scene is title_scene
            assert outcome_reason(manager) == 'exit_input'

    @pytest.mark.draws_frames
    def test_a_supervisors_press_does_not_end_an_instant_style_scope(self, tmp_path):
        """Without exit on input, the press reaches nothing, as the player's would."""
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
        with running_scene(KeyReleaseCountingScene) as manager:
            live_scene = active_counting_scene(manager)
            supervisor = ScopeInputPostingSupervisor(events=[press(pygame.K_SPACE)])
            manager.add_supervisor(supervisor=supervisor)
            start_playback_from_recording(manager=manager, path=recording_path, then=live_scene)
            step(manager, frames=SHORT_RECORDED_FRAMES + LIVE_FRAMES_AFTER)
            manager.remove_supervisor(supervisor=supervisor)
            assert outcome_reason(manager) == 'end_of_recording'

    @pytest.mark.draws_frames
    def test_a_session_whose_supervisor_pressed_during_a_demo_replays_without_it(self, tmp_path):
        """BUGS.md #196, second cause: live, the press ended the demo; the replay agrees."""
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=RECORDED_FRAMES)

        def play_in_the_session(manager: Any, *, is_live: bool) -> None:
            title_scene = required(manager.active_scene, what='the running scene')
            supervisor = ScopeInputPostingSupervisor(events=[press(pygame.K_SPACE)])
            if is_live:
                manager.add_supervisor(supervisor=supervisor)
            step(manager, frames=LIVE_FRAMES_BEFORE)
            manager.play_recording(path=recording_path, then=title_scene)
            step(manager, frames=RECORDED_FRAMES + LIVE_FRAMES_AFTER)
            assert manager.playback_session is None
            assert manager.active_scene is title_scene
            assert outcome_reason(manager) == 'exit_input'
            playback_result = manager.last_playback_result
            assert playback_result is not None
            assert playback_result.frames_replayed == SUPERVISOR_SCOPE_FRAME + 1
            if is_live:
                manager.remove_supervisor(supervisor=supervisor)

        record_a_session_then_replay_it(tmp_path=tmp_path, play_in_the_session=play_in_the_session)

    @pytest.mark.draws_frames
    def test_a_session_whose_supervisor_released_during_a_scope_replays_without_it(self, tmp_path):
        """The release is held for the live game, delivered after the scope, live and replayed."""
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)

        def play_in_the_session(manager: Any, *, is_live: bool) -> None:
            live_scene = required(manager.active_scene, what='the running scene')
            assert isinstance(live_scene, KeyReleaseCountingScene)
            supervisor = ScopeInputPostingSupervisor(events=[release(pygame.K_SPACE)])
            if is_live:
                manager.add_supervisor(supervisor=supervisor)
            step(manager, frames=LIVE_FRAMES_BEFORE)
            marker_before = live_scene.marker.rect.y
            start_playback_from_recording(manager=manager, path=recording_path, then=live_scene)
            step(manager, frames=SHORT_RECORDED_FRAMES)
            assert manager.playback_session is None
            assert outcome_reason(manager) == 'end_of_recording'
            assert live_scene.marker.rect.y == marker_before
            step(manager, frames=LIVE_FRAMES_AFTER)
            # Delivered once, to the live scene, after the scope
            assert live_scene.marker.rect.y == marker_before + 1
            if is_live:
                manager.remove_supervisor(supervisor=supervisor)

        record_a_session_then_replay_it(tmp_path=tmp_path, play_in_the_session=play_in_the_session)

    @pytest.mark.draws_frames
    def test_an_input_press_pending_as_a_demo_begins_ends_it(self, tmp_path):
        """Posted before the scope, pumped by its first frame: the player's, as in the replay."""
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=RECORDED_FRAMES)

        def play_in_the_session(manager: Any, *, is_live: bool) -> None:
            title_scene = required(manager.active_scene, what='the running scene')
            step(manager, frames=LIVE_FRAMES_BEFORE)
            manager.play_recording(path=recording_path, then=title_scene)
            if is_live:
                post_input_event(press(pygame.K_SPACE))
            step(manager, frames=LIVE_FRAMES_AFTER)
            assert manager.playback_session is None
            assert manager.active_scene is title_scene
            assert outcome_reason(manager) == 'exit_input'

        record_a_session_then_replay_it(tmp_path=tmp_path, play_in_the_session=play_in_the_session)


# The game event subtype a GameEventCountingScene registers (SceneManager.register_game_event)
SUPERVISOR_GAME_EVENT_SUBTYPE = 7
# What a supervisor's game event carries: its subtype and any data a game puts in one
SUPERVISOR_GAME_EVENT_DATA = {
    'subtype': SUPERVISOR_GAME_EVENT_SUBTYPE,
    'bonus': 'extra_life',
    'points': 500,
}


def supervisor_game_event() -> pygame.event.Event:
    """Return the game event a supervisor posts: a type SDL never generates, with data.

    Returns:
        A ``GAMEEVENT``.

    """
    return pygame.event.Event(GAMEEVENT, SUPERVISOR_GAME_EVENT_DATA)


class GameEventCountingScene(KeyReleaseCountingScene):
    """Keeps every game event of its subtype, with the frame it came in; moves its marker down.

    The marker moves, so a replay that loses or adds a game event diverges.
    """

    def __init__(
        self: Self,
        options: dict[str, Any] | None = None,
        groups: pygame.sprite.LayeredDirty[Any] | None = None,
    ) -> None:
        """Start with no game events.

        Args:
            options: The game's options.
            groups: The sprite group.

        """
        super().__init__(options=options, groups=groups)
        self.game_events: list[tuple[int, dict[str, Any]]] = []

    @override
    def setup(self: Self) -> None:
        """Register for the supervisor's game event subtype, as a game registers its own."""
        super().setup()
        SceneManager().register_game_event(
            event_type=SUPERVISOR_GAME_EVENT_SUBTYPE, callback=self.on_supervisor_game_event
        )

    def on_supervisor_game_event(self: Self, event: Any) -> None:
        """Keep the scene manager's frame number and the event's own attributes."""
        self.game_events.append((
            SceneManager().frame_number,
            {
                name: value
                for name, value in event.dict.items()
                if name != 'type' and not name.startswith('_')
            },
        ))
        self.marker.rect.y += 1


class CallCountingInputPostingSupervisor:
    """A live supervisor standing in for the game's driver: posts input on one call only.

    It posts with ``post_input_event`` whether a scope plays or not, so its call count, not
    the scope's frames, says when.
    """

    def __init__(self: Self, *, events: list[pygame.event.Event], posting_call: int) -> None:
        """Post nothing yet.

        Args:
            events: What to post, in order.
            posting_call: Which call posts them (1 = the first).

        """
        self.events = events
        self.posting_call = posting_call
        self.calls = 0

    def on_frame(self: Self, *, frame_number: int, scene: Any) -> None:
        """Post on the chosen call (implements glitchygames.supervision.Supervisor)."""
        del frame_number, scene
        self.calls += 1
        if self.calls == self.posting_call:
            for event in self.events:
                post_input_event(event)


def recorded_game_event_origins(*, path: Path) -> list[str]:
    """Return the origin of every game event a recording's pumps returned, in order.

    Returns:
        Each recorded ``GAMEEVENT``'s origin (its batches' and its redelivered events').

    """
    _header, frames = recorded_trace(path=path)
    return [
        record[EVENT_ORIGIN_FIELD]
        for frame in frames
        for records in [
            *frame.get(EVENT_BATCHES_FIELD, []),
            frame.get(REDELIVERED_EVENTS_FIELD, []),
        ]
        for record in records
        if record[EVENT_TYPE_FIELD] == GAMEEVENT
    ]


class TestASupervisorPostsAnyEvent:
    """A supervisor's input post of a type SDL never generates reaches the game, replayed too.

    The user's requirement (2026-10-23): a supervisor may generate every game event, not only
    the ones a player can. Its game event reaches the live game once (after the scope, when
    one plays), and a replay of the session without the supervisor delivers it at the same
    frame and matches every frame.
    """

    @staticmethod
    def _received_live_and_replayed(
        *, tmp_path: Path, play_in_the_session: Callable[[Any], None], posting_call: int
    ) -> tuple[dict[bool, list[tuple[int, dict[str, Any]]]], Path]:
        """Record a session with a game-event-posting supervisor; replay it without it.

        Args:
            tmp_path: Where the session is recorded.
            play_in_the_session: Steps the session (the supervisor is added around it).
            posting_call: The supervisor call that posts the game event.

        Returns:
            The game events the live scene received, live (True) and replayed (False), and
            the session's recording.

        """
        received: dict[bool, list[tuple[int, dict[str, Any]]]] = {}

        def play_with_or_without_the_supervisor(manager: Any, *, is_live: bool) -> None:
            live_scene = required(manager.active_scene, what='the running scene')
            assert isinstance(live_scene, GameEventCountingScene)
            supervisor = CallCountingInputPostingSupervisor(
                events=[supervisor_game_event()], posting_call=posting_call
            )
            if is_live:
                manager.add_supervisor(supervisor=supervisor)
            play_in_the_session(manager)
            if is_live:
                manager.remove_supervisor(supervisor=supervisor)
            received[is_live] = list(live_scene.game_events)

        session_path = record_a_session_then_replay_it(
            tmp_path=tmp_path,
            play_in_the_session=play_with_or_without_the_supervisor,
            scene_class=GameEventCountingScene,
        )
        return received, session_path

    @pytest.mark.draws_frames
    def test_outside_a_scope_it_reaches_the_game_once_live_and_replayed(self, tmp_path):
        def play_in_the_session(manager: Any) -> None:
            step(manager, frames=LIVE_FRAMES_BEFORE + LIVE_FRAMES_AFTER)

        received, session_path = self._received_live_and_replayed(
            tmp_path=tmp_path, play_in_the_session=play_in_the_session, posting_call=2
        )
        assert len(received[True]) == 1
        assert received[True][0][1] == SUPERVISOR_GAME_EVENT_DATA
        assert received[False] == received[True]
        assert recorded_game_event_origins(path=session_path) == ['external']

    @pytest.mark.draws_frames
    def test_during_a_demo_it_reaches_the_game_after_the_demo(self, tmp_path):
        """It is no press: the demo plays on, and the event reaches the game after it."""
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)

        def play_in_the_session(manager: Any) -> None:
            live_scene = required(manager.active_scene, what='the running scene')
            assert isinstance(live_scene, GameEventCountingScene)
            step(manager, frames=LIVE_FRAMES_BEFORE)
            manager.play_recording(path=recording_path, then=live_scene)
            step(manager, frames=SHORT_RECORDED_FRAMES)
            assert manager.playback_session is None
            assert outcome_reason(manager) == 'end_of_recording'
            assert live_scene.game_events == []
            step(manager, frames=LIVE_FRAMES_AFTER)

        # Its third call is the scope's second frame (the first runs before the request)
        received, session_path = self._received_live_and_replayed(
            tmp_path=tmp_path,
            play_in_the_session=play_in_the_session,
            posting_call=LIVE_FRAMES_BEFORE + SUPERVISOR_SCOPE_FRAME,
        )
        assert len(received[True]) == 1
        assert received[True][0][1] == SUPERVISOR_GAME_EVENT_DATA
        assert received[False] == received[True]
        # Pumped by the scope, then posted again (as input) after it: each pump's copy
        assert recorded_game_event_origins(path=session_path) == ['external', 'external']

    @pytest.mark.draws_frames
    def test_during_a_scope_without_exit_on_input_it_reaches_the_game_after_it(self, tmp_path):
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)

        def play_in_the_session(manager: Any) -> None:
            live_scene = required(manager.active_scene, what='the running scene')
            assert isinstance(live_scene, GameEventCountingScene)
            step(manager, frames=LIVE_FRAMES_BEFORE)
            start_playback_from_recording(manager=manager, path=recording_path, then=live_scene)
            step(manager, frames=SHORT_RECORDED_FRAMES)
            assert manager.playback_session is None
            assert outcome_reason(manager) == 'end_of_recording'
            assert live_scene.game_events == []
            step(manager, frames=LIVE_FRAMES_AFTER)

        received, _session_path = self._received_live_and_replayed(
            tmp_path=tmp_path,
            play_in_the_session=play_in_the_session,
            posting_call=LIVE_FRAMES_BEFORE + SUPERVISOR_SCOPE_FRAME,
        )
        assert len(received[True]) == 1
        assert received[False] == received[True]

    @pytest.mark.draws_frames
    def test_just_before_a_scope_it_reaches_the_game_after_it(self, tmp_path):
        """Posted in the frame that asks for the demo, pumped by the scope's first frame."""
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)

        def play_in_the_session(manager: Any) -> None:
            live_scene = required(manager.active_scene, what='the running scene')
            assert isinstance(live_scene, GameEventCountingScene)
            step(manager, frames=LIVE_FRAMES_BEFORE)
            manager.play_recording(path=recording_path, then=live_scene)
            step(manager, frames=SHORT_RECORDED_FRAMES)
            assert manager.playback_session is None
            assert outcome_reason(manager) == 'end_of_recording'
            assert live_scene.game_events == []
            step(manager, frames=LIVE_FRAMES_AFTER)

        received, session_path = self._received_live_and_replayed(
            tmp_path=tmp_path,
            play_in_the_session=play_in_the_session,
            posting_call=LIVE_FRAMES_BEFORE,
        )
        assert len(received[True]) == 1
        assert received[False] == received[True]
        # Pumped by the scope, then redelivered after it, as the player's
        assert recorded_game_event_origins(path=session_path) == ['external', 'external']

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        'posting_call',
        [LIVE_FRAMES_BEFORE, LIVE_FRAMES_BEFORE + SUPERVISOR_SCOPE_FRAME],
        ids=['just_before_the_scope', 'during_the_scope'],
    )
    def test_a_rebaseline_of_the_session_keeps_its_origins(self, tmp_path, posting_call):
        """--rebaseline records the served game event as the session did; the result replays.

        Posted just before the scope, it is held as the player's and redelivered after it:
        the rebaseline's ``redelivered_events`` must hold it as external too.
        """
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)

        def play_in_the_session(manager: Any) -> None:
            live_scene = required(manager.active_scene, what='the running scene')
            assert isinstance(live_scene, GameEventCountingScene)
            step(manager, frames=LIVE_FRAMES_BEFORE)
            start_playback_from_recording(manager=manager, path=recording_path, then=live_scene)
            step(manager, frames=SHORT_RECORDED_FRAMES + LIVE_FRAMES_AFTER)
            assert manager.playback_session is None

        received, session_path = self._received_live_and_replayed(
            tmp_path=tmp_path, play_in_the_session=play_in_the_session, posting_call=posting_call
        )
        rebaselined_path = tmp_path / 'rebaselined.jsonl.gz'
        with running_scene(
            GameEventCountingScene,
            extra_arguments=[
                '--replay-trace',
                str(session_path),
                '--rebaseline',
                str(rebaselined_path),
                '--headless',
            ],
        ) as manager:
            engine = manager.game_engine
            assert engine is not None
            replay_sources = engine.replay_sources
            assert replay_sources is not None
            assert engine.rebaseline is not None
            engine.trace_recorder = engine.rebaseline.start_recording()
            live_scene = required(manager.active_scene, what='the running scene')
            assert isinstance(live_scene, GameEventCountingScene)
            play_in_the_session(manager)
            replay_sources.finish_run()
            engine.stop_trace_recording()
            summary = engine.rebaseline.write(result=replay_sources.result)
            assert 'no frames differ' in summary
            assert live_scene.game_events == received[True]
        assert recorded_game_event_origins(path=rebaselined_path) == (
            recorded_game_event_origins(path=session_path)
        )
        _header, rebaselined_frames = recorded_trace(path=rebaselined_path)
        with running_scene(
            GameEventCountingScene,
            extra_arguments=['--replay-trace', str(rebaselined_path), '--headless'],
        ) as manager:
            engine = manager.game_engine
            assert engine is not None
            replay_sources = engine.replay_sources
            assert replay_sources is not None
            play_in_the_session(manager)
            replay_sources.finish_run()
            assert replay_sources.result.divergence is None, replay_sources.result.report()
            assert replay_sources.result.frames_replayed == len(rebaselined_frames)


class TestLiveVoicesThroughAPlayback:
    """The live scene's synth voices wait, paused, behind a scope and play on after it."""

    @pytest.mark.draws_frames
    def test_a_live_scenes_voice_survives_the_scope(self, tmp_path):
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
        with running_scene(CountingScene) as manager:
            live_scene = active_counting_scene(manager)
            voice = manager.audio.sound(Instrument(wave='saw', live=True), pitch=220.0).start(
                owner=live_scene, volume=0.1
            )
            assert voice.is_playing
            step(manager, frames=LIVE_FRAMES_BEFORE)
            assert start_playback_from_recording(
                manager=manager, path=recording_path, then=live_scene
            )
            step(manager, frames=SHORT_RECORDED_FRAMES)
            assert manager.playback_session is None
            step(manager)
            # Paused behind the scope, then played on: never released (which stops for good)
            assert voice.is_playing

    @pytest.mark.expected_log(
        'WARNING', 'game.audio.live', 'A live stream (CountingScene on channel'
    )
    @pytest.mark.draws_frames
    def test_a_stream_collected_inside_a_scope_is_let_go_without_raising(
        self, tmp_path, monkeypatch
    ):
        """The finalizer of a stream dropped unreleased while a playback runs never raises.

        It stops the channel, lets go of the chunks and reports through the log
        (glitchygames/audio/live.py's ``_let_go_of_chunks``), with the scope's sources
        installed.
        """
        from glitchygames.audio.live_instrument import InstrumentVoice

        unraisable = []
        monkeypatch.setattr(sys, 'unraisablehook', unraisable.append)
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
        with running_scene(CountingScene) as manager:
            live_scene = active_counting_scene(manager)
            assert start_playback_from_recording(
                manager=manager, path=recording_path, then=live_scene
            )
            step(manager)
            assert manager.playback_session is not None
            engine = required(manager.game_engine, what="the running scene's engine")
            channel = pygame.mixer.Channel(engine.live_voice_channels[0])
            voice = InstrumentVoice(
                channel=channel,
                owner=live_scene,
                instrument=Instrument(wave='saw', live=True),
                frequency=220.0,
                volume=0.1,
                sample_rate=mixer_sample_rate(),
                random_source=np.random.default_rng(3),
            )
            voice.stream.start()
            voice.stream.update()

            del voice
            gc.collect()

            assert unraisable == []
            assert not channel.get_busy()
            assert len(take_unreleased_live_stream_reports()) == 1  # its context's registry


class PulsingScene(CountingScene):
    """Pulses the controllers' rumble on its second tick (a hit), as a game does."""

    @override
    def dt_tick(self, dt: float) -> None:
        """Pulse on the second tick."""
        super().dt_tick(dt)
        if self.frames_ticked == 2:
            SceneManager().rumble.pulse(low_frequency=1.0, high_frequency=0.5, duration=0.5)


# The input mode whose rumble counted joysticks through the devices door (BUGS.md #184.1)
JOYSTICK_MODE_ARGUMENTS = ('--input-mode', 'joystick')


class TestRumbleThroughAPlayback:
    """A playback never rumbles the player's real controllers, fast-forwarded or shown."""

    @pytest.mark.draws_frames
    def test_a_playback_scenes_rumble_never_reaches_a_device(self, tmp_path, mocker: MockerFixture):
        recording_path = record_counting_scene(
            tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES, scene_class=PulsingScene
        )
        with running_scene(CountingScene) as manager:
            device = mocker.Mock()
            mocker.patch.object(manager, '_rumble_devices', return_value=[device])
            live_rumble = manager.rumble
            assert start_playback_from_recording(
                manager=manager, path=recording_path, then=active_counting_scene(manager)
            )
            step(manager, frames=SHORT_RECORDED_FRAMES)
            assert manager.playback_session is None
            assert outcome_reason(manager) == 'end_of_recording'
            device.rumble.assert_not_called()
            assert manager.rumble is live_rumble
            # The playback's pulse is not carried into live play either
            step(manager)
            device.rumble.assert_not_called()
            # The live game's own rumble still reaches the device
            live_rumble.pulse(low_frequency=1.0, high_frequency=0.5, duration=0.5)
            step(manager)
            device.rumble.assert_called_once()

    @pytest.mark.draws_frames
    def test_rumble_asks_no_devices_door(self, tmp_path, mocker: MockerFixture):
        """Rumble goes to input_devices, so a recording holds no per-send joystick count.

        A count asked for rumble would be left unasked by a playback scope (which rumbles no
        device), and the played scene's next enumeration of its own would read it (BUGS.md
        #184.2). Joystick mode asked the count on every send before (#184.1).
        """
        recording_path = record_counting_scene(
            tmp_path=tmp_path,
            frames=SHORT_RECORDED_FRAMES,
            scene_class=PulsingScene,
            extra_arguments=JOYSTICK_MODE_ARGUMENTS,
        )
        recorded_counts = [
            answer
            for frame in read_trace_result(path=recording_path).trace['frames']
            for answer in frame.get('device_enumeration', [])
            if answer['call'] == JOYSTICK_COUNT_CALL
        ]
        assert recorded_counts == []
        with running_scene(CountingScene, extra_arguments=JOYSTICK_MODE_ARGUMENTS) as manager:
            live_devices = mocker.spy(manager, '_rumble_devices')
            assert start_playback_from_recording(
                manager=manager, path=recording_path, then=active_counting_scene(manager)
            )
            # Entering opens the recording's devices, asking its count once (#184.3); the
            # pulse comes on the played scene's second tick, after this
            step(manager)
            assert manager.playback_session is not None
            asked_counts = mocker.spy(ReplayDeviceRegistry, 'joystick_count')
            step(manager, frames=SHORT_RECORDED_FRAMES - 1)
            assert outcome_reason(manager) == 'end_of_recording'
            asked_counts.assert_not_called()
            live_devices.assert_not_called()


class TestDevicesInAPlayback:
    """A playback opens its recording's devices in its mode; the live ones wait (#184.3)."""

    @pytest.mark.draws_frames
    def test_a_joystick_mode_recording_plays_without_a_controller_manager(self, tmp_path):
        recording_path = record_counting_scene(
            tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES, extra_arguments=JOYSTICK_MODE_ARGUMENTS
        )
        with running_scene(CountingScene) as manager:
            engine = manager.game_engine
            assert engine is not None
            live_controller_manager = engine.controller_manager
            live_devices = engine.input_devices
            assert live_controller_manager is not None  # auto, the default
            assert start_playback_from_recording(
                manager=manager, path=recording_path, then=active_counting_scene(manager)
            )
            step(manager)

            assert manager.playback_session is not None
            assert engine.controller_manager is None
            assert engine.input_devices.input_mode is InputMode.JOYSTICK

            step(manager, frames=SHORT_RECORDED_FRAMES)
            assert outcome_reason(manager) == 'end_of_recording'
            assert engine.controller_manager is live_controller_manager
            assert engine.input_devices is live_devices

    @pytest.mark.expected_log('WARNING', 'game.scenes', 'demo diverged: frame')
    @pytest.mark.draws_frames
    def test_a_playback_without_an_engine_has_no_devices_to_set_aside(
        self, tmp_path, mocker: MockerFixture
    ):
        """A bare scene manager (no engine) plays a scope; there are no live devices to swap.

        Without an engine nothing pumps events (``SceneManager._process_events``), so the scope
        diverges on its first frame (the recording pumped there): it still enters and ends
        without touching the engine's devices, which is what this checks.
        """
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
        with running_scene(CountingScene) as manager:
            engine = manager.game_engine
            assert engine is not None
            live_devices = engine.input_devices
            entered = mocker.spy(engine, 'enter_playback_devices')
            exited = mocker.spy(engine, 'exit_playback_devices')
            mocker.patch.object(
                SceneManager, 'game_engine', new_callable=mocker.PropertyMock, return_value=None
            )
            assert start_playback_from_recording(
                manager=manager, path=recording_path, then=active_counting_scene(manager)
            )

            step(manager, frames=SHORT_RECORDED_FRAMES)

            assert outcome_reason(manager) == 'diverged'
            assert manager.playback_session is None
            entered.assert_not_called()
            exited.assert_not_called()
            assert engine.input_devices is live_devices


class TestErrorsOpeningTheScopesDevices:
    """An error as the scope's devices are opened ends it; nothing of the live game is lost."""

    @pytest.mark.expected_log(
        'ERROR', 'game.scenes', 'The demo playback could not start; the live game goes on'
    )
    @pytest.mark.expected_log(
        'ERROR',
        'game.scenes',
        'To report this, run the game again with --log-level info and include t',
    )
    @pytest.mark.draws_frames
    @pytest.mark.parametrize('failing', ['open_connected_joysticks', 'open_connected_midi_ports'])
    def test_error_opening_the_scopes_devices_restores_the_live_game(
        self, tmp_path, mocker: MockerFixture, caplog, failing: str
    ):
        """The live game goes on: its ports, joysticks, rumble and events waiting to arrive."""
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=RECORDED_FRAMES)
        with running_scene(KeyReleaseCountingScene) as manager:
            engine = manager.game_engine
            assert engine is not None
            live_scene = active_counting_scene(manager)
            live_ports = engine.midi_manager.ports
            live_joysticks = engine.joystick_manager.joysticks
            live_devices = engine.input_devices
            live_rumble = manager.rumble
            start_playback_from_recording(manager=manager, path=recording_path, then=live_scene)
            # Held by an earlier scope, not delivered yet as this one begins
            redeliver_events(events=[(KEY_RELEASE, 'external')])
            mocker.patch.object(
                engine.joystick_manager if 'joysticks' in failing else engine.midi_manager,
                failing,
                side_effect=RuntimeError('no devices'),
            )
            marker_y = live_scene.marker.rect.y

            step(manager, frames=2)

            assert 'no devices' in caplog.text
            assert outcome_reason(manager) == 'error'
            assert manager.playback_session is None
            assert manager.active_scene is live_scene
            assert not has_scoped_sources()
            assert live_scene.frames_ticked == 2
            assert live_scene.marker.rect.y == marker_y + 1
            assert engine.midi_manager.ports is live_ports
            assert engine.joystick_manager.joysticks is live_joysticks
            assert engine.input_devices is live_devices
            assert manager.rumble is live_rumble


class TestOnlyScopedErrorsAreContained:
    """An error of the installed doors under a scope propagates as it would outside one."""

    @pytest.mark.draws_frames
    def test_a_session_recorder_error_propagates(self, tmp_path, mocker: MockerFixture):
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=RECORDED_FRAMES)
        with running_scene(CountingScene) as manager:
            installed_sources = active_sources()
            start_playback_from_recording(
                manager=manager, path=recording_path, then=active_counting_scene(manager)
            )
            step(manager)
            mocker.patch.object(installed_sources, 'end_frame', side_effect=OSError('disk full'))
            with pytest.raises(OSError, match='disk full'):
                step(manager)


class TestUnusableRequests:
    """Malformed recordings and requests that cannot be honoured start nothing."""

    @pytest.mark.expected_log(
        'WARNING',
        'game.replay.playback',
        'No demo: the recording cannot be replayed: The recording is malformed',
    )
    @pytest.mark.draws_frames
    @pytest.mark.parametrize('damage', ['bad_id', 'missing_id'])
    def test_a_malformed_recording_starts_nothing(self, tmp_path, caplog, damage):
        header, frames = record_later_scene(tmp_path=tmp_path)
        sprite = frames[1]['sprites'][0]
        if damage == 'bad_id':
            sprite['id'] = 'Broken'
        else:
            del sprite['id']
        with running_scene(CountingScene) as manager:
            assert not start_playback(
                manager=manager,
                header=header,
                frames=frames,
                then=required(manager.active_scene, what='the running scene'),
                options=PlaybackOptions(start_frame=LATER_SCENE_FRAME),
            )
        assert 'cannot be replayed' in caplog.text

    @pytest.mark.expected_log(
        'WARNING',
        'game.scenes',
        'The demo playback was not started: the scene that asked for it has gon',
    )
    @pytest.mark.draws_frames
    def test_a_request_in_the_frame_of_a_scene_switch_is_dropped(
        self, tmp_path, mocker: MockerFixture, caplog
    ):
        """The live scene left in the frame that asked: there is no live scene to return to."""
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
        with running_scene(CountingScene) as manager:
            live_scene = active_counting_scene(manager)
            next_scene = CountingScene(options=live_scene.options)

            def request_and_leave(dt: float) -> None:
                del dt
                assert start_playback_from_recording(
                    manager=manager, path=recording_path, then=live_scene
                )
                live_scene.next_scene = next_scene

            mocker.patch.object(live_scene, 'dt_tick', side_effect=request_and_leave)
            step(manager)
            assert manager.active_scene is next_scene
            step(manager)
            assert manager.playback_session is None
            assert manager.active_scene is next_scene
        assert 'the scene that asked for it has gone' in caplog.text


def record_switching_session(
    *,
    tmp_path: Path,
    scene_class: type[CountingScene],
    frames: int,
    option_overrides: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Record a scene that leaves for a new CountingScene mid-run.

    Args:
        tmp_path: Where the recording goes.
        scene_class: The leaving scene (switching or transitioning).
        frames: How many frames to record.
        option_overrides: Engine options to change for the run; given, frames run as start()
            runs them (frame clock, FPS events: ``step_finishing``).

    Returns:
        The recording's header fields and frames.

    """
    recording_path = tmp_path / f'{scene_class.__name__}-session.jsonl.gz'
    with running_scene(CameraFreeScene) as manager, contextlib.ExitStack() as restorations:
        engine = manager.game_engine
        assert engine is not None
        if option_overrides is not None:
            options_before = dict(manager.OPTIONS)
            manager.OPTIONS.update(option_overrides)
            restorations.callback(manager.OPTIONS.update, options_before)
        manager.dt = FRAME_SECONDS
        engine.start_trace_recording(path=recording_path)
        manager.switch_to_scene(scene_class(options=engine.OPTIONS))
        if option_overrides is not None:
            step_finishing(manager, frames=frames)
        else:
            step(manager, frames=frames)
        engine.stop_trace_recording()
    return recorded_trace(path=recording_path)


def arriving_scene_start_frame(*, frames: list[dict[str, Any]]) -> int:
    """Return the frame holding the arriving CountingScene's start.

    Returns:
        The frame index.

    """
    (start_frame,) = [
        index
        for index, frame in enumerate(frames)
        if frame.get(SCENE_START_FIELD, {}).get('scene_class') == 'CountingScene'
    ]
    return start_frame


class TestScenesThatBeganMidRun:
    """A playback starts at the scene's first logic frame, in the state it began that frame."""

    @pytest.mark.draws_frames
    def test_a_scene_switched_to_at_a_frames_end_plays_from_its_first_logic_frame(self, tmp_path):
        header, frames = record_switching_session(
            tmp_path=tmp_path,
            scene_class=SwitchingCountingScene,
            frames=RECORDED_FRAMES,
        )
        start_frame = arriving_scene_start_frame(frames=frames)
        # Set up at the end of frame SWITCHING_TICK - 1; its first dt_tick is the next frame's
        assert start_frame == SWITCHING_TICK
        with running_scene(CountingScene) as manager:
            assert start_playback(
                manager=manager,
                header=header,
                frames=frames,
                then=active_counting_scene(manager),
                options=PlaybackOptions(start_frame=start_frame),
            )
            step(manager, frames=RECORDED_FRAMES - start_frame)
            result = manager.last_playback_result
            assert result is not None
            assert result.divergence is None
            assert outcome_reason(manager) == 'end_of_recording'

    @pytest.mark.draws_frames
    def test_a_scene_that_arrived_by_a_transition_plays_from_its_first_logic_frame(self, tmp_path):
        transition_frames = round(TEST_FADE_SECONDS / FRAME_SECONDS)
        recorded_frames = SWITCHING_TICK + transition_frames + RECORDED_FRAMES
        header, frames = record_switching_session(
            tmp_path=tmp_path,
            scene_class=TransitioningCountingScene,
            frames=recorded_frames,
        )
        start_frame = arriving_scene_start_frame(frames=frames)
        # After the ride: the transition frames ran no logic on it
        assert start_frame > SWITCHING_TICK + 1
        with running_scene(CountingScene) as manager:
            assert start_playback(
                manager=manager,
                header=header,
                frames=frames,
                then=active_counting_scene(manager),
                options=PlaybackOptions(start_frame=start_frame),
            )
            step(manager, frames=recorded_frames - start_frame)
            result = manager.last_playback_result
            assert result is not None
            assert result.divergence is None
            assert outcome_reason(manager) == 'end_of_recording'

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('switch_tick', [SWITCHING_TICK, SWITCHING_TICK + 1])
    def test_fps_events_of_a_scene_that_began_mid_run_play_again_exactly(
        self, tmp_path, mocker: MockerFixture, switch_tick
    ):
        """The FPS event timer and an FPS event posted before the scene began are its start's.

        FPS events every other frame (an interval of FPS_EVENT_INTERVAL_MILLISECONDS): one
        switch tick leaves an FPS event queued for the scene's first logic frame, the other
        none; both need the recorded FPS timer.
        """
        mocker.patch.object(SwitchingCountingScene, 'SWITCH_TICK', switch_tick)
        header, frames = record_switching_session(
            tmp_path=tmp_path,
            scene_class=SwitchingCountingScene,
            frames=RECORDED_FRAMES,
            option_overrides={'fps_log_interval_ms': FPS_EVENT_INTERVAL_MILLISECONDS},
        )
        assert any(
            record['type'] == FPSEVENT
            for frame in frames
            for batch in frame['event_batches']
            for record in batch
        )
        start_frame = arriving_scene_start_frame(frames=frames)
        with running_scene(CountingScene) as manager:
            mocker.patch.dict(
                manager.OPTIONS, {'fps_log_interval_ms': FPS_EVENT_INTERVAL_MILLISECONDS}
            )
            assert start_playback(
                manager=manager,
                header=header,
                frames=frames,
                then=active_counting_scene(manager),
                options=PlaybackOptions(start_frame=start_frame),
            )
            step_finishing(manager, frames=RECORDED_FRAMES - start_frame)
            result = manager.last_playback_result
            assert result is not None
            assert result.divergence is None
            assert outcome_reason(manager) == 'end_of_recording'

    @pytest.mark.expected_log(
        'WARNING', 'game.replay.playback', 'No demo: the scene start at frame'
    )
    @pytest.mark.draws_frames
    def test_a_start_without_its_first_logic_frame_is_refused(self, tmp_path, caplog):
        """A start the playback cannot align (no first logic frame recorded) starts nothing."""
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
        header, frames = recorded_trace(path=recording_path)
        del frames[0][SCENE_START_FIELD]['first_logic_frame']
        with running_scene(CountingScene) as manager:
            assert not start_playback(
                manager=manager,
                header=header,
                frames=frames,
                then=required(manager.active_scene, what='the running scene'),
            )
        assert 'cannot be aligned' in caplog.text

    @pytest.mark.expected_log('WARNING', 'game.replay.playback', 'No demo: frame')
    @pytest.mark.draws_frames
    def test_an_unreadable_scene_start_is_refused(self, tmp_path, caplog):
        """A scene start that does not validate (an unknown field) starts nothing."""
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
        header, frames = recorded_trace(path=recording_path)
        frames[0][SCENE_START_FIELD]['unknown_field'] = 1
        with running_scene(CountingScene) as manager:
            assert not start_playback(
                manager=manager,
                header=header,
                frames=frames,
                then=required(manager.active_scene, what='the running scene'),
            )
            step(manager)
            assert manager.playback_session is None
        assert 'frame 0 holds an unusable scene start' in caplog.text


KEY_RELEASE = pygame.event.Event(pygame.KEYUP, key=pygame.K_SPACE, mod=0, unicode='', scancode=0)


class TestPlaybacksBackToBack:
    """Attract-mode loops: a scope that ends into a scene starting the next one."""

    @pytest.mark.draws_frames
    def test_a_release_held_by_a_demo_reaches_the_title_never_the_next_demo(
        self, tmp_path, mocker: MockerFixture
    ):
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
        key_up = mocker.spy(CountingScene, 'on_key_up_event')
        with running_scene(CountingScene) as manager:
            live_scene = active_counting_scene(manager)
            title = DemoLoopScene(options=live_scene.options)
            title.demo_path = recording_path
            title.demos_left = 1
            assert start_playback_from_recording(manager=manager, path=recording_path, then=title)
            step(manager)
            step(manager, KEY_RELEASE)
            step(manager, frames=SHORT_RECORDED_FRAMES - 2)
            # The first demo ended into the title, whose setup asked for the second
            assert manager.active_scene is title
            step(manager)
            assert manager.playback_session is not None
            step(manager, frames=SHORT_RECORDED_FRAMES)
            assert manager.playback_session is None
            assert manager.active_scene is title
            step(manager)
            # The release reached the title once, and never a playback scene
            assert [call.args[0] for call in key_up.call_args_list] == [title]
            assert manager._playback_requesting_scene is None

    @pytest.mark.draws_frames
    def test_a_scene_starting_right_after_a_scope_plays_back_exactly(self, tmp_path):
        """The events redelivered in its first logic frame are recorded, so it replays."""
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
        session_path = tmp_path / 'session.jsonl.gz'
        with running_scene(CountingScene) as manager:
            engine = manager.game_engine
            assert engine is not None
            engine.start_trace_recording(path=session_path)
            # Built while recording: it captures its start
            title = KeyReleaseCountingScene(options=engine.OPTIONS)
            start_playback_from_recording(manager=manager, path=recording_path, then=title)
            step(manager)
            step(manager, KEY_RELEASE)
            step(manager, frames=SHORT_RECORDED_FRAMES - 2)
            assert manager.active_scene is title
            step(manager, frames=LIVE_FRAMES_AFTER)
            engine.stop_trace_recording()
        header, frames = recorded_trace(path=session_path)
        (title_start_frame,) = [
            index
            for index, frame in enumerate(frames)
            if frame.get(SCENE_START_FIELD, {}).get('scene_class') == 'KeyReleaseCountingScene'
        ]
        assert [record['type'] for record in frames[title_start_frame]['redelivered_events']] == [
            pygame.KEYUP
        ]
        with running_scene(CountingScene) as manager:
            assert start_playback(
                manager=manager,
                header=header,
                frames=frames,
                then=active_counting_scene(manager),
                options=PlaybackOptions(start_frame=title_start_frame),
            )
            step(manager, frames=len(frames) - title_start_frame)
            result = manager.last_playback_result
            assert result is not None
            assert result.divergence is None
            assert outcome_reason(manager) == 'end_of_recording'


class CleanupFailingCountingScene(CountingScene):
    """A counting scene whose cleanup() raises while ``FAILS_CLEANUP`` is True."""

    FAILS_CLEANUP = False

    @override
    def cleanup(self: Self) -> None:
        """Clean up, then fail when asked to.

        Raises:
            RuntimeError: While ``FAILS_CLEANUP`` is True.

        """
        super().cleanup()
        if self.FAILS_CLEANUP:
            message = 'the played scene could not clean up'
            raise RuntimeError(message)


class PlaybackEndingSupervisor:
    """A live supervisor that asks the scene manager to end the playback on a chosen frame."""

    def __init__(self: Self, *, manager: SceneManager, frame_number: int) -> None:
        """Watch for ``frame_number``.

        Args:
            manager: The running scene manager.
            frame_number: The frame whose supervisor slot asks.

        """
        self.manager = manager
        self.frame_number = frame_number
        self.has_asked = False

    def on_frame(self: Self, *, frame_number: int, scene: Any) -> None:
        """Ask on the chosen frame (implements glitchygames.supervision.Supervisor)."""
        del scene
        if frame_number == self.frame_number:
            self.has_asked = True
            self.manager.end_playback()


class TestAScopeEndsDuringItsOwnRide:
    """A playback that ends while its scene fades leaves nothing of that ride behind."""

    @pytest.mark.draws_frames
    def test_the_rides_stick_never_reaches_the_live_game(self, tmp_path):
        """The played ride's stick motion belongs to the playback, not to the live game's ride."""
        recording_path = tmp_path / 'cut-off-in-a-ride.jsonl.gz'
        with running_scene(CameraFreeScene) as manager:
            engine = manager.game_engine
            assert engine is not None
            engine.start_trace_recording(path=recording_path)
            manager.switch_to_scene(TransitioningCountingScene(options=engine.OPTIONS))
            step(manager, frames=SWITCHING_TICK)
            step(manager, stand_in_stick_x(STICK_FULL_RIGHT))
            step(manager)
            if manager._active_transition is None:
                pytest.fail('The recording does not end inside the ride')
            engine.stop_trace_recording()

        with running_scene(HeldInputScene) as manager:
            live_scene = manager.active_scene
            assert isinstance(live_scene, HeldInputScene)
            install_stand_in_devices(descriptors=[STAND_IN_STICK])
            step(
                manager,
                pygame.event.Event(
                    pygame.JOYDEVICEADDED,
                    device_index=STAND_IN_STICK.device_index,
                    guid=STAND_IN_STICK.guid,
                ),
            )
            assert start_playback_from_recording(
                manager=manager, path=recording_path, then=live_scene
            )
            step(manager, frames=SWITCHING_TICK + 1)
            is_riding_in_the_scope = (
                manager.in_playback_scope and manager._active_transition is not None
            )
            if not is_riding_in_the_scope:
                pytest.fail('The playback never rode')
            step(manager)
            if manager.in_playback_scope or manager.active_scene is not live_scene:
                pytest.fail('The scope never ended back in the live scene')

            arriving_scene = HeldInputScene(options=live_scene.options)
            live_scene.transition_to(arriving_scene, FadeTransition(duration=TEST_FADE_SECONDS))
            # The frame that asks for the ride, and one for the fade's rounded length
            step(manager, frames=round(TEST_FADE_SECONDS / FRAME_SECONDS) + 2)

            assert manager._active_transition is None
            assert manager.active_scene is arriving_scene
            assert arriving_scene.motions == []
            assert not arriving_scene.actions.is_held(STICK_ACTION)

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('is_pressed_in_a_live_ride', [False, True])
    def test_a_live_keys_release_goes_where_its_live_press_went(
        self, tmp_path, is_pressed_in_a_live_ride
    ):
        """A playback drops a press of the same key in its own ride: the live key is another's.

        Pressed in the live scene, its release after the playback arrives; pressed in a live
        ride, which dropped it, it does not.
        """
        recording_path = tmp_path / 'key-in-a-ride.jsonl.gz'
        with running_scene(CameraFreeScene) as manager:
            engine = manager.game_engine
            assert engine is not None
            engine.start_trace_recording(path=recording_path)
            manager.switch_to_scene(TransitioningCountingScene(options=engine.OPTIONS))
            step(manager, press(pygame.K_RIGHT))
            step(manager, release(pygame.K_RIGHT))
            step(manager, frames=SWITCHING_TICK - 2)
            step(manager, press(pygame.K_RIGHT))
            step(manager)
            if manager._active_transition is None:
                pytest.fail('The recording does not end inside the ride')
            engine.stop_trace_recording()

        with running_scene(KeyReleaseCountingScene) as manager:
            live_scene = manager.active_scene
            assert isinstance(live_scene, KeyReleaseCountingScene)
            if is_pressed_in_a_live_ride:
                arriving_scene = KeyReleaseCountingScene(options=live_scene.options)
                live_scene.transition_to(arriving_scene, FadeTransition(duration=TEST_FADE_SECONDS))
                step(manager)
                step(manager, press(pygame.K_RIGHT))
                step(manager, frames=round(TEST_FADE_SECONDS / FRAME_SECONDS))
                live_scene = arriving_scene
            else:
                step(manager, press(pygame.K_RIGHT))
            if manager.active_scene is not live_scene or manager._active_transition is not None:
                pytest.fail('The live game is not ready for the playback')
            rows_before = live_scene.marker.rect.y
            assert start_playback_from_recording(
                manager=manager, path=recording_path, then=live_scene
            )
            step(manager, frames=SWITCHING_TICK + 1)
            if not manager.in_playback_scope or manager._active_transition is None:
                pytest.fail('The playback never rode')
            step(manager, frames=2)
            if manager.in_playback_scope or manager.active_scene is not live_scene:
                pytest.fail('The scope never ended back in the live scene')
            step(manager, release(pygame.K_RIGHT))

            releases = live_scene.marker.rect.y - rows_before
            assert releases == (0 if is_pressed_in_a_live_ride else 1)


class TestScopeHousekeeping:
    """The requesting scene is forgotten, teardown drops held posts, events keep their order."""

    @pytest.mark.expected_log(
        'WARNING',
        'game.scenes',
        'The demo playback was not started: the scene that asked for it has gon',
    )
    @pytest.mark.draws_frames
    def test_a_playback_waits_for_a_transition_the_scene_asked_for(self, tmp_path):
        """The ride goes first, and takes the scene that asked for the playback with it."""
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
        with running_scene(CountingScene) as manager:
            live_scene = active_counting_scene(manager)
            arriving_scene = CountingScene(options=live_scene.options)
            start_playback_from_recording(manager=manager, path=recording_path, then=live_scene)
            live_scene.transition_to(arriving_scene, FadeTransition(duration=TEST_FADE_SECONDS))
            step(manager)
            assert manager.playback_session is None
            assert manager.active_scene is arriving_scene

            step(manager, frames=round(TEST_FADE_SECONDS / FRAME_SECONDS) + 2)

            assert manager.playback_session is None
            assert manager.active_scene is arriving_scene

    @pytest.mark.expected_log(
        'WARNING',
        'game.scenes',
        'The demo playback was not started: the scene that asked for it has gon',
    )
    @pytest.mark.draws_frames
    def test_the_requesting_scene_is_forgotten(self, tmp_path):
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
        with running_scene(CountingScene) as manager:
            live_scene = active_counting_scene(manager)
            start_playback_from_recording(manager=manager, path=recording_path, then=live_scene)
            step(manager)
            assert manager.playback_session is not None
            assert manager._playback_requesting_scene is None
            step(manager, frames=SHORT_RECORDED_FRAMES)
            # Dropped: the asking scene has gone by the next frame
            start_playback_from_recording(manager=manager, path=recording_path, then=live_scene)
            manager.switch_to_scene(CountingScene(options=live_scene.options))
            step(manager)
            assert manager.playback_session is None
            assert manager._playback_requesting_scene is None
            # Terminated with a request pending
            start_playback_from_recording(
                manager=manager,
                path=recording_path,
                then=required(manager.active_scene, what='the running scene'),
            )
            manager.terminate()
            assert manager._playback_requesting_scene is None

    @pytest.mark.expected_log(
        'ERROR', 'game.scenes', 'The demo playback could not start; the live game goes on'
    )
    @pytest.mark.expected_log(
        'ERROR',
        'game.scenes',
        'To report this, run the game again with --log-level info and include t',
    )
    @pytest.mark.draws_frames
    def test_a_failure_entering_the_scope_pops_the_scoped_doors(
        self, tmp_path, mocker: MockerFixture
    ):
        """An error after the doors are pushed, before the session is set, leaves none pushed."""
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
        with running_scene(CountingScene) as manager:
            live_scene = active_counting_scene(manager)
            mocker.patch(
                'glitchygames.scenes.scene.take_redelivered_events',
                side_effect=RuntimeError('cannot take the held events'),
            )
            start_playback_from_recording(manager=manager, path=recording_path, then=live_scene)
            # Contained: the live game goes on (_enter_requested_playback)
            step(manager)
            assert manager.playback_session is None
            assert not has_scoped_sources()

    @pytest.mark.draws_frames
    def test_teardown_drops_the_held_live_posts(self, tmp_path):
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=RECORDED_FRAMES)
        with running_scene(CountingScene) as manager:
            start_playback_from_recording(
                manager=manager, path=recording_path, then=active_counting_scene(manager)
            )
            post_event(pygame.event.Event(pygame.USEREVENT, {'live': True}))
            step(manager)
            manager.terminate()
            assert not [event for event in pygame.event.get() if event.type == pygame.USEREVENT]
            assert take_redelivered_events() == []

    @pytest.mark.draws_frames
    def test_held_events_come_back_in_their_original_order(self, tmp_path, mocker: MockerFixture):
        """A live post held on the first pump comes back before a release held later."""
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
        with running_scene(CountingScene) as manager:
            engine = manager.game_engine
            assert engine is not None
            start_playback_from_recording(
                manager=manager, path=recording_path, then=active_counting_scene(manager)
            )
            post_event(pygame.event.Event(pygame.USEREVENT, {'live': True}))
            step(manager)
            step(manager, KEY_RELEASE)
            step(manager, frames=SHORT_RECORDED_FRAMES - 2)
            assert manager.playback_session is None
            pump = mocker.spy(engine, '_pump_events')
            step(manager)
            assert [event.type for event in pump.spy_return] == [pygame.USEREVENT, pygame.KEYUP]

    @pytest.mark.draws_frames
    def test_an_untracked_post_queued_before_the_scope_comes_back_after_it(
        self, tmp_path, mocker: MockerFixture
    ):
        """A custom event posted outside post_event, before the scope: held, then redelivered."""
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
        with running_scene(CountingScene) as manager:
            engine = manager.game_engine
            assert engine is not None
            start_playback_from_recording(
                manager=manager, path=recording_path, then=active_counting_scene(manager)
            )
            # Untracked: internal by its type alone (a custom type)
            pygame.event.post(pygame.event.Event(pygame.USEREVENT, {'untracked': True}))
            step(manager, frames=SHORT_RECORDED_FRAMES)
            assert manager.playback_session is None
            result = manager.last_playback_result
            assert result is not None
            assert result.divergence is None
            pump = mocker.spy(engine, '_pump_events')
            step(manager)
            assert [(event.type, event.dict) for event in pump.spy_return] == [
                (pygame.USEREVENT, {'untracked': True})
            ]

    @pytest.mark.expected_log('WARNING', 'game.scenes', 'demo diverged: frame')
    @pytest.mark.draws_frames
    def test_an_untracked_post_during_the_scope_is_the_playbacks_and_diverges(self, tmp_path):
        """A custom event posted outside post_event mid-scope goes to the replay's merge.

        The recording has no such event, so the replay reports it as an unexpected internal
        event and the scope ends there.
        """
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
        with running_scene(CountingScene) as manager:
            start_playback_from_recording(
                manager=manager, path=recording_path, then=active_counting_scene(manager)
            )
            step(manager)
            assert manager.playback_session is not None
            pygame.event.post(pygame.event.Event(pygame.USEREVENT, {'untracked': True}))
            step(manager)
            assert manager.playback_session is None
            assert outcome_reason(manager) == 'diverged'
            result = manager.last_playback_result
            assert result is not None
            assert result.divergence is not None
            assert result.divergence.field == 'unexpected internal event'

    @pytest.mark.expected_log('ERROR', 'game.scenes', 'The playback scene failed to clean up')
    @pytest.mark.draws_frames
    def test_a_played_scene_whose_cleanup_fails_is_logged_and_the_live_game_returns(
        self, tmp_path, mocker: MockerFixture, caplog
    ):
        recording_path = record_counting_scene(
            tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES, scene_class=CleanupFailingCountingScene
        )
        mocker.patch.object(CleanupFailingCountingScene, 'FAILS_CLEANUP', new=True)
        with running_scene(CountingScene) as manager:
            live_scene = active_counting_scene(manager)
            start_playback_from_recording(manager=manager, path=recording_path, then=live_scene)
            step(manager, frames=SHORT_RECORDED_FRAMES + 1)
            assert manager.playback_session is None
            assert manager.active_scene is live_scene
            assert outcome_reason(manager) == 'end_of_recording'
        failures = [
            record
            for record in caplog.records
            if record.getMessage() == 'The playback scene failed to clean up'
        ]
        assert len(failures) == 1
        assert failures[0].exc_info is not None
        assert 'the played scene could not clean up' in str(failures[0].exc_info[1])

    @pytest.mark.draws_frames
    def test_a_cut_off_recording_ends_as_truncated(self, tmp_path):
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=RECORDED_FRAMES)
        cut_off_after_frame(recording_path=recording_path, frame_number=SHORT_RECORDED_FRAMES - 1)
        with running_scene(CountingScene) as manager:
            start_playback_from_recording(
                manager=manager, path=recording_path, then=active_counting_scene(manager)
            )
            step(manager, frames=SHORT_RECORDED_FRAMES)
            assert manager.playback_session is None
            assert outcome_reason(manager) == 'truncated'


class TestPlayRecordingDemos:
    """SceneManager.play_recording: an attract-mode demo that returns to a scene."""

    @pytest.mark.draws_frames
    def test_a_demo_runs_and_returns(self, tmp_path):
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
        with running_scene(CountingScene) as manager:
            title_scene = required(manager.active_scene, what='the running scene')
            manager.play_recording(path=recording_path, then=title_scene)
            step(manager)
            assert manager.playback_session is not None
            step(manager, frames=SHORT_RECORDED_FRAMES + 1)
            assert manager.active_scene is title_scene
            assert manager.playback_session is None
            assert outcome_reason(manager) == 'end_of_recording'

    @pytest.mark.draws_frames
    def test_a_key_in_the_demos_last_frame_ends_it_as_exit_input(self, tmp_path):
        """Two reasons to end in one frame: the first found (the key, at the pump) is kept."""
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
        with running_scene(CountingScene) as manager:
            title_scene = required(manager.active_scene, what='the running scene')
            manager.play_recording(path=recording_path, then=title_scene)
            # The scope's frames: the last recorded one reads the press
            step(manager, frames=SHORT_RECORDED_FRAMES - 1)
            session = manager.playback_session
            assert session is not None
            assert session.sources.frames_played == SHORT_RECORDED_FRAMES - 1
            step(manager, press(pygame.K_SPACE))
            assert manager.playback_session is None
            assert manager.active_scene is title_scene
            assert outcome_reason(manager) == 'exit_input'
            result = manager.last_playback_result
            assert result is not None
            assert result.end_reason == 'end_of_recording'

    @pytest.mark.draws_frames
    def test_the_games_end_playback_after_the_exit_press_keeps_exit_input(self, tmp_path):
        """A live supervisor's end_playback() in the frame a key ended the demo changes nothing.

        The press is pumped before the supervisor slot, so the first reason found is the
        press: the game's request in the same frame does not replace it.
        """
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=RECORDED_FRAMES)
        with running_scene(CountingScene) as manager:
            title_scene = required(manager.active_scene, what='the running scene')
            manager.play_recording(path=recording_path, then=title_scene)
            step(manager)
            assert manager.playback_session is not None
            supervisor = PlaybackEndingSupervisor(
                manager=manager, frame_number=manager.frame_number
            )
            manager.add_supervisor(supervisor=supervisor)
            step(manager, press(pygame.K_SPACE))
            assert supervisor.has_asked
            assert manager.playback_session is None
            assert manager.active_scene is title_scene
            assert outcome_reason(manager) == 'exit_input'

    @pytest.mark.draws_frames
    def test_any_key_ends_the_demo(self, tmp_path, mocker: MockerFixture):
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=RECORDED_FRAMES)
        key_down = mocker.spy(CountingScene, 'on_key_down_event')
        with running_scene(CountingScene) as manager:
            title_scene = required(manager.active_scene, what='the running scene')
            manager.play_recording(path=recording_path, then=title_scene)
            step(manager, frames=2)
            assert manager.playback_session is not None
            step(manager, press(pygame.K_SPACE))
            assert manager.playback_session is None
            assert manager.active_scene is title_scene
            assert outcome_reason(manager) == 'exit_input'
            # The press that ended the demo is not delivered to the scene it returns to
            step(manager)
            key_down.assert_not_called()

    @pytest.mark.expected_log('WARNING', 'game.replay.playback', 'No demo', count=2)
    @pytest.mark.draws_frames
    def test_an_unusable_demo_is_logged_and_nothing_starts(self, tmp_path, caplog):
        broken_path = tmp_path / 'broken.jsonl.gz'
        broken_path.write_bytes(b'not a trace')
        with running_scene(CountingScene) as manager:
            manager.play_recording(
                path=broken_path, then=required(manager.active_scene, what='the running scene')
            )
            manager.play_recording(
                path=tmp_path / 'missing.jsonl.gz',
                then=required(manager.active_scene, what='the running scene'),
            )
            step(manager)
            assert manager.playback_session is None
            assert manager.last_playback_outcome is None
        assert 'demo' in caplog.text
        assert 'cannot be read' in caplog.text
        assert {record.levelname for record in caplog.records if 'demo' in record.message} == {
            'WARNING'
        }

    @pytest.mark.expected_log(
        'WARNING',
        'game.replay.playback',
        'No demo: no loaded scene class matches NoSuchScene (logical name tests',
    )
    @pytest.mark.draws_frames
    def test_a_recording_of_another_game_is_logged_and_nothing_starts(self, tmp_path, caplog):
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
        header, frames = recorded_trace(path=recording_path)
        frames[0][SCENE_START_FIELD]['scene_class'] = 'NoSuchScene'
        with running_scene(CountingScene) as manager:
            assert not start_playback(
                manager=manager,
                header=header,
                frames=frames,
                then=required(manager.active_scene, what='the running scene'),
            )
            step(manager)
            assert manager.playback_session is None
        assert 'No demo: no loaded scene class matches NoSuchScene' in caplog.text

    @pytest.mark.expected_log(
        'WARNING',
        'game.replay.playback',
        'No demo: the recording cannot be replayed: The recording header saves',
    )
    @pytest.mark.draws_frames
    def test_a_recording_whose_header_saves_are_not_a_mapping_is_logged(self, tmp_path, caplog):
        """The playback's saves start from the header's: a header that holds none is refused."""
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=SHORT_RECORDED_FRAMES)
        header, frames = recorded_trace(path=recording_path)
        header['saves'] = ['not', 'a', 'mapping']
        with running_scene(CountingScene) as manager:
            assert not start_playback(
                manager=manager,
                header=header,
                frames=frames,
                then=required(manager.active_scene, what='the running scene'),
            )
            step(manager)
            assert manager.playback_session is None
        assert (
            'No demo: the recording cannot be replayed: '
            "The recording header saves is not a mapping: ['not', 'a', 'mapping']"
        ) in caplog.text

    @pytest.mark.expected_log('WARNING', 'game.scenes', 'demo diverged: frame')
    @pytest.mark.draws_frames
    def test_a_diverging_demo_ends_early_and_says_so(self, tmp_path, caplog):
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=20)
        tamper_sprite_in_frame(recording_path=recording_path, frame_number=TAMPERED_FRAME + 1)
        with running_scene(CountingScene) as manager:
            title_scene = required(manager.active_scene, what='the running scene')
            manager.play_recording(path=recording_path, then=title_scene)
            step(manager, frames=TAMPERED_FRAME + 4)
            assert manager.active_scene is title_scene
            assert manager.playback_session is None
            assert outcome_reason(manager) == 'diverged'
        assert 'demo diverged: frame' in caplog.text
        diverged_warnings = [
            record
            for record in caplog.records
            if record.levelname == 'WARNING' and 'demo diverged' in record.message
        ]
        assert len(diverged_warnings) == 1

    @pytest.mark.draws_frames
    def test_a_cut_off_demo_plays_to_its_cut_off_and_logs_at_info(self, tmp_path, caplog):
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=RECORDED_FRAMES)
        cut_off_after_frame(recording_path=recording_path, frame_number=SHORT_RECORDED_FRAMES - 1)
        with caplog.at_level(logging.INFO), running_scene(CountingScene) as manager:
            manager.play_recording(
                path=recording_path, then=required(manager.active_scene, what='the running scene')
            )
            step(manager, frames=SHORT_RECORDED_FRAMES + 1)
            assert outcome_reason(manager) == 'truncated'
        assert 'truncated' in caplog.text
        assert not [
            record
            for record in caplog.records
            if record.levelname == 'WARNING'
            and record.name.startswith(('game.replay', 'game.scenes'))
        ]

    @pytest.mark.draws_frames
    def test_after_a_demo_that_switches_scenes_game_over_restarts_the_live_game(
        self, tmp_path, mocker: MockerFixture
    ):
        """The scope keeps SceneManager.previous_scene, which GameOverScene.play_again restarts."""
        recording_path = record_counting_scene(
            tmp_path=tmp_path, frames=RECORDED_FRAMES, scene_class=SwitchingCountingScene
        )
        with running_scene(KeyReleaseCountingScene) as manager:
            live_game = required(manager.active_scene, what='the running scene')
            game_over = GameOverScene(options=manager.OPTIONS)
            manager.switch_to_scene(game_over)
            assert manager.previous_scene is live_game
            manager.play_recording(path=recording_path, then=game_over)
            step(manager, frames=RECORDED_FRAMES + 2)
            assert outcome_reason(manager) == 'end_of_recording'
            assert manager.active_scene is game_over
            assert manager.previous_scene is live_game
            switch_to_scene = mocker.spy(manager, 'switch_to_scene')
            game_over.play_again()
            (restarted_game,), _keywords = switch_to_scene.call_args
            assert type(restarted_game) is KeyReleaseCountingScene

    @pytest.mark.draws_frames
    def test_a_demo_from_the_pause_screen_keeps_the_game_paused_behind_it(
        self, tmp_path, mocker: MockerFixture
    ):
        """The demo's own scene switches neither clean up the paused game nor unpause it."""
        recording_path = record_counting_scene(
            tmp_path=tmp_path, frames=RECORDED_FRAMES, scene_class=SwitchingCountingScene
        )
        with running_scene(KeyReleaseCountingScene) as manager:
            game = required(manager.active_scene, what='the running scene')
            assert game is not None
            setup = mocker.spy(game, 'setup')
            cleanup = mocker.spy(game, 'cleanup')
            pause_scene = PauseScene(options=manager.OPTIONS)
            manager.switch_to_scene(pause_scene)
            manager.play_recording(path=recording_path, then=pause_scene)
            step(manager, frames=RECORDED_FRAMES + 2)
            assert outcome_reason(manager) == 'end_of_recording'
            assert manager.active_scene is pause_scene
            cleanup.assert_not_called()
            game.unpause()
            assert manager.active_scene is game
            setup.assert_not_called()
            cleanup.assert_not_called()

    @pytest.mark.draws_frames
    def test_a_demo_that_ends_with_a_change_waiting_takes_it_along(self, tmp_path):
        """The played game pauses in the frame it ends, and the demo stops there.

        Nothing of it reaches the live game
        (bugs/2026-12-16-a-pause-in-the-frame-the-game-ends-loses-the-game-over.md).
        """
        recording_path = record_counting_scene(
            tmp_path=tmp_path, frames=RECORDED_FRAMES, scene_class=PausingAsItLeavesCountingScene
        )
        with running_scene(KeyReleaseCountingScene) as manager:
            live_game = active_counting_scene(manager)
            manager.play_recording(path=recording_path, then=live_game)
            step(manager, frames=RECORDED_FRAMES - 1)
            assert isinstance(manager.active_scene, PauseScene)
            played_game = required(manager._paused_scene, what='the played game')
            assert played_game.change_after_takeover is not None

            step(manager, frames=3)

            assert outcome_reason(manager) == 'end_of_recording'
            assert manager.active_scene is live_game
            assert played_game.change_after_takeover is None
            assert live_game.change_after_takeover is None
            assert live_game.next_scene is None
            assert live_game.setup_calls == 1

    @pytest.mark.expected_log(
        'WARNING', 'game.scenes', 'A playback is already starting or playing; demo not started'
    )
    @pytest.mark.draws_frames
    def test_a_demo_asked_for_during_a_demo_is_refused(self, tmp_path, caplog):
        recording_path = record_counting_scene(tmp_path=tmp_path, frames=RECORDED_FRAMES)
        with running_scene(CountingScene) as manager:
            manager.play_recording(
                path=recording_path, then=required(manager.active_scene, what='the running scene')
            )
            manager.play_recording(
                path=recording_path, then=required(manager.active_scene, what='the running scene')
            )
            step(manager)
            assert manager.playback_session is not None
        assert 'already starting or playing' in caplog.text


# A throwaway gameplay flag a demo's scene reads every tick (rule 9 of replay/playback.py): on by
# default (gameplay() declares it so), and off in recordings made before it. A test proving a
# value was served records one that differs from both the default and the live run's value, or
# checks the RECORDED reason inside the scope: otherwise "served" cannot be told from "never served"
DEMO_RULE = 'demo-rule'
DEMO_RULE_OPTION = option_name(flag_name=DEMO_RULE)
# A removed gameplay flag whose off behavior was kept
GONE_RULE = 'gone-rule'
DEMO_FLAG_CATALOG = catalog(gameplay(DEMO_RULE), retired={GONE_RULE: False})
DEMO_FLAG_OPTIONS = PlaybackOptions(flag_catalog=DEMO_FLAG_CATALOG)
# How far the marker drops on a tick the rule is on: a recording made with it on diverges from a
# playback with it off
RULE_DROP = 7


def demo_rule_state() -> FlagState:
    """The throwaway gameplay flag's state in the current context.

    Returns:
        The state.

    """
    return flag_state(name=DEMO_RULE, flags=DEMO_FLAG_CATALOG.declared)


class RuleReadingScene(CountingScene):
    """A counting scene whose marker also drops by RULE_DROP on each tick DEMO_RULE is on."""

    # The value each tick read, in order
    values_read: ClassVar[list[bool]] = []

    @override
    def dt_tick(self: Self, dt: float) -> None:
        """Count, draw, then read the rule; the marker's place shows what it said."""
        super().dt_tick(dt)
        rule_is_on = demo_rule_state().value
        RuleReadingScene.values_read.append(rule_is_on)
        self.marker.rect.y = RULE_DROP if rule_is_on else 0


def ask_demo_rule(*, value: bool | None) -> None:
    """Make the current context's command line have asked DEMO_RULE this (None: nothing asked).

    Args:
        value: The value typed, or None for none.

    """
    asked = {} if value is None else {DEMO_RULE_OPTION: value}
    replace_flag_answers(answers=FlagAnswers(asked=asked, recorded={}))


def record_rule_reading_scene(*, tmp_path: Path, rule_is_on: bool) -> Path:
    """Record RuleReadingScene with DEMO_RULE asked as given; its header holds the value.

    Returns:
        The recording's path.

    """
    recording_path = tmp_path / f'rule-{rule_is_on}.jsonl.gz'
    with running_scene(CameraFreeScene) as manager:
        engine = manager.game_engine
        assert engine is not None
        ask_demo_rule(value=rule_is_on)
        engine.start_trace_recording(path=recording_path)
        manager.switch_to_scene(RuleReadingScene(options=engine.OPTIONS))
        step(manager, frames=RECORDED_FRAMES)
        engine.stop_trace_recording()

    # The engine's own options hold the real flags only: write the throwaway one as a run of a
    # build declaring it would
    def hold_the_rule(trace: dict[str, Any]) -> None:
        trace['options'][DEMO_RULE_OPTION] = rule_is_on

    rewrite_recording(recording_path=recording_path, change=hold_the_rule)
    return recording_path


def recording_holding_options(*, path: Path, values: dict[str, Any]) -> Path:
    """Write these option values into a recording's header, in place.

    Returns:
        The path.

    """

    def hold(trace: dict[str, Any]) -> None:
        trace['options'].update(values)

    rewrite_recording(recording_path=path, change=hold)
    return path


@pytest.fixture
def rule_values_read() -> Generator[list[bool]]:
    """RuleReadingScene's reads, empty for the test and emptied after it.

    Yields:
        The reads.

    """
    RuleReadingScene.values_read.clear()
    yield RuleReadingScene.values_read
    RuleReadingScene.values_read.clear()


class TestAPlaybackServesTheRecordingsGameplayFlags:
    """A demo plays its recording's gameplay flag values, and the live run gets its own back."""

    @pytest.mark.draws_frames
    def test_a_demo_recorded_with_the_other_value_plays_as_recorded(
        self, tmp_path, rule_values_read
    ):
        recording_path = record_rule_reading_scene(tmp_path=tmp_path, rule_is_on=True)
        rule_values_read.clear()
        with running_scene(CountingScene) as manager:
            live_scene = active_counting_scene(manager)
            # The live run asked it off on its command line
            ask_demo_rule(value=False)
            assert start_playback_from_recording(
                manager=manager, path=recording_path, then=live_scene, options=DEMO_FLAG_OPTIONS
            )
            step(manager)
            # Inside the scope, as the recording holds it
            assert demo_rule_state() == FlagState(
                flag_name=DEMO_RULE,
                value=True,
                reason=FlagReason.RECORDED,
                reason_text='as the recording holds it',
            )
            step(manager, frames=RECORDED_FRAMES - 1)
            assert manager.playback_session is None
            result = required(manager.last_playback_result, what='the playback result')
            # Played identically to its recording
            assert result.divergence is None
            assert outcome_reason(manager) == 'end_of_recording'
            assert rule_values_read == [True] * RECORDED_FRAMES
            # The live run's own value is back, for its own reason
            assert demo_rule_state() == FlagState(
                flag_name=DEMO_RULE,
                value=False,
                reason=FlagReason.STATIC,
                reason_text=f'turned off by --no-{DEMO_RULE}',
            )

    @pytest.mark.draws_frames
    def test_a_demo_recorded_before_the_flag_plays_its_value_when_unrecorded(
        self, tmp_path, rule_values_read
    ):
        recording_path = record_rule_reading_scene(tmp_path=tmp_path, rule_is_on=False)

        def drop_the_rule(trace: dict[str, Any]) -> None:
            del trace['options'][DEMO_RULE_OPTION]

        rewrite_recording(recording_path=recording_path, change=drop_the_rule)
        rule_values_read.clear()
        with running_scene(CountingScene) as manager:
            live_scene = active_counting_scene(manager)
            ask_demo_rule(value=True)
            assert start_playback_from_recording(
                manager=manager, path=recording_path, then=live_scene, options=DEMO_FLAG_OPTIONS
            )
            step(manager)
            assert demo_rule_state().reason_text == (
                'the recording holds none: its value_when_unrecorded'
            )
            step(manager, frames=RECORDED_FRAMES - 1)
            result = required(manager.last_playback_result, what='the playback result')
            assert result.divergence is None
            assert rule_values_read == [False] * RECORDED_FRAMES
            assert demo_rule_state().value

    @pytest.mark.expected_log(
        'WARNING', 'game.scenes', 'A playback is already starting or playing; demo not started'
    )
    @pytest.mark.draws_frames
    def test_a_request_inside_the_scope_is_refused_and_the_values_hold(
        self, tmp_path, rule_values_read, caplog
    ):
        """Scopes do not nest: a second demo asked for inside one changes no answer.

        The scope's demo is recorded off, against the flag's default and the live run's on; the
        refused one is recorded on.
        """
        recording_path = record_rule_reading_scene(tmp_path=tmp_path, rule_is_on=False)
        other_recording = record_rule_reading_scene(tmp_path=tmp_path / 'other', rule_is_on=True)
        rule_values_read.clear()
        with running_scene(CountingScene) as manager:
            live_scene = active_counting_scene(manager)
            assert demo_rule_state().value
            assert start_playback_from_recording(
                manager=manager, path=recording_path, then=live_scene, options=DEMO_FLAG_OPTIONS
            )
            step(manager)
            assert not start_playback_from_recording(
                manager=manager, path=other_recording, then=live_scene, options=DEMO_FLAG_OPTIONS
            )
            assert demo_rule_state() == FlagState(
                flag_name=DEMO_RULE,
                value=False,
                reason=FlagReason.RECORDED,
                reason_text='as the recording holds it',
            )
            step(manager, frames=RECORDED_FRAMES - 1)
            result = required(manager.last_playback_result, what='the playback result')
            assert result.divergence is None
            assert rule_values_read == [False] * RECORDED_FRAMES
            assert demo_rule_state() == FlagState(
                flag_name=DEMO_RULE,
                value=True,
                reason=FlagReason.DEFAULT,
                reason_text='on by default',
            )
        assert 'already starting or playing' in caplog.text

    @pytest.mark.draws_frames
    def test_demos_played_one_after_another_each_serve_their_own(self, tmp_path, rule_values_read):
        recorded_on = record_rule_reading_scene(tmp_path=tmp_path, rule_is_on=True)
        recorded_off = record_rule_reading_scene(tmp_path=tmp_path / 'off', rule_is_on=False)
        rule_values_read.clear()
        with running_scene(CountingScene) as manager:
            live_scene = active_counting_scene(manager)
            for recording_path in (recorded_on, recorded_off):
                assert start_playback_from_recording(
                    manager=manager,
                    path=recording_path,
                    then=live_scene,
                    options=DEMO_FLAG_OPTIONS,
                )
                # The first demo's value is also the live run's: the reason tells them apart
                step(manager)
                assert demo_rule_state().reason is FlagReason.RECORDED
                step(manager, frames=RECORDED_FRAMES - 1)
                result = required(manager.last_playback_result, what='the playback result')
                assert result.divergence is None
                assert demo_rule_state().reason is FlagReason.DEFAULT
            assert rule_values_read == [True] * RECORDED_FRAMES + [False] * RECORDED_FRAMES

    @pytest.mark.expected_log('ERROR', 'game.scenes', 'Playback failed; returning to the live game')
    @pytest.mark.expected_log(
        'ERROR',
        'game.scenes',
        'To report this, run the game again with --log-level info and include t',
    )
    @pytest.mark.draws_frames
    def test_a_scope_ended_by_an_error_gives_the_live_values_back(
        self, tmp_path, mocker: MockerFixture, rule_values_read, caplog
    ):
        recording_path = record_rule_reading_scene(tmp_path=tmp_path, rule_is_on=True)
        with running_scene(CountingScene) as manager:
            live_scene = active_counting_scene(manager)
            ask_demo_rule(value=False)
            assert start_playback_from_recording(
                manager=manager, path=recording_path, then=live_scene, options=DEMO_FLAG_OPTIONS
            )
            step(manager)
            assert demo_rule_state().value
            playback_scene = active_counting_scene(manager)
            mocker.patch.object(playback_scene, 'dt_tick', side_effect=RuntimeError('boom'))
            step(manager)
            assert manager.playback_session is None
            assert outcome_reason(manager) == 'error'
            assert demo_rule_state().reason_text == f'turned off by --no-{DEMO_RULE}'
        assert 'boom' in caplog.text

    @pytest.mark.expected_log(
        'ERROR', 'game.scenes', 'The demo playback could not start; the live game goes on'
    )
    @pytest.mark.expected_log(
        'ERROR',
        'game.scenes',
        'To report this, run the game again with --log-level info and include t',
    )
    @pytest.mark.draws_frames
    def test_a_scope_that_fails_to_enter_gives_the_live_values_back(
        self, tmp_path, mocker: MockerFixture, rule_values_read
    ):
        recording_path = record_rule_reading_scene(tmp_path=tmp_path, rule_is_on=True)
        with running_scene(CountingScene) as manager:
            live_scene = active_counting_scene(manager)
            ask_demo_rule(value=False)
            assert start_playback_from_recording(
                manager=manager, path=recording_path, then=live_scene, options=DEMO_FLAG_OPTIONS
            )
            mocker.patch.object(RuleReadingScene, 'setup', side_effect=RuntimeError('no setup'))
            step(manager)
            assert manager.playback_session is None
            assert demo_rule_state().reason_text == f'turned off by --no-{DEMO_RULE}'

    @pytest.mark.parametrize(
        ('held', 'refusal'),
        [
            pytest.param(
                {GONE_RULE.replace('-', '_'): True},
                'recorded with the gameplay flag gone-rule on, but that flag was removed',
                id='a removed flag on',
            ),
            pytest.param(
                {DEMO_RULE_OPTION: 'yes'},
                f"--{DEMO_RULE}: the recording holds 'yes', not True or False",
                id='a value that is no bool',
            ),
        ],
    )
    @pytest.mark.expected_log(
        'WARNING', 'game.replay.playback', 'No demo: the recording cannot be replayed'
    )
    @pytest.mark.draws_frames
    def test_a_demo_that_cannot_be_served_starts_nothing(
        self, tmp_path, held, refusal, rule_values_read, caplog
    ):
        """A title screen's demo never ends the game: it is skipped with one WARNING."""
        recording_path = recording_holding_options(
            path=record_rule_reading_scene(tmp_path=tmp_path, rule_is_on=False), values=held
        )
        with running_scene(CountingScene) as manager:
            live_scene = active_counting_scene(manager)
            answers_before = current_flag_answers()
            assert not start_playback_from_recording(
                manager=manager, path=recording_path, then=live_scene, options=DEMO_FLAG_OPTIONS
            )
            step(manager)
            assert manager.playback_session is None
            assert manager.active_scene is live_scene
            assert current_flag_answers() is answers_before
        assert refusal in caplog.text

    @pytest.mark.draws_frames
    def test_an_instant_replay_keeps_the_runs_own_values(self, tmp_path, rule_values_read):
        """Its journal is the same run: nothing is served, the run's answers stand."""
        recording_path = record_rule_reading_scene(tmp_path=tmp_path, rule_is_on=True)
        header, frames = recorded_trace(path=recording_path)
        with running_scene(CountingScene) as manager:
            live_scene = active_counting_scene(manager)
            ask_demo_rule(value=True)
            answers_before = current_flag_answers()
            assert start_playback(
                manager=manager,
                header=header,
                frames=frames,
                then=live_scene,
                options=PlaybackOptions(kind=INSTANT_PLAYBACK, flag_catalog=DEMO_FLAG_CATALOG),
            )
            step(manager)
            assert manager.playback_session is not None
            assert current_flag_answers() is answers_before
            assert demo_rule_state().reason is FlagReason.STATIC
