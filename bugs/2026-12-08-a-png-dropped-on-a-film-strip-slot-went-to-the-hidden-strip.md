# A PNG Dropped on a Film Strip Slot Went to the Hidden Strip

- **Status**: Resolved (2026-12-08, the Bitmappy strip order item, review fix round 1).
- **Found by**: the strip order work (review item I2). Sweeping the strip dicts' readers turned
  up two hit tests that take the first strip whose rect holds the point.

## What happened

Bitmappy's editor shows two film strips at a time and hides the rest. A hidden strip keeps the
rect it had when it was last shown (or where it was made). With first, second and third open and
the view scrolled down one, first is hidden at the top slot's rect, and second is shown there.

- A PNG dropped on the top slot replaced first's frame instead of second's. The drop handler
  (`FileIOManager._try_film_strip_drop`) asks each strip in turn, and
  `FilmStripSprite.on_drop_file_event` checked only the rect, not `visible`. The picture went to
  a strip the player could not see, and second, the one shown, was unchanged. Since the strip
  dicts' order no longer means anything (the I2 fix), which strip won depended on the edit
  history.
- `FilmStripCoordinator.is_mouse_in_film_strip_area` counted a hidden strip's rect. With four
  animations the fourth strip is hidden below the two slots, where nothing is drawn: a click
  there started a film strip drag.

## Root cause

Hidden strips took input: two hit tests were not gated on `visible`, while the strip sprite's
own click, right-click and motion handlers were.

## Test gap

The drop tests used one strip, always shown. Nothing dropped onto a slot after a scroll, and no
test of the strip area had a hidden strip.

## Fix and tests

- `FilmStripSprite.on_drop_file_event` and `is_mouse_in_film_strip_area` skip a strip that is
  not visible.
- Regression tests, both shown failing before the fix:
  - `test_a_png_dropped_on_a_slot_goes_to_the_strip_shown_there`
    (test_bitmappy_film_strip_drop_png.py; running editor, read off the screen). Before the fix,
    second's frame stayed `(30, 160, 40)`.
  - `test_a_hidden_strip_is_not_the_film_strip_area` (test_bitmappy_event_handlers.py). Before
    the fix, it returned True.

## Defect class and sweep

- **Class**: a hidden film strip takes input.
- **Sweep** (every input path to a film strip sprite in Bitmappy's source):
  - `FilmStripSprite.on_left_mouse_button_down_event`, `on_right_mouse_button_up_event` and
    `on_mouse_motion_event`: covered (already gated on `visible`).
  - The editor's mouse-up pass to sprites (`editor.py`, `sprite.visible and ...`): covered.
  - `on_drop_file_event`: fixed.
  - `is_mouse_in_film_strip_area`: fixed.
- **Not added**: one invariant over every handler (a hidden strip under the point handles
  nothing). It is listed for the owner rather than built here.
