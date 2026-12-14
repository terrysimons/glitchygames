# filelock First Imported Under a Faked Platform

- **Description**: On #362's Windows job (test-python-3-15-windows, machine 2, seed 3349651847),
  `tests/audio/test_disk_cache.py::test_in_the_browser_a_write_lock_takes_no_lock_and_needs_no_filelock`
  failed with `UserWarning: only soft file lock is available`, and the next test on its worker,
  `test_outside_the_browser_a_write_lock_is_a_lock_file`, failed with `NotImplementedError` from
  filelock's `acquire`. Latent on main: neither #361 nor #362 changed the code involved. Triage:
  `.ledger/briefs/item-disk-cache-filelock-windows-triage-report.md`.
- **Status**: Fixed (2026-12-12, `fix/no-import-under-patched-platform`, test-only).
- **Priority**: Medium. A Windows-only flake that depends on the CI split and the seed, so it lands
  on unrelated PRs, and once it happens every later filelock user on the worker fails.
- **Root Cause**: The browser test patched `sys.platform` to `emscripten` and then called
  `mocker.patch('filelock.FileLock')`, whose string target imports `filelock`. When no earlier
  test on the worker had imported filelock, that was its first import in the process, made under
  the faked platform. filelock 4.3.0 (4.2.12 alike) picks its lock classes from `sys.platform` as
  it is imported: off `win32`, `filelock/_native/_windows.py` defines a stub `WindowsFileLock`
  whose `_acquire` raises, `_unix.py` tries `fcntl` (absent on Windows) and `__init__` warns
  "only soft file lock is available", which the suite's `filterwarnings = error` turns into the
  first failure. importlib then drops only `filelock` from `sys.modules`; its submodules stay, so
  the next import under the real `win32` re-runs only `__init__`, which binds the cached stub:
  the second failure, and every later one on that worker. macOS and Linux have `fcntl`, so they
  never show it. Until #350 (2026-12-10) every CI machine collected
  `tests/audio/test_audio_engine_goldens.py`, whose top-level `from filelock import FileLock`
  imported filelock under the real platform first and hid the bug.
- **Evidence**: The original tests in CI's order (browser test first) with
  `.ledger/triage-tools/ci-362/fcntl_absent_under_a_faked_platform_plugin.py` (it makes `fcntl`
  unimportable exactly when filelock is first imported under a faked platform, as on Windows):
  2 failed; the reverse order: 2 passed. After the fix: 2 passed in both orders. (The triage's
  `no_fcntl_plugin.py` blocks `fcntl` for the whole run, which on macOS fails the outside test
  even alone, so it cannot show the fix.) The guard below, on the original browser test alone:
  "first imported 16 module(s) while sys.platform was patched to 'emscripten' (really 'darwin'):
  filelock (and 15 more of filelock)".
- **Fix**:
  1. The browser test never imports filelock: it makes it unimportable the way an absent module
     is (`mocker.patch.dict(sys.modules, {'filelock': None})`), so the import the page cannot
     make would raise `ImportError` here too. It now checks the browser fact it names (no lock,
     no lock file, filelock not needed) rather than "`FileLock` not called".
  2. The guard: `tests/platform_patched_imports_guard.py`, checked for every item by
     `tests/harness.py` (watch started in `pytest_runtest_setup`, checked in
     `end_of_item_problems`, so a fixture's setup and teardown count too).
  3. The siblings the triage found: `tests/audio/test_sound_cache.py::test_the_browser_builds_and_uses_the_engine_cache`
     first imported `glitchygames.audio.engine_sounds`, `glitchygames.crt_power_on_sound` and
     `numpy.fft` (5 modules) under `emscripten` when it ran first; it now imports them before it
     fakes the platform (`MODULES_AN_ENGINE_SOUND_FIRST_IMPORTS`). The two
     `tests/fonts/test_font_loader.py` `TestTheDownloadClientLoadsOnlyForASession` browser tests
     import their own stand-in game package, built in `tmp_path` and removed by its fixture; they
     name it with `@pytest.mark.stand_in_modules(STAND_IN_GAME_PACKAGE)`.
- **Test gap**: The browser test faked the platform before something imported a third-party
  module, and nothing ran it with filelock not yet imported, so the order it depended on was
  never tested. Every macOS and Linux run passes in any order (they have `fcntl`), and Windows
  CI hid it behind an unrelated module's top-level import until #350.
- **Defect class**: a module first imported while a test has patched `sys.platform` is built for
  the faked platform and stays so for the rest of the process. The string form
  `mocker.patch('package.attribute')` imports `package`, which makes it easy to trigger.
- **Invariant** (the guard): no module is first imported while `sys.platform` differs from its
  real value, from the start of a test's setup to the end of its teardown. An `import` audit hook
  (raised only for a module not yet in `sys.modules`, from any route and thread) records such
  imports; a test's own stand-in modules are allowed only when named by
  `@pytest.mark.stand_in_modules(...)`, and each must then be gone from `sys.modules` after
  teardown (a named one never imported under a faked platform is a stale mark, also a failure).
  Cost (corrected after review): about 175 ns per audit event more than no hook. Method: in
  fresh processes, the best of three loops of 2,000,000 `sys.audit` calls, with no hook (22 ns an
  event, three processes) and with the guard's own hook installed by importing the guard (197 to
  200 ns), M-series Mac, 2026-12-12; the review measured about 170 ns. Events per test, counted by
  a counting hook over tests/replay, tests/engine and tests/scenes (3,052 tests): a median of 240,
  a mean of 799, 2,806 at the 99th percentile, and at most 389,999
  (`tests/replay/tools/test_scripted_sessions.py::test_a_polled_input_session_shows_the_posted_keys_held`;
  the count varies with timing: most events there are `time.sleep` and `object.__getattr__`; the
  review counted 131,635 for its neighbor `test_scripted_session_records_and_replays`, this run
  180,703). So about 0.14 ms for a mean test, about 70 ms for the busiest (multi-second) one, and
  about 6 CPU-seconds over the suite's 42,000 tests (the mean extrapolated). The first count, over
  tests/fonts alone, had understated it (48 ns, from a plain function hook, and a 3,392 maximum).
- **Review fixes** (2026-12-12): the stand-in left-behind check covers a named module's submodules
  (a package popped alone leaves its submodules built for the faked platform, the filelock
  mechanism itself); each record is judged once, so an outer test running an in-process inner run
  with the harness is not failed again for an inner test's import; the hook reads
  `getattr(sys, 'platform', None)`, so a deleted `sys.platform` raises from no audited operation;
  a background thread's import counts against the test faking the platform at that moment.
- **Review round 2** (2026-12-12): the left-behind scan of `sys.modules` ran for every test and
  read the live dictionary. It now runs only for a test naming a stand-in, over a snapshot
  (`tuple(sys.modules)`), so a thread importing during teardown cannot raise "dictionary changed
  size". The check at a test's end, timed in a process that imported the harness (1,051 modules
  loaded; best of three loops of 2,000 calls): before, 125 microseconds for a test naming no
  stand-in and 180 for one naming one; after, 0.5 and 180.
- **Rule**: `.claude/rules/testing.md` (path-scoped to tests).
- **Not covered**: other globals modules read at import (`os.name`, `platform.system()`,
  environment variables); imports between tests or during collection; a first import that
  happens on a platform the worker never fakes (the set of modules already imported differs by
  OS, so a test can be clean on macOS and not on Windows, but the guard then fails it there).
