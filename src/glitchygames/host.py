"""The game host: an outer game grafted on top of every live run (the inner game).

The host is transparent: the inner game (its scenes and the scene manager) never sees it, and
today it changes nothing but hiding the window events SDL queues when it recreates a window
(``without_window_recreation_bursts``). It is where an outer layer can later act on the game
without the game knowing (AI input, event and call injection;
plans/2026-10-23-game-host-and-browser-runner.md).
It has two parts:

- ``HostSources``: doors (glitchygames/sources.py) installed around a live run's doors,
  beneath the recorder. A live run reads through ``HostSources(inner=LiveSources)``, and with
  ``--record-trace`` through ``RecordingSources(inner=HostSources(inner=LiveSources))``. Every
  member forwards to ``inner`` unchanged, but for one thing hidden from each event batch: a
  window losing focus (or being hidden, or the mouse leaving it) and getting it back within
  the batch, which SDL queues when it recreates the window for a SCALED display's renderer
  (``without_window_recreation_bursts``). Being beneath the recorder, whatever the host adds,
  hides or rewrites is what a recording holds, so the recording replays exactly without the
  host. Replays keep their own doors: there the replay viewer (glitchygames/replay/viewer.py)
  is the outer game.
- ``GameHost``: owns those doors and drives the inner game's frames. ``run`` is the blocking
  frame loop (``SceneManager.start``, paced by the engine's timer); ``run_async`` gives control
  back between frames (a browser), running at most one inner frame per outer tick, paced by
  ``TickPacer`` at the game's target frame rate whatever the tick rate (a 60 FPS game runs every
  second tick of a 120 Hz display). Its ticks come from the caller, as timestamps, so the host
  never reads a clock itself.

As in the replay viewer (an inner replay under an outer viewer), the outer tick only decides
when inner frames run, never what they do.

Before the inner game is built, the host makes its declared fonts ready: ``prepare_fonts``
(blocking) or ``prepare_fonts_async`` (one awaited tick per loader frame, the browser) runs the
wrapper's font loader (glitchygames/loading/loader.py, whose docstring is the contract) on the
game's display, pumping the host's own doors each loader frame. The engine calls it after the CRT
power-on and before ``_build_game``, so the game's constructors already find the downloaded fonts
and a requested recording has not started: the loader is presentation, never recorded, and never
inside an inner frame. A game whose declared fonts are all on disk passes straight through. The
same screen then runs the game's other pre-game work, the declared sounds' compile, once the
power-on's sound has ended.
"""

from __future__ import annotations

import collections
import logging
import statistics
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Self

import pygame

from glitchygames.game_frames import game_frame_clock
from glitchygames.live_sources import LiveSources
from glitchygames.sources import active_sources

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Mapping, Sequence
    from datetime import datetime

    from glitchygames.audio.accounting import AudioFrameAccount
    from glitchygames.input.devices import DeviceRegistry
    from glitchygames.input.state import InputSnapshot
    from glitchygames.loading.loader import EventPump, FontStart, FontStartOutcome, LineLoadStep
    from glitchygames.replay.driver import FrameOverlay
    from glitchygames.scenes import Scene, SceneManager
    from glitchygames.sources import EngineSources, SourcesLifecycle
    from glitchygames.state.manager import SaveManager
    from glitchygames.supervision import ControlEvent

LOG = logging.getLogger('game.host')
LOG.addHandler(logging.NullHandler())

# How many recent outer ticks the measured tick interval (a display's refresh) is taken over
TICK_INTERVAL_SAMPLES = 240
# The measured tick rate is logged once, after this many ticks (startup hitches have passed)
TICKS_BEFORE_LOGGING_RATE = 120
# A frame period within this share of a whole number of measured ticks runs on exactly that many
# ticks (60.01 FPS on a 119.5-120.5 Hz display: every second tick). 2% holds a display that runs
# a little off its nominal rate and the default target's 0.02% margin over 60 FPS, and is far
# from the nearest uneven case (60 FPS on 144 Hz: 2.4 ticks)
WHOLE_TICK_TOLERANCE = 0.02

