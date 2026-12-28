# Scene.update Asked Every Sprite the Same Class Questions Every Frame

- **Description**: `Scene.update` made three passes over `all_sprites`. The first asked each
  sprite for `update_nested_sprites` by name (`call_sprite_handler`: `getattr`, `callable`, call)
  and the second ran an ABC `isinstance(sprite, AnimatedSprite)` per sprite, every frame. Both
  answers depend only on the sprite's class.
- **What was seen**: the owner's inter-frame tick audit (2026-12-28, item 6): about 0.17 us per
  sprite, 19% of a Mr. Muncher frame (255 sprites).
- **Status**: Fixed (a performance fix: results unchanged).
- **Root Cause**: no per-class decision. Confirmed on the base by counting: 5 sprites with
  `SpriteInterface`'s empty `update_nested_sprites`, 3 updates, `call_sprite_handler` called 15
  times (`test_sprites_with_the_empty_default_are_not_asked_each_frame`).
- **Fix**: `sprite_calls.SpriteHandlerPlans` (the shared ask-first path, the ask decided once per
  class). `handler_for_sprite(sprite, name)` returns the handler to call or None: called directly
  (the class defines it), passed over (the class has none, or only the engine's empty default,
  `SpriteInterface.update_nested_sprites`, unless the instance's own `__dict__` has one) or asked
  by name (a class answering lookups itself with `__getattr__`/`__getattribute__`).
  `is_kind_of(sprite, kind)` is the per-class `isinstance`. A scene keeps its own instance
  (`Scene._sprite_handler_plans`, not module state: the process-state guard and several games in
  one process are untouched; a new scene decides again, so a class patched between tests is seen);
  a class is decided when first seen, so classes made at run time work. `Scene.update` calls
  through it, so the ask-first guard (tests/test_sprite_calls_ask_first.py) recognizes it: its
  `SHARED_WAY` names `handler_for_sprite`, so a misspelled hook name is found, and a planted direct
  `sprite.update_nested_sprites()` beside it is still found (self-test). The three passes and
  their order are unchanged (not fused); `call_sprite_handler`'s contract is unchanged. The same
  helper suits `Scene.dt_tick`'s pass (the sibling, its own item).
- **Behavior change** (accepted by the owner's Ledger, 2026-12-28): the nested-sprites pass now
  follows "removed means skipped", like the dispatch and tick walks: a hook that removes a later
  sprite from the group means that sprite's hook is not called that frame
  (`test_a_sprite_removed_by_an_earlier_hook_is_not_reached`). Stated in
  docs/architecture/event_system.md beside the other walks.
- **Typing**: the group is `LayeredDirty[Any]`, so its sprites are `Any`, and basedpyright types
  `type(x)` of an `Any` as `type[Unknown]` (confirmed with `reveal_type` on a probe), which it
  refuses as a dict key (`reportUnknownArgumentType`). `__class__` passes but is not the same
  thing (a test double may claim another class), so the animated pass names what it uses of a
  sprite (`_SpriteToUpdate`, a Protocol, one `cast` per frame) and keys on `type()`.
- **Limit**: a method assigned to a class after a scene has already decided it is not seen by
  that scene (an instance's own is). Nothing in the engine does it; a test patching a class
  does so before making its scene.
- **Test gap**: tests checked what `update` ended up calling, never what it asked. The new
  `TestSceneUpdateDecidesOncePerClass` (tests/scenes/test_scene_rendering.py) counts the asks
  (failed first); `TestSpriteHandlerPlans` (tests/test_sprite_calls.py) holds the helper; both hold order, run-time classes, instance methods, patched
  classes, `__getattr__` sprites and plain pygame sprites.
- **Defect class**: a per-sprite, per-frame lookup whose answer is a property of the class.
  Sweep: `Scene.dt_tick`'s pass (`call_sprite_handler(sprite, 'dt_tick', dt)`) asks every sprite
  every frame the same way: uncovered here, left for its own item. The lighting module's
  `isinstance(sprite, AnimatedSprite)` calls (lighting/ambient.py, materials.py, scene.py) run per
  lit sprite: uncovered.
- **Benchmark**: `test_benchmark_scene_update_over_two_hundred_fifty_five_sprites`
  (tests/benchmarks/test_benchmarks.py).

## Timing (alternating runs through the shared queue)

Method: `scene-update-caches/timing.py` (the builder's scratchpad), run through
`~/.claude/tools/gate_queue.py`: 40 alternating runs of 300 `update()` calls on 255 sprites (240
plain engine sprites, 15 with their own hook), the old `Scene.update` body (copied into the script)
against the current one; the 10% lowest and highest runs dropped (rule fixed beforehand), median
and range of the other 32.

| Code | old median (range) | new median (range) | new / old |
|---|---|---|---|
| dc9ffaf71 + 9783a0d43: `handler_for_sprite` called per sprite in each pass | 47.3 us (46.1-49.6) | 50.6 us (48.8-52.3) | 1.070 (slower) |
| a1878507f: the shared walk (`call_on_each_present`), inline per-class tables | PENDING: queued as "glitchygames scene-update-caches timing 2", behind another project's pass; output in the builder's scratchpad (`timing2.out`, prints the commit) | | |

The owner's audit prototype measured 0.34-0.37x; the first design lost to its own per-sprite call
into the plans (a call and two dict lookups cost about what the `getattr` and `isinstance` did),
which is what the tick pass found too (bugs/2026-12-28-tick-pass-asked-every-sprite-every-frame.md).
The second design takes the walk the tick pass built (one `methodcaller` for classes that define
the hook, an inline skip for classes with none, `kind_answers` read inline for the animated check).
One behavior change: a hook that removes a later sprite now skips it ("removed means skipped"), as
the tick pass does (`test_a_sprite_removed_by_an_earlier_hook_is_not_reached`).
