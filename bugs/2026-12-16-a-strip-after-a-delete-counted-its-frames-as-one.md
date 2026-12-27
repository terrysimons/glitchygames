# A Film Strip After a Delete Counted Its Frames as One

- **Description**: In Bitmappy, after deleting an animation (the delete selects the first
  animation), the film strips of the other animations showed their frame counters as "1/1", "2/1"
  instead of "1/2", "2/2". Undoing the delete redrew them right.
- **Status**: Fixed (2026-12-16, `fix/new-animations-keep-their-frames`).
- **Priority**: Low. A wrong number on screen; no data affected.
- **Found by**: `TestSeededRandomWalks` (seed 15), while it was being written.
- **Root Cause**: The counter's total was read from `widget.current_animation`, which
  `_update_film_strip_selection` blanks for every strip but the selected one; with no current
  animation the total fell back to 1. The widget's `current_animation` is both the strip's own
  name and the selection flag.
- **Test gap**: No test read the counters of a strip the editor was not on after an action that
  moves the selection.
- **Fix**: `FilmStripRendering._render_frame_number` counts the animation of the thumbnail it
  draws (the name was already passed to the thumbnail call).
- **Tests**: `TestAnUnselectedStripShowsItsOwnFrameCount` (`test_bitmappy_film_strip_undo_redo.py`):
  after the delete, the strip's thumbnails are drawn with "1/2" and "2/2"; failed before the fix
  ("1/1", "2/1"). The walk's counter check (the text drawn on each thumbnail against the model's frame count) does not catch it: it needs a redraw right after a strip is blanked, which a walk reaches rarely (0 of 60 seeds with the fix taken out), so the dedicated test is the guard.
- **Defect class**: the widget's `current_animation` doing two jobs. The blank strip also loses its
  tabs (no add-frame, add-animation or delete tab until clicked): not fixed, a to-do in
  plans/future-work.md (the fix is to keep the selection in a field of its own).
