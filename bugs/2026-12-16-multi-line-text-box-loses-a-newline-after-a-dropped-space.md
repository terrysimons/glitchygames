# The Multi-Line Text Box Loses a Newline After a Space the Wrap Dropped

- **Description**: When a typed line wraps and the space at its end is dropped, `MultiLineTextBox`
  loses its place at the newline typed after it. With an empty line next, the cursor on that line is
  drawn one line too low, a click on it goes to the line above, and what is typed then lands there.
  The highlight and Up and Down are wrong the same way. The random test of the box failed on this
  now and then, and far more often on two mistakes of its own.
- **Status**: Fixed (2026-12-16, branch `fix/text-box-random-test-is-too-strict`)
- **Priority**: Medium. Typed text lands on the wrong line, but only after a wrapped line that ends
  in a space too many. The test's failures could stop any PR.
- **Reproduction** (2026-12-16, macOS, dummy driver, click and key events, a 120-pixel box):

  | | `'abcabcabcabcabcabc\n\nb'` | the same with a space before the first newline |
  | --- | --- | --- |
  | drawn lines | the word, an empty one, `b` | the same |
  | cursor on the empty line, drawn on | line 1 (from 0) | line 2, before the `b` |
  | click on the empty line, type `z` | `...abc\nz\nb` | `...abc z\n\nb` |

  Also, a typed line of spaces alone, wider than the box, vanished with its newline: 40 spaces, a
  newline and `b` were drawn as `b` on the first line.
- **Root Cause**: the box kept the typed and the wrapped text and worked out where a position went
  by walking both, guessing which spaces were dropped: "a typed space lines up with a drawn newline"
  (a wrap). The space dropped before a typed newline lines up with that newline too, so the newline
  itself was then taken for a dropped character. The walk came with BUGS.md #163. The vanished line:
  `_wrap_text` added nothing for a typed line whose spaces were all dropped.
- **Test gap**: the wrap tests had no space dropped at the end of a typed line. The random test took
  the box's own answer for a click, Up and Down in the wrapped box, and its highlight check had two
  wrong expectations, which hid the few real failures among many false ones: 113 of 6,005 wrapped
  runs failed, 5 of them on this bug.
- **Wrong expectations** (the box was right):
  - A word too wide for the box: its highlight is cut at the box's edge, but the test wanted every
    selected letter covered.
  - Only a dropped space selected (or a break or letters past the edge): nothing is drawn, so
    nothing is highlighted, but the test wanted a rectangle for any selection.
- **Defect class**: a mapping rebuilt by comparing a transformation's input and output, when only
  the transformation knows what it dropped.
- **Siblings**: no other widget maps positions between a typed and a drawn text
  (`_wrap_text` and the two maps are used in `MultiLineTextBox` only).
- **Fix**: `_wrap_text` returns, with the wrapped text, the typed position of each drawn character
  and break (`_typed_positions`), and both maps look positions up in it. A typed line always gives
  at least one drawn line. A keystroke costs the same, within a few percent.
- **Test fix**: `_LayoutOracle` wraps the typed text itself from the box's width and the font's
  measurements, and gives the exact pixel columns of the highlight on every line (a letter the edge
  cuts counts up to the edge), the cursor's line and column, and where clicks, Up and Down go. Both
  boxes, the wrapped and the scrolled, are checked against it.
- **Tests** (`tests/ui/test_multiline_textbox.py`): `TestANewlineAfterADroppedSpace`,
  `TestWrappingByItsProperties` (the wrap rule, which the random test's oracle shares with the box),
  `TestTheBoxAgreesWithAPlainTextEditor` with five more planted highlight defects, and the saved
  seeds in `tests/ui/fixtures/regressed_seeds/multi_line_text_box_invariant.json`:

  | Seeds | Why each failed |
  | --- | --- |
  | 2031394977, 100160, 100057, 100364, 2024532462 | the test: a word too wide for the box |
  | 100138 | the test: only a dropped space selected |
  | 202710, 202747, 203019, 204114, 205646 | the box: this bug |
  | 203661 | the box: this bug, which the old check did not see |
- **Reporter**: Found by triage of the random test's failures
- **Date Reported**: 2026-12-16
- **Files**: `src/glitchygames/ui/text_widgets.py` (`MultiLineTextBox._wrap_text`,
  `_wrap_typed_line`, `_map_cursor_pos_to_wrapped_text`, `_map_wrapped_position_to_original`)
