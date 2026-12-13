# Leaving a Dialog Re-Ran Bitmappy's setup() and Reopened --file Over the Drawing

- **Status**: Resolved (2026-12-07, branch `feature/bitmappy-esc-confirms-quit`).
- **Found by**: the quit-prompt work (a probe), confirmed by its review (Critical 1).

## What happened

Bitmappy started with `--file blue.png`, a pixel painted red, then the Save dialog opened and
cancelled: the pixel was blue again, and the editor counted the sprite as saved. The same
happened after the Load, New, Delete Frame and Delete Animation dialogs, cancelled or confirmed,
and through the quit prompt's Save... (then Cancel, or a save that failed). The next quit then
asked nothing, because the reload counted as a load of the user's file: the drawing was lost
without a prompt.

## Root cause

The dialog scenes in `src/glitchygames/ui/dialogs.py` (`InputConfirmationDialogScene` and its
New, Load and Save subclasses, `DeleteAnimationDialogScene`, `DeleteFrameDialogScene`) did not set
`PAUSES_PREVIOUS_SCENE`. The scene manager therefore cleaned the editor up when a dialog opened,
and coming back set it up again (`SceneManager._setup_new_scene`). `BitmapEditorScene.setup()`
opens `--file`, and stops and starts the AI integration.

## Test gap

No test returned from a dialog to a real editor started with `--file`: the dialog tests used a
stand-in scene and never counted its setups, and the editor tests used a blank canvas.

## Fix and tests

- The three dialog scene classes set `PAUSES_PREVIOUS_SCENE = True`, as `ConfirmationDialogScene`
  and the pause screen already did: the editor is paused behind the dialog and comes back with no
  `setup()`.
- `src/apps/bitmappy/tests/test_bitmappy_quit_prompt.py::TestWithAFileOpenedFromTheCommandLine`,
  on the real editor with `--file`. Each test checks that the stroke stays on screen and in the
  sprite, and that a quit still asks:
  - Save... then Cancel from the prompt
  - a failed save from the prompt
  - the menu's Save, Load and New dialogs, cancelled
  - the Delete Frame dialog, cancelled

  All six failed before the fix (the pixel was the file's blue).
- The invariant, `tests/ui/test_dialogs.py::TestADialogLeavesTheSceneBelowAsItWas`:
  - Every dialog scene class pauses the scene below.
  - Every kind, opened and cancelled in a running game, leaves that game with one setup, no
    cleanup and its picture on screen.
  - A table check fails when a new dialog scene class is added without joining the table.

  The first two failed before the fix for the six non-pausing kinds.

## Defect class and sweep

Defect class: a scene that is shown over another and returns to it, but does not pause it. The
scene below is then cleaned up and set up again, which loses its state.

Sweep of every scene that returns to the scene it was shown over:
- **Covered (they pause):** the six classes above (fixed), `ConfirmationDialogScene` and the
  shared `PauseScene`.
- **Not of the class:**
  - `GameOverScene` and the games' own scene changes (Zombies' title, intro, feature card and
    neighborhood; Paddle Slap; Clockwork Keep; Mr. Muncher). Each builds a new scene object
    rather than returning to an old one.
  - The browser's Load. It opens a file picker, not a scene.
- **Uncovered:** none found.
