"""Every sound the repository's games ship compiles within full scale: none clips.

The engine keeps an author's levels and clips a peak above full scale, logging it once
(docs/specs/2026-11-02-sound-engine-feature-spec.md section 6.5); ``normalize`` is the author's
switch. A clipping sound distorts, so a shipped one is a bug in that sound. The 2026-11-29 audit
(plans/2026-11-26-ty-checks-the-tests.md, step 4) found chords clipping only in test inputs: a
plain three-note chord on a full-level instrument peaks at about 2.3.

The sounds are the ones ``glitchygames sound-cache-fill`` compiles for every game in
``[tool.glitchygames] games``: each game's declared sounds (``Scene.SOUNDS``) and the CRT
power-on's. Each cached file holds its compile's exact peak, taken before any clipping
(``render.render_sound``), read back here through the disk cache's own reader. Each game runs as
a child, as the command runs it: nothing here imports a member.
"""

from __future__ import annotations

import tomllib
import wave
from pathlib import Path

import pytest

from glitchygames.audio.disk_cache import (
    DISK_CACHE_LIMIT_BYTES,
    SOUND_CACHE_ROOT_VARIABLE,
    SOUND_SUFFIX,
    DiskSoundCache,
)
from glitchygames.audio.engine import AudioEngine
from glitchygames.audio.engine_sounds import engine_sound_requests
from glitchygames.audio.render import FULL_SCALE
from glitchygames.audio.voices import ChannelPartition
from glitchygames.backgrounds import BackgroundPattern
from glitchygames.crt_power_on_sound import crt_sound_schedule
from glitchygames.exit_codes import ExitCode
from glitchygames.replay.tools import command
from tests.audio.library_support import start_mixer, stop_mixer

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]


def _project_games() -> list[str]:
    settings = tomllib.loads((REPOSITORY_ROOT / 'pyproject.toml').read_text(encoding='utf-8'))
    return settings['tool']['glitchygames']['games']


def _peak(path: Path) -> float:
    """A cached sound's exact peak, read by the disk cache as a hit reads it.

    Returns:
        The peak.

    Raises:
        ValueError: The file is not a good cached sound.

    """
    with wave.open(str(path), 'rb') as wav:
        sample_rate, frame_count = wav.getframerate(), wav.getnframes()
    cache = DiskSoundCache(directory=path.parents[1], limit_bytes=DISK_CACHE_LIMIT_BYTES)
    cached = cache.read(identity_key=path.stem, sample_rate=sample_rate, frame_count=frame_count)
    if cached is None:
        msg = f'{path} is not a good cached sound'
        raise ValueError(msg)
    return cached.peak


def test_no_shipped_sound_peaks_above_full_scale(tmp_path, monkeypatch):
    """Fill every game's sounds into an empty cache root; no file's peak is above full scale."""
    monkeypatch.setenv(SOUND_CACHE_ROOT_VARIABLE, str(tmp_path))

    status = command.main(['sound-cache-fill', '--project-root', str(REPOSITORY_ROOT)])

    assert status == ExitCode.SUCCESS
    files = sorted(tmp_path.rglob(f'*{SOUND_SUFFIX}'))
    # The engine's own sounds are kept once, in the engine folder, for every game (a fill that
    # measured nothing fails); a game's folder holds only its own sounds, so a game with none has
    # no folder (plans/2026-12-03-engine-sound-cache.md)
    engine_files = [path for path in files if path.relative_to(tmp_path).parts[0] == 'engine']
    assert len(engine_files) == len(engine_sound_requests())
    game_folders = {path.relative_to(tmp_path).parts[0] for path in files} - {'engine'}
    assert len(game_folders) <= len(_project_games())
    clipping = {
        str(path.relative_to(tmp_path)): peak
        for path in files
        if (peak := _peak(path)) > FULL_SCALE
    }
    assert clipping == {}


# The rates a mixer may run at: pygame's and SDL's usual ones, the engine's (44,100 Hz) among them
MIXER_RATES = (22050, 32000, 44100, 48000)


@pytest.mark.parametrize('rate', MIXER_RATES)
def test_the_engines_own_sounds_stay_within_full_scale_at_every_mixer_rate(rate):
    """The CRT power-on's sounds compile at whatever rate the mixer runs: none may clip at any.

    The static's band-passed white noise overshot at 22,050 and 32,000 Hz (peaks 1.19 and 1.09,
    2026-11-29), where its level fitted at 44,100 Hz.
    """
    start_mixer(frequency=rate, channels=2)
    try:
        audio = AudioEngine(partition=ChannelPartition(live=(), library=(), legacy_count=0))
        power_on = {
            crt_sound.name: crt_sound
            for background in BackgroundPattern
            for crt_sound in crt_sound_schedule(background=background)
        }
        peaks = {
            name: audio.engine_sound(
                crt_sound.instrument, pitch=crt_sound.pitch, length=crt_sound.length
            ).peak
            for name, crt_sound in power_on.items()
        }
        audio.close(wait_seconds=0.0)
    finally:
        stop_mixer()

    assert peaks
    assert {name: peak for name, peak in peaks.items() if peak > FULL_SCALE} == {}
