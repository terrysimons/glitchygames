# Font library, sub-plan 1: catalog, cache and bundled core: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fonts are named in one engine catalog, read through a verified cache, and the engine
ships a small Latin/Greek/Cyrillic core, so `--font-name` and every font call can name any
cataloged face, and a game can ship its own.

**Architecture:** A strict pydantic catalog (`fonts/catalog.toml`, one entry per face: hashes,
scripts, license, sources) is the only list of fonts the engine knows. A cache folder beside the
sound cache holds verified copies (copied from the bundled file when missing or modified). A
resolver finds a name in the game's own catalog first, then the engine's, and returns a cached
path; FontManager's existing lookups go through it.

**Tech Stack:** Python 3.15, pygame-ce 2.5.8 (`pygame.freetype` to read character coverage),
pydantic, tomllib (read) and tomlkit (write), hatchling (wheel), PyInstaller (`bitmappy.spec`).

**Spec:** `plans/2026-12-05-font-library.md` (the master plan; this is its sub-plan 1).

## Global Constraints

- Accept a font license that allows free and open redistribution (commercial preferred);
  flag restricted ones for the owner; reject fonts with no license text or a fee (master,
  decision 2; memory `font-license-policy`).
- An OFL Reserved Font Name face is shipped and cached unmodified, never subset or renamed.
- No network in this sub-plan's runtime code or tests; downloading the core files is a
  development step done once, by hand or the catalog tool, and the files are committed.
- Every bundled file matches its catalog SHA-256; every face covers the scripts it declares.
- `GLITCHYGAMES_FONT_CACHE_ROOT`: unset = the platform cache folder
  (`state.paths.get_cache_directory('glitchygames')`), a path = that folder, empty = no disk
  cache (read the bundled file directly). The test harness sets it empty, as it does
  `GLITCHYGAMES_SOUND_CACHE_ROOT`.
- Cache layout: `<root>/fonts/<id>/<first 16 hex of sha256>.<format>`.
- Data classes are frozen pydantic models with `extra='forbid'`; no `assert` outside tests;
  keyword arguments; full names; American spelling; TOML writes through tomlkit only.
- New module-level mutable state must be a `ContextSlot` or listed in the process-state guard;
  this plan adds none (the catalog is read per call or held immutably).
- Every new environment variable, option or tool is documented in the same branch (memory).

## Rulings recorded here (and written into the master plan)

- **A game's own fonts and its declarations live in its package, not `[tool.glitchygames]`.**
  The master said `[tool.glitchygames] fonts`; but that table is the repository's project
  settings and is not shipped in a game's wheel, so an installed game could not read it. A game
  ships `<game package>/fonts/catalog.toml` (the engine catalog's schema, sources `bundled`
  relative to that folder) for its own faces; the list of engine fonts a game uses becomes a
  scene class attribute `FONTS`, as `SOUNDS` is, in sub-plan 3 where the fetcher first needs it.
- **Ink extents are not stored in this sub-plan.** The master stores each face's measured rise
  and drop in the catalog; that serves CJK faces, which arrive in sub-plan 5, and the per-script
  measuring is sub-plan 2's. The core faces are small enough for `ink_extent` at run time.
- **Derived `desktop`/`browser` columns wait for sub-plan 4**, the first code that reads them.

## Review Focus

1. A cached file that was edited, truncated or replaced by a different version: it must be
   replaced from the bundled copy, never loaded (Task 6).
2. A bundled file in an installed engine that no longer matches its hash (a broken install or a
   hand edit): refused with an error naming the file, not loaded silently (Task 6); the game
   still starts and draws with Vera, after one ERROR (the owner, 2026-12-05; final fixes).
3. A font name in any case, or a name that is both a catalog id and an installed system font:
   the catalog wins, case-insensitively, so `--font-name Vera` and `--font-name vera` load the
   same file as before (Task 8).
4. A game catalog naming a face the engine also has: the game's wins, and an unloadable game face
   falls through to the engine's with one log line (Task 7).
5. A cache folder that cannot be written (read-only, full disk): the bundled file is used
   directly and the failure is logged once; the game still draws (Task 6).

---

### Task 1: Script coverage

**Files:**
- Create: `src/glitchygames/fonts/scripts.py`
- Test: `tests/fonts/test_font_scripts.py`

**Interfaces:**
- Produces: `SCRIPT_CHARACTERS: Mapping[str, str]` (ISO 15924 code to the characters a face must
  have to cover it), `covered_scripts(*, font_path: Path) -> frozenset[str]`.

