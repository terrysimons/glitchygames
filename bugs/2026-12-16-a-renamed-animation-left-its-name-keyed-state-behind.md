# A Renamed Animation Left Its Preview, Onion Marks and Controller Selection Behind

- **Description**: In Bitmappy, after an animation is renamed, the preview in its film strip
  stays on the first frame (no timing under the new name), its onion marks are lost (undo brings
  them back, redo loses them) and a controller's selection still names the old animation, so the
  pad's A press finds no strip.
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
- **Fix**: one place moves what the editor keeps under an animation's name,
  `FilmStripCoordinator._move_name_keyed_state`, called from the rename's path
  (`on_animation_rename`), which the rename, its undo and its redo all use. It moves the strip's
  preview timing as it is (a playing preview keeps its place, instead of restarting), the onion
  marks, the controllers' selections and navigation history, and what the mouse is over on the
  strip. The first fix initialized the previews again, which restarted the renamed preview and left
  the rest of the list behind (found by the round 2 review).
- **Tests**: `TestARenameMovesWhatIsKeptUnderTheName` (`test_bitmappy_film_strip_undo_redo.py`), in
  the real editor, each after the rename, its undo and its redo: a playing preview keeps its place
  and its timing under the new name only; an onion mark stays on its frame; a controller's
  selection follows and its A press shows the frame. Four of the five failed before the fix (the
  selection after the rename's undo passed, since the undo goes back to the old name). Narrow
  tests per piece sit with each class's own tests. `TestSeededRandomWalks` fails with the first
  fix taken out (seeds 1 to 8, 10 to 14 and more of 0 to 59); it does not model onion marks or
  selections.
- **Defect class**: state keyed by a name that a rename does not follow. Swept by reading every
  dict, set, tuple and attribute that holds an animation name (2026-12-16):
  - moved: `editor.film_strips`, `editor.film_strip_sprites`, the editor's `selected_animation`,
    the canvas's current animation, the sprite's per-animation settings (in `rename_animation`),
    the strip's `preview_animation_times`, `preview_animation_speeds`, `preview_frame_durations`,
    its `hovered_animation`, `hovered_preview`, `hovered_frame`, `hovered_removal_button`, the
    onion manager's marks, hand marks and seen frames, each controller's selection and its
    navigation history;
  - rebuilt from the sprite, so not moved: the strip's `frame_layouts`, `animation_layouts`,
    `preview_rects`, `removal_button_layouts` (the layout update after the rename),
    `film_strip_controller_selections` (rebuilt from the controllers' selections on the next
    update), `_preserved_controller_selections` (kept only around a strip rebuild);
  - by frame object, so no name: the undo stacks of a frame (`_frame_key`), the controllers'
    frame follow;
  - undo entries: hold names, consistent because undo is one timeline (the rename's undo runs
    before the older entries); not rewritten;
  - not moved, to-do: the copied frame's `animation` entry (`_frame_clipboard`), which nothing
    reads, and `_animation_order` (both in plans/future-work.md);
  - debug only: the editor's `_last_debug_controller_animation` and `_last_debug_keyboard_animation`.
  Not swept by a test: the rebuilt layouts and the debug fields.
- **Also**: the rename also called `update_film_strips_for_animated_sprite_update`, which the
  rename's own layout update and `_mark_all_film_strips_dirty` make redundant. With the call
  removed, the walk (checking the screen in the frame of each rename, 100 seeds) and the whole
  Bitmappy suite pass, so it was removed.
