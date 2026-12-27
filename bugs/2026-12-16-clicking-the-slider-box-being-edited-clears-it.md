# Clicking the Slider Box Being Edited Clears It

- **Description**: type 20 in a slider's text box and click the box again: the 20 is gone. The box is
  still being edited, now empty, and leaving it then shows the old value.
- **Status**: Fixed 2026-12-16
- **Priority**: Low. The typed text is lost, but the box shows that it is.
- **Reproduction** (2026-12-16, macOS, dummy drivers, posted input, in Bitmappy and in a plain scene):
  click the red slider's text box, type 20, click the box: its text is empty.
- **Root Cause**: the box's press handler (`handle_text_click` in `SliderSprite._init_text_sprite`) started
  an edit, which clears the text, on every press, without asking whether one was under way.
- **Fix**: a press in the box being edited changes nothing. Placing the cursor by a click is not part of
  it: single-line boxes have no shared cursor editing.
- **Tests**: `test_a_press_in_the_box_being_edited_keeps_what_was_typed` in `tests/ui/test_ui_sliders.py`
  and `test_a_click_in_the_box_being_edited_keeps_what_was_typed` in
  `src/apps/bitmappy/tests/test_bitmappy_slider_manager.py` (read off the screen).
- **Test gap**: every test clicked the box once, to open it.
- **Defect class**: a press that opens an edit and restarts the one under way. The film strip's rename box
  did it too (bugs/2026-12-16-the-rename-box-keeps-the-keys-after-a-click-elsewhere.md). `InputBox` and
  `MultiLineTextBox` keep their text.
- **Reporter**: Found while triaging the typed slider value
- **Date Reported**: 2026-12-16
- **Files**: `src/glitchygames/ui/sliders.py`
