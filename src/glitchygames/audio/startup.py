"""A game's declared sounds, compiled at start: on the loading screen, or in a silent power-on.

plans/2026-11-14-sound-migration.md, decision 6. A game declares every sound it plays
(``Scene.SOUNDS`` on the class it hands ``GameEngine``: effects, instruments, mixes or paths to a
sound file's entry; never a short name, which resolves through a scene and none is active yet). The
engine makes a ``StartupSounds`` over the context's audio engine. Where the power-on plays
its sound the compile waits for the loading screen after it (rule 5); a silent power-on gives
``compile_for`` to it as idle work, so each frame's spare time compiles sounds. ``finish``
compiles whatever is left before the game is built, which is everything where the power-on is
skipped. The game's own requests then find each sound compiled (and, under ``--sound-cache
disk``, a later launch reads them back instead).

Rules:

1. Each declared sound is requested once, in order, through ``audio.sound`` (the one compile
   path: cached, accounted as a setup compile since no scene has run a frame).
2. A slice compiles until its time is used, and always at least one sound, so every slice makes
   progress; a sound that takes longer than a frame delays that one frame.
3. Time is the engine's raw counter (``clock.raw_counter_seconds``, looked up when called), or
   the counter given.
4. No thread: the work runs in the power-on's own frames, so engine contexts and the GIL need no
   care, and the browser's awaited ticks take the same slices.
5. A browser mixes on the page's one thread (SDL's ScriptProcessor, 512 frames, about 11 ms), so a
   task longer than about 24 ms while a sound plays starves it and the sound pops, and a sound
   cannot be compiled in pieces smaller than itself (Zombies' mixes take about 350 ms each in
   Chrome). So where the power-on plays its own sound the sounds are not compiled under it: the
   loading screen compiles them once the sound has fully ended (``SoundLoadStep`` below, a step
   of glitchygames/loading/loader.py), a sound at a time. A later launch reads each sound from
   the disk cache and has little to compile.
"""

from __future__ import annotations

import math
from collections import deque
from typing import TYPE_CHECKING, Final

from glitchygames import clock

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from glitchygames.audio.engine import AudioEngine
    from glitchygames.audio.library import SoundSource


class StartupSounds:
    """The declared sounds still to compile (rules in the module docstring)."""

    def __init__(
        self,
        *,
        audio: AudioEngine,
        sources: Sequence[SoundSource],
        counter: Callable[[], float] | None = None,
    ) -> None:
        """Hold the sounds to compile.

        Args:
            audio: The context's audio engine.
            sources: The declared sounds (effects, instruments, mixes or ``path#name`` strings).
            counter: Reads seconds (rule 3); None is the engine's raw counter.
        """
        self._audio = audio
        self._pending: deque[SoundSource] = deque(sources)
        self._counter = counter

    @property
    def remaining(self) -> int:
        """The declared sounds not yet compiled."""
        return len(self._pending)

    def compile_for(self, seconds: float) -> None:
        """Compile declared sounds until ``seconds`` are used, and always at least one (rule 2).

        Args:
            seconds: The time this slice may use; anything not a positive number is none.
        """
        budget = seconds if seconds > 0.0 and not math.isnan(seconds) else 0.0
        started = self._now()
        while self._pending:
            self._audio.sound(self._pending.popleft())
            if self._now() - started >= budget:
                return

    def finish(self) -> None:
        """Compile every declared sound still pending."""
        while self._pending:
            self._audio.sound(self._pending.popleft())

    def _now(self) -> float:
        return clock.raw_counter_seconds() if self._counter is None else self._counter()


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
