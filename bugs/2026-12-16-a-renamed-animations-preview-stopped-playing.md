# A Renamed Animation's Film Strip Preview Stopped Playing

- **Description**: In Bitmappy, after an animation is renamed, the preview in its film strip
  stays on the first frame: it has no timing under the new name, so it never advances.
- **Status**: Fixed (2026-12-16, `fix/new-animations-keep-their-frames`).
- **Priority**: Low. A still preview; nothing saved is wrong.
- **Found by**: `TestSeededRandomWalks`, once it compared each strip's preview durations to its
  model (every seed that renamed an animation failed).
- **Root Cause**: A strip keeps its preview timing (`preview_animation_times`,
  `preview_animation_speeds`, `preview_frame_durations`) by animation name. The rename moved the
  strip's sprite and widget to the new name (`_rename_film_strip_widget_internals`) but not the
  timing, so `get_current_preview_frame` found nothing under the new name and returned frame 0.
  A probe after 60 idle frames: the timing held only the old name.
- **Test gap**: No test read a strip's preview timing after a rename.
- **Fix**: `_rename_film_strip_widget_internals` initializes the strip's previews after the sprite's
  rename. The preview of the renamed animation restarts at its first frame.
- **Tests**: `TestARenamedAnimationsPreviewKeepsPlaying` (`test_bitmappy_film_strip_undo_redo.py`):
  failed before the fix with a `KeyError` on the new name; the rename's undo also checked.
  `TestSeededRandomWalks` fails with the fix taken out (seeds 1 to 8, 10 to 14 and more of 0 to 59).
- **Defect class**: state keyed by a name that a rename does not follow. Swept (not by a test):
  the strip's other name-keyed fields are `film_strips`, `film_strip_sprites` and the sprite's
  per-animation settings, which the rename already moves. Not covered: `_animation_order` (to-do
  in plans/future-work.md).
- **Also**: the rename also called `update_film_strips_for_animated_sprite_update`, which the
  rename's own layout update and `_mark_all_film_strips_dirty` make redundant. With the call
  removed, the walk (checking the screen in the frame of each rename, 100 seeds) and the whole
  Bitmappy suite pass, so it was removed.
