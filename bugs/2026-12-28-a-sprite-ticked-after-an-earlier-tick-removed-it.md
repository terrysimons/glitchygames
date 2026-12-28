# A Sprite Removed by an Earlier Sprite's Tick Still Got Its Tick That Frame

- **Description**: PaddleSlap, Brave Adventurer and Clockwork Keep ticked their scene's sprites
  with `for sprite in self.all_sprites: call_sprite_handler(sprite, 'dt_tick', dt)`. The group
  iterates a copy, so a sprite one tick removed (a ball that breaks a brick) still got its own
  tick later in the same frame.
- **What was seen**: each game's `TestSpritesWithoutEngineHooks.
  test_a_sprite_removed_by_an_earlier_sprites_tick_gets_no_tick_that_frame` failed first
  (`assert 1 == 0`: the victim had one tick) on the base (4 cases: Brave Adventurer's two
  editions, Clockwork Keep, PaddleSlap).
- **Status**: Fixed. The owner chose "removed means skipped" on 2026-12-28, as for input
  (bugs/2026-12-28-a-sprite-removed-in-a-dispatch-still-got-the-event.md) and collisions.
- **Root Cause**: A loop over a snapshot that never asked whether its item was still present.
  Three games each held a copy of the loop.
- **Fix**: one shared walk, `Scene.tick_sprites(dt=...)` (`sprites_not_removed`, so
  `glitchygames.sprite_calls.skipping_removed`): present at the frame's start and absent when
  reached means skipped; removed and re-added is ticked; added by a tick waits for the next
  frame. The three games call it. Tests: `TestTickSpritesSkipRemovedSprites`
  (tests/scenes/test_scene.py) and one per game.
- **Test gap**: no tick test had a sprite whose tick removed another.
- **Defect class**: a callback-calling loop over a snapshot with no presence check. Swept:
  collision, input dispatch, control handlers, menus, the editor (earlier record); now the
  per-frame tick loops. Covered: the three games' group walks. Not changed: Zombies' loops
  (`_run_neighbors`, `_run_zombies`, `_run_zaps`, `_run_tvs`, `_cheer`) walk the game's own
  lists, and its sprites leave on their own state (`is_gone`, a fade), not removed by another
  sprite's tick; Mr. Muncher, Drawing Fire and the demos have no group walk calling `dt_tick`;
  `Scene.update`'s loops are visual only (the pose rule), so nothing removes a sprite there.
