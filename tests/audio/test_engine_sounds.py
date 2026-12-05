"""The one list of the engine's own sounds (glitchygames/audio/engine_sounds.py)."""

from __future__ import annotations

import pytest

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


def test_one_name_for_two_different_sounds_is_refused(mocker):
    """Two engine sounds sharing a name but not their sound would keep one silently: refused."""
    import dataclasses

    from glitchygames import crt_power_on_sound

    real_schedule = crt_power_on_sound.crt_sound_schedule

    def schedule_with_a_clash(*, background):
        sounds = real_schedule(background=background)
        if background is next(iter(BackgroundPattern)):
            return sounds
        first = sounds[0]
        clash = dataclasses.replace(first, pitch=(first.pitch or 100.0) * 2)
        return (*sounds, clash)

    mocker.patch.object(crt_power_on_sound, 'crt_sound_schedule', side_effect=schedule_with_a_clash)

    with pytest.raises(ValueError, match='two different engine sounds'):
        engine_sound_requests()
