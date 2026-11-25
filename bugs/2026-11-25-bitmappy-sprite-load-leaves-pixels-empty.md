# A loaded `BitmappySprite` saves blank art

- **Found**: 2026-11-25, while checking the empty-sprite save before changing it
- **Status**: open, the owner's choice of fix
- **Symptom**: load a sprite file with `BitmappySprite(filename=...)`, then save it.
  - With the file's size given (2x2): the file is overwritten with all magenta (`.`), and only an
    error is logged ("Pixels list length mismatch: 0 vs expected 4"). The art is lost.
  - With no size given (0x0): the save raises `ValueError` (`unknown key sprite.pixels_across`),
    and the file survives only because of that.
- **Root cause**: `BitmappySprite.load` sets the image, rect, width and height, but never `pixels`,
  `pixels_across` or `pixels_tall`, which `deflate` (so every save) reads. `_deflate_config` takes
  0x0 for an empty sprite, and `_validate_and_normalize_pixels` pads a short list with magenta.
- **Caution**: making the empty save write a valid empty file, alone, would turn the 0x0 refusal
  into data loss. Fill the pixels at load first.
- **Test gap**: no test loads a `BitmappySprite` from a file and saves it back; the round-trip
  checks (`glitchygames.testing.sprite_files`) go through `AnimatedSprite`.
- **Reporter**: Claude
