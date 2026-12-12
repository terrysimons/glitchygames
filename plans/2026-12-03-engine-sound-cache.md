# The engine's own sounds cached once, for every game: design

Status: design, for the owner's approval (2026-12-03). Branch `feature/mascot-demo`. The to-do it
answers: plans/future-work.md, "The engine's own sounds cached once, for every game (the owner,
2026-11-29)". The plan follows in its own file once this is approved.

## Intent

What the engine owns is compiled once per machine and reused: a later run, and every other game,
reads it back instead of compiling it at boot (the owner, 2026-11-29). The CRT power-on's six
sounds are the first; UI, pause-screen, transition and console sounds join as the engine gains
them. Today the disk cache keeps a copy in every game's folder (113 files, 47 distinct sounds
across the 12 workspace games; the 6 CRT sounds, 403 KiB, are in all 12, about 4.4 MB
duplicated); in memory they are already compiled once per process (`AudioLibrary.engine_sound`,
`ENGINE_SOUND_CACHE`).

## Goals

- The engine's own sounds live in one engine folder, `<root>/engine/sounds/<render version>/`,
  beside the games' (`<root>/<game>/sounds/<render version>/`).
- Any game's first launch on a machine writes them there; every later launch of any game reads them.
- A render change cannot reach every game unnoticed: a test fails until `AUDIO_RENDER_VERSION` is
  bumped (the owner's choice A, 2026-12-03: tolerant reference renders).

## Non-goals

- Game sounds do not move or pool: each game's stay in its folder, under its own limit (the owner's
  2026-11-15 decision, `audio/disk_cache.py` rule 1). Engine-owned is only what engine code
  requests through `engine_sound`, never a game sound that happens to match.
- No change to the memory cache, or to the rate in each sound's key (`SoundSpec.sample_rate`:
  games at different mixer rates never overwrite each other).
- No migration: the CRT copies already in each game's folder are left; a cache clear removes them
  (decided in the conversation, 2026-12-03).

## Anti-goals

- A game's limit or prune touching another game's, or the engine's, files.
- A changed render served from the engine folder because the version was not bumped.
- A cached engine sound differing from a fresh compile (replays must get the same samples).

## Constraints

- Disk cache rules stay as they are (`audio/disk_cache.py`): one WAV per sound with its exact peak,
  every read checked, writes to a temporary file then renamed under a write lock, a hit writes
  nothing (SD-card wear), the root explicit (`GLITCHYGAMES_SOUND_CACHE_ROOT`; empty in the test
  harness, so no disk layer there unless the `disk_sound_cache` fixture gives one).
- Tests: real files under `tmp_path`, the 100% coverage gate, ty and basedpyright on the tests.

## Approaches (the owner picked 1, 2026-12-03)

1. **A second disk cache for the engine folder** (picked). `audio/engine.py` builds a
   `DiskSoundCache` for the engine folder beside the game's, with its own small limit and its own
   sweep of older render versions; the library holds both and `_compile_shared` uses the engine one
   for an engine sound. All the disk machinery is reused; the per-game limits are untouched.
2. One cache spanning both folders, routing by owner inside `DiskSoundCache`: mixes two limits and
   two prunes in one object, the entanglement the per-game rule exists to prevent.
3. One machine-wide engine cache per process, like `ENGINE_SOUND_CACHE`: new module state needing
   a `ContextSlot` and a process-state audit row, for nothing a second disk handle per audio engine
   does not already give.

For the render guard (the owner picked A): A, tolerant reference renders; B, exact byte hashes
(strictest, but no rendered audio is pinned anywhere today and CI spans macOS, Linux and Windows,
whose math libraries may differ in the last bit); C, the engine version in the folder's key
(separately installed games on different engine builds never share, but forgetting the bump
during development stays unguarded).

## What the owner decided (as decided)

- The engine folder: `<root>/engine/sounds/<render version>/`, beside the games', with its own
  small limit (2026-11-29).
- No game's prune touches it. `sound-cache-clear --game X` leaves it; a full clear removes it
  (2026-11-29).
- `cache_inventory` lists, verifies and fills it, `fill` filling it once per run, not once per game
  (2026-11-29); `tests/test_workspace_sound_peaks.py` reads it (2026-11-29).
- Engine-owned is what engine code requests through `engine_sound` (2026-11-29).
- Approach 1 (2026-12-03); render guard A (2026-12-03).
- A launch keeps the engine folder's two newest render versions, its own always among the kept
  (2026-12-03; the builder check's case: game A on version 5 and game B on version 6 alternating
  would otherwise recompile and rewrite at every boot).

## The design

