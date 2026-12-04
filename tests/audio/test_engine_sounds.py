"""The one list of the engine's own sounds (glitchygames/audio/engine_sounds.py)."""

from __future__ import annotations

from glitchygames.audio.engine_sounds import engine_sound_requests
from glitchygames.backgrounds import BackgroundPattern
from glitchygames.crt_power_on_sound import crt_sound_schedule


def test_the_engine_sounds_are_every_crt_power_on_sound_once():
    """Today the engine owns the CRT power-on's sounds, for every background, each name once."""
    names = [request.name for request in engine_sound_requests()]

    assert len(names) == len(set(names))
    assert set(names) == {
        crt_sound.name
        for background in BackgroundPattern
        for crt_sound in crt_sound_schedule(background=background)
    }
