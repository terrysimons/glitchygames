# --font-dpi Set pygame.freetype's Default Resolution for the Whole Process

- **Description**: `FontManager.__init__` called `pygame.freetype.set_default_resolution` with its
  context's `--font-dpi`. pygame keeps one default resolution per process, so after a FontManager
  made with `--font-dpi 144`, every freetype font made without its own `resolution` drew at
  144 dpi, twice the size. Several engines in one process (the Arcade's inner games) shared it, the
  last FontManager made winning. In the tests, `TestFontStyleOptions`' dpi tests left it at 144 and
  later tests on the worker drew twice the size (#346's Windows run: `(115, 72)` against
  `(58, 36)` for a shaped label, `(30, 12)` against `(16, 7)` for an ink extent).
- **Status**: Fixed (2026-12-10, branch `feature/mascot-demo`, #346).
- **Priority**: Medium. The engine's own fonts were unaffected (each passes its resolution), but
  any freetype font made without one, in a game, a tool or a test, depended on which FontManager
  was made last.
- **Root Cause**: The call came with the 2017 template, when it was the only way `--font-dpi`
  reached freetype fonts. Since #131 every engine font passes `resolution=settings.dpi`
  (`_styled_freetype_font`, `_freetype_font_constructor`), so the process-wide call had no
  remaining purpose and was listed as process state to retire (audit S8,
  plans/2026-10-25-engine-context.md).
- **Evidence**: The triage reproduced it on macOS by order alone (the dpi test, then the shaping
  test: `(116, 71) == (59, 36)`). With the call planted back, the leaked-state guard fails the dpi
  test by name ("pygame.freetype's default resolution changed").
- **Fix**: The call is removed; `--font-dpi` reaches each font as its own resolution only.
- **Test gap**: No test checked the process default after a FontManager was made, and the
  leaked-state guard did not watch it.
- **Invariant**: `tests/leaked_state_guard.py` judges `pygame.freetype`'s default resolution per
  test (in `SETTINGS`) and puts it back; `tests/test_leaked_state_guard.py` plants the leak.
  `test_the_dpi_leaves_freetypes_process_default_alone` (tests/fonts/test_font_manager.py).
- **Files**: `src/glitchygames/fonts/font_manager.py`, `tests/leaked_state_guard.py`,
  `tests/test_leaked_state_guard.py`, `tests/fonts/test_font_manager.py`.
- **Siblings (swept)**: other process-wide pygame settings the engine sets. Covered by the guard
  or the run's reset: key repeat, blocked event types, the caption, the mixer's channel count.
  Not covered: `pygame.mixer.set_reserved`, `pygame.mouse.set_visible` and `set_cursor`,
  `pygame.display.set_icon`, text input start and stop (the last two kinds are in
  plans/future-work.md's inner-game entry).
