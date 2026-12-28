"""Recording and measuring SDL_mixer's channel fades (tests/audio/channel_fade_probe.py's cases).

Shared by tests/audio/test_channel_fades.py (what holds whatever the machine's load) and
tests/benchmarks/test_channel_fade_relations.py (what depends on real-time scheduling, run only
under ``--benchmark-only``). A recording is made once per pytest run, not once per xdist worker:
the first worker to ask records it into the run's shared temporary directory and the others wait
for the file (``shared_recording``).
"""

from __future__ import annotations

import contextlib
import dataclasses
import logging
import os
import shutil
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

import numpy as np
from pydantic import BaseModel, ConfigDict

from glitchygames import clock
from glitchygames.audio.diagnostics import (
    DEFAULT_BUFFER_SAMPLES,
    DEFAULT_SAMPLE_RATE,
    find_discontinuities,
    find_silent_gaps,
)
from glitchygames.process import OutputCapture, run_command
from tests.audio import channel_fade_probe
from tests.audio.channel_fade_probe import (
    TONE_AMPLITUDE,
    TRIAL_COUNT,
    own_largest_step,
    tones_for,
)

if TYPE_CHECKING:
    from collections.abc import Generator

LOG = logging.getLogger(__name__)
REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
# Where the steal benchmarks write each run's per-trial reports (test-results/ is untracked, as
# for every test artifact; the same place as tests/benchmarks/test_logging_cost.py's report)
TRIAL_REPORT_DIRECTORY = REPOSITORY_ROOT / 'test-results'
# Where a recording that fails a check is kept (keep_failed_recording: the chunk grid's check and
# the steal benchmarks): CI stores test-results/ as an artifact (the performance job its
# channel-fade files), so a failure on a CircleCI machine can be analysed afterwards
FAILED_RECORDING_DIRECTORY = TRIAL_REPORT_DIRECTORY / 'channel-fade-failed'
# Where a step and a discontinuity spike may fall within a mixer chunk: a step between samples
# k - 1 and k is at a boundary when k is a multiple of the chunk, and diagnostics' second-difference
# spikes are centred on k - 1 and k
STEP_OFFSETS = frozenset({0})
SPIKE_OFFSETS = frozenset({0, DEFAULT_BUFFER_SAMPLES - 1})
# How many off-grid positions a failure lists (all are counted)
LISTED_OFF_GRID_POSITIONS = 10
# Feature spec 16.1's metric: no step larger than the tones' own largest (the spec names no
# number; tests/test_crt_power_on_sound.py uses the same threshold)
DISCONTINUITY_THRESHOLD = 1.0
# The silence between trials is 200 ms, so a silence of 100 ms or more may separate trials; which
# of them do is the sound that follows it (trial_chunks). A halted fade leaves a few silent chunks
# inside a steal-delayed trial, and on a loaded machine a late wake-up leaves more (104 ms on
# CircleCI macOS, 2026-11-03; about 120 ms in job 7461, 2026-12-13), while a starved disk driver
# shortens a silence between trials: length alone cannot tell them apart (the bug record
# bugs/2026-12-13-channel-fade-trials-split-at-a-silence-inside-a-trial.md)
TRIAL_SEPARATING_SAMPLES = 4410
# A recording of six trials takes about six seconds; this is far beyond it
RECORDING_TIMEOUT_SECONDS = 120.0
# The level of a centred tone at full volume (impl spec 7.2: -3 dB each side)
CENTRED_FULL_LEVEL = TONE_AMPLITUDE * np.cos(np.pi / 4)
# A chunk counts as at full level, or silent, within this fraction of the full level
LEVEL_TOLERANCE = 0.03
# The bus fade's per-frame gains over 50 ms at 60 frames a second (channel_fade_probe.act)
BUS_FADE_GAINS = (1.0, 2.0 / 3.0, 1.0 / 3.0, 0.0)
# A fade of 20 ms spans at most two chunks before SDL_mixer halts the channel (11.6 ms each)
MAXIMUM_CRT_FADE_PLATEAUS = 2
INT16_SCALE = 32768.0
RATE = DEFAULT_SAMPLE_RATE
# A tone below a tenth of its full level in a chunk is absent from it (the other tone's leakage
# through the Hann window is a few percent)
ABSENT_LEVEL = 0.1
# Most of a recording's trials must show the voice table's delay: a mixer thread that runs late can
# put a trial's fadeout and play before the same chunk (CircleCI macOS, 2026-11-04: job 2844, one
# trial's stealer at level 0.21), while a delay that stopped working would show in all of them
MINIMUM_DELAYED_STEAL_TRIALS = TRIAL_COUNT // 2 + 1
# A cut steal's stealer arrives in the action chunk or the next one: ``start_at_gains`` mutes the
# stealer from its stop to its gains, so a mixer chunk mixed anywhere between the two is silent
# (CircleCI jobs 8845 and 8978, bugs/2026-12-22-the-steal-benchmark-met-the-start-mute-window.md)
LATEST_STEALER_ARRIVAL_CHUNKS = 1
# ... but a steal that is late in every trial is not that window, it is a delay that came back: at
# least this many trials (a majority, as MINIMUM_DELAYED_STEAL_TRIALS) must have the stealer in the
# action chunk itself. Each trial that arrives a chunk late is logged at ERROR level (LOG), so CI's
# output shows how often the mute window happens
MINIMUM_ON_TIME_STEAL_TRIALS = TRIAL_COUNT // 2 + 1
# Once the stealer has arrived it keeps sounding at least this many chunks (about 93 ms): the
# probe lets it play 150 ms at full level before its slow closing fade
STEALER_SUSTAIN_CHUNKS = 8


