# A Failed Engine Build Left the Earlier Run's Queue and Display Changed, and Its Own Doors Open

- **Description**: Three things a failed `GameEngine.__init__` did that the slot restore of
  `_clear_a_half_made_engine` cannot undo, found in the failed-build sweeps of 2026-12-19, -21
  and -27 (rows in `plans/future-work.md`, "Engine context"):
  1. The build drops the custom events an earlier run left queued in SDL's queue
     (`discard_custom_events_queued_before_the_run`, BUGS.md #276). When the build then failed,
     the earlier run, which goes on, had lost its queued posts.
  2. A live build makes its own doors (`LiveSources` with its device registry and MIDI ports, an
     AI link). When the build failed after them, nothing closed them: the restore put the earlier
     doors back and the failed engine's were never reached.
  3. The display surface is the process's, one object. An engine built inside a build that
     failed (a game-flag tool's own engine, or the failing engine itself, past
     `initialize_display`) reopened the window at its own size, so the earlier run's screen and
     scene images changed size with it (measured: a 320x240 window came back 400x300; the
     reviewer's earlier probe saw 800x480).
- **Test gap**: the failed-build invariant fingerprinted the context's slots only. State the
  build changes outside any slot (SDL's queue, the display's size) and objects the failed engine
  made and nobody holds (its doors) left no difference to read. The display surface was
  compared by identity only, which a resize does not change.
- **Defect class**: a side effect of the build on the process (or a resource the build made)
  that is neither slot state nor a call on a borrowed door, so neither the restore nor the
  doors' lifecycle covers it.
- **Status**: Fixed.
- **Fix**: one shared path in the failed-build wrapper. `GameEngine.undo_if_the_build_fails`
  (set by `_clear_a_half_made_engine` before the build) lists what the build registers as it
  does each such thing; the wrapper runs `_undo_a_failed_build` after the slots' restore and the
  doors' `returned_after_a_failed_build`: the display's mode (read before the build) is opened
  again if its size changed and painted with the default background (the pixels are gone, a new
  display is black, and the engine never shows black); the discarded events are queued again
  (`recording.put_back_custom_events`, which tracks nothing: the earlier run's tracker is back
  as it was); the engine's live doors are closed (its AI link stopped, its device registry's MIDI
  ports closed: `_close_the_midi_ports_of`, shared with the teardown). Each runs whatever the
  one before raised (an `Exception` is logged, the build's own failure goes on).
- **Tests** (`tests/engine/test_failed_engine_build.py` unless named): the invariant also
  compares the queued custom events, the display's size and that every link and registry a
  failed build made is closed, at every failure point, live and replaying, with and without an
  earlier engine (the failing build asks for another window size); the real game-flag tools
  inside a failed build compare the display's size too; separate tests: the earlier size
  and the scene manager's screen are back, the events come back (in order), a failed live build
  stops its link and closes its ports, a build that succeeds changes none of these (its doors
  stay for its run, the events stay dropped, its window keeps its size); `tests/test_recording.py`:
  the discard returns what it dropped and `put_back_custom_events` queues it, nothing in an inner
  context or without a display. Each of these failed before the fix (the display, queue and doors
  tests, and the invariant's live cases).
- **Review follow-ups** (2026-12-28): a build that stands clears the engine's undo steps (they
  held the dropped events and the doors for the engine's life); the live doors' MIDI close is
  registered right after `build_live_sources` (a `create_link` that raises left the ports open),
  the AI link's stop right after `create_link`; the display is put back when its size *or mode
  flags* differ (the dummy driver reports no flags, so that test stands in the reading); a failed
  build that left the display as it was never reopens it. Each test failed with its fix planted
  out.
- **Sibling sweep** of side effects a build has on the process or on something it made: the
  rest stay listed in `plans/future-work.md` ("A failed engine build still changes the
  process"): SDL's driver variables, `pygame.register_quit`, `USE_FASTEVENTS`, the environment
  hints, the GIL switch interval, faulthandler and `pygame.init()`. Covered by the fix: queue,
  display size, the failed engine's live doors (its link is created, not started, before the
  build ends).
- **Not covered**: custom events of different types come back type by type (SDL hands them
  over so, discard included), so their order among different types, and against input events,
  is not exactly the earlier queue's. The reopened display's pixels are the default
  background's, not the earlier frame's (the earlier run draws its next frame). A subclass
  `__init__` that fails after `GameEngine.__init__` returned, and the `MixerBusyError` row (it
  cuts a sound short: the owner's call), are as before.
