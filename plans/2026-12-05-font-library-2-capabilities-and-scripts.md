# Font library, sub-plan 2: front-end capabilities and rendering by script: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Status: done 2026-12-05** (Tasks 1 to 8; known gaps in `plans/future-work.md`, "The font library").
The final review's fixes (2026-12-06) are written into the tasks below: direction runs (the owner,
2026-12-06: direction runs now), one shaping path that returns the line and its baseline, the
probe packaged in the Bitmappy binary, and the script lookup by compiled patterns.

**Goal:** Text in scripts that need shaping (Arabic, Devanagari, Thai) draws joined and correctly
spaced wherever the running pygame-ce can shape it, the engine knows what its front end can load
and shape, and text boxes leave room for every script's marks.

**Architecture:** A capability probe (once per process, from a tiny bundled probe font) says
whether this build shapes text (its WOFF2 answer was removed, 2026-12-09, #346). Script data
says which scripts a line holds and which need shaping or right-to-left direction. One shaping
helper draws a line with `pygame.font`
plus `set_script`/`set_direction` when it must; the text sites (TextFont, TextSprite, the
multi-line text box) ask it first and fall back to their own render. Ink measuring covers the new
scripts so line spacing fits their marks.

**Tech Stack:** Python 3.15, pygame-ce 2.5.8 (SDL_ttf 2.24 with HarfBuzz on desktop:
`pygame.font.Font.set_script`, `set_direction`, `pygame.DIRECTION_LTR/RTL`), pygame.freetype (no
shaping), pydantic, fontTools (development only, through `uvx`, to cut the probe font).

**Spec:** `plans/2026-12-05-font-library.md` (the master plan; this is its sub-plan 2). Sub-plan 1:
`plans/2026-12-05-font-library-1-catalog-cache-core.md`.

## Global Constraints

- The license rule (memory `font-license-policy`): accept a license allowing free redistribution
  (commercial preferred); flag restricted ones; reject no license text or a fee. Every font file
  committed (probe or test fixture) carries its license text and its SHA-256 in a catalog.
- A game's own fonts win in that game only, never another (master decision 5): any process-wide
  cache of something drawn with a resolved font is keyed on the font's file.
- Shaping (master section 5): a line containing any character of a script that needs shaping is
  drawn with `pygame.font` (`set_script`, direction) where the probe says the build shapes, cut
  into direction runs: runs of right-to-left letters and runs of everything else, each shaped in
  its own script and direction, laid out in the line's direction (the owner, 2026-12-06:
  direction runs now); `--font-system` applies to every other line.
