# The Multi-Line Text Box Submits Its Wrapped Text

- **Description**: `MultiLineTextBox` gives `on_submit` the text as it is wrapped for display, not
  as it was typed. In Bitmappy, a one-line AI prompt that wraps reaches the AI with line breaks
  nobody typed. The same text is kept as the original prompt: the conversation history, the
  retries and the sprite's description get it too. Spaces that start a wrapped line are lost.
- **Status**: Fixed (2026-12-15, `feature/widget-explicit-callbacks`)
- **Priority**: Medium. Every prompt wider than the box; the AI still answers, with the breaks in
  its input.
- **Reproduction** (2026-12-15, macOS, dummy drivers):
  - The running editor (the 450-pixel prompt box): typing a 178-character prompt with no newline,
    one key per frame, then Ctrl+Enter, hands `AIManager.on_text_submit_event` a text with two
    newlines ("... on a blue box in the\nrain at night ...").
  - A 120-pixel box alone: `'a small red cat with a very long tail'` is submitted as
    `'a small red cat\nwith a very\nlong tail'`. With two spaces before it, both are dropped.
- **Root Cause**: `_handle_ctrl_enter_submit` passes `_text` (what `_wrap_text` made for drawing);
  `_original_text` holds what was typed. The parent lookup it replaced passed `_text` too.
- **Siblings** (by reading, and reproduced in the 120-pixel box):
  - Ctrl+C copies from `_text`, so a copy holds the wraps, and pasting it makes them real
    newlines. The selection's positions are for `_original_text`, so after a dropped space a copy
    is also shifted: selecting "with a very" in the prompt with two leading spaces copies
    `'th a very\nl'`. Cut uses `_original_text` and is right.
  - The `text` property returns `_text`, so `box.text += more` makes the wraps real newlines, even
    when `more` is empty. Bitmappy does this each time it loads a sprite (`animated_canvas.py` adds
    `pixel_row_repair_notice`, usually `''`, to the description it has just shown), so a loaded
    description that wraps holds real newlines, and submitting `_original_text` would send them.
    `ai_manager.py` does the same when it adds an error to the text shown.
- **Test gap**: the submit tests use text that fits on one line, where both texts are equal.
- **Defect class**: the drawn form of a value handed out as the value.
- **Fix** (the owner's choice): `MultiLineTextBox.text` returns the typed text, so
  `box.text = box.text` changes nothing, and the new read-only `wrapped_text` gives the drawn form.
  Submit and copy read `text`. The two `+=` places above needed no change. What is drawn does not
  change. A game that read `text` to count or lay out drawn lines must read `wrapped_text`.
- **Tests**: `tests/ui/test_multiline_textbox.py` `TestTypedAndWrappedText` (submit, copy and
  paste, every selection across a wrap, assigning the text to itself) and the running-editor tests
  in `src/apps/bitmappy/tests/test_bitmappy_editor_setup.py` (typed, copied and pasted, loaded from
  a file, with an AI error added). Each of the old reads put back fails some of them.
- **Not mended**: a description saved from a prompt submitted before the fix holds the wraps as real
  newlines in its file; nothing tells them from typed ones.
- **Reporter**: Found by the review of the widget callbacks work
- **Date Reported**: 2026-12-15
- **Files**: `src/glitchygames/ui/text_widgets.py` (`_handle_ctrl_enter_submit`, `_handle_copy`,
  `text`), `src/apps/bitmappy/src/bitmappy/ai_manager.py`,
  `src/apps/bitmappy/src/bitmappy/animated_canvas.py`
