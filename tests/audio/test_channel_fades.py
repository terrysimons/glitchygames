"""SDL_mixer's channel fades, recorded through SDL's disk audio driver (M1's verification).

The implementation spec leaves three channel behaviours open until they are measured: whether
``Channel.play`` straight after ``Channel.fadeout(10)`` on the same channel cuts the steal's fade
(impl spec 7.1, risk R4), whether a bus or volume fade stepped once per frame over 50 ms steps
audibly (7.2, risk R5), and what the CRT skip's ``Channel.fadeout(20)`` does on the device
(10.1, AUD-CRT-003). Each is played by tests/audio/channel_fade_probe.py in a child process on
the disk driver (as scripts/audio_glitch_probe.py's ``dsp`` mode records), and the recording is
measured here with feature spec 16.1's discontinuity metric: the largest sample-to-sample step,
relative to the largest step of the tones themselves. At or below 1 the change is smooth.

What the recordings show (2026-11-02, pygame-ce 2.5.8, SDL 2.32.10, SDL_mixer 2.8.2): SDL_mixer
changes a channel's level only between mixer chunks (512 frames, 11.6 ms). A fade of 10 or
20 ms is at most one or two plateaus and then a halt, a per-frame gain step is a step at the
next chunk, and ``Channel.play`` on a fading channel replaces the fading sound at the next chunk
(the fade is never heard). None of them meets the metric; the criteria that are not met are
strict xfails below, so a mixer that starts ramping inside a chunk shows up as an XPASS.

The recordings are real time (the disk driver sleeps a buffer's length per chunk), but the probe
keeps its own time in mixer chunks (``device_clock.DeviceClock``), so a loaded machine that
starves the driver slows a recording and never shortens it. Nothing here asserts on time: only
on the recorded samples, with several trials per recording so a result never rests on one phase
of the tone, and only what holds however the machine is loaded
(where a level changes, which levels a fade passes through, how many plateaus a fade has). What
depends on when the mixer thread runs (whether ``play`` lands in the fading chunk, whether a
frame's wait spans a chunk) is in tests/benchmarks/test_channel_fade_relations.py, run only under
``--benchmark-only`` (ruling R44). Each recording is made once per run, shared by the xdist
workers (tests/audio/channel_fade_analysis.py).
"""

from __future__ import annotations

import itertools
import logging
import os
import re
from typing import TYPE_CHECKING

import numpy as np
import pytest
from pydantic import BaseModel, ConfigDict

from glitchygames.audio.diagnostics import (
    DEFAULT_BUFFER_SAMPLES,
    DEFAULT_SAMPLE_RATE,
    find_discontinuities,
)
from glitchygames.audio.voices import constant_power_gains
from tests.audio.channel_fade_analysis import (
    ABSENT_LEVEL,
    BUS_FADE_GAINS,
    DISCONTINUITY_THRESHOLD,
    INT16_SCALE,
    LEVEL_TOLERANCE,
    MAXIMUM_CRT_FADE_PLATEAUS,
    MINIMUM_DELAYED_STEAL_TRIALS,
    MINIMUM_ON_TIME_STEAL_TRIALS,
    ProbeRun,
    action_chunk,
    check_no_chunk_louder_than_its_gains,
    check_on_the_chunk_grid,
    check_steal_immediate_trials,
    chunk_levels,
    delayed_steal_trials,
    levels_after_the_action,
    onset_tone,
    read_recording,
    record,
    record_attempt,
    recording_directory,
    recording_kept_on_failure,
    recording_path,
    run_probe,
    shared_recording,
    steal_cut_the_stolen_voice,
    trial_chunks,
    trial_report_path,
    trial_report_rows,
    worst_step_ratio,
    write_trial_report,
)
from tests.audio.channel_fade_probe import (
    BUS_FADE,
    CRT_SKIP,
    STALLED_START,
    STEAL_DELAYED,
    STEAL_IMMEDIATE,
    STEALER_TONE_HZ,
    STOLEN_TONE_HZ,
    TRIAL_COUNT,
    own_largest_step,
    tone,
    tones_for,
)

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture(scope='module')
def shared_recordings_directory(tmp_path_factory):
    """The directory this run's workers share for the recordings (``recording_directory``).

    Returns:
        The directory; a case's recording is ``<case>.raw`` in it once made.
    """
    return recording_directory(tmp_path_factory.getbasetemp())


@pytest.fixture(scope='module')
def recordings(shared_recordings_directory):
    """Each case's recording, made once for the run (a few seconds each).

    Returns:
        A function from a case to its left channel.
    """
    directory = shared_recordings_directory
    made: dict[str, np.ndarray] = {}

    def recording(case: str) -> np.ndarray:
        if case not in made:
            made[case] = shared_recording(case, directory)
        return made[case]

    return recording


@pytest.mark.parametrize('case', [STEAL_IMMEDIATE, STEAL_DELAYED, BUS_FADE, CRT_SKIP])
def test_the_mixer_changes_a_channels_level_only_between_chunks(
    recordings, shared_recordings_directory, case
):
    """Every step the recording shows falls on a mixer chunk boundary.

    The file starts on a chunk boundary, so a step between samples k - 1 and k is at a boundary
    when k is a multiple of the chunk length (diagnostics' second-difference spikes are centred
    on k - 1 and k). Not every trial steps above the tones' own largest step: a cut that lands
    near a zero crossing of the tone is smaller (seen in the native run: 4 of 6 trials), so the
    test asks for at least one step and checks where every step falls.
    """
    samples = recordings(case)
    steps = np.flatnonzero(np.abs(np.diff(samples)) > own_largest_step(case)) + 1

    assert steps.size > 0
    assert find_discontinuities(samples)
    # Names every off-grid position and keeps the recording under test-results/ when one is off
    check_on_the_chunk_grid(
        samples, case=case, recording=recording_path(case, directory=shared_recordings_directory)
    )


@pytest.mark.parametrize('case', [STEAL_IMMEDIATE, STEAL_DELAYED, BUS_FADE, CRT_SKIP])
def test_every_recording_is_whole_mixer_chunks(recordings, case):
    """The disk driver writes whole chunks from the file's start, so a recording is whole chunks.

    Every check of where a level changes counts chunks from the file's start; a lost or repeated
    part of a chunk would shift every later sample off the grid and fail them for the recording's
    sake, not the mixer's (bugs/2026-11-24-channel-fade-step-off-a-chunk-boundary-on-windows.md).
    """
    assert recordings(case).size % DEFAULT_BUFFER_SAMPLES == 0


@pytest.mark.parametrize('case', [STEAL_IMMEDIATE, STEAL_DELAYED, BUS_FADE, CRT_SKIP])
def test_no_chunk_of_a_recording_is_louder_than_its_tones_gains(
    recordings, shared_recordings_directory, case
):
    """Every tone plays centered at full volume, so no chunk passes a centered tone's full level.

    The invariant of starting a channel at its gains (``start_at_gains``): however late the probe
    or the mixer thread runs, a chunk mixed between the play and the gains is silent, never at the
    gain 1.0 a play leaves (CircleCI job 8588's bus fade:
    bugs/2026-11-24-channel-fade-step-off-a-chunk-boundary-on-windows.md).
    """
    check_no_chunk_louder_than_its_gains(
        recordings(case),
        case=case,
        recording=recording_path(case, directory=shared_recordings_directory),
    )


