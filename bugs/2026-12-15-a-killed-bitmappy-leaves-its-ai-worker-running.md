# A Killed Bitmappy Leaves Its AI Worker Running

- **Description**: force-killing the editor leaves its AI worker process running, with nothing to stop
  it but the user.
- **Status**: Open
- **Priority**: Low. It takes a kill or a crash, and the worker left behind is idle, but each one
  leaves another.
- **Reproduction**: 2026-12-15, macOS, Python 3.15.1: a process started a real `AIManager` and its
  real worker, then sent itself SIGKILL. The worker was running, with parent 1, 7 s and 33 s after it
  started, and was then stopped by hand. Not run: a crash, and Windows (ending the task there).
- **Root Cause**: cleanup runs in the editor, so a killed editor runs none. The worker waits in
  `request_queue.get()`, which would fail if every writing end of the pipe closed, but the worker
  holds a writing end itself: a `multiprocessing.Queue` gives its child both. `daemon=True` does not
  help: the parent terminates its daemon children as it exits normally.
- **Likely fix**: the worker watches its parent (`multiprocessing.parent_process()`, whose `sentinel`
  can be waited on) and ends when the parent has. It must also see it while it waits for an answer,
  which can take 600 s. Not tried.
- **Test gap**: no test ends the editor's process without its cleanup, and
  `tests/child_process_guard.py` records no `multiprocessing` worker.
- **Related**: [Bitmappy's quit can leave a slow AI worker
  running](2026-12-15-bitmappy-quit-leaves-a-slow-ai-worker-running.md), whose triage found this.
- **Reporter**: the triage of PR #389's Windows CI failure
- **Date Reported**: 2026-12-15
- **Files**: `src/apps/bitmappy/src/bitmappy/ai_worker.py`
