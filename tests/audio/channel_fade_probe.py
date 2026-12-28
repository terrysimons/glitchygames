"""The recording side of tests/audio/test_channel_fades.py: channel fades on SDL's disk driver.

Run as ``python -m tests.audio.channel_fade_probe CASE`` from the repository root, with
``SDL_AUDIODRIVER=disk`` and ``SDL_DISKAUDIOFILE`` naming the recording (the way
scripts/audio_glitch_probe.py's ``dsp`` mode records). It plays a smooth pure tone on one mixer
channel, makes the mixer calls the voice table makes for CASE at a few moments (so at different
phases of the tone and of the mixer chunk), and lets each trial run out in silence before the
next. The parent test reads the recording and measures the steps (feature spec 16.1).

Cases (impl spec 7.1, 7.2 and 10.1: the [Open] items M1 verifies, Task 13 of
plans/2026-11-02-sound-engine-m1-implementation.md):

- ``steal-immediate``: ``Channel.fadeout(10)`` (a steal) and ``Channel.play`` of the stealer on
  the same channel at once.
- ``steal-delayed``: the same with one frame between them (the voice table's delayed play).
- ``steal-bare-play``: ``Channel.fadeout(10)`` then a bare ``Channel.play`` of the stealer at
  once: no stop, no mute and no ``start_at_gains`` (the call impl spec 7.1 measured on 2026-11-02;
  since #422 ``steal-immediate`` starts the stealer with ``start_at_gains``, whose stop cuts the
  voice by itself). The stealer plays at the mixer's full volume, 1.414 of a centered tone, so
  this case is not in the loudness check of tests/audio/test_channel_fades.py. It is left out of
  that file's other per-case lists too (whole chunks, chunk grid, trial split, steal report):
  those hold for the mixer's chunking, which the other steal cases already show on this probe's
  recordings, and each listed case costs a few seconds' recording; the benchmark
  (tests/benchmarks/test_channel_fade_relations.py) is this case's one test.
- ``bus-fade``: the channel's gains stepped once per frame from 1 to 0 over 50 ms, as a volume
  or bus fade reaches the channel through ``Channel.set_volume`` (``VoiceTable.advance``).
- ``crt-skip``: ``Channel.fadeout(20)`` on a 1 kHz tone (the CRT skip on the bars tone).

Apart from the cases, ``stalled-start`` records one start of a tone (``start_at_gains``) on a
channel still fading another, with the thread held after the start's mute and after its play
(``record_stalled_start``): what a loaded machine does to a voice table's start.

The tones are built here rather than compiled by the engine: the measurement is of the mixer's
handling of a channel, and a pure tone with a 20 ms raised-cosine attack has a known largest
step of its own to compare against.
"""

from __future__ import annotations

import sys

import numpy as np
import pygame

from glitchygames import clock
from glitchygames.audio.diagnostics import DEFAULT_BUFFER_SAMPLES, DEFAULT_SAMPLE_RATE
from glitchygames.audio.voices import (
    MILLISECONDS_PER_SECOND,
    STEAL_FADE_MILLISECONDS,
    constant_power_gains,
    start_at_gains,
)
from glitchygames.checks import required
from glitchygames.crt_power_on_sound import BARS_TONE_HZ, SKIP_FADE_MILLISECONDS
from glitchygames.timing import DEFAULT_TARGET_FPS

STEAL_IMMEDIATE = 'steal-immediate'
STEAL_DELAYED = 'steal-delayed'
STEAL_BARE_PLAY = 'steal-bare-play'
BUS_FADE = 'bus-fade'
CRT_SKIP = 'crt-skip'
CASES = (STEAL_IMMEDIATE, STEAL_DELAYED, STEAL_BARE_PLAY, BUS_FADE, CRT_SKIP)
# Not a channel fade of the voice table's but a check of its start (``record_stalled_start``)
STALLED_START = 'stalled-start'

