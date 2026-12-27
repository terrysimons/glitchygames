# A Failed Engine Build Told the Earlier Run's Doors They Were Uninstalled

- **Description**: `GameEngine.__init__` calls `reset_sources()`, which called `on_uninstalled` on
  the earlier run's installed and scoped doors during the build. When the build then failed, the
  restore of #429 put the same door objects back, but their `on_uninstalled` had already run: a
  replay's block of real input was lifted (`ReplaySources.on_uninstalled` restores it), its
  rebuild no longer followed the game's music, and a playback scope's fast-forward silence ended,
  while the earlier run went on. `on_installed` is not the inverse (a playback scope's restarts
  its pump state and notes the live posts anew; a replay's takes another internal-post owner), so
  it could not be called to undo it. Recorded as M4 of the 2026-12-21 review in
  `plans/future-work.md`.
- **Test gap**: the failed-build invariant fingerprinted every slot's state, but a call made on an
  object the slots hold, whose effect lives outside the fingerprinted attributes (a pygame event
  block, a music follower), left no difference to read. The invariant compared state, never the
  calls the build made.
- **Defect class**: a side effect the build runs on something it only borrowed from the earlier
  run, which the slot restore cannot undo because the effect is not state the slot holds.
- **Status**: Fixed.
- **Fix**: `reset_sources(leave_uninstalling_to=...)` hands each door to the caller instead of
  uninstalling it; the engine leaves the call on the same pending list as the instant-replay
  journal and the audio engine (`_close_after_the_build`), run once the outermost build has
  succeeded and dropped by a failed one. Told late, a replay's `on_uninstalled` gives up an
  internal-post owner the build's reset had already forgotten, which switched the new run's
  tracking off (planted and seen: owner count 0, not 1), so each call runs inside
  `recording.keeping_the_post_tracking_as_it_is`.
- **Tests** (`tests/engine/test_failed_engine_build.py`): the invariant also watches every earlier
  door's `on_uninstalled` (all failure points, live and replaying, with and without an earlier
  engine); a failed build tells no door; a successful one tells each once; nested builds tell them
  only when the outermost succeeds, and not at all when it fails; a real earlier replay's real-input
  block stays active after a failed build and is lifted after a successful one; the new run's
  tracking owner survives telling an earlier replay.
- **Not covered**: the custom events `discard_custom_events_queued_before_the_run` drops from
  SDL's queue during a build stay dropped after a failed one, and SDL's blocked-event flags are
  reset by the build's `pygame.init()`; both are process state outside the context, with the
  items already in `plans/future-work.md`, "Engine context".
