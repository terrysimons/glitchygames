# A File That Is No Font Crashed a Test Worker on Windows

- **Description**: `scripts/font_catalog.py add` measures the font file it is given with
  `fonts/scripts.covered_scripts`, which opened it with `pygame.freetype.Font` straight away. For
  the 10 bytes `b'not a font'`,
  `tests/test_font_catalog_tool.py::test_main_reports_a_corrupt_font_with_a_failing_status`
  crashed its pytest worker natively on Windows (#346's Windows run: "node down: Not properly
  terminated"), where macOS raises a clean `FileNotFoundError` ("Failed to load font: invalid
  stream operation").
- **Status**: Fixed (2026-12-10, branch `feature/mascot-demo`, #346). Which native call crashed is
  unverified: there was no native traceback (xdist workers' stderr is not in the CI log), and
  FreeType's open is the first native call on the file.
- **Priority**: Medium. The tool is the owner's, but a crash takes the whole process with it, and
  a downloaded error page saved as a font would do the same.
- **Root Cause**: A file from an unverified source (a tool's argument) reached FreeType without
  any check that it is a font.
- **Fix**: `catalog.require_font_file` reads the file's first four bytes and refuses one that is
  no TrueType (`00 01 00 00`, `true`), CFF OpenType (`OTTO`), collection (`ttcf`), WOFF (`wOFF`)
  or WOFF2 (`wOF2`) signature with `NotAFontFileError` (a `ValueError`, which the tool reports as
  a one-line failure, exit `UNUSABLE_INPUT`). `covered_scripts` calls it before FreeType opens the
  file.
- **Test gap**: The corrupt-file test asserted only the exit code and message prefix, which
  FreeType's own clean error met on macOS; nothing required the file to be refused before a
  native call.
- **Invariant**: `tests/fonts/test_font_scripts.py`:
  `test_covered_scripts_refuses_a_file_that_is_no_font_before_freetype_opens_it` (the font
  factory is never called); `tests/fonts/test_font_catalog.py`: every signature passes, text, an
  empty, a cut-off file and an HTML page are refused, and every engine catalog file passes; the
  tool test asserts the refusal's message.
- **Siblings (swept)**: every native font open in `src/` and `scripts/`. Unverified source,
  now checked: `covered_scripts` (both of the catalog tool's calls). Verified before opening (a
  catalog file checked against its SHA-256, or the bundled Vera): FontManager's freetype and
  pygame.font fonts, `shaping.py`'s shaped fonts, the channel 3 digit (`backgrounds.py`), the
  shaping probe (`capabilities.py`, a committed file). Not covered: a system font pygame's
  `SysFont` finds (an OS file; a signature allowlist would refuse legitimate Windows `.fon` or
  `.pcf` bitmap fonts FreeType reads), and `testing/text_metrics.py` (test support).
- **Open**: a WOFF2 file passes the check but FreeType crashed on WOFF2 on Windows
  (plans/future-work.md, "WOFF2 in the catalog"); no WOFF2 file is cataloged today.
