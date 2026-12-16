# Pasting a Frame Left Its Film Strip Picture Stale

- **Description**: In Bitmappy, Ctrl+V pasted the copied pixels into the selected frame and the
  canvas, but the frame's thumbnail in its film strip kept the old picture until something else
  redrew it (a redo, selecting another frame and back).
- **Status**: Fixed (2026-12-16, `fix/new-animations-keep-their-frames`).
- **Priority**: Medium. The data was right (and saved right); the screen was wrong.
- **Found by**: the undo triage of 2026-12-16 (screen digests of the strip after paste, undo, redo).
- **Root Cause**: `FramePasteCommand._write_frame_data` set the frame's pixels and the canvas's,
  and marked the canvas dirty, but never told the film strips; a painted pixel does
  (`update_film_strips_for_pixel_update`). An undo and a redo drew the strips through other calls,
  so only the first paste was stale.
- **Test gap**: The paste tests read the frame's pixels, never the strip's picture on the screen.
- **Fix**: `_write_frame_data` calls `update_film_strips_for_pixel_update()`, the call a painted
  pixel makes, for the paste, its undo and its redo.
- **Tests**: `TestPastingAFrameRefreshesItsFilmStripPicture` (`test_bitmappy_film_strip_undo_redo.py`):
  the thumbnail right after Ctrl+V equals what the strip draws after a redraw; failed before the
  fix. `TestSeededRandomWalks` fails with the call taken out (seeds 4, 14, 19, 24).
- **Defect class**: a change to a frame's data that skips the places that show it. The walk
  compares the thumbnails on the screen after every step and its undo and redo, so any action
  that changes a frame without refreshing its strip is caught.
