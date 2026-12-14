# A Stick or Hat Let Go During a Demo or Instant Replay Stays Held in the Live Game

- **Description**: A player pushes a stick (or hat) in the live game, a demo or instant replay
  starts (a playback scope), and the player lets the stick go while it plays. After the scope
  the live game still holds the stick's action: an `ActionMap` axis action stays `is_held`, and
  a game that keeps the hat's position from its events still has it pushed. The stick has to be
  pushed and let go again to clear it.
- **Status**: Open (triaged 2026-12-13 on `feature/route-display-clipboard-keymap-events`; not
  fixed: the fix waits for the owner's choice). Pinned by strict xfails.
- **Priority**: Medium. A character keeps walking after a demo until the player touches the
  stick again; nothing is lost, and only games that read sticks from events (ActionMap does)
  are affected.
- **Reproduction**: `tests/replay/test_playback_scope.py`, `TestHeldInputLetGoDuringAScope`. It
  runs a real scope (`start_playback_from_recording`, as a demo or instant replay does), with
  stand-in devices (`tests/input/stand_in_devices.py`, hot-plugged). Each case pushes before the
  scope, lets go during it, and checks the live scene after it:
  - `joystick-stick` (JOYAXISMOTION to 0.05, inside the deadzone): `move_right` still held.
    Strict xfail.
  - `controller-stick` (CONTROLLERAXISMOTION to 0): `move_right` still held. Strict xfail.
  - The hat (JOYHATMOTION to (0, 0)): the scene's hat is still `(1, 0)`. Strict xfail.
  - `key` (KEYUP), `joystick-button` (JOYBUTTONUP) and `controller-button` (CONTROLLERBUTTONUP)
    pass: releases are held through the scope and delivered after it.

  The same tests against origin/main's engine (d05185d0a, a `git archive` copy) give the same
  result: 3 passed and 3 xfailed, failing at the final assertion. The bug predates the branch.
- **Root Cause**: during a scope, `PlaybackSources._sort_player_event`
  (`src/glitchygames/replay/playback.py`) holds `PLAYBACK_HELD_EVENT_TYPES` for the live game and
  drops everything else. JOYAXISMOTION, CONTROLLERAXISMOTION and JOYHATMOTION are not held, so a
  return to rest is dropped along with real motion.
  - `ActionMap` keeps axis held state from events alone (`input/action_map.py`, `handle_event`
    and `_handle_axis_event`) and never re-reads polled input, so it never learns that the stick
    came back.
  - Polled input (`InputSnapshot.device_axes` and `device_hats`) is read again after the scope,
    so polled readers are not affected.
  - Transitions solved the same problem already: `is_discarded_during_transition`
    (`scenes/scene.py`) delivers motion back to neutral as a release (an axis inside
    `DEFAULT_DEADZONE`, a hat at (0, 0)). The scope rule is the sibling that lacks it.
- **Test gap**: the scope tests held only KEYUP and the other release types
  (`TestLiveEventsKeptThroughAPlayback`). No scope test fed an event-driven held state
  (ActionMap) across a scope, and the transition tests that do were not mirrored for scopes.
  Round 1's per-type rule table wrote the drop down with a wrong reason ("polled again after the
  scope"), which is true only for polled readers.
- **Defect class**: an event filter that drops motion also drops motion back to neutral, which
  is a release. Held state kept from events then sticks.
- **Sibling sweep** (event filters in src/glitchygames):
  - Transitions (`is_discarded_during_transition`): covered. Neutral motion is delivered, tested
    in `tests/world/test_transition_input.py`.
  - Playback scope (`_sort_player_event`): this bug.
  - A `--replay-trace` run (`REAL_INPUT_EVENT_TYPES` blocked at SDL): not affected. Live input
    never drives that run, so no live state is kept.
  - A scene's own blocked types (`events/base.py`, `set_blocked`): the scene's choice.
  - MIDI controls during a scope are held as their latest message (rule 5), so they are covered.
  - Suspected, read only and not run: a scene switch away and back (the pause scene) stops
    feeding the paused scene's own ActionMap. A key or stick let go during the pause may then
    stay held, and that would cover releases too, not only motion.
- **Fix options** (none chosen; the owner's call):
  1. Hold neutral motion as a release during a scope: in `_sort_player_event`, hold an axis
     motion inside the deadzone and a hat at (0, 0), using the transition's neutral test (one
     shared helper for both filters). This is the recommended fix. Recordings are not affected:
     held events are written to `redelivered_events` and a replay runs the scope under the same
     rule.
  2. Re-sync `ActionMap` from the polled snapshot after a scope. This needs a new hook and a
     reader of `device_axes`, and helps only ActionMap: a game's own hat or stick state would
     still be stuck.
  3. Both: option 1 as the fix, plus a polled re-sync as a safety net for any filter that drops
     a release.
- **Reporter**: the round-1 re-review of the route-events branch (found by reading); reproduced
  by Claude
- **Date Reported**: 2026-12-13
- **Files**: `src/glitchygames/replay/playback.py`, `src/glitchygames/scenes/scene.py`
  (`is_discarded_during_transition`), `src/glitchygames/input/action_map.py`,
  `tests/replay/test_playback_scope.py`
