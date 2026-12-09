# The AI Panel Was Placed over Scrolled Film Strips

- **Status**: Resolved (2026-12-08, the Bitmappy strip order item, review fix round 2).
- **Found by**: re-review 1 of the strip order item. The fix-round-1 move made the coordinator
  place the AI panel after every strip rebuild and add, which exposed a placement rule that
  depended on the scroll.

## What happened

The AI panel goes 30 pixels below the second film strip. `editor_ai_panel_rect` took "the second
strip" to be the second animation's strip. That strip is in the second slot only when the view is
at the top. A hidden strip keeps its last rect, and a strip scrolled into the first slot is drawn
there. So the panel landed elsewhere:

| Four animations open, then | Panel top | Correct top |
|---|---|---|
| scrolled one, add an animation | 178 | 304 |
| scrolled two, delete one | 17 | 304 |
| scrolled two, load another sprite | 17 | 304 |

At 178 and 17 the panel covers the strips shown. The editor's mouse-up pass gives the panel the
clicks meant for the strips under it (editor.py, the debug text's mouse-up).

Before fix round 1 the panel was placed only at setup, after a canvas resize and on a new canvas,
always with the view at the top. That is why this did not show.

## Root cause

Layout keyed off an animation instead of a slot: the panel's place came from a particular
animation's strip, whose position depends on the scroll. The slots are the fixed layout.

## Test gap

The panel tests placed it with the view at the top only. No test scrolled and then added, deleted
or loaded.

## Fix and tests

- `FilmStripCoordinator.film_strip_slot_rects()` gives the slots in use, top first:
  - as many slots as strips can be shown, up to `max_visible_strips`;
  - their tops come from `_film_strip_slot_top`, which `update_film_strip_visibility` also
    uses (one slot geometry, `FILM_STRIP_SLOT_PITCH`);
  - neither the scroll nor the animation in a slot changes them.
- `ai_panel_rect` takes `strip_slot_rects`, and `editor_ai_panel_rect` passes the slots.
- Same subject: a load while scrolled kept the old offset. Loading three animations at offset two
  showed one strip. `on_sprite_loaded` now clamps the offset to the last one that fills the slots.
  The delete rebuilds through it, so the delete's own clamp (BUGS.md #170) moved there, and its
  reason still holds.
- Regression tests, shown failing before the fix:
  - `TestUpdateAiSpritePositionDuringTransition.test_the_box_stays_below_the_second_slot_whatever_the_scroll`
    in test_bitmappy_editor_scene.py. It is parametrized over add, delete and load at scroll 0, 1
    and 2, and checks that the panel stays where it is at the top and covers no shown strip.
    Before the fix, 5 of the 9 failed: add at 1, delete at 1 and 2, load at 1 and 2.
  - A load test in test_bitmappy_film_strip_operations.py (running editor, read off the screen).
    Before the fix, the offset stayed 2. Since the owner's rule that opening a file starts at the
    top it is `test_opening_a_file_while_scrolled_shows_it_from_the_top`
    (bugs/2026-12-08-opening-a-file-kept-the-previous-files-scroll.md).
  - The clamp that undo and redo rely on (they rebuild through `on_sprite_loaded`):
    `test_undoing_an_append_at_the_deepest_scroll_keeps_both_slots_filled` (same file; scrolled
    to the bottom on the last strip, append, undo: offset 2, both slots full) and the invariant's
    "no slot empty" check in `TestTheSelectedAnimationIsAlwaysShown`
    (test_bitmappy_film_strip_coordinator.py). With the clamp planted out (a scratch plugin
    restoring the offset after the rebuild), the first and the invariant's two
    `undo-an-append`/`undo-an-insert` cases on the last strip fail (`['d', None]`). The earlier
    deepest-scroll pair stopped deciding the clamp once undo and redo scrolled to their selection
    (review of the scroll follow-ups).

## Defect class and sweep

- **Class**: layout that keys off an animation (its strip, its index) instead of a slot.
- **Sweep** (Bitmappy's layout code):
  - The AI panel: fixed.
  - `update_film_strip_visibility`: covered. It places by slot, now through `_film_strip_slot_top`.
  - The scroll arrow: covered. It is placed from the canvas's top, not from a strip.
  - `_create_single_film_strip` (used by the rebuild and the add): uncovered but harmless today.
    - It places each new strip by the animation's index, less the scroll, at a pitch of 161
      (180 - 19). The slots' pitch is 126.
    - Every rebuild and add then calls `update_film_strip_visibility`, which moves the shown
      strips into their slots.
    - Only hidden strips keep the index-based place, and hidden strips take no input
      (bugs/2026-12-08-a-png-dropped-on-a-film-strip-slot-went-to-the-hidden-strip.md).
    - Listed for the owner: place new strips by slot too, or not at all.
  - `handle_film_strip_drag_scroll`: a drag of 100 pixels scrolls one strip, while a slot is 126.
    Not keyed off an animation; listed as an inconsistency for the owner.
  - The test helper `strip_slot_points` reads the shown strips with the view at the top.
