"""The engine's own sounds, listed once (plans/2026-12-03-engine-sound-cache.md).

Engine-owned is what engine code requests through ``AudioLibrary.engine_sound``: those are kept
once for every game in the disk cache's engine folder (``disk_cache.engine_sounds_directory``).
Everything that needs every one of them (``cache_inventory.fill``, the reference-render guard,
the sound-peaks test) reads this list, so an engine sound is added here and nowhere else. Today
they are the CRT power-on's (``crt_power_on_sound``), for every background it can settle on.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from glitchygames.audio.instrument import Instrument


class EngineSoundRequest(BaseModel):
    """One engine-owned sound: what ``engine_sound`` is asked for, and its name."""

    model_config = ConfigDict(frozen=True, extra='forbid', arbitrary_types_allowed=True)

    name: str
    instrument: Instrument
    pitch: float | None
    length: float


def engine_sound_requests() -> tuple[EngineSoundRequest, ...]:
    """Return every engine-owned sound, one per name.

    Returns:
        The requests: today the CRT power-on's, over every background, in schedule order.

    Raises:
        ValueError: One name stands for two different sounds: only one would be filled and
            guarded, so the name must change.
    """
    # Imported here: crt_power_on_sound imports the audio package
    from glitchygames.backgrounds import BackgroundPattern
    from glitchygames.crt_power_on_sound import crt_sound_schedule

    by_name: dict[str, EngineSoundRequest] = {}
    for background in BackgroundPattern:
        for crt_sound in crt_sound_schedule(background=background):
            request = EngineSoundRequest(
                name=crt_sound.name,
                instrument=crt_sound.instrument,
                pitch=crt_sound.pitch,
                length=crt_sound.length,
            )
            kept = by_name.setdefault(request.name, request)
            if kept != request:
                message = f'{request.name!r} names two different engine sounds: give one a new name'
                raise ValueError(message)
    return tuple(by_name.values())
