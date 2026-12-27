# The Stranded-Chunk Staging Raced pygame's End Callback

- **Description**: `TestPendingEndCallback._strand` (tests/audio/test_live.py) stages a chunk in a
  real channel's queue slot behind an ended chunk, assuming pygame's end callback had already
  decided "nothing queued". It waits until `get_busy()` is False with a playing slot still named,
  queues, then unpauses.
- **What was seen**: CI macOS job 9004 failed `assert channel.get_sound() is None` in `_strand`
  (two tests use it: `test_a_stopped_voice_leaves_no_stranded_chunk_in_the_table` and
  `test_a_chunk_queued_after_the_callback_looked_is_played_not_skipped`). Never reproduced
  naturally on a Mac (0/40 idle, 0/150 under load).
- **Status**: Fixed (the test helper). The product behavior is unchanged and intended: a chunk
  queued in the window is promoted, which is gapless play.
- **Root Cause**: pygame-ce 2.5.8's `endsound_callback` reads `channeldata.queue` before it takes
  the GIL, and `get_busy()` (`Mix_Playing`) goes False before the callback runs at all. A mixer
  thread preempted between the two lets the test's `queue()` land first; the callback then
  promotes the test's chunk, so the playing slot names it and the test's assertion fails.
  Proven by forcing the window: a shim (`window_shim.c`) parks the callback before its queue read
  until `queue()` has run: 20/20 failures; with the shim installed but never parking, 0/20.
- **Fix**: `_strand` observes which side it landed on (`landed_on_the_nothing_queued_side`: the
  table names only the chunk, in the queue slot). If the callback promoted it, the attempt is
  undone (channel stopped, chunk released) and staged again, at most `MAXIMUM_STAGING_ATTEMPTS`
  (5, with its reason) times, then `StagingError` names the attempts. Counted, never slept.
  After the fix, with the window forced on the first attempt only: 0/20 failures (it retried and
  landed); forced on every attempt: 5/5 raise `StagingError` naming the 5 attempts.
- **Test gap**: the model of the table (`TableChannel`) decided the callback at the chunk's end,
  so no test had the callback read the queue slot after the test filled it, and the real-mixer
  helper reported a staged state it had not observed. Tests: `TestStagingBehindTheEndCallback`
  covers the helper (retry, the bound and its message, what counts as landed, and that the undo
  stops the channel and releases the chunk before the next attempt; each planted defect turns one
  red). `test_a_chunk_queued_in_the_window_the_callback_promotes_is_removed_by_a_stop`
  (`TableChannel.end_chunk(reads_queue_late=True)`) is a product-behavior test of `stop_now`, not
  a regression test of `_strand`. The real-mixer retry itself is exercised only by the
  forced-window shim run above, never by the suite. If a miss were instead the callback not
  having run yet (not a promote), `Channel.stop` starts the queued chunk and the next attempt
  waits for it to end: self-healing, not exercised.
- **Class**: a test helper that stages a real-mixer state after a *read* of a flag that the
  asynchronous actor sets before it has finished deciding, and then asserts the staged state
  without observing it. Swept: `until_idle_with_a_chunk_queued` users
  (tests/audio/test_live.py x3, live_restart_probe.py, tests/replay/test_rebuild.py) are safe by
  construction: they require *both* slots named while idle, so the callback's decision, whichever
  side it falls, is a promote of a chunk the test did not race; they assert nothing about a
  decided-"nothing queued" state. `_strand` was the only helper staging into that window.
- **Evidence**: `.ledger/triage-tools/stranded-chunk/` in the primary checkout (job-9004.json,
  tests-step.log, window_shim.c/.dylib, window_probe.py, strand_loop.py). The shim hard-codes
  pygame-ce 2.5.8 macOS symbol offsets, so it is not part of the source tree.
