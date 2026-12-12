r"""Measure whether each golden trace's current run draws its sprites in the baseline's order.

For each game in ``GOLDEN_TRACE_GAMES`` (scripts/record_golden_traces.py), this runs the game's
golden input script through the engine's harness (``record_trace``, under the baselines' seed,
as ``tests/world/test_golden_traces.py`` does) and compares every frame with the baseline in
``tests/world/golden/``:

- the draw order, by the replay's own rule (``glitchygames.replay.driver.draw_order_difference``:
  the sprites visible in both runs, in group order), listing each frame that differs with the
  pair of sprites drawn the other way round;
- the whole group order, invisible sprites included (no rule compares it; it shows whether an
  order change hides behind invisible sprites);
- how many frames list other visible sprites (culling and hiding, which the test's
  ``EXPECTED_DIFFERENCES`` explain), for context.

It changes nothing and records nothing. Run it before changing how sprites are ordered (a depth
sort, layers, the order sprites are added in) or how the comparison treats order, to see what
the golden traces would say; it is how the draw-order comparison was measured before it was
turned on (the owner, 2026-11-24: no game's order differed, in any of the 900 frames).

Usage (from the repository root):

    SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy uv run python -m \
        scripts.measure_golden_trace_draw_order [GAME_KEY ...]

Exit codes: ``ExitCode.SUCCESS`` when no game's draw order differs, ``ExitCode.REPLAY_DIVERGED``
when any does; an unknown game key is an argument error (``ExitCode.ARGUMENT_PARSER_ERROR``).
"""

from __future__ import annotations

import argparse
import sys
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict

from glitchygames.exit_codes import ExitCode
from glitchygames.replay.driver import DrawOrderPair, draw_order_difference
from glitchygames.replay.tools.golden_traces import RANDOM_SEED, record_trace
from glitchygames.tracing import read_trace
from scripts.record_golden_traces import (
    GAME_SCENES,
    GOLDEN_TRACE_GAMES,
    SCRIPT_BUILDERS,
    golden_path,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

# How many differing frames are listed per game (the counts cover them all)
LISTED_FRAMES = 5


class DrawOrderFrame(BaseModel):
    """One frame whose draw order differs: the pair, as the baseline and the run drew it.

    Attributes:
        frame: The frame number.
        baseline: The pair in the baseline's order.
        current: The same pair in the current run's order.

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    frame: int
    baseline: DrawOrderPair
    current: DrawOrderPair


class DrawOrderMeasurement(BaseModel):
    """How a current run's order compares with its baseline's, frame by frame.

    Attributes:
        frames_compared: How many frames both traces hold.
        draw_order_frames: The frames whose draw order differs (the replay's rule).
        group_order_frame_count: How many frames list their sprites in another order, invisible
            sprites included.
        visible_set_frame_count: How many frames list other visible sprites.

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    frames_compared: int
    draw_order_frames: list[DrawOrderFrame]
    group_order_frame_count: int
    visible_set_frame_count: int


def _visible_ids(*, frame: dict[str, Any]) -> set[str]:
    return {sprite['id'] for sprite in frame['sprites'] if sprite['visible']}


def _group_order(*, frame: dict[str, Any]) -> list[str]:
    return [sprite['id'] for sprite in frame['sprites']]


def measure_trace(*, baseline: dict[str, Any], current: dict[str, Any]) -> DrawOrderMeasurement:
    """Compare a current trace's order with its baseline's, frame by frame.

    Args:
        baseline: The baseline trace (``frames``, each with ``frame`` and ``sprites``).
        current: The current run's trace.

    Returns:
        The measurement, over the frames both hold.

    """
    draw_order_frames: list[DrawOrderFrame] = []
    group_order_frame_count = 0
    visible_set_frame_count = 0
    frame_pairs = list(zip(baseline['frames'], current['frames'], strict=False))
    for baseline_frame, current_frame in frame_pairs:
        pairs = draw_order_difference(
            recorded_sprites=baseline_frame['sprites'], replayed_sprites=current_frame['sprites']
        )
        if pairs is not None:
            draw_order_frames.append(
                DrawOrderFrame(frame=baseline_frame['frame'], baseline=pairs[0], current=pairs[1])
            )
        if _group_order(frame=baseline_frame) != _group_order(frame=current_frame):
            group_order_frame_count += 1
        if _visible_ids(frame=baseline_frame) != _visible_ids(frame=current_frame):
            visible_set_frame_count += 1
    return DrawOrderMeasurement(
        frames_compared=len(frame_pairs),
        draw_order_frames=draw_order_frames,
        group_order_frame_count=group_order_frame_count,
        visible_set_frame_count=visible_set_frame_count,
    )


def describe_measurement(*, game_key: str, measurement: DrawOrderMeasurement) -> list[str]:
    """Describe a game's measurement: one summary line, then up to ``LISTED_FRAMES`` frames.

    Returns:
        The lines.

    """
    summary = (
        f'{game_key}: {measurement.frames_compared} frames; draw order differs in '
        f'{len(measurement.draw_order_frames)}; group order (invisible sprites included) in '
        f'{measurement.group_order_frame_count}; visible sprites differ in '
        f'{measurement.visible_set_frame_count}'
    )
    lines = [summary]
    lines.extend(
        f'  frame {frame.frame}: baseline {frame.baseline}, current {frame.current}'
        for frame in measurement.draw_order_frames[:LISTED_FRAMES]
    )
    return lines


def argument_parser() -> argparse.ArgumentParser:
    """Build the command line's parser.

    Returns:
        The parser.

    """
    parser = argparse.ArgumentParser(
        prog='python -m scripts.measure_golden_trace_draw_order',
        description="Compare each golden trace's current run's draw order with its baseline's.",
    )
    parser.add_argument(
        'game_keys',
        nargs='*',
        metavar='GAME_KEY',
        help=f'the games to measure (default: all of {", ".join(sorted(GOLDEN_TRACE_GAMES))})',
    )
    return parser


def run(*, arguments: Sequence[str]) -> ExitCode:
    """Measure the games named (all by default) and print what each shows.

    Returns:
        ``ExitCode.SUCCESS`` when no draw order differs, else ``ExitCode.REPLAY_DIVERGED``.

    """
    parser = argument_parser()
    game_keys = parser.parse_args(arguments).game_keys or sorted(GOLDEN_TRACE_GAMES)
    unknown_keys = sorted(set(game_keys) - set(GOLDEN_TRACE_GAMES))
    if unknown_keys:
        # argparse exits with ExitCode.ARGUMENT_PARSER_ERROR
        parser.error(f'no golden trace for {", ".join(unknown_keys)}')
    any_draw_order_differs = False
    for game_key in game_keys:
        baseline = read_trace(path=golden_path(game_key))
        current = record_trace(
            scene_class=GAME_SCENES[game_key],
            script=SCRIPT_BUILDERS[game_key](),
            frame_count=len(baseline['frames']),
            random_seed=RANDOM_SEED,
        )
        measurement = measure_trace(baseline=baseline, current=current)
        any_draw_order_differs = any_draw_order_differs or bool(measurement.draw_order_frames)
        lines = describe_measurement(game_key=game_key, measurement=measurement)
        sys.stdout.write(''.join(f'{line}\n' for line in lines))
    return ExitCode.REPLAY_DIVERGED if any_draw_order_differs else ExitCode.SUCCESS


def main() -> None:
    """Run from the command line, exiting with the run's exit code."""
    sys.exit(run(arguments=sys.argv[1:]))


if __name__ == '__main__':
    main()
