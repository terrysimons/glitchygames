# The Delete Animation and Delete Frame Dialogs Leave Key Repeat On

- **Description**: In a Delete Animation or Delete Frame dialog (Bitmappy), any key let go while
  the dialog's text box is active turns SDL key repeat on (200 ms delay). Nothing turns it off:
  not the box losing focus, not the dialog's confirm or cancel, not the hand-back to the editor.
  The editor, and anything after it in the process, then gets repeated KEYDOWNs for a held key.
- **Status**: Open. Found 2026-12-13 while writing the hand-back invariant on
  `fix/input-changed-while-paused-reaches-the-game`; not fixed there (the owner, 2026-12-13).
- **Priority**: Low. Bitmappy's editor reads most keys on their press or from polled input, so
  a repeated press is mostly harmless today; a held arrow or shortcut key may act more than
  once after one of these dialogs.
- **Reproduction**: `tests/scenes/builtin_scenes/test_pause_screen.py`,
  `TestEveryHandBackEndsInTheDevicesRealState`, the `delete-animation-dialog` and
  `delete-frame-dialog` key cases: the game holds RIGHT, the dialog opens, RIGHT is let go while
  it is up, the dialog is cancelled. Without the class's `restore_key_repeat` fixture the
  harness's leaked-state guard (`tests/leaked_state_guard.py`) fails the test: key repeat went
  from (0, 0) to (200, 200). The fixture is there so those cases test the hand-back; it is the
  same work-around `tests/ui/test_dialogs.py` already carries (`restore_key_repeat`).
- **Root Cause**: `InputBox.on_key_up_event` (`src/glitchygames/ui/inputs.py`) calls
  `pygame.key.set_repeat(200)` on every key-up while the box is active, and
  `InputBox.deactivate` does not undo it. `DeleteAnimationDialogScene` and
  `DeleteFrameDialogScene` (`src/glitchygames/ui/dialogs.py`) build their box with
  `InputDialog` and hand back through `scene_manager.switch_to_scene(self.previous_scene)`
  without restoring the setting. The text widgets in `ui/text_widgets.py` turn repeat off again
  when they lose focus; this box does not.
- **Test gap**: the dialog tests restore key repeat in an autouse fixture, so the leak was
  hidden instead of checked: no test asserts the setting after a dialog closes.
- **Defect class**: process-wide settings a scene or widget changes (key repeat, text input, the
  mouse cursor's visibility or grab) not put back when it loses focus or hands back.
  Sweep not done on this branch.
- **Fix options** (for the owner): the box turns repeat on when it gets the focus and off when
  it loses it (as `text_widgets.py` does), and the dialogs deactivate their box on hand-back;
  or the dialog scenes save the setting when they open and restore it at the hand-back.
- **Reporter**: Claude (hand-back invariant, the pause-held-input fix)
- **Date Reported**: 2026-12-13
- **Files**: `src/glitchygames/ui/inputs.py` (`InputBox.on_key_up_event`, `deactivate`),
  `src/glitchygames/ui/dialogs.py` (`DeleteAnimationDialogScene`, `DeleteFrameDialogScene`),
  `tests/ui/test_dialogs.py` and `tests/scenes/builtin_scenes/test_pause_screen.py`
  (`restore_key_repeat`)
