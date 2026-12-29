# Sprite cache

Compiled sprites are shared in memory (`ENGINE_SPRITE_CACHE`,
`src/glitchygames/sprites/compiled_sprites.py`): the first load of a sprite file's text builds its
frames and every later load of that text shares them. The disk layer keeps that compile in a file
too, so a launch after the first can skip the TOML parse and most of the frame building. The
design is in
[the persistent sprite compile cache plan](https://github.com/terrysimons/glitchygames/blob/main/plans/2026-12-28-persistent-sprite-compile-cache.md);
it is the sound cache's model ([Sound](sound.md)), and shares its code.

!!! warning "Built so far: the layer and its file format (build step 2)"
    `src/glitchygames/sprites/disk_cache.py` reads and writes the files, but **nothing calls it yet**:
    `AnimatedSprite.load_text` does not consult it, `--sprite-cache` and the harness's root
    setting do not exist, and no file is written by running a game. What follows describes what
    the module does when called. The later steps (the `load_text` call, the measurements, the
    inventory and tools, the browser) are in the plan's build order.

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
(`pixel_row_repairs`), a frame whose rows the load did not keep, a compile the file cannot hold,
or one whose JSON block does not read back equal to what was written (a `game_tables` value JSON
cannot return, such as a TOML date). Those stay in the memory cache and compile every launch.

## Sizes and times

Measured 2026-12-28 on the Mac (dummy driver, load average about 13, so read the ratios):

| What | Files | TOML | Cache files | Compile | Write | Read |
|---|---|---|---|---|---|---|
| Shipped games, apps, engine assets | 111 | 2.52 MB | 0.27 MB | 327 ms | 51 ms | 212 ms |
| mascot-demo | 43 | 26.6 MB | 1.78 MB | 2,645 ms | 497 ms | 1,712 ms |

The read rebuilds surfaces, so it is faster than a compile by less than the plan's prototype (a
`frombuffer` read) predicted; step 4 decides whether to store them.
