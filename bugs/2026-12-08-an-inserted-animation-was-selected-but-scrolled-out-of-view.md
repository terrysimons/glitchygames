# An Inserted Animation Was Selected but Scrolled out of View

- **Status**: Resolved (2026-12-08; the owner said yes to the fix).
- **Found by**: reading the film strip slots off the screen during the strip order item's review
  fixes (`real_editor_support.animations_shown_in_slots`).

## What happened

A film strip's add tab inserts a new animation right after the strip's own animation. The editor
selected the new animation but always scrolled the view to the last strip. Measured in the
running editor with a, b, c and d open (two slots):

| Action | Slots showed | The new animation |
|---|---|---|
| insert after a, view at the top | c, d | second, not shown |
| insert after a, view scrolled to the bottom | c, d | second, not shown |
| insert after c, view at the top | new, d | fourth, shown, but the view jumped past c |

The player saw the canvas switch to a blank frame of an animation whose strip was nowhere on
screen.

## Root cause

Code that assumes a new animation is last. `_activate_new_animation` scrolled to
`len(animations) - max_visible_strips` ("Scroll to the new animation (last one)"). That held
before the insert existed and broke when the add tab began inserting after a strip.

## Test gap

The insert tests checked the sprite's order and the selection, never what the screen showed. The
scroll tests scrolled to a named animation and never added one.

## Fix and tests

- `_activate_new_animation` scrolls the new animation, now the canvas's current one, into view by
  its own index through `scroll_to_current_animation`. This is the one "scroll the selected strip
  into view" rule the delete also uses. Appending still ends at the bottom.
- Regression test: `TestANewAnimationIsShown.test_the_new_animation_is_drawn_in_a_slot`
  (test_bitmappy_film_strip_coordinator.py; running editor, read off the screen). Its cases are
  after a at the top, after a scrolled to the bottom, after c at the top, and at the end. The
  three insert cases failed before the fix (`['c', 'd']`, `['c', 'd']`, `['strip_5', 'd']`); the
  append case passed before and after.

## Defect class and sweep

- **Class**: code that assumes a new animation is last.
- **Sweep** (Bitmappy's source, every path that adds or brings back an animation):
  - `_add_and_select_new_animation`: covered. It inserts at `insert_after_index` and appends past
    the end.
  - `_activate_new_animation`: fixed.
  - `_add_single_film_strip`: covered. It places the new strip's widget by `len(film_strips)` at
    first, but the visibility pass right after moves every shown strip into its slot by the
    sprite's order. A hidden strip keeps the first place and takes no input.
  - The add tab (`handle_add_animation_tab_click`): covered. It passes the strip's index.
  - `AnimationAddCommand` (the insert's redo, the delete's undo): covered for the order. It puts
    the frames back at the recorded position
    (bugs/2026-12-07-redo-of-an-inserted-animation-put-it-last.md).
- **Related, not fixed (listed for the owner)**: after a history step that brings an animation
  back, the view does not follow the selection. Measured with a, b, c and d: insert after a, undo,
  scroll to the bottom, redo. The re-added animation is selected and on the canvas, but the slots
  show b and c. Undoing a delete with the view scrolled behaves the same. Same family (the scroll
  does not follow the selection after an add), different path (the history commands rebuild
  through `on_sprite_loaded` and never call `scroll_to_current_animation`).