def test_a_start_stalled_on_a_channel_still_fading_is_never_louder_than_its_gains(tmp_path):
    """A fade running on the channel cannot reach a stalled start's mute (``start_at_gains``).

    SDL_mixer writes a fading channel's volume at every chunk the fade mixes and puts the level
    before the fade back when it ends, so a mute set while a fade runs is undone and the new tone
    plays at up to full volume on both sides, 1.414 of its centered gains. The probe starts a tone
    on a channel that has just begun a 500 ms fadeout and holds the thread 30 ms after the
    start's mute and after its play (``channel_fade_probe.record_stalled_start``), as a loaded
    machine does. The stop before the mute ends the fade, so no chunk may pass the gains
    (bugs/2026-11-24-channel-fade-step-off-a-chunk-boundary-on-windows.md).
    """
    recording = tmp_path / f'{STALLED_START}.raw'

    child_failure = record_attempt(STALLED_START, partial=recording)

    assert child_failure is None, child_failure
    samples = read_recording(recording)
    # Positive precondition: the started tone sounded at its full centered level
    assert chunk_levels(samples, frequency=STEALER_TONE_HZ).max() > 1.0 - LEVEL_TOLERANCE
    check_no_chunk_louder_than_its_gains(samples, case=STALLED_START, recording=recording)


@pytest.mark.xfail(
    strict=True,
    reason=(
        'Impl spec 7.1 [Open] (risk R4): SDL_mixer applies a fade per 512-frame chunk, so a '
        "10 ms steal fade is a plateau or a halt, never a ramp; the delay doesn't make it smooth. "
        'Fallback: engine-rendered fade tails (risk R5), the owner decides'
    ),
)
def test_a_steal_with_the_one_frame_delay_has_no_step_above_threshold(recordings):
    """Feature spec 16.1's criterion on a steal (the delayed path): not met by SDL_mixer."""
    samples = recordings(STEAL_DELAYED)

    assert worst_step_ratio(samples, case=STEAL_DELAYED) <= DISCONTINUITY_THRESHOLD


def test_a_bus_fade_reaches_the_channel_as_per_chunk_gain_steps(recordings):
    """Impl spec 7.2: a 50 ms fade applied once per frame is three gain steps of a third.

    Each chunk after the fade begins plays at one of the frame gains (1, 2/3, 1/3, 0), never in
    between: the mixer applies ``Channel.set_volume`` from the next chunk, whole.
    """
    samples = recordings(BUS_FADE)
    levels = chunk_levels(samples)
    recorded_trials = trial_chunks(samples, case=BUS_FADE)

    assert len(recorded_trials) == TRIAL_COUNT
    for chunks in recorded_trials:
        after = levels_after_the_action(levels, chunks)
        for level in after:
            assert min(abs(level - gain) for gain in BUS_FADE_GAINS) <= LEVEL_TOLERANCE, after


@pytest.mark.xfail(
    strict=True,
    reason=(
        'Impl spec 7.2 [Open] (risk R5): per-frame gain steps reach the channel whole at the '
        "next chunk, about 5x the tone's own largest step on a 440 Hz tone; audible or not is "
        "the owner's listening check. Fallback: rendered fade tails"
    ),
)
def test_a_bus_fade_stepped_per_frame_over_50_ms_has_no_step_above_threshold(recordings):
    """Feature spec 16.1's criterion on a 50 ms bus fade: not met by per-frame steps."""
    samples = recordings(BUS_FADE)

    assert worst_step_ratio(samples, case=BUS_FADE) <= DISCONTINUITY_THRESHOLD


def test_the_crt_skip_fade_on_the_device_is_a_plateau_or_two_then_a_halt(recordings):
    """AUD-CRT-003 on the device: the model in tests/test_crt_power_on_sound.py, confirmed.

    ``Channel.fadeout(20)`` on a 1 kHz tone: after the last full chunk come at most two chunks
    at a lower level, then silence (the channel halted) to the trial's end.
    """
    samples = recordings(CRT_SKIP)
    levels = chunk_levels(samples)
    recorded_trials = trial_chunks(samples, case=CRT_SKIP)

    assert len(recorded_trials) == TRIAL_COUNT
    for chunks in recorded_trials:
        after = levels_after_the_action(levels, chunks)
        plateaus = after[after > LEVEL_TOLERANCE]
        assert plateaus.size <= MAXIMUM_CRT_FADE_PLATEAUS, after
        # Everything after the plateaus is silence: the halt
        assert np.all(after[plateaus.size :] == 0.0), after


@pytest.mark.xfail(
    strict=True,
    reason=(
        'AUD-CRT-003 [Open] (ruling R41): the device steps the 20 ms skip fade per chunk, as '
        "modelled. Pending the owner's listening check; fallback: engine-rendered fade tails"
    ),
)
def test_a_crt_skip_on_the_device_has_no_step_above_threshold(recordings):
    """AUD-CRT-003's "no step above threshold", measured on the device's fade: not met."""
    samples = recordings(CRT_SKIP)

    assert worst_step_ratio(samples, case=CRT_SKIP) <= DISCONTINUITY_THRESHOLD


def test_a_fade_that_halts_within_one_chunk_has_no_level_after_the_action():
    """A trial that never drops below full level has no action chunk to measure from.

    When the mixer thread runs late, a 20 ms fade can elapse between two chunks: the channel
    halts with no plateau (CircleCI macOS, 2026-11-04: 16 chunks at full level, then silence).
    The halt's silence separates the trials, so every chunk of the trial is at full level, and
    none of them is a plateau of the fade.
    """
    levels = np.ones(16)

    assert action_chunk(levels, range(16)) == 16
    assert levels_after_the_action(levels, range(16)).size == 0


# One steal-immediate trial's chunk levels, from the saved recordings of CircleCI jobs 8845
# (trial 1) and 8978 (trial 2): the stolen tone at full level, one silent chunk (the mixer mixed
# a chunk between the start's stop and its gains), then the stealer's second attack chunk
# (0.934) and its full level
LEAKAGE = 0.022
STEAL_TRIAL_CHUNKS = 20
ACTION_CHUNK = 4
# The sustain the check requires, written out so that changing the check's constant fails here (8
# chunks: about 93 ms of the 150 ms the probe lets the stealer play at full level)
REQUIRED_SUSTAIN_CHUNKS = 8
# Trials of TRIAL_COUNT whose stealer must be in the action chunk itself, written out (4 of 6)
REQUIRED_ON_TIME_TRIALS = 4


def steal_trial(
    *,
    stealer_first_chunk: int | None,
    stolen_tail: float = 0.0,
    stolen_tail_chunk: int = ACTION_CHUNK + 1,
    stealer_chunks: int | None = None,
    stealer_first_level: float = 0.934,
) -> tuple[np.ndarray, np.ndarray, range]:
    """The (stolen, stealer, chunks) of one steal-immediate trial with the stealer's arrival set.

    Args:
        stealer_first_chunk: The chunk the stealer first sounds, or None for never.
        stolen_tail: A level the stolen tone keeps after the action chunk (a fade's tail).
        stolen_tail_chunk: The chunk holding that level.
        stealer_chunks: How many chunks the stealer sounds (None: to the trial's end).
        stealer_first_level: The stealer's level in its first chunk.

    Returns:
        The stolen levels, the stealer levels and the trial's chunk range.
    """
    stolen = np.full(STEAL_TRIAL_CHUNKS, LEAKAGE)
    stolen[:ACTION_CHUNK] = 0.998
    stolen[ACTION_CHUNK] = 0.0
    if stolen_tail:
        stolen[stolen_tail_chunk] = stolen_tail
    stealer = np.full(STEAL_TRIAL_CHUNKS, LEAKAGE)
    stealer[ACTION_CHUNK] = 0.0
    if stealer_first_chunk is not None:
        end = STEAL_TRIAL_CHUNKS if stealer_chunks is None else stealer_first_chunk + stealer_chunks
        stealer[stealer_first_chunk:end] = 0.998
        stealer[stealer_first_chunk] = stealer_first_level
    return stolen, stealer, range(STEAL_TRIAL_CHUNKS)


