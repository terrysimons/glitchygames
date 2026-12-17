# A Load Did Not Refuse a Sprite Too Large for the Canvas Area

- **Description**: A sprite file too large to fit the canvas area loaded anyway: a 40000x1 sprite
  gave a canvas wider than the window, and one of 128 or more each way was drawn at 2 screen
  pixels per pixel whatever the window (a 512x512 was 1024 screen pixels wide). The New dialog
  refused such sizes (BUGS.md #176).
- **Status**: Fixed (2026-12-17, `fix/loaded-sprite-size-limit`). The owner chose a size limit
  (refuse), not scrolling.
- **Priority**: Medium. Nothing was saved wrong, but the editor showed an unusable canvas.
- **Found by**: the review of bugs/2026-12-16-a-refused-dropped-sprite-file-carries-on.md.
- **Root Cause**: Two separate size computations. The New dialog (`editor.py`,
  `on_new_file_event`) took `min(area height // height, half the screen width // width,
  350 // width)` and refused 0. The load (`animated_canvas.py`, `_resize_canvas_to_sprite_size`)
  took `min(area height // height, half the screen width // width, 320 // max(width, height))`,
  forced 2 for 128 or more each way, then clamped to at least 1: it never refused anything.
  Worked example, an 800x480 window (area 376 tall): 100x300 gives New 1 (376 // 300), load 1
  (320 // 300); 330x4 gives New 1 and load 0 clamped to 1; 350x350 gives New 1, and the load
  forced 2, a canvas 700 screen pixels tall in a 480 pixel window.
- **Test gap**: The invariant over refused files used only unreadable and empty files; no test
  compared a size the New dialog refuses with a load of that size, and the 128-each-way test
  asserted the forced 2 without asking whether 2 fits.
- **Fix**: One rule, `bitmappy/canvas_fit.py` (`pixel_size_that_fits`, 0 means refused; the
  New dialog's formula, so what New accepts is unchanged). The New dialog and every load
  (`_load_file_into_canvas`: the Load dialog, a drop, a PNG conversion, an AI answer, `--file`,
  the browser's picker) use it; a load refuses before the canvas takes the sprite, checking every
  frame, with the New dialog's message, shown as other refused loads are. The forced 2 for 128 or
  more each way now stops at what fits (1 when 2 would overflow).
- **Tests**: the two new sprite files ('too wide for the canvas area', 'large each way') join
  `REFUSED_SPRITE_FILES`, so the refused-file invariant (`TestARefusedFileChangesNothing`) covers
  them over the canvas drop, the Load dialog, the browser's picker and `--file`;
  `TestTheCanvasAreaLimit` (`test_bitmappy_file_io.py`): the largest width and height that fit
  load and one more is refused, a load refuses exactly the sizes the New dialog refuses (an
  invariant over 11 sizes), a 350x350 sprite is not forced past the area, and no screen is an
  error. Each was run failing without the fix first.
- **Defect class**: two paths decide the same question with their own formulas. Swept:
  `on_new_file_event` and `_resize_canvas_to_sprite_size` (now one rule); `editor_setup.py`'s
  start-up `--size` sizing (uncovered: same formula, forces 2, an invalid `--size` is the
  user's command line, not a file); a PNG dropped on a film strip frame (covered by design: it is
  scaled to the canvas, never enlarges it).
- **Known limits**: A PNG is converted before the size is checked (a huge picture is read whole
  first). The `--size` option can still ask for a canvas larger than the area. A picture dropped on a
  film strip frame needs no check: it is scaled to the canvas's size, so it cannot exceed it.
