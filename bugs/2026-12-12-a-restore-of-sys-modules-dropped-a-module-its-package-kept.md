# A Restore of sys.modules Dropped a Module Its Package Kept

- **Description**: Every in-process inner pytest run (pytester) in tests/test_leaked_state_guard.py
  (35 tests, plus 1 that counted 0 items) ended at its start with `glitchygames.loading.loading_screen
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
  import brings in (`glitchygames.loading.loading_screen`: `GameHost.prepare_fonts` imports it
  inside a method, host.py 513 and 545, with `browser_hosts`, `download_client`, `fetch_results`,
  `loader` and one more), is dropped, while its package (`glitchygames.fonts`) keeps it as an
  attribute. The module is held but is not the one the next import gets, so the next inner
  run's start (`tests/harness.py` `pytest_sessionstart`, `tests/module_copies_guard.py`) finds two
  copies and exits. Two restorers do it:
  1. `mock.patch.dict(sys.modules)` at the patch's end. This is the local reproducer's cause, not
     pytester's (the triage had only the second): tests/replay/tools/test_compare_trace.py's
     `color_game` fixture and its steadying test call `mocker.patch.dict(sys.modules)`, import the
     stand-in game, and run an engine start that prepares fonts. A probe plugin printing, after
     each test, whether `glitchygames.loading.loading_screen` is in `sys.modules` and an attribute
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
  (`modules_a_surviving_package_holds`, reading the package's own `vars`, so a PEP 562
  `__getattr__` is never asked). Chosen over importing the lazily imported modules at session
  start because it needs no list of modules and covers a library's lazy import too. A module
  whose package does not survive (an inner run's own test modules, a package it brought in
  whole) and a stub put under a surviving package as a dotted `values` key (the voice_backends
  and film_strip pattern: nothing binds it as the package's attribute) are still dropped.
  The trade-off, stated: a module first imported inside a block used to be dropped, so the next
  import made a fresh copy; now it gets the copy the block made, with whatever the block had
  patched. That copy was already what `from package import module` returned, so the two routes
  now agree; no current test depends on the old behavior (swept).
  The `patch.dict` wrapper is installed once per run by the harness's `pytest_configure`
  (`keep_held_modules_in_patch_dict`, marked so an inner run loading the harness adds nothing;
  it covers a patch of any lifetime, a scoped fixture's or one ended after `monkeypatch.undo()`);
  the pytester one is installed with `monkeypatch` before `pytester` makes its first snapshot
  (`inner_runs_keep_their_order`). The module-copies guard's full check is unchanged.
- **Test gap**: tests/test_module_copies_guard.py tested the guard, and the guard runs only at a
  run's start; nothing pinned that a restore of `sys.modules` inside the run leaves no module
  held in a copy `sys.modules` does not have, and a test's own `patch.dict(sys.modules)` was
  never checked for what it drops.
- **Defect class**: a snapshot restore of `sys.modules` takes out a module new since the
  snapshot while a package still holds it (any lazy import inside a restored block).
- **Invariant**: after EVERY test, no project package holds a module in a copy `sys.modules`
  does not have (`put_back_second_copies` in tests/module_copies_guard.py, run by
  `end_of_item_problems` in tests/harness.py after every fixture's teardown). It looks at the
  packages' attributes only (a normal import binds the module there), 0.74 ms per test measured
  over 3,476 tests (tests/engine, fonts, events and the inner-run files, 3,479 calls, 2.6 s of a
  47 s run), against 72 ms for the full scan, which stays at a run's start and each inner run's
  start. A package is told by its `__path__` (a namespace package such as `src.apps.bitmappy.tests`,
  which member tests import helpers through, has one that is no list, and no `__file__`; the
  held module's file decides whether it is the project's). The message starts with the test's
  node id and points at tests/held_modules.py and this record. After reporting, the package's
  attribute is set to the module `sys.modules` holds, or removed when it holds none, so one leak
  fails the one test that made it (follow-ups branch): with the rule turned off by a probe
  plugin, the two-file reproducer errors 75 tests, every one of them in
  tests/replay/tools/test_compare_trace.py and each its own leak (its `color_game` fixture
  imports the modules inside a `patch.dict` block again), and none in test_leaked_state_guard.py.
  Not seen by it: a holder that is no package whose package attribute is gone as well.
  Tests: tests/test_held_modules.py (the `patch.dict` end, nested packages, a package the block
  brought in, a dotted stub, a package's `__getattr__`, the reverse case, the mark, the invariant
  naming a planted copy with the right advice, an inner run where one leaking test is the only
  one that fails), tests/test_module_copies_guard.py (namespace packages, putting back),
  tests/test_inner_runs.py
  (`test_an_inner_run_that_imports_a_project_module_first_leaves_no_second_copy`).
- **Coverage**: the project's coverage omits `*/tests/*`, so nothing enforces tests/. Measured
  with a separate rcfile (`source = tests`, branch on) over tests/test_held_modules.py,
  tests/test_inner_runs.py and tests/test_module_copies_guard.py: `tests/held_modules.py` 100%
  (45 statements, 12 branches, 0 missed); tests/module_copies_guard.py 89%, the missing lines
  (165, 192, 212-213, 236, 244-246) are older code.
- **Files**: `tests/held_modules.py` (new), `tests/module_copies_guard.py`, `tests/harness.py`,
  `tests/test_held_modules.py` (new), `tests/test_inner_runs.py`, `tests/test_engine_context.py`,
  `tests/module_removals.py` (docstring).
- **Siblings**: Covered: `patch.dict(sys.modules)` end and pytester's restore (both listed in
  tests/module_removals.py), by the rule; every other route (the `patch.dict(clear=True)` start,
  `monkeypatch.delitem`/`setitem` undo, the explicit `sys.modules.pop` sites in about 35 test
  files, a name popped and imported again inside a block: the restore puts the old object back
  while the package keeps the new one, planted in
  `test_a_module_popped_and_imported_again_in_a_block_is_the_reverse_case`) by the per-test
  invariant, which names the test. Not covered: coverage's `sys_modules_saved` (guarded at the
  run's start by a different check), `run_package_as_main`'s `__main__` pop (on purpose).
- **Known limits** (latent: nothing in the suite triggers either today; to-dos in
  plans/future-work.md, "The put-back of second copies: two latent limits"):
  1. A fixture wider than one test that holds a patch of `sys.modules` between its tests gets a
     false report. Trigger: a class-, module- or session-scoped fixture holding
     `patch.dict(sys.modules, {'glitchygames.x': stub})` (the run-wide wrapper covers such
     lifetimes on purpose). After each test the check sees the package's attribute differ from
     `sys.modules`, reports it, and the put-back sets the attribute to the stub, or deletes the
     real one when the stub is no `ModuleType` (a MagicMock); when the scope ends the real module
     returns to `sys.modules` and the package still holds the stub, so the next innocent test is
     named. Fix suggested by the review: state the limit in `put_back_second_copies`' docstring
     and here, as tests/leaked_state_guard.py does ("a fixture wider than one test must not hold
     a change of these states between its tests"). None of the 27 scoped fixtures patches
     `sys.modules`.
  2. Deleting an alias removes a name the next import does not bring back. Trigger: a package
     exposes a submodule under another name (`pkg.short = pkg.long_name`) and that copy is dropped
     from `sys.modules`: the put-back deletes `pkg.short`, and an import rebinds only the
     attribute named by the module's last component, so every later `from pkg import short`
     fails in innocent tests. Fix suggested by the review: delete only when
     `attribute == name.rpartition('.')[2]`; for an alias, rebind when `sys.modules` has the
     name, and otherwise leave it and report. No such alias exists today (probed over the
     harness-loaded packages; the `__init__.py` files hold only router objects in `api/routes`).
- **Unverified**: that this is what failed on the Windows job (no log of the first importing
  test; only the identical symptom, reproduced on macOS by both restorers). `tests` and `src`
  (every member suite) under the per-test invariant, namespace packages included, with
  `-n auto --dummy-only --no-cov`: 42,265 passed, no stale copy found. Not run: the native driver,
  Windows.
