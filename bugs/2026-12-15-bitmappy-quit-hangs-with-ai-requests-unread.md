# Quitting Bitmappy Can Hang With AI Requests Unread

- **Description**: quitting Bitmappy could hang for good when the AI worker is stopped with requests it
  has not read. The window closed and the worker was gone, but the command never ended.
- **Status**: Fixed (2026-12-15, `fix/ai-worker-cleanup-waits`; the owner approved the fix)
- **Priority**: Medium. It needs an AI service that is slow to answer and a user who asks again, or
  one large request; the command then had to be killed.
- **Reproduction**: 2026-12-15, macOS, Python 3.15.1. "Hung" is still running after 20 s.
  - The whole editor (`bitmappy.main()` on the dummy driver), with a worker that reads nothing. On an
    empty canvas a request is 15.5 KB, so it took 5 unread: 3 and 4 ended, 5 hung, whether the editor
    was quit, sent SIGTERM, or sent SIGINT as well during the shutdown's wait. With the fix each of
    the three ended, within about 2 s.
  - A real `AIManager` and worker with no canvas, whose requests hold library examples (26 KB each):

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
- **Solution**: `cancel_join_thread()` on the request queue as the first thing in
  `AIManager.cleanup`. It only stops Python's exit from waiting for the writing thread, which goes on
  writing while cleanup waits for the worker, so a worker that answers still reads every request and
  the shutdown message. What is dropped is what a worker that has ended, or that the exit terminates,
  had not read.
  - In `_cleanup_queues`, after the wait for the worker, it would be too late: a signal during the
    wait ends cleanup before it gets there, and the exit hung.
  - Taking the unread requests back before the shutdown message was not enough: when the user quits
    right after asking, they are not in the pipe yet, and it hung 3 times out of 3.
  - Letting one request out at a time was not enough: one large request still hung.
- **Known limit**: cleanup must start. A second, different signal after the engine has stopped and
  before `main()` reaches cleanup would still leave the exit waiting (read, not run).
- **Test gap**: the manager's tests used fake queues, and the real worker's tests sent one request with
  no training library (7 KB), which fits the pipe.
- **Tests**: `TestRealWorker` in `src/apps/bitmappy/tests/test_bitmappy_ai_manager.py`, real processes
  stopped at a time limit: three requests unread, one large one, a quit right after asking, and a
  SIGTERM in the shutdown's wait each end; a worker that answers gets every request and the shutdown
  message. Each checks that more is sent than the pipe holds. `TestCleanup`: cleaning up twice, and
  with no worker.
- **Related**: [Bitmappy's quit can leave a slow AI worker
  running](2026-12-15-bitmappy-quit-leaves-a-slow-ai-worker-running.md), whose triage found this.
- **Reporter**: the triage of PR #389's Windows CI failure
- **Date Reported**: 2026-12-15
- **Files**: `src/apps/bitmappy/src/bitmappy/ai_manager.py`,
  `src/apps/bitmappy/src/bitmappy/protocols.py`
