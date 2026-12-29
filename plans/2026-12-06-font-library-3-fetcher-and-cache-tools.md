# Font library, sub-plan 3: the fetcher, the loader and the cache tools: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Status: done 2026-12-08; the owner's open calls are listed in `docs/glitchygames/fonts/index.md`, "Open questions".** Written to the owner's plan
rules: decisions, reasoning, files, interfaces and tests named as behaviors, no complete code.

**Goal:** A live game gets the catalog fonts it declares (`FONTS`) that are not on disk yet,
downloaded from the font's own repository at a commit (`url`), a GitHub release (a plain asset or a file inside a release zip) or, for a game's own face, Fontsource,
checked against the pinned SHA-256 and written to the font cache, together with everything each
font's license requires (license text, notices, credits). The downloads happen behind the wrapper
game's loading screen (its core is in this plan), on the desktop and in the browser alike,
never inside a game's frame, and never with the network in tests, replays or headless runs. The
engine package, binaries and browser bundles carry Vera only (decision 12). A face that is still unavailable is replaced by the
fallback chain by role and script. Recordings name the fonts they drew with, a replay refuses
when they are missing, and the `font-cache-{list,verify,clear,fill}` tools and `font-credits`
manage and report the cache through one API.

**Architecture:** `fonts/fetch.py` is the only code that opens a network connection for fonts:
async coroutines over `httpx2.AsyncClient` (already an engine dependency), one per catalog file
or license artifact, trying its sources in order and keeping bytes only when their SHA-256
matches. A `FontDownloadSession` (`fonts/session.py`) owns a private asyncio event loop that its
caller advances in small slices (no threads). The wrapper game (`GameHost`) runs the loader: for a
game whose declared fonts are not all cached it shows a simple loading screen with a progress
line, advances the session once per wrapper frame while pumping events (single-threaded, the
window stays responsive), and starts the game when the downloads finish or fail; a game with all
its fonts cached starts at once. The cache gains a write path for fetched bytes (under the
engine's cache locations, `font_cache_root`, never a path inside the package) and the
inventory/verify/clear/fill API; the registry gains four thin tools plus `font-credits`. The
resolver gains the fallback chain. The recording header gains the fonts' resolutions; a replay
pins them.

**Tech Stack:** Python 3.15, httpx2 2.16.2 (already in `pyproject.toml` and uv.lock: an httpx
line with anyio on desktop and `httpx2-jsfetch` on Emscripten; its license is already in
`scripts/check_licenses.py`), asyncio, zipfile, pydantic, tomlkit (catalog writes).

**Spec:** `plans/2026-12-05-font-library.md` (the master plan; this is its sub-plan 3). Earlier
sub-plans: `plans/2026-12-05-font-library-1-catalog-cache-core.md`,
`plans/2026-12-05-font-library-2-capabilities-and-scripts.md`.

## Decided by the owner, 2026-12-06

1. **No ad hoc wait in the power-on.** The wrapper game's loading screen waits on the downloads.
   Its core moves here from sub-plan 8: the loader logic in `GameHost`, a simple loading screen
   with a progress line, events pumped every frame, the game started when the downloads finish.
   When a declared font is still missing, decision 15 decides: an error by default, the fallback
   chain only with `--missing-fonts fallback`. A game whose declared fonts are all cached starts at
   once with no loading screen. Sub-plan 8 keeps the animated pixel-art vignettes and polish.
2. **Fallback chain:** (a) "this face is unavailable, which face replaces it?", keyed on the
   unavailable face's kinds and scripts, now; (b) per-run substitution in the renderer (a line
   holding a script the chosen face lacks) in sub-plan 5, recorded in `plans/future-work.md`.
3. **Core faces by role:** readable Noto Sans (Regular, Bold for weight 700), monospace Noto Sans
   Mono, pixel Press Start 2P (8 px grid), display Russo One falling to the readable face for any
   script it lacks. A face's role is its first kind in the order pixel, monospace, display,
   readable.
4. **Unifont:** its chain step now, tested with a fixture entry; the real Unifont arrives in
   sub-plan 5. Until then the step finds nothing cached and passes to Vera. The `url` source kind
   it needs comes earlier, in Task 16 (the owner, 2026-12-08).
5. **License texts are committed** for every cataloged face (`src/glitchygames/fonts/licenses/
   <family-slug>/`), not fetched. The master's line is rewritten to match.
6. **The four Noto script faces** (Arabic, Hebrew, Devanagari, Thai Regular, Fontsource script
   subsets, OFL) become engine catalog entries with Fontsource sources only; the test fixtures
   stay as they are (tests never fetch).
7. **`font-cache-fill` downloads even with `--no-font-downloads`** (an explicit request). Only
   `GLITCHYGAMES_FONT_DOWNLOADS=never` and an empty `GLITCHYGAMES_FONT_CACHE_ROOT` stop it, with
   `ExitCode.OPTIONS_REFUSED`.
8. **Cached and downloaded data goes through the engine's cache locations** (`font_cache_root`),
   never paths built into the package: every write of fetched bytes, license artifacts included,
   goes under that root.
9. **Everything a license requires is obtained and kept with the face**, beyond the license text:
   attribution or credit text, NOTICE files, copyright notices, author and FONTLOG files where the
   license names them. The rule is in "License artifacts" below.
10. **A fetch-only face is downloaded only with the player's yes**: a face whose license forbids
   our redistributing it (Aonchló GC for Irish, sub-plan 5) is fetched from its own site on the
   player's machine after a consent prompt in the loading screen, never bundled, mirrored, subset
   or converted (Task 9). Faces we may redistribute need no prompt.
11. **The browser downloads its fonts too**, in the wrapper game's loading scene, asynchronously,
   the scene showing the progress ("we'll have a loading screen, so we should do it async and have
   that scene indicate it"). The browser build gets the same switch, consent prompt and cache as
   the desktop; its cache lives in IndexedDB so a font is downloaded once, not per visit (Task 17).
12. **We do not distribute fonts** ("we don't want to be in the business of distributing a bunch
   of fonts"): the engine package, the binaries and the browser bundles carry Vera only (the
   default face every screen and golden is drawn with, and what the loading screen draws with
   before anything is downloaded). The twelve core faces become download-on-demand catalog entries
   like any other (Task 16); the tests read them from the font cache CI fills (decision 14).
   Offline before a first download, text falls back to Vera (master decision 10). Each core face
   is the full, uncut upstream file, pinned by hash: a GitHub release where the family has one,
   otherwise a commit-pinned `url` source (a full commit SHA in its path, never a branch or a
   tag); never a Fontsource subset, so no core face loses a script and a Reserved Font Name face
   stays unmodified (the owner, 2026-12-08). Named exception, accepted by the owner (2026-12-08):
   a family whose release is one zip far larger than its faces takes the same file, byte for
   byte the release's member, from a commit-pinned `url` (Task 16 names the three families and
   their sizes).
