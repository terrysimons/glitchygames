# CLAUDE.md

Guidance for Claude Code in this repository. This file holds the commands, the layout and the
rules code must follow; the detail lives in `docs/architecture/` and in the module docstrings
named below (many say "whose docstring is the contract": read it before changing that module).

## Project Overview

GlitchyGames is a Python 3.14+ game engine on pygame-ce with an event-driven architecture, a
pixel-art editor (Bitmappy), example games, and exact gameplay recording and replay.

- Engine: `src/glitchygames/`. Workspace members (plans/2026-10-24-workspace-packages.md): games
  in `src/games/` (paddleslap, brave-adventurer, clockwork-keep, mr-muncher, drawing-fire,
  zombies-aint-my-neighbors), demos in `src/demos/` (dt, joystick, mascot, sound-board, text-input;
  mascot-demo-art, the owl art, has no console script), apps in `src/apps/` (bitmappy): each its own
  code and tests (recipe: docs/architecture/game_packages.md); each game also has a golden replay.
- Nothing at the repository root is importable as the package: tests and tools import the
  installed engine. A script importing `scripts.*` runs as `uv run python -m scripts.<name>`.
- Paths here are written from the repository root. Finished plans and resolved BUGS.md entries
  name locations as they were then (before #105 the engine was the root-level `glitchygames/`).
- The engine never imports a member, in source or tests, and no engine module or engine test
  reaches `scripts/` (enforced: `tests/test_workspace_config.py`, `tests/test_suite_collection.py`).

## Development Setup

```bash
uv sync --all-extras --all-groups --all-packages   # everything development uses
direnv allow        # optional: .envrc syncs on entry; installs CI's pinned syft/grype, PulseAudio
uv sync --upgrade --all-extras --all-groups --all-packages   # deliberate upgrade; review uv.lock
uv python pin 3.15.2   # optional: pin this checkout's Python (.python-version is ignored)
```

Everything runs on Python 3.15: the tests (`noxfile.TEST_PYTHONS`), every other nox session
(`noxfile.PINNED_PYTHONS`), the pre-push hooks and CircleCI (`PYTHON_VERSION`;
`test-python-3-15-macos`, `-linux`, `-windows`). Python 3.14 was removed (the owner, 2026-11-19);
it stays only the oldest the code must parse and type-check as (`requires-python`, ruff's
`target-version`, the type checkers' python version), because the browser builds' Pyodide 314 runs
it: nothing tests on 3.14, so keep to what 3.14 has. Move those to 3.15 when a Pyodide on 3.15
ships. The Linux job is split across six machines and Windows across three (`parallelism`), as the
suite alone ran past CircleCI's one-hour job limit on Linux. A split job's machines each run a
share (`GLITCHYGAMES_TEST_SPLIT`, `tests/circleci_test_split.py`), and a `coverage-combine-*` job
holds their coverage, combined, to 100%. Machines roll test order; Markdown-only PRs skip tests.

The packages are not on PyPI yet: outside the repository, `uv build --all-packages` and install
from `dist/` (extras: `games`, `apps`, `templates` for cookiecutter).

## Common Commands

```bash
pytest                      # full suite, 100% coverage; outside CI also on the native SDL driver,
                            # failing on any frame that differs (see Testing Guidelines)
pytest --dummy-only         # fast iteration: dummy driver only
                            # addopts already has -n auto and -p no:randomly (fixed order;
                            # nox -s test-random shuffles; GLITCHYGAMES_TEST_ORDER: noxfile.py)
ruff format src tests scripts noxfile.py
ruff check src tests scripts noxfile.py     # --select I --fix for import order
basedpyright                # pyrightconfig.json; the gate (enough heap): nox -s static-analysis
```

Nox (`nox -l` lists all; each session's docstring explains it):
- `format`, `lint` (aggregates), `static-analysis` (basedpyright + ty), `test` (`test-3.15`),
  `test-random` (shuffled order, the pre-push hook; `-- SEED` repeats one), `performance-test`
- `compare-drivers` (N-way driver matrix, 4 workers per run, `-- --workers auto` for every core;
  pre-push runs `-- --drivers native --fail-on-difference --workers auto
  --skip-when-frames-cannot-change`, skipped when every pushed path is docs, plans or CI config;
  docs/quality/driver_comparison.md), `test-linux-x11`, `test-linux-ci` (CircleCI Linux job, Docker)
- `replay-metrics` (measure every golden and demo into the pending ledger), `timer-report`,
  `measure-staged` (measure, upload the rows), `performance-upload` (upload what it left)
- `security-scan` (bandit, syft SBOM `docs/sbom.cyclonedx.json`; grype and license check: every
  tracked lock file; refuses syft/grype off CI's pin: `scripts/supply_chain_tools.py`; commit the
  regenerated SBOM with any `uv.lock` change; `.grype.yaml`, `scripts/check_licenses.py`: owner's)
- `build`, `build-wheel`, `build-binary` (stamp the commit into `_build_info.json` around the build)
- `coverage-combine-3.15` (a split CI job's machines' coverage data, `coverage-data/` or
  `-- DIRECTORY`, combined on the job's Python and held to 100%; installs only uv.lock's coverage)
- `docs-serve` (isolated env; refuses a taken address), `docs-deploy` (CircleCI runs it after
  every merge to main; refused unless HEAD is on origin/main), `code-complexity`

### Running games and tools

```bash
uv run paddleslap            # also brave-adventurer, clockwork-keep, mr-muncher, drawing-fire,
                             # zombies-aint-my-neighbors
uv run bitmappy              # dt-demo, joystick-demo, mascot-demo, sound-board-demo, text-input-demo
uv run glitchygames --help   # every recording/replay/measurement tool, with its options
uv run paddleslap --record-trace run.jsonl.gz
uv run paddleslap --replay-trace run.jsonl.gz --headless
uv run glitchygames verify   # every golden and bundled demo, headless (after nox -s font-cache)
```

Every tool is described once in `src/glitchygames/replay/tools/registry.py` (`TOOLS`) and is both
a flag on every game and a `glitchygames` subcommand with the same options; project settings come
from `[tool.glitchygames]` in `pyproject.toml`. A game may not define an argument that clashes
with a tool option. Reference: docs/architecture/gameplay_replay.md.

### Local AI service

Installed by Ansible (`ansible/ai_service.yml`; plans/lucid-circuit.md links the Linux plan), its
own project in `services/ai-service/` (own lock; `nox -s {lint,test}-ai-service`) sharing no code
with the engine. Games reach it only over 127.0.0.1:23231 through `src/glitchygames/ai_link.py` (its
docstring: where the service is, `service_locations()`, and Linux's core pinning) and `ai_host.py`:
on by default; off with `--no-lucid-circuit` (`feature_flags.py`: never a constant, never read at
import), `--headless`, in a replay or browser; the harness points it at nowhere
(`tests/test_ai_service_isolation_guard.py`). Backtick opens the AI console (`ai_console.py`):
read-only, but for `/sprite DESCRIPTION` (a recorded spawn event, `events/sprite_spawn.py`).

## Architecture Overview

### Core Engine Components

**GameEngine** (`src/glitchygames/engine/__init__.py`): one per running game
(`current_engine()`); pygame setup, display, argument parsing, O(1) event dispatch. Games log at
`--log-level warning` by default; every start logs the options block at CRITICAL (secrets
redacted). Argument rules: docs/architecture/argument_system.md.

**SceneManager** (`src/glitchygames/scenes/__init__.py`): runs the frame loop. Each frame: begin
(camera flags), logic (`Scene.dt_tick(dt)`), events, frame services (shake, rumble), camera aim
(`Scene.camera_target()`), world-sprite positioning and culling, render (`Scene.update()`,
`light_sprites()`, `LayeredDirty.draw()`), still-camera shake advance, present, `_finish_frame`
(pacing). The active scene is a `Scene` or None (docs/architecture/playback/how-a-frame-runs.md).

**Game Host** (`src/glitchygames/host.py`): a transparent outer game on every live run;
`HostSources` sits between the live doors and the recorder, so what the host adds or hides is
recorded. `GameHost.run_async` / `GameEngine.start_async` drive the loop one awaited tick at a
time (the browser).

**Exit Codes** (`src/glitchygames/exit_codes.py`): `ExitCode` IntEnum; never write the number in
code or tests. 0/64-70/73 equal `os.EX_*`; signals are 128 + N.

**Frame Pacing** (`src/glitchygames/timing.py`): `--timer-backend auto` (default) is `FastTimer`
with a measured sleep model; `pygame` is legacy. Default target 60.01 FPS (`--target-fps 0` is
uncapped); a scene may set `TARGET_FPS` and `MAX_FRAME_SECONDS`. `dt` is measured start to start
in `_finish_frame` only.

**World Space** (`src/glitchygames/world.py`, `camera.py`):
- A sprite with `COORDINATE_SPACE = CoordinateSpace.WORLD` keeps float `world_x`/`world_y`; the
  engine is then the only writer of its `rect` and owns its `visible`. Hide one with
  `hidden = True`, never `visible = False`.
- Never read a world sprite's `rect` in game logic (`dt_tick`, handlers): it is where it was last
  drawn. Use `world_x`/`world_y`, `snapped_world_position` or the collision rect.
- The pose rule: draw a sprite's pose (its image, so its hitbox) in `dt_tick`, before collision;
  `update()` runs after collision and does only visual work. Collision resolution also belongs
  in `dt_tick`.
- Camera: `camera.follow(target=..., axes=FollowAxes.X)` in `setup()`, or override
  `camera_target()`. Parallax layer draw functions must depend only on their arguments unless
  `animated=True`.
- Golden traces (`tests/world/test_golden_traces.py`): every difference from the pre-world-space
  baselines must be explained by exactly one `ExpectedDifference`. Never re-record the baselines
  to make a change pass.

**Clocks** (`src/glitchygames/clock.py`): every time read comes from here or `Scene.game_time`,
so replays serve the same values.
- `Scene.game_time` for gameplay timers; `frame_clock_seconds()` for animation and UI timing;
  `wall_clock_time()` for timestamps; `elapsed_seconds()` for throttles and timeouts;
  `measured_seconds()` for diagnostics only (never affects what is drawn, played or recorded);
  `raw_*` are the engine's own.
- Import the module (`from glitchygames import clock`, call `clock.raw_sleep(...)`), never a
  function by name, and never name a local `clock` where the module is imported (SceneManager's
  pacing without an engine timer is `fallback_pacing_timer`). `clock.py` is the only file that may use `time` or read `datetime` now.
- A function that waits or measures takes its sleep/counter as a parameter defaulting to None,
  resolved at call time. Tests pass a fake or patch `glitchygames.clock.<function>`, never `time`.

**Gameplay Recording and Replay** (`sources.py`, `live_sources.py`, `recording.py`, `replay/`,
`randomness.py`; docs: docs/architecture/gameplay_replay.md, docs/architecture/playback/):
- Doors: the engine takes events, frame time, polled input, devices, saves, clocks and the seed
  only through the active `EngineSources` (`LiveSources`, `HostSources`, `RecordingSources`,
  `ReplaySources`). `tests/test_engine_doors.py` fails on any bypass outside its allowlists.
- Polled input: `current_input()` returns the frame's immutable `InputSnapshot`. Never poll
  pygame or a device directly; enumerate and open devices only through
  `active_sources().devices()`. Games read `Scene.input_devices`
  (`src/glitchygames/input/input_devices.py`).
- Saves: `glitchygames.state.open_saves(app_name=...)`; replays use an in-memory sandbox.
- Randomness: draw only from named streams (`random_stream('name')`, `numpy_stream('name')`)
  seeded by `--random-seed`. Never `secrets`, `random.SystemRandom`, global `random.*` or an
  unseeded `np.random.default_rng()` in gameplay (`tests/test_unseeded_randomness_guard.py`).
- Engine code posts events with `recording.post_event`; code driving a game from outside its
  logic (supervisor, harness) uses `post_input_event`.
- A game whose state is drawn rather than kept in sprites must post an internal event for what
  matters, or its replay compares nothing of it.
- Golden replays (`<member>/tests/fixtures/replays/*.jsonl.gz`) and bundled demos
  (`<package>/demos/*.jsonl.gz`) are recorded by `scripts/record_scripted_session.py` and
  `scripts/record_bundled_demos.py`. Re-record only deliberately, as a reviewed step. Every golden
  ends with the controls tail (pause, every bound control, the game's own quit): a new game's
  bindings must be listed in `tests/replay/golden_replay_controls.py`.
- Exit codes, refusals and the rules of each mode (`--replay-trace`, `--rebaseline`, `--audit`,
  `--compare-trace`, instant replay, demos, ghosts) are in `replay/driver.py`'s docstring and the
  docs above; pacing a recording is only `replay/pacer.py` (an Arcade replays inputs, not tiles).

**Engine Context** (`src/glitchygames/engine_context.py`; docs/architecture/engine_context.md): the
state one running game owns, so several games can run in one process (the Arcade). New per-game
state is a `ContextSlot` declared at module level and read with `current_context().value(slot=...)`
at use time, never at import; every slot needs an isolation check in `tests/test_engine_context.py`
(a member's: its own tests' `MEMBER_ISOLATION_CHECKS`). New module- or class-level mutable state
fails `tests/test_process_state_guard.py` unless it is a slot or listed with its audit row. Each
context has its own audio engine, scene manager and performance manager. The old class-level names
(`GameEngine.OPTIONS`, ...) are read-only views engine code never reads. Inner games
(`src/glitchygames/inner_game.py`) draw on a render target and use a private event queue; engine
code uses `display_surface()`, never `pygame.display.get_surface()`; tiles: `demo_player.py`.

**Source revision** (`src/glitchygames/build_info.py`): the engine's and the game's commit, from
git, a git archive, or a build stamp; held by every recorded run.

**Screen Shake and Rumble** (`effects/shake.py`, `input/rumble.py`):
`Scene.shake(Shake(...), targets=ShakeTarget.WORLD | ShakeTarget.SCREEN)`.

**Sound Synthesis** (`src/glitchygames/audio/`; docs/architecture/sound.md, specs in
`docs/specs/2026-11-02-sound-engine-*`):
- `scene_manager.audio.sound(source, ...)` returns a compiled `Sound`; `Sound.play(...)` returns
  a `SoundHandle`. Request sounds in `setup()`: a gameplay compile is counted and logged.
- Sources: a short name looked up in the scene's `SOUND_DIRECTORY`, a path (`file.toml#name`), an
  `Instrument`, or a `Mix` (instrument parts compiled into one sound, cached as one; with
  `loop_seconds` an exact loop for `play(loop=True)`: `audio/mix.py`). Sound files are TOML
  version 1 (v0 still loads).
- Voice ends follow played time (the served `dt`), never the device, so replays match.
- Mixer: 44100 Hz, signed 16-bit, stereo, 512-sample buffer.
- Instrument catalog (`audio/instruments/`): `instruments.get(name)` returns an `Instrument` built
  once per process; `instruments.entry(name)` gives family and range; `CATALOG` and `ALIASES` are
  read-only. `tests/audio/test_instrument_catalog.py` renders and pitch-checks every entry.
- `--sound-cache disk` is the default: compiled sounds are also files in the game's own folder
  (`<root>/<game package>/sounds/<render version>/`; engine sounds once in `<root>/engine/`; no game: `no-game`), read
  back on later launches; a read writes nothing. `GLITCHYGAMES_SOUND_CACHE_ROOT` names the root
  (unset: the platform cache folder; empty: no disk layer, as the test harness sets; a test wanting
  the disk uses `disk_sound_cache`). Samples are shared process-wide (`ENGINE_SOUND_CACHE`). Cache
  operations are one API, `audio/cache_inventory.py` (`inventory`, `clear`, `verify`, `fill`); the
  `sound-cache-{list,size,verify,clear,fill}` tools only call it; lock, prune, atomic write, folder
  rules and walk are shared: `disk_cache_files.py`, `cache_inventory_kinds.py`. Listening WAVs
  (`audio/listening/`): `listening-{instruments,pipes}` write `<root>/listening/<version>/`.
- Live sounds: `audio.sound(Instrument(..., live=True)).start(owner=...)` returns a
  `LiveSoundHandle` (`set`, `release`, `stop`, `cancel`); parameters and routes are in
  `audio/live_controls.py`, the voice in `audio/live_instrument.py`. The older toolkit
  (`SoundBank`, `load_sound`, `live_audio.create_voice`, `LiveVoice`) is removed.

**Transitions** (`src/glitchygames/transitions/`): cues run after the old scene's cleanup, so they
may use only SceneManager services.

**Debug Overlay** (`src/glitchygames/debug/`): `--debug-overlay` or F3, F4 cycles panels
(hitboxes, physics, camera, performance, audio, AI, lighting). Drawn in `_present_frame`, never in
screenshots or traces. Scenes and sprites may add `debug_draw(surface, camera)`.

**Scene backgrounds** (`src/glitchygames/backgrounds.py`): a scene with no background shows the
default TV test pattern (or channel 3), never black, because black can't be told from "nothing
rendered". Scenes that want black set `background_color` explicitly. The CRT power-on sequence
(`crt_power_on.py`, sound in `crt_power_on_sound.py`) plays before every game, skipped on the
dummy driver and before replays/recordings; its sounds compile once per machine (the disk
cache's engine folder, guarded by tests/audio/test_engine_sound_renders.py; `ENGINE_SOUND_CACHE`).

**Pixel snapping** (`pixel_snap.py`): `Scene.PIXEL_SNAP_MODE`, per-sprite `pixel_snap_mode`.

**Opaque frames** (`opacity.py`, BUGS.md #142): on macOS the display has per-pixel alpha and
shows alpha 0 as black. Backgrounds must be opaque; the display is made opaque before every
present. Check rendering on the real driver with `SDL_VIDEODRIVER=cocoa uv run pytest`.

### Event System

`active_sources().pump_events()` → `GameEngine.process_events()` → `SceneManager.on_*_event()` →
`Scene.on_*_event()` → `Sprite.on_*_event()`. Handlers get immutable `HashableEvent`s
(`events/base.py`; change one with `event.with_fields(...)`). Unhandled events raise under
`--no-unhandled-events` (on in tests, off for players). Docs: docs/architecture/event_system.md.

### Sprites, animation and collision

- **Every game object is a sprite** in the scene's groups, never drawn straight to the screen
  (the owner, 2026-11-07): sprites get stable ids, replay comparison, debug hitboxes and the AI's
  introspection. Drawing Fire predates this (conversion is in plans/future-work.md).
- Hierarchy (`sprites/`): `RootSprite` → `Sprite` → `BitmappySprite`, and `RootSprite` →
  `AnimatedSprite`. Every sprite class stands on `RootSprite`, which carries the mouse and
  keyboard handlers (silent by default) the dispatchers call
  (`tests/test_sprite_classes_are_root_sprites.py`). Load sprites with
  `SpriteFactory.load_sprite(filename=...)`, not `BitmappySprite` directly.
- Sprites of one class loaded from the same text share one compile's frames
  (`sprites/compiled_sprites.py`, `ENGINE_SPRITE_CACHE`, emptied by the harness around each test). A
  frame's `image` and `pixels` copy on first read; engine code reads `read_only_image`/
  `read_only_pixels`, never the public ones, or every sprite silently stops sharing. Never change
  `unlit_frame_surface()` in place. `--sprite-cache disk` also keeps compiles in the game's folder
  (`GLITCHYGAMES_SPRITE_CACHE_ROOT`, `disk_sprite_cache`; docs/architecture/sprite_cache.md).
- Sprite files are TOML only, version 2 (glyph-to-color map, optional alpha, the key
  `[colors."█"]` = (255, 0, 255, 0), `color_budget`/`color_palette`, `[[animation]]`, the
  `[glitchygames]` header; older versions upgrade at load: `sprites/sprite_toml.py`); see
  ANIMATION_README.md. Every value is checked at load (`sprites/sprite_file_schema.py`, strict),
  shipped sprites too (`testing.sprite_files.check_values_match_the_schema`).
- Hitboxes (`collision/`) default to the visible pixels, static and animated; TOML hitboxes win.
  Only alpha 0 hides: opaque magenta is a color (an older file's opaque magenta is its key).
  `common_hitbox_x_range()` standing; `frame_anchor` mixed shapes; `IMAGE_IS_FIXED = True` if drawn once.
- Engine-level patterns must work for other genres (top-down RPG, shooter, puzzle, fighting), not
  just today's games: flag any that lock one out.

### Bitmappy (`src/apps/bitmappy/`)

The pixel-art editor, an app member: canvas editing with undo/redo, animation film strip, up to
four controllers (CONTROLLER_CONTROLS_README.md), onion skinning, flood fill (Ctrl+click), TOML
and picture drag-and-drop, AI generation through the local AI service (`ai_manager.ai_off_reason`: Lucid
Circuit's flag; off with `--headless` and in replays). Load and Save take the file name as typed (no
`example:` prefix), so a library sprite is opened by its path. The sprite library is package data:
`src/apps/bitmappy/src/bitmappy/resources/sprites/`. Docs: docs/architecture/bitmappy.md.

### Browser

`nox -s browser -- <game>` builds a browser bundle; `scripts/measure_browser_frames.py --headed`
times it in Chrome. The page installs its own clipboard (`browser/browser_clipboard.py`) and user
files (`src/glitchygames/user_files.py`); touch buttons (`browser/touch_controls.js`) send key
events (`tests/test_browser_touch_controls.py`); "Clear saved data" empties its stores. The shared
pause and game-over screens use Space and Esc, so a game's own pause is not on Esc (Mr. Muncher's: P).

## Testing Guidelines

- Real pygame, real display, real files (`tmp_path`); no shared mocks. Patch only what can't run
  in a test (hardware, network, third-party tools, the clock, injected failures) with targeted
  `mocker` calls. Assert on pixels, not draw calls, without assuming the display's pixel format.
- Wall-clock timings never belong in the normal suite; measure time in benchmarks
  (`pytest --benchmark-only`). A test that must is marked `wall_clock` (runs alone, serially).
- Tests import the installed packages and never edit `sys.path` (`uv sync` installs them
  editable; `nox -s test` installs a non-editable copy, so it tests what a wheel would ship). Member tests live in
  `src/<layer>/<member>/tests/`, are named `test_<distribution with - as _>*.py`, and import
  helpers by qualified path from the root (`src.apps.bitmappy.tests.film_strip_support`).
- An engine test that needs a game uses a stand-in (`tests/stand_in_games.py`) or the workspace
  expectations (`tests/workspace_expectations.py`, edited when a game, golden, demo or console
  script is added). A test of the repository itself goes in its own file, never beside engine
  tests.
- `tests/harness.py` defaults SDL to dummy; macOS joystick drivers are off (stand-in devices only:
  `tests/input/stand_in_devices.py`); fonts come read-only from what `nox -s font-cache` fills.
- Driver comparison: outside CI, `pytest` also runs the drawing tests on the native driver and
  fails on any differing frame. A test that draws carries `@pytest.mark.draws_frames` (the plugin
  fails it otherwise); one whose frames vary also `frames_vary(reason=...)`. Live frames take a
  fixed dt unless `measured_frame_time(reason=...)`. Docs: docs/quality/driver_comparison.md.
- A test that leaves a process running fails (`tests/child_process_guard.py`, the harness's
  autouse `no_child_process_left_running`, BUGS.md #275). Stop a child you start with its whole
  group (`process.stop_command`, never a hand-written `os.killpg`: macOS can miss a process forked
  during it), and a child pytest run with `stop_command(first_signal=signal.SIGINT)`, as Ctrl-C
  does, so each test's cleanup runs (SIGTERM kills a worker with no cleanup). `uv run python -m
  scripts.reproduce_orphaned_test_processes MODE WHEN` reproduces the stops.
- The display rule (`tests/display_canvas.py`): each test starts on the canvas pattern, and a test
  whose last frame is entirely black fails as a rendering bug (opt-out
  `@pytest.mark.black_frame_expected(reason=...)`). Assert untouched pixels with
  `canvas_color_at(x=..., y=...)`, never as black.
- Sprite-file checks: call `glitchygames.testing.sprite_files`' `check_*` functions; don't copy them.
- `GLITCHYGAMES_TEST_SPLIT=circleci` (split CI jobs only: it needs `circleci tests split` and
  `CIRCLE_NODE_*`) runs one machine's share: whole files by timings, the `heavy_replay` files'
  tests dealt out, coverage off (`tests/circleci_test_split.py`; a new marked file joins its list).
- Coverage is 100% (browser/ too) with one configured exclusion, browser/boot.py (pyproject.toml
  says why); a deliberate defensive line carries `# pragma: no cover` with its reason.
- Run the linters after modifying files (a new file kind joins ruff's `include`: `tests/test_ruff_scope.py`).
- A new autouse fixture that resets engine state must join a group in `tests/harness.py` (see
  `tests/test_engine_context.py`).
- Check for real bugs before assuming a test failure is a test issue.

## Code Style

Python 3.15 (parses and type-checks as 3.14 for the browser builds' Pyodide), ruff (100-character
lines, import order), Google-style docstrings, basedpyright and ty. Data classes are pydantic
models. No `assert` outside tests (`-O` strips it): `glitchygames.checks.required(value, what=...)`
for a value never None, else an explicit raise. Bugs: one file each in `bugs/`
(`YYYY-MM-DD-short-slug.md`); the older numbered entries are in BUGS.md.

## Docs

The site is mkdocs 1.x (`mkdocs<2.0`) with the Material theme, configured in `zensical.yml` (`mkdocs.yml` links
to it; code reads `zensical.yml`). Engine API pages are hand-written in `docs/glitchygames/`;
member pages are generated (`scripts/gen_ref_pages.py`) and must be in the nav. Write pages in
Material's conventions (plans/2026-11-09-docs-material-formatting.md); the abbreviations'
glossary is `docs/includes/abbreviations.md`. Roadmaps:
plans/future-work.md, plans/future-features.md.
