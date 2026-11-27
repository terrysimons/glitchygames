# A Frame's Undo History Stayed at Its Position

- **Description**: In Bitmappy, each frame's own undo history (paints, pans, pastes on that frame)
  was kept by its animation name and frame index, and never moved when frames were inserted,
  deleted or moved, or the animation renamed. Ctrl+Z on a frame could then undo another frame's
  step onto it: paint frame 1, delete frame 1, select the frame now at 1 (the old frame 2) and
  press Ctrl+Z, and the old frame 2 got the deleted frame's color. Undoing the delete brought back
  a rebuilt frame with no history, and a rename left its frames' histories under the old name.
  Found by the Bitmappy warning review (check E3, the "frame not found" log on a redone pan).
- **Status**: Fixed (2026-11-27, `feature/mascot-demo`).
- **Priority**: High. A normal edit sequence changed the wrong frame's pixels, silently.
- **Root Cause**: `UndoRedoManager.frame_undo_stacks` and `frame_redo_stacks`
  (`src/apps/bitmappy/src/bitmappy/history/undo_redo.py`) were dicts keyed by
  `(animation, frame_index)`, and the pan and paste commands (`CanvasPanCommand`,
  `FramePasteCommand`, `history/commands.py`) remembered their target the same way. A frame
  delete's undo (`FrameAddCommand._insert_frame`) rebuilt a new `SpriteFrame` from saved data, so
  even a history kept by frame would not have come back with it.
- **Evidence**: `.ledger/triage-tools/warning-followups/probe_e3.py` (the reproduction, in the real
  editor with `flame.toml`): after paint, delete and Ctrl+Z, the old frame 2's pixel 4 changed from
  the key to (167, 22, 9), the deleted frame's color. Not in git.
- **Fix**: A frame's stacks belong to the frame. The manager follows the edited sprite's frames
  (`UndoRedoManager.follow_frames`, set up in `EditorSetup.init_undo_redo_system`) and reads an
  index as the frame object there now (`_frame_key`); the pan and paste commands keep their frame
  object and act on it wherever it is (`_where_frame_is`), refusing one no longer in the sprite.
  The frame add and delete records carry the frame itself (`frame_data['frame']`), and a
  `FrameDeleteCommand` keeps one inverse for its life, so undoing a delete puts the same frame
  back, with its history. `AnimatedCanvasSprite.replace_frame_pixels` lost its "frame not found"
  guard: both callers now give a place a frame is at.
- **Test gap**: The undo tests built histories and frames by hand and never inserted, deleted or
  moved a frame between a frame's step and its undo; the one-step film strip tests compared the
  whole state after one undo, which a misdirected frame undo does not reach. Regression tests,
  seen failing before the fix (`.ledger/triage-tools/frame-undo-follows-frame/tests-before.log`):
  `src/apps/bitmappy/tests/test_bitmappy_film_strip_undo_redo.py::TestAFramesOwnHistoryFollowsTheFrame`
  (the real editor, `flame.toml`: the exact sequence above; an insert before the painted frame; a
  move; a rename; the undone paint on the screen), and the manager's invariant
  `test_bitmappy_undo_redo_manager.py::TestAFramesStacksFollowTheFrame` (after an insert, delete,
  move or rename, only the stepped frame's new place has its step). Pan and paste:
  `test_undo_acts_on_the_panned_frame_after_a_frame_goes_in_before_it`,
  `test_undo_acts_on_the_pasted_frame_after_a_frame_goes_in_before_it`. Five planted defects were
  each caught (`planted.log`).
- **Defect class**: editor state kept by a frame's position instead of by the frame. Swept:
  - Covered: onion marks (be0003f47), frame undo histories, pan and paste targets, the frame
    delete and add records; film strip layouts and preview durations are rebuilt from the frames.
  - Uncovered: controller selections (`ControllerSelection.selected_animation`/`selected_frame`)
    are not adjusted when frames are inserted or removed; an animation delete's undo rebuilds its
    frames as new objects, so their own histories do not come back; the engine's
    `AnimatedSprite._surface_cache` is keyed `'<animation>_<frame>'` and is not cleared by an
    insert or delete (whether Bitmappy ever draws a stale entry is not verified).
