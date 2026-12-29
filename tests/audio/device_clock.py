"""Time kept in the mixer's own chunks, for the probes that record SDL's disk audio driver.

Shared by tests/audio/channel_fade_probe.py and tests/audio/live_pan_probe.py (their child
processes). The disk driver writes a chunk and then sleeps a chunk's length in wall time.
"""

from __future__ import annotations

import numpy as np
import pygame

from glitchygames import clock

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