def test_a_steal_whose_stealer_was_muted_for_the_action_chunk_still_cut_the_voice():
    """CircleCI jobs 8845 and 8978: a silent action chunk, then the stealer, is a cut steal.

    ``start_at_gains`` plays the stealer muted from its stop to its gains, so a mixer chunk mixed
    anywhere between them holds neither tone. The old assertion (the stealer in the action chunk)
    failed that trial; the stolen tone is gone and the stealer takes over a chunk later.
    """
    stolen, stealer, chunks = steal_trial(stealer_first_chunk=ACTION_CHUNK + 1)

    assert stealer[action_chunk(stolen, chunks)] <= ABSENT_LEVEL  # What the old assertion rejected
    assert steal_cut_the_stolen_voice(stolen=stolen, stealer=stealer, chunks=chunks)


def test_a_steal_whose_stealer_arrives_in_the_action_chunk_cut_the_voice():
    """The usual trial (0.209 in the action chunk, 0.934 after) is a cut steal."""
    stolen, stealer, chunks = steal_trial(
        stealer_first_chunk=ACTION_CHUNK, stealer_first_level=0.209
    )

    assert steal_cut_the_stolen_voice(stolen=stolen, stealer=stealer, chunks=chunks)


@pytest.mark.parametrize(
    ('stealer_first_chunk', 'keywords'),
    [
        pytest.param(None, {}, id='the-stealer-never-arrives'),
        pytest.param(ACTION_CHUNK + 2, {}, id='the-stealer-arrives-two-chunks-late'),
        pytest.param(
            ACTION_CHUNK + 1, {'stolen_tail': 0.5}, id='the-stolen-tone-fades-instead-of-cutting'
        ),
        pytest.param(
            ACTION_CHUNK + 1,
            {'stolen_tail': 0.5, 'stolen_tail_chunk': ACTION_CHUNK + 2},
            id='the-stolen-tone-returns-two-chunks-after-the-action',
        ),
        pytest.param(
            ACTION_CHUNK + 1,
            {'stolen_tail': 0.5, 'stolen_tail_chunk': STEAL_TRIAL_CHUNKS - 1},
            id='the-stolen-tone-returns-in-the-trials-last-chunk',
        ),
        pytest.param(
            ACTION_CHUNK + 1,
            {'stolen_tail': 0.5, 'stolen_tail_chunk': ACTION_CHUNK},
            id='the-stolen-tone-is-still-sounding-in-the-action-chunk',
        ),
        pytest.param(ACTION_CHUNK + 1, {'stealer_chunks': 3}, id='the-stealer-drops-out-early'),
        pytest.param(
            ACTION_CHUNK + 1,
            {'stealer_chunks': REQUIRED_SUSTAIN_CHUNKS - 1},
            id='the-stealer-drops-out-one-chunk-short-of-the-sustain',
        ),
        pytest.param(
            ACTION_CHUNK + 1,
            {'stealer_first_level': ABSENT_LEVEL},
            id='a-stealer-at-exactly-the-absent-level-has-not-arrived',
        ),
    ],
)
def test_a_steal_that_did_not_cut_the_voice_or_lost_its_stealer_fails(
    stealer_first_chunk, keywords
):
    """Each defect the relaxed check must still catch, at the boundary it is checked at."""
    stolen, stealer, chunks = steal_trial(stealer_first_chunk=stealer_first_chunk, **keywords)

    assert not steal_cut_the_stolen_voice(stolen=stolen, stealer=stealer, chunks=chunks)


@pytest.mark.parametrize(
    ('stealer_first_chunk', 'keywords'),
    [
        pytest.param(
            ACTION_CHUNK + 1,
            {'stealer_chunks': REQUIRED_SUSTAIN_CHUNKS},
            id='the-stealer-sustains-exactly',
        ),
        pytest.param(
            ACTION_CHUNK,
            {'stealer_chunks': REQUIRED_SUSTAIN_CHUNKS, 'stealer_first_level': 0.209},
            id='a-stealer-in-the-action-chunk-sustains-exactly-from-there',
        ),
        pytest.param(
            ACTION_CHUNK + 1,
            {'stolen_tail': ABSENT_LEVEL, 'stolen_tail_chunk': ACTION_CHUNK + 3},
            id='a-stolen-tone-at-exactly-the-absent-level-is-absent',
        ),
    ],
)
def test_a_steal_at_the_edge_of_what_the_check_allows_passes(stealer_first_chunk, keywords):
    """The check's limits are inclusive: the full sustain, and a level of exactly ABSENT_LEVEL."""
    stolen, stealer, chunks = steal_trial(stealer_first_chunk=stealer_first_chunk, **keywords)

    assert steal_cut_the_stolen_voice(stolen=stolen, stealer=stealer, chunks=chunks)


def test_a_steal_with_no_chunk_below_full_level_did_not_cut_the_voice():
    """A trial that never leaves full level has no action chunk, so no cut."""
    stolen = np.ones(STEAL_TRIAL_CHUNKS)
    stealer = np.zeros(STEAL_TRIAL_CHUNKS)

    assert not steal_cut_the_stolen_voice(
        stolen=stolen, stealer=stealer, chunks=range(STEAL_TRIAL_CHUNKS)
    )


@pytest.mark.parametrize(
    'trial_end',
    [
        pytest.param(ACTION_CHUNK + 1, id='the-trial-ends-at-the-action-chunk'),
        pytest.param(ACTION_CHUNK + 2, id='the-stealer-arrives-in-the-last-chunk'),
        pytest.param(
            ACTION_CHUNK + 1 + REQUIRED_SUSTAIN_CHUNKS - 1, id='the-trial-ends-one-chunk-short'
        ),
    ],
)
def test_a_trial_that_ends_before_the_stealer_has_sustained_did_not_cut_the_voice(trial_end):
    """The arrival window and the sustain stop at the trial's end, though the arrays go on."""
    stolen, stealer, _ = steal_trial(stealer_first_chunk=ACTION_CHUNK + 1)

    assert not steal_cut_the_stolen_voice(stolen=stolen, stealer=stealer, chunks=range(trial_end))


def test_a_trial_whose_stealer_is_sustained_to_the_end_of_a_short_trial_passes():
    """A trial ending exactly when the sustain does is whole: the slice reaches ``chunks.stop``."""
    stolen, stealer, _ = steal_trial(stealer_first_chunk=ACTION_CHUNK + 1)
    chunks = range(ACTION_CHUNK + 1 + REQUIRED_SUSTAIN_CHUNKS)

    assert steal_cut_the_stolen_voice(stolen=stolen, stealer=stealer, chunks=chunks)


