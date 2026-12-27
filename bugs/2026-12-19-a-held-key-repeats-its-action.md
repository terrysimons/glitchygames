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
  - `test_p_held_through_the_resume_does_not_pause_again` (Clockwork Keep, Brave Adventurer both
    editions): P pauses, Space resumes, P still held repeats in the game: one pause. The held-P tests
    (`test_a_held_pause_key_pauses_once`) stay as guards; they pass either way, since the pause screen
    takes P's repeats.
  - A key held through a pause screen or a ride is held in the game after, never `just_pressed` on its
    repeat (`tests/scenes/builtin_scenes/test_pause_screen.py`, two tests extended). Before the fix the
    map set `just_pressed` there.
  - `TestIsKeyRepeatInTheCurrentContext`: a key-down asked about after its delivery (Up's press, a repeat
    frame, the release, then `get_actions` on the saved press) is a press; a scene manager registered
    under a subclass of `SceneManager` is asked too.
  - `test_a_map_saved_before_the_flag_acts_once_per_press`: a map saved before `key_repeats` existed,
    loaded into a running scene, acts once per held key.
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
    no `just_pressed` for one (the key still counts as held). The map asks the engine whether a repeat
    is being delivered right now: `is_key_repeat_in_the_current_context` in `scenes/scene.py` asks every
    scene manager of the context, whatever class it is registered under, without making one
    (`SceneManager.is_key_repeat_being_delivered`). That is the note `deliver_event` keeps for each
    event's delivery (`_delivering_key_repeat`), the same one `quit_game` reads, so the map and the quit
    gate share one mechanism. Outside a delivery (a saved event asked about later, a test calling the map
    directly) and outside a running game every key-down is a press. A first version asked
    `SceneManager.is_key_repeat` at any time, which compares with the last key-down noted and so stayed
    True for a saved press after a later repeat and its release (the review's I1).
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
  - Invariant: `tests/replay/test_held_keys_act_once_per_press.py` finds every scene of the games and
    demos that builds ActionMaps from their code (`action_map_scenes` in
    `tests/replay/golden_replay_controls.py`: each scene class with a `_create_action_map(s)` factory, own
    or inherited), checks both ways against the source (an `ast` scan that reads ActionMap however it is
    spelled: an aliased or relative import, a module's attribute, a subclass): no game or demo makes a
    map outside a factory, and every class or function that owns a factory or makes a map is a scene
    found (owners that are no scene are named with their reason; none today). It holds each
    key binding (72, in 12 scenes: the gameplay maps, Brave Adventurer's title, Zombies' title, roster
    screens, feature card and game over, the sound-board demo) with SDL's repeats through the engine,
    watching every ActionMap: the action is named or just pressed on the press (the positive
    precondition), and no map names an action or sets `just_pressed` on a repeat unless that binding asks
    for repeats (`key_repeats=True`), whichever scene is active by then. A case whose repeats reach no map
    must be listed with its reason (`REPEATS_REACH_NO_MAP`: the 13 keys whose press opens the pause
    screen), so none passes on nothing. Two base scenes that cannot start alone are held through a
    subclass inheriting their factory (checked). Planting the defect failed 53 of the 72 cases; the 19
    others are the 13 pausing keys, PaddleSlap's five (paddles read with `is_held`, pause on Space's
    release) and Zombies' feature card Backspace (it leaves the card on the press). `GamepadChoice` is
    not covered: it binds pad buttons only, which SDL does not repeat.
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

- **One mechanism with the held-Escape fix**: this fix ships in one branch with
  bugs/2026-12-19-holding-esc-on-the-pause-screen-asks-to-quit-on-every-repeat.md, and the map reads that
  fix's delivery note (above), so a quit and an action are refused for the same repeats.
- **Goldens and demos**: none changed; every golden and bundled demo replays as recorded
  (`uv run glitchygames verify`).
- **Reporter**: Claude (the review of the pause-screen round, reproduced and fixed in the held-jump item)
- **Date Reported**: 2026-12-19
- **Date Resolved**: 2026-12-19
- **Files**: `src/glitchygames/input/action_map.py`, `src/glitchygames/scenes/scene.py`,
  `tests/input/test_action_map.py`, `tests/running_game_support.py` (`hold_key`, `key_repeat_frames`),
  `tests/replay/test_held_keys_act_once_per_press.py`, the Clockwork Keep and Brave Adventurer tests
