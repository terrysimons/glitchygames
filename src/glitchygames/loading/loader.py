"""The wrapper's loader: a game's pre-game work, made ready before the game is built.

Made generic pre-work by the owner on 2026-12-29: this package is not about fonts, and nothing
in it names a font. The host (``GameHost.load_before_the_game``, glitchygames/host.py) runs it
before it builds the game, after the CRT power-on has fully ended (its sound included). Nothing
here runs inside a game frame. This module decides and drives; it draws nothing itself (the
generic screen is glitchygames/loading/loading_screen.py's ``LoadingScreen``).

Rules:

1. The work is a sequence of ``LoadStage`` coroutines, run in order by ``prepare`` (blocking) or
   ``prepare_async`` (one awaited tick per frame, the browser). A stage is any async function of
   the frames it may run (``LoadFrames``) that answers a ``LoadOutcome``: ``START`` goes on to the
   next stage (and, after the last, builds the game), ``QUIT`` is a window closed (the run ends
   normally, building nothing) and ``REFUSED`` is the engine refusing to start (a stage that
   logged and showed why). The first stage that does not answer ``START`` ends the work. A kind
   of pre-game work that needs prompts before its steps (the fonts: glitchygames/fonts/
   font_loader.py) is a stage that runs its own frames through ``LoadFrames.frames``; one that
   only steps work (a sprite cache) is a ``LoadStep`` under ``steps_stage``. Neither needs a
   change here.
2. One loader frame pumps the events, runs the work ``LOADER_STEP_SECONDS`` and draws; on the
   blocking path it then sleeps what is left of ``LOADER_FRAME_SECONDS`` through
   glitchygames/clock.py. On the browser's path every frame is one awaited tick instead (which is
   what enforces each download's deadline there). The two paths are one flow, driven by two
   frame drivers; the blocking driver never suspends, so its flow completes in one send
   (``completed_without_suspending``).
3. A ``LoadStep`` (a ``done`` flag, ``step(seconds)`` and ``close()``) is one kind of work a
   stage steps a slice at a time: the declared sounds' compile (``SoundLoadStep``) is one, a font
   download session another, the sprite cache will be a third. ``steps_stage`` runs each step
   that has work left, in order, on its own frames (``StepLoader``): pump the events, step it,
   draw its one progress line (``Loading sounds: 3 of 12``), which a step may hold back for a
   grace time (``SoundLoadStep.GRACE_SECONDS``: sounds read back from a warm disk cache are over
   in a few frames and must not flash a screen). The screen shows the line of the step that is
   running; a step with nothing to do shows nothing, and with no step having work there is no
   screen. Esc skips the step (what it did not finish the engine finishes before the first scene,
   ``StartupSounds.finish``) and the steps after it; closing the window quits. A step that fails
   has no failure of its own: a sound that does not compile raises as it does in the game's own
   first request.
4. It is presentation: it runs before the game is built and before a requested recording starts,
   never in a replay (a replay has no host), so nothing it draws or reads is recorded; a
   recording made after a loading screen equals one made with everything cached.
"""

from __future__ import annotations

import enum
from typing import TYPE_CHECKING, Any, Final, Protocol

import pygame

from glitchygames import clock

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Coroutine, Sequence

    from glitchygames.audio.startup import StartupSounds

# Rule 2: one loader frame, and the slice of it the work may use (a few milliseconds: the rest is
# the frame's own pacing, so the loop never spins)
LOADER_FRAME_SECONDS: Final[float] = 1.0 / 60.0
LOADER_STEP_SECONDS: Final[float] = 0.004

type EventPump = Callable[[], Sequence[pygame.event.Event]]
type FrameAnswer[T] = Callable[[Sequence[pygame.event.Event]], T | None]


class LoadOutcome(enum.StrEnum):
    """How the pre-game work ended (rule 1)."""

    # Build and run the game
    START = 'start'
    # The window was closed: end the run normally, building nothing
    QUIT = 'quit'
    # A stage logged and showed why the game cannot start: exit SERVICE_UNAVAILABLE
    REFUSED = 'refused'


class LineScreen(Protocol):
    """A screen that shows one progress line (glitchygames/loading/loading_screen.py)."""

    def draw_line(self, line: str) -> None:
        """Draw one step's progress line for this loader frame (rule 3)."""
        ...


