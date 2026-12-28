"""High-density multi-ball tests.

Claim (from the script this file replaces): with many balls (10 to 200) at 60 FPS every ball
survives the wall, bouncing-collision and clipping-collision scenarios with total energy
conserved, and balls do meet when there are many of them. The normal suite simulates
``DURATION_SECONDS`` of ``BALL_COUNTS``; the script's 30-second sweep up to 200 balls is the
benchmark in tests/benchmarks/test_multi_ball_benchmarks.py.
"""

import pytest

from glitchygames.testing import regressed_seeds
from tests.game_objects.test_multi_ball_base import (
    COLLISION_BOUNCE,
    COLLISION_CLIP,
    SCENARIOS,
    run_scenario,
)

# The seeds that once failed a test here, oldest first (testing.md, "Seeded tests")
SAVED_SEEDS: list[int] = []

BALL_COUNTS = (10, 50)
DURATION_SECONDS = 3
FPS = 60


@pytest.mark.parametrize('seed_case', regressed_seeds.seed_cases(saved=SAVED_SEEDS))
@pytest.mark.parametrize('scenario', SCENARIOS, ids=[scenario[0] for scenario in SCENARIOS])
@pytest.mark.parametrize('num_balls', BALL_COUNTS)
def test_every_ball_survives_a_crowd(num_balls, scenario, seed_case, request):
    """Every ball survives each scenario at each density, and the energy is conserved."""
    seed = regressed_seeds.resolve_seed(
        seed_case, node=request.node, saved_in='SAVED_SEEDS in this file'
    )

    run_scenario(
        scenario=scenario,
        num_balls=num_balls,
        fps=FPS,
        duration_seconds=DURATION_SECONDS,
        seed=seed,
    )


@pytest.mark.parametrize('seed_case', regressed_seeds.seed_cases(saved=SAVED_SEEDS))
@pytest.mark.parametrize('scenario', [COLLISION_BOUNCE, COLLISION_CLIP], ids=['bounce', 'clip'])
def test_a_crowd_of_balls_meets_and_bounces_off_the_walls(scenario, seed_case, request):
    """Fifty balls for three seconds hit the walls and each other (collisions switched on)."""
    seed = regressed_seeds.resolve_seed(
        seed_case, node=request.node, saved_in='SAVED_SEEDS in this file'
    )

    _test, (_alive, wall_bounces, ball_collisions) = run_scenario(
        scenario=scenario, num_balls=50, fps=FPS, duration_seconds=DURATION_SECONDS, seed=seed
    )

    assert wall_bounces > 0, f'no ball reached a wall (seed {seed})'
    assert ball_collisions > 0, f'no two balls met (seed {seed})'
