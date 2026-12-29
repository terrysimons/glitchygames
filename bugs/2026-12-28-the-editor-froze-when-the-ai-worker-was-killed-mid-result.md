# The Editor Froze When the AI Worker Was Killed in the Middle of a Result

- **Description**: Bitmappy's frame loop read the AI worker's responses with
  `ai_response_queue.get_nowait()` (`AIManager.check_responses`, every frame). When the worker was
  killed while it was writing a large `AIResponse` (an out-of-memory kill, a crash, a Task Manager
  "End task"), the editor's main thread blocked for good inside that call and the window froze.
- **Status**: Fixed.
- **Reproduced on the base** (macOS, `spawn`): the triage script
  `.ledger/triage/ai-worker-killed-mid-result-repro.py` (idle kills are clean: `Empty`), and the
  test `TestKilledRealWorker.test_a_worker_killed_in_the_middle_of_a_response_does_not_freeze_the_frame_loop`:
  a real spawned worker answers with an 8 MB response, the editor does not read, the worker blocks
  mid-write on the full pipe and is killed with `SIGKILL`; `check_responses` then did not return
  within its bounded 10 s wait (`frame_loop_blocked` was `True`; the test failed with
  `assert True is False`).
- **Root cause**: `multiprocessing.Queue.get_nowait` only checks that the pipe has something to
  read (`poll`), then waits, with no limit, for the whole message. A killed writer leaves half a
  message and the end of the pipe never comes, because the editor itself holds the response
  queue's write end (a `Queue` keeps both ends). `get(timeout=...)` does not help: the timeout
  covers only the wait for the lock and the first bytes. On Windows the same read either hangs or
  raises CPython's bare `AssertionError` (`left > 0` in `PipeConnection._get_more_data`), which
  `check_responses` did not catch (it caught only `Empty`, `OSError`, `ValueError`,
  `AttributeError`, `TypeError`).
- **Fix** (the owner's decision of 2026-12-28, "Reader thread + close end"):
  `src/apps/bitmappy/src/bitmappy/ai_response_reader.py`.
  1. `ResponseQueue` closes the editor's copy of the response pipe's write end once the worker has
     started (`close_editors_write_end`, the one use of `multiprocessing.Queue`'s private
     `_writer`, which the owner agreed to), so the worker's copy is the only one: its death, whole
     or mid-message, is an end of file and the read fails at once
     (`OSError: got end of file during message`).
  2. `AIResponseReader` does the blocking read on a thread (`ai-response-reader`, desktop only: the
     AI is off in the browser and in replays, so none starts there) and hands whole responses to an
     in-process `queue.Queue` that `check_responses` polls without waiting. The thread ends by
     itself on `EOFError`, `OSError`, `ValueError` or `AssertionError` (around the read only), and
     `stop` delivers what the worker already wrote, then ends it (bounded join; an ERROR if it
     cannot end, as `WorkerLogRelay.stop`).
  3. When the reader ended by itself, `check_responses` (once everything that arrived is handled)
     logs one ERROR, drops the requests that will get no answer and shows what a dead worker
     shows at a request ("AI process not available"). The next request cleans up and starts a new
     worker. `cleanup` stops the reader before it closes the queue. `stop` waits `STOP_JOIN_SECONDS`;
     a thread still in a read then has the queue closed under it (`close_source`) and gets
     `CLOSE_JOIN_SECONDS` more, and only one that still has not ended is reported at ERROR and
     left running. (The manager's earlier rule, "leave the response queue open when the reader
     cannot stop", existed because the first version never closed under a read; once `stop` closes
     the queue itself the rule was dead, and 2026-12-29 `cleanup` always closes both queues: a
     second close of a closed queue is harmless.) (The first version said "closing a pipe under a blocked read
     does not wake it" and never closed. Measured 2026-12-29: macOS wakes the read on close, Linux
     does not (a `python:3.13-slim` container); Windows is unverified.
     bugs/2026-12-29-log-relay-stop-could-not-end-a-thread-stuck-in-a-read.md.)
- **Test gap**: every test of `check_responses` read a fake queue, and the real-worker tests
  killed an idle worker or ended the editor; none killed a worker in the middle of a message.
  The child-process tests that read answers from the manager's queue now read what the reader
  delivered.
- **Class**: a main-thread (frame loop) read of a pipe whose write end the same process also
  holds, so a writer dying mid-message cannot end it. Swept: `worker_log_relay.py` (same class,
  already fixed: its thread plus closed write end, bugs/2026-12-28-ai-worker-logs-did-not-reach-the-game-log.md);
  the editor's request queue (only `put`s, on the queue's feeder thread, with
  `cancel_join_thread`: the frame loop never reads it; covered); the worker's own reads of the
  request queue (the worker is the process that may be killed; `end_with_the_parent` ends it with
  the editor; covered); no other `multiprocessing` queue, pipe or `recv` in `src/` (covered).
- **Invariant**: `tests/test_bitmappy_ai_response_reader.py` (a real queue: a response arrives
  whole; closing the editor's write end ends an idle read; every read error, `AssertionError`
  forced on every platform, ends the thread with a reason; a stuck thread is bounded and reported)
  and the real-worker test above (frame loop returns within its bound, thread gone, one ERROR,
  next request restarts the worker, no thread or child left).
