"""Tests for StartupSounds: a game's declared sounds compiled in slices, then finished.

plans/2026-11-14-sound-migration.md, decision 6: the engine compiles every sound a game declares
during the CRT power-on's idle time (``compile_for`` each frame), then compiles what is left
before the game is built (``finish``).
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from pytest_mock import MockerFixture

from glitchygames.audio.effects import Effect, Tone
from glitchygames.audio.engine import AudioEngine
from glitchygames.audio.instrument import Instrument
from glitchygames.audio.mix import Mix, MixPart
from glitchygames.audio.startup import StartupSounds
from glitchygames.audio.synth import Envelope, Waveform
from glitchygames.audio.voices import ChannelPartition

NO_CHANNELS = ChannelPartition(live=(), library=(), legacy_count=0)


def _effect(name: str, frequency: float) -> Effect:
    """A short one-tone effect."""
    envelope = Envelope(attack=0.001, decay=0.0, sustain_level=1.0, release=0.01)
    tone = Tone(waveform=Waveform.SINE, start_frequency=frequency, duration=0.02, envelope=envelope)
    return Effect(name=name, tones=(tone,))


EFFECTS = tuple(_effect(f'tone_{index}', 220.0 + 20.0 * index) for index in range(5))


class CostlyAudio:
    """A real audio engine whose every compile costs a fixed time on a fake counter."""

    def __init__(self, mocker: MockerFixture, *, seconds_per_sound: float) -> None:
        """Make the engine and watch its sound requests; the counter starts at zero."""
        self.engine = AudioEngine(partition=NO_CHANNELS)
        self._requests = mocker.spy(self.engine, 'sound')
        self.seconds_per_sound = seconds_per_sound

    @property
    def requested(self) -> list[object]:
        """The sources asked for, in order."""
        return [call.args[0] for call in self._requests.call_args_list]

    def counter(self) -> float:
        """Return the fake time: the compiles so far, each at its fixed cost.

        Returns:
            Seconds.
        """
        return self._requests.call_count * self.seconds_per_sound


def _startup(audio: CostlyAudio, *, sources: tuple[Effect, ...] = EFFECTS) -> StartupSounds:
    return StartupSounds(audio=audio.engine, sources=sources, counter=audio.counter)


def test_a_slice_stops_once_its_time_is_used(mocker):
    """With 3 ms a sound and a 7 ms slice, three compile (the third crosses the budget)."""
    audio = CostlyAudio(mocker, seconds_per_sound=0.003)
    startup = _startup(audio)

    startup.compile_for(0.007)

    assert audio.requested == list(EFFECTS[:3])
    assert startup.remaining == 2


def test_a_slice_always_compiles_one_sound(mocker):
    """Even with no time, a slice makes progress (a sound longer than a frame delays it once)."""
    audio = CostlyAudio(mocker, seconds_per_sound=0.050)
    startup = _startup(audio)

    startup.compile_for(0.0)

    assert audio.requested == [EFFECTS[0]]


def test_compiling_between_ticks_hands_the_thread_back_after_every_slice(mocker):
    """A browser page gets a tick between slices, and every sound is compiled once, in order."""
    audio = CostlyAudio(mocker, seconds_per_sound=0.003)
    startup = _startup(audio)
    requested_at_each_tick: list[int] = []

    async def wait_for_tick() -> float:
        await asyncio.sleep(0)
        requested_at_each_tick.append(len(audio.requested))
        return 0.0

    asyncio.run(startup.compile_between_ticks(wait_for_tick=wait_for_tick, seconds=0.007))

    assert audio.requested == list(EFFECTS)
    assert requested_at_each_tick == [3, 5]
    assert startup.remaining == 0


def test_compiling_between_ticks_with_nothing_declared_awaits_no_tick(mocker):
    """Nothing to compile: the start-up does not wait a frame for it."""
    audio = CostlyAudio(mocker, seconds_per_sound=0.003)
    startup = _startup(audio, sources=())
    ticks: list[float] = []

    async def wait_for_tick() -> float:
        await asyncio.sleep(0)
        ticks.append(0.0)
        return 0.0

    asyncio.run(startup.compile_between_ticks(wait_for_tick=wait_for_tick))

    assert ticks == []


def test_finish_compiles_the_rest_once_in_order(mocker):
    """Finish takes what the slices left; each sound is asked for exactly once, in order."""
    audio = CostlyAudio(mocker, seconds_per_sound=0.003)
    startup = _startup(audio)
    startup.compile_for(0.004)

    startup.finish()
    startup.finish()
    startup.compile_for(1.0)

    assert audio.requested == list(EFFECTS)
    assert startup.remaining == 0


def test_with_nothing_declared_every_call_does_nothing(mocker):
    """A game that declares no sounds compiles none."""
    audio = CostlyAudio(mocker, seconds_per_sound=0.003)
    startup = _startup(audio, sources=())

    startup.compile_for(1.0)
    startup.finish()

    assert audio.requested == []


def test_finished_sounds_are_the_engines_compiled_sounds():
    """On a real audio engine, every declared sound is compiled once finish returns."""
    audio = AudioEngine(partition=NO_CHANNELS)
    startup = StartupSounds(audio=audio, sources=EFFECTS)

    startup.finish()

    for effect in EFFECTS:
        assert audio.sound(effect).is_compiled
    assert audio.sounds.statistics().compiles == len(EFFECTS)


def test_the_default_counter_is_the_engines_raw_counter(mocker):
    """Without a counter it reads glitchygames.clock's, looked up when called."""
    counter = mocker.patch('glitchygames.clock.raw_counter_seconds', side_effect=[0.0, 1.0])
    audio = AudioEngine(partition=NO_CHANNELS)
    startup = StartupSounds(audio=audio, sources=EFFECTS)

    startup.compile_for(0.5)

    assert startup.remaining == len(EFFECTS) - 1
    assert counter.call_count == 2


@pytest.mark.parametrize('seconds', [-1.0, float('nan')])
def test_a_slice_of_no_real_length_still_compiles_one(seconds, mocker):
    """A negative or NaN budget is treated as none: one sound, then the slice ends."""
    audio = CostlyAudio(mocker, seconds_per_sound=0.001)
    startup = _startup(audio)

    startup.compile_for(seconds)

    assert len(audio.requested) == 1


def test_a_declared_mix_is_built_at_start_and_never_again():
    """A score declared as mixes is built before the game's first frame; its requests build none."""
    mix = Mix(
        name='score',
        parts=(MixPart(instrument=Instrument(wave='sine'), notes='A4:0.5 C5:0.5', volume=0.5),),
        loop_seconds=1.0,
    )
    audio = AudioEngine(partition=NO_CHANNELS)
    startup = StartupSounds(audio=audio, sources=(mix,))

    startup.finish()
    built = audio.sounds.statistics().compiles
    requested = audio.sound(mix)

    assert built == 1
    assert requested.is_compiled
    assert requested.length == 1.0
    assert audio.sounds.statistics().compiles == built
