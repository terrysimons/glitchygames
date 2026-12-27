# The Process-Stop Probe Fails Every Test of Its Own Rounds

- **Description**: A round of the process-stop triage tool
  (`uv run python -m scripts.reproduce_process_stop_under_load`) always fails: all 52 tests of its
  three files pass, then all 52 error at teardown, each with "left process-wide state changed ...
  the handler of signal 2 was changed". So the tool reports every round as failed and exits
  `REPLAY_DIVERGED`, whether or not a process-stop test failed, and a real failure has to be looked
  for among them.
- **Status**: Fixed 2026-12-16 (the owner approved the fix below). Found by the review of the child
  games' guard (`tests/child_games_raise.py`), which is not its cause: main gives the same 52 without that guard.
- **Priority**: Low. Only the triage tool is affected, and its event log is still good. It matters
  the next time a process-stop flake is triaged.
- **Reproduction** (before the fix): `uv run python -m scripts.reproduce_process_stop_under_load --rounds 1
  --workers 4`: 52 passed, 52 errors. The same three files under plain `pytest --dummy-only`: 52
  passed.
- **Root Cause**: the probe (`scripts/process_stop_probe/sitecustomize.py`) replaces
  `signal.signal` with a function that wraps each callable handler in a new `logged` function. The
  harness puts every handler back after each test (`tests/signal_handlers.py`,
  `preserved_signal_handlers`), so under the probe it installs a new wrapper around the old one, and
  the leaked-state guard (`tests/leaked_state_guard.py`, `watch_signals`) sees a handler that is not
  the one it saw before the test. Shown outside pytest: `signal.signal(SIGINT,
  signal.getsignal(SIGINT))` leaves the same handler without the probe and another one with it. The
  wrappers also nest, one deeper per test, so one signal late in a worker's life would log many
  `receive` events.
- **The test gap**: the probe (#297) came before the guard (#326), and no test runs the harness's
  tests under the probe, so nothing failed when the two met.
- **Solution**: both changes to the probe. A round now gives 52 passed and exit status 0 (three of
  three); a round with a process-stop test made to fail exits 1 and lists only that test.
  - Its `signal.signal` installs a handler that is already one of its wrappers (`LoggedHandler`) as it
    is. The handler put back is then the same object, which also ends the nesting. Alone this leaves 4
    errors, one per worker: the first handler put back is Python's own, not yet a wrapper.
  - It wraps the current SIGINT handler as it starts, so that one is a wrapper too. An ignored SIGINT
    (a shell's `cmd &`) stays ignored.
  - Not chosen: the tool counts only failures in a test's call. That hides real teardown errors.
- **Known limit**: in a probed process `signal.getsignal` returns the probe's wrapper, so a handler
  compared with the function installed, by name, always differs. That was so before the fix for every
  handler installed through `signal.signal`; now it is for Python's own SIGINT handler too.
  - `asyncio.run` asks whether SIGINT's handler is `signal.default_int_handler` (so does anyio's asyncio
    backend). Told no, it leaves Ctrl-C to raise KeyboardInterrupt where the code is, instead of
    cancelling the main task.
  - Five tests outside the rounds fail under the probe for this, of seven files that read handlers
    (2026-12-16: 5 failed, 728 passed; without the probe 733 passed). The rest of the suite was not run
    under it.
    - `tests/test_process.py`: `test_a_start_that_succeeds_ignores_the_stop_signals_here_again`
    - `tests/world/test_gameplay_recording.py`: `test_existing_signal_handler_is_left_alone`, for SIGTERM
      and for SIGHUP
    - `tests/world/test_gameplay_replay.py`: `test_step_back_from_a_divergence_relaunches_the_replay` and
      `test_a_terminating_signal_during_the_audit_ends_it_through_systemexit`
  - No round is affected: its 52 tests pass, and every `signal.getsignal(SIGINT)` call of one round was
    logged. Each came from the harness or `src/glitchygames/process.py`, which compare it with the handler
    read before or with `SIG_IGN`.
  - It matters if the probe is ever loaded in the whole suite (the passive capture proposed in
    bugs/2026-11-20-process-stop-tests-failed-under-load.md).
- **Tests**: in `tests/test_reproduce_process_stop_under_load.py`:
  `test_a_handler_put_back_under_the_probe_is_the_same_object` (two cases),
  `test_one_signal_logs_one_receipt_after_many_save_and_restore_rounds` and
  `test_the_harness_accepts_its_tests_run_under_the_probe` (a nested run of two harness tests, under a
  second), which all fail without the fix; and
  `test_a_process_started_with_ctrl_c_ignored_still_ignores_it_under_the_probe`. The existing
  `test_the_probe_does_nothing_without_its_log_variable` now also checks that nothing is replaced.
- **Seen with it, fixed with the guard**: the tool's check that the probe reached a nested pytest run
  also matched the round's own command, whose `--basetemp` names the folder it looks for. It said
  "probe in the nested runs" while the first version of the guard kept the probe out of every child
  of a test. It now counts only a file inside that folder.
- **Reporter**: Claude (the review of the child games' guard)
- **Date Reported**: 2026-12-15
- **Date Resolved**: 2026-12-16
- **Files**: `scripts/process_stop_probe/sitecustomize.py`,
  `tests/test_reproduce_process_stop_under_load.py`
