"""Small scenes and a recorder for the playback scope's tests (a helper module, not tests)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, ClassVar, Self, override

import pygame
import pytest

from glitchygames import clock
from glitchygames.input.stand_in_devices import StandInDeviceSources, stand_in_registry
from glitchygames.input.state import current_input
from glitchygames.live_sources import LiveSources
from glitchygames.randomness import random_stream
from glitchygames.recording import post_event
from glitchygames.replay.playback import start_playback_from_recording
from glitchygames.replay.tools.golden_traces import GoldenTraceEngine, discard_environment_events
from glitchygames.scenes import SceneManager
from glitchygames.state import open_saves
from glitchygames.tracing import FRAMES_FIELD, read_trace_result, write_trace
from glitchygames.transitions import FadeTransition
from tests.live_frame_time import pinned_live_door
from tests.world.test_frame_integration import (
    TEST_FADE_SECONDS,
    CameraFreeScene,
    ScreenSprite,
    running_scene,
    step,
)

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from pytest_mock import MockerFixture

    from glitchygames.events.base import HashableEvent, MidiEvent
    from glitchygames.input.devices import MidiPortInfo
    from glitchygames.input.stand_in_devices import StandInDeviceRegistry
    from glitchygames.scenes import Scene

COUNTING_STREAM_NAME = 'test.counting'
COUNTING_SAVE_NAMESPACE = 'counting'
COUNTING_SAVE_SLOT = 'slot'
# SavingCountingScene writes its slot on this tick
SAVING_TICK = 3
# QuittingCountingScene posts its QUIT on this tick
QUITTING_TICK = 3
# The switching scenes leave on this tick
SWITCHING_TICK = 3
MARKER_TRAVEL = 100


class CountingScene(CameraFreeScene):
    """Counts its ticks and setups, and moves a marker by an engine stream draw every tick."""

    NAME = 'Counting'

    def __init__(
        self: Self,
        options: dict[str, Any] | None = None,
        groups: pygame.sprite.LayeredDirty[Any] | None = None,
    ) -> None:
        """Start uncounted, with a screen-space marker the draws move.

        Args:
            options: The game's options.
            groups: The sprite group.

        """
        super().__init__(options=options, groups=groups)
        self.frames_ticked = 0
        self.setup_calls = 0
        self.marker = ScreenSprite()
        self.all_sprites.add(self.marker)

    @override
    def setup(self: Self) -> None:
        """Count the setup."""
        super().setup()
        self.setup_calls += 1

    @override
    def dt_tick(self: Self, dt: float) -> None:
        """Count the tick and move the marker by a draw (so a replay compares the stream)."""
        super().dt_tick(dt)
        self.frames_ticked += 1
        self.marker.rect.x = int(random_stream(COUNTING_STREAM_NAME).random() * MARKER_TRAVEL)

    # The scope tests hold a live MIDI message or app notification during a demo and check what
    # the engine pumps after it; the scene it then reaches has no use for it

    @override
    def on_midi_in_event(self: Self, event: MidiEvent) -> None:
        """Ignore it: the test reads the pump."""

    @override
    def on_app_terminating_event(self: Self, event: HashableEvent) -> None:
        """Ignore it: the test reads the pump."""

    @override
    def on_app_low_memory_event(self: Self, event: HashableEvent) -> None:
        """Ignore it: the test reads the pump."""

    @override
    def on_app_will_enter_background_event(self: Self, event: HashableEvent) -> None:
        """Ignore it: the test reads the pump."""

    @override
    def on_app_did_enter_background_event(self: Self, event: HashableEvent) -> None:
        """Ignore it: the test reads the pump."""

    @override
    def on_app_will_enter_foreground_event(self: Self, event: HashableEvent) -> None:
        """Ignore it: the test reads the pump."""

    @override
    def on_app_did_enter_foreground_event(self: Self, event: HashableEvent) -> None:
        """Ignore it: the test reads the pump."""


class SavingCountingScene(CountingScene):
    """Writes its save slot on its third tick, through the saves door."""

    @override
    def dt_tick(self: Self, dt: float) -> None:
        """Write the slot on the third tick."""
        super().dt_tick(dt)
        if self.frames_ticked == SAVING_TICK:
            open_saves(app_name=COUNTING_SAVE_NAMESPACE).save(COUNTING_SAVE_SLOT, {'value': 2})


class PostingCountingScene(CountingScene):
    """Posts an internal event every tick, as engine code would (Scene.on_user_event takes it)."""

    @override
    def dt_tick(self: Self, dt: float) -> None:
        """Post this tick's event."""
        super().dt_tick(dt)
        post_event(pygame.event.Event(pygame.USEREVENT, {'tick': self.frames_ticked}))


