# The Driver Comparison Compared Two Different Games

- **Description**: a seeded test's fresh (`random`) case drew its seed from the system in each
  process. The driver comparison runs every drawing test once per driver, each run in its own
  process, so the two runs of such a test played two different games, and a local `pytest` failed
  its comparison with every test passing. Found on
  `test_random_input_around_rides_never_splits_a_press_from_its_release[random-*]` in
  `tests/scenes/builtin_scenes/test_pause_screen.py` (#401): 417 frames on one driver, 402 on the
  other.
- **Status**: Fixed 2026-12-16
- **Priority**: High. It could fail any gate at random, and `nox -s compare-drivers` hid the
  tests instead of comparing them.
- **Reproduction** (2026-12-16, macOS, cocoa against dummy, the test's 40 cases at three workers):
  - Local comparison, `env -u PYTEST_ADDOPTS uv run pytest -n 3 --no-cov
    tests/scenes/builtin_scenes/test_pause_screen.py -k random_input_around_rides`: 3 runs of 3
    failed (exit 1, 40 passed), each with `Driver differences: 2`, both `random` cases
    (449 | 415, 404 | 412; 419 | 429, 435 | 428; 431 | 429, 432 | 444 frames). The re-runs that
    save images drew other seeds again (18 and 31 frames, differing at present 10 and 3).
  - `nox -s compare-drivers -- --drivers native --fail-on-difference --workers 3 <same>`: exit 0,
    1 run of 1, the two `random` cases listed as "Nondeterministic (not compared)": dummy run
    twice drew two seeds, so they were never compared.
  - So: every comparison that runs such a test, not some of them. The fresh walks in Bitmappy's
    `test_bitmappy_undo_redo_expected_behavior.py` (drawing tests too) are the same fault.
- **Root Cause**: every suite and test drew its fresh seed by hand (`random.SystemRandom`,
  `secrets.randbits`), and two suites kept their own copy of the saved-seed helper
  (`tests/ui/regressed_seeds.py`, `src/games/zombies-aint-my-neighbors/tests/regressed_seeds.py`).
  None knew about the
  comparison, which already made the engine's own unseeded master seeds repeatable
  (`--frame-fingerprints-seed`) but had no way to hand a test's seed to its other runs.
- **Fix** (the owner: both drivers' runs get the same fresh seed through one shared helper, so
  every run still tries a new game; not chosen: marking the random cases `frames_vary`):
  - `src/glitchygames/testing/regressed_seeds.py`, loaded by the root conftest for every suite:
    the cases (`seed_cases`: `random`, then the saved seeds, the order of every seeded test,
    Bitmappy's walks included), `resolve_seed` (keeps the seed in the test's stash) and the
    failed report naming the seed and where to save it (a note on the exception, so in the JUnit
    failure CI shows, and a report section); `SeedFixtures` for suites that keep their seeds in
    JSON files. The two copies are removed.
  - A fresh seed is the system's in a plain run. With a comparison's key (`--fresh-seed-key KEY`,
    or `GLITCHYGAMES_FRESH_SEED_KEY`) it is derived from the key and the test's node id
    (`frame_fingerprints.SeededDraws`): the same in every run of one comparison, whatever the
    worker or the order, and new in the next comparison, which draws a new key. A saved seed is
    used as it is, so no saved seed changes meaning.
  - The local comparison (`tests/driver_comparison.py`) draws the key at configure and puts it in
    the environment its xdist workers, native run and image re-runs inherit. `nox -s
    compare-drivers` draws one per comparison and passes it as an option to every run, the
    re-runs and the Linux container's included (the container gets no host environment). Both
    summaries name the key and, for each differing test, the command replaying its game
    (`pytest --no-cov --fresh-seed-key=KEY 'NODE ID'`). Given a key as `--fresh-seed-key`, the local
    comparison keeps it for all its runs and its summary (a replay shows the game it compared);
    the variable only carries the key to its children.
  - Moved to the helper: the pause screen, `tests/test_host.py`'s jitter test, the multi-line text
    box invariant, Bitmappy's random walks, the mascot demo's firefly and flight tests,
    `tests/lighting/test_distance.py` and `test_shape.py`, and Zombies' six seeded tests.
- **Guard**: `test_no_drawing_test_draws_its_own_seed` in `tests/test_unseeded_randomness_guard.py`
  fails a test module that marks a `draws_frames` test and draws a seed itself (`SystemRandom`,
  `secrets`, `os.urandom`, an unseeded `random.Random()` or `default_rng()`, the global
  generator). It scans the whole module, so a helper or fixture drawing the seed is caught. On
  the files as they were it names the pause screen, `test_host.py`, Bitmappy's walks, the firefly
  test and `tests/replay/test_playback_scope.py` (an unseeded `Random()` whose state was then
  replaced: now seeded, no change in what it does).
- **Tests**: `TestEndToEnd::test_a_drawing_test_with_a_fresh_seed_plays_the_same_game_in_both_runs`
  in `tests/test_driver_comparison.py` (failed before the fix with `Driver differences: 1`);
  `TestEndToEnd::test_a_differing_fresh_case_names_the_command_that_replays_its_game` (the
  printed command, run as a comparison, plays the compared seed in both drivers' runs and both
  image re-runs, and its summary keeps the key); `tests/testing/test_regressed_seeds.py` (the
  seed in the JUnit failure, `pytest.fail`'s included); the key in every nox run and the matrix summary in
  `tests/test_ci_config.py` and `tests/test_driver_frame_matrix.py`.
- **Test gap**: the comparison's own tests drew no seed, and the seeded tests were never run
  through a comparison of two processes; the nox matrix's dummy-against-dummy runs file a test
  that differs between them as nondeterministic, which hid it.
- **Defect class**: a value a drawing test takes from outside the run (entropy, the clock, the
  process) differs between a comparison's runs. Entropy is guarded now; the clock is the
  harness's (fixed frame time) and the engine's own master seed was already seeded.
- **Reporter**: Found in a gate (#401's test)
- **Date Reported**: 2026-12-16
- **Files**: `src/glitchygames/testing/regressed_seeds.py`, `tests/driver_comparison.py`,
  `noxfile.py`, `conftest.py`, `tests/test_unseeded_randomness_guard.py`
