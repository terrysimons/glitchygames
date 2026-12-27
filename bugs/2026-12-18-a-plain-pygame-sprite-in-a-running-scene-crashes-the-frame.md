# A Plain Pygame Sprite in a Running Scene Crashes the Frame

- **Description**: a sprite of pygame's own class (`pygame.sprite.DirtySprite`, with no engine methods)
  in a running scene's `all_sprites` ends the game with
  `AttributeError: 'DirtySprite' object has no attribute 'update_nested_sprites'` on the next frame,
  before any input. `tests/scenes/test_scene_mouse_events.py` says a scene's group may hold one
  (`SPRITE_MAKERS`, "pygame's own with no handlers"), and its mouse tests passed only because they
  called the handlers by hand on a scene that never ran a frame.
- **Status**: Fixed 2026-12-19 (the owner chose option 1: the engine asks a sprite before calling it, and
  plain pygame sprites are tolerated, not refused)
- **Priority**: Low. No game or app here puts a plain pygame sprite in a scene
  (`tests/test_sprite_classes_are_root_sprites.py` allows no such class); a replay's ghost, the one
  plain pygame sprite the engine adds, has its own no-op `update_nested_sprites`.
- **Reproduction** (2026-12-18, macOS, dummy driver, posted input, real frames):
  `TestAnySpriteUnderThePointer::test_every_mouse_event_over_it_is_taken_or_ignored[pygame DirtySprite-*]`
  in `tests/scenes/test_scene_mouse_events.py` (then a strict xfail naming this record): the sprite is added
  to the running stage's group and the frame that draws it raises, at `Scene.update`
  (`src/glitchygames/scenes/scene.py`, `[sprite.update_nested_sprites() for sprite in self.all_sprites]`).
  The new key capture (#418) raised too, at the release of a key whose press a focused plain sprite with
  only `on_key_down_event` took (`'KeyPressOnlySprite' object has no attribute 'on_key_up_event'`), and so
  did a drag or drop over a sprite with only a motion handler (`on_mouse_drag_event`), and a wheel turn over
  a sprite that sets `TAKES_MOUSE_WHEEL` without the handler (`on_mouse_wheel_event`).
- **Root Cause**: `Scene.update` called `update_nested_sprites()` on every sprite of the group without
  asking whether it has one. Every engine sprite has it (`RootSprite`, through the sprite interface);
  pygame's own classes do not. The sweep found the same in the scene's drags and drops, key capture's
  release, the mouse manager's wheel and the menus, and three more ways of asking side by side
  (`hasattr` then a call, `getattr(...)(...)`, the overlay's `callable(getattr(...))`).
- **Fix**: one way of asking, `src/glitchygames/sprite_calls.py`: `call_sprite_handler(sprite, name,
  *arguments)` calls the method if the sprite has it (and says whether it did), and `sprite_method(sprite,
  name)` returns it or None for a caller that must know first (key capture notes the sprite before the
  press). It is the mouse dispatch's `call_sprite_handler`, moved out of `events/mouse.py` so that every
  engine path uses it:
  - `Scene.update` (`update_nested_sprites`), `hand_press_to_sprites`, `hand_release_to_pressed_sprites`,
    the eight drag and drop handlers, `_unfocus_sprites` (`on_focus_lost`), and key capture: the press, its
    repeat and its release (`hand_key_release_to_pressed_sprite` now returns False for a sprite without the
    release handler) (`src/glitchygames/scenes/scene.py`);
  - the mouse manager's motion, focus and wheel (`src/glitchygames/events/mouse.py`;
    `sprite_taking_the_wheel` now says it returns any `pygame.sprite.Sprite`, not a `RootSprite`);
  - the menus ask by type instead (`src/glitchygames/ui/menus.py`, fix round 1 of the review): the
    menu bar's and menu items' enter, exit, motion and press handlers look only at a sprite under the
    pointer that is a `MenuItem` (`isinstance(collided_sprite, MenuItem) and collided_sprite.name in
    self.menu_items`), as their press and release handlers already did. Before, they read `name` on every
    sprite under the pointer, so a pygame sprite with a mouse handler and no `name` raised;
  - the debug overlay's `debug_draw` hooks (`src/glitchygames/debug/overlay.py`).
- **Sweep** (`src/glitchygames`, and the members' loops over a scene's group), 2026-12-19:
  - Covered by the helper: every call above.
  - Covered by type: every menu call (`isinstance(..., MenuItem)`), the lighting step
    (`isinstance(sprite, AnimatedSprite)`, `lighting/scene.py`), and the debug panels (`HasPhysicsBody`,
    `AnimatedSprite`, `debug/panels.py`).
  - Only attributes read, with a default or on what every pygame sprite has: the AI console's
    `describe_sprite` (`getattr(..., None)`), the traces (`rect`, `visible`), world positioning
    (`is_world_positioned`), the wheel's `TAKES_MOUSE_WHEEL`, focus (`hasattr(sprite, 'is_active')`),
    `mark_dirty_for_redraw` and `Scene.update`'s `dirty`/`update()` (pygame's `DirtySprite` has both).
  - Not sprites of a group, so not changed: a widget's calls on its own parts (`self.dialog`,
    `self.input_box`), the event managers' calls on their proxies, and `SceneManager`'s calls on the
    active scene.
  - Uncovered, left for the owner:
    - Members choose their own sprites and are not scanned: Bitmappy's editor calls three mouse handlers on
      every visible sprite (plans/future-work.md, "Bitmappy's editor calls every sprite's mouse handlers
      unguarded"), and Paddle Slap (`paddleslap/__init__.py`), Brave Adventurer
      (`brave_adventurer_core/scene.py`) and Clockwork Keep (`clockwork_keep/game.py`) call `dt_tick` on
      every sprite of their scene, so a ghost (the engine's `GhostSprite` has no `dt_tick`) or a pygame
      sprite added there would raise (fixed 2026-12-19:
      bugs/2026-12-19-games-tick-every-sprite-of-their-scene-unasked.md). Mascot Demo's
      lighting loops ask by type.
- **Tests**:
  - `test_plain_pygame_sprites_in_a_running_scene_survive_every_kind_of_input`
    (`tests/scenes/test_scene_events.py`): a plain pygame sprite, and a focused one with only a key press
    handler, in a running scene through frames, keys with key capture, text, all eight mouse buttons'
    presses, drags, drops and releases, the wheel, a dropped file, a stick's buttons, axis and hat, a pad's
    button, and a touch. Before the fix it failed at `update_nested_sprites`, and with only `Scene.update`
    fixed at the key release.
  - The eight strict xfails in `tests/scenes/test_scene_mouse_events.py` are plain tests now, and its and
    `tests/scenes/test_scene_focus.py`'s test sprites lost the no-op `update_nested_sprites` they carried for
    this bug.
  - `test_a_drag_and_drop_skip_a_pressed_sprite_that_handles_only_other_mouse_events` and
    `test_a_wheel_turn_over_a_sprite_that_claims_it_but_has_no_handler_raises_nothing`
    (`tests/scenes/test_scene_mouse_events.py`), each failing before with the `AttributeError` above.
  - `TestAPlainSpriteUnderAMenuItem` (`tests/ui/test_menubar_events.py`, fix round 1): a pygame sprite with a
    motion handler and no `name` under an open menu item, through a motion, press and release. It failed
    before with `AttributeError: ... has no attribute 'name'` at the item's motion handler, and with only the
    press handler's type check taken out, at the press handler. The bar's and items' enter and exit
    handlers are not reached by the engine's input (no dispatcher hands a menu an enter or exit), so only the
    scan below holds them.
  - `tests/test_sprite_calls.py`, the helper's own, and that a handler's own error (an `AttributeError`
    too) reaches the caller.
- **Invariant**: `tests/test_sprite_calls_ask_first.py` scans the engine's source and fails on a call of an
  engine sprite method (every `on_*_event` the engine's sprite classes have and pygame's `DirtySprite`
  lacks, `update_nested_sprites`, `on_focus_lost`, `debug_draw`, `dt_tick`) on a local name not asked by
  type or on any item (`self._sprite_given_key_press[key].on_...`), on `getattr(...)(...)`, on a `getattr`
  or `hasattr` naming one of those methods, and on a name written in a `call_sprite_handler` or
  `sprite_method` call (bare or through its module, by position or keyword) that is no such method (a
  misspelled one). Asked by type means the receiver itself is the name of a whole-test `isinstance`, or of
  a term of a top-level `and`, never under `not` or `or` (fix round 1: the first version took any
  `isinstance` anywhere in the test). Asking a name's type says nothing of its parts (fix round 2: round 1
  let a loop over, or an item of, a narrowed name's attributes pass, and a `MenuItem` keeps the scene's
  whole group as `all_sprites`). Its allowlist keeps exact counts and only shrinks: the game event proxies,
  the joystick manager's per-device proxies, an example, the active scene's `dt_tick`, and the menus' 7
  calls on a menu item's own sub-items (`menu_items` is typed `dict[str | None, MenuItem]` and written only
  by the two `add_menu` methods, which take a `MenuItem`). On the source before the fix it found the 29
  calls above; the reviews' plants (`not isinstance`, `or`, a call on key capture's dict, a misspelled
  handler name, a loop over and an item of a narrowed menu item's group) each fail it. A static scan
  rather than only a running check: it fails a new call site that no test drives; the running tests
  above catch a path the scan cannot read (a call on an attribute chain or on a call's result, a method
  bound to a name first).
- **Test gap**: the scene's mouse tests ran on a scene that never ran a frame, so nothing put a plain
  pygame sprite through `Scene.update`; later the stage's test sprites each carried a no-op
  `update_nested_sprites`, and no test held a sprite with only some of the handlers through a drag, a drop,
  a wheel turn or a key release.
- **Defect class**: a method called on a sprite the caller did not make (each sprite of a group, the
  sprites under the pointer, a sprite that captured a press) without knowing it has one, the class of
  bugs/2026-12-16-a-mouse-release-over-a-replays-ghost-crashes.md.
- **Reporter**: Found while moving the scene mouse tests onto the engine's input path (round 1)
- **Date Reported**: 2026-12-18
- **Files**: `src/glitchygames/sprite_calls.py`, `src/glitchygames/scenes/scene.py`,
  `src/glitchygames/events/mouse.py`, `src/glitchygames/ui/menus.py`, `src/glitchygames/debug/overlay.py`
