"""The engine's doors (glitchygames/sources.py).

Live by default, swappable before the first frame, and the only way the frame loop reads events
and frame time.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Self

import pygame
import pytest

from glitchygames.input.stand_in_devices import StandInDeviceRegistry, StandInDeviceSources
from glitchygames.live_sources import LiveSources
from glitchygames.replay.tools.golden_traces import (
    FRAME_SECONDS,
    GoldenTraceEngine,
    GoldenTraceSceneManager,
    command_line,
)
from glitchygames.scenes import Scene
from glitchygames.sources import (
    NoScopedSourcesError,
    NoSourcesLifecycle,
    SourcesAlreadyInstalledError,
    SourcesAlreadyRunningError,
    active_sources,
    advance_frame_clock,
    frame_clock_seconds,
    has_scoped_sources,
    install_sources,
    mark_frames_started,
    pop_scoped_sources,
    push_scoped_sources,
    reset_sources,
)
from glitchygames.supervision import BREAKPOINT_KIND
from tests.input.stand_in_devices import STAND_IN_STICK

if TYPE_CHECKING:
    from pytest_mock import MockerFixture

    from glitchygames.audio.accounting import AudioFrameAccount
    from glitchygames.supervision import ControlEvent

SCRIPTED_KEY = pygame.K_x
# The master seed the live-doors tests give GameEngine.build_live_sources
LIVE_DOORS_SEED = 4242


class KeyCountingScene(Scene):
    """Counts the key-down events it receives."""

    def __init__(self: Self, options: dict[str, Any] | None = None, groups: Any = None) -> None:
        """Create the scene with no keys seen yet."""
        super().__init__(options=options, groups=groups)
        self.keys_seen: list[int] = []

    def on_key_down_event(self: Self, event: Any) -> None:
        self.keys_seen.append(event.key)


class CountingLifecycle(NoSourcesLifecycle):
    """A lifecycle that counts how often the sources were installed and uninstalled."""

    def __init__(self: Self) -> None:
        """Create the lifecycle with nothing installed or uninstalled yet."""
        self.installed_calls = 0
        self.uninstalled_calls = 0

    def installed(self: Self) -> None:
        self.installed_calls += 1

    def uninstalled(self: Self) -> None:
        self.uninstalled_calls += 1


class NamedLifecycle(CountingLifecycle):
    """A counting lifecycle that notes its sources' name in a shared list when uninstalled."""

    def __init__(self: Self, *, name: str, told: list[str]) -> None:
        """Create the lifecycle, naming its sources in ``told`` when uninstalled."""
        super().__init__()
        self.name = name
        self.told = told

    def uninstalled(self: Self) -> None:
        super().uninstalled()
        self.told.append(self.name)


class ScriptedSources(LiveSources):
    """Live sources whose pump returns one scripted key press on the first pump only."""

    def __init__(self: Self) -> None:
        """Create the sources with nothing pumped, ended, installed or uninstalled yet."""
        super().__init__(random_seed=1)
        self.pump_count = 0
        self.ended_frames: list[int] = []
        self.lifecycle: CountingLifecycle = CountingLifecycle()

    def pump_events(self: Self) -> list[pygame.event.Event]:
        self.pump_count += 1
        pygame.event.get()  # the real queue is drained and ignored
        if self.pump_count == 1:
            return [
                pygame.event.Event(
                    pygame.KEYDOWN, {'key': SCRIPTED_KEY, 'mod': 0, 'unicode': 'x', 'scancode': 27}
                )
            ]
        return []

    def end_frame(  # ruff: ignore[too-many-arguments] - the EngineSources door's signature
        self: Self,
        *,
        frame_number: int,
        dt: float,
        scene: Scene | None,
        control_events: list[ControlEvent],
        processing_seconds: float | None = None,
        audio_frame: AudioFrameAccount | None = None,
    ) -> None:
        self.ended_frames.append(frame_number)


class NamedSources(ScriptedSources):
    """Scripted sources that note their name in a shared list when they are uninstalled."""

    def __init__(self: Self, *, name: str, told: list[str]) -> None:
        """Create the sources, naming themselves in ``told`` when uninstalled."""
        super().__init__()
        self.lifecycle = NamedLifecycle(name=name, told=told)


