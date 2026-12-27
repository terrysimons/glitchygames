"""When SDL_mixer's mixer thread runs relative to the game: the steal's ordering on the device.

Impl spec 7.1's question (risk R4), measured through SDL's disk audio driver with
tests/audio/channel_fade_probe.py and tests/audio/channel_fade_analysis.py: does ``Channel.play``
straight after ``Channel.fadeout(10)`` cut the fade, and does the voice table's one-frame wait
put the stealer after the fade? Both answers depend on real-time scheduling: whether ``fadeout``
and ``play`` land in the same 512-frame mixer chunk, and whether a frame's wait (16.7 ms) spans a
chunk (11.6 ms). Under heavy load (xdist beside the native run, a one-CPU CI) those relations can
flip, so the tests run only under ``--benchmark-only`` (ruling R44; as
tests/benchmarks/test_logging_cost.py, ``nox -s performance-test``) and are skipped otherwise.
What holds under any load (where levels change, the plateaus, the unmet smoothness criterion)
stays in the normal suite, tests/audio/test_channel_fades.py.

Each test reports every trial, whether or not it passes (printed, and written to
``test-results/channel-fade-<case>.md`` by ``write_trial_report``), so a flaky run can be
diagnosed afterwards by how close the relations came to flipping; a test that fails anywhere
after the recording is made also keeps it in ``test-results/channel-fade-failed/``
(``recording_kept_on_failure``).

Measured 2026-11-02 (pygame-ce 2.5.8, SDL 2.32.10, SDL_mixer 2.8.2): ``play`` at once replaces
the fading sound at the next chunk (worst step 10.3 times the tone's own), so the voice table
keeps its one-frame delayed play; with the wait, the stealer starts after the fade's first chunk.
Re-measured 2026-12-27 (same versions, pinned in uv.lock; tests/audio/measure_steal_cases.py): a
bare ``play`` after ``fadeout(10)``, with no stop, replaced the fading sound at the next chunk in
all 30 trials of 5 recordings (the worst step 10.5 times the tone's own), so the finding holds
(``test_a_bare_play_after_fadeout_replaces_the_fading_sound``).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
import pytest

from tests.audio.channel_fade_analysis import (
    ABSENT_LEVEL,
    DISCONTINUITY_THRESHOLD,
    MINIMUM_DELAYED_STEAL_TRIALS,
    action_chunk,
    check_steal_immediate_trials,
    chunk_levels,
    delayed_steal_trials,
    recording_directory,
    recording_kept_on_failure,
    recording_path,
    shared_recording,
    trial_chunks,
    trial_report_path,
    worst_step_ratio,
    write_trial_report,
)
from tests.audio.channel_fade_probe import (
    STEAL_BARE_PLAY,
    STEAL_DELAYED,
    STEAL_IMMEDIATE,
    STEALER_TONE_HZ,
    STOLEN_TONE_HZ,
    TRIAL_COUNT,
)

if TYPE_CHECKING:
    from pathlib import Path

SKIP_REASON = 'depends on real-time scheduling of the mixer thread: run with --benchmark-only'


def benchmark_recording_directory(*, request, tmp_path_factory) -> Path:
    """The run's shared recordings directory, or skip outside ``--benchmark-only``.

    Returns:
        The directory (``recording_directory``).
    """
    if not request.config.getoption('benchmark_only'):
        pytest.skip(SKIP_REASON)
    return recording_directory(tmp_path_factory.getbasetemp())


def recorded(case: str, *, directory: Path, benchmark) -> np.ndarray:
    """Record a case under the benchmark (once for the run).

    Returns:
        The recording's left channel.
    """
    return benchmark.pedantic(shared_recording, args=(case, directory), rounds=1, iterations=1)


def report_every_trial(samples: np.ndarray, *, case: str, request, capsys) -> None:
    """Write the case's per-trial report and print it, before the test asserts anything."""
    path, text = write_trial_report(samples, case=case)
    terminal = request.config.pluginmanager.get_plugin('terminalreporter')
    with capsys.disabled():
        terminal.write_line(f'\n{text}\n(written to {path})')