class FrameLoader[Result](Protocol):
    """Work that runs its own loader frames, blocking or one per awaited tick (rule 2)."""

    def run(self) -> Result:
        """Run the frames, blocking."""
        ...

    async def run_async(self, *, wait_for_tick: Callable[[], Awaitable[float]]) -> Result:
        """Run the frames, one per awaited tick."""
        ...


class LoadFrames(Protocol):
    """How a stage runs its frames: blocking, or one per awaited tick (rule 2)."""

    @property
    def pump_events(self) -> EventPump:
        """The host's doors' event pump."""
        ...

    @property
    def counter(self) -> Callable[[], float] | None:
        """What the blocking frames' pacing reads seconds from; None is the raw counter."""
        ...

    @property
    def sleep(self) -> Callable[[float], None] | None:
        """What the blocking frames' rest waits with; None is the raw sleep."""
        ...

    async def frames[T](self, next_frame: FrameAnswer[T]) -> T:
        """Run frames until one answers."""
        ...

    async def run[Result](self, loader: FrameLoader[Result]) -> Result:
        """Run a loader to its end."""
        ...


type LoadStage = Callable[[LoadFrames], Awaitable[LoadOutcome]]


def ends_in_a_quit(events: Sequence[pygame.event.Event]) -> bool:
    """Say whether a frame's events close the window.

    Returns:
        True when one of them is a quit.
    """
    return any(event.type == pygame.QUIT for event in events)


def presses_esc(events: Sequence[pygame.event.Event]) -> bool:
    """Say whether a frame's events press Esc.

    Returns:
        True when one of them is Esc going down.
    """
    return any(event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE for event in events)


def _run_paced[T](
    *,
    next_frame: FrameAnswer[T],
    pump_events: EventPump,
    counter: Callable[[], float] | None,
    sleep: Callable[[float], None] | None,
) -> T:
    """Run frames, blocking, until one returns an answer (rule 2).

    Each frame pumps the events, runs, then sleeps what is left of ``LOADER_FRAME_SECONDS``.

    Returns:
        The answer.
    """
    while True:
        started = clock.raw_counter_seconds() if counter is None else counter()
        answer = next_frame(pump_events())
        if answer is not None:
            return answer
        ended = clock.raw_counter_seconds() if counter is None else counter()
        left = max(0.0, LOADER_FRAME_SECONDS - (ended - started))
        if sleep is None:
            clock.raw_sleep(left)
        else:
            sleep(left)


async def _run_awaited[T](
    *,
    next_frame: FrameAnswer[T],
    pump_events: EventPump,
    wait_for_tick: Callable[[], Awaitable[float]],
) -> T:
    """Run frames, one per awaited tick, until one returns an answer (rule 2).

    Returns:
        The answer.
    """
    while True:
        answer = next_frame(pump_events())
        if answer is not None:
            return answer
        await wait_for_tick()


def draw_line_when_shown(*, screens: LineScreen, step: LineLoadStep) -> None:
    """Draw a step's line, unless it has nothing to show yet (a load that is over at once)."""
    line = step.line
    if line is not None:
        screens.draw_line(line)


class StepEnd(enum.Enum):
    """How one step's frames ended (rules 2 and 3)."""

    COMPLETED = 'completed'
    SKIPPED = 'skipped'
    QUIT = 'quit'


class LoadStep(Protocol):
    """One kind of pre-game work the loader steps a slice at a time (rule 3)."""

    @property
    def done(self) -> bool:
        """Whether the step has nothing left to do."""
        ...

    def step(self, seconds: float, /) -> None:
        """Work for about ``seconds`` (and always make progress)."""
        ...

    def close(self) -> None:
        """Stop, leaving what is unfinished unfinished (Esc, a window close)."""
        ...


class LineLoadStep(LoadStep, Protocol):
    """A step whose progress is one line of text."""

    @property
    def line(self) -> str | None:
        """Where the step stands, for the screen; None while there is nothing to show yet."""
        ...


