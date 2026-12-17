# A Killed Bitmappy Leaves Its AI Worker Running

- **Description**: force-killing the editor leaves its AI worker process running, with nothing to stop
  it but the user.
- **Status**: Fixed (2026-12-16, PR #406). Its tests passed on Linux and macOS in CI. Windows has not
  exercised it yet: in PR #406's first Windows run the three tests of an editor that ends without
  cleanup stopped before their editor ended, at a fault of their own (see Tests). The packaged app was
  run on macOS with an idle worker: after a SIGKILL of the editor's process, all its processes were gone
  within 0.2 s. Not run there: a busy worker.
- **Priority**: Low. It takes a kill or a crash outside Python, but each one left two more processes:
  the worker, and the resource tracker Python keeps beside it.
- **Reproduction**: 2026-12-16, macOS, Python 3.15.1: the whole editor (`bitmappy.main()` on the dummy
  drivers) with its real manager and worker, looked at 5 s and 30 s after it ended. Each was run once
  with the worker idle and once with it busy with a request, and the two did the same:

  | The editor ends by | The worker, before the fix |
  | --- | --- |
  | SIGKILL, SIGQUIT, a segfault, `os.abort`, `os._exit` | still running, with parent 1 |
  | SIGTERM, SIGINT, SIGHUP | ended by the editor's cleanup |
  | An unhandled Python exception | ended by the editor's cleanup |
  | A normal quit | ended by the editor's cleanup |

- **Root Cause**: cleanup runs in the editor, so a killed editor runs none. `daemon=True` does not help:
  the parent terminates its daemon children as it exits normally. What kept the worker depended on
  what it was doing:
  - **Idle**: it waits in `request_queue.get()`, which would fail if every writing end of the pipe
    closed, but a `multiprocessing.Queue` gives its child both ends, so the worker holds one itself.
  - **Busy**: it is not reading the queue, so it stayed at least until its request ended: up to 600 s an
    attempt, and five attempts. Then it was idle, and stayed.
  - **With an answer unread**, larger than the pipe holds (64 KB): even its exit waits, for good, until
    the answer is read, as it holds the reading end too.
- **Solution**: the worker's first act is `glitchygames.process.end_with_the_parent()`. A daemon thread
  waits on `multiprocessing.parent_process()` and then ends the worker with `os._exit`, so what the
  worker is doing does not matter. The owner approved the thread: it is in the worker's process, never
  in the game's. Measured with a prototype of it: the worker was gone 0.02 to 0.03 s after a SIGKILL, and
  a normal quit took as long as before.
  - Rejected: waiting on the queue and the parent together, or closing the worker's own writing end.
    Both end an idle worker only.
- **What a user sees**: nothing, but Python's resource tracker prints a warning about 6 leaked
  semaphores, as it removes what the killed editor could not.
- **Test gap**: no test ended the editor's process without its cleanup, and two guards did not see
  `multiprocessing`: `tests/child_process_guard.py` and
  `tests/test_child_launches_go_through_process.py`. Both do now.
- **Tests**: `TestRealWorker` in `src/apps/bitmappy/tests/test_bitmappy_ai_manager.py`: a real run ended
  with `os._exit`, with its worker idle, busy, and holding an unread answer. Each failed before the fix.
  A suspended editor keeps its worker, which goes on answering. `TestEndWithTheParent` in
  `tests/test_process.py`.
  - Their first Windows run timed out with no worker connected. The test's editor waited for its order in
    `sys.stdin.readline()`, on a pipe, while its worker started. On Windows a process gets its parent's
    standard input, and Python looks at it before it runs any code; a pipe does one operation at a time,
    so the worker waited for the read to end. [CPython issue
    78961](https://github.com/python/cpython/issues/78961) is the same hang, still open, and [Microsoft's
    blog](https://devblogs.microsoft.com/oldnewthing/20111202-00/?p=8983) explains it. This cause is from
    those sources and the run's log: it was not reproduced on a Windows machine. The order now comes over
    the loopback connection, and a worker that never connects fails with what runs and where it waits.
  - Bitmappy itself is not affected: nothing in the engine or the editor reads standard input.
- **Invariant**: every long-lived child ends when its parent has ended, however the parent ended and
  whatever the child was doing.
- **Sweep**: the worker was the only `multiprocessing` child in the product. Covered already: the onion
  skin's replay (`replay/tools/compare.py`: its next write fails) and the paired behavior workers
  (`scripts/ai_behaviour/paired.py`: their input ends). Uncovered then: four hand-run tools, fixed
  since ([their record](2026-12-16-hand-run-tools-leave-their-children-running.md)). Not settled: ssh in `scripts/measure_on_raspberry_pi.py`. Every other child is
  a command that ends by itself.
- **Related**: [Bitmappy's quit can leave a slow AI worker
  running](2026-12-15-bitmappy-quit-leaves-a-slow-ai-worker-running.md), whose triage found this, and
  [the AI service keeps working for a client that
  left](2026-12-16-the-ai-service-keeps-working-for-a-client-that-left.md), found here.
- **Reporter**: the triage of PR #389's Windows CI failure
- **Date Reported**: 2026-12-15
- **Files**: `src/glitchygames/process.py`, `src/apps/bitmappy/src/bitmappy/ai_worker.py`
