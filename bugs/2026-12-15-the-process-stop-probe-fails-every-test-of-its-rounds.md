# The Process-Stop Probe Fails Every Test of Its Own Rounds

- **Description**: A round of the process-stop triage tool
  (`uv run python -m scripts.reproduce_process_stop_under_load`) always fails: all 52 tests of its
  three files pass, then all 52 error at teardown, each with "left process-wide state changed ...
  the handler of signal 2 was changed". So the tool reports every round as failed and exits
  `REPLAY_DIVERGED`, whether or not a process-stop test failed, and a real failure has to be looked
  for among them.
- **Status**: Open. Found by the review of the child games' guard (`tests/child_games_raise.py`),
  which is not its cause: main gives the same 52 without that guard.
- **Priority**: Low. Only the triage tool is affected, and its event log is still good. It matters
  the next time a process-stop flake is triaged.
- **Reproduction**: `uv run python -m scripts.reproduce_process_stop_under_load --rounds 1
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
- **Fix options** (for the owner):
  - Two changes to the probe together. Recommended; tried in the review: 52 passed, 0 errors.
    - Its `signal.signal` installs a handler that is already one of its wrappers as it is. The
      handler put back is then the same object, which also ends the nesting. Alone this leaves 4
      errors, one per worker: the first handler put back is Python's own, not yet a wrapper.
    - It wraps the current SIGINT handler as it starts, so that one is a wrapper too. Receipts by
      Python's own handler are still logged, but code that compares the handler with
      `signal.default_int_handler` then sees a difference.
  - The tool counts only failures in a test's call. That hides real teardown errors.
- **Seen with it, fixed with the guard**: the tool's check that the probe reached a nested pytest run
  also matched the round's own command, whose `--basetemp` names the folder it looks for. It said
  "probe in the nested runs" while the first version of the guard kept the probe out of every child
  of a test. It now counts only a file inside that folder.
- **Reporter**: Claude (the review of the child games' guard)
- **Date Reported**: 2026-12-15
- **Files**: `scripts/process_stop_probe/sitecustomize.py`, `scripts/reproduce_process_stop_under_load.py`
