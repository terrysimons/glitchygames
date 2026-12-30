# The engine's font library: design (master plan)

Status: approved by the owner (2026-12-05). Branch `feature/mascot-demo`. It records
the owner's decisions from the 2026-12-05 brainstorm and is the master plan: each sub-plan below
gets its own implementation plan once this is approved, linking back here. Research (licenses,
sizes, coverage, browser findings, about 100 candidates):
`.superpowers/font-research/2026-12-05-font-candidates.md` (git-ignored; the facts this design
relies on are restated here). Its opening paragraph's architecture ("the wheel ships every
supported font") predates the owner's decision to download instead: this document is current.
Sub-plans 1 to 3 are done (sub-plan 3, the fetcher, loader and cache tools, 2026-12-08).

## Intent

Games made with the engine can draw text in any language with fonts that suit games: pixel
fonts drawn on a grid, readable fonts for menus and dialogue (accessibility included), display
fonts for titles, and monospace for consoles and overlays. The owner's aim is the most
comprehensive freely distributable multilingual game font library there is, Japanese and every
other script included (the owner, 2026-12-05). Today the engine bundles four Bitstream Vera faces
(276 KB), and a font name it cannot find falls back to pygame's default font.

## Goals

- A game asks for a font by name (or by role and script) and gets it, whichever source holds it:
  the game's own files, the engine's bundled core, or a download the engine verified.
- Every game runs offline: the engine ships Vera only, so the game starts and its text draws in
  Vera until the fonts it declares are downloaded (decisions 10 and 12).
- No font but Vera is distributed in the engine: the wrapper game downloads what a game declares
  (the core faces included), from the font's own repository at a commit or its GitHub release,
  pinned by SHA-256, into a cache outside the engine (the owner, 2026-12-05 and 2026-12-06).
- Text in scripts that need shaping (Arabic, Indic, Thai and others) draws correctly where the
  running pygame-ce can shape it, and right-to-left text reads in the right order.
- Browser builds work: each font says whether it can run in the browser, and a browser game
  fetches or carries only its own fonts.

## Non-goals