Required characters (exact): `Latn` = `A`-`Z`, `a`-`z`, and `ÀÁÂÃÄÅÇÈÉÊËÌÍÎÏÑÒÓÔÕÖÙÚÛÜÝàáâãäåçèéêëìíîïñòóôõöùúûüýÿ`;
`Grek` = U+0391-U+03A9 except U+03A2, and U+03B1-U+03C9; `Cyrl` = U+0410-U+044F and `ЁёЇїІіЄєЎў`.
Later sub-plans add codes; a code's set never shrinks.

- [ ] **Step 1: Write the failing tests**

```python
def test_vera_covers_latin_but_not_greek_or_cyrillic():
    path = BUNDLED_FONT_DIRECTORY / 'Vera.ttf'
    assert covered_scripts(font_path=path) == frozenset({'Latn'})


def test_a_script_is_covered_only_with_every_required_character(tmp_path):
    # A real face reporting one Greek letter missing does not cover Greek
    ...  # subclass pygame.freetype.Font whose get_metrics returns None for 'Ω' (as in
         # tests/fonts/test_font_manager.py's NoLatinGlyphs); covered_scripts accepts a
         # font_factory keyword for this, defaulting to pygame.freetype.Font


def test_script_characters_are_not_empty_and_unique():
    for code, characters in SCRIPT_CHARACTERS.items():
        assert characters and len(set(characters)) == len(characters), code
```

- [ ] **Step 2: Run them to see them fail**

Run: `uv run pytest tests/fonts/test_font_scripts.py -q -n 0 --dummy-only --no-cov`
Expected: FAIL (ModuleNotFoundError: glitchygames.fonts.scripts)

- [ ] **Step 3: Implement** `covered_scripts(*, font_path: Path, font_factory: Callable[[Path, int], pygame.freetype.Font] = pygame.freetype.Font) -> frozenset[str]`: open the face at size 16 and keep each code whose every character has metrics (`get_metrics(c)[0] is not None`, typed through `GameFont` as `ink_extent` does).

- [ ] **Step 4: Run** the Step 2 command. Expected: PASS.

- [ ] **Step 5: Commit** (`SKIP=replay-metrics git commit`), files listed explicitly.

### Task 2: The catalog schema and loader

**Files:**
- Create: `src/glitchygames/fonts/catalog.py`, `src/glitchygames/fonts/catalog.toml`
- Test: `tests/fonts/test_font_catalog.py`