# A window event that takes something from the window, and the event that gives it back.
# ACTIVEEVENT, pygame's older form of the same changes, pairs by its state: gain 0 takes, 1 gives
REGAINED_EVENT_TYPE_BY_LOST_EVENT_TYPE: dict[int, int] = {
    pygame.WINDOWFOCUSLOST: pygame.WINDOWFOCUSGAINED,
    pygame.WINDOWHIDDEN: pygame.WINDOWSHOWN,
    pygame.WINDOWLEAVE: pygame.WINDOWENTER,
}
REGAINED_EVENT_TYPES = frozenset(REGAINED_EVENT_TYPE_BY_LOST_EVENT_TYPE.values())


def _window_change(event: pygame.event.Event) -> tuple[bool, tuple[object, ...]] | None:
    """Classify ``event`` as a window losing or regaining something.

    Returns:
        Whether it is a loss, and what pairs a loss with its regain (the regained event's type
        and the window, or ACTIVEEVENT's state); None for any other event.

    """
    if event.type == pygame.ACTIVEEVENT:
        return event.gain == 0, (pygame.ACTIVEEVENT, event.state)
    window = getattr(event, 'window', None)
    if event.type in REGAINED_EVENT_TYPE_BY_LOST_EVENT_TYPE:
        return True, (REGAINED_EVENT_TYPE_BY_LOST_EVENT_TYPE[event.type], window)
    if event.type in REGAINED_EVENT_TYPES:
        return False, (event.type, window)
    return None


def without_window_recreation_bursts(
    *, events: list[pygame.event.Event]
) -> list[pygame.event.Event]:
    """Drop each loss a window gets back later in the same batch, with the event giving it back.

    A SCALED display gets a renderer, and when that renderer needs an OpenGL window SDL
    recreates the window: SDL 2.32.10's ``GLES2_CreateRenderer`` calls ``SDL_RecreateWindow``,
    which hides the window, destroys it and creates it again. Every recreation queues the mouse
    leaving, focus lost and the window hidden, then all three given back. The browser recreates
    once (WebGL), the dummy driver twice (it tries two OpenGL renderers before software); macOS
    windows are not recreated. A game pausing on focus loss (Mr. Muncher) then starts paused.

    The batch ends in the state it would have reached anyway. A real loss and regain within one
    batch (one frame) is dropped too: no game could show the player it happened.

    Args:
        events: One batch, in queue order.

    Returns:
        The batch without those pairs, in queue order.

    """
    unanswered_losses: dict[tuple[object, ...], list[int]] = collections.defaultdict(list)
    dropped_indexes: set[int] = set()
    for index, event in enumerate(events):
        change = _window_change(event)
        if change is None:
            continue
        is_loss, pairing_key = change
        if is_loss:
            unanswered_losses[pairing_key].append(index)
        elif unanswered_losses[pairing_key]:
            dropped_indexes.update((unanswered_losses[pairing_key].pop(), index))
    if not dropped_indexes:
        return events
    LOG.debug('Dropped %d window events lost and regained in one batch', len(dropped_indexes))
    return [event for index, event in enumerate(events) if index not in dropped_indexes]


