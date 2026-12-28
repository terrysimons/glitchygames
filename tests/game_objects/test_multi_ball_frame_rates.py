"""Multi-ball tests at different frame rates.

Claim (from the script this file replaces): at 30, 60 and 120 FPS and with the frame time not
mattering (``float('inf')``: a 1 ms step), five balls survive the wall, the bouncing-collision
and the clipping-collision scenarios, with their total energy conserved. The normal suite
simulates ``DURATION_SECONDS`` of each; the script's long sweep (60 to 300 simulated seconds)
is the benchmark in tests/benchmarks/test_multi_ball_benchmarks.py.
"""

import pytest

from glitchygames.testing import regressed_seeds
from tests.game_objects.test_multi_ball_base import SCENARIOS, run_scenario

# The seeds that once failed a test here, oldest first (testing.md, "Seeded tests")
SAVED_SEEDS: list[int] = []

FRAME_RATES = (30, 60, 120, float('inf'))
DURATION_SECONDS = 2
NUM_BALLS = 5


@pytest.mark.parametrize('seed_case', regressed_seeds.seed_cases(saved=SAVED_SEEDS))
@pytest.mark.parametrize('scenario', SCENARIOS, ids=[scenario[0] for scenario in SCENARIOS])
@pytest.mark.parametrize('fps', FRAME_RATES, ids=[f'{fps}fps' for fps in FRAME_RATES])
def test_balls_survive_at_every_frame_rate(fps, scenario, seed_case, request):
    """Every ball survives each scenario at each frame rate, and the energy is conserved."""
    seed = regressed_seeds.resolve_seed(
        seed_case, node=request.node, saved_in='SAVED_SEEDS in this file'
    )

    run_scenario(
        scenario=scenario,
        num_balls=NUM_BALLS,
        fps=fps,
        duration_seconds=DURATION_SECONDS,
        seed=seed,
    )
