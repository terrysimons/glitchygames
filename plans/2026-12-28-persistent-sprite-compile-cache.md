# A persistent sprite compile cache: design

Status: plan, for the owner's approval (2026-12-28). Nothing is built. The owner's decision of
2026-12-28 on the Zombies loading-card stall: "Both: A now, B planned". A (slicing the loading
card finer) is its own small item in Zombies; this is B. It also answers the to-do in
plans/future-work.md, "A persistent sprite compile cache".

Build status (2026-12-28): step 0 (`scripts/benchmark_sprite_cache.py`) and step 1 (frame images by
array write, the load split into plan and frame) are built and measured: cold load 27-32% shorter,
bugs/2026-12-28-sprite-frame-images-were-built-pixel-by-pixel.md. Step 1b (the shared kit) is built.
Step 2 (2026-12-29, branch `fix/sprite-cache-disk-layer-and-format`): `sprites/disk_cache.py`, the
file format, its read and write, the game-then-engine lookup, `is_engine_file`, the compile-version
guard (`tests/test_sprite_compile_version.py`) and docs/architecture/sprite_cache.md are built.
Surfaces are rebuilt on read, not stored (step 4 measures).
Step 3 (2026-12-29, branch `fix/sprite-cache-wired-into-loading`): built. `AnimatedSprite.load_text`
(and the loading card's `compile_file_in_slices`) consult the disk layer between the memory cache
and the compile; `--sprite-cache {ram,disk}` (replay-local, default `disk`);
`GLITCHYGAMES_SPRITE_CACHE_ROOT` (the harness sets it empty); the `disk_sprite_cache` fixture; the
`SPRITE_DISK_LAYERS_SLOT` (layers by cache root and game folder, with its isolation check); decision
7's `LOADER_STEPS` and the test that follows every `self.<name>` call of the compile; a compile that
skipped a `[[transition]]` entry (counted by the state machine, whether or not it logged) is never
stored, as the owner's rule of 2026-12-29 says; every golden and bundled demo replays cold then
warm under `disk` with equal frame digests (`tests/replay/test_golden_replays.py`). Not in step 3,
left for steps 4-6: the sweep of older compile versions' folders and the inventory (step 5), the
tools (step 5), the browser (step 6).
Step 5 (2026-12-29, branch `fix/sprite-cache-inventory-and-tools`): built. `sprites/cache_inventory.py`
(`inventory`, `clear`, `keep_newest_engine_versions`, `verify`, `fill`) on the shared walk, with
`verify_folders` and `DamagedFile` now shared by the sound cache's `verify` too; the five
`sprite-cache-{list,size,verify,clear,fill}` tools (`replay/tools/sprite_cache_tools.py`, one
registry row each, `--stale-only` shared with `sound-cache-clear`); the sweep of older compile
versions on a game's first load (`disk_cache._sweep_older_versions`: its own game's, and the
engine folder's but its own version and the newest other). "Declared" for `fill` is every sprite
file the game's package holds, found by content (the plan's "Where sprites differ", item 2), plus
the engine package's own, compiled as `SpriteFactory` loads them (class `AnimatedSprite`, so a
game's own subclass keyed by its class is not covered). Step 4 is not started.
Step 6 (2026-12-29, branch `fix/sprite-cache-in-the-browser`): built, and measured; **the page runs
with the cache off** (decision 9's condition, open question 3). The sprite root joins
`mount_engine_caches`; writes flush through `observe_sprite_writes`, held in the engine context
(`SPRITE_WRITE_OBSERVERS_SLOT`, no allowlist row); "Clear saved data" empties it;
`browser_boot.set_the_sprite_cache` sets the root empty unless a measurement build asks
(`sprite_cache_in_the_browser`). `scripts/measure_browser_sprite_cache.py` is the tool. Numbers
(headless Chrome, three runs, load 11-56): first visit's writes no stall; second visit's read saves
about 70 ms of frame work over 12 s but has one 97 ms frame in every warm run (50 ms without); the
loading card is paced by pieces, so the load's wall time is unchanged. Details and the way to
re-measure: docs/architecture/sprite_cache.md, "In the browser". The owner decides on or off.
The 97 ms frame was a warm read doing a 94-frame sprite's work in one slice; fixed 2026-12-29
(`read_in_slices`), and headed numbers are in the same section (the cache stays off).


## Intent

Compiled sprite frames are saved under the engine's cache folder and read back on later launches,
so every game's sprite loading skips TOML parsing and frame building after the first run, as
compiled sounds already do (docs/architecture/sound.md, `--sound-cache disk`). Nothing a player,
a test or a recording can see changes except how long a load takes.

## Where the time goes today (measured 2026-12-28)

`AnimatedSprite.load_text` of every sprite file in the repository, each from an emptied
`ENGINE_SPRITE_CACHE` (the cold load, what a launch pays once per sprite), best of 5, dummy
driver, text already in memory, one warm process. Not queued: other sessions were running, load
average 31 at the start and 22 at the end of the run (read the ratios, not the milliseconds). The tool was a scratch script (not committed);
the build stages it as `scripts/benchmark_sprite_cache.py`, after
`scripts/benchmark_sound_cache.py` (step 0 below).

| What | Sprites | Frames | Cold load | Of it: TOML parse + schema check | Frame building (rows, colors, pixel tuples, `set_at` image) | Drawn surfaces (one array write per frame) | Warm load (the memory cache's hit) |
|---|---|---|---|---|---|---|---|
| Games, apps, engine assets (shipped, not test fixtures) | 111 | 843 | 517 ms | 74 ms (14%) | 304 ms (59%), `set_at` alone 186 ms (36%) | 111 ms (22%) | 3.7 ms |
| mascot-demo's 43 sprites (224 frames each, up to 537,600 pixels) | 43 | 7,393 | 4,388 ms | 546 ms (12%) | 2,962 ms (68%), `set_at` alone 1,809 ms (41%) | 687 ms (16%) | 22.7 ms |
| Zombies' kid sprite (`dex.toml`, 94 frames) | 1 | 94 | 60 ms here (109 ms in the game's loading card) | 7 ms | 39 ms | 12 ms | 0.2 ms |

(The stage columns come from timing wrappers around the loader's own steps, so they are exact
per stage; the prototype read below used 124 files, the same filter plus files the stage run
skipped, so its totals are for a slightly larger set.)

What this says:

- Parsing is the smaller part (12-14%). Most of a cold load is building frames, above all the
  per-pixel `set_at` loops that make each frame's image (`create_indexed_surface`,
  `create_alpha_surface`), which an array write already replaces for the drawn surface
  (`frame_surface.build_frame_surface`, 0.1 ms a frame against 0.24 ms for the `set_at` image).
  So a cache that stored only the parsed TOML would save little; it must store the built frames.
