# A Restore of sys.modules Dropped a Module Its Package Kept

- **Description**: Every in-process inner pytest run (pytester) in tests/test_leaked_state_guard.py
  (35 tests, plus 1 that counted 0 items) ended at its start with `glitchygames.fonts.loading_screen
  loaded twice`, then pytester's `parse_summary_nouns` raised `ValueError: Pytest terminal summary
  report not found`. First seen on #348's Windows job (machine 1, 2026-12-11; triage:
  `.ledger/briefs/item-348-windows-triage-report.md`). On main (ae8db196d),
  `uv run pytest -n 0 tests/replay/tools/test_compare_trace.py tests/test_leaked_state_guard.py`
  fails 36 of the guard's tests; each file alone passes.
- **Status**: Fixed (2026-12-12, `fix/pytester-keeps-project-modules`, test-only).
- **Priority**: Medium. A flake that depends on which worker meets which file (CircleCI's
  timing-based split and xdist's `worksteal`), so it hits unrelated PRs and reads as a real
  failure of whatever changed the split.
- **Root Cause**: A restore of `sys.modules` clears the dictionary and puts back the snapshot.
  A project module imported for the first time inside the restored block, one only a lazy
  import brings in (`glitchygames.fonts.loading_screen`: `GameHost.prepare_fonts` imports it
  inside a method, host.py 513 and 545, with `browser_hosts`, `download_client`, `fetch_results`,
  `loader` and one more), is dropped, while its package (`glitchygames.fonts`) keeps it as an
  attribute. The module is held but is not the one the next import gets, so the next inner
  run's start (`tests/harness.py` `pytest_sessionstart`, `tests/module_copies_guard.py`) finds two
  copies and exits. Two restorers do it:
  1. `mock.patch.dict(sys.modules)` at the patch's end. This is the local reproducer's cause, not
     pytester's (the triage had only the second): tests/replay/tools/test_compare_trace.py's
     `color_game` fixture and its steadying test call `mocker.patch.dict(sys.modules)`, import the
     stand-in game, and run an engine start that prepares fonts. A probe plugin printing, after
     each test, whether `glitchygames.fonts.loading_screen` is in `sys.modules` and an attribute
     of its package showed `(True, True)` inside such a test and `(False, True)` after it.
  2. pytester's `SysModulesSnapshot.restore` (the end of every `runpytest_inprocess`, and of every
     test using `pytester`), which keeps only `zope*` and `readline*`. This is the triage's
     minimal reproduction (an inner run importing the loading screen, then a second inner run).
  Which test imports the module first on the Windows machine was not found (the triage could not
  replay that worker's order); both restorers produce the identical failure.
- **Evidence**: The new regression tests failed on main for the right reason (six modules of
  `glitchygames.fonts` and `glitchygames.builtin_scenes` named as loaded twice, then the
  second inner run's `Exit`), and the two-file reproducer failed 36 tests with the harness's
  `loaded twice` text before the fix and passes after it.
- **Fix**: `tests/held_modules.py`: both restorers keep a module new since the snapshot when a
  package that survives the restore holds it as an attribute
  (`modules_a_surviving_package_holds`). Chosen over importing the lazily imported modules at
  session start because it needs no list of modules, covers a library's lazy import too, and
  leaves test isolation as it was: a module whose package does not survive (an inner run's own
  test modules, a package it brought in whole) is still dropped. The harness installs it with
  `monkeypatch` (`restores_of_sys_modules_keep_held_modules` for `patch.dict`, for every test;
  `inner_runs_keep_their_order` for pytester, before `pytester` makes its first snapshot).
  The module-copies guard is unchanged: it still stops on any stale copy.
- **Test gap**: tests/test_module_copies_guard.py tested the guard, and the guard runs only at a
  run's start; nothing pinned that a restore of `sys.modules` inside the run leaves no module
  held in a copy `sys.modules` does not have, and a test's own `patch.dict(sys.modules)` was
  never checked for what it drops.
- **Defect class**: a snapshot restore of `sys.modules` takes out a module new since the
  snapshot while a package still holds it (any lazy import inside a restored block).
- **Invariant**: after every test that uses `pytester`, no project module is held in a copy
  `sys.modules` does not have (`end_of_item_problems` in tests/harness.py, run after every
  fixture's teardown, so after pytester's own restore; it names the test). Tests:
  tests/test_held_modules.py (the `patch.dict` end, nested packages, a package the block brought
  in, the invariant itself), tests/test_inner_runs.py
  (`test_an_inner_run_that_imports_a_project_module_first_leaves_no_second_copy`).
- **Files**: `tests/held_modules.py` (new), `tests/harness.py`, `tests/test_held_modules.py` (new),
  `tests/test_inner_runs.py`.
- **Siblings**: Covered: `patch.dict(sys.modules)` end, pytester's restore (both listed in
  tests/module_removals.py). Uncovered: `patch.dict(sys.modules, clear=True)`'s start (it
  removes modules for the block, and the end restores them: no stale holder found, not
  tested), `monkeypatch.delitem` / `setitem` undo on `sys.modules` and the explicit
  `sys.modules.pop` sites in about 35 test files (not audited one by one: they put back or
  remove a named module, rarely one a package holds), coverage's `sys_modules_saved` (guarded
  at the run's start by a different check), and `run_package_as_main`'s `__main__` pop (on
  purpose). The invariant checks only tests that use `pytester`: a stale copy another test
  leaves is found by the next inner run's start, not at the leaking test.
- **Unverified**: that this is what failed on the Windows job (no log of the first importing
  test; only the identical symptom, reproduced on macOS by both restorers). Whether a stale
  copy left by a test using neither pytester nor `patch.dict` exists in the suite.
