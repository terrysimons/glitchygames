# A Held Key Repeats Its Action (a Held Jump Re-Jumps on Every Landing)

- **Description**: With key repeat on (`pygame.key.set_repeat`, `set_key_repeat`, or a focused text box),
  SDL sends more key-downs for a key while it is held. `ActionMap.get_action` and `get_actions` named the
  key's action for each of them as for a fresh press, so every one-shot action bound to a key fired again
  and again while the key was held: jump, pause (P), quit (Q), interact, Zombies' start and weapon switch,
  Brave Adventurer's title menu.
- **What a player sees**: holding the jump key, the character takes off again on every landing. Up held
  for 240 frames with SDL's repeat (`set_repeat(500, 30)`: the first repeat at frame 30, then one every
  2 frames at 60 FPS) took off 6 times in Clockwork Keep and 5 times in Brave Adventurer (classic), against
  once each with no repeats (the review's reproduction, repeated here through the engine:
  `running_game`/`golden_game`, `post_input_event`, `HeldPresses`).
- **Status**: Fixed 2026-12-19.
- **Priority**: Low to medium. No game turns key repeat on, so a player meets it only where something else
  turned it on (a text box that left it on before bugs/2026-12-13-input-box-leaves-key-repeat-on.md, a game
  that sets its own); the text-input demo is the one workspace program that turns it on.
- **Reproduction** (now passing regression tests, through the engine):
  - `TestFloorInput::test_a_held_jump_key_jumps_once[repeats]` (Clockwork Keep) and
    `TestHeldJumpKey::test_a_held_jump_key_jumps_once[*-repeats]` (Brave Adventurer, both editions):
    Up held 240 frames with repeats, one takeoff; the player lands during the hold, so a repeat could
    jump again. Before the fix: 6 and 5 takeoffs.
  - `TestAHeldKeyActsOncePerPress` (`tests/input/test_action_map.py`), on a stand-in scene that feeds
    every key event to its map: the action is named for the press only, `just_pressed` is set once.
- **Root Cause**: `ActionMap._bindings_for_event` matched a key-down by its key or scancode alone, and
  `get_actions` returned every match (`src/glitchygames/input/action_map.py`). Nothing in the map knew a
  repeat from a press. The engine did (`HeldPresses.is_repeat_of_held_press`, asked through
  `SceneManager.is_key_repeat`), and used it for its own overlay keys and key capture, but the map never
  asked. `handle_event` was already right for a key the map had seen pressed (`just_pressed` only when not
  held), but set `just_pressed` for the repeat of a key whose press it never saw: one pressed on a pause
  screen or during a transition and still held when the game got its repeats.
- **Test gap**: every ActionMap test made its events by hand and called the map directly, outside a
  running game, so none had a repeat (a repeat is a key-down the engine has already seen down). The
  games' jump tests pressed once or pressed and released; none held a key with repeats on. The goldens
  and demos hold no repeat (all 24 recordings), so a replay never saw one.
