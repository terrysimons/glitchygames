# Holding Esc on the Pause Screen Asks to Quit on Every Repeat

- **Description**: With key repeat on (`pygame.key.set_repeat`, which a focused text input turns on),
  Esc held on the engine's pause screen asks to quit once for its press and once more for every SDL
  repeat of it. `PauseScene.on_key_down_event` calls `scene_manager.quit()` on every Esc key-down, and a
  repeat arrives as a key-down of a key already down. Each call posts a QUIT.
- **Status**: Open (not fixed). It predates the move of the games' pause from Esc to P (2026-12-19).
- **Priority**: Low. The run ends at the first QUIT: the pause screen agrees to quit (`Scene.agrees_to_quit`
  says yes by default), so `SceneManager.on_quit_event` sets `quit_requested` and the frame loop ends.
  The extra QUITs are logged ("POSTING QUIT EVENT") and put in a recording's frames. It would matter
  for a scene that declines a QUIT and asks the player instead: each repeat would ask again.
- **How found**: the review of the pause-screen round (the games' own pause moved off Esc, because the
  shared pause and game-over screens quit on Esc).
- **Reproduction**: `TestPauseSceneBehaviour::test_a_held_escape_asks_to_quit_once` in
  `tests/scenes/builtin_scenes/test_pause_screen.py`, a strict xfail until the fix. Through the engine
  (`running_game`, `post_input_event`): SPACE pauses the stand-in game; Esc's press, then two more with no
  release between (SDL's repeats, which `HeldPresses` tells from a press), each in a frame of its own.
  `scene_manager.quit` is called 3 times, not once.
- **Test gap**: `test_escape_quits` (same file) gives the pause screen one Esc press, by calling the
  handler, and counts one QUIT. No test held Esc, so none saw a repeat; key repeat on a pause screen was
  tested only for the game's own keys (bugs/2026-12-16-key-repeat-on-a-pause-screen-leaves-the-games-key-held.md).
- **Defect class**: a held key's repeats counted as new presses: a handler acting on a key-down
  without asking `SceneManager.is_key_repeat`. Sites that quit on a key's press (swept 2026-12-19, none
  fixed, none covered by a held-key test but the pause screen's xfail):
  - `src/glitchygames/scenes/builtin_scenes/pause_scene.py` (Esc): pinned by the xfail above.
  - `src/glitchygames/scenes/builtin_scenes/game_over_scene.py` (Esc): the same code, uncovered.
  - The games' Q (`quit` action on the press): Mr. Muncher, Clockwork Keep, Brave Adventurer (both
    editions) and its title screen, uncovered. Their `ActionMap.get_action` names the action for a
    repeat as for a press.
  - Not in the class: gamepad buttons (B, Back) and Bitmappy's controller Back (SDL repeats keys only),
    and the base `Scene`'s Q and Esc, which quit on the release (one per press).
- **Invariant that would catch the class**: one press, held through any number of repeats, does what
  one press does: for each key a scene acts on, posting its press and N repeats gives the same result
  as its press alone.
- **Solution**: not chosen (the owner's call). One way: the pause and game-over screens act on Esc only
  when `scene_manager.is_key_repeat(event=...)` is False, as the scene manager's overlay keys do.
- **Reporter**: Claude (the review of the pause-screen round)
- **Date Reported**: 2026-12-19
- **Files**: `src/glitchygames/scenes/builtin_scenes/pause_scene.py`,
  `src/glitchygames/scenes/builtin_scenes/game_over_scene.py`