class QuittingCountingScene(CountingScene):
    """Asks the game to quit on its third tick, as quit_game() does (an internal QUIT)."""

    @override
    def dt_tick(self: Self, dt: float) -> None:
        """Post a QUIT on the third tick."""
        super().dt_tick(dt)
        if self.frames_ticked == QUITTING_TICK:
            post_event(pygame.event.Event(pygame.QUIT, {}))


class InputReadingScene(CountingScene):
    """Keeps the polled mouse position each tick saw (dt_tick reads the frame's snapshot)."""

    def __init__(
        self: Self,
        options: dict[str, Any] | None = None,
        groups: pygame.sprite.LayeredDirty[Any] | None = None,
    ) -> None:
        """Start with no positions seen.

        Args:
            options: The game's options.
            groups: The sprite group.

        """
        super().__init__(options=options, groups=groups)
        self.mouse_positions: list[tuple[int, int]] = []

    @override
    def dt_tick(self: Self, dt: float) -> None:
        """Keep the mouse position this tick saw."""
        super().dt_tick(dt)
        self.mouse_positions.append(current_input().mouse_position)


class SwitchingCountingScene(CountingScene):
    """Asks for a new CountingScene with next_scene on a tick (switched at the frame's end)."""

    SWITCH_TICK: ClassVar[int] = SWITCHING_TICK

    @override
    def dt_tick(self: Self, dt: float) -> None:
        """Request the next scene on SWITCH_TICK."""
        super().dt_tick(dt)
        if self.frames_ticked == self.SWITCH_TICK:
            self.next_scene = CountingScene(options=self.options)


class TransitioningCountingScene(CountingScene):
    """Fades to a new CountingScene on its third tick (it arrives by a transition)."""

    @override
    def dt_tick(self: Self, dt: float) -> None:
        """Start the fade on the third tick."""
        super().dt_tick(dt)
        if self.frames_ticked == SWITCHING_TICK:
            self.transition_to(
                CountingScene(options=self.options), FadeTransition(duration=TEST_FADE_SECONDS)
            )


class PausingAsItLeavesCountingScene(CountingScene):
    """Asks for a new CountingScene and for a pause in one tick, and is never resumed."""

    @override
    def dt_tick(self: Self, dt: float) -> None:
        """Ask for both on SWITCHING_TICK."""
        super().dt_tick(dt)
        if self.frames_ticked == SWITCHING_TICK:
            self.next_scene = CountingScene(options=self.options)
            self.pause()


class KeyReleaseCountingScene(CountingScene):
    """Moves its marker down a pixel per key release (so a lost or extra release diverges)."""

    @override
    def on_key_up_event(self: Self, event: Any) -> None:
        """Move the marker down for each release."""
        super().on_key_up_event(event)
        self.marker.rect.y += 1


class DemoLoopScene(KeyReleaseCountingScene):
    """A title screen that starts a demo each time it is set up, while demos are left."""

    def __init__(
        self: Self,
        options: dict[str, Any] | None = None,
        groups: pygame.sprite.LayeredDirty[Any] | None = None,
    ) -> None:
        """Start with no demo to play.

        Args:
            options: The game's options.
            groups: The sprite group.

        """
        super().__init__(options=options, groups=groups)
        self.demo_path: Path | None = None
        self.demos_left = 0

    @override
    def setup(self: Self) -> None:
        """Start the next demo, returning here, while demos are left."""
        super().setup()
        if self.demo_path is not None and self.demos_left > 0:
            self.demos_left -= 1
            start_playback_from_recording(manager=SceneManager(), path=self.demo_path, then=self)