- A cache read, prototyped in the scratch script (a file of palette indices per frame, zlib level
  1, frames rebuilt through `pygame.image.frombuffer`; **not** the real format and not
  byte-exact surfaces, so a lower bound): games and apps 517 ms to 15 ms with surfaces only, 34 ms
  with each frame's pixel tuples too; mascot-demo 4,388 ms to 120 ms and 301 ms; one Zombies kid 60
  ms to 1.5-3.9 ms. Add each load's memory-cache share step, 3.7 ms and 22.7 ms for the groups
  (the warm column). If the real read re-runs the array builders for both surfaces instead of
  `frombuffer` it lands near the prototype's top end plus about 0.2 s (games and apps) and 1.4 s
  (mascot-demo): the build step 4 measures it and the plan keeps the faster of the two if both
  are byte-exact (decision 5).
- On disk the prototype's files were 6.9 MB raw for the games and apps (0.5 MB under zlib level 1)
  and 71 MB raw for mascot-demo (4.4 MB compressed; decompressing the largest, 3.6 MB to 172 KB,
  took 1 ms). The TOML itself is 2.6 MB and 26.6 MB. Compression is worth its cost.
- Unmeasured and to be measured in the build: a Raspberry Pi's SD card (cold reads, as
  `benchmark_sound_cache.py` does with `posix_fadvise`), the browser's IndexedDB round trip, and
  the whole of a Zombies launch.

An in-process alternative the numbers expose, which the owner may want first or alongside: make
the compile's own frame images with the array builder instead of `set_at` (about 36-41% of a cold
load, an estimate: it is not prototyped). It helps every launch including the first and the
browser's first visit, costs no disk, and the cache needs the same builder for decision 5 anyway.

## Goals

- A launch after the first reads each sprite's compile from disk instead of building it, for every
  game, Bitmappy's library and the engine's own sprites.
- A sprite loaded from the disk layer is the same sprite as a freshly compiled one, field for
  field and pixel for pixel, shared and copy-on-write exactly as today.
- Nothing in a recording, a replay or a golden changes.
- The cache has one API for list, size, verify, clear and fill, and tools that only call it, like
  the sound cache's.

## Non-goals

- No change to `ENGINE_SPRITE_CACHE` as the memory layer: its key, sharing, byte limit, harness
  reset and `changed_entries` check stay as they are. The disk layer is behind it.
- Sprites are not saved in a new file format: a sprite file stays TOML version 2
  (`sprites/sprite_toml.py`). The cache is derived data under the cache folder, never read as a
  sprite, never shipped, and removing it loses nothing.
