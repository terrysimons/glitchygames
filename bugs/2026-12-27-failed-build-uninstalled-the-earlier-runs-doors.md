# A Failed Engine Build Told the Earlier Run's Doors They Were Uninstalled

- **Description**: `GameEngine.__init__` calls `reset_sources()`, which called `on_uninstalled` (now `lifecycle.uninstalled`) on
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
- **Fix** (owner's decision, 2026-12-27: fix the root): the build never calls the earlier doors'
  `on_uninstalled`. `reset_sources(leave_uninstalling_to=...)` hands each door to the engine,
  which retires it once the outermost build has succeeded (`lifecycle.retired_after_a_build`: only the
  door's own state; nothing of SDL or the mixer, which the new run's build set) and, after a
  failed build and its restore, tells it it is back (`lifecycle.returned_after_a_failed_build`: a replay
  blocks real input at SDL again, which the build's pygame start had reset: `pygame.init()` or the display start, not isolated). A first version
  held the plain `on_uninstalled` back and wrapped it in `keeping_the_post_tracking_as_it_is`;
  review found it fragile (it papered over an unbalanced release) and wrong for SDL (the late
  restore re-allowed SYSWMEVENT the new run blocks: measured, failing on that branch, passing on
  main). Both are gone: the internal-post tracker is keyed by owner (a release is the owner's
  own, a non-owner's is a no-op), and a block retired late calls no SDL.
- **Tests** (`tests/engine/test_failed_engine_build.py` unless named): the invariant also watches
  every earlier door (`lifecycle.uninstalled` and `lifecycle.retired_after_a_build`) at every failure point; a
  failed build calls neither; a successful one retires each once and never uninstalls; nested
  builds retire only when the outermost succeeds; a real earlier replay's real-input block is
  active and blocked at SDL after a failed build, and retired without a call to SDL after a
  successful one; E1 (an earlier game asked for SYSWMEVENT, the new run blocks it) keeps it
  blocked; the new run's post-tracking claim survives the earlier replay's late release; a door
  whose retire raises is logged at ERROR and the rest still run. Unit tests: owner-keyed claims
  (`tests/test_recording.py`), `reset_sources` callback and order (`tests/engine/
  test_engine_sources.py`), silencer retire (`tests/replay/test_rebuild.py`), scope retire and
  return (`tests/replay/test_playback_scope.py`).
- **Lifecycle object** (owner's decision, 2026-12-27): the four hooks were first four methods on
  every door, which put six classes over ruff's 20-public-method limit. They are now one
  `SourcesLifecycle` per door (`EngineSources.lifecycle`), so no new suppression is needed;
  `HostSources` keeps its older one (21 public members counting `lifecycle`).
- **Sibling sweep** of the doors' teardown for process-wide effects: the replay's post claim
  (keyed), its real-input block (SDL; retired without a call, re-applied after a failure), its
  rebuild's music following (own registry entry), the playback silencer's music unpause (mixer;
  retired without it); live, recording and host doors have none and forward.
- **Not covered**: the custom events `discard_custom_events_queued_before_the_run` drops from
  SDL's queue during a build stay dropped after a failed one (process state outside the
  context; `plans/future-work.md`, "Engine context"). A playback scope's silence after a failed
  build is left as it was; the build's mixer start was not probed against it. The re-apply
  (`EventTypeBlock.reassert`) blocks only the block's own event types: types game code blocked
  or allowed outside that set are not restored if a failed build reset SDL's flags (only
  `pygame.quit()` followed by `init()` resets them, which was not isolated here). No workspace
  member (`src/games`, `src/demos`, `src/apps`) implements `EngineSources`, so none lacks the
  two hooks.
