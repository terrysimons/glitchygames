# The Multi-Line Text Box Does Not Wrap the Text It Is Built With

- **Description**: `MultiLineTextBox(text=...)` never wraps that text: a long line runs past the
  box's edge. Its scrollbar does not count the text's lines, and a text taller than the box starts
  at its top, not scrolled to its end as an assigned text does. Assigning the same text again
  changes nothing; any edit puts it right.
- **Status**: Fixed (2026-12-15, `feature/widget-explicit-callbacks`)
- **Priority**: Low. Bitmappy builds its box with `''`; the only other user,
  `scripts/ai_query_inspector.py`, passes texts that fit on one line.
- **Reproduction** (2026-12-15, macOS, dummy driver), a 120x200 box:

  | Text | Given to the constructor | Assigned to `text` |
  | --- | --- | --- |
  | `'a small red cat with a very long tail'` | 1 line | 3 lines |
  | 20 short lines | scrolled by 0, the scrollbar counts 1 line | scrolled by 9, counts 20 |

- **Root Cause**: `__init__` sets `_original_text` and `_text` to the text, then assigns
  `self.text`. The setter does its work only when the value differs from `_original_text`, so it
  does nothing. Removing the first two lines is not enough: the setter measures with the font and
  updates the scrollbar, and both are made further down.
- **Test gap**: the wrap tests assign `text` after building the box.
- **Defect class**: a constructor that fills the fields a setter compares with, so the setter skips
  its work.
- **Fix**: `__init__` starts with empty texts and assigns the given one last, when the font and the
  scrollbar are there, so it goes through the setter as any other does.
- **Test**: `tests/ui/test_multiline_textbox.py`,
  `test_text_given_to_the_constructor_is_as_if_assigned` (texts, scrollbar, cursor and pixels).
- **Related**: `bugs/2026-12-15-multi-line-text-box-submits-its-wrapped-text.md` (the same two
  fields; its fix does not mend this).
- **Reporter**: Found by the second review of the widget callbacks work
- **Date Reported**: 2026-12-15
- **Files**: `src/glitchygames/ui/text_widgets.py` (`MultiLineTextBox.__init__`, the `text` setter)
