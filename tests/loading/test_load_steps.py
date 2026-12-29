"""The loader's load steps: the pre-game work after the fonts, behind one screen.

glitchygames/loading/loader.py rule 8 (the owner, 2026-12-29: the loading screen is generic
pre-work; fonts and sounds both show it). The same flow runs on the desktop (blocking) and in the
browser (one awaited tick per frame).
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

import pygame
import pytest

from glitchygames.audio.effects import Effect, Tone
from glitchygames.audio.engine import AudioEngine
from glitchygames.audio.startup import StartupSounds
from glitchygames.audio.synth import Envelope, Waveform
from glitchygames.audio.voices import ChannelPartition
from glitchygames.loading import loader as loader_module
from glitchygames.loading.loader import (
    FontPlan,
    FontStart,
    FontStartOutcome,
    MissingFontsPolicy,
    SoundLoadStep,
    prepare_fonts,
    prepare_fonts_async,
)
from glitchygames.loading.loading_screen import BACKGROUND_COLOR, LoadingScreen

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pytest_mock import MockerFixture

    from glitchygames.loading.loader import ConsentChoice, DownloadChoice, SubstituteChoice

NO_FONT_PROMPTS = 'a font prompt was drawn for a load with no fonts'
SOUND_NAMES = ('first', 'second', 'third')

NO_FONTS = FontStart(
    plan=FontPlan(font_ids=(), game_package=None, requests=()),
    policy=MissingFontsPolicy.ERROR,
    command_name='game',
    player_can_answer=True,
    asks_before_downloading=False,
)


class CountingClock:
    """A counter that advances one second a read, so every compile slice ends after one sound."""

    def __init__(self) -> None:
        """Start at zero."""
        self.seconds = 0.0

    def __call__(self) -> float:
        self.seconds += 1.0
        return self.seconds


class Compiles:
    """A real audio engine, watched: the names of the sounds it was asked to compile, in order."""

    def __init__(self, mocker: MockerFixture) -> None:
        """Make the engine and watch its sound requests."""
        self.engine = AudioEngine(partition=ChannelPartition(live=(), library=(), legacy_count=0))
        self._requests = mocker.spy(self.engine, 'sound')

    @property
    def compiled(self) -> list[str]:
        """The sounds asked for, in order."""
        return [call.args[0].name for call in self._requests.call_args_list]


def effect(name: str) -> Effect:
    """Make a short one-tone effect.

    Returns:
        The effect.
    """
    envelope = Envelope(attack=0.001, decay=0.0, sustain_level=1.0, release=0.01)
    tone = Tone(waveform=Waveform.SINE, start_frequency=330.0, duration=0.02, envelope=envelope)
    return Effect(name=name, tones=(tone,))


class LineScreens:
    """The loader's screens, keeping each line it was asked to draw."""

    def __init__(self) -> None:
        """Start with nothing drawn."""
        self.lines: list[str] = []

    def draw_line(self, line: str) -> None:
        self.lines.append(line)

    def draw_progress(self, progress: object) -> None:
        message = f'the font screen was drawn for a sound-only load: {progress}'
        raise AssertionError(message)

    def consent_answer(self, **_arguments: object) -> ConsentChoice | None:
        raise AssertionError(NO_FONT_PROMPTS)

    def report_dismissed(self, **_arguments: object) -> bool:
        raise AssertionError(NO_FONT_PROMPTS)

    def download_answer(self, **_arguments: object) -> DownloadChoice | None:
        raise AssertionError(NO_FONT_PROMPTS)

    def substitute_answer(self, **_arguments: object) -> SubstituteChoice | None:
        raise AssertionError(NO_FONT_PROMPTS)


class Events:
    """An event pump: each call returns the next scripted batch (then empty ones), counted."""

    def __init__(self, *, batches: Sequence[Sequence[pygame.event.Event]] = ()) -> None:
        """Hold the batches."""
        self.batches = [list(batch) for batch in batches]
        self.pumps = 0

    def __call__(self) -> list[pygame.event.Event]:
        self.pumps += 1
        return self.batches.pop(0) if self.batches else []


def sounds_to_compile(
    mocker: MockerFixture, *, names: Sequence[str] = SOUND_NAMES
) -> tuple[Compiles, StartupSounds]:
    """Make the start-up compile of these sounds over a watched audio engine.

    Returns:
        What was compiled, and the compile (one sound per slice).
    """
    compiles = Compiles(mocker)
    sounds = StartupSounds(
        audio=compiles.engine, sources=[effect(name) for name in names], counter=CountingClock()
    )
    return compiles, sounds


