# A Zombies Pool Test Failed Once in a Pre-Push Gate and Has Not Failed Since

- **Description**: On 2026-11-24 the pre-push gate of `fix/paired-worker-close` (1b's branch, whose
  change touches only `scripts/ai_behaviour/paired.py`) failed in `nox -s test-random` on one test:
  `src/games/zombies-aint-my-neighbors/tests/test_zombies_aint_my_neighbors_neighborhood.py::test_no_sprite_file_loads_during_play`,
  `assert scene.zombie_pool.given_back > 0` with `0 > 0` (line 964): in twenty busy seconds of play
  no zombie was handed back to its pool. The run was `--randomly-seed=3699576499
  --randomly-dont-reset-seed -n auto -m 'not wall_clock'` on the owner's Mac (Python 3.15.1), with
  worker `gw5` running the test as its 1,005th; it ended `1 failed, 31217 passed, 10 skipped,
  5 xfailed in 305.29s`. The next gate on the same branch (main merged in, `9b9957c5`) passed.
- **Status**: Resolved 2026-12-16: the test was too strict, and a second failure, which named its
  seed, showed it.
- **Priority**: Low (one failure; it cost a gate run, about five minutes).
- **Root Cause**: The test is too strict; the game is right. It plays twenty seconds and expects a
  zombie to have been beaten by then, but the first ones reach the kids only at about that time. Under
  master seed 9508410638881637979 (the second failure, 2026-12-16, in a pre-push gate of another
  branch that changes nothing in this game) eight zombies stand beside the kids at 20 s and none is
  beaten; four are by 25 s and twelve by 40 s. Replayed with `reset_streams` before `busy_yard()`.
  What was ruled out before that, each by a run that passed:
  - the test alone (`-n0 --dummy-only`): 1 passed;
  - its whole file shuffled under the gate's seed (`-p randomly --randomly-seed=3699576499`):
    141 passed;
  - worker `gw5`'s exact sequence, the 1,005 tests up to and including the failure, serially in
    the gate's order (`-p no:randomly`): 1,005 passed;
  - the same sequence under the gate's seeding (`--randomly-seed=3699576499
    --randomly-dont-reset-seed --randomly-dont-reorganize`), so the global `random` state each test
    inherits is the gate's: 1,005 passed;
  - the engine's master seed: the harness gives every test unseeded streams
    (`tests/harness.py`, so `randomness.seed_engine_random` draws from `secrets.randbits(64)` and
    the test's `OPTIONS` give no `random_seed`), so each run of the test plays a different game.
    Under 200 fixed seeds (0 to 199) and 1,000 reproducible 64-bit seeds
    (`random.Random(20261124)`), injected by patching `randomness.secrets.randbits` (checked to
    reach `engine_random_seed()`): 1,200 passed;
  - wall-clock time: `run()` steps game time in fixed frames (`screen_support.tick_to`), so load
    cannot stretch the twenty seconds.

  What was left then: something present only under the gate's full parallel load, or a master seed
  rarer than about 1 in 1,200 games. It was the seed.
- **Test gap**: The failure reports neither the master seed nor the pool's counters, so the
  failing game cannot be replayed. A test that plays an unseeded game and asserts that something
  happened in it is a property of the seed, checked on one seed per run.
- **Solution**: The test played a fixed 20 s and expected a zombie back in its pool by then, but the
  game's seed decides when the first comes back: over 400 seeds, between 17 and 20.5 s. The
  2026-11-24 failure fits this (`0 > 0` after 20 s), though its seed was never recorded. The test
  now plays at least 20 s, then on until the first zombie is given back, at most 40 s. Every
  assertion stays, and the count of sprite loads covers the whole play. The game itself was not at
  fault and did not change. Since 2026-12-12 a failed test whose master seed was drawn at random
  reports it (`tests/harness.py` `pytest_runtest_makereport`,
  bugs/2026-12-12-zombies-yard-test-played-the-zombies.md), which is what made this one solvable.
- **Known limits**: Only the owner's Mac was used for the reproduction attempts.
- **Sweep**: Not done yet: other tests that play an unseeded game and assert that an event
  happened.
- **Tests**: `test_no_sprite_file_loads_during_play`, with a fresh seed and the saved seed
  9508410638881637979 (first zombie back at 20.38 s) on every run
  (`tests/fixtures/regressed_seeds/`). The saved seed fails when the limit is put back to 20 s.
- **Reporter**: The coordinator (Ledger), from the gate log of 1b's push.
- **Date Reported**: 2026-11-24
- **Files**: `src/games/zombies-aint-my-neighbors/tests/test_zombies_aint_my_neighbors_neighborhood.py`
  (`test_no_sprite_file_loads_during_play`, `busy_yard`, `run`),
  `src/games/zombies-aint-my-neighbors/tests/screen_support.py` (`tick_to`),
  `src/glitchygames/randomness.py`, `tests/harness.py`. The gate log and the triage plugins are in
  the coordinator's scratchpad (not kept); the method is recorded above.
