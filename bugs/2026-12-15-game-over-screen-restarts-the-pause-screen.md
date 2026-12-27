# The Game-Over Screen Restarts the Pause Screen

- **Description**: On the engine's game-over screen, SPACE (or a gamepad's Start or A) could open a
  pause screen instead of a new game. It happened when a pause screen was shown just before:
  - a pause screen's "Give up" that called `game.game_over()`, its own `game_over()`, or opened a
    `GameOverScene` itself, without `game.unpause()` first;
  - the game-over screen itself paused and resumed, which needs no code in the game.

  With two game-over screens in a row it opened an empty game-over screen.
- **Status**: Fixed (2026-12-15). The owner chose that the screen is told the game, and otherwise
  looks behind pause screens and dialogs. The triage report is in the Ledger
  (`.ledger/briefs/item-stop-and-restart-report.md`).
- **Priority**: Medium. The player cannot start again without quitting.
- **Reproduction**: `tests/game_objects/test_game_over_scene.py`, `TestRestartOpensTheGameThatEnded`.
  Before the fix, 11 of its 17 ways to reach
  the screen failed: 7 restarted a pause screen or menu, and 4 a game-over screen.
- **Root Cause**: `GameOverScene.play_again` made a new instance of `SceneManager.previous_scene`'s
  class. That is the scene shown last, which is a pause screen after a pause, not the game played.
- **Test gap**: the restart tests switched straight from a game to the game-over screen. None had a
  pause screen or a second game-over screen in between.
- **Defect class**: code that reads `previous_scene` as "the game". In the engine only this screen
  did; the pause screen and the dialogs keep the scene behind them. PaddleSlap and Mr. Muncher name
  their own class, so they were not affected. They still do: their screens also restart when shown
  with no game before them.
- **Fix**: `Scene.game_over` tells the screen which class to restart
  (`GameOverScene.ended_game_class`). A screen not told restarts the game shown before it, looking
  behind pause screens, dialogs and other game-over screens. `SceneManager._setup_new_scene` notes
  that game each time a screen is shown, so a subclass that replaces `setup()` has it too.
- **Regression tests**: the 17 routes above, one screen shown twice, and a class the game names
  itself, on the screen or in a subclass's body.
