# The Animation Order Was a Second List That Drifted From the Animations

- **Description**: `AnimatedSprite` kept the animations' order twice: the order of
  `animation_data` (the order a save writes) and `_animation_order`, a second list set only for a
  loaded file. Bitmappy's edits kept the first and only half-kept the second: adding an animation
  did not list it, a delete's undo or redo listed a name that was never in the list, an add's undo
  left its name listed, and positions differed after renames. `animation_order` (read for a sprite's
  first animation, by the film strip and canvas interface starts and by tooling) then named
  animations that were gone or missed ones that were there.
- **Status**: Fixed (2026-12-27, `fix/bitmappy-animation-bookkeeping`).
- **Priority**: Low. The saved file was never affected (it writes `animation_data`'s order).
- **Found by**: The undo triage (2026-12-16); `TestSeededRandomWalks` left the order out of what
  it compared until this was fixed.
- **Root Cause**: Two lists of one fact. `_animation_order` was a hand-kept copy of the order of
  `_animations`, updated by `rename_animation`, `forget_animation_settings` and
  `restore_animation_settings` but not by `add_animation`, by the `animation_data` setter, or by
  Bitmappy's own film strip code, which replaced `animation_data` wholesale (an insert after a
  strip) and set `_animation_order` by hand in three places.
- **Test gap**: Nothing compared `animation_order` with `animation_data` after an editor action;
  the sprite-level tests checked the order only after the three methods that happened to keep it.
- **Fix**: One source of order. `AnimatedSprite.animation_order` reads `list(self._animations)`;
  `_animation_order`, `has_own_animation_order`, the compiled sprite's `animation_order` field and
  the loader's name list are gone, and so are the three places Bitmappy set it by hand and the
  dead fallback branches that read it. A repeated namespace in a file (one animation of two
  tables) was listed twice in the old order and is listed once now.
- **Tests**: `TestTheAnimationOrderIsTheSpritesAnimationsOrder` (`test_bitmappy_film_strip_undo_redo.py`)
  adds, renames and deletes in the real editor, on a new sprite and an opened file, and holds
  `animation_order == list(animation_data)` after each action and every undo and redo (fails
  on `main` for the opened file); the engine's `test_the_animation_order_is_the_animations_order_through_every_edit`
  and `test_a_repeated_namespace_is_listed_once` (`tests/sprites/test_animated_sprite.py`, both fail
  on `main`); `TestSeededRandomWalks` now compares the order with its model (4 of 14 walks fail on
  `main`, each right after an animation is added).
- **Defect class**: a fact kept as a hand-maintained copy. Swept: the other per-animation
  dictionaries and sets of `AnimatedSprite` (`_loop_flags`, `_animation_frame_intervals`,
  `_animations_without_frame_index`, `transition_data`) are keyed by name and are forgotten
  by `forget_animation_settings` and `remove_transitions_for_animation`, which a delete calls
  (covered); `CompiledSprite` held a third copy (`animation_order`), removed. The conservation
  invariant is the walk's per-step check.
- **Composes with**: `fix/undo-drops-a-failed-step` (#433, Bundle 7) copies `_animation_order`
  in `copy_animation_state` / `put_animation_state_back` and holds it in
  `AnimatedSpriteStateCopy.animation_order`. After both merge, those lines go: the copy already
  holds `animations` in order and `put_animation_state_back` refills `_animations` in that order.