def shown_at_once(*, sounds: StartupSounds) -> SoundLoadStep:
    """Make a sound step that shows its line from its first slice (no grace time).

    Returns:
        The step.
    """
    return SoundLoadStep(sounds=sounds, grace_seconds=0.0)


def key_down(key: int) -> pygame.event.Event:
    """Make a key press."""
    return pygame.event.Event(pygame.KEYDOWN, key=key, mod=0, unicode='', scancode=0)


def run_blocking(*, screens: LineScreens, events: Events, steps: Sequence[Any]) -> FontStartOutcome:
    """Run the blocking start (no frame sleeps).

    Returns:
        How it ended.
    """
    return prepare_fonts(
        start=NO_FONTS,
        screens=screens,
        pump_events=events,
        sleep=lambda _seconds: None,
        steps=steps,
    )


def run_awaited(*, screens: LineScreens, events: Events, steps: Sequence[Any]) -> FontStartOutcome:
    """Run the browser's start, one awaited tick per frame.

    Returns:
        How it ended.
    """

    async def wait_for_tick() -> float:
        await asyncio.sleep(0)
        return 0.0

    return asyncio.run(
        prepare_fonts_async(
            start=NO_FONTS,
            screens=screens,
            pump_events=events,
            wait_for_tick=wait_for_tick,
            steps=steps,
        )
    )


RUNNERS = pytest.mark.parametrize('run', [run_blocking, run_awaited], ids=['desktop', 'browser'])


class TestTheSoundStep:
    """The declared sounds' compile as one load step."""

    def test_its_line_counts_the_sounds_compiled_of_the_sounds_declared(self, mocker):
        _, sounds = sounds_to_compile(mocker)
        step = shown_at_once(sounds=sounds)

        lines = []
        while not step.done:
            step.step(0.004)
            lines.append(step.line)

        assert lines == [
            'Loading sounds: 1 of 3',
            'Loading sounds: 2 of 3',
            'Loading sounds: 3 of 3',
        ]

    def test_a_slice_compiles_one_sound_at_a_time_in_order(self, mocker):
        audio, sounds = sounds_to_compile(mocker)
        step = shown_at_once(sounds=sounds)

        step.step(0.004)

        assert audio.compiled == ['first']

    def test_nothing_declared_is_already_done(self, mocker):
        _, sounds = sounds_to_compile(mocker, names=())

        assert shown_at_once(sounds=sounds).done

    def test_closing_leaves_the_rest_for_the_engine_to_finish(self, mocker):
        audio, sounds = sounds_to_compile(mocker)
        step = shown_at_once(sounds=sounds)
        step.step(0.004)

        step.close()
        sounds.finish()

        assert audio.compiled == list(SOUND_NAMES)


