# The Browser Measurement's DevTools Target Lookup Could Hold Up Stopping Chrome

- **Description**: `scripts/measure_browser_frames.py` asked Chrome for its DevTools targets with
  `asyncio.to_thread(devtools_targets, ...)`, and `devtools_targets` called `urlopen` with no
  timeout. A Chrome that announced its DevTools port but never answered `/json/list` left that
  thread blocked in asyncio's default executor, so at Ctrl-C or `--timeout` `asyncio.run` waited up
  to `THREAD_JOIN_TIMEOUT` (300 s) before the `finally` that stops Chrome could run.
- **Status**: Fixed (2026-12-29, `fix/browser-measurement-stops-chrome-first`).
- **Priority**: Low. A hung Chrome after it printed its address is rare; found while confirming
  that the earlier to-do (Ctrl-C slow when Chrome never listens) was already fixed for the
  standard-error read.
- **Reproduction**: `tests/test_measure_browser_frames.py`
  `test_a_chrome_that_never_answers_its_target_list_ends_at_the_bound`: a localhost listener that
  accepts and never answers, `measure_page` bounded at once; on the old code it fails with
  `RuntimeWarning: The executor did not finishing joining its threads` (`THREAD_JOIN_TIMEOUT`
  patched to 0.01 s, so it is bounded by events, not the wall clock).
- **Root Cause**: the same shape as the standard-error read fixed in #428, left in one place: a
  blocking call run in the default executor, which `asyncio.run` joins before the caller's
  `finally` stops the child.
- **Fix**: `in_daemon_thread` (one shared helper, extracted from `devtools_port_when_listening`)
  runs a blocking call in a daemon thread and waits cancellably; both the port read and the target
  lookup use it. `devtools_targets` also has a socket timeout (`DEVTOOLS_REQUEST_SECONDS`), so the
  thread ends on its own (`test_devtools_targets_gives_up_on_a_chrome_that_never_answers`).
- **Test gap**: the #428 test covered only the standard-error read; nothing modeled a DevTools
  endpoint that accepts and never answers.
- **Defect class**: a blocking call in asyncio's default executor (`to_thread`, `run_in_executor`)
  inside a run whose child is stopped in a `finally` outside `asyncio.run`.
- **Sibling sweep** (`git grep -n "to_thread\|run_in_executor" -- scripts src`): covered: no other `to_thread` or `run_in_executor` in `scripts/` or `src/` (git grep, 2026-12-29); the other threads in `scripts/measure_browser_frames.py` are daemon threads. Uncovered: none.
