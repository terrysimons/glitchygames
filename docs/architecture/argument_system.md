# Command-Line Argument System

GlitchyGames uses a composable argparse architecture where the engine, event managers,
font system, and individual games each contribute argument groups to a single parser.
Every game built on the engine automatically inherits all engine-level flags, and can
extend the parser with its own game-specific options.

## How Arguments Are Assembled

`GameEngine.initialize_arguments()`, called from `GameEngine.__init__()`, builds one parser from
three layers. Here is what happens when you run Bitmappy (`uv run bitmappy`): the Engine box
adds layers 1 and 2, the Bitmappy box layer 3, and argparse's `ArgumentParser` is outside both.

```mermaid
sequenceDiagram
    participant PARSER as ArgumentParser
    box rgb(232,238,255) Engine
    participant INIT as initialize_arguments
    participant ENGINE as GameEngine.args
    participant MANAGERS as the 12 event managers
    end
    box rgb(255,243,224) Bitmappy
    participant GAME as BitmapEditorScene.args
    end

    INIT->>PARSER: ArgumentParser("Bitmappy version 1.0")
    INIT->>ENGINE: GameEngine.args(parser)
    Note over ENGINE: Layer 1<br/>Graphics Options (20)<br/>Diagnostics Options (75, 4 hidden)<br/>Feature Flags (2)
    loop for each of the 12
        ENGINE->>MANAGERS: manager.args(parser)
    end
    Note over MANAGERS: Layer 2, in this order<br/>App, Sound Mixer, Controller (2), Drop,<br/>Font (7), Game (5), Joystick, Keyboard,<br/>Midi (2), Mouse, Touch, Window<br/>(the 8 without a count add empty groups)
    INIT->>PARSER: add_argument_group("Bitmappy v1.0 Options")
    INIT->>GAME: BitmapEditorScene.args(group)
    Note over GAME: Layer 3<br/>-v, -s
    INIT->>PARSER: parse_args()
    PARSER-->>INIT: the parsed options
    Note over INIT: engine.options = the options<br/>target_fps resolved
```

