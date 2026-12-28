# Walks Over a Scene's Group Asked Every Sprite "Are You Still In It" Even When Nothing Left

- **Description**: `Scene.tick_sprites` (through `SpriteHandlerPlans.call_on_each_present`) looked
  each sprite up in `group.spritedict` as it was reached, and the dispatch walks
  (`Scene.sprites_not_removed`, `ui/menus.py`'s loops: `skipping_removed` with
  `membership_check`) asked every sprite twice (once to learn who was in the group at the start, once
  as each was reached), though in nearly every walk nothing leaves the group.
- **What was seen**: the owner's performance round (2026-12-28, "I want all fixes", "Build it too"):
  the plans/future-work.md row "a removal hook for skip-removed sprite walks" (a prototype:
  old loop 52.4 us at 1,000 sprites, the hook 53.9, the `spritedict` check 60.9, `has_internal()`
  75.6).
- **Status**: Fixed (a performance fix: results unchanged; `glitchygames verify`: 19 PASS).
- **Root Cause**: no way to know that nothing left, so every walk asked. Confirmed on the base by
  counting: 5 sprites, one `tick_sprites` call, 5 membership questions
  (`test_a_tick_walk_where_nothing_left_asks_the_group_nothing`: the sprites' `__hash__` counted,
  as each `in` hashes the sprite; `5 == 0` failed first).
- **Fix**: `glitchygames.sprite_calls.RemovalNotingGroup`, a `LayeredDirty` that overrides
  `remove_internal` and `add_internal` (every pygame removal and addition: `kill()`, `remove()`,
  `empty()`, `add()`) to append `(sprite, left)` to the log of each open walk
  (`begin_walk` / `end_walk`, closed in a `finally`; walks nest). A walk over it asks nothing
  while its log is empty; once anything has left or joined, it asks as before, so the rules hold
  exactly (removed skipped; removed and added back reached; added during the walk waits; a sprite
  not in the group at the start reached: for an item absent now, the log's first note of it says
  whether it was a member at the start, `left_since_the_walk_began`). Used by
  `call_on_each_present` (`present=` the group; `Scene.tick_sprites` passes the group) and the new
  `skipping_removed_from_group(items, group=)` (the dispatch walks: `Scene.sprites_not_removed`
  and the menus). A group that is not the engine's (a plain pygame group, any container) takes the
  old path: `spritedict` per sprite for `call_on_each_present`, `membership_check` for
  `skipping_removed`. `Scene` makes a `RemovalNotingGroup` when given none, and the games' and
  demos' scene constructors (which made their own `LayeredDirty` when given none) make the
  engine's. `skipping_removed` itself is unchanged (still used with a callback by
  `SceneManager.record_control_event`).
- **Limit**: none that a caller can break: `call_on_each_present` takes the group's own snapshot
  for any pygame group (`sprites=` is optional for one) and refuses a `sprites` with a
  `RemovalNotingGroup` (`ValueError`), so a foreign sprite cannot be walked by the fast path (the
  Ledger's review, 2026-12-28; first version trusted the caller's list). A container that is no
  group still needs `sprites=`. The asking and the noting walks are two loops on purpose (a
  shared loop with one more check per sprite was 6-7% slower than the base on a plain group);
  `skipping_removed_from_group` returns the old walk itself for a plain group.
- **Test gap**: no test said how a walk decides; they checked what was skipped. New:
  `TestRemovalNotingGroup`, `TestSkippingRemovedFromGroup`, `TestCallOnEachPresentOnAGroup`
  (tests/test_sprite_calls.py, with a foreign sprite refused by the engine group's walk and not called by a plain group's: each rule on the engine's group, a plain `LayeredDirty` and a
  plain `Group`, the question counts for both kinds, a walk closed after an early exit or a
  failing handler), `test_the_walk_keeps_its_semantics_on_the_engines_group_and_on_a_plain_one`
  and `test_the_scenes_default_group_is_the_engines_and_a_given_one_is_kept`
  (tests/scenes/test_scene.py). The existing tests are unchanged and pass.
- **Defect class**: a per-sprite membership question whose answer is "yes" except when something
  was removed. Sweep (`git grep`): covered: `Scene.tick_sprites`, `Scene.sprites_not_removed`
  (mouse, keyboard, drag and drop paths), every loop of `ui/menus.py`. Uncovered, by decision:
  `Scene` release paths (`sprite in self.all_sprites` at scene.py:5172, 5223, 5250, 6555, 6601) ask
  about the few sprites that took a press, per event, not per frame; `SceneManager.record_control_event`
  walks a handler list, not a group. Plain `LayeredDirty()` defaults of sprite and widget
  constructors (buttons, dialogs, sliders, `game_objects/`) are never a scene's walked group. The
  conservation invariant is the count test (a walk where nothing left asks nothing) on the
  engine's group and the equal-asks test on a plain one.
- **Also in this change** (the owner's review item): `tests/test_sprite_calls_ask_first.py`
  now has `call_on_each_present` in `SHARED_WAY`, so its `handler_name=` keyword is read like a
  positional name; `Scene.tick_sprites` writes the name as a literal (`'dt_tick'`, no longer
  through a module constant) so the scan reads it. Self-tests: three cases in
  `test_the_name_check_finds_a_misspelled_name`; plant: `handler_name='dt_tik'` in scene.py made
  `test_every_name_handed_to_the_shared_way_is_an_engine_sprite_method` fail with
  `scene.py:5028: 'dt_tik'`, and the file was put back.
- **Benchmark**: `test_benchmark_dispatch_walk_over_two_hundred_fifty_five_sprites` and
  `test_benchmark_scene_tick_sprites_over_two_hundred_fifty_five_sprites`
  (tests/benchmarks/test_benchmarks.py).

## Timing (alternating runs through the shared queue)

No queued run (the Ledger, 2026-12-28: the shared queue was clogged; the performance round measures
each fix against its baseline in its own holds). The numbers below are an indicative, unqueued run:
`/private/tmp/claude-501/s/879923648656/scratchpad/removal-hook/timing.py` (40 alternating runs per
side of 300 calls on 255 sprites with an empty `dt_tick`, A/B order rotated, 4 dropped from each
end by a rule fixed beforehand, median and range; the old bodies copied from the base). Load
average on the machine around the run: 14.8 / 17.3 / 20.7 (1, 5, 15 min, measured shortly after).

Indicative only (loaded machine, load average 30.6 / 22.7 / 21.3 at the end; not the owner's
quiet-machine method), final code:

| Walk (255 sprites) | Old | New, engine group | New, plain pygame group |
|---|---|---|---|
| Tick pass (`call_on_each_present`) | 14.91 us (14.23-15.31) | 12.96 us (12.35-13.29), 0.87x | 15.08 us (14.30-15.51), 1.01x |
| Dispatch walk (`skipping_removed*`) | 25.02 us (24.82-25.43) | 3.76 us (3.72-3.83), 0.15x | 25.13 us (24.93-25.71), 1.00x |
