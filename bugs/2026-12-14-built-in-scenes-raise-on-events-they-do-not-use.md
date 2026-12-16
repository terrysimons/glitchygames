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
  - **A**: `BuiltInScene` (`glitchygames/scenes/builtin_scene.py`), a `Scene` declaring a silent
    handler, with the stub's signature and its reason as its docstring, for each of the 28 event
    handlers no built-in scene uses. PauseScene, GameOverScene and the four dialog base classes
    stand on it; a scene that uses one overrides it (the input dialogs' mouse release). The first
    version set no-ops onto the classes with a decorator and `setattr`, which the type checkers
    could not see (review round 1, I1). `tests/scenes/test_builtin_scene.py` holds each handler
    to a stub `Scene` falls through to, so a real handler `Scene` gains later is never hidden
    (planted: a real `Scene.on_mouse_wheel_event` fails it).
  - **A game's own subclass of a built-in scene** inherits the silent handlers, so the flag no
    longer reports those events in it: PaddleSlap's `PaddleSlapGameOverScene`, Clockwork Keep's
    `ClockworkKeepVictoryScene` and Mr. Muncher's `MrMuncherGameOverScene` (each a
    `GameOverScene`). The owner's call (review round 1, M4).
  - **Registry sync**: the joystick and controller managers drop a removed device's proxy in a
    `finally`. `GameEngine._synchronizing_input_devices` synchronizes `input_devices` after a
    device event however its handling ends: added and removed, joystick and controller, each
    pinned by a test whose scene handler raises (each wrapper planted out fails its test). If the
    sync itself raises, the handler's error survives as its `__context__`.
  - **Remap during a pause**: deliberately not delivered at the hand-back. A remap changes
    nothing in `input_devices`: the pad keeps its instance id and both layers, and the
    controller layer reads the `CONTROLLER_*` ids through whatever mapping SDL holds. A late
    mapping arrives as CONTROLLERDEVICEADDED, which is kept.
    `test_a_remap_while_paused_changes_nothing_the_game_sees` holds that.
- **The invariant**: `tests/scenes/builtin_scenes/test_builtin_scenes_handle_every_event.py`.
  - It imports every module of the installed package (`pkgutil.walk_packages`), takes every
    engine `Scene` subclass by module and qualified name, opens each over a running stand-in
    game with the flag on, and sends one real event of every type in the engine's
    `event_handlers` through the frame loop, plus each mouse button, a drag and its drop with
    each of the three buttons, and a hat let back to the center. Any `UnhandledEventError` fails
    it, naming the pair. There is no allowlist.
  - A new built-in scene fails `test_every_built_in_scene_has_an_opener` until it gets an opener,
    and the event types are held to the engine's own handler map.
  - Each of the 28 ignored handlers was removed in turn: each removal failed the invariant,
    naming the pairs (rerun for `BuiltInScene`'s `on_mouse_wheel_event`: 10 failed, every engine
    scene and `BuiltInScene` itself).
- **Found here, fixed 2026-12-15** (`fix/one-event-stays-with-one-scene`): the resume key's release
  reached the resumed game's `on_key_chord_up_event`. `PauseScene.on_key_up_event` switched back
  to the game, and `KeyboardEventManager` then sent the same release's chord to the scene now
  active. The game got the chord of a key whose press it never saw, against #383's rule.
  - **What a player saw**: in Bitmappy, the Cancel or Confirm click of a delete dialog reached the
    editor, which gave the keyboard to the AI prompt box. The next letters were typed there and
    Ctrl+Z undid nothing (8 of 8 cases in the real editor).
  - **Fix** (the owner's choice): scenes change between events, never during one. A
    `switch_to_scene` call in an event handler waits until that event is over
    (`SceneManager.deliver_event`, docs/architecture/event_system.md).
  - **Invariant**: `tests/scenes/test_one_event_one_scene.py` sends every event type of the
    engine's handler map, each mouse button, a drag and a drop, with a switch planted in each
    handler in turn: all of one event's handlers run on one scene. 18 of its cases failed before
    the fix. One exception is named there: the old scene's sprite is told by the next motion that it
    lost the mouse focus (plans/future-work.md).
  - **No half-made change**: `unpause()` and `stop()` did part of their work at once and left the
    switch to `switch_to_scene`. In an event both now wait whole (`SceneManager.unpause_scene`,
    `terminate`). The first version of the fix left `unpause()` half deferred, so a takeover that
    resumed in its raw device handler lost that device change for the game (the review found it).
    The invariant now also plants `unpause()` in every handler.
  - The strict xfails named below are ordinary tests now, joined by
    `test_the_prompt_box_stays_inactive_and_control_z_undoes` in Bitmappy's tests.
- **Its defect class, swept** (review round 1, M6; the table is as found, before the fix of
  2026-12-15): a manager sends one event to several scene handlers through the scene manager,
  which looks the active scene up again before each, so a scene that switched away at once
  (`switch_to_scene`, not `next_scene`) inside the first sent the rest to the scene it
  switched to. Every such site (an AST walk of `glitchygames/events/` for handlers calling
  `self.game.*` with another handler), and each built-in scene that switches at once:

  | Site | Handlers, in order | A built-in scene switching at once in the first | Status |
  | --- | --- | --- | --- |
  | `keyboard.py` `on_key_up_event` | key up, then chord up | PauseScene (SPACE resumes); GameOverScene (SPACE, `play_again`) | **Bug**, fixed 2026-12-15: `test_the_resume_keys_release_never_reaches_the_games_chords`, `test_the_restart_keys_release_never_reaches_the_new_games_chords` (`assert [('up', 32)] == []`) |
  | `mouse.py` `on_mouse_button_up_event` | button's own up, then generic up, then the drop after a drag | DeleteAnimationDialogScene, DeleteFrameDialogScene (Cancel and Confirm switch back inside the left release) | **Bug**, fixed 2026-12-15: `test_a_delete_dialogs_button_click_never_reaches_the_game`, 4 cases (`assert [('generic', 1)] == []`); the drop after a drag followed the same path |
  | `mouse.py` `on_mouse_button_up_event`, the other dialogs | as above | none: InputConfirmationDialogScene (`dismiss`) and ConfirmationDialogScene (`choose`) hand back through `next_scene`, at the frame's end | Covered (probed: the game got no release) |
  | `keyboard.py` `on_key_down_event` | key down, then chord down | none: no built-in scene switches on a press (GameOverScene's Esc and Q quit) | Not reached by an engine scene; a game switching at once on a press would leak its chord |
  | `mouse.py` `on_mouse_button_down_event` | generic down, then the button's own (or scroll) | none | Not reached by an engine scene |
  | `mouse.py` `on_mouse_motion_event`, `on_mouse_drag_event`, `on_mouse_drop_event` | motion, focus, drag; generic drag or drop, then the button's own | none: no built-in scene switches on motion, drag or drop | Not reached by an engine scene |
  | Engine device add and remove (`_synchronizing_input_devices`) | raw device handler, then `on_input_device_added`/`_removed` | none: `Scene`'s raw handlers only log | Not reached by an engine scene |
  | Joystick, controller, touch, text, window, drop, app, MIDI and audio managers | one scene handler per event | n/a | Not in the class |

  Every row is covered by the invariant above since 2026-12-15, the rows no engine scene reached
  included: the rule is in the one path every event takes, not in the managers.
