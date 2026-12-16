# A Trigger Let Go During a Transition Stays Held

- **Description**: A pad's trigger pulled and let go during a fade fired in the new scene on arrival,
  and went on firing with nobody touching the pad until the trigger moved again. A trigger held
  before the fade and let go during it stayed held the same way. Other cases of the same fault:
  - A trigger pulled during the fade and kept pulled arrived half pressed.
  - A stick let go to a point between the deadzone and the binding's threshold stayed held.
  - A stick or hat pushed during the fade and still pushed read as centered until it moved.
  - A fade into the pause screen lost the same motion for the game behind it.
- **Status**: Fixed (2026-12-15, `fix/half-pressed-triggers-after-transition`). The owner chose option
  A below. The triage report is in the Ledger
  (`.ledger/briefs/item-half-pressed-triggers-report.md`).
- **Priority**: Medium. No game in the workspace shows it: only Clockwork Keep and Mr. Muncher use
  transitions, and neither reads a trigger or stick in a scene it fades to. It is real for a game that
  does.
- **Reproduction**: `test_trigger_pulled_and_let_go_during_transition_never_fires` in
  `tests/world/test_transition_input.py`: `fire` is bound to the right trigger on the joystick layer,
  half way, `trigger=True`. Of the samples -0.5, 0.0, 0.5, 1.0, 0.5, 0.0, -0.5, -1.0, the old code
  delivered only the two at 0.0. That is a trigger's half-way point, so it was a press, and the real
  rest (-1.0) was dropped.
- **Root Cause**: `is_discarded_during_transition` (`scenes/scene.py`) judged from one value whether a
  motion was a press or a release: inside `DEFAULT_DEADZONE`, or a hat at (0, 0), was a release and
  delivered; the rest was dropped. The value alone cannot say. A stick rests at 0.0 but a
  joystick-layer trigger at -1.0 (BUGS.md #248), and "released" depends on the game's threshold and
  deadzone, which only its `ActionMap` knows. An axis motion is neither a press nor a release: it is
  the control's new state.
- **Why the filter existed**: BUGS.md #55. Presses queued during an elevator ride all acted on arrival,
  so presses are dropped and releases delivered. That still holds; only judging motion by its value
  did not.
- **Test gap**: the transition tests drove one stick, one sample per case, at 1.0 and 0.05. No
  trigger, no sequence of samples, and nothing between the deadzone and the threshold. A
  parametrized table restated the rule, so it could not question it.
- **Defect class**: code that decides "at rest" or "released" from a raw axis value. Sweep of
  `src/`:
  - Playback scopes and takeovers: covered, both hold the latest value
    (bugs/2026-12-13-a-stick-let-go-during-a-playback-scope-stays-held.md,
    bugs/2026-12-13-input-changed-during-the-pause-screen-is-lost.md). Transitions were the last user
    of the rest check.
  - `ActionMap`, Bitmappy, Drawing Fire, Zombies, Mr. Muncher: covered (the binding says what is a
    trigger, or only the controller layer or sticks are read).
  - `PostedPolledInput` (`replay/tools/scripted_sessions.py`) starts a stand-in pad's triggers half
    pressed: not fixed, a to-do in plans/future-work.md.
- **Solution**: the rule scopes and takeovers already share.
  - `SceneManager._takes_event_during_transition` holds the latest value of each axis and hat
    (`hold_latest_control`, `replay/playback.py`), and `_finalize_transition` delivers them, each as an
    event of its own through `deliver_event`, before the new scene's first frame. The game's own
    `ActionMap` judges them.
  - A stick, trigger or hat still pushed as the ride ends therefore acts in the new scene (the owner,
    2026-12-15). Keys and buttons pressed during the ride are still dropped.
  - A device's held values are delivered just before its removal (`take_held_controls_of_device`), so
    nothing of a device comes after it is gone.
  - What is held is dropped when a playback scope ends during a ride of its own scene. Without that,
    the live game's next ride delivered the playback's stick motion (reproduced:
    `TestAScopeEndsDuringItsOwnRide` in `tests/replay/test_playback_scope.py`).
  - MIDI controls are still delivered during the ride, though `hold_latest_control` could hold them.
- **Rides and pauses**: motion in a ride to the pause screen is delivered to that screen, which keeps
  it for the game behind. On a ride back, the game gets what was kept as the ride begins and the
  ride's motion as it ends. A takeover that hands back on one held value leaves the rest to the game.
  Each value arrives once (`TestARideAroundAPause` in
  `tests/scenes/builtin_scenes/test_pause_screen.py`).
- **Invariant**: after any ride, the arriving game's view of the devices is that of a game that never
  rode and got the same input, but for the presses made during the ride and their releases
  (`TestEveryRideEndsInTheDevicesRealState`, same file): every input kind and a joystick-layer trigger;
  let go, pushed and unplugged; riding to another game, to the pause screen and back from it.
- **Tests changed**: three pinned the old rule, and the owner approved changing them.
  `test_stick_pushed_during_transition_is_discarded` is now
  `test_stick_pushed_during_transition_acts_on_arrival`. The second half of
  `test_hat_centred_during_transition_is_delivered_and_pushed_hat_discarded` is now
  `test_hat_moved_during_transition_ends_where_it_was_left`.
  `test_neutral_motion_is_delivered_and_other_presses_discarded` is now
  `test_motion_of_any_value_and_presses_are_not_delivered_at_once`: its two rows of motion near 0.0
  and its centered hat are no longer delivered at once. `is_discarded_during_transition` now looks at
  the event's type only.
- **Known limits**:
  - An instant replay or demo that begins at a scene entered with a control pushed diverges and ends
    early, because the recorded scene start does not hold what the ride delivered. The live game is
    untouched. The owner accepted it (2026-12-15); `replay/playback.py` documents it.
  - A control held since before the ride, with no event during it, is not told to a scene with its own
    `ActionMap`: a to-do in plans/future-work.md.
  - A recording made before the fix in which a stick, trigger or hat moved during a ride may diverge.
    None of the committed recordings does.
- **Fix options considered**: A, the latest value, delivered as the ride ends (chosen). A2, the same
  through the scope's `redeliver_events`, which lets the first frame run on the old value. B, a check
  through the scene's `ActionMap`s, which leaves a pushed stick dead and gives raw-event games nothing.
  C, reading the devices again as the ride ends: an untouched trigger may poll 0.0 and fire. D,
  delivering all motion during the ride, so a press made and undone there still acts on arrival.
- **Not verified**: no real pad was used. That a joystick-layer trigger rests at -1.0 is from BUGS.md
  #248.
- **Reporter**: the review of the playback-scope fix, 2026-12-13
- **Date Reported**: 2026-12-13
- **Files**: `src/glitchygames/scenes/scene.py`, `src/glitchygames/replay/playback.py`,
  `src/glitchygames/engine/game_engine.py`
