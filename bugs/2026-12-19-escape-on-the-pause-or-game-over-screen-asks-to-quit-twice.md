# Escape on the Pause or Game-Over Screen Asks to Quit Twice

- **Description**: One Esc, pressed then let go on the shared pause screen or the game-over screen,
  posts two QUIT events.
  - The screen's `on_key_down_event` quits on Esc's press.
  - Its `on_key_up_event` hands every release but SPACE to the base scene. `Scene.on_key_up_event`
    quits again on a recorded Esc release, because the scene manager recorded the press for the
    active scene (`record_key_press`) before it was dispatched.
- **What a player sees**: the run ends once. The first QUIT sets `quit_requested` in the release's
  frame, and the second is left in the queue, or delivered only if another frame runs. But:
  - a scene that declines a quit (`agrees_to_quit`) is asked twice for one key;
  - a recording keeps both QUITs as the game's own posts.
- **Status**: Open. Not fixed: found while moving the screens' tests onto the engine path.
- **Priority**: Low. The quit happens either way.
- **Reproduction**: two strict xfails, both named
  `test_one_escape_press_and_release_asks_to_quit_once`:
  - `tests/scenes/builtin_scenes/test_pause_screen.py`;
  - `tests/game_objects/test_game_over_scene.py`.

  Each posts Esc's press, then its release, through the engine, taking the QUIT events from the
  queue after each frame. The result is 2 QUITs, where 1 is expected. Measured first with a probe:
  on the pause screen the manager's `on_quit_event` ran twice over the press, the release and one
  idle frame.
- **Root Cause**: both screens act on Esc's press and still pass its release to the base scene's
  quit-on-release (`src/glitchygames/scenes/builtin_scenes/pause_scene.py`, `on_key_down_event` and
  `on_key_up_event`; the same pair in `game_over_scene.py`).
- **Test gap**: the screens' Esc tests called `on_key_down_event` by hand and checked only the
  press. No test sent the release, so the base scene's second quit was never reached.
- **Defect class**: a scene that acts on a key's press and also hands that key's release to a base
  handler that acts on the release.
  - Swept the `K_ESCAPE` handlers in src (excluding tests). Drawing Fire's `on_key_up_event`
    consumes Esc's release on purpose (`src/games/drawing-fire/src/drawing_fire/game.py:465-481`),
    and so does Mr. Muncher's.
  - Only the two built-in screens have this defect.
  - Q is not affected: neither screen acts on Q's press.
- **Fix options** (for the owner):
  - Each screen's `on_key_up_event` consumes Esc's release, as Drawing Fire's does: it discards the
    recorded press and does not call the base. Small, and it matches the existing precedent.
  - Or the screens quit on Esc's release instead, as the base scene does: one quit, on the release.
    That changes when the screens quit (the CLAUDE.md browser note says they quit with Esc), and the
    moved `test_escape_quits` tests would need the owner's yes.
- **Reporter**: Claude (pause-screen handler-calls round, fix round 1)
- **Date Reported**: 2026-12-19
- **Files**: `src/glitchygames/scenes/builtin_scenes/pause_scene.py`,
  `src/glitchygames/scenes/builtin_scenes/game_over_scene.py`
