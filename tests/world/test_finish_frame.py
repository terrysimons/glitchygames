"""SceneManager._finish_frame(): one start-to-start frame time per frame (engine audit #15).

Every frame ends in ``_finish_frame``: it paces with the timer backend (or the pygame clock),
then reads the raw performance counter (glitchygames/clock.py ``raw_counter_seconds``) once.
That reading ends this frame and starts the next, and
``self.dt`` is set once, to the full start-to-start period. Logic in the next frame, the FPS
statistics and the debug overlay all see that one value.

The loop runs on a fake clock: the perf counter, the timer backend's clock, the frame's work
and the pacing sleep all move the same fake time, in steps that are exact binary fractions
(1/64 s periods, 1/256 s of work, 1/512 s per clock reading, all whole nanoseconds), so sums
can be compared exactly.
Nothing waits on the wall clock.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, ClassVar, Self, override

import pytest

from glitchygames.engine_context import EngineContext, default_context
from glitchygames.live_sources import LiveSources
from glitchygames.performance import AdaptiveClamping
from glitchygames.recording import RecordingSources
from glitchygames.scenes import Scene, SceneManager
from glitchygames.sources import (
    SourcesAlreadyRunningError,
    active_sources,
    frame_clock_seconds,
    install_sources,
)
from glitchygames.timing import PygameTimer, next_frame_deadline_ns

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

    from pytest_mock import MockerFixture

    from glitchygames.audio.accounting import AudioFrameAccount
    from glitchygames.supervision import ControlEvent

# The module checks the measured start-to-start frame time itself (on a fake clock), so its live
# frames take their measurement, not the harness's fixed FRAME_SECONDS (tests/live_frame_time.py)
pytestmark = pytest.mark.measured_frame_time(
    reason='checks the start-to-start frame time _finish_frame measures, on a fake clock'
)

NANOSECONDS_PER_SECOND = 1_000_000_000
CLOCK_START_SECONDS = 100.0
# Every perf_counter() reading takes a little fake time, as reading a real clock does
CLOCK_READING_SECONDS = 1 / 512
FRAME_WORK_SECONDS = 1 / 256
# 64 FPS: a period of exactly 15_625_000 ns (1/64 s), so every deadline is an exact binary fraction
EXACT_TARGET_FPS = 64.0
EXACT_PERIOD_NS = 15_625_000
HITCH_SECONDS = 2.0
FRAMES_TO_RUN = 10
# The doors' frame times for StoppingSources: exact binary fractions, unlike any measurement
SCRIPTED_FRAME_SECONDS = (1 / 8, 1 / 16, 1 / 32, 1 / 64)
FRAMES_BEFORE_STOP = 3
FPS_LOG_INTERVAL_MS = 1000


class FakeClock:
    """One fake time source for the perf counter and the timer backend's clock."""

    def __init__(self) -> None:
        """Start the clock at CLOCK_START_SECONDS."""
        self.seconds = CLOCK_START_SECONDS

    def perf_counter(self) -> float:
        """Return the current time; every reading advances the clock by CLOCK_READING_SECONDS.

        Returns:
            The fake time in seconds.

        """
        reading = self.seconds
        self.seconds += CLOCK_READING_SECONDS
        return reading

    def advance(self, *, seconds: float) -> None:
        """Let fake time pass (the frame's work).

        Args:
            seconds: How long to advance the clock.

        """
        self.seconds += seconds


class FakeTimer(PygameTimer):
    """A timer backend on the fake clock: sleeping moves the clock to the deadline.

    A PygameTimer so it can also stand in for the manager's fallback_pacing_timer; it overrides
    every method pacing calls, so nothing reads pygame's clock.
    """

    def __init__(self, *, clock: FakeClock) -> None:
        """Create the timer on a fake clock.

        Args:
            clock: The fake clock the timer reads and advances.

        """
        super().__init__()
        self.clock = clock
        self.start_frame_targets: list[float] = []
        self.compute_deadline_calls: list[tuple[int | None, int]] = []
        self.sleep_deadlines: list[int] = []

    def ns_now(self) -> int:
        """Return the fake time in nanoseconds (without advancing it).

        Returns:
            The fake time in nanoseconds.

        """
        return round(self.clock.seconds * NANOSECONDS_PER_SECOND)

    def start_frame(self, target_fps: float) -> int:
        """Return the frame period, rounded as the real timer backends do.

        Returns:
            The frame period in nanoseconds (0 when the target is not positive).

        """
        self.start_frame_targets.append(target_fps)
        if target_fps > 0:
            return round(NANOSECONDS_PER_SECOND / target_fps)
        return 0

    def compute_deadline(self, prev_deadline_ns: int | None, period_ns: int) -> int:
        """Compute the next deadline as the real timer backends do, recording the call.

        Returns:
            The deadline in nanoseconds.

        """
        self.compute_deadline_calls.append((prev_deadline_ns, period_ns))
        if prev_deadline_ns is None:
            return self.ns_now() + period_ns
        return prev_deadline_ns + period_ns

    def sleep_until_next(self, deadline_ns: int) -> int:
        """Sleep (advance the fake clock) until the deadline, unless it has passed.

        Returns:
            The fake time in nanoseconds after sleeping.

        """
        self.sleep_deadlines.append(deadline_ns)
        deadline_seconds = deadline_ns / NANOSECONDS_PER_SECOND
        self.clock.seconds = max(self.clock.seconds, deadline_seconds)
        return self.ns_now()