- The direction rule (a small subset of bidi; full bidi, with embedding levels, nesting and
  mirrored brackets, is sub-plan 6): a line is right to left when it has letters and every letter
  is from a right-to-left script, else left to right. In a left-to-right line, the spaces, digits
  and punctuation between two right-to-left letters belong to their right-to-left run ("Hi سلام
  عليكم!" keeps both Arabic words in one run, in order); every other neutral is left to right.
  Inside a right-to-left run (or a whole right-to-left line), each number (European or
  Arabic-Indic digits with single `.` `,` or Arabic separators) is a left-to-right run placed in
  right-to-left order ("سلام ٤٥٦" reads ٤٥٦). `shaping.py`'s module docstring states it and where
  it differs from full bidi.
- Measured facts this plan rests on (2026-12-05, desktop): `pygame.font` with `set_script('Arab')`
  and `DIRECTION_RTL` renders Noto Sans Arabic's "سلام" 61 px wide at 32 pt, unshaped 85 px;
  `pygame.freetype` 83 px (unshaped). WOFF2 loads in both renderers on desktop (macOS); the
  browser build has no brotli (no WOFF2). On CircleCI's Windows machines (Python 3.15.2)
  `pygame.freetype.Font` on a WOFF2 file crashed the interpreter (found 2026-12-09, #346), so the
  WOFF2 probe this plan built was removed (Tasks 3 and 4).
- No network at run time or in tests; downloads in development go to the job's tmp folder, each
  in its own empty folder, nothing run from there.
- Project rules: frozen pydantic models (`extra='forbid'`), keyword arguments, full names, no
  suppressions or getattr/setattr dodges without the owner's yes, pytest with `mocker`, test-first,
  new module-level state a `ContextSlot` or a listed audit row, run the repository guards
  (text-mode, engine wheel, no `sys.path` edits, Bitmappy packaging, process-state,
  engine-context) before calling a task done (memory `repository-guards-catch-what-targeted-runs-miss`).

## Rulings (written into the master plan by Task 8)

- **Stored ink extents wait for sub-plan 5.** The master moved "measured by the catalog tool and
  stored in the catalog" to sub-plan 2; but the scripts this plan adds have small faces (hundreds
  of glyphs), so measuring at run time, once per font, stays cheap; storing pays off only for CJK
  faces of tens of thousands of glyphs, which arrive in sub-plan 5.
- **The probe's browser answers are checked in sub-plan 4** (builds), where the browser bundle is
  built and run; this plan tests both answers of the probe on desktop by doubles.
- **Test fixture fonts live under `tests/`** (four Noto script faces, Fontsource script subsets,
  OFL), not in the engine: the core stays Latin/Greek/Cyrillic until the script packs.
- **One shaped script per run**: when a run holds several shaping scripts, the first found sets
  `set_script` (HarfBuzz still shapes the whole run; splitting runs by script is a later
  refinement).
- **The probe has its own catalog** (`fonts/probe/catalog.toml`), not rows in the engine catalog:
  the probe is not a selectable font, and the engine catalog's guard rejects entries declaring no
  scripts. The probe font "GlitchyGames Probe" is cut from Noto Sans Arabic (OFL, no Reserved Font
  Name).
- **Noto Sans holds Devanagari** (owner decision, 2026-12-05): the bundled Noto Sans covers the
  Devanagari block, so its text-box lines grow even for Latin text (14 pt 17/5 to 17/7, 24 pt
  26/6 to 26/10); accepted. The catalog was corrected through the new
  `scripts/font_catalog.py refresh-scripts`; the invariant is that a bundled entry's declared
  scripts equal the scripts its files cover.
- **Text-box spacing for shaped faces**: a face with glyphs of a shaping script gets the larger of
  its own ink extent and the `pygame.font` shaped extent, decided once per face so line height
  never changes while typing.

## Review Focus

1. A line mixing Latin and Arabic (a name in a sentence): drawn by the shaping path in direction
   runs, left to right, its Latin in reading order (never reversed to "iH"), its Arabic words
   joined and right to left as when drawn alone, and the numbers of an Arabic line in order
   ("سلام ٤٥٦" reads ٤٥٦), each checked against `pygame.font` renders made in the test (Tasks 5
   and 6; the owner, 2026-12-06: direction runs now).
2. A build without shaping (the probe says no): Arabic still draws, unjoined, through the site's
   own render, never an error (Tasks 3 and 6).
3. Thai and Devanagari marks above and below the line: a text box spaces lines so they share no
   ink row with the line above (Task 7).
4. A font that lacks the line's script (Vera asked to draw Arabic): the shaping path draws what
   the font has (boxes), no crash, and logs nothing per frame (Task 5).
5. The shaped-font cache across games: two games with different catalogs never share a shaped
   `pygame.font` object (keyed on the file) (Task 5).

---

### Task 1: Script data and detection

**Files:**
- Modify: `src/glitchygames/fonts/scripts.py`
- Test: `tests/fonts/test_font_scripts.py`

**Interfaces:**
- Produces: `SCRIPT_CHARACTERS` gains `Arab` (U+0627-U+063A and U+0641-U+064A), `Hebr`
  (U+05D0-U+05EA), `Deva` (U+0905-U+0914 and U+0915-U+0939), `Thai` (U+0E01-U+0E2E);
  `SCRIPT_RANGES: Mapping[str, tuple[tuple[int, int], ...]]` (inclusive code point ranges per
  script: `Latn` Basic Latin letters, Latin-1 Supplement letters, Latin Extended-A/B, Latin
  Extended Additional; `Grek` U+0370-U+03FF; `Cyrl` U+0400-U+04FF; `Arab` U+0600-U+06FF and
  U+0750-U+077F; `Hebr` U+0590-U+05FF; `Deva` U+0900-U+097F; `Thai` U+0E00-U+0E7F);
  `SHAPED_SCRIPTS: frozenset[str] = frozenset({'Arab', 'Deva', 'Thai'})`;
  `RIGHT_TO_LEFT_SCRIPTS: frozenset[str] = frozenset({'Arab', 'Hebr'})`;
  `scripts_in_text(*, text: str) -> tuple[str, ...]` (the scripts of its characters in order of
  first appearance; characters outside every range ignored).

- [x] **Step 1: Write the failing tests**: `scripts_in_text(text='abc')` is `('Latn',)`;
  `scripts_in_text(text='Hi سلام')` is `('Latn', 'Arab')`; digits and spaces alone give `()`;
  every `SCRIPT_CHARACTERS` character of a script lies in that script's `SCRIPT_RANGES` (an
  invariant over all scripts); `SHAPED_SCRIPTS` and `RIGHT_TO_LEFT_SCRIPTS` are subsets of
  `SCRIPT_RANGES`' keys.
