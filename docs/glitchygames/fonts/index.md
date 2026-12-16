# Fonts

The engine ships a catalog of fonts: Bitstream Vera (the default) and a core of fifteen more faces
for readable text, monospace, pixel and display uses. A font is asked for by its catalog id, and a
game may add faces of its own.

## The catalog

`src/glitchygames/fonts/catalog.toml` lists every face the engine knows. Each entry records the
face's id (`noto-sans-regular`), family, weight, whether it is italic, its kinds (`readable`,
`monospace`, `pixel`, `display`), the pixel grid of a pixel face, the scripts it covers (ISO 15924
codes such as `Latn`, `Grek`, `Cyrl`), its license (an SPDX identifier, the path of its license
text and any Reserved Font Name) and its files, each with a SHA-256, a size and a source. The
catalog is validated by a strict schema when it loads, and tests check that every file matches
its hash, that every face covers the scripts it declares, and that every license is accepted.

Two rules follow from the Reserved Font Names: such a face is shipped and cached unmodified,
never subset or renamed.

### The core faces

Only Vera ships with the engine (`src/glitchygames/fonts/bitstream_vera/`): the engine package,
the binaries and the browser bundles carry no other font (decision 12 of the fetcher sub-plan,
"we don't want to be in the business of distributing a bunch of fonts"). Every other face below
downloads on demand into the font cache, like any cataloged face, and until it is downloaded its
text draws with Vera through the fallback chain. Each is the family's full, uncut TTF, pinned by
SHA-256 (the owner, 2026-12-08: never a Fontsource subset, which would drop scripts and modify a
Reserved Font Name face): every family from a
commit-pinned `url` source, a file of the family's own repository at a commit (JetBrains Mono at
its v2.304 tag; Noto Sans and Noto Sans Mono from the Noto project's built fonts,
notofonts.github.io; Monogram from its author's GitLab repository), or of google/fonts at a commit
for Press Start 2P, Russo One and Orbitron, whose own repositories have no release of the face,
and for Bungee, whose own repositories commit no font file: google/fonts' copy is Bungee 2.000,
byte for byte its v2.000 release's `Bungee_Basic/Bungee-Regular.ttf` (re-pinned from the 2.001
release zip by the owner, 2026-12-09, so the browser can read it; the glyphs are the same, only
the version in the `head` and `name` tables differs).
Noto Sans, Noto Sans Mono and JetBrains Mono do have releases, but each is one zip far larger
than the face (117 MB, 32 MB and 5.6 MB for faces of 0.8 MB, 0.6 MB and 0.3 MB), so their
five faces come from commit-pinned URLs serving the same file, byte for byte the zip's member
(JetBrains Mono's at its release tag's commit, the Noto faces' from notofonts.github.io). That
is a named exception to the rule that a face with a release uses it, accepted by the owner
(2026-12-08).
Their license texts and notices stay committed under `src/glitchygames/fonts/licenses/<family>/`.

| Kind | Face (ids) | Scripts | License |
| --- | --- | --- | --- |
| readable | Bitstream Vera Sans (`vera`, `verabd`, and two more) | Latin | Bitstream Vera |
| readable | Noto Sans (`noto-sans-regular`, `noto-sans-bold`) | Latin, Greek, Cyrillic, Devanagari | OFL-1.1 |
| readable | Atkinson Hyperlegible Next (`-regular`, `-bold`) | Latin | OFL-1.1 |
| readable | Lexend (`lexend-regular`) | Latin | OFL-1.1, Reserved Font Name "RevReading Lexend" |
| monospace | JetBrains Mono (`-regular`, `-bold`) | Latin, Greek, Cyrillic | OFL-1.1 |
| monospace | Noto Sans Mono (`noto-sans-mono-regular`) | Latin, Greek, Cyrillic | OFL-1.1 |
| pixel | Press Start 2P (`press-start-2p-regular`), 8-pixel grid | Latin, Greek, Cyrillic | OFL-1.1, Reserved Font Name "Press Start 2P" |
| pixel | Monogram (`monogram-regular`), 16-pixel grid | Latin, Greek | CC0-1.0 (stated on the author's page) |
| pixel | Pixelify Sans (`pixelify-sans-regular`) | Latin | OFL-1.1 |
| pixel | Silkscreen (`silkscreen-regular`), 8-pixel grid | Latin | OFL-1.1 |
| display | Bungee | Latin | OFL-1.1 |
| display | Russo One | Latin, Cyrillic | OFL-1.1, Reserved Font Name "Russo" |
| display | Orbitron | Latin | OFL-1.1, with a Reserved Font Name |

The scripts column is what the catalog tool measured in each file's character map, not what a
font's marketing says. Read the exact ids from `catalog.toml`.

The engine's core faces are every face in this table but Vera's: twelve families, 15 faces
(`catalog.CORE_FACE_IDS`, the owner's list): a font cache fill makes them ready beside a game's
declared fonts, and a game's cache clear never removes them. They stay core when they stop being
bundled and download on demand.

## The font cache

A font file is read through a disk cache, `<root>/fonts/<id>/<first 16 hex of SHA-256>.<format>`.
A file is used only when its whole content hashes to the catalog's SHA-256. A cached copy that
differs is replaced from the bundled file; a bundled file that differs is refused
(`CorruptBundledFontError`), since nothing can repair it. Writes go to a temporary file and are
moved into place, so a reader never sees half a file.

A broken engine font never stops a game. When a font's file is refused or cannot be read,
`FontManager` logs one ERROR naming the file and the reason, and draws that font with Vera from
then on (with pygame's own default font if Vera is the one that failed); the broken file is not
read again in that engine context.

`GLITCHYGAMES_FONT_CACHE_ROOT` chooses the cache folder, read at call time:

| Value | Meaning |
| --- | --- |
| unset | The platform cache folder, beside the sound cache |
| a path | That folder |
| empty | No disk cache: the bundled file is read in place (the test harness sets this when the tests' font cache was not filled) |

`GLITCHYGAMES_FONT_CACHE_READ_ONLY_ROOT` names a folder nothing is written under or removed from,
read at call time (unset or empty: none). A root that is that folder, or inside it, is read-only:
a face with a bundled file is read from the package in place, and a face without one from the
root; every store, fill and clear there is refused (`FontCacheReadOnlyError`; the fill and clear
tools exit `OPTIONS_REFUSED`), and the loading screen fetches nothing into it. A root beside it is
written as usual. The test harness sets it to the tests' filled font cache (below).

`GLITCHYGAMES_FONT_DOWNLOADS` is the switch for fetching fonts over the network, read at call time
by `reason_font_downloads_are_off()` (`src/glitchygames/fonts/downloads.py`), the one gate every
download asks:

| Value | Meaning |
| --- | --- |
| unset | The gate goes on: a replay, `--headless` and `--no-font-downloads` each turn downloads off |
| `never` | No download in this process or its children, whatever was asked (the test harness sets this) |
| anything else | Refused (a typo never leaves downloads on): every game exits `OPTIONS_REFUSED` as it starts, whether or not a font is missing, with a message naming the variable and the values it allows; so does `font-cache-fill` |

`--font-downloads` / `--no-font-downloads` (on by default) is the matching option of every game,
in the browser too (see "The browser" below).

### The cache tools

Cache operations are one API, `src/glitchygames/fonts/font_cache.py` (`inventory`, `verify`,
`clear`, `fill`; its docstring is the contract), and the tools only call it
(`src/glitchygames/replay/tools/font_cache_tools.py`). Each is a game flag working on that game's
own faces (its declared fonts and its own catalog's; a fill takes its declared fonts and the core
faces) and a `glitchygames` subcommand that runs each `--game` as a child, or with no game works
on the whole cache:

| Tool | What it does |
| --- | --- |
| `font-cache-list` | One line per cache file (face, format, path, size, whether a catalog pins it; license artifacts apart), then the total |
| `font-cache-verify` | Reads each pinned file whole and names each damaged one and why, removing nothing; exits `UNUSABLE_INPUT` when one is damaged |
| `font-cache-clear` | Removes cache files, never the remembered consent; a game's clear keeps the faces another project game declares and the core faces (it asks each other game, waiting at most the project's `game-timeout-seconds`) |
| `font-cache-fill` | Makes a game's declared fonts and the core faces ready ahead of time, even with `--no-font-downloads`; with no game, the project's games and then every font its goldens and bundled demos record, fallback faces included |
| `font-credits` | Lists each face with its designer and copyright line, and the credit text its license asks to show players |

With `GLITCHYGAMES_FONT_CACHE_ROOT` empty each cache tool exits `OPTIONS_REFUSED`, and so does
`font-cache-fill` with `GLITCHYGAMES_FONT_DOWNLOADS=never` (or a value it refuses), before any game
starts. A fetch-only face is filled only when `--accept-terms FACE_ID` (given once per face) names
it; a face already cached counts as kept. Each font fill could not make ready is named on its own
line, and the fill exits `SERVICE_UNAVAILABLE`.

### The font cache in the tests and CI

Games never use the network in tests. Before the tests, `glitchygames font-cache-fill` fills
the tests' font folder: the project's games' declared fonts, the core faces and every font the
goldens and bundled demos record. It is the only step that uses the network, and it is
idempotent, so a filled folder downloads only what changed.

`GLITCHYGAMES_FILLED_FONT_CACHE_FOLDER` names that folder, for the fill and the test harness
alike. Unset or empty, it is `.cache/font-cache` in the repository (ignored by git); `~` is the
home folder, and a relative path is from the repository. Set it to a folder outside the checkout
that survives runs on a machine that keeps no CircleCI cache, as the Raspberry Pi jobs do
(`~/.cache/glitchygames-filled-font-cache`).

- `nox -s font-cache` runs the fill alone: run it once before a plain `pytest`.
- `nox -s test`, the pre-push gate's `test-random` and `compare-drivers`, `test-markdown` and
  `performance-test` run it first, and so does `test-linux-x11`'s container. A failed fill
  (offline) still runs the tests, then fails the session naming it.
- `replay-metrics`, `measure-staged` (and so `measure-on-raspberry-pi`) and a measuring
  `docs-deploy` run it before measuring, into the root the measurement reads (a replay never
  downloads).
- CircleCI restores the folder, the newest saved one, in every job that runs a session reading
  it (the test jobs and the Markdown checks), fills it as a step of its own (`nox -s
  font-cache`) and saves it right after, before the tests (`restore-font-cache-*`,
  `fill-font-cache-*`, `save-font-cache-*` in `.circleci/continue_config.yml`), so the save
  depends on the fill alone. The save's key is `nox -s font-cache-manifest`'s list of the fill
  tool's version and every file the folder holds, so anything that changes what the fill
  downloads saves a new cache; a failed fill skips the save, so its partial folder is never
  kept. The Raspberry Pi jobs keep no CircleCI cache: their folder is on the host.

The test harness then points `GLITCHYGAMES_FONT_CACHE_ROOT` and
`GLITCHYGAMES_FONT_CACHE_READ_ONLY_ROOT` at the folder, with `GLITCHYGAMES_FONT_DOWNLOADS=never`:
a cached face resolves from it, no test can write it (a test that stores a font uses a root in
its own `tmp_path`), and no test can download. Without the folder the root is empty, and a test
needing a downloaded face (the `filled_font_cache` fixture) fails naming `font-cache-fill`. The
rules are `tests/filled_font_cache.py`'s docstring. The sound cache's disk layer is the
counterpart: the harness turns it off, and a test wanting it uses `disk_sound_cache`
([Sound](../../architecture/sound.md)).

## The loading screen

Before a game is built, the wrapper (`GameHost.prepare_fonts`, `src/glitchygames/host.py`) makes
the fonts it declares ready: `Scene.FONTS` and a `--font-name` that is a catalog id. The loader is
`src/glitchygames/fonts/loader.py`, whose docstring is the contract; the screen is
`src/glitchygames/fonts/loading_screen.py`.

- **Nothing missing, nothing shown.** A game whose declared fonts are all cached or bundled starts
  at once: no screen, no event pumped. Every game declaring none is such a game (Vera is bundled).
- **Missing fonts are fetched on a loading screen.** One line, "Loading fonts: 2 of 5, 41 KB of
  120 KB", on a plain background drawn with Vera, with a note while the server has sent nothing.
  Each loader frame pumps the events, gives the downloads a few milliseconds and draws; it ends when
  every download is stored or failed. Esc cancels the downloads (nothing unfinished is stored);
  closing the window ends the run, as it always does.
- **A fetch-only face asks first.** A face whose license forbids our redistributing it is
  downloaded only after the player says yes, on a prompt naming the face and describing it as the
  browser's prompt does (its description, scripts, designer and copyright line), then the site it
  comes from, its license and the page stating it: "Download it" (D), "Plain font" (P), or the
  plain font and don't ask again (A). The choices are buttons along the bottom, laid out as the
  browser's prompt; in a window too small for the text it is paged (Next, Previous: N and B), and
  the two lasting answers are offered only on the last page. No answer shares a key with a page
  turn, and a press after a page turn in the same frame is ignored, so paging never answers. For
  half a second after a page turn (timed, whatever the frame rate) a click answers nothing, on
  both prompts: Next's spot on the page before the last is an answer's on the last, so a
  double-click on Next never lands on Download. The "don't ask again" answer is kept in `fonts/font-consent.toml` under the font cache root, never
  in the package; a damaged or unwritable file only means the player is asked again (with a
  warning in the log), never a failed start. A declined face is drawn by the fallback font whatever `--missing-fonts` says. Nothing is asked,
  and nothing fetch-only fetched, with `--headless`, on the dummy driver, with downloads off or in
  a replay.
- **A font still missing is an error unless the player overrides it.** `--missing-fonts error`
  (the default) stops the game before its first frame: the screen names each font, why, and the
  fixes (connect and launch again, `<game> --font-cache-fill`, `<game> --missing-fonts
  fallback`) until a press dismisses it, or, where no one can answer, the log and standard error
  say it; the game exits with `ExitCode.SERVICE_UNAVAILABLE`, so CI fails.
  `--missing-fonts fallback` starts the game, and the fallback chain (below) draws each missing
  font, with one warning per font naming it, why it is missing and the face drawn in its place.
  The next launch tries again.
- **It is presentation.** It runs before the game is built and before a requested recording
  starts, never in a replay, so a recording made after a loading screen is the same as one made
  with every font cached.
- **A replay never downloads.** A recording names each declared font as it resolved at the
  game's start (its file's SHA-256, or the fallback face that drew it), and its replay draws
  exactly that, whatever the font cache holds now; a recorded file not on disk refuses the replay
  (`ExitCode.UNUSABLE_INPUT`), naming the font and the fix: `font-cache-fill`, or a rebaseline
  when no catalog lists the recorded file any more (a rebaseline draws it with today's file; a
  listed file not on disk refuses the rebaseline too)
  ([gameplay replay](../../architecture/gameplay_replay.md#replay-replay-trace-path)).
- **The browser** runs the same loader one awaited tick per frame (`prepare_fonts_async`), and
  downloads its fonts too (the loader's rule 7). A page has no command line, so when a declared
  font is missing the player chooses first: the screen describes each font (its family, a
  one-line description, the scripts it covers, its designer and copyright line, its license by
  name, for a fetch-only face where its terms are (the license page the catalog names, in the
  same words as the desktop's consent prompt: "Read the terms: ADDRESS", or that the license text
  comes with the game), its size and the host it comes from; the desktop's consent prompt for a
  fetch-only face gives the same description, from the same function, then its site, license
  and license page) and offers **Download** and **Play without**.
  Download runs the session and then decision 15 with `--missing-fonts error`; Play without
  opens no connection and starts the game with substitute fonts. That answer is not remembered:
  the next visit asks again, and once the fonts are stored nothing is missing and nothing is
  asked. If a download fails, the error screen names each font and why and offers **Play with
  substitute fonts**: only that button (or S) answers it, so a missed click never ends the
  game. This one prompt is also the player's yes for a fetch-only face. Both screens fit any
  window: the title is at the top and the note just above the buttons. The prompt never hides
  what the player agrees to: the list shows each font in full when that fits, else one line for
  each face that needs no yes (its family, size, host and license name) with each fetch-only
  face still in full, else that list on pages turned by **Next** and **Previous** (N and B),
  with **Download** offered only on the last page and **Play without** on every page. A report
  too long for its space ends by saying the whole report is in the log (the browser's
  console).
  - **Storage.** The page mounts the font cache root on IndexedDB before the game starts
    (`browser/browser_storage.py` `mount_engine_caches`; it is the sound cache's folder,
    `~/.cache/glitchygames`, so one mount holds both), loads what earlier visits stored and
    writes each stored font back (`font_cache.observe_font_writes`, through `flush_soon`), so a
    font is downloaded once, not per visit.
  - **No thread.** httpx2 sends through the page's fetch (`httpx2-jsfetch`, which httpx2 picks
    under Emscripten), which looks hosts up itself; the session makes no executor there and
    runs only on the running loop.
  - **Nothing fetched when the page loads.** The page installs no part of the download client
    when it loads. The bundle carries httpx2's, httpx2-jsfetch's and idna's wheels in `wheels/`
    (`uv.lock`'s own wheels, fetched once when the bundle is built and checked against
    `uv.lock`'s hashes: `scripts/build_browser_bundle.py`), and the page installs them with
    micropip, from its own origin, only after the player presses Download
    (`browser/browser_font_client.py`, `src/glitchygames/fonts/download_client.py`). Play
    without, a game whose fonts are all stored, a game declaring none and `--no-font-downloads`
    install nothing, and httpx2 is imported only once a session is made (a test follows the imports that
    run as the loader, its screens and the engine load). If the client cannot be installed,
    that is the reason each font is missing, and the error screen offers substitute fonts.
  - **Cross-site reads.** A host must let the page read its answer
    (`Access-Control-Allow-Origin`). Measured 2026-12-08: jsDelivr (Fontsource) and
    raw.githubusercontent.com allow it; GitHub's release downloads (github.com) and GitLab's raw
    files do not, so in the browser those sources are skipped with that reason
    (`browser_hosts.BROWSER_UNREADABLE_HOSTS`) and the next source is tried. Monogram
    (GitLab) cannot be downloaded in the browser today: the prompt says so for such a face,
    with the reason, and leaves it out of the total size. Every host a
    committed catalog downloads from must be one measured readable or unreadable
    (`tests/test_font_catalog_browser_hosts.py`); measure a new host in a real browser first.
  - **Formats.** The browser plans TTF, never WOFF2 (`resolver.preferred_formats`: no front end
    prefers WOFF2 today, and the browser's FreeType has no brotli to read it).
  - **Gamepads.** A mapped gamepad answers every font screen, in the browser and on the
    desktop: A or Start says yes (Download, Download it, Play with substitute fonts), B or Back
    no (Play without, Plain font), Y is "don't ask again" (the desktop's consent prompt), and
    the shoulders or the d-pad's left and right turn the pages; any button dismisses the
    desktop's report and skips the CRT power-on. A live run opens its joysticks and game
    controllers before the power-on and the font step
    (`GameEngine.open_input_devices_before_the_game`), and the game is built with those same
    devices; a pad plugged in or pulled out meanwhile is followed. A recording holds the same
    device records either way (they go into its header as it starts, after the game is built),
    so replays are unchanged; a recorded run (`--record-trace`) in which a device came or went
    before the build opens its devices again at the build, so its header holds the devices the
    game was built with and its replay opens the same ones. A joystick SDL has no mapping for,
    or any pad under `--input-mode joystick`, does not answer these screens (a to-do in
    plans/future-work.md).

## Hosts, privacy and the one no-session decision

A live game that has to download a font contacts the host named by that font's catalog source,
and no other. The hosts today, by source kind:

| Source kind | Host contacted | Used by |
| --- | --- | --- |
| `url` | `raw.githubusercontent.com` (a file of the family's repository, or of google/fonts, at a commit) | every core face but Monogram |
| `url` | `gitlab.com` (raw file at a commit) | Monogram |
| `fontsource` | `cdn.jsdelivr.net` | the engine's four Noto script faces (Arabic, Hebrew, Devanagari, Thai) and Brave Adventurer's Tiny5 (its own catalog) |

The host sees the player's network address and which file was asked for; the request carries no key, identifier or cookie of ours (the client's own
User-Agent aside), and nothing is sent to a host the catalog does not name.
`--no-font-downloads`, `--headless`, a replay and `GLITCHYGAMES_FONT_DOWNLOADS=never` each open no
connection at all (the gate above). In the browser nothing is contacted when the page loads: the
download client's wheels come from the bundle itself, and the player's own Download starts the
first request.

Only `src/glitchygames/fonts/fetch.py` opens a connection for fonts. Whether a start gets a
download session at all is one decision, `reason_there_is_no_session()`
(`src/glitchygames/fonts/downloads.py`, which imports no httpx2): it answers nothing missing,
downloads off, or a cache that cannot store, and both the loader and the session module ask it,
so a start that needs no download never loads the client (the browser page has no httpx2 until
the player says yes). Whether code runs in the browser is asked of
`glitchygames.browser_platform.in_browser()`, never of a copy of `'emscripten'`.

On the desktop, host-name lookup runs on asyncio's executor thread, because the system's lookup
blocks; it touches no game state and closing the session releases it without waiting. That is the
only thread the font download uses, and the browser has none (its page's fetch looks hosts up). A
lookup that hangs can still delay the exit of a command-line tool that downloaded fonts (a
to-do in plans/future-work.md).

### Open questions (the owner's calls)

These are recorded here as open; nothing in the engine depends on the answers yet.

- A second, browser-readable source for Monogram: GitLab refuses cross-site reads, so it is
  unavailable in the browser (the prompt says so, with the reason). Monogram's author keeps it
  on GitLab only; the copies on GitHub are other people's game projects, none of them byte for
  byte the pin (looked up 2026-12-08). Bungee had the same question until the owner re-pinned
  it to 2.000 from google/fonts (2026-12-09, above).

## The fallback chain

A catalog font whose face is not on disk (not downloaded yet, or missing a license file it
requires) is drawn by another face, chosen by `src/glitchygames/fonts/fallback.py` (its docstring
is the contract) from the missing face's role and scripts. The role is the face's first kind in
the order pixel, monospace, display, readable. The first answer wins:

1. The role's core face, when it is on disk and covers every script the face declares: Noto
   Sans (Noto Sans Bold for a face of weight 700), Noto Sans Mono, Press Start 2P, or Russo One.
   A display face falls to Noto Sans for a script Russo One lacks.
2. A readable face of the game's catalog or the engine's that is on disk and covers those
   scripts, the one covering the most scripts first.
3. Unifont, when it is on disk (it arrives with the script fonts; until then this step passes).
4. Vera, the one font every build carries; pygame's own font if Vera's file is damaged, as a
   broken font file never stops a game.

A face of another game's catalog never answers. A game font that reuses an engine font's id and
cannot be used is drawn with the engine's face of that id instead. Each answer is kept for the
life of the game, and logged once at WARNING, saying why the face is missing (an ERROR when Vera
is damaged too).

## A game's own fonts

A game may ship fonts in its package. List them in `<game package>/fonts/catalog.toml`, which has
the engine catalog's layout; paths are relative to that file's folder:

```toml
[[font]]
id = "my-game-title"
family = "My Game Title"
weight = 400
italic = false
kinds = ["display"]
scripts = ["Latn"]

[font.license]
spdx = "OFL-1.1"
text = "OFL.txt"

[[font.required_artifacts]]
kind = "license-text"
origin = "OFL.txt"
sha256 = "<64 hex characters>"
bytes = 4400
shown_to_players = false

[[font.required_artifacts]]
kind = "copyright"
origin = "OFL.txt"
sha256 = "<64 hex characters>"
bytes = 4400
shown_to_players = false

[[font.files]]
format = "ttf"
sha256 = "<64 hex characters>"
bytes = 21044

[[font.files.sources]]
kind = "bundled"
path = "MyGameTitle-Regular.ttf"
```

An entry need not ship its file: like the engine's, a game's entry may name only remote sources
(a Fontsource file, a GitHub release asset, a plain URL), pinned by SHA-256. The engine then downloads it on
the game's first launch, on the loading screen, verifies it and keeps it in the font cache, and
`font-cache-fill` and the tests' filled font cache include it (it is a declared font). Brave
Adventurer's Tiny5 is such an entry ([Brave Adventurer](../../games/brave_adventurer.md#font)).
Its license artifacts are still committed beside the catalog, so the license check runs offline.

Each entry records `required_artifacts`: what its license requires beyond the file (the license
text, a copyright notice, an attribution line, a NOTICE, AUTHORS or FONTLOG file), each pinned by
SHA-256. An `origin` is a path beside the catalog (committed, checked offline by the license check)
or an `https` URL (fetched into `<font cache>/fonts/<id>/artifacts/` and verified like the font).
`LICENSE_REQUIREMENTS` in `fonts/font_licenses.py` lists the kinds each license needs (OFL-1.1:
license text and copyright; CC-BY-4.0: license text and attribution; CC0-1.0: the text); an
artifact with `shown_to_players` is reachable through `font_credits` in `fonts/credits.py`.

The catalog is read from the top-level package of the scene class the engine is given. A game
spread over several packages (Brave Adventurer: a launcher, two editions and a shared core, each
its own package) names the package holding its catalog once, on each class an entry hands the
engine, so every entry and every replay reads the same file:

```python
class MyGameScene(Scene):
    FONT_CATALOG_PACKAGE = 'my_game_core'
```

`None`, the default, keeps the class's own top-level package, so a game in one package needs
nothing. The named package is checked at start (`resolver.declared_font_ids`): a name that is not
one identifier (a dotted module name such as `my_game_core.fonts`), a package that cannot be
imported, one that holds no `fonts/catalog.toml`, or the engine's own (its catalog is never a
game's) stops the start with `GameFontCatalogError`, naming the class and the package. The
package is also what scopes the game's resolved fonts and font cache keys, so two games keep
apart as long as each names its own.

The game is the one the running engine was given (`GameEngine(game=...)`), so a font made in a
scene's `setup()`, or drawn while the engine's pause or game-over screen is up, still comes from
the game's catalog. A game's own code may name its catalog's package itself, and should when it
asks for a face only its catalog holds: `FontManager.text_font(font_config={'font_name': ...,
'font_size': ..., 'game_package': 'my_game_core'})` (and `bundled_font_path(font_name=...,
game_package=...)`). Then a scene built with no engine running (a test, a thumbnail or
screenshot tool) draws the game's face too; without it such a scene finds no game catalog, and
a name only that catalog holds is looked up as a system font (pygame's default draws it, with a
warning). A name is looked up in the game's catalog first, then in the engine's. If a
game's entry fails (a hash mismatch, no usable file, a license file missing), one warning names
the game package, the font id and the reason, and the engine's face of that id answers (or the
fallback chain's face, when the engine has none). A game catalog that cannot be read (not valid
TOML, or not readable) gets one warning of its own per run, naming `<package>/fonts/catalog.toml`
and why; every name is then looked up in the engine's catalog alone, noted only at INFO, and a
name only the game's catalog held is drawn as a system font. Most games ship no fonts and have no
such file. Use the catalog tool below to write the entries instead of editing the
file by hand.

## The engine screens' font

The engine's own screens draw a game's text too: the pause screen's `PAUSED` and the game-over
screen's lines. A game names the font they use once, on the scene class it gives the engine:

```python
class MyGameScene(Scene):
    FONTS = ('press-start-2p-regular',)
    SCREEN_FONT = 'press-start-2p-regular'
```

`SCREEN_FONT` is a catalog id (the game's catalog, then the engine's), declared like `FONTS`: the
loading screen makes it ready, a recording pins it and `font-credits` lists it; an id no catalog
holds is refused at start, naming the class. `None`, the default, keeps the engine's current font
(bold Vera, or the face `--font-name` picks), so a game that names none draws exactly as before.
`font_manager.screen_font` gives it to the screens: the named face as it is (never emboldened),
at the screen's size scaled by `--font-size`, and for a pixel face rounded to the nearest
multiple of its grid (ties up, never under one cell), so its glyphs stay whole pixels at about the
size the screen meant: Press Start 2P draws the pause screen's 45 at 48 and the game-over
screen's 30, 19 and 14 at 32, 16 and 16. The watched replay's start
screen, a `MessageScreen` too, follows it. A game whose launcher is a separate scene (Brave
Adventurer's title screen) names it on that class, the one the engine is given.

## Asking for a font

`--font-name` accepts any catalog id, in any case:

```sh
uv run python -m <game module> --font-name noto-sans-regular
```

`FontManager` resolves the name through the resolver (the game's catalog, then the engine's) and
remembers the answer for the rest of the engine context, so the resolver runs once per name.
`bundled_font_path(font_name=...)` returns the verified path (Vera's, or pygame's default font's,
in place of a broken file), or None for a name no catalog has.

## Scripts and shaping

`glitchygames.fonts.scripts` knows seven scripts by their ISO 15924 codes: `Latn`, `Grek`, `Cyrl`,
`Arab`, `Hebr`, `Deva` and `Thai` (Arabic and Hebrew include their presentation forms, Arabic also
Arabic Extended-A). `scripts_in_text(text=...)` lists the scripts a line holds, in order of first
appearance (digits, spaces and punctuation belong to none); it searches one compiled pattern per
script, built from `SCRIPT_RANGES` by `character_ranges`, as every other script pattern is. `SHAPED_SCRIPTS`
(Arabic, Devanagari, Thai) are the scripts whose letters join, reorder or stack, and
`RIGHT_TO_LEFT_SCRIPTS` (Arabic, Hebrew) are written right to left.

A line holding any such script is drawn by `glitchygames.fonts.shaping` with `pygame.font`
(HarfBuzz, through `set_script` and `set_direction`), because `pygame.freetype` does not shape.
`render_shaped_line` returns a `ShapedLine`: the surface and its baseline row.
Every text site asks first: `TextFont.render` (so `render_line` and `TextLine`), `render_label`
(and so `TextSprite`) and the multi-line text box. `needs_shaping(text=...)` is False for any other
line and on a build that cannot shape; such a line, Arabic included, draws through the site's own
render, unjoined, without an error. The shaped fonts are cached per engine context, keyed on the
font file, the point size, the script and the direction, so a game's own font never reaches another
game.

- **Direction runs.** `line_runs(text=...)` cuts a line into runs, each shaped in its own script
  and direction and laid side by side. A line is right to left when every letter is from a
  right-to-left script, else left to right. In a left-to-right line, right-to-left letters and the
  spaces, digits and punctuation between them form one right-to-left run, so `Hi سلام عليكم!` keeps
  its Latin in reading order and its two Arabic words joined, right to left, in order. Inside a
  right-to-left run or line, each number is a left-to-right run, so `سلام ٤٥٦` reads ٤٥٦. Full
  bidi (embedding levels, nesting, mirrored brackets) is sub-plan 6 of the font library; the
  module's docstring lists where the simple rule differs from it.
- **One script per run.** When a run holds several shaping scripts, the first one found is given
  to `set_script`.
- **A face without the script** (Vera asked for Arabic) draws what it has, boxes, with no error and
  no log line.

### The capability probe

`glitchygames.fonts.capabilities.front_end_capabilities()` probes the running pygame build once per
process and returns a frozen `FrontEndCapabilities`: `shapes_text` (an Arabic word renders
narrower with `set_script('Arab')` and right-to-left direction than without). Any error while
probing, including `TypeError` and `ValueError`, means False. A missing probe file is a packaging
defect and propagates.

There is no WOFF2 probe (the owner, 2026-12-09, #346). It opened a bundled WOFF2 file with
`pygame.font.Font` and `pygame.freetype.Font`, and on CircleCI's Windows machines (Python 3.15.2)
the `pygame.freetype.Font` call crashed the interpreter ("Fatal Python error: pygame_parachute:
Segmentation Fault"), in `glitchygames font-cache-fill` and in every test worker. A crash is not
an exception, so no `except` could turn it into "WOFF2 does not load". Why FreeType crashes there
is unverified. Cataloging WOFF2 is a follow-up (plans/future-work.md) that brings back a
crash-safe probe: on the desktop it runs in a child process, where a crash means "no WOFF2"; the
browser has no processes, so there it runs in the page.

The probe's file is listed in the probe's own catalog,
`src/glitchygames/fonts/probe/catalog.toml` (`probe-ttf`), not in the engine
catalog: nobody selects the probe, and the engine catalog rejects an entry declaring no scripts.
The probe catalog is still checked for hashes, sizes and licenses, and the file for a glyph of
every character of the probe word (`PROBE_TEXT`). The probe font, family "GlitchyGames Probe",
is cut from Noto Sans Arabic to the letters of the probe word (OFL-1.1, no Reserved Font Name, so
subsetting is allowed); its license text is `probe/OFL.txt`.

The resolver does not read the probe: `preferred_formats()` is `ttf, otf, woff` on every front
end, so WOFF2 is never chosen, even for an entry that lists one first.

### Text box spacing

A multi-line text box spaces its lines so no glyph reaches into the next line. Its font's ink
extent now covers the Arabic, Hebrew, Devanagari and Thai ranges as well. A face holding glyphs
of a shaping script gets the larger of its own extent and the extent of the `pygame.font` font that
draws its shaped lines, decided once per face so the line height never changes while text is typed.
The Arabic and Hebrew presentation forms are detected as their scripts but not measured: shaping
draws the font's own glyphs, and the forms' ink equals the base letters' on every shipped face.

Measuring renders every measured glyph (about 34 ms for Noto Sans at 14 pt in `pygame.freetype`), so
each engine context keeps one measurement per font file, size, style and font system
(`INK_EXTENTS_SLOT`, keyed by `ink_extent_key`): every text box and later scene in the same font
reuses it. A font with no known file (pygame's default font, a system font found by name) is
measured each time, uncached.

Noto Sans holds the Devanagari block, so its text-box lines grow even for Latin text
(the owner accepted this, 2026-12-05):

| Noto Sans size | Rise / drop before | Rise / drop now |
| --- | --- | --- |
| 14 pt | 17 / 5 | 16 / 7 |
| 24 pt | 26 / 6 | 26 / 10 |

The 14 pt rise was 17 with the Google Fonts copy the engine once bundled; the full upstream
build it downloads now (Noto Sans v2.015) rises 16.

Faces with none of the shaping scripts (Vera, a Latin pixel face) keep their extents.

### Text box selection

A multi-line text box fills its selected text with its focused border's color, under the text, one
rectangle for each line shown that holds selected text. The rectangle runs over the characters'
advances (the same measurements the click uses), so a wide character gets a wide rectangle. A
line drawn by the shaping helper has no measured character places, so any selected part of it
fills the whole drawn line, from its left margin to the end of the width the helper drew. The
line break after a selected line (a typed newline, or a space where the text wraps) adds a space's
width, so a selected empty line shows too. Cut and copy with nothing selected take all the text.

### Known limits

Measuring (`size()`, wrapping, cursor positions, fitted layouts) is still unshaped; for every
shipped face the shaped line is never wider, so there is only slack, never clipping. Shaped lines
lose synthetic bold and italic and use `FontManager.antialias()`. A system font found by name with
no file shapes in pygame's default face. Devanagari at 14 pt may lose a row or two at the top, and
a combining-mark cluster a Latin face lacks can reach the next line. The full list is in
`plans/future-work.md`, "The font library".

## The catalog tool

`scripts/font_catalog.py` is a development tool that writes catalog entries (through tomlkit, so
comments survive). It hashes the file, measures its size and the scripts its character map covers,
validates the entry through the catalog models, refuses an id that already exists and reloads the
catalog to prove it still parses. A local file is measured with `--font-path`:

```sh
uv run python -m scripts.font_catalog add --help
uv run python -m scripts.font_catalog add \
    --font-path NotoSans-Regular.ttf --id noto-sans-regular --family "Noto Sans" \
    --description "A plain, even sans-serif ..." \
    --kind readable --spdx OFL-1.1 --license-text licenses/noto-sans/OFL.txt \
    --bundled NotoSans-Regular.ttf
```

With `--fetch` the tool downloads the file instead, from every remote source given (through
`glitchygames.fonts.fetch`, into a new empty temporary folder), refuses sources that give
different bytes, and measures the download; a remote-only entry needs no `--bundled`. The four Noto
script faces were added this way:

```sh
uv run python -m scripts.font_catalog add --fetch \
    --id noto-sans-hebrew-regular --family "Noto Sans Hebrew" \
    --description "A plain, unmodulated Hebrew sans-serif ..." \
    --kind readable --spdx OFL-1.1 --fontsource noto-sans-hebrew:5.3.0:hebrew:400:normal
```

The sources: `--bundled PATH`, `--fontsource ID:VERSION:SUBSET:WEIGHT:STYLE`,
`--github REPOSITORY:TAG:ASSET` and `--github-zip REPOSITORY:TAG:ASSET:MEMBER` (a release archive
and the font's path inside it; its `asset_sha256` and `asset_bytes` are measured from the download,
so it needs `--fetch`) and `--url URL` (an https URL that is the font file itself: for a face no
release carries, a file of the family's repository at a commit,
`https://raw.githubusercontent.com/<owner>/<name>/<commit>/<path>`, so the URL never changes what
it serves; the catalog refuses a URL with user info, a query or a fragment, and a test holds every
core face's URL to a full 40-character commit SHA, never a branch or a tag). `--format` names the downloaded file's format (default: a release asset's, member's or
URL's suffix, else `ttf`).

**License artifacts.** `add` gathers what the license requires (`LICENSE_REQUIREMENTS`) and refuses
an entry that lacks one, naming the kind and the option that supplies it:

- `--artifact KIND=URL` (repeatable, with `--fetch`) downloads that artifact;
- `--license-text PATH` names a license text already beside the catalog;
- with `--fetch`, the font's repository is searched for the license text, NOTICE, AUTHORS and
  FONTLOG files: a Fontsource source's npm package on jsDelivr
  (`cdn.jsdelivr.net/npm/@fontsource/<id>@<version>/`), a GitHub source's repository at its tag
  (`raw.githubusercontent.com/<owner>/<name>/<tag>/`), a `--url` repository file's own folder at
  its commit (never the repository's root, which in google/fonts holds that project's AUTHORS);
- the copyright notice is the license text when its copyright line names a Reserved Font Name
  (a font's name-table line may drop that sentence, as Lexend's does), else the font's own
  name-table copyright line, written as `COPYRIGHT.txt`, else the license text when it carries a
  copyright line.

`--replace` re-derives an entry the catalog already has and writes it in that entry's place,
every other entry and comment kept; an artifact file only the replaced entry pinned is removed.

Downloaded artifacts are pinned (SHA-256 and size) and committed under
`licenses/<family-slug>/` beside the catalog, so a face's license can be shown offline; a file
already there with other bytes is refused, never overwritten. `--shown-to-players` marks the credit
artifacts (copyright, attribution) as shown to players.

Git keeps every pinned license text and notice byte for byte: `.gitattributes` marks them `-text`
(the engine's `bitstream_vera/` and `probe/` texts, the test fixtures', and any
`fonts/licenses/` folder, where the core faces' texts are), so no checkout rewrites their line ends and changes their hashes.
`tests/test_pinned_font_licenses_attributes.py` fails on a pinned path left unmarked, and on a
pinned file whose bytes in git are not the pinned ones. A license beside a catalog in a new place
needs its pattern there.

**Designer and description.** Every entry has a `designer` and a `description`, each one line of
plain text, which the download prompt shows. The designer is the people the font's own designer
record names (name table ID 9), never the copyright holder; a file without one (Vera, Fontsource's
subsets) needs `--designer`, the people its README names, which also overrides the record. The
copyright holder, shown to players beside the designer, is read from the family's pinned
`copyright` artifact, never copied into the catalog; every engine family has one (a Reserved Font Name family's, Lexend, Press Start 2P, Russo One and
Orbitron, is its license text, whose copyright line names the reserved name; each other core
family's is its font's name-table line, `licenses/<family>/COPYRIGHT.txt`, Monogram's too, CC0
needing none).
`--description` is required, written for a player deciding whether to
download the face: its look, its character and what it suits. `describe` sets both on existing
entries from a TOML file of `[faces.<id>]` tables (each a `description` and, optionally, a
`designer`, which a face without a bundled file or a designer record needs):

```sh
uv run python -m scripts.font_catalog describe --descriptions FILE [--catalog PATH]
```

`--catalog` points it at a game's catalog instead of the engine's. `--review TEXT` records the
owner's review of a restricted license (stored as the entry's `[font.license] review`), since a
restricted license is flagged for the owner and the catalog is written only by this tool. The tool
exits with `ExitCode.SUCCESS`; `ExitCode.UNUSABLE_INPUT` with a one-line message when it refuses
the entry; `ExitCode.SERVICE_UNAVAILABLE` when a download cannot happen or fails.

`refresh-scripts` sets existing entries' `scripts` to what their bundled files cover now, for
example after a new script joins the coverage check (`SCRIPT_CHARACTERS`) and a face turns out to
have it. It prints one line per changed entry and rewrites nothing when every entry is current.
An entry with no bundled file is left as written. `--id ID` refreshes one entry, and `--catalog`
works as it does for `add`. The catalog tests require every bundled entry's declared scripts to
equal what its files cover.

```sh
uv run python -m scripts.font_catalog refresh-scripts [--catalog PATH] [--id ID]
```

### Checking the remote sources

`nox -s font-sources` (`scripts/check_font_sources.py`) fetches every remote source of every font
catalog under `src/`, each on its own, and every license artifact with a URL origin, and compares
the bytes with the catalog's pin: one line per source, then a count; it fails when any differs. It
is a development check, run by hand after a catalog's sources change, and is in neither the
pre-push gate nor CI, which never use the network. The accepted-license check
(`ACCEPTED_FONT_LICENSES`, `license_problems`) runs in the catalog tests, not in the tool.

## API reference

::: glitchygames.fonts
    options:
      heading_level: 3
      inherited_members: true
      show_submodules: true
