# Pasting a Frame Left Its Film Strip Picture and Preview Timing Stale

- **Description**: In Bitmappy, Ctrl+V pasted the copied pixels and duration into the selected
  frame and the canvas, but the frame's thumbnail in its film strip kept the old picture until
  something else redrew it (selecting another frame and back), and the strip's preview kept
  playing the frame at the old duration (a frame pasted from a 2.5 s frame played at 0.5 s).
  Nothing wrong was saved: the data was right; the screen and the preview were wrong.
- **Status**: Fixed (2026-12-16, `fix/new-animations-keep-their-frames`).
- **Priority**: Medium.
- **Found by**: the undo triage of 2026-12-16 (the picture), and the review of the fix (the
  preview timing).
- **Root Cause**: `FramePasteCommand._write_frame_data` set the frame's pixels and duration and
  the canvas's, and marked the canvas dirty, but never told the film strips. A painted pixel
  calls `update_film_strips_for_pixel_update`; a duration is read into the strip's
  `preview_frame_durations` only by initializing the previews. A paste, a dropped picture, and
  their undo and redo all write the frame through that one method, and no other action changes
  a duration.
- **Test gap**: The paste tests read the frame's pixels, never the strip's picture on the screen
  nor the preview's durations.
- **Fix**: `_write_frame_data` calls the coordinator's `update_film_strips_for_pasted_frame()`:
  it marks the strips dirty as a painted pixel does, and reads the durations again
  (`FilmStripAnimation.refresh_preview_frame_durations`, which initializing the previews uses too,
  so the previews' durations are set in one place and the previews do not restart).
- **Tests** (each failed before its fix, except where noted):
  - `TestPastingAFrameRefreshesItsFilmStripPicture` (`test_bitmappy_film_strip_undo_redo.py`, real
    editor): the thumbnail right after Ctrl+V equals what the strip draws after a redraw; the
    preview's durations after a paste, its undo and its redo.
  - `TestFramePasteCommand` (`test_bitmappy_history_commands.py`): the command tells the coordinator
    on its execute, its undo and its repeat. This fails when the call is skipped on undo.
  - `TestRefreshPreviewFrameDurations` (`test_bitmappy_film_strip_animation.py`).
  - `TestSeededRandomWalks`: holds the thumbnails (sampled at every pixel the model paints), the
    frame counters and the previews' durations to a model, in the frame of each paste, undo and
    redo (no idle frames) and after idle frames. Planted back in turn, it fails with: the paste's
    refresh removed (seeds 6, 11, 14, 23, 26, 29 of 0 to 59), the durations' refresh removed (6, 11, 23),
    the refresh skipped on undo (6, 11, 23), the paste not restoring the duration (6, 11, 23).
- **Defect class**: a change to a frame's data that skips a place that shows it. The walk covers
  the thumbnails, counters, preview durations, canvas, sprite, strips and saved file after every
  action, undo and redo; it does not cover onion marks or the preview's playing.