class FrameCountingSupervisor:
    """A supervisor that records the frame number of each call."""

    def __init__(self: Self) -> None:
        """Create the supervisor with no calls recorded yet."""
        self.frame_numbers: list[int] = []

    def on_frame(self: Self, *, frame_number: int, scene: Scene | None) -> None:
        """Record the frame number."""
        del scene  # Supervisor signature; only the frame number is recorded
        self.frame_numbers.append(frame_number)


def start_engine(*, scene_class: type[Scene]) -> GoldenTraceSceneManager:
    """Start a golden-trace engine running ``scene_class`` and return its scene manager.

    Returns:
        The installed golden-trace scene manager.

    """
    manager = GoldenTraceSceneManager.install()
    with command_line(['--windowed', '--resolution', '320x240', '--log-level', 'warning']):
        engine = GoldenTraceEngine(game=scene_class)
    engine.install_game(scene_class=scene_class)
    return manager


class TestRegistry:
    """The registry: live by default, install, reset, and the first-frame lock."""

    def test_live_sources_are_the_default(self):
        assert isinstance(active_sources(), LiveSources)

    def test_live_sources_draw_no_overlay(self):
        """Live play has no overlay: draw_overlay leaves the surface's pixels as they were."""
        sources = LiveSources(random_seed=1)
        surface = pygame.Surface((8, 4))
        surface.fill((10, 20, 30))
        pixels_before = pygame.image.tobytes(surface, 'RGB')

        sources.draw_under_overlays(surface=surface)
        sources.draw_overlay(surface=surface)

        assert not sources.draws_overlay
        assert pygame.image.tobytes(surface, 'RGB') == pixels_before

    def test_installed_sources_become_active_and_are_told(self):
        sources = ScriptedSources()
        install_sources(sources=sources)
        assert active_sources() is sources
        assert sources.lifecycle.installed_calls == 1

    def test_reset_tells_the_installed_sources(self):
        sources = ScriptedSources()
        install_sources(sources=sources)
        reset_sources()
        assert sources.lifecycle.uninstalled_calls == 1
        assert active_sources() is not sources

    def test_install_after_the_first_frame_is_refused(self):
        mark_frames_started()
        with pytest.raises(SourcesAlreadyRunningError):
            install_sources(sources=ScriptedSources())

    def test_installing_over_earlier_sources_tells_the_earlier_ones(self):
        earlier_sources = ScriptedSources()
        later_sources = ScriptedSources()
        install_sources(sources=earlier_sources)
        install_sources(sources=later_sources)
        assert earlier_sources.lifecycle.uninstalled_calls == 1
        assert later_sources.lifecycle.installed_calls == 1
        assert later_sources.lifecycle.uninstalled_calls == 0
        assert active_sources() is later_sources

    def test_installing_the_same_sources_twice_is_refused(self):
        sources = ScriptedSources()
        install_sources(sources=sources)
        with pytest.raises(SourcesAlreadyInstalledError):
            install_sources(sources=sources)
        # Refused before telling them anything: still installed once, never uninstalled
        assert sources.lifecycle.installed_calls == 1
        assert sources.lifecycle.uninstalled_calls == 0
        assert active_sources() is sources

    def test_reset_tells_the_scoped_sources(self):
        installed_sources = ScriptedSources()
        scoped_sources = ScriptedSources()
        install_sources(sources=installed_sources)
        push_scoped_sources(sources=scoped_sources)
        assert active_sources() is scoped_sources
        reset_sources()
        assert scoped_sources.lifecycle.uninstalled_calls == 1
        assert installed_sources.lifecycle.uninstalled_calls == 1
        assert active_sources() is not scoped_sources

    def test_reset_with_no_callback_uninstalls_each_door_at_once_scoped_first(self):
        told: list[str] = []
        installed_sources = NamedSources(name='installed', told=told)
        scoped_sources = NamedSources(name='scoped', told=told)
        install_sources(sources=installed_sources)
        push_scoped_sources(sources=scoped_sources)

        reset_sources(leave_uninstalling_to=None)

        assert told == ['scoped', 'installed']

    def test_reset_hands_every_door_to_the_callback_scoped_first_and_tells_none(self):
        installed_sources = ScriptedSources()
        first_scoped = ScriptedSources()
        second_scoped = ScriptedSources()
        install_sources(sources=installed_sources)
        push_scoped_sources(sources=first_scoped)
        push_scoped_sources(sources=second_scoped)
        handed: list[object] = []

        reset_sources(leave_uninstalling_to=handed.append)

        assert handed == [first_scoped, second_scoped, installed_sources]
        assert [
            installed_sources.lifecycle.uninstalled_calls,
            first_scoped.lifecycle.uninstalled_calls,
            second_scoped.lifecycle.uninstalled_calls,
        ] == [0, 0, 0]
        # The registry is still reset: the doors are no longer the run's
        assert not has_scoped_sources()
        assert active_sources() not in {installed_sources, first_scoped, second_scoped}

    def test_reset_with_a_callback_and_no_doors_hands_nothing(self):
        handed: list[object] = []

        reset_sources(leave_uninstalling_to=handed.append)

        assert handed == []

    def test_scoped_sources_are_active_until_popped_and_are_told(self):
        """Pushing is allowed after the first frame; popping returns to the installed doors."""
        installed_sources = ScriptedSources()
        scoped_sources = ScriptedSources()
        install_sources(sources=installed_sources)
        mark_frames_started()
        push_scoped_sources(sources=scoped_sources)
        assert active_sources() is scoped_sources
        assert has_scoped_sources()
        assert scoped_sources.lifecycle.installed_calls == 1
        assert pop_scoped_sources() is scoped_sources
        assert scoped_sources.lifecycle.uninstalled_calls == 1
        assert active_sources() is installed_sources
        assert not has_scoped_sources()
        # The installed doors were never told anything by the scope
        assert installed_sources.lifecycle.installed_calls == 1
        assert installed_sources.lifecycle.uninstalled_calls == 0

    def test_pushing_sources_already_in_use_is_refused(self):
        """Installed or already scoped sources would be told installed twice."""
        installed_sources = ScriptedSources()
        scoped_sources = ScriptedSources()
        install_sources(sources=installed_sources)
        push_scoped_sources(sources=scoped_sources)
        with pytest.raises(SourcesAlreadyInstalledError):
            push_scoped_sources(sources=installed_sources)
        with pytest.raises(SourcesAlreadyInstalledError):
            push_scoped_sources(sources=scoped_sources)
        assert installed_sources.lifecycle.installed_calls == 1
        assert scoped_sources.lifecycle.installed_calls == 1
        assert active_sources() is scoped_sources

    def test_popping_with_nothing_pushed_is_refused(self):
        with pytest.raises(NoScopedSourcesError):
            pop_scoped_sources()


