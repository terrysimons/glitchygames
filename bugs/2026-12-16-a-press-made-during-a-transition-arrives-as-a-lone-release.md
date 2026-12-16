# A Press Made During a Transition Arrives as a Lone Release

- **Description**: A key, mouse button or gamepad button pressed and let go while a transition plays
  reaches the new scene as a release whose press it never got. What acts on a release alone then acts:
  a click during a fade ticks a checkbox in the new scene. A ride to the pause screen passes the
  release on to the paused game at the resume.
- **Status**: Open. Found in the review of the trigger fix
  (bugs/2026-12-15-a-trigger-let-go-during-a-transition-stays-held.md), which neither caused nor
  changed it.
- **Priority**: Low to medium. No workspace game is known to show it (by reading): `ActionMap` and the
  base scene's quit keys need a press first. The engine's checkbox does, and so does a game with a
  release handler of its own.
- **Reproduction**: `TestAPressMadeAndLetGoDuringARide` in
  `tests/scenes/builtin_scenes/test_pause_screen.py`, strict xfails, 9 cases:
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
- **Test gap**: the transition tests press and let go a key during a ride (the jump, the quit key) but
  check only what needs a press first. The ride invariant compares what the game holds, and a lone
  release changes nothing held.
- **Defect class**: a filter that drops a press and delivers its release. Siblings:
  - Takeovers: covered, except after a ride (above).
  - Playback scopes hold each release for the live game (`PLAYBACK_HELD_EVENT_TYPES`,
    `replay/playback.py`) and drop presses the same way: suspected by reading, not run.
  - A scene switched to with a button held gets the release of a press it never saw: a to-do in
    plans/future-work.md ("A press in one scene let go in the next").
- **Fix options** (for the owner):
  - Note each press the ride drops, and drop its release too, as a takeover does. A release whose press
    came before the ride still arrives. Both rides are fixed at once.
  - Make widgets act only on a release whose press they got. That is right for a checkbox in any case,
    but leaves a game's own release handlers as they are.
- **Reporter**: Claude (the triage and review of the trigger fix)
- **Date Reported**: 2026-12-16
- **Files**: `src/glitchygames/scenes/scene.py`, `src/glitchygames/ui/buttons.py`
