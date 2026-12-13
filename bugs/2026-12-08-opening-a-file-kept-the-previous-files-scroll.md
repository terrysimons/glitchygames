# Opening a File Kept the Previous File's Scroll

- **Status**: Resolved (2026-12-08; the owner's rule: opening a file, or making a new canvas,
  always starts at the top).
- **Found by**: the strip order item's review fixes, then the owner's call on load's scroll.

## What happened

Opening a file rebuilt the film strips at the previous file's scroll. At first the load kept the
offset as it was, so with the view scrolled to 2 a three-animation file showed one strip. A clamp
(the AI panel fix, bugs/2026-12-08-the-ai-panel-was-placed-over-scrolled-film-strips.md) kept the
slots filled, but the view still opened partway down. Measured in the running editor: a, b, c and d
open, scrolled to c and d, c clicked; opening p, q, r and s showed r and s while p was selected and
on the canvas.

## Root cause

One rebuild for two different events. Opening a file, a delete and an undo or redo all rebuilt
through `FilmStripCoordinator.on_sprite_loaded`, which keeps the scroll (right for a delete, wrong
for a new file).

## Test gap

The load test asserted the clamp's offset, not what a newly opened file should show, and no test
checked that the selected animation is on screen after a load.

## Fix and tests

- New `FilmStripCoordinator.on_file_opened`: the scroll goes to the top, then the strips are
  rebuilt. The canvas's load (`AnimatedCanvasSprite._update_ui_components`, the one path every file
  open takes: the file dialog, a drop, the user files, the AI's result) calls it. Delete and history
  still call `on_sprite_loaded`, which keeps the scroll as far as the strips fill the slots.
- `test_opening_a_file_while_scrolled_shows_it_from_the_top` (test_bitmappy_film_strip_operations.py,
  rewritten from the clamp test to the owner's rule) failed before the fix (offset 1, not 0).
- The invariant `TestTheSelectedAnimationIsAlwaysShown` (test_bitmappy_film_strip_coordinator.py):
  `open-a-file-scrolled-to-the-bottom` failed before the fix and fails with the fix planted out.

## A new canvas: the same rule (fixed the same day, the Ledger's ruling)

A new canvas (`on_new_file_event`) kept the scroll too: scrolled to 2, the new 8x8 canvas's one
strip was not shown at all (measured: offset 2, no strip visible). `clear_film_strips_for_new_canvas`
rebuilt the strips without touching the offset. It now sets the offset to 0 first, as
`on_file_opened` does. The invariant's `new-canvas` cases (scrolled to the bottom) failed before the
fix.