- **Fix** (the shared place, no game changed):
  - `ActionMap.get_actions` (so `get_action`) names no action for a key's repeat, and `handle_event` sets
    no `just_pressed` for one (the key still counts as held). The map asks the engine whether the key-down
    being delivered is a repeat: `is_key_repeat_in_the_current_context` in `scenes/scene.py`, which asks
    the context's scene manager (`SceneManager.is_key_repeat`, from `HeldPresses`) without making one;
    outside a running game every key-down is a press.
  - A binding that wants its key's repeats says so: `bind(..., keyboard=... or scancode=...,
    key_repeats=True)`. Each repeat then names the action and sets `just_pressed`, as a press does (a menu
    that moves on while its key is held). Saved as `'key_repeats': True` with the binding and loaded so;
    refused (ValueError) without a key, as SDL repeats no gamepad button. No binding uses it today.
  - Documented: `action_map.py`'s module docstring and `bind`, `get_actions`, `handle_event` docstrings;
    `docs/architecture/event_system.md` ("A held key's repeats are no presses", and the ride's repeat);
    `docs/games/brave_adventurer.md`, `docs/games/clockwork_keep.md`.
- **Which actions relied on repeats**: none. Every ActionMap in the workspace was checked: the games'
  gameplay maps (Brave Adventurer both editions, Clockwork Keep, Mr. Muncher, PaddleSlap, Zombies' title,
  neighborhood, roster and feature card), Brave Adventurer's title menu, the sound-board demo and the
  engine's `GamepadChoice` (pad buttons only). No game or demo with a map turns key repeat on, so none
  could rely on it. Candidates that might want `key_repeats=True` if key repeat is ever turned on: Brave
  Adventurer's title menu `previous`/`next`, the sound board's row up/down (an owner call; left off).
- **Defect class**: a held key's repeats counted as new presses. Property: a key held with repeats yields
  the actions of one press, however long it is held.
  - Invariant: `tests/replay/test_held_keys_act_once_per_press.py` holds every key binding of every game's
    gameplay maps (`GAMEPLAY_ACTION_MAPS`, 42 bindings) with SDL's repeats through the engine, watching
    every ActionMap: the action is named or just pressed on the press (the positive precondition), and no
    map names any action or sets `just_pressed` on any repeat, whichever scene is active by then. Planting
    the defect (the map never told of a repeat) failed 35 of its 42 cases and every held-jump test; the
    7 others (P, Zombies' pause and keypad Enter, PaddleSlap's paddles and Space) do not fail either way:
    the pause screen takes the repeats of a pausing key, and PaddleSlap reads its paddles with `is_held`
    and pauses on Space's release.
  - Not in that invariant (on the fixed path, not held key by key): Brave Adventurer's title menu, Zombies'
    roster and feature card, the sound-board demo.
- **Siblings: other code that acts on a key-down without asking whether it is a repeat** (outside quitting,
  which bugs/2026-12-19-holding-esc-on-the-pause-screen-asks-to-quit-on-every-repeat.md covers centrally):

  | Site | On a repeat | Status |
  | --- | --- | --- |
  | Every `ActionMap` user (above) | named the action | Fixed here |
  | `PauseScene` and `GameOverScene` Space (`_space_pressed` on key-down, act on its release) | a Space held since before the screen opened counts as pressed there, so its release resumes or starts a new game the player never pressed for there | Uncovered; reported, not fixed |
  | `ConfirmationDialogScene` Enter, Space, Esc (`ui/dialogs.py`) | chooses on a repeat of a key held as the dialog opened | Uncovered; reported by the quit record, not fixed |
  | Mascot demo's emote, owl switch and toggles (`mascot_demo/game.py`) | each repeat plays or toggles again | Uncovered; the demo never turns key repeat on |
  | Zombies' intro and attract (any key leaves) | a repeat leaves too | Harmless: leaving twice is leaving once; the title waits for the release (`_still_held`) |
  | Bitmappy's arrows and Ctrl shortcuts (`editor.py`) | navigate or undo again | Left as is: repeating an arrow is what an editor wants; repeat is on only while a text box has the focus |
  | dt demo's Space | sets a flag again | Harmless |
  | Debug overlay F3/F4, key capture (`SceneManager.on_key_down_event`, `Scene._handle_focused_sprite_events`) | already ask `is_key_repeat` | Covered |
  | Text boxes and input boxes | type the repeat | Wanted |

- **Merging with fix/held-escape-quits-once**: that branch notes, for a whole event's delivery, whether it is
  a key's repeat (`SceneManager._delivering_key_repeat`, in `deliver_event`) and drops a quit asked meanwhile.
  This fix asks `SceneManager.is_key_repeat(event=...)`, which both branches keep, from a new module
  function placed before `release_live_voices_in_the_current_context` (that branch adds its
  `quit_in_the_current_context` after it), so the two touch no common line. Once both are on main the map
  could read that flag instead; the answer is the same (`HeldPresses.is_repeat_of_held_press`) for the event
  being delivered.
- **Goldens and demos**: none changed; every golden and bundled demo replays as recorded
  (`uv run glitchygames verify`).
- **Reporter**: Claude (the review of the pause-screen round, reproduced and fixed in the held-jump item)
- **Date Reported**: 2026-12-19
- **Date Resolved**: 2026-12-19
- **Files**: `src/glitchygames/input/action_map.py`, `src/glitchygames/scenes/scene.py`,
  `tests/input/test_action_map.py`, `tests/running_game_support.py` (`hold_key`, `key_repeat_frames`),
  `tests/replay/test_held_keys_act_once_per_press.py`, the Clockwork Keep and Brave Adventurer tests