- Lit surfaces, mirrored and tinted looks (`SharedFrameSurfaces`' mirror, the lit-surface store)
  are not cached: they are made from the drawn surface on first use, as now.
- No cache shipped inside a game's package or a frozen app (decision 9).

## Anti-goals

- A cached load differing in any way a game, a replay, a save or a test can observe.
- A compiler change served from an old file because a version was not bumped.
- A subclass's overridden loader step served from the engine's compile.
- A hit that writes (SD-card wear: the owner, 2026-11-15, for sounds, and the same here).
- A cache path that reaches into the package (memory: "use the engine's cache locations").

## Decisions

1. **The sound cache is the model in every respect, and its code is shared, not copied** (the
   owner, 2026-12-28: "Do it the same way we do for sound"). What is not about sound moves out of
   `audio/disk_cache.py` and `audio/cache_inventory.py` into two engine modules both caches use:
   `glitchygames/disk_cache_files.py` (the root variable's three states, the one-plain-name game
   folder rule and the refusal of `engine`, `<root>/<game>/<kind>/<version>/` and
   `<root>/engine/<kind>/<version>/` paths, write-aside-then-replace, the write lock and its
   browser exception, the prune and the temporary-file sweep, the write observers) and
   `glitchygames/cache_inventory_kinds.py` (the report models `CachedFolder`, `ClearReport`,
   `VerifyReport`, `FillReport`, and the folder walk behind `inventory`, `clear`,
   `keep_newest_engine_versions`, parameterized by a small frozen `CacheKind` model: folder name,
   file suffix, version, per-game and engine limits). The sound cache then calls them with its
   `CacheKind` and keeps its own WAV, peak chunk and listening-folder code. This move is its own
   item, first in the build order, and proves it changes nothing by the sound cache's existing
   tests passing unchanged (`tests/audio/test_disk_cache.py`, `test_cache_inventory.py`, the
   disk-cache fixture's test, the browser storage test) plus a test that both kinds share the
   one implementation (neither module defines its own lock, prune or folder rule). The font
   cache's own root and writes are a third user later, not part of this plan. The sprite side is
   `glitchygames/sprites/disk_cache.py` (its file format, its read and write, its `CacheKind`) and
   `glitchygames/sprites/cache_inventory.py` (the verify and fill that know sprites), with the
   tool wrappers in `glitchygames/replay/tools/sprite_cache_tools.py` reusing
   `replay/tools/cache_tools.py` as the sound tools do (the root's refusal, one child per game,
   the project's games for `fill`). Each rule has a test (decision 12).

2. **Where it lives.** `GLITCHYGAMES_SPRITE_CACHE_ROOT` (a third root beside
   `GLITCHYGAMES_SOUND_CACHE_ROOT` and `GLITCHYGAMES_FONT_CACHE_ROOT`, as the font cache did):
   unset is the platform cache folder (`state.paths.get_cache_directory(CACHE_APP_NAME)`), a path
   is that folder, empty means no disk layer, read at call time, never at import. An environment
   variable, not an option, so golden replays and demos run as child processes inherit it. **A
   folder per game, as the sound cache has**: `<root>/<game package>/sprites/<compile version>/
   <key[:2]>/<key>.gsc` (`sprites_directory(root, game, compile_version)`, the same one-plain-name
   rule for the game and the same refusal of `engine` as `audio.disk_cache.sounds_directory`;
   decision 3 for the key). A game's folder can be listed, sized, verified and cleared alone, and
   a sprite two games load is stored twice. Each game's folder is limited to 64 MB, the oldest
   written files pruned at startup, as sounds are (the measured whole library is about 5 MB
   compressed; mascot-demo's 43 sprites, the largest, are 4.4 MB). A launch sweeps its own game's
   older compile versions (`audio.engine._disk_layers` does the same for sounds); the engine
   folder keeps its own version and the newest other.

   **Which folder a load uses** (`AnimatedSprite.load_text` is not told the game, so it is made to
   find it as the sound cache does; `scenes/scene.py`'s audio engine is the model: it takes
   `game_package(game=game_engine.game)` when the engine is made, or `no-game` with none):
   - A `ContextSlot`, `SPRITE_DISK_LAYERS_SLOT`, declared in `sprites/disk_cache.py`, holds the
     context's two layers, the game's and the engine's, made as `audio.engine._disk_layers` makes
     the sound ones (the same sweep of the game's older versions and `keep_newest_engine_versions`
     for the engine folder, through the shared kit). `GameEngine` names the game as it is built,
     from the same value the audio engine gets (`replay.tools.identity.game_package` of the
     running game's scene class: `zombies_aint_my_neighbors`, `bitmappy`); the layers are made on
     the first load that asks, `load_text` reads the slot at call time,
     `current_context().value(slot=...)`, never at import, so every context has its own game and
     an Arcade tile's sprites go to its own game's folder. The slot's isolation check joins
     `tests/test_engine_context.py`, as the engine-context rule requires; no module-level mutable
     state.
   - **The engine's own sprites** (`glitchygames/assets/`: the raspberry, the eraser, the
     Christmas tree; later UI art) have an engine folder, `<root>/engine/sprites/<compile
     version>/`, with its own limit (8 MB, as the engine sound folder). Which folder a load reads
     and writes is decision 8 (read the game's, then the engine's; write the engine's for a file
     inside the engine package's directory, else the game's).
   - **No running game** (a tool, a test, a script, QuickLook): the layers use `no-game`,
     `<root>/no-game/sprites/...`, as the sound cache's `NO_GAME_CACHE_FOLDER`. The test harness sets
     the root empty, so tests have no disk layer anyway; the cache tools that name no game act on
     every folder under the root.
   - **Bitmappy's library sprites** are the one place sprites cannot follow sounds (see "Where
     sprites differ from sounds"): they are the folder of whichever game loads them.
   - Stale compile versions are removed by `sprite-cache-clear --stale-only`.

3. **The key.** `sha256(UTF-8 text)` joined with the loading class's qualified name
   (`compiled_sprites.sprite_key` without its `source_name`: a compile that logged a warning is
   never written (decision 6), and only warnings name the source, so one file serves the same
   text from any path or checkout), then hashed again to the file name. The memory key still
   holds `source_name`; a disk hit is kept under the caller's memory key. The compile version and
   the cache format version are folders and header fields, not part of the key, so a version change
   is a clean miss, never a collision.

4. **Two integer versions** (the API and contract policy: integers, compared with equality).
   `SPRITE_CACHE_FORMAT_VERSION`: the file layout; a reader that does not know the number treats
   the file as a miss and replaces it. `SPRITE_COMPILE_VERSION`: what the compiler produces for a
   text (the loader, `frame_surface`, `pixel_utils`, `sprite_toml` repairs, `sprite_file_schema`);
   it names the folder. A test fails until the compile version is bumped when a compile changed
   (decision 12, the sound engine's `AUDIO_RENDER_VERSION` rule applied: the owner's choice A of
   2026-12-03). The header also records `pygame.version.ver`; a file written under another
   pygame-ce is a miss (a pygame upgrade can change what a surface holds, and the two versions
   above cannot see it). No hash of the compiler's source files: it would drop every file on any
   edit of a 3,800-line module and cannot be read in a frozen app.

5. **What is stored, and the one code path.** Per file: a short binary header (magic, the two
   versions, pygame-ce's version, the compile's key, lengths), a UTF-8 JSON block with every
   `CompiledSprite` field that is not a surface or pixels, and one zlib (level 1) block of planes.
   - The JSON block: `name`, `description`, `tags`, `default_hitbox`, `frame_anchor` (by name),
     `color_budget`, `color_palette`, per-animation frame interval, loop flag and
     frames-without-index, `unchosen_animation_name`, `transition_data`, `color_map` and
     `color_order`, `is_one_sprite`, per frame its duration, hitbox, size and format (opaque or
     per-pixel alpha, the colorkey, the surface alpha). `loaded_text` is not stored: the caller has
     the text, and the hash proves it is the same one. `game_tables` (arbitrary TOML values) are
     stored only if JSON gives them back equal; otherwise the compile is not written (decision 6's
     round-trip rule). A shipped file with one is rare: 3 of 167 (Drawing Fire's soldier, 2
     QuickLook goldens).
   - The planes, per frame: the glyph plane (each pixel's index into `color_order`, one byte, two
     when a sprite has more than 256 glyphs), from which `loaded_pixel_rows` and the pixel tuples
     are derived through `color_map` (a pixel is a color and its tuple shape, RGB or RGBA, is
     decided as the loader decides it, `needs_alpha_channel`), so a glyph and its pixel can never
     disagree; and the two surfaces (the frame's image and the drawn surface at scale 1) as raw
     bytes in their own format, so a read is `frombuffer`, not a rebuild. The build's prototype
     decides, by the measure in step 4, whether the surfaces are stored or rebuilt from the plane
     by the array builder; either way the same function builds them in the compile and in the
     read (below).
   - **One shared path** (the owner's rule: no mirrored implementations): the compile is split
     into "text to a compile plan" (parse, check, normalize rows, glyph planes: everything that
     needs the TOML) and "plan to frames" (surfaces, pixel tuples, `SpriteFrame`s, the
     `CompiledSprite`). The compile runs both; a disk hit decodes the plan from the file and runs
     only the second, so what a hit builds is built by the code a fresh compile uses. This split
     is also where the `set_at` loops are replaced by the array builder (an in-process win).
   - **Sharing and the read-only rules stay as they are.** A hit builds a `CompiledSprite` and
     gives it to `ENGINE_SPRITE_CACHE.keep`, which records its fingerprint, counts its bytes,
     evicts as before and hands out the first kept compile when two loads race. Frames are
     `SpriteFrame`s whose `image` and `pixels` copy on first public read; engine code keeps
     reading `read_only_image` and `read_only_pixels`, so a sprite loaded from disk shares its
     frames like any other, and `unlit_frame_surface()` is never changed in place. The disk layer
     never hands a caller a surface or a tuple directly: everything goes through the memory cache.
     Each frame's cached `opaque_bounds` is measured by the plan-to-frames step, not stored.

6. **What is never written.** A compile is written only when all of these hold, so a hit never
   owes anything a fresh compile would have said: it logged no warning (no `pixel_row_repairs`,
   no repaired palette or key: those are the cases that name `source_name`); the loading class
   does not override a loader step (decision 7); the JSON block reads back equal to what was
   written (checked at write time, in memory, before the file is made); the compile is not empty
   by an error. A text the loader refuses raises every time and writes nothing, as today.

   **Extension (owner, 2026-12-29), for step 3:** a compile that logged any ERROR (the skipped or
   bad `[[transition]]` entries the state machine reports, `game.animation.state_machine`) is
   never stored either, nor is one with any repair: otherwise a later launch would load it from
   disk with no ERROR logged and the bad entry would go unnoticed after the first run. Step 3
   detects it while the compile runs (it cannot be seen from the finished compile) and tests it.

7. **Subclasses.** The loader steps a class may override are listed once (`build_color_map` and
   the others `compiled_sprites.py` names). The disk layer is used for a class only when none of
   them differs from `AnimatedSprite`'s (checked by identity on the class, once per class); its
   qualified name is in the key anyway. A game's own sprite subclass that overrides a step keeps
   today's memory-only behavior. A test fails if a new step is added to the loader without joining
   the list.

8. **Lookup: the cache reads the game's folder, then the engine's; a file inside the engine
   package's directory is written to the engine's; no keyword, no name lookup** (the owner,
   2026-12-28). The owner's words, 16:13: "I want it to work the same way as the sound caching,
   where if a sound exists or a sprite exists that is part of the game, that takes precedence. If
   it doesn't exist, it checks the engine. If the engine has it, it loads that one. That way, we
   don't need that is engine or engine sprite variable or whatever." The audit below found that
   sound does **not** work that way (a flag on the sound, `is_engine_sound`, picks its folder, and
   names are looked up in the game's directory only); the owner was told so and chose, for
   sprites, "Cache: game then engine", with an engine sprite recognized by its path. The earlier
   `engine_owned` keyword is withdrawn. The rule:
   - **Finding a sprite file is unchanged: by path.** No `SPRITE_DIRECTORY`, no short name, no new
     parameter on `SpriteFactory.load_sprite` or `AnimatedSprite.load`.
   - **Reading.** For every load that reaches the disk layer the key is looked up in the loading
     game's folder first, then in the engine's folder. The text is the same compile in both, so
     precedence changes only which copy is read, never the sprite; the game's copy wins when both
     exist.
   - **Writing.** A miss in both compiles and writes **one** file: into the engine's folder when
     the sprite's source file is inside the engine package's directory (the path test below), else
     into the loading game's folder. No other input decides the folder.
   - **The path test**, one function (`sprites/disk_cache.py`, `is_engine_file(source_path)`), true
     when the source file's real path is inside the engine package's real directory. Both sides
     are `Path.resolve()`d at the call (never cached in module state): the file's path is the one
     the loader read the text from, and the engine's directory is the parent of
     `glitchygames.__file__`, the same base `SpriteFactory._get_default_sprite_path` already builds
     the assets path from (`sprites/factory.py:198-200`), so the engine's own files are inside it by
     construction. The loader passes the path it read the text from to `load_text` as one
     optional internal argument, `source_path` (information about the text, not an engine flag;
     only `_load_toml` has one); a text with no file (a console, a string) has none and is never the
     engine's. The test is consistent across:
     - *Symlinks*: decided by the resolved real path on both sides. A link outside the engine
       directory pointing at an engine asset is the engine's; a link inside it pointing at a file
       outside is not.
     - *Editable and wheel installs*: the engine directory is `src/glitchygames/` in a checkout
       and `site-packages/glitchygames/` in a wheel, whichever `glitchygames.__file__` says. The
       games and apps are members beside it (`src/games/...`), never inside it, so their sprites
       are not the engine's in either layout. `nox -s test` installs a non-editable copy, so the
       suite runs the wheel layout as well as the checkout's.
     - *Frozen apps*: the bundle's `glitchygames/` directory holds the engine's assets and
       `glitchygames.__file__` points into it, so the test holds; a one-file bundle unpacks to a
       new folder each launch, which only moves both sides together (the folder is not in any
       key). Cache files themselves are in the platform cache folder, never in the bundle.
     - *The browser*: Pyodide unpacks `glitchygames.zip` into the working directory, so the
       engine's directory and its assets are ordinary paths there and the same test holds; checked
       by the step 6 headed-Chrome run, not assumed.
     - *A volume that ignores case*: a differently cased spelling of the engine's path may not
       compare inside it; that is a miss of the test, never a wrong result (the file is then
       stored in the game's folder, which is always correct, as the cache is keyed by content).
   - **A file outside both** (a game's own package, another game's, Bitmappy's library, a player's
     file from anywhere) is not the engine's, so it is written to the loading game's folder
     (decision 2, "whoever loads it"); with no running game, `no-game`. It is never an error and
     never refused. A test failing for any reason (an unresolvable path) is the same: not the
     engine's.
   - **`sprite-cache-fill`** warms the engine's folder by loading the engine's asset files, which
     the path test then sends to `engine/`: no separate engine mode in the loader or the tool.
   - A by-name lookup of sprite files, game's directory then the engine's assets (as fonts do), is
     a separate feature, not in this plan.

8b. **Writes and safety, as sounds do it** (`audio/disk_cache.py` rules 3-5a): every read checks
   the magic, both versions, pygame-ce's version, the key, every length, the zlib block's size and
   an end-of-file digest, and anything else is a miss that deletes the file so the next compile
   rewrites it. A write goes to a temporary file of its own in the same folder and is renamed into
   place; a refused write (Windows with another process holding the file) is logged and never
   raised. Writers of one sprite in several processes take its lock file first (`filelock`,
   imported only where there is another process; not in the browser), and read again under it.
   Reads take no lock and never write. A prune at startup removes the oldest written files over
   the limit and every temporary file a killed writer left.
   The write happens after the memory cache has kept the compile and off the frame's critical
   path where the engine can (a load in `setup()` or a loading card tick); a write never delays
   a hit.

9. **Frozen apps and the browser.**
   - Frozen apps (the per-game binaries): the root is the platform cache folder, so a first launch
     writes it and later launches read it, exactly as for sounds; no cache is shipped inside the
     bundle (a bundle is read-only, and a shipped file could outlive its compile version). The
     build's `fill` tool may be run by a developer to warm their own folder, nothing more.
   - The browser: the same code in Pyodide's in-memory files, mounted on IndexedDB by the page
     (`browser/browser_storage.py`, `mount_engine_caches`: add the sprite root to the list the
     sound and font roots are in, which mounts one folder when they share it), written back after
     each burst of new files through `observe_sprite_writes`, wired as `observe_sound_writes`
     is. "Clear saved data" already empties the folder. `zlib` and `numpy` are in Pyodide;
     `filelock` is not imported. On by default if the build's headed-Chrome measurement
     (`scripts/measure_browser_frames.py --headed`, 2-3 runs) shows the first visit's writes cost
     no frame stall and the second visit's read is faster than the compile; otherwise the page
     sets the root empty (open question 3; built as `browser_boot.set_the_sprite_cache`, the step 6
     result is in the Build status above). The new observer list is module state: it gets the
     same audit row as the sound and font ones (`tests/test_process_state_guard.py`), or the
     observers are held by the cache object instead (decided in the build; no allowlist row for
     anything else).

10. **The test harness.** `tests/harness.py` sets `GLITCHYGAMES_SPRITE_CACHE_ROOT` empty beside
    the sound one, so no test writes to a user's folder and every test starts with no disk layer
    (the memory layer is emptied around each test already). A test that wants the disk uses a
    `disk_sprite_cache` fixture (`tests/disk_sprite_cache.py`, modeled on `disk_sound_cache`): it
    points the root at a fresh folder and fails the test at teardown if nothing was written or
    read there. Child processes (golden replays, demos) inherit the variable.

11. **Replays and recordings.** The compile's output is identical, so nothing recorded moves. The
    constraints that keep it so: a load takes no frame time from the clock (it already does not:
    replays serve `dt` from the recording); nothing paces work by how long a load took (the
    Zombies loading card, slice A, must slice by a fixed count of work per tick, never by elapsed
    time, or a faster load would change how many ticks it takes and so what a recording holds; a
    test pins it); a hit logs nothing a fresh compile logged at a level recordings keep (a compile
    that would warn is never cached, decision 6; debug lines are not recorded). `--sprite-cache
    {ram,disk}` (default `disk`) is replay-local like `--sound-cache`: a recording replays under
    either with the same frames. No `none` mode: the memory layer is not optional.

12. **Tests, as behaviors** (names are what each test says, written to the spec; every one proven
    to fail first by planting the defect):
    - A sprite loaded from the disk layer is equal to a freshly compiled one: every
      `SHARED_SPRITE_FIELDS` field, `compiled_sprite_fingerprint` (pixels, colorkeys, surface
      alphas), every frame's duration, hitbox, `loaded_pixel_rows` and pixel tuples, for every
      sprite file in the repository (found by content, `sprite_files_by_content`, so a new sprite
      joins) and for synthetic edge cases: translucent pixels, opaque magenta, the key glyph, more
      than 256 glyphs, a static sprite, the empty sprite, a transition table, a game table that
      round-trips and one that does not.
    - A disk hit builds no TOML parse (the parser is patched to fail) and fills `ENGINE_SPRITE_CACHE`
      like a compile, so two sprites loaded from one text still share frames, copy on first read
      and leave `changed_entries()` empty.
    - A hit writes nothing (the folder's files and their modification times are unchanged); a
      second fill writes nothing more.
    - A changed compile fails the suite until `SPRITE_COMPILE_VERSION` is bumped: reference
      compiles' fingerprints are recorded against the version
      (`scripts/record_sprite_fingerprints.py` and `tests/test_repository_sprite_pixel_fingerprints.py`
      are the model); a version bump alone with no change to the fingerprints also fails (a bump
      must mean something).
    - A file of another cache format version, compile version, pygame-ce version or key, a
      truncated file, a flipped byte, a wrong zlib size and an empty file are each a miss that
      deletes the file, and the load then compiles and rewrites it.
    - A compile that warned (pixel rows repaired) is not written and still warns on every load;
      a subclass overriding a loader step is not written and loads as it always did, in either load
      order; a new loader step not on the list fails the suite.
    - Two processes loading one text write one file (the lock), and a writer killed mid-write
      leaves no file a reader accepts and a prune removes its temporary file.
    - The root: unset is the platform folder, a path is used, empty means no disk layer and
      `--sprite-cache disk` runs as `ram`; read at call time, never at import.
    - A load writes to the running game's folder: two games in one process (two engine contexts)
      each write only under their own `<root>/<game>/sprites/`; an engine asset's load writes to
      `engine/`, a text with no file to the game's, a load with no running game to `no-game`; the
      same text loaded by two games is two files; a game named `engine` is refused; one game's
      `clear`, limit prune and stale sweep never touch another's files or the engine's.
    - Every golden replay and bundled demo replays under `disk` twice, cold then warm, with equal
      frame digests (as `tests/audio/test_audio_engine_goldens.py` does for sounds): this is the
      proof that no recording moved. Golden traces are not re-recorded.
    - The cache operations: `inventory` lists folders, counts, sizes and stale versions; `clear`
      removes only the cache's own folders and never anything else under a root that may be a
      player's folder, `--stale-only` only older compile versions; `verify` reads every file
      back, lists each damaged one and why, removes nothing, and the tool exits `UNUSABLE_INPUT`
      when one is damaged; `fill` compiles the sprites a game's package declares and the engine's
      own once and writes nothing more on a second run. The tools only call the API (the
      registry test for the tool table, the way `tests/replay/tools/test_registry.py` checks the
      sound ones).
    - The browser: the sprite root joins the mounts, one mount when roots share a folder, and a
      write notifies the observer after the file is in place (`tests/test_browser_storage.py`'s
      pattern).
    - The library's new code is 100% covered; every uncovered line, if any, is explained in the
      branch's report.

13. **The cache tools** (one API, thin wrappers over the shared kit, like the sound ones; each is a flag on every game
    acting on that game's own folder and a `glitchygames` subcommand: `--game GAME` runs each named
    game as a child, one per game, and with no game `list`, `size`, `verify` and `clear` work on
    the whole root, the engine folder and `no-game` included, and `fill` runs the project's
    `[tool.glitchygames] games`): `sprite-cache-list` (one line per game and compile version:
    files, size, stale or not, then the total), `sprite-cache-size`, `sprite-cache-verify` (exit 65
    when damaged), `sprite-cache-clear [--stale-only]` (a game's clear leaves the engine folder),
    `sprite-cache-fill` (compiles the game's sprite files, found by content under its package's
    sprite folders, into its folder, and the engine's own once into the engine folder, so even a
    first launch reads them; running it twice writes nothing more). With the root empty each says
    so and exits `ExitCode.OPTIONS_REFUSED`. Each is added once to
    `replay/tools/registry.py`, and the docs go in the same branch.

14. **Documentation, in the same branch** (the owner's rule for new variables and tools): a
    "Sprite cache" section in docs/architecture/ (a new page `sprite_cache.md` is the owner's call:
    the repository forbids new .md files without asking, so the build asks, and otherwise the
    section goes in `sprites/compiled_sprites.py`'s docstring and docs/architecture/sound.md's
    sibling page that exists by then), `--sprite-cache` in docs/architecture/argument_system.md,
    the new variable in gameplay_replay.md's replay-local list and CLAUDE.md's Sprites section
    (one line, within CLAUDE.md's size limit; a path-scoped rule file otherwise), the tools in the
    registry's docs, `docs/quality/performance.md` for the measurement, and the Raspberry Pi note
    if measured.

## Sound audit (2026-12-28, read-only, for the owner)

The owner asked (16:14) to check how sound is found and cached, whether the docs match, and what
that means for sprites. Every claim below cites the code at the base of this branch.

**How a sound is found.**
- A short name is looked up in the active scene's `SOUND_DIRECTORY` only (`scenes/scene.py:4515`,
  default `'sounds'`), made absolute against the game's package directory
  (`audio/engine.py:953-961`; an absolute value is used as is, `engine.py:956-957`). The order is
  path reference, then names registered by `add_effects`, then the directory
  (`audio/library.py:1540-1553`); no directory means `KeyError` (`library.py:1546`). The directory
  index resolves one directory (`audio/assets.py:1792-1812`).
- **There is no engine fallback.** Nothing looks a name up anywhere but the game's directory. A
  game's own name never shadows an engine sound, because engine sounds have no names in that
  space.
- `engine_sound` takes an `Instrument` built in code, not a name (`library.py:1042-1078`,
  `engine.py:486-505`). Its callers are the CRT power-on (`crt_power_on_sound.py:322`), the fill
  (`audio/cache_inventory.py:412`) and the reference-render guard
  (`testing/engine_sound_renders.py:67`); the list is `audio/engine_sounds.py:28-58`. It marks
  the sound `is_engine_sound = True` (`library.py:1071`).

**How a sound is cached.**
- The folder is chosen by that flag: `_disk_for` returns the engine layer for an engine sound
  and the game's for any other (`library.py:1196-1205`). The game's folder is
  `<root>/<game>/sounds/<render version>/` (`audio/disk_cache.py:173-194`), the engine's
  `<root>/engine/sounds/<render version>/` (`disk_cache.py:197-207`, limit 8 MB at `:157`; a game
  may not be named `engine`, `:191-193`), the game's limit 64 MB (`:149`). Both layers and the
  version sweeps are made in `_disk_layers` (`engine.py:111-170`).
- The game name is `game_package(game=game_engine.game)`, the scene class's top-level package
  (`scenes/scene.py:2137`, `replay/tools/identity.py:170-183`); with no engine, `no-game`
  (`engine.py:178`, used at `scene.py:2137`).
- Engine sounds always compile and ignore the cache mode (`library.py:1027`), as the docs say.

**Does it work the way the owner describes (game first, then engine)?** No. For sound, the game's
sounds and the engine's never compete: they are found by different routes (a name in the game's
directory; an instrument the engine builds), and a flag, not a lookup, picks the cache folder.
The game-first-then-engine rule exists for **fonts** (`fonts/resolver.py:1-9`).

**Do the docs match the code?** Mostly yes. Checked and matching: the short-name directory and
its default (`docs/architecture/sound.md:69-73`, code above); effects before the directory
(`sound.md:143`, `library.py:1542`); the folder layout, limits, the engine folder's "own version
and the newest other" and the fill (`sound.md:304,313-317,332`, code above); engine sounds exempt
from `none` and shared across contexts (`sound.md:495-512`, `library.py:1027`); CLAUDE.md's sound
section agrees. Gaps, to report not fix:
1. **`no-game` is documented only in code** (`engine.py:178`, `cache_inventory.py:81`,
   `sound_cache_tools.py:14`), not in `sound.md` or CLAUDE.md.
2. **`SOUND_DIRECTORY` may be absolute** (`engine.py:956-957`); `sound.md:69-70` says only
   "relative to the scene's package directory".
3. **Nothing in the docs says engine sounds are not findable by name and that names have no
   engine fallback**, which is exactly what the owner assumed otherwise. One sentence in
   `sound.md`'s "Short names and paths" would settle it.
4. **A flag chooses the folder** (`is_engine_sound`), which is the opposite of what the owner wants
   for sprites; the docs call it "those `engine_sound` asks for" (`sound.md:304`), which is true
   but is not a lookup rule.

**How it applies to sprites.**
- Sprites are found **by path only**: `SpriteFactory.load_sprite(filename=...)` takes a path, and
  with none loads the engine's raspberry from `glitchygames/assets/` (`sprites/factory.py:30-59,
  191-200`); games pass paths built from their own package (for example
  `zombies_aint_my_neighbors/neighbor.py:115`, `channel_changer.py:27,50`,
  `clockwork_keep/sprite_art.py:36`). There is no sprite directory attribute, no short name and no
  engine fallback: the engine's assets are reached today by the default and by Bitmappy's icon
  (`bitmappy/editor_setup.py:149`). So a game-first-then-engine lookup of sprite *files* does not
  exist to be copied.
- The cache, though, is keyed by the text's hash, so game-first-then-engine applies cleanly to
  the **cache folder**: read the game's folder, then the engine's; the text is the same compile
  in both, so precedence changes which copy is read, never the sprite (decision 8). What the
  loader can decide on is the source file's path, which sound has no equivalent of: an engine
  sprite is a file inside the engine package's directory, so it is written to `engine/` (once for
  every game), and read from there by any game.

**Gaps the owner picks from** (the owner's answers, 2026-12-28, are in decision 8 and the "Owner
decisions" below): the sound docs' gaps 1-3 are fixed in their own item, not in this plan; sprites
keep loading by path with the cache reading the game's folder then the engine's and an engine file
recognized by its path; by-name sprite lookup is not added.

## Where sprites differ from sounds

Everything else follows the sound cache (as the audit found it): per-game folders and the `engine` folder, the root variable
and its three states, the harness setting, the fixture, the lock and atomic write, a read that
writes nothing, the limits (64 MB a game, 8 MB the engine), the five tools, the browser mount,
replay-local mode, a version folder per compile. Where it cannot:

0. **A path, not a flag, picks the engine folder.** Sounds choose it by a flag on the sound
   (`is_engine_sound`) because engine sounds are code; sprites are files, so a source file inside
   the engine package's directory is the engine's, and reads go game's folder then engine's
   (decision 8).
1. **A sprite is not always the loading game's own.** A game's sounds come from its own declared
   `SOUNDS`, so its folder always holds that game's sounds. A sprite file can come from
   anywhere: another package's file, Bitmappy's library (`bitmappy/resources/sprites/`, app data
   the editor browses and any game or tool may open), a file a player drags in, an AI-spawned
   text. So the folder is **whoever loads it** (the running game), never who owns the file; the
   alternative, a folder per file owner, is exactly the reconciling across namespaces the owner
   does not want. A library sprite opened from Zombies is stored under `zombies_.../sprites/`,
   from Bitmappy under `bitmappy/sprites/`: stored twice, as decided. `sprite-cache-fill` for a game
   fills the sprite files its own package holds (found by content); for Bitmappy that includes its
   library, which is its package data. Other games' use of library sprites is cached on first load.
2. **No declared list.** Sounds have `Scene.SOUNDS` for `fill`; sprites are found by content
   under a package's sprite folders (`testing.sprite_files.sprite_files_by_content`).
3. **A sprite compile can be refused the disk** (decisions 6 and 7: it warned, its loading class
   overrides a loader step, its metadata does not round-trip); a sound compile never is. Those
   stay in the memory cache and compile every launch.
4. **The file is not a WAV.** No standard format holds frames with their surface formats, so the
   file is a small container (`.gsc`) of a JSON block and a zlib block, with an end-of-file digest;
   sound files are plain WAVs any reader opens, with a private peak chunk.
5. **The version guard is exact.** The sound render version tolerates small differences in
   reference renders (the owner's choice A, 2026-12-03); a compile must be pixel-exact, so the
   guard compares fingerprints exactly.
6. **No `none` mode.** `--sprite-cache` is `ram` or `disk`: the memory layer is how sprites share
   frames, so it cannot be turned off the way a sound's compile-every-play mode can.

## Build order (sub-steps, each its own reviewed item)

0. Stage the measurement as `scripts/benchmark_sprite_cache.py`, after
   `benchmark_sound_cache.py` (the per-stage split above; the cold and warm disk reads and, on
   Linux, `posix_fadvise` cold reads), so every later number is reproducible. Run on the Mac and a
   Raspberry Pi (never touching `~/glitchygames-measure`), unqueued, load recorded.
1. Split the compile into "text to plan" and "plan to frames" and replace the `set_at` frame images
   with the array builder. No cache yet. The shipped sprites' pixel fingerprints
   (`tests/test_repository_sprite_pixel_fingerprints.py`) and the conservation test of
   `TestSharedFrames` prove nothing changed; report the in-process gain (this step may merge
   alone and may be all some launches need).
1b. **Its own item and its own PR, shipped before any sprite-cache file is written** (the owner,
   2026-12-28): extract the shared kit (`disk_cache_files.py`, `cache_inventory_kinds.py`) from the
   sound cache, behavior unchanged. The sound cache's existing tests pass untouched, and a test
   pins that sounds and sprites use the one implementation. It is independent of step 1 and may
   go before or beside it.
   Built (branch `fix/disk-cache-code-shared-out-of-audio`): the sound cache's public names and
   report models (`sound_count`, `removed_sounds`, `SOUND_CACHE_ROOT_VARIABLE`) are unchanged, as its
   tests are, so the sound reports stay sound-named and wrap the shared walk's generic
   `FoundFolder`/`RemovedTotals`; each cache keeps its own write-observer list (module state, one
   audited row each) and the shared functions act on it; the file read stays with each cache.
2. The disk layer and the file format (`sprites/disk_cache.py`) with its read and write tests,
   behind a call that nothing makes yet.
3. `load_text` consults the disk layer between the memory cache and the compile; `--sprite-cache`,
   the environment variable, the harness setting, the fixture, the replay-local proof (cold and
   warm goldens).
4. Measure the real read against the prototype (decision 5's choice of stored or rebuilt
   surfaces), the Pi, and the Zombies launch with slice A in; record in `docs/quality/performance.md`.
5. `cache_inventory.py` and the five tools.
6. The browser: mount, observer, the headed-Chrome measurement, and the on or off choice.

## Risks

- Disk size for large sprite sets (mascot-demo is 71 MB raw): compression is the answer, and each
  game's 64 MB limit prunes its own folder only; a game that outgrows it would thrash, so the
  limit is a constant in one place and `list` shows it. A sprite two games load is stored twice
  (the owner's choice); the engine's own sprites are stored once in `engine/` (the path test, decision 8).
- A load made where the slot was never set (a library caller in a thread or context the engine did
  not build) would write to `no-game`: harmless, and `list` shows it.
- A silent mismatch between the file and the compile: the equality test over every sprite in the
  repository and the end-of-file digest are the guards; `verify` can also recompile and compare
  (an option on the verify tool, not the default: it is as slow as no cache).
- The cache hiding a compile bug: a developer changing the compiler must bump the version; the
  guard (decision 12) is what makes that automatic, and `--sprite-cache ram` shows the uncached
  behavior.
- The compile split touches the loader of every sprite: step 1 is therefore its own item, gated by
  the repository's sprite fingerprints, the shared-frames conservation test and Bitmappy's
  editing tests (callers found with `git grep` of every changed name, as the brief requires).
- First-visit cost in the browser (a write to IndexedDB per sprite): measured in step 6 before it is
  turned on.

## Owner decisions (2026-12-28)

The owner approved the plan as written, with these answers to its open questions:

1. **A directory per game** (the owner, by voice, 2026-12-28: "I still want a directory per game
   that has the source of truth files in it, and the first time they load will take the hit, but
   then after that it should load from the cache"; confirmed through the question prompt: per-game
   cache folders). The sprite files stay in each game's package as the only truth and are never
   changed; the first load of each compiles and writes its built copy to
   `<cache root>/<game>/sprites/<compile version>/`, every later launch reads it, and it rebuilds
   itself when the text changes. A game's cache is cleared or sized alone; a sprite two games load
   is stored twice. This replaces an earlier answer of one shared pool. The reason, in the owner's
   words: "I don't want to deal with reconciling that across um, namespaces." And the method:
   "We already have, we do this for sound as well. Do it the same way we do for sound." So the
   sound cache is the model in every respect and its code is shared, not copied (decision 1);
   the few places sprites differ are listed in "Where sprites differ from sounds".
2. **Step 1 (the compile split and the array builder, no cache) first and alone**, as its own item,
   proven byte-identical on every shipped sprite; the disk cache (steps 2-6) follows one item at a
   time.
3. **Browser off** until step 6's headed-Chrome numbers show the cache pays.
4. **A new page, `docs/architecture/sprite_cache.md`**, like `sound.md` for the sound cache.
5. **Its own variable, `GLITCHYGAMES_SPRITE_CACHE_ROOT`**; no shared cache root now.
6. **zlib level 1** on the stored planes.
7. **Bitmappy's library sprites follow the loading game**, not a folder of their own (a library
   sprite opened from Zombies is stored in Zombies' folder, opened in Bitmappy in Bitmappy's).
8. **Cache lookup: game's folder, then the engine's; an engine sprite is recognized by its path**
   (the owner, by voice, 2026-12-28 16:13: "I want it to work the same way as the sound caching,
   where if a sound exists or a sprite exists that is part of the game, that takes precedence. If
   it doesn't exist, it checks the engine. If the engine has it, it loads that one. That way, we
   don't need that is engine or engine sprite variable or whatever."). Told by the audit that
   sound does not work game-first (a flag picks its folder; fonts do), the owner chose "Cache:
   game then engine": sprites keep loading by path, the cache reads the game's folder then the
   engine's and writes the game's, and a file inside the engine package's directory goes to
   `engine/` by the path test. No keyword, no name lookup, no `SPRITE_DIRECTORY`. The
   `engine_owned` keyword accepted earlier the same day is withdrawn.
9. **The shared-code refactor (step 1b) is its own item and PR, first**, proven by the sound
   cache's tests passing unchanged.
