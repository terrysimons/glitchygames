# asyncio Set Up Under a Faked Platform

- **Description**: On #372's Windows job (CircleCI job 7455, test-python-3-15-windows, node 0,
  seed 3082737582),
  `tests/fonts/test_font_loader.py::TestTheDownloadClientLoadsOnlyForASession::test_a_browser_start_with_no_session_never_imports_the_download_client`
  errored at teardown: the platform guard (`tests/platform_patched_imports_guard.py`) reported
  that it "first imported 1 module(s) while sys.platform was patched to 'emscripten' (really
  'win32'): asyncio.unix_events". Latent on main: #372 does not touch the test or the font code.
  Evidence: `.ledger/triage-tools/pr372-windows/` (the job's JSON and node 0's test output).
- **Status**: Fixed (2026-12-13, `fix/font-loader-test-imports-before-faking-the-platform`,
  test harness only).
- **Priority**: Medium. A Windows-only flake that depends on the test order (the seed and the CI
  split), so it lands on unrelated PRs; where it happens, the worker's asyncio keeps a Unix
  policy on Windows for every later test.
- **Root Cause**: asyncio chooses its default event loop policy on first use, not on import:
  `asyncio.events._init_event_loop_policy` (CPython 3.15) imports `windows_events` when
  `sys.platform == 'win32'` and `unix_events` otherwise, and keeps the policy for the process.
  The test fakes `emscripten` and then runs the font start, which makes an event loop. When no
  earlier test on the worker had used asyncio, that was the first use, made under the faked
  platform: on Windows asyncio imported `unix_events` (the guard's report) and installed a Unix
  policy. On macOS and Linux `unix_events` is already loaded by `import asyncio`, so the guard
  never sees an import there, but the same lazy choice is made under the faked platform.
- **Evidence**: The regression test runs a child pytest whose only test (so a worker's first)
  fakes the other platform family and makes an event loop. Before the fix, on macOS, faking
  `win32`: the guard reported "first imported 2 module(s) while sys.platform was patched to
  'win32' (really 'darwin'): asyncio.windows_events, _overlapped", and asyncio raised
  `ImportError('win32 only')` (the mirror image of the Windows failure). After the fix: passed,
  and the loop is the real platform's.
- **Solution**: The harness's `pytest_sessionstart` (every process: the controller and each xdist
  worker) calls `set_up_platform_lazy_state()` (`tests/platform_patched_imports_guard.py`), which
  makes and closes one event loop on the real platform, so asyncio's policy is chosen before any
  test can fake the platform. One place covers every platform-faking test (12 files patch
  `sys.platform`), not just the font test.
- **Test gap**: The guard catches a module imported under a faked platform, but asyncio's choice
  is lazy state behind an import that has already happened on POSIX, so the guard can only see it
  on Windows, and only when the order makes that test a worker's first asyncio user. No test
  pinned "lazy platform-dependent state is set up before any test".
- **Defect class**: state the standard library or a dependency chooses by `sys.platform` on first
  use rather than on import. Swept: asyncio's policy (fixed here); filelock is import-time (the
  2026-12-12 record). Other lazily platform-chosen state is caught by the guard only when it
  imports a module; `set_up_platform_lazy_state` is the one place to add the next one.
- **Tests**: `tests/test_platform_patched_imports_guard.py::test_asyncio_is_set_up_for_the_real_platform_before_any_test`.
