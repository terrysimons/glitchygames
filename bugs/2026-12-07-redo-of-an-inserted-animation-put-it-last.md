# Redo of an Inserted Animation Put It Last

- **Status**: Open (found 2026-12-07, the Bitmappy real-sprite tests item, batch 1). Not fixed:
  waiting for the owner's call.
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

## Options (for the owner)

- Recommended: record the insert's position with the add (as the delete does), and have
  `AnimationAddCommand` put the frames back there. Then add and delete restore order the same
  way, and the conservation test can also check the sprite's order across undo and redo.
- Alternative: leave the order to the user and document it. Not recommended: a redo should give
  back exactly what was undone.