@RUNNERS
class TestTheLoadingScreenRunsEachStep:
    """One flow, the same on the desktop and in the browser."""

    def test_a_sound_only_load_still_gets_the_screen(self, run, mocker):
        audio, sounds = sounds_to_compile(mocker)
        screens = LineScreens()

        outcome = run(screens=screens, events=Events(), steps=[shown_at_once(sounds=sounds)])

        assert outcome is FontStartOutcome.START
        assert audio.compiled == list(SOUND_NAMES)
        assert screens.lines == [
            'Loading sounds: 1 of 3',
            'Loading sounds: 2 of 3',
            'Loading sounds: 3 of 3',
        ]

    def test_with_no_step_having_work_there_is_no_screen(self, run, mocker):
        _, sounds = sounds_to_compile(mocker, names=())
        screens = LineScreens()
        events = Events()

        outcome = run(screens=screens, events=events, steps=[shown_at_once(sounds=sounds)])

        assert outcome is FontStartOutcome.START
        assert screens.lines == []
        assert events.pumps == 0

    def test_no_steps_is_no_screen(self, run, mocker):
        screens = LineScreens()

        assert run(screens=screens, events=Events(), steps=[]) is FontStartOutcome.START
        assert screens.lines == []

    def test_the_fonts_run_before_the_steps(self, run, mocker):
        order: list[str] = []

        mocker.patch.object(
            loader_module,
            '_prepared_fonts',
            side_effect=lambda **_arguments: order.append('fonts') or FontStartOutcome.START,
        )
        _, sounds = sounds_to_compile(mocker, names=('only',))
        mocker.patch.object(
            sounds._audio, 'sound', side_effect=lambda source: order.append(f'sound {source.name}')
        )

        run(screens=LineScreens(), events=Events(), steps=[shown_at_once(sounds=sounds)])

        assert order == ['fonts', 'sound only']

    @pytest.mark.parametrize('outcome', [FontStartOutcome.QUIT, FontStartOutcome.REFUSED])
    def test_a_font_step_that_ends_the_run_starts_no_sound_compile(self, run, mocker, outcome):
        mocker.patch.object(loader_module, '_prepared_fonts', return_value=outcome)
        audio, sounds = sounds_to_compile(mocker)
        screens = LineScreens()

        result = run(screens=screens, events=Events(), steps=[shown_at_once(sounds=sounds)])

        assert result is outcome
        assert audio.compiled == []
        assert screens.lines == []

    def test_escape_skips_the_step_and_the_game_still_starts(self, run, mocker):
        audio, sounds = sounds_to_compile(mocker)
        screens = LineScreens()
        events = Events(batches=[[], [key_down(pygame.K_ESCAPE)]])

        outcome = run(screens=screens, events=events, steps=[shown_at_once(sounds=sounds)])

        assert outcome is FontStartOutcome.START
        assert audio.compiled == ['first']
        assert sounds.remaining == 2  # the engine compiles these before the game is built

    def test_escape_skips_the_steps_after_it_too(self, run, mocker):
        _, first = sounds_to_compile(mocker)
        audio, second = sounds_to_compile(mocker, names=('later',))
        events = Events(batches=[[key_down(pygame.K_ESCAPE)]])

        outcome = run(
            screens=LineScreens(),
            events=events,
            steps=[shown_at_once(sounds=first), shown_at_once(sounds=second)],
        )

        assert outcome is FontStartOutcome.START
        assert audio.compiled == []

    def test_closing_the_window_quits(self, run, mocker):
        _, sounds = sounds_to_compile(mocker)
        events = Events(batches=[[pygame.event.Event(pygame.QUIT)]])

        outcome = run(screens=LineScreens(), events=events, steps=[shown_at_once(sounds=sounds)])

        assert outcome is FontStartOutcome.QUIT

    def test_each_step_with_work_runs_in_order(self, run, mocker):
        first_audio, first = sounds_to_compile(mocker, names=('a',))
        second_audio, second = sounds_to_compile(mocker, names=('b', 'c'))
        screens = LineScreens()

        run(
            screens=screens,
            events=Events(),
            steps=[shown_at_once(sounds=first), shown_at_once(sounds=second)],
        )

        assert first_audio.compiled == ['a']
        assert second_audio.compiled == ['b', 'c']
        assert screens.lines == [
            'Loading sounds: 1 of 1',
            'Loading sounds: 1 of 2',
            'Loading sounds: 2 of 2',
        ]


class TestAQuickLoadShowsNoScreen:
    """A warm disk cache reads every sound in a few frames: no flash of a loading screen."""

    @staticmethod
    def step_with_clock(mocker, *, seconds_per_read: float, names=SOUND_NAMES):
        """Make a sound step whose clock advances ``seconds_per_read`` a read.

        Returns:
            The step, and the screens it draws on.
        """
        _, sounds = sounds_to_compile(mocker, names=names)
        now = [0.0]

        def clock() -> float:
            now[0] += seconds_per_read
            return now[0]

        return SoundLoadStep(sounds=sounds, counter=clock), LineScreens()

    def test_it_has_no_line_before_it_has_run(self, mocker):
        step, _ = self.step_with_clock(mocker, seconds_per_read=1.0)

        assert step.line is None

    def test_a_load_over_within_the_grace_time_draws_nothing(self, mocker):
        step, screens = self.step_with_clock(
            mocker, seconds_per_read=SoundLoadStep.GRACE_SECONDS / 100
        )

        outcome = run_blocking(screens=screens, events=Events(), steps=[step])

        assert outcome is FontStartOutcome.START
        assert screens.lines == []

    def test_a_load_past_the_grace_time_draws_from_then_on(self, mocker):
        step, screens = self.step_with_clock(
            mocker, seconds_per_read=SoundLoadStep.GRACE_SECONDS * 2
        )

        run_blocking(screens=screens, events=Events(), steps=[step])

        assert screens.lines[-1] == 'Loading sounds: 3 of 3'
        assert screens.lines


class TestTheScreenDrawsALine:
    """``LoadingScreen.draw_line``: one centered line on the plain background."""

    @pytest.mark.draws_frames
    def test_the_line_is_drawn_and_the_rest_is_the_background(self):
        surface = pygame.Surface((320, 200))
        screen = LoadingScreen(screen=surface)

        screen.draw_line('Loading sounds: 3 of 12')

        colors = {tuple(surface.get_at((x, y)))[:3] for x in range(320) for y in range(200)}
        assert tuple(surface.get_at((0, 0)))[:3] == BACKGROUND_COLOR
        assert len(colors) > 1  # text pixels
