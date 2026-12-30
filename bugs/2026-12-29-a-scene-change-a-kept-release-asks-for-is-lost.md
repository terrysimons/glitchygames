# A Scene Change a Kept Release Asks For Is Lost, and a Kept Mouse Release Raises

- **Description**: Two faces of how a release kept for a scene during a takeover is delivered at the
  hand-back. (1) A game's release handler that calls `switch_to_scene(other)` (or `(None)`) was
  overwritten by the hand-back's own switch: with the pause screen resumed in an event the other scene
  was never set up; outside an event, and for the delete and input dialogs, the dialog was cleaned up
  twice and `other` was set up and never cleaned up while the game stayed active. (2) A mouse release
  kept for a plain scene (a widget opened a dialog, or the pause screen was up) fell to the base
  handler's stub and raised under `--no-unhandled-events`.
- **Status**: Fixed (2026-12-29, `fix/kept-release-scene-change-is-made`). Both were found in the
  2026-12-15 to 2026-12-17 reviews and listed in plans/future-work.md.
- **Priority**: Low: no workspace game switches from a release, and the second is off for players.
- **Reproduction**: `tests/scenes/test_one_event_one_scene.py`: `TestUnpausingInAnEvent` (the pause
  screen, in an event, outside one, `None`, the later-switch order, a fade back),
  `TestASwitchAKeptReleaseAsksForAtADialogsHandBack` (both dialogs: `(2, 1, 2) != (1, 1, 1)` set-ups,
  game cleanups, dialog cleanups before the fix), `TestAMouseReleaseKeptForAPlainSceneIsConsumed`;
  `tests/engine/test_engine_lifecycle.py` (the `switch to None` and `kept release` pair, which was
  excluded as a known gap, now runs: the run went on for 30 ticks before); and
  `test_the_generic_handler_does_not_hit_test_a_kept_release_either` lost its
  `unhandled_events_allowed` marker.
- **Root Cause**: (1) `receive_input_kept_while_away` ran inside the hand-back, so a nested
  `switch_to_scene` either was dropped (`_deliver_input_kept_for_unpausing_scene` restored the earlier
  ask over it) or ran in the middle of the scene manager's own switch. (2)
  `Scene.on_mouse_button_up_event` called the stub for any release not lone and handed to no sprite; a
  kept release is handed to no sprite by ruling.
- **Test gap**: the 2026-12-15 test pinned the lost switch as the behavior; no test ran a dialog
  hand-back with a release that switches; the mouse case was covered only by a test that opted out of
  the flag.
- **Defect class**: a handler run *inside* a hand-back (or any engine operation) that asks the engine
  for a change which the operation then overwrites. Sweep: `switch_to_scene` and `stop()` during
  `receive_input_kept_while_away` (now covered, all three takeover kinds and the fade); `next_scene`
  set by a kept release (always worked: applied at the frame's end; covered by the existing next_scene
  tests, not changed); a kept release's `unpause()`/`pause()` (not covered: a game never calls them
  from a release in the workspace); a device added or removed handler delivered at the hand-back
  switching scenes (same path, so the same fix, not separately tested). Invariant now held by the
  parametrized tests: every scene set up is cleaned up once and the one asked for is active.
- **Fix**: `SceneManager._receive_kept_input_for` hands a scene its kept input with
  `_is_handing_back_kept_input` set, so a `switch_to_scene` inside it is noted instead of made, and
  returned. The switch is made after the hand-back: from `unpause_scene` (outside an event), by
  `_deliver_input_kept_for_unpausing_scene` as the event's switch (it is delivered last, so it wins over
  one asked earlier: the owner-standing "last wins" rule), at the end of `switch_to_scene` (dialogs'
  hand-back), and in `_finalize_transition` (a fade back). Escape's withholding does not interact: it
  applies to the active scene, and the scene being handed back is not active yet. The mouse release:
  `Scene.on_mouse_button_up_event` skips the stub for the kept release being delivered.
