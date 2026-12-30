# Sprite cache

Compiled sprites are shared in memory (`ENGINE_SPRITE_CACHE`,
`src/glitchygames/sprites/compiled_sprites.py`): the first load of a sprite file's text builds its
frames and every later load of that text shares them. The disk layer keeps that compile in a file
too, so a launch after the first can skip the TOML parse and most of the frame building. The
design is in
[the persistent sprite compile cache plan](https://github.com/terrysimons/glitchygames/blob/main/plans/2026-12-28-persistent-sprite-compile-cache.md);
it is the sound cache's model ([Sound](sound.md)), and shares its code.

!!! note "Built so far: the layer, its file format, the load, the inventory, the tools and the browser mount (build steps 2, 3, 5 and 6)"
    `AnimatedSprite.load_text` consults the disk layer between the memory cache and the compile,
    and the loading card's `compile_file_in_slices` does too; the cache's operations are one API
    and five tools (below). The browser mount is built too, but the page runs with the cache off
    ([In the browser](#in-the-browser)). Not built yet: the measurement of whether storing
    surfaces reads faster (the plan's step 4).

## Turning it on and off

`--sprite-cache {ram,disk}` (default `disk`; no `none`: the memory layer is how sprites share
their frames, so it is never optional). `ram` never reads or writes a file. The root is the
environment variable below, so golden replays and demos run as child processes inherit it; the
test harness sets it empty (no disk layer, as for sounds), and a test wanting the disk asks for
the `disk_sprite_cache` fixture (`tests/disk_sprite_cache.py`), which points the root at a fresh
folder and fails the test if nothing was written or read there. The option is replay-local
([Gameplay replay](gameplay_replay.md)): a recording replays under either mode with the same
frames.

## What a load does

On a miss in the memory cache, a load asks the layers for the text's compile; a hit goes to the
memory cache like a compile (`ENGINE_SPRITE_CACHE.keep`), so sprites loaded from it share frames
and copy on first read exactly as before. On a miss in both, the loader compiles as it always did,
the memory cache keeps the compile, and the compile is stored: under the file's write lock, and
only if no other process wrote it while this one compiled.

Which layers a load uses (`current_layers`, read at the call, never at import): none when the root
is empty or `--sprite-cache` is `ram`; else the running game's folder, named by the scene class's
top-level package as the sound cache's is (`no-game` when no game is running: a tool, a script, a
test), and the engine's. They are made once per root and game in the engine context's own slot
(`'glitchygames.sprites.disk_cache.layers'`), so two games in one process, an Arcade's tiles, each
write only under their own folder, and pruned to their limits as they are made. A game whose name
the cache refuses (`engine`) runs as `ram`, said once.

A class that overrides a step of the loader keeps today's behavior, memory cache only
(`class_may_use_the_disk`: it is in the key, but its steps may do anything). The steps are the
methods the compile runs, listed once in `LOADER_STEPS`; a test follows every `self.<name>` call
from the compile and fails when the list and the loader differ, so a new step cannot be missed.

The loading card's slices (`compile_file_in_slices`) read first too, and a compile that took
slices is stored when the last one ends. A file read from disk yields the slices a compile yields:
the file holds each slice's cost (`slice_costs`), so the card, which counts work in pieces and
never in time, takes the same ticks cold and warm. Without that a warm launch's card would finish
early and start building the next stage's sprites sooner, and what a recording holds could depend
on the cache (the replay test caught exactly this). The read's work is spread over those slices
as a compile's is (`DiskSpriteCache.read_in_slices`): the file is checked and cut into frame rows
before the first slice, then each slice builds one more frame. A read that did it all in its first
slice was one frame the size of the whole sprite (Zombies' dex, 94 frames: 97 ms in the browser
against the compile's largest slice of 41 ms;
bugs/2026-12-29-warm-sprite-cache-read-was-one-frame.md). `read` is the same generator run to its
end, for the loads that wait for nobody.

## Where the files are

`GLITCHYGAMES_SPRITE_CACHE_ROOT` names the root (unset: the platform cache folder; empty: no
disk layer; read at call time, `sprite_cache_root()`). Under it, one folder per game and compile
version, and one for the engine's own sprites:

```text
<root>/<game package>/sprites/<compile version>/<key[:2]>/<key>.gsc
<root>/engine/sprites/<compile version>/<key[:2]>/<key>.gsc
```

A game's folder holds at most 64 MB (the oldest files are pruned) and the engine's 8 MB. No
game may be named `engine`. The root variable, the folder rule, the atomic write, the write
lock, the prune and the write observers are the sound cache's code
(`src/glitchygames/disk_cache_files.py`), not copies.

A game's first load removes its own folders of older compile versions, and the engine folder's
but its own version and the newest other (the engine folder is shared by games of different
builds, so two builds alternating never recompile each other's sprites; the sound cache's rule).

## Managing the disk cache

Five tools work on the cache, each a flag on every game (acting on that game's own folder) and a
`glitchygames` subcommand, as the sound cache's do ([Sound](sound.md)). With no game named, the
subcommand works on the whole root; with `--game GAME` (given once per game) it starts each game
with the flag. All five refuse (exit 64) when `GLITCHYGAMES_SPRITE_CACHE_ROOT` is empty, since
there is then no disk cache.

| Command | What it does |
| --- | --- |
| `glitchygames sprite-cache-list` | One line per game and compile version (sprites, size, whether stale), then the total. The engine folder is listed as the game `engine`. |
| `glitchygames sprite-cache-size` | The whole cache in one line, stale versions counted apart. |
| `glitchygames sprite-cache-verify` | Reads every file back and lists each damaged one and why; removes nothing (a game's read already replaces a damaged file, silently). Exits 65 when a file is damaged. |
| `glitchygames sprite-cache-clear [--stale-only]` | Removes cache folders, and never anything else under the root (it may be a folder of the player's). A game's clear leaves the engine folder; a clear of everything removes it. `--stale-only` removes only older compile versions. |
| `glitchygames sprite-cache-fill` | Compiles the sprite files a game's package holds (found by content, as sprites have no declared list) into its folder, and the engine's own once into the engine folder, so even a first launch reads them. With no `--game` it fills the project's `[tool.glitchygames] games`. Running it twice writes nothing more. |

A fill compiles each file as `SpriteFactory.load_sprite` does (an `AnimatedSprite`, the class in
the file's key) and stores it by the call a load makes, so a launch reads exactly what a load would
have written. A sprite whose compile is never written (it repaired its text or skipped a
transition) or that the loader refuses is counted as never cached. A game's own sprite class that
overrides a loader step is keyed by its class and loads from memory only, so a fill never covers
it.

The logic is one engine API, `glitchygames.sprites.cache_inventory` (`inventory`, `clear`,
`keep_newest_engine_versions`, `verify`, `fill`, returning frozen models), which the tools and the
tests call; the folder walk and the verify loop are the sound cache's own code
(`glitchygames.cache_inventory_kinds`).

## Which folder a sprite is read from and written to

- A read looks in the game's folder first and then the engine's (`SpriteDiskLayers.read`). The
  same text is the same compile in both, so the order changes which copy is read, never the
  sprite.
- A write goes to one folder: the engine's when the sprite's source file is inside the engine
  package's directory (`is_engine_file`, decided on real paths, so links, wheels and checkouts
  agree), else the loading game's. Nothing else decides it, and a sprite file is still found by
  its path only.

## The key and the two versions

A file is named by the sha256 of the sprite text joined with the loading class's qualified name
(`disk_key`). The source's name is not in it: only a compile that warned names its source, and
such a compile is never written.

- `SPRITE_CACHE_FORMAT_VERSION` is the file's layout. A reader that does not know the number
  treats the file as a miss and replaces it.
- `SPRITE_COMPILE_VERSION` is what the compiler makes of a text (the loader, `frame_surface`,
  `pixel_utils`, `sprite_toml`'s repairs, `sprite_file_schema`). It names the folder, so a bump
  leaves every old file unread. **Bump it when a compile changes**: `tests/test_sprite_compile_version.py`
  compiles every sprite file the repository tracks, digests the compiles and fails until the
  version is bumped and the new digest is added to `tests/fixtures/sprite_compile_versions.toml`
  (it also fails a bump that changed nothing).
- The header also records pygame-ce's version; a file written under another is a miss.

## What a file holds

A header (magic, both versions, pygame-ce's version, the key, three lengths), a JSON block with
every field of the compile that is not a surface, pixels or the text, one zlib level 1 block of
glyph planes (each frame's glyphs as indexes into the sprite's glyph table, one, two or four
bytes each), and the sha256 of everything before it.

Surfaces are not stored. A read rebuilds each frame as a fresh compile does: the frame's pixels
from its rows and the color map, its image by `frame_from_plan`, its drawn surface by
`AnimatedSprite.freeze_frame_for_compile`, and the compile is the loader's `CompiledSprite`. So
a read is exact by construction (`tests/sprites/test_sprite_disk_cache.py` compares every sprite
the repository tracks, field for field and pixel for pixel). Whether storing the surfaces reads
faster is build step 4's measurement.

A read checks the digest, magic, both versions, pygame-ce's version, the key, every length, the
zlib size and every field's type; anything else is a miss and the file is deleted, so the next
compile rewrites it. A read writes nothing.

## What is never written

`write` returns False and makes no file for a compile that repaired its text
(`pixel_row_repairs`), **one that skipped a `[[transition]]` entry**, a frame whose rows the load
did not keep, a compile the file cannot hold, or one whose JSON block does not read back equal to
what was written (a `game_tables` value JSON cannot return, such as a TOML date). Those stay in the
memory cache and compile every launch.

The skipped transitions are the reason for the rule the owner gave on 2026-12-29: the state
machine logs each incomplete or unparsable transition (a warning, or an error for an expression
that does not parse) while the compile runs, and a sprite loaded from the memory cache or a disk
file logs nothing. A compile stored with one would load from the disk on the next launch with no
error, and the bad entry would go unnoticed after the first run. So the state machine counts what
it skips (`AnimationStateMachine.skipped_transition_count`, whether or not it logs, so a quiet log
level cannot hide one), the compile carries the count (`CompiledSprite.skipped_transitions`), and
a count that is not 0 is never stored: the sprite logs the same error on every launch.

## In the browser

The code is the same, in Pyodide's in-memory files. `browser/browser_storage.py`'s
`mount_engine_caches` mounts every kind in `engine_cache_kinds.ENGINE_CACHE_KINDS` (sound, font
and sprite: the engine's one list of persisted caches) on IndexedDB (one mount when roots share a
folder, as they do by default: `~/.cache/glitchygames`), loads what earlier visits stored, and
flushes after each burst of written files of any kind (each kind's `observe_writes`, here
`observe_sprite_writes`). A new cache kind joins that list and is mounted and flushed with no
edit to the page; `tests/test_engine_cache_kinds.py` fails on a `GLITCHYGAMES_*_CACHE_ROOT`
variable in the source that no listed kind names. The observers are the engine context's own list
(`SPRITE_WRITE_OBSERVERS_SLOT`; each layer tells it as `_new_layers` makes the layer), so the page
registers before any layer exists and no module-level list was added. "Clear saved data" empties
the mounted sprite folder with the rest. `zlib` and `numpy` are in Pyodide; `filelock` is never
imported there.

**The page runs with the cache off.** `browser_boot.set_the_sprite_cache` sets
`GLITCHYGAMES_SPRITE_CACHE_ROOT` empty before the caches mount (no disk layer, nothing mounted or
observed for sprites), unless the build's `boot_config.json` has `sprite_cache_in_the_browser`
(only `scripts/measure_browser_sprite_cache.py` writes it). The plan's condition for turning it on
was a first visit whose writes cost no frame stall and a second visit whose read is faster than the
compile. Measured 2026-12-29 (headless Chrome, 1024x768, device pixel ratio 1, three runs per
variant, alternating `--sprite-cache ram` and `disk` builds in one Chrome profile each, two visits
per profile, load average 11-56 on a shared Mac), Zombies Ain't My Neighbors from the title to the
first neighborhood (12 sprites cached; the title alone loads none):

| Visit | What | `ram` | `disk` |
|---|---|---|---|
| 1 (nothing stored) | Neighborhood frames' own time, median of 3 | 1,624 ms | 1,603 ms |
| 1 | longest frame interval | 50.6 ms | 49.7 ms |
| 2 (stored) | Neighborhood frames' own time | 1,451 ms | 1,434 ms |
| 2 | Feature card frames' own time | 305 ms | 253 ms |
| 2 | longest frame interval, all three runs | 49.9 ms | 96.6-97.2 ms |

The first visit's writes cost nothing measurable (no extra stall). The second visit's read saves
about 70 ms of frame work over a 12-second run (the loading card counts its work in pieces, never
in time, so the wall time of the load is the same cold and warm: 0.12-0.14 s of load after the
click on the second visit, either way). Every warm run also had one frame of about 97 ms against
41-50 ms without the cache. That frame is the read of Zombies' `dex.toml` (94 frames), which did
its whole rebuild in one slice (timed in the page: 93 ms of decode; the other eleven files 1-18
ms); fixed by spreading the read over the slices (above). Brave Adventurer, Mr. Muncher and the
Zombies title load no cacheable sprite, so they show nothing. Not done: the Raspberry Pi.

**Headed, 2026-12-29, after that fix** (headed Chrome 159 on the Mac, window 1024x768 at device
pixel ratio 2, so 60 Hz frames, the machine's load average 16-25 on a shared Mac, three runs per
variant alternating, two visits per profile, `--any-scene --press-enter 3,5`, a build with
`--crt-power-on off`; a first headed run before the fix, load 60-108, had 97.9 and 98.7 ms):

| Visit | What | `ram` (cache off) | `disk` (cache on) |
|---|---|---|---|
| 1 (nothing stored) | longest frame interval, three runs | 42.9, 44.7, 43.3 ms | 43.0, 43.8, 42.9 ms |
| 1 | Feature card scene frame time, median | 331.5 ms | 367.2 ms |
| 1 | Neighborhood frame time, median | 404.2 ms | 400.5 ms |
| 2 (stored) | longest frame interval, three runs | 41.1, 44.0, 41.0 ms | 47.7, 49.3, 48.0 ms |
| 2 | Feature card scene frame time, median | 318.7 ms | 276.2 ms |
| 2 | Neighborhood frame time, median | 240.2 ms | 236.0 ms |
| 2 | Title scene frame time, median | 200.2 ms | 201.5 ms |
| 2 | load after the click | 0.106 s | 0.108 s |

(Frame time is the work inside frames, summed over a scene's frames in the 8-second window.) So on
a warm visit the cache saves about 45 ms of frame work, a first visit pays about 32 ms of
frame work for its writes (spread: its longest frame is the cache-off run's), and a warm visit's
longest frame is 6-8 ms over the cache-off run's (the frame where the neighborhood begins; not
diagnosed further). It is off by default
(`browser_boot.set_the_sprite_cache`): the gain is small against the card's fixed length. The
tool is `uv run python -m scripts.measure_browser_sprite_cache zombies-aint-my-neighbors
--any-scene --press-enter 3,5 --runs 3 --headed -- --crt-power-on off`; each visit's record holds
`largest_gaps` (the frames before its three longest gaps, their scene and slowest phase) and the
figures file is `build/browser-measure/<game>-sprite-cache/figures.json` or `--output`. Headed
Chrome is started with the flags that keep the page running behind other windows
(`measure_browser_frames.UNTHROTTLED_FLAGS`) and brought to the front
(`keep_page_running`); before 2026-12-29 it ran no frames at all in a window the desktop did not
show (bugs/2026-12-29-headed-chrome-measurement-stalled.md).

## Sizes and times

Measured 2026-12-28 on the Mac (dummy driver, load average about 13, so read the ratios):

| What | Files | TOML | Cache files | Compile | Write | Read |
|---|---|---|---|---|---|---|
| Shipped games, apps, engine assets | 111 | 2.52 MB | 0.27 MB | 327 ms | 51 ms | 212 ms |
| mascot-demo | 43 | 26.6 MB | 1.78 MB | 2,645 ms | 497 ms | 1,712 ms |

The read rebuilds surfaces, so it is faster than a compile by less than the plan's prototype (a
`frombuffer` read) predicted; step 4 decides whether to store them.
