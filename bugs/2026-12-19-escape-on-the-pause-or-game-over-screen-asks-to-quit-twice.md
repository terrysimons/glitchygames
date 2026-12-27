# Escape on the Pause or Game-Over Screen Asks to Quit Twice

- **Description**: One Esc, pressed then let go on the shared pause screen or the game-over screen,
  posts two QUIT events.
  - The screen's `on_key_down_event` quits on Esc's press.
  - Its `on_key_up_event` hands every release but SPACE to the base scene. `Scene.on_key_up_event`
    quits again on a recorded Esc release, because the scene manager recorded the press for the
    active scene (`record_key_press`) before it was dispatched.
- **What a player sees**: the run ends once, but the game is asked to quit twice for one key.
  - With the press and the release in different frames, the first QUIT is handled in the frame
    after the press, and the second is posted by the release.
  - With the press and the release in one frame's batch (a quick tap), both QUITs are posted in that
    frame, and the next frame hands both to `on_quit_event`: two calls (the review's probe R2,
    .ledger/briefs/review-pause-screen-round.md).
  - Neither built-in screen overrides `agrees_to_quit`, so neither ever declines a quit. A game's
    subclass of either screen that does would be asked twice for one key.
  - A recording keeps both QUITs as the game's own posts.
- **Status**: Fixed (pause-screen handler-calls round, fix round 2, 2026-12-19).
- **Fix**: each screen quits on Esc's press and takes its release as its own. Their
  `on_key_up_event` has an Esc branch calling the new `Scene.consume_key_release(key=...)` instead
  of the base handler: `consume_key_release` forgets the press `record_key_press` noted, and the
  base scene's quit never runs for that release. Drawing Fire's override, which did the same by hand
  (`self._keys_pressed_in_scene.discard(...)`), and the base `Scene.on_key_up_event` now call it
  too: one mechanism, not a copy.
- **Priority**: Low. The quit happens either way.
- **Reproduction** (now passing regression tests): `test_one_escape_press_and_release_asks_to_quit_once`
  in `tests/scenes/builtin_scenes/test_pause_screen.py` and `tests/game_objects/test_game_over_scene.py`
  (strict xfails until the fix). Each posts Esc's press, then its release, through the engine, and
  takes the QUIT events from the queue after each frame: 2 QUITs before the fix, 1 after.
- **Root Cause**: both screens act on Esc's press and still pass its release to the base scene's
  quit-on-release (`src/glitchygames/scenes/builtin_scenes/pause_scene.py`, `on_key_down_event` and
  `on_key_up_event`; the same pair in `game_over_scene.py`).
- **Test gap**: the screens' Esc tests called `on_key_down_event` by hand and checked only the
  press. No test sent the release, so the base scene's second quit was never reached.
- **Defect class**: a scene that acts on a key's press and also hands that key's release to a base
  handler that acts on the release. The invariant: one Esc, pressed then let go through the engine,
  asks to quit at most once, on any scene.
  - Engine: every built-in scene is a case of
    `TestOneEscapeAsksToQuitAtMostOnce` (`tests/scenes/builtin_scenes/test_pause_screen.py`), which
    counts the QUITs of the press and of the release (`RunningGame.quits_asked_for_by`). A game's
    plain scene asks once, on the release; the pause and game-over screens once, on the press; every
    dialog none (its Esc cancels). A test fails a built-in scene the engine's source defines and the
    cases leave out.
  - Members: every game, demo and app scene with its own key handler has the same count in its own
    tests (Mr. Muncher, Clockwork Keep and both Brave Adventurer editions pause on Esc, then the
    pause screen quits once; Drawing Fire, Brave Adventurer's title, the Zombies intro and attract
    ask for none; PaddleSlap's game-over subclass asks once on the press; the rest once on the
    release). `tests/test_every_escape_handling_scene_is_checked.py` fails a member scene with a key
    handler that no Esc-counting test names: the test function that calls `quits_asked_for_by` must
    name the scene or a subclass, in its body or decorators. It cannot see whether a test that names
    two scenes counts both; its docstring lists its other blind spots.
  - Before the fix, only the two built-in screens (and PaddleSlap's subclass of the game-over
    screen) asked twice.
  - Q is not affected: neither screen acts on Q's press.
  - The pad's quit buttons (B, Back) quit on the press, and a pad release has no base-scene quit:
    `test_b_or_back_quits` on both screens now posts the release too, and it asks for no second
    quit (covered by a test).
- **Reporter**: Claude (pause-screen handler-calls round, fix round 1; fixed in fix round 2)
- **Date Reported**: 2026-12-19
- **Files**: `src/glitchygames/scenes/builtin_scenes/pause_scene.py`,
  `src/glitchygames/scenes/builtin_scenes/game_over_scene.py`, `src/glitchygames/scenes/scene.py`
  (`consume_key_release`), `src/games/drawing-fire/src/drawing_fire/game.py`