class TestFrameLoopUsesTheDoors:
    """The frame loop reads events and frame time and ends frames through the doors."""

    @pytest.mark.draws_frames
    def test_events_come_from_the_installed_pump(self):
        manager = start_engine(scene_class=KeyCountingScene)
        try:
            sources = ScriptedSources()
            install_sources(sources=sources)
            manager.dt = FRAME_SECONDS
            manager.run_frame()
            scene = manager.active_scene
            assert isinstance(scene, KeyCountingScene)
            assert scene.keys_seen == [SCRIPTED_KEY]
            assert sources.pump_count == 1
        finally:
            GoldenTraceSceneManager.uninstall()

    @pytest.mark.draws_frames
    def test_every_frame_ends_through_the_sources_with_its_number(self):
        manager = start_engine(scene_class=KeyCountingScene)
        try:
            sources = ScriptedSources()
            install_sources(sources=sources)
            for _ in range(3):
                manager.dt = FRAME_SECONDS
                manager.run_frame()
            assert sources.ended_frames == [0, 1, 2]
            assert manager.frame_number == 3
        finally:
            GoldenTraceSceneManager.uninstall()

    def test_frame_seconds_sets_dt(self, mocker):
        # GoldenTraceEngine.__init__ resets the doors, so install after constructing it
        manager = start_engine(scene_class=KeyCountingScene)
        try:
            sources = LiveSources(random_seed=1)
            mocker.patch.object(sources, 'frame_seconds', return_value=0.25)
            install_sources(sources=sources)
            closing = manager._finish_frame(
                frame_start_seconds=0.0,
                timer=None,
                period_ns=0,
                paced_seconds=None,
                processing_seconds=0.0,
            )
            assert manager.dt == 0.25
            assert closing > 0.0
            # The door got the measured start-to-start time (start was 0.0), once
            frame_seconds = sources.frame_seconds
            assert isinstance(frame_seconds, mocker.Mock)
            frame_seconds.assert_called_once_with(measured=pytest.approx(closing - 0.0))
        finally:
            GoldenTraceSceneManager.uninstall()

    @pytest.mark.draws_frames
    def test_a_second_engine_starts_numbering_frames_and_the_clock_at_zero(self):
        manager = start_engine(scene_class=KeyCountingScene)
        try:
            for _ in range(3):
                manager.dt = FRAME_SECONDS
                manager.run_frame()
            advance_frame_clock(seconds=3 * FRAME_SECONDS)
            assert manager.frame_number == 3
            assert frame_clock_seconds() == 3 * FRAME_SECONDS

            # The same SceneManager singleton serves the next engine in this process
            with command_line(['--windowed', '--resolution', '320x240', '--log-level', 'warning']):
                GoldenTraceEngine(game=KeyCountingScene)

            assert manager.frame_number == 0
            assert frame_clock_seconds() == 0.0
        finally:
            GoldenTraceSceneManager.uninstall()

    @pytest.mark.draws_frames
    def test_a_second_engine_starts_with_no_supervision(self, mocker: MockerFixture):
        manager = start_engine(scene_class=KeyCountingScene)
        try:
            supervisor = FrameCountingSupervisor()
            handled: list[ControlEvent] = []
            manager.add_supervisor(supervisor=supervisor)
            manager.add_control_event_handler(kind=BREAKPOINT_KIND, handler=handled.append)
            manager.dt = FRAME_SECONDS
            manager.run_frame()
            # Recorded after run 1's last frame ended: pending, never handed to an end_frame
            manager.record_control_event(kind=BREAKPOINT_KIND, data={'label': 'run 1'})
            assert supervisor.frame_numbers == [0]
            assert len(handled) == 1

            # The same SceneManager singleton serves the next engine in this process
            with command_line(['--windowed', '--resolution', '320x240', '--log-level', 'warning']):
                engine = GoldenTraceEngine(game=KeyCountingScene)
            engine.install_game(scene_class=KeyCountingScene)
            end_frame = mocker.spy(active_sources(), 'end_frame')
            manager.dt = FRAME_SECONDS
            manager.run_frame()
            manager.record_control_event(kind=BREAKPOINT_KIND, data={'label': 'run 2'})

            assert end_frame.call_args.kwargs['frame_number'] == 0
            assert end_frame.call_args.kwargs['control_events'] == []
            assert supervisor.frame_numbers == [0]
            assert len(handled) == 1
        finally:
            GoldenTraceSceneManager.uninstall()


