# Bitmappy's Quit Can Leave a Slow AI Worker Running

- **Description**: `AIManager.cleanup` can return while its worker process is still running, and
  log `AI process cleanup completed`. The worker is not orphaned: Python's own exit waits for it
  without a limit, so the command ends later than its log says, and nothing says why.
- **Status**: Fixed (2026-12-15, `fix/ai-worker-cleanup-waits`). Not yet seen to pass on Windows CI
  under the load that failed it.
- **Priority**: Low. It failed one Windows CI run (PR #389, job 7912); the 34 other Windows runs
  looked at passed.
- **Reproduction**: `TestRealWorker.test_a_live_run_starts_one_worker` found
  `children_after_cleanup` 1, not 0. It needs a worker that takes longer to end than the waits
  after it is told to. On macOS (Python 3.15.1), with a real spawned worker planted to end 4 s after
  its first SIGTERM, and `kill` made the same as `terminate` as it is on Windows:

  | Planted | Cleanup took | Children after it, before | After the fix |
  | --- | --- | --- | --- |
  | A worker that never reads its queue | 2.0 s | 0 | 0 |
  | A worker that ignores SIGTERM | 3.0 s | 0 | 0 |
  | A worker that ends 4 s after it is told to | 3.5 s (6.0 s after the fix) | 1 | 0 |
  | `terminate` refused with `PermissionError` | 2.0 s | 1 | 0 |

- **Root Cause**: the shutdown joined 2 s, terminated and joined 1 s, killed and joined 0.5 s, then
  killed once more and returned without waiting or looking again. Each way to leave a child behind
  ends at that last kill: the joins ran out, or a step raised and skipped the rest of them.
  - Read in CPython 3.15.1's `multiprocessing/popen_spawn_win32.py`, not run: on Windows `kill` is
    `terminate`, and both are `TerminateProcess`, which only starts the end. The kills add nothing
    to the terminate but 0.5 s of waiting, so a worker had 1.5 s to end. It may also refuse a
    process that is already ending (`PermissionError`).
  - On macOS and Linux SIGKILL ends the worker in milliseconds, so only an error in a step leaves
    one.
  - Which of the two happened in job 7912 is not known: the worker's log was not kept.
- **Why it was so**: the 1 s, the 0.5 s and the last kill came in together (PR #50) with no reason
  recorded; the 2 s got its name with BUGS.md #52.
- **Solution**: one kill at the end, which both ways reach, then a wait of at most
  `AI_WORKER_KILL_TIMEOUT_SECONDS` (10 s, the grace `glitchygames/process.py` gives a child). A
  refused kill is still waited for. The log says `cleanup completed` only when the worker has ended,
  and warns with its process id when it has not. The worker of job 7912 ended within the test's
  11.8 s, since the command's exit had waited for it.
- **What a user sees**: nothing new when the worker ends in time. When it does not, a normal quit
  holds the window up to 10 s, where it closed sooner and the command went on waiting unseen.
- **Test gap**: the fake process of the shutdown's tests answered `is_alive` from a script, so no
  test asked whether the worker had ended when cleanup returned. The test that failed dropped its
  child's log.
- **Tests**: `TestCleanup` in `src/apps/bitmappy/tests/test_bitmappy_ai_manager.py`: a worker that
  ends late, or refuses to be stopped, has ended when cleanup returns; one that never ends is
  reported after a bounded wait. Time is only the timeouts given to `join`. `run_in_a_child` now
  passes its child's standard error on, so a failing `TestRealWorker` test shows the shutdown's steps
  and their times.
- **Found beside it, open**:
  - **A quit can hang for good.** At exit Python joins the request queue's feeder thread, which
    cannot finish writing once the worker is gone and the pipe is full. Reproduced on macOS: with a
    worker that had read nothing, 3 unread requests of a real request's size (26 KB) hung the exit
    and 2 did not. A user reaches it by asking again while an answer is slow (the worker reads one
    request at a time, and waits up to 600 s for the service), then quitting. Read, not run: the
    pipe holds 8 KB on Windows, so one unread request may be enough there. Likely fix: the request
    queue's `cancel_join_thread()` in the shutdown.
  - **An editor that is killed leaves its worker running.** After SIGKILL of the parent the worker
    was still there 33 s later, waiting on its queue: it holds the queue's writing end itself, so it
    never sees it close. A crash or a forced quit does the same.
- **Sweep**: every place in `src/`, `scripts/` and `tests/` that stops a process or thread.
  Confirms the end: `glitchygames/process.py` (`run_command`, `stop_and_reap`, `stop_command`) and
  its callers, `audio/diagnostics.py`. Bounded, and reports a thread that is still running:
  `ai_link.py`, `events/voice.py`. Never joined, daemon threads by design: `ai_console.py`,
  `audio/controller_audio.py`, `audio/voice_assistant.py`; `fonts/session.py` shuts its executor down
  without waiting. Tests: threads are checked after each test by `tests/leaked_state_guard.py`, and
  children started through `subprocess` by `tests/child_process_guard.py`. Not covered: the latter
  records no `multiprocessing` worker, and nothing on Windows; and the fake worker server in
  `services/ai-service/tests/conftest.py`, a suite of its own, whose `thread.join(timeout=5)` is not
  followed by a check.
- **Reporter**: PR #389's Windows CI
- **Date Reported**: 2026-12-15
- **Files**: `src/apps/bitmappy/src/bitmappy/ai_manager.py`