class SoundLoadStep:
    """The game's declared sounds' compile, a sound at a time (rule 3)."""

    LABEL: Final[str] = 'Loading sounds'
    # A warm disk cache still reads each sound in a few frames: that must not flash a screen
    GRACE_SECONDS: Final[float] = 0.25

    def __init__(
        self,
        *,
        sounds: StartupSounds,
        grace_seconds: float = GRACE_SECONDS,
        counter: Callable[[], float] | None = None,
    ) -> None:
        """Hold the compile.

        Args:
            sounds: The game's start-up sounds (glitchygames/audio/startup.py); what is left to
                compile when this is made is the step's total.
            grace_seconds: How long the step may run before it shows a line, so a load that is
                over at once (every sound read back from the disk cache) shows no screen.
            counter: Reads seconds; None is glitchygames/clock.py's raw counter, looked up when
                called.
        """
        self._sounds = sounds
        self._total = sounds.remaining
        self._grace_seconds = grace_seconds
        self._counter = counter
        self._started_at: float | None = None

    @property
    def done(self) -> bool:
        """Whether every declared sound is compiled."""
        return self._sounds.remaining == 0

    @property
    def line(self) -> str | None:
        """Say where the compile stands, for example ``'Loading sounds: 3 of 12'``.

        Returns:
            The line, or None until the step has run for its grace time.
        """
        if self._started_at is None or self._now() - self._started_at < self._grace_seconds:
            return None
        return f'{self.LABEL}: {self._total - self._sounds.remaining} of {self._total}'

    def step(self, seconds: float) -> None:
        """Compile sounds for about ``seconds``, and always at least one."""
        if self._started_at is None:
            self._started_at = self._now()
        self._sounds.compile_for(seconds)

    def close(self) -> None:
        """Leave the rest to ``StartupSounds.finish``, which the engine runs before the game."""

    def _now(self) -> float:
        return clock.raw_counter_seconds() if self._counter is None else self._counter()


class StepLoader:
    """The loader frames of one step (rules 2 and 3): the one frame loop for every kind."""

    def __init__(
        self,
        *,
        step: LoadStep,
        pump_events: EventPump,
        draw: Callable[[], None],
        counter: Callable[[], float] | None = None,
        sleep: Callable[[float], None] | None = None,
    ) -> None:
        """Hold a step and how each frame pumps, draws and paces.

        Args:
            step: The work.
            pump_events: The host's doors' event pump.
            draw: Draws and presents the step's progress.
            counter: Reads seconds for the blocking frames' pacing; None is the raw counter.
            sleep: Waits out the blocking frames' rest; None is the raw sleep.
        """
        self._step = step
        self._pump_events = pump_events
        self._draw = draw
        self._counter = counter
        self._sleep = sleep

    def run(self) -> StepEnd:
        """Run the frames, blocking.

        Returns:
            StepEnd: How it ended.
        """
        return _run_paced(
            next_frame=self._frame,
            pump_events=self._pump_events,
            counter=self._counter,
            sleep=self._sleep,
        )

    async def run_async(self, *, wait_for_tick: Callable[[], Awaitable[float]]) -> StepEnd:
        """Run the frames one per awaited tick (rule 2).

        Args:
            wait_for_tick: Waits for the next outer tick.

        Returns:
            StepEnd: How it ended.
        """
        return await _run_awaited(
            next_frame=self._frame, pump_events=self._pump_events, wait_for_tick=wait_for_tick
        )

    def _frame(self, events: Sequence[pygame.event.Event]) -> StepEnd | None:
        """Run one loader frame: the events, a slice of the work, the progress.

        Returns:
            StepEnd | None: How the step ended, or None while it goes on.
        """
        quit_requested = ends_in_a_quit(events)
        if quit_requested or presses_esc(events):
            self._step.close()
            return StepEnd.QUIT if quit_requested else StepEnd.SKIPPED
        self._step.step(LOADER_STEP_SECONDS)
        self._draw()
        return StepEnd.COMPLETED if self._step.done else None


class _BlockingFrames:
    """Frames paced by sleeping; nothing awaited here ever suspends."""

    def __init__(
        self,
        *,
        pump_events: EventPump,
        counter: Callable[[], float] | None,
        sleep: Callable[[float], None] | None,
    ) -> None:
        self._pump_events = pump_events
        self._counter = counter
        self._sleep = sleep

    @property
    def pump_events(self) -> EventPump:
        return self._pump_events

    @property
    def counter(self) -> Callable[[], float] | None:
        return self._counter

    @property
    def sleep(self) -> Callable[[float], None] | None:
        return self._sleep

    async def frames[T](self, next_frame: FrameAnswer[T]) -> T:
        return _run_paced(
            next_frame=next_frame,
            pump_events=self._pump_events,
            counter=self._counter,
            sleep=self._sleep,
        )

    async def run[Result](self, loader: FrameLoader[Result]) -> Result:
        return loader.run()


