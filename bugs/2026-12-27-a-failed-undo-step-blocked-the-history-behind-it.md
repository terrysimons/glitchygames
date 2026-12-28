# A Failed Undo or Redo Step Blocked the History Behind It

- **Description**: In Bitmappy, an undo or redo step that fails (its command raises or answers
  False) stayed the latest step for good. `UndoRedoManager.undo_latest_step` put the step's
  timeline entry back, so every later Ctrl+Z retried the same failing step and every step behind
  it was out of reach. Example: a defect made a "new animation" step fail on 2026-12-16
  (bugs/2026-12-16-a-new-animations-added-frames-were-only-in-its-film-strip.md); after that, the
  player's earlier strokes could never be undone again. A failed redo blocked Ctrl+Y the same way.
  The player was told nothing: the editor logged at debug level only.
- **Status**: Fixed (2026-12-27, `fix/undo-drops-a-failed-step`).
- **Priority**: Medium. Only a defect makes a step fail today, but when one does, the whole
  history is lost to the player until the sprite is reloaded.
- **Found by**: the undo triage of 2026-12-16 (to-do in plans/future-work.md).
- **Root Cause**: A rule written down as "history is never lost" (BUGS.md #178 item 11, the
  comments in `undo`, `redo` and the frame variants, and the three `*_latest_step` wrappers): a
  failed command was put back on its stack so nothing was dropped. That is right for one retry
  and wrong for a queue read from its head: the failure repeats forever.
- **Decision** (the owner, 2026-12-27; it reverses the earlier "history is never lost" rule for
  this case): drop the failed step, with its redo, tell the player, and let the next Ctrl+Z reach
  the step before it. Only the broken step is lost.
- **Test gap**: The failure tests (`TestFailedCommandsStayInTheHistory`, `test_a_step_that_fails_to_
  undo_stays_the_latest`) pinned the put-back as the wanted behavior; none asked whether the step
  behind a failed one could be reached, or what the player saw.
- **Fix**:
  - `UndoRedoManager` drops a step that fails to be undone or redone (`_drop_failed_step`): it is
    off its stack and its timeline entry, and has no redo. `dropped_step` (a frozen `DroppedStep`)
    names what the latest `undo_latest_step` / `redo_latest_step` dropped, and is None otherwise.
  - A failed redo also drops every step undone (the editor's and every frame's, and the redo
    timeline): they were made on the result the failed step never brought back. The notice says
    how many. (Steps undone before a failed *undo* stay redoable: they were made after the failed
    step, on the state it still has.)
  - `BitmapEditorScene.handle_undo` / `handle_redo` tell the player in the debug text box, where
    the editor tells other refusals (a refused New size, a failed load), and bring the canvas and
    film strips up to date with the sprite (`_after_a_history_step`).
  - Loud log (the owner, 2026-12-27: "scream loudly ... debug or not debug"): every dropped step
    is logged at ERROR, so it shows at the default log level, naming the action (undo or redo),
    the step, and the exception it raised with its traceback (`exc_info`), or that it answered
    False (`UndoRedoManager._log_dropped_step`). It was a WARNING before; a step that raised also
    keeps its own "Error undoing ..." ERROR with the traceback from where it raised.
  - Roll back (the owner, 2026-12-27): a step that fails halfway changes nothing.
    `UndoRedoManager.guard_steps_with(copy_state=...)` takes one function: it copies what a step
    can change and returns the function that puts that copy back (the pair is one object, held only
    while the step runs). The manager calls the put-back if the step raises or answers False. The
    put-back returns the names of the parts it could not put back. The editor's copy
    (`EditorStateCopy`, typed) holds the animated sprite's animation state
    (`AnimatedSprite.copy_animation_state`: every frame's pixels (or its surface, when it has no
    pixel list), duration and explicit hitbox; the frame lists themselves, refilled in place because
    the film strips share them; the animation names, order, loop flags, frame intervals and
    transitions; the current animation and frame), the animation and frame on the canvas, the
    editor's selection, every controller's mode state (`ModeSwitcher.copy_controller_states`: mode,
    a position per mode, history; a controller position or mode command changes them before its
    indicator update, which can raise), every controller's own selection
    (`ControllerSelection.copy_state`) and the onion skin marks
    (`OnionSkinningManager.capture_state`). The film strips are not copied: after the sprite is put
    back they are rebuilt from it with `FilmStripCoordinator.on_sprite_loaded`, as a load does (a
    step that fails after an animation add or remove has killed and rebuilt them), and the
    controllers' modes and selections and the canvas frame are put back again after that rebuild,
    which resets them. Each part is put back on its own: one that raises is logged at ERROR and
    named, and the others are still put back.
  - Honest notice: `DroppedStep.rolled_back` is True only when everything was put back. When some
    part could not be (its put-back raised, or the copy itself failed or raised), the notice says
    "Could not put back <parts>: what it changed there stays." (`DroppedStep.not_rolled_back`
    names them); with no guard it says "What it changed before failing stays." The ERROR log says
    the same.
  - Frame sharing: the put-back writes a frame only when its pixels differ from the copy
    (`read_only_pixels`, no unsharing), so the frames of two sprites compiled from one library file
    keep sharing after a rolled-back step; a frame with no pixel list is held as a surface and
    compared by its bytes, never extracted.
  - Direct `undo_frame` / `redo_frame` / `undo` / `redo` calls (tests only; the editor uses
    `undo_latest_step` and `redo_latest_step`) leave the timelines alone and reset `dropped_step`.
    Still outside the copy: anything a step changes outside the editor (files, the clipboard, the
    AI console).
    Cost, measured on the largest library sprites (tardigrade: 16 frames, 16,384 pixels; slime:
    40 frames, 10,240 pixels): a copy takes 0.04 to 0.08 ms and about 70 to 140 KiB while held (the
    pixel tuples are shared, not copied); a put back, only when a step failed, takes about 1 to
    2 ms.
  - A failed redo names every step dropped with it in the notice and the ERROR log (A, then the
    steps undone after it, B and C, in the order they would have been redone).
