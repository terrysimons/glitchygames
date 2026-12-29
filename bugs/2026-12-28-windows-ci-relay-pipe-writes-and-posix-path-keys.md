# Windows CI: Relay Tests Wrote to a Pipe Handle as a File Descriptor, and a Helper Compared Back-Slash Paths

- **Description**: Bundle 9 (#436) failed on Windows CI only (CircleCI job 9157, 2026-12-28; logs in
  `.ledger/triage/436-windows/`). Four causes: A1, B, A2 and C. A2 and C were unknown after the first
  round and were found in the second (CircleCI job 9180, evidence in `.ledger/triage/436-windows-2/`).
- **Status**: A1, B, A2 and C fixed (tests, plus one docstring in the product; no product
  behavior changed). Not yet run on Windows: A2's cause is read from CPython's source (about 80%),
  and the Windows run is its confirmation (the test prints the handle counts); C's cause is proven
  from SDL's source and its fix is exercised on every platform.
- **Root cause**:
  - A1 (`tests/test_worker_log_relay.py`): two tests wrote half a record with
    `os.write(connection.fileno(), ...)`. On Windows a multiprocessing pipe is a named-pipe handle
    (`PipeConnection`), not a descriptor (`OSError: [Errno 9] Bad file descriptor`), and the pipe
    carries whole messages, so no record is ever cut short there. Another test checked
    `isinstance(..., multiprocessing.connection.Connection)`, which `PipeConnection` is not. The
    two crashes left their relay threads running, which failed the next tests ("left process-wide
    state changed"): one failure cascaded.
  - B (`tests/test_browser_storage.py` `left_in`): `str(path.relative_to(folder))` gives
    back-slashes on Windows; the test compares with `/` literals. The browser (Pyodide) is POSIX and
    `browser/browser_storage.py` only uses `pathlib` there, so the product builds no OS-specific keys.
- **Fix**: A1: the two cut-short-record tests have a branch per platform (owner, 2026-12-28:
  "prove it on Windows first", not a skip). POSIX keeps the hand-written half record. On Windows
  they kill a real spawned writer mid-stream (a tight loop of numbered 200,000-character records)
  and assert only whole, gap-free records arrived and the thread ended, with nothing reported at
  ERROR when the editor's end stayed open. The first test's logic also runs on every platform as
  `test_a_killed_real_writer_delivers_only_whole_records_and_the_thread_ends` (passes on macOS).
  The second's Windows branch cannot run on POSIX: with the editor's end open, a POSIX reader hangs
  in the half record until `stop` closes the reader (2026-12-29, bugs/2026-12-29-log-relay-stop-could-not-end-a-thread-stuck-in-a-read.md):
  measured, macOS then wakes (the thread ends, nothing is reported) and Linux does not (the 5 s
  limit and the close's 1 s are reported); Windows is unverified. The POSIX branch asserts the
  macOS and the Linux outcome separately. The type check compares with the type `multiprocessing.Pipe()` gives; an autouse
  fixture stops every relay a test made even when the test fails mid-way (proven by a planted
  `RuntimeError`: only that test failed, no thread left). B: `.as_posix()`.
- **A2 (cause, about 80%: from CPython's source, not measured on Windows)**:
  `test_a_killed_real_worker_ends_the_relay_thread` killed the worker right after the setup. On
  Windows, starting a spawned worker pickles the pipe's write end with
  `multiprocessing.reduction.DupHandle` and no process id, which duplicates the handle into the
  editor; the worker closes that duplicate only when it unpickles its arguments, about a second
  after the start (Windows takes about 1 s to boot it). A worker killed before then leaves the
  duplicate open in the editor, so the relay thread sees no end of the pipe until `stop` ends it.
  macOS and Linux have no duplicate (the worker inherits the descriptor). Real impact: a worker
  killed in its first second on Windows leaves the relay thread running until the editor's
  cleanup, which always ends it. Owner decision (2026-12-28): "test waits, early kill pinned".
  Fix: the test now waits for the worker's first relayed record (`game.ai`) before the kill, and
  `TestAKilledRealWorkerAndTheLogRelay.test_a_worker_killed_before_it_started_does_not_outlive_the_cleanup`
  pins the early kill on every platform (the cleanup ends the thread; nothing at ERROR; whether
  the thread outlives the kill is not asserted, as it depends on the platform). Both print the
  process's handle counts on Windows (`GetProcessHandleCount` before the setup, after it, after
  the worker spoke and after the kill) in the failure's diagnostics: a Windows run confirms the
  mechanism when the count after the setup is one above the count after the worker spoke.
  `worker_log_relay.py`'s docstring names the pre-start window. Test gap: the test assumed the
  worker had started when it had only been told to. Fail-first: not reproducible on macOS (the
  old test passes there), so the wait is proven only by the test's own
  `worker_spoke_before_the_kill: True` assertion.
- **C (cause proven from SDL's source)**: SDL 2.32.10's Windows `SDL_getenv`
  (`src/stdlib/SDL_getenv.c`, the `__WIN32__` branch) returns a pointer into ONE shared static
  buffer. `DISKAUDIO_OpenDevice` (`src/audio/disk/SDL_diskaudio.c`, about lines 111-138) reads
  `SDL_DISKAUDIOFILE` first and `SDL_DISKAUDIODELAY` second, which overwrites the buffer: with both
  set, the recording is written to a file named by the delay's value (`30`) relative to the working
  directory, here the repository root (it littered CI's checkout). Only the slow-driver test sets
  both variables, so only its two trials failed; macOS and Linux (libc `getenv`) pass; the product
  never sets the delay. Fix, on every platform and one code path
  (`tests/audio/disk_driver_recording.py`, owner: "read the file SDL names"): the probe runs in the
  recording's own folder (a temporary one, never the repository root), and the recording is the file
  SDL's own "Writing to file [...]" line names, relative to that folder; a missing line or file
  fails loudly with the folder, the name, the output and the folder's listing. `run_probe`,
  `test_live.py`'s two recordings and the channel-fade tests all go through it. Test gap: the
  helper trusted the name it had asked for.
  - **SDL entry (for later)**: this is an upstream SDL defect *inferred from the source*, not yet
    validated on a Windows run. Filing it with the SDL project is a later step, after validation
    (owner, 2026-12-28: so that it can be validated and filed properly). Nothing has been sent to
    the SDL project.
- **Test gap**: nothing ran the relay tests with a Windows pipe, and a test that failed before its
  own `stop` left its thread behind for the tests after it. Real Windows was not run.
- **Class (A2, C)**: a test that assumes an event it only requested has happened (a worker that
  was told to start has started), and a test that assumes an OS or library call returns what it
  was given (an environment variable, a file name). Sweep: other tests that kill a real worker
  (`test_bitmappy_ai_manager.py`: the others wait for the worker's own signals; covered); every
  user of SDL's disk driver: `run_probe`, `test_live.py` (2), the channel-fade tests (covered, one
  helper); `scripts/audio_glitch_probe.py` dsp mode sets only `SDL_DISKAUDIOFILE` in a temporary
  folder, so it is not hit (uncovered: it still reads the file it asked for).
- **Class**: a test that assumes POSIX semantics of an OS object (a pipe is a descriptor, a path
  prints with `/`). Sweep: `os.write`/`os.read` on a connection's `fileno()` (only the two fixed;
  the other `os.write`/`os.read` uses are on real descriptors from `os.open`/`os.pipe`) and
  `str(<Path>.relative_to(...))` compared with `/` literals (only `left_in`; the others are test ids,
  messages or dictionary labels never compared with a literal). No guard added: no sibling is left
  to guard.

## Round 4: a killed writer makes CPython's Windows read raise a bare AssertionError

- **Evidence**: CircleCI job 9200 (Windows machine 2, 2026-12-28; `.ledger/triage/436-windows-4/`):
  `test_a_thread_stuck_in_a_cut_short_record_is_reported_not_hidden` failed with
  `PytestUnhandledThreadExceptionWarning`: the relay thread died in `_deliver_until_stopped` at
  `self._reader.recv()`, in `multiprocessing/connection.py` `_get_more_data`, `assert left > 0`.
  Intermittent (passed on runs 9180 and 9191): it depends on where the kill lands in a
  ~200,000-character record.
- **Root cause**: after ERROR_MORE_DATA, CPython's `PipeConnection` asks `PeekNamedPipe` how much is
  left; a writer killed mid-record leaves 0, and the library asserts instead of raising `EOFError`.
  The relay caught only `EOFError`, `OSError` and `ValueError`, so the thread died. Real impact: in
  the real editor the relay stopped forwarding logs and a traceback went to stderr.
- **Test gap**: the test's docstring and the relay's reasoning said "a message pipe cannot be read
  half way, so nothing can hang", trusted from the platform's semantics and never checked against
  what the library does on a killed writer; the real-kill tests only reach this when the kill lands
  there, so no test forced it.
- **Fix** (owner, 2026-12-28: "Relay survives it"): `_deliver_until_stopped` treats an
  `AssertionError` from the read as end of pipe (caught around the read only; silent, like EOF and
  OSError). Forcing test on every platform:
  `test_a_read_that_trips_cpythons_windows_assert_ends_the_thread_quietly` (a `StubReader` whose
  `recv` raises `AssertionError`; it failed first with the thread exception reaching
  `threading.excepthook`). The real-kill tests are kept. The false claim is corrected in the relay's
  docstring and the test's docstring.
- **Class**: a "can't happen" trusted from a platform's documented model instead of reading what the
  library does when the peer dies mid-operation. Sweep: `Connection.recv`/`recv_bytes` reads in
  `src/` (non-test): only `worker_log_relay.py` (covered). Uncovered: `multiprocessing.Queue.get`
  in `bitmappy/ai_manager.py` and `ai_worker.py` reads through the same CPython connection code, but
  a Queue read is guarded by its own lock and the parent holds the write end, so a killed worker
  hangs it (a separate, known Queue weakness, not this assert); not changed here.