class HostSources:  # ruff: ignore[too-many-public-methods] - every EngineSources member
    """Doors that forward everything to ``inner`` (implements EngineSources).

    The host's layer of the doors: installed around a live run's doors, beneath the recorder.
    Every member forwards unchanged, but event batches lose what a window recreation queued
    (``without_window_recreation_bursts``), and an ``overlay`` is drawn over each presented
    frame (``--compare-trace OLD`` in live play: rule 9 of glitchygames/replay/tools/compare.py),
    numbered by the game-frame clock (glitchygames/game_frames.py).

    Attributes:
        inner: The doors read through (the run's live doors).
        random_seed: The run's master seed (``inner``'s).
        overlay: Drawn over each presented frame, numbered by the game frame it shows
            (``game_frame_clock().shown_game_frame``), or None.

    """

    def __init__(self: Self, *, inner: EngineSources, overlay: FrameOverlay | None = None) -> None:
        """Wrap ``inner``.

        Args:
            inner: The doors to read through.
            overlay: Drawn over each presented frame (never recorded), or None.

        """
        self.inner = inner
        self.random_seed = inner.random_seed
        self.overlay = overlay
        self._frames_ended = 0

    @property
    def frames_ended(self: Self) -> int:
        """How many frames these doors ended: the number a recording gives the frame running now.

        The doors are installed before the first frame, and every frame the loop runs ends
        here (a recording's doors, around these, end theirs into these; a playback scope ends
        its frames into the installed doors), so this counts as ``--record-trace`` does.
        """
        return self._frames_ended

    @property
    def opened_save_namespaces(self: Self) -> Mapping[str, SaveManager]:
        """Every save store ``inner`` opened so far, by namespace."""
        return self.inner.opened_save_namespaces

    @property
    def first_open_save_snapshots(self: Self) -> Mapping[str, dict[str, Any]]:
        """``inner``'s first-open save snapshots, when they are live doors (a recorded run).

        ``GameEngine.start_trace_recording`` reads them through the host
        (``LiveSources.first_open_save_snapshots``); other doors keep none.
        """
        if isinstance(self.inner, LiveSources):
            return self.inner.first_open_save_snapshots
        return MappingProxyType({})

    @property
    def captures_scene_starts(self: Self) -> bool:
        """Whether ``inner`` captures scene starts."""
        return self.inner.captures_scene_starts

    @property
    def stop_requested(self: Self) -> bool:
        """Whether ``inner`` wants the run to end."""
        return self.inner.stop_requested

    @property
    def lifecycle(self: Self) -> SourcesLifecycle:
        """``inner``'s: the host adds no state of its own to start, stop or apply again."""
        return self.inner.lifecycle

    def pump_events(self: Self) -> list[pygame.event.Event]:
        """Return ``inner``'s next batch, without the losses a window got back within it.

        Returns:
            The batch, in queue order.

        """
        return without_window_recreation_bursts(events=self.inner.pump_events())

    def frame_seconds(self: Self, *, measured: float) -> float:
        """Return ``inner``'s frame time for logic.

        Returns:
            Seconds.

        """
        return self.inner.frame_seconds(measured=measured)

    def performance_frame_seconds(self: Self, *, measured: float, frame_seconds: float) -> float:
        """Return ``inner``'s frame time for FPS events and the performance statistics.

        Returns:
            Seconds.

        """
        return self.inner.performance_frame_seconds(measured=measured, frame_seconds=frame_seconds)

    def paced_frame_seconds(self: Self) -> float | None:
        """Return how ``inner`` paces the frame starting now.

        Returns:
            Seconds, or None for the target FPS.

        """
        return self.inner.paced_frame_seconds()

    def hold_frame(self: Self) -> bool:
        """Return whether ``inner`` holds the frame.

        Returns:
            True to run no frame now.

        """
        return self.inner.hold_frame()

    @property
    def presents_frames(self: Self) -> bool:
        """Whether ``inner`` presents the frames as they run."""
        return self.inner.presents_frames

    @property
    def draws_overlay(self: Self) -> bool:
        """Whether these doors draw an ``overlay``, or ``inner`` an overlay of its own."""
        return self.overlay is not None or self.inner.draws_overlay

    def draw_under_overlays(self: Self, *, surface: pygame.Surface) -> None:
        """Draw the ``overlay`` over the game frame shown now, then let ``inner`` draw its own.

        Under the debug overlay, which stays readable over OLD's frame.
        """
        # Paired by game frames (glitchygames/game_frames.py): a pause screen's frame shows the
        # game frame before it, so OLD's stays; nothing before the first game frame
        shown_game_frame = game_frame_clock().shown_game_frame
        if self.overlay is not None and shown_game_frame is not None:
            self.overlay.draw(surface=surface, frame_index=shown_game_frame)
        # Asked even when ``inner`` draws none (live doors' draw_under_overlays draws nothing)
        self.inner.draw_under_overlays(surface=surface)

    def draw_overlay(self: Self, *, surface: pygame.Surface) -> None:
        """Let ``inner`` draw its overlay, over the debug overlay (the host draws none there)."""
        self.inner.draw_overlay(surface=surface)

    def input_snapshot(self: Self) -> InputSnapshot:
        """Return ``inner``'s polled input, unchanged.

        Returns:
            The snapshot.

        """
        return self.inner.input_snapshot()

    def devices(self: Self) -> DeviceRegistry:
        """Return ``inner``'s device registry.

        Returns:
            The registry.

        """
        return self.inner.devices()

    def saves(self: Self, *, namespace: str) -> SaveManager:
        """Return ``inner``'s save store for ``namespace``.

        Args:
            namespace: The game's app name.

        Returns:
            The store.

        """
        return self.inner.saves(namespace=namespace)

    def wall_clock_time(self: Self) -> datetime:
        """Return ``inner``'s wall-clock time.

        Returns:
            Timezone-aware time.

        """
        return self.inner.wall_clock_time()

    def control_events_for_frame(self: Self, *, frame_number: int) -> list[ControlEvent]:
        """Return the control events ``inner`` schedules for ``frame_number``.

        Returns:
            The control events.

        """
        return self.inner.control_events_for_frame(frame_number=frame_number)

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
        """Let ``inner`` end the frame, and count it (``frames_ended``)."""
        self.inner.end_frame(
            frame_number=frame_number,
            dt=dt,
            scene=scene,
            control_events=control_events,
            processing_seconds=processing_seconds,
            audio_frame=audio_frame,
        )
        self._frames_ended += 1


