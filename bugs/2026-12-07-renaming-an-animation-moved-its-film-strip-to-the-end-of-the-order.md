# Renaming an Animation Moved Its Film Strip to the End of the Order

- **Status**: Resolved (2026-12-07, the Bitmappy real-sprite tests item, batch 1).
- **Found by**: rebuilding `TestAnimationRename.test_rename_animation`
  (src/apps/bitmappy/tests/test_bitmappy_editor_scene.py) on the real editor. The Mock version
  had one animation, so the order could not change.

## What happened

The editor keeps its film strips in two dicts keyed by animation name (`film_strips`,
`film_strip_sprites`). Their order is read as the animations' order by controller navigation
(`multi_controller_next_animation` / `_previous_animation`), the controller's scrolling
(`_scroll_to_controller_animation`) and the panels' strip rects. The screen shows the strips in
the sprite's order (`update_film_strip_visibility` walks `animation_data`). Three actions put a
strip at the end of the dicts while the sprite kept it in its place:

1. **Renaming** an animation (`_rename_in_film_strips_dict` set the new key and deleted the old).
   With walk, run, jump open and run renamed to sprint, the strips read walk, jump, sprint. A
   controller's "next animation" from walk went to jump, skipping sprint, the strip shown right
   below walk. Jump was off screen and the view did not scroll to it.
2. **Inserting** an animation between others (the strip tab's insert, `add_new_animation(
   insert_after_index=...)`): `_add_single_film_strip` added the new strip last.
3. **Undoing a delete**: `AnimationDeleteCommand.undo` rebuilt the strips with the animation
   last, then put the animation back in its place in the sprite (`restore_animation_settings`),
   leaving the strips behind.

Nothing was lost: frames, names and the saved file were right. What went wrong was which strip
a controller moved to and where the view scrolled.

## Root cause

Two orders for one thing: the sprite's `animation_data` order (what the screen and the file use)
and the strip dicts' insertion order (what the controller code reads). Anything that added a key
to a strip dict, rather than rebuilding both from the sprite, broke their agreement.

## Test gap

The coordinator's rename tests renamed the last animation, which is already last in the dicts.
The insert tests checked the sprite's order only. The Mock-built rename test in
test_bitmappy_editor_scene.py had one animation. No test checked that the strip dicts follow the
sprite's order after an action.

## Fix and tests

- One order source (the owner, 2026-12-08, review item I2): every reader of the animations' order
  takes it from the sprite through `FilmStripCoordinator.animation_names_in_order()` (the strips
  shown, controller navigation and scrolling, the first animation a controller starts on, the
  panels' strip rects). The strip dicts are looked up by name only; their order means nothing, so
  an action that sets a strip key cannot move a strip. The first fix,
  `order_strips_as_the_sprite()` (which put both dicts back in the sprite's order after the rename
  and the incremental add), is removed: it guarded two known writers, and a new writer that forgot
  it would have brought the bug back.
- The delete's undo: `AnimationAddCommand` (which the undo runs) now puts the frames back at the
  recorded position before it rebuilds the strips, so they are built in order
  (bugs/2026-12-07-redo-of-an-inserted-animation-put-it-last.md). A first fix that reordered the
  strips after `restore_animation_settings` was replaced by this one shared path.
- Regression tests, each shown failing before the fix:
  - `TestOnAnimationRename.test_the_strips_keep_the_sprites_order_after_a_rename[walk|run|jump]`
    (test_bitmappy_film_strip_coordinator.py): the first and middle cases failed.
  - `test_next_animation_after_a_rename_goes_to_the_strip_shown_below` and
    `test_next_animation_after_an_insert_goes_to_the_inserted_strip`
    (test_bitmappy_film_strip_operations.py): next went to jump and run.
  - `TestAnimationRename.test_rename_animation` (test_bitmappy_editor_scene.py), rebuilt.
- Conservation invariant: `TestTheStripsFollowTheSpritesOrder` inserts after, renames and deletes
  the first, middle or last of three animations, undoing and redoing each, plus a chain of three
  actions undone and redone in turn. After every step it checks that each animation has its one
  strip, the strips are shown top to bottom in the sprite's order at every scroll offset, a
  controller's "next animation" walks that order, and the saved file lists it. Planted (a scratch
  pytest plugin, never in the tree): readers taking the dicts' order again fail all four of its
  order tests, and so does a plant where only the controllers read the dicts' order.

## Defect class and sweep

- **Class**: a second copy of the animations' order (the strip dicts' insertion order) read as
  the order, so any write that adds a key puts the copy out of step with the sprite.
- **Sweep of the readers** (2026-12-08, every iteration of `film_strips` / `film_strip_sprites`
  and every read of `animation_data` / `animations` in Bitmappy's source): every reader of the
  animations' order reads the sprite's, one source. Through `animation_names_in_order()`: the five
  controller readers (previous / next animation, the controller's scroll, the first animation a
  controller starts on, twice), the panels' strip rects, and the coordinator's strips-shown,
  initial-selection and navigation readers. Directly from `animation_data` (the same dict): the
  insert and the delete with their positions recorded for undo (film_strip_coordinator.py), and
  the add and delete tabs' index (film_strip_events.py). Every other strip-dict iteration marks
  or finds by name, where the order does not matter (debug logs list the keys). The hit tests (a
  file dropped on a strip, the mouse-in-strips check) took the first strip whose rect held the
  point, and a hidden strip keeps its last rect: a separate defect, fixed in
  bugs/2026-12-08-a-png-dropped-on-a-film-strip-slot-went-to-the-hidden-strip.md (hidden strips
  now take no input, so the order of the dicts does not decide a hit).
- **Sweep of the writers** (the first fix, kept for the record):
  - `_create_single_film_strip`: its callers either rebuild every strip in the sprite's order
    (`_create_film_strips`) or add one (`_add_single_film_strip`); the order no longer matters.
  - `_rename_in_film_strips_dict`: fixed (1); the renamed key goes last, which no longer matters.
  - `on_sprite_loaded`, `clear_film_strips_for_new_canvas` and the strip reset: covered. They
    clear the dicts and rebuild from the sprite.
  - `AnimationDeleteCommand.undo`: fixed (3). `AnimationAddCommand` and `AnimationRenameCommand`
    go through `on_sprite_loaded` and the coordinator's rename.
- **Related (separate class, fixed in its own file)**:
  bugs/2026-12-07-redo-of-an-inserted-animation-put-it-last.md. The redo of an inserted
  animation put it at the end of the sprite itself, and so of the saved file.