def test_a_silent_action_chunk_in_a_recording_is_a_cut_steal_through_the_whole_analysis():
    """Samples of the CI failures' shape, split, measured and judged as the benchmark does.

    Two trials of the probe's tones at the centered level (the stolen 440 Hz tone, then one silent
    chunk, then the stealer's 660 Hz tone with its attack already running: 512 of its samples
    passed under the mute), separated by silence. Chunk levels, the trial split and the action
    chunk are the real analysis; the old assertion fails each trial, the relaxed check passes it.
    """
    centered = np.cos(np.pi / 4)
    stolen_tone = centered * tone(frequency=STOLEN_TONE_HZ, sample_rate=DEFAULT_SAMPLE_RATE)
    stealer_tone = centered * tone(frequency=STEALER_TONE_HZ, sample_rate=DEFAULT_SAMPLE_RATE)
    silence = np.zeros(DEFAULT_BUFFER_SAMPLES)
    chunk = DEFAULT_BUFFER_SAMPLES
    trial = np.concatenate([
        stolen_tone[: 8 * chunk],
        silence,
        stealer_tone[chunk : chunk + 20 * chunk],
        np.zeros(12 * chunk),
    ])
    samples = np.concatenate([trial, trial])

    stolen = chunk_levels(samples, frequency=STOLEN_TONE_HZ)
    stealer = chunk_levels(samples, frequency=STEALER_TONE_HZ)
    recorded_trials = trial_chunks(samples, case=STEAL_IMMEDIATE)

    assert len(recorded_trials) == 2
    for chunks in recorded_trials:
        first_changed = action_chunk(stolen, chunks)
        assert stolen[first_changed] == 0.0
        assert stealer[first_changed] <= ABSENT_LEVEL  # The old assertion failed here
        assert steal_cut_the_stolen_voice(stolen=stolen, stealer=stealer, chunks=chunks)


@pytest.mark.parametrize(
    ('late_trials', 'delay_is_working'),
    [(0, True), (1, True), (2, True), (3, False), (TRIAL_COUNT, False)],
)
def test_one_late_mixer_thread_does_not_read_as_a_lost_delay(late_trials, delay_is_working):
    """A trial or two may run late; a delay that stopped working shows in most trials.

    Each trial is four chunks: the stolen tone at full level, then gone. Its stealer starts in the
    chunk after the fade's first, or, when the mixer thread ran late, in that first chunk itself.
    """
    stolen = np.tile([1.0, 1.0, 0.0, 0.0], TRIAL_COUNT)
    stealer = np.tile([0.0, 0.0, 0.0, 1.0], TRIAL_COUNT)
    recorded_trials = [range(trial * 4, (trial + 1) * 4) for trial in range(TRIAL_COUNT)]
    for chunks in recorded_trials[:late_trials]:
        stealer[chunks.start + 2] = 0.21

    delayed = delayed_steal_trials(stolen=stolen, stealer=stealer, recorded_trials=recorded_trials)

    assert delayed == TRIAL_COUNT - late_trials
    assert (delayed >= MINIMUM_DELAYED_STEAL_TRIALS) is delay_is_working


LATE_STEALER_LOGGER = 'tests.audio.channel_fade_analysis'
LATE_STEALER_MESSAGE = 'the stealer arrived'


def late_stealer_logged(*, count: int):
    """The ``expected_log`` mark for ``count`` late-stealer ERROR records.

    Returns:
        The mark.
    """
    return pytest.mark.expected_log('ERROR', LATE_STEALER_LOGGER, LATE_STEALER_MESSAGE, count=count)


def steal_recording(*, late_trials: int) -> tuple[np.ndarray, np.ndarray, list[range]]:
    """Levels of TRIAL_COUNT cut steals, the first ``late_trials`` with the stealer a chunk late.

    Each trial is ``STEAL_TRIAL_CHUNKS`` chunks (``steal_trial``): the stealer is in the action
    chunk, or, in a late trial, in the one after it.

    Returns:
        The stolen levels, the stealer levels and each trial's chunk range.
    """
    stolen_trials = []
    stealer_trials = []
    for trial in range(TRIAL_COUNT):
        late = trial < late_trials
        stolen, stealer, _ = steal_trial(
            stealer_first_chunk=ACTION_CHUNK + 1 if late else ACTION_CHUNK,
            stealer_first_level=0.934 if late else 0.209,
        )
        stolen_trials.append(stolen)
        stealer_trials.append(stealer)
    recorded_trials = [
        range(trial * STEAL_TRIAL_CHUNKS, (trial + 1) * STEAL_TRIAL_CHUNKS)
        for trial in range(TRIAL_COUNT)
    ]
    return np.concatenate(stolen_trials), np.concatenate(stealer_trials), recorded_trials


def test_the_on_time_floor_is_a_majority_of_the_trials():
    """Four of six: written out so that changing the constant fails here."""
    assert MINIMUM_ON_TIME_STEAL_TRIALS == REQUIRED_ON_TIME_TRIALS


@late_stealer_logged(count=TRIAL_COUNT)
def test_steal_trials_that_are_all_one_chunk_late_fail():
    """The review's I1 defect: a delay that came back passes every trial one chunk late."""
    stolen, stealer, recorded_trials = steal_recording(late_trials=TRIAL_COUNT)

    with pytest.raises(AssertionError, match='on time'):
        check_steal_immediate_trials(
            stolen=stolen, stealer=stealer, recorded_trials=recorded_trials, case=STEAL_IMMEDIATE
        )


@pytest.mark.parametrize(
    ('late_trials', 'passes'),
    [
        pytest.param(0, True, id='none-late'),
        pytest.param(1, True, marks=late_stealer_logged(count=1), id='one-late'),
        pytest.param(
            TRIAL_COUNT - REQUIRED_ON_TIME_TRIALS,
            True,
            marks=late_stealer_logged(count=TRIAL_COUNT - REQUIRED_ON_TIME_TRIALS),
            id='exactly-the-floor-on-time',
        ),
        pytest.param(
            TRIAL_COUNT - REQUIRED_ON_TIME_TRIALS + 1,
            False,
            marks=late_stealer_logged(count=TRIAL_COUNT - REQUIRED_ON_TIME_TRIALS + 1),
            id='one-below-the-floor',
        ),
        pytest.param(
            TRIAL_COUNT, False, marks=late_stealer_logged(count=TRIAL_COUNT), id='all-late'
        ),
    ],
)
def test_the_on_time_floor_passes_exactly_at_the_floor(late_trials, passes):
    """Boundary: the floor's trials on time pass, one fewer fails."""
    stolen, stealer, recorded_trials = steal_recording(late_trials=late_trials)

    if passes:
        check_steal_immediate_trials(
            stolen=stolen, stealer=stealer, recorded_trials=recorded_trials, case=STEAL_IMMEDIATE
        )
    else:
        with pytest.raises(AssertionError, match='on time'):
            check_steal_immediate_trials(
                stolen=stolen,
                stealer=stealer,
                recorded_trials=recorded_trials,
                case=STEAL_IMMEDIATE,
            )


@late_stealer_logged(count=2)
def test_each_late_stealer_is_logged_at_error_level_with_its_trial_and_chunks(caplog):
    """Two late trials of six pass, and each is one ERROR record naming case, trial and chunks."""
    stolen, stealer, recorded_trials = steal_recording(late_trials=2)

    with caplog.at_level(logging.DEBUG):
        check_steal_immediate_trials(
            stolen=stolen, stealer=stealer, recorded_trials=recorded_trials, case=STEAL_IMMEDIATE
        )

    errors = [record for record in caplog.records if record.levelno == logging.ERROR]
    assert len(errors) == 2
    for trial, error_record in enumerate(errors, start=1):
        action = recorded_trials[trial - 1].start + ACTION_CHUNK
        message = error_record.getMessage()
        assert STEAL_IMMEDIATE in message
        assert f'trial {trial}' in message
        assert f'action chunk {action}' in message
        assert f'arrival chunk {action + 1}' in message