def whole_ticks_per_frame(*, period_seconds: float, tick_seconds: float) -> int | None:
    """Return how many ticks a frame takes, when the period is a whole number of ticks.

    Args:
        period_seconds: The inner game's frame period (above 0).
        tick_seconds: The measured tick interval (0 before any is measured).

    Returns:
        The whole number of ticks (1 or more) when the period is within
        ``WHOLE_TICK_TOLERANCE`` of it, else None (also before a tick interval is measured).

    """
    if tick_seconds <= 0.0:
        return None
    ticks = period_seconds / tick_seconds
    whole_ticks = round(ticks)
    if whole_ticks < 1 or abs(ticks - whole_ticks) > WHOLE_TICK_TOLERANCE * whole_ticks:
        return None
    return whole_ticks


class TickPacer:
    """Decides, at each outer tick, whether the inner game runs a frame (``GameHost.run_async``).

    A period within ``WHOLE_TICK_TOLERANCE`` of a whole number of measured ticks (60 FPS on a
    120 Hz display: two) runs a frame on exactly every that many ticks, counting a late tick as
    the ticks its interval spans (a missed animation frame), and starts counting again from each
    frame: never a frame early to make up time. The frames then come at the display's rate over
    that number, a little off the target (59.9 FPS for 60.01 at 119.75 Hz); ``dt`` is measured,
    so game time stays right. An accumulator would keep the target's long-run rate instead, but
    its leftover drifts by the difference every frame until it sits at the threshold, and then
    each tick's jitter decides the frame: frames after one tick and then three, a judder
    (bugs/2026-11-20-browser-frames-juddered-at-120-hz.md).

    Any other period (60 FPS on 144 Hz: 2.4 ticks) uses the accumulator: each tick adds the
    time since the previous tick, and a frame runs when it holds at least the frame period less
    half a tick, then pays one period, so frames wait two or three ticks and average the target.
    A frame owed more than one period after paying (a stall: a background tab, a hitch)
    re-anchors instead of running a burst of frames, as the engine's own pacing does. A period
    of 0 or less runs a frame every tick. The first tick always runs one.

    It also keeps the median of the recent tick intervals: the rate the outer ticks really
    come at (a browser's animation frames follow the display's refresh, or Safari's 60 Hz cap).
    """

    def __init__(self: Self) -> None:
        """Start with no tick seen."""
        self._previous_tick_seconds: float | None = None
        self._accumulated_seconds = 0.0
        # Ticks since the last frame, on a whole-tick cadence (a late tick counts as the ticks it
        # spans)
        self._ticks_since_frame = 0
        self._tick_intervals: collections.deque[float] = collections.deque(
            maxlen=TICK_INTERVAL_SAMPLES
        )

    def should_run_frame(self: Self, *, tick_seconds: float, period_seconds: float) -> bool:
        """Account for one outer tick and return whether an inner frame runs on it.

        Args:
            tick_seconds: The tick's timestamp (any monotonic clock, in seconds).
            period_seconds: The inner game's frame period (0 or less: every tick).

        Returns:
            True when an inner frame runs on this tick.

        """
        if self._previous_tick_seconds is None:
            self._previous_tick_seconds = tick_seconds
            return True
        interval_seconds = tick_seconds - self._previous_tick_seconds
        self._previous_tick_seconds = tick_seconds
        self._tick_intervals.append(interval_seconds)
        if period_seconds <= 0.0:
            return True
        tick_seconds_measured = self.measured_tick_seconds()
        whole_ticks = whole_ticks_per_frame(
            period_seconds=period_seconds, tick_seconds=tick_seconds_measured
        )
        # Both counts run on every tick, so a switch between the cadences (the measured tick
        # settling in the first ticks) never loses the ticks already waited
        self._accumulated_seconds += interval_seconds
        if tick_seconds_measured > 0.0:
            # A late tick counts as the ticks it spans, so a missed one delays only its frame
            self._ticks_since_frame += max(1, round(interval_seconds / tick_seconds_measured))
        if whole_ticks is not None:
            if self._ticks_since_frame < whole_ticks:
                return False
            self._ticks_since_frame = 0
            # Nothing carried over: the next frame is whole ticks from this one
            self._accumulated_seconds = 0.0
            return True
        if self._accumulated_seconds < period_seconds - tick_seconds_measured / 2:
            return False
        self._accumulated_seconds -= period_seconds
        if self._accumulated_seconds >= period_seconds:
            # More than a whole frame behind after this one: start over rather than burst
            self._accumulated_seconds = 0.0
        self._ticks_since_frame = 0
        return True

    def measured_tick_seconds(self: Self) -> float:
        """Return the median recent tick interval (0.0 before two ticks).

        Returns:
            Seconds.

        """
        if not self._tick_intervals:
            return 0.0
        return statistics.median(self._tick_intervals)

    @property
    def tick_count(self: Self) -> int:
        """How many tick intervals have been measured (ticks seen, less the first)."""
        return len(self._tick_intervals)


