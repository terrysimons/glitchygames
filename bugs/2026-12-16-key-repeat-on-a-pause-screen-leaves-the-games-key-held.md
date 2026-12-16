# Key Repeat on a Pause Screen Leaves the Game's Key Held

- **Description**: With key repeat on (`pygame.key.set_repeat`, which a focused text input turns on), a
  key held as a pause screen or dialog opened repeated there. Let go on that screen, it stayed held in
  the game after the resume: the player's character walked on until the key was pressed and let go again.
- **Status**: Fixed 2026-12-16. Found in the review of
  bugs/2026-12-16-a-press-made-during-a-transition-arrives-as-a-lone-release.md, which neither caused
  nor changed it.
- **Priority**: Low to medium. No workspace game turns key repeat on while it can pause.
- **Reproduction**: `test_a_key_that_repeats_on_the_pause_screen_is_not_held_after` in
  `tests/scenes/builtin_scenes/test_pause_screen.py`, a strict xfail until the fix: RIGHT held, a pause,
  RIGHT's repeat and its release on the pause screen, the resume. `actions.is_held('walk')` was True.
- **Root Cause**: a takeover kept its own set of the presses it was handed
  (`Scene._presses_seen_while_taking_over`), and took the repeat for a new press. So the release counted
  as the takeover's own, and `keep_input_for_scene_behind` did not keep it for the game. The scene manager
  had a second set for transitions (`PressesAroundTransitions`), which knew a repeat from a press: two
  records of one thing, which disagreed.
- **Solution**: one record in the scene manager, `HeldPresses` (`src/glitchygames/scenes/scene.py`), in
  place of both: for each key and button that is down, who was given its press (`PressGivenTo`: nobody, a
  takeover or a scene).
  - A press of a control already down is a repeat, and never lowers who has it.
  - A release on a takeover is kept for the scene behind it, unless only a takeover was given the press.
    A release whose press a transition dropped is still dropped.
  - It also stops a lone release: a button pressed on one pause screen and let go on the next one no
    longer reaches the game, which never had the press.
- **Tests** (same file): the one above; `test_a_press_on_one_pause_screen_let_go_on_the_next_is_not_the_games`;
  `test_a_key_that_repeats_in_the_game_after_the_pause_screen_is_the_games`;
  `test_a_key_held_since_before_the_run_let_go_on_the_pause_screen_is_the_games`; the invariant
  `test_random_input_around_rides_never_splits_a_press_from_its_release`, which now repeats keys on the
  pause screen too and no longer models either fault.
  - `test_a_key_pressed_on_a_pause_screen_is_not_one_a_ride_dropped` (`tests/replay/test_instant_replay.py`).
  - The 32 `pushed-during` cases of `TestEveryHandBackEndsInTheDevicesRealState` for keys and buttons expect
    another result (approved by the owner). The game holds the control; a press, a release and a press
    follow on the takeover. They expected the game to hold it still. But the first press there is a
    repeat, so the release lets the game's own press go. The control is down again at the end, by a press made on
    the takeover, which the game never sees (the owner's rule of 2026-12-13).
- **Test gap**: those 32 cases had the fault's input and expected the fault. The random test left key
  repeat on the pause screen out, and expected the lone release.
- **Defect class**: two records of who holds a control. No other is left for keys and buttons in the scene
  manager. A playback scope holds every release for the live game without any (a to-do in
  plans/future-work.md, "A press made and let go during a transition").
- **Playbacks**: a demo or instant replay didn't know who was given a key held since before the scene it
  starts at. One that repeated in a ride, or with this fix on a pause screen, ended it early. A playback's record now
  starts with what the recording's polled input says was down, as a scene's, but for the presses a
  transition dropped. No recorded field is new. `TestAControlHeldSinceBeforeTheReplayedScene` in
  `tests/replay/test_instant_replay.py`.
  - Polled input lacks mouse buttons past the third, buttons of devices the game never opened, keys
    pygame has no `K_*` name for, and, in older recordings, key codes. Those play as before.
  - Left open: a key pressed on a pause screen that is left for a new scene (plans/future-work.md, "A key held
    since a pause screen ends a demo early"; a strict xfail).
- **Reporter**: Claude (the review of the transition fix)
- **Date Reported**: 2026-12-16
- **Date Resolved**: 2026-12-16
- **Files**: `src/glitchygames/scenes/scene.py`, `src/glitchygames/scene_start.py`
