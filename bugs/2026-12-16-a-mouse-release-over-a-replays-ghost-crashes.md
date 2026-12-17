# A Mouse Release over a Replay's Ghost Crashes

- **Description**: with a `GhostSprite` in the scene, letting go of the left, middle or right button
  (1 to 3) over it ends the game with `AttributeError`, with or without `--no-unhandled-events`. So does a
  press of the middle or the right button, and a drag over it or a drop on it with any button (1 to 8 run:
  the wheel's 4 and 5 and the side buttons too). A left press, plain motion, and a plain release of
  buttons 4 to 8 do not.
- **Status**: Fixed 2026-12-16
- **Priority**: Medium. A crash from an ordinary click, but no game here shows a ghost yet: it waits for
  the first one that does.
- **Reproduction** (2026-12-16, macOS, dummy drivers, posted input, real frames):
  - Live: click, right-click, or drag across the ghost. The game ends.
  - In an instant replay, the same events played again raise too. The replay ends with the reason
    `error` and the live game goes on. The live game met the same ghost first, so it would have crashed
    before a replay could; this was seen by giving only the live ghost handlers.
  - Without clicking the ghost at all: hold a button as an instant replay starts and let go during it.
    The release is kept for the live game, which crashes on it when the replay is over.
- **Root Cause**: `Scene.sprites_at_position` returned every sprite under the pointer, and the handlers
  called `on_*` on each. `GhostSprite` is a plain pygame sprite, drawn only, with no handlers. The left
  and generic presses looked for the handler first; the other handlers did not.
- **Fix**: the hit test decides. `sprites_under_pointer` (`src/glitchygames/events/mouse.py`) leaves out
  a sprite with no mouse handler, and `Scene.sprites_at_position` and the menus use it. Giving the ghost
  every sprite's silent handlers would also have stopped the crash, but the ghost would then have been
  hit: a left drag goes to the topmost sprite only, so one over a widget would have taken its drag.
  The mouse manager's focus and motion use the same hit test (the owner, 2026-12-16), so a widget below a
  ghost keeps the hover. Before, the ghost took it, without a crash.
- **Limits**:
  - A sprite built on pygame's own class with some mouse handlers and not others is still hit, and
    still raises for one it lacks. `tests/test_sprite_classes_are_root_sprites.py` allows no such class
    here.
  - Bitmappy's editor calls the handlers of every visible sprite in three loops of its own, with no
    `sprites_under_pointer`: `on_mouse_button_up_event`, `on_mouse_drag_event` and
    `on_mouse_motion_event` (`src/apps/bitmappy/src/bitmappy/editor.py`). By reading, a ghost there would
    raise, for a drag or a motion anywhere on the screen. The editor adds none (plans/future-work.md,
    "Bitmappy's editor calls every sprite's mouse handlers unguarded").
- **Tests**: `TestAnySpriteUnderThePointer` in `tests/scenes/test_scene_mouse_events.py` (every mouse
  event over each kind of sprite), two in `tests/replay/test_instant_replay.py` (live, in the replay, and
  a button let go during it), one in `tests/ui/test_menubar_events.py`, and the hover in
  `TestMouseEventProxyMotionWithCollision` in `tests/events/test_mouse_events.py`.
- **Test gap**: ghosts were tested for what they draw and record, never with the pointer over one.
- **Defect class**: a handler called on whatever is under the pointer, without knowing it has one. The
  menus had it too: a sprite without a `name` over a menu in the same group raised.
- **Reporter**: Found by the review of the plain scenes work
- **Date Reported**: 2026-12-16
- **Files**: `src/glitchygames/events/mouse.py`, `src/glitchygames/scenes/scene.py`,
  `src/glitchygames/ui/menus.py`
