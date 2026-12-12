# Engine Sound Cache Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The engine's own sounds are compiled once per machine into one engine folder and read
back by every game and every later launch.

**Architecture:** A second `DiskSoundCache`, for `<root>/engine/sounds/<render version>/`, is
built beside the game's by `audio/engine.py` and handed to the library, whose `_compile_shared`
reads and writes engine sounds (`Sound.is_engine_sound`) through it. A launch keeps the engine
folder's two newest render versions (its own always). A reference-render test, its figures kept
per render version, fails a render change until `AUDIO_RENDER_VERSION` is bumped.

**Tech Stack:** Python 3.15 (parses as 3.14), numpy, pydantic, pytest with pytest-mock, tomllib
(read) and tomlkit (write), filelock.

**Spec:** plans/2026-12-03-engine-sound-cache.md (approved by the owner, 2026-12-03). Its to-do:
plans/future-work.md, "The engine's own sounds cached once, for every game".

## Global Constraints

- The engine folder is `<root>/engine/sounds/<render version>/`; a game folder named `engine` is
  refused.
- Engine-owned is only what engine code requests through `engine_sound`; game sounds never move.
- No game's prune touches the engine folder; `sound-cache-clear --game X` leaves it; a full clear
  removes it; a stale-only clear removes its older render versions.
- A launch keeps the engine folder's own render version and the newest other one, removing the
  rest; it never removes its own version.
- The guard's figures are kept per render version; the recorder refuses to change a version
  already recorded.
- The browser gets the engine folder by the same code, no platform branch.
- Disk cache rules unchanged (`audio/disk_cache.py` 1-7): checked reads, temporary-file-then-rename
  writes under the write lock, a hit writes nothing.
