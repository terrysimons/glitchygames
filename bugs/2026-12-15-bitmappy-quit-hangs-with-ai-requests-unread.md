# Quitting Bitmappy Can Hang With AI Requests Unread

- **Description**: quitting Bitmappy could hang for good when the AI worker is stopped with requests it
  has not read. The window closed and the worker was gone, but the command never ended.
- **Status**: Fixed (2026-12-15, `fix/ai-worker-cleanup-waits`; the owner approved the fix)
- **Priority**: Medium. It needs an AI service that is slow to answer and a user who asks again, or
  one large request; the command then had to be killed.
- **Reproduction**: 2026-12-15, macOS, Python 3.15.1. "Hung" is still running after 20 s.
  - The whole editor (`bitmappy.main()` on the dummy driver), with a worker that reads nothing. On an
    empty canvas a request is 15.5 KB, so it took 5 unread: 3 and 4 ended, 5 hung, whether the editor
    was quit, sent SIGTERM, or sent SIGINT as well, during the shutdown's wait or just before the
    shutdown. With the fix each of the four ended.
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
    With the fix, a quit with three requests unread ended there in PR #394's CI run; the hang
    itself was not tried on Windows.
- **Solution**: `cancel_join_thread()` on the request queue as `AIManager.setup` makes it. It only
  stops Python's exit from waiting for the writing thread, which goes on writing while cleanup waits
  for the worker, so a worker that answers still reads every request and the shutdown message. What
  is dropped is what a worker that has ended, or that the exit terminates, had not read.
  - In cleanup it would not always run: a signal during the wait for the worker ends cleanup, and a
    second signal just before cleanup skips it. Each hung with the call later than the signal.
  - Taking the unread requests back before the shutdown message was not enough: when the user quits
    right after asking, they are not in the pipe yet, and it hung 3 times out of 3.
  - Letting one request out at a time was not enough: one large request still hung.
- **Test gap**: the manager's tests used fake queues, and the real worker's tests sent one request with
  no training library (7 KB), which fits the pipe.
- **Tests**: `TestRealWorker` in `src/apps/bitmappy/tests/test_bitmappy_ai_manager.py`, real processes
  stopped at a time limit: three requests unread, one large one, a quit right after asking, a SIGTERM
  in the shutdown's wait, and an exit without cleanup each end; a worker that answers gets every
  request and the shutdown message. Each checks that more is sent than the pipe holds. `TestSetup`:
  the exit does not wait, from setup on. `TestCleanup`: cleaning up twice, and with no worker.
- **Related**: [Bitmappy's quit can leave a slow AI worker
  running](2026-12-15-bitmappy-quit-leaves-a-slow-ai-worker-running.md), whose triage found this.
- **Reporter**: the triage of PR #389's Windows CI failure
- **Date Reported**: 2026-12-15
- **Files**: `src/apps/bitmappy/src/bitmappy/ai_manager.py`,
  `src/apps/bitmappy/src/bitmappy/protocols.py`
