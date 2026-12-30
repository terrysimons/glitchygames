# The Worker Log Relay's stop() Could Not End a Thread Stuck in a Read

- **Description**: `WorkerLogRelay.stop` set a flag that the relay thread reads only between
  reads. A thread blocked inside `recv` (waiting for the rest of a record) never saw it, so `stop`
  waited its whole `STOP_JOIN_SECONDS` (5 s), logged "did not end" at ERROR and leaked the thread.
- **Status**: Fixed (Bundle 12). Windows is not run here: see "Not verified".
- **Evidence**: PR #438 (Bundle 11), CircleCI job 9272 on Windows:
  `tests/test_worker_log_relay.py::test_a_thread_stuck_in_a_cut_short_record_is_reported_not_hidden`
  (Windows branch) failed once; the same test passed in 0.47 s on #437 and Bundle 11 did not touch
  the relay. Triage (about 65-70% sure, `.ledger/triage/438-windows/`): CPython's Windows
  `PipeConnection` read waits with no time limit; a writer killed in the middle of a record larger
  than the 64 KiB pipe buffer cancels its bytes; while any writer handle stays open (the test's
  held editor end; in production the spawn's duplicated handle during a worker's first second) the
  read never ends. Related earlier rounds: bugs/2026-12-28-windows-ci-relay-pipe-writes-and-posix-path-keys.md
  (A2) and bugs/2026-12-28-ai-worker-logs-did-not-reach-the-game-log.md.
- **Fix** (owner, 2026-12-29: "stop() closes the reader"): when the join times out, `stop` closes
  the relay's reader (the end the thread reads) and joins again for `CLOSE_JOIN_SECONDS` (1 s). A
  read blocked on the closed reader ends with the `OSError` / `EOFError` / `ValueError` the loop
  already treats as the end of the pipe. Only a thread that still has not ended is logged at ERROR
  and left.
- **Test gap**: the only tests that held the thread in a read were the POSIX real-pipe test (which
  asserted the leak as the expected result) and a stub whose `poll` blocked; none released a
  blocked `recv`, and the Windows real-pipe test depended on a real kill and OS timing.
- **Tests** (all on every platform, no real timing): `test_stop_closes_the_reader_so_a_thread_stuck_in_a_read_ends`
  (3 cases: a `recv` that blocks until `close` then raises `OSError`, `EOFError`, `ValueError`;
  failed first: reader never closed, ERROR logged, thread left) and
  `test_a_reader_that_stays_blocked_after_the_close_is_still_reported` (closing is an attempt: the
  ERROR names both limits). The POSIX real-pipe test has one branch per platform, each
  asserting what the platform does (measured: macOS wakes the blocked read on close and the thread
  ends quietly with `OSError: got end of file during message`; Linux does not, so `stop` reports at
  ERROR and the thread ends once the writer closes). Linux was measured with a stand-alone probe
  (pipe, half a record, blocked `recv` on a thread, `close` from another) in a `python:3.13-slim`
  Docker container (arm64 VM): `nox -s test-linux-ci` takes no pytest arguments and runs the whole
  suite emulated, so the repository's test itself was not run on Linux. Windows is unverified.
- **Class**: an unbounded blocking read that the stopper cannot reach, because the stop signal is
  checked only between reads. Sweep: `worker_log_relay.py` (fixed); `ai_response_reader.py`
  `AIResponseReader.stop` (same class: reads `Queue.get(timeout=...)`, whose timeout does not cover
  a record cut short; FIXED in the same item: after its join times out it calls `close_source`
  (the manager passes the response queue's `close`), joins `CLOSE_JOIN_SECONDS` more and reports
  only a thread that still has not ended; forcing tests in
  `test_bitmappy_ai_response_reader.py`);
  `ai_link.py` session `recv(timeout=...)` (bounded by its own timeout; covered);
  `ai_worker.py` request-queue `get()` (the worker is the killable process, ended with the editor;
  covered); `replay/tools/compare.py` `connection.recv` (tool, bounded by its caller's deadline;
  not examined further, uncovered). No other `recv` loop in `src/`.
- **Invariant**: the two tests above; the relay docstring is the contract.
- **Not verified**: the Windows branch of the real-pipe test (that closing the reader wakes a
  `PipeConnection` read pending on `WaitForMultipleObjects`/an overlapped read) needs a Windows
  CI run; the test's expectation (no ERROR) is now only true if it does, and it fails honestly if
  not.