# The stolen voice's tone and the stealer's (different, so the switch is a real change)
STOLEN_TONE_HZ = 440.0
STEALER_TONE_HZ = 660.0
# The tone the bus fade steps
BUS_FADE_TONE_HZ = 440.0
TONE_AMPLITUDE = 0.5
TONE_SECONDS = 2.0
# A raised-cosine attack this long adds under 3% to a 440 Hz tone's largest step
ATTACK_SECONDS = 0.020
# Impl spec 7.2: a bus fade of 50 ms, applied once per frame
BUS_FADE_SECONDS = 0.050
FRAME_SECONDS = 1.0 / DEFAULT_TARGET_FPS
# Trials per recording; each starts at another moment, so at another tone and chunk phase
TRIAL_COUNT = 6
# Playing time before a trial's action: a base plus a step that walks through the chunk phases
LEAD_SECONDS = 0.120
LEAD_STEP_SECONDS = 0.0137
# After the action: let the result play, fade it out slowly (a step far below the tone's own
# at SDL_mixer's per-chunk volume), then a silence that separates the trials
AFTER_ACTION_SECONDS = 0.150
CLOSING_FADE_MILLISECONDS = 400
SILENCE_SECONDS = 0.200
INT16_FULL_SCALE = 32767
# How long a stalled start holds the thread after its mute and after its play
# (record_stalled_start): more than two mixer chunks, as CircleCI job 8588's probe thread was held
STALL_SECONDS = 0.030
# The fade still running on the channel when the stalled start begins: far longer than both holds
STALLED_START_FADE_MILLISECONDS = 500


# The mixer channel that keeps the probe's time (DeviceClock); the tones play on channel 0
METRONOME_CHANNEL = 1
# How often the probe looks at whether the metronome has played out
METRONOME_POLL_SECONDS = 0.001


class DeviceClock:
    """Time measured in the mixer's own chunks, so a starved disk driver slows the probe too.

    The disk driver writes a chunk, then sleeps a chunk's length in wall time. On a loaded
    machine its thread is starved, so a wall-clock ``sleep`` in the probe spans fewer chunks
    than it was meant to: a 200 ms silence between trials comes out as a few chunks or none and
    two trials record as one (tests/audio/channel_fade_analysis.py's ``record`` used to make the
    recording again, up to three times, and fail when each came out short). ``wait`` instead
    plays silence of the wanted length on a channel of its own and returns when the mixer has
    mixed it all, so a wait is as many chunks as it asks for, however slowly they were written.
    The silence adds nothing to the recording.
    """

    def __init__(self, *, sample_rate: int) -> None:
        """Remember the sample rate; ``wait`` makes its silences as it needs them."""
        self.sample_rate = sample_rate
        self.channel = pygame.mixer.Channel(METRONOME_CHANNEL)
        self.silences: dict[int, pygame.mixer.Sound] = {}

    def wait(self, seconds: float) -> None:
        """Return once the mixer has mixed ``seconds`` of audio (to the chunk)."""
        frame_count = max(1, round(seconds * self.sample_rate))
        if frame_count not in self.silences:
            self.silences[frame_count] = pygame.sndarray.make_sound(
                np.zeros((frame_count, 2), dtype=np.int16)
            )
        self.channel.play(self.silences[frame_count])
        while self.channel.get_busy():
            clock.raw_sleep(METRONOME_POLL_SECONDS)


def tone(*, frequency: float, sample_rate: int) -> np.ndarray:
    """A looping pure tone with a raised-cosine attack, as mono float samples.

    Returns:
        The samples, -1 to 1.
    """
    frame_count = round(TONE_SECONDS * sample_rate)
    time_points = np.arange(frame_count) / sample_rate
    attack_frames = round(ATTACK_SECONDS * sample_rate)
    envelope = np.ones(frame_count)
    envelope[:attack_frames] = 0.5 - 0.5 * np.cos(np.pi * np.arange(attack_frames) / attack_frames)
    return TONE_AMPLITUDE * envelope * np.sin(2.0 * np.pi * frequency * time_points)


