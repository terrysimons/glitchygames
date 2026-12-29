# The AI Worker's Log Lines Never Reached the Game's Log

- **Description**: Bitmappy's AI worker is a `spawn` child, so it inherits none of the game's
  logging handlers. `_setup_ai_worker_logging` gave logger `game.ai` a `StreamHandler` of its own,
  so the worker's lines (INFO progress, ERROR failures with tracebacks) went only to the worker's
  standard error, never to the game's log file or handlers (`game_engine.py`'s
  `logging.basicConfig`).
- **Status**: Fixed (the owner's decision of 2026-12-17: route them into the game's log).
- **Root Cause**: a spawned process starts a fresh interpreter whose root logger has no handlers;
  the worker's own handler was the only one it had, and it wrote to the worker's stderr.
- **Reproduced on the base**: `test_the_workers_lines_reach_the_games_log_file[INFO]` (a real run
  with the game's logging in a file, a real spawned worker started and shut down by
  `AIManager`) failed with the file holding no `game.ai` line at all.
- **Fix**: `src/glitchygames/worker_log_relay.py`. The worker sends every record (at or above the
  level it is told) through a one-way pipe: one `PipeHandler` on its root logger, which also
  replaces handlers a `fork` child would inherit, so no line is written twice. `AIManager` starts a
  `WorkerLogRelay` before the worker, closes its own copy of the pipe's write end once the worker
  has started (`worker_started`), and stops the relay after the worker has ended. The relay's
  thread hands each record to the logger of the same name in the editor, if that logger would emit
  it, so the editor's handlers and levels decide.
  The worker is told the lowest level any logger has in the editor when the relay is made
  (`lowest_level_in_use`) and sends nothing below it, so no DEBUG record is pickled to be dropped;
  the editor's own logger levels filter again as the second check. The cap is fixed at that
  moment: a logger lowered later gets no worker records below the start level.
- **Why a pipe, not the standard `QueueHandler`/`QueueListener`** (the first version used a
  `multiprocessing.Queue`; an independent review found the first problem, the measurements are
  mine): (1) `QueueListener.stop` writes a sentinel through the queue, which blocks for good when a
  killed worker died holding the queue's write lock. (2) A `Queue` read blocks for good in the
  middle of a record a killed worker had half written, because the editor still holds the write
  end: killing a worker that logs 1 MB records in a loop left the relay thread blocked and made
  `stop` take its whole 5 s limit in 6 of 8 runs (macOS). With the pipe, the editor's copy of the
  write end is closed after the worker starts, so the worker's death, whole or mid-record, is an
  end of file and the thread ends by itself (3 kills in `tests/test_worker_log_relay.py` and a
  planted regression: not closing the editor's copy fails them). Records a killed worker had not
  fully written are lost with it. (3) A `Queue` is bounded by a semaphore: a worker logging
  faster than the editor read got `queue.Full` as a "Logging error" after 32767 records; a pipe
  waits instead. (4) Each `Queue` holds three semaphores, and the relay's queue added three to the
  `resource_tracker` "leaked semaphore objects" warning at shutdown (9 with it, 6 without: the
  other six are the request and response queues of the tests that end an editor without cleanup,
  not from this change;
  `bugs/2026-12-28-ai-manager-tests-leave-no-semaphores.md`).
- **A record the worker cannot pickle** (an `extra` that is a lock, a lambda): nothing is written,
  the worker logs an ERROR of its own (logger `game.worker_log_relay`, with the traceback) naming
  the lost record's logger and message, which reaches the game's log, and goes on; the relay is
  not affected. `PipeHandler` catches every `Exception` there, as logging's own handlers do,
  because pickling fails as a `TypeError` (a lock), a `PicklingError` (a lambda, a local function),
  an `AttributeError`, or whatever an object's own `__reduce__` raises (measured: `RuntimeError`),
  so no short list of exceptions covers it. A closed pipe (`OSError`, `ValueError`) is separate:
  nothing can be sent, nor reported through the same pipe, so logging's `handleError` reports it.
- **Manager lifecycle**: `AIManager.setup()` refuses a second call while a worker runs (it would
  overwrite the first worker's queues and relay), and any failure of the setup, not only
  `OSError`/`RuntimeError`, stops the relay and closes the queues before it goes on.
- **Test gap**: nothing started a real spawned worker with the parent's logging configured and
  looked at where its lines went; the worker's tests ran `run_ai_worker` in the test's own
  process, where its handler was the test's.
- **Class**: a spawn child whose logging is set up in the child alone, so its records never reach
  the parent's handlers. Swept: the only `multiprocessing.Process` in `src/` is the AI worker
  (covered). The other children (`process.start_command` and `run_command`: replay tools, the
  watcher, the driver comparison) are `subprocess` programs with their own standard streams that
  their callers read or hand to a file (not a handler gap: they are separate programs, and
  `start_command` names where each stream goes). `ThreadPoolExecutor` in `src/glitchygames/fonts/session.py` is a
  thread, which shares the handlers. `scripts/` workers: not part of `src/`, not swept.
- **Invariant**: `tests/test_worker_log_relay.py` (the relay's contract with a real spawned
  process: order, levels, no second copy on stderr, the worker's level cap and the parent's level
  both decide, thread gone after a stop and after a kill; and with a forked worker, in a program
  of its own, no second copy through the handlers it inherited).
