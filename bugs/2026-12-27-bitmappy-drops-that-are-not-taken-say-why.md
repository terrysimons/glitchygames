# Bitmappy Drops That Were Not Taken Said Nothing, and a Refused Picture Went On to the Canvas

- **Description**: A file dropped on a Bitmappy target of a kind that target does not take (a sprite
  file or a text file on a film strip, a text file on the canvas) was ignored without a word: the
  player saw nothing happen. A picture a film strip could not read was shown as a failed load, but
  the strip answered the drop as "not taken", so `FileIOManager` went on and asked the canvas, which
  ignores a drop the pointer is not over, and would have handled it a second time if a strip ever
  overlapped the canvas. A film strip's other refusals (no current animation, a frame out of range,
  no sprite) were logged only.
- **Status**: Fixed (2026-12-27, `fix/bitmappy-drops-say-why-they-are-refused`).
- **Priority**: Low to medium. Nothing was changed wrongly; the player got no sign.
- **Found by**: the review of bugs/2026-12-16-a-refused-dropped-sprite-file-carries-on.md
  (two rows of plans/future-work.md, "Bugs found and not fixed yet").
- **Root Cause**: A drop target answered a bool, and False meant two different things: "the drop is
  not on me" and "it is on me but I will not take it". The caller could only pass a False on to the
  next target, so a refusal was both silent and handed on.
- **Test gap**: The strip's refusals were tested as `False` on the strip alone; no test dropped a
  refused file on the running editor and read the screen's notice, nor asked whether a second
  target saw it.
- **Fix**: One drop-answer rule (`src/apps/bitmappy/src/bitmappy/drop_answer.py`): every target
  answers `DropAnswer` with an outcome, taken, refused or not mine. Only not mine passes the drop
  on. `FileIOManager` shows a refusal once, in the editor's notice box (the one a failed load uses):
  a refusal that carries an error through the canvas's `report_load_failure` ("Error loading
  sprite: ..."), any other through the new `report_refused_drop` ("Drop not taken: a film strip
  takes pictures (.png, ...), not NAME (PATH)"). `FilmStripSprite.on_drop_file_event`,
  `_replace_frame_with_image` and `_insert_image_as_new_frame` answer it; the canvas side of
  `FileIOManager._try_canvas_drop` refuses a file that is neither a sprite file (`.toml`) nor a
  picture. The canvas now takes the same picture formats as the film strips (owner, 2026-12-28:
  `.png`, `.jpg`, `.jpeg`, `.bmp`, `.gif`, one list, `PICTURE_EXTENSIONS`, read by the strips,
  the canvas's load and the refusal wording), converted as a `.png` is. The strip no longer
  reports the failed picture itself: the editor's drop does, once. A drop on no target says nothing.
- **Tests**: `TestEveryDropIsTakenRefusedOrNotMine` and `TestADropOnATargetIsNeverSilent`
  (`test_bitmappy_file_io.py`; the running editor, `drop_file_at`): five refusal cases, a strip
  placed over the canvas that must not hand a refused picture on, and the invariant that a drop on a
  target either changes the editor or shows a notice, with the canvas asked at most once; and
  `test_the_canvas_takes_every_picture_format_a_film_strip_takes` (a .png, .jpg, .jpeg, .bmp and
  .gif each load on the canvas; failed on four of five with the canvas's list put back).
  Stand-in strip tests answer `DropAnswer`; the strip's own tests read its outcome.
- **Defect class**: a boolean that stands for two different "no"s (declined versus refused), so the
  caller cannot tell "ask the next one" from "stop and say why". Swept: Bitmappy's only drop
  targets are the film strips and the canvas (`git grep on_drop_file_event`); the engine's drop
  manager only forwards the event to the scene, and no dialog, widget or menu handles a drop.
  Covered. The same class elsewhere in Bitmappy was not searched beyond drops.
- **Not done, on purpose**: a drop on no target is still silent; and the neighbouring row "After a
  good drop, `FileIOManager` repeats what the canvas load already did" is a different root
  (redundant post-load work, not the answer rule) and stays in plans/future-work.md.
