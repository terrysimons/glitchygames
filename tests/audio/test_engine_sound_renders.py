"""The reference-render guard: a render change fails until AUDIO_RENDER_VERSION is bumped.

The engine's own sounds are kept once for every game (plans/2026-12-03-engine-sound-cache.md),
so a render change without a version bump would reach every game: their figures (per block,
peak and RMS) are recorded per render version (glitchygames/testing/engine_sound_renders.py),
and the recorder refuses to change a recorded version.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pygame
import pytest

from glitchygames.audio.engine import AudioEngine
from glitchygames.audio.engine_sounds import engine_sound_requests
from glitchygames.audio.library import CacheMode
from glitchygames.audio.spec import AUDIO_RENDER_VERSION
from glitchygames.audio.voices import ChannelPartition
from glitchygames.process import OutputCapture, run_command
from glitchygames.testing import engine_sound_renders
from glitchygames.testing.engine_sound_renders import (
    GUARDED_SAMPLE_RATES,
    RECORD_COMMAND,
    engine_sound_figures,
    figure_differences,
    read_recorded,
    record,
)
from tests.audio.library_support import start_mixer, stop_mixer

# Long enough for four mixer starts and compiles on a busy machine
CHILD_TIMEOUT_SECONDS = 120.0
FIXTURE = Path(__file__).parent / 'fixtures' / 'engine_sound_renders.toml'
# Changes a listener could hear: 0.1 dB louder; 5 cents sharp
PLANTED_GAIN = 10 ** (0.1 / 20)
PLANTED_CENTS = 5


def _figures_at(rate: int):
    """Measure the engine's sounds compiled with the mixer at ``rate``.

    Returns:
        The figures.
    """
    start_mixer(frequency=rate, channels=2)
    try:
        audio = AudioEngine(
            partition=ChannelPartition(live=(), library=(), legacy_count=0), cache=CacheMode.RAM
        )
        figures = engine_sound_figures(audio=audio)
        audio.close(wait_seconds=0.0)
    finally:
        stop_mixer()
    return figures


@pytest.mark.parametrize('rate', GUARDED_SAMPLE_RATES)
def test_the_engine_sounds_render_as_recorded_for_this_render_version(rate):
    """Every engine sound at every guarded rate matches this render version's figures."""
    recorded = read_recorded(path=FIXTURE, render_version=AUDIO_RENDER_VERSION)
    assert recorded is not None, (
        f'no figures for render version {AUDIO_RENDER_VERSION}: a render changed, so bump '
        f'AUDIO_RENDER_VERSION and record its figures ({RECORD_COMMAND})'
    )

    assert figure_differences(actual=_figures_at(rate), recorded=recorded[rate]) == []


def test_a_planted_render_change_fails_the_guard():
    """Figures of renders 0.1 dB louder fall outside the tolerance of the recorded ones."""
    recorded = _figures_at(44100)
    louder = {
        name: [(peak * PLANTED_GAIN, rms * PLANTED_GAIN) for peak, rms in blocks]
        for name, blocks in recorded.items()
    }

    assert figure_differences(actual=louder, recorded=recorded) != []


def test_every_pitched_engine_sound_is_caught_slightly_sharp(mocker):
    """Each pitched engine sound 5 cents sharp, at the same level, is outside the tolerance.

    A listener can hear a few cents; the guard must see it in every pitched sound, not only in
    some. Peak and RMS see it today through each sound's envelope and how its cycles fall across
    the blocks (all four guarded rates were probed, 2026-12-04); a new engine sound they cannot
    see fails here, asking for a pitch-sensitive figure. The engine's sounds give their pitch in
    hertz, so the change is made to each request's pitch.
    """
    in_tune = _figures_at(44100)
    sharp_requests = tuple(
        request
        if request.pitch is None
        else request.model_copy(update={'pitch': request.pitch * 2 ** (PLANTED_CENTS / 1200)})
        for request in engine_sound_requests()
    )
    mocker.patch.object(engine_sound_renders, 'engine_sound_requests', return_value=sharp_requests)
    sharp = _figures_at(44100)

    caught = {
        line.split(' ')[0].removesuffix(':')
        for line in figure_differences(actual=sharp, recorded=in_tune)
    }
    pitched = {request.name for request in engine_sound_requests() if request.pitch is not None}
    assert pitched
    assert pitched <= caught, f'not caught 5 cents sharp: {sorted(pitched - caught)}'


def test_the_recorder_adds_a_new_version(tmp_path):
    """A version not yet recorded is added; the versions already there stay as they were."""
    path = tmp_path / 'renders.toml'
    first = {44100: {'tone': [(0.5, 0.25)]}}
    second = {44100: {'tone': [(0.75, 0.5)]}}

    record(path=path, render_version=1, figures_by_rate=first)
    record(path=path, render_version=2, figures_by_rate=second)

    assert read_recorded(path=path, render_version=1) == first
    assert read_recorded(path=path, render_version=2) == second
    assert read_recorded(path=path, render_version=3) is None


def test_the_recorder_refuses_a_recorded_version(tmp_path):
    """A changed render is recorded under a new version, never over a recorded one."""
    path = tmp_path / 'renders.toml'
    record(path=path, render_version=1, figures_by_rate={44100: {'tone': [(0.5, 0.25)]}})
    before = path.read_text(encoding='utf-8')

    with pytest.raises(ValueError, match='render version 1 is already recorded'):
        record(path=path, render_version=1, figures_by_rate={44100: {'tone': [(0.9, 0.1)]}})

    assert path.read_text(encoding='utf-8') == before


def test_the_record_command_records_this_render_version(tmp_path):
    """``python -m`` records the current version's figures at every guarded rate."""
    path = tmp_path / 'renders.toml'

    # A child process, as test_text_metrics.py's: the documented command, run as a module
    result = run_command(
        command=[sys.executable, '-m', engine_sound_renders.__name__, '--path', str(path)],
        environment={**os.environ, 'PYGAME_HIDE_SUPPORT_PROMPT': '1'},
        timeout_seconds=CHILD_TIMEOUT_SECONDS,
        capture_output=OutputCapture.APART,
    )

    assert result.returncode == 0, result.stderr
    assert f'Recorded render version {AUDIO_RENDER_VERSION}' in result.stdout
    recorded = read_recorded(path=path, render_version=AUDIO_RENDER_VERSION)
    assert recorded is not None
    assert set(recorded) == set(GUARDED_SAMPLE_RATES)


def test_the_record_command_in_process_records_at_every_guarded_rate(tmp_path, capsys):
    """main() opens the mixer at each guarded rate, records, says where, and leaves it closed."""
    path = tmp_path / 'renders.toml'

    assert engine_sound_renders.main(['--path', str(path)]) == 0

    assert capsys.readouterr().out == (
        f'Recorded render version {AUDIO_RENDER_VERSION} in {path}\n'
    )
    recorded = read_recorded(path=path, render_version=AUDIO_RENDER_VERSION)
    assert recorded is not None
    assert set(recorded) == set(GUARDED_SAMPLE_RATES)
    assert pygame.mixer.get_init() is None


def test_differences_name_missing_sounds_and_changed_lengths():
    """A sound only on one side, or with another number of blocks, is a difference."""
    recorded = {'kept': [(0.5, 0.25)], 'dropped': [(0.1, 0.05)]}
    actual = {'kept': [(0.5, 0.25), (0.2, 0.1)], 'added': [(0.3, 0.2)]}

    assert figure_differences(actual=actual, recorded=recorded) == [
        'added: not recorded',
        'dropped: not rendered',
        'kept: 2 blocks, 1 recorded',
    ]
