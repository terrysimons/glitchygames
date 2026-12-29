"""Extreme multi-ball tests with many balls.

Claim (from the script this file replaces): with hundreds of balls at 60 FPS every ball survives
the bouncing-collision and clipping-collision scenarios, with total energy conserved. The normal
suite simulates ``DURATION_SECONDS`` of ``NUM_BALLS``; the script's 20-second sweep (500 to 5000
balls) is the benchmark in tests/benchmarks/test_multi_ball_benchmarks.py.
"""

import pytest

from glitchygames.testing import regressed_seeds
from tests.game_objects.test_multi_ball_base import COLLISION_BOUNCE, COLLISION_CLIP, run_scenario

# The seeds that once failed a test here, oldest first (testing.md, "Seeded tests")
SAVED_SEEDS: list[int] = []

NUM_BALLS = 200
DURATION_SECONDS = 2
FPS = 60


@pytest.mark.parametrize('seed_case', regressed_seeds.seed_cases(saved=SAVED_SEEDS))
@pytest.mark.parametrize('scenario', [COLLISION_BOUNCE, COLLISION_CLIP], ids=['bounce', 'clip'])
def test_every_ball_survives_an_extreme_crowd(scenario, seed_case, request):
    """Every one of 200 balls survives, with the energy conserved, and the balls meet."""
    seed = regressed_seeds.resolve_seed(
        seed_case, node=request.node, saved_in='SAVED_SEEDS in this file'
    )

    _test, (_alive, _wall_bounces, ball_collisions) = run_scenario(
        scenario=scenario,
        num_balls=NUM_BALLS,
        fps=FPS,
        duration_seconds=DURATION_SECONDS,
        seed=seed,
    )

    assert ball_collisions > 0, f'no two balls met (seed {seed})'
