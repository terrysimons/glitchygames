# Games Tick Every Sprite of Their Scene Unasked

- **Description**: Paddle Slap, Brave Adventurer (both editions) and Clockwork Keep call `dt_tick(dt)` on every
  sprite of their scene's `all_sprites`. A replay's ghost (`GhostSprite`, `src/glitchygames/replay/ghosts.py`),
  added the way its docstring tells a game to (`ghost.scene = scene`, then `scene.all_sprites.add(ghost)`), has
  no `dt_tick`, and neither does a plain pygame sprite. So the next frame ended the game with
  `AttributeError: 'GhostSprite' object has no attribute 'dt_tick'`, and none of these games could show a ghost.
  Bitmappy's editor had the same defect with mouse handlers. Its right release, left drag, drag, release and
  motion called the handler on each sprite under the pointer (or each visible sprite) without asking whether the
  sprite has one. Its left drag also ran inside `try: ... except AttributeError: pass`, which hid a handler's own
  `AttributeError` and skipped every sprite after the failing one.
- **Status**: Fixed 2026-12-19 (fix round 1, the same day: Bitmappy, and a scan that no longer goes by names)
- **Priority**: Low. Today no game adds a ghost or a plain pygame sprite, and the editor adds no sprite without
  mouse handlers. But the engine's ghost docstring promised that adding a ghost works.
- **Reproduction** (2026-12-19, macOS, dummy driver, the engine's frame harness, 1/60 s frames):
  - Games: `TestSpritesWithoutEngineHooks::test_a_ghost_and_a_plain_pygame_sprite_in_the_scene_play_along`, in
    each of these:
    - `src/games/paddleslap/tests/test_paddleslap.py`
    - `src/games/clockwork-keep/tests/test_clockwork_keep.py`
    - `src/games/brave-adventurer/tests/core/test_brave_adventurer_both_editions.py` (both editions)

    It adds a ghost and a plain `pygame.sprite.DirtySprite` to the running scene
    (`add_sprites_without_engine_hooks`, `tests/running_game_support.py`) and runs three frames. Before the fix
    all four failed at the scene's logic step with the `AttributeError` above, at
    `paddleslap/__init__.py:401`, `brave_adventurer_core/scene.py:343` and `clockwork_keep/game.py:525`.
  - Bitmappy: `TestSpritesWithOnlySomeMouseHandlers` (`src/apps/bitmappy/tests/test_bitmappy_event_handlers.py`)
    runs the real editor with posted input and puts two pygame sprites at one empty place. The lower sprite has
    only some of the mouse handlers; the upper one has all of them. Before the fix:
    - The drag and the right release raised `AttributeError` at `editor.py:864` and `:576`.
    - A left drag over a sprite without `on_left_mouse_drag_event` never reached the sprite above it: the
      `except` cut the loop short.
    - A drag handler's own `AttributeError` did not surface (`DID NOT RAISE`).
- **Root Cause**: each loop called an engine sprite method (`dt_tick`, the `on_*_event` mouse handlers) on every
  sprite it was handed. These methods belong to `RootSprite`, not to pygame's sprite contract, and a scene's
  group may hold any pygame sprite. The engine's own paths had already learned to ask first
  (bugs/2026-12-18-a-plain-pygame-sprite-in-a-running-scene-crashes-the-frame.md); its sweep found these member
  loops and left them for this record.
- **Ruling**: the callers ask (option a). The alternative, a no-op `dt_tick` on `GhostSprite` (option b), was not
  taken, for three reasons:
  - The failing tests also hold a plain pygame sprite, and a ghost-only `dt_tick` would leave that sprite
    crashing.
  - The owner ruled on 2026-12-19 that plain pygame sprites are tolerated and that every caller asks.
  - The engine already has one shared way to ask: `glitchygames.sprite_calls`.

  The ghost stays appearance only. Rule 5 of its docstring now says it has no `dt_tick` and that a game ticking
  its group asks first.
- **Fix**:
  - The three game loops call `call_sprite_handler(sprite, 'dt_tick', dt)`:
    - `src/games/paddleslap/src/paddleslap/__init__.py`
    - `src/games/brave-adventurer/src/brave_adventurer_core/scene.py`
    - `src/games/clockwork-keep/src/clockwork_keep/game.py`

    Every sprite these games make has `dt_tick`, so each sprite still gets the same call in the same order. No
    recording or golden replay changes.
  - Bitmappy's editor (`src/apps/bitmappy/src/bitmappy/editor.py`):
    - The left drag, drag, release and motion call through `call_sprite_handler`.
    - The right release uses `sprite_method`, because it reads the handler's answer (a film strip returns True
      when it took the release).
    - The `try ... except AttributeError` around the left drag is deleted, together with the test that pinned
      it, `TestMouseRouting::test_drag_off_canvas_ignores_sprite_lookup_failure`. That test was written in #95
      to cover the old except on a mock editor, on a patched lookup. Fix round 1 first narrowed the try to the
      lookup alone to keep the test; the owner approved deleting both on 2026-12-19. The guard protected no
      legitimate case. The press, release, right release and motion use the same `sprites_at_position` lookup
      unguarded, and the only real `AttributeError` it could hide comes from a sprite whose rect is None
      (`spritecollide` raises). The drag path now reads like the others: asking first covers a sprite without
      the handler, and a handler's own error reaches the caller.
    - The comments that said "every sprite has the handler" are gone.
