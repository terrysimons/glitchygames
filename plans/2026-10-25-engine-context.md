# Engine Context (master plan)

Status: **folded into the Arcade's master plan on 2026-11-08** (the owner: "Rewrite the plan
order"): each remaining sub-plan is now part of the Arcade sub-plan that needs it
([2026-10-23-arcade-showcase.md](2026-10-23-arcade-showcase.md), Sub-plans: sub-plan 2 is Arcade
1; 3, 4, 6 and 7 are Arcade 3; 5 is Arcade 4; 8 was to go with Arcade 5, and was moved to a
later Arcade sub-plan by the owner on 2026-11-20, not done; sub-plan 3's browser and thread rules
with Arcade 8). This file stays as the reference for the audit table and the
decisions. Sub-plan 1 implemented and verified on feature/engine-context-state (commits
9d3a162e^..364f4910, the documentation commits included; whole-branch verification in its
Task 10), merged as #108. Sub-plan 2
([2026-10-27-engine-context-2-engine-state.md](2026-10-27-engine-context-2-engine-state.md),
begun on `feature/engine-context-2-engine-state`, rebased onto main as `arcade-1-engine-state`):
done (Tasks 1-17, commits 597d028f through the final-review fixes, 2026-11-10; PR #171), rows
C7-C15 and C17-C20 below in the context, the read-only views, the process-state guard and the
font-cache guard; the whole-branch verification and the performance gate passed. Sub-plans 1 and 2 have full
implementation plans; sub-plans 3-8 are one line each below and get
their plans when each starts, written against how the one before turned out. Execution is
subagent-driven (superpowers:subagent-driven-development), for every sub-plan. This file is
listed in `LIVING_PLAN_FILES` in `tests/test_suite_collection.py` (it passes the
living-documentation path guard); the sub-plans stay off that list (they quote existing
docstrings exactly).


Spec: [the Arcade master spec](2026-10-23-arcade-showcase.md), its sub-plan 1 ("Engine context
(its own master plan with sub-plans): `EngineContext`, the default context, switching, the
isolation tests. First."). This is that master plan; its sub-plans link back here.

## Goal

Several games running in one process, each in its own **engine context**, without any of them
seeing another's state: the Arcade runs nine-to-ten live, silent `DemoPlayer` tiles and the
highlighted one large with sound, each player in its own context, and a launched game in a fresh
context of its own (one process: the browser has no child processes). Ordinary games, which never
create a context, run in the **default context** and do not change: every existing test, golden
replay, golden trace and bundled demo passes unchanged in it.

What "state" means here: everything a running game depends on that is not on an object the game
holds. Today all of it is process-wide (module globals, class attributes, singletons), so a
second game in the same process would read the first one's random streams, frame clock, doors,
polled input, scene manager and options.

## The end state this plans for

- The engine at `src/glitchygames/`, with no example games left inside it; games in
  `src/games/<game>/`, demos in `src/demos/<demo>/`, apps in `src/apps/<app>/` (Bitmappy, the
  Arcade at `src/apps/arcade/`); every game discovered by an entry point; recordings name games
  by logical names.
- Nothing in these plans depends on a game's location. Engine tests use stand-in scenes inside
  `tests/`, never a real game's module path. Where the audit names a game's own state it names
  the game, not a path.

## The audit: every piece of process-wide mutable state a running game depends on

Treatments:

- **per context**: owned by the context; a new context starts with a fresh value, as a fresh
  process would. The sub-plan that moves it is named.
- **shared**: one per process (the display, the mixer, SDL's event queue, the joystick
  subsystem, the platform's clipboard). A context that does not own it is kept off it, as the
  last column says.
- **read-only**: constants, declarations, or caches of values computed only from their keys,
  which nobody writes after making them; sharing them cannot leak anything.

Line numbers are as of commit 53869ac4, except where a row says otherwise: sub-plan 2
(2026-11-10) marked its rows done, corrected C16's and S3's locations, and added C20, S16-S20
and R15-R17, their locations as of 95042b8c. `tests/test_process_state_guard.py` is this audit
as a guard (sub-plan 2, Task 13): it scans the engine and every member for module- and
class-level state, and each piece it finds is a slot or is listed in its `PROCESS_STATE` with
the row below that covers it and why.

### Per context (20)

| # | State | Where | What it holds | Sub-plan |
|---|---|---|---|---|
| C1 | `_ActiveSnapSettings.default_mode` | `src/glitchygames/pixel_snap.py:61-64` | the default `PixelSnapMode` (the running scene's `PIXEL_SNAP_MODE`, set at scene setup) | 1 |
| C2 | `_ActiveBackgroundSettings.default_pattern` | `src/glitchygames/backgrounds.py:113-116` | the background a scene that sets none shows (`--default-background`) | 1 |
| C3 | `_CURRENT` | `src/glitchygames/input/state.py:327` | this frame's polled `InputSnapshot` | 1 |
| C4 | `_STATE` (`EngineRandomState`) | `src/glitchygames/randomness.py:71-79` | the master seed and every named `random`/numpy stream | 1 |
| C5 | `_REGISTRY` (`_SourcesRegistry`) | `src/glitchygames/sources.py:243-265` | the installed and scoped doors, `frames_started`, the frame clock, redelivered events, discarded scope posts, the save-store and device-answer observers | 1 |
| C6 | `SceneManager._instance` (with `__new__`, `_reset`) | `src/glitchygames/scenes/scene.py:191, 197-201, 305-317` | the scene manager and everything on it: active scene, frame number, supervision, playback scope, instant-replay journal, debug overlay, SCREEN shake, rumble, live audio, pacing clock and deadlines | 1 |
| C7 | `SceneManager.OPTIONS` | `src/glitchygames/scenes/scene.py:193` | the engine's options, copied on by the `game_engine` setter | 2, done (6e0eaa4d): on the scene manager (`manager.engine_options`), the old name a read-only view (answers 1, 2) |
| C8 | `GameEngine.OPTIONS` | `src/glitchygames/engine/game_engine.py:407` | the run's parsed options | 2, done (6e0eaa4d): on the engine (`engine.options`), the old name a read-only view (answers 1, 2) |
| C9 | `GameEngine.game` | `src/glitchygames/engine/game_engine.py:398` | the running game | 2, done (95721b56, 9e9bd512): on the engine (`engine.game`, the class; `engine.running_game`, the scene it built), the old name a read-only view (answers 1, 2) |
| C10 | `GameEngine.EVENT_HANDLERS` | `src/glitchygames/engine/game_engine.py:420` | event type to bound methods of one engine instance | 2, done (91baf38c): on the engine (`engine.event_handlers`), the old name a read-only view (answers 1, 2) |
| C11 | `GameEngine.LAST_EVENT_MISS`, `MISSING_EVENTS`, `UNIMPLEMENTED_EVENTS` | `src/glitchygames/engine/game_engine.py:409-411` | per-run event bookkeeping | 2, done (95721b56): on the engine (`engine.last_event_miss`, `missing_events`, `unimplemented_events`), the old names read-only views (answers 1, 2) |
| C12 | `ResourceManager.__instances__` | `src/glitchygames/events/base.py:344` | the shared event managers (keyboard, mouse, joystick, controller, ...) and the `FontManager` | 2, done (deaf3740): one per class per engine context (`SHARED_INSTANCES_SLOT`) |
| C13 | `FontManager.OPTIONS` | `src/glitchygames/fonts/font_manager.py:137` | the font options of the run | 2, done (4bbc3bb3): a slot, `FontManager.OPTIONS` a read-only view of it |
| C14 | `performance_manager` (`AdaptiveClamping._instance`) | `src/glitchygames/performance/adaptive_clamping.py:78, 925` | FPS statistics and the per-scene shutdown reports | 2, done (f1482825): a slot, `performance_manager` a read-only module view; an outer game's report is the aggregate (answer 3) |
| C15 | `Singleton`, `SingletonBitmappySprite`, `FocusableSingletonBitmappySprite` `__instance__` | `src/glitchygames/sprites/bitmappy_sprite.py:1019, 1053, 1101` | one-per-process widgets | 2, done (a42cc82e): one per class per engine context |
| C16 | `MultiControllerManager._instance` | `src/apps/bitmappy/src/bitmappy/controllers/manager.py:69` | Bitmappy's controllers (a Bitmappy demo tile and a launched Bitmappy each need theirs) | the player roster (`plans/2026-10-28-player-roster-design.md`, `feature/player-roster`; the owner, 2026-10-28) |
| C17 | `_unhandled_event_types` | `src/glitchygames/events/base.py:200` | the event types already logged under `--debug-events` (log once each) | 2, done (4aab9d4b) |
| C18 | `Sprite.SPRITE_COUNTERS`, `SPRITE_BREAKPOINTS`, `SPRITE_COUNT` | `src/glitchygames/sprites/sprite.py:45-46` (`SPRITE_COUNT` `:49`) | sprite creation counters, breakpoints and count of the run | 2, done (fa69f8ff): a slot (`sprite_counters()`), the old names read-only views |
| C19 | `_INTERNAL_POSTS` (`InternalEventPosts`) | `src/glitchygames/recording.py:414` | code-posted events awaiting their pump, their owners, live-game and input posts | 2, done (7eb16f94, a62f2570) |
| C20 | `<GameClass>.options` (found by sub-plan 2's review) | `src/glitchygames/engine/game_engine.py:1129` (`initialize_arguments` set the game's options on its scene class) | the run's options, on a class every context shares | 2, done (0d98b33f): removed; each engine keeps its own and the scene gets them at construction |

Beside C16, `tests/test_process_state_guard.py` listed Bitmappy's two other pieces of process
state under it: its onion-skinning manager (`onion_skinning_manager`,
`src/apps/bitmappy/src/bitmappy/onion_skinning.py`) and its AI training state
(`ai_training_state`, `src/apps/bitmappy/src/bitmappy/constants.py`). Since 2026-11-21
(`fix/bitmappy-context-slots`) the manager is a slot (`bitmappy.onion_skinning.manager`) and the
training state is S21 (shared, read-only package data), so neither stands in the way of a
Bitmappy in more than one engine context; C16 still does.

C19 moves into the context in sub-plan 2 with the other engine state; where a context's posts
go (today `pygame.event.post` into SDL's one queue, item S5) is sub-plan 6's. The 15 lines of
`tests/test_recording.py` that reach `recording._INTERNAL_POSTS`, and the 4 that reach
`events.base._unhandled_event_types` (C17), are rewritten by sub-plan 2 under the rule for
tests of moved state (Decisions, 1).

### Shared (20)

| # | State | Where | What it holds | How a context that does not own it is kept off it | Sub-plan |
|---|---|---|---|---|---|
| S1 | the display surface | `pygame.display`; opened by `GameEngine.initialize_display` and `src/glitchygames/display_mode.py:66`; 13 readers of `pygame.display.get_surface()` in the engine | the one window | only the presenting context presents; an inner context renders into a surface of its own (its render target) at its own resolution and never calls `set_mode` | 4; done in [Arcade 3](2026-11-12-arcade-3-inner-game.md) (`src/glitchygames/render_target.py`: the engine reads `display_surface()`; Bitmappy still reads `get_surface()` itself, `plans/future-work.md`) |
| S2 | window services | caption (`src/glitchygames/engine/game_engine.py:1510`, `src/glitchygames/scenes/scene.py:2741`), icon (`game_engine.py:401-403, 1507`, the class attribute `GameEngine.icon`), cursor (`game_engine.py:1488`), grab (`game_engine.py:3353-3359`), key repeat and text input (`src/glitchygames/ui/text_widgets.py:1153-1197`, `src/glitchygames/ui/inputs.py:192`), mouse visibility (Bitmappy) | what the window does | set only from the presenting context; an inner context's calls are dropped (it gets no real input, so repeat and text input mean nothing to it) | 4; caption and icon done in [Arcade 3](2026-11-12-arcade-3-inner-game.md); open: an inner game still calls SDL's key repeat (the text-input demo's tile changes the outer game's), text input start and stop (`src/glitchygames/ui/text_widgets.py:1218, 1260, 1274, 1328, 1503, 1509`) and Bitmappy's `pygame.mouse.set_visible` (`src/apps/bitmappy/src/bitmappy/animated_canvas.py:1153, 1175`), one `plans/future-work.md` entry |
| S3 | the mixer and its channels | `game_engine.py:2267-2276`; the mixer's channel partition (the live pool, the library, the reserved channels) `src/glitchygames/audio/voices.py:81` (`_partitioned_mixer`, which replaced `audio/live.py`'s `_pool_grown_mixer_channel_counts`); `release_channels` (`audio/voices.py:149-157`) clears it when any one context shuts down, so a second context still running loses its partition (open, sub-plan 5) | sound output | a context has an audio route: audible (the mixer) or silent (its sounds and live voices never reach the mixer); the pool belongs to the audible context | 5; done in [Arcade 4](2026-11-13-arcade-4-sound.md): an audio route per context (`src/glitchygames/audio/route.py`); a host declares its inner games once before anything plays (`Scene.INNER_GAMES`, `reserve_inner_game_channels`), the mixer grown once to two heard sets and a live pool per inner game; an inner build never partitions, so `release_channels` is only ever the outer's; a silent context's plain plays find every channel reserved, its voice table makes no mixer call, its live chunks play at volume 0 on its own pool; switching the heard game stops the old one's sounds; `FrameSilencer` in an inner context stops only its own channels |
| S4 | the music stream | `pygame.mixer.music`; `src/glitchygames/replay/silence.py:147` (`_MUSIC_FOLLOWING`, which replaces `pygame.mixer.music.pause`/`unpause`) | one music track | music only from the audible context; a silent context's music calls are dropped | 5; open (no game uses `pygame.mixer.music`; `plans/future-work.md`): [Arcade 4](2026-11-13-arcade-4-sound.md) keeps only `FrameSilencer` off it in an inner context |
| S5 | SDL's event queue | read by `GameEngine._pump_events` through the live doors; written by `pygame.event.post` (`src/glitchygames/recording.py:596`) | real input and posted events | only the presenting context pumps it; an inner context gets its events from its doors (a recording) and its posts go to a queue of its own | 6; done in [Arcade 3](2026-11-12-arcade-3-inner-game.md) (`recording.private_event_queue()`) |
| S6 | SDL's blocked and allowed event types | `src/glitchygames/events/base.py` (`allow_every_event_type`), `src/glitchygames/replay/input_blocking.py:142-151`, every event manager's `set_allowed` | which types SDL queues | an inner context never blocks or allows (its doors never read SDL) | 6; done in [Arcade 3](2026-11-12-arcade-3-inner-game.md): every engine call that blocks or allows goes through `events.set_event_types_allowed` (`src/glitchygames/events/base.py`), which changes nothing in an inner context (`allow_every_event_type`, the ten event managers' constructors, the two `--input-mode joystick` blocks in `game_engine.py`); the replay's `EventTypeBlock` is reached only from SDL's queue, which an inner context never drains |
| S7 | the joystick subsystem | `src/glitchygames/input/devices.py` (`LiveDeviceRegistry`), `pygame.joystick.init` (`src/glitchygames/events/joystick.py`) | real pads | an inner context's devices are replay stand-ins (`ReplayJoystick`, `ReplayController`); it never rumbles | 6 |
| S8 | process services | signal handlers (`game_engine.py:1798-1808`), `pygame.register_quit` (`:999`), `sys.setswitchinterval` (`:1037`), the SDL environment variables (`SDL_DRIVER_VARIABLES` `:173`, `SDL_NO_SIGNAL_HANDLERS` `:1033`), `pygame.init()` (`:1041`), `pygame.fastevent` (`:1049`); `GameEngine.PYGAME_FOUND_WITH_SDL_SIGNAL_HANDLERS` (`game_engine.py:902`, rebound at `:1404, 1409`: whether this process's pygame started with SDL's signal handlers, in no context; the controller's ruling, 2026-10-29); `pygame.freetype.set_default_resolution` (was `FontManager.__init__`'s, from the making context's `--font-dpi`, so the last `FontManager` made won: removed in #346, each font gets its context's dpi as its own resolution, and `tests/leaked_state_guard.py` fails a test that changes the default) | the process | set only by the outer (process-owning) engine; an inner engine never touches them | 7; partly done in [Arcade 3](2026-11-12-arcade-3-inner-game.md): an inner engine installs no signal handlers and never changes SDL's driver variables; it still calls `pygame.init()` (a no-op once started), `sys.setswitchinterval` and `pygame.register_quit` (one entry per inner game, never removed, `plans/future-work.md`), sets the SDL signal hint and `SDL_MOUSE_FOCUS_CLICKTHROUGH` only when unset (`os.environ.setdefault`); its `FontManager` no longer sets `pygame.freetype.set_default_resolution` (#346) |
| S9 | the clipboard registry | `src/glitchygames/clipboard.py:133` | the player's clipboard (the browser page installs its own) | stays shared: it is the player's; an inner context gets no real input, so never pastes | none |
| S10 | the user-files registry | `src/glitchygames/user_files.py:56` | the browser's file picker and downloads | stays shared: the player's | none |
| S11 | the disk-save change observers | `src/glitchygames/state/manager.py:55` | the browser's IndexedDB flush | stays shared: demo contexts use `MemorySaveManager` and never call it | none |
| S12 | the viewer's sleep timer | `src/glitchygames/replay/viewer.py:85` | a `FastTimer` and its measured sleep model | stays shared: it paces the outer viewer only and holds no game state | none |
| S13 | `HashableEvent._hashing_ids`, `_comparing_ids` | `src/glitchygames/events/base.py:892, 924` | recursion guards, empty between calls | stays shared: empty whenever a switch can happen | none |
| S14 | `_scenes_warned_about_double_update` | `src/glitchygames/world.py:23` | scenes already warned (weak) | stays shared: keyed by scene, so it is per context in effect | none |
| S15 | Bitmappy's `_RUNNING_AI_MANAGERS`, `_AI_REQUEST_COUNTER` | `src/apps/bitmappy/src/bitmappy/ai_manager.py` | running AI workers (weak), request ids | stays shared: unique ids and shutdown bookkeeping across the process (AI features are off in the browser) | none |
| S16 | `RendererService.pygame_initialized` | `src/glitchygames/services/renderer_service.py:79` | whether the sprite API server's renderer started pygame | stays shared: the process's pygame, and the API server's, not a game's | none |
| S17 | the recording tools' temporary module-function swaps | `src/glitchygames/replay/tools/scripted_sessions.py:182, 186` (`setattr(live_sources, ...)`: `glitchygames.live_sources.capture_live_snapshot`, `polled_input_follows`); `src/glitchygames/replay/tools/golden_traces.py:389-396` (a loop over pairs, which the guard's scan cannot see) | a module function replaced while a tool records, restored in a `finally` | stays shared: `record-session` and `record-golden-trace` record one game in their own process, never inside a game or an inner context | none |
| S18 | `_NAMED_CUSTOM_EVENT_TYPES` | `src/glitchygames/events/base.py:151` | pygame's custom event types by name | stays shared: pygame allocates them once per process, and each name is registered once, at its module's import | none |
| S19 | Bitmappy's MasterHUB `_REGISTRY` | `src/apps/bitmappy/src/bitmappy/masterhub.py:28` | the MasterHUB installer the browser page registers | stays shared: the player's, as S9 and S10 are | none |
| S20 | `_warned_hertz_values` | `src/glitchygames/audio/pitch.py:79` | the out-of-range frequencies already warned about (each warned once) | **open: not yet per context**: a second context never warns about a value the first did | none yet |
| S21 | Bitmappy's AI training library `_INSTALLED` | `src/apps/bitmappy/src/bitmappy/training_library.py` | the training examples built from the packaged sprite files (was `constants.ai_training_state`) | stays shared, read-only package data: frozen (`TrainingLibrary`), installed once by `load_ai_training_data()`; a later load is ignored (2026-11-21, `fix/bitmappy-context-slots`) | none |

### Read-only (17)

| # | State | Where | Why sharing it is safe |
|---|---|---|---|
| R1 | `EXAMPLES_LAYERS`, `MEMBER_LAYERS` | `src/glitchygames/logical_names.py:23, 35` | data, never written |
| R2 | `_default_colors` and the colour constants | `src/glitchygames/color/constants.py:29` | constants |
| R3 | `_EMPTY`, `_SCANCODE_OF_KEY_CODE`, `IDLE_INPUT` | `src/glitchygames/input/state.py:59, 71, 319` | immutable |
| R4 | `_NON_FINITE_FLOAT_NAMES`, `_TAG_DECODERS` | `src/glitchygames/recording.py:353, 774` | tables |
| R5 | `_SDL_CONTROLLER_MODULE` | `src/glitchygames/input/devices.py:70` | an import's result |
| R6 | `functools.cache` of the source revision and the machine | `src/glitchygames/build_info.py:224`, `src/glitchygames/machine_state.py:315` | one machine, one checkout |
| R7 | the background pattern cache | `src/glitchygames/backgrounds.py:245` | drawn from (pattern, size) only; its docstring: copy it, never draw on it |
| R8 | the debug text backing cache | `src/glitchygames/debug/panels.py:33` | identical blank backings by size |
| R9 | `FontManager.RENDER_CACHE`, `_font_cache` | `src/glitchygames/fonts/font_manager.py:138-139` | fonts and renders by their settings, one cache per process (the owner, 2026-10-25); safe only while nothing changes a cached font's style in place (bold, italic, underline, size), which sub-plan 2's guard test enforces |
| R10 | Bitmappy's `PIXEL_CACHE` | `src/glitchygames/bitmappy/pixel_sprite.py:22` | pixel surfaces by colour and size |
| R11 | the API server's `lru_cache` settings | `src/glitchygames/api/dependencies.py:8-30` | the server's configuration (not a game's) |
| R12 | class declarations and defaults | `Scene.TARGET_FPS` and the other scene declarations (`src/glitchygames/scenes/scene.py:2802-2824`), `GameEngine.USE_FASTEVENTS` (`game_engine.py:412`, decided by the pygame version), the class defaults `GameEngine.trace_recorder`/`replay_sources`/`rebaseline`/`recording_write_failed` (`game_engine.py:425-435`, overridden on the instance), `SceneManager._initialized` | declarations; each instance sets its own |
| R13 | the declared context slots (new in sub-plan 1) | `src/glitchygames/engine_context.py` (`_DECLARED_SLOTS`) | written once per slot, at import |
| R14 | the games' own module-level caches and tables | Brave Adventurer's gradient and pose caches, Drawing Fire's cached drawings, Clockwork Keep's floor tables | values computed from their keys or constants; sub-plan 2's guard keeps it that way for every member |
| R15 | the engine's event-type tables | `src/glitchygames/events/base.py`: `AUDIO_EVENTS` … `GAME_EVENTS`, `FPSEVENT`, `GAMEEVENT`, `MENUEVENT`, and `pygame_event_names` (`:59`, `functools.cache`, #114, behind `supported_events`) | computed from pygame at import (`pygame_event_names`: pygame's compiled event names, scanned once per process), never written; one pygame per process, so the same in every context (the controller's ruling, 2026-10-29, for `pygame_event_names`) |
| R16 | values immutable though the guard's rules cannot prove it | the instrument catalog's builds (`functools.partial` of a module function with constant arguments) and harmonic series (tuples computed at import), `src/glitchygames/audio/instruments/`; tuples a function returns (`VOICES`, `CHOIRS`, `SCALAR_CONVERSIONS`, ...); `Path.home()`-based paths (`src/glitchygames/ai_link.py` `DEFAULT_INSTALL_ROOT`); identity sentinels (`src/glitchygames/audio/engine.py` `SYSTEM_OWNER`) | partials, tuples, paths and sentinels, never written; 51 listings in `tests/test_process_state_guard.py`, each with its reason. A future mutable value of these kinds would be caught only by review |
| R17 | process-wide caches of values computed from their keys alone | `ENGINE_SOUND_CACHE` (`src/glitchygames/audio/library.py`: the engine's own sounds, one cache per process by design, the owner, 2026-11-02), the sound-asset caches (`src/glitchygames/audio/assets.py` `_CACHE`, `_DEFINITIONS_CACHE`: frozen values by path, reloaded when the file changes), the render kernels (`src/glitchygames/audio/render.py` `_lfsr_sequence`, `_anti_alias_kernel`), the instrument catalog's `_built` (`src/glitchygames/audio/instruments/registry.py`: each instrument built once per process) | read-only values by key; sharing them leaks nothing |

Totals: 20 per context (6 in sub-plan 1; 13 in sub-plan 2, done: C7-C15 and C17-C20; C16 to the
player roster), 20 shared (S20 open), 17 read-only. Every listing of each row is in
`tests/test_process_state_guard.py` (`PROCESS_STATE`), which also holds pieces the earlier rows
already cover (more colour constants under R2, `code_tree.py`'s landed-commit cache under R6,
more class defaults under R12, the games' tables under R14). Instance attributes (a `GameEngine`'s, a `GameHost`'s `TickPacer`, an
`InputDevices` registry, a `Scene`'s `game_time` and camera) are not in the table: an object
belongs to the context that made it.

## Design

### EngineContext: one object, a fixed interface, a slot per piece of state

`src/glitchygames/engine_context.py`, a leaf module (standard library only, so every module, the
leaf modules `sources.py` and `randomness.py` included, may import it):

```python
class ContextSlot[T]:
    def __init__(self, *, name: str, factory: Callable[[], T]) -> None: ...  # declared once
    name: str
    factory: Callable[[], T]

class EngineContext:
    def __init__(self, *, name: str) -> None: ...
    name: str
    def value[T](self, *, slot: ContextSlot[T]) -> T: ...        # made by the factory on first read
    def reset_value[T](self, *, slot: ContextSlot[T]) -> T: ...  # a fresh value (tests, new runs)
    @contextlib.contextmanager
    def active(self) -> Iterator[Self]: ...                     # with context.active(): ...

def current_context() -> EngineContext: ...
def default_context() -> EngineContext: ...
def declared_context_slots() -> tuple[ContextSlot[Any], ...]: ...
```

The interface is frozen: `EngineContext` never grows an attribute per subsystem. Each module
declares the state it owns as a slot, next to the code that uses it, and keeps owning its type:

```python
# src/glitchygames/randomness.py
ENGINE_RANDOM_STATE_SLOT: ContextSlot[EngineRandomState] = ContextSlot(
    name='glitchygames.randomness.streams', factory=EngineRandomState
)

def _engine_random_state() -> EngineRandomState:
    return current_context().value(slot=ENGINE_RANDOM_STATE_SLOT)
```

Rules (the module docstring states them; sub-plan 1 writes them):

1. Per-context state is a `ContextSlot`, declared once at module level with a unique dotted
   name; a second slot of the same name is refused (`DuplicateContextSlotError`).
2. Code reads a slot when it needs it, never as a module is imported (a module-level,
   class-level or default-argument read would hold the default context's value for every
   context); a scan of the engine and every member enforces it.
3. A context makes each value with the slot's factory the first time it is read, so a new
   context starts as a fresh process would.
4. `current_context()` is the context switched to last in this thread or asyncio task, else the
   default context.
5. `with context.active():` makes it current and puts the previous one back when the block ends,
   normally or by an exception (which propagates); switches nest.
6. A context owns only what its slots hold; the shared resources are arbitrated (below), never
   switched.

### The default context

A module-level `EngineContext(name='default')`, current whenever nothing has switched. An
ordinary game never creates a context, so everything it does happens in the default context,
exactly as the process-wide state behaved: `GameEngine.__init__`'s `reset_sources()`,
`reset_current_input()` and `seed_engine_random(...)` reset the current context's values, which
is the default one; `SceneManager()` returns the default context's scene manager. The test
harness's resets (`tests/harness.py`) reset the default context, and a new harness fixture fails
any test that leaves another context current. That is why the existing suite, golden replays,
golden traces and bundled demos are the guard: they all run in the default context and must
pass unchanged.

### How module-level functions resolve to the current context

Every public function keeps its signature; only its body changes from the module global to the
current context's slot value:

| Function | Reads |
|---|---|
| `active_sources()`, `install_sources()`, `push_scoped_sources()`, `frame_clock_seconds()`, `advance_frame_clock()`, `redeliver_events()`, the observers | `current_context().value(slot=SOURCES_REGISTRY_SLOT)` |
| `random_stream()`, `numpy_stream()`, `engine_random_seed()`, `reset_streams()`, `capture_stream_states()`, `restore_stream_states()` | `ENGINE_RANDOM_STATE_SLOT` |
| `frame_clock_milliseconds()`, `elapsed_seconds()`, `wall_clock_time()` (`src/glitchygames/clock.py`) | through `sources.py` (unchanged code) |
| `current_input()`, `set_current_input()`, `reset_current_input()` | `CURRENT_INPUT_SLOT` |
| `active_default_snap_mode()`, `resolve_snap_mode()` | `SNAP_SETTINGS_SLOT` |
| `active_default_background_pattern()`, `paint_default_background()` | `BACKGROUND_SETTINGS_SLOT` |
| `SceneManager()`, `SceneManager._reset()` | `SCENE_MANAGERS_SLOT`: a dict from the class constructed to its manager, looked up along the class's MRO exactly as the class attribute `_instance` was (a subclass without an entry of its own answers with its base class's) |

Objects are not bound to a context: a stream object, a `LiveSources`, a scene keeps working on
its own state wherever it is used. Only the module-level lookups depend on the current context,
which is why a context's frames must run inside its switch (sub-plan 3 makes a scene manager
refuse to run a frame step outside the context that made it).

### Switching

`with context.active():` sets a `contextvars.ContextVar` and resets it with its token when the
block ends. There is nothing to save or restore, because everything a context owns is in it: a
switch costs one `ContextVar.set` and one `reset`. Reentrancy: switches nest (`a` inside `b`
inside `a` is fine) and each block restores what was current when it began. An exception inside
a block propagates after the previous context is back; the caller decides what a failure means
(the Arcade's `DemoPlayer` marks its player crashed and goes on, as the spec's "A player that
raises" asks: sub-plan 3).

Why a `ContextVar` and not a module global pointer: in the browser the game runs as one asyncio
task whose ticks are awaited (`GameHost.run_async`, `src/glitchygames/host.py`); a switch held
across an `await` with a plain global would leak into any other task or JS callback that runs
meanwhile. A `ContextVar` is per task: a task made inside a switch keeps that context (asyncio
copies the context when it makes a task), and a switch in one task is never seen by another. A
thread sees the context current where it is started only when started with
`context=contextvars.copy_context()` (or on an interpreter with
`sys.flags.thread_inherit_context`); otherwise it sees the default context. Sub-plan 1 pins all
three behaviours with tests; sub-plan 3 decides the rule for the engine's own threads
(controller audio, voice recognition).

### Shared resources (sub-plans 4-7)

The rule: a context either owns a shared resource or never touches it. Exactly one context owns
the process's resources at a time: the outer game's (the Arcade's, or an ordinary game's
default context). The others are inner contexts.

- **Display**: an inner context renders its scenes into a render target of its own (an
  offscreen surface at its game's resolution) and never presents; only the owning context
  presents. The engine's readers of `pygame.display.get_surface()` read the context's render
  target instead (sub-plan 4 audits all 13). A launched game becomes the owning context and
  gets the window at its resolution; the Arcade's comes back after.
- **Window services** (caption, icon, cursor, grab, key repeat, text input): only from the
  owning context.
- **Mixer**: an audio route per context, audible or silent. A silent context's sounds, music
  and live voices never reach the mixer (the spec's "a muted player gets a silent audio
  context"). Today's `FrameSilencer` stops every sound in the process after each frame, which
  would silence the audible context too, so it cannot be the mechanism; sub-plan 5 adds the
  route and a guard (like the doors guard) on direct mixer use in the engine and every member.
- **SDL's event queue**: only the owning context pumps it (`GameEngine._pump_events` through its
  live doors). An inner context's doors serve a recording and never read SDL; its posts go to a
  queue of its own, so they can never reach the owning game (sub-plan 6, which also moves the
  internal-post tracker C19). Input blocking at SDL (`replay/input_blocking.py`) is only ever
  done by the owning context.
- **Joystick subsystem**: inner contexts get replay stand-in devices; no rumble reaches a real
  pad from an inner context.
- **Process services** (signals, SDL environment, `pygame.init`, the GIL switch interval): only
  the outer engine; an inner engine (sub-plan 7) is built without them.

### The browser

One thread; `GameHost.run_async` awaits one tick per animation frame. The Arcade is the outer
game in the default context; within one tick it runs each `DemoPlayer`'s frames synchronously,
`with player.context.active(): ...`, never across an `await`. The `ContextVar` makes a mistake
here harmless to other tasks, and sub-plan 3 makes it an error. The clipboard and user files
stay installed by the page for the process (S9, S10): they are the player's, and only the
owning context gets real input.

### The replay viewer: the first existing user

The watched replay is already an outer game ticking an inner one (`src/glitchygames/replay/
viewer.py`, through `EngineSources.hold_frame`), but both share one state. Sub-plan 8 moves the
inner recorded game into its own context while the viewer stays the outer game in the default
context: the viewer pumps SDL and reads its keys in the default context; each inner frame runs
inside the inner context. It proves the design on code that exists, with its tests and every
golden replay watched, before the Arcade's playback core (the spec's sub-plan 2) builds on it.
The playback scope (`src/glitchygames/replay/playback.py`) keeps working inside one context: its
scoped doors are pushed in the current context's registry; whether a scope becomes a context of
its own is the playback core's decision.

## Options considered and set aside

- **Save and restore the module globals on every switch** (copy each global out and back in
  around a context's frames): costs a copy of every piece of state per switch, ten times per
  Arcade frame; one forgotten global leaks silently; and objects held across a switch (a running
  shake's stream) would point at a copy that is no longer live. The playback scope does this by
  hand today for the streams, the frame clock and the FPS timer, and its rules are long because
  of it.
- **An attribute per subsystem on `EngineContext`** (`context.random_state`,
  `context.sources`): the leaf modules (`sources.py`, `randomness.py`) would have to import a
  module that knows every subsystem's type, an import cycle; and the class would change with
  every subsystem. Slots keep each module owning its state and its type.
- **Pass the context explicitly** (an `engine` argument down every call): every game calls
  `random_stream()`, `SceneManager()` and `frame_clock_seconds()` freely; threading a parameter
  through all of them rewrites every game and breaks "ordinary games do not change".
- **Thread-local storage**: the browser is one thread with asyncio tasks, so it would not
  isolate a switch held across an `await`; a `ContextVar` covers threads and tasks.
- **A plain module-global "current context"**: costs the same as a `ContextVar` and leaks a
  switch across an `await` (above).
- **One child process per game**: not possible in the browser (the spec, option B / D2).
- **Subinterpreters** (`concurrent.interpreters`, Python 3.14): would isolate module globals for
  free, but pygame-ce/SDL is one per process and not subinterpreter-safe, numpy does not load in
  subinterpreters, surfaces cannot cross interpreters without copying, and Pyodide has none.
- **A fresh import of the engine per context** (fresh module copies): class identity breaks
  (`isinstance` across contexts), memory doubles per tile, and pygame's state is shared anyway.

## Risks

- **Import-time reads**: a module that reads a slot at import (or in a class body or a default
  argument) holds the default context's value for every context. Sub-plan 1's scan of the
  engine and every member fails the suite on one.
- **A switch that never unwinds** (entered by hand, a generator suspended inside one): the
  wrong context stays current for the rest of the process. `with` blocks only; the harness
  fails a test that leaves another context current.
- **Frames run outside their context**: a scene manager made in context A, stepped while B is
  current, would advance B's frame clock and draw from B's streams. Sub-plan 3 binds a scene
  manager to its context and refuses a frame step elsewhere.
- **Hot paths**: `resolve_snap_mode` runs per sprite per frame, `random_stream` per draw,
  `active_sources()` several times a frame. A slot read is one `ContextVar.get` and one dict
  lookup (tens of nanoseconds); the commits' replay-metrics rows (the pre-commit hook) show any
  slowdown per golden replay, and sub-plan 7 measures ten contexts in one frame.
- **State nobody listed**: a module- or class-level mutable added later bypasses the contexts.
  `tests/test_process_state_guard.py` (sub-plan 2, Task 13) is the audit table as a guard (an
  AST scan of the engine and every member, like the doors guard's allowlist), so a new one fails
  the suite until it is a slot or listed as shared or read-only with its audit row and reason.
  What its scan cannot see: calls that change process-wide
  settings (S8's; `tests/leaked_state_guard.py` judges some per test, such as key repeat and
  pygame.freetype's default resolution), `setattr` on a receiver known only at
  run time (`golden_traces.py`'s swaps, S17), writes through an alias bound to a class by
  assignment, and writes outside the scanned files (`scripts/` setting `BitmappySprite.DEBUG`);
  review covers those.
- **Games' own module state**: a game with gameplay state in a module global would leak between
  its demo tile and its launched copy. The same guard scans the members; `ContextSlot` is
  internal to the engine (Decisions, 3), so a game keeps its state on its scenes, and the guard
  fails a member's module-level mutable state unless it is a read-only cache or table.
- **Tests that reach private module state**: `tests/harness.py` patches `randomness._STATE`
  (sub-plan 1 changes that fixture); `tests/test_recording.py` reaches `recording._INTERNAL_POSTS`
  and `tests/engine/test_game_engine.py` and `tests/events/test_events_core.py` reach
  `events.base._unhandled_event_types` (sub-plan 2). Each sub-plan lists such lines before it
  moves the state and rewrites them under Decisions, 1.
- **pygame's own globals** cannot be in a context at all; they are the shared rows, and an inner
  context must never call the functions that change them (sub-plans 4-7 each add a guard for
  theirs).

## Sub-plans (in order; each written before its work starts, each linking back here)

1. **State** ([2026-10-25-engine-context-1-state.md](2026-10-25-engine-context-1-state.md),
   full implementation plan): `EngineContext`, `ContextSlot`, the default context,
   `current_context()` and `with context.active():`; audit rows C1-C6 moved into slots one by
   one; a test running two contexts in one process proving none of them leaks.
2. **The engine's own state**
   ([2026-10-27-engine-context-2-engine-state.md](2026-10-27-engine-context-2-engine-state.md),
   full implementation plan; Tasks 1-16 done, Task 17 left): rows C7-C20 but C16
   (GameEngine and SceneManager class state, the shared
   event managers and `FontManager`, the performance manager, the singletons, the debug-events
   log set, sprite counters, the internal-post tracker, the game class's options), the old
   class-level names kept as read-only views, with the test lines that reach C17 and
   C19 rewritten under Decisions, 1; the guard test that nothing changes a cached font's style
   in place (R9, Decisions, 2); and the process-state guard (the audit as an allowlist scan of
   the engine and every member).
3. **Switching contract**: a scene manager bound to its context (a frame step elsewhere raises),
   switching only between a context's frames, an inner context's exception contained and its
   context marked failed, the browser rule (no switch across an `await`), the engine's threads,
   the switch's cost measured. **Partly done** in [Arcade 3](2026-11-12-arcade-3-inner-game.md): `InnerGame` runs each frame
   inside its context's switch and contains an inner game's `Exception` or `SystemExit` (the
   failure belongs to the `InnerGame`, not the context: its decision 2); the binding, the
   browser rule and the threads are still open.
4. **The display and the window**: a render target per context (offscreen for inner contexts),
   the 13 `get_surface()` readers through it, window services only from the owning context.
   **Done** in [Arcade 3](2026-11-12-arcade-3-inner-game.md) (rows S1 and S2), but for the key repeat and Bitmappy's own
   `get_surface()` reads (`plans/future-work.md`).
5. **Sound**: an audio route per context (audible or silent), the live-voice pool and music
   owned by the audible context, a guard on direct mixer use; the spec's "sound only from the
   context that has it" test. **Done** in [Arcade 4](2026-11-13-arcade-4-sound.md) (row S3): the
   route, the heard sets and live pools declared once by the host, a silent context kept off
   every channel without a game changing (no routing call, so no guard on direct mixer use was
   needed: plain plays find every channel reserved), and the proof that every golden and
   bundled demo replays as a tile exactly as alone, silent and switched heard and back
   (`tests/test_every_recording_replays_inside_an_inner_game.py`). Music (row S4) is still
   shared (`plans/future-work.md`).
6. **Events and devices**: only the owning context pumps SDL; an inner context's posts go to a
   queue of its own (read by its doors, tracked by its own internal-post tracker, C19, already
   in the context since sub-plan 2); SDL blocking only by the owner; inner devices are replay
   stand-ins, no rumble. **Done** in [Arcade 3](2026-11-12-arcade-3-inner-game.md) for replays (rows S5 and S6): the
   private queue, and `events.set_event_types_allowed`, through which every engine call that
   blocks or allows SDL's event types goes and which changes nothing in an inner context; a
   replay's devices were already stand-ins. Row S2's key repeat, text input and mouse
   visibility are still SDL's (`plans/future-work.md`).
7. **The inner engine**: a `GameEngine` built in a context that owns no process resource (no
   `pygame.init`, display mode, signals or SDL environment), from 4-6; two stand-in games in two
   contexts with frames interleaved, each equal frame for frame to running alone; each golden
   replay replayed in an inner context equal to its headless replay; ten contexts' cost per frame
   measured. **Done** in [Arcade 3](2026-11-12-arcade-3-inner-game.md): `InnerGame` (`src/glitchygames/inner_game.py`) and the
   hosted start; every golden and bundled demo, interleaved beside another, equal to its
   headless replay (`tests/test_every_recording_replays_inside_an_inner_game.py`; Bitmappy's demo
   a strict xfail); ten stand-in inner games per outer frame about 0.29 ms
   (`test_ten_inner_games_per_outer_frame`). Row S8 is only partly done (above).
8. **The replay viewer's inner game in its own context**: the first existing user; the viewer
   stays the outer game in the default context; every watched-replay test and golden replay
   unchanged. **Moved, not done** (the owner, 2026-11-20): Arcade sub-plan 5
   ([2026-11-20-arcade-5-playback-core.md](2026-11-20-arcade-5-playback-core.md), decision 1 of
   its owner's decisions) built `DemoPlayer` on `InnerGame` and the viewer's pacer
   (`src/glitchygames/replay/pacer.py`) without it; the viewer still runs in its game's own
   engine. The move is a later Arcade sub-plan, starting from the design questions that plan
   lists under "The viewer's own context".

The Arcade spec's playback core (its sub-plan 5) was built on contexts without sub-plan 8: the
tiles are `InnerGame`s, and the viewer shares their pacing, not their context.

## Decisions (the owner, 2026-10-25)

1. **Tests of state that moves into the context.** A test line that reaches private module
   state this plan moves (`randomness._STATE`, `recording._INTERNAL_POSTS`: 15 lines in
   `tests/test_recording.py`, `events.base._unhandled_event_types`: 4 lines, and any like them)
   is rewritten, in the sub-plan that moves the state, to test the behaviour where it is
   observable (posts tagged internal or external in a recorded session's event batches; the
   unhandled-event warning and the shutdown table through `caplog`), and to read through the
   current context (`current_context().value(slot=...)`) only where the state has no
   observable effect. The engine gets no test-only module accessors. Sub-plan 1 meets one such
   reach, the harness fixture `fresh_random_streams`, a reset with no behaviour of its own,
   which resets the slot through the default context; sub-plan 2 rewrites the C17 and C19
   lines.
2. **Fonts.** The font caches (R9) stay shared, one per process, with a guard test that nothing
   changes a cached font's style (bold, italic, underline, size) in place. Owned by sub-plan 2.
3. **`ContextSlot` is internal to the engine**, not public API, until a game needs module-level
   state; games keep their state on their scenes.
4. **Execution is subagent-driven**, every sub-plan.
5. **The path guard.** This master plan is on `LIVING_PLAN_FILES`
   (`tests/test_suite_collection.py`); the sub-plans are not.

Still open: **the engine's own threads** (controller audio, voice recognition) see the default
context unless started with a copied context: start them with `contextvars.copy_context()`, or
keep them out of inner contexts entirely. Sub-plan 3 decides.