class ReanchoringFakeTimer(FakeTimer):
    """A FakeTimer whose deadlines follow the real backends' policy (next_frame_deadline_ns).

    After a hitch the real backends re-anchor instead of running the missed frames back to
    back (BUGS.md #58); FakeTimer's plain previous + period keeps the older policy.
    """

    @override
    def compute_deadline(self, prev_deadline_ns: int | None, period_ns: int) -> int:
        """Compute the next deadline with next_frame_deadline_ns, recording the call.

        Returns:
            The deadline in nanoseconds.

        """
        self.compute_deadline_calls.append((prev_deadline_ns, period_ns))
        return next_frame_deadline_ns(
            previous_deadline_ns=prev_deadline_ns, period_ns=period_ns, now_ns=self.ns_now()
        )


class StoppingSources(LiveSources):
    """Live doors that return scripted frame times and ask to stop after a number of frames."""

    def __init__(self: Self, *, frames_before_stop: int) -> None:
        """Create the doors.

        Args:
            frames_before_stop: How many frames end before stop_requested turns True.

        """
        super().__init__(random_seed=1)
        self.frames_before_stop = frames_before_stop
        self.measured_frame_seconds: list[float] = []
        self.ended_frames: list[int] = []

    @property
    @override
    def stop_requested(self: Self) -> bool:
        """True once frames_before_stop frames have ended."""
        return len(self.ended_frames) >= self.frames_before_stop

    @override
    def frame_seconds(self: Self, *, measured: float) -> float:
        """Record the measurement and return the next scripted frame time.

        Returns:
            The scripted frame time for this call.

        """
        self.measured_frame_seconds.append(measured)
        return SCRIPTED_FRAME_SECONDS[len(self.measured_frame_seconds) - 1]

    @override
    def end_frame(
        self: Self,
        *,
        frame_number: int,
        dt: float,
        scene: object,
        control_events: list[ControlEvent],
        processing_seconds: float | None = None,
        audio_frame: AudioFrameAccount | None = None,
    ) -> None:
        """Record the frame number."""
        self.ended_frames.append(frame_number)


class DtWriteRecordingSceneManager(SceneManager):
    """A SceneManager that records every write to ``dt`` in ``dt_writes``."""

    dt_writes: list[float]

    @override
    def __setattr__(self: Self, name: str, value: object) -> None:
        """Record writes to dt, then set the attribute as usual.

        Args:
            name: The attribute name.
            value: The new value.

        """
        if name == 'dt':
            self.__dict__.setdefault('dt_writes', []).append(value)
        super().__setattr__(name, value)


class FrameDriver:
    """Runs SceneManager.start() on the fake clock for a fixed number of frames."""

    def __init__(
        self,
        *,
        mocker: MockerFixture,
        target_fps: float,
        use_timer: bool = True,
        log_timer_jitter: bool = False,
        timer_class: type[FakeTimer] = FakeTimer,
    ) -> None:
        """Build the manager, the fake clock and timer, and the performance-manager spy.

        Args:
            mocker: The pytest-mock fixture.
            target_fps: The manager's target FPS.
            use_timer: Whether the engine has a timer backend.
            log_timer_jitter: The --log-timer-jitter option.
            timer_class: The fake timer backend (ReanchoringFakeTimer for the real policy).

        """
        self.clock = FakeClock()
        self.timer = timer_class(clock=self.clock)
        mocker.patch('glitchygames.clock.raw_counter_seconds', new=self.clock.perf_counter)
        # The current context's manager records each frame: its one method the loop calls
        self.track_fps_from_event = mocker.patch.object(
            AdaptiveClamping, 'track_fps_from_event', autospec=True
        )
        self.post_event = mocker.patch('glitchygames.scenes.scene.post_event')

        self.mocker = mocker
        self.manager = DtWriteRecordingSceneManager()
        # The options an engine would give (the game_engine setter sets them)
        self.manager.engine_options = {
            'fps_log_interval_ms': FPS_LOG_INTERVAL_MS,
            'log_timer_jitter': log_timer_jitter,
        }
        self.manager.target_fps = target_fps
        self.manager._game_engine = mocker.Mock(
            timer=self.timer if use_timer else None, controller_manager=None
        )
        # A plain scene: its identity camera follows nothing, so the camera steps move nothing
        self.manager.active_scene = Scene(options={})
        # Without an engine timer the manager paces with its own fallback timer: the same fake,
        # so every test reads one record of starts, deadlines and sleeps
        self.manager.fallback_pacing_timer = self.timer
        # terminate() switches to no scene, which resets dt after the loop; only the loop counts
        mocker.patch.object(self.manager, 'terminate')
        self.logic_dts: list[float] = []
        self.dt_writes_at_frame_start: list[int] = []
        self.frame_work_seconds: list[float] = []

    def run(
        self,
        *,
        frame_count: int,
        frame_body: Callable[[], None] | None = None,
        work_seconds: Callable[[int], float] | None = None,
    ) -> None:
        """Run frames until frame_count have run.

        Args:
            frame_count: How many frames to run.
            frame_body: Replaces _run_scene_frame (the default does nothing but the work).
            work_seconds: Fake seconds of work for each frame index (FRAME_WORK_SECONDS).

        """
        manager = self.manager

        def run_scene_frame() -> None:
            frame_index = len(self.logic_dts)
            self.logic_dts.append(manager.dt)
            self.dt_writes_at_frame_start.append(len(manager.dt_writes))
            seconds = FRAME_WORK_SECONDS if work_seconds is None else work_seconds(frame_index)
            self.clock.advance(seconds=seconds)
            if frame_body is not None:
                frame_body()
            if len(self.logic_dts) >= frame_count:
                manager.quit_requested = True

        self.mocker.patch.object(manager, '_run_scene_frame', side_effect=run_scene_frame)
        manager.dt_writes = []
        manager.start()

    def fps_samples(self) -> list[float]:
        """Return the FPS values recorded by the performance manager, in order.

        Returns:
            The recorded FPS values.

        """
        return [call.args[1] for call in self.track_fps_from_event.call_args_list]

    def processing_samples(self) -> list[float]:
        """Return the processing times recorded by the performance manager, in order.

        Returns:
            The recorded processing times in seconds.

        """
        return [call.args[2] for call in self.track_fps_from_event.call_args_list]