- [x] **Step 2: Run** `uv run pytest tests/fonts/test_font_scripts.py -q -n 0 --dummy-only --no-cov`. Expected: FAIL (names missing).
- [x] **Step 3: Implement** in `scripts.py` (module-level constants read-only: `MappingProxyType`
  for the mappings, frozensets).
- [x] **Step 4: Run** Step 2's command and the process-state guard. Expected: PASS.
- [x] **Step 5: Commit.**

### Task 2: Test fixture fonts for the shaping scripts

**Files:**
- Create: `tests/fonts/fixtures/<family-slug>/` for Noto Sans Arabic, Noto Sans Hebrew, Noto Sans
  Devanagari and Noto Sans Thai (Regular, Fontsource's script-subset TTF of each:
  `https://cdn.jsdelivr.net/fontsource/fonts/<id>@<version>/<subset>-400-normal.ttf`) with each
  family's OFL text, and `tests/fonts/fixtures/catalog.toml` written by
  `uv run python -m scripts.font_catalog add --catalog tests/fonts/fixtures/catalog.toml ...`
  (ids `noto-sans-arabic-regular`, `noto-sans-hebrew-regular`, `noto-sans-devanagari-regular`,
  `noto-sans-thai-regular`; `--fontsource` source recorded, as the bytes are Fontsource's own)
- Test: `tests/fonts/test_font_fixtures.py` (a distinct subject: the test fonts themselves)

**Interfaces:**
- Produces: `FIXTURE_CATALOG_PATH: Final[Path]` and `fixture_font_path(*, font_id: str) -> Path`
  in `tests/fonts/font_fixtures.py` (a support module; tests import it by qualified path).

- [x] **Step 1: Write the failing tests**: the fixture catalog loads; every fixture file matches
  its hash and size; each covers its script (`covered_scripts` includes `Arab`, `Hebr`, `Deva`,
  `Thai` respectively); `license_problems` is empty for each.
- [x] **Step 2: Run.** Expected: FAIL (catalog missing).
- [x] **Step 3: Download, check each license, add with the tool.** If the tool's coverage shows a
  face lacking its script, stop and report.
- [x] **Step 4: Run** the new tests and the repository guards. Expected: PASS.
- [x] **Step 5: Commit** (fonts, licenses, catalog, support module, tests).

### Task 3: The capability probe

**Files:**
- Create: `src/glitchygames/fonts/capabilities.py`, `src/glitchygames/fonts/probe/` (a probe font
  cut from Noto Sans Arabic to the four letters of "سلام" plus space, as `probe.ttf`, with the
  OFL text), and the probe's own catalog `src/glitchygames/fonts/probe/catalog.toml` (id
  `probe-ttf`, kind `readable`, no scripts; `PROBE_CATALOG_PATH`, `PROBE_TEXT` in
  `capabilities.py`). The task also cut `probe.woff2` (`probe-woff2`) for a WOFF2 probe; the owner
  had it removed on 2026-12-09 (#346): it crashed the interpreter on Windows.
- Modify: `tests/test_process_state_guard.py` (the audit row for the probe's cache)
- Test: `tests/fonts/test_font_capabilities.py`

The probe font is cut once, in development:
`uvx --from 'fonttools[woff]' pyftsubset <NotoSansArabic-Regular.ttf> --text='سلام ' --output-file=probe.ttf`
and the same with `--flavor=woff2 --output-file=probe.woff2`; record the command in the probe
folder's license file header.
Cutting is subsetting, which the rules allow only for a face with no Reserved Font Name: check
Noto Sans Arabic's OFL header names none before cutting (if it names one, stop and report; the
probe would then need another RFN-free Arabic face), and name the probe family differently from
the source (`GlitchyGames Probe`) as the OFL asks of a modified version.

**Interfaces:**
- Produces: `FrontEndCapabilities(BaseModel)` (frozen, `extra='forbid'`: `shapes_text: bool`;
  the `loads_woff2` field this task added was removed with the WOFF2 probe, #346) and
  `front_end_capabilities() -> FrontEndCapabilities` (probed once per process with
  `functools.cache`: a property of the pygame build, the same for every game; its audit row says
  so). `shapes_text`: rendering "سلام" with `probe.ttf` at 32 points with
  `set_script('Arab')` and `DIRECTION_RTL` gives a narrower surface than without (joined letters
  are narrower: the measured 61 vs 85 px fact); any error (no `set_script`, a pygame error) means
  False.

- [x] **Step 1: Write the failing tests**: on this desktop build text is shaped; the probe never
  opens a WOFF2 file (#346; the WOFF2 answer's own tests went with it); with
  `pygame.font.Font.set_script` unavailable (patched to raise `pygame.error`), `shapes_text` is
  False and nothing propagates (any error, TypeError and ValueError included, means False; a
  missing probe file still propagates); the probe catalog's files pass hash, size and license
  checks and each has a glyph for every character of `PROBE_TEXT`. Each answer test clears
  the cache first (`front_end_capabilities.cache_clear()`).
- [x] **Step 2: Run.** Expected: FAIL.
- [x] **Step 3: Cut the probe fonts, add them, implement.**
- [x] **Step 4: Run** tests/fonts and the repository guards. Expected: PASS.
- [x] **Step 5: Commit.**

### Task 4: The resolver's file order

**Files:**
- Modify: `src/glitchygames/fonts/resolver.py`
- Test: `tests/fonts/test_font_resolver.py`

**Interfaces:**
- Produces: the resolver's file order, `preferred_formats()`, is `ttf, otf, woff` on every front
  end; WOFF2 is never chosen. (This task made it `woff2, ttf, otf, woff` where the WOFF2 probe
  said it loads; the owner had that removed on 2026-12-09, #346, with the probe. A crash-safe
  probe and WOFF2 preference come back with cataloging WOFF2: plans/future-work.md.)

- [x] **Step 1: Write the failing tests**: a tmp catalog whose entry lists a WOFF2 and the
  probe's TTF resolves to the TTF; `preferred_formats()` never lists WOFF2.
- [x] **Step 2: Run.** Expected: FAIL.
- [x] **Step 3: Implement.**
- [x] **Step 4: Run** tests/fonts. Expected: PASS.
- [x] **Step 5: Commit.**

### Task 5: The shaping helper

**Files:**
- Create: `src/glitchygames/fonts/shaping.py`
- Test: `tests/fonts/test_font_shaping.py`

**Interfaces:**
- Consumes: Task 1 (`scripts_in_text`, `SHAPED_SCRIPTS`, `RIGHT_TO_LEFT_SCRIPTS`), Task 3.
- Produces: `needs_shaping(*, text: str) -> bool` (True when the line holds a `SHAPED_SCRIPTS` or
  `RIGHT_TO_LEFT_SCRIPTS` script and capabilities say the build shapes; one regex search, the
  Latin path's whole per-frame cost), `line_runs(*, text: str) -> tuple[ShapingRun, ...]` (the
  direction runs, left to right as drawn, by the Global Constraints' direction rule; each run its
  text, its script, the first shaping or RTL script in it, and its direction; public for the tests
  and sub-plan 6, which replaces the rule) and
  `render_shaped_line(*, font_file: Path | None, point_size: int, text: str,
  color: tuple[int, ...], antialias: bool) -> ShapedLine` (each run drawn by a `pygame.font.Font`
  of that file and size in the run's script and direction, laid side by side; `ShapedLine` holds
  the surface and its baseline row, the font's ascent). The `pygame.font.Font` objects are kept in a
  `ContextSlot` dict keyed on `(font_file, point_size, script, direction)` (per engine context,
  keyed on the file: master decision 5; script and direction are set before the font is cached,
  since `tests/test_shared_font_cache_guard.py` forbids restyling a cached font), with its isolation check in `tests/test_engine_context.py`.

- [x] **Step 1: Write the failing tests** (fixture fonts from Task 2): `needs_shaping` is False
  for Latin, True for Arabic, Devanagari, Thai and Hebrew (direction only), False for all when
  capabilities say no; Arabic "سلام" renders narrower through `render_shaped_line` than through an
  unshaped `pygame.font` render of the same file and size; a Devanagari conjunct ("क्ष") renders
  differently from its unshaped render; the same file and size reuse one font object; two engine
  contexts don't share it; Vera asked for Arabic draws (boxes) without error; the runs of
  "سلام 42!" and "שלום" lay out right to left, those of "Hi سلام" and "abc" left to right; a
  mixed "Hi سلام" render's left part matches a plain left-to-right render of "Hi" in that font
  (the Latin is not reversed); the Arabic of "Hi سلام" and "Hi سلام عليكم!" matches the words
  shaped alone right to left, and the left of "سلام ٤٥٦" matches "٤٥٦" left to right, both
  against `pygame.font` renders made in the test, not through the shaping module; the runs hold
  every character once.
- [x] **Step 2: Run.** Expected: FAIL.
- [x] **Step 3: Implement.**
- [x] **Step 4: Run** tests/fonts and the guards. Expected: PASS.
- [x] **Step 5: Commit.**

### Task 6: The text sites ask the shaping helper first

**Files:**
- Modify: `src/glitchygames/fonts/font_manager.py` (`TextFont.render`, and `render_line`'s path
  through it), `src/glitchygames/ui/text_widgets.py` (`TextSprite`/`TextLine` rendering,
  `MultiLineTextBox._render_visible_lines`)
- Test: `tests/fonts/test_font_manager.py`, `tests/ui/test_multiline_textbox.py`,
  `tests/ui/test_widgets.py`

**Interfaces:**
- Consumes: Task 5.
- Produces: one shared branch, `font_manager.shaped_line` (with `font_file_of`,
  `font_point_size_of`; `FontManager.PYGAME_FONT_FILES` is a process-wide weak map from a
  pygame.font object to its file, a fixed fact of that object, so it cannot name another game's
  file; audit row): `TextFont.render` (so `render_line` and `TextLine`), `render_label` through
  `render_shaped_label` (so `TextSprite`) and `MultiLineTextBox` (baseline on the line's rise) use
  it. Each site, for a line where `needs_shaping(text=...)`, draws
  `render_shaped_line(font_file=<the font's resolved file>, point_size=<its size>, ...)` instead of
  its own render (`shaped_line` calls it and returns its `ShapedLine`: one path, so the sites'
  tests and the sites cannot drift); otherwise unchanged. The font's file: a freetype font's `.path`; a pygame.font
  font made by FontManager, the file FontManager resolved for its configuration
  (`bundled_font_path(font_name=settings.name)`, memoized); `None` (pygame's default) when no file
  resolves. A freetype line's baseline placement in the text box is kept for shaped lines too
  (the shaped surface's baseline is at the `pygame.font` ascent: place it so the baselines match).

- [x] **Step 1: Write the failing tests**: a TextFont line, a TextSprite and a multi-line text box
  each given "سلام" with a fixture Arabic font draw the same pixels as `render_shaped_line` for
  that file and size (joined); a Latin line's pixels are unchanged from before (compare with the
  site's previous render path); with capabilities saying no shaping, the Arabic line draws through
  the site's own render without error; a mixed "Hi سلام" line is drawn by the shaping path.
- [x] **Step 2: Run.** Expected: FAIL.
- [x] **Step 3: Implement.**
- [x] **Step 4: Run** tests/fonts, tests/ui, src/apps/bitmappy/tests, the demo member tests and
  the repository guards. Expected: PASS; Latin goldens and screenshots unchanged (run
  `uv run glitchygames verify` if any golden draws a text box).
- [x] **Step 5: Commit.**

### Task 7: Ink spacing covers the new scripts

**Files:**
- Modify: `src/glitchygames/fonts/font_manager.py` (`INK_MEASURED_TEXT`, `ink_extent`),
  `src/glitchygames/ui/text_widgets.py` (the text box's extent when it may draw shaped lines)
- Test: `tests/fonts/test_font_manager.py`, `tests/ui/test_multiline_textbox.py`

**Interfaces:**
- Produces: `INK_MEASURED_TEXT` also holds every character of Task 1's `Arab`, `Hebr`, `Deva` and
  `Thai` ranges (a font lacking them skips them, as today); the text box's line height is the
  larger of its font's extent and the extent of the `pygame.font` font of the same file and size
  when any of its lines needs shaping.

- [x] **Step 1: Write the failing tests**: every glyph of the Thai and Devanagari fixture faces in
  their ranges fits their measured extent (the invariant sub-plan 1 has for Latin); two lines of
  the tallest-and-deepest Thai text ("ปฏิ์ญู", with marks above and below) in a text box with the
  Thai fixture font share no ink row; a Latin-only font's extent is unchanged (Vera 14 stays 14 and
  3).
- [x] **Step 2: Run.** Expected: FAIL.
- [x] **Step 3: Implement.**
- [x] **Step 4: Run** tests/fonts, tests/ui and the guards. Expected: PASS.
- [x] **Step 5: Commit.**

### Task 8: Docs and the master plan

**Files:**
- Modify: `docs/glitchygames/fonts/index.md` (scripts and shaping: which scripts shape, the
  capability probe, the probe fonts' licenses, direction runs and the one-script rule, full bidi
  waits for sub-plan 6), `.claude/rules/fonts.md` (one line: text in a shaping script goes through
  `fonts/shaping.py`), `plans/2026-12-05-font-library.md` (rewrite in place: stored ink extents
  move to sub-plan 5; the probe's browser check moves to sub-plan 4; sub-plan 2 done),
  `plans/future-work.md` (the font library entry: sub-plan 2 done)
- [x] **Step 1:** Write them; the docs build (`uv run mkdocs build --strict --config-file zensical.yml`) passes.
- [x] **Step 2:** The whole suite (`uv run pytest --dummy-only -q`): 0 failed, 100% coverage.
- [x] **Step 3: Commit.**

## Self-review notes

- Spec coverage (master section 4 and the rendering half of 5): the probe (3), format choice (4),
  shaping by line (5, 6), ink for the new scripts (7). Moved by ruling: stored extents (sub-plan
  5), the probe's browser check (sub-plan 4), bidi (sub-plan 6), the fallback chain by role and
  script and `FONTS` (sub-plan 3, where uncached faces first matter).
- Names across tasks: `front_end_capabilities`, `FrontEndCapabilities`, `scripts_in_text`,
  `SHAPED_SCRIPTS`, `RIGHT_TO_LEFT_SCRIPTS`, `needs_shaping`, `line_runs`, `render_shaped_line`,
  `fixture_font_path` are spelled the same in every task.
