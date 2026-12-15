# Built-in Scenes Raise on Events They Do Not Use

- **Description**: Under `--no-unhandled-events`, a built-in engine scene (the pause screen, the
  game-over screen, the dialog scenes) raised `UnhandledEventError` on any event type it did not
  handle itself. A pad unplugged while a game was paused ended the run (Engine wishlist #10,
  plans/2026-11-14-zombies-aint-my-neighbors.md). So did a stick moved, the mouse moved or turned,
  a file dropped, and the pause screen's own resume key (SPACE also reaches
  `on_key_chord_down_event`). The same was true of raw hot-plug events in every game scene that
  did not override them, paused or not. Without the flag, which players run, the stubs return
  silently and nothing a player sees changed.
- **Status**: Fixed (2026-12-14, `fix/pause-screen-handles-device-events`), with the owner's
  choice of options B and A, plus the invariant and the registry-sync fix. The triage report is
  in the Ledger (`.ledger/briefs/item-pause-device-events-report.md`).
- **Priority**: Medium. The flag is a developer diagnostic, off by default, but it was unusable
  with any built-in scene. Zombies' tests turned it off in three places to get around it.
- **Reproduction**: `tests/scenes/builtin_scenes/test_pause_screen.py`,
  `TestThePauseScreenHandlesDeviceEvents`. The stand-in game `DeviceTolerantGame` runs on the
  harness engine with `--no-unhandled-events`, with the stand-in stick and pad. It pauses through
  `Scene.pause()`; one real event arrives through the frame loop while the pause screen is up;
  then the game resumes. Before the fix, `--runxfail` gave 16 failed and 3 passed:
  - JOYDEVICEADDED/REMOVED and CONTROLLERDEVICEADDED/REMOVED/REMAPPED, both layers of a mapped
    pad unplugged, and both plugged in, each raised in `PauseScene`'s inherited stub;
  - eight pad-motion events raised the same way;
  - SPACE raised through `on_key_chord_down_event`;
  - audio devices and `JOYBATTERYUPDATED` already passed.