@pytest.fixture
def driver_factory(mocker: MockerFixture) -> Generator[Callable[..., FrameDriver]]:
    """Make FrameDrivers, resetting the recording manager's singleton around the test.

    Yields:
        A factory taking FrameDriver's keyword arguments (target_fps, use_timer).

    """
    DtWriteRecordingSceneManager._reset()

    def make_driver(**keyword_arguments: Any) -> FrameDriver:
        return FrameDriver(mocker=mocker, **keyword_arguments)

    yield make_driver
    DtWriteRecordingSceneManager._reset()


class SteppedSceneManager(SceneManager):
    """A SceneManager whose scene frame is fake work on the fake clock, then an optional body.

    StandInFrameStepper gives it the options an engine would give (its engine_options).
    """

    fake_clock: FakeClock
    work_seconds: float
    frame_body: Callable[[], None] | None

    @override
    def _run_scene_frame(self: Self) -> None:
        """Do the frame's fake work, then run its body."""
        self.fake_clock.advance(seconds=self.work_seconds)
        if self.frame_body is not None:
            self.frame_body()


@pytest.fixture(autouse=True)
def fresh_stepped_scene_manager() -> Generator[None]:
    """Give each test its own SteppedSceneManager in the default context, and drop it after.

    SceneManager._reset() in the harness clears SceneManager's entry only: a subclass keeps
    its own (as driver_factory resets DtWriteRecordingSceneManager).

    Yields:
        Nothing.

    """
    SteppedSceneManager._reset()
    yield
    SteppedSceneManager._reset()


class StandInFrameStepper:
    """Steps one stand-in game's frames in its own engine context, as an outer driver does.

    Each step is a real ``SceneManager.run_frame_step(paced=False)`` (``GameHost.run_async``'s
    path) on the fake clock, with the scene frame replaced by fake work and an optional body
    (SteppedSceneManager).
    """

    def __init__(
        self,
        *,
        clock: FakeClock,
        context: EngineContext,
        scene_name: str,
        work_seconds: float = 0.0,
        frame_body: Callable[[], None] | None = None,
    ) -> None:
        """Set up the context's scene manager and performance manager, and begin the frames.

        Args:
            clock: The fake clock (patched in as glitchygames.clock.raw_counter_seconds).
            context: The engine context the game runs in.
            scene_name: The scene the context's performance manager counts frames under.
            work_seconds: Fake seconds of work in each frame.
            frame_body: Runs in each frame, after the work (an outer game steps inner ones).

        """
        self.context = context
        self.scene_name = scene_name
        with context.active():
            # The context's own (fresh_stepped_scene_manager resets the default context's)
            self.manager = SteppedSceneManager()
            # The options an engine would give: the manager's own (the game_engine setter sets
            # them), as SceneManager.OPTIONS is a read-only view of them
            self.manager.engine_options = {
                'fps_log_interval_ms': FPS_LOG_INTERVAL_MS,
                'log_timer_jitter': False,
            }
            self.manager.fake_clock = clock
            self.manager.work_seconds = work_seconds
            self.manager.frame_body = frame_body
            self.manager.active_scene = Scene(options={})
            AdaptiveClamping().set_current_scene(scene_name)
            self.performance_manager: AdaptiveClamping = AdaptiveClamping()
            self.frame_start_seconds = self.manager.begin_frames()

    def step(self) -> None:
        """Run one unpaced frame step in the context, keeping its closing reading."""
        with self.context.active():
            self.frame_start_seconds = self.manager.run_frame_step(
                frame_start_seconds=self.frame_start_seconds, paced=False
            )


def _closing_samples(driver: FrameDriver) -> list[float]:
    """Return each frame's closing dt (every write after the one before the loop).

    Returns:
        The frame times set by _finish_frame, one per frame.

    """
    return driver.manager.dt_writes[1:]


