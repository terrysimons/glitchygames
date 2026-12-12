# Redo of an Inserted Animation Put It Last

- **Status**: Resolved (2026-12-07, the Bitmappy real-sprite tests item; found in batch 1, fixed
  after the coordinator's ruling: saved files keep their content).
- **Found by**: the conservation test `TestTheStripsFollowTheSpritesOrder`
  (src/apps/bitmappy/tests/test_bitmappy_film_strip_coordinator.py), while triaging
  bugs/2026-12-07-renaming-an-animation-moved-its-film-strip-to-the-end-of-the-order.md.

## What happens

With walk, run and jump open, inserting an animation after walk (the strip tab's insert,
`add_new_animation(insert_after_index=0)`) gives walk, strip_4, run, jump. Undo gives walk, run,
jump. Redo gives walk, run, jump, strip_4: the animation comes back last, in the sprite itself,
so the strips, the screen and the saved file all take the new order.

Evidence (the real editor, a probe printing the sprite's animation order after each step):

```text
add       ['walk', 'strip_4', 'run', 'jump']
add undo  ['walk', 'run', 'jump']
add redo  ['walk', 'run', 'jump', 'strip_4']
```

No frame is lost; only the order changes.

## Root cause

`FilmStripCoordinator._add_and_select_new_animation` records the add with
`add_animation_added(name, animation_data)`, and that data has no position.
`AnimationAddCommand._insert_animation` (history/commands.py) appends the frames
(`animations.setdefault(name, []).extend(...)`). The delete's undo puts an animation back in its
place only because `AnimationDeleteCommand` records `position` and calls
`restore_animation_settings` itself.

## Test gap

The add tests check the order after the add, never after an undo and redo of an insert.

## Fix and tests

- `_add_and_select_new_animation` records the animation's `position` with the add, as the
  delete's capture does.
- `AnimationAddCommand._insert_animation` puts the frames back at a recorded position
  (`restore_animation_settings`) before it rebuilds the film strips. One path serves the insert's
  redo and the delete's undo; the delete's undo still restores the loop flag, frame interval and
  transitions itself. A command with no recorded position (older captures) appends, as before.
- Regression test, shown failing first: `test_redo_of_an_insert_puts_the_animation_back_in_its_place`
  (test_bitmappy_film_strip_coordinator.py). It inserts after walk, undoes and redoes, then checks
  the sprite's order and the order the saved file lists the animations in.
- Conservation invariant, extended: `TestTheStripsFollowTheSpritesOrder` saves the sprite after
  every step and checks that the strips, their sprites, the sprite and the saved file are in one
  order. It also checks that an undo gives back the order from before the action, and a redo the
  order after it. It failed on the insert's redo before the fix. With the position check planted
  out, both tests fail again.

## Defect class and sweep

- **Class**: a history step that puts an animation back without its place in the order.
- **Sweep** (the commands that put an animation back): `AnimationAddCommand` (the add's redo and
  the delete's undo): fixed. `AnimationRenameCommand` renames in place through the coordinator:
  covered (the invariant renames in the middle). Frame-level commands do not reorder animations.