**Interfaces:**
- Produces (all frozen, `extra='forbid'`):
  - `BundledSource(kind: Literal['bundled'], path: str)` (relative to the catalog's folder),
    `FontsourceSource(kind: Literal['fontsource'], font_id: str, version: str, subset: str,
    weight: int, style: Literal['normal', 'italic'])`, `GithubSource(kind: Literal['github'],
    repository: str, tag: str, asset: str)`; `FontSource` = their discriminated union on `kind`.
  - `FontFile(format: Literal['ttf', 'otf', 'woff', 'woff2'], sha256: str, bytes: int,
    sources: tuple[FontSource, ...])` (sha256: 64 lowercase hex; at least one source).
  - `FontLicense(spdx: str, text: str, reserved_font_name: str | None, review: str | None)`
    (`text`: a path relative to the catalog's folder, or a URL for a stated-on-a-page license).
  - `FontEntry(id: str, family: str, weight: int, italic: bool, kinds: frozenset[Literal[
    'readable', 'pixel', 'display', 'monospace']], grid: int | None, scripts: frozenset[str],
    license: FontLicense, files: tuple[FontFile, ...])` (`id`: lowercase `[a-z0-9-]+`; `grid`
    only for `pixel`).
  - `FontCatalog(directory: Path, fonts: tuple[FontEntry, ...])` with
    `entry(*, font_id: str) -> FontEntry | None` (case-insensitive) and
    `bundled_path(*, file: FontFile) -> Path | None`.
  - `load_catalog(*, path: Path) -> FontCatalog`; `ENGINE_CATALOG_PATH: Final[Path]` and
    `engine_catalog() -> FontCatalog` (reads `ENGINE_CATALOG_PATH` each call; no module state).
  - Duplicate ids in one catalog: `ValueError` naming the id.
- The engine catalog starts with the four Vera faces (ids `vera`, `verabd`, `verait`, `verabi`;
  `spdx = 'Bitstream-Vera'`, text `bitstream_vera/COPYRIGHT.TXT`, sources `bundled`).

- [ ] **Step 1: Write the failing tests**: the engine catalog loads and holds the four Vera ids;
  `entry(font_id='VERA')` finds `vera`; a catalog with an unknown field, a bad sha256, a `grid`
  on a non-pixel face or a duplicate id fails to load (each its own test, from a TOML string
  written to `tmp_path`); `bundled_path` of Vera's file is `bitstream_vera/Vera.ttf` under the
  catalog's folder.
- [ ] **Step 2: Run** `uv run pytest tests/fonts/test_font_catalog.py -q -n 0 --dummy-only --no-cov`.
  Expected: FAIL (module missing).
- [ ] **Step 3: Implement** the models, `load_catalog` (tomllib, `model_validate` per entry), and
  write `catalog.toml` with the Vera entries (their sha256 and sizes computed once with
  `hashlib`; bytes as `wc -c`).
- [ ] **Step 4: Run** the Step 2 command. Expected: PASS.
- [ ] **Step 5: Commit.**

### Task 3: The catalog is true: hashes, coverage and licenses

**Files:**
- Modify: `tests/fonts/test_font_catalog.py`
- Create: `src/glitchygames/fonts/font_licenses.py`

**Interfaces:**
- Produces: `ACCEPTED_FONT_LICENSES: frozenset[str]` = `{'OFL-1.1', 'Apache-2.0', 'MIT',
  'CC0-1.0', 'Bitstream-Vera', 'Ubuntu-font-1.0', 'LicenseRef-Misaki', 'LicenseRef-k8x12'}`
  (the custom texts the owner accepted, 2026-12-05) and
  `license_problems(*, entry: FontEntry, catalog: FontCatalog) -> list[str]` (empty when fine).

- [ ] **Step 1: Write the failing tests** (parametrized over every entry of the engine catalog):
  - every bundled file's SHA-256 and size match its catalog row;
  - `entry.scripts <= covered_scripts(...)` of its bundled file;
  - `license_problems` is empty: the SPDX id is accepted or `review` is set; a path `text` exists
    beside the catalog; a reserved name, when given, is a non-empty string.
  - Planted-defect tests (each must fail on purpose, proving the gate): one changed byte in a
    copied catalog's file fails the hash check; a face declaring `Grek` that lacks it fails the
    coverage check; `spdx = 'CC-BY-NC-4.0'` with no review fails the license check.
- [ ] **Step 2: Run.** Expected: FAIL (`font_licenses` missing).
- [ ] **Step 3: Implement** `font_licenses.py`.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit.**

### Task 4: The catalog tool

**Files:**
- Create: `scripts/font_catalog.py` (run as `uv run python -m scripts.font_catalog`)
- Test: `tests/scripts/test_font_catalog_tool.py` (a test of the repository's tooling, its own file)

**Interfaces:**
- Consumes: Task 1 `covered_scripts`, Task 2 models.
- Produces: `add_entry(*, catalog_path: Path, font_path: Path, font_id: str, family: str,
  weight: int, italic: bool, kinds: Sequence[str], grid: int | None, spdx: str,
  license_text: str, reserved_font_name: str | None, sources: Sequence[FontSource]) -> FontEntry`
  (computes sha256, bytes, scripts; refuses an existing id; appends with tomlkit, keeping
  comments) and a `main(argv)` with an `add` subcommand mirroring those keywords.

- [ ] **Step 1: Write the failing tests**: adding a copy of Vera to a `tmp_path` catalog writes
  an entry whose hash, size and scripts match the file and which `load_catalog` accepts; adding
  the same id again raises; comments in the catalog survive an add; `main(['add', ...])` called
  in-process does the same (memory: a child-process run adds no coverage).
- [ ] **Step 2: Run.** Expected: FAIL (module missing).
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit.**

### Task 5: The bundled core

**Files:**
- Create: `src/glitchygames/fonts/core/<family-slug>/<files>` and each family's license text
- Modify: `src/glitchygames/fonts/catalog.toml` (through the Task 4 tool), `bitmappy.spec`
  (`datas`: add `src/glitchygames/fonts/core` beside `bitstream_vera`)

The core (master, "The core"): Noto Sans Regular and Bold (static, latin-greek-cyrillic),
Atkinson Hyperlegible Next Regular and Bold, Lexend Regular (RFN "RevReading Lexend"), JetBrains
Mono Regular and Bold, Noto Sans Mono Regular, Press Start 2P (RFN, pixel, grid 8), Monogram
(CC0, pixel; its grid from the font), Pixelify Sans Regular, Silkscreen Regular, Bungee, Russo
One (RFN "Russo"), Orbitron Regular (RFN "Orbitron"). Sources: each family's Google Fonts
download (`https://fonts.google.com/download/list?family=<Family>`, recorded as the face's
Fontsource source with its version where Fontsource has it, else its GitHub release); Monogram
from its author's release. Download into `$CLAUDE_JOB_DIR/tmp/font-downloads/<family>/` (each
its own empty folder; never run anything from there), check each license file against the rule,
then copy the static TTFs and license texts into `core/`.

- [ ] **Step 1: Write the failing test**: a test listing the core ids above asserts each is in
  the engine catalog, has the kinds named above, and loads in both renderers (`pygame.font.Font`
  and `pygame.freetype.Font` at 14 and render a non-empty line); the Task 3 tests then cover
  their hashes, scripts and licenses.
- [ ] **Step 2: Run.** Expected: FAIL (ids missing).
- [ ] **Step 3: Add** each face with the Task 4 tool. A face whose coverage check shows fewer
  scripts than the research claimed is cataloged with what it covers (record the difference in
  the commit message); one failing the license rule is left out and reported to the owner.
- [ ] **Step 4: Run** `uv run pytest tests/fonts -q --dummy-only --no-cov`. Expected: PASS.
  Then check the wheel carries them: `uv build --package glitchygames` and list `fonts/core` in
  the wheel (`unzip -l`); expected: every core file present.
- [ ] **Step 5: Commit** (fonts, licenses, catalog, spec; `git show --stat HEAD` compared with the
  intended files).

### Task 6: The cache

**Files:**
- Create: `src/glitchygames/fonts/font_cache.py`
- Modify: `tests/harness.py` (set `GLITCHYGAMES_FONT_CACHE_ROOT` to `''` beside the sound one)
- Test: `tests/fonts/test_font_cache.py`

**Interfaces:**
- Produces: `FONT_CACHE_ROOT_VARIABLE: Final = 'GLITCHYGAMES_FONT_CACHE_ROOT'`,
  `font_cache_root() -> Path | None` (the Global Constraints' three cases, read at call time),
  `cached_font_path(*, root: Path, entry: FontEntry, file: FontFile) -> Path`,
  `ensure_cached(*, catalog: FontCatalog, entry: FontEntry, file: FontFile, root: Path | None)
  -> Path | None`, and `CorruptBundledFontError(ValueError)`.
- Behavior of `ensure_cached`: root None returns the bundled path (after checking its hash); a
  cached file whose hash matches is returned; otherwise the bundled file is checked and copied
  atomically (temporary file in the same folder, then `os.replace`) and the copy re-checked; a
  file with no bundled source and no valid cached copy returns None (sub-plan 3 fetches); a
  bundled file whose hash differs raises `CorruptBundledFontError` naming the path; an
  unwritable cache logs one warning and returns the verified bundled path.

- [ ] **Step 1: Write the failing tests**: `font_cache_root` for unset/path/empty
  (`monkeypatch.setenv`/`delenv`); first call copies Vera into `tmp_path/fonts/vera/<prefix>.ttf`;
  a cached copy with one changed byte is replaced; a truncated copy is replaced; a correct copy is
  returned without rewriting (its modification time unchanged); a corrupt bundled copy (a
  catalog in `tmp_path` pointing at an altered file) raises naming it; a read-only cache folder
  (`chmod 0o500`, skipped on Windows) returns the bundled path and logs once (`caplog`); root
  None returns the bundled path; a file whose only source is `fontsource` and no cached copy
  returns None.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `uv run pytest tests/fonts -q --dummy-only --no-cov` and the process-state
  and engine-context guards (`tests/test_process_state_guard.py`, `tests/test_engine_context.py`).
  Expected: PASS.
- [ ] **Step 5: Commit.**

### Task 7: The resolver

**Files:**
- Create: `src/glitchygames/fonts/resolver.py`
- Test: `tests/fonts/test_font_resolver.py`

**Interfaces:**
- Consumes: Tasks 2 and 6.
- Produces: `GAME_FONT_CATALOG: Final = 'fonts/catalog.toml'` (inside a game package),
  `game_catalog(*, game_package: str | None) -> FontCatalog | None` (via
  `importlib.resources.files`; None when absent), and `resolve_font_file(*, font_name: str,
  game_package: str | None) -> Path | None`: the game catalog's entry first, then the engine's;
  for an entry, its first file in the order `ttf`, `otf`, `woff` (WOFF2 waits for sub-plan 2's
  capability probe) that `ensure_cached` returns; a game entry that fails (missing file, bad
  hash) logs once and falls through to the engine's entry of that id; None when no catalog has
  the name.

- [ ] **Step 1: Write the failing tests**: `vera` resolves to the bundled or cached Vera; an
  unknown name resolves to None; a stand-in game package (in `tmp_path`, put on the import path
  by `monkeypatch.syspath_prepend`, with `fonts/catalog.toml` naming `vera` pointing at a copy of
  VeraBd) resolves `vera` to the game's file; the same stand-in whose file is altered logs once
  and resolves to the engine's Vera; `game_package=None` skips the game step.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit.**

### Task 8: FontManager reads through the resolver

**Files:**
- Modify: `src/glitchygames/fonts/font_manager.py` (`bundled_font_path`,
  `BUNDLED_FONT_FILE_NAMES`, the two fallback sites at about lines 1016 and 1069),
  `src/glitchygames/testing/text_metrics.py`, the tests using `BUNDLED_FONT_FILE_NAMES`
- Test: `tests/fonts/test_font_manager.py`

**Interfaces:**
- Consumes: Task 7 `resolve_font_file`.
- Produces: `bundled_font_path(*, font_name: str) -> Path | None` keeps its name and meaning
  ("a font the engine knows"), now via `resolve_font_file(font_name=..., game_package=...)`, the
  game package taken from the current engine context's game engine's game, as the sound
  cache's folder is (`replay.tools.identity.game_package`), else None (final fixes: the active
  scene was wrong during `setup()` and under the engine's own pause and game-over scenes). `BUNDLED_FONT_FILE_NAMES` is removed after
  `git grep` shows every user (memory: grep every user before removing a name); its users read
  the catalog instead. The Vera fallback sites resolve `vera` through the same call.

- [ ] **Step 1: Write the failing tests**: `--font-name noto-sans-regular` (a `FontManager`
  configured with it) loads the core Noto Sans file in both font systems; `Vera` and `vera` load
  the same file as before (compare paths and a rendered line's pixels with today's); a name that
  is a catalog id is never looked up with `SysFont` (patch `pygame.freetype.SysFont` and
  `pygame.font.SysFont` to fail if called).
- [ ] **Step 2: Run.** Expected: FAIL (`noto-sans-regular` falls to SysFont today).
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `uv run pytest tests/fonts tests/ui src/apps/bitmappy/tests -q --dummy-only --no-cov`,
  then the whole gate (`uv run nox -s static-analysis`). Expected: PASS, 0 errors.
- [ ] **Step 5: Commit.**

### Task 9: Documentation and the master plan

**Files:**
- Modify: `docs/glitchygames/fonts/index.md` (the catalog, the core with its licenses, the cache
  and `GLITCHYGAMES_FONT_CACHE_ROOT`, a game's own `fonts/catalog.toml`, the catalog tool),
  `docs/includes/abbreviations.md` if new abbreviations appear, `plans/2026-12-05-font-library.md`
  (rewrite in place: the game catalog in its package and `FONTS` on the scene class, replacing
  `[tool.glitchygames] fonts`; ink extents stored from sub-plan 2 or 5), `plans/future-work.md`
  (the master's entry, sub-plan 1 done), and CLAUDE.md's one font line only if it stays within
  360 lines; otherwise the font rules go in `.claude/rules/fonts.md` (a new file: ask the owner
  first).
- [ ] **Step 1:** Write the docs; `uv run nox -s docs-serve` is not needed, but the docs build's
  link check is (`uv run mkdocs build --strict -f zensical.yml` or the project's docs gate).
- [ ] **Step 2:** `git grep -n "BUNDLED_FONT_FILE_NAMES\|tool.glitchygames\] fonts"` in `*.md`
  and code: expected none left stale.
- [ ] **Step 3: Commit**, then the whole suite in the background
  (`uv run pytest --dummy-only -q`), expected 100% coverage and no failures.

## Self-review notes

- Spec coverage: catalog (Tasks 2-4), cache (6), core (5), resolver first steps (7-8), licenses
  (3). Deferred by ruling: stored ink extents (2/5), derived browser column (4), `FONTS` (3),
  WOFF2 selection (2), fetching (3), tools beyond the catalog tool (3).
- Types used across tasks: `FontEntry`, `FontFile`, `FontCatalog`, `ensure_cached`,
  `resolve_font_file`, `covered_scripts` are spelled the same in every task.