class TestOneFrameTime:
    """One start-to-start frame time per frame, seen by logic, statistics and the overlay."""

    def test_recorded_frames_sum_exactly_to_elapsed_time(self, driver_factory):
        """Over 10 frames the recorded samples sum to the time from start() to the last close."""
        driver = driver_factory(target_fps=EXACT_TARGET_FPS)

        driver.run(frame_count=FRAMES_TO_RUN)

        samples = _closing_samples(driver)
        assert len(samples) == FRAMES_TO_RUN
        # start() read the clock first at CLOCK_START_SECONDS; the last frame's closing reading
        # was the last one taken (the clock has moved one reading past it since)
        last_closing_reading = driver.clock.seconds - CLOCK_READING_SECONDS
        assert sum(samples) == last_closing_reading - CLOCK_START_SECONDS
        # The FPS statistics recorded exactly these samples (1 / frame time)
        assert driver.fps_samples() == pytest.approx([1.0 / sample for sample in samples])
        # Paced at 64 FPS, every frame after the first lasts exactly one period
        assert samples[1:] == [EXACT_PERIOD_NS / NANOSECONDS_PER_SECOND] * (FRAMES_TO_RUN - 1)

    def test_logic_sees_the_previous_frames_recorded_sample(self, driver_factory):
        """Logic's dt in frame N is the sample frame N-1 closed with."""
        driver = driver_factory(target_fps=EXACT_TARGET_FPS)

        driver.run(frame_count=FRAMES_TO_RUN)

        samples = _closing_samples(driver)
        assert driver.logic_dts[1:] == samples[:-1]

    def test_first_frame_dt_is_the_short_time_before_the_loop(self, driver_factory):
        """The first frame's dt is the time between start()'s two readings, as today."""
        driver = driver_factory(target_fps=EXACT_TARGET_FPS)

        driver.run(frame_count=1)

        assert driver.logic_dts == [CLOCK_READING_SECONDS]

    def test_dt_is_written_exactly_once_per_frame(self, driver_factory):
        """One write before the loop (the first frame's dt), then one per frame."""
        driver = driver_factory(target_fps=EXACT_TARGET_FPS)

        driver.run(frame_count=FRAMES_TO_RUN)

        assert len(driver.manager.dt_writes) == FRAMES_TO_RUN + 1
        # Each frame body starts after exactly one more write than the frame before it
        assert driver.dt_writes_at_frame_start == list(range(1, FRAMES_TO_RUN + 1))

    def test_dt_is_written_once_in_a_frame_that_switches_scenes(self, driver_factory):
        """A scene switch seeds the new scene's dt without writing the manager's dt."""
        driver = driver_factory(target_fps=EXACT_TARGET_FPS)
        manager = driver.manager
        switch_frame_index = 3
        next_scene = Scene(options={})
        next_scene.dt = 0.5

        def switch_in_one_frame() -> None:
            if len(driver.logic_dts) == switch_frame_index + 1:
                manager.switch_to_scene(next_scene)

        driver.run(frame_count=FRAMES_TO_RUN, frame_body=switch_in_one_frame)

        assert manager.active_scene is next_scene
        assert len(manager.dt_writes) == FRAMES_TO_RUN + 1
        assert driver.dt_writes_at_frame_start == list(range(1, FRAMES_TO_RUN + 1))
        # The new scene starts from a zero dt, as before; its first frame gets the real one
        assert next_scene.dt == 0.0
        assert (
            driver.logic_dts[switch_frame_index + 1] == _closing_samples(driver)[switch_frame_index]
        )

    def test_jitter_is_logged_with_the_deadline_and_wake_time(self, driver_factory, mocker):
        """With --log-timer-jitter, each paced frame logs its wake time against its deadline."""
        driver = driver_factory(target_fps=EXACT_TARGET_FPS, log_timer_jitter=True)
        log_jitter_stats = mocker.patch.object(driver.manager, '_log_jitter_stats')

        driver.run(frame_count=3)

        # The fake timer wakes exactly at each deadline
        assert [call.args for call in log_jitter_stats.call_args_list] == [
            (driver.timer, deadline_ns, deadline_ns) for deadline_ns in driver.timer.sleep_deadlines
        ]
        assert len(driver.timer.sleep_deadlines) == 3

    def test_processing_time_excludes_the_pacing_sleep(self, driver_factory):
        """The processing time given to the statistics is the frame's work, not its sleep."""
        driver = driver_factory(target_fps=EXACT_TARGET_FPS)

        driver.run(frame_count=FRAMES_TO_RUN)

        # The work plus the time of the previous close's own reading; the sleep never counts.
        # The first frame started at start()'s first reading, one reading earlier.
        processing_samples = driver.processing_samples()
        assert processing_samples[0] == 2 * CLOCK_READING_SECONDS + FRAME_WORK_SECONDS
        assert processing_samples[1:] == [CLOCK_READING_SECONDS + FRAME_WORK_SECONDS] * (
            FRAMES_TO_RUN - 1
        )

    def test_fps_event_reports_the_frame_just_closed(self, driver_factory):
        """FPSEVENT fires on its frame-clock interval, reporting 1 / the closed frame."""
        driver = driver_factory(target_fps=EXACT_TARGET_FPS)
        # 1000 ms log interval: an event at least every 500 ms; 64 frames span one second
        frames_per_second = round(EXACT_TARGET_FPS)

        driver.run(frame_count=frames_per_second)

        posted_fps = [call.args[0].fps for call in driver.post_event.call_args_list]
        assert len(posted_fps) == 2
        assert posted_fps == pytest.approx([EXACT_TARGET_FPS, EXACT_TARGET_FPS])

    def test_fps_events_follow_the_frame_clock(self, driver_factory, mocker):
        """FPS events are timed from the frame clock (the sum of frame times), not the wall clock.

        With the frame clock frozen, none is posted even though a second of wall time passes.
        """
        driver = driver_factory(target_fps=EXACT_TARGET_FPS)
        mocker.patch('glitchygames.clock.frame_clock_seconds', return_value=0.0)

        driver.run(frame_count=round(EXACT_TARGET_FPS))

        assert driver.post_event.call_args_list == []

    def test_frame_clock_includes_the_frame_just_closed(self, driver_factory):
        """After the loop, the frame clock is the sum of every frame's closing dt."""
        driver = driver_factory(target_fps=EXACT_TARGET_FPS)

        driver.run(frame_count=FRAMES_TO_RUN)

        closing_samples = _closing_samples(driver)
        assert frame_clock_seconds() == pytest.approx(sum(closing_samples))


