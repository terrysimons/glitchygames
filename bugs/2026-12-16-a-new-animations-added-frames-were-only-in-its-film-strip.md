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
- **Fix**: `_create_single_film_strip` no longer takes the frame list: it reads the sprite's own list
  for the animation by name, so no caller can hand a strip a second list. (A strip still has its own
  small `AnimatedSprite` and dict, holding the sprite's list objects; assigning a new list into one
  of those dicts would bring the bug back, which the walk and the sweep test below would catch.)
  The copy came from #87 (2026-03-28), which passed a literal `[frame]`; nothing recorded a reason.
- **Tests** (the first three failed before the fix):
  - `TestANewAnimationsStripSharesTheSpritesFrames` (`test_bitmappy_film_strip_undo_redo.py`, real
    editor): a frame added to a created or renamed animation is in the sprite, the strip's list is
    the sprite's, and the saved file has it; the undo takes it out and every older step is still
    reachable.
  - `TestSeededRandomWalks`: with a new animation's strip given a copy (planted), it fails on
    seeds 0, 1, 2, 5, 6, 7, 8, 10, 11, 15 and more of 0 to 59.
  - `TestEveryFilmStripSharesItsSpritesFrames`: after a load, a dropped picture, an added or a renamed
    animation, and the undo and redo, each strip holds the sprite's own list.
  Load, Load dialog, AI results and controllers are not in the walk; the sweep test covers the
  load and a dropped picture, and a code search found no other place that builds a strip.
- **Defect class**: one thing kept in two places. Related, not fixed here (to-dos in
  plans/future-work.md): the strips' `current_animation` doing two jobs (name and selection flag),
  and `_animation_order` kept apart from `animation_data`.
- **Not changed**: a step that fails stays the latest, blocking the history behind it. Only a
  defect makes a step fail today; whether a failed step should be dropped is the owner's call
  (to-do in plans/future-work.md). Done 2026-12-27: bugs/2026-12-27-a-failed-undo-step-blocked-the-history-behind-it.md.