- Project rules: uv only; no `assert` outside tests (`glitchygames.checks.required` or a raise);
  data classes are frozen pydantic models (`extra='forbid'`); TOML written with tomlkit, read with
  tomllib; keyword arguments; full names; tests in pytest style with `mocker`, real files under
  `tmp_path`; 100% branch coverage; ruff, then ty and basedpyright (`nox -s static-analysis`), then
  tests. Commit with `SKIP=replay-metrics`, paths as an array, each git step ending `|| exit 1`,
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`; never stage `src/demos/zombie-demo/`
  or `quality/replay-ledger/`; never push.

## Review Focus

- A cache root unset (the harness, an empty `GLITCHYGAMES_SOUND_CACHE_ROOT`): no engine disk is
  built and engine sounds still compile in memory, nothing written. Pinned in Task 3.
- A damaged engine file: read as a miss, compiled again and replaced, never trusted. Pinned in
  Task 3.
- Two games at different mixer rates: each writes its own engine file (the rate is in the key);
  neither overwrites the other. Pinned in Task 3.
- The engine folder at its limit: the engine's prune removes only engine files, the game's prune
  only the game's. Pinned in Task 3.
- The browser (`sys.platform` is the browser's): the engine cache is built and used as on the
  desktop. Pinned in Task 3.

---

### Task 1: The engine folder, its limit, and the one list of engine sounds

**Files:**
- Modify: `src/glitchygames/audio/disk_cache.py` (the folder name, its limit, the naming function,
  the refusal in `sounds_directory`, rule 1's text)
- Create: `src/glitchygames/audio/engine_sounds.py`
- Test: `tests/audio/test_disk_cache.py`; create `tests/audio/test_engine_sounds.py`

**Interfaces:**
- Produces: `ENGINE_CACHE_FOLDER: Final[str] = 'engine'`;
  `ENGINE_DISK_CACHE_LIMIT_BYTES: Final[int] = 8 * 1024 * 1024` (the spec leaves the value to the
  builder: 8 MiB holds the CRT's 403 KiB at the four rates games use, ten times over);
  `engine_sounds_directory(*, root: Path, render_version: int) -> Path` returning
  `root / 'engine' / 'sounds' / str(render_version)`; `sounds_directory(..., game='engine')` raises
  `ValueError`.
- Produces: `EngineSoundRequest` (frozen pydantic: `name: str`, `instrument: Instrument`,
  `pitch: float | None`, `length: float`) and `engine_sound_requests() -> tuple[EngineSoundRequest,
  ...]`: every engine-owned sound, one per name, today the CRT schedule's over every
  `BackgroundPattern` (import `crt_power_on_sound` inside the function: it imports the audio
  package). Check the field types against `CrtSound` and match them.

- [ ] **Step 1: Write the failing tests**
  - `test_the_engine_folder_sits_beside_the_games`: `engine_sounds_directory(root=tmp_path,
    render_version=3) == tmp_path / 'engine' / 'sounds' / '3'`.
  - `test_no_game_may_be_named_engine`: `pytest.raises(ValueError, match='engine')` on
    `sounds_directory(root=tmp_path, game='engine', render_version=1)`.
  - `test_the_engine_sounds_are_every_crt_power_on_sound_once`: the names of
    `engine_sound_requests()` equal the set of every CRT sound name over every `BackgroundPattern`,
    with no name twice.
- [ ] **Step 2: Run them; expect import or attribute errors.**
  `uv run pytest tests/audio/test_disk_cache.py tests/audio/test_engine_sounds.py -q --dummy-only --no-cov`
- [ ] **Step 3: Implement the constants, `engine_sounds_directory`, the refusal (its message names
  the engine folder), `EngineSoundRequest` and `engine_sound_requests`; rule 1 in the module
  docstring says engine sounds go to the engine folder.**
- [ ] **Step 4: Run them; expect pass. Then ruff, `nox -s static-analysis`.**
- [ ] **Step 5: Commit** (`disk_cache.py`, `engine_sounds.py`, both test files).

### Task 2: The launch keeps the engine folder's two newest render versions

**Files:**
- Modify: `src/glitchygames/audio/cache_inventory.py`
- Test: `tests/audio/test_cache_inventory.py`

**Interfaces:**
- Consumes: `ENGINE_CACHE_FOLDER`, `engine_sounds_directory` (Task 1).
- Produces: `keep_newest_engine_versions(*, root: Path | str, render_version: int) -> ClearReport`:
  removes every engine version folder but `render_version`'s and the newest other one (by number),
  then any empty `engine/sounds` and `engine` folders, reporting as `clear` does.

- [ ] **Step 1: Write the failing tests** (version folders made with one small file each):
  - `test_a_launch_keeps_its_own_and_the_newest_other_engine_version`: versions 3, 5, 6 present,
    `render_version=6`: 5 and 6 remain, 3 is gone, the report counts 3's sounds.
  - `test_a_launch_on_an_older_version_keeps_its_own`: versions 4, 6, 7 present,
    `render_version=4`: 4 and 7 remain.
  - `test_a_lone_engine_version_is_kept`: only 2, `render_version=5`: 2 remains.
  - `test_the_games_folders_are_never_touched`: a game's stale folder survives.
  - `test_clearing_a_game_leaves_the_engine_folder` and
    `test_a_full_clear_removes_the_engine_folder` and
    `test_a_stale_only_clear_removes_the_engine_folders_older_versions`: through `clear` (which
    already walks `inventory`; these pin it).
  - `test_the_inventory_lists_the_engine_folder_as_its_own_entry`: `inventory` shows a folder
    whose `game == 'engine'`.
  - `test_verify_checks_the_engine_folders_files`: a damaged file in the engine folder is reported
    by `verify()` and by `verify(game='engine')`.
- [ ] **Step 2: Run; expect `keep_newest_engine_versions` missing.**
- [ ] **Step 3: Implement it.**
- [ ] **Step 4: Run; pass; ruff; static analysis.**
- [ ] **Step 5: Commit.**

### Task 3: Engine sounds read and written through the engine cache

**Files:**
- Modify: `src/glitchygames/audio/engine.py` (`_disk_layer`, and its caller at line ~381),
  `src/glitchygames/audio/library.py` (`AudioLibrary.__init__` ~853, `_compile_shared` ~1153)
- Test: `tests/audio/test_sound_cache.py`

**Interfaces:**
- Consumes: Tasks 1 and 2.
- Produces: `_disk_layers(*, game_name: str, root: Path | None) -> tuple[DiskSoundCache,
  DiskSoundCache] | None` (the game's, the engine's; None with no root), replacing `_disk_layer`:
  it sweeps the game's stale versions as today and calls `keep_newest_engine_versions`.
  `AudioLibrary.__init__(..., disk=..., engine_disk: DiskSoundCache | None = None)`: prunes it as
  it prunes `disk`. In `_compile_shared` an engine sound (`sound.is_engine_sound`) uses
  `engine_disk`, every other sound `disk` (a recorded file uses neither, as today).

- [ ] **Step 1: Write the failing tests** (the `disk_sound_cache` fixture or a `tmp_path` root;
  two "games" are two `AudioEngine`s with different `game_name`s and one root):
  - `test_an_engine_sound_is_written_to_the_engine_folder_not_the_games`: after one engine's
    `engine_sound(...)` for a CRT request, its file is under `engine_sounds_directory` and nothing
    is under the game's folder.
  - `test_another_game_reads_the_engine_sound_back`: a second engine (new process state, as the
    file's existing tests make one) gets the same request as a disk hit, no compile, and samples
    and peak equal to a fresh compile's.
  - `test_a_games_prune_leaves_the_engine_folder`: the game's cache at a tiny limit prunes; the
    engine file remains.
  - `test_the_engine_prune_touches_only_engine_files` (Review Focus).
  - `test_two_mixer_rates_write_two_engine_files` (Review Focus).
  - `test_a_damaged_engine_file_is_compiled_again_and_replaced` (Review Focus).
  - `test_without_a_cache_root_engine_sounds_compile_in_memory_only` (Review Focus).
  - `test_the_browser_builds_and_uses_the_engine_cache` (Review Focus: patch `sys.platform` in
    `disk_cache` to its `BROWSER_PLATFORM`).
  - `test_a_launch_keeps_the_engine_folders_two_newest_versions`: with engine versions
    `AUDIO_RENDER_VERSION - 2` and `- 1` present (made by hand), building an `AudioEngine` leaves
    its own and `- 1`, and removes `- 2`.
  - `test_a_second_writer_of_an_engine_sound_logs_no_warning`: a held `FileLock` on the engine
    file's lock during a request, released after: no WARNING record, the sound installed.
- [ ] **Step 2: Run; expect failures (engine sounds still land in the game folder).**
- [ ] **Step 3: Implement `_disk_layers`, the library parameter and the routing.**
- [ ] **Step 4: Run `tests/audio` on both drivers (`uv run pytest tests/audio -q`); pass; ruff;
  static analysis.**
- [ ] **Step 5: Commit.**

### Task 4: Fill, the tools, and the sound-peaks test

**Files:**
- Modify: `src/glitchygames/audio/cache_inventory.py` (`fill`),
  `src/glitchygames/replay/tools/sound_cache_tools.py` (output naming the engine folder),
  `tests/test_workspace_sound_peaks.py`
- Test: `tests/audio/test_cache_inventory.py`; the tools' existing test file for
  `sound_cache_tools`

**Interfaces:**
- Consumes: `engine_sound_requests`, `engine_sounds_directory`, `ENGINE_DISK_CACHE_LIMIT_BYTES`.
- `fill(*, root, game_name, sounds) -> FillReport` keeps its signature: it requests
  `engine_sound_requests()` (in place of building the CRT schedule itself) and writes engine
  sounds to the engine folder, game sounds to the game's; `FillReport` counts both (an engine sound
  already on disk is "kept", so the second game's fill writes none).

- [ ] **Step 1: Write the failing tests:**
  - `test_two_games_fills_write_each_engine_sound_once`: fill game A then game B under one root:
    the engine folder holds each engine sound once, neither game folder holds one, and B's report
    writes no engine sound.
  - Tools: `sound-cache-list` (or the tool printing the inventory) names the engine folder;
    `sound-cache-clear --game A` output and effect leave it.
  - In `test_workspace_sound_peaks.py`, the folder count expects the games plus the engine folder,
    and the CRT sounds are read from the engine folder.
- [ ] **Step 2: Run; expect failures.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run `tests/audio`, the tools' test file and `tests/test_workspace_sound_peaks.py`;
  pass; ruff; static analysis.**
- [ ] **Step 5: Commit.**

### Task 5: The reference-render guard

**Files:**
- Create: `src/glitchygames/testing/engine_sound_renders.py` (render figures, the recorder, a
  `python -m` entry), `tests/audio/fixtures/engine_sound_renders.toml`,
  `tests/audio/test_engine_sound_renders.py`

**Interfaces:**
- Consumes: `engine_sound_requests` (Task 1); the library's compile at a given sample rate (as
  `fill` and the peaks test reach it, through an `AudioEngine` with no channels).
- Produces: `GUARDED_SAMPLE_RATES: Final = (22050, 32000, 44100, 48000)` (the peaks test's
  `MIXER_RATES`); `BLOCK_SAMPLES: Final = 1024`; `render_figures(*, sample_rate: int) ->
  dict[str, list[tuple[float, float]]]` (per engine sound name, per block: peak, RMS of the float
  samples); `record(*, path: Path, render_version: int) -> None`: adds that version's figures for
  every guarded rate; raises `ValueError` if the version is already in the file (a changed render
  goes under a new version). Fixture layout: one table per render version, then per rate, then per
  sound name, an array of `[peak, rms]` pairs; written with tomlkit, read with tomllib.
- Tolerance: `TOLERANCE: Final = 1e-9` absolute on each figure as the starting value; the test must
  pass on all three CI operating systems (raise it only to what CI shows, and say so in its
  comment) and must fail on a planted 0.1 dB gain change (a factor of 10 ** (0.1 / 20)).

- [ ] **Step 1: Write the failing tests:**
  - `test_the_engine_sounds_render_as_recorded_for_this_render_version`: for each guarded rate,
    `render_figures` matches the fixture's current-version figures within `TOLERANCE`; a missing
    version fails naming `AUDIO_RENDER_VERSION` and the recorder's command.
  - `test_the_recorder_adds_a_new_version`: into a copy of the fixture under `tmp_path`.
  - `test_the_recorder_refuses_a_recorded_version`: `pytest.raises(ValueError)`, the file unchanged.
  - `test_a_planted_render_change_fails_the_guard`: figures of renders scaled by the 0.1 dB factor
    fall outside `TOLERANCE` of the recorded ones.
- [ ] **Step 2: Run; expect the module missing.**
- [ ] **Step 3: Implement the module; record version 1's figures with
  `uv run python -m glitchygames.testing.engine_sound_renders`; commit the fixture.**
- [ ] **Step 4: Run; pass; ruff; static analysis.**
- [ ] **Step 5: Commit.**

### Task 6: Docs and records

**Files:**
- Modify: `CLAUDE.md` (Sound Synthesis: the disk layer's folders, one sentence; the file is at its
  360-line limit, so replace words rather than add a line), `docs/architecture/sound.md`,
  `plans/future-work.md` (the to-do marked done, pointing to both plans), the `sound-cache-*`
  tools' help text where it describes folders.

- [ ] **Step 1: Write the docs; grep every `.md` and the tools' help for "game's own folder" or
  `sounds/<render version>` and make each say where engine sounds go.**
- [ ] **Step 2: Whole suite on the dummy driver (`uv run pytest --dummy-only`), 100% coverage;
  `nox -s static-analysis`.**
- [ ] **Step 3: Commit.**