- **Tests** (failed on main before the fix; 10 of the real-editor ones failed, and the manager ones
  asserted the old put-back):
  - `TestAFailedUndoStepLeavesTheHistory` and `TestAFailedRedoStepLeavesTheHistory`
    (`test_bitmappy_film_strip_undo_redo.py`, real editor, input through the engine, assertions
    on the editor's state and the screen after idle frames): the latest, the only and the first
    step failing, two failures in a row, a raise and a False, a frame's own step, a half-applied
    step shown as the sprite holds it, a failed redo and the steps after it.
  - `TestAStepThatFailsHalfwayChangesNothing` (real editor): a step that changes a pixel, the frame
    list and a duration, or renames an animation and adds another, and then raises or answers False
    in an undo or a redo, leaves the sprite's pixels, frame lists, animation names, selection, view
    and the screen over the canvas exactly as before. Planted: with the put-back skipped, all 9
    fail. `TestTheAnimationStateCopy` (`tests/sprites/test_animated_sprite.py`) and
    `TestAStepThatFailsIsRolledBack` (manager) cover the copy, the put-back and a failing copy or
    put-back.
  - `TestADroppedStepIsLoggedAsAnError` (real editor): the record is ERROR, names the action and
    the step, carries the exception and its traceback, and says "answered False" for a False.
    Planted: with the log lowered to debug, the log tests fail (3 failed, 13 errors).
  - `TestFailedCommandsLeaveTheHistory`, `TestOneTimelineFailuresAndLimits`,
    `TestADroppedStepIsToldAndTheHistoryBehindItIsReached` (`test_bitmappy_undo_redo_manager.py`)
    and the stacks tests: the stacks, timelines, `dropped_step` and what is redoable.
- **Defect class**: a failed operation left as the head of a queue that is retried forever. Sweep
  (2026-12-27) of the other queues and stacks in `src/`: the AI request retries are capped
  (`AI_VALIDATION_MAX_RETRIES`, tenacity's attempts); the engine's drained queues pop before they
  run (`ai_console._updates`, `audio/startup._pending`, `ai_link._inbox`, the device and stand-in
  message queues), so a failing item is gone, not retried. Covered. Not covered: a queue read by
  index and left in place on failure (no grep finds every idiom), and `FilmStripOperationTracker`
  and `CanvasOperationTracker`, which record steps and never replay them.