# How often a worker waiting for another worker's recording looks for it
WAIT_POLL_SECONDS = 0.05


class RecordingAttempt(Protocol):
    """Makes one recording of a probe case into a partial file (``record_attempt``)."""

    def __call__(self, case: str, *, partial: Path) -> str | None:
        """Record ``case`` into ``partial``.

        Returns:
            The failure's output when the recording could not be made, else None.

        """
        ...


def recording_directory(base_temporary: Path) -> Path:
    """The directory this pytest run's workers share for the recordings.

    Under xdist each worker's base temporary directory (``popen-gwN``) sits inside the run's own
    directory, which the workers share; without xdist the base directory is the run's.

    Args:
        base_temporary: ``tmp_path_factory.getbasetemp()``.

    Returns:
        The directory, made if needed.
    """
    root = base_temporary.parent if os.environ.get('PYTEST_XDIST_WORKER') else base_temporary
    directory = root / 'channel-fade-recordings'
    directory.mkdir(exist_ok=True)
    return directory


def recording_path(case: str, *, directory: Path) -> Path:
    """Where a case's finished recording is in the run's shared directory (``shared_recording``).

    Returns:
        ``<directory>/<case>.raw``.
    """
    return directory / f'{case}.raw'


def shared_recording(case: str, directory: Path) -> np.ndarray:
    """A case's recording, made once for every worker of the run.

    The first worker to create ``<case>.lock`` (exclusively) records; the others wait until the
    finished file appears (it is moved into place whole) or the recorder leaves ``<case>.failed``.

    Returns:
        The recording's left channel, -1..1.
    """
    path = recording_path(case, directory=directory)
    failed = directory / f'{case}.failed'
    try:
        os.close(os.open(directory / f'{case}.lock', os.O_CREAT | os.O_EXCL | os.O_WRONLY))
    except FileExistsError:
        waited = 0.0
        while not path.exists():
            assert not failed.exists(), failed.read_text(encoding='utf-8')
            assert waited < RECORDING_TIMEOUT_SECONDS, f'no recording of {case} appeared'
            clock.raw_sleep(WAIT_POLL_SECONDS)
            waited += WAIT_POLL_SECONDS
    else:
        record(case, path=path, failed=failed)
    return read_recording(path)


