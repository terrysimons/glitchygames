# A loaded `BitmappySprite` saves blank art

- **Found**: 2026-11-25, while checking the empty-sprite save before changing it
- **Status**: fixed 2026-11-25 (the owner: "Root fix it.")
- **Symptom**: load a sprite file with `BitmappySprite(filename=...)`, then save it.
  - With the file's size given (2x2): the file is overwritten with all magenta (`.`), and only an
    error is logged ("Pixels list length mismatch: 0 vs expected 4"). The art is lost.
  - With no size given (0x0): the save raises `ValueError` (`unknown key sprite.pixels_across`),
    and the file survives only because of that.
- **Root cause**: two things.
  - `BitmappySprite.load` set the image, rect, width and height, but never `pixels`,
    `pixels_across` or `pixels_tall`, which `deflate` (so every save) read. `_deflate_config`
    took 0x0 for an empty sprite, and `_validate_and_normalize_pixels` padded a short list with
    magenta.
  - Behind it, a second writer: `deflate` wrote red, green and blue only (alpha dropped), one
    frame only (an animated file lost the rest), new glyphs by use count, no hitboxes. Filling
    the pixels alone would still have lost all of that.
- **Fix**: `BitmappySprite` keeps the `AnimatedSprite` a file loaded as (`_loaded_sprite`) and
  fills `pixels` and their size from its current frame. A save writes the pixels into that frame
  (a resized grid replaces the frame's image) and saves the loaded sprite through
  `AnimatedSprite.save`, the one writer: header, alpha, every frame, glyphs, hitboxes and
  comments survive, and an unchanged save leaves the file byte for byte. A sprite built in code
  saves as a one-frame `AnimatedSprite` of its pixels. A 0x0 sprite saves the writer's empty file
  (a `[sprite]` with empty `pixels`), which every loader opens as a sprite with no frames and a
  0x0 image (`sprite_toml.is_empty_sprite`; `SpriteFactory` refused it at first, the owner then
  chose to accept the explicit form) and which saves again unchanged. Pixels that don't fill `pixels_across` x `pixels_tall`
  are refused, never padded. The old writer (`deflate` and its eight helpers) was then removed,
  with the tests of its internals (the owner, 2026-11-25).
- **Test gap**: no test loaded a `BitmappySprite` from a file and saved it back; the round-trip
  checks (`glitchygames.testing.sprite_files`) went through `AnimatedSprite`, and the CRLF
  round-trip tests compared two empty pixel lists.
- **Regression tests**: `tests/sprites/test_sprite_bitmappy.py`,
  `TestALoadedSpriteSavesWhatItLoaded` (each seen failing before the fix), and the code-built and
  empty saves beside it.
- **Defect class**: a sprite class whose save writes data it never loaded. Swept: the only
  sprite saves are `AnimatedSprite.save` and `BitmappySprite`'s (now the same); the generators
  (`mascot_demo_art.owl_sprite`, Zombies' `art/build.py`) write new files from their own data
  (Task 6 of plans/2026-11-25-sprite-cleanup.md).
- **Invariant**: `check_both_sprite_classes_save_the_same_text` runs on every actual sprite file
  (`tests/test_workspace_sprite_files.py`): both classes must save a loaded file to the same text.
- **Reporter**: Claude
