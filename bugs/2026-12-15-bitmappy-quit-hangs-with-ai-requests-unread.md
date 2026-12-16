# Quitting Bitmappy Can Hang With AI Requests Unread

- **Description**: quitting Bitmappy can hang for good when the AI worker is stopped with requests it
  has not read. The window closes and the worker is gone, but the command never ends.
- **Status**: Open. A fix was tried as a prototype, not built.
- **Priority**: Medium. It needs an AI service that is slow to answer and a user who asks again, or
  one large request; the command then has to be killed.
- **Reproduction**: 2026-12-15, macOS, Python 3.15.1: a real `AIManager`, its real requests (26 KB
  each with the training library loaded) and a real spawned worker. "Hung" is still running after
  20 s; a run that ends takes 3 to 7 s.

  | The worker | Asked before quitting | The exit |
  | --- | --- | --- |
  | Has read nothing yet | 3 times | hung |
  | Has read nothing yet | once, with 80,000 characters typed | hung |
  | Is waiting for an answer that does not come | 3 times (2 unread) | ended |
  | Is waiting for an answer that does not come | 4 times (3 unread) | hung |

- **Root Cause**: a `multiprocessing.Queue` writes to its pipe from a thread, which Python joins at
  exit with no limit (`Queue._finalize_join`, where the hung process's stack was). The pipe holds
  64 KB here. Once the worker is gone nothing reads it, and the editor holds the reading end open
  itself, so the write neither finishes nor fails.
  - A user reaches it because the worker reads one request at a time, waits up to 600 s for each
    answer (`AI_TIMEOUT`), and the editor lets them ask again meanwhile.
  - Read in CPython 3.15.1, not run: the pipe's buffer is 64 KB on Windows too (`BUFSIZE` in
    `multiprocessing/connection.py`), so it should take about as many unread requests there.
- **Likely fix**: `cancel_join_thread()` on the request queue as the first thing in
  `AIManager.cleanup`. All four rows then ended. It only stops Python's exit from waiting for the
  writing thread, which goes on writing while cleanup waits for the worker: a worker that answers
  still read all 3 requests and the shutdown message, and exited by itself with code 0. What can be
  lost is what a worker that has ended, or that the exit terminates, had not read.
  - In `_cleanup_queues`, after the wait for the worker, it is too late: a signal during the wait ends
    cleanup before it gets there. With 3 requests unread and a signal 0.5 s into cleanup the exit
    hung with the call there, and ended with it first.
  - Taking the unread requests back before the shutdown message is not enough: when the user quits
    right after asking, they are not in the pipe yet, and it hung 3 times out of 3.
  - Letting one request out at a time is not enough: one large request still hung.
- **Test gap**: the manager's tests use fake queues, and the real worker's tests send one request with
  no training library (7 KB), which fits the pipe.
- **Related**: [Bitmappy's quit can leave a slow AI worker
  running](2026-12-15-bitmappy-quit-leaves-a-slow-ai-worker-running.md), whose triage found this.
- **Reporter**: the triage of PR #389's Windows CI failure
- **Date Reported**: 2026-12-15
- **Files**: `src/apps/bitmappy/src/bitmappy/ai_manager.py`