- **Root Cause**: every `on_*_event` a scene does not override resolves to an `*EventStubs`
  method that calls `events.base.unhandled_event`, which raises when the receiving scene's
  `options['no_unhandled_events']` is set. That is the intended safety net for a game's own
  scenes. A built-in scene is the engine's, though, and a game cannot add handlers to it. The
  built-in scenes overrode only what they act on (keys, gamepad buttons, focus, and a dialog's
  mouse release), so they inherited every other stub.
  - `Scene` itself already passed on the events that arrive whatever the game does (audio
    devices; the display, clipboard, locale and keymap events, #378), but not raw device
    hot-plugs.
  - The dispatch is the same as for an ordinary scene. `SceneManager.__getattr__` only wraps a
    takeover's handler to keep releases and stick values for the paused game (#383).
  - A related defect: the managers dropped the device's proxy, and the engine synchronized
    `input_devices`, only after the scene's raw handler returned. A raising handler left the
    managers and the registry holding a device the devices door had already forgotten.
- **The test gap**: CLAUDE.md said the flag was "on in every test". It is on only in
  `tests/harness.py`'s `mock_game` and at the call sites that pass it. The harness engine
  (`GoldenTraceEngine` under `command_line(...)`), which every pause-screen, dialog and
  member-screen test runs on, never set it. So no test had ever run a built-in scene with the
  flag on. The 250 pause-screen tests, #383's unplug-during-pause cases among them, all ran
  with the flag off.
- **The sweep** (before the fix): every built-in scene × every event type the engine dispatches,
  with the flag on, one real event each through the frame loop, 693 runs.

  | Family | Raised in all nine built-in scenes |
  | --- | --- |
  | Device hot-plug | JOYDEVICEADDED, JOYDEVICEREMOVED, CONTROLLERDEVICEADDED, CONTROLLERDEVICEREMOVED, CONTROLLERDEVICEREMAPPED |
  | Pad motion | JOYAXISMOTION, JOYHATMOTION, JOYBALLMOTION, CONTROLLERAXISMOTION, CONTROLLERTOUCHPADDOWN/MOTION/UP, CONTROLLERSENSORUPDATE |
  | Keyboard | KEYDOWN, KEYUP (the chord handlers) |
  | Mouse | MOUSEMOTION, MOUSEWHEEL, MOUSEBUTTONDOWN with the wheel's buttons 4 and 5; MOUSEBUTTONUP (all but the four input dialogs) |
  | Drop | DROPBEGIN, DROPFILE, DROPTEXT, DROPCOMPLETE |
  | App lifecycle | APP_TERMINATING, APP_LOWMEMORY, APP_WILL/DIDENTERBACKGROUND, APP_WILL/DIDENTERFOREGROUND |
  | MIDI and legacy focus | MIDIIN, MIDIOUT, ACTIVEEVENT |

  Already covered: the audio device, window, clipboard, locale, keymap, text, touch-finger,
  button, quit, user and engine events, plus JOYBATTERYUPDATED (the engine's own). The types the
  engine counts as unimplemented never reach a scene. Not scenes, and covered: the CRT power-on
  and font screens (`follow_device_events` runs with no scene; `GameEngine.__getattr__`
  suppresses), the host, and transitions (they deliver to whichever scene is active).
- **Fix**:
  - **B**: `Scene` handles JOYDEVICEADDED/REMOVED and CONTROLLERDEVICEADDED/REMOVED/REMAPPED with
    a debug log, as it does audio devices (#378's rule). A game learns of devices through
    `on_input_device_added` / `on_input_device_removed`. A game that overrides a raw handler
    still gets the event
    (`tests/engine/test_engine_event_system.py::test_a_game_that_overrides_the_device_handlers_still_receives_them`).
  - **A**: `glitchygames/scenes/unused_events.py` declares `IGNORED_BY_BUILT_IN_SCENES`, each
    ignored handler with its reason. The decorator `ignores_unused_events` gives a built-in scene
    class a no-op only where the class still answers with a base stub, so a real handler (a
    dialog's mouse release) is never replaced. It decorates PauseScene, GameOverScene and the
    four dialog base classes.
  - **Registry sync**: the joystick and controller managers drop a removed device's proxy in a
    `finally`. `GameEngine._synchronizing_input_devices` synchronizes `input_devices` after a
    device event however its handling ends.
  - **Remap during a pause**: deliberately not delivered at the hand-back. A remap changes
    nothing in `input_devices`: the pad keeps its instance id and both layers, and the
    controller layer reads the `CONTROLLER_*` ids through whatever mapping SDL holds. A late
    mapping arrives as CONTROLLERDEVICEADDED, which is kept.
    `test_a_remap_while_paused_changes_nothing_the_game_sees` holds that.
- **The invariant**: `tests/scenes/builtin_scenes/test_builtin_scenes_handle_every_event.py`.
  - It finds every engine `Scene` subclass by walking the installed package, opens each over a
    running stand-in game with the flag on, and sends one real event of every type in the engine's
    `event_handlers` (and each mouse button) through the frame loop. Any `UnhandledEventError`
    fails it, naming the pair. There is no allowlist.
  - A new built-in scene fails `test_every_built_in_scene_has_an_opener` until it gets an opener,
    and the event types are held to the engine's own handler map.
  - Each of the table's 28 entries was removed in turn: each removal failed the invariant, naming
    the pairs.
- **Found and not fixed**: the resume key's release reaches the resumed game's
  `on_key_chord_up_event`. `PauseScene.on_key_up_event` switches back to the game, and
  `KeyboardEventManager` then sends the same release's chord to the scene now active. The game
  gets the chord of a key whose press it never saw, against #383's rule. No workspace game
  handles chords. It is pinned by the strict xfail
  `test_the_resume_keys_release_never_reaches_the_games_chords`, and a to-do is in
  plans/future-work.md.
