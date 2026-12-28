"""PaddleSlap's multi-ball sweeps: the long runs the three multi-ball scripts used to make.

The normal suite runs a representative, short case of each claim
(tests/game_objects/test_multi_ball_frame_rates.py, ``_high_density.py`` and ``_extreme.py``); this
file runs the scripts' full sweeps, which simulate up to 300 seconds of play and hundreds of
balls. A sweep case holds the same claims as the short ones (every ball survives, the total energy
is conserved: ``run_scenario``) and measures how long the run takes. It runs only under
``--benchmark-only`` (``nox -s performance-test``) and is skipped otherwise: pytest-benchmark's own
switch is not enough, as it turns benchmarks off only under xdist
(tests/benchmarks/test_logging_cost.py says the same).

The scripts' extreme sweep went up to 2000 and 5000 balls. Every pair of balls is tested every
frame, so the cost grows with the square of the ball count: about 3.4 seconds per simulated second
at 500 balls here, so 5000 balls would take about two hours per scenario. The sweep stops at 1000
balls (about five minutes a scenario); the larger sizes need a faster collision pass, not a wait.
"""

from __future__ import annotations

import pytest

from tests.game_objects.test_multi_ball_base import (
    COLLISION_BOUNCE,
    COLLISION_CLIP,
    SCENARIOS,
    run_scenario,
)

SEED = 42

# (frames per second, simulated seconds): the frame-rate script's sweep
FRAME_RATE_SWEEP = ((30, 60), (60, 120), (120, 240), (float('inf'), 300))
# (balls, simulated seconds at 60 FPS): the high-density and extreme scripts' sweeps
HIGH_DENSITY_SWEEP = ((10, 30), (25, 30), (50, 30), (100, 30), (200, 30))
EXTREME_SWEEP = ((500, 20), (1000, 20))


def _skip_unless_benchmarking(request: pytest.FixtureRequest) -> None:
    if not request.config.getoption('benchmark_only'):
        pytest.skip('simulates minutes of play: run with --benchmark-only')


@pytest.mark.parametrize('scenario', SCENARIOS, ids=[scenario[0] for scenario in SCENARIOS])
@pytest.mark.parametrize(
    ('fps', 'duration_seconds'),
    FRAME_RATE_SWEEP,
    ids=[f'{fps}fps-{seconds}s' for fps, seconds in FRAME_RATE_SWEEP],
)
def test_frame_rate_sweep(benchmark, request, fps, duration_seconds, scenario):
    """Five balls survive a long run at each frame rate."""
    _skip_unless_benchmarking(request)

    benchmark.pedantic(
        run_scenario,
        kwargs={
            'scenario': scenario,
            'num_balls': 5,
            'fps': fps,
            'duration_seconds': duration_seconds,
            'seed': SEED,
        },
        rounds=1,
        iterations=1,
    )


@pytest.mark.parametrize('scenario', SCENARIOS, ids=[scenario[0] for scenario in SCENARIOS])
@pytest.mark.parametrize(
    ('num_balls', 'duration_seconds'),
    HIGH_DENSITY_SWEEP,
    ids=[f'{balls}balls-{seconds}s' for balls, seconds in HIGH_DENSITY_SWEEP],
)
def test_high_density_sweep(benchmark, request, num_balls, duration_seconds, scenario):
    """Every ball survives thirty seconds at each density."""
    _skip_unless_benchmarking(request)

    benchmark.pedantic(
        run_scenario,
        kwargs={
            'scenario': scenario,
            'num_balls': num_balls,
            'fps': 60,
            'duration_seconds': duration_seconds,
            'seed': SEED,
        },
        rounds=1,
        iterations=1,
    )


@pytest.mark.parametrize('scenario', [COLLISION_BOUNCE, COLLISION_CLIP], ids=['bounce', 'clip'])
@pytest.mark.parametrize(
    ('num_balls', 'duration_seconds'),
    EXTREME_SWEEP,
    ids=[f'{balls}balls-{seconds}s' for balls, seconds in EXTREME_SWEEP],
)
def test_extreme_sweep(benchmark, request, num_balls, duration_seconds, scenario):
    """Every ball survives twenty seconds with hundreds of balls."""
    _skip_unless_benchmarking(request)

    benchmark.pedantic(
        run_scenario,
        kwargs={
            'scenario': scenario,
            'num_balls': num_balls,
            'fps': 60,
            'duration_seconds': duration_seconds,
            'seed': SEED,
        },
        rounds=1,
        iterations=1,
    )
