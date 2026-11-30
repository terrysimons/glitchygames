# Undo Jumped Back Past Later Steps on Another Frame

- **Status**: Resolved (2026-11-29, the owner's choice: one undo timeline)
- **Found by**: plans/2026-11-26-ty-checks-the-tests.md step 2, rewriting the mock-scene undo
  scenarios (`test_bitmappy_undo_redo_expected_behavior.py`) on the running editor.

## What happened

Paint pixel (1, 1) on frame A, add frame B (it is selected), click A, paint (2, 2) on A, click B,
paint (3, 3) on B. Ctrl+Z undid (3, 3), then the click on B, then (2, 2), as done. The next Ctrl+Z
should have undone the click on A, back to B; it undid pixel (1, 1), the very first step, leaving
the editor on A. Undo jumped back past the steps between.

## Root cause

The editor kept two kinds of history, each frame's own (paints, pans, pastes) and the editor's
(film strip actions, selections), and `BitmapEditorScene.handle_undo` emptied the canvas frame's
own stack before the editor's ("Ctrl+Z tries the current frame first", the documented design).
Frame A still had its first paint, so it came before the later click.

Behind it, a second defect the old order hid: `BrushStrokeCommand` (paint and fill) undid and
redid by setting pixels on whatever frame the canvas showed, not on its own frame, unlike the pan
and paste commands (fixed for 2026-11-27). Under frame-first the painted frame was always the one
shown when its paint was undone; with one timeline it need not be.

## Test gap

The undo scenarios ran on a mock scene whose canvas, sprite and film strips were the test's own,
and counted undo-stack entries; no test walked a mixed sequence of frame and editor steps back and
forth in the real editor, checking each Ctrl+Z restored the state before the step it undid.

## Fix and tests

- `UndoRedoManager` keeps undo and redo timelines: each step pushed records which stack holds it
  (`EDITOR_STACK` or a frame's key); `undo_latest_step` and `redo_latest_step` follow them, and
  `handle_undo`/`handle_redo` call them. A step pushed outside undo and redo clears every redo,
  the editor's and every frame's (one history, standard branching); a step dropped past the
  history limit drops its timeline entry.
- `BrushStrokeCommand` takes the frame painted (`CanvasOperationTracker.add_frame_pixel_changes`
  passes it): undone or redone off the canvas it changes that frame wherever it is then; on the
  canvas it goes through the canvas as before (a drag rebuilds the frame from the canvas once a
  frame, so the canvas holds the newest pixels).
- `test_bitmappy_undo_redo_expected_behavior.py`: six scenarios on the running editor, each a list
  of mouse actions whose recorded states Ctrl+Z must walk back one per press and Ctrl+Y forward;
  the two crossing frames failed before the fix.
- `test_bitmappy_undo_redo_manager.py::TestOneTimeline` and `TestOneTimelineFailuresAndLimits`:
  order, redo order, nothing to undo, branching, a wrapped step, the history limit, failed steps.
- `test_bitmappy_history_commands.py`: a paint on another frame changes that frame and not the
  canvas; a paint on a deleted frame fails. Planting the old canvas-only write fails both and the
  moved-frame scenario.
- Tests that encoded the old order were rewritten to the new one, keeping their subjects: the
  frame-history tests (`TestAFramesOwnHistoryFollowsTheFrame`) undo until the paint is gone, the
  pan test takes the latest pan first, and the mock dispatch tests check the timeline call.

## Defect class and sweep

**Class:** a command that undoes onto the canvas's frame rather than its own. Swept every command
in `history/commands.py`: pan and paste act on their frame object; frame and animation commands
act by animation and index (the film strip structure, not a frame's pixels); paint (brush) was
the one, fixed here. `FloodFillCommand` wrote to the canvas too but had no caller in Bitmappy's
source (only `CanvasOperationTracker.add_flood_fill`, itself uncalled); it is removed with the
tracker's other uncalled recorders (the owner's yes, 2026-11-29): a fill records its pixels
through `add_frame_pixel_changes`, as a paint does.

**Invariant:** the scenario walk (`_undo_and_redo_walk`): for any list of actions, each Ctrl+Z
restores the state recorded before the step it undoes, each Ctrl+Y the state after, and extra
presses change nothing.
