# Plain Scenes Raise on Key Chords and Window Focus

- **Description**: Under `--no-unhandled-events`, any key press or release ended the run of
  almost every game, and so did a focus change (one arrives as a game starts). A game had to
  define `on_key_chord_down_event`, `on_key_chord_up_event` and `on_active_event` to survive, and
  no game, demo or app did. Without the flag, which players run, the stubs return silently and
  nothing a player sees changed.
- **Status**: Fixed (2026-12-15, `fix/scene-defaults-for-chords-and-focus`), to the design the
  owner approved, with the flag on for every real-engine test.
- **Priority**: Medium. The flag is a developer diagnostic, off by default, but it was unusable.
- **Reproduction**: `tests/engine/test_engine_event_system.py`,
  `TestAPlainSceneWithUnhandledEventsRaising`. A game with no event handler runs on the harness
  engine from `start()` with the flag on, and gets a key press, its release and the focus lost
  and regained, one a frame; each event is also sent alone. Before the fix: 5 failed (the run,
  KEYDOWN, KEYUP and both ACTIVEEVENTs), 4 passed.
- **Root Cause**: two events arrive whatever the game does, and `Scene` left both to the stubs,
  which report them (`events.base.unhandled_event`).
  - `KeyboardEventManager`'s proxy sends every key press and release a second time as a chord,
    with the keys held, whether or not the game uses chords.
  - pygame posts ACTIVEEVENT itself with each focus or pointer-enter change. The window focus
    events, which `Scene` handles, replace it.
- **The test gap**: the flag was on only in `tests/harness.py`'s `mock_game` and where a test
  passed it, so no test ran a real game with it on and pressed a key.
- **The sweep** (before the fix): a recorder in `unhandled_event` logged every would-be raise
  across the suite on the dummy driver. 999 real-engine tests would have raised:

  | Tests | Event | Where |
  | --- | --- | --- |
  | 694 | key chords | every game, demo and app, and most test scenes |
  | 284 | ACTIVEEVENT | every plain scene run through a real frame loop |
  | 23 | MIDIIN | `tests/replay/playback_fixtures.py` `CountingScene` |
  | 1 | MOUSEMOTION | Zombies' `NeighborhoodScene` |
  | 1 | JOYAXISMOTION | `tests/stand_in_harness_games.py` `PadReadoutScene` |

  Four tests had both of the first two; the last three rows are the 25 with neither. Behind the
  chords, the same tests also left MOUSEMOTION and MOUSEBUTTONUP unhandled in `DrawingFireScene`
  (23 tests) and in a few test scenes.
- **Fix**:
  - `Scene` takes `on_key_chord_down_event`, `on_key_chord_up_event` and `on_active_event` with a
    debug log, as it does audio devices and raw hot-plugs. A game that overrides one still gets
    the event, with the keys held.
  - `BuiltInScene`'s own no-ops for the three are removed: `Scene` has handlers now, and
    `tests/scenes/test_builtin_scene.py` holds that each of its no-ops stands over a stub.
  - Mouse, MIDI, stick and hat events stay strict. Each scene the sweep found ignoring one says
    so with a no-op handler, after checking that it is meant to: Drawing Fire reads the mouse
    from the input snapshot (`players.device_intent`), Zombies is played with the keyboard and
    pads, and the test scenes read polled input or the engine's pump. Two more were found by
    reading, where no test sends the event: Drawing Fire reads a pad's axes from the snapshot too,
    and every Zombies screen ignores the mouse's motion, clicks and wheel (`PadTolerantScene`).
    Most other games and demos still raise on the mouse: the strict design (plans/future-work.md).
- **The gap closed**: `tests/unhandled_events_raise.py` turns the flag on for every game a test
  starts in its own process and for the children that replay goldens and bundled demos;
  `tests/test_harness_raises_on_unhandled_events.py` fails, by the options of running games, if
  that stops. It could not reach a replay before: a recording's header stores
  `no_unhandled_events` (False in all 22 committed recordings that hold options), and
  `apply_recorded_options` (`src/glitchygames/replay/driver.py`) put it over the replay's own
  command line. The option is in `REPLAY_LOCAL_OPTIONS` now, so a replay follows its own flag; the
  recordings are unchanged. Players see no change: the flag is off by default.
- **Not done** (plans/future-work.md): games that tests start in a child process with a command of
  their own, and live play with the flag, which still stops many games on the mouse.