def record(case: str, *, path: Path, failed: Path, attempt: RecordingAttempt | None = None) -> None:
    """Record a probe case through SDL's disk audio driver, once.

    The child writes beside ``path``; the file is moved into place only when it finished and
    holds all TRIAL_COUNT trials. The probe keeps its time in the mixer's own chunks
    (``device_clock.DeviceClock``), so a starved disk driver thread makes it slower and
    never shortens a silence between trials: a recording that lost a trial is a defect to
    report, not a stall to record again (CircleCI Windows 2026-11-11 and 2026-11-13 and the
    ledger's 2026-12-28 gate, where the old wall-clock probe's silences vanished and a retry
    loop of three attempts failed too). The callers' exact trial count stays. A failure (the
    child's, or a short recording) leaves its message in ``failed`` for the waiting workers.

    Args:
        case: The probe case.
        path: Where the finished recording goes.
        failed: Where a failure's message goes.
        attempt: Makes the recording into the partial file (tests pass a stand-in); None is
            ``record_attempt``, the probe's child process.

    Raises:
        AssertionError: The child failed, or the recording lost a trial.

    """
    attempt = record_attempt if attempt is None else attempt
    partial = path.with_suffix('.partial')
    child_failure = attempt(case, partial=partial)
    if child_failure is not None:
        failed.write_text(child_failure, encoding='utf-8')
    assert child_failure is None, child_failure
    trial_count = len(trial_chunks(read_recording(partial), case=case))
    if trial_count == TRIAL_COUNT:
        partial.replace(path)
        return
    partial.unlink()
    message = (
        f'the recording of {case} holds {trial_count} trials, not {TRIAL_COUNT}: two trials '
        'merged or one was never recorded, though the probe keeps its time in mixer chunks'
    )
    failed.write_text(message, encoding='utf-8')
    raise AssertionError(message)