def test_steal_trials_that_are_all_on_time_log_nothing(caplog):
    """No late stealer, no ERROR record."""
    stolen, stealer, recorded_trials = steal_recording(late_trials=0)

    with caplog.at_level(logging.DEBUG):
        check_steal_immediate_trials(
            stolen=stolen, stealer=stealer, recorded_trials=recorded_trials, case=STEAL_IMMEDIATE
        )

    assert not [record for record in caplog.records if record.levelno >= logging.ERROR]


def test_a_trial_that_failed_the_cut_fails_the_check_even_when_the_floor_is_met():
    """The floor counts on-time trials; it never excuses a trial with no cut or no stealer."""
    stolen, stealer, recorded_trials = steal_recording(late_trials=0)
    stealer[recorded_trials[-1].start + ACTION_CHUNK :] = 0.0

    with pytest.raises(AssertionError, match='did not cut'):
        check_steal_immediate_trials(
            stolen=stolen, stealer=stealer, recorded_trials=recorded_trials, case=STEAL_IMMEDIATE
        )


class MadeUpTrial(BaseModel):
    """One trial of a made-up steal recording, in mixer chunks (``made_up_steal_recording``).

    Attributes:
        lead_chunks: The stolen tone at full level before the steal.
        plateau_gains: The steal fade's plateaus, the stolen tone's gain in each chunk.
        halt_silence_chunks: The silence from the fade's halt to the stealer's start (the probe's
            one-frame wait, stretched when the probe wakes late).
        separator_chunks: The silence after the trial (200 ms is about 17 chunks; a starved
            disk driver records fewer).
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    lead_chunks: int
    plateau_gains: tuple[float, ...] = ()
    halt_silence_chunks: int = 2
    separator_chunks: int = 17


# What follows each made-up trial's steal, as the probe plays it: the stealer at full level for
# AFTER_ACTION_SECONDS (13 chunks), then the closing fade's per-chunk steps (34 chunks)
MADE_UP_AFTER_ACTION_CHUNKS = 13
MADE_UP_CLOSING_FADE_CHUNKS = 34


def made_up_steal_recording(trials: list[MadeUpTrial]) -> tuple[np.ndarray, list[range]]:
    """A recording of delayed steals built from the probe's own tones, no audio played.

    Each trial is the stolen tone (with its attack), the fade's plateaus, the halt's silence, the
    stealer (with its attack) and its closing fade, then the silence after the trial: the shape
    tests/audio/channel_fade_probe.py's ``steal-delayed`` records, every level change on the chunk
    grid as SDL_mixer makes it. A triage tool too: it rebuilt CircleCI job 7461's trial table
    (bugs/2026-12-13-channel-fade-trials-split-at-a-silence-inside-a-trial.md).

    Returns:
        The left channel (-1..1, centred as the probe plays it) and each trial's chunks, from its
        first sounding chunk to its last.
    """
    centred = np.cos(np.pi / 4)
    stolen = tone(frequency=STOLEN_TONE_HZ, sample_rate=DEFAULT_SAMPLE_RATE) * centred
    stealer = tone(frequency=STEALER_TONE_HZ, sample_rate=DEFAULT_SAMPLE_RATE) * centred
    closing_gains = [
        float(gain) for gain in np.linspace(1.0, 0.0, MADE_UP_CLOSING_FADE_CHUNKS + 2)[1:-1]
    ]

    def chunked(samples: np.ndarray, gains: list[float]) -> np.ndarray:
        return np.concatenate([
            samples[index * DEFAULT_BUFFER_SAMPLES : (index + 1) * DEFAULT_BUFFER_SAMPLES] * gain
            for index, gain in enumerate(gains)
        ])

    pieces: list[np.ndarray] = []
    expected: list[range] = []
    chunk = 0
    for trial in trials:
        stolen_gains = [1.0] * trial.lead_chunks + list(trial.plateau_gains)
        stealer_gains = [1.0] * MADE_UP_AFTER_ACTION_CHUNKS + closing_gains
        pieces.extend([
            chunked(stolen, stolen_gains),
            np.zeros(trial.halt_silence_chunks * DEFAULT_BUFFER_SAMPLES),
            chunked(stealer, stealer_gains),
            np.zeros(trial.separator_chunks * DEFAULT_BUFFER_SAMPLES),
        ])
        sounding_chunks = len(stolen_gains) + trial.halt_silence_chunks + len(stealer_gains)
        expected.append(range(chunk, chunk + sounding_chunks))
        chunk += sounding_chunks + trial.separator_chunks
    return np.concatenate(pieces), expected


# The trial-start check's spectrum: two chunks, so a bin is 43 Hz and the probe's tones (440, 660,
# 1000 Hz) are several bins apart
TRIAL_START_SPECTRUM_SAMPLES = 2 * DEFAULT_BUFFER_SAMPLES
TRIAL_START_BIN_HZ = DEFAULT_SAMPLE_RATE / TRIAL_START_SPECTRUM_SAMPLES


def strongest_frequency_at_the_start(samples: np.ndarray, *, chunks: range) -> float:
    """The strongest frequency in a trial's first two chunks.

    Its own FFT (numpy's, under a Hann window), not ``onset_tone`` or ``chunk_levels``: the check
    of where trials start must not share the splitter's measurement.

    Returns:
        The frequency of the spectrum's peak bin, in Hz.
    """
    start = chunks.start * DEFAULT_BUFFER_SAMPLES
    window = samples[start : start + TRIAL_START_SPECTRUM_SAMPLES]
    spectrum = np.abs(np.fft.rfft(window * np.hanning(window.size)))
    frequencies = np.fft.rfftfreq(window.size, d=1.0 / DEFAULT_SAMPLE_RATE)
    return float(frequencies[int(np.argmax(spectrum))])


def check_trials_start_where_the_probe_starts_them(samples: np.ndarray, *, case: str) -> None:
    """The invariant of splitting a recording into trials, checked apart from the splitter.

    The probe plays TRIAL_COUNT trials and starts each, and only each, with the case's first
    tone: the recording splits into exactly TRIAL_COUNT trials, each one's first two chunks peak
    at that tone (``strongest_frequency_at_the_start``), in order, apart, holding all the sound.
    A trial that starts with the stealer was split inside a trial; a count short of
    TRIAL_COUNT merged two.
    """
    recorded_trials = trial_chunks(samples, case=case)
    first_tone = tones_for(case)[0]

    assert len(recorded_trials) == TRIAL_COUNT, f'{len(recorded_trials)} trials, not {TRIAL_COUNT}'
    for chunks in recorded_trials:
        peak = strongest_frequency_at_the_start(samples, chunks=chunks)
        assert abs(peak - first_tone) <= TRIAL_START_BIN_HZ, (
            f'the trial at chunks {chunks} starts with {peak:.0f} Hz, not {first_tone:.0f} Hz'
        )
    assert all(
        earlier.stop <= later.start for earlier, later in itertools.pairwise(recorded_trials)
    )
    sounding_chunks = set(np.flatnonzero(samples) // DEFAULT_BUFFER_SAMPLES)
    assert sounding_chunks <= {chunk for chunks in recorded_trials for chunk in chunks}


# CircleCI job 7461's shape
# (bugs/2026-12-13-channel-fade-trials-split-at-a-silence-inside-a-trial.md), one of the two causes
# its table fits: trial 4's halt followed by 10 silent chunks, the silence after trial 2 shortened
# to 9
JOB_7461_TRIALS = (
    MadeUpTrial(lead_chunks=9),
    MadeUpTrial(lead_chunks=10, separator_chunks=9),
    MadeUpTrial(lead_chunks=10),
    MadeUpTrial(lead_chunks=11, plateau_gains=(0.6,), halt_silence_chunks=10),
    MadeUpTrial(lead_chunks=11),
    MadeUpTrial(lead_chunks=12, plateau_gains=(0.7,), halt_silence_chunks=1),
)


def test_a_stalled_trial_stays_one_trial():
    """A long stall inside a trial does not split it: trials split where the probe starts one.

    On a loaded machine the probe's one-frame sleep can run long (CircleCI macOS, 2026-11-03: a
    104 ms silence inside a steal-delayed trial), longer than the 100 ms that once marked a trial
    boundary. The silence is followed by the stealer, not the stolen tone that starts a trial, so
    the recording still has TRIAL_COUNT trials and the stalled one holds both its tones.
    """
    stall_chunks = 9  # 4608 samples, above TRIAL_SEPARATING_SAMPLES
    trials = [MadeUpTrial(lead_chunks=10, separator_chunks=26) for _ in range(TRIAL_COUNT)]
    trials[4] = MadeUpTrial(lead_chunks=10, halt_silence_chunks=stall_chunks, separator_chunks=26)
    samples, expected = made_up_steal_recording(trials)

    recorded_trials = trial_chunks(samples, case=STEAL_DELAYED)

    assert recorded_trials == expected
    assert len(recorded_trials[4]) >= 10 + stall_chunks + MADE_UP_AFTER_ACTION_CHUNKS


def test_a_silence_inside_a_trial_longer_than_one_between_trials_does_not_split_it():
    """CircleCI job 7461 (2026-12-13), rebuilt: the trials split where the probe starts them.

    The CI table's shape (``JOB_7461_TRIALS``; trials numbered as played): trial 4's halt is
    followed by 10 silent chunks (a late wake-up after the fade) while the silence after trial 2
    recorded only 9 (a starved disk driver). Both are above TRIAL_SEPARATING_SAMPLES. Splitting at
    the five longest silences took trial 4's and missed trial 2's: trials 2 and 3 read as one
    (CI's row 2), trial 4 ended at its fade's plateau (CI's row 3: its stealer "never sounded",
    the benchmark's failure) and its stealer read as a trial of its own (CI's row 4).
    """
    samples, expected = made_up_steal_recording(list(JOB_7461_TRIALS))
    stolen = chunk_levels(samples, frequency=STOLEN_TONE_HZ)
    stealer = chunk_levels(samples, frequency=STEALER_TONE_HZ)

    recorded_trials = trial_chunks(samples, case=STEAL_DELAYED)

    assert recorded_trials == expected
    check_trials_start_where_the_probe_starts_them(samples, case=STEAL_DELAYED)
    for chunks in recorded_trials:
        first_changed = action_chunk(stolen, chunks)
        assert np.any(stealer[first_changed : chunks.stop] > ABSENT_LEVEL), chunks


@pytest.mark.parametrize('case', [STEAL_IMMEDIATE, STEAL_DELAYED, BUS_FADE, CRT_SKIP])
def test_every_recording_splits_into_its_trials_where_the_probe_starts_them(recordings, case):
    """The invariant of splitting holds on every real recording.

    The probe starts each trial by playing the case's first tone, and nothing else does: the
    recording is TRIAL_COUNT trials, each starting with that tone by a spectrum of its own
    (``check_trials_start_where_the_probe_starts_them``).
    """
    check_trials_start_where_the_probe_starts_them(recordings(case), case=case)


def test_the_trial_check_fails_a_recording_whose_trials_merged():
    """Planted: a silence between trials shorter than the floor merges two trials into one.

    Seven chunks (81 ms) after trial 2, the other cause job 7461's table fits: the splitter gives
    five trials, and the check fails the count.
    """
    trials = list(JOB_7461_TRIALS)
    trials[1] = MadeUpTrial(lead_chunks=10, separator_chunks=7)
    samples, _ = made_up_steal_recording(trials)

    with pytest.raises(AssertionError, match=f'{TRIAL_COUNT - 1} trials, not {TRIAL_COUNT}'):
        check_trials_start_where_the_probe_starts_them(samples, case=STEAL_DELAYED)


def test_the_trial_check_fails_a_splitter_that_ignores_which_tone_follows(mocker):
    """Planted: ``onset_tone`` always answering the first tone splits at the stealer's start.

    Five of job 7461's trials, the long halt kept: the broken splitter cuts the long-halted one in
    two and finds TRIAL_COUNT trials, so the count passes and only the start check,
    which measures the tones apart from the splitter, fails.
    """
    samples, _ = made_up_steal_recording(list(JOB_7461_TRIALS[1:]))
    mocker.patch('tests.audio.channel_fade_analysis.onset_tone', return_value=STOLEN_TONE_HZ)

    with pytest.raises(AssertionError, match=r'starts with (\d+) Hz, not 440 Hz') as failure:
        check_trials_start_where_the_probe_starts_them(samples, case=STEAL_DELAYED)

    started = re.search(r'starts with (\d+) Hz', str(failure.value))
    assert started is not None
    started_with = float(started.group(1))
    assert abs(started_with - STEALER_TONE_HZ) <= TRIAL_START_BIN_HZ


def test_a_tone_starting_at_the_recordings_end_reads_past_it_as_silence():
    """An onset closer to the end than a chunk is measured on what there is."""
    time_points = np.arange(100) / DEFAULT_SAMPLE_RATE
    samples = np.concatenate([np.zeros(1000), np.sin(2 * np.pi * STEALER_TONE_HZ * time_points)])

    frequency = onset_tone(samples, onset=1000, frequencies=tones_for(STEAL_DELAYED))

    assert frequency == STEALER_TONE_HZ


def assert_report_holds_every_recorded_trial(samples, *, case, directory):
    """Write the report and check it holds one table row for each trial the recording holds."""
    path, text = write_trial_report(samples, case=case, directory=directory)

    assert path == trial_report_path(case=case, directory=directory)
    assert path.name == f'channel-fade-{case}.md'
    assert path.read_text(encoding='utf-8') == text
    rows = trial_report_rows(samples, case=case)
    assert rows
    assert [row.trial for row in rows] == list(range(1, len(rows) + 1))
    table_rows = [
        line for line in text.splitlines() if line.startswith('| ') and 'Trial' not in line
    ]
    assert len(table_rows) == len(rows)
    for row, line in zip(rows, table_rows, strict=True):
        assert line.startswith(f'| {row.trial} | {row.action_chunk} | {row.stolen_level:.3f} |')


@pytest.mark.parametrize('case', [STEAL_IMMEDIATE, STEAL_DELAYED])
def test_a_steal_report_holds_every_trial_whether_or_not_its_relation_held(
    recordings, case, tmp_path
):
    """The steal benchmarks' report is written under its directory with a row for every trial.

    The report is what diagnoses a flaky benchmark run, so it is checked here, in the normal
    suite, on the real recording: written to ``channel-fade-<case>.md``, one table row per trial
    the recording holds, each trial's action chunk and levels in it. How many trials a live
    recording holds is not this test's to judge: a delayed steal that stalls under load loses
    one (native run, 2026-11-11: 5 of 6), which the benchmark tolerates down to
    MINIMUM_DELAYED_STEAL_TRIALS and owns.
    """
    assert_report_holds_every_recorded_trial(
        recordings(case), case=case, directory=tmp_path / 'test-results'
    )


def test_a_steal_report_of_a_recording_with_a_lost_trial_holds_the_trials_that_remain(tmp_path):
    """A recording one trial short still gets a report with a row for each remaining trial.

    Synthetic: five trials of the probe's tones (the stolen tone, then the stealer's) separated
    by silences, as a live recording is after a stalled trial is lost.
    """
    chunk = DEFAULT_BUFFER_SAMPLES
    time = np.arange(chunk * 4) / 44100
    stolen = np.sin(2 * np.pi * STOLEN_TONE_HZ * time)
    stealer = np.sin(2 * np.pi * STEALER_TONE_HZ * time)
    between_trials = np.zeros(round(0.300 * 44100))
    pieces: list[np.ndarray] = []
    for _ in range(TRIAL_COUNT - 1):
        pieces.extend([stolen, stealer, between_trials])
    samples = np.concatenate(pieces[:-1])

    assert len(trial_chunks(samples, case=STEAL_DELAYED)) == TRIAL_COUNT - 1
    assert_report_holds_every_recorded_trial(
        samples, case=STEAL_DELAYED, directory=tmp_path / 'test-results'
    )


def recording_of_trials(trial_count: int) -> np.ndarray:
    """A synthetic left channel of ``trial_count`` sounding trials, each 200 ms silence apart.

    Returns:
        The samples, -1..1.
    """
    sounding = np.full(DEFAULT_BUFFER_SAMPLES * 20, 0.5)
    between_trials = np.zeros(round(0.200 * 44100))
    pieces: list[np.ndarray] = []
    for _ in range(trial_count):
        pieces.extend([sounding, between_trials])
    return np.concatenate(pieces[:-1])


class ScriptedRecorder:
    """Stands in for the probe's child process: each attempt writes the next scripted recording.

    An entry is a trial count (that many trials written to the partial file, as the disk driver
    writes them: signed 16-bit stereo) or a string (the child failed with that output).
    """

    def __init__(self, script: list[int | str]) -> None:
        """Start with the attempts' outcomes, in order."""
        self.script = list(script)
        self.attempts = 0

    def __call__(self, case: str, *, partial: Path) -> str | None:
        """Make the next attempt.

        Returns:
            The child's output when it failed, else None.
        """
        del case
        outcome = self.script[self.attempts]
        self.attempts += 1
        if isinstance(outcome, str):
            return outcome
        left = np.round(recording_of_trials(outcome) * INT16_SCALE).astype('<i2')
        np.column_stack([left, left]).tofile(partial)
        return None