@pytest.mark.expected_log(
    'ERROR', 'tests.audio.channel_fade_analysis', 'the stealer arrived', count=None
)
def test_fadeout_then_play_at_once_cuts_the_stolen_voice(
    benchmark, request, tmp_path_factory, capsys
):
    """A steal started at once cuts the stolen voice, and the stealer takes over on time.

    In every trial the stolen tone is gone from the chunk where it leaves full level and stays gone
    (no fade tail), and the stealer arrives in that chunk or the next one and keeps sounding
    (``steal_stealer_arrival_offset``); the switch steps far above the metric. At least
    ``MINIMUM_ON_TIME_STEAL_TRIALS`` (4 of 6) must have the stealer in the action chunk itself, so
    a steal that is always a chunk late (a delay that came back) fails, and each trial whose
    stealer came a chunk late is logged at ERROR level (``check_steal_immediate_trials``), so the
    run's output shows how often the mute window happens. How many trials log varies from run to
    run, so the test declares ``count=None``.

    The 2026-11-02 measurements, taken before #422 (``play`` on a channel straight after its
    ``fadeout(10)`` replaces the fading sound at the next chunk), are what the voice table's
    one-frame delayed play (src/glitchygames/audio/voices.py) rests on; this recording does not
    repeat them, but ``test_a_bare_play_after_fadeout_replaces_the_fading_sound`` below does
    (2026-12-27: a bare ``play`` after ``fadeout(10)`` still replaces the fading sound at the next
    chunk, in 30 of 30 trials), which answers impl spec 7.1's question.

    The probe starts the stealer with ``start_at_gains`` (since #422: stop, mute, play, gains), so
    the stop cuts the stolen voice by itself: this recording shows that stop-then-play cuts it, not
    what a bare ``play`` after ``fadeout(10)`` does (that rests on the 2026-11-02 measurements and
    on ``start_at_gains``' docstring). The action chunk may be silent in both tones: a mixer chunk
    mixed anywhere between the start's stop and its gains plays the stealer muted, and the stealer
    then arrives one chunk later (CircleCI jobs 8845 and 8978, 2026-12-19 and 2026-12-22;
    bugs/2026-12-22-the-steal-benchmark-met-the-start-mute-window.md).
    """
    directory = benchmark_recording_directory(request=request, tmp_path_factory=tmp_path_factory)
    recording = recording_path(STEAL_IMMEDIATE, directory=directory)

    with recording_kept_on_failure(recording, case=STEAL_IMMEDIATE):
        samples = recorded(STEAL_IMMEDIATE, directory=directory, benchmark=benchmark)
        report_every_trial(samples, case=STEAL_IMMEDIATE, request=request, capsys=capsys)
        stolen = chunk_levels(samples, frequency=STOLEN_TONE_HZ)
        stealer = chunk_levels(samples, frequency=STEALER_TONE_HZ)
        recorded_trials = trial_chunks(samples, case=STEAL_IMMEDIATE)

        assert trial_report_path(case=STEAL_IMMEDIATE).is_file()
        assert len(recorded_trials) == TRIAL_COUNT
        check_steal_immediate_trials(
            stolen=stolen, stealer=stealer, recorded_trials=recorded_trials, case=STEAL_IMMEDIATE
        )
        assert worst_step_ratio(samples, case=STEAL_IMMEDIATE) > DISCONTINUITY_THRESHOLD