class TestStartLoopUsesTheDoors:
    """start() takes every frame time from the doors and stops when they ask."""

    def test_loop_runs_until_the_sources_ask_to_stop(self, driver_factory):
        """Frame times come from the doors, the loop stops on their request, installs are shut."""
        driver = driver_factory(target_fps=EXACT_TARGET_FPS)
        sources = StoppingSources(frames_before_stop=FRAMES_BEFORE_STOP)
        install_sources(sources=sources)

        # Far more frames than the doors allow: only stop_requested can end the loop
        driver.run(frame_count=FRAMES_TO_RUN)

        assert sources.ended_frames == list(range(FRAMES_BEFORE_STOP))
        assert len(driver.logic_dts) == FRAMES_BEFORE_STOP
        # The first dt went through the door too: start() measured the short time between its
        # two readings and logic received the door's answer, as every later frame did
        assert sources.measured_frame_seconds[0] == CLOCK_READING_SECONDS
        assert len(sources.measured_frame_seconds) == FRAMES_BEFORE_STOP + 1
        assert driver.logic_dts == list(SCRIPTED_FRAME_SECONDS[:FRAMES_BEFORE_STOP])
        # start() marked the frames as started, so the doors can no longer be swapped
        with pytest.raises(SourcesAlreadyRunningError):
            install_sources(sources=LiveSources(random_seed=1))


class TestPacing:
    """Pacing uses the timer backend's clock and period, as before."""

    def test_fractional_target_paces_with_the_untruncated_period(self, driver_factory):
        """Target 60.01 FPS computes deadlines with round(1e9 / 60.01) ns."""
        driver = driver_factory(target_fps=60.01)

        driver.run(frame_count=3)

        expected_period_ns = round(NANOSECONDS_PER_SECOND / 60.01)
        assert driver.timer.start_frame_targets == [60.01, 60.01, 60.01]
        assert [period for _, period in driver.timer.compute_deadline_calls] == [
            expected_period_ns
        ] * 3
        # Each deadline follows on from the previous one (the timer's own clock)
        previous_deadlines = [previous for previous, _ in driver.timer.compute_deadline_calls]
        assert previous_deadlines[0] is None
        assert previous_deadlines[1:] == driver.timer.sleep_deadlines[:-1]

    def test_uncapped_target_never_sleeps(self, driver_factory):
        """Target 0 FPS has no deadline to wait for: no sleep, and no other clock read for it."""
        driver = driver_factory(target_fps=0.0)

        driver.run(frame_count=FRAMES_TO_RUN)

        assert driver.timer.sleep_deadlines == []
        assert driver.timer.compute_deadline_calls == []
        # Uncapped frames are still measured start to start: the start reading, the work and
        # the processing reading (the first frame also spans start()'s second reading)
        samples = _closing_samples(driver)
        assert samples[0] == 3 * CLOCK_READING_SECONDS + FRAME_WORK_SECONDS
        assert samples[1:] == [2 * CLOCK_READING_SECONDS + FRAME_WORK_SECONDS] * (FRAMES_TO_RUN - 1)

    def test_no_timer_backend_paces_with_the_fallback_timer(self, driver_factory):
        """Without an engine timer, the manager's fallback timer paces at the target FPS."""
        driver = driver_factory(target_fps=60.01, use_timer=False)

        driver.run(frame_count=3)

        assert driver.timer.start_frame_targets == [60.01, 60.01, 60.01]
        assert len(driver.timer.sleep_deadlines) == 3
        assert len(_closing_samples(driver)) == 3

    def test_sources_pacing_override_replaces_the_target(self, driver_factory, mocker):
        """A door that paces a frame to 0.0 seconds (a headless replay) never sleeps."""
        driver = driver_factory(target_fps=EXACT_TARGET_FPS)
        mocker.patch.object(active_sources(), 'paced_frame_seconds', return_value=0.0)

        driver.run(frame_count=FRAMES_TO_RUN)

        assert driver.timer.sleep_deadlines == []
        assert driver.timer.compute_deadline_calls == []

    def test_unpaced_frames_without_a_timer_never_sleep(self, driver_factory, mocker):
        """Without an engine timer, an unpaced frame never waits on the fallback timer either."""
        driver = driver_factory(target_fps=EXACT_TARGET_FPS, use_timer=False)
        mocker.patch.object(active_sources(), 'paced_frame_seconds', return_value=0.0)

        driver.run(frame_count=FRAMES_TO_RUN)

        assert driver.timer.sleep_deadlines == []
        assert driver.timer.compute_deadline_calls == []

    def test_a_positive_paced_period_replaces_the_target(self, driver_factory, mocker):
        """Without an engine timer, a paced period of 0.05 s is the fallback timer's period."""
        driver = driver_factory(target_fps=EXACT_TARGET_FPS, use_timer=False)
        mocker.patch.object(active_sources(), 'paced_frame_seconds', return_value=0.05)

        driver.run(frame_count=FRAMES_TO_RUN)

        assert [period for _, period in driver.timer.compute_deadline_calls] == [
            50_000_000
        ] * FRAMES_TO_RUN

    def test_a_positive_paced_period_sets_the_timer_deadlines(self, driver_factory, mocker):
        """With a timer backend, a paced period of 1/32 s is the deadline period (not 1/64 s)."""
        driver = driver_factory(target_fps=EXACT_TARGET_FPS)
        mocker.patch.object(active_sources(), 'paced_frame_seconds', return_value=1 / 32)

        driver.run(frame_count=3)

        assert [period for _, period in driver.timer.compute_deadline_calls] == [
            2 * EXACT_PERIOD_NS
        ] * 3
        assert len(driver.timer.sleep_deadlines) == 3

    def test_hitch_records_one_long_frame(self, driver_factory):
        """A 2 s hitch is one 2 s sample; the next deadline comes from compute_deadline."""
        driver = driver_factory(target_fps=EXACT_TARGET_FPS)
        hitch_frame_index = 4

        def work_seconds(frame_index: int) -> float:
            return HITCH_SECONDS if frame_index == hitch_frame_index else FRAME_WORK_SECONDS

        driver.run(frame_count=FRAMES_TO_RUN, work_seconds=work_seconds)

        samples = _closing_samples(driver)
        # The hitch frame: the start reading, 2 s of work, the processing reading, no sleep (its
        # deadline has passed), then the close
        assert samples[hitch_frame_index] == 2 * CLOCK_READING_SECONDS + HITCH_SECONDS
        assert [sample for sample in samples if sample > 1.0] == [samples[hitch_frame_index]]
        # Logic in the next frame receives the whole hitch as one dt
        assert driver.logic_dts[hitch_frame_index + 1] == samples[hitch_frame_index]
        # The following frame's deadline is computed by the timer backend from the hitch
        # frame's deadline, exactly as before (pacing policy belongs to the timer backend)
        hitch_deadline = driver.timer.sleep_deadlines[hitch_frame_index]
        assert driver.timer.compute_deadline_calls[hitch_frame_index + 1] == (
            hitch_deadline,
            EXACT_PERIOD_NS,
        )


