# A Test Run Started Inside a Member's Tests Folder Wrote Its Results Into the Source Tree

- **Description**: A worktree used for Bitmappy work (#349, since removed) held an ignored
  `src/apps/bitmappy/tests/test-results/junit.xml` (176 KiB). It can be committed by mistake, ships
  in an sdist if a pattern picks it up, and shows a run's output path followed the wrong folder.
- **Status**: Fixed (2026-12-13, `fix/test-results-stay-out-of-the-source-tree`).
- **Priority**: Low. Nothing lost; the file was gitignored.
- **Root Cause** (reproduced, not inferred): `pyproject.toml`'s addopts names the report
  `--junitxml=test-results/junit.xml`, and coverage's data file defaults to `.coverage`; both are
  relative, and pytest and coverage resolve them against the folder the run starts in, not the
  rootdir. `cd src/apps/bitmappy/tests && uv run pytest test_bitmappy_additional.py` (78 tests)
  left `git status --ignored` showing `src/apps/bitmappy/tests/test-results/` (junit.xml, 11 KiB)
  and `src/apps/bitmappy/tests/.coverage`. The same run from the repository root wrote
  `test-results/junit.xml` and `.coverage` there. No nox session, script or CI job starts a run
  anywhere but the root; a developer's (or an editor's) run from a member's folder did.
- **Fix**: `tests/results_location.py`, a plugin loaded first by addopts
  (`-p tests.results_location`): a wrapper of `pytest_load_initial_conftests` (it must run before
  pytest-cov starts coverage) anchors a relative `--junitxml=` path on pytest's rootdir and sets
  `COVERAGE_FILE` to `<rootdir>/.coverage` unless the environment already names one (the Linux CI
  container does). The same run from the member's folder now leaves nothing under `src/`.
- **Test gap**: every run in the suite and the gates starts at the root, and no test started one
  anywhere else, so the relative paths were never exercised from another folder.
- **Regression tests**: `tests/test_results_stay_out_of_the_source_tree.py` runs a real pytest
  (the repository's own report and plugin addopts) from a member-style tests folder of a throwaway
  project: nothing under `src/`, results at the project root, the same from the root, an explicit
  `COVERAGE_FILE` kept. The first two failed before the plugin existed (`member/tests/.coverage`
  and `member/tests/test-results/junit.xml` under src), the third passed.
- **Defect class**: an output path that is relative to the working directory instead of anchored on
  the rootdir. **Sibling sweep** (`git grep` of `test-results`, `.coverage`, `.hypothesis`,
  `.benchmarks`, `Path('...')` outputs): covered: the frame-marker report
  (`frame_fingerprints.py` anchors on `config.rootpath`), the driver comparison's output
  (`config.rootpath.joinpath`), pytest's cache (rootdir), nox sessions' `test-results/...` (nox runs
  from the root; the sessions' own paths are in the noxfile's anchored session directory).
  Uncovered, left as they are: `tests/circleci_test_split.py` (`SPLIT_INPUT`, `SPLIT_MESSAGES`, the
  share record: cwd-relative, written only in a split CI job, which starts at the checkout root) and
  `tests/stale_event_probe.py` (`DEFAULT_LOG_PATH`: an opt-in debugging probe); Hypothesis's
  default example database (`.hypothesis/` in the working directory, `tests/harness.py` registers
  its profile without a `database`: written when an example fails; none was present after
  runs from the root or from the tests folder, so not reproduced); pytest-benchmark's default
  storage (`./.benchmarks`: an empty one exists at the root; the nox benchmark session saves
  nothing). Each is the same class and wants the same anchoring if one is ever seen under `src/`.
- **Invariant**: no whole-tree "nothing new under src/" check was added: a run legitimately
  writes `__pycache__` and egg-info there, and a git-status check at session end would flake
  under parallel runs. The regression test pins the two outputs a run is known to write; a new
  relative output path needs the same anchoring (rootdir), as the sweep above lists.
