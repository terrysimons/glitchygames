# GlitchyGames Engine

A Python 3.14+ game engine built on Pygame with an event-driven architecture. Includes Bitmappy, a full-featured pixel art editor with animation support, AI sprite generation, and voice recognition.

## Getting Started

### Prerequisites

- Python 3.15 (the code is also checked to parse and type-check as 3.14, which the browser
  builds run)
- [uv](https://docs.astral.sh/uv/) (recommended package manager)

### Installation

```bash
# Clone the repository
git clone https://github.com/terrysimons/glitchygames.git
cd glitchygames

# Install core dependencies (--all-packages: the workspace members too, every game under
# src/games/ and every app under src/apps/)
uv sync --all-packages

# Install with dev extras (testing, linting, type checking, security scanning)
uv sync --extra dev --all-packages

# Install with documentation extras (MkDocs)
uv sync --extra docs --all-packages

# Install everything: the engine, every game, every app and the dev tools (what development uses)
uv sync --all-extras --all-groups --all-packages
```

Every game and app is its own package (a [uv workspace](https://docs.astral.sh/uv/concepts/projects/workspaces/)
member under `src/games/` or `src/apps/`, depending on `glitchygames` like any third-party game;
`docs/architecture/game_packages.md`). Outside the repository an installer picks the engine alone
or with the games or the apps. The names are not yet on PyPI (neither `glitchygames` nor any member's), so
until they are published, build the wheels in the repository and install from them:

```bash
uv build --all-packages                                # every wheel, into dist/
pip install --find-links dist glitchygames             # the engine
pip install --find-links dist "glitchygames[games]"    # the engine and every game
pip install --find-links dist "glitchygames[apps]"     # the engine and Bitmappy
pip install --find-links dist "glitchygames[templates]"  # the engine and its project templates
```

### Optional Dependency Groups

| Extra | Purpose |
|-------|---------|
| `dev` | nox, pytest (cov, xdist, mock, benchmark), hypothesis, ruff, basedpyright, ty, bandit, deptry, vulture, wily, pyinstaller |
| `docs` | MkDocs documentation generation |
| `templates` | cookiecutter, for building a new game project from a template (`glitchygames.templates`, `scripts/create.py`); without it, building says `pip install glitchygames[templates]` |

The sprite API server and client (FastAPI, uvicorn, httpx2, apng, pillow) are core dependencies; the `api` extra is empty.

## Script Entrypoints

### `bitmappy` -- Pixel Art Editor

Full-featured pixel art and sprite editor with animation timeline, multi-controller support (up to 4 simultaneous controllers), AI sprite generation, and voice recognition. It is an app, its own package in `src/apps/bitmappy/` (code in `src/apps/bitmappy/src/bitmappy/`, its sprite library in `src/apps/bitmappy/src/bitmappy/resources/sprites/`, tests in `src/apps/bitmappy/tests/`; `src/apps/bitmappy/README.md`).

```bash
# Run with default settings (32x32 canvas)
uv run bitmappy

# Custom canvas size
uv run bitmappy -s 64x64

# Timer backend without the measured sleep model (the default is auto)
uv run bitmappy --timer-backend=fast

# Custom target FPS
uv run bitmappy --target-fps=120
```

#### Bitmappy Options

| Flag | Description | Default |
|------|-------------|---------|
| `-v`, `--version` | Print the version and exit | -- |
| `-s`, `--size` | Canvas size (e.g. `32x32`, `64x64`) | `32x32` |
| `--file` | A sprite file (our sprite format or a PNG) to open on launch, as Load opens it; a bad path is reported in the editor | a new, blank sprite |

#### Keyboard Controls

| Key | Action |
|-----|--------|
| Control+click | Flood fill |
| E | Eraser on/off: painting leaves transparent pixels (picking a color turns it off) |
| M (hold) | Show transparent pixels as magenta instead of the checkerboard while held (display only; nothing is painted) |
| O | Onion skinning on/off. It starts off, at launch and for every opened or new sprite, so the first O always shows it. Turning it on with no frame of the animation marked by hand marks three frames, in place of the marks O made before: the current one and the next two (first frame), the one before and after (middle) or the two before (last frame); an animation of fewer frames marks all of them. Marked frames show a yellow dot on their film strip thumbnail while onion skinning is on. Marks stay on their frames when frames are added, deleted or moved |
| Shift+click a film strip frame | Mark or unmark that frame as an onion layer by hand: O keeps hand marks (opening a sprite marks none) |
| Right-click a film strip frame | Pick up that frame's color |
| Control+Shift+Arrow | Move the current frame's pixels one pixel that way (hold to repeat, up to 10 pixels per press-and-hold; pixels moved past the edge are dropped when the keys come up; Control+Z undoes the whole move) |
| B (controller) | Undo |
| X (controller) | Redo |
| Y (controller) | Mode-specific toggle |

#### Controller Modes (L2/R2 switching)

L2 steps forward through the modes (Film Strip -> Canvas -> R, G, B sliders -> Film Strip); R2 steps back (B -> G -> R -> Canvas -> Film Strip; R2 does nothing on the Film Strip).

| Mode | D-pad | A button | L1/R1 |
|------|-------|----------|-------|
| Film Strip | Navigate frames | Select frame | Switch animations |
| Canvas | Move cursor | Paint pixel | 8-pixel jumps |
| R/G/B Slider | Adjust value | -- | Adjust by 8 |

### `glitchygames-server` -- Sprite API Server

FastAPI-based server for AI sprite generation, sprite rendering, and APNG frame extraction.

```bash
# Start the server (default: http://127.0.0.1:8000)
uv run glitchygames-server

# Docs available at http://localhost:8000/docs
```

#### Server Endpoints

| Method | Path | Description |
|--------|------|-------------|
| GET | `/` | API information (name, version, docs and health links) |
| GET | `/health` | Health check (status, version and AI model) |
| POST | `/sprites/generate` | Generate a sprite from a text prompt |
| POST | `/sprites/refine` | Refine an existing sprite with a new prompt |
| POST | `/sprites/extract-frames` | Extract individual frames from an APNG |

#### Server Environment Variables

| Variable | Description | Default |
|----------|-------------|---------|
| `GLITCHYGAMES_HOST` | Bind address | `127.0.0.1` |
| `GLITCHYGAMES_PORT` | Bind port | `8000` |
| `GLITCHYGAMES_RELOAD` | Enable auto-reload | `false` |

### `glitchygames-client` -- Sprite API Client

Generates sprites from text prompts, in its own process through the local AI service (no server to start), and extracts the frames of an APNG or a `.toml` sprite.

```bash
# Generate a sprite from a prompt
uv run glitchygames-client "Create a 16x16 jumping frog"

# Generate with specific dimensions and animation
uv run glitchygames-client "walking knight" --width 32 --height 32 --frame-count 4

# Save output to a directory
uv run glitchygames-client "idle slime" -o ./sprites/

# Extract frames from an APNG file or a .toml sprite
uv run glitchygames-client --extract-frames animation.apng

# The image as well as the .toml
uv run glitchygames-client "red mushroom" -f toml -f png

# Use a specific AI model
uv run glitchygames-client "blue dragon" --animation-language-model bonsai-2-9b
```

#### Client Options

| Flag | Description | Default |
|------|-------------|---------|
| `prompt` | Text description of the sprite to generate | -- |
| `-f`, `--output-format` | Output format: `toml` or `png` (repeat for both) | `toml` |
| `-o`, `--output-path` | Directory to save output files | -- |
| `--width` | Sprite width in pixels (1-64) | the AI chooses |
| `--height` | Sprite height in pixels (1-64) | the AI chooses |
| `--frame-count` | Number of animation frames (1-32) | 1 |
| `--film-strip-count` | Number of film strips (1-8) | 1 |
| `--animation-duration` | Animation duration in seconds (0-60) | -- |
| `--png-scale` | PNG output scale factor (1-10) | 1 |
| `--extract-scale` | Nearest-neighbor scale factor for extracted PNG frames | 8 |
| `--animation-language-model` | AI model override: a role or an exact size | -- |
| `--extract-frames` | Extract the frames of an APNG or a `.toml` sprite (as PNGs) | -- |
| `-v`, `--verbose` | Verbose output | -- |
| `-q`, `--quiet` | Quiet output | -- |

### Example Games

Every example game is its own package, with its own code, tests and golden replay:

| Game | Console script | Package |
|------|----------------|---------|
| Mr. Muncher | `uv run mr-muncher` | `src/games/mr-muncher/` |
| Clockwork Keep | `uv run clockwork-keep` | `src/games/clockwork-keep/` |
| Brave Adventurer (Classic and Papyrus) | `uv run brave-adventurer` | `src/games/brave-adventurer/` |
| PaddleSlap | `uv run paddleslap` | `src/games/paddleslap/` |
| Drawing Fire | `uv run drawing-fire` | `src/games/drawing-fire/` |
| Zombies Ain't My Neighbors | `uv run zombies-aint-my-neighbors` | `src/games/zombies-aint-my-neighbors/` |

Brave Adventurer is one project holding both games: the shared primitives (`brave_adventurer_core`), each game (`brave_adventurer`, the Classic edition, and `brave_adventurer_papyrus`, the Egyptian one) and a launcher (`brave_adventurer_modes`) that is its one console script. Its title screen offers Classic and Papyrus; `--game classic` or `--game papyrus` starts one at once. The demos (`dt_demo`, `joystick_demo`, `mascot_demo`, `sound_board_demo`, `text_input_demo`) are members of the demos layer (each under `src/demos/`, for example `src/demos/dt-demo/`; console scripts `dt-demo`, `joystick-demo`, `mascot-demo`, `sound-board-demo` and `text-input-demo`, each also `python -m <package>`), and Bitmappy is its own package, `src/apps/bitmappy/`.

## Engine Options

All games built on GlitchyGames inherit these command-line options from the engine.

### Graphics Options

| Flag | Description | Default |
|------|-------------|---------|
| `-f`, `--target-fps` | Cap the framerate (0 = uncapped) | the game's `TARGET_FPS`, else `60.01` |
| `--fps-log-interval-ms` | How often to log the FPS counter in milliseconds | `1000` |
| `-w`, `--windowed`, `--no-windowed` | Run in a window; `--no-windowed` runs fullscreen | windowed |
| `-r`, `--resolution` | Display resolution (e.g. `1024x768`) | `800x480` |
| `--use-gfxdraw` | Not used yet: stored, but nothing draws with pygame.gfxdraw because of it | `False` |
| `--update-type` | Display update method: `update` (dirty rects) or `flip` (full screen) | `update` |
| `--video-driver` | SDL's video driver for the run (sets `SDL_VIDEODRIVER`; `--headless` overrides it) | `SDL_VIDEODRIVER`, then Wayland on a Linux Wayland session, then SDL's choice |
| `--random-seed` | Master seed for every engine random stream | a random 64-bit seed |
| `--screen-shake-intensity` | Screen shake strength, 0.0 (off) to 1.0 | `1.0` |
| `--rumble-intensity` | Controller rumble strength, 0.0 (off) to 1.0 | `1.0` |
| `--live-voice-pool` | Mixer channels reserved for real-time synth voices | `4` |
| `--crt-power-on` | Show the canvas switching on like a CRT before the game starts: `auto` (when someone can see it: not on SDL's dummy driver or before a replay, audit, rebaseline or recording), `on` (refused with a replay or recording) or `off` | `auto` |
| `--default-background` | Background of a scene that sets none: `test-pattern` or `channel-3` | `test-pattern` |

#### Platform-Specific Video Drivers

| Platform | Available Drivers |
|----------|-------------------|
| macOS | `cocoa`, `offscreen`, `dummy` |
| Windows | `windows`, `offscreen`, `dummy` |
| Linux | `x11`, `wayland`, `kmsdrm`, `offscreen`, `dummy` |
| any other | `offscreen`, `dummy` |

### Timer / Frame Pacing Options

| Flag | Description | Default |
|------|-------------|---------|
| `--timer-backend` | Timer backend: `auto` (fast, with this machine's sleep delay measured so each sleep wakes in time), `fast` (assumes sleeps wake on time) or `pygame` | `auto` |
| `--sleep-granularity-ns` | How long before each frame deadline the fast backend is to wake from its sleep and spin, in nanoseconds (0 = spin-only) | `1000000` (1 ms) |
| `--windows-timer-1ms` | Request 1 ms system timer resolution via WinMM (Windows only) | `False` |

The `fast` timer backend uses `time.perf_counter_ns()` with a sleep+spin hybrid for tighter frame pacing than pygame's built-in timing; `auto` also sizes each sleep with this machine's measured sleep delay.

### Diagnostics Options

| Flag | Description | Default |
|------|-------------|---------|
| `--log-timer-jitter` | Log frame pacing jitter statistics periodically | `False` |
| `--perf-trim-percent` | Percent of frames to trim from the game's FPS reporting (top and bottom) | `5.0` |
| `--fps-histogram` | FPS histogram buckets in the game's shutdown report: `equal-range` or `target-relative` | `equal-range` |
| `--debug-overlay` | Show the debug overlay at startup (F3 toggles, F4 cycles panels) | `False` |
| `--debug-events` | Log a warning the first time each unhandled event type arrives | `False` |
| `--headless` | Run on SDL's dummy video and audio drivers (no window, no sound) | `False` |
| `--list-input-devices` | Print every joystick and game controller the game would see (index, instance id, name, GUID, whether SDL maps it as a game controller, its axes, buttons, hats and balls; how many SDL counted before its queue was pumped, and each device added or removed while listening, with when), then exit without running the game. At a terminal, when none is found it asks you to plug one in and waits (Ctrl-C stops). Refused with `--replay-trace` or `--record-trace` | `False` |
| `--record-trace PATH` | Record the session to a gzip JSON Lines trace for later replay | off |
| `--replay-trace PATH` | Replay a recording through the engine, comparing every frame | off |

The other replay options (`--replay-fps`, `--audit`, `--compare-processing`, `--max-processing-slowdown`, `--replay-pause-at-frame`, `--rebaseline`, `--replay-digest`) are described in [Gameplay Recording and Replay](docs/architecture/gameplay_replay.md).

### Feature Flags

| Flag | Description | Default |
|------|-------------|---------|
| `--lucid-circuit`, `--no-lucid-circuit` | Lucid Circuit, the local AI: it needs the AI service installed, and is never used with `--headless`, in a replay or in the browser | on |

### Game Options

| Flag | Description | Default |
|------|-------------|---------|
| `-l`, `--log-level` | Logging level: `debug`, `info`, `warning`, `error`, `critical` | `warning` |
| `--no-unhandled-events` | Fail on unhandled events (off for players; the test harness turns it on) | `False` |
| `-p`, `--profile` | Enable cProfile profiling | `False` |

### Font Options

| Flag | Description | Default |
|------|-------------|---------|
| `--font-name` | Font for the engine's text (screens, HUDs, widgets, the debug overlay, Bitmappy's menus): the bundled `Vera`, `VeraBd`, `VeraIt`, `VeraBI`, or a system font; a bold site picks the bold face. Exception: the channel 3 screen's digit | `Vera` |
| `--font-size` | Size of the default font, and the scale of the other engine text sizes, in proportion to 14 (`28` draws that text twice as large). Exceptions: Zombies and Mr. Muncher keep absolute sizes (their layouts are fitted to them) | `14` |
| `--font-dpi` | Resolution font sizes are scaled at (a size is in pixels at 72); reaches every engine font, absolute sizes included (not the channel 3 digit) | `72` |
| `--font-bold`, `--font-italic` | Draw text bold or italic | `False` |
| `--font-antialias`, `--no-font-antialias` | Antialias text (all but the channel 3 screen's digit) | on |
| `--font-system` | `auto` (default): every site keeps the renderer it always used (widgets freetype, the games' and screens' text lines pygame.font), so the option changes nothing by default; `freetype` or `pygame`: every site draws with it (under `pygame` each text line is one pixel taller; under `freetype` a line's size can differ from pygame's by a pixel or two, never losing ink) | `auto` |

The font fixes changed the default look on purpose, apart from `--font-system`: the pause and game-over screens, the Brave Adventurer and Clockwork Keep text and tab labels are bold Vera (they were pygame's default font); labels are centered on the font's line, so they share a baseline; slider letters and numbers are smaller (size 11); the film strip's frame counter sits clear of the border; the text input's text is centered vertically; the debug audio header is drawn at size 26, not scaled; Mr. Muncher's key hints are brighter; and Bitmappy honors `--font-name`.

### Controller Options

| Flag | Description | Default |
|------|-------------|---------|
| `--input-mode` | Which gamepads the game sees: `auto` (every device; a mapped pad sends controller events, any other device joystick events, each press once), `joystick` (every device sends joystick events) or `controller` (mapped pads only) | `auto` |

## AI Sprite Generation

GlitchyGames generates sprites from text with local models, through the local AI service (`ansible/ai_service.yml` or its package: Apple Silicon Macs, and Linux on 64-bit ARM, which is built with its hardware validation still pending). Nothing leaves the machine. Cloud models are planned for later (`plans/lucid-circuit.md`).

### Configuration

| Environment Variable | Description | Default |
|---------------------|-------------|---------|
| `SPRITE_AI_MODEL` | The model | `reasoning` |
| `SPRITE_AI_TIMEOUT` | Request timeout in seconds | `600` |
| `SPRITE_DEFAULT_WIDTH` | Default sprite width | `16` |
| `SPRITE_DEFAULT_HEIGHT` | Default sprite height | `16` |
| `SPRITE_MAX_SIZE` | Maximum sprite dimension | `64` |
| `SPRITE_PNG_SCALE` | PNG output scale factor | `1` |

The model is a role (`reasoning`), which uses whichever size this machine can run, or an exact size (`bonsai-2-9b`).

### How It Works

- **In Bitmappy**: AI requests run in a separate worker process via multiprocessing queues, keeping the editor responsive. Type a sprite description in the AI text box to generate sprites.
- **Via API**: The `/sprites/generate` and `/sprites/refine` endpoints accept text prompts and return TOML sprite data with optional PNG rendering.
- **Prompt System**: Prompts include training examples of the TOML sprite format, automatic size/animation detection, and response validation.

## Audio and Voice Recognition

### Audio Backend

The engine uses pygame's mixer for audio playback, started by `pygame.init()` at 44100 Hz, signed 16-bit stereo with a 512-sample buffer. Live synth voices (`src/glitchygames/audio/`) stream on a channel pool reserved at startup (`--live-voice-pool`). Audio device hotplug events (`AUDIO_DEVICE_ADDED`, `AUDIO_DEVICE_REMOVED`) are routed through the event system.

### Voice Recognition

Voice recognition provides hands-free command input in Bitmappy. It uses the `speech_recognition` library with Google's speech API.

#### Microphone Backends (auto-detected, priority order)

1. **Miniaudio** -- preferred backend using the `miniaudio` library (`src/glitchygames/events/voice_miniaudio.py`). Captures at 16000 Hz mono, SIGNED16 format.
2. **PortAudio** -- fallback, wraps `speech_recognition.Microphone` (requires PyAudio).

The backend registry (`src/glitchygames/events/voice_backends/registry.py`) automatically probes available backends and selects the best one. If neither is available, voice recognition is disabled gracefully.

#### Voice Commands in Bitmappy

Commands are registered dynamically. The voice manager runs a listening loop in a daemon thread with:
- 1 second ambient noise calibration at startup
- 10 second phrase time limit
- Exact and partial phrase matching

## Development

### Testing

```bash
# Run all tests with coverage (the minimum is --cov-fail-under in pyproject.toml). Outside CI this
# also runs the suite on the native SDL driver and fails on any frame that differs
uv run pytest

# Fast iteration: the dummy driver only
uv run pytest --dummy-only

# Run specific test file
uv run pytest tests/test_specific.py

# Run tests matching a pattern
uv run pytest -k "test_pattern"

# Show the engine's debug lines (the suite logs WARNING and above, as CI does; DEBUG costs every
# test the records it builds). nox -s test takes PYTEST_LOG_CLI_LEVEL=DEBUG for the same
uv run pytest -n 0 --log-cli-level=DEBUG tests/test_specific.py

# Run with parallel execution
uv run pytest -n auto

# Run performance benchmarks only
uv run pytest --benchmark-only
```

### Linting and Type Checking

```bash
# Format code
uv run ruff format src tests scripts noxfile.py

# Fix import ordering
uv run ruff check --select I --fix src tests scripts noxfile.py

# Lint
uv run ruff check src tests scripts noxfile.py

# Type check (Node's default heap, which may be too small: basedpyright then empties its cache
# and may report false errors; nox -s static-analysis runs it with the gate's fixed heap)
uv run basedpyright
```

### Nox Sessions

```bash
# Lint code and docs
nox -s lint

# Format code
nox -s format

# Run tests with coverage reports (HTML, XML, JSON, LCOV), on Python 3.15
nox -s test

# The local AI service's own lint, types and tests (services/ai-service), on its own lock file
nox -s lint-ai-service
nox -s test-ai-service

# Type checkers (basedpyright + ty). basedpyright runs with a fixed Node heap
# (noxfile.BASEDPYRIGHT_HEAP_MEGABYTES; the project needs about 3.4 GB), and the session fails
# if it empties its type cache
nox -s static-analysis

# Security scanning (bandit; for every tracked lock file a syft SBOM, grype CVEs, license check).
# syft and grype must be the versions .circleci/continue_config.yml pins (SYFT_VERSION,
# GRYPE_VERSION): `direnv allow` installs them, checked against pinned SHA-256s, into
# <platform cache>/glitchygames/tools/<tool>/<version>/ (macOS: ~/Library/Caches/glitchygames/tools/)
# and puts them first on PATH; the scan refuses any other version. Without direnv:
# `uv run python -m scripts.supply_chain_tools install` prints the folders to add to PATH
nox -s security-scan

# Performance benchmarks
nox -s performance-test
```

## License

Glitchy Games is released under the BSD 3-Clause License ([LICENSE](LICENSE)).

Its dependencies keep their own licenses. `docs/sbom.cyclonedx.json` lists every package `uv.lock`
pins, development tools and every platform's packages included, with its license (a CycloneDX
SBOM, regenerated by `nox -s security-scan`, the same on every platform), and
`scripts/check_licenses.py` enforces the policy on it. The same scan checks every other lock file
git tracks by the same policy (`scripts/lock_files.py` finds them, and defines what counts as a
lock file), from an SBOM it writes for each and does not commit, which must hold every package
the lock pins; a tracked lock file of a kind it cannot read yet fails the scan. grype scans every
lock's SBOM for CVEs by the same `.grype.yaml` rules as the root's. The license policy:
- **Allowed:** permissive licenses (MIT, BSD, Apache-2.0, ISC, PSF and similar) and MPL-2.0.
- **Denied:** GPL and AGPL.
- **Reviewed by name:** everything else, recorded with its reason, reviewer and date in the
  script's `EXCEPTIONS`. An exception clears the PyPI package it names, never a package of
  another ecosystem with the same name.

### Obligations when distributing the Bitmappy binary

`nox -s build-binary` freezes Bitmappy into a single executable with PyInstaller, which bundles its
runtime dependencies. Anyone distributing that executable takes on these obligations:

- **pygame-ce (LGPL-2.1).** The LGPL requires that a user can replace the library. The executable
  is a single file, so replacing pygame-ce means rebuilding Bitmappy against a different
  pygame-ce, which this public source tree allows (`nox -s build-binary`). Ship pygame-ce's
  license with the executable, and point to its source:
  <https://github.com/pygame-community/pygame-ce>.
- **MPL-2.0 packages bundled unmodified** (`certifi`, `tqdm`). Ship their license notices, and
  point to their source: <https://github.com/certifi/python-certifi>,
  <https://github.com/tqdm/tqdm>.
- **pyinstaller-hooks-contrib.** Only its runtime hooks are bundled, and they are Apache-2.0: ship
  the Apache-2.0 license with the executable. Its other hooks (GPL-2.0-or-later) run only during
  the build and are not distributed.
- **text-unidecode (GPL-2.0-or-later or the Artistic License, recipient's choice).** The
  Artistic License is elected; bundled unmodified, it asks that its copyright notice be kept.
  It arrives through `cookiecutter`, which the engine's project templates use: since 2026-10-28
  the optional `templates` extra, no longer a core dependency (it stays in the SBOM, which covers
  every extra).
- **PyInstaller's bootloader** (GPL-2.0-or-later with the bootloader exception). The exception
  allows distributing the frozen executable under its own terms.
- **Permissive dependencies** (MIT, BSD, Apache-2.0 and similar). Ship their copyright and
  license notices.

Development-only tools (linters, test and documentation tools) are not distributed and carry no
distribution obligations.

> **Not yet met:** the executable does not bundle its dependencies' license texts today
> (`bitmappy.spec`), so a distributed build needs them shipped beside it until the build
> collects them.