def test_a_recording_that_lost_a_trial_fails_naming_its_count(tmp_path):
    """A recording of fewer trials fails for every waiting worker and is never moved into place.

    The probe keeps its time in mixer chunks, so a short recording is a defect, not a stall:
    it is not made again (the ``.failed`` file is what ``shared_recording``'s other workers
    wait on).
    """
    path = tmp_path / f'{CRT_SKIP}.raw'
    failed = tmp_path / f'{CRT_SKIP}.failed'
    recorder = ScriptedRecorder([TRIAL_COUNT - 1, TRIAL_COUNT])

    with pytest.raises(AssertionError, match=f'holds {TRIAL_COUNT - 1} trials'):
        record(CRT_SKIP, path=path, failed=failed, attempt=recorder)

    assert recorder.attempts == 1
    assert f'holds {TRIAL_COUNT - 1} trials' in failed.read_text(encoding='utf-8')
    assert not path.exists()
    assert not path.with_suffix('.partial').exists()


def test_a_recording_of_every_trial_is_moved_into_place(tmp_path):
    """A recording of all the trials is the one kept, after one attempt."""
    path = tmp_path / f'{BUS_FADE}.raw'
    failed = tmp_path / f'{BUS_FADE}.failed'
    recorder = ScriptedRecorder([TRIAL_COUNT])

    record(BUS_FADE, path=path, failed=failed, attempt=recorder)

    assert recorder.attempts == 1
    assert len(trial_chunks(read_recording(path), case=BUS_FADE)) == TRIAL_COUNT
    assert not failed.exists()
    assert not path.with_suffix('.partial').exists()


