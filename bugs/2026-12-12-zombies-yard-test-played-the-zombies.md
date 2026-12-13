# The Zombies Yard Test Played the Zombies

- **Description**: `test_kids_never_leave_the_yard` (Zombies Ain't My Neighbors' member tests,
  `test_zombies_aint_my_neighbors_neighborhood.py`) failed on CI #355 (test-python-3-15-linux,
  machine 4) with Dex at (562.857, 562.857) instead of the yard's far corner (1568, 912). Triage:
  `.ledger/briefs/item-zombies-yard-flake-triage-report.md`, probes in
  `.ledger/triage-tools/zombies-yard/`.
- **Status**: Fixed (2026-12-12, `fix/zombies-yard-test-seed`, test and harness only; the game is
  unchanged).
- **Priority**: Low for the game (no defect in it), medium for the suite: about 1 seed in 9000,
  on three OSes in every pipeline, failing whatever PR it lands on.
- **Root Cause**: The test walked Dex 50 game-seconds (20 s up-left, 30 s down-right) and never
  set a master seed. The harness's `fresh_random_streams` leaves every test unseeded, so the
  scene's first `random_stream(...)` drew a fresh seed from `secrets` each run. The test was
  written for feature 4 (walking), when the yard was empty; zombies (feature 5, from
  `SPAWN_MINIMUM_SECONDS`, 6 s) and lives (feature 7: the third knockout leaves the kid OUT for
  the stage) came later and the test was never revisited. Under a rare seed zombies knock Dex out
  three times on the way to the corner and he lies OUT mid-yard. CI's equal x and y (pure
  diagonal walking, 398 of the 1800 phase-2 frames) fit that shape.
- **Evidence**: Seed 12967779733067520701 (found by the triage's sweep of 9000 seeds) fails the
  old test: `assert (497.803..., 497.803...) == (1568, 912)`; seed 0 passes
  (`test_zombies_aint_my_neighbors_yard_failing_seed_repro.py`, rerun on this branch before the
  fix). CI's own seed was never recorded, so its exact game can't be replayed.
- **Test gap**: (1) The test's claim (an edge stops a kid) has nothing to do with zombies, yet
  its outcome depended on the whole game's random streams. (2) Nothing reported a seed the
  harness let a test draw: Zombies' `seed_report` covers only tests that use `resolve_seed`, so
  CI's failure carried no seed and the triage needed 9000 simulated games to find one like it.
- **Defect class**: a test whose assertions depend on the engine's random streams while it leaves
  the master seed unset. Invariant: every failure of such a test names the seed it played.
- **Fix**:
  1. The test pushes Dex into each corner of the yard (placed a quarter of a push's walk inside
     both edges) for `SPAWN_MINIMUM_SECONDS / 5` each, so all four pushes end before a TV's
     shortest first wait, and asserts exactly the corner's position; it also asserts its premise
     (no zombie, game time under `SPAWN_MINIMUM_SECONDS`). It runs a fresh seed plus the saved
     seeds (`regressed_seeds.seed_cases`; fixture
     `fixtures/regressed_seeds/test_kids_never_leave_the_yard.json` holds 12967779733067520701).
     A planted defect (the yard's bottom clamp moved down by the kid's height) fails it.
  2. `glitchygames.randomness.drawn_master_seed()`: the master seed when it was drawn from
     `secrets`, None when given (a per-context `drawn_seed` field beside `seed`).
  3. `tests/harness.py` `pytest_runtest_makereport`: a failed test whose seed was drawn gets a
     `drawn random seed` report section and a `drawn_random_seed` junit property. The note gives
     both replay routes: `reset_streams(seed=N)` for a test that draws directly, and
     `random_seed=N` (`--random-seed N`) for one that builds a GameEngine, which draws its own
     seed over any `reset_streams`. A teardown failure names the seed kept at the end of the
     call. Tested by inner pytester runs (`tests/test_harness_reports_a_drawn_seed.py`): only
     failed tests that drew are named, once each; a stand-in GameEngine's failure names the
     engine's seed, and a rerun under `--random-seed` with it plays the same run.
- **Siblings**: Zombies' five unseeded long-gameplay tests passed 300 seeds each in triage (not a
  proof). Other members' unseeded gameplay tests are listed in the fix report
  (`.ledger/briefs/item-zombies-yard-test-fix-report.md`); the harness report now covers them all
  without a change to each.
