# A Transition Asked For as a Scene Arrives by a Transition Is Lost

- **Description**: A title screen fades to an intro whose `setup()` fades on to the level (a player
  who turned intros off). The intro stayed, and the level never came. The same fade asked for in the
  intro's first `dt_tick` was lost too.
- **Status**: Fixed (2026-12-16), with
  `bugs/2026-12-16-a-pause-in-the-frame-the-game-ends-loses-the-game-over.md`.
- **Priority**: Low. No game in this repository does it.
- **Reproduction**: `TestAChangeAskedForOnArrival` in
  `tests/scenes/test_two_scene_changes_in_one_frame.py`: each way to arrive, each place that asks,
  each kind of change.
- **Root Cause**: starting a transition runs the arriving scene's `setup()` and one frame of its logic,
  for the transition's picture. The frame loop cleared the pending transition after that, so it
  cleared the new request instead of the one it had just started.
- **Test gap**: no test let a scene that arrives by a transition ask for another change before its
  first frame on screen.
- **Defect class**: a "done" mark written after code that can ask again. Swept: the pending
  transition is the only request the frame loop cleared that way; `next_scene` is cleared before the
  new scene's `setup()`.
  - **Still open**: `switch_to_scene` called in a `setup()` is ignored, however the scene arrives
    (plans/future-work.md, "`switch_to_scene` in a scene's `setup()` is ignored").
- **Fix**: the pending transition is cleared only if it is still the one that was started. It is
  still cleared after the start, not before: the gameplay recording tests recognize the extra logic
  frame by it.