- **Siblings** (a sweep of every member's own `src/`: games, demos and apps; every loop that calls an engine
  sprite method on the name it binds), 2026-12-19:
  - Fixed here: the three game loops and the editor's five calls.
  - Listed and kept, each with its reason, in `ALLOWED_MEMBER_CALLS` (`tests/test_sprite_calls_ask_first.py`).
    These loops run over collections the member fills only with engine sprites it made:
    - Zombies' `neighborhood.py` ticks `kids.values()` (twice), `neighbors`, `tvs`, `zombies` and `zaps`.
    - Bitmappy's editor lets go of its own four color sliders, a tuple written out by name.
  - No engine method on the loop's sprite:
    - Mascot Demo's lighting loops over `all_sprites` pass over any sprite that is not an `AnimatedSprite`, or
      not a tinted forest piece (`is_tinted_piece`).
    - Joystick Demo's `kill()` loop calls pygame's own `kill`.
    - Bitmappy's AI manager sets `sprite.dirty = 1`.
    - Zombies' sprite kit only adds sprites to groups.
  - Not covered by the scan (by reading, none found today): a call on a collection's sprite outside a loop (an
    item, `next(...)`), a `while` loop, `map`, and the forms the engine scan misses.
- **Tests**:
  - The running checks above: the games' checks and Bitmappy's four, each failing before the fix.
  - The games' check also asserts that the ghost follows the scene's game time: its track's second sample,
    2/60 s later, sets its `world_x`. A planted ghost given no scene fails that check (`0.0 == 24.0`).
  - The member scan's own cases, its planted offender (Paddle Slap's old loop put back fails the check), and a
    check that it reads every member's folder.
- **Invariant**: `test_members_call_sprite_methods_on_a_loops_sprites_only_after_asking`
  (`tests/test_sprite_calls_ask_first.py`).
  - What it checks: in every member's own source, any `for` or comprehension, whatever it loops over, may not
    call an engine sprite method on the name it binds unless it goes through `sprite_calls` or an `isinstance`
    holds there.
  - Allowed calls are in `ALLOWED_MEMBER_CALLS`, with exact counts. The list only shrinks.
  - Before fix round 1, the scan recognized a group only by "sprites" in its name. That missed a planted
    `for ball in self.balls: ball.dt_tick(dt)` (the round-1 scan returns `[]` for it). The current scan finds
    it, and it is one of the scan's own cases.
  - Run on the members' source at main 5603f87b4, before the fix, the scan found 15 calls: the three game
    loops, the editor's five, and the seven typed-collection loops now allowed.
- **Test gap**: the games' tests ran only the sprites each game makes, and those are all `RootSprite`s. The
  editor's tests used only its own sprites. The engine's ask-first scan covered only `src/glitchygames`, and no
  running test put a ghost into a game's scene.
- **Defect class**: a method called on each sprite of a collection the caller does not fully control, without
  asking whether the sprite has it. This is the class of
  bugs/2026-12-18-a-plain-pygame-sprite-in-a-running-scene-crashes-the-frame.md, here in member code. An
  `except AttributeError` around such a call hides both a missing handler and a handler's own bug.
- **Reporter**: Found by reading, in the sweep of the plain-sprite fix (plans/future-work.md)
- **Date Reported**: 2026-12-19
- **Files**:
  - `src/games/paddleslap/src/paddleslap/__init__.py`
  - `src/games/brave-adventurer/src/brave_adventurer_core/scene.py`
  - `src/games/clockwork-keep/src/clockwork_keep/game.py`
  - `src/apps/bitmappy/src/bitmappy/editor.py`
  - `src/glitchygames/replay/ghosts.py`
  - `src/glitchygames/sprite_calls.py`
  - `tests/running_game_support.py`
  - `tests/test_sprite_calls_ask_first.py`
