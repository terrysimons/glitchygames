# Windows CI: Relay Tests Wrote to a Pipe Handle as a File Descriptor, and a Helper Compared Back-Slash Paths

- **Description**: Bundle 9 (#436) failed on Windows CI only (CircleCI job 9157, 2026-12-28; logs in
  `.ledger/triage/436-windows/`). Three causes; A1 and B are fixed here, A2 and C are unknown and
  instrumented.
- **Status**: A1 and B fixed (tests only; product unchanged). A2 and C open: the tests now print
  the evidence on the next Windows failure.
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
  The second's Windows branch cannot run on POSIX: with the editor's end open, a POSIX reader does
  hang in the half record (the 5 s stop limit is reported), which is exactly what that test's POSIX
  branch asserts. The type check compares with the type `multiprocessing.Pipe()` gives; an autouse
  fixture stops every relay a test made even when the test fails mid-way (proven by a planted
  `RuntimeError`: only that test failed, no thread left). B: `.as_posix()`.
- **Instrumentation (unknown causes, no speculative fix)**:
  - A2: `test_a_killed_real_worker_ends_the_relay_thread` (TestRealWorker) now polls the thread every
    50 ms for up to 30 s and, on failure, prints the wait, the thread's state changes, the reader's
    poll result or exception, the worker's exit code, the write end's state and the live child
    processes.
  - C: `run_probe` (`tests/audio/channel_fade_analysis.py`) keeps the child's exit status, output and
    SDL_* environment on success too; the slow-disk-driver test prints them and the folder listing when
    the recording is missing.
- **Test gap**: nothing ran the relay tests with a Windows pipe, and a test that failed before its
  own `stop` left its thread behind for the tests after it. Real Windows was not run.
- **Class**: a test that assumes POSIX semantics of an OS object (a pipe is a descriptor, a path
  prints with `/`). Sweep: `os.write`/`os.read` on a connection's `fileno()` (only the two fixed;
  the other `os.write`/`os.read` uses are on real descriptors from `os.open`/`os.pipe`) and
  `str(<Path>.relative_to(...))` compared with `/` literals (only `left_in`; the others are test ids,
  messages or dictionary labels never compared with a literal). No guard added: no sibling is left
  to guard.