class TestPacingAfterAHitch:
    """Review focus 5 through SceneManager: after a hitch, frames are paced, with no burst."""

    def test_frames_after_a_hitch_are_paced_one_period_apart(self, driver_factory):
        """One long frame, then every frame takes exactly one period (no catch-up burst).

        With the deadline policy the real timer backends use (next_frame_deadline_ns), the
        hitch frame re-anchors pacing; the older previous + period policy would leave ~128
        deadlines of a 2 s hitch in the past and run those frames back to back, unpaced.
        """
        driver = driver_factory(target_fps=EXACT_TARGET_FPS, timer_class=ReanchoringFakeTimer)
        hitch_frame_index = 4

        def work_seconds(frame_index: int) -> float:
            return HITCH_SECONDS if frame_index == hitch_frame_index else FRAME_WORK_SECONDS

        driver.run(frame_count=FRAMES_TO_RUN, work_seconds=work_seconds)

        samples = _closing_samples(driver)
        period_seconds = EXACT_PERIOD_NS / NANOSECONDS_PER_SECOND
        assert [sample for sample in samples if sample > 1.0] == [samples[hitch_frame_index]]
        assert samples[hitch_frame_index] > HITCH_SECONDS
        assert samples[hitch_frame_index + 1 :] == [period_seconds] * (
            FRAMES_TO_RUN - hitch_frame_index - 1
        )
        # Logic in the frame after the hitch receives the whole hitch as one dt
        assert driver.logic_dts[hitch_frame_index + 1] == samples[hitch_frame_index]


class TestTransitionFrames:
    """The transition branch ends in _finish_frame too."""

    def test_transition_frames_are_paced_and_recorded_like_scene_frames(
        self, driver_factory, mocker
    ):
        """Transition frames are paced and measured start to start, like scene frames."""
        driver = driver_factory(target_fps=EXACT_TARGET_FPS)
        manager = driver.manager
        transition_dts: list[float] = []

        class FakeTransition:
            def update(self, dt: float) -> bool:
                transition_dts.append(dt)
                driver.clock.advance(seconds=FRAME_WORK_SECONDS)
                if len(transition_dts) >= FRAMES_TO_RUN:
                    manager.quit_requested = True
                return False

            def render(self, screen: object) -> None:
                """Draw nothing."""

        mocker.patch.object(manager, '_process_transition_events')
        mocker.patch.object(manager, '_update_frame_services')
        mocker.patch.object(manager, '_present_frame')
        manager._active_transition = FakeTransition()
        manager.dt_writes = []

        manager.start()

        samples = manager.dt_writes[1:]
        assert len(samples) == FRAMES_TO_RUN
        assert len(driver.timer.sleep_deadlines) == FRAMES_TO_RUN
        assert samples[1:] == [EXACT_PERIOD_NS / NANOSECONDS_PER_SECOND] * (FRAMES_TO_RUN - 1)
        assert transition_dts[1:] == samples[:-1]
        assert driver.fps_samples() == pytest.approx([1.0 / sample for sample in samples])


