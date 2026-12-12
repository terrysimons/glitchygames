"""Reference figures of the engine's own sounds, recorded per audio render version.

The engine's own sounds are kept once for every game (plans/2026-12-03-engine-sound-cache.md),
keyed by ``AUDIO_RENDER_VERSION``: a render change without a version bump would serve the old
render to every game. tests/audio/test_engine_sound_renders.py compares each engine sound's
figures (per block of ``BLOCK_SAMPLES``, its peak and RMS) at every guarded mixer rate with the
current render version's recorded ones, and fails on a difference. ``record`` adds a render
version's figures and refuses to change a version already recorded, so a changed render can only
be recorded under a new version (the owner's choice A, 2026-12-03).

Figures are measured on the int16 samples (what games hear, and what the disk cache keeps), so
the tolerance is two quantization steps: a last-bit float difference between platforms may move
one sample by a step, while a change a listener could hear moves a figure far past two.

Record a new version's figures (after bumping ``AUDIO_RENDER_VERSION``) from the repository root:
``uv run python -m glitchygames.testing.engine_sound_renders``.
"""

from __future__ import annotations

import argparse
import math
import sys
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING, Final

import numpy as np
import pygame
import tomlkit

from glitchygames.audio.engine import AudioEngine
from glitchygames.audio.engine_sounds import engine_sound_requests
from glitchygames.audio.library import CacheMode
from glitchygames.audio.spec import AUDIO_RENDER_VERSION
from glitchygames.audio.voices import ChannelPartition
from glitchygames.checks import required

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

# Per sound name, per block: (peak, RMS), in full-scale units
type Figures = dict[str, list[tuple[float, float]]]

# The rates a mixer may run at: pygame's and SDL's usual ones, the engine's (44,100 Hz) among them
GUARDED_SAMPLE_RATES: Final[tuple[int, ...]] = (22050, 32000, 44100, 48000)
BLOCK_SAMPLES: Final[int] = 1024
# int16 full scale, so a figure is in full-scale units
INT16_FULL_SCALE: Final[float] = 32768.0
# Two quantization steps (see the module docstring)
TOLERANCE: Final[float] = 2 / INT16_FULL_SCALE
RECORD_PATH: Final[str] = 'tests/audio/fixtures/engine_sound_renders.toml'
RECORD_COMMAND: Final[str] = 'uv run python -m glitchygames.testing.engine_sound_renders'


def engine_sound_figures(*, audio: AudioEngine) -> Figures:
    """Measure every engine-owned sound as ``audio`` compiles it (at its mixer's rate).

    Args:
        audio: An audio engine over the running mixer.

    Returns:
        Each sound's figures, by name.
    """
    figures: Figures = {}
    for request in engine_sound_requests():
        sound = audio.engine_sound(request.instrument, pitch=request.pitch, length=request.length)
        samples = required(sound.samples_int16, what=f'the compiled samples of {request.name}')
        figures[request.name] = _block_figures(samples=samples)
    return figures


def _block_figures(*, samples: np.ndarray) -> list[tuple[float, float]]:
    """Return each block's peak and RMS, in full-scale units.

    Returns:
        One (peak, RMS) per block, the last block as long as what is left.
    """
    scaled = samples.astype(np.float64) / INT16_FULL_SCALE
    blocks: list[tuple[float, float]] = []
    for start in range(0, len(scaled), BLOCK_SAMPLES):
        block = scaled[start : start + BLOCK_SAMPLES]
        blocks.append((float(np.max(np.abs(block))), math.sqrt(float(np.mean(block * block)))))
    return blocks


def figure_differences(*, actual: Figures, recorded: Figures) -> list[str]:
    """Describe where ``actual`` differs from ``recorded`` by more than ``TOLERANCE``.

    Returns:
        One line per difference; empty when they match.
    """
    differences = [
        f'{name}: {"not recorded" if name in actual else "not rendered"}'
        for name in sorted(actual.keys() ^ recorded.keys())
    ]
    for name in sorted(actual.keys() & recorded.keys()):
        if len(actual[name]) != len(recorded[name]):
            differences.append(
                f'{name}: {len(actual[name])} blocks, {len(recorded[name])} recorded'
            )
            continue
        for index, (now, then) in enumerate(zip(actual[name], recorded[name], strict=True)):
            if any(abs(value - old) > TOLERANCE for value, old in zip(now, then, strict=True)):
                differences.append(f'{name} block {index}: (peak, RMS) {now}, recorded {then}')
    return differences


def read_recorded(*, path: Path, render_version: int) -> dict[int, Figures] | None:
    """Read one render version's recorded figures.

    Returns:
        The figures by mixer rate, or None when the version is not recorded.
    """
    data = tomllib.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    version = data.get(str(render_version))
    if version is None:
        return None
    return {
        int(rate): {
            name: [(float(peak), float(rms)) for peak, rms in blocks]
            for name, blocks in sounds.items()
        }
        for rate, sounds in version.items()
    }


def record(*, path: Path, render_version: int, figures_by_rate: Mapping[int, Figures]) -> None:
    """Add one render version's figures to the file, keeping the versions already there.

    Args:
        path: The figures file (made when missing).
        render_version: The version the figures are of.
        figures_by_rate: The figures, by mixer rate.

    Raises:
        ValueError: The version is already recorded: a changed render needs a new version.
    """
    document = (
        tomlkit.parse(path.read_text(encoding='utf-8')) if path.exists() else tomlkit.document()
    )
    if str(render_version) in document:
        message = (
            f'render version {render_version} is already recorded in {path}: a changed render '
            'needs a new AUDIO_RENDER_VERSION'
        )
        raise ValueError(message)
    version = tomlkit.table(is_super_table=True)
    for rate, figures in sorted(figures_by_rate.items()):
        sounds = tomlkit.table()
        for name, blocks in sorted(figures.items()):
            sounds[name] = [[peak, rms] for peak, rms in blocks]
        version[str(rate)] = sounds
    document[str(render_version)] = version
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(tomlkit.dumps(document), encoding='utf-8')


def _figures_at(*, rate: int) -> Figures:
    """Measure the engine's sounds with a mixer opened at ``rate``, closed after.

    Returns:
        The figures.
    """
    pygame.mixer.quit()
    pygame.mixer.init(frequency=rate, size=-16, channels=2, buffer=512)
    try:
        audio = AudioEngine(
            partition=ChannelPartition(live=(), library=(), legacy_count=0), cache=CacheMode.RAM
        )
        figures = engine_sound_figures(audio=audio)
        audio.close(wait_seconds=0.0)
    finally:
        # SDL_mixer keeps a channel reservation across a restart: give it back first
        pygame.mixer.set_reserved(0)
        pygame.mixer.quit()
    return figures


def main(argv: Sequence[str] | None = None) -> int:
    """Record the current render version's figures at every guarded rate.

    Returns:
        0 once recorded.
    """
    parser = argparse.ArgumentParser(
        description="Record the engine's own sounds' reference figures for this render version."
    )
    parser.add_argument('--path', type=Path, default=Path(RECORD_PATH), help='the figures file')
    arguments = parser.parse_args(argv)
    figures_by_rate = {rate: _figures_at(rate=rate) for rate in GUARDED_SAMPLE_RATES}
    record(
        path=arguments.path, render_version=AUDIO_RENDER_VERSION, figures_by_rate=figures_by_rate
    )
    sys.stdout.write(f'Recorded render version {AUDIO_RENDER_VERSION} in {arguments.path}\n')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
