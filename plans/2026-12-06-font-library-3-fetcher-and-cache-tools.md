# Font library, sub-plan 3: the fetcher and the cache tools: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Status: planned 2026-12-06, waiting on the owner's answers below.** Written to the owner's plan
rules: decisions, reasoning, files, interfaces and tests named as behaviors, no complete code.

**Goal:** A live game gets the catalog fonts it declares (`FONTS`) that are not on disk yet,
downloaded from Fontsource or a GitHub release (a plain asset or a file inside a release zip),
checked against the pinned SHA-256 and written to the font cache, without ever blocking a frame
and without the network in tests, replays or headless runs. A face that is still unavailable is
replaced by the fallback chain by role and script. Recordings name the fonts they drew with, a
replay refuses when they are missing, and the `font-cache-{list,verify,clear,fill}` tools manage
the cache through one API.

**Architecture:** `fonts/fetch.py` is the only code that opens a network connection for fonts:
async coroutines over `httpx2.AsyncClient` (already an engine dependency), one per catalog file,
trying its sources in order and keeping bytes only when their SHA-256 matches. A `StartupFonts`
object, built beside `StartupSounds`, owns a private asyncio event loop and advances it in the
CRT power-on's idle time each frame (no threads); the rest is finished before the game is built,
within a bounded deadline. The cache gains a write path for fetched bytes and the
inventory/verify/clear/fill API; the registry gains four thin tools over it. The resolver gains
the fallback chain. The recording header gains the fonts' resolutions; a replay pins them.

**Tech Stack:** Python 3.15, httpx2 2.16.2 (already in `pyproject.toml` and uv.lock: an httpx
line with anyio on desktop and `httpx2-jsfetch` on Emscripten; its license is already in
`scripts/check_licenses.py`), asyncio, zipfile, pydantic, tomlkit (catalog writes).

**Spec:** `plans/2026-12-05-font-library.md` (the master plan; this is its sub-plan 3). Earlier
sub-plans: `plans/2026-12-05-font-library-1-catalog-cache-core.md`,
`plans/2026-12-05-font-library-2-capabilities-and-scripts.md`.

## Open questions for the owner (each with a recommendation)

1. **The power-on ends before the downloads do (slow network), or the power-on is skipped
   (`--no-crt-power-on`, a recording, the dummy driver).** Wait, or start the game at once with
   the fallback faces? **Recommend: wait, bounded** (`FONT_FETCH_DEADLINE_SECONDS`, about 10 s in
   all, the per-source timeout inside it), pumping events and keeping the power-on's last frame
   on screen so the OS never marks the window hung; then start with the fallback chain and log
   which fonts were not fetched. Unfinished downloads leave nothing in the cache (atomic writes)
   and the next launch tries again. Sub-plan 8's loading screen later replaces the wait. The
   other way (start at once) means a font that arrives a second later is unused until the next
   launch, and a game's first launch online draws boxes for nothing.
2. **What the fallback chain covers now.** The master's chain (core face for the role if it
   covers the script, then the catalog's cached readable face for that script, then Unifont, then
   Vera) can answer two questions: (a) "this face is unavailable, which face replaces it?" and
   (b) "this line holds a script the chosen face lacks, which face draws those characters?"
   (per-run font substitution in the renderer). **Recommend: (a) now, keyed on the unavailable
   face's kinds and scripts; (b) in sub-plan 5**, where the first faces for non-core scripts
   arrive with the script packs and per-run substitution has real faces to test against. (b) is
   recorded in `plans/future-work.md`.
3. **The core face for each role** (the chain's first step). **Recommend:** readable: Noto Sans
   (Regular, Bold for weight 700: Latin, Greek, Cyrillic, Devanagari); monospace: Noto Sans Mono
   (Latin, Greek, Cyrillic; JetBrains Mono has no Devanagari either and Noto matches the readable
   face); pixel: Press Start 2P (Latin, Greek, Cyrillic; 8 px grid); display: Russo One (Latin,
   Cyrillic), falling to the readable face for any script it lacks. A face's role is its first
   kind in the order pixel, monospace, display, readable (a pixel monospace face is a pixel face
   first, since its grid matters most).
4. **GNU Unifont's step in the chain.** Its downloads are on unifoundry.com and the GNU mirrors,
   neither Fontsource nor GitHub, so cataloging it needs a third source kind (a plain HTTPS URL).
   **Recommend: write and test the step now with a fixture entry, and catalog the real Unifont in
   sub-plan 5** (with the `url` source kind, decided there with its pinned hash); until then the
   step finds nothing cached and passes to Vera.
5. **License texts of fetched faces.** The master says a fetched face's license text "is fetched
   and cached with it". **Recommend instead: commit every cataloged face's license text** (a few
   KB each, `src/glitchygames/fonts/licenses/<family-slug>/`), so the catalog test can read and
   check each license offline, a game never shows a face whose license it cannot produce, and no
   second download can fail. The master's line is rewritten to match (Task 13).