class TestFrameServicesSeeTheSameFrameTime:
    """The debug overlay and the trace recorder record the frame time logic received."""

    def test_debug_overlay_history_matches_the_performance_samples(self, driver_factory):
        """The overlay records, in frame N, the sample the statistics recorded for frame N-1."""
        driver = driver_factory(target_fps=EXACT_TARGET_FPS)
        manager = driver.manager

        driver.run(frame_count=FRAMES_TO_RUN, frame_body=manager._update_frame_services)

        samples = _closing_samples(driver)
        overlay_history = manager.debug_overlay.frame_times()
        # The first entry is the first frame's short dt; the rest are the closed frames
        assert overlay_history == [CLOCK_READING_SECONDS, *samples[:-1]]
        assert [1.0 / fps for fps in driver.fps_samples()[:-1]] == pytest.approx(
            overlay_history[1:]
        )

    def test_trace_recorder_gets_the_dt_logic_received_once_per_frame(self, driver_factory, mocker):
        """The --record-trace recorder writes one line per frame with logic's dt."""
        driver = driver_factory(target_fps=EXACT_TARGET_FPS)
        # An open recorder whose header holds no save namespaces yet
        recorder = mocker.Mock(header={}, is_closed=False)
        # The recorder is reached through the doors: RecordingSources.end_frame writes the frame
        install_sources(
            sources=RecordingSources(inner=LiveSources(random_seed=1), recorder=recorder)
        )

        driver.run(frame_count=FRAMES_TO_RUN)

        recorded_dts = [call.kwargs['dt'] for call in recorder.record_frame.call_args_list]
        assert recorded_dts == driver.logic_dts
        assert len(recorded_dts) == FRAMES_TO_RUN


SCENE_FRAME_CAP_SECONDS = 0.05


class CappedScene(Scene):
    """A scene with MAX_FRAME_SECONDS, a camera following a still target and recorded dts."""

    MAX_FRAME_SECONDS: ClassVar[float | None] = SCENE_FRAME_CAP_SECONDS

    def __init__(self: Self) -> None:
        """Make the scene, its camera following a still target (the default camera_target)."""
        super().__init__(options={})
        self.target = SimpleNamespace(world_x=500.0, world_y=300.0)
        self.camera.follow(target=self.target)
        self.logic_dts: list[float] = []
        self.game_time_advances: list[float] = []

    @override
    def advance_game_time(self: Self, *, seconds: float) -> None:
        """Record the game time the manager added, then add it."""
        self.game_time_advances.append(seconds)
        super().advance_game_time(seconds=seconds)

    @override
    def dt_tick(self: Self, dt: float) -> None:
        """Record the dt logic received."""
        self.logic_dts.append(dt)


class UncappedScene(CappedScene):
    """The same scene without a frame cap."""

    MAX_FRAME_SECONDS: ClassVar[float | None] = None


class TestSceneFrameCap:
    """Scene.MAX_FRAME_SECONDS caps the dt logic and the camera aim receive, nothing else."""

    def test_hitch_caps_logic_and_camera_but_records_one_long_frame(self, driver_factory, mocker):
        driver = driver_factory(target_fps=EXACT_TARGET_FPS)
        manager = driver.manager
        scene = CappedScene()
        manager.active_scene = scene
        aim_spy = mocker.spy(scene.camera, 'aim_at')
        for frame_step in ('update_screen', '_render_scene', '_present_frame'):
            mocker.patch.object(manager, frame_step)
        mocker.patch.object(manager, '_switch_to_requested_scene')
        hitch_frame_index = 4

        def work_seconds(frame_index: int) -> float:
            return HITCH_SECONDS if frame_index == hitch_frame_index else FRAME_WORK_SECONDS

        driver.run(
            frame_count=FRAMES_TO_RUN,
            frame_body=lambda: SceneManager._run_scene_frame(manager),
            work_seconds=work_seconds,
        )

        samples = _closing_samples(driver)
        hitch_sample = samples[hitch_frame_index]
        # The hitch is still one long recorded frame: FPS statistics and the overlay see 2 s
        assert hitch_sample == 2 * CLOCK_READING_SECONDS + HITCH_SECONDS
        assert driver.fps_samples()[hitch_frame_index] == pytest.approx(1.0 / hitch_sample)
        assert manager.debug_overlay.frame_times()[hitch_frame_index + 1] == hitch_sample
        assert driver.logic_dts[hitch_frame_index + 1] == hitch_sample  # the manager's raw dt
        # Logic and the camera aim in the next frame both receive the cap
        aim_dts = [call.kwargs['dt'] for call in aim_spy.call_args_list]
        assert scene.logic_dts[hitch_frame_index + 1] == SCENE_FRAME_CAP_SECONDS
        assert aim_dts[hitch_frame_index + 1] == SCENE_FRAME_CAP_SECONDS
        # Frames under the cap pass through unchanged
        assert scene.logic_dts[: hitch_frame_index + 1] == driver.logic_dts[: hitch_frame_index + 1]
        assert aim_dts == scene.logic_dts
        # Game time advances by the same capped dt logic receives
        assert scene.game_time_advances == scene.logic_dts

    def test_scene_without_a_cap_receives_the_raw_dt(self, driver_factory, mocker):
        driver = driver_factory(target_fps=EXACT_TARGET_FPS)
        manager = driver.manager
        scene = UncappedScene()
        manager.active_scene = scene
        for frame_step in ('update_screen', '_render_scene', '_present_frame'):
            mocker.patch.object(manager, frame_step)
        mocker.patch.object(manager, '_switch_to_requested_scene')

        driver.run(
            frame_count=FRAMES_TO_RUN,
            frame_body=lambda: SceneManager._run_scene_frame(manager),
            work_seconds=lambda frame_index: HITCH_SECONDS if frame_index == 2 else 0.0,
        )

        assert scene.logic_dts == driver.logic_dts

    def test_scene_default_has_no_cap(self):
        assert Scene.MAX_FRAME_SECONDS is None


