# A Stick or Hat Let Go During a Demo or Instant Replay Stays Held in the Live Game

- **Description**: A player pushes a stick (or hat) in the live game, a demo or instant replay
  starts (a playback scope), and the player lets the stick go while it plays. After the scope
  the live game still holds the stick's action: an `ActionMap` axis action stays `is_held`, and
  a game that keeps the hat's position from its events still has it pushed. The stick has to be
  pushed and let go again to clear it.
- **Status**: Fixed (2026-12-13, `feature/route-display-clipboard-keymap-events`; triaged and
  pinned by strict xfails first, fixed by option 1 below, then reworked by the owner's decision
  under Solution). The pause scene sibling and the transition's trigger flaw stay open
  (plans/future-work.md, Input).
- **Priority**: Medium. A character keeps walking after a demo until the player touches the
  stick again; nothing is lost, and only games that read sticks from events (ActionMap does)
  are affected.
- **Reproduction**: `tests/replay/test_playback_scope.py`, `TestHeldInputLetGoDuringAScope`. It
  runs a real scope (`start_playback_from_recording`, as a demo or instant replay does), with
  stand-in devices (`tests/input/stand_in_devices.py`, hot-plugged). Each case pushes before the
  scope, lets go during it, and checks the live scene after it:
  - `joystick-stick` (JOYAXISMOTION to 0.05, inside the deadzone): `move_right` still held.
    Was a strict xfail; passes since the fix.
  - `controller-stick` (CONTROLLERAXISMOTION to 0): `move_right` still held. Same.
  - The hat (JOYHATMOTION to (0, 0)): the scene's hat is still `(1, 0)`. Same.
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
    in `tests/world/test_transition_input.py`. (Not so for a trigger or a partly released stick:
    fixed 2026-12-15, bugs/2026-12-15-a-trigger-let-go-during-a-transition-stays-held.md.)
  - Playback scope (`_sort_player_event`): this bug.
  - A `--replay-trace` run (`REAL_INPUT_EVENT_TYPES` blocked at SDL): not affected. Live input
    never drives that run, so no live state is kept.
  - A scene's own blocked types (`events/base.py`, `set_blocked`): the scene's choice.
  - MIDI controls during a scope are held as their latest message (rule 5), so they are covered.
  - A scene switch away and back (the pause scene) stops feeding the paused scene's own
    ActionMap: suspected here by reading, then reproduced for releases and motion alike
    (bugs/2026-12-13-input-changed-during-the-pause-screen-is-lost.md).
- **Solution**: the owner, 2026-12-13: the latest value per axis and hat replaces
  hold-at-rest. During a scope, `_hold_latest_control` (`replay/playback.py`) holds only the
  latest motion of each device's stick axis and hat (`PLAYBACK_LATEST_HELD_EVENT_TYPES`: keyed by
  type, instance id and axis or hat), at rest or not. A newer motion replaces the held one and
  goes last, so each is delivered once after the scope, in order with the other held events.
  This is the same mechanism that holds a MIDI control's latest message (`_continuous_control`
  names either kind of control); there is no second copy. The live game ends in the device's
  real state, and the game's own ActionMap judges it (deadzone, threshold, trigger stretch), as
  in live play. Presses stay dropped, and releases stay held.
  - The first fix (option 1, c597ac095) held only motion back to rest, through a check shared
    with transitions. Its review found three problems:
    - On the joystick layer a trigger rests at -1.0, so its half-way 0.0 passed for rest: a
      trigger pressed during a scope fired after it, and one let go could stay held.
    - Every rest sample was held: 500 jitter samples became 500 delivered events.
    - A stick let go then pushed again, or settling short of the binding's threshold, ended in
      a state other than the device's.
  - Scopes no longer use the rest check, so it is back in `is_discarded_during_transition`'s
    own code. Transitions kept it, trigger flaw included, until 2026-12-15, when they took this
    rule too (bugs/2026-12-15-a-trigger-let-go-during-a-transition-stays-held.md).
  - Recordings: no committed recording changes; the golden and demo replays pass. Of the 26
    committed recordings, one (`scripts/ai_behaviour/recordings/paddleslap-no-input.jsonl.gz`)
    holds a demo scope, but it has no stick or hat motion. A session recorded before this fix
    that crossed a scope while a stick or hat moved may now diverge: a replay sorts the scope's
    recorded batches again under the current rule, so it delivers one held motion per axis that
    the recording does not hold. The earlier held-type additions on this branch (clipboard,
    locale, keymap, APP_*) behave the same way.
  - Rule table: `SCOPE_LATEST_HELD_EVENT_TYPES` in tests/replay/test_playback_scope.py gives the
    reasons. A test ties it to the engine's `PLAYBACK_LATEST_HELD_EVENT_TYPES`, and the
    one-rule-per-type invariant uses the engine's set.
- **Tests** (`tests/replay/test_playback_scope.py`, `TestHeldInputLetGoDuringAScope`). Each new
  test fails on c597ac095 and passes after the rework:
  - A joystick-layer trigger let go during a scope ends released (c597ac095 left it held at
    0.55).
  - A trigger pressed during a scope ends fully pressed, axis value 1.0 (c597ac095: 0.525, from
    a half-way sample taken for rest).
  - 500 jitter samples become one delivered event and one `redelivered_events` record, and the
    session's replay matches (c597ac095 delivered 500).
  - A stick let go and pushed again ends pushed.
  - A hat going (1, 0), (0, 0), (0, 1) ends at (0, 1).
  - A stick settling at 0.2 ends where the game's ActionMap threshold (0.3) puts it: released,
    axis value 0.2.
  - Two devices and two axes stay independent.
  - Each part of the held control's key is pinned (round 3). Two joysticks of one make moving the
    same axis each end at their own value (fails if the key drops the instance id). Axis 0 and
    hat 0 of one joystick each end at their own value (fails if the key drops the event type). A
    motion that names no device is held apart from instance id 0 (fails if a missing id is keyed
    as 0; it is now keyed as None).
  - A stick or hat pushed during a scope ends pushed (3 cases; this flips the first fix's
    "pushed during is dropped" test, which the new rule reverses).
  - Kept: the key-up, joystick-button-up and controller-button-up guards, and the stick and hat
    let-go cases (the former strict xfails).
- **Test gap (why the first fix missed these)**: its tests sent one release per case, so a
  sequence (re-push, jitter, settle), a joystick-layer trigger and several devices were never
  driven through a scope, and the rule table was a hand list not tied to the code.
- **Fix options considered**:
  1. Hold neutral motion as a release during a scope: in `_sort_player_event`, hold an axis
     motion inside the deadzone and a hat at (0, 0), using the transition's neutral test (one
     shared helper for both filters). Chosen first, then replaced (Solution).
  2. Re-sync `ActionMap` from the polled snapshot after a scope. This needs a new hook and a
     reader of `device_axes`, and helps only ActionMap: a game's own hat or stick state would
     still be stuck.
  3. Both: option 1 as the fix, plus a polled re-sync as a safety net for any filter that drops
     a release.
  4. Hold the latest value of each axis and hat, at rest or not (the review's recommendation):
     the owner's decision, 2026-12-13.
- **Reporter**: the round-1 re-review of the route-events branch (found by reading); reproduced
  by Claude
- **Date Reported**: 2026-12-13
- **Files**: `src/glitchygames/replay/playback.py` (`_hold_latest_control`,
  `PLAYBACK_LATEST_HELD_EVENT_TYPES`), `src/glitchygames/scenes/scene.py`
  (`is_discarded_during_transition`), `src/glitchygames/input/action_map.py`,
  `tests/replay/test_playback_scope.py`
