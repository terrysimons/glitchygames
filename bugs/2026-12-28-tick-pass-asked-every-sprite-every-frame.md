# Scene.tick_sprites Asked Every Sprite for dt_tick by Name Every Frame

- **Description**: `Scene.tick_sprites` (the frame's logic walk of PaddleSlap, Brave Adventurer
  and Clockwork Keep) called `call_sprite_handler(sprite, 'dt_tick', dt)` for each sprite each
  frame: `getattr`, `callable`, call. The lighting step ran an ABC `isinstance(sprite,
  AnimatedSprite)` per sprite per frame (`SceneLighting.is_lit` and `light_sprites`). Both
  answers depend only on the sprite's class.
- **What was seen**: the owner's inter-frame tick audit (2026-12-28): the by-name ask costs
  99 ns a call against 18 ns for a direct call. This is the sibling found by
  bugs/2026-12-28-scene-update-asked-every-sprite-every-frame.md.
- **Status**: Fixed (a performance fix: results unchanged).
- **Root Cause**: no per-class decision. Confirmed on the base by counting: 5 sprites, 3 frames,
  `call_sprite_handler` called 15 times
  (`test_the_tick_pass_does_not_ask_each_sprite_by_name_each_frame`: `15 == 0` failed first); in
  the lighting step the class was asked about per sprite, not once per class
  (`test_the_lighting_step_decides_once_per_class_whether_a_sprite_is_animated`: `1 == 2`
  failed first, the one decision being `Scene.update`'s).
- **Fix**: `SpriteHandlerPlans.call_on_each_present(sprites=, present=, handler_name=,
  arguments=)` (`glitchygames/sprite_calls.py`): the walk and the ask-first rule in one place. A sprite
  not in `present` (the group's `spritedict`) when its turn comes is passed over; a class that
  defines the handler is called through one C-level `operator.methodcaller` with no per-sprite
  call into the plans; any other class goes through `handler_for_sprite` (passed over, an
  instance's own, or asked by name for a class answering lookups itself). `tick_sprites` calls it
  with `group.sprites()` (the snapshot), so the walk, its order and its removed/re-added/added
  semantics are the old ones. The first version, `handler_for_sprite` called per sprite from the
  scene, was measured and was *slower* than the old loop (35.8 us against 31.2 us for 255
  sprites: a Python call per sprite costs more than it saves for a class that defines the
  handler), so the fast path is inside the one walk. The lighting step uses a
  `SpriteHandlerPlans.is_kind_of` of its own (`SceneLighting._sprite_kinds`, per scene, not module
  state).
- **Limit**: a method assigned to a class after the scene has decided it is not seen by that
  scene (an instance's own is), as for `Scene.update`.
- **Test gap**: tests checked which ticks ran and in what order, never how the pass asked for
  them. New: the two count tests above, instance-given tick, mixed-class order
  (`TestTickSpritesSkipRemovedSprites`, tests/scenes/test_scene.py) and
  `TestCallOnEachPresent` (tests/test_sprite_calls.py).
- **Defect class**: a per-sprite, per-frame lookup whose answer is a property of the class.
  Sweep of per-frame, per-sprite asks (`git grep`): covered: `Scene.tick_sprites`,
  `Scene.update` (earlier item), `SceneLighting.is_lit`/`light_sprites`. Not covered, by
  decision: `ambient_for`/`declaration_for_sprite` (lighting/ambient.py, materials.py) run only
  when a sprite's binding is rebuilt, not per frame; `debug/panels.py` (debug overlay only) and
  `replay/ghosts.py:234` (not a per-frame walk). Per-sprite handler calls of event dispatch
  (`Scene.hand_press_to_sprites`, drag/drop) run per event, not per frame: uncovered. A member
  game's own `dt_tick` loops are scanned by the ask-first guard, not changed here. The
  conservation invariant that fits is the count test (a pass makes no per-sprite by-name call);
  the ask-first guard (tests/test_sprite_calls_ask_first.py) passes with no `ALLOWED_CALLS` row,
  but does not check the handler name inside `call_on_each_present` (it is a keyword, not the
  call's first argument): the misspelling check for `tick_sprites` is its count test.
- **Benchmark**: `test_benchmark_scene_tick_sprites_over_two_hundred_fifty_five_sprites`
  (tests/benchmarks/test_benchmarks.py).

## Timing (alternating runs through the shared queue)

PENDING: see the report. Command: `python3 ~/.claude/tools/gate_queue.py run --label "glitchygames
tick-pass-decides-once-per-class timing" -- sh -c "cd <worktree> && uv run python timing.py"`
(40 alternating runs of 300 `tick_sprites` calls on 255 `Sprite`s, one in seventeen with its own
`dt_tick`; the old body copied from the base; 10% dropped each end by a rule fixed beforehand;
median and range). Unqueued, on the loaded machine, same script: old median 31.4 us (range
30.6-32.5), new 20.3 us (19.7-21.1), ratio 0.647; the `Sprite.dt_tick` body itself is about 8 us
of both. Replace with the queued run's numbers when it completes.