@pytest.mark.parametrize('case', [CRT_SKIP, STEAL_DELAYED])
def test_a_disk_driver_far_slower_than_real_time_still_records_every_trial(tmp_path, mocker, case):
    """The probe's waits are mixer chunks, so a starved disk driver thread cannot shorten them.

    SDL's disk driver sleeps ``SDL_DISKAUDIODELAY`` ms after each chunk (11 by default, a chunk's
    length). A driver starved by a loaded machine is as if that delay were longer: at 30 ms the
    old probe, which slept on the wall clock, recorded one trial of six (the silences between
    trials were gone). The recording must hold every trial and the whole length the probe waited.
    """
    mocker.patch.dict(os.environ, {'SDL_DISKAUDIODELAY': '30'})
    partial = tmp_path / f'{case}.raw'

    probe = run_probe(case, partial=partial)

    assert probe.failure is None, probe.failure
    # Windows CI (job 9157, 2026-12-28): the child exited 0 and left no file, with no word why
    assert partial.exists(), (
        f'the probe exited {probe.returncode} and wrote no {partial.name}.\n'
        f'its output:\n{probe.output}\n'
        f'its SDL environment: {probe.sdl_environment}\n'
        f'the folder holds: {sorted(entry.name for entry in tmp_path.iterdir())}'
    )
    samples = read_recording(partial)
    assert len(trial_chunks(samples, case=case)) == TRIAL_COUNT
    # The probe's waits are 5.4 s (about 465 chunks); on the wall clock at 30 ms: about 180
    assert samples.size // DEFAULT_BUFFER_SAMPLES > 400


@pytest.mark.parametrize(
    ('returncode', 'output', 'failure'),
    [(0, 'fine', None), (1, 'boom', 'boom'), (3, '', 'exit 3')],
)
def test_a_probe_run_fails_only_on_a_nonzero_exit_and_says_why(returncode, output, failure):
    """The output is kept on success too; a failure is the output, or the status when none."""
    probe = ProbeRun(returncode=returncode, output=output, sdl_environment={})

    assert probe.failure == failure
    assert probe.output == output


def test_a_probe_that_fails_is_not_recorded_again(tmp_path):
    """A child that crashes is a failure to report at once, not a stall to retry."""
    path = tmp_path / f'{BUS_FADE}.raw'
    failed = tmp_path / f'{BUS_FADE}.failed'
    recorder = ScriptedRecorder(['Traceback (most recent call last):\nRuntimeError: boom'])

    with pytest.raises(AssertionError, match='boom'):
        record(BUS_FADE, path=path, failed=failed, attempt=recorder)

    assert recorder.attempts == 1
    assert 'RuntimeError: boom' in failed.read_text(encoding='utf-8')
    assert not path.exists()


def stepped_samples(*, steps_at: list[int], frames: int) -> np.ndarray:
    """A made-up recording: silence, then a full-level step at each given frame, alternating.

    Returns:
        The left channel, -1..1.
    """
    samples = np.zeros(frames)
    level = 0.0
    for step in steps_at:
        level = 0.9 if level == 0.0 else 0.0
        samples[step:] = level
    return samples


def written_recording(samples: np.ndarray, *, path: Path) -> Path:
    """Write samples as the disk driver's raw signed 16-bit stereo file.

    Returns:
        The file.
    """
    left = np.round(samples * 32767).astype('<i2')
    np.stack([left, left], axis=1).tofile(path)
    return path


