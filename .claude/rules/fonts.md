---
paths:
  - "src/glitchygames/fonts/**"
  - "src/glitchygames/loading/**"
  - "src/glitchygames/replay/tools/font_cache_tools.py"
  - "scripts/font_catalog.py"
  - "plans/2026-12-05-font-library*.md"
---

# Fonts (the engine's font library)

Fonts come from the catalog (`src/glitchygames/fonts/catalog.toml`), written only by
`uv run python -m scripts.font_catalog add` (`--fetch` measures a download); every face needs its
license text, required artifacts, SHA-256, designer and description; a Reserved Font Name face is
never subset. `nox -s font-sources` checks remote pins by hand (network; never in CI).

`GLITCHYGAMES_FONT_CACHE_ROOT` names the font cache folder: unset is the platform cache folder,
a path is that folder, empty is no disk cache (bundled files read in place).
`GLITCHYGAMES_FONT_CACHE_READ_ONLY_ROOT` names a folder nothing is written under (`font_cache`
rule 11). The tests read the folder `GLITCHYGAMES_FILLED_FONT_CACHE_FOLDER` names (default
`.cache/font-cache`; the Pi jobs' is on the host), filled first by `glitchygames font-cache-fill`
(`nox -s font-cache`; the test sessions and CircleCI do it), with both variables naming it and
downloads `never`: a test never downloads or writes it; one that stores a font uses its own
`tmp_path` root (`tests/filled_font_cache.py`).

License rule: accept a license that allows free redistribution (commercial preferred); flag
restricted ones for the owner; reject a face with no license text or a fee. A restricted face the
owner approves (Aonchló, 2026-12-06) is fetch-only: downloaded from its own site on the player's
machine after the player says yes, never bundled, mirrored, subset or converted.

Text in a shaping script (Arabic, Devanagari, Thai; Hebrew for direction) is drawn through
`fonts/shaping.py` (`font_manager.shaped_line`) by the engine's text sites (TextFont,
render_label, the text box), never by their own render. Lines are cut into direction runs
(`shaping.line_runs`; its docstring states the rule); full bidi is sub-plan 6.

Only Vera ships in the package, the binaries and the browser bundles (the shaping probe's small
file beside it; no WOFF2 probe since #346: it crashed Windows, plans/future-work.md); every
other face is a catalog entry with a remote source, downloaded on first use.
Only `fonts/fetch.py` opens a connection for fonts; a game declares what it draws with in
`Scene.FONTS` (catalog ids; never fetch mid-game), names the package holding its catalog with
`Scene.FONT_CATALOG_PACKAGE` and the font its engine screens use with `Scene.SCREEN_FONT`; fetched
bytes are written under `font_cache_root` only, never a path into the package. Whether a start
gets a download session is `downloads.reason_there_is_no_session`, the one decision (it imports
no httpx2). The test harness sets `GLITCHYGAMES_FONT_DOWNLOADS=never` and warms
`front_end_capabilities`, so no test downloads or probes at its first font.

A game's declared fonts (`Scene.FONTS`) that are not cached are fetched by the loading screen
(`fonts/font_loader.py`, its docstring is the contract, run as the first stage of the generic
loader `loading/loader.py` since 2026-12-29; the declared sounds' compile is its second step; the
screens are `fonts/font_loading_screen.py`) before the game is built; one still missing
then ends the run with `ExitCode.SERVICE_UNAVAILABLE` unless `--missing-fonts fallback`. A
recording's header names each declared font as it resolved (`fonts`); its replay pins them in its
engine context (`resolver.pin_fonts`) or refuses with `ExitCode.UNUSABLE_INPUT`, never fetching.
So `glitchygames verify` (and any golden or demo replay) of a game whose fonts are downloaded
(Brave Adventurer's Tiny5) needs a filled font cache: run `nox -s font-cache` first on a machine
whose cache lacks them, or its recordings refuse, naming `font-cache-fill`.

In the browser the player chooses first (`font_loader.py` rule 7: Download / Play without, a failed
download offers substitute fonts); the font cache root is kept in IndexedDB
(`browser/browser_storage.py` `mount_engine_caches`), the session runs only on the running loop
with no thread, and a host that refuses cross-site reads is skipped (`fetch.py` rule 12,
`fonts/browser_hosts.py`: a new catalog host must be measured in a real browser first). The page
installs httpx2 from the bundle's own wheels only after Download (`fonts/download_client.py`):
never add the client to pyscript.toml's packages. Check the browser with
`browser_platform.in_browser()`, never a copy of `'emscripten'`.

Cache operations are one API, `fonts/font_cache.py` (`inventory`, `verify`, `clear`, `fill`); the
`font-cache-{list,verify,clear,fill}` and `font-credits` tools
(`replay/tools/font_cache_tools.py`) only call it.

See `docs/glitchygames/fonts/index.md` and the master plan `plans/2026-12-05-font-library.md`.
