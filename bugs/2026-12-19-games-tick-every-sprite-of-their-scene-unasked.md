# Games Tick Every Sprite of Their Scene Unasked

- **Description**: Paddle Slap, Brave Adventurer (both editions) and Clockwork Keep call `dt_tick(dt)` on every
  sprite of their scene's `all_sprites`. A replay's ghost (`GhostSprite`, `src/glitchygames/replay/ghosts.py`),
  added as its docstring tells a game to (`ghost.scene = scene`, then `scene.all_sprites.add(ghost)`), has no
  `dt_tick`, nor does a plain pygame sprite, so the next frame ended the game with
  `AttributeError: 'GhostSprite' object has no attribute 'dt_tick'`. None of these games could show a ghost.
- **Status**: Fixed 2026-12-19
- **Priority**: Low. No game adds a ghost or a plain pygame sprite today; the engine's ghost docstring promised
  it works.
- **Reproduction** (2026-12-19, macOS, dummy driver, the engine's frame harness `running_game`, 1/60 s frames):
  `TestSpritesWithoutEngineHooks::test_a_ghost_and_a_plain_pygame_sprite_in_the_scene_play_along` in
  `src/games/paddleslap/tests/test_paddleslap.py`, `src/games/clockwork-keep/tests/test_clockwork_keep.py` and
  `src/games/brave-adventurer/tests/core/test_brave_adventurer_both_editions.py` (both editions) adds a ghost
  and a plain `pygame.sprite.DirtySprite` to the running scene (`add_sprites_without_engine_hooks`,
  `tests/running_game_support.py`) and runs three frames. Before the fix all four failed at the scene's logic
  step with the `AttributeError` above, at `paddleslap/__init__.py:401`, `brave_adventurer_core/scene.py:343`
  and `clockwork_keep/game.py:525`.
- **Root Cause**: each game's `Scene.dt_tick` loops `for sprite in self.all_sprites: sprite.dt_tick(dt)`.
  `dt_tick` is a `RootSprite` hook, not part of pygame's sprite contract, and a scene's group may hold any pygame
  sprite (bugs/2026-12-18-a-plain-pygame-sprite-in-a-running-scene-crashes-the-frame.md, where the engine's own
  paths learned to ask first; this sweep found the games' loops and left them for this record).
- **Ruling**: the games ask (option a), not a no-op `dt_tick` on `GhostSprite` (option b). Evidence: the
  failing tests hold a plain pygame sprite too, which a ghost-only `dt_tick` would leave crashing; the owner's
  ruling of 2026-12-19 is that plain pygame sprites are tolerated and every caller asks; and the engine already
  has the one shared way (`glitchygames.sprite_calls.call_sprite_handler`). The ghost stays appearance only
  (its docstring's rule 5 now says it has no `dt_tick` and that a game ticking its group asks).
- **Fix**: the three loops call `call_sprite_handler(sprite, 'dt_tick', dt)`
  (`src/games/paddleslap/src/paddleslap/__init__.py`, `src/games/brave-adventurer/src/brave_adventurer_core/scene.py`,
  `src/games/clockwork-keep/src/clockwork_keep/game.py`). Every sprite these games make has `dt_tick`, so each
  still gets the same call in the same order: no recording or golden replay changes.
- **Sweep** (every member's own `src/`: games, demos, apps; loops that call a method on each sprite of a
  group), 2026-12-19:
  - Fixed here: the three loops above.
  - Covered by type: Zombies Ain't My Neighbors ticks its own typed lists and dicts (`self.kids`,
    `self.neighbors`, `self.tvs`, `self.zombies`, `self.zaps`), never `all_sprites`; Mascot Demo's two lighting
    loops over `all_sprites` (`src/demos/mascot-demo/src/mascot_demo/lighting_modes.py`) pass over any sprite
    that is not an `AnimatedSprite`, or not a tinted forest piece (`is_tinted_piece`).
  - Only pygame's own or attributes: Joystick Demo's `kill()` loop (pygame's `kill`), Bitmappy's AI manager
    (`sprite.dirty = 1`), Zombies' sprite kit (group adds).
  - Uncovered, left for the owner (plans/future-work.md, "Bitmappy's editor calls every sprite's mouse handlers
    unguarded"): Bitmappy's editor (`src/apps/bitmappy/src/bitmappy/editor.py`) calls
    `on_right_mouse_button_up_event` and `on_left_mouse_drag_event` on each sprite under the pointer, and
    `on_mouse_button_up_event`, `on_mouse_drag_event` and `on_mouse_motion_event` on each visible sprite. The
    left drag's loop sits in `try: ... except AttributeError: pass`, which also swallows an `AttributeError`
    raised inside a sprite's own drag handler (a real bug would pass silently).
- **Tests**: the per-game running checks above (failing before the fix, passing after); the members' scan below,
  with its own cases (`test_the_member_scan_finds_a_loop_that_ticks_a_groups_sprites_unasked`,
  `test_the_member_scan_passes_an_asked_or_unrelated_loop`) and a planted offender
  (`test_the_member_scan_fails_a_planted_offender`: Paddle Slap's old loop put back fails the check). Run on the
  source before the fix, the scan found exactly the three loops.
- **Invariant**: `test_members_call_sprite_methods_on_a_groups_sprites_only_after_asking`
  (`tests/test_sprite_calls_ask_first.py`): in every member's own source, a `for` or comprehension over an
  iterable named as a group (its name has `sprites` in it: `all_sprites`, `enemy_sprites`, `self.sprites()`,
  `sprites_at_position(...)`, read through `list(...)` and `.values()`) may not call an engine sprite method on
  the sprite it binds without `sprite_calls` or a holding `isinstance`. Bitmappy's five calls are kept in
  `ALLOWED_MEMBER_CALLS` with exact counts (the list only shrinks).
  `test_the_member_scan_reads_every_members_source` fails if a member folder goes unscanned. Not read: a group
  named otherwise (`self.balls`), a call on a group's sprite outside such a loop, and the forms the engine scan
  misses (its module docstring).
- **Test gap**: the games' tests run only the sprites each game makes, all `RootSprite`s; the engine's ask-first
  scan covered only `src/glitchygames`, and no running test put a ghost into a game's scene.
- **Defect class**: a method called on each sprite of a group the caller does not fully control, without asking
  whether the sprite has it (the class of
  bugs/2026-12-18-a-plain-pygame-sprite-in-a-running-scene-crashes-the-frame.md), in member code.
- **Reporter**: Found by reading, in the sweep of the plain-sprite fix (plans/future-work.md)
- **Date Reported**: 2026-12-19
- **Files**: `src/games/paddleslap/src/paddleslap/__init__.py`,
  `src/games/brave-adventurer/src/brave_adventurer_core/scene.py`, `src/games/clockwork-keep/src/clockwork_keep/game.py`,
  `src/glitchygames/replay/ghosts.py`, `src/glitchygames/sprite_calls.py`, `tests/running_game_support.py`,
  `tests/test_sprite_calls_ask_first.py`
