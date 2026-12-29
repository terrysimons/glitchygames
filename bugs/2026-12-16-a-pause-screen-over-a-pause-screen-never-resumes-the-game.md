# A Pause Screen Over a Pause Screen Never Resumes the Game

- **Description**: When a second pause screen opens over the first, resuming it goes to the first one,
  and resuming that goes back to the second, without end. The player can only quit. Input kept for the
  game never reaches it.
- **Status**: Fixed 2026-12-29 (see Fix). Found in the review of the fix for presses during a transition
  (bugs/2026-12-16-a-press-made-during-a-transition-arrives-as-a-lone-release.md), older than it; no
  transition is needed.
- **Priority**: Low. No shipped game does it (by reading): the pause screen never pauses, and a game that
  asks to pause twice in a frame, on two frames running or on every tick gets one pause screen and
  resumes (run). It takes code outside the scenes: a supervisor or callback that calls `pause()` on
  whatever scene is active, or asks the game for a transition while the fade to its pause screen plays.
- **Reproduction**: `tests/scenes/builtin_scenes/test_pause_screen.py`,
  `test_a_pause_screen_over_a_pause_screen_resumes_the_game`, a strict xfail. The game pauses, `pause()` is
  called on the pause screen, and SPACE is pressed and let go: the first pause screen is active,
  expected the game.
- **Root Cause**: `PauseScene.setup` takes `SceneManager.previous_scene` for the paused game. That is the
  scene shown before, here the first pause screen. `SceneManager._paused_scene` still has the game.
- **Test gap**: `test_a_pause_screen_over_a_pause_screen_keeps_the_game_paused` resumes by calling
  `game.unpause()` itself, not by the pause screen's key.
- **Defect class**: the previous scene taken for the scene behind. Sibling:
  `GameOverScene` restarts the class of `previous_scene`
  (bugs/2026-12-15-game-over-screen-restarts-the-pause-screen.md, with its own fix).
- **Fix** (2026-12-29): `PauseScene.setup` takes the first pause screen's paused scene
  (new public property `PauseScene.paused_scene`) when the previous scene is a pause screen, so every
  pause screen in a stack freezes the game and resuming goes to it. The strict xfail is now a passing
  test; `test_every_pause_screen_in_a_stack_freezes_the_game_not_the_screen_below` holds it at depth 3.
  A pause screen over a dialog still goes back to the dialog (measured). Second option not taken.
- **Fix options** (the owner's choice, first taken):
  - `PauseScene.setup` takes over the first pause screen's paused scene when the previous scene is a
    pause screen. Small. A pause screen over a dialog still goes back to the dialog.
  - `pause()` on a pause screen does nothing. That leaves the transition case.
- **Reporter**: Claude (the review of the transition fix)
- **Date Reported**: 2026-12-16
- **Files**: `src/glitchygames/scenes/builtin_scenes/pause_scene.py`