def step_finishing(
    manager: Any,
    *events: pygame.event.Event,
    frames: int = 1,
    live_frame_seconds: float | None = None,
) -> None:
    """Run frames as SceneManager.start() does, _finish_frame included, without pacing.

    The frame clock advances and FPS events are posted from each frame's time, which comes
    from the doors: a playback scope's frames take the recording's dt, and live frames the
    live door's answer. The test harness serves every live frame the fixed FRAME_SECONDS
    (tests/live_frame_time.py), or its measurement in a test marked
    ``measured_frame_time(reason=...)``, so a slow frame on a busy machine draws what a quick
    one does (bugs/2026-12-13-live-test-frames-run-on-measured-frame-time.md).
    ``live_frame_seconds`` pins these frames to another fixed time (a long frame, on purpose):
    the live door is pinned to it while they run and put back after.

    Args:
        manager: The running scene manager.
        *events: Events posted before the first frame.
        frames: How many frames to run.
        live_frame_seconds: The live frames' frame time in seconds, or None for what the live
            door serves.

    """
    with pytest.MonkeyPatch.context() as live_frame_time:
        if live_frame_seconds is not None:
            live_frame_time.setattr(
                LiveSources, 'frame_seconds', pinned_live_door(seconds=live_frame_seconds)
            )
        for frame_index in range(frames):
            discard_environment_events()
            if frame_index == 0:
                for event in events:
                    pygame.event.post(event)
            frame_start_seconds = clock.raw_counter_seconds()
            manager.run_frame()
            manager._finish_frame(
                frame_start_seconds=frame_start_seconds,
                timer=None,
                period_ns=0,
                paced_seconds=0.0,
                processing_seconds=0.0,
            )


def record_counting_scene(
    *,
    tmp_path: Path,
    frames: int,
    scene_class: type[CountingScene] = CountingScene,
    extra_arguments: Sequence[str] = (),
) -> Path:
    """Record ``frames`` frames of a counting scene through the harness; return the file.

    The scene is built and switched to once recording has started, so it captures its start
    and frame 0 holds it, as a ``--record-trace`` run's first scene does.

    Args:
        tmp_path: Where the recording goes.
        frames: How many frames to record.
        scene_class: The counting scene to record.
        extra_arguments: More command-line arguments for the recorded run.

    Returns:
        The recording's path.

    """
    recording_path = tmp_path / f'{scene_class.__name__}.jsonl.gz'
    with running_scene(CameraFreeScene, extra_arguments=extra_arguments) as manager:
        engine = manager.game_engine
        assert engine is not None
        engine.start_trace_recording(path=recording_path)
        manager.switch_to_scene(scene_class(options=engine.OPTIONS))
        step(manager, frames=frames)
        engine.stop_trace_recording()
    return recording_path


# A header's midi_input or midi_output that is no list of names, as JSON could hold it
MALFORMED_PORT_NAMES: tuple[Any, ...] = (
    5,
    True,
    'Keys',
    {'unknown': 'Keys'},
    {'__list__': 5},
    {'__list__': ['Keys', 5]},
    [['Keys']],
)


def use_stand_in_midi_ports(
    *, mocker: MockerFixture, midi_ports: Sequence[MidiPortInfo]
) -> StandInDeviceRegistry:
    """Make a run's live doors stand-ins that list ``midi_ports`` (GoldenTraceEngine builds them).

    Args:
        mocker: The test's mocker.
        midi_ports: The ports PortMidi would list.

    Returns:
        The stand-in registry.

    """
    registry = stand_in_registry(descriptors=[], midi_ports=midi_ports)

    def build_live_sources(
        engine: GoldenTraceEngine, *, random_seed: int, captures_scene_starts: bool
    ) -> StandInDeviceSources:
        del engine
        return StandInDeviceSources(
            registry=registry, random_seed=random_seed, captures_scene_starts=captures_scene_starts
        )

    mocker.patch.object(GoldenTraceEngine, 'build_live_sources', build_live_sources)
    return registry


def active_counting_scene(manager: Any) -> CountingScene:
    """Return the active scene, checked to be a CountingScene.

    Args:
        manager: The running scene manager.

    Returns:
        The scene.

    """
    scene: Scene | None = manager.active_scene
    assert isinstance(scene, CountingScene)
    return scene


def tamper_sprite_in_frame(*, recording_path: Path, frame_number: int) -> None:
    """Move the counting scene's marker 1 px down from ``frame_number`` on, in the file.

    Args:
        recording_path: The recording to change (rewritten).
        frame_number: The first frame whose marker moves.

    """
    trace = read_trace_result(path=recording_path).trace
    for frame in trace[FRAMES_FIELD][frame_number:]:
        if frame['sprites']:
            frame['sprites'][0]['rect'][1] += 1
    write_trace(trace=trace, path=recording_path)
