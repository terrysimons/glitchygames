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

- `FilmStripCoordinator.order_strips_as_the_sprite()` puts both dicts in the sprite's animation
  order, in place (`_order_keys_in_place`). The rename and the incremental strip add call it.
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
- Conservation invariant: `TestTheStripsFollowTheSpritesOrder` adds, renames and deletes in the
  middle of three animations, undoing and redoing each, and checks after every step that the
  strips, their sprites and the sprite's animations are in one order. It failed on the insert and
  on the delete's undo before their fixes. With the insert's ordering call planted out, it and
  the insert's controller test fail again.

## Defect class and sweep

- **Class**: a strip dict changed by adding a key, so its order is no longer the sprite's.
- **Sweep** (every write to `film_strips` / `film_strip_sprites` in Bitmappy's source):
  - `_create_single_film_strip`: covered. Its callers either rebuild every strip in the sprite's
    order (`_create_film_strips`) or now reorder after (`_add_single_film_strip`).
  - `_rename_in_film_strips_dict`: fixed (1).
  - `on_sprite_loaded`, `clear_film_strips_for_new_canvas` and the strip reset: covered. They
    clear the dicts and rebuild from the sprite.
  - `AnimationDeleteCommand.undo`: fixed (3). `AnimationAddCommand` and `AnimationRenameCommand`
    go through `on_sprite_loaded` and the coordinator's rename.
- **Related (separate class, fixed in its own file)**:
  bugs/2026-12-07-redo-of-an-inserted-animation-put-it-last.md. The redo of an inserted
  animation put it at the end of the sprite itself, and so of the saved file.
