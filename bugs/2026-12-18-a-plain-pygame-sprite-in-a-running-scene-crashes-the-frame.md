# A Plain Pygame Sprite in a Running Scene Crashes the Frame

- **Description**: a sprite of pygame's own class (`pygame.sprite.DirtySprite`, with no engine methods)
  in a running scene's `all_sprites` ends the game with
  `AttributeError: 'DirtySprite' object has no attribute 'update_nested_sprites'` on the next frame,
  before any input. `tests/scenes/test_scene_mouse_events.py` says a scene's group may hold one
  (`SPRITE_MAKERS`, "pygame's own with no handlers"), and its mouse tests passed only because they
  called the handlers by hand on a scene that never ran a frame.
- **Status**: Open. The owner decides whether this is a bug or the test's claim is wrong.
- **Priority**: Low. No game or app here puts a plain pygame sprite in a scene
  (`tests/test_sprite_classes_are_root_sprites.py` allows no such class); a replay's ghost, the one
  plain pygame sprite the engine adds, has its own no-op `update_nested_sprites`.
- **Reproduction** (2026-12-18, macOS, dummy driver, posted input, real frames):
  `TestAnySpriteUnderThePointer::test_every_mouse_event_over_it_is_taken_or_ignored[pygame DirtySprite-*]`
  in `tests/scenes/test_scene_mouse_events.py` (strict xfail naming this record): the sprite is added to
  the running stage's group and the frame that draws it raises, at `Scene.update`
  (`src/glitchygames/scenes/scene.py`, `[sprite.update_nested_sprites() for sprite in self.all_sprites]`).
- **Root Cause**: `Scene.update` calls `update_nested_sprites()` on every sprite of the group, without
  asking whether it has one. Every engine sprite has it (`RootSprite`, through the sprite interface);
  pygame's own classes do not.
- **Fix**: not made. Either `Scene.update` asks first (`getattr(sprite, 'update_nested_sprites', None)`),
  as the mouse dispatch asks for a handler (`call_sprite_handler`), or the engine says plainly that a
  scene holds only engine sprites (and a ghost), and the test's `SPRITE_MAKERS` drops pygame's own.
- **Tests**: the strict xfail above; it passes (and so fails as strict) once the frame takes the sprite.
- **Test gap**: the scene's mouse tests ran on a scene that never ran a frame, so nothing put a plain
  pygame sprite through `Scene.update`.
- **Defect class**: a method called on every sprite of a group without knowing it has one, the class of
  bugs/2026-12-16-a-mouse-release-over-a-replays-ghost-crashes.md, in the frame's update rather than the
  mouse dispatch. Not swept beyond `Scene.update`.
- **Reporter**: Found while moving the scene mouse tests onto the engine's input path (round 1)
- **Date Reported**: 2026-12-18
- **Files**: `src/glitchygames/scenes/scene.py`