6. **The first fetched faces in the engine catalog.** **Recommend:** the four Noto script faces
   sub-plan 2 uses as test fixtures (Arabic, Hebrew, Devanagari, Thai Regular, Fontsource script
   subsets, OFL, no Reserved Font Name, bytes and hashes already pinned in
   `tests/fonts/fixtures/catalog.toml`) become engine catalog entries with Fontsource sources only
   (not bundled), so a game can declare Arabic text and get a face that has it. The test fixtures
   stay as they are (tests never fetch). No real GitHub-zip entry yet: the zip kind is proven by
   doubles here and by the manual source check once sub-plan 5 catalogs one (Galmuri is the
   research's zip candidate).
7. **`font-cache-fill` under `--no-font-downloads`.** **Recommend: fill downloads anyway**: it is
   an explicit request to fetch (offline machines, builds), and the flag is about a game reaching
   the network by itself. Only `GLITCHYGAMES_FONT_DOWNLOADS=never` (the harness's switch) and an
   empty `GLITCHYGAMES_FONT_CACHE_ROOT` stop it, with `ExitCode.OPTIONS_REFUSED`.

## Rulings (the designer's, written into the master plan by Task 13)

- **HTTP client: httpx2**, already an engine dependency (`ai/local_service.py` uses it), so no
  new package or license review. `AsyncClient` follows GitHub's release redirects; every URL and
  every redirect target must be `https` (a downgrade is a failed source). If httpx2's
  `AsyncClient` or `MockTransport` turns out missing (Task 4, Step 1), stop and report: the
  fallback is asyncio streams with `ssl`, which the master names.
- **How the async fetch fits the single-threaded loop** (memory `games-are-single-threaded`):
  the downloads are coroutines on a private `asyncio` event loop owned by `StartupFonts`. Each
  power-on frame's idle work advances that loop for its share of `IDLE_WORK_SECONDS` (schedule
  `loop.stop` after the budget, then `run_forever`), so sockets are read only in that slice, on
  the main thread, and the frame's other work never waits on a host. `finish` advances it in
  slices between event pumps until done or the deadline. On an already-running loop
  (`GameEngine.start_async`) the session's task is created on that loop instead and the awaited
  ticks advance it; no nested loop. Tasks copy the creating engine context's `contextvars`, so
  `current_context()` inside a download is the game's. Time budgets read
  `clock.raw_counter_seconds` (a counter parameter in tests: the harness clock does not advance);
  network timeouts are httpx2's own.
- **Only declared fonts are fetched, only at start**: `FONTS` plus the `--font-name` value. A
  font first asked for mid-game is never fetched then: it resolves or falls back (master: never
  mid-frame).
- **The GitHub-zip source** (`kind = "github-zip"`): repository, tag, asset (the zip), member
  (the path inside the zip), `asset_sha256` and `asset_bytes`. The zip is checked against
  `asset_sha256` before it is opened (a swapped archive is never unzipped); the member is read by
  exact name, never extracted to a path (no zip-slip), its decompressed size capped at the file's
  `bytes`, then checked against the file's `sha256`. `asset_bytes` is what the progress total
  counts for that file, since the zip is what is downloaded. One session downloads a given asset
  once and keeps it in memory while members are read.
- **The recording names what drew, not what was asked**: per declared font, the id and the
  SHA-256 of the file used, or that it was unavailable and which face replaced it. A replay pins
  those answers (a `ContextSlot`), so a font fetched after the recording does not change a
  replay's pixels, and refuses with `ExitCode.UNUSABLE_INPUT` when a pinned file is not on disk
  (never fetching). A recording without the record runs as before: the goldens and bundled demos
  need no re-recording.
- **Unknown ids in `FONTS` are refused at start** (as `SOUNDS` refuses what it cannot compile):
  a programmer's error the game's own tests catch.
- **Disk-stored ink extents belong to sub-plan 5**, not here: the owner's ruling (2026-12-05)
  ties them to the first CJK faces, whose tens of thousands of glyphs make run-time measuring
  slow; the faces this plan fetches have hundreds. Nothing in this plan's cache layout blocks a
  later extents file beside each cached font.
- **The cache stays shared across games**: files are keyed on id and hash, not on the game, so a
  game's clear removes its declared and own-catalog faces' files, and another game simply copies
  or fetches them again.

## Global Constraints

- No network in tests or CI, ever. Doubles for Fontsource (jsDelivr: 200 with the bytes, 404 for
  a missing file) and GitHub (a 302 to `objects.githubusercontent.com`, then 200; a zip built in
  the test with `zipfile`) are built from those hosts' documented behavior, injected as an
  `httpx2.MockTransport`. A test reaching the real network fails (Task 3's guard).
- Downloads never block a frame: they run only in idle work and in `finish`, never in a scene's
  frame, never in a replay, never under `--headless`, never with `--no-font-downloads`.
- License rule (memory `font-license-policy`): accept a license allowing free redistribution
  (commercial preferred); flag restricted ones for the owner (`review`); reject no license text
  or a fee. The catalog test fails a face with neither.
- A game's fonts win in that game only (master decision 5): the replay pins, the fallback answers
  and every new per-game state are `ContextSlot`s with isolation checks in
  `tests/test_engine_context.py`; process-wide caches keyed on the resolved file.
- One TOML writer: tomlkit (the catalog tool); reading stays tomllib.
- Every new option, subcommand and environment variable is documented in the same branch
  (memory `document-new-env-vars-and-options`): options in `docs/architecture/argument_system.md`,
  subcommands in `docs/architecture/gameplay_replay.md`, variables in
  `docs/glitchygames/fonts/index.md`, CLAUDE.md's Testing Guidelines (the harness sets one) and
  the reading module's docstring.
- Project rules: frozen pydantic models (`extra='forbid'`), keyword arguments, full names,
  American spelling, `mocker` only, test-first, no suppressions or getattr/setattr dodges without
  the owner's yes, module-level mutable state a `ContextSlot` or an audited row, `clock` for time,
  and the repository guards (text-mode, engine wheel, no `sys.path`, Bitmappy packaging,
  process-state, engine-context, engine doors) before a task is called done.

## Review Focus

1. A host answering slowly: no frame of the power-on is longer than its idle budget plus one
   socket read; the game starts by the deadline with fallbacks (Task 7).
2. A tampered download (one byte changed, a swapped zip, a zip member larger than its `bytes`):
   discarded, the next source tried, nothing written to the cache (Task 4).
3. A test, a replay, `--headless` or `--no-font-downloads`: no connection is opened (Task 3).
4. A replay recorded while a font was unavailable, replayed after it was fetched: drawn with the
   same fallback face as recorded (Task 9).
5. Two games in one process (the Arcade): one game's fetched or pinned fonts never answer for
   the other (Tasks 7 to 9).

---

### Task 1: The Vera fallback's cache key (pre-existing bug, regression first)

`plans/future-work.md` ("The font library") names it first for the next branch: the Vera
fallback of `FontManager.pygame_font` / `get_font` is cached under a settings-only key though its
file depends on the game's resolution of `vera`. Task 8 rewrites that branch, so the bug is fixed
before it. Skip this task if sub-plan 2's finishing work already fixed it (check the future-work
entry and `git log -S`).

**Files:**
- Modify: `src/glitchygames/fonts/font_manager.py`
- Test: `tests/fonts/test_font_manager.py`

- [ ] **Step 1: Name the test gap and write the failing test**: two engine contexts, one game
  whose catalog overrides `vera` with a fixture face; each context's fallback font object is from
  its own file (the override game's never answers for the other, in either order).
- [ ] **Step 2: Run** `uv run pytest tests/fonts/test_font_manager.py -q -n 0 --dummy-only --no-cov`. Expected: FAIL.
- [ ] **Step 3: Fix**: the fallback's cache key carries the resolved file (`font_cache_key`'s
  `font_path`). Sweep every font cache write in `fonts/` and `ui/` for the same defect class (a
  key without the resolved file) and report covered and uncovered sites.
- [ ] **Step 4: Run** Step 2's command, tests/fonts and the guards. Expected: PASS.
- [ ] **Step 5: Commit**, and remove the entry from `plans/future-work.md`.

### Task 2: The GitHub-zip source kind and each source's URL

**Files:**
- Modify: `src/glitchygames/fonts/catalog.py`
- Test: `tests/fonts/test_font_catalog.py`

**Interfaces:**
- Produces: `GithubZipSource(BaseModel)` (frozen, `extra='forbid'`: `kind: Literal['github-zip']`,
  `repository`, `tag`, `asset`, `member`, `asset_sha256` (64 lowercase hex), `asset_bytes`)
  joined to `FontSource`'s discriminated union; `download_url(*, source, file_format) -> str` for
  the three remote kinds (Fontsource: the master's versioned jsDelivr URL with the file's format
  as extension; GitHub and GitHub-zip:
  `https://github.com/{repository}/releases/download/{tag}/{asset}`), refusing `bundled`;
  `download_bytes(*, source, file) -> int` (`asset_bytes` for a zip, else the file's `bytes`).

- [ ] **Step 1: Write the failing tests**: a catalog with a `github-zip` source loads; a zip
  source missing `member` or with a short `asset_sha256` is refused; each kind's URL is the
  documented one (one example each, and the invariant that every URL starts with `https://`);
  `download_bytes` counts the zip for a zip source; the engine catalog still loads unchanged.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement**, and update the module docstring (the source kinds).
- [ ] **Step 4: Run** tests/fonts. Expected: PASS.
- [ ] **Step 5: Commit.**

### Task 3: The network switch and the harness guard

**Files:**
- Modify: `src/glitchygames/feature_flags.py` (declare `font-downloads`), `tests/harness.py`
- Create: `src/glitchygames/fonts/downloads.py` (the gate)
- Create: `tests/test_font_download_isolation_guard.py` (a distinct subject, like
  `tests/test_ai_service_isolation_guard.py`)
- Test: `tests/fonts/test_font_downloads.py`, `tests/test_feature_flags.py`

**Interfaces:**
- Produces: the flag `font-downloads` (default on, `--font-downloads` / `--no-font-downloads`;
  unavailable in the browser build, reason "a browser game carries its fonts in its bundle");
  `FONT_DOWNLOADS_VARIABLE = 'GLITCHYGAMES_FONT_DOWNLOADS'` (unset: as the flag says; `never`:
  no download in this process or its children, whatever was asked; any other value refused with
  a clear error at read time), read at call time; `reason_font_downloads_are_off() -> str | None`
  (one gate for every use, rule 3 of `feature_flags.py`: the variable, then a replay, then
  `--headless`, then the flag); `FontDownloadsDisabledError`.
- The harness sets `GLITCHYGAMES_FONT_DOWNLOADS=never` for the session (children inherit it).

- [ ] **Step 1: Write the failing tests**: each reason in order (variable, replay, headless,
  flag) turns downloads off with its reason, and on is None; a bad variable value is refused;
  the guard file: this suite's variable is `never`, and a child process that loads
  `tests.harness` sees it too (the AI guard's pattern); the flag's option pair exists on every
  game.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the new tests, tests/test_feature_flags.py, the feature-flag source guard
  and the process-state guard. Expected: PASS.
- [ ] **Step 5: Commit.**

### Task 4: The fetcher

**Files:**
- Create: `src/glitchygames/fonts/fetch.py` (module docstring: the rules below, numbered)
- Create: `tests/fonts/font_hosts.py` (the doubles: a `MockTransport` handler serving
  jsDelivr-shaped and GitHub-shaped responses from a table the test fills)
- Test: `tests/fonts/test_font_fetch.py`

**Interfaces:**
- Consumes: Task 2 (`download_url`, `download_bytes`), Task 3 (`FontDownloadsDisabledError`).
- Produces: `FetchedFile(BaseModel)` (frozen: `content: bytes`, `source_index: int`);
  `FetchFailure(BaseModel)` (frozen: the file, one reason per source tried);
  `async fetch_file(*, entry, file, client, progress) -> FetchedFile | FetchFailure` (sources in
  order, bundled skipped; streams the body, calling `progress(bytes_received_delta)`; refuses a
  body longer than the expected size as soon as it passes it; keeps the bytes only on a SHA-256
  match); `font_client(*, transport=None) -> httpx2.AsyncClient` (the only place a client is made:
  https only, redirects followed and each target checked https, per-source timeouts; with no
  transport it raises `FontDownloadsDisabledError` when the variable is `never`, so a test that
  reaches the network fails loudly; an injected transport is never the network).
- Rules: a source failing (HTTP error, timeout, wrong size, wrong hash, a zip whose
  `asset_sha256` differs, a missing member, a member over `bytes`, a non-https redirect) adds its
  reason and the next source is tried; all failing returns a `FetchFailure`, never raises. One
  asset is downloaded once per client session (an in-memory map owned by the session, not
  module state).

- [ ] **Step 1: Confirm httpx2 provides `AsyncClient`, `MockTransport` and streaming on this
  install** (a one-line `uv run python -c` import check). If not, stop and report.
- [ ] **Step 2: Write the failing tests** (all through the doubles): a Fontsource file with the
  right bytes is returned; one changed byte fails it and the GitHub source after it answers; a
  GitHub 302 to an https asset is followed, to an http one fails the source; a zip source reads
  its member and checks both hashes; a swapped zip is never opened (assert on the reason); a
  member larger than `bytes` is refused without reading it whole; a 404 then a timeout gives a
  `FetchFailure` with both reasons; two zip members from one asset download it once; progress
  deltas sum to the bytes received; with no transport and the harness's variable, the client
  refuses.
- [ ] **Step 3: Run.** Expected: FAIL.
- [ ] **Step 4: Implement.**
- [ ] **Step 5: Run** tests/fonts, the engine doors test and the guards. Expected: PASS.
- [ ] **Step 6: Commit.**

### Task 5: Writing fetched files and planning what is missing

**Files:**
- Modify: `src/glitchygames/fonts/font_cache.py` (rule 6: fetched files), `src/glitchygames/fonts/resolver.py`
- Test: `tests/fonts/test_font_cache.py`, `tests/fonts/test_font_resolver.py`

**Interfaces:**
- Produces: `store_fetched(*, root, entry, file, content) -> Path` (checks the hash again, writes
  atomically through `_write_atomically`; one shared write path for bundled and fetched bytes);
  `FontRequest(BaseModel)` (frozen: catalog, entry, file) and
  `missing_fonts(*, font_ids, game_package) -> tuple[FontRequest, ...]` in the resolver: for each
  id, the file it would use in `preferred_formats()` order among files that have a remote source,
  listed only when no valid cached or bundled copy of any preferred format exists (game catalog
  first, as resolution is). An unknown id raises `UnknownFontError`.

- [ ] **Step 1: Write the failing tests**: a stored file resolves on the next lookup with no
  fetch; `store_fetched` refuses content of another hash; with the cache disabled (empty root),
  nothing is missing that has no path either (`missing_fonts` returns the requests, and the
  caller cannot store them: Task 7 reports them unavailable); a bundled or cached font is never
  missing; WOFF2 is planned where it loads and TTF where it does not (both capability answers); a
  game's entry of an id shadows the engine's in the plan; an unknown id raises.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement**, updating both module docstrings.
- [ ] **Step 4: Run** tests/fonts. Expected: PASS.
- [ ] **Step 5: Commit.**

### Task 6: `FONTS` on the scene class

**Files:**
- Modify: `src/glitchygames/scenes/scene.py` (`FONTS: ClassVar[Sequence[str]] = ()`, commented
  as `SOUNDS` is), `src/glitchygames/fonts/resolver.py`
- Test: `tests/fonts/test_font_resolver.py`, `tests/scenes/` (the scene's class attributes test)

**Interfaces:**
- Produces: `declared_font_ids(*, game_class, font_name_option) -> tuple[str, ...]` (the class's
  `FONTS`, then the `--font-name` value when it is a catalog id, duplicates dropped, order kept;
  an id in neither catalog raises `UnknownFontError` naming the class).

- [ ] **Step 1: Write the failing tests**: a stand-in game's `FONTS` are listed in order;
  `--font-name` adds its id once; an unknown id is refused with the class's name; a game
  declaring none gives `()` (and Task 7 then makes no session).
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** tests/fonts, tests/scenes and the process-state guard. Expected: PASS.
- [ ] **Step 5: Commit.**

### Task 7: Fetching at start, in the power-on's idle time

**Files:**
- Create: `src/glitchygames/fonts/startup.py` (`StartupFonts`; docstring rules like
  `audio/startup.py`'s)
- Modify: `src/glitchygames/engine/game_engine.py` (`_run_game` and the async start: build it
  beside `_prepared_startup_sounds`, compose the two idle works, `finish` before `_build_game`)
- Test: `tests/fonts/test_font_startup.py`, `tests/test_game_engine_startup.py` (or the existing
  engine start test file)

**Interfaces:**
- Consumes: Tasks 3 to 6.
- Produces: `FetchProgress(BaseModel)` (frozen: `bytes_received`, `bytes_needed`, `fonts_done`,
  `fonts_needed`, `waiting: bool`, true while no byte has arrived since the last step; sub-plan 8
  draws the bar and spinner from it); `StartupFonts(*, requests, root, client_factory, counter=None)`
  with `step(budget_seconds)` (the blocking path: advance the private loop for the budget, at
  least one loop iteration), `start_on_running_loop()` (the async path), `finish(*, deadline_seconds,
  pump_events)`, `progress`, `unavailable: tuple[FetchFailure, ...]`.
  `_prepared_startup_fonts()` returns None (no session, no loop) when nothing is missing, when
  `reason_font_downloads_are_off()` gives a reason (logged once at INFO), or when the cache is
  disabled (each missing font logged unavailable once). The two idle works share the frame's
  budget: fonts take a small fixed slice first (network I/O is mostly waiting), sounds the rest.
- After `finish`, every failure is logged once at WARNING (font id, each source's reason), the
  session's loop is closed and the session dropped; the resolver then sees the stored files.

- [ ] **Step 1: Write the failing tests** (doubles; an injected counter, never sleeps or threads):
  steps advance a slow double one chunk per step and the progress fields follow (bar total is
  the planned download bytes, zip assets counted whole); `waiting` is true until the first byte
  and false after; `finish` completes the rest; a host that never answers is abandoned at the
  deadline, the game builds, and the font is reported unavailable; a failed font is named once in
  the log; nothing missing makes no session; downloads off makes no session and opens nothing;
  the async path completes over awaited ticks; a session made in one engine context stores
  nothing visible as resolved in another until resolved there (cache files are shared, answers
  are per context); the power-on frame calls both idle works with budgets summing to
  `IDLE_WORK_SECONDS`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** tests/fonts, the engine start tests, tests/audio's startup tests, the
  engine doors test and the guards. Expected: PASS; goldens unchanged (`uv run glitchygames
  verify`: no game declares fonts yet).
- [ ] **Step 5: Commit.**

### Task 8: The fallback chain by role and script

**Files:**
- Create: `src/glitchygames/fonts/fallback.py`
- Modify: `src/glitchygames/fonts/font_manager.py` (`bundled_font_path`: a cataloged name with no
  file goes through the chain before Vera)
- Test: `tests/fonts/test_font_fallback.py`, `tests/fonts/test_font_manager.py`

**Interfaces:**
- Produces: `CORE_FACE_FOR_ROLE` (read-only mapping, role to `(regular id, bold id or None)`, as
  question 3 settles); `role_of(*, entry) -> FontKind`; `fallback_path(*, entry, game_package) ->
  FallbackAnswer` (frozen: the path, the face id that answered, the step that answered) by the
  chain: the role's core face (same weight where it has one) when it covers every script the
  entry declares; else a cached readable catalog face covering them (the best coverage first,
  catalog order on a tie); else Unifont when cached (a fixture entry in tests, question 4); else
  Vera. Answers are memoized per engine context (a `ContextSlot`, isolation check), and each
  substitution is logged once at WARNING naming the face asked for and the one used.

- [ ] **Step 1: Write the failing tests**: a pixel face that is unavailable falls to Press Start
  2P; a bold readable Latin face to Noto Sans Bold; an Arabic readable face to the cached Arabic
  catalog face, and to Vera when none is cached; a display face with Devanagari to Noto Sans; a
  cached Unifont fixture answers before Vera; the log line appears once per face per context;
  every `CORE_FACE_FOR_ROLE` id is a bundled engine catalog entry of that kind (an invariant);
  the answer never names a face of another game's catalog.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** tests/fonts, tests/ui and the guards. Expected: PASS.
- [ ] **Step 5: Commit.**

### Task 9: Fonts in the recording header; a replay pins them or refuses

**Files:**
- Modify: `src/glitchygames/recording.py` (the header's `fonts`), `src/glitchygames/replay/driver.py`
  (its docstring's refusals list; the check before the replay starts),
  `src/glitchygames/fonts/resolver.py` (the pinned answers)
- Test: `tests/replay/test_replay_fonts.py` (new subject), `tests/fonts/test_font_resolver.py`

**Interfaces:**
- Produces: `FontRecord(BaseModel)` (frozen: `font_id`, `sha256: str | None`, `fallback_id:
  str | None`, exactly one set) written for every declared font as it resolved at the game's
  start (outside the compared trace); `PINNED_FONTS_SLOT` (a `ContextSlot`): during a replay the
  resolver answers a pinned id with the pinned file (by id and hash, cache or bundled) or the
  pinned fallback, never a fetch; `font_record_refusal(*, header) -> str | None`.
- A pinned file not on disk refuses the replay with `ExitCode.UNUSABLE_INPUT` and a message
  naming the font and `font-cache-fill`; a header with no `fonts` key pins nothing.

- [ ] **Step 1: Write the failing tests**: a recording of a stand-in game declaring a fixture font
  names its id and hash; one made while that font was unavailable names the fallback, and its
  replay draws the fallback even after the font is cached (pixels compared); a replay whose
  pinned file is missing refuses with `UNUSABLE_INPUT` before any frame and opens no connection;
  an old recording (no `fonts`) replays unchanged; pins never leak to another context.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** tests/replay, tests/fonts, the golden replays (`uv run glitchygames verify`)
  and the guards. Expected: PASS; no golden re-recorded.
- [ ] **Step 5: Commit.**

### Task 10: The cache API: inventory, verify, clear, fill

**Files:**
- Modify: `src/glitchygames/fonts/font_cache.py` (rules 7 to 10 in its docstring)
- Test: `tests/fonts/test_font_cache.py`

**Interfaces:**
- Produces (frozen result models, as `audio/cache_inventory.py`'s): `inventory(*, root, catalogs)
  -> FontCacheInventory` (each cached file: id, format, size, and whether a catalog names it; only
  files of the shape `<root>/fonts/<id>/<16 hex>.<format>` are the cache's, anything else under
  the root is never listed or removed); `verify(*, root, catalogs) -> FontVerifyReport` (hashes
  each file, lists damaged ones and why, removes nothing; an uncataloged file is listed apart,
  not as damaged); `clear(*, root, font_ids=None) -> FontClearReport` (those faces' files, or
  every cache file; empty folders removed; never another file); `fill(*, root, requests,
  client_factory) -> FontFillReport` (copies the core and fetches the missing requests to
  completion, through Task 7's session run with `asyncio.run` since a tool has no frames;
  idempotent: a valid file is counted, not fetched again).

- [ ] **Step 1: Write the failing tests**: inventory lists only cache-shaped files (a stray file
  and a foreign folder are ignored); verify finds a flipped byte and a truncated file and leaves
  both; clear by id removes only that face's files and leaves a stray file; fill fetches a
  missing fixture font through the doubles, then a second fill fetches nothing; fill with the
  variable `never` refuses before any connection.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** tests/fonts and the guards. Expected: PASS.
- [ ] **Step 5: Commit.**

### Task 11: The `font-cache-*` tools

**Files:**
- Create: `src/glitchygames/replay/tools/font_cache_tools.py` (thin, as `sound_cache_tools.py`)
- Modify: `src/glitchygames/replay/tools/registry.py` (four `Tool` entries)
- Test: `tests/replay/tools/test_font_cache_tools.py`, the registry's own tests

**Interfaces:**
- Produces: `font-cache-list`, `font-cache-verify`, `font-cache-clear`, `font-cache-fill`, each a
  flag on every game and a `glitchygames` subcommand with `--game` (the sound tools' forms): on a
  game, its declared fonts and its own catalog's faces; with no game, the whole font cache (fill:
  the project's `[tool.glitchygames] games`, each as a child). Exits: `SUCCESS`;
  `OPTIONS_REFUSED` with no disk cache or downloads set to `never` (fill); `UNUSABLE_INPUT` when
  verify finds a damaged file; `UNAVAILABLE` when fill could not fetch a font (each named). No
  tool runs the game's scenes.

- [ ] **Step 1: Write the failing tests**: each tool's output lines and exit code over a tmp
  root; each refuses with an empty root; `fill` on a stand-in game fetches its declared fixture
  font through the doubles (transport injected through the tool's handler seam, never the
  network); a game's clear leaves another game's faces.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the new tests, tests/replay/tools and the registry tests. Expected: PASS.
- [ ] **Step 5: Commit.**

### Task 12: The catalog tool's remote sources and the manual source check

**Files:**
- Modify: `scripts/font_catalog.py` (`--github-zip REPOSITORY:TAG:ASSET:MEMBER`; `--fetch`:
  download the file from the given sources through `fetch.py` into a new empty folder under the
  job's tmp folder, measure it there; `--bundled` becomes optional when a remote source is given;
  the zip's `asset_sha256` and `asset_bytes` measured from the download)
- Create: `scripts/check_font_sources.py` (every remote source of every catalog fetched, its
  bytes compared with the pin, one line each), a `font-sources` nox session in `noxfile.py`
  (development only: not in the pre-push gate or CI; its docstring says so)
- Modify: `src/glitchygames/fonts/catalog.toml` and `src/glitchygames/fonts/licenses/` (question
  6: the four Noto script faces, Fontsource only; question 5: their license texts)
- Test: `tests/test_font_catalog_tool.py` (the existing tool tests), `tests/fonts/test_font_catalog.py`

- [ ] **Step 1: Write the failing tests**: `--github-zip` parses its four fields and refuses
  three; `add --fetch` through the doubles writes an entry with the measured hash, size, scripts
  and the zip's asset fields; a remote-only entry needs no `--bundled`; the source checker
  reports a match and a mismatch through the doubles; every engine entry without a bundled file
  has at least one remote source and a committed license text (an invariant).
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement; then add the four faces with the tool** (development network allowed
  here; the hashes must equal the fixtures', or stop and report) and run `nox -s font-sources`
  once by hand.
- [ ] **Step 4: Run** the tool tests, tests/fonts, the engine wheel guard and the guards.
  Expected: PASS.
- [ ] **Step 5: Commit.**

### Task 13: Docs, rules and the master plan

**Files:**
- Modify: `docs/glitchygames/fonts/index.md` (downloads: what is fetched and when, the hosts
  contacted and the privacy note, the GitHub-zip source, `FONTS`, the fallback chain, the
  recording's font record and replay refusal, the tools, `GLITCHYGAMES_FONT_DOWNLOADS`),
  `docs/architecture/argument_system.md` (`--font-downloads` / `--no-font-downloads`),
  `docs/architecture/gameplay_replay.md` (the four `font-cache-*` subcommands; the replay
  refusal), `CLAUDE.md` (Testing Guidelines: the harness sets `GLITCHYGAMES_FONT_DOWNLOADS=never`;
  check the line budget, memory `claude-md-is-full-use-path-scoped-rules`, else put it in
  `.claude/rules/fonts.md` only), `.claude/rules/fonts.md` (only `fonts/fetch.py` opens a
  connection; declare fonts in `FONTS`), `plans/2026-12-05-font-library.md` (rewrite in place:
  the HTTP client ruling, the zip source, license texts committed if question 5 holds, the chain's
  scope, Unifont's step, sub-plan 3 done), `plans/future-work.md` (sub-plan 3 done; per-run script
  fallback to sub-plan 5 if question 2 holds; any gaps found)
- [ ] **Step 1:** Write them; grep the docs for each new name; the docs build
  (`uv run mkdocs build --strict --config-file zensical.yml`) passes.
- [ ] **Step 2:** The whole suite (`uv run pytest --dummy-only -q`): 0 failed, 100% coverage.
- [ ] **Step 3: Commit.**

## Self-review notes

- Spec coverage (master sections 2 and 3's tools, the resolver's fetch and fallback steps, and the
  gaps the master assigned here): sources and verification (2, 4), the network switch and guard
  (3), cache writes and planning (5), `FONTS` (6), the async fetch at start (7), the fallback chain
  (8), replay refusal and the header record (9), the cache API and tools (10, 11), the catalog
  tool and source check (12). Left out by ruling: stored ink extents (sub-plan 5), per-run script
  fallback (sub-plan 5 if question 2 holds), Unifont's entry (sub-plan 5), the loading screen
  (sub-plan 8, which reads `FetchProgress`), a browser fetcher (later; the flag is unavailable
  there).
- Names across tasks: `GithubZipSource`, `download_url`, `download_bytes`, `font_client`,
  `fetch_file`, `FetchedFile`, `FetchFailure`, `store_fetched`, `missing_fonts`, `FontRequest`,
  `declared_font_ids`, `StartupFonts`, `FetchProgress`, `reason_font_downloads_are_off`,
  `FONT_DOWNLOADS_VARIABLE`, `fallback_path`, `CORE_FACE_FOR_ROLE`, `FontRecord`,
  `PINNED_FONTS_SLOT` are spelled the same in every task.
- Not verified while planning: httpx2's `MockTransport` and streaming API (Task 4, Step 1 checks
  it), the exact engine start test file names (Task 7), and whether Task 1's bug is still open.
