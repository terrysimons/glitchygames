# Process-Stop Tests Failed Once Under Heavy Load

- **Status**: Open. Recurred 2026-12-02 in a fourth test, whose race was found and fixed (below);
  the three tests of 2026-11-29 are not reproduced.
- **Found by**: a whole-suite run on `feature/mascot-demo` (2026-11-29, after the top-level test
  files' warning guard), `uv run pytest --dummy-only`, macOS, 11 workers.

## What happened

One whole-suite run had 3 failures among 39,909 passes (100% coverage), all in tests that stop
child processes and check that nothing is left:

- `tests/test_reproduce_orphaned_test_processes.py::TestTrials::test_sigint_to_the_runs_group_leaves_nothing`:
  a `python -c "import time; time.sleep(120)"` child of the stand-in session was still running.
- `tests/test_driver_comparison.py::TestStoppingTheNativeRun::test_a_stopped_native_run_leaves_no_process_its_tests_started`:
  "the stand-in test left its child running".
- `tests/replay/tools/test_command_crash_boundary.py::test_a_signal_stops_and_reaps_the_commands_child_and_exits_with_its_code[2]`:
  `subprocess.TimeoutExpired` after 60.0 seconds waiting for `glitchygames record-trace` to end.

## Conditions

- The machine's load average was about 55 (other sessions' work); the run took 383 s, where the
  runs before it took 264-285 s.
- The run's full log is the owner's local `.ledger/triage-tools/position-keyed/full19.log`
  (gitignored).

## Not reproduced

- Each test alone: passed.
- Their three files, three times in a row at a load average of 48-53: 48 passed each time.
- The next whole-suite run, at a load average of 46-55: 39,912 passed, 100% coverage.

## Reading of the evidence (not proven)

Two failures found a child alive after a stop with a grace period, and one hit a 60-second
timeout: timing races lost under contention fit all three. Nothing in the changes before the run
touches process stopping (the guard adds a logging handler; the harness's Popen recorder only had
its suppression comment changed). If it recurs: compare the load and the run's duration, read the
grace and timeout each test uses against the time the stop took, and keep the log.

## Recurrence, 2026-12-02: a fourth test, its race found

- **What happened**: a whole-suite run on `feature/mascot-demo` (after `tests/timing` came under
  ty), `uv run pytest --dummy-only`, took 29 minutes (load average about 107: Spotlight indexing at
  about 190% CPU plus other sessions) and had one failure among 39,926 passes:
  `tests/test_reproduce_orphaned_test_processes.py::test_a_run_that_never_reaches_the_moment_leaves_nothing_running`,
  `FileNotFoundError` reading the stand-in test's `stand-in-child.pid`. Log: the owner's local
  `.ledger/triage-tools/position-keyed/full43.log` (gitignored).
- **Root cause**: the test shortened the script's wait for the moment to 5 seconds. Within it the
  inner pytest had to start, collect, start the stand-in's child and write the pid file; under
  that load it had not, so the script gave up before the child existed, and the test read a file
  never written. Alone it passed 5 of 5 (about 6 s each, load 28-47). A planted 7-second slow start
  in the stand-in reproduced the failure every time.
- **The test gap**: a fixed wall-clock budget for a child process to reach a point, followed by a
  read of what only reaching it produces.
- **Fix**: the test's own `reach_the_moment` gives up once the stand-in's child exists (bounded at
  60 seconds, with a clear failure if it never starts), so the give-up always follows the child's
  start. Shown both ways: the planted slow start now passes, and a planted missing sweep in the
  script still fails it ("the script left the stand-in test's child running"). The give-up after a
  real timeout stays tested by `test_a_run_that_never_reaches_the_moment_is_reported`.
- **Sweep, not finished**: 19 other tests shorten a timeout (`git grep` for patched
  `*TIMEOUT*`/`*SECONDS*` constants); most shorten it so a failure path fires quickly, which cannot
  lose this race. Each was not checked for a read that depends on a child reaching a point first.