# Fake work per frame: the two inner games' and the outer game's own
INNER_WORK_SECONDS = (1 / 256, 1 / 128)
OUTER_WORK_SECONDS = 1 / 1024
AGGREGATE_FRAME_COUNT = 4


def test_an_outer_games_report_covers_the_inner_games_it_steps(mocker):
    """Each game's report holds its own frames; the outer game's covers the whole tick (C14).

    The owner, 2026-10-28: the Arcade's wrapper is a game in its own context whose frame
    contains every inner game's ticks, so its report is the whole system's aggregate.
    """
    clock = FakeClock()
    # The one clock (glitchygames.clock): patched on the module, as FrameDriver does
    mocker.patch('glitchygames.clock.raw_counter_seconds', new=clock.perf_counter)
    mocker.patch('glitchygames.scenes.scene.post_event')
    recorded = mocker.spy(AdaptiveClamping, 'track_fps_from_event')
    inner_steppers = [
        StandInFrameStepper(
            clock=clock,
            context=EngineContext(name=f'inner {index}'),
            scene_name=f'Inner {index}',
            work_seconds=work_seconds,
        )
        for index, work_seconds in enumerate(INNER_WORK_SECONDS)
    ]

    def outer_frame() -> None:
        for stepper in inner_steppers:
            stepper.step()
        clock.advance(seconds=OUTER_WORK_SECONDS)

    outer_stepper = StandInFrameStepper(
        clock=clock,
        context=default_context(),
        scene_name='Outer',
        frame_body=outer_frame,
    )
    for _frame_index in range(AGGREGATE_FRAME_COUNT):
        outer_stepper.step()

    processing_by_manager: dict[int, list[float]] = {}
    for call in recorded.call_args_list:
        processing_by_manager.setdefault(id(call.args[0]), []).append(call.args[2])
    inner_samples = [
        processing_by_manager[id(stepper.performance_manager)] for stepper in inner_steppers
    ]
    outer_samples = processing_by_manager[id(outer_stepper.performance_manager)]
    for stepper in [*inner_steppers, outer_stepper]:
        assert set(stepper.performance_manager.get_per_scene_shutdown_stats()) == {
            stepper.scene_name
        }
    assert len(outer_samples) == AGGREGATE_FRAME_COUNT
    for frame_index in range(AGGREGATE_FRAME_COUNT):
        inner_total = sum(samples[frame_index] for samples in inner_samples)
        assert outer_samples[frame_index] >= inner_total + OUTER_WORK_SECONDS
        for samples, work_seconds in zip(inner_samples, INNER_WORK_SECONDS, strict=True):
            assert samples[frame_index] >= work_seconds


# An outer driver's wait between two unpaced steps (GameHost.run_async's tick)
UNPACED_WAIT_SECONDS = 1 / 8
UNPACED_STEP_COUNT = 3


def test_an_unpaced_steps_processing_leaves_out_the_wait_before_it(mocker):
    """The wait before an unpaced step is its pacing: in its dt, never its processing (#268).

    The step's processing time used to run from the previous step's closing reading, so it
    held the outer driver's whole wait (the browser's animation frame, the other games' steps).
    """
    clock = FakeClock()
    # The one clock (glitchygames.clock): patched on the module, as FrameDriver does
    mocker.patch('glitchygames.clock.raw_counter_seconds', new=clock.perf_counter)
    mocker.patch('glitchygames.scenes.scene.post_event')
    recorded = mocker.spy(AdaptiveClamping, 'track_fps_from_event')
    manager = SceneManager()
    manager.engine_options = {'fps_log_interval_ms': FPS_LOG_INTERVAL_MS, 'log_timer_jitter': False}
    manager.active_scene = Scene(options={})
    mocker.patch.object(
        manager,
        '_run_scene_frame',
        side_effect=lambda: clock.advance(seconds=FRAME_WORK_SECONDS),
    )

    frame_start_seconds = manager.begin_frames()
    frame_seconds: list[float] = []
    for _step_index in range(UNPACED_STEP_COUNT):
        clock.advance(seconds=UNPACED_WAIT_SECONDS)
        frame_start_seconds = manager.run_frame_step(
            frame_start_seconds=frame_start_seconds, paced=False
        )
        frame_seconds.append(manager.dt)

    processing_samples = [call.args[2] for call in recorded.call_args_list]
    assert len(processing_samples) == UNPACED_STEP_COUNT
    for processing_seconds in processing_samples:
        assert FRAME_WORK_SECONDS <= processing_seconds < UNPACED_WAIT_SECONDS
    for seconds in frame_seconds:
        assert seconds >= UNPACED_WAIT_SECONDS + FRAME_WORK_SECONDS
