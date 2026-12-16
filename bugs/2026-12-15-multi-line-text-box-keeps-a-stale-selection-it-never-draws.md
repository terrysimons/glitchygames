# The Multi-Line Text Box Keeps a Stale Selection It Never Draws

- **Description**: `MultiLineTextBox` does not draw its selection, and keeps it when the text or the
  cursor changes by anything but Left, Right, Cut, Delete or Ctrl+D. A selection made earlier, and
  seen nowhere, then decides what the next Delete, Cut or Copy takes. In Bitmappy's AI prompt box,
  Delete removes words far from the cursor.
- **Status**: Fixed (2026-12-16, branch `fix/text-box-selection-and-clicks`; the PR number goes here)
- **Priority**: Medium. It loses typed text with nothing on screen to warn of it, but only after a
  selection.
- **Reproduction** (2026-12-15, macOS, dummy drivers, key and mouse events through the running
  editor's frame loop, a stand-in clipboard). The prompt box holds `hello brave world`:

  | Select | Then | Result | Expected |
  | --- | --- | --- | --- |
  | `hello` (Shift+Right) | click after `world`, Delete | `' brave world'` | nothing is removed |
  | all (Ctrl+A) | type `z`, Ctrl+C | the box holds `hello brave worldz`, the copy `hello brave world` | `z` replaces the text |
  | `hello` | click before it, type `abc`, Ctrl+X | cuts `abche`, leaves `llo brave world` | the click ends the selection, so the cut takes the whole text |
  | `hello` | Backspace | `hell brave world`, positions 0 to 5 still selected | `hello` is removed |

  The box's picture is the same with `hello` selected and with nothing selected.
- **Root Cause**: `selection_start` and `selection_end` are positions in the typed text. Only
  `on_key_down_event` (Left, Right, Ctrl+D), `_handle_cut` and `_handle_delete_selection` clear
  them. By reading, these do not: `on_left_mouse_button_down_event`, `_handle_text_insert`,
  `_handle_return_key`, `_handle_backspace_key`, `_handle_paste`, Up and Down, and the `text` setter
  (a prompt or description the program puts in the box). `_render_visible_lines` never reads them.
- **Test gap**: the selection tests select and then copy, cut or delete at once; none moves the
  cursor or edits in between, and none looks at the pixels.
- **Defect class**: positions kept after the text they point into changed.
- **Reporter**: Found by the review of the widget callbacks work (the same before it)
- **Date Reported**: 2026-12-15
- **Files**: `src/glitchygames/ui/text_widgets.py` (`MultiLineTextBox`)
- **Fix**: one place decides what happens to the selection. Cursor moves go through `_move_cursor`
  (a click, Left, Right, Up, Down end the selection) and every edit through `_replace_range`
  (typing, Return, Backspace, Delete, paste and cut replace or remove the selected text); the
  `text` setter ends it for other text. `_render_visible_lines` draws it
  (`_selection_highlight_rectangles`, in the focused border's color, under the text). `cursor_pos`
  is a property that keeps the cursor within the text and leaves the selection alone.
- **Tests**: `TestThePromptBoxSelection` (the four rows, the picture, the click) in
  `src/apps/bitmappy/tests/test_bitmappy_editor_scene.py`; `TestTheSelectionEndsAndIsReplaced`,
  `TestTheSelectionIsDrawn` and `TestTheBoxAgreesWithAPlainTextEditor` (seeded random input against
  a plain model of a text editor, with planted defects; saved failing seeds in
  `tests/ui/fixtures/regressed_seeds/multi_line_text_box_invariant.json`) in
  `tests/ui/test_multiline_textbox.py`.
- **Not done** (plans/future-work.md, "Multi-line text box: more of what text editors do"): Left or
  Right jumping to the selection's edge, drag, double-click and Shift+click selection, Shift+Up and
  Shift+Down, undo.
