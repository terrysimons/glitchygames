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
  three loops and the control handler list failed too. Later review round: the menus' loops
  (a choice callback removing another item, a press or motion handed on to sub-items, the bar's
  press and release hand-on), the editor's right-release loop and `_unfocus_sprites`' loop failed
  as well.
- **Status**: Fixed. The owner chose "removed means skipped" on 2026-12-28, as for collisions.
- **Root Cause**: Loops over a snapshot, with no question asked when a sprite's turn came. The
  drag and drop lists were filtered once, before the first handler ran.
- **Fix**: `glitchygames.sprite_calls.skipping_removed` (a sprite in the group at the start and
  not when reached is skipped; removed and re-added is delivered; added during waits), applied
  by `Scene.sprites_not_removed`, `record_control_event`, the editor's loops, `_unfocus_sprites`
  and the 9 loops in `ui/menus.py`. See
  docs/architecture/event_system.md.
- **Test gap**: every dispatch test had handlers that left the scene alone, so none removed a
  sprite mid-event.
- **Defect class**: a callback-calling loop over a snapshot, with no check that its item is
  still present. Swept: collision (own branch), scene press/drag/drop, control handlers, the
  Bitmappy editor's loops, `_unfocus_sprites`, the menus. Of the menus' 9 loops, 5 have a failing
  case through posted input (bar press and release, item press, motion and choice); the 4 enter
  and exit loops are reached by nothing, as no dispatcher calls a menu's enter or exit handlers.
  Not changed: per-frame `dt_tick` loops in games (a tick, not an input event; the owner decided
  on 2026-12-28 to do them as their own item, plans/future-work.md).

## Cost of the walk, and the follow-up (2026-12-28, the owner's performance audit)

The owner asked for an audit that the fix causes no performance hit. It found the walk cost 3-4
times the plain loop, mostly from `sprite in group` (`Group.has()` and `has_internal()` run in
Python for every sprite reached). Fix: `glitchygames.sprite_calls.membership_check(group)` returns
the group's own `spritedict.__contains__` for a pygame group (the same answer, no Python calls) and
`group.__contains__` for any other container; `Scene.sprites_not_removed` (so the editor's
`all_sprites` walks, including mouse motion, and every scene dispatch) and the 9 loops in
`ui/menus.py` use it. Same semantics: the existing tests pass unchanged; new tests in
tests/test_sprite_calls.py (`TestMembershipCheck`) cover both branches.

Measured with the audit's `worker_walks.py` micro-benchmark (the audit's cases, dispatch part
only), 32 alternating runs of 5 samples per tree (160 samples per case), 10% dropped each end,
median and range, microseconds per walk, load 7-11 (run directly, before the shared timing queue was required):

| Case | Sprites | Before median [range] | After median [range] | Change |
|---|---|---|---|---|
| scene dispatch walk | 60 | 24.35 [24.00-24.88] | 12.69 [12.40-13.01] | -47.9% |
| scene dispatch walk | 300 | 122.27 [120.01-124.44] | 62.38 [60.83-63.74] | -49.0% |
| scene dispatch walk | 1000 | 404.59 [397.04-414.53] | 209.91 [205.62-217.31] | -48.1% |
| Bitmappy `all_sprites` walk | 60 | 26.38 [25.91-26.97] | 14.80 [14.52-15.16] | -43.9% |
| Bitmappy `all_sprites` walk | 300 | 131.39 [129.16-134.31] | 72.10 [70.79-73.81] | -45.1% |
| Bitmappy `all_sprites` walk | 1000 | 434.53 [427.40-446.21] | 242.81 [237.78-249.90] | -44.1% |

Unchanged paths (tick loops, bare iteration, the control-handler list) moved by -1.5% to +1.4%,
inside the noise. The plain loop for 1000 sprites is about 5.5 us of iteration plus the handler
calls; what remains of the walk's overhead is the second membership question per sprite and the
snapshot set the rule needs.
