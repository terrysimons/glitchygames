# A Deleted Animation's Onion Marks Went to the Next Animation of Its Name

- **Description**: In Bitmappy, deleting an animation left its onion skinning marks, which are
  kept by animation name. A new animation (named from the first unused `strip_N`) or a renamed
  one that took the name then showed them. The undo of an add did the same.
- **Status**: Fixed (2026-12-27, `fix/bitmappy-animation-bookkeeping`).
- **Priority**: Low. Wrong onion layers on a new animation, nothing saved.
- **Found by**: The review of the rename fix (2026-12-16).
- **Root Cause**: `OnionSkinningManager` keeps `onion_skinning_enabled`, `_hand_marked` and
  `_frames_seen` by animation name; the delete, and the undo of an add, removed the animation
  from the sprite and never from the manager. A probe on `main`: delete a marked `strip_2`, add
  an animation, and `is_frame_onion_skinned('strip_2', 0)` is True.
- **Test gap**: The rename fix tested that marks follow a rename, none that a removal takes them.
- **Fix**: `OnionSkinningManager.take_animation_marks` and `put_animation_marks_back`. The delete
  (`FilmStripCoordinator._capture_animation_deletion_for_undo`) takes the marks into the undo
  record; `AnimationAddCommand` (which the delete's undo and redo and the add's undo and redo all
  run through) takes them when it removes the animation and gives them back when it puts it back.
- **Tests**: `TestDeletingAnimationsAndTheirOnionSkinningMarks` (`test_bitmappy_film_strip_undo_redo.py`),
  in the real editor: the next animation of the name, and one renamed to it, are not marked; a
  delete's undo gives the marks back and its redo takes them again; an add's undo takes them and its
  redo gives them back; an add's undo leaves none for the next of its name (all fail on `main`).
  `TestSeededRandomWalks` also holds `OnionSkinningManager.animations_kept()` inside the model's
  animation names after every step.
- **Defect class**: state kept by an animation's name that outlives the animation. Swept by
  reading what the editor keeps by name (see
  bugs/2026-12-16-a-renamed-animation-left-its-name-keyed-state-behind.md): the strips are rebuilt
  on every delete and undo (covered); undo stacks are by frame object, not name (covered); the
  controllers' selections are carried across a strip rebuild by name (`_preserved_controller_selections`)
  and were not probed for a deleted animation (uncovered); the copied frame's `animation` entry
  is the existing to-do row.
- **Composes with**: `fix/undo-drops-a-failed-step` (#433) restores the whole manager
  (`capture_state`) when a step fails; the marks taken here are inside what it captures.
