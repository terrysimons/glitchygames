# The Game-Over Screen Restarts the Pause Screen

- **Description**: On the engine's game-over screen, SPACE (or a gamepad's Start or A) could open a
  pause screen instead of a new game. It happened when a pause screen was shown just before:
  - a pause screen's "Give up" that called `game.game_over()`, its own `game_over()`, or opened a
    `GameOverScene` itself, without `game.unpause()` first;
  - the game-over screen itself paused and resumed, which needs no code in the game.
- **Status**: Fixed (2026-12-15). The owner chose that the screen is told the game, and otherwise
  looks behind pause screens and dialogs. The triage report is in the Ledger
  (`.ledger/briefs/item-stop-and-restart-report.md`).
- **Priority**: Medium. The player cannot start again without quitting.
- **Reproduction**: `tests/game_objects/test_game_over_scene.py`, `TestRestartOpensTheGameThatEnded`.
  Before the fix, 5 of its 10 ways to reach the screen restarted a pause screen.
- **Root Cause**: `GameOverScene.play_again` made a new instance of `SceneManager.previous_scene`'s
  class. That is the scene shown last, which is a pause screen after a pause, not the game played.
- **Test gap**: the restart tests switched straight from a game to the game-over screen. None had a
  pause screen in between.
- **Defect class**: code that reads `previous_scene` as "the game". In the engine only this screen
  did; the pause screen and the dialogs keep the scene behind them. PaddleSlap and Mr. Muncher name
  their own class, so they were not affected. They still do: their screens also restart when shown
  with no game before them.
- **Fix**: `Scene.game_over` tells the screen which class to restart
  (`GameOverScene.ended_game_class`). A screen not told takes the scene shown before it as it is
  first set up, looking behind pause screens and dialogs (`Scene.played_scene`).
- **Regression tests**: the 10 routes above, and one for a class the game names itself.