class GameHost:
    """The outer game on top of a live run: its doors (``HostSources``) and its frame drivers."""

    def __init__(self: Self, *, sources: HostSources) -> None:
        """Host a run that reads through ``sources``.

        Args:
            sources: The host's doors, installed as (or beneath) the run's doors.

        """
        self.sources = sources
        self.pacer = TickPacer()

    def prepare_fonts(
        self: Self,
        *,
        start: FontStart,
        screen: pygame.Surface,
        pump_events: EventPump | None = None,
        steps: Sequence[LineLoadStep] = (),
    ) -> FontStartOutcome:
        """Make the inner game's declared fonts, then its other pre-game work, ready, blocking.

        The wrapper's font loader (glitchygames/loading/loader.py ``prepare_fonts``) draws on
        ``screen`` and pumps these doors each loader frame; a plan with nothing missing returns
        at once, drawing nothing.

        Args:
            start: The engine's plan of the declared fonts, ``--missing-fonts`` and who can answer.
            screen: The game's display surface.
            pump_events: These doors' pump as the engine hands it (following device events:
                ``GameEngine.follow_device_events``); None pumps the doors as they are.
            steps: The other pre-game work (the declared sounds' compile), run in order after
                the fonts on the same screen (glitchygames/loading/loader.py, rule 8).

        Returns:
            Whether the game starts, the run ends (the window was closed), or the engine refuses
            to start it (a missing font under ``--missing-fonts error``).

        """
        # Imported here: a replay, which has no host, never loads the loader
        from glitchygames.loading.loader import prepare_fonts
        from glitchygames.loading.loading_screen import LoadingScreen

        return prepare_fonts(
            start=start,
            screens=LoadingScreen(screen=screen),
            pump_events=self.sources.pump_events if pump_events is None else pump_events,
            steps=steps,
        )

    async def prepare_fonts_async(
        self: Self,
        *,
        start: FontStart,
        screen: pygame.Surface,
        wait_for_tick: Callable[[], Awaitable[float]],
        pump_events: EventPump | None = None,
        steps: Sequence[LineLoadStep] = (),
    ) -> FontStartOutcome:
        """Make the inner game's declared fonts, then its other work, ready one tick per frame.

        As ``prepare_fonts``, for a host that must not block (a browser): the download session
        runs on the running loop and each tick steps it (glitchygames/loading/loader.py, rule 4).

        Args:
            start: The engine's plan of the declared fonts, ``--missing-fonts`` and who can answer.
            screen: The game's display surface.
            wait_for_tick: Waits for the next outer tick and returns its timestamp (seconds).
            pump_events: As ``prepare_fonts``'s.
            steps: As ``prepare_fonts``'s.

        Returns:
            As ``prepare_fonts``.

        """
        from glitchygames.loading.loader import prepare_fonts_async
        from glitchygames.loading.loading_screen import LoadingScreen

        return await prepare_fonts_async(
            start=start,
            screens=LoadingScreen(screen=screen),
            pump_events=self.sources.pump_events if pump_events is None else pump_events,
            wait_for_tick=wait_for_tick,
            steps=steps,
        )

    def run(self: Self, *, scene_manager: SceneManager) -> None:
        """Run the inner game's frames in the blocking loop, paced by the engine's timer.

        Args:
            scene_manager: The inner game's scene manager.

        """
        scene_manager.start()

    async def run_async(
        self: Self,
        *,
        scene_manager: SceneManager,
        wait_for_tick: Callable[[], Awaitable[float]],
    ) -> None:
        """Run the inner game's frames, giving control back to the caller between ticks.

        Each outer tick is one awaited ``wait_for_tick()`` (in a browser: the next animation
        frame), which returns the tick's timestamp in seconds. ``TickPacer`` decides whether
        the tick runs an inner frame, at the doors' pacing (``paced_frame_seconds``) or the
        scene manager's ``target_fps``. Frames run unpaced (``run_frame_step(paced=False)``):
        the wait for the tick is their pacing.

        Args:
            scene_manager: The inner game's scene manager.
            wait_for_tick: Waits for the next outer tick and returns its timestamp (seconds).

        """
        frame_start_seconds = scene_manager.begin_frames()
        logged_rate = False
        while scene_manager.should_run_frames():
            tick_seconds = await wait_for_tick()
            if not self.pacer.should_run_frame(
                tick_seconds=tick_seconds,
                period_seconds=_frame_period_seconds(scene_manager=scene_manager),
            ):
                continue
            frame_start_seconds = scene_manager.run_frame_step(
                frame_start_seconds=frame_start_seconds, paced=False
            )
            if not logged_rate and self.pacer.tick_count >= TICKS_BEFORE_LOGGING_RATE:
                logged_rate = True
                tick_seconds_measured = self.pacer.measured_tick_seconds()
                LOG.info(
                    'Outer ticks at %.1f Hz (measured); inner frames target %s FPS',
                    1.0 / tick_seconds_measured if tick_seconds_measured > 0 else 0.0,
                    scene_manager.target_fps,
                )
        scene_manager.end_frames()


def _frame_period_seconds(*, scene_manager: SceneManager) -> float:
    """Return the inner game's frame period: the doors' pacing, else the target FPS's.

    Returns:
        Seconds (0.0: every tick, for an uncapped target or unpaced doors).

    """
    paced_seconds = active_sources().paced_frame_seconds()
    if paced_seconds is not None:
        return paced_seconds
    if scene_manager.target_fps <= 0:
        return 0.0
    return 1.0 / scene_manager.target_fps
