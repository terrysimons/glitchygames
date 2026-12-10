# The Bundled Monogram Was Its Italic Style Under an Upright Catalog Row

- **Description**: The catalog row `monogram-regular` says `italic = false`, but the bundled
  file it pinned, `monogram-extended.ttf` (added with the font core in #346: "Bundle the font core"), was
  Monogram's Italic style: its name table's style (name ID 2) reads "Italic", and
  `pygame.freetype` reports the style as Italic. Every game or screen that asked for Monogram
  drew slanted glyphs where an upright face was promised.
- **Status**: Fixed (2026-12-08, branch `feature/mascot-demo`, font sub-plan 3 Task 16). When
  the core faces moved from bundled files to pinned remote sources, Monogram's row was re-added
  through the catalog tool from the upright file in its own repository (GitLab
  `datagoblin/monogram` at commit 19fde16e, `source/itch/html-tester/monogram-extended.ttf`,
  SHA-256 `0a9b4ec9…`, 55,364 bytes), which reads "Regular".
- **Priority**: Low. Presentation only: no golden or bundled demo draws in Monogram, so no
  recording changed, and the face is cosmetic wherever it is used.
- **Root Cause**: The core faces were pinned by hand, with the catalog's style fields written
  from the family's name, not read from the file. Nothing compared a file's own style record
  with its row, so the Italic file passed every check (hash, size, scripts, license).
- **Evidence**: The old file (in #346's history, `refs/pull/346/head`, at "Exclude the engine-written TOML files from taplo") reads style `Italic` through
  `pygame.freetype`; the new pin reads `Regular`. A before/after render shows the old glyphs
  visibly slanted and the new ones upright (Task 16 report and review, in the sub-plan's
  working notes).
- **Fix**: Monogram's row pins the upright Regular from its repository (above). The row's
  fields (weight 400, `italic = false`, scripts, grid, designer, description) did not change.
- **Test gap**: No test read a face file's style record against its catalog row. The style
  invariants were added with the fix.
- **Invariant**: `tests/fonts/test_font_catalog.py`: `style_problem` / `style_name_problem` map
  each style word to its exact weight class and slant, refuse unknown words, mixed weights and a
  wrong slant; `test_each_filled_core_face_is_the_style_its_entry_says` and
  `test_each_vera_face_is_the_style_its_entry_says` hold every engine face to it, and
  `test_an_oblique_file_under_an_upright_row_is_a_style_problem` proves the check can fail
  (Vera's oblique under Vera's upright row).
- **Files**: `src/glitchygames/fonts/catalog.toml` (Monogram's row),
  `tests/fonts/test_font_catalog.py`.
- **Siblings (swept)**: every engine face, the 15 core faces and Vera's four, passes the style
  check; only Monogram was wrong. The four Noto script faces are checked through their committed
  fixtures, which are their pinned files byte for byte, and all read Regular at weight 400.
  Covered: every engine catalog face. Not covered: a game's own catalog (Brave Adventurer's
  Tiny5) is not run through the style check.
