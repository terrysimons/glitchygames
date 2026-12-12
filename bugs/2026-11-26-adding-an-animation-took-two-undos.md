# Adding an Animation Took Two Undos

- **Description**: In Bitmappy, after adding an animation, the first Ctrl+Z only moved the
  selection back and a second removed the animation. Deleting an animation was the same: the first
  Ctrl+Z did nothing visible, the second brought the animation back. The editor also started with
  one undo step that did nothing visible (its first selection). Found while rewriting
  `FilmStripCoordinator`'s tests to drive the real editor; confirmed by the owner's triage request.
- **Status**: Fixed (2026-11-26, `feature/mascot-demo`).
- **Priority**: Medium. Every add or delete of an animation left a step that undid nothing.
- **Root Cause**: The canvas records a frame selection as an undo step unless something says the
  selection is part of an action. It read `_creating_frame` and `_creating_animation` from the
  editor with `getattr` (`animated_canvas.py`, `_should_track_frame_selection`). Since #87
  (4bdc966c6) moved adding and deleting animations into `FilmStripCoordinator`, the coordinator
  set those flags on itself; the editor never had them, so the selection was recorded. Adding a
  frame worked because `film_strip_events.py` still set the flag on the editor, and the undo
  manager collapsed a frame add followed by its selection. The delete's re-selection and the
  start-up selection had no guard at all.
- **Evidence**: Instrumented during an add: `coordinator._creating_frame=True`,
  `editor._creating_frame=None`, so the selection was tracked. Undo steps per action in the real
  editor: add animation 2, delete animation 2, start-up 1, add frame 1, delete frame 1, rename 1,
  click a frame 1. Probes and logs: `.ledger/triage-tools/add-animation-undo/` (not in git).
- **Fix**: One typed mechanism. `BitmapEditorScene.selection_not_recorded()` (a context manager,
  in `EditorContext`) sets `selection_recording_paused`, which the canvas reads; adding, deleting
  and renaming an animation, adding and deleting a frame, and the start-up selection run inside
  it. When the outermost block ends, the one step the action pushed is wrapped in a
  `SelectionRestoringCommand` holding the selection before and after the action, so one undo
  reverses the action and restores the selection, and one redo repeats it. The coordinator's
  `_creating_*` attributes and the canvas's `getattr` reads are gone, and so is the undo
  manager's frame create/select collapse (`_optimize_frame_create_select_commands`), which only
  existed to drop the selection adding a frame used to push.
- **Found with it, fixed**: undoing a frame selection moved the canvas but left the editor's
  selected frame behind (it now goes through `FilmStripCoordinator.select_frame_without_an_undo_step`,
  as every selection by undo or redo does); redoing an added animation, or undoing a deleted one,
  restored the animation without a film strip (`AnimationAddCommand` now rebuilds the strips, as
  the delete did); renaming an animation left the canvas showing the old name, and its redo then
  pushed a selection step (the canvas now follows the rename).
- **Sibling, fixed (2026-11-27)**: a picture dropped on a film strip was not one undo step. Off
  the frames it added a frame with no undo step for the add and selected it with a selection step,
  so Ctrl+Z moved the selection and left the frame; on a frame's thumbnail it replaced the frame
  with no undo step at all (`FilmStripSprite._insert_image_as_new_frame` and
  `_replace_frame_with_image`, reproduced in the real editor: 1 step, a selection, and 0 steps).
  The insert now goes through the frame tab's own insert-and-select step
  (`FilmStripEventHandler.insert_frame_as_one_undo_step`, inside `selection_not_recorded`), and
  the replace is a `FramePasteCommand` on that frame's own undo stack, as paste and paint are
  (BUGS.md #151). A file dropped on the canvas is a load, which starts a new undo history on
  purpose (BUGS.md #150), and is unchanged.
- **Test gap**: The canvas's guard was tested with flags set on a mock editor, so the test never
  saw the writer set them on another object; the coordinator tests found the newest command of a
  type anywhere on the stack, not the top; no test checked that one action and one Ctrl+Z return
  the editor to where it was. Regression tests (seen failing before the fix):
  `src/apps/bitmappy/tests/test_bitmappy_film_strip_undo_redo.py::TestOneFilmStripActionIsOneUndoStep`
  (the real editor through posted clicks, drops and Ctrl+Z / Ctrl+Y, for add and delete animation,
  add and delete frame, rename, a frame click, and a picture dropped on the strip and on the
  selected frame's thumbnail, plus start-up with nothing to undo; the state compared includes
  every frame's pixels).
- **Defect class**: state handed between objects by name, read with `getattr`, so a write to the
  wrong object passes every type check. Swept: every selection an action makes now goes through
  the typed pause, picture drops included. Not covered: game controllers have no add or delete
  actions.
