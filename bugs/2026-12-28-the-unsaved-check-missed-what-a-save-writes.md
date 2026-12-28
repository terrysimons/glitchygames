# The Unsaved-Changes Check Missed Most of What a Save Writes

- **Description**: Bitmappy's quit prompt compares `AnimatedCanvasSprite.content_fingerprint()`
  with the one taken at the last save, load or new canvas. The fingerprint digested a hand-picked
  set (animation names; each frame's size, duration and pixels). A change to only a sprite
  hitbox, a frame hitbox, a loop flag, a frame interval, the animation order, tags, the frame
  anchor, transitions or the sprite's name or description was not seen, so quitting lost it with
  no "unsaved changes" prompt.
- **Status**: Fixed (2026-12-28, `fix/bitmappy-unsaved-check-sees-everything`).
- **Priority**: Low today (Bitmappy edits few of these fields; a hitbox only comes from a loaded
  file), and rising as more become editable.
- **Found by**: The undo triage (2026-12-16); to-do row "unsaved-changes check", and Minor 4 of
  the quit prompt's review.
- **Root Cause**: Two descriptions of "what a save writes": the writer's, and a hand-picked list in
  the fingerprint. The list did not follow the writer.
- **Test gap**: The fingerprint's tests changed pixels, a duration, a name and a frame count: the
  fields the list already held. Nothing compared the fields the writer emits with the fields the
  fingerprint reads.
- **Fix**: One path. The fingerprint is the SHA-256 of `AnimatedSprite.to_text()` (the text a save
  to a new file writes, no comments). A field the writer gains counts with no further change.
  It changes nothing in the editor: a first version ran the save's pixel-to-surface sync first,
  which replaced every frame's surface at editor start and at every quit request (the key
  pixels' surface alpha went 0 to 255 on 55 of 67 library sprites; found in review). The writer
  reads each frame's pixels, which that sync copies as they are, so the text is the same without
  it.
- **Cost**: about 1.1 s for 128 frames of 64x64 pixels (the review's measurement), paid at each
  quit request, save, load and new canvas; no change made.
- **Tests**: `TestContentFingerprint.test_a_hitbox_a_loop_flag_or_the_animation_order_changes_it`
  and `test_every_field_a_save_writes_changes_the_fingerprint`
  (`test_bitmappy_animated_canvas_sprite.py`; the second reads the key paths from the written text
  and fails when one has no listed change, so a new writer field cannot slip by);
  `TestAChangeThatNoPixelShowsStillAsks` (`test_bitmappy_quit_prompt.py`), in the real editor: a
  sprite hitbox, a frame hitbox, a loop flag or a tag, then Esc, Q or the window's close shows the
  prompt; a two-frame sprite pins the loop flag alone (a one-frame sprite's loop flag changes the
  layout written, so it would pass even when the fingerprint ignored loop). All 12 editor tests
  and both canvas tests failed on the old fingerprint. `test_asking_for_the_fingerprint_changes_nothing`
  holds every frame's surface (identity, pixels, alpha, flags) and sharing as they were (fails with
  the sync put back), and `test_the_fingerprint_hashes_the_text_a_save_writes_with_or_without_the_sync`
  holds the text unchanged by the save's sync and the saved file's document equal to it.
- **Defect class**: a second, hand-kept description of a fact the writer already owns. Swept: the
  only other digest of sprite content in Bitmappy is this one (`git grep hashlib` in the app);
  the undo history compares by command, not by digest (covered, not changed).
- **Not changed**: Load, New, a canvas drop and an AI result still replace an unsaved drawing
  without asking (plans/future-work.md, review Minor 10): a separate to-do, not this bug.
