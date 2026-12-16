# A Press Made During a Transition Arrives as a Lone Release

- **Description**: A key, mouse button or gamepad button pressed and let go while a transition plays
  reached the new scene as a release whose press it never got. What acts on a release alone then acted:
  a click during a fade ticked a checkbox in the new scene. A ride to the pause screen passed the
  release on to the paused game at the resume.
- **Status**: Fixed 2026-12-16 (the owner chose the first option below). Found in the review of the trigger fix
  (bugs/2026-12-15-a-trigger-let-go-during-a-transition-stays-held.md), which neither caused nor
  changed it.
- **Priority**: Low to medium. No workspace game is known to show it (by reading): `ActionMap` and the
  base scene's quit keys need a press first. The engine's checkbox does, and so does a game with a
  release handler of its own.
- **Reproduction**: `TestAPressMadeAndLetGoDuringARide` in
  `tests/scenes/builtin_scenes/test_pause_screen.py`, 9 cases, strict xfails until the fix:
  - A click during a fade over a `CheckboxSprite` in the arriving scene: `checked` is True, expected
    False.
  - A key, mouse button, joystick button and controller button, each pressed and let go during a fade
    to another game: it gets the release, `[('KeyUp', ...)]`, expected nothing.
  - The same four during a fade to the pause screen: the paused game gets the release at the resume.
- **Root Cause**: `TRANSITION_DISCARDED_EVENT_TYPES` (`src/glitchygames/scenes/scene.py`) drops every
  press, and each release is delivered without asking where its press went. The rule is right for a
  control held since before the ride (BUGS.md #55): that release must arrive, or the control stays
  held. Nothing remembers which presses the ride dropped, so the two cannot be told apart.
  - A takeover tells them apart: it notes the presses it sees and never keeps their releases
    (`Scene.keep_input_for_scene_behind`). On a ride to it, the press is dropped before it can be
    noted, so the release looks like one the game held.
- **Solution**: `SceneManager` notes every key, mouse button and gamepad button press, and whether a
  scene was given it or a transition dropped it (`PressesAroundTransitions`). A release goes where its
  press went: to the scene, or nowhere, however long after the transition.
  - Since the same day `HeldPresses`, one record with the takeovers'
    (bugs/2026-12-16-key-repeat-on-a-pause-screen-leaves-the-games-key-held.md).
  - Presses given to a scene are noted too, for key repeat: a key held before the ride presses again
    during it, and its release must still arrive.
  - A playback scope has its own notes; the live game's wait behind it. A new run starts with none.
  - A scene's recorded start (`FirstLogicFrame.presses_dropped_before`) holds the controls still down whose
    press was dropped. Without it, an instant replay of a scene entered with a key pressed in the ride
    got the release the live scene did not, and diverged.
  - That field is written only when there are such controls: an engine from before it refuses a start that
    has it, so it starts no demo or instant replay there.
- **Tests**: the 9 cases above, `TestAReleaseGoesWhereItsPressWent` and
  `TestARideReplays::test_a_press_let_go_after_the_ride_replays_without_divergence` (same file), one in
  `TestAScopeEndsDuringItsOwnRide`, one in `TestInstantReplay` and `TestThePressesDroppedBeforeAScene`. The invariant
  (`test_random_input_around_rides_never_splits_a_press_from_its_release`): over random presses,
  repeats and releases with rides in between, the games get exactly the presses no ride dropped and
  their releases.
- **Test gap**: the transition tests press and let go a key during a ride (the jump, the quit key) but
  check only what needs a press first. The ride invariant compares what the game holds, and a lone
  release changes nothing held.
- **Defect class**: a filter that drops a press and delivers its release. Siblings:
  - Takeovers: covered, after a ride too. Key repeat fooled them the other way round, fixed since
    (bugs/2026-12-16-key-repeat-on-a-pause-screen-leaves-the-games-key-held.md).
  - Fingers and touchpads during a transition: the same fault, open (a to-do there).
  - Playback scopes hold each release for the live game (`PLAYBACK_HELD_EVENT_TYPES`,
    `replay/playback.py`) and drop presses the same way: the same fault, reproduced, open (a to-do there).
  - A scene switched to with a button held gets the release of a press it never saw: a to-do in
    plans/future-work.md ("A press in one scene let go in the next").
- **Fix options**:
  - Chosen: note each press the ride drops, and drop its release too, as a takeover does. A release whose press
    came before the ride still arrives. Both rides are fixed at once.
  - Not chosen, a to-do in plans/future-work.md: make widgets act only on a release whose press they got. That is right for a checkbox in any case,
    but leaves a game's own release handlers as they are.
- **Reporter**: Claude (the triage and review of the trigger fix)
- **Date Reported**: 2026-12-16
- **Date Resolved**: 2026-12-16
- **Files**: `src/glitchygames/scenes/scene.py`, `src/glitchygames/scene_start.py`