def as_int16_stereo(samples: np.ndarray) -> np.ndarray:
    """Mono float samples as the mixer's signed 16-bit stereo frames.

    Returns:
        An (n, 2) int16 array.
    """
    mono = np.round(samples * INT16_FULL_SCALE).astype(np.int16)
    return np.ascontiguousarray(np.column_stack((mono, mono)))


def tones_for(case: str) -> tuple[float, ...]:
    """The tone frequencies a case plays (the first is the one sounding when the trial acts).

    Returns:
        The frequencies in Hz.
    """
    if case in {STEAL_IMMEDIATE, STEAL_DELAYED, STEAL_BARE_PLAY}:
        return (STOLEN_TONE_HZ, STEALER_TONE_HZ)
    if case == CRT_SKIP:
        return (BARS_TONE_HZ,)
    return (BUS_FADE_TONE_HZ,)


def start(channel: pygame.mixer.Channel, sound: pygame.mixer.Sound) -> None:
    """Play a looping sound the way ``VoiceTable._start`` does (``start_at_gains``).

    Here at full volume, centered. A start played and then given its gains played the chunks
    mixed in between at gain 1.0 on a loaded CircleCI Windows machine (job 8588), which read as
    hundreds of off-grid steps
    (bugs/2026-11-24-channel-fade-step-off-a-chunk-boundary-on-windows.md).
    """
    start_at_gains(channel, sound, loops=-1, gains=constant_power_gains(pan=0.0, gain=1.0))


def act(
    case: str,
    *,
    channel: pygame.mixer.Channel,
    stealer: pygame.mixer.Sound | None,
    device_clock: DeviceClock,
) -> None:
    """Make the mixer calls of ``case`` on the playing channel."""
    if case == STEAL_IMMEDIATE:
        channel.fadeout(STEAL_FADE_MILLISECONDS)
        start(channel, required(stealer, what='the stealing tone (the steal cases have two)'))
    elif case == STEAL_BARE_PLAY:
        channel.fadeout(STEAL_FADE_MILLISECONDS)
        channel.play(
            required(stealer, what='the stealing tone (the steal cases have two)'), loops=-1
        )
    elif case == STEAL_DELAYED:
        channel.fadeout(STEAL_FADE_MILLISECONDS)
        device_clock.wait(FRAME_SECONDS)
        start(channel, required(stealer, what='the stealing tone (the steal cases have two)'))
    elif case == BUS_FADE:
        # VoiceTable._step_volume_fade with one frame's dt per step, then _apply_gains
        elapsed = 0.0
        gain = 1.0
        while gain > 0.0:
            elapsed += FRAME_SECONDS
            gain = max(0.0, 1.0 - elapsed / BUS_FADE_SECONDS)
            channel.set_volume(*constant_power_gains(pan=0.0, gain=gain))
            device_clock.wait(FRAME_SECONDS)
    else:
        channel.fadeout(SKIP_FADE_MILLISECONDS)


def record(case: str) -> None:
    """Play the case's trials into the disk driver's recording."""
    pygame.mixer.init(
        frequency=DEFAULT_SAMPLE_RATE, size=-16, channels=2, buffer=DEFAULT_BUFFER_SAMPLES
    )
    sounds = [
        pygame.sndarray.make_sound(
            as_int16_stereo(tone(frequency=frequency, sample_rate=DEFAULT_SAMPLE_RATE))
        )
        for frequency in tones_for(case)
    ]
    stealer = sounds[1] if len(sounds) > 1 else None
    channel = pygame.mixer.Channel(0)
    device_clock = DeviceClock(sample_rate=DEFAULT_SAMPLE_RATE)
    for trial in range(TRIAL_COUNT):
        start(channel, sounds[0])
        device_clock.wait(LEAD_SECONDS + trial * LEAD_STEP_SECONDS)
        act(case, channel=channel, stealer=stealer, device_clock=device_clock)
        device_clock.wait(AFTER_ACTION_SECONDS)
        channel.fadeout(CLOSING_FADE_MILLISECONDS)
        device_clock.wait(CLOSING_FADE_MILLISECONDS / MILLISECONDS_PER_SECOND + SILENCE_SECONDS)
    pygame.mixer.quit()  # Flushes the recording


