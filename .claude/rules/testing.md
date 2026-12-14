---
paths:
  - "tests/**"
  - "src/**/tests/**"
---

# Testing (the test harness's rules)

Claude Code loads this rule when it reads or edits a test (the `paths` above), so `CLAUDE.md`
stays within its size limit (`tests/test_claude_md.py`). It is the home for test-harness rules
that `CLAUDE.md`'s Testing Guidelines have no room for.

## No module first imported under a faked `sys.platform`

A module that reads `sys.platform` as it loads is built for the faked platform when a test first
imports it while the platform is patched, and stays that way for every later test on the worker
(filelock on Windows: bugs/2026-12-12-filelock-first-imported-under-a-faked-platform.md). The
harness fails such a test (`tests/platform_patched_imports_guard.py`), from its setup's start to
its teardown's end. The string form `mocker.patch('package.attribute')` imports `package`, so it
counts. The ways out, as the failure message says:

- Import the module before patching the platform.
- When the test means the module must not be needed (the browser lacks it), make it unimportable:
  `mocker.patch.dict(sys.modules, {'name': None})`, which raises `ImportError` with no import.
- A stand-in the test builds and removes itself (a package in `tmp_path`): name it with
  `@pytest.mark.stand_in_modules('name')`. It and its submodules must then be gone from
  `sys.modules` after teardown, and a name never imported under a faked platform is a stale mark.

The guard fires only where the module is not yet loaded (a test alone, or first on a worker), so
check a platform-faking test alone: `uv run pytest -n 0 --dummy-only --no-cov path::test`.

## Live frames take a fixed frame time

The harness pins the live frame-time door (`LiveSources.frame_seconds`) to `FRAME_SECONDS`
(1/60 s) for every test, from its setup's start to its teardown's end (`tests/live_frame_time.py`):
every live loop a test runs in process (`start()`, `begin_frames`/`run_frame_step`,
`GameHost.run_async`, the playback tests' `step_finishing`) takes it, so a slow frame on a busy
machine draws what a quick one does (bugs/2026-12-13-live-test-frames-run-on-measured-frame-time.md).
A replay's frames still take the recording's dt, and a test's own pin goes over the harness's.

- A test about real frame timing marks itself `@pytest.mark.measured_frame_time(reason=...)`:
  its live frames take their measurement. One that also draws (`draws_frames`) must be marked
  `frames_vary(reason=...)`, or the harness fails it at setup; so must a reason be given.
- A test that needs other live frame times pins the door itself
  (`mocker.patch.object(LiveSources, 'frame_seconds', ...)`, or `step_finishing`'s
  `live_frame_seconds=`); it needs no pin for `FRAME_SECONDS`. Pin it only in function scope:
  the harness puts its own door back after each test, so a module- or session-scoped fixture's
  pin would be dropped after its first test, and the harness fails the test that leaves one.
- Not covered: a game a test runs in a child process measures its own frames.
