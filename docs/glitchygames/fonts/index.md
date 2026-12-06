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

Every face is bundled under `src/glitchygames/fonts/core/<family>/` with its license text. Vera
lives in `src/glitchygames/fonts/bitstream_vera/`.

| Kind | Face (ids) | Scripts | License |
| --- | --- | --- | --- |
| readable | Bitstream Vera Sans (`vera`, `verabd`, and two more) | Latin | Bitstream Vera |
| readable | Noto Sans (`noto-sans-regular`, `noto-sans-bold`) | Latin, Greek, Cyrillic | OFL-1.1 |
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
| empty | No disk cache: the bundled file is read in place (the test harness sets this) |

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

[[font.files]]
format = "ttf"
sha256 = "<64 hex characters>"
bytes = 21044

[[font.files.sources]]
kind = "bundled"
path = "MyGameTitle-Regular.ttf"
```

The game is the one the running engine was given (`GameEngine(game=...)`), so a font made in a
scene's `setup()`, or drawn while the engine's pause or game-over screen is up, still comes from
the game's catalog. A name is looked up in the game's catalog first, then in the engine's. If a game's entry fails
(an unreadable catalog, a hash mismatch, no usable file), one warning names the game package,
the font id and the reason, and the engine's face of that id answers. Most games ship no fonts
and have no such file. Use the catalog tool below to write the entries instead of editing the
file by hand.

## Asking for a font

`--font-name` accepts any catalog id, in any case:

```sh
uv run python -m <game module> --font-name noto-sans-regular
```

`FontManager` resolves the name through the resolver (the game's catalog, then the engine's) and
remembers the answer for the rest of the engine context, so the resolver runs once per name.
`bundled_font_path(font_name=...)` returns the verified path (Vera's, or pygame's default font's,
in place of a broken file), or None for a name no catalog has.

## The catalog tool

`scripts/font_catalog.py` is a development tool that writes catalog entries (through tomlkit, so
comments survive). It hashes the file, measures its size and the scripts its character map covers,
validates the entry through the catalog models, refuses an id that already exists and reloads the
catalog to prove it still parses:

```sh
uv run python -m scripts.font_catalog add --help
uv run python -m scripts.font_catalog add \
    --font-path NotoSans-Regular.ttf --id noto-sans-regular --family "Noto Sans" \
    --kind readable --spdx OFL-1.1 --license-text core/noto-sans/OFL.txt \
    --bundled core/noto-sans/NotoSans-Regular.ttf
```

`--catalog` points it at a game's catalog instead of the engine's. `--review TEXT` records the
owner's review of a restricted license (stored as the entry's `[font.license] review`), since a
restricted license is flagged for the owner and the catalog is written only by this tool. The tool
exits with `ExitCode.SUCCESS`, or `ExitCode.UNUSABLE_INPUT` with a one-line message when it
refuses the entry.

`refresh-scripts` sets existing entries' `scripts` to what their bundled files cover now, for
example after a new script joins the coverage check (`SCRIPT_CHARACTERS`) and a face turns out to
have it. It prints one line per changed entry and rewrites nothing when every entry is current.
An entry with no bundled file is left as written. `--id ID` refreshes one entry, and `--catalog`
works as it does for `add`. The catalog tests require every bundled entry's declared scripts to
equal what its files cover.

```sh
uv run python -m scripts.font_catalog refresh-scripts [--catalog PATH] [--id ID]
```

Tests and CI never use the
network. The accepted-license check (`ACCEPTED_FONT_LICENSES`, `license_problems`) runs in the
catalog tests, not in the tool.

## API reference

::: glitchygames.fonts
    options:
      heading_level: 3
      inherited_members: true
      show_submodules: true
