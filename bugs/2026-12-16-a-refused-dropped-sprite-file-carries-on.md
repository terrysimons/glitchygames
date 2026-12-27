# A Refused Dropped Sprite File Carried On as if It Had Loaded

- **Description**: A sprite file dropped on Bitmappy's canvas that the canvas refused (unreadable
  TOML, not text, an unknown format version, no pixels, a blank frame) showed its error and kept
  the open sprite, but the drop then went on as if it had loaded: the first frame of the sprite the
  canvas kept was copied into the canvas's own pixel list and the mini view, whichever frame was
  shown, with its transparent pixels made opaque magenta. An AI request reads that list for the
  frame shown, so it was sent another frame's pixels. A picture dropped on a film strip (on a frame,
  or off the frames) that could not be read was logged only: the user saw nothing happen.
- **Status**: Fixed (2026-12-16, `fix/refused-dropped-sprite-file-carries-on`).
- **Priority**: Medium. Nothing was saved wrong, but the AI was sent the wrong frame, and a refused
  picture on the film strip gave no sign.
- **Found by**: the review of the refused AI answer
  (bugs/2026-12-16-a-one-frame-sprite-lost-its-name-and-duration-on-save.md).
- **Root Cause**: `AnimatedCanvasSprite.on_load_file_event` catches, logs and shows its own load
  errors and returns nothing, so its callers could not tell a refused load from one that worked.
  `FileIOManager._load_toml_into_canvas` ran its later steps (`_transfer_loaded_sprite_pixels`,
  `_finalize_sprite_load`) whatever happened. The AI manager told the two apart by whether the
  canvas still held the sprite it held before, which a load that fails after the canvas has taken
  the answer gets wrong: such a load counted as loaded, and the prompt replaced the error. A film
  strip's failed picture conversion returned False (not taken), so the drop went on to the canvas,
  which the mouse was not over, and was ignored there.

  Measured with the running editor, a painted second frame shown, for each way a file comes in and
  each kind of refused file (`TestARefusedFileChangesNothing`): only the canvas drop of a refused
  sprite file changed anything (the pixel list); the sprite, its saved file, undo, the picture on
  the screen, the frame shown, whether a quit asks and the AI conversation were right on every way.
  The Load dialog, the browser's picker and `--file` were right already (their callers do nothing
  after the load); the film strip drops changed nothing but said nothing.
- **Test gap**: The drop's tests used a stand-in canvas whose load always worked, and the one real
  failed-drop test (a PNG that fails to convert) stops before the canvas load. Nothing compared the
  canvas's pixel list with the frame it shows.
- **Fix**: One rule for every way a file comes in: a load the canvas refuses changes nothing, and
  the user sees why.
  - `on_load_file_event` answers whether it finished: True once the file's sprite is the
    canvas's, wholly set up; False when it failed and the error was shown, early (the canvas kept
    everything) or late (after taking the sprite).
  - The drop stops when the canvas says no (`file_io.py`); the AI manager asks the canvas's answer
    instead of comparing sprites (`ai_manager.py`), so a late failure keeps its error and is not
    taken as loaded.
  - A picture a film strip can't read is shown through the canvas's `report_load_failure`, the one
    reporter of a failed load (`film_strip_sprite.py`).
  - A load that fails late no longer notes the canvas as saved (found in review): it did, in the
    load's `finally`, so a quit after it asked nothing and earlier unsaved painting was lost
    without a word. Undo is still cleared either way, as its comment says.
  - Comments wrapped the bug path at a hyphen, so a search for it missed them; they, 10 older
    comments and 21 docstrings across the repository now break the line before the path, and
    `tests/test_split_reference_path_guard.py` fails a comment or string (docstrings included)
    that cuts a `bugs/`, `plans/` or `docs/` path at a hyphen, or after a slash before a file's
    name. On the trees before each fix it found all 12 comments, then all 21 docstrings.
- **Tests**: `TestARefusedFileChangesNothing` (`test_bitmappy_file_io.py`; the invariant over the
  canvas drop, the Load dialog, the browser's picker, a drop on a frame and off the frames and
  `--file`, with five refused sprite files and three refused pictures: everything above is
  unchanged, the pixel list is the frame shown, and the error names the file; and its other side,
  a file that loads),
  `test_a_load_the_canvas_refuses_goes_no_further` (`TestLoadConvertedSprite`), the load's answer
  (`TestOnLoadFileEvent`, `test_bitmappy_on_load_file_event.py`, with
  `test_a_load_that_fails_late_leaves_unsaved_work_unsaved` for each of the three late steps) and
  `test_an_answer_whose_load_fails_late_is_not_taken_as_loaded` (`TestAnAnswerTheCanvasRefuses`).
  The invariant compares the undo and redo history step by step (and redoes and undoes after the
  refusal), a copy of the AI conversation, and pictures through the browser's picker and `--file`
  too; its other side fails when a load that worked answers False.
- **Defect class**: a caller of a load that fails quietly goes on without asking whether it
  loaded. Swept: every caller of `on_load_file_event` (the drop, the AI answer: fixed; the Load
  dialog, the browser's picker, `--file`: do nothing after it), `convert_png_to_bitmappy`'s two
  callers (both check), and the film strip's picture conversion (fixed).
- **Known limits**:
  - A load that fails late (after the canvas took the file's sprite) leaves the editor
    inconsistent: it is reported, not taken as loaded, and a quit asks, but the earlier sprite is
    not put back. Measured in review, with a failure planted in each step: in
    `_setup_animation_state` the canvas's current animation is one the new sprite lacks, so
    reading the shown frame raises KeyError; in `_update_ui_components` the film strips are the
    old sprite's; in `_finalize_sprite_loading` the strips are new but the pixel list is not the
    frame shown. Every refusal a file's content can cause happens before the canvas takes it
    (the review tried an empty first animation, 4000x1, 1x4000, mixed frame sizes, a larger second
    animation and ragged rows: all load); a late failure is a bug of the editor's own. The way
    forward is a transaction (plans/future-work.md).
  - A picture a film strip can't read still answers the drop as not taken, so the drop goes on
    to the canvas, harmless while the mouse is not over it. Answering "refused" would change
    three tests' expectations (`test_unreadable_image_is_not_dropped`,
    `test_replace_fails_when_the_image_cannot_be_converted`,
    `test_insert_fails_when_the_image_cannot_be_converted`): the owner's call.
  - A sprite too large to fit the canvas area is not refused: a 40000x1 sprite loads into a canvas
    wider than the window. The New dialog refuses sizes that don't fit (BUGS.md #176), the load
    does not, and a sprite of 128 or more each way is drawn at 2 screen pixels per pixel whatever
    the window. Whether a load refuses one is the owner's call (plans/future-work.md).
  - A dropped file of a kind its target does not take (a sprite file on a film strip, a text file
    on the canvas) is still ignored without a word, as before.