class TestTheEnginesLiveDoors:
    """``GameEngine.build_live_sources``: the live doors a live run reads through."""

    def test_the_live_doors_carry_the_seed_and_the_scene_start_capture(self):
        """The engine builds plain live doors with the seed and capture it is given."""
        GoldenTraceSceneManager.install()
        try:
            with command_line(['--windowed', '--resolution', '320x240', '--log-level', 'warning']):
                engine = GoldenTraceEngine(game=KeyCountingScene)

            capturing = engine.build_live_sources(
                random_seed=LIVE_DOORS_SEED, captures_scene_starts=True
            )
            not_capturing = engine.build_live_sources(
                random_seed=LIVE_DOORS_SEED + 1, captures_scene_starts=False
            )
        finally:
            GoldenTraceSceneManager.uninstall()

        assert type(capturing) is LiveSources
        assert capturing.random_seed == LIVE_DOORS_SEED
        assert capturing.captures_scene_starts
        assert not_capturing.random_seed == LIVE_DOORS_SEED + 1
        assert not not_capturing.captures_scene_starts

    def test_a_harness_engine_with_stand_in_devices_reads_them_through_its_doors(self):
        """``GoldenTraceEngine(stand_in_devices=...)``: its live doors serve the stand-ins."""
        GoldenTraceSceneManager.install()
        try:
            with command_line(['--windowed', '--resolution', '320x240', '--log-level', 'warning']):
                engine = GoldenTraceEngine(game=KeyCountingScene, stand_in_devices=[STAND_IN_STICK])

            live_doors = engine.build_live_sources(
                random_seed=LIVE_DOORS_SEED, captures_scene_starts=False
            )
            run_devices = active_sources().devices()
        finally:
            GoldenTraceSceneManager.uninstall()

        assert isinstance(live_doors, StandInDeviceSources)
        assert live_doors.random_seed == LIVE_DOORS_SEED
        assert live_doors.devices().joystick_count() == 1
        # The run's own doors (the host's, around the stand-ins' live doors) serve the stand-ins
        assert isinstance(run_devices, StandInDeviceRegistry)
        assert run_devices.joystick_count() == 1
