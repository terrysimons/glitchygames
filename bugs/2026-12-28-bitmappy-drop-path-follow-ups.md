# Two Bitmappy Drop Path Follow-Ups: a Raising Film Strip Did Not End the Drop, and a Good Drop Did Its Canvas Load Twice

- **Description**: (1) A film strip that raised during a drop was logged and skipped with
  `continue`, so a drop the strip owned (the pointer over it) still reached the next strip or the
  canvas, against the one-answer rule of `drop_answer.py`, and the player saw nothing. (2) After a
  good drop, `FileIOManager` repeated what the canvas's own load had done: it copied the first
  animation's first frame into the canvas's pixel list (and into a mini view, which the editor never
  has: `mini_view` is only ever None), then asked for the redraw again.
- **Status**: Fixed (2026-12-28, `fix/bitmappy-drop-path-follow-ups`, stacked on Bundle 8).
- **Priority**: Low. (1) needed a strip that raises, which none does today; (2) wrote what was
  already there (the canvas load copies the shown frame in `_copy_sprite_to_canvas`).
- **Found by**: the reviews of bugs/2026-12-27-bitmappy-drops-that-are-not-taken-say-why.md (1) and
  bugs/2026-12-16-a-refused-dropped-sprite-file-carries-on.md (2); both were rows of
  plans/future-work.md.
- **Root Cause**: (1) `_try_film_strip_drop` caught a strip's error and went on to the next, from
  before the drop answer existed; the fix of 2026-12-27 gave refusals an end and left this path.
  (2) The drop's post-load steps (`_transfer_loaded_sprite_pixels`, `_finalize_sprite_load`) were
  written when the canvas's load did not set its own pixel list up.
- **Test gap**: (1) the one test of a raising strip used a stand-in strip and asserted the old skip
  as the spec. (2) The stand-in canvas's tests asserted the copy, and no test on the running editor
  asked who wrote the pixel list.
- **Fix**: (1) A strip's raise ends the drop as a refusal carrying the error, shown once through
  the canvas's `report_load_failure` ("Error loading sprite: ...") by the same path as the strips'
  own refusals. (2) `FileIOManager` no longer transfers pixels, touches a mini view or redraws
  after the canvas load; `_transfer_loaded_sprite_pixels`, `_apply_frame_pixels_to_canvas` and
  `_finalize_sprite_load` are gone. The border update and redraw request right after the canvas's
  load stay (they are in `_load_sprite_into_canvas`).
- **Tests** (each failed before the fix): `TestAFilmStripThatRaisesEndsTheDrop` (the running
  editor: a strip over the canvas that raises means the canvas loads nothing and the error is shown
  once; with two strips the second is not asked),
  `test_film_strip_error_ends_the_drop_as_a_refusal_with_its_error` (stand-in; it replaces
  `test_film_strip_error_moves_on_to_the_next_strip`, which asserted the skip),
  `TestAGoodDropIsLoadedOnceByTheCanvas` (the running editor: no write to the canvas's pixel list
  comes from `file_io.py`; the canvas's own load still writes it and the shown frame is the pixel
  list). Three stand-in tests in `TestLoadDroppedFile` changed expectations: the first-frame test
  (now: the drop leaves the pixels to the canvas load, renamed), and the two "leaves canvas
  pixels alone" tests with a redraw count of 1, not 2 (the second redraw was the removed one).
  `test_animation_without_frames_leaves_canvas_pixels_alone` (vacuous after the fix) became
  `test_a_sprite_with_an_animation_but_no_frames_is_refused_and_writes_no_pixels`, on the running
  editor (it passed on the base: the refusal already held; it adds the no-write check).
- **Defect class**: a caller repeats work the callee already does (a post-condition done twice), and
  a catch that turns an error into "go on" where the surrounding rule says "stop and say". Swept:
  `git grep` of `continue` after a caught error in the drop path (this was the only one);
  `on_load_file_event`'s other callers (the Load dialog, the browser's picker, `--file`, the AI
  answer) do nothing after the load (covered by bugs/2026-12-16-a-refused-dropped-sprite-file-carries-on.md).
  No conservation invariant added beyond the writer check above.
- **Also removed** (what nothing read once the repetition was gone): `LoadingCanvas.pixels`,
  `.animated_sprite` and `.mini_view`, the `MiniView` and `AnimationSource` protocols
  (`protocols.py`) and `AnimatedCanvasSprite.mini_view` (assigned None once, never read).
- **Removed** (owner, 2026-12-28): `test_sprite_without_animations_leaves_canvas_pixels_alone` and
  `test_nothing_loaded_leaves_canvas_pixels_alone`, which duplicated
  `test_the_drop_leaves_the_pixels_to_the_canvas_load` once the stand-in canvas carried no sprite.