- **The folder.** `disk_cache.py` gains a function naming the engine folder, `<root>/engine/sounds/
  <render version>/`. A game folder may not be named `engine` (the game-name check refuses it, so
  no game can share the engine's folder): my call, 2026-12-03.
- **The browser too.** The browser has a disk layer (Pyodide's files on IndexedDB at the cache root,
  `audio/disk_cache.py` rule 7; `audio/engine.py` builds a `DiskSoundCache` there whenever the root
  is set), so it gets the engine folder by the same code, with no platform branch: games served
  from one site share one engine folder there (my call, 2026-12-03: one shared code path).
- **Built with the game's.** Where `audio/engine.py` builds the game's `DiskSoundCache` (and sweeps
  that game's older render versions) it also builds the engine's, with its own limit. The engine
  folder is shared by games that may carry different engine builds, so a launch does not sweep it
  as a game sweeps its own: it keeps its own render version's folder and the newest other one, and
  removes the older rest (the owner, 2026-12-03, "keep the newest two"; two builds alternating then
  never recompile each other's sounds). It never removes its own version, even when newer ones
  exist (my call). With no cache root (the harness, an
  empty `GLITCHYGAMES_SOUND_CACHE_ROOT`) neither exists, as today.
- **Used for engine sounds.** The library receives both caches; `_compile_shared` writes and reads
  an engine sound (`sound.is_engine_sound`, set by `engine_sound`) through the engine cache, every
  other sound through the game's. The game's prune never sees an engine file, and the engine's
  prune never sees a game file.
- **The engine's limit.** Small and named: the 6 CRT sounds are 403 KiB at one rate. The builder
  sets the value (a few MB leaves room for the coming UI, pause, transition and console sounds
  at the rates the games use) and names it beside `DISK_CACHE_LIMIT_BYTES`.
- **Cache operations** (`audio/cache_inventory.py`, the one API the `sound-cache-*` tools call):
  `inventory` lists the engine folder as its own entry (not a game); `verify` checks it, alone or
  with every game; `clear` with a game leaves it, a full clear removes it, and a stale-only clear
  sweeps its older render versions too; `fill` writes the engine's sounds once per call however
  many games it fills. The tools' output names the engine folder where it names games.
- **The engine's sounds, listed once.** `fill`, the reference-render test and the sound-peaks test
  all need every engine-owned sound; today each calls `crt_sound_schedule()`. One function returns
  them all (today the CRT schedule's), so a new engine sound is added in one place.
- **The render guard (choice A).** A test renders every engine-owned sound at the rates the games
  use and compares, per block of samples, the peak and the RMS loudness with reference figures
  stored in a small fixture file, within a tolerance. The fixture holds one set of figures per
  render version, and the test compares with the current `AUDIO_RENDER_VERSION`'s. The tool that
  records figures (a small script or test option, run deliberately) adds a version's figures and
  refuses to change a version already recorded: a changed render can only be recorded under a new
  version, so the guard cannot be satisfied by rewriting the figures alone (answered by the
  owner's choice A, "fails until the version is bumped"). The tolerance
  must pass on all three CI operating systems and fail on any change a listener could hear; the
  builder measures both, and shows the test failing on a planted render change.
- **Concurrent first launches.** Already quiet: a second writer of the same key waits for the lock
  (up to `WRITE_LOCK_TIMEOUT_SECONDS`), re-reads, and finds the first writer's file, a hit; if the
  wait runs out it logs at INFO ("another process holds its cache lock"), not a warning (read
  2026-12-03, `DiskSoundCache.write_lock`). Kept by a test, not changed.
- **Docs.** CLAUDE.md's Sound Synthesis paragraph (the disk layer's folders) and
  docs/architecture/sound.md describe the engine folder; the `sound-cache-*` tools' help names it;
  `audio/disk_cache.py`'s rule 1 says which sounds go where.

## Tests (behaviors)

- Two games' fills write each engine sound once, to the engine folder, and none to either game's
  folder.
- A second launch of another game reads the engine sounds from the engine folder (disk hits, no
  compile).
- A game's prune, at its limit, and a per-game clear leave the engine folder; a full clear removes
  it; a stale-only clear removes only its older render versions.
- A launch on a new render version writes a new engine folder and keeps the previous one; a
  launch with three versions present keeps its own and the newest other, removing the rest; a
  launch on an older version than two present keeps its own and the newest.
- A cached engine sound read back equals a fresh compile, sample for sample, and its peak.
- A same-key write by a second process while the first holds the lock logs nothing at WARNING and
  ends with the file read back.
- A game named `engine` is refused.
- The render guard passes on the current renders and fails on a planted render change; the
  recording tool refuses to change an existing version's figures and adds a new version's.
- `inventory`, `verify` and the tools list and check the engine folder; `test_workspace_sound_peaks`
  reads the engine sounds from it.

## Left to the builder

- How `fill`'s per-game signature fills the engine's sounds once per call, and the sound-peaks
  test's folder count (it counts top-level folders as games, which the engine folder changes).
- The engine limit's value; the fixture's format and location; the reference tolerance (measured,
  as above); the names of the new function, constant and fixture; how `inventory`'s report shows
  the engine entry.