- Font editing or font creation tools.
- Variation axes of variable fonts (neither pygame module exposes them): static files only.
- Emoji in color (a later idea).
- Our own mirror of the downloads: a to-do (plans/future-work.md, "Self-host the font
  downloads"); the manifest leaves room for it as the first source.

## Anti-goals (a failure even if it works)

- A game that crashes, or draws nothing, because a font could not be fetched or loaded.
- A test, a replay or a headless run touching the network.
- A font whose bytes changed silently: every file is checked against its pinned SHA-256.
- A browser game downloading fonts it does not use.
- Shipping a font whose license does not allow free redistribution.

## The owner's decisions (2026-12-05)

1. **Every kind of game text**: pixel, readable, display (and monospace), and as many scripts as
   possible.
2. **License rule** (memory `font-license-policy`): accept any license, standard or the author's
   own, that allows free and open redistribution, commercial use preferred (Misaki's and k8x12's
   "unlimited permission" texts pass); flag for the owner's review any that allows distribution
   but restricts it (non-commercial, no derivatives, attribution-only terms); reject fonts with no
   license text or a fee (the 04b fonts; Zpix).
3. **Download, not distribute**: the wrapper game (`GameHost`) downloads the fonts a game
   uses that are not already on disk, before the game starts, on the desktop and in the browser,
   behind its loading screen (asynchronous, the screen showing progress), so downloads never touch
   gameplay. Sources: a file of the font's own repository at a commit (`url`), a GitHub release
   asset or a file inside a release zip, and Fontsource's CDN (the engine's four Noto script
   faces, and a game's own face); a mirror of our own is a to-do. "We don't want to be in the business of distributing a bunch of fonts"
   (the owner, 2026-12-06): the package, binaries and browser bundles carry Vera only (and the
   capability probe's small file, which nothing draws with; its WOFF2 file went with the WOFF2
   probe, #346); every other face, the core
   included, is downloaded on first use (sub-plan 3), the browser too.
4. **The cache**: fonts live in one engine-managed folder outside any game, beside the sound
   cache. A cached file whose SHA-256 differs from the manifest is treated as missing and fetched
   (or copied) again.
5. **A game's own fonts win, in that game only**: if a game ships a font, the engine tries it
   first, everywhere the game draws text, engine screens included (its channel 3 digit, the
   pause screen, the debug overlay); it never reaches another game, exactly as a game's sounds
   don't (the owner, 2026-12-05). Every process-wide cache of something drawn with a resolved
   font is keyed on that font's file (the font cache, the background pattern cache).
6. **Formats**: TTF, OTF and WOFF load in the browser build; WOFF2 does not (its FreeType has no
   brotli). Desktop pygame-ce 2.5.8 loads WOFF2 in both renderers on macOS (measured 2026-12-05),
   and WOFF2 is about a third the size of the TTF (Fontsource's Abel: 9.6 KB, against 12.5 KB
   WOFF and 29 KB TTF). Today nothing prefers WOFF2: `preferred_formats()` is `ttf, otf, woff` on
   every front end, and no WOFF2 is cataloged (the core's pins are TTF files from upstream). The
   in-process WOFF2 probe was removed (the owner, 2026-12-09, #346): its `pygame.freetype.Font`
   call on the probe's WOFF2 file crashed the interpreter with a segmentation fault on CircleCI's
   Windows machines (Python 3.15.2), which no `except` can catch; why is unverified. The owner
   said yes (2026-12-08) to cataloging WOFF2, and that yes stands as a follow-up after sub-plan
   3's branch is pushed (plans/future-work.md): it brings back a crash-safe probe (in a child
   process on the desktop, where a crash means "no WOFF2"; in the page in the browser, which has
   no processes), needs the catalog tool to write two files per entry, and changes what the
   desktop draws.
7. **Layers per front end**: what each front end (desktop, browser) can do is factored into its
   own layer, not scattered through the font code.
8. **Browser compatibility is a property, not a filter**: a compelling desktop-only font is
   still welcome, marked desktop-only with the reason.
9. **A loading screen while fonts download**: the wrapper game shows one while it fetches a
   game's fonts, with small 2D pixel-art vignettes from our own games, in the spirit of the
   loading screens of Breath of the Wild and Tears of the Kingdom (a living scene while you wait),
   not a copy of their look (the owner, 2026-12-05).
10. **A missing font is an error unless overridden** (the owner, 2026-12-06, replacing "offline,
   boxes are accepted" of 2026-12-05): a declared font not on disk after the loader stops the game
   with a message naming it and the fixes, and an error exit code, so CI fails; `--missing-fonts
   fallback` lets a player play anyway with the fallback chain's faces. A replay never downloads
   and refuses when a recorded font is missing. No offline fallback font for every script is
   bundled (sub-plan 3, decision 15).
11. **The browser downloads its fonts too** (the owner, 2026-12-06), in the wrapper's loading
   scene on the page's own loop, through httpx2's fetch transport (`httpx2-jsfetch`), with no
   thread. The download client's three wheels ship in the bundle and install only after the
   player presses Download, so no third-party request happens before consent; fonts are kept in
   IndexedDB. The player chooses first (Download / Play without); a consent face is never
   summarized in that prompt (it pages instead). A host that refuses cross-site reads
   (github.com release downloads, gitlab.com) is unavailable there, shown with the reason.
12. **We do not distribute fonts** (the owner, 2026-12-06): decision 3 holds for the core too.
   Each core face is the full, uncut upstream file pinned by SHA-256 (the owner, 2026-12-08:
   never a Fontsource subset, which would drop scripts and modify a Reserved Font Name face):
   a GitHub release where the family has one, otherwise a commit-pinned `url` source. Five faces
   (Noto Sans, Noto Sans Mono, JetBrains Mono) use `url` though their release exists, because
   each release zip is 20 to 140 times the face: a named exception the owner accepted
   (2026-12-08).
   Sub-plan 4's builds carry Vera only.
13. **A thread is allowed on the desktop, never in the browser** (the owner, 2026-12-06): the
   host-name lookup runs on asyncio's executor thread; the browser has none.
Decisions 14 to 16 (the tests' filled font cache, the missing-font error, the prompt's font
descriptions) are in the sub-plan 3 plan.

## Approaches considered

1. **All fonts in the engine package.** Simplest code, but the wheel passes PyPI's 100 MB
   default file limit once CJK is in, and every clone of the repository (already 518 MB of
   history) carries every font forever.
2. **Engine plus font packages installed with it.** Keeps each wheel under PyPI's limit, but the
   repository still grows by every font.
3. **Download what a game uses, at run time, from pinned sources, with a small shipped core
   (chosen).** Nothing large is distributed or committed; the cost is a network fetch on first
   use, so offline play falls back to the core, and tests, replays and headless runs never fetch.

The owner chose 3 (2026-12-05), with the core (the designer's proposal) as the offline fallback.

## Design

Five layers, each with one job; each later sub-plan builds one or two of them.

### 1. The catalog (what fonts exist)

One manifest file in the engine, `src/glitchygames/fonts/catalog.toml` (read with tomllib,
written by tools through tomlkit), validated at load by a strict pydantic schema. One entry per
face:

- `id` (stable, lowercase: `noto-sans-jp-regular`), `family`, `style` (weight, italic).
- `kinds`: any of `readable`, `pixel`, `display`, `monospace`; for a pixel font its `grid`
  (pixel height it is drawn at, integer multiples only).
- `scripts`: ISO 15924 codes it covers (`Latn`, `Grek`, `Cyrl`, `Jpan`, `Arab`, ...), checked
  against the font's character map by a test.
- `license`: an SPDX identifier, or `LicenseRef-<name>` for an accepted custom text; the license
  text's path or URL; `reserved_font_name` (an OFL RFN: the file is shipped and cached unmodified,
  never subset or renamed); `review` (absent when the license rule accepts it; otherwise the
  owner's recorded decision and date).
- `files`: one per format offered, each with `format` (`ttf`, `otf`, `woff`, `woff2`, `bdf`...),
  `sha256`, `bytes`, and its `sources` in order of preference (`bundled` path; `fontsource` id,
  version, subset, weight and style; `github` repository, release tag and asset name;
  `github-zip` (a member of a release archive); `url` (an https file pinned at a commit); later
  our mirror).
- `desktop`/`browser`: derived, not typed in (a test computes them from the formats and the
  shaping a script needs), so they cannot drift.

The engine never reads font files it has not cataloged, except a game's own (layer 5).

### 2. Sources and the fetcher (where bytes come from)

- The fetcher is async (the owner, 2026-12-05): its downloads are `asyncio` coroutines, so a
  slow host never stops the single-threaded loop and the loading screen's spinner keeps turning.
  On desktop the loading screen owns an event loop and advances it a few milliseconds each frame
  (the frame stays single-threaded: no threads); `GameHost.run_async`, the browser's loop, can
  await the same coroutines when a run-time browser fetch arrives. The HTTP client is httpx2
  (decided in sub-plan 3's plan: already an engine dependency, already through
  `scripts/check_licenses.py`; it follows GitHub's release redirects, each target checked https);
  `asyncio` streams with `ssl` remain the fallback if its async client proves unusable.
- A GitHub source is a release asset or a file inside a release zip (`github-zip`: the zip is
  checked against its own pinned hash before it is opened, the member read by exact name and
  checked against the file's hash). A `url` source is an https file at a commit-pinned address
  (`raw.githubusercontent.com/<owner>/<name>/<40-hex commit>/<path>`, never a branch or tag).
- One module (`fonts/fetch.py`) is the only code that opens a network connection for fonts. It
  takes a catalog file entry, tries its sources in order, and keeps the bytes only if their
  SHA-256 matches; otherwise it tries the next source and finally reports the font unavailable.
- Fontsource (the engine's four Noto script faces and a game's own face, never a core face: its
  files are per-script subsets): the versioned jsDelivr URL
  `https://cdn.jsdelivr.net/fontsource/fonts/{id}@{version}/{subset}-{weight}-{style}.{ext}`
  (no key). GitHub: the release asset URL. Our mirror slots in first when it exists.
- Network use is a product setting, on by default for live runs, off with a flag
  (`--no-font-downloads`; `feature_flags.py`, never read at import) and off under `--headless`,
  in replays and in the test harness (`GLITCHYGAMES_FONT_DOWNLOADS=never`), which fails any test
  that reaches the fetcher (a guard like `tests/test_ai_service_isolation_guard.py`). Tests use
  doubles built from the hosts' documented responses, and read the core faces from a font
  cache that CI and the pre-push gate fill (decision 14).
- Fetches happen at load, before the first scene, behind the wrapper game's loading screen (its
  core is in sub-plan 3, `fonts/font_loader.py`), with a short timeout per source, never mid-frame and never during a
  replay. A font first asked for mid-game is never fetched then: it resolves or falls back.
  Everything fetched is written under the engine's cache locations (`font_cache_root`), never a
  path built into the package (the owner, 2026-12-06). A recording
  names the fonts and their hashes in its header (not in the compared trace); a replay whose
  named fonts are missing refuses to start rather than fetching. A recording made before this
  change has no font record and runs as it always did, so the goldens and bundled demos need no
  re-recording (the designer's call).
- The browser downloads at run time like the desktop (the owner, 2026-12-06), in the wrapper's
  loading scene on the page's own loop, through httpx2's fetch transport (no thread), its cache
  kept in IndexedDB so a font is downloaded once (sub-plan 3).

### 3. The cache (where fonts live on disk)

- `<root>/fonts/<id>/<first 16 hex of sha256>.<format>`, under the same platform cache root as
  the sound cache (the app name, `CACHE_APP_NAME`, lives in `glitchygames/state/paths.py`). Its own variable, `GLITCHYGAMES_FONT_CACHE_ROOT` (unset: the platform cache folder; empty:
  no disk cache, Vera only (the one bundled face); the harness sets it empty, as it does for sounds).
- The bundled core is copied into the cache when missing or modified (the owner's rule), so every
  font is read from one place; a fetched font is written there once verified. A bundled file
  whose hash differs from the catalog is refused by the resolver (`CorruptBundledFontError`), but
  never stops the game (the owner, 2026-12-05): `FontManager` logs one ERROR naming the file and
  the reason, remembers the failure for that name, and draws with Vera (pygame's default font if
  Vera itself fails); with the cache disabled the verified bundled file is read in place.
- A file is checked against its manifest SHA-256 when a game first asks for that font in a
  process, not every font at launch (hashing is about 3 GB/s on the development Mac; a Raspberry
  Pi 4 has no SHA instructions and is measured before this is settled).
- Writes are atomic (temporary file, rename), as the sound cache's are; prune is a tool, never
  automatic, since fonts are small beside sounds and refetching costs the network.
- Operations are one API (`fonts/font_cache.py`: `ensure_cached` from sub-plan 1; `inventory`,
  `verify`, `clear`, `fill` from sub-plan 3) and the
  `font-cache-{list,verify,clear,fill}` tools only call it (the `TOOLS` registry, like the sound
  cache's). `fill` fetches a game's declared fonts ahead of time: for offline machines and builds;
  it downloads even with `--no-font-downloads` (an explicit request), and only
  `GLITCHYGAMES_FONT_DOWNLOADS=never` or an empty `GLITCHYGAMES_FONT_CACHE_ROOT` stops it.

### 4. Front-end capabilities (what this pygame-ce can do)

Probed once per process from the running build, never assumed from the platform name:

- Formats: TTF, OTF and WOFF are required; WOFF2 is not probed today (decision 6: the in-process
  probe crashed on Windows and was removed, 2026-12-09, #346; a crash-safe one comes back with
  cataloging WOFF2). The probe's file is listed in the probe's own catalog
  (`fonts/probe/catalog.toml`), not the engine's: it is not a selectable font (the owner and the
  controller, 2026-12-05).
- Shaping: whether `pygame.font` shapes (its `set_script`, and SDL_ttf's HarfBuzz). Bidirectional
  reordering in Python is needed regardless (SDL_ttf 2.x has none; sub-plan 6).
- The result picks which renderer draws a script; the fetcher asks for TTF, OTF or WOFF, in that
  order, on every front end. Desktop and browser are the two front ends today; the
  probe is tested with each answer (both branches) on desktop by doubles, and the browser's answers
  are checked in sub-plan 4's browser build and run.

### 5. The resolver and rendering (which font draws which text)

- Lookup order for a font name: the game's own catalog (`<game package>/fonts/catalog.toml`, the
  engine catalog's schema), then the engine catalog; for each entry, the cache (a verified copy,
  else the bundled file copied in) → a fetch (where allowed, sub-plan 3) → the fallback chain.
  `FontManager` memoizes each answer per engine context, keyed on the name and the game package
  (`RESOLVED_FONT_PATHS_SLOT`), and keys its font cache on the resolved path. A failure at any step is logged once with the file and reason and falls
  through; text always draws.
- Fallback chain by role and script, replacing a face that is not on disk (not a per-run
  substitution): the core face for the role (pixel Press Start 2P, monospace
  Noto Sans Mono, display Russo One, readable Noto Sans) if it is cached and covers the script, then the
  catalog's readable face for that script if cached, then GNU Unifont (when cached) for coverage
  of last resort, then Vera. Sub-plan 3 builds it as "which face replaces an unavailable face"
  (keyed on that face's kinds and scripts); substituting per run of text inside a line (a script
  the chosen face lacks) is sub-plan 5's. Unifont's step is tested with a fixture entry until
  sub-plan 5 catalogs the real file with the plain-URL source kind (`url`, which sub-plan 3's
  sub-plan 3 adds for the core faces that have no release: the owner, 2026-12-08).
- Rendering: a line containing any character of a script that needs shaping (or a right-to-left
  one) is drawn with `pygame.font` wherever the capability layer says it shapes, cut into
  direction runs: runs of right-to-left letters (with the spaces, digits and punctuation between
  them) and runs of everything else, each shaped in its own script (`set_script`, the first such
  script in the run) and direction, laid out in the line's direction, which is right to left
  only when every letter is from a right-to-left script; a right-to-left run keeps its numbers
  left to right (the owner, 2026-12-06: direction runs now; the rule is in
  `fonts/shaping.py`'s docstring). The existing `--font-system` choice applies to every other
  line. Full bidi (embedding levels, nesting, mirrored brackets) is sub-plan 6.
- A face's ink extent (rise and drop) is measured at run time, once per font, over the characters
  of the scripts the engine draws (Latin, Greek, Cyrillic, Arabic, Hebrew, Devanagari, Thai).
  Storing it in the catalog entry waits for sub-plan 5 (the owner's ruling, 2026-12-05): the
  faces so far have hundreds of glyphs, and only a CJK face of tens of thousands makes run-time
  measuring slow; the catalog test will then re-measure every face in full and compare, marked as
  a slow test if it needs to be (the designer's call). A text box spaces its lines by the larger
  of its font's extent and the shaped font's, decided once per face. The bundled Noto Sans holds
  Devanagari, so its box lines are taller even for Latin text (the owner, 2026-12-05).
- A game declares the engine fonts it uses on its scene class, `FONTS` (catalog ids), as it
  declares `SOUNDS`, so tools and builds read them from the class without running the game. Not
  `[tool.glitchygames]`: that table is the repository's settings and is not in a game's wheel
  (sub-plan 1's ruling, 2026-12-05). `FONTS` arrived in sub-plan 3, the first code that needs it; a game also names its catalog
  package (`Scene.FONT_CATALOG_PACKAGE`) and the font its engine screens use (`Scene.SCREEN_FONT`).

### The loading screen (the wrapper game)

- **It is generic pre-game work, not a font feature (the owner, 2026-12-29).** The generic
  screen and loader live in `glitchygames/loading/` (`loader.py`, `loading_screen.py`) and name no
  font, sound or sprite (the engine hands the stages and the screen's line renderer in; guarded by
  `tests/test_loading_holds_no_kind_of_work_guard.py`); everything font-specific (the plan, consent, prompts, report and the download flow) lives
  in `glitchygames/fonts/` (`font_loader.py`, `font_loading_screen.py`) and plugs in as the first
  `LoadStage` of the host's loader (`GameHost.load_before_the_game`; a stage may run its own
  prompts through the loader's frames, so the sprite cache needs no change in `loading/`). Font
  downloads are one kind of work, a `LoadStep` (`done`, `step(seconds)`, `close()`); a game's
  declared sounds' compile is the second
  (`SoundLoadStep` in `audio/startup.py`: `Loading sounds: 3 of 12`), and the sprite cache will be a third. The steps
  run in order on one screen, the same frames on the desktop and in the browser; the screen
  shows the line of the step running now; a step with no work shows nothing; with no step having
  work there is no screen. Esc skips the sound step (the engine compiles the rest before the
  first scene); closing the window quits. The sounds compile here, after the power-on's sound has
  fully ended, because a browser mixes on the page's one thread and a compile under the sound
  pops it (bugs/2026-12-29-browser-startup-compiles-pop-the-power-on-sound.md). Sound compiles
  need nothing from a font, so the order (fonts first) is a convention. The text below describes
  the font steps; sub-plan 8's vignettes go on this same screen.
- The core of the loading screen is in sub-plan 3 (done; the owner, 2026-12-06): the loader logic
  in `GameHost` and a simple screen with a progress line, events pumped every frame
  (single-threaded), the game started when the downloads finish or fail. Sub-plan 8 adds the
  vignettes and polish below. Nothing waits in the CRT power-on.
- When a live game's declared fonts are not all in the cache and downloads are allowed, the
  wrapper game shows a loading screen while the fetcher runs; with the vignettes (sub-plan 8): a short animated pixel-art vignette
  drawn from our own games' sprites (the mascot owl, Mr. Muncher, the zombies and others), chosen
  at random. Original art only, never another game's.
- Progress shows both ways (the owner, 2026-12-05): a progress bar filled by bytes received of
  bytes needed (the catalog knows every file's size, so the total is known before the first
  request), with the count of fonts done of fonts needed beside it; and a spinner that turns
  whenever the bar cannot move, while a host has not yet answered or a retry waits on the next
  source, so the screen never looks frozen.
- It runs before the game, after the CRT power-on, using the wrapper's own frame loop; it is
  presentation (never recorded, never in a replay; downloads are off there anyway), and a fetch
  never blocks a frame (each loader frame steps the download session for a few milliseconds
  between event pumps; the game stays single-threaded).
- When a fetch fails (offline, a host down, a hash mismatch), the screen names each font, why,
  and the fixes, and the game exits with an error code (decision 10); with `--missing-fonts
  fallback` it starts with the fallback chain instead. The next launch tries again.
- With every declared font already cached, there is no loading screen: the game starts at once.
- The loading screen is one game class run by the wrapper: it owns the loader logic (driving
  the fetcher, its progress, its failures; sub-plan 3) and, later, its vignettes (sub-plan 8). The
  vignettes exist only to serve it, so they are not a separate library (the owner, 2026-12-05:
  YAGNI).

### Builds

- The engine wheel ships Vera, the capability probe's small file and the catalog; nothing
  else (decision 12).
- The browser bundle and the Bitmappy binary carry Vera only; they download what a game declares
  at run time (the browser's three client wheels ship in the bundle and install after Download),
  in a format their front end loads (never WOFF2 for the browser).

### The core (cataloged in sub-plan 1, 2026-12-05; downloaded on demand since sub-plan 3)

Sub-plan 1 bundled these; the owner's decision of 2026-12-06 (decision 3) keeps only Vera in the
package: the others are catalog entries with remote sources, downloaded on first use, and the
tests read them from a font cache that CI and the pre-push gate fill with `font-cache-fill`
before the tests run, kept in CI's cache; games and tests never use the network (sub-plan 3,
the owner, 2026-12-06). All OFL-1.1 unless noted, every file under 1 MB, about 2.5 MB. Coverage is what the catalog's
character-map test measured: each face has the scripts of its entry, not always all three of
Latin, Greek and Cyrillic (Atkinson, Lexend, Pixelify Sans, Silkscreen, Bungee and Orbitron are
Latin only; Monogram is Latin and Greek; Russo One is Latin and Cyrillic):
Vera (kept as the default; permissive Bitstream license), Noto Sans Regular and Bold, Atkinson
Hyperlegible Next Regular and Bold, Lexend Regular (RFN), JetBrains Mono Regular and Bold, Noto
Sans Mono Regular, Press Start 2P (RFN, 8x8), Monogram (CC0), Pixelify Sans, Silkscreen, Bungee,
Russo One (RFN), Orbitron (RFN).

### Building the catalog

A catalog tool (a development tool, not a game option) fetches each candidate file from its
sources, computes its SHA-256, size, character-map scripts and ink extent, and writes the entry;
the result is committed and reviewed like any data. Development may use the network for this;
tests and CI never do. A separate manual check (a nox session, not in the pre-push gate or CI)
confirms each source still answers with the pinned bytes (the designer's call).

## Licenses

- The catalog records each face's license; a test fails a face whose license is neither on the
  accepted list nor carries a recorded owner review. A face needs its license text: from the
  repository's license file or, where there is none, the author's page stating it (Monogram's CC0
  is stated on its author's page; the URL is recorded), so a CC0 or custom text accepted by the
  rule needs no review entry (the designer's call).
- A reserved-name face is never subset (the core's four, Lexend, Press Start 2P, Russo One and
  Orbitron, are downloaded whole, which is also why no Fontsource subset is a core source).
- Every cataloged face's license text is committed (the owner, 2026-12-06), never fetched at run
  time: Vera's beside the font (`bitstream_vera/COPYRIGHT.TXT`), a downloaded face's under
  `src/glitchygames/fonts/licenses/<family-slug>/` (a game's own under its catalog's
  `licenses/`), pinned by SHA-256 and kept byte for byte (`-text` in `.gitattributes`), so the
  catalog test reads and checks every license offline and no second download can fail.
- Beyond the text, everything a license requires is obtained and kept with the face (the owner,
  2026-12-06): copyright notices, attribution or credit text, NOTICE files, and the authors or
  FONTLOG files a license names. The catalog records them per entry (`required_artifacts`: kind,
  origin, SHA-256, size, whether it is shown to players); they are committed where a pinned copy
  exists at catalog time and fetched into `font_cache_root` otherwise. A face is usable only when
  every required artifact is present and verified, like its file hash; a missing one makes the
  face unavailable and the fallback chain answers. The license check fails an entry whose license
  requires an artifact that is not recorded, the catalog tool refuses to write such an entry, a
  credit that must be visible to players is reachable through `font_credits` and the `font-credits`
  tool, and the wrapper's credits screen is a to-do.
- `scripts/check_licenses.py` covers Python packages only; fonts are checked by the catalog test
  instead (a separate subject, its own test file).
- A Python dependency this work needs (a bidi library, perhaps fontTools for subsetting) goes
  through `check_licenses.py` as usual; python-bidi may be LGPL, which that policy fails until
  the owner reviews it.

## Sub-plans, by impact

Each gets its own implementation plan, linking back here; ordered by what they unblock.

1. **Done 2026-12-05.** **Catalog, cache and bundled core** (plan: `plans/2026-12-05-font-library-1-catalog-cache-core.md`): the manifest and its schema and tests (hashes, character
   maps, licenses), the cache with its copy-if-missing-or-modified rule, the core faces shipped,
   and the resolver's first steps (game fonts, cache, core, fallback). Unblocks everything; useful
   offline at once.
2. **Done 2026-12-05.** **Front-end capabilities and rendering by script** (plan: `plans/2026-12-05-font-library-2-capabilities-and-scripts.md`): the probe (its own
   catalog, `fonts/probe/catalog.toml`), the resolver's WOFF2 preference (both WOFF2 parts removed
   2026-12-09, #346: decision 6), `pygame.font` shaping for
   Arabic, Devanagari and Thai (Hebrew for direction) at every text site, and run-time ink spacing
   for the new scripts. Decided on the way: stored ink extents moved to sub-plan 5 (measured at
   run time, once per font, until CJK faces make that slow), the probe's browser check moved to
   sub-plan 4, lines draw by direction runs (the owner, 2026-12-06) and full bidi stays sub-plan 6, and the fallback chain by role and script and `FONTS` stay
   in sub-plan 3. Known gaps: `plans/future-work.md`, "The font library".
3. **Done 2026-12-08.** **The fetcher, the loader and the cache tools** (plan:
   `plans/2026-12-06-font-library-3-fetcher-and-cache-tools.md`): `url`, GitHub (release and
   release-zip) and Fontsource sources, verification, the license artifacts and credits, the
   network switch and harness guard, the wrapper's loader with its simple loading screen and
   its browser edition (consent prompt, IndexedDB), the fallback chain, `font-cache-*` and
   `font-credits` tools, replay refusal, the core faces downloaded instead of bundled, CI's
   filled font cache, the four Noto script faces cataloged, and Brave Adventurer's own
   downloaded face. Decided on the way: the per-run script fallback stays sub-plan 5's, the
   credits screen for `shown_to_players` artifacts is a to-do, and the open owner calls are in
   `docs/glitchygames/fonts/index.md` ("Open questions").
4. **Builds**: the browser bundle and the Bitmappy binary carry Vera only (decisions 3 and 12);
   they download their declared fonts at run time like any game (the browser's side is built in
   sub-plan 3). What stays: the probe's browser check (formats, shaping) in a real browser build,
   and the binaries' cache location under the engine's cache root.
5. **Script packs**, one at a time, Japanese first (the language RPG): readable, pixel and display
   faces per script, cataloged with sources, browser-sized choices noted (Ark Pixel's 0.55 MB
   10 px CJK; subsetting otherwise, which needs fontTools and RFN-free faces).
   Irish (the owner, 2026-12-06): Aonchló GC (Vincent Morley, Gaelchló; OTF 8.0, regular, bold,
   italic; https://www.gaelchlo.com/aongc.zip) is **fetch-only**: its terms
   (gaelchlo.com/clonna.html) forbid modifying or distributing it without Gaelchló's permission,
   so it is downloaded from gaelchlo.com on the player's machine after the player says yes in the
   loading screen's consent prompt (sub-plan 3), and never bundled, mirrored, subset or
   converted. It needs the `url` source kind and the catalog's fetch-only flag (the license check
   requires the flag on such a license; bundling, the mirror and the builds refuse a flagged
   face). Its terms allow any Celtic-language content and non-commercial content otherwise: the
   catalog records that use limit. Read any license file inside the zip when cataloging it. Its
   dotted consonants come from a discretionary ligature: check the renderer turns it on. A note to
   Gaelchló asking leave to redistribute it (which would lift the fetch-only flag) is the owner's.
   **A language list beside the script list** (the owner, 2026-12-06). A script's sample checks
   only that script's base letters (Latin's: A-Z, a-z and the Western European accents), so a
   face declared `Latn` may lack Irish ḃ ċ ḋ ḟ ġ ṁ ṗ ṡ ṫ and ⁊ (measured 2026-12-06: of the bundled
   faces only Noto Sans and Noto Sans Mono have them all), or Polish ł, Czech č, Turkish ğ,
   Vietnamese. Each language gets the characters it needs; catalog entries gain `languages`,
   derived by `refresh-scripts` and held equal to what the face covers, as `scripts` is; a game
   declares the languages of its text and the fallback chain chooses by language. First: Irish and
   the languages the games and the language RPG need. Codes: BCP 47 tags (`ga`, not `gle`: BCP 47
   uses the ISO 639-1 code where one exists and ISO 639-3 otherwise, so no language is lost;
   `ga-Latg` names Irish in Gaelic type, Aonchló's style; the tag is what operating systems,
   locales and CLDR use). Importers from sources keyed on ISO 639-3 (Hyperglot: `gle`) map through
   CLDR's alias data. The characters come from a cited source (CLDR exemplar characters, or
   Hyperglot's orthographies), never typed by hand; check each source's license before taking data.
6. **Right-to-left**: the full bidi pass in place of sub-plan 2's direction-run rule, gated on
   the owner's review of the library's license.
7. **Our mirror**: the to-do in plans/future-work.md; it never carries a fetch-only face.
8. **The loading screen's vignettes and polish**: the animated pixel-art scenes on the simple
   screen sub-plan 3 builds, now generic pre-work in `glitchygames/loading/` (its stages already drive
   the fetcher and the sound compile and shows progress; owner, 2026-12-29); designed with the
   owner (which games, how long, what moves), as presentation.

## Tests named as behaviors (all sub-plans)

- Every catalog file's SHA-256 matches its bundled bytes; a changed byte fails.
- Every face covers the scripts it declares (character map), and every glyph in them fits its
  ink extent.
- A face whose license is neither accepted nor reviewed fails the catalog test.
- A cached file with one changed byte is replaced from the core, or refetched, on first use.
- The resolver tries the game's font first; an unloadable game font falls through with one log.
- With downloads off (the harness, `--headless`, a replay, the flag), no connection is opened;
  a test reaching the fetcher fails.
- A fetched file with the wrong hash is discarded and the next source tried; all failing, the
  fallback draws.
- The capability probe's both answers (shaping or not) pick the right renderer; no probe opens a
  WOFF2 file in process, and `preferred_formats()` never lists WOFF2 (#346).
- Arabic, Devanagari and Thai sample strings render joined and reordered on a shaping build
  (pixel checks against reference renders, the same way the sound renders are guarded).
- A browser bundle carries Vera only (and the capability probe's small file), none in
  WOFF2 (decision 12); every other face is downloaded in the page.
- The bar's fill is bytes received over the catalog's total for the missing fonts, ending full;
  the spinner turns while no byte arrives and stops once the bar moves.
- A live game with an uncached declared font shows the loading screen, then starts; with every
  font cached it starts with no loading screen; a failed fetch is named on the screen and the
  game exits with an error, or starts with the fallback chain under `--missing-fonts fallback`.

## Risks and open points

- The browser findings come from Emscripten's port sources on `main`, not the revision Pyodide
  314 pins, and nothing was run: sub-plan 4's browser run confirms them first (moved from
  sub-plan 2, 2026-12-05), together with whether weak references to `pygame.font.Font`
  (`FontManager.PYGAME_FONT_FILES`) work there.
- Fontsource serves per-script subsets, so it is not a source for a face that must stay whole;
  the catalog lists only files that exist (`nox -s font-sources` checks each source answers with
  the pinned hash).
- One core face (Monogram) cannot be downloaded in the browser: GitLab refuses cross-site reads.
  A second, browser-readable source for it is an open owner call. (Bungee had the same until the
  owner re-pinned it to 2.000 from google/fonts, 2026-12-09.)
- Hosts move or drop files: pinned hashes catch changes, the fallback keeps games running, and the
  mirror to-do removes the dependence.
- Privacy: a live game contacts the hosts its fonts name (raw.githubusercontent.com, gitlab.com, and jsDelivr for the four Noto script faces and Brave Adventurer's face); no personal data, the
  hosts see the address and the files asked for. The flag turns it off; the fonts page says so.
- Hashing cost on a Raspberry Pi: measured before the first-use check is settled.
- Offline before a game's fonts were ever fetched: the game stops with an error, or with
  `--missing-fonts fallback` draws with the fallback chain down to Vera (decision 10). If that
  becomes a problem, bundling GNU Unifont (about 5 MB) as the last fallback is the known answer.
- Licenses held by the research until read at the source (Pixel Operator, Unscii, JF Dot,
  m3x6/m6x11) are not cataloged until then.

## Left to the builder

File and module names beyond those named above, the exact schema field spellings, timeouts,
log wording, and which reference strings each script's render test uses.
