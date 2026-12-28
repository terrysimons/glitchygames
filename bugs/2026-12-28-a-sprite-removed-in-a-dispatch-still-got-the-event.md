# A Sprite Removed During a Dispatch Still Got the Rest of the Event

- **Description**: The scene handed a mouse press, drag or drop to a list of sprites made when
  the event began, and the editor's motion, drag and release loops walked a copy of the sprite
  group. A handler that removed a later sprite (a click that closes a dialog) did not stop that
  sprite getting the same event. `SceneManager.record_control_event` did the same with its list
  of control event handlers.
- **What was seen**: tests/scenes/test_scene_mouse_events.py's
  `test_a_sprite_removed_during_a_mouse_dispatch_gets_no_more_of_that_event` failed for every
  press, drag and drop handler (13 of 15 cases; the release cases already passed, because
  `hand_release_to_pressed_sprites` asked as each sprite was reached); the Bitmappy editor's
  three loops and the control handler list failed too.
- **Status**: Fixed. The owner chose "removed means skipped" on 2026-12-28, as for collisions.
- **Root Cause**: Loops over a snapshot, with no question asked when a sprite's turn came. The
  drag and drop lists were filtered once, before the first handler ran.
- **Fix**: `glitchygames.sprite_calls.skipping_removed` (a sprite in the group at the start and
  not when reached is skipped; removed and re-added is delivered; added during waits), applied
  by `Scene.sprites_not_removed` and `record_control_event`. See
  docs/architecture/event_system.md.
- **Test gap**: every dispatch test had handlers that left the scene alone, so none removed a
  sprite mid-event.
- **Defect class**: a callback-calling loop over a snapshot, with no check that its item is
  still present. Swept: collision (own branch), scene press/drag/drop, control handlers, the
  Bitmappy editor's loops. Not changed, no failing case built: the menu bar's and menu items'
  loops in ui/menus.py, and per-frame `dt_tick` loops in games (a tick, not an input event).