class ProbeRun(BaseModel):
    """What one run of the probe's child process left: its exit status, output and environment."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    returncode: int
    output: str
    sdl_environment: dict[str, str]

    @property
    def failure(self) -> str | None:
        """The child's output when it failed (or its exit status, when it printed nothing).

        Returns:
            The failure's text, or None when the child exited 0.
        """
        if self.returncode != 0:
            return self.output or f'exit {self.returncode}'
        return None


def run_probe(case: str, *, partial: Path) -> ProbeRun:
    """Run a probe case once, through SDL's disk audio driver in a child process.

    The output is kept whether or not the child failed: on Windows (CircleCI job 9157,
    2026-12-28) the child exited 0 and left no recording, and its output was thrown away.

    Returns:
        The child's exit status, its output and the SDL_* variables it was given.
    """
    environment = {
        **os.environ,
        'SDL_AUDIODRIVER': 'disk',
        'SDL_DISKAUDIOFILE': str(partial),
        'SDL_VIDEODRIVER': 'dummy',
    }
    result = run_command(
        command=[sys.executable, '-m', channel_fade_probe.__name__, case],
        environment=environment,
        timeout_seconds=RECORDING_TIMEOUT_SECONDS,
        capture_output=OutputCapture.TOGETHER,
        working_directory=REPOSITORY_ROOT,
    )
    return ProbeRun(
        returncode=result.returncode,
        output=result.stdout or '',
        sdl_environment={
            name: value for name, value in environment.items() if name.startswith('SDL_')
        },
    )


def record_attempt(case: str, *, partial: Path) -> str | None:
    """Record a probe case once, through SDL's disk audio driver in a child process.

    Returns:
        The child's output when it failed (or its exit status, when it printed nothing), else
        None: the recording is in ``partial``.

    """
    return run_probe(case, partial=partial).failure


def read_recording(path: Path) -> np.ndarray:
    """The disk driver's raw signed 16-bit stereo file as its left channel.

    Returns:
        The left channel, -1..1.
    """
    raw = np.fromfile(path, dtype='<i2')
    return raw[: raw.size - raw.size % 2].reshape(-1, 2)[:, 0].astype(np.float64) / INT16_SCALE


def trial_chunks(samples: np.ndarray, *, case: str) -> list[range]:
    """The mixer chunks of each trial, split where the probe starts a trial.

    The probe starts every trial, and only a trial, by playing the case's first tone
    (``channel_fade_probe.tones_for``) on a silent channel; inside a trial a silence is followed
    by the stealer's tone or by nothing (a halted fade sounds again only at the next trial). So a
    silence of at least TRIAL_SEPARATING_SAMPLES separates two trials when the case's first tone
    starts after it (``onset_tone``), whatever its length: a late wake-up can stretch the silence
    inside a delayed steal past a silence between trials that a starved disk driver shortened
    (CircleCI job 7461, 2026-12-13), so the longest silences are not the separating ones. A
    silence between trials shorter than TRIAL_SEPARATING_SAMPLES merges two trials into one:
    ``record`` records such a recording again, and the callers' count check catches one that
    reaches them. In a single-tone case (bus-fade, crt-skip) the onset check is vacuous: the one
    tone always follows, so every silence of at least TRIAL_SEPARATING_SAMPLES separates, and a
    stall that long inside a trial adds a trial, which the same count checks catch. The 100 ms
    floor is kept as it was: no real recording has been measured with a lower one.
    The disk driver writes whole chunks from the file's start, so chunk ``i`` is samples
    ``i * 512 .. (i + 1) * 512``.

    Args:
        samples: The recording's left channel (``read_recording``).
        case: The probe case the recording plays.

    Returns:
        Each trial's chunk indices, from its first sounding chunk to its last.
    """
    sounding = np.flatnonzero(samples)
    frequencies = tones_for(case)
    first_tone = frequencies[0]
    gaps = [
        (start, length)
        for start, length in find_silent_gaps(samples, minimum_samples=TRIAL_SEPARATING_SAMPLES)
        if onset_tone(samples, onset=start + length, frequencies=frequencies) == first_tone
    ]
    starts = [int(sounding[0])] + [start + length for start, length in gaps]
    ends = [start for start, _ in gaps] + [int(sounding[-1]) + 1]
    return [
        range(start // DEFAULT_BUFFER_SAMPLES, -(-end // DEFAULT_BUFFER_SAMPLES))
        for start, end in zip(starts, ends, strict=True)
    ]


def onset_tone(samples: np.ndarray, *, onset: int, frequencies: tuple[float, ...]) -> float:
    """Which of the case's tones starts at ``onset``: the strongest in the chunk's length from it.

    The window starts where the sound does, not on the chunk grid, so it holds the tone's attack
    and nothing before it; past the recording's end it reads as silence.

    Args:
        samples: The recording's left channel.
        onset: The first sounding sample after a silence.
        frequencies: The case's tones (``channel_fade_probe.tones_for``).

    Returns:
        The frequency of the strongest tone.
    """
    window = np.zeros(DEFAULT_BUFFER_SAMPLES)
    piece = samples[onset : onset + DEFAULT_BUFFER_SAMPLES]
    window[: piece.size] = piece
    amplitudes = [
        float(tone_amplitudes(window[np.newaxis, :], frequency=frequency)[0])
        for frequency in frequencies
    ]
    return frequencies[int(np.argmax(amplitudes))]


def worst_step_ratio(samples: np.ndarray, *, case: str) -> float:
    """Feature spec 16.1's discontinuity metric over a recording.

    Returns:
        The largest sample-to-sample step relative to the case's tones' own largest step.
    """
    return float(np.max(np.abs(np.diff(samples)))) / own_largest_step(case)


def chunk_levels(samples: np.ndarray, *, frequency: float | None = None) -> np.ndarray:
    """The level of each mixer chunk, as a fraction of a centred tone's full level.

    Without a frequency, the chunk's peak. With one, that tone's amplitude in the chunk: a
    single-frequency DFT under a Hann window (the window keeps the other probe tone, 220 Hz and
    more than two DFT bins away, out of the estimate).

    Returns:
        One level per chunk.
    """
    whole = samples[: samples.size - samples.size % DEFAULT_BUFFER_SAMPLES]
    chunks = whole.reshape(-1, DEFAULT_BUFFER_SAMPLES)
    if frequency is None:
        return np.max(np.abs(chunks), axis=1) / CENTRED_FULL_LEVEL
    return tone_amplitudes(chunks, frequency=frequency) / CENTRED_FULL_LEVEL


def tone_amplitudes(chunks: np.ndarray, *, frequency: float) -> np.ndarray:
    """One tone's amplitude in each row of ``chunks``: a single-frequency DFT under a Hann window.

    Args:
        chunks: Rows of DEFAULT_BUFFER_SAMPLES samples.
        frequency: The tone, in Hz.

    Returns:
        One amplitude per row, in sample units.
    """
    window = np.hanning(DEFAULT_BUFFER_SAMPLES)
    oscillator = np.exp(-2j * np.pi * frequency * np.arange(DEFAULT_BUFFER_SAMPLES) / RATE)
    # An elementwise sum, not ``chunks @ ...``: the complex matmul goes through the system BLAS
    # (Accelerate on macOS), which raises a spurious "divide by zero encountered in matmul" on
    # chunks of silence (reproduced on numpy's own zeros, 2026-11-02)
    return 2.0 * np.abs(np.sum(chunks * (window * oscillator), axis=1)) / np.sum(window)


def action_chunk(levels: np.ndarray, chunks: range) -> int:
    """The trial's first chunk below full level after its tone reached full level.

    A trial's tone plays at full level until the case acts; this chunk is the first the action
    changed. A late mixer thread can miss a short fade's plateaus: the channel halts, the halt's
    silence separates the trials, and no chunk of the trial is below full level.

    Returns:
        The chunk's index in the recording, or ``chunks.stop`` if no chunk is below full level.
    """
    trial = levels[chunks.start : chunks.stop]
    at_full = trial >= 1.0 - LEVEL_TOLERANCE
    first_full = int(np.argmax(at_full))
    below_full = ~at_full[first_full:]
    if not below_full.any():
        return chunks.stop
    return chunks.start + first_full + int(np.argmax(below_full))


def delayed_steal_trials(
    *, stolen: np.ndarray, stealer: np.ndarray, recorded_trials: list[range]
) -> int:
    """Count the trials whose stealer is absent from the first chunk the fade changed.

    Returns:
        How many trials put the stealer after the fade's first chunk.
    """
    return sum(
        bool(stealer[action_chunk(stolen, chunks)] <= ABSENT_LEVEL) for chunks in recorded_trials
    )


def steal_stealer_arrival_offset(
    *, stolen: np.ndarray, stealer: np.ndarray, chunks: range
) -> int | None:
    """How many chunks after the action chunk a cut steal's stealer arrived, or None if no cut.

    The stolen tone is absent from the action chunk and from every chunk after it to the trial's
    end (no fade tail), and the stealer arrives in the action chunk or the next one
    (``LATEST_STEALER_ARRIVAL_CHUNKS``) and keeps sounding for ``STEALER_SUSTAIN_CHUNKS`` chunks,
    all inside the trial. A level of exactly ``ABSENT_LEVEL`` is absent.

    The action chunk may be silent in both tones: since #422 the probe starts the stealer with
    ``start_at_gains`` (stop, mute, play, gains), and a mixer chunk mixed anywhere between its stop
    and its gains holds neither tone. What the recording shows is the stop-then-play start cutting
    the stolen voice; it does not test a bare ``play`` after ``fadeout(10)``
    (bugs/2026-12-22-the-steal-benchmark-met-the-start-mute-window.md).

    Returns:
        0 when the stealer is in the action chunk, 1 when it came a chunk late, None when the
        trial shows no cut, or a stealer that did not arrive or did not stay.
    """
    first_changed = action_chunk(stolen, chunks)
    if first_changed >= chunks.stop or np.any(stolen[first_changed : chunks.stop] > ABSENT_LEVEL):
        return None
    stealer_present = stealer[: chunks.stop] > ABSENT_LEVEL
    arrival_window = stealer_present[
        first_changed : min(first_changed + LATEST_STEALER_ARRIVAL_CHUNKS + 1, chunks.stop)
    ]
    if not arrival_window.any():
        return None
    offset = int(np.argmax(arrival_window))
    arrival = first_changed + offset
    sustained = stealer_present[arrival : arrival + STEALER_SUSTAIN_CHUNKS]
    if sustained.size == STEALER_SUSTAIN_CHUNKS and bool(sustained.all()):
        return offset
    return None


def steal_cut_the_stolen_voice(*, stolen: np.ndarray, stealer: np.ndarray, chunks: range) -> bool:
    """Whether the stolen tone was cut at the action chunk and the stealer took over in time.

    One trial's check (``steal_stealer_arrival_offset`` is not None). Only
    tests/audio/test_channel_fades.py's per-trial tests use it, to state what one trial must show;
    the benchmark calls ``check_steal_immediate_trials``, which also holds a recording's trials to
    ``MINIMUM_ON_TIME_STEAL_TRIALS``.

    Returns:
        True when the trial shows a cut and a stealer that came in time and stayed.
    """
    return steal_stealer_arrival_offset(stolen=stolen, stealer=stealer, chunks=chunks) is not None


def check_steal_immediate_trials(
    *, stolen: np.ndarray, stealer: np.ndarray, recorded_trials: list[range], case: str
) -> None:
    """Check every trial cut the stolen voice, and that most had the stealer in the action chunk.

    Each trial whose stealer arrived a chunk late is logged at ERROR level first (naming the
    case, the trial, the action chunk and the arrival chunk), so the log shows it whether or not
    the check then fails.

    Args:
        stolen: The stolen tone's chunk levels.
        stealer: The stealer tone's chunk levels.
        recorded_trials: Each trial's chunk range.
        case: The steal case, named in the log and the failure.

    Raises:
        AssertionError: A trial shows no cut or no lasting stealer, or fewer than
            ``MINIMUM_ON_TIME_STEAL_TRIALS`` trials have the stealer in the action chunk.
    """
    offsets = [
        steal_stealer_arrival_offset(stolen=stolen, stealer=stealer, chunks=chunks)
        for chunks in recorded_trials
    ]
    for trial, (chunks, offset) in enumerate(zip(recorded_trials, offsets, strict=True), start=1):
        if offset:
            first_changed = action_chunk(stolen, chunks)
            LOG.error(
                '%s: trial %d: the stealer arrived %d chunk(s) after the action chunk '
                '(action chunk %d, arrival chunk %d): the start_at_gains mute window',
                case,
                trial,
                offset,
                first_changed,
                first_changed + offset,
            )
    failed = [trial for trial, offset in enumerate(offsets, start=1) if offset is None]
    if failed:
        message = f'{case}: trials {failed} did not cut the stolen voice or lost their stealer'
        raise AssertionError(message)
    on_time = sum(offset == 0 for offset in offsets)
    if on_time < MINIMUM_ON_TIME_STEAL_TRIALS:
        message = (
            f'{case}: {on_time} of {len(offsets)} trials had the stealer on time (in the action '
            f'chunk), fewer than {MINIMUM_ON_TIME_STEAL_TRIALS}: a steal that is always a chunk '
            'late is a delay that came back, not the start mute window'
        )
        raise AssertionError(message)


def levels_after_the_action(levels: np.ndarray, chunks: range) -> np.ndarray:
    """A trial's chunk levels from its action chunk to its end.

    Returns:
        The levels.
    """
    return levels[action_chunk(levels, chunks) : chunks.stop]


@dataclasses.dataclass(frozen=True)
class TrialReportRow:
    """One trial's levels in the chunk the steal changed, and what followed.

    Attributes:
        trial: The trial's number, from 1.
        action_chunk: The recording's chunk the steal first changed (``action_chunk``).
        stolen_level: The stolen tone's level in that chunk.
        stealer_level: The stealer tone's level in that chunk.
        stealer_absent: Whether the stealer is absent from that chunk (a delayed steal).
        stealer_sounds_from_then_on: Whether the stealer sounds in a chunk from that one to the
            trial's end.
        arrival_offset: The steal-immediate check's measure (``steal_stealer_arrival_offset``):
            chunks from the action chunk to the stealer's arrival, 0 on time and 1 in the start
            mute window, None when the trial is not a cut steal with a lasting stealer (always
            so in a delayed steal's report, whose stealer is meant to be absent from that chunk).

    """

    trial: int
    action_chunk: int
    stolen_level: float
    stealer_level: float
    stealer_absent: bool
    stealer_sounds_from_then_on: bool
    arrival_offset: int | None


def trial_report_rows(samples: np.ndarray, *, case: str) -> list[TrialReportRow]:
    """Describe every trial of a steal recording, whether or not its relation held.

    Args:
        samples: The recording's left channel.
        case: The steal case the recording plays.

    Returns:
        One row per recorded trial.
    """
    stolen = chunk_levels(samples, frequency=channel_fade_probe.STOLEN_TONE_HZ)
    stealer = chunk_levels(samples, frequency=channel_fade_probe.STEALER_TONE_HZ)
    rows = []
    for trial, chunks in enumerate(trial_chunks(samples, case=case), start=1):
        first_changed = action_chunk(stolen, chunks)
        rows.append(
            TrialReportRow(
                trial=trial,
                action_chunk=first_changed,
                stolen_level=float(stolen[first_changed]),
                stealer_level=float(stealer[first_changed]),
                stealer_absent=bool(stealer[first_changed] <= ABSENT_LEVEL),
                stealer_sounds_from_then_on=bool(
                    np.any(stealer[first_changed : chunks.stop] > ABSENT_LEVEL)
                ),
                arrival_offset=steal_stealer_arrival_offset(
                    stolen=stolen, stealer=stealer, chunks=chunks
                ),
            )
        )
    return rows


def trial_report_path(*, case: str, directory: Path = TRIAL_REPORT_DIRECTORY) -> Path:
    """Return where a case's report goes: ``<directory>/channel-fade-<case>.md``.

    Returns:
        The report's path.
    """
    return directory / f'channel-fade-{case}.md'


def trial_report_text(*, rows: list[TrialReportRow], case: str) -> str:
    """Format the rows as a Markdown table.

    Returns:
        The report, ending in a newline.
    """
    lines = [
        f'Channel fade relations: {case}',
        '',
        (
            '| Trial | Action chunk | Stolen level | Stealer level | Stealer absent '
            '| Stealer sounds from then on | Stealer arrival (chunks after the action) |'
        ),
        '|---:|---:|---:|---:|---|---|---:|',
        *(
            f'| {row.trial} | {row.action_chunk} | {row.stolen_level:.3f} '
            f'| {row.stealer_level:.3f} | {"yes" if row.stealer_absent else "no"} '
            f'| {"yes" if row.stealer_sounds_from_then_on else "no"} '
            f'| {"none" if row.arrival_offset is None else row.arrival_offset} |'
            for row in rows
        ),
        '',
    ]
    return '\n'.join(lines)


def write_trial_report(
    samples: np.ndarray, *, case: str, directory: Path = TRIAL_REPORT_DIRECTORY
) -> tuple[Path, str]:
    """Write every trial of a recording to ``<directory>/channel-fade-<case>.md``.

    Returns:
        The report's path and its text.
    """
    text = trial_report_text(rows=trial_report_rows(samples, case=case), case=case)
    path = trial_report_path(case=case, directory=directory)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')
    return path, text


def off_grid(positions: np.ndarray | list[int], *, allowed_offsets: frozenset[int]) -> list[int]:
    """Return the positions whose offset within a mixer chunk is not one of ``allowed_offsets``.

    Returns:
        The off-grid positions, in order.
    """
    return [
        int(position)
        for position in positions
        if int(position) % DEFAULT_BUFFER_SAMPLES not in allowed_offsets
    ]


def keep_failed_recording(
    recording: Path, *, case: str, kept_directory: Path = FAILED_RECORDING_DIRECTORY
) -> Path:
    """Copy a failing case's recording, byte for byte, to ``channel-fade-<case>.raw`` there.

    Returns:
        The kept copy.
    """
    kept_directory.mkdir(parents=True, exist_ok=True)
    kept = kept_directory / f'channel-fade-{case}.raw'
    shutil.copyfile(recording, kept)
    return kept


@contextlib.contextmanager
def recording_kept_on_failure(
    recording: Path, *, case: str, kept_directory: Path = FAILED_RECORDING_DIRECTORY
) -> Generator[None]:
    """Keep the recording (``keep_failed_recording``) when anything inside fails.

    The steal benchmarks record, report and assert inside it: their recording lives in pytest's
    temporary folder, which CI discards, so without this a failure leaves only its trial report
    (CircleCI job 7461 kept nothing:
    bugs/2026-12-13-channel-fade-trials-split-at-a-silence-inside-a-trial.md). The failure is
    raised again with a note naming the copy. A failure before the recording is finished (the
    child failed, or the recording lost a trial: ``record``) leaves no file to keep, only its
    ``<case>.failed`` message; the note says so.

    Args:
        recording: The case's recording file.
        case: The probe case.
        kept_directory: Where it is kept (``FAILED_RECORDING_DIRECTORY``).

    Yields:
        Nothing; the body records, reports and asserts.
    """
    try:
        yield
    except Exception as failure:
        if recording.is_file():
            kept = keep_failed_recording(recording, case=case, kept_directory=kept_directory)
            failure.add_note(f'{case}: the recording is kept at {kept}')
        else:
            failure.add_note(f'{case}: no finished recording to keep ({recording} was not made)')
        raise


def check_on_the_chunk_grid(
    samples: np.ndarray,
    *,
    case: str,
    recording: Path,
    kept_directory: Path = FAILED_RECORDING_DIRECTORY,
) -> None:
    """Fail, keeping the recording and naming every off-grid position, unless all are on the grid.

    Every level step must fall on a mixer chunk boundary and every discontinuity spike beside
    one. A failure on CircleCI's Windows machines (jobs 5594 and 6450,
    bugs/2026-11-24-channel-fade-step-off-a-chunk-boundary-on-windows.md) said only ``assert
    False``: this names each off-grid position with its chunk and offset, and the recording's
    length in chunks. A healthy recording is whole chunks (the disk driver writes whole chunks
    from the file's start), so a length that is not tells a lost or repeated partial chunk, which
    shifts everything after it, from a mixer changing a level inside a chunk.

    Args:
        samples: The recording's left channel (``read_recording``).
        case: The probe case.
        recording: The recording's file, copied into ``kept_directory`` on a failure.
        kept_directory: Where a failing recording is kept (``FAILED_RECORDING_DIRECTORY``).

    Raises:
        AssertionError: A step or spike is off the grid; the message names them and where the
            recording was kept.

    """
    steps = np.flatnonzero(np.abs(np.diff(samples)) > own_largest_step(case)) + 1
    off_grid_steps = off_grid(steps, allowed_offsets=STEP_OFFSETS)
    off_grid_spikes = off_grid(find_discontinuities(samples), allowed_offsets=SPIKE_OFFSETS)
    if not off_grid_steps and not off_grid_spikes:
        return
    kept = keep_failed_recording(recording, case=case, kept_directory=kept_directory)
    whole_chunks, remainder = divmod(samples.size, DEFAULT_BUFFER_SAMPLES)
    length = (
        f'{whole_chunks} whole chunks'
        if remainder == 0
        else f'{whole_chunks} chunks and {remainder} frames (not whole: part of a chunk was '
        'lost or repeated)'
    )
    message = (
        f'{case}: off the {DEFAULT_BUFFER_SAMPLES}-frame chunk grid: '
        f'{off_grid_text(off_grid_steps)} of {steps.size} steps, '
        f'{off_grid_text(off_grid_spikes)} spikes. The recording is {samples.size} frames, '
        f'{length}; kept at {kept}'
    )
    raise AssertionError(message)


def check_no_chunk_louder_than_its_gains(
    samples: np.ndarray,
    *,
    case: str,
    recording: Path,
    kept_directory: Path = FAILED_RECORDING_DIRECTORY,
) -> None:
    """Fail, keeping the recording and naming each one, if a chunk is louder than its tone's gains.

    Every probe tone plays centered at full volume, so no chunk's peak may pass
    ``CENTRED_FULL_LEVEL`` (by more than ``LEVEL_TOLERANCE``). A tone started by ``Channel.play``
    and then its two-argument gains played at gain 1.0 on both sides in every chunk the mixer
    thread mixed between the two calls, 1.414 of the centered level: CircleCI's Windows job 8588
    recorded three (bugs/2026-11-24-channel-fade-step-off-a-chunk-boundary-on-windows.md), whose
    tone then read as hundreds of off-grid steps. This holds however late the mixer thread or the
    probe runs, once the start is ``start_at_gains``.

    Args:
        samples: The recording's left channel (``read_recording``).
        case: The probe case.
        recording: The recording's file, copied into ``kept_directory`` on a failure.
        kept_directory: Where a failing recording is kept (``FAILED_RECORDING_DIRECTORY``).

    Raises:
        AssertionError: A chunk is louder than its gains; the message names each with its level
            and where the recording was kept.

    """
    levels = chunk_levels(samples)
    loud = np.flatnonzero(levels > 1.0 + LEVEL_TOLERANCE)
    if loud.size == 0:
        return
    kept = keep_failed_recording(recording, case=case, kept_directory=kept_directory)
    listed = ', '.join(
        f'chunk {chunk} at {levels[chunk]:.3f}' for chunk in loud[:LISTED_OFF_GRID_POSITIONS]
    )
    more = ', ...' if loud.size > LISTED_OFF_GRID_POSITIONS else ''
    message = (
        f"{case}: {loud.size} chunks louder than their tone's gains (1.000 is a centered tone at "
        f'full volume): {listed}{more}; kept at {kept}'
    )
    raise AssertionError(message)


def off_grid_text(positions: list[int]) -> str:
    """Describe off-grid positions: how many, then the first few with their chunk and offset.

    Returns:
        ``0``, or ``2 (frame 1029: chunk 2 + 5, frame 2050: chunk 4 + 2)``.
    """
    if not positions:
        return '0'
    listed = ', '.join(
        f'frame {position}: chunk {position // DEFAULT_BUFFER_SAMPLES} + '
        f'{position % DEFAULT_BUFFER_SAMPLES}'
        for position in positions[:LISTED_OFF_GRID_POSITIONS]
    )
    more = ', ...' if len(positions) > LISTED_OFF_GRID_POSITIONS else ''
    return f'{len(positions)} ({listed}{more})'
