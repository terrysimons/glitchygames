# A Click in a Scrolled Multi-Line Text Box Lands on the Wrong Line

- **Description**: in a `MultiLineTextBox` scrolled down, a click puts the cursor as many lines too
  high as the box is scrolled. The view then jumps up to the cursor, and typing goes into the wrong
  line. In Bitmappy, this is any AI prompt or sprite description taller than the prompt box.
- **Status**: Open
- **Priority**: Medium. Every click on the text of a scrolled box; the jump shows it.
- **Reproduction** (2026-12-15, macOS, dummy drivers, key and mouse events through the running
  editor's frame loop): type 20 lines, `line 0` to `line 19`, in the prompt box. It shows 10 and is
  scrolled by 10, so the top one is `line 10`. Click the start of that line, between `l` and `i`:
  the cursor goes to `line 0`, after its `l`, and the box scrolls to the top. Typing `x` makes the
  first line `lxine 0`; `line 10` is unchanged.
- **Root Cause**: `on_left_mouse_button_down_event` takes the line from the click's height in the box
  (`y_rel // line_height`) and uses it as an index into all the wrapped lines. It never adds
  `scroll_offset`, the first line drawn, which `_render_visible_lines` and the cursor's drawing use.
- **Test gap**: the click tests use boxes that are not scrolled, where the two lines are the same.
- **Defect class**: a position on the screen used as a position in the content, without the scroll.
- **Reporter**: Found by the review of the widget callbacks work (the same before it)
- **Date Reported**: 2026-12-15
- **Files**: `src/glitchygames/ui/text_widgets.py` (`MultiLineTextBox.on_left_mouse_button_down_event`)
