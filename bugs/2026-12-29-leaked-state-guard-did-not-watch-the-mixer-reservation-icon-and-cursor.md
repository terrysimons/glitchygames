# The Leaked-State Guard Did Not Watch the Mixer's Reservation, the Window Icon or the Cursor's Shape

- **Description**: `tests/leaked_state_guard.py` failed a test that left key repeat, text input,
  the cursor's visibility, freetype's default resolution and other process-wide state changed, but
  not three more pygame settings: `pygame.mixer.set_reserved`, `pygame.display.set_icon` and
  `pygame.mouse.set_cursor`. A test that set one passed it to every later test on its worker.
  (Text input and the cursor's visibility were already watched when this item began; the row in
  plans/future-work.md predated that.)
- **Status**: Fixed (2026-12-29, branch `fix/leaked-state-guard-watches-more-settings`).
- **Priority**: Low (no current test was found leaking one; see Evidence).
- **Root Cause**: pygame-ce 2.5.8 reads back only the mouse cursor (`mouse.get_cursor`); the
  reserved channel count and the icon have no reader, and the engine also sets all three as it
  runs, so a plain before/after comparison could not tell a test's write from an engine run's.
- **Fix**: `tests/recorded_pygame_settings.py` wraps the three setters in the test process only
  (installed by `tests/harness.py`; a player's run never loads it) and notes each call, its value
  and whether its caller was in `glitchygames.` (the engine). `watch_recorded_settings` fails a
  test that made a call from elsewhere and left the value changed: the reservation by the last value
  a test set (the harness's `release_channels` hands the mixer's reservation back before the check),
  the icon by identity (it cannot be put back; told), the cursor by SDL's own answer against
  `TEST_MOUSE_CURSOR`, which every test starts on (SDL's default system cursor cannot be built
  again on the dummy driver, so it could not be the baseline) and is put back.
- **Test gap**: The settings had no reader, no planted-leak case and no sweep for tests that set them.
- **Invariant**: `PLANTED_LEAKS` in `tests/test_leaked_state_guard.py` plants each ('the mixer
  reserved channels', 'the window icon', 'the mouse cursor'); each fails without the watch (proved by
  taking it out). `test_what_the_engine_sets_as_it_runs_is_not_a_leak` holds the other side.
- **Files**: `tests/recorded_pygame_settings.py`, `tests/leaked_state_guard.py`,
  `tests/engine_written_state.py`, `tests/harness.py`, `tests/test_leaked_state_guard.py`.
- **Not watched, by limit**: a caller that bound a setter before the wrapper was installed
  (`from pygame.display import set_icon`); the icon's put-back.