13. **A thread is allowed on the desktop, never in the browser** ("We can't use threads *in* the
   browser, but if it's for something not in the browser, it's ok"): on the desktop the host-name
   lookup runs on asyncio's executor thread (the system lookup blocks); it touches no game state
   and `close()` releases it without waiting (Task 8's rule 3). In the browser the page's fetch
   does the lookup, so no thread exists there (Task 17 tests that).
14. **CI and the pre-push gate fill the font cache with a tool; games never use the network in
   tests** (the owner, 2026-12-06): `font-cache-fill` (Task 13) downloads every project game's
   declared fonts before the tests run; CI keeps that folder in its cache between runs, keyed on
   the catalog's pins, so it downloads only when the catalog changes; the tests read the filled
   cache and still run with `GLITCHYGAMES_FONT_DOWNLOADS=never`, so no game or test opens a
   connection (Task 18). No font file is committed as a test fixture.
15. **A missing font is an error unless the player overrides it** (the owner, 2026-12-06): the
   option `--missing-fonts` takes `error` (the default) or `fallback`. With `error`, a declared
   font that is not on disk after the loader (no connection, a failed download, Esc during loading,
   downloads off) stops the game before its first frame: the loading screen (or, headless, the log
   and standard error) names each font, why, and the fixes (connect and relaunch, `<game>
   --font-cache-fill`, or `--missing-fonts fallback`), and the game exits with an error code, so CI
   fails. With `fallback`, the game starts and the fallback chain (Task 10) draws the missing faces,
   each logged once. "I want that to be a flag you'd have to override, so by default if a font is
   missing the user knows, and CI fails, but people can still play the game if they provide the
   flag override." A replay never downloads: a recorded font file not on disk refuses it with
   `ExitCode.UNUSABLE_INPUT`, naming `font-cache-fill` (Task 11). Per-run substitution for a script
   the chosen face lacks (2b, sub-plan 5) is not a missing font and is not governed by this option
   (the designer's call, to confirm with the owner when sub-plan 5 is planned).
   **In the browser the player chooses** (the owner, 2026-12-06, replacing a same-day browser
   default of `fallback`): a page has no command line, so when a declared font is missing the
   loading screen asks first, describing each font (decision 16) with two buttons, **Download**
   and **Play without**. Download: the fonts download and the game starts normally with
   `--missing-fonts error` in force. Play without: nothing is downloaded and the game starts as
   under `--missing-fonts fallback`. A "Play without" is not remembered (the next visit asks
   again, so the game can still get its real fonts); once the fonts are in the browser's storage
   nothing is missing and no prompt shows. If Download fails, the error screen names each font and
   the reason and offers a **Play with substitute fonts** button (the fallback). Desktop, headless
   and CI download without asking, with `error` the default (Task 17).
16. **The prompt describes each font** (the owner, 2026-12-06: "Yes exactly"): its family; a
   one-line description (for example "A pixel font in the style of 8-bit arcade games, drawn on an
   8-pixel grid"); the scripts it covers in plain words ("Latin, Greek and Cyrillic letters"); its
   designer, and its copyright line as the license requires it (read from the family's pinned
   `copyright` artifact, never a second copy in the catalog; the owner, 2026-12-07), for example
   "Lexend, by Bonnie Shaver-Troup and Thomas Jockin, (c) 2018 The Lexend Project Authors"; its
   license by name ("Free license: SIL Open Font License 1.1"), and for a fetch-only face where
   its terms are (its license page, as the desktop's consent prompt says it; the owner,
   2026-12-08); its size
   and the host it comes from, kept so it downloads once; and, under the list, that without them
   the game's text uses a substitute font, with the total size when several are listed. Each
   catalog entry gains `designer` and `description` (Task 14: the catalog tool fills them, the
   designer the people the font's own designer record (name table nameID 9) names, else its README, never the copyright holder (the owner, 2026-12-07), the description reviewed by hand). No sample of the face is
   drawn (it cannot be before the download).

## Rulings (the designer's; in the master plan since Task 15)

- **HTTP client: httpx2**, already an engine dependency (`ai/local_service.py` uses it), so no
  new package or license review. `AsyncClient` follows GitHub's release redirects; every URL and
  every redirect target must be `https` (a downgrade is a failed source). If httpx2's
  `AsyncClient` or `MockTransport` turns out missing (Task 4, Step 1), stop and report: the
  fallback is asyncio streams with `ssl`, which the master names.
- **How the async fetch fits the single-threaded loop** (memory `games-are-single-threaded`):
  the downloads are coroutines on a private `asyncio` event loop owned by `FontDownloadSession`.
  The caller advances it with `step(budget_seconds)` (schedule `loop.stop` after the budget, then
  `run_forever`), so sockets are read only in that slice, on the main thread, and a frame never
  waits on a host. The wrapper's loader steps it once per loader frame between event pumps. On an
  already-running loop (`GameHost.run_async`, how the browser runs: decision 11) the session's
  task is created on that loop and the awaited ticks advance it; no nested loop. On the desktop
  only, host-name lookup runs on asyncio's executor thread (decision 13); the browser has none. Tasks copy the creating engine
  context's `contextvars`, so `current_context()` inside a download is the game's. Time budgets
  read `clock.raw_counter_seconds` (a counter parameter in tests: the harness clock does not
  advance); network timeouts are httpx2's own.
- **The wrapper runs the loader, not the power-on** (the owner, 2026-12-06): `GameHost` already
  sits between the engine and the game (`GameHost.run` / `run_async` drive the inner game's frame
  loop; `HostSources` are its doors, so what it adds is recorded). The loader is a step of the
  host's start, before `scene_manager.start()`: it shows its screen only when the plan has missing
  fonts and downloads are allowed, and it is presentation (never recorded, never in a replay).
  The deadline is no longer ad hoc: the loader ends when the session is done (every request
  stored or failed); each source has its own timeout inside httpx2, so no request can stall it
  longer than its timeouts. Esc during loading cancels the downloads; what follows is decision
  15's (an error by default, the fallback chain with `--missing-fonts fallback`). Closing the
  window quits as it always does.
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

## License artifacts (the owner, 2026-12-06)

A license can require more than its text: a copyright notice, an attribution line, a NOTICE file,
and where it names them an authors or FONTLOG file. The rule:

- Each catalog entry records `required_artifacts`, a list of `LicenseArtifact` (kind:
  `license-text`, `copyright`, `attribution`, `notice`, `authors`, `fontlog`; `origin`: a
  committed path or a URL; `sha256`; `bytes`; `shown_to_players`: whether the license requires the
  credit to be visible to players). Every entry has at least its `license-text`.
- **Committed where a pinned copy exists at catalog time, fetched otherwise.** The catalog tool
  downloads each artifact once while adding the entry, pins its hash and commits it beside the
  license text (`src/glitchygames/fonts/licenses/<family-slug>/`), so a game never shows a face
  whose license it cannot produce, offline included. Only an artifact that cannot be committed (the
  license forbids redistributing that file apart from the font, or no stable pinned copy exists)
  has a URL origin and is fetched with the font into the font cache
  (`<font_cache_root>/fonts/<id>/artifacts/`), verified by hash like the font.
- **A face is usable only when every required artifact is present and verified**, the same as its
  file hash: a committed artifact whose bytes differ, or a fetched one that is missing or fails
  its hash, makes the face unavailable (logged once with the artifact and reason), and the
  fallback chain answers. A face whose artifact is never fetched is never drawn.
- **Required by license, minimum** (`LICENSE_REQUIREMENTS` in `fonts/font_licenses.py`, a read-only
  table from SPDX id to artifact kinds): OFL-1.1 needs `license-text` and `copyright` (the
  notice line each copy carries); Apache-2.0 needs `license-text` and, when upstream has one,
  `notice`; CC-BY-4.0 needs `license-text` and `attribution` (shown to players); CC0-1.0 needs
  `license-text`; a `LicenseRef-*` needs `license-text` plus whatever the owner's review entry
  names. Upstream `AUTHORS` / `FONTLOG` files are recorded when the repository has them and the
  license refers to them.
- **Visible credit:** an artifact with `shown_to_players` is reachable through `font_credits(*,
  font_ids, catalogs)` (Task 4) and the `font-credits` tool; the wrapper's credits or about screen
  that shows them to players is recorded in `plans/future-work.md` (sub-plan 8 or later), and a
  test makes sure every such face's credit is reachable now.

## Global Constraints

- No network in tests or CI, ever. Doubles for Fontsource (jsDelivr: 200 with the bytes, 404 for
  a missing file) and GitHub (a 302 to `objects.githubusercontent.com`, then 200; a zip built in
  the test with `zipfile`) are built from those hosts' documented behavior, injected as an
  `httpx2.MockTransport`. A test reaching the real network fails (Task 3's guard).
- Downloads never block a frame: they run only in the wrapper's loader (a few milliseconds per
  loader frame, events pumped) and in `font-cache-fill`, never in a scene's frame, never in a
  replay, never under `--headless`, never with `--no-font-downloads` (the fill tool excepted,
  decision 7).
- Fetched and cached data (fonts, license artifacts) is written only under `font_cache_root`;
  no code builds a cache path from the package's own location.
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

1. A host answering slowly: no loader frame is longer than its step budget plus one socket
   read, the window answers events throughout, and when the session fails the game exits with
   the missing-fonts error, or starts with fallbacks under `--missing-fonts fallback` (Tasks 8
   and 9).
2. A tampered download (one byte changed, a swapped zip, a zip member larger than its `bytes`):
   discarded, the next source tried, nothing written to the cache (Task 5).
3. A test, a replay, `--headless` or `--no-font-downloads`: no connection is opened (Task 3).
4. A replay recorded while a font was unavailable, replayed after it was fetched: drawn with the
   same fallback face as recorded (Task 11).
5. A face whose license artifact is missing or altered: never drawn, the fallback answers (Tasks 4
   and 6).
6. Two games in one process (the Arcade): one game's fetched or pinned fonts never answer for
   the other (Tasks 8 to 11).

---

### Task 1: The Vera fallback's cache key (pre-existing bug, regression first): DONE

Done on branch `fix/font-vera-fallback-cache-key` (stacked on this branch; commit "Fonts: the
Vera fallback is keyed on the file each game resolves"), with its regression tests and the sweep
of font cache writes in `fonts/` and `ui/`. Nothing to do here; that branch's PR carries it, and
Task 10 builds on its fixed fallback branch of `FontManager.pygame_font` / `get_font`.

**Tests that already exist** (on that branch, `tests/fonts/test_font_manager.py`): two engine
contexts, one game whose catalog overrides `vera` with a fixture face; each context's fallback
font object comes from its own file, in either order.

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
  as built, unavailable in the browser build; decision 11 makes it available there, in Task 17);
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

### Task 4: Required license artifacts, the license check and the credits

Decision 9. A face's license text and every other artifact its license requires are recorded in
the catalog, pinned by hash, committed (or, rarely, fetched), checked by the license test and
reachable as credits.

**Files:**
- Modify: `src/glitchygames/fonts/catalog.py` (`LicenseArtifact`, `FontEntry.required_artifacts`),
  `src/glitchygames/fonts/font_licenses.py` (`LICENSE_REQUIREMENTS`; `license_problems` fails an
  entry whose license requires an artifact kind that is not recorded, whose committed artifact is
  missing or has another hash, or whose `shown_to_players` credit is empty)
- Create: `src/glitchygames/fonts/credits.py`
- Modify: the four core faces' and Vera's existing entries (record their present license text and
  notices as artifacts; no behavior change)
- Test: `tests/fonts/test_font_catalog.py`, `tests/fonts/test_font_licenses.py` (or the existing
  license test file), `tests/fonts/test_font_credits.py`

**Interfaces:**
- Produces: `LicenseArtifact(BaseModel)` (frozen, `extra='forbid'`: `kind` (the six kinds in
  "License artifacts"), `origin` (a committed path under `fonts/licenses/<family-slug>/` or an
  `https` URL), `sha256`, `bytes`, `shown_to_players: bool = False`); `LICENSE_REQUIREMENTS`;
  `missing_artifacts(*, entry, root) -> tuple[str, ...]` (reasons: absent, wrong hash; committed
  ones read from the package's data, fetched ones from `font_cache_root`); `FontCredit(BaseModel)`
  (frozen: `font_id`, `family`, `text`, `license`); `font_credits(*, font_ids, catalogs) ->
  tuple[FontCredit, ...]` (the credit text of every artifact shown to players, for those faces
  only; an unknown id raises `UnknownFontError`).

- [ ] **Step 1: Write the failing tests**: an OFL entry with no `copyright` artifact fails
  `license_problems`; a CC-BY entry with no `attribution` fails; a committed artifact with one
  changed byte fails (offline, no network); every engine entry's committed artifacts exist, match
  their pinned hashes and are non-empty (the offline check); every engine entry with a
  `shown_to_players` artifact is returned by `font_credits` with its text (credit reachable); a
  face with no such artifact returns no credit; `missing_artifacts` reports an absent fetched
  artifact; an unknown id is refused.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement**, with the module docstrings stating the rule.
- [ ] **Step 4: Run** tests/fonts and the engine wheel guard (the license files are package data).
  Expected: PASS.
- [ ] **Step 5: Commit.**

### Task 5: The fetcher

**Files:**
- Create: `src/glitchygames/fonts/fetch.py` (module docstring: the rules below, numbered)
- Create: `tests/fonts/font_hosts.py` (the doubles: a `MockTransport` handler serving
  jsDelivr-shaped and GitHub-shaped responses from a table the test fills)
- Test: `tests/fonts/test_font_fetch.py`

**Interfaces:**
- Consumes: Task 2 (`download_url`, `download_bytes`), Task 3 (`FontDownloadsDisabledError`),
  Task 4 (`LicenseArtifact`: a fetched artifact is fetched and verified by the same path).
- Produces: `FetchedFile(BaseModel)` (frozen: `content: bytes`, `source_index: int`);
  `FetchFailure(BaseModel)` (frozen: the file, one reason per source tried);
  `async fetch_file(*, entry, file, client, progress) -> FetchedFile | FetchFailure` (a catalog
  file; `fetch_artifact` is its twin for a fetched license artifact; sources in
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

### Task 6: Writing fetched files and planning what is missing

**Files:**
- Modify: `src/glitchygames/fonts/font_cache.py` (rule 6: fetched files), `src/glitchygames/fonts/resolver.py`
- Test: `tests/fonts/test_font_cache.py`, `tests/fonts/test_font_resolver.py`

**Interfaces:**
- Produces: `store_fetched(*, root, entry, file, content) -> Path` (checks the hash again, writes
  atomically through `_write_atomically` under `font_cache_root`, never a path built from the
  package; one shared write path for bundled and fetched bytes; `store_artifact` likewise for a
  fetched license artifact);
  `FontRequest(BaseModel)` (frozen: catalog, entry, file) and
  `missing_fonts(*, font_ids, game_package) -> tuple[FontRequest, ...]` in the resolver: for each
  id, the file it would use in `preferred_formats()` order among files that have a remote source,
  listed when no valid cached or bundled copy of any preferred format exists, or when one exists
  but a required fetched license artifact is missing or fails its hash (Task 4), (game catalog
  first, as resolution is). An unknown id raises `UnknownFontError`.

- [ ] **Step 1: Write the failing tests**: a face whose required artifact is missing or altered
  is unavailable (the resolver refuses it, the chain answers), and a face with every artifact
  verified resolves; a stored file resolves on the next lookup with no
  fetch; `store_fetched` refuses content of another hash; with the cache disabled (empty root),
  nothing is missing that has no path either (`missing_fonts` returns the requests, and the
  caller cannot store them: Task 8 reports them unavailable); a bundled or cached font is never
  missing; the TTF is planned and never a WOFF2 (`preferred_formats()`, #346); a
  game's entry of an id shadows the engine's in the plan; an unknown id raises.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement**, updating both module docstrings.
- [ ] **Step 4: Run** tests/fonts. Expected: PASS.
- [ ] **Step 5: Commit.**

### Task 7: `FONTS` on the scene class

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
  declaring none gives `()` (and Task 8 then makes no session).
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** tests/fonts, tests/scenes and the process-state guard. Expected: PASS.
- [ ] **Step 5: Commit.**

### Task 8: The download session

The engine of the loader, with no screen: one session drives the fetches on a private loop.

**Files:**
- Create: `src/glitchygames/fonts/session.py` (`FontDownloadSession`; docstring rules like
  `audio/startup.py`'s)
- Test: `tests/fonts/test_font_session.py`

**Interfaces:**
- Consumes: Tasks 3 to 7.
- Produces: `FetchProgress(BaseModel)` (frozen: `bytes_received`, `bytes_needed`, `fonts_done`,
  `fonts_needed`, `waiting: bool`, true while no byte has arrived since the last step; the loading
  screen draws its progress line from it, sub-plan 8's bar and spinner later); 
  `FontDownloadSession(*, requests, root, client_factory, counter=None)` with
  `step(budget_seconds)` (advance the private loop for the budget, at least one loop iteration),
  `start_on_running_loop()` (the async path), `done`, `progress`, `unavailable: tuple[FetchFailure,
  ...]` and `close()`. Requests cover the font files and their fetched license artifacts.
  No session (no loop) is made when `downloads.reason_there_is_no_session` (the one decision,
  which imports no httpx2) gives a reason: nothing missing, downloads off, or a cache that cannot
  store; the loader asks it, reports each missing font with that reason, and otherwise makes the
  session with `font_download_session(*, requests, root)`.
- After `done`, the failures are logged once as one report naming every missing font (font id,
  each source's reason), not one entry per font; the loop is closed and the session dropped; the
  resolver then sees the stored files.

- [ ] **Step 1: Write the failing tests** (doubles; an injected counter, never sleeps or threads):
  steps advance a slow double one chunk per step and the progress fields follow (the total is the
  planned download bytes, zip assets counted whole, artifacts included); `waiting` is true until
  the first byte and false after; a host that never answers is abandoned by its timeout and the
  font is reported unavailable; a failed font is named once in the log; nothing missing makes no
  session; downloads off makes no session and opens nothing; the async path completes over
  awaited ticks; a session made in one engine context stores nothing visible as resolved in
  another until resolved there (cache files are shared, answers are per context); a font whose
  fetched artifact fails is reported unavailable and its file is not left usable.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** tests/fonts, the engine doors test and the guards. Expected: PASS.
- [ ] **Step 5: Commit.**

### Task 9: The loader in the wrapper game (the loading screen's core)

Decision 1. Moved here from sub-plan 8; the vignettes and polish stay there. First read how the
wrapper runs a game: `src/glitchygames/host.py` (`GameHost.run` / `run_async`, `HostSources`) and
`docs/architecture/` (the host and frame pages), then place the loader where the host starts the
inner game, before `scene_manager.start()`, never inside the inner game's frames.

**Files:**
- Create: `src/glitchygames/loading/loader.py` (the loader logic: plan, drive the session, report;
  no pygame drawing), `src/glitchygames/loading/loading_screen.py` (the screen: a text line on a
  plain background, drawn by the wrapper through its own surface and `FontManager` with the core
  face)
- Modify: `src/glitchygames/host.py` (call the loader at the host's start, blocking path and
  `run_async`), `src/glitchygames/engine/game_engine.py` (build the plan from `declared_font_ids`
  beside the sound start)
- Test: `tests/fonts/test_font_loader.py`, `tests/test_host.py` (the existing host tests)

**Interfaces:**
- Consumes: Tasks 6 to 8.
- Produces: `FontLoader(*, session, pump_events, draw, counter=None)` with `run() -> LoaderResult`
  (frozen: `completed: bool`, `skipped: bool`, `unavailable: tuple[FetchFailure, ...]`); the loop
  per frame: pump events, step the session for a small budget, draw the progress line
  ("Loading fonts: 2 of 5, 41 KB of 120 KB", a note while `waiting`), present; ends when the
  session is done or the user presses Esc (cancel; then decision 15 decides);
  `loading_screen_needed(*, requests) -> bool` (false for an empty plan, downloads off, or a
  disabled cache). After the loader, `missing_fonts_outcome(*, unavailable, policy)` applies
  decision 15: with `error` the screen names each missing font, its reason and the three fixes
  until the player dismisses it (headless: the same text on standard error), and the game exits
  with the engine's "unavailable" exit code (`os.EX_UNAVAILABLE`, today `ExitCode.SERVICE_UNAVAILABLE`:
  widen its name and description if it reads as AI-only, never a bare number); with `fallback`
  the game starts and the failures are logged once (the chain answers). The next launch tries
  again. `--missing-fonts` is a game option documented in `docs/architecture/argument_system.md`.
- **The consent prompt for fetch-only faces** (the owner, 2026-12-06: decision 10). A face whose
  catalog entry is fetch-only (its license forbids our redistributing it; Aonchló in sub-plan 5)
  is never downloaded without the player's yes. When the plan holds one, the loading screen first
  asks, per face: the face's name, designer and foundry, the site it comes from, its use terms
  from the catalog, and two choices, "Download it" (fetch it into `font_cache_root`; never asked
  again once cached) and "Use the plain font" (the fallback chain answers this launch; asked again
  next launch unless the player picks "don't ask again", stored in the engine's cache root, never
  in the package). Faces we may redistribute are fetched without asking. Never prompted, and never
  fetched: replays, `--headless`, the dummy driver, `--no-font-downloads`, and
  `GLITCHYGAMES_FONT_DOWNLOADS=never`. `font-cache-fill` fetches a fetch-only face only with an
  explicit `--accept-terms <face-id>` (the operator's yes). Interface:
  `faces_never_to_ask() -> frozenset[str]` (the consent file, read once per start),
  `consent_needed(*, requests, never_ask) -> tuple[FontRequest, ...]`,
  `remember_consent(*, answers, stored)`, `ConsentAnswer` (frozen:
  `face_id`, `choice: Literal['download', 'plain', 'never_ask']`), the prompt drawn by
  `loading_screen.py` and answered by keys or mouse.
- **The async path is the browser's** (decision 11): under `GameHost.run_async` the loader starts
  the session on the running loop and steps it on every awaited tick, which is what enforces each
  download's deadline there (Task 8's rule 4); the loading scene shows the same progress line.
  The screen reads `done` to end, never `bytes_received == bytes_needed` (the total counts each
  file's first remote source this platform can read, `browser_hosts.planned_file_download`, the
  one plan the prompt's size and site also come from; a later source can finish short of it).
- It is presentation: nothing it draws or reads is recorded, and it never runs in a replay or
  under `--headless` (downloads are off there). It runs in the main thread; the loop only pumps
  events and steps the session, so the window stays responsive and nothing sleeps beyond the
  frame's own pacing through `clock`.

- [ ] **Step 1: Write the failing tests** (doubles, an injected counter and event source): all
  fonts cached: no loader, no screen, the game starts at once and nothing is drawn; a missing font
  shows the screen and its line follows the progress (bytes and fonts done), ends full when done,
  then the game starts; events are pumped every loader frame (a quit event during loading quits as
  it always does; Esc cancels and the unfinished downloads leave nothing in the cache); a failed
  fetch with the default `--missing-fonts error` names the font, its reason and the fixes, and the
  game exits with the unavailable code before its first frame (headless too, on standard error);
  the same with `--missing-fonts fallback` starts the game with the fallback chain's face, logged
  once; Esc then behaves the same way under each value; a missing font with downloads off
  (variable, `--no-font-downloads`) is the same error; downloads off (variable, replay,
  `--headless`, flag): no screen and no connection; the async path (`run_async`) awaits ticks
  instead of blocking; two engine contexts in one process (the Arcade): one's loader never answers
  for the other; the recording of a run made after a loading screen is the same as one made with
  everything cached (presentation is not recorded).
  Consent (a fixture fetch-only entry): the prompt appears before any connection for that face;
  "Use the plain font" makes no connection and the fallback face draws; "Download it" fetches and
  the next launch shows no prompt; "don't ask again" is stored under the cache root and honored;
  each never-prompted mode makes no prompt and no connection; a redistributable face is fetched
  with no prompt; `font-cache-fill` refuses a fetch-only face without `--accept-terms`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement**, updating the host's docstring and `docs/architecture/` host page.
- [ ] **Step 4: Run** tests/fonts, tests/test_host.py, the engine start tests, tests/audio's startup
  tests, the engine doors test and the guards. Expected: PASS; goldens unchanged (`uv run
  glitchygames verify`: no game declares fonts yet).
- [ ] **Step 5: Commit.**

### Task 10: The fallback chain by role and script

**Files:**
- Create: `src/glitchygames/fonts/fallback.py`
- Modify: `src/glitchygames/fonts/font_manager.py` (`bundled_font_path`: a cataloged name with no
  file goes through the chain before Vera)
- Test: `tests/fonts/test_font_fallback.py`, `tests/fonts/test_font_manager.py`

**Interfaces:**
- Produces: `CORE_FACE_FOR_ROLE` (read-only mapping, role to `(regular id, bold id or None)`, as
  decision 3 settles); `role_of(*, entry) -> FontKind`; `fallback_path(*, entry, game_package) ->
  FallbackAnswer` (frozen: the path, the face id that answered, the step that answered) by the
  chain: the role's core face (same weight where it has one) when it is on disk (cached: the
  core faces are downloaded on demand, decision 12) and covers every script the entry declares;
  else a cached readable catalog face covering them (the best coverage first,
  catalog order on a tie); else Unifont when cached (a fixture entry in tests, decision 4); else
  Vera. Answers are memoized per engine context (a `ContextSlot`, isolation check), and each
  substitution is logged once at WARNING naming the face asked for and the one used.

- [ ] **Step 1: Write the failing tests**: a face made unavailable by a missing license artifact
  falls through the chain like a missing file; a pixel face that is unavailable falls to Press Start
  2P when Press Start 2P is cached, and to Vera when it is not; a bold readable Latin face to Noto
  Sans Bold (cached); an Arabic readable face to the cached Arabic
  catalog face, and to Vera when none is cached; a display face with Devanagari to Noto Sans; a
  cached Unifont fixture answers before Vera; the log line appears once per face per context;
  every `CORE_FACE_FOR_ROLE` id is an engine catalog entry of that kind with a remote source (an
  invariant); with nothing cached every role answers Vera, the only bundled face;
  the answer never names a face of another game's catalog.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** tests/fonts, tests/ui and the guards. Expected: PASS.
- [ ] **Step 5: Commit.**

### Task 11: Fonts in the recording header; a replay pins them or refuses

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

### Task 12: The cache API: inventory, verify, clear, fill

**Files:**
- Modify: `src/glitchygames/fonts/font_cache.py` (rules 7 to 10 in its docstring; every path under `font_cache_root`)
- Test: `tests/fonts/test_font_cache.py`

**Interfaces:**
- Produces (frozen result models, as `audio/cache_inventory.py`'s): `inventory(*, root, catalogs)
  -> FontCacheInventory` (each cached file: id, format, size, and whether a catalog names it; only
  files of the shape `<root>/fonts/<id>/<16 hex>.<format>` are the cache's, anything else under
  the root is never listed or removed); `verify(*, root, catalogs) -> FontVerifyReport` (hashes
  each file, lists damaged ones and why, removes nothing; an uncataloged file is listed apart,
  not as damaged); `clear(*, root, font_ids=None) -> FontClearReport` (those faces' files, or
  every cache file; empty folders removed; never another file); `fill(*, root, requests,
  client_factory) -> FontFillReport` (copies the core and fetches the missing requests, license
  artifacts included, to completion, through Task 8's session run with `asyncio.run` since a tool
  has no frames, whatever `--no-font-downloads` says (decision 7);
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

### Task 13: The `font-cache-*` and `font-credits` tools

**Files:**
- Create: `src/glitchygames/replay/tools/font_cache_tools.py` (thin, as `sound_cache_tools.py`)
- Modify: `src/glitchygames/replay/tools/registry.py` (five `Tool` entries)
- Test: `tests/replay/tools/test_font_cache_tools.py`, the registry's own tests

**Interfaces:**
- Produces: `font-credits` (the credits of a game's declared and own-catalog faces, from Task 4's
  `font_credits`; with no game, every engine face; `SUCCESS`, or `UNUSABLE_INPUT` for an unknown
  id); `font-cache-list`, `font-cache-verify`, `font-cache-clear`, `font-cache-fill`, each a
  flag on every game and a `glitchygames` subcommand with `--game` (the sound tools' forms): on a
  game, its declared fonts and its own catalog's faces (fill on a game: its declared fonts plus the
  engine's twelve core faces, the owner, 2026-12-06); with no game, the whole font cache (fill:
  the project's `[tool.glitchygames] games`, each as a child, and then every font the project's
  goldens and bundled demos record in their `fonts` headers, fallback faces included, so CI can
  replay them: Task 11's refusal names this fill). Exits: `SUCCESS`;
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

### Task 14: The catalog tool's remote sources and the manual source check

**Files:**
- Modify: `scripts/font_catalog.py` (`--github-zip REPOSITORY:TAG:ASSET:MEMBER`; `--artifact KIND=URL` (repeatable) and `--shown-to-players`;
  `--fetch`:
  download the file from the given sources through `fetch.py` into a new empty folder under the
  job's tmp folder, measure it there; `--bundled` becomes optional when a remote source is given;
  the zip's `asset_sha256` and `asset_bytes` measured from the download; **`add` derives the
  required artifacts**: it looks up the license in `LICENSE_REQUIREMENTS`, downloads the license
  text and every required artifact it can find in the font's repository (LICENSE/OFL.txt, NOTICE,
  AUTHORS, FONTLOG, the copyright line: the license header when it names a Reserved Font Name,
  else the font's name table; the owner, 2026-12-08), pins and commits them under
  `fonts/licenses/<family-slug>/`, and **refuses to write an entry** that lacks a required
  artifact, naming it, unless `--artifact` supplies it; **`designer` and `description`**
  (decision 16): `designer` taken from the font's designer record, nameID 9, else its README, never the copyright holder (the owner, 2026-12-07; `--designer` overrides), `description`
  from `--description`, required for a new entry; existing entries get both in this task, the
  descriptions shown to the owner for review)
- Modify: `src/glitchygames/fonts/catalog.py` (`FontEntry.designer: str`, `description: str`,
  both required, plain text of one line)
- Create: `scripts/check_font_sources.py` (every remote source of every catalog fetched, its
  bytes compared with the pin, one line each), a `font-sources` nox session in `noxfile.py`
  (development only: not in the pre-push gate or CI; its docstring says so)
- Modify: `src/glitchygames/fonts/catalog.toml` and `src/glitchygames/fonts/licenses/` (decision
  6: the four Noto script faces, Fontsource only; decisions 5 and 9: every cataloged face's
  license text and required artifacts, committed)
- Test: `tests/test_font_catalog_tool.py` (the existing tool tests), `tests/fonts/test_font_catalog.py`

- [ ] **Step 1: Write the failing tests**: `--github-zip` parses its four fields and refuses
  three; `add --fetch` through the doubles writes an entry with the measured hash, size, scripts
  and the zip's asset fields; an entry missing a required artifact is refused, naming it, and
  nothing is written; the tool derives and pins an OFL face's license text and copyright
  artifacts; a remote-only entry needs no `--bundled`; the source checker
  reports a match and a mismatch through the doubles; every engine entry without a bundled file
  has at least one remote source, a committed license text and every artifact its license
  requires (an invariant).
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement; then add the four faces with the tool** (development network allowed
  here; the hashes must equal the fixtures', or stop and report) and run `nox -s font-sources`
  once by hand.
- [ ] **Step 4: Run** the tool tests, tests/fonts, the engine wheel guard and the guards.
  Expected: PASS.
- [ ] **Step 5: Commit.**

### Task 16: Only Vera ships; the core faces download on demand

Decision 12. Read first: `src/glitchygames/fonts/catalog.toml` and its module docstring, the
sub-plan 1 plan's core list, `tests/test_engine_wheel.py`, the Bitmappy packaging guard,
`bitmappy.spec`, `MANIFEST.in` and the package data in `pyproject.toml`.

Owner decided 2026-12-08, after the first attempt measured Fontsource's files: Fontsource serves
each family cut into per-script subsets, never the whole font (Noto Sans: 629 KB covering
Cyrillic, Devanagari, Greek and Latin bundled, 28 KB Latin only from Fontsource), and subsetting a
Reserved Font Name face (Lexend, Press Start 2P, Russo One, Orbitron) breaks the "never subset"
rule. So every core face is the full, uncut upstream file: a GitHub release where the family has
one, otherwise a commit-pinned `url` source (the kind is pulled forward from sub-plan 5 into this
task); no Fontsource subsets; license texts are each family's own, with its copyright lines. TTF
only here. The owner also said yes (2026-12-08) to WOFF2 with the browser work in Task 17, but
Task 17's brief said the browser plans TTF, and the implementer was told to follow the brief, so
WOFF2 was not done: no WOFF2 file is cataloged. The owner's yes stands, and WOFF2 is a
follow-up after this branch is pushed (the owner, 2026-12-08): it needs the catalog tool to write
two files per entry and a crash-safe WOFF2 probe (the in-process one crashed on Windows and was
removed, the owner, 2026-12-09, #346), and it changes what the desktop draws. Recorded in
plans/future-work.md.

Sources as built, and two records the owner's rule did not settle:

- **Named exception (accepted by the owner, 2026-12-08): a release far larger than the
  face.** Three families have a GitHub release, but each release's only asset is one zip, which
  a `github-zip` source downloads in full for each face on every fill and every player's first
  launch. Measured (GitHub's releases API, 2026-12-08):

  | Family (faces) | Release asset | Face files |
  | --- | --- | --- |
  | Noto Sans (Regular, Bold), notofonts/latin-greek-cyrillic `NotoSans-v2.015` | `NotoSans-v2.015.zip`, 117,491,253 B | 825,628 and 838,072 B |
  | Noto Sans Mono (Regular), `NotoSansMono-v2.014` | `NotoSansMono-v2.014.zip`, 31,592,998 B | 596,428 B |
  | JetBrains Mono (Regular, Bold), JetBrains/JetBrainsMono `v2.304` | `JetBrainsMono-2.304.zip`, 5,622,857 B | 273,900 and 277,828 B |

  Each face instead has a `url` source at a commit serving the same file, byte for byte the
  release zip's member (checked by hashing the members): JetBrains Mono's at the `v2.304` tag's
  commit (`cd5227bd…`), the Noto faces' from the Noto project's built fonts
  (notofonts/notofonts.github.io at `265bd139…`; Noto Sans from `full/`, the build with
  Devanagari, which the hinted one lacks). The owner accepted the exception (2026-12-08), so
  the five faces keep their `url` sources.
- **Orbitron from google/fonts.** Its own repository (theleagueof/orbitron) has no release and no
  static Regular of the current version, so Orbitron is google/fonts' file at the commit Press
  Start 2P and Russo One use (`1179807583…`, `ofl/orbitron/Orbitron[wght].ttf`, the variable
  font, whose default instance is Regular and draws exactly as the old bundled file did). The
  Ledger's ruling named google/fonts for Press Start 2P and Russo One only; Orbitron's is the
  implementer's choice, for the same reason.
- Bungee is google/fonts' file at the same commit (`1179807583…`, `ofl/bungee/Bungee-Regular.ttf`,
  Bungee 2.000, byte for byte the `djrrb/Bungee` `v2.000` release's `Bungee_Basic` member): the
  owner re-pinned it from the `v2.001` release zip (2026-12-09) so the browser can read it (same
  glyphs; only the version in `head` and `name` differs). The four families with no
  release (Atkinson Hyperlegible Next, Lexend, Pixelify Sans, Silkscreen) and Monogram (its
  author's GitLab repository) are `url` sources at commits.

**Files:**
- Modify: `src/glitchygames/fonts/catalog.py` (`UrlSource(kind: Literal['url'], url: str)`, an
  https URL with a host and a path, joined to `FontSource`; `download_url` gives the URL itself),
  `scripts/font_catalog.py` (`--url URL`; the format from its suffix; a repository file's URL,
  `raw.githubusercontent.com/<owner>/<name>/<commit>/<path>`, has its own folder at that commit
  searched for the license and notices, never the repository's root, which in google/fonts holds
  that project's AUTHORS), `scripts/check_font_sources.py` (docstring)
- Modify: `src/glitchygames/fonts/catalog.toml` (each of the fifteen core faces re-added with
  Task 14's tool from its full upstream TTF, a `github`/`github-zip` source or a commit-pinned
  `url` source; its `bundled` source removed; Vera unchanged)
- Move: the core faces' license texts and artifacts from `fonts/core/<slug>/` to
  `fonts/licenses/<family-slug>/` (Task 4's rule for a face with no bundled file; they stay
  committed and shipped: decision 5); delete the core font files from the package
- Point the tests that read core faces at the font cache Task 18 fills (decision 14: no font file
  is committed as a fixture), never at a path into the package
- Modify: `tests/test_engine_wheel.py`, the Bitmappy packaging guard, `bitmappy.spec`,
  `MANIFEST.in`, `pyproject.toml` package data as needed

**Interfaces:**
- Produces: `UrlSource` (frozen, `extra='forbid'`), verified by hash and size like every source
  (the fetcher, the session, the fill and `nox -s font-sources` reach it through `download_url`);
  its URL is parsed by `urllib.parse.urlsplit` and refused unless https with a host and a path,
  and refused with user info, a query or a fragment. Every core face's `url` source names a full
  40-hex commit (GitHub's `raw.githubusercontent.com/<owner>/<name>/<commit>/` or GitLab's
  `-/raw/<commit>/`), never a branch or a tag (a test invariant).
- The engine catalog's core entries have remote sources only (never `fontsource`) and declare the
  scripts they declared when bundled; `CORE_FACE_FOR_ROLE` ids resolve when cached (Task 10); Vera
  is the only face with a `bundled` source. The probe's specimen file (`fonts/probe/probe.ttf`;
  the WOFF2 one went with the WOFF2 probe, #346) stays shipped: it is what the capability probe
  opens, not a face anything draws with.

- [ ] **Step 1: Write the failing tests**: a `url` source's download URL is its URL, and one that
  is not https with a host and a path is refused; a `url` file of another hash or size is refused
  naming its URL; `--url` writes the source and finds the license beside its file, never the
  repository root's files; the built wheel
  carries exactly one font family, Vera (an invariant over its file list: no `.ttf`, `.otf`,
  `.woff` or `.woff2` but Vera's and the probe's), member wheels none, and so do the Bitmappy
  binary's data entries; every engine entry other than Vera has a remote source and no bundled
  one, and no core face has a Fontsource source; every core face declares the scripts it covered
  when bundled; with an empty cache a core face is listed by `missing_fonts` and resolves to Vera
  through the chain; each filled file equals its catalog pin (hash and size) and covers the
  scripts its entry declares; the tests that drew with core faces pass from the filled cache.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement** (development network allowed for the catalog tool only; an upstream
  file may differ in bytes from today's bundled TTF: pin what is downloaded, and for each face
  whose bytes differ render a sample before and after and say in the report whether its look
  changed).
- [ ] **Step 4: Run** tests/fonts, tests/ui, the engine wheel guard, the Bitmappy packaging guard,
  `tests/test_suite_collection.py`, the text-mode guard and `uv run glitchygames verify` (no game
  declares core fonts: goldens unchanged). Expected: PASS.
- [ ] **Step 5: Commit.**

### Task 17: The browser downloads its fonts

Decisions 11 and 13. Read first: `browser/boot.py` and `browser/browser_storage.py` (how the
sound cache is kept in IndexedDB), `scripts/build_browser_bundle.py`, `docs/` on the browser
build, and how httpx2 picks `httpx2-jsfetch` under Emscripten (uv.lock pins it there).

**Files:**
- Modify: `src/glitchygames/feature_flags.py` (font downloads available in the browser),
  `browser/boot.py` (mount the font cache root on IDBFS as the sound cache is, load it before the
  game starts, flush after each stored font through the existing `flush_soon`), the session and
  fetch modules only where the browser differs
- Test: `tests/fonts/test_font_downloads.py`, `tests/test_browser_storage.py`,
  `tests/fonts/test_font_session.py`

**Interfaces and rules:**
- The browser's download prompt (decisions 15 and 16): Download / Play without, and on a failed
  download the error screen's Play with substitute fonts button; the desktop never asks (except
  Task 9's consent prompt for fetch-only faces, which the browser prompt also covers).
- The browser plans TTF, never WOFF2 (master decision 6, `preferred_formats()`; since #346 no
  front end plans WOFF2).
- No thread in the browser: the session creates no executor under Emscripten (the page's fetch
  looks hosts up).
- Redirects: the page's fetch follows them itself, so the "every hop https" rule holds because an
  https page cannot fetch http; say so in fetch.py's rules.
- Cross-site rules: a host must allow the page to read its response. Measure each source kind in
  a real browser (jsDelivr for Fontsource; GitHub releases, which may not allow it): a kind the
  browser cannot read is skipped there with its reason, and the plan records the answers.

**Measured 2026-12-08** (headed Chrome, a page on `http://127.0.0.1` running `fetch()` on one
pinned file per source kind the catalogs use, then the same with `curl -H 'Origin: ...'` for the
headers):

| Source kind (who uses it) | Host | Page can read it? | Why |
| --- | --- | --- | --- |
| `fontsource` (Brave's Tiny5, the four Noto script faces) | cdn.jsdelivr.net | Yes (HTTP 200, 23,972 B read) | `Access-Control-Allow-Origin: *` |
| `url` on GitHub raw (twelve core faces, Bungee among them since 2026-12-09) | raw.githubusercontent.com | Yes (HTTP 200, 118,204 B read) | `Access-Control-Allow-Origin: *` |
| `url` on GitLab raw (Monogram) | gitlab.com | No (`TypeError: Failed to fetch`) | no `Access-Control-Allow-Origin` |
| `github` / `github-zip` release download (no core face since Bungee's re-pin, 2026-12-09) | github.com, redirecting to release-assets.githubusercontent.com | No (`TypeError: Failed to fetch`) | github.com's 302 carries no `Access-Control-Allow-Origin`, so the redirect is refused before the asset host is asked |

So in the browser the two unreadable hosts are skipped with their reason
(`browser_hosts.BROWSER_UNREADABLE_HOSTS`, `fetch.py` rule 12): Monogram cannot be
downloaded in the browser today (it has only that source; Bungee had the same until its re-pin
to google/fonts, 2026-12-09); the prompt says so for such a face,
with the reason, and leaves it out of the total, and a download still gets the error screen with
**Play with substitute fonts**. Every catalog host must be one of the measured ones
(`tests/test_font_catalog_browser_hosts.py`). A second, readable source for Monogram would fix
it; that is the owner's call (Bungee's was the google/fonts re-pin, above). The real
browser run (Brave Adventurer, declaring Tiny5): the prompt drew each line of decision 16, D
downloaded Tiny5 from jsDelivr with the progress line showing, the title drew in Tiny5, and a
reload drew it again with no request to any font host (read from IndexedDB).

**Fix round 1 (review of 2026-12-08; the Ledger's ruling on I1):**
- No third-party request when the page loads: the bundle carries httpx2's, httpx2-jsfetch's and
  idna's own `uv.lock` wheels in `wheels/` (fetched when the bundle is built, checked against
  `uv.lock`'s hashes), and the page installs them with micropip only after Download
  (`browser/browser_font_client.py` behind `fonts/download_client.py`'s installer seam). Play
  without, stored fonts, no fonts and `--no-font-downloads` install nothing; a failed install is
  each font's reason. The bundle test fails if the three are back in pyscript.toml's packages.
- Both browser screens fit any window: title at the top, note just above the buttons; a long
  report ends by pointing at the log. Tests read the screen at 320x240, 640x480 and 800x480.
- **Fix round 2 (the Ledger's ruling on re-review R1): a prompt never hides what the player
  agrees to.** The list is every font in full when that fits, else one line for each face that
  needs no yes (family, size, host and license name) with each fetch-only face still in full,
  else that list on pages (Next / Previous, keys N and B), Download offered only on the last
  page and Play without on every page; Play without alone when not one line fits. ("And N
  more", from round 1, is gone.) The page installer catches micropip's measured failure types
  (see the Task 17 report's fix round 2).
- **Fix round 3:** a page whose micropip or Pyodide lacks the installer's exception classes
  (`micropip.metadata.UnsupportedWheel`, `pyodide.ffi.JsException`) fails the install with that
  reason (the error screen), never a dead page. browser_storage catches IDBFS's failures by
  their real types, measured in a page (FS.mount: JsException, or SystemError for a missing
  folder; a FS.syncfs that throws at once: JsException; a missing filesystem: AttributeError;
  the callback's error as its text, an FS.ErrnoError named by its errno), no longer a blind
  except. A gamepad answers the font screens (re-review R4; the owner, 2026-12-08: "do it
  now"): a live run opens its devices before the power-on and the font step, and the game gets
  the same ones (docs/glitchygames/fonts/index.md, "Gamepads"; loading_screen.py rule 7). A
  flush that never ends gets no time limit, for fonts or sounds (the owner, 2026-12-08).
- On the error screen only its button (or S) answers; other presses do nothing; closing the
  window refuses.
- One browser check, `glitchygames.browser_platform.in_browser()`.

- [ ] **Step 1: Write the failing tests**: the flag is available under Emscripten; under Emscripten
  a missing font shows the prompt with each font's description lines (pixels and text), Download
  starts the session and the game starts with `error` in force, Play without starts the game with
  the fallback and opens no connection, a failed download shows the error with the substitute
  button and pressing it starts the game with the fallback, a second visit with the font stored
  shows no prompt; the desktop shows no prompt (both branches); boot mounts,
  loads and flushes the font cache folder (the storage test's pattern); a stored font is flushed;
  the session under a patched Emscripten platform makes no executor and runs on the running loop
  over awaited ticks; a source kind marked unreadable in the browser is skipped with its reason.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the new tests, the browser bundle tests and the guards; then a real browser
  run by hand (`nox -s browser -- <a game declaring a core font>`, headed Chrome): the loading
  scene shows progress, the font draws, and a reload reads it from IndexedDB with no download.
  Expected: PASS; record the browser answers for each source kind.
- [ ] **Step 5: Commit.**

### Task 18: CI and the pre-push gate fill the font cache; the tests read it

Decision 14. Read first: `.circleci/config.yml` and `continue_config.yml` (how jobs restore and
save caches, the split test jobs), `.pre-commit-config.yaml`'s pre-push hooks, `noxfile.py`'s test
sessions, `tests/harness.py` (it sets `GLITCHYGAMES_FONT_CACHE_ROOT` empty today) and how
`disk_sound_cache` gives a test the sound disk cache.

**Files:**
- Modify: `noxfile.py` (a `font-cache` step the test sessions run first: `glitchygames
  font-cache-fill` for the project's games into a named folder, idempotent, the only step that
  uses the network), `.circleci/` (restore the folder before it, save it after, keyed on a
  checksum of the catalogs' pins; every test job, the split machines included, restores it),
  `tests/harness.py` (point the tests at the filled folder read-only when present; downloads stay
  `never`)
- Test: `tests/test_ci_config.py` (each test job restores the font cache before its tests and the
  key covers every catalog), the harness's tests

**Rules:**
- The fill is the only network use, before the tests; a test still fails loudly if it would
  download (Task 3's guard stays).
- Tests never write the shared filled folder: a test that stores a font uses its own `tmp_path`
  root.
- With the folder absent (a first run offline), the tests that need a downloaded face fail
  naming `font-cache-fill`, never skip silently.

- [ ] **Step 1: Write the failing tests**: the CI config restores and saves the font cache around
  every test job with a key over the catalogs; the nox test sessions run the fill first; under the
  harness a cached face resolves from the filled folder and no connection is possible; a test
  writing to the filled folder is refused; the folder absent gives the named failure.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement**, documenting the step in `docs/` beside the sound cache's and in the
  harness docstring.
- [ ] **Step 4: Run** the new tests, `tests/test_ci_config.py`, the harness tests and the guards;
  then a local `uv run nox -s test-3.15` from an empty folder (fills, then passes offline).
- [ ] **Step 5: Commit.**

### Task 19: Brave Adventurer draws its text in its own downloaded font, the engine's screens included

Decisions (the owner, 2026-12-07): Brave draws its title screen, both editions' HUDs and the
engine's pause and game-over screens ("Use the game's font") in a downloadable pixel face from
its own catalog, downloaded through the engine ("to test that layer"). Jersey 10 was tried and
dropped (its pixel is 3/56 em, so whole pixels only at multiples of 56); the owner picked Tiny5
from a survey of faces whose pixel lands on whole screen pixels at 8 and 16. Press Start 2P stays
the fallback. A game names its catalog's package and its screen font once.

Why: a shipped game declares a face only its own catalog holds, so the whole font path
(declaration, game catalog, the loader's download, the verified cache write, pins in recordings,
credits, the fill) runs in a real game.

- Engine: `Scene.SCREEN_FONT` (a catalog id on the class given to the engine, declared like
  `FONTS`; None keeps the engine's current font, so a game naming none draws exactly as before).
  `font_manager.screen_font` gives it to the pause screen's message (`ui/message_screen.py`) and
  the game-over screen's lines (`CenteredLineSprite`); a pixel face's size is rounded to its grid's
  nearest multiple, ties up, never under one cell (the owner's ruling, 2026-12-07: rounding down
  made Brave's game-over lines 8 px, capitals 5 px tall). Committed separately (engine).
- Engine: `Scene.FONT_CATALOG_PACKAGE` (None, the default, is the handed class's top-level
  package; a name that is not one identifier (a dotted module name), a package that cannot be
  imported, has no catalog or is the engine's is refused at start, `GameFontCatalogError`). The
  resolver, the font manager and the loader share one rule (`resolver.game_font_package`).
  Committed separately (engine).
- Engine: a game's own code names its catalog package to the font lookup
  (`FontManager.text_font`'s `font_config['game_package']`, `bundled_font_path(game_package=)`),
  so a scene built with no engine running draws the game's face, not pygame's default for an
  unknown system font. Committed separately (engine).
- Brave: `brave_adventurer_core/fonts/catalog.toml` holds `tiny5-regular` (Stefan Schmidt,
  OFL-1.1, Fontsource `tiny5@5.3.2` latin, pinned by SHA-256; license text and copyright line
  committed under `licenses/tiny5/`), written by `scripts/font_catalog.py --catalog`. Every entry
  class declares `FONTS = (tiny5, vera)`, `SCREEN_FONT = tiny5` and
  `FONT_CATALOG_PACKAGE = brave_adventurer_core`; `game_font` passes the package to the lookup.
  Press Start 2P is not declared (the owner's ruling, 2026-12-07): the pixel role's chain draws
  it as the fallback, and a declared face would become required once Task 16 unbundles it. Sizes on the 8-px grid: title 48, subtitle 24,
  card names 32, card lines, HUD and help 16; layout measured to fit. `font-credits` lists each
  face's designer and copyright line (`credits.font_notices`, #346).
- The filled font cache (`nox -s font-cache`) includes Tiny5 (it is declared); CI's cache key
  follows the manifest, which gains its file.
- Recordings: Brave's two goldens, two demos and AI-behaviour capture are rebaselined once, from
  their committed paths (inputs and frame times kept), staged for the owner's review.
- Tests: a real engine start from an empty font cache downloads Tiny5 through the engine's
  loader and session (a test transport serving the pinned bytes), stores and verifies it, then
  draws the title in it (read from the screen); with the download failing or refused,
  `--missing-fonts fallback` draws Press Start 2P and the default refuses to start;
  `font-cache-fill` on each entry fetches it; `font-credits` lists it; the title, HUD, pause and
  game-over text in Tiny5 on the screen (pause 48, game over 32 and 16); a game naming no screen
  font still draws Vera; the three entry classes read one catalog; a Brave scene built with no
  engine draws Tiny5; the license check runs on every game catalog (and fails a planted
  restricted license or a changed license byte). Member tests at 100% line and branch, the
  replay tests, tests/fonts, the guards; then the full `uv run nox -s test-3.15`.
- Browser: Brave's browser bundle is built and opened before merging (a remote-only face with no
  browser download path until Task 17); the result is put to the owner.

### Task 15: Docs, rules and the master plan

**Files:**
- Modify: `docs/glitchygames/fonts/index.md` (downloads: what is fetched and when, behind the wrapper's loading screen, the license artifacts
  and credits, the hosts
  contacted and the privacy note, the GitHub-zip source, `FONTS`, the fallback chain, the
  recording's font record and replay refusal, the tools, `GLITCHYGAMES_FONT_DOWNLOADS`, that
  only Vera ships and every other face is downloaded on first use, the browser's downloads and
  its IndexedDB cache, the desktop-only lookup thread),
  `docs/architecture/argument_system.md` (`--font-downloads` / `--no-font-downloads`),
  `docs/architecture/gameplay_replay.md` (the four `font-cache-*` subcommands and `font-credits`; the replay
  refusal), `CLAUDE.md` (Testing Guidelines: the harness sets `GLITCHYGAMES_FONT_DOWNLOADS=never`;
  check the line budget, memory `claude-md-is-full-use-path-scoped-rules`, else put it in
  `.claude/rules/fonts.md` only), `.claude/rules/fonts.md` (only `fonts/fetch.py` opens a
  connection; declare fonts in `FONTS`; fetched data is written under `font_cache_root` only), `plans/2026-12-05-font-library.md` (rewrite in place:
  the HTTP client ruling, the zip source, license texts and required artifacts committed (rewrite the "Licenses" section
  and the line about fetching a license text), the chain's scope, Unifont's step, the loader's core
  moved from sub-plan 8 into sub-plan 3, decisions 11 to 13 (decision 3 "download, not
  distribute" now holds for the core too; the browser downloads; sub-plan 4's builds carry Vera
  only), sub-plan 3 done), `fetch-rulings` wording in this plan's Rulings, `plans/future-work.md` (sub-plan 3 done; per-run script
  fallback (decision 2b) in sub-plan 5; the wrapper's credits screen for `shown_to_players`
  artifacts; any gaps found)
- [ ] **Step 1:** Write them; grep the docs for each new name; the docs build
  (`uv run mkdocs build --strict --config-file zensical.yml`) passes.
- [ ] **Step 2:** The whole suite (`uv run pytest --dummy-only -q`): 0 failed, 100% coverage.
- [ ] **Step 3: Commit.**

## Self-review notes

- Spec coverage (master sections 2 and 3's tools, the resolver's fetch and fallback steps, the
  loader's core and the gaps the master assigned here): sources and verification (2, 5), the
  network switch and guard (3), license artifacts and credits (4), cache writes and planning (6),
  `FONTS` (7), the download session (8), the loader in the wrapper (9), the fallback chain (10),
  replay refusal and the header record (11), the cache API and tools (12, 13), the catalog tool
  and source check (14). Left out by decision: stored ink extents (sub-plan 5), per-run script
  fallback (sub-plan 5), Unifont's real entry (sub-plan 5; its `url` kind is Task 16's), the loading
  screen's vignettes and polish (sub-plan 8, which reads `FetchProgress`). Added by the owner's
  decisions 11 and 12: the core faces downloaded on demand (16) and the browser's downloads (17).
- Names across tasks: `GithubZipSource`, `UrlSource`, `download_url`, `download_bytes`,
  `LicenseArtifact`, `LICENSE_REQUIREMENTS`, `font_credits`, `font_client`, `fetch_file`, `FetchedFile`,
  `FetchFailure`, `store_fetched`, `missing_fonts`, `FontRequest`, `declared_font_ids`,
  `FontDownloadSession`, `FetchProgress`, `FontLoader`, `LoaderResult`, `loading_screen_needed`,
  `reason_font_downloads_are_off`, `FONT_DOWNLOADS_VARIABLE`, `fallback_path`,
  `CORE_FACE_FOR_ROLE`, `FontRecord`, `PINNED_FONTS_SLOT` are spelled the same in every task.
- Not verified while planning: httpx2's `MockTransport` and streaming API (Task 5, Step 1 checks
  it), the exact engine start test file names and the host page in `docs/architecture/` (Task 9),
  and which upstream repositories carry NOTICE, AUTHORS or FONTLOG files (Task 14 finds out per
  face).
