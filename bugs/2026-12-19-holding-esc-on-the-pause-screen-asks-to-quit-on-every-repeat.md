# Holding Esc on the Pause Screen Asks to Quit on Every Repeat

- **Description**: With key repeat on (`pygame.key.set_repeat`, which a focused text input turns on),
  Esc held on the engine's pause screen asked to quit once for its press and once more for every SDL
  repeat of it. `PauseScene.on_key_down_event` calls `scene_manager.quit()` on every Esc key-down, and a
  repeat arrives as a key-down of a key already down. Each call posted a QUIT.
- **Status**: Fixed 2026-12-19. It predated the move of the games' pause from Esc to P (2026-12-19).
- **Priority**: Low. The run ends at the first QUIT: the pause screen agrees to quit (`Scene.agrees_to_quit`
  says yes by default), so `SceneManager.on_quit_event` sets `quit_requested` and the frame loop ends.
  The extra QUITs were logged ("POSTING QUIT EVENT") and put in a recording's frames. It would have
  mattered for a scene that declines a QUIT and asks the player instead: each repeat would ask again.
- **How found**: the review of the pause-screen round (the games' own pause moved off Esc, because the
  shared pause and game-over screens quit on Esc).
- **Reproduction**: `TestPauseSceneBehaviour::test_a_held_escape_asks_to_quit_once` in
  `tests/scenes/builtin_scenes/test_pause_screen.py`. Through the engine (`running_game`,
  `post_input_event`): SPACE pauses the stand-in game; Esc's press, then two more with no release between
  (SDL's repeats, which `HeldPresses` tells from a press), each in a frame of its own. Triage (real run,
  dummy driver, the scene manager's `is_key_repeat`, `quit_game` and `on_quit_event` spied): the press
  was no repeat and posted a QUIT; each repeat was a repeat (`is_key_repeat` True) and posted another,
  and each of the three QUITs reached `on_quit_event`, one frame after its key-down.
- **Root Cause**: nothing between a key-down handler and the QUIT knew the key-down was a repeat. The
  scene manager knew (`HeldPresses`, `is_key_repeat`), and used it for its own overlay keys and for key
  capture, but `quit()` posted a QUIT for whatever handler called it. Every handler that quits on a key's
  press had to ask `is_key_repeat` itself, and none did.
- **Test gap**: `test_escape_quits` (same file) gives the pause screen one Esc press, by calling the
  handler, and counts one QUIT. No test held Esc, so none saw a repeat; key repeat on a pause screen was
  tested only for the game's own keys (bugs/2026-12-16-key-repeat-on-a-pause-screen-leaves-the-games-key-held.md).
  The games' Q tests post a press and a release and check `quit_requested`, a flag that cannot count.
- **Defect class**: a held key's repeats counted as new presses: a handler acting on a key-down
  without asking `SceneManager.is_key_repeat`. For quitting, the property is: a quit request is
  posted at most once per physical press, repeats included.
- **Solution**: one central gate in `quit()`, no check per site (the owner, 2026-12-19). A quit asked
  while a key's repeat is being delivered is dropped, by design; a later "hold a key to quit" feature
  must ask on the press, not on its repeats. `SceneManager.deliver_event`, which every event of a
  frame goes through, notes for the whole of an event's delivery (its key-down handler, its chord
  handler, a raw `process_event` scene) whether it is a key's repeat (`_deliver_noting_key_repeat`, from
  `HeldPresses.is_repeat_of_held_press`). `SceneManager.quit_game` (`quit()`) posts no QUIT while one is
  being delivered, and logs why. No scene or game changed: every handler that quits on a key's press,
  today's and any later one, asks once per press. A quit asked outside a repeat's delivery (a game's
  logic, a supervisor, a fresh press) posts as before. Documented in `docs/architecture/event_system.md`
  ("Scenes change between events") and the two methods' docstrings.
  - The two other places that posted a QUIT themselves now ask `scene_manager.quit()`: the base
    scene's Q and Esc release (`Scene._handle_quit_key_press`; a release is never a repeat, so it
    posts as before) and `GameEngine.quit_game`. A guard keeps it so:
    `tests/test_quit_post_source_guard.py` fails any engine or member function that builds a QUIT
    event but `SceneManager.quit_game` and one named exception, `GameEngine._hand_back_power_on`
    (the player's own window close during the CRT power-on sequence, posted again as the player's
    recorded input; `quit()` would post it as the engine's own event).
  - `GameEngine.quit_game`, which pygame also calls at every `pygame.quit()` (`register_quit`), asks
    the context's existing scene manager only (`quit_in_the_current_context`) and never makes one.
    With none it posts nothing: there is no run to end, and a probe showed a QUIT posted from a
    `register_quit` callback is gone after `pygame.quit()` (SDL's queue is emptied; none after
    `pygame.init()` again).
- **Left as they are (the owner, 2026-12-19)**: a choice in Bitmappy's quit prompt made by a repeat
  would save or give up the changes and then have its QUIT dropped (hard to reach: choosing needs a
  fresh press, which ends the repeats); and the gate has no opt-out and logs at INFO only.
- **Tests**:
  - `test_a_held_escape_asks_to_quit_once` (pause screen; the strict xfail, now passing; it counts the
    QUITs that reach `on_quit_event` rather than the calls to `quit()`, which the fix still gets).
  - `TestGameOverScene::test_a_held_escape_asks_to_quit_once` (`tests/game_objects/test_game_over_scene.py`).
  - The games' Q held through two repeats, through the engine: `TestInput::test_a_held_q_asks_to_quit_once`
    (Mr. Muncher), `TestFloorInput::test_a_held_quit_key_asks_to_quit_once` (Clockwork Keep),
    `TestQuitKey::test_a_held_quit_position_asks_to_quit_once` (Brave Adventurer, both editions),
    `TestTheTitleScreen::test_a_held_q_asks_to_quit_once` (its title screen).
  - The invariant, `TestAHeldKeyAsksToQuitOncePerPress` (`tests/scenes/test_scene_manager.py`): stand-in
    scenes that ask to quit from the key-down handler or the chord handler for every key, repeats
    included, and decline every QUIT so each is counted. Two presses of Esc, Q, SPACE or A, each held
    through 0, 1 or 4 repeats, a frame per event or all in one frame: two QUITs (48 cases). Two more:
    a quit asked by game logic in the frame after each key-down, repeats included, still posts (3
    QUITs); a quit asked after a repeat's delivery is over still posts; a quit asked after a
    repeat's handler raised still posts; an event the engine delivers inside a repeat's delivery
    is judged on its own (its quit posts, the repeat's does not); a raw `process_event` scene asks
    once per press.
- **Siblings** (swept 2026-12-19: every `scene_manager.quit()`, `quit_game()` and posted QUIT in `src/`):

  | Site | Quits on | Covered by |
  | --- | --- | --- |
  | `scenes/builtin_scenes/pause_scene.py` Esc | press | the shared fix; pause-screen test |
  | `scenes/builtin_scenes/game_over_scene.py` Esc | press | the shared fix; game-over test |
  | Mr. Muncher, Clockwork Keep, Brave Adventurer (both editions) Q | press (`ActionMap`) | the shared fix; each game's test |
  | Brave Adventurer's title screen Q | press | the shared fix; its test |
  | Base `Scene` Q and Esc (`_handle_quit_key_press`) | release, once per press | not in the class |
  | Gamepad B / Back (pause, game-over, title, games), Bitmappy's controller Back | button press: SDL repeats keys only | not in the class |
  | Bitmappy's menu Quit (`editor.py`) | a menu item event | not a key's press |
  | Bitmappy's quit prompt (`ConfirmationDialogScene` in `ui/dialogs.py`, then `editor.py`'s `_remember_saved_then_quit` / `_quit_without_saving`) | Enter, Space or Esc key-down, repeats included | the shared fix: a choice made by a repeat asks no QUIT |
  | `engine/game_engine.py` signal and supervisor paths | `quit_requested` / a posted QUIT, no key | not in the class |

- **Outside the quit path, the same class, not fixed (reported)**: the games' other press actions also
  fire on repeats, as `ActionMap.get_action` names the action for a repeat as for a press.
  - The held jump re-jumps on every landing (its own item; reproduced by the review through the
    engine, `golden_game` and `post_input_event`): Up held for 240 frames with SDL's default repeat
    (the first repeat at frame 30, then every 2 frames) took off 6 times in Clockwork Keep and 5 in
    Brave Adventurer (classic), against once each with no repeats. Papyrus not measured.
  - Every game's P pause: harmless, as the pause screen is active by the repeat.
  - `ConfirmationDialogScene.on_key_down_event` chooses on Enter, Space or Esc without asking
    `is_key_repeat`, so a key held since before the dialog opened (Space or Enter held as the
    window is closed over Bitmappy's unsaved work) chooses on its first repeat there: a choice the
    player never pressed on the dialog. Not reproduced, not fixed here.
- **Invariant that catches the class (for quitting)**: `TestAHeldKeyAsksToQuitOncePerPress`: one press,
  held through any number of repeats, asks to quit as one press does.
- **Reporter**: Claude (the review of the pause-screen round)
- **Date Reported**: 2026-12-19
- **Date Resolved**: 2026-12-19
- **Files**: `src/glitchygames/scenes/scene.py`, `src/glitchygames/engine/game_engine.py`,
  `docs/architecture/event_system.md`, `tests/test_quit_post_source_guard.py`