def test_a_bare_play_after_fadeout_replaces_the_fading_sound(
    benchmark, request, tmp_path_factory, capsys
):
    """Impl spec 7.1's open question, without the stop: a bare ``play`` after ``fadeout(10)``.

    ``STEAL_IMMEDIATE`` starts the stealer with ``start_at_gains``, whose stop cuts the voice by
    itself, so it no longer measures the call the 2026-11-02 finding was about. This case makes
    exactly ``Channel.fadeout(10)`` then ``Channel.play`` (no stop, no mute, no gains): in every
    trial the chunk where the stolen tone leaves full level already holds the stealer, the stolen
    tone's fade tail sounds in no later chunk of the trial, and the switch steps far above the
    metric. A play on a fading channel therefore still replaces the fade, and the voice table's
    one-frame delayed play (src/glitchygames/audio/voices.py) is still what lets the fade sound.

    The recording cannot tell a bare ``play`` from stop-then-play: that the probe's call is bare
    rests on reading its ``steal-bare-play`` branch (``act`` in tests/audio/channel_fade_probe.py:
    ``fadeout(10)`` then ``channel.play``, no ``start``, which is the stop-mute-play-gains call).
    """
    directory = benchmark_recording_directory(request=request, tmp_path_factory=tmp_path_factory)
    recording = recording_path(STEAL_BARE_PLAY, directory=directory)

    with recording_kept_on_failure(recording, case=STEAL_BARE_PLAY):
        samples = recorded(STEAL_BARE_PLAY, directory=directory, benchmark=benchmark)
        report_every_trial(samples, case=STEAL_BARE_PLAY, request=request, capsys=capsys)
        stolen = chunk_levels(samples, frequency=STOLEN_TONE_HZ)
        stealer = chunk_levels(samples, frequency=STEALER_TONE_HZ)
        recorded_trials = trial_chunks(samples, case=STEAL_BARE_PLAY)

        assert trial_report_path(case=STEAL_BARE_PLAY).is_file()
        assert len(recorded_trials) == TRIAL_COUNT
        for chunks in recorded_trials:
            first_changed = action_chunk(stolen, chunks)
            assert stolen[first_changed] <= ABSENT_LEVEL
            assert stealer[first_changed] > ABSENT_LEVEL
            assert not np.any(stolen[first_changed + 1 : chunks.stop] > ABSENT_LEVEL)
        assert worst_step_ratio(samples, case=STEAL_BARE_PLAY) > DISCONTINUITY_THRESHOLD


def test_a_delayed_steal_starts_the_stealer_after_the_fades_first_chunk(
    benchmark, request, tmp_path_factory, capsys
):
    """The voice table's delayed play: the stealer starts only after the fade's first chunk.

    In most trials the first chunk below the stolen tone's full level (a plateau of the 10 ms
    fade, or the halt) holds no stealer: a late mixer thread can put both calls before one chunk
    in a trial, which one late wake-up must not fail, while a delay that stopped working shows in
    all of them. In every trial the stealer sounds from that chunk on.
    """
    directory = benchmark_recording_directory(request=request, tmp_path_factory=tmp_path_factory)
    recording = recording_path(STEAL_DELAYED, directory=directory)

    with recording_kept_on_failure(recording, case=STEAL_DELAYED):
        samples = recorded(STEAL_DELAYED, directory=directory, benchmark=benchmark)
        report_every_trial(samples, case=STEAL_DELAYED, request=request, capsys=capsys)
        stolen = chunk_levels(samples, frequency=STOLEN_TONE_HZ)
        stealer = chunk_levels(samples, frequency=STEALER_TONE_HZ)
        recorded_trials = trial_chunks(samples, case=STEAL_DELAYED)

        assert trial_report_path(case=STEAL_DELAYED).is_file()
        assert len(recorded_trials) == TRIAL_COUNT
        for chunks in recorded_trials:
            first_changed = action_chunk(stolen, chunks)
            assert np.any(stealer[first_changed : chunks.stop] > ABSENT_LEVEL)
        delayed = delayed_steal_trials(
            stolen=stolen, stealer=stealer, recorded_trials=recorded_trials
        )
        assert delayed >= MINIMUM_DELAYED_STEAL_TRIALS
