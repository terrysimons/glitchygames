# Hand-Built TOML Text Wrote Names and Glyphs Without Escaping

- **Description**: plans/future-work.md recorded (2026-10-30) that the sprite writers wrote
  `namespace` unescaped, so a namespace holding `"` or `\` made broken TOML. On the base of this
  branch the engine's writers were already right (`AnimatedSprite.save`, Bitmappy's save and the
  AI strip save all write through `sprite_toml`, which escapes with `toml_basic_string`); the row
  was stale. Three generators still built TOML text by hand from names and glyphs, though:
  Zombies' `art/build.py` (sprite name, description, tags, palette glyph, `namespace`, `from`,
  `to`, `when`), Zombies' `sound_rig.py` (effect name, `waveform`, `easing`) and the mascot
  demo's `lamps.py` (name, glyph keys).
- **Status**: Fixed (2026-12-28, `fix/sprite-namespace-is-escaped`).
- **Priority**: Low. Every value those three write is a constant in code today, so no shipped
  file was wrong.
- **Found by**: The future-work row, checked on the base (a hostile namespace round-trips
  through `AnimatedSprite.save`), then a sweep of `src/` and `scripts/` for hand-built TOML.
- **Root Cause**: Values written into TOML text by an f-string (`f'namespace = "{namespace}"'`)
  instead of the shared escaping (`toml_text.toml_basic_string`, `toml_key`).
- **Test gap**: Nothing round-tripped a name holding a quote, a backslash or a newline through a
  writer, so neither the engine's writers nor the generators were known to hold for any text.
- **Fix**: The string, key and scalar writers moved out of `sprite_toml` into one neutral
  engine module, `glitchygames/toml_text.py` (standard library only; no re-export shims, every
  user imports it). The three generators write names, glyphs and keys through `toml_basic_string` and
  `toml_key`; every shipped file is byte-identical (the generators' repository tests and the
  sprite pixel fingerprints pass unchanged). Display text (`BitmappySprite._render_animated_str`,
  `ASCIIRenderer.render_sprite`: colorized ASCII for a terminal, never read back as TOML) and the
  error message in `audio/assets.py` stay as they are.
- **Tests**: `TestAnimationNamesSurviveASave` (`tests/sprites/test_animated_sprite.py`, a
  Hypothesis property over hostile names: quotes, backslashes, newlines, control characters, the
  `█` glyph, unicode, the empty name) and `TestBitmappySavesAnimationNamesAsTheyAre`
  (`test_bitmappy_animated_canvas.py`, the editor's own save) fail when the shared writer writes
  `namespace` by hand; `test_the_build_escapes_every_name_it_writes`,
  `test_the_sound_file_escapes_the_names_and_waves_it_writes` and
  `test_a_lamp_with_quotes_and_backslashes_in_its_name_and_glyphs_writes_valid_toml` fail on the
  generators before the change.
- **Defect class**: a value written into TOML text without the shared escaping. The invariant is
  the round trip: any name through a writer and back gives the same name.
- **Not covered**: the generators' other values are numbers and constants; `scripts/` has no
  TOML writer of sprite or sound files (swept).