class StallingChannel(pygame.mixer.Channel):
    """A mixer channel that holds the thread after a one-argument ``set_volume`` and after a play.

    The holds stand for a loaded machine descheduling the caller between ``start_at_gains``'
    calls, so the mixer thread mixes chunks after the mute and after the play.
    """

    def __init__(self, id_: int, *, device_clock: DeviceClock) -> None:
        """Make the channel; its holds are ``device_clock``'s, so each spans chunks mixed."""
        super().__init__(id_)
        self.device_clock = device_clock

    def set_volume(self, *volumes: float) -> None:
        """Set the volume; hold after a one-argument (start's mute) call."""
        super().set_volume(*volumes)
        if len(volumes) == 1:
            self.device_clock.wait(STALL_SECONDS)

    def play(self, *args, **kwargs) -> None:
        """Play, then hold."""
        super().play(*args, **kwargs)
        self.device_clock.wait(STALL_SECONDS)


def record_stalled_start() -> None:
    """Start a tone on a channel still fading another, stalled after the mute and after the play.

    A fade-out running on the device writes the channel's volume at every chunk it mixes and puts
    the level before the fade back when it ends (SDL_mixer's ``mix_channels``), so a start whose
    mute a running fade can reach plays louder than its gains
    (bugs/2026-11-24-channel-fade-step-off-a-chunk-boundary-on-windows.md). Both tones play
    centered at full volume, so no chunk may pass a centred tone's full level.
    """
    pygame.mixer.init(
        frequency=DEFAULT_SAMPLE_RATE, size=-16, channels=2, buffer=DEFAULT_BUFFER_SAMPLES
    )
    fading, started = (
        pygame.sndarray.make_sound(
            as_int16_stereo(tone(frequency=frequency, sample_rate=DEFAULT_SAMPLE_RATE))
        )
        for frequency in (STOLEN_TONE_HZ, STEALER_TONE_HZ)
    )
    device_clock = DeviceClock(sample_rate=DEFAULT_SAMPLE_RATE)
    channel = StallingChannel(0, device_clock=device_clock)
    start(channel, fading)
    device_clock.wait(LEAD_SECONDS)
    channel.fadeout(STALLED_START_FADE_MILLISECONDS)
    start(channel, started)
    device_clock.wait(AFTER_ACTION_SECONDS)
    channel.fadeout(CLOSING_FADE_MILLISECONDS)
    device_clock.wait(CLOSING_FADE_MILLISECONDS / MILLISECONDS_PER_SECOND + SILENCE_SECONDS)
    pygame.mixer.quit()  # Flushes the recording


def own_largest_step(case: str) -> float:
    """The largest sample-to-sample step of the case's own tones, as the mixer receives them.

    The tones play centred, so each side carries ``cos(pi / 4)`` of the tone (impl spec 7.2).

    Returns:
        The step, in -1..1 units.
    """
    centre_gain = constant_power_gains(pan=0.0, gain=1.0)[0]
    steps = []
    for frequency in tones_for(case):
        left = as_int16_stereo(tone(frequency=frequency, sample_rate=DEFAULT_SAMPLE_RATE))[:, 0]
        steps.append(float(np.max(np.abs(np.diff(left.astype(np.float64))))) / INT16_FULL_SCALE)
    return max(steps) * centre_gain


def main(argv: list[str]) -> int:
    """Record one case, or the stalled start (the disk driver's file is ``SDL_DISKAUDIOFILE``).

    Returns:
        0, or 2 for an unknown case.
    """
    known = (*CASES, STALLED_START)
    if len(argv) != 1 or argv[0] not in known:
        sys.stderr.write(f'usage: python -m tests.audio.channel_fade_probe {"|".join(known)}\n')
        return 2
    if argv[0] == STALLED_START:
        record_stalled_start()
    else:
        record(argv[0])
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
