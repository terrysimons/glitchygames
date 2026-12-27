# Escape in a Text Box Quits the Game

- **Description**: in Bitmappy, type in a slider's text box, the AI text box or the film strip's
  rename box and press Escape to cancel: the edit ends, and Bitmappy quits (or, with unsaved
  changes, asks if it should). A Q typed in the rename box quits too. Any scene with a text box that
  Escape leaves does the same.
- **Status**: Fixed 2026-12-16
- **Priority**: High. The key that cancels an edit ends the program.
- **Reproduction** (2026-12-16, macOS, dummy drivers, posted keys in the running editor): click the
  red slider's text box, type 20, press and release Escape. `quit_requested` is True a frame later;
  with an unsaved pixel the quit prompt opens instead.
- **Root Cause**: a scene quits on the release of Escape or Q if it saw the press and nothing has the
  focus. The scene manager recorded every press (`Scene.record_key_press`), the ones a text box took
  included. Escape's press ends the editing, so at the release nothing has the focus and the press
  is on record. The editor's handlers return early "to prevent game quit", but that only stops the
  press from going further; the release was never theirs. The rename box is no sprite with
  `is_active`, so it never held the quit keys back at all.
- **Fix**: a key pressed while the scene takes text (`Scene.has_keyboard_focus()`: a sprite has the
  keyboard focus) is not recorded, so its release cannot quit. The editor's `has_keyboard_focus` also
  counted an animation being renamed, until the film strip's sprite took the focus itself
  (bugs/2026-12-16-the-rename-box-keeps-the-keys-after-a-click-elsewhere.md). With no text box
  active, Escape and Q quit as before.
- **Tests**: `TestEscapeInATextBoxOnlyCancelsTheEdit` in
  `src/apps/bitmappy/tests/test_bitmappy_slider_manager.py` (each text box, saved and unsaved, and
  the next Escape quits) and
  `TestATypedValueInAnyScene::test_escape_cancels_the_edit_and_the_next_one_quits` in
  `tests/ui/test_ui_sliders.py` (a plain scene).
- **Test gap**: the tests of Escape in a text box sent only the press to a handler and checked the
  text. The tests of quitting sent a release with no text box open. None sent both to a running
  game with a box being edited.
- **Defect class**: a press one owner took whose release another acts on. Its sibling, a press that
  closes a dialog, was fixed the day before
  (bugs/2026-12-15-escape-pressed-and-let-go-in-one-frame-closes-the-dialog-and-the-game.md).
- **Reporter**: Found while triaging the typed slider value
- **Date Reported**: 2026-12-16
- **Files**: `src/glitchygames/scenes/scene.py` (`record_key_press`, `has_keyboard_focus`),
  `src/apps/bitmappy/src/bitmappy/editor.py` (`has_keyboard_focus`)
