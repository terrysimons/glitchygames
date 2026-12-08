# SDL's Joystick Battery Update Was Counted as Unhandled and Logged as "UNKNOWN (1543)"

- **Description**: In the owner's hand test (a DualSense on macOS) event type 1543 arrived twice,
  was logged as `UNKNOWN (1543)` with a long debug block ("process_unimplemented_event received
  event type 1543 (Unknown)", the event dict, the controller count), and was listed under
  "Unhandled events" at exit.
- **Status**: Fixed (2026-12-07, `fix/engine-names-joystick-battery-event`).
- **Priority**: Low: noise and a false "unhandled" entry; no gameplay effect.
- **Root Cause**: 1543 is 0x607, `SDL_JOYBATTERYUPDATED` (SDL 2.24+). pygame-ce 2.5.8 (SDL 2.32.10)
  has no name or constant for it and passes it with no fields (`pygame.event.event_name` answers
  `Unknown`). The engine builds its handler table from pygame's names (`supported_events`), so
  the type had no entry and went to `process_unimplemented_event`, which carried a debug block
  written for exactly this number (`UNKNOWN_SDL2_EVENT_TYPE_1543`, since #71).
- **Evidence**: A real SDL event pushed with `SDL_PushEvent` (ctypes, pygame's bundled
  libSDL2) came back from `pygame.event.get()` as `(1543, 'Unknown', {})`. pygame-ce on PyPI is
  still 2.5.8, so no newer release names it. The same probe shows 0x150 (`SDL_DISPLAYEVENT`),
  0x305 (`SDL_TEXTEDITING_EXT`), 0x1200 (`SDL_SENSORUPDATE`), 0x800 and 0x801 (the dollar gesture
  types) arriving the same way. `SDL_POLLSENTINEL` (0x7F00) never reaches pygame.
- **Fix**: `events.JOYBATTERYUPDATED` (`SDL_ONLY_EVENT_TYPE_NAMES`, `event_type_name()` in
  `events/base.py`), in `JOYSTICK_EVENTS`; `process_joystick_event` handles it as a no-op (the
  engine reads no battery level); recordings, the unhandled table and logs use the engine's name;
  replays block it at SDL and hold it for the live game during a playback scope. The 1543 debug
  block and its constant are removed: they served no other event.
- **Test gap**: Nothing required that a type SDL delivers has a decision behind it: the handler
  table was derived from pygame's names, so a type pygame does not name was invisible to every
  test, and the two tests that existed asserted the debug logging of the unhandled path itself.
- **Invariant**: `TestSdlOnlyEvents` in `tests/engine/test_game_engine.py`: the battery event is
  handled through the real dispatch and leaves no unhandled record (failed before the fix:
  `process_events()` returned False); every SDL type pygame-ce names is routed in the engine's
  table, and the ones whose handler declines them are listed with a reason
  (`DELIBERATELY_IGNORED_EVENT_TYPES`); every engine-named type is one pygame still does not name.
  Also `tests/test_recording.py` (the record's name) and `tests/world/test_gameplay_replay.py`
  (blocked during a replay, held during a scope).
- **Files**: `src/glitchygames/events/base.py`, `events/__init__.py`, `engine/game_engine.py`,
  `engine/__init__.py`, `recording.py`, `replay/input_blocking.py`, `replay/playback.py`,
  `docs/architecture/event_system.md`, `plans/future-work.md`.
- **Defect class and sweep**: Property: an SDL event type the engine can receive has a name and a
  decision (handled, or deliberately ignored), and a type pygame-ce cannot name is not invisible.
  Siblings. Covered: every type pygame-ce 2.5.8 names (72 below `USEREVENT`) is in the handler
  table; the 9 that nothing handles (`NOEVENT`, `LOCALECHANGED`, `CLIPBOARDUPDATE`,
  `RENDER_TARGETS_RESET`, `RENDER_DEVICE_RESET`, `KEYMAPCHANGED`, `MULTIGESTURE`,
  `WINDOWDISPLAYCHANGED`, `WINDOWICCPROFCHANGED`) are listed in the test with reasons, and counted
  as unhandled without raising. Uncovered (named by no one; counted as unhandled if they arrive):
  `SDL_DISPLAYEVENT` 0x150, `SDL_TEXTEDITING_EXT` 0x305, `SDL_SENSORUPDATE` 0x1200,
  `SDL_DOLLARGESTURE` 0x800, `SDL_DOLLARRECORD` 0x801, and `SDL_CONTROLLERSTEAMHANDLEUPDATED`
  (Steam only; not probed). The first two are the likeliest next hand-test finds (a monitor
  change, an IME composition). One table, `SDL_ONLY_EVENT_TYPE_NAMES`, takes each as one line.
