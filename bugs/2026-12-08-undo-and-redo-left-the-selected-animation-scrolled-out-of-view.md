# Undo and Redo Left the Selected Animation Scrolled out of View

- **Status**: Resolved (2026-12-08; the owner said yes).
- **Found by**: the sweep for the inserted-animation scroll bug
  (bugs/2026-12-08-an-inserted-animation-was-selected-but-scrolled-out-of-view.md).

## What happened

An undo or redo that brings an animation back, or takes one away, selects an animation but left
the view where it was. Measured in the running editor with a, b, c and d (two slots):

| Steps | Selected | Slots showed |
|---|---|---|
| click b, insert after b, undo, scroll back to the top, redo | the new animation | a, b |
| scroll to the bottom, click c, delete c, undo | c | a, b |
| click b, delete b, undo, scroll to the bottom, redo | a | c, d |
| scroll to the bottom, click c, insert after c, scroll to the top, undo | c | a, b |

## Root cause

The history steps rebuild the strips through `on_sprite_loaded` and the editor then corrects the
canvas (`_synchronize_canvas_state_after_undo`), but nothing scrolled the view to the animation
the step selected. The film strip actions themselves (add, insert, delete) scroll; their undo and
redo did not.

## Test gap

The history tests checked the order and that the slots stay filled, never that the selected
animation is shown.

## Fix and tests

- `BitmapEditorScene.handle_undo` and `handle_redo` share one after-step,
  `_after_a_history_step`: correct the canvas, then `scroll_to_current_animation()`, then redraw.
  Every undo and redo scrolls the canvas's animation into view (a paint's undo too: its animation
  is the one on the canvas).
- The invariant `TestTheSelectedAnimationIsAlwaysShown` (test_bitmappy_film_strip_coordinator.py)
  covers undo and redo of an insert and of a delete, with and without a scroll between. Six of its
  cases failed before the fix, and fail with the fix planted out.
- The deepest-scroll history test was split: `test_undoing_an_append_at_the_deepest_scroll_keeps_both_slots_filled`
  (the selection stays shown, so only the clamp keeps the second slot full) and
  `test_redoing_a_delete_while_scrolled_keeps_both_slots_filled`.
