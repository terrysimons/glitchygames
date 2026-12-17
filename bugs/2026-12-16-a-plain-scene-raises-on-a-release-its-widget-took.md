# A Plain Scene Raises on a Mouse Release Its Widget Took

- **Description**: Under `--no-unhandled-events`, a click on a button in a scene with no mouse handler
  ran the button's callback and then ended the run with `UnhandledEventError` for the same release.
  Without the flag, which players run, nothing was raised.
- **Status**: Fixed (2026-12-16, `fix/plain-scenes-crash-on-dialogs-and-wheel`)
- **Priority**: Low. The flag is a developer diagnostic, off by default.
- **Root Cause**: the mouse manager sends a release twice, to the button's own handler
  (`on_left_mouse_button_up_event`, ...) and then to `on_mouse_button_up_event`. `Scene` handed the
  first to the sprites under it, and had no handler for the second, so it ended at the stub. The
  sprite made no difference: every one has both handlers (`RootSprite`).
- **Fix** (the owner's choice, 2026-12-16): `Scene.on_mouse_button_up_event` hands the release to the
  sprites under it, as a press is. A release over nothing still raises: the mouse stays strict. A
  sprite that leaves the scene as it takes its button's own release has taken it. `BuiltInScene` goes
  on ignoring the release, now over a real handler: the one exception in
  `tests/scenes/test_builtin_scene.py`.
- **Limits**: a full-screen background sprite is under every release, so a scene with one never
  reports any. A release kept while a pause screen was up is not hit-tested, so it still raises in a
  scene with no handler of its own.
- **Tests**: `tests/engine/test_engine_event_system.py`, `TestAPlainSceneHandsOverAMouseRelease`
  (once each, over another widget, through an override that calls `Scene`'s, over nothing), and
  `tests/ui/test_widgets.py`, `TestEveryWidgetTakesTheWholeMouse` (14 widgets, 5 buttons: all 70
  failed before the fix).
- **Reporter**: Found 2026-12-16 in the work on the slider's value box
- **Date Reported**: 2026-12-16
- **Files**: `src/glitchygames/scenes/scene.py`, `src/glitchygames/scenes/builtin_scene.py`