Every option each layer adds is listed in the [Complete Flag Reference](#complete-flag-reference).

## The Argument Group Hierarchy

Each layer adds its own `add_argument_group()`, so `--help` shows clearly separated sections, in
the order of the layers. The layers mirror the engine's architecture.

```mermaid
%%{init: {"flowchart": {"wrappingWidth": 500}}}%%
flowchart TB
    subgraph ENGINE_ARGUMENT_LAYERS["Engine"]
        L1["<b>Layer 1: the engine</b> (GameEngine.args)<br/>Graphics Options, Diagnostics Options, Feature Flags"]
        L2["<b>Layer 2: event managers and fonts</b> (each one's args)<br/>Controller Options, Font Options, Game Options, Midi Options,<br/>and 8 reserved groups with no options yet"]
    end
    subgraph GAME_ARGUMENT_LAYERS["Your game"]
        L3["<b>Layer 3: your game</b> (its scene's args)<br/>GameName vX.Y Options"]
    end
    L1 --> L2 --> L3
```

In `--help` (Bitmappy's or Paddle Slap's) the groups hold 20 Graphics, 71 Diagnostics (4 more
hidden), 2 Feature Flags, 2 Controller, 7 Font, 5 Game and 2 Midi options, then the game's own; the
eight empty groups are left out. Most of the Diagnostics options are the recording, replay and
measurement tools' ([Tool flags](#tool-flags)). The
[Complete Flag Reference](#complete-flag-reference) lists them all.

## How Games Add Arguments

A game adds arguments by defining a `@classmethod` called `args()` on its scene class.
The engine discovers this method via `getattr(game, 'args', None)` and calls it with
a dedicated argument group. If the game does not define `args()`, the engine logs an
informational message (INFO, once the command line has set the level, so `--log-level info`
shows it; the default warning does not) and continues.

```mermaid
flowchart TD
    subgraph Engine["Engine: GameEngine.initialize_arguments()"]
        CHECK{"getattr(game, 'args', None)"}
        CHECK -->|"method exists"| GROUP["parser.add_argument_group(\nGameName vX.Y Options)"]
        GROUP --> CALL["game.args(group)"]
        CHECK -->|"None"| LOG["log.info: Game does not\nimplement arguments"]
    end

    subgraph GameCode["Your game: its scene class"]
        ARGS["@classmethod\ndef args(cls, parser):\n    parser.add_argument(...)"]
    end

    CALL --> ARGS
```

### Pattern: Minimal Game

```python
class MyGame(Scene):
    NAME = 'My Game'
    VERSION = '1.0'

    @classmethod
    def args(cls, parser):
        parser.add_argument(
            '-v', '--version',
            action='version',
            version=f'{cls.NAME} {cls.VERSION}',
            help='print the game version and exit',
        )
```

### Pattern: Game with Custom Options

```python
class TimedDemo(Scene):
    NAME = 'Timed Demo'
    VERSION = '1.0'

    @classmethod
    def args(cls, parser):
        parser.add_argument(
            '--time', type=int, default=10,
            help='time in seconds to wait before quitting',
        )
        parser.add_argument(
            '-v', '--version',
            action='version',
            version=f'{cls.NAME} {cls.VERSION}',
            help='print the game version and exit',
        )
```

Note that the game receives an **argument group**, not the root parser. This means
game arguments appear under their own heading in `--help` output.

!!! warning "Use `action='version'` for `-v`, not `store_true`"
    argparse's `version` action prints the version and exits while parsing, before the game
    builds anything. A `store_true` flag only sets an option nothing reads, so `-v` would do
    nothing (BUGS.md #178 items 25 and 31 fixed the demos that did this).

!!! warning "A game's flag may not clash with an engine flag"
    Every game inherits the engine's flags, including every tool's flag and option
    (`--force`, `--only`, `--resolution`, ...). A game argument that reuses one is refused before
    anything runs: the process exits `ExitCode.OPTIONS_REFUSED` with a message naming the flag
    (`reserved_flag_refusal`), not argparse's traceback. It fails every run of that game, not
    only the tool's.

### A game's default resolution

A game that wants another window size declares it on its scene class, like `TARGET_FPS`:

```py
class MyGame(Scene):
    DEFAULT_RESOLUTION = (1920, 1080)  # (width, height); anything else is refused
```

`GameEngine.initialize_arguments` makes it `--resolution`'s default for that game, so an explicit
`-r/--resolution` still wins and a game that declares nothing keeps 800x480. A value that is
neither a pair of integers nor a `FitScreen` raises `TypeError`, and a side that is not positive
raises `ValueError`. The resolution a run used is what a recording's header stores
(`options['resolution']`), and a replay opens its window at the recorded `screen_size` whatever the
game's default now is, so recordings made at any default replay at their own size.

#### A default that fits the screen

A fixed size larger than the player's screen opens a window larger than the screen, which runs
off its edge. pygame's windowed `SCALED` scales only by whole factors, with nearest filtering
(`SDL_RenderSetIntegerScale`), so nothing is resampled: the Mascot demo's old 1920x1080 opened at
scale 1 on a 1728x1117-point screen, 1920 points wide, cut off (measured on the cocoa driver,
2026-11-24; 800x480 opened at 2x, 1600x960, and a resize adds bars, never a fractional stretch). A
game can instead declare the largest window of an aspect ratio that fits:

```py
from glitchygames.screen_fit import FitScreen


class MyGame(Scene):
    DEFAULT_RESOLUTION = FitScreen(aspect=(16, 9))  # a frozen pydantic model
```

- `--help` says `(default: fits the screen at 16:9)`; an explicit `--resolution` still wins.
- The engine resolves it once, right after `pygame.init()` and before the window opens
  (`GameEngine._resolve_a_fitted_resolution`), and from then on `options['resolution']` holds the
  size like any other `--resolution`: the startup options block and a recording's header show it.
- The fit is display 0's desktop (`pygame.display.get_desktop_sizes()[0]`, where pygame opens the
  window) less a stated margin. pygame-ce 2.5.8 reports neither the desktop's usable area
  (`SDL_GetDisplayUsableBounds`) nor the title bar's height (`SDL_GetWindowBordersSize`): neither
  `pygame.display`, `pygame._sdl2` nor `pygame.Window` has them, and reaching them would take
  ctypes against pygame's bundled SDL, which the engine does not do. So 96 pixels of height are
  kept free for a menu bar or taskbar and the title bar (`SCREEN_FIT_VERTICAL_MARGIN`; a 14-inch
  MacBook Pro's usable area is 1728x1084 points and its title bar about 28), none of the width.
  The size is the largest exact multiple of the aspect inside that area with both sides even.
- SDL's dummy and offscreen drivers (`--headless`, the tests) have no real desktop: there the fit is
  that of a 1920x1080 reference desktop (`REFERENCE_DESKTOP_SIZE`), so tests and recordings are the
  same on every machine.
- A replay never fits again: the recorded options hold the size, and the window opens at the
  recording's `screen_size` as for any recording.
- The window opens at the asked-for size on every platform. A 2019 rule that forced 800x480 on
  32-bit ARM Linux (`armv7l`, for the Raspberry Pi touchscreen) was removed on 2026-11-24, to be
  retested on modern OSes.
- A window wider or taller than display 0's desktop runs off its edge, so the engine logs one
  WARNING per distinct window size, as the window opens and on every resize event
  (`WINDOWRESIZED`, `WINDOWSIZECHANGED`), naming the window's size, the desktop's and the remedy:
  `--resolution WIDTHxHEIGHT` or a fitted default (`FitScreen`). Both sizes are in the same units
  (points on macOS: `pygame.display.get_window_size()` and `get_desktop_sizes()`, measured with a
  hidden cocoa window). It never warns on the dummy or offscreen driver nor in a headless run. A
  window dragged to another display is still checked against display 0: pygame-ce 2.5.8 does not
  say which display holds a window.

| Desktop (display 0) | 16:9 fit |
|---------------------|----------|
| 1728x1117 (a 14-inch MacBook Pro, in points) | 1728x972 |
| 1920x1080 (and the dummy driver) | 1728x972 |
| 2560x1440 | 2368x1332 |
| 800x480 | 672x378 |

The module docstring of `src/glitchygames/screen_fit.py` is the contract.

## OPTIONS Dictionary Flow

After parsing, the `Namespace` is converted to a plain dict and propagated to
every component that needs it. Each engine keeps its own (`engine.options`), and its scene
manager its own copy (`manager.engine_options`), so two games in one process (two engine
contexts) never share options; `GameEngine.OPTIONS` and `SceneManager.OPTIONS` are read-only
views of the current game's ([Engine Context](engine_context.md#read-only-views)). The game's
class keeps none: it is shared by every context.

```mermaid
flowchart TD
    PARSE["parser.parse_args()"] --> VARS["vars(args)\nNamespace -> dict"]
    VARS --> OPT["engine.options (the engine's own)"]

    OPT --> RES["options['resolution'] defaulted\n(--resolution, else the game's DEFAULT_RESOLUTION, else 800x480;\na FitScreen resolved after pygame.init())"]
    RES --> FPS["options['target_fps'] resolved\n(--target-fps, else the game's TARGET_FPS, else 60.01)"]
    FPS --> SM_OPT["manager.engine_options = engine.options\n(the game_engine setter)"]
    SM_OPT --> SCENE_INIT["Scene.__init__(options=engine.options)"]
    SCENE_INIT --> SELF_OPT["self.options = options"]

    subgraph Access["Runtime Access"]
        A1["self.options['target_fps']"]
        A2["self.options['font_name']"]
        A3["self.options['log_level']"]
        A4["self.options['debug_events']"]
        A5["engine.options['resolution']"]
    end

    SELF_OPT --> Access
```

### Logging level and the startup options block

A game logs at WARNING unless `--log-level` says otherwise (the owner, 2026-10-28: games default
to WARNING, as the replay tools do), so a plain run prints only warnings and worse: the exit
code it ended with, whether its seed was rolled or given, and the end-of-run performance reports
are INFO, shown with `--log-level info`. Nothing else sets a level (the logger guards: no level set at import).
Each failure a player sees (a crash, exit 70; a failed teardown; a playback that failed) logs
one more line after its traceback, `exit_codes.BUG_REPORT_HINT`: "To report this, run the game
again with --log-level info and include the output." The `glitchygames` command has no
`--log-level`, so its own tool crashes do not say it.

Every engine start (`start()` or `start_async()`) logs the run's whole options dictionary once,
at CRITICAL, so it shows at every level ("for now": plans/future-work.md):

```text
game.engine - CRITICAL - Options for Paddle Slap (secrets redacted):
    allow_dirty             = False
    ...
    log_level               = 'warning'
    ...
    replay_trace            = 'src/games/paddleslap/tests/fixtures/replays/golden.jsonl.gz'
```

Names are sorted, one `name = value` per line, aligned, with values as Python writes them; a
nested mapping is indented below its name. Path options (the tools' and the engine's, the set a
recording's header stores) are shown relative to the project root when inside it and absolute
otherwise. An option whose name holds key, token, secret, password or credential, in any case,
shows `<redacted>`. The environment is never read. A replay's options are the recorded run's.
Below the options the same record lists each feature flag's state with its kind and effect,
and why it is off (`lucid-circuit (kill-switch, external) = off: turned off by
--no-lucid-circuit`); a replay's lists its gameplay flags as served back, saying so either way
(`NAME (release, gameplay) = on: as the recording holds it`).
`random_seed` is the seed the run uses, rolled or given (the owner, 2026-10-28: "The seed should
definitely be in the options"), never None, so `--random-seed` with it plays the run again.

## Complete Flag Reference

Every option, by the layer that adds it and grouped as `uv run bitmappy --help` prints it:
each with its type and default, then its help text.

### Layer 1: the engine

#### Graphics Options

Added by `GameEngine.args()` in `src/glitchygames/engine/game_engine.py`.

- `-f, --target-fps TARGET_FPS` (`float`): cap the framerate (default: the game's TARGET_FPS, else 60.01; 0 = uncapped)
- `--fps-log-interval-ms FPS_LOG_INTERVAL_MS` (`float`): how often to log the FPS counter in ms (default: 1000)
- `-w, --windowed, --no-windowed` (`bool`): run in a window; --no-windowed runs fullscreen (default: windowed)
- `-r, --resolution RESOLUTION` (`str`): the resolution to use (default: 800x480, or the game's DEFAULT_RESOLUTION, shown as its own in that game's `--help`: a size, or "fits the screen at 16:9" for a [`FitScreen`](#a-default-that-fits-the-screen))
- `--use-gfxdraw` (`store_true`, default `False`): not used yet: stored, but nothing draws with pygame.gfxdraw because of it
- `--update-type {update,flip}` (`choice`): update or flip (default: update)
- `--timer-backend {auto,fast,pygame}` (`choice`): timer backend for draw loop pacing (default: auto, the fast backend with this machine's sleep delay measured, so each sleep wakes in time; fast assumes sleeps wake on time; pygame is the legacy backend)
- `--sleep-granularity-ns SLEEP_GRANULARITY_NS` (`int`, default `1000000`): how long before each frame deadline the fast backend is to wake from its sleep and spin (ns); 0 spins only
- `--windows-timer-1ms` (`store_true`, default `False`): on Windows, request 1ms system timer resolution
- `--screen-shake-intensity SCREEN_SHAKE_INTENSITY` (`float`): screen shake strength from 0.0 (off) to 1.0 (default: 1.0)
- `--rumble-intensity RUMBLE_INTENSITY` (`float`): controller rumble strength from 0.0 (off) to 1.0 (default: 1.0)
- `--live-voice-pool LIVE_VOICE_POOL` (`int`): mixer channels reserved for real-time synth voices (default: 4)
- `--sound-channels SOUND_CHANNELS` (`int`): mixer channels reserved for the sound library (scene_manager.audio) (default: 32)
- `--sound-cache {none,ram,disk}` (`choice`, default `disk`): how compiled sounds are kept: none (compiled again at every play), ram (in memory) or disk (in memory and in the game's own cache folder, `<root>/<game package>/sounds/<render version>/`, so a later launch compiles nothing; `GLITCHYGAMES_SOUND_CACHE_ROOT` names the root: unset is the platform's cache folder, empty is no disk layer, which runs as ram; in the browser the root is IndexedDB-backed, so sounds outlive the page). Replay-local: a recording replays under any mode
- `--sprite-cache {ram,disk}` (`choice`, default `disk`): how compiled sprites are kept: ram (in memory) or disk (in memory and in the game's own cache folder, `<root>/<game package>/sprites/<compile version>/`, with the engine's own sprites once in `<root>/engine/`, so a later launch skips most of the sprite loading; `GLITCHYGAMES_SPRITE_CACHE_ROOT` names the root: unset is the platform's cache folder, empty is no disk layer, which runs as ram). The memory layer is never optional, so there is no `none`. Replay-local: a recording replays under either mode ([Sprite cache](sprite_cache.md))
- `--sound-cache-memory MB` (`int`, default `256`): megabytes the ram sound cache may hold before the least recently played idle sounds go
- `--crt-power-on-sound {on,off}` (`choice`, default `on`): play the CRT power-on sequence with its sound
- `--crt-power-on {auto,on,off}` (`choice`): show the game's canvas switching on like a CRT before the game starts: auto (when someone can see it, so not on SDL's dummy driver or before a replay, audit, rebaseline or recording), on (always; refused with a replay or a recording) or off. Not given: the `GLITCHYGAMES_CRT_POWER_ON` environment variable (the test harness sets it to `off`, `tests/sdl_defaults.py`), else auto
- `--default-background {test-pattern,channel-3}` (`choice`): the background of a scene that sets none: the TV test pattern or the channel 3 blue screen (default: test-pattern)
- `--video-driver {cocoa,offscreen,dummy}` (`choice`, default `None`): SDL's video driver for the display (sets SDL_VIDEODRIVER for the run; default: SDL_VIDEODRIVER's own value, then Wayland on a Linux Wayland session, then SDL's choice; --headless overrides it)

**`--video-driver` choices by platform** (SDL 2's video driver names, by `platform.system()`;
`--help` above is macOS's):

| Platform | Choices |
|----------|---------|
| macOS (`Darwin`) | `cocoa`, `offscreen`, `dummy` |
| Windows | `windows`, `offscreen`, `dummy` |
| Linux | `x11`, `wayland`, `kmsdrm`, `offscreen`, `dummy` |
| any other | `offscreen`, `dummy` |

#### Diagnostics Options

Added by `GameEngine.args()` right after the Graphics Options: how any run is watched,
recorded, replayed or diagnosed, whatever the game; they change no game settings. Recording and
replay are described in [Gameplay Recording and Replay](gameplay_replay.md). Four more are hidden
from `--help`: `--replay-frame-stream` (`--compare-trace`'s child), `--declared-fonts` (with
`--font-cache-list`, how a font-cache clear asks each other game which fonts it declares) and the watched replay's restart internals,
`--replay-restart-handoff` and `--replay-viewer-state`.

The list below is the engine's own options and the tools' most used; [Tool flags](#tool-flags)
says where the rest come from.

- `--random-seed RANDOM_SEED` (`int`): master seed for every engine random stream. Not given, a run or recording rolls a random 64-bit seed (logged in the recording) and a replay uses the recording's; given, a run or recording uses it, and a replay given another seed plays the recording's inputs out under it without comparing (`glitchygames --help` has the full rules)
- `--log-timer-jitter` (`store_true`, default `False`): log frame pacing jitter statistics periodically
- `--perf-trim-percent PERF_TRIM_PERCENT` (`float`, default `5.0`): percent of frames to trim from top and bottom in the game's global FPS report
- `--fps-histogram {equal-range,target-relative}` (`choice`, default `equal-range`): FPS histogram buckets in the game's shutdown report: equal-range (10 equal buckets spanning the analyzed min to max, default) or target-relative (10% steps of the target FPS)
- `--debug-overlay, --no-debug-overlay` (`bool`, default `False`): show the debug overlay at startup (F3 toggles, F4 cycles panels)
- `--sound-diagnostics` (`store_true`, default `False`): start with the debug overlay on, showing the Audio panel (replay-local)
- `--debug-events` (`store_true`, default `False`): log a warning the first time each unhandled event type arrives (--no-unhandled-events raises on one instead)
- `--record-trace PATH` (`PATH`): record the session (sprites, frame times, input events, random seed) to a gzip JSON Lines trace for inspection and later replay (default: off)
- `--replay-trace PATH` (`PATH`): replay a --record-trace recording exactly through the engine, comparing every frame with it and reporting the first divergence (default: off)
- `--replay-fps {recorded,real}` (`choice`, default `None` (read as `recorded`)): with --replay-trace: post FPS events from the recorded frame times (recorded, the default: exact, and compared with the recording) or from this machine's measured frame times (real: what this machine achieves; FPS events are then not compared, and sprites that draw the FPS value may diverge)
- `--audit, --no-audit` (`bool`, default `False`): with --replay-trace: instead of replaying, replay the recording twice in fresh headless processes with different hash seeds and compare every frame with the recording and between the runs; exits 0 when both match, 3 otherwise, 70 if a run could not finish
- `--compare-processing` (`store_true`, default `False`): with --replay-trace --headless: measure each frame's processing time (its work, without presenting or pacing) and report how it compares with the recording's (only meaningful on the machine that recorded)
- `--max-processing-slowdown PERCENT` (`PERCENT`, default `None`): with --replay-trace --headless (implies --compare-processing): a replay that matched but took more than PERCENT longer than the recording's processing time exits 8; a recording without processing times exits 65
- `--replay-pause-at-frame N` (`N` (non-negative int), default `None`): with --replay-trace, watched: skip the start screen, run frames 0 to N - 1 without showing them, then pause with frame N next (what step back restarts with; ignored with --headless)
- `--rebaseline NEW` (`NEW`, default `None`): with --replay-trace OLD and --headless: replay OLD on the current code without stopping at divergences, write the run's recording (OLD's inputs, the current sprites) to NEW, print a summary of the frames and sprites that changed and exit 0
- `--replay-digest PATH` (`PATH`, default `None`): with --replay-trace: write a SHA-256 of every replayed frame, then the divergence, to PATH as JSON lines (used by --audit)
- `--list-input-devices` (`store_true`, default `False`): print every joystick and game controller the game would see (index, instance id, name, GUID, whether SDL maps it as a game controller, its axes, buttons, hats and balls; how many SDL counted before its queue was pumped and each device added or removed while listening, with when), then exit 0 without running the game. At a terminal, when none is found it asks you to plug one in and waits for it (Ctrl-C stops). Refused with --replay-trace or --record-trace
- `--headless` (`store_true`, default `False`): run on SDL's dummy video and audio drivers: no window, no sound. With --replay-trace the replay also runs unpaced and prints its report to stdout (exit 0 when it matches, 1 when it diverges, 65 for a truncated recording)

#### Tool flags

Every recording, replay, measurement, sound tool, sound-cache, sprite-cache and font-cache tool
(`font-cache-list`, `font-cache-verify`, `font-cache-clear`, `font-cache-fill`, `font-credits`)
is described once, in `TOOLS` in `src/glitchygames/replay/tools/registry.py`, and
`add_game_flags()` adds each tool's flag and its options to this Diagnostics group: 66 tool
options (`--verify`, `--measure`, `--report`, `--compare-trace`, `--sound-render`,
`--input-script`, `--only`, `--force`, `--accept-terms` and the rest, the two hidden ones
included), beside the engine's own diagnostics. The same table builds the `glitchygames` subcommands, so a tool is the
same command either way; the tool table, the options and the exit codes are in
[Gameplay Recording and Replay](gameplay_replay.md), and the project settings the subcommands
read are `[tool.glitchygames]` in `pyproject.toml` (its `games`, `golden-globs`,
`ledger-directory` and `pending-ledger` keys).

=== "On a game"

    ```bash
    uv run paddleslap --verify
    ```

=== "As a subcommand"

    ```bash
    uv run glitchygames verify --game paddleslap
    ```

#### Feature Flags

Added by `add_flag_arguments()` in `src/glitchygames/feature_flags.py` (whose docstring is the
contract), one per flag declared in `FEATURE_FLAGS`. `flag_state(name=...)` answers for the
current engine context with the flag's name, its value, the reason (`DEFAULT`, `STATIC` when
typed, `DISABLED` when unavailable or under a parent that is off, `RECORDED` for a replayed
gameplay flag; OpenFeature's names, plus ours) and the reason in words. Each is local to the
run, so a recording never sets one, but a `gameplay` flag: a replay serves the recorded value back
([Gameplay Recording and Replay](gameplay_replay.md#replay-replay-trace-path)).

Every declaration says its kind and its effect (plans/2026-12-19-feature-flags.md, section 4),
and what removing it takes:

| Kind | Lives | Dates |
|---|---|---|
| `release` | A new path held back while it is finished | `created` and `expires` required; the suite fails once the UTC date is past `expires` (UTC on every machine and in CI) |
| `kill-switch` | Permanent: refuses a feature that reaches outside the run | none |

| Effect | Changes | Its rules |
|---|---|---|
| `external` | Reaches outside the run: a process, the network; what it brings in enters through a recorded door | |
| `presentation` | Pixels and sound only: never a rect, a visibility, an id or a value the game reads | |
| `gameplay` | What the game does | Available everywhere, its parent gameplay too, and `value_when_unrecorded` required (the value a recording made before it replays with). Recorded, and served back in a replay whatever the replay's command line says; once removed, its name and kept value go in `RETIRED_GAMEPLAY_FLAGS`, and a recording of the other value is refused |

Both flags below are kill switches with an external effect. A wrong declaration is refused as
`glitchygames.feature_flags` is imported. Every flag is read somewhere in the engine's or a
member's source by a declared name, and none is read by the doors, the recorder, the random
streams, the clocks or the replay (`tests/test_feature_flag_source_guard.py`).

- `--lucid-circuit, --no-lucid-circuit` (`bool`, default on; `kill-switch`, `external`): Lucid Circuit, the local AI: it needs the AI service installed, and is never used with --headless or in a replay; unavailable in the browser, which cannot start processes
- `--font-downloads, --no-font-downloads` (`bool`, default on; `kill-switch`, `external`): Downloading fonts a game needs that are not cached yet: never used with --headless or in a replay, and GLITCHYGAMES_FONT_DOWNLOADS=never forbids it; in the browser too, where the page's player is asked first (Download / Play without) and the fonts are kept in IndexedDB

!!! note "Wanted and possible, no more"

    Whether a run may use a feature is the feature's own gate. Lucid Circuit's is
    `reason_lucid_circuit_is_off()` in `src/glitchygames/ai_link.py`: the engine's AI link and
    Bitmappy's AI ask it, and each run it is off in logs why at INFO.
    Font downloads' is `reason_font_downloads_are_off()` in `src/glitchygames/fonts/downloads.py`
    (the variable, a replay, `--headless`, then the flag).

A feature switch is never a constant, and a flag is never read as a module is imported:
`tests/test_feature_flag_source_guard.py` scans the engine's and every member's source for both.

### Layer 2: event managers and fonts

#### Controller Options

Added by `ControllerEventManager.args()` in `src/glitchygames/events/controller.py` (see
[Event System](event_system.md#one-device-one-event-layer)).

- `--input-mode {auto,joystick,controller}` (`choice`): Which gamepads the game sees (default: auto, every device; a mapped pad sends controller events, any other device joystick events; joystick: every device sends joystick events; controller: mapped pads only)
- `--axis-deadzone` (`unit_interval`): Gamepad axis deadzone from 0.0 to 1.0: an axis position nearer its center reads as centered (default: 0.15). One value for every device and both event layers (a deadzone belongs to the physical stick, which `--input-mode` can read on either layer). A trigger axis is bound with `bind(controller_axis=..., trigger=True)`: the joystick layer's -1.0 (rest) to 1.0 is stretched to 0.0 to 1.0 before the deadzone and the threshold, so it reads as on the controller layer (BUGS.md #248) A game's maps follow it when built with `ActionMap.from_engine_options(options)`, as every bundled game's are; a player's deadzone saved with a map (`ActionMap.to_dict`) wins over it on load unless the game passes `deadzone=` to `from_dict`. It decides gameplay, and a recording holds the sticks' raw positions, so the recording also holds the deadzone and its replay plays under the recorded one whatever `--axis-deadzone` the replay is given (it is not in `REPLAY_LOCAL_OPTIONS`; tested by `TestRecordedAxisDeadzone` in `tests/world/test_gameplay_replay.py`)

#### Font Options

Added by `FontManager.args()` in `src/glitchygames/fonts/font_manager.py`.

- `--font-name FONT_NAME` (`str`): Font to use (default: the bundled Vera; the bundled variants are Vera, VeraBd, VeraIt and VeraBI; any other catalog id, such as `noto-sans-regular`, resolves through the font catalog (the game's own `fonts/catalog.toml` first, then the engine's, see the Fonts page); any other name is looked up among the system's fonts). It reaches the text sites that draw through `bundled_font` (`glitchygames.fonts.font_manager`) and the widgets: the pause and game-over screens, HUDs, the debug overlay and Bitmappy's menus (Bitmappy no longer forces Vera); a site that wants bold gets the bold face of the named family (VeraBd for Vera), or the system font asked bold
- `--font-size FONT_SIZE` (`int`): size of the default font, and the scale of every other engine text size, in proportion to 14 (`--font-size 28` draws text twice as large) (default: 14). Sites whose layout is built for one size (Zombies and Mr. Muncher) keep absolute sizes and ignore it
- `--font-bold` (`store_true`, default `False`): draw text bold
- `--font-italic` (`store_true`, default `False`): draw text italic
- `--font-antialias`, `--no-font-antialias` (`BooleanOptionalAction`): antialias text (default: True). freetype fonts carry it; every `pygame.font` render call passes `FontManager.antialias()`, except the channel 3 screen's digit, which stays hard-edged on purpose
- `--font-dpi FONT_DPI` (`int`): the resolution, in dots per inch, font sizes are scaled at (a size is in pixels at 72) (default: 72). It reaches every `bundled_font` and `FontManager` font, absolute sizes included (not the channel 3 digit)

The style options reach every font `FontManager` loads; a font configuration that gives its own `font_bold`, `font_italic`, `font_antialias` or `font_dpi` overrides them. All four are in the font cache key.
- `--font-system {auto,pygame,freetype}` (`choice`, default `auto`): `auto` leaves each site on the renderer it always used: `TextSprite` and the other widgets draw with freetype (`FontManager.get_font()`), and the games', screens', overlay's and demos' lines (`bundled_font`, a `TextFont`) with pygame.font; the option itself changes nothing by default (the fonts' own default-look fixes are listed in the README's Font Options). `pygame` or `freetype` forces every site. Under `pygame` a `bundled_font` line is padded to one pixel more than the font's height (`pad_to_line_height`), so text sprites are that pixel taller. Under `freetype` a line is laid out on pygame.font's height and ascent but is as wide as both pygame.font's advance and freetype's ink (freetype does not kern as SDL_ttf does), so no glyph is clipped and a text sprite's rect can be a pixel or two wider or taller than under `auto`. The Zombies channel 3 screen's digit always uses pygame.font

#### Game Options

Added by `GameEventManager.args()` in `src/glitchygames/events/game.py`.

- `-l, --log-level {debug,info,warning,error,critical}` (`choice`, default `warning`): set the logging level (default: warning; a bug report asks for info)
- `--no-unhandled-events` (`store_true`, default `False`): fail on unhandled events. Off by default for players; the test harness turns it on
  (`tests/unhandled_events_raise.py`). A replay follows its own command line, never the recording's
  value (`REPLAY_LOCAL_OPTIONS`)
- `-p, --profile` (`store_true`, default `False`): enable profiling
- `--invalid-high-scores {refuse,drop}` (`choice`, default `refuse`): what a high-score table
  (`glitchygames.state.high_scores`) does with a saved entry it cannot read: refuse it (keep the
  file as it is, save nothing; the game-over screen still shows the run's score) or drop it with
  a warning
- `--missing-fonts {error,fallback}` (`choice`, default `error`): what the game does when a font
  it declares (`Scene.FONTS`, and a `--font-name` that is a catalog id) is still missing after
  the wrapper's loading screen: no connection, a failed download, Esc during loading, or
  downloads off (`--no-font-downloads`, `--headless`, `GLITCHYGAMES_FONT_DOWNLOADS=never`).
  `error` stops the game before its first frame: the loading screen names each font, why, and
  the three fixes (connect and launch again, `<game> --font-cache-fill`, `<game> --missing-fonts
  fallback`) until the player dismisses it, or, with no window anyone can answer (`--headless`,
  the dummy driver), the log and standard error say it; the game then exits with
  `ExitCode.SERVICE_UNAVAILABLE`, so CI fails. `fallback` starts the game, each missing font
  logged once and drawn by the fallback font. The owner's decision 15 (2026-12-06); the loader is
  `src/glitchygames/fonts/font_loader.py`, whose docstring is the contract. A replay never runs the
  loader and never takes a recorded value of this option (`REPLAY_LOCAL_OPTIONS`)

#### Midi Options

Added by `MidiEventManager.args()` in `src/glitchygames/events/midi.py`. MIDI starts only when a
port is named: with neither option given the manager asks the devices door nothing about MIDI,
PortMidi is never initialized and a recording holds no MIDI answers.

- `--midi-input NAME` (`append`, default none): open the MIDI input port with this name, as PortMidi lists it (repeatable; the first port of that name that is an input, and naming one twice opens it once). A port that is not present, or that fails to open, is logged once and skipped; the run goes on. The game then receives its messages as `MIDIIN` events (`docs/architecture/event_system.md`, MIDI ports)
- `--midi-output NAME` (`append`, default none): open the MIDI output port with this name (repeatable), as `--midi-input`

Both are recorded in a recording's options, and a replay takes the recording's, not its own
command line's (they are not `REPLAY_LOCAL_OPTIONS`), so a replay opens the ports the recorded
run named and never depends on the replaying machine's port names. A recording made before
the options existed names none, so its replay opens none whatever its command line says.

#### Reserved groups (empty, no arguments yet)

These event managers create their group as an extension point but add no options, so `--help`
leaves them out.

| Group Name | Source File | Manager Class |
|------------|------------|---------------|
| App Options | `events/app.py` | `AppEventManager` |
| Sound Mixer Options | `events/audio.py` | `AudioEventManager` |
| Drop Options | `events/drop.py` | `DropEventManager` |
| Joystick Options | `events/joystick.py` | `JoystickEventManager` |
| Keyboard Options | `events/keyboard.py` | `KeyboardEventManager` |
| Mouse Options | `events/mouse.py` | `MouseEventManager` |
| Touch Options | `events/touch.py` | `TouchEventManager` |
| Window Options | `events/window.py` | `WindowEventManager` |

### Layer 3: the game

#### Bitmappy v1.0 Options

Added by `BitmapEditorScene.args()` in `src/apps/bitmappy/src/bitmappy/editor.py`; the heading is
`<NAME> v<VERSION> Options`.

- `-v, --version` (`version` action): print the game version and exit
- `-s, --size SIZE` (`str`): the canvas size in pixels, WIDTHxHEIGHT (default: 32x32)
- `--file FILE` (`str`, default none): a sprite file (our sprite format or a PNG) to open when the
  editor starts, through the same call as File > Load, so a bad path is reported in the editor's
  text box and the editor still starts

#### Other games

The other games add their own options the same way:

| Game | File | Arguments |
|------|------|-----------|
| Paddle Slap | `src/games/paddleslap/src/paddleslap/__init__.py` | `-v, --version`, `-b, --balls` (int, default 1), `--ball-spawn-mode` (choice, default `paddle_only`) |
| DT Demo | `src/demos/dt-demo/src/dt_demo/__init__.py` | `-v, --version` |
| Sound Board Demo | `src/demos/sound-board-demo/src/sound_board_demo/__init__.py` | `-v, --version` |
| Mascot Demo | `src/demos/mascot-demo/src/mascot_demo/game.py` | `-v, --version`, `--fireflies N` (default `6`, at least 1: how many fireflies live in the clearing, each a light; gameplay, recorded), `--firefly-flight` / `--no-firefly-flight` (default `--no-firefly-flight`: the fireflies stand at their homes, as before flight; with the flag they wander; the G key switches it while playing; gameplay: recorded, replays the same), `--forest-floor-light {on,off}` (default `on`: whether the floor where the fireflies fly is lit; off leaves it unlit, not absent; graphics only, never the game; the F key switches it while playing), `--forest-light-pools {floor,off}` (default `floor`: the floor light lit from light pools, each light's pool cached by what the light is and drawn where it is; off relights it by its light key; graphics only), `--forest-lighting {off,a,b}` (default `b`: how much of the forest the lights reach; graphics only; the L key cycles it), `--light-combine {per-pixel,per-patch,patch-average}` (default `per-patch`: how each lamp's lit pixels become lights; graphics only; the C key cycles it) |
| Clockwork Keep | `src/games/clockwork-keep/src/clockwork_keep/game.py` | `--floor` (int, one of 0, 1, 2; default 0) |
| Brave Adventurer (both editions) | `src/games/brave-adventurer/src/brave_adventurer_core/scene.py` | `-v, --version` |
| Brave Adventurer's title screen | `src/games/brave-adventurer/src/brave_adventurer_modes/title.py` (`add_game_argument`; the launcher, `launcher.py`, reads `--game` before the engine's parser, which never sees it, and `TitleScene.args()` lists it in `-h`) | `--game {classic,papyrus}`, `-v, --version` |
| Zombies Ain't My Neighbors | `src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/title.py` | none yet |
| Joystick Demo, Text Input Demo, Mr. Muncher, Drawing Fire | (no `args()`) | none (the engine's `--input-mode` chooses what the Joystick Demo shows) |
| Bitrot Adventures | `scripts/bitrotadventures.py` | `-s, --some-game-specific-option` |
| Animation Demo | `scripts/animation_scene_full_demo.py` | `-v, --version` |

## What `--help` Looks Like

`uv run bitmappy --help` prints a usage line, the `options:` group (`-h, --help`), then each
group in the order the layers add them: Graphics and Diagnostics Options, Feature Flags,
Controller, Font, Game and Midi Options, then `Bitmappy v1.0 Options`. argparse leaves out groups
with no arguments (App, Sound Mixer and the other reserved groups). Every option it prints, with its
help text, is listed in [Complete Flag Reference](#complete-flag-reference).

## How to Add Arguments to a New Event Manager

If you are adding arguments to a currently-empty event manager group, follow the
existing pattern:

```python
# In src/glitchygames/events/mouse.py

@classmethod
def args(cls, parser: argparse.ArgumentParser) -> argparse.ArgumentParser:
    group = parser.add_argument_group('Mouse Options')

    group.add_argument(
        '--mouse-sensitivity',
        type=float,
        default=1.0,
        help='Mouse sensitivity multiplier (default: 1.0)',
    )

    return parser
```

The engine already calls your manager's `args()` method — you just need to
add `add_argument()` calls to the existing group.

## How to Create a New Game with Arguments

```python
from glitchygames.engine import GameEngine
from glitchygames.scenes import Scene


class MyGame(Scene):
    NAME = 'My Game'
    VERSION = '1.0'

    @classmethod
    def args(cls, parser):
        """Add game-specific arguments.

        Args:
            parser: An argument group (not the root parser).
        """
        parser.add_argument(
            '-v', '--version',
            action='version',
            version=f'{cls.NAME} {cls.VERSION}',
            help='print the game version and exit',
        )
        parser.add_argument(
            '--difficulty',
            choices=['easy', 'medium', 'hard'],
            default='medium',
            help='game difficulty level',
        )

    def __init__(self, options):
        super().__init__(options=options)
        # Access your arguments via self.options
        self.difficulty = self.options['difficulty']


def main():
    GameEngine(game=MyGame).start()
```

Your arguments will automatically appear under **"My Game v1.0 Options"** in
the `--help` output, separate from all engine-level flags.
