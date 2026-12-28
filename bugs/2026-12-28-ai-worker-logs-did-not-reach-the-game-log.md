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
- **Fix**: `src/glitchygames/worker_log_relay.py`. The worker puts every record on a multiprocessing
  queue (`send_logs_to_parent`: one `QueueHandler` on the root logger, which also replaces handlers
  a `fork` child would inherit, so no line is written twice); `AIManager` starts a `WorkerLogRelay`
  before the worker and stops it after the worker has ended (also when the worker was killed). The
  relay's thread hands each record to the logger of the same name in the editor, if that logger
  would emit it, so the editor's handlers and levels decide. The relay's thread polls the queue
  and stops without sending a sentinel: `QueueListener.stop` writes one, which blocks for good
  when a killed worker died holding the queue's write lock, so the standard `QueueListener` is
  deliberately not used (accepted by the owner's coordinator, 2026-12-28). Records a killed worker
  never wrote to the queue are lost with it; what was already queued is delivered first.
  The worker is told the lowest level any logger has in the editor when the relay is made
  (`lowest_level_in_use`) and sends nothing below it, so no DEBUG record is pickled to be dropped;
  the editor's own logger levels then filter again as the second check.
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