def test_a_recording_on_the_chunk_grid_passes_and_keeps_nothing(tmp_path):
    """Steps on chunk boundaries pass, and nothing is copied."""
    samples = stepped_samples(
        steps_at=[2 * DEFAULT_BUFFER_SAMPLES, 5 * DEFAULT_BUFFER_SAMPLES],
        frames=8 * DEFAULT_BUFFER_SAMPLES,
    )
    recording = written_recording(samples, path=tmp_path / 'bus-fade.raw')

    check_on_the_chunk_grid(
        samples, case=BUS_FADE, recording=recording, kept_directory=tmp_path / 'kept'
    )

    assert not (tmp_path / 'kept').exists()


def test_an_off_grid_step_is_named_with_its_chunk_and_offset_and_the_recording_kept(tmp_path):
    """A failure names each off-grid position and keeps the recording byte for byte.

    CircleCI's Windows failures (jobs 5594, 6450) said only ``assert False`` and kept nothing.
    """
    samples = stepped_samples(
        steps_at=[2 * DEFAULT_BUFFER_SAMPLES, 5 * DEFAULT_BUFFER_SAMPLES + 3],
        frames=8 * DEFAULT_BUFFER_SAMPLES,
    )
    recording = written_recording(samples, path=tmp_path / 'bus-fade.raw')
    kept_directory = tmp_path / 'kept'

    with pytest.raises(AssertionError) as failure:
        check_on_the_chunk_grid(
            samples, case=BUS_FADE, recording=recording, kept_directory=kept_directory
        )

    message = str(failure.value)
    assert f'1 (frame {5 * DEFAULT_BUFFER_SAMPLES + 3}: chunk 5 + 3) of 2 steps' in message
    assert '8 whole chunks' in message
    kept = kept_directory / 'channel-fade-bus-fade.raw'
    assert str(kept) in message
    assert kept.read_bytes() == recording.read_bytes()


def test_a_recording_of_part_chunks_is_named_as_one(tmp_path):
    """A length that is not whole chunks is named, so a shifted recording is told from the mixer."""
    frames = 8 * DEFAULT_BUFFER_SAMPLES - 100
    samples = stepped_samples(steps_at=[2 * DEFAULT_BUFFER_SAMPLES + 7], frames=frames)
    recording = written_recording(samples, path=tmp_path / 'bus-fade.raw')

    with pytest.raises(AssertionError, match=r'7 chunks and 412 frames \(not whole'):
        check_on_the_chunk_grid(
            samples, case=BUS_FADE, recording=recording, kept_directory=tmp_path / 'kept'
        )


def centered_tone_chunks(*, chunks: int, loud_chunks: range) -> np.ndarray:
    """A made-up recording of the probe's 440 Hz tone played centered, some chunks at gain 1.0.

    Returns:
        The left channel, -1..1, as the disk driver writes it (16-bit).
    """
    centered = constant_power_gains(pan=0.0, gain=1.0)[0]
    samples = tone(frequency=STOLEN_TONE_HZ, sample_rate=DEFAULT_SAMPLE_RATE)
    samples = samples[: chunks * DEFAULT_BUFFER_SAMPLES] * centered
    loud = slice(
        loud_chunks.start * DEFAULT_BUFFER_SAMPLES, loud_chunks.stop * DEFAULT_BUFFER_SAMPLES
    )
    samples[loud] /= centered
    return np.round(samples * 32767) / INT16_SCALE


def test_a_recording_at_its_tones_gains_passes_the_loudness_check_and_keeps_nothing(tmp_path):
    """A centered tone at full volume is not louder than its gains (16-bit rounding included)."""
    samples = centered_tone_chunks(chunks=40, loud_chunks=range(0))
    recording = written_recording(samples, path=tmp_path / 'bus-fade.raw')

    check_no_chunk_louder_than_its_gains(
        samples, case=BUS_FADE, recording=recording, kept_directory=tmp_path / 'kept'
    )

    assert not (tmp_path / 'kept').exists()


def test_chunks_played_before_their_gains_are_named_louder_and_the_recording_kept(tmp_path):
    """Job 8588's start: chunks at gain 1.0 before the gains landed fail, each named, kept.

    The made-up recording is the probe's tone, centered, with three chunks after its attack played
    at gain 1.0: 1.414 of the centered level, as job 8588's chunks 262 and 263 were.
    """
    samples = centered_tone_chunks(chunks=40, loud_chunks=range(10, 13))
    recording = written_recording(samples, path=tmp_path / 'bus-fade.raw')
    kept_directory = tmp_path / 'kept'

    with pytest.raises(AssertionError) as failure:
        check_no_chunk_louder_than_its_gains(
            samples, case=BUS_FADE, recording=recording, kept_directory=kept_directory
        )

    message = str(failure.value)
    assert 'bus-fade: 3 chunks louder than their tone' in message
    assert 'chunk 10 at 1.414, chunk 11 at 1.414, chunk 12 at 1.414' in message
    kept = kept_directory / 'channel-fade-bus-fade.raw'
    assert str(kept) in message
    assert kept.read_bytes() == recording.read_bytes()


def test_a_benchmark_failure_keeps_its_recording_and_names_it(tmp_path):
    """A failing assertion inside ``recording_kept_on_failure`` keeps the recording byte for byte.

    The benchmarks' recordings live in pytest's temporary folder, which CI discards (job 7461 kept
    nothing); the copy goes where ``check_on_the_chunk_grid`` keeps its own, and the failure
    names it.
    """
    samples = stepped_samples(
        steps_at=[2 * DEFAULT_BUFFER_SAMPLES], frames=4 * DEFAULT_BUFFER_SAMPLES
    )
    recording = written_recording(samples, path=tmp_path / f'{STEAL_DELAYED}.raw')
    kept_directory = tmp_path / 'kept'

    with (
        pytest.raises(AssertionError, match='planted') as failure,
        recording_kept_on_failure(recording, case=STEAL_DELAYED, kept_directory=kept_directory),
    ):
        assert samples.size == 0, 'planted'

    kept = kept_directory / f'channel-fade-{STEAL_DELAYED}.raw'
    assert kept.read_bytes() == recording.read_bytes()
    assert f'the recording is kept at {kept}' in '\n'.join(failure.value.__notes__)


def test_a_benchmark_that_passes_keeps_nothing(tmp_path):
    """Only a failure is kept: a passing body copies nothing."""
    recording = written_recording(np.zeros(DEFAULT_BUFFER_SAMPLES), path=tmp_path / 'case.raw')
    kept_directory = tmp_path / 'kept'

    with recording_kept_on_failure(recording, case=STEAL_DELAYED, kept_directory=kept_directory):
        pass

    assert not kept_directory.exists()


def test_a_failure_before_the_recording_is_made_says_there_is_none_to_keep(tmp_path):
    """A recording that never finished (``record`` failed) leaves nothing to copy, and says so."""
    recording = tmp_path / f'{STEAL_DELAYED}.raw'
    kept_directory = tmp_path / 'kept'

    with (
        pytest.raises(AssertionError, match='lost a trial') as failure,
        recording_kept_on_failure(recording, case=STEAL_DELAYED, kept_directory=kept_directory),
    ):
        raise_recording_failure()

    assert 'no finished recording to keep' in '\n'.join(failure.value.__notes__)
    assert not kept_directory.exists()


def raise_recording_failure() -> None:
    """Fail as ``record`` does when every attempt lost a trial.

    Raises:
        AssertionError: Always.
    """
    message = '3 recordings of steal-delayed each lost a trial'
    raise AssertionError(message)
