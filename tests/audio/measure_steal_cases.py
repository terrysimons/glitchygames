"""Measure a steal case on this machine, several recordings, every trial reported.

Run as ``uv run python -m tests.audio.measure_steal_cases CASE [RECORDINGS]`` from the repository
root. It records CASE (``channel_fade_probe``'s steal cases) RECORDINGS times (default 3) through
SDL's disk audio driver, as tests/benchmarks/test_channel_fade_relations.py does, and prints one
row per trial: the chunk the action changed, the stolen and stealer levels in it, how many chunks
later the stealer first sounds, whether the stolen tone's fade tail sounds in a chunk after it,
and the step ratio against the discontinuity metric (feature spec 16.1) over the trial.

The triage tool for impl spec 7.1's question: does ``Channel.play`` straight after
``Channel.fadeout(10)`` replace the fading sound at the next chunk? Exit status 0 when every
recording was made; a recording that cannot be made raises, so the exit status is then non-zero.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import numpy as np

from tests.audio.channel_fade_analysis import (
    ABSENT_LEVEL,
    DISCONTINUITY_THRESHOLD,
    action_chunk,
    chunk_levels,
    read_recording,
    record,
    trial_chunks,
)
from tests.audio.channel_fade_probe import (
    DEFAULT_BUFFER_SAMPLES,
    STEAL_BARE_PLAY,
    STEAL_DELAYED,
    STEAL_IMMEDIATE,
    STEALER_TONE_HZ,
    STOLEN_TONE_HZ,
    own_largest_step,
)

STEAL_CASES = (STEAL_IMMEDIATE, STEAL_DELAYED, STEAL_BARE_PLAY)
DEFAULT_RECORDINGS = 3


def trial_rows(samples: np.ndarray, *, case: str) -> list[str]:
    """One text row per trial of a steal recording.

    Returns:
        The rows.
    """
    stolen = chunk_levels(samples, frequency=STOLEN_TONE_HZ)
    stealer = chunk_levels(samples, frequency=STEALER_TONE_HZ)
    rows = []
    for trial, chunks in enumerate(trial_chunks(samples, case=case), start=1):
        action = action_chunk(stolen, chunks)
        later = stealer[action : chunks.stop] > ABSENT_LEVEL
        arrival = int(np.argmax(later)) if later.any() else None
        tail = bool(np.any(stolen[action + 1 : chunks.stop] > ABSENT_LEVEL))
        # From the last sample before the action chunk: a step between chunks is the cut itself
        window = samples[
            action * DEFAULT_BUFFER_SAMPLES - 1 : (action + 4) * DEFAULT_BUFFER_SAMPLES
        ]
        ratio = float(np.max(np.abs(np.diff(window)))) / own_largest_step(case)
        rows.append(
            f'| {trial} | {action} | {stolen[action]:.3f} | {stealer[action]:.3f} '
            f'| {"none" if arrival is None else arrival} | {"yes" if tail else "no"} '
            f'| {ratio:.2f} | {"above" if ratio > DISCONTINUITY_THRESHOLD else "within"} |'
        )
    return rows


def main(argv: list[str]) -> int:
    """Record the case and print every trial.

    Returns:
        0, or 2 for bad arguments.
    """
    if not argv or argv[0] not in STEAL_CASES:
        usage = '|'.join(STEAL_CASES)
        sys.stderr.write(f'usage: python -m tests.audio.measure_steal_cases {usage} [RECORDINGS]\n')
        return 2
    case = argv[0]
    count = int(argv[1]) if len(argv) > 1 else DEFAULT_RECORDINGS
    with tempfile.TemporaryDirectory() as directory:
        for number in range(1, count + 1):
            path = Path(directory) / f'{case}-{number}.raw'
            record(case, path=path, failed=Path(directory) / f'{case}-{number}.failed')
            sys.stdout.write(f'\n{case}, recording {number}\n')
            sys.stdout.write(
                '| Trial | Action chunk | Stolen level | Stealer level | Stealer arrives (chunks '
                'after) | Stolen tail after | Step ratio (window of 4 chunks) | Metric |\n'
                '|---:|---:|---:|---:|---|---|---:|---|\n'
            )
            sys.stdout.write('\n'.join(trial_rows(read_recording(path), case=case)) + '\n')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
