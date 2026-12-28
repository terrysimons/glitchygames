# A Film Strip the Editor Is Not on Lost Its Own Animation and Its Tabs

- **Description**: In Bitmappy, after adding an animation, the first strip had no delete tab
  (it was built while there was only one animation, and nothing built it again), and the
  selection code could blank a strip's own animation (`current_animation = ''`), which also
  built that strip no tabs. Undoing or clicking the strip put them back.
- **Status**: Fixed (2026-12-28, `fix/bitmappy-every-strip-keeps-its-animation`).
- **Priority**: Low. A missing button; no data affected.
- **Found by**: `TestSeededRandomWalks`, then the dedicated test below (the walk fails on every
  seed with the fix taken out: 10 of 14 cases, "renamed_still has no delete tab").
- **Root Cause**: Two causes of one defect class, a strip's tabs and name depending on state
  that changed under it. (1) `_add_single_film_strip` built only the new strip's tabs, so the
  other strips kept the tabs of the one-animation sprite (no delete tab). (2)
  `_update_film_strip_selection` and `switch_to_film_strip` wrote `''` to a deselected strip's
  `current_animation`: the widget's `current_animation` was both the strip's own name and the
  selection flag (the selection flag is `is_selected`).
- **Test gap**: No test checked every strip's tabs and animation after an action that changes
  the strip count or the selection; the walk's model did not look at them.
- **Fix**: A deselected strip keeps its own animation (`is_selected` and `selected_frame` carry
  the selection); adding an animation builds every strip's tabs again.
- **Tests**: `TestEveryStripKeepsItsOwnAnimation` (`test_bitmappy_undo_redo_expected_behavior.py`):
  after an add, an undo, a redo, a delete, the delete's undo and redo, and a load, every strip
  names its own animation and, with several animations, has its delete tab; the add case failed
  before the fix ("strip_1 has no delete tab"). The seeded walk checks the same after every move
  (10 of 14 cases failed before the fix); seed 1588376861 is saved. Two tests that pinned the
  old blank name (`test_switch_moves_the_selection`,
  `test_a_delete_elsewhere_leaves_the_strips_counters_as_they_were`) now pin the strip's own name.
- **Defect class**: a strip's own state (name, tabs) held in a field another job also writes, or
  built once from state that later changes. Sweep: `current_animation = ''` is now written only
  by `FilmStripWidget` for a sprite with no animations; every other widget write sets a real
  animation. Strip tabs are built again by load, refresh, delete, undo and (now) add (covered);
  rename keeps the name (covered by the walk's rename step).
