# Process-Stop Tests Failed Once Under Heavy Load

- **Status**: Open (seen once, not reproduced; recorded so a recurrence has a first data point)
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
