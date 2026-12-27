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
- **Fix**: `tests/results_location.py`, a plugin loaded by addopts (`-p tests.results_location`)
  that anchors four outputs on pytest's rootdir: the report path (`config.option.xmlpath`, so every
  spelling: `--junitxml=P`, `--junitxml P`, `--junit-xml`), coverage's data file, Hypothesis's
  storage (`set_hypothesis_home_dir`, in process) and pytest-benchmark's (`--benchmark-storage`
  made absolute). Coverage has no in-process option: `COVERAGE_FILE` is in `os.environ` only while
  pytest-cov makes its controller (`pytest_load_initial_conftests`, and `pytest_sessionstart` in an
  xdist worker only) and is removed at once, so no child process inherits it (round 1, review C1: the
  first version set it for the whole run, and a test's child `--cov` run, whose `erase()` deletes
  every `<data file>.*` of a `parallel = true` configuration, then deleted the outer run's data
  files; under xdist's worksteal that could drop finished workers' data and fail the 100% gate). An
  explicit `COVERAGE_FILE` (the Linux CI container's) is kept.
- **Test gap**: every run in the suite and the gates starts at the root, and no test started one
  anywhere else, so the relative paths were never exercised from another folder.
- **Regression tests**: `tests/test_results_stay_out_of_the_source_tree.py` runs a real pytest (the
  repository's own report and plugin addopts, a passing and a Hypothesis test) from a member-style
  tests folder of a throwaway project: nothing new under `src/` but `__pycache__` (files and
  folders: the scoped invariant), all four outputs at the project root, the same from the root,
  every report spelling anchored, an explicit `COVERAGE_FILE` kept, a planted `.coverage.planted`
  surviving a child `--cov` run started by a test, and the hooks leaving `os.environ` as found. 11
  of the 15 failed against the first plugin version.
- **Defect class**: an output path that is relative to the working directory instead of anchored on
  the rootdir. **Sibling sweep** (`git grep` of `test-results`, `.coverage`, `.hypothesis`,
  `.benchmarks`, `Path('...')` outputs): covered: the frame-marker report
  (`frame_fingerprints.py` anchors on `config.rootpath`), the driver comparison's output
  (`config.rootpath.joinpath`), pytest's cache (rootdir), nox sessions' `test-results/...` (nox runs
  from the root; the sessions' own paths are in the noxfile's anchored session directory).
  Uncovered, left as they are: `tests/circleci_test_split.py` (`SPLIT_INPUT`, `SPLIT_MESSAGES`, the
  share record: cwd-relative, written only in a split CI job, which starts at the checkout root) and
  `tests/stale_event_probe.py` (`DEFAULT_LOG_PATH`: an opt-in debugging probe). Round 1 corrected
  an error here: the first record called Hypothesis's `.hypothesis/` "written when an example
  fails, not reproduced". Hypothesis 6.170 writes `.hypothesis/constants/` on every `@given` run,
  passing ones included, in the working folder; the probe test used did not use Hypothesis.
  Hypothesis and pytest-benchmark (`.benchmarks/`, created empty on every run) are now covered.
  A second defect class found: a process-wide variable set for this process reaches child runs
  (swept: the other configure-time writes to `os.environ` are `tests/driver_comparison.py`'s, on
  purpose, for its children).
- **Not changed, noted**: from a member folder coverage also does not find the repository's
  `[tool.coverage.*]` (it looks for a config file in the working folder), so `parallel` and the
  report settings are not applied there; out of scope here.
- **Invariant**: the first regression test is the scoped invariant: after a real run started in a
  member-style folder, nothing is new under `src/` (files or folders) but `__pycache__`. A
  session-end check over the real tree was not added: parallel runs and legitimate `.egg-info`
  would make it flake.
- **Round 2** (review of 68c761fb4): the `pytest_sessionstart` wrapper still leaked under xdist, the
  repository's default (`-n auto`): in the controller, xdist starts the workers inside that hook, so
  every worker inherited `COVERAGE_FILE` for its life and a test's child `--cov` run erased the
  root's `.coverage.*`. The wrapper now applies only where `config.workerinput` exists. Every real-run
  test also runs under `-n 2` (planted file survives from a member folder and from the root, no
  worker sees the variable, coverage combines at the root at 100%), pinning pytest-cov 7.1.0's
  timing: the controller's coverage controllers are built in `pytest_load_initial_conftests`, a
  worker's in `pytest_sessionstart`. Test gap: every real-run test had passed `-p no:xdist`. Also: an
  explicit `HYPOTHESIS_STORAGE_DIRECTORY` is kept, the Hypothesis setting is undone at unconfigure,
  and the report path's `~` and `$VARIABLE` are expanded before it is anchored. Not this branch's
  (pre-existing): an explicit `COVERAGE_FILE` (the Linux container's) is inherited by child `--cov`
  runs, as on main; `run_inner_pytest` could drop it (to-do).
- **Windows CI** (PR #377, CircleCI Windows job 7516, 7 failures, all in the new test file): all seven
  were tests that assumed POSIX paths, none a plugin bug. The home-expansion test set only `HOME`
  (Windows' `expanduser` reads `USERPROFILE`); `/elsewhere/junit.xml` is not absolute on Windows (it
  takes the root's drive: `C:/elsewhere/...`); the "nothing under src" list used `str()` of a
  relative path (backslashes; now `as_posix()`); the benchmark expectations wrote `/` into a Windows
  path and expected `file:///elsewhere` to stay. The benchmark storage stays `file://` plus the
  platform's own local path, not `Path.as_uri()`: pytest-benchmark's `load_storage` cuts `file://` off
  and passes the rest to `Path`, and `file:///C:/dir` would leave `/C:/dir`. The path and storage tests
  now run explicit `PurePosixPath` and `PureWindowsPath` roots on every machine. Test gap: the
  suite's first Windows run of this file was CI's.
