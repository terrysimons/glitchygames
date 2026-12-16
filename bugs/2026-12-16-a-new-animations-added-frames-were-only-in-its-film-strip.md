# A New Animation's Added Frames Were Only in Its Film Strip

- **Description**: In Bitmappy, make an animation with a film strip's add-animation tab (or rename
  one made that way), then click its add-frame tab. The strip shows the new frame and the canvas
  selects it, but the sprite has no such frame: the saved file lacks it, any later strip rebuild
  (deleting another animation) makes it vanish, and the undo of the add fails with "Frame index N
  out of range". A failed step stays the latest one (`UndoRedoManager.undo_latest_step` puts it
  back), so every later Ctrl+Z fails the same way and the history behind it cannot be reached.
- **Status**: Fixed (2026-12-16, `fix/new-animations-keep-their-frames`).
- **Priority**: High. Adding a frame to a new animation is the normal flow, and the frame (and the
  painting on it) was lost at save.
- **Found by**: the undo triage of 2026-12-16 (random walks over the real editor).
- **Root Cause**: `FilmStripCoordinator._add_and_select_new_animation` put the new frame in the
  sprite as one list and handed the strip a second literal list, `[animated_frame]`, to
  `_add_single_film_strip`; each strip's own sprite then held that list. A strip made for a loaded
  animation shares the sprite's list, and the strip's frame edits (`add_frame`, `_remove_frame`)
  work on its own sprite's list, so for a new animation they never reached the sprite. The list
  came from the Bitmappy refactor (#87, 2026-03-28), where the strip was built incrementally with
  the frame in hand; nothing in that change or since needs a copy.
- **Test gap**: The undo tests added frames only to loaded animations, or checked one add's state
  (the strip's count) rather than the sprite, the saved file and the undo history.
- **Fix**: `_add_single_film_strip(anim_name)` reads the sprite's own list itself: it is no longer
  handed one, so a second list cannot be passed. Swept: building strips on load, undo and redo
  (`on_sprite_loaded`), drop, rename, paste and the AI prompt sprite all use the sprite's lists
  (`TestEveryFilmStripSharesItsSpritesFrames`).
- **Tests**: `TestANewAnimationsStripSharesTheSpritesFrames` and
  `TestEveryFilmStripSharesItsSpritesFrames` (`test_bitmappy_film_strip_undo_redo.py`, real
  editor), and the invariant `TestSeededRandomWalks`
  (`test_bitmappy_undo_redo_expected_behavior.py`): after random steps, every undo and redo gives
  back the sprite, each strip's frames (and that they are the sprite's list), the saved file, the
  canvas and the thumbnails on the screen. The first failed before the fix (frame count 1 against
  2, the saved file, the undo), and the walk fails with the fix taken out (seeds 0 and 2, 3, 5).
- **Defect class**: one thing kept in two places. Swept for siblings: the strips' `current_animation`
  doing two jobs (name and selection flag) is the same class
  (bugs/2026-12-16-a-strip-after-a-delete-counted-its-frames-as-one.md, and to-dos in
  plans/future-work.md for the tabs); `_animation_order` against `animation_data` is another
  (to-do). The walk compares the first two classes' visible effects.
- **Not changed**: a step that fails stays the latest, blocking the history behind it. Only a
  defect makes a step fail today; whether a failed step should be dropped is the owner's call
  (to-do in plans/future-work.md).
