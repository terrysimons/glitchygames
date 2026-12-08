# In-Process Replays Discarded Their Exit Code

- **Description**: Two tools replay a recording in their own process, hooking each frame, and
  ran the game's console script inside `contextlib.suppress(SystemExit)`:
  `scripts/mirror_measurements/common.py`'s `replay_with_hook` (every mirror measurement:
  `churn`, `clone_loop`, `clone_speed`, `state_size`) and `tests/replay/removed_sprites_watch.py`
  (the child of `tests/replay/test_removed_sprites_are_freed.py`). A headless replay stops at its
  first divergence (replay/driver.py, rule 8), so a recording that no longer replays was measured
  or watched only up to the divergence, and both reported success. The sibling of
  bugs/2026-11-28-nothing-replayed-the-ai-behaviour-recordings.md, whose own fix in
  `scripts/ai_behaviour/capture.py` was a third, hand-written copy of the same in-process run.
- **Status**: Fixed (2026-12-07, `fix/shared-in-process-replay-helper`).
- **Priority**: Medium: no golden diverges today (the goldens' own tests would say so), but a
  measurement taken on a branch that breaks a golden would publish numbers for a fraction of the
  recording without a word.
- **Root Cause**: A game's entry point always ends with SystemExit (the engine's exit with the
  replay's code, SUCCESS included). Both tools suppressed it to keep their process alive for the
  report afterwards, and the suppression dropped the code with it (`git log -S`: both came in
  with #157 and #163, the Lucid Circuit work, with no reason recorded; keeping the process alive
  still holds, dropping the code never did). Each in-process caller had its own copy of "set
  sys.argv, load the entry point, call it, restore sys.argv", so #337's fix in capture.py reached
  neither of the others.
- **Evidence**: Reproduced on 2ece73d7e with a copy of PaddleSlap's golden whose first sprite
  moves 1 px down from frame 100 on (622 frames): `replay_with_hook` printed `Replay diverged at
  frame 100: sprite VerticalPaddle#0 rect expected [0, 101, 20, 100], got [0, 100, 20, 100]`,
  hooked 101 frames, returned normally, and the process exited 0 (the untouched copy: 622 frames,
  exit 0). In a real measurement run that output is captured and shown only on failure
  (`run_measurement`), so nothing is seen at all. `python -m tests.replay.removed_sprites_watch
  paddleslap TAMPERED` exited 0 with `{"sprites_seen": 4, "checks": 0, ...}` (untouched: 7 seen,
  2 checks); for Drawing Fire, whose test expects 0 sprites and no checks, a divergence would pass.
- **Fix**: One shared helper, `glitchygames.replay.tools.children.replay_recording_in_this_process`
  (engine, since tests import only the installed engine and the engine never imports scripts/):
  it runs the console script with `headless_replay_arguments` (the child replay's), restores
  `sys.argv` however the run ends, and returns the replay's `ExitCode` (no status is SUCCESS; a
  status no `ExitCode` names raises `UnknownExitStatusError`). All three callers use it and the
  copies are gone. `replay_with_hook` raises `ReplayCutShortError` naming the recording and the
  code; the watch prints `replay_exit_code` in its report and exits with the code; capture.py
  keeps its message, now with `ExitCode.describe()`. The callers now replay at `--log-level
  warning` (the child replay's) rather than `error`.
- **Test gap**: No test ran either tool on a recording that diverges, and the mirror
  measurements had no tests at all. Nothing stated that an in-process run's exit code must reach
  its caller.
- **Regression tests** (each shown failing on 2ece73d7e): `tests/test_mirror_measurements.py`
  (a tampered stand-in recording through `replay_with_hook` in a child fails naming
  `REPLAY_DIVERGED (1)`; every unsuccessful `ExitCode` raises `ReplayCutShortError`);
  `tests/replay/test_removed_sprites_are_freed.py::test_a_watched_replay_that_diverges_ends_with_the_replays_exit_code`;
  `tests/replay/tools/test_children.py` (every `ExitCode`, no status, a returned status, unnamed
  statuses, the command line and `sys.argv`; and a divergence, a refusal and a clean replay one
  after another in one process, each with its own code).
- **Defect class and sweep**: "an in-process game run's exit code is never discarded". Swept
  every `except SystemExit`, `suppress(SystemExit)` and entry point called in place in `src/`,
  `scripts/`, `tests/` and `browser/`:
  - `scripts/mirror_measurements/common.py:236`, `tests/replay/removed_sprites_watch.py:93`:
    uncovered, fixed here.
  - `scripts/ai_behaviour/capture.py`: covered by #337; moved onto the helper.
  - `scripts/frame_phase_probe.py:561` (a live desktop run, not a replay): suppressed SystemExit
    and returned 1 when the probe had not reported, so a crash failed but its code (70, or a
    signal's) was lost. Fixed: any code but SUCCESS passes through (re-raised).
  - Covered: `src/glitchygames/engine/game_engine.py:4054` (the engine's own boundary, reads the
    code), `src/apps/bitmappy/src/bitmappy/editor.py:1657` (re-raises), `browser/boot.py:218`
    (shows the code), `src/glitchygames/inner_game.py` (`CONTAINED_ERRORS`: the outcome names
    the SystemExit), `tests/replay/tools/test_compare_trace.py:2205` and
    `tests/world/test_gameplay_replay.py:362` (read the code).
  - `scripts/mirror_measurements/live_stream_cost.py` (review round, a consumer one level up):
    with `--clone-load`, its clone (`clone_loop`) returns at once with a failed replay's code,
    which the live run never read (`stop_command` ignores it, the clone's output was never
    shown), so a "with-clone" run on a diverging recording was a run with no clone. Fixed:
    before stopping the clone, `fail_if_the_clone_ended` raises `CloneEndedError` naming the
    recording and the clone's exit status, with its output (test:
    `tests/test_mirror_measurements.py::test_a_live_run_whose_clone_ended_early_fails_naming_the_clone_and_its_exit`,
    shown failing with the check disabled: `DID NOT RAISE`).
  - Not swept: the mirrored `ReplaySources.end_frame` wrappers in capture.py and common.py (a
    hook, not an exit code), left as they are.
- **Invariant**: `tests/test_in_process_exit_code_guard.py` scans the repository's code: no
  `suppress(SystemExit)`, every `except SystemExit` raises again or reads the caught `.code`,
  only the helper's own body loads and calls an entry point in place, no call of the helper
  drops its `ExitCode` (but in a `pytest.raises` block), and no `except BaseException` or bare
  `except:` in `scripts/`, `tests/` or `browser/` ends without raising again (none existed; the
  engine's and members' are held by tests/test_base_exception_handler_source_guard.py). A bool
  status (`sys.exit(True)`) raises `UnknownExitStatusError` too. On 2ece73d7e it lists six
  findings (capture.py:273, common.py:236 and 237, frame_phase_probe.py:561,
  removed_sprites_watch.py:93 and 94).
- **Files**: `src/glitchygames/replay/tools/children.py`, `scripts/ai_behaviour/capture.py`,
  `scripts/mirror_measurements/common.py`, `scripts/frame_phase_probe.py`,
  `tests/replay/removed_sprites_watch.py`, `tests/replay/test_removed_sprites_are_freed.py`,
  `tests/replay/tools/test_children.py`, `tests/test_mirror_measurements.py`,
  `tests/test_frame_phase_probe.py`, `tests/test_ai_behaviour.py`,
  `tests/test_in_process_exit_code_guard.py`, `tests/test_suite_collection.py`,
  `scripts/mirror_measurements/live_stream_cost.py`,
  `docs/architecture/gameplay_replay.md`.