class _AwaitedFrames:
    """Frames one per awaited tick (the browser)."""

    def __init__(
        self, *, pump_events: EventPump, wait_for_tick: Callable[[], Awaitable[float]]
    ) -> None:
        self._pump_events = pump_events
        self._wait_for_tick = wait_for_tick

    @property
    def pump_events(self) -> EventPump:
        return self._pump_events

    @property
    def counter(self) -> Callable[[], float] | None:
        return None

    @property
    def sleep(self) -> Callable[[float], None] | None:
        return None

    async def frames[T](self, next_frame: FrameAnswer[T]) -> T:
        return await _run_awaited(
            next_frame=next_frame, pump_events=self._pump_events, wait_for_tick=self._wait_for_tick
        )

    async def run[Result](self, loader: FrameLoader[Result]) -> Result:
        return await loader.run_async(wait_for_tick=self._wait_for_tick)


def steps_stage(*, steps: Sequence[LineLoadStep], screens: LineScreen) -> LoadStage:
    """Make the stage that runs each step with work left, in order, drawing its line (rule 3).

    Args:
        steps: The work, in order.
        screens: Shows the line of the step that is running.

    Returns:
        The stage: START after the last step or an Esc, QUIT when the window closes.
    """

    async def run_steps(frames: LoadFrames) -> LoadOutcome:
        for step in steps:
            if step.done:
                continue
            end = await frames.run(
                StepLoader(
                    step=step,
                    pump_events=frames.pump_events,
                    draw=lambda step=step: draw_line_when_shown(screens=screens, step=step),
                    counter=frames.counter,
                    sleep=frames.sleep,
                )
            )
            if end is StepEnd.QUIT:
                return LoadOutcome.QUIT
            if end is StepEnd.SKIPPED:
                break
        return LoadOutcome.START

    return run_steps


async def _prepared(*, stages: Sequence[LoadStage], frames: LoadFrames) -> LoadOutcome:
    """The host's pre-game work, the one flow both paths run: each stage in order (rule 1).

    Returns:
        LoadOutcome: START after the last stage, else the first stage's other answer.
    """
    for stage in stages:
        outcome = await stage(frames)
        if outcome is not LoadOutcome.START:
            return outcome
    return LoadOutcome.START


def completed_without_suspending[T](coroutine: Coroutine[Any, Any, T]) -> T:
    """Run a coroutine that never suspends to its end, in one send (rule 2).

    Args:
        coroutine: The blocking path's flow: everything it awaits completes at once.

    Returns:
        Its result.

    Raises:
        RuntimeError: If it suspended after all (it is closed first).
    """
    try:
        coroutine.send(None)
    except StopIteration as finished:
        return finished.value
    coroutine.close()
    message = 'the blocking loader suspended on an await; it must never wait on a loop'
    raise RuntimeError(message)


def prepare(
    *,
    stages: Sequence[LoadStage],
    pump_events: EventPump,
    sleep: Callable[[float], None] | None = None,
) -> LoadOutcome:
    """Run the stages, blocking, before the game is built.

    Args:
        stages: The pre-game work, in order (rule 1).
        pump_events: The host's doors' event pump.
        sleep: Waits out each frame's rest; None is the raw sleep.

    Returns:
        LoadOutcome: Whether the game starts, the run ends, or the engine refuses it.
    """
    frames = _BlockingFrames(pump_events=pump_events, counter=None, sleep=sleep)
    return completed_without_suspending(_prepared(stages=stages, frames=frames))


async def prepare_async(
    *,
    stages: Sequence[LoadStage],
    pump_events: EventPump,
    wait_for_tick: Callable[[], Awaitable[float]],
) -> LoadOutcome:
    """Run the stages one awaited tick per frame (the browser).

    Args:
        stages: The pre-game work, in order (rule 1).
        pump_events: The host's doors' event pump.
        wait_for_tick: Waits for the next outer tick.

    Returns:
        LoadOutcome: Whether the game starts, the run ends, or the engine refuses it.
    """
    frames = _AwaitedFrames(pump_events=pump_events, wait_for_tick=wait_for_tick)
    return await _prepared(stages=stages, frames=frames)


__all__ = [
    'LOADER_FRAME_SECONDS',
    'LOADER_STEP_SECONDS',
    'EventPump',
    'FrameAnswer',
    'FrameLoader',
    'LineLoadStep',
    'LineScreen',
    'LoadFrames',
    'LoadOutcome',
    'LoadStage',
    'LoadStep',
    'SoundLoadStep',
    'StepEnd',
    'StepLoader',
    'completed_without_suspending',
    'draw_line_when_shown',
    'ends_in_a_quit',
    'prepare',
    'prepare_async',
    'presses_esc',
    'steps_stage',
]
