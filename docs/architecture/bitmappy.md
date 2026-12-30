# Bitmappy Architecture

Bitmappy is GlitchyGames' pixel art editor. These diagrams show how it is wired up
through the engine, from bootstrap to rendering.

## Its package

Bitmappy is an app, not part of the engine: the only member of the apps layer of the
[uv workspace](game_packages.md), at `src/apps/bitmappy/`. The distribution, the import package
and the console script are all `bitmappy` (`uv run bitmappy`), and its scene's logical name, the
one a recording holds, is `apps.bitmappy.editor:BitmapEditorScene`. It depends on the engine,
numpy, pydantic, pygame-ce and tenacity (`src/apps/bitmappy/pyproject.toml`).

!!! note "Recordings made before the move"
    A recording made when the scene lived in the engine
    (`glitchygames.bitmappy.editor:BitmapEditorScene`) is refused by a plain replay, which names
    the remedy; `--replay-trace OLD --rebaseline NEW --headless` converts it
    ([gameplay replay](gameplay_replay.md)).

- **Its code** is `src/apps/bitmappy/src/bitmappy/`. The engine never imports it, and Bitmappy uses
  the engine's public API (sprite file-format detection, for one, is the engine's
  `src/glitchygames/sprites/file_format.py`).
- **Its sprite library** is 66 TOML sprite files in `src/apps/bitmappy/src/bitmappy/resources/sprites/`,
  shipped as package data and found through `bitmappy.SPRITE_CONFIG_DIR`. Each is named
  `<stem>.<color budget>.sprite.gg.toml` (`bomb.8-bit+.sprite.gg.toml`), and its `color_budget`
  says the same. They are also the AI's training data (`load_ai_training_data()` below), so they
  stay in the package.
- **Its other resources** (the window icon and `bitmappy.cfg`) are beside them, in
  `src/apps/bitmappy/src/bitmappy/resources/`.
- **Its tests** are in `src/apps/bitmappy/tests/`, with no `__init__.py`. Every test module is
  named `test_bitmappy*.py`; `conftest.py` and the helpers (`film_strip_support.py`,
  `running_editor_support.py`) sit beside them. Input tests run the real editor in the engine's
  frame harness (`running_editor_support.py`), each event posted with
  `recording.post_input_event` and delivered by the engine's own frame, never posted straight to
  pygame or handed to a handler (`.claude/rules/testing.md`, "Input goes through the engine's
  proxy").
- **Its AI** follows Lucid Circuit's feature flag (`--no-lucid-circuit`, off in a browser), and
  stays off with `--headless`, in a replay (a tile's, and in-game playback, included) and with no
  engine to ask: `ai_off_reason` (`src/apps/bitmappy/src/bitmappy/ai_manager.py`), through the
  engine's own gate, `reason_lucid_circuit_is_off` (`src/glitchygames/ai_link.py`). It is asked at
  `setup()`, where nothing then starts, and at each request and each retry of one, which show the
  reason (a refused retry's answer is the last: it is loaded if its rows only need repair).
- **The Load and Save dialogs** (the engine's `glitchygames.ui` dialog scenes) treat every file the
  same: the name is used as given, with surrounding whitespace trimmed, and a sprite in the
  library is opened by its path. The `example:` prefix they once understood is gone, and Save
  applies a per-platform rule to `:` in a file name (`_file_name_problem`, the platform passed in
  and `sys.platform` by default); nothing is written, the full refusal is shown in the editor's
  debug text, and the dialog stays open with the name kept and a short reason in its prompt
  (`REFUSED_FILE_NAME_PROMPT`), so the name can be corrected in place:

  | Platform | `:` in a Save name |
  |---|---|
  | Windows (`win32`, `cygwin`) | Allowed only in a letter-drive designator (`C:\a.toml`, `C:/a.toml`, `C:a.toml`, `\\?\C:\a.toml`, `\\.\C:\a.toml`); anywhere else, including inside a UNC server or share name, it is refused: NTFS would read it as an alternate data stream, so `examples:foo.toml` would leave an empty file called `examples` |
  | macOS (`darwin`) | Refused everywhere: Finder shows `:` as `/` (a Classic Mac OS leftover) |
  | Linux and others | Allowed |

- **Save over a file that is there already asks first** (`SaveDialogScene`, through the editor's
  confirmation dialog, `ConfirmationDialogScene`, the one the quit prompt uses): "Replace
  `<name>`?" with **Replace** and **Cancel**, the focus on Cancel, so an Enter pressed by habit
  keeps the file. Cancel (Esc, controller B) writes nothing and goes back to the Save dialog with
  the name kept; Replace saves, then goes back to the drawing, as a save that needed no question
  does (from the quit prompt's Save..., the run then ends). In a browser it asks nothing: Save
  writes the page's own copy and hands the player a download, which replaces nothing of theirs.
  It used to replace the file without a word
  (bugs/2026-12-17-save-replaces-a-file-without-asking.md).
  | Browser (`emscripten`) | Allowed (Save is a download; the browser sanitizes the name) |

  Load is unchanged (a missing name is reported as "File not found").
  In a browser, Load opens the player's file picker instead (`src/glitchygames/user_files.py`); a
  chosen file the page cannot read or copy in is shown in the same debug text and logged on
  `game.browser`, and the drawing is kept. Every failed load of a file the player chose (Load on
  either platform, the browser's picker, a dropped file) is shown by one reporter, the canvas's
  `report_load_failure` ("Error loading sprite: why (NAME)"; a missing file: "Error: File not
  found - NAME", the player's name for it, never a path inside the page); whoever caught the
  failure logs it (the desktop on `game.tools.bitmappy` and `game.tools.bitmappy.file_io`). A load
  the canvas refuses changes nothing (the sprite, what Save writes, undo, the canvas's pixel list,
  the picture), whichever way the file came: `AnimatedCanvasSprite.on_load_file_event` answers
  whether it finished, and a drop or an AI answer goes no further when it did not; a picture a
  film strip can't read is shown by the same reporter
  (bugs/2026-12-16-a-refused-dropped-sprite-file-carries-on.md). A dropped file gets one answer
  from each target, asked in turn (each film strip, then the canvas; `drop_answer.py`): taken,
  refused with its reason, or not mine (the pointer is elsewhere). Only "not mine" passes the drop
  on; a refusal is shown in the same box ("Drop not taken: a film strip takes pictures (.png, ...),
  not NAME (PATH)", likewise for the canvas, or the failed load's own "Error loading sprite"
  message) and no second target handles the file. The film strips and the canvas take the same
  picture formats (.png, .jpg, .jpeg, .bmp, .gif: the one list `PICTURE_EXTENSIONS` in
  `drop_answer.py`, read by both and by the refusals), the canvas also sprite files (.toml); every
  picture is converted in memory as a .png is. A film strip that raises during a drop refuses it
  with its error, shown through the failed load's own message: the strips after it and the canvas
  are not asked. A drop on no target says nothing
  (bugs/2026-12-27-bitmappy-drops-that-are-not-taken-say-why.md). A good drop leaves the canvas's
  pixel list and redraw to the canvas's own load: the drop sets nothing up a second time
  (bugs/2026-12-28-bitmappy-drop-path-follow-ups.md). In a
  browser a Save whose download the page cannot start is shown like a failed save ("Error saving
  NAME: why") and does not count as saved.

## Bootstrap & Main Loop

How Bitmappy starts up: entry point through `main()`, GameEngine initialization,
scene setup, and the main loop (one frame per pass, ended by `_finish_frame`). The Bitmappy box
is the editor's own code (`src/apps/bitmappy/src/bitmappy/`); the Engine box is what every game gets.

```mermaid
sequenceDiagram
    participant User
    box rgb(255,243,224) Bitmappy
    participant main as main()
    participant BES as BitmapEditorScene
    end
    box rgb(232,238,255) Engine
    participant GE as GameEngine
    participant SM as SceneManager (singleton)
    end

    User->>main: uv run bitmappy
    main->>GE: GameEngine(game=BitmapEditorScene, icon=...)
    GE->>GE: parse CLI args (GameEngine.args() + BitmapEditorScene.args())
    GE->>GE: pygame.init(), create display
    main->>main: load_ai_training_data()
    main->>GE: engine.start()
    GE->>BES: BitmapEditorScene(options=OPTIONS)
    BES->>BES: EditorSetup.init_undo_redo_system()
    BES->>BES: EditorSetup.setup_menu_bar()
    BES->>BES: EditorSetup.setup_canvas(options)
    BES->>BES: SliderManager.setup_sliders_and_color_well()
    BES->>BES: EditorSetup.setup_debug_text_box()
    BES->>BES: FilmStripCoordinator.setup_film_strips()
    GE->>GE: _initialize_event_managers()
    GE->>SM: scene_manager.switch_to_scene(game)
    SM->>BES: setup() (AIManager.setup() starts the AI worker, unless the AI is off)
    GE->>SM: scene_manager.start()

    loop Main Game Loop (while active_scene is not None)
        Note over SM: dt = the previous frame's start-to-start time
        SM->>SM: camera.begin_frame()
        SM->>BES: _update_scene() (Scene.dt_tick: logic and collision)
        SM->>GE: _process_events()
        GE->>GE: _pump_events() (active_sources().pump_events(): live, pygame.event.get())
        GE->>SM: event_handlers[event.type](event)
        SM->>BES: on_*_event(event)
        SM->>SM: _run_supervisor_slot() (supervisors, e.g. a recording's)
        SM->>SM: _update_frame_services() (shake, rumble)
        SM->>SM: _aim_active_camera() (camera_target / follow)
        SM->>SM: _position_active_world_sprites() (world sprites' rect, culling)
        SM->>SM: _render_scene() (BitmapEditorScene.update: animation, controllers, AI, then draw)
        SM->>SM: _advance_still_camera_shake() (WORLD shake nothing advanced)
        SM->>SM: _present_frame() (overlay, display update)
        SM->>SM: _finish_frame() (pace, then set dt once from perf_counter)
    end
```

### The AI worker's process

`AIManager.setup()` starts one worker process (`ai_worker.run_ai_worker_process`), which answers one
AI request at a time from a queue. It ends in one of two ways:

- **The editor cleans up** (a normal quit, SIGTERM, SIGINT, SIGHUP or an unhandled Python exception):
  `AIManager.cleanup()` sends it a shutdown message, waits 2 s, then terminates it.
- **The editor is gone without cleaning up** (a force quit, a segfault): the first thing the worker
  does is call `glitchygames.process.end_with_the_parent()`, whose daemon thread waits for the editor
  to end and then ends the worker at once, whatever it is doing. An editor that is only suspended
  keeps its worker.

The worker is a `spawn` child, so it inherits none of the editor's logging handlers. Its log lines
reach the game's log through a pipe (`src/glitchygames/worker_log_relay.py`): the worker sends every
record at or above the lowest level the editor logs at, when the relay was made
(`send_logs_to_parent`: one `PipeHandler` on its root logger, nothing on its own standard error),
and `AIManager.setup()` starts a `WorkerLogRelay` thread, before the worker, that hands each record
to the logger of the same name in the editor, so the editor's handlers write it and the editor's
levels (`--log-level`) decide. `AIManager.cleanup()` stops the thread after the worker has ended;
the thread also ends by itself when the worker dies, and a record cut short by a kill is lost.
If the thread is stuck in a read (a record cut short while another writer handle is open) `stop`
closes the reader under it after `STOP_JOIN_SECONDS`, which ends that read, and logs an ERROR only
if the thread still has not ended `CLOSE_JOIN_SECONDS` later. The
AI is off in the browser, so nothing starts there.

The worker's answers come back on a second queue, which the frame loop never reads itself: a read
of a `multiprocessing.Queue` waits for the whole message, and a worker killed in the middle of a
large answer would leave the editor waiting for good (bugs/2026-12-28-the-editor-froze-when-the-ai-worker-was-killed-mid-result.md).
`AIManager.setup()` closes the editor's copy of that queue's write end once the worker has started
(`ResponseQueue.close_editors_write_end`), so the worker's death, whole or mid-message, ends the
read, and starts an `AIResponseReader` thread (`ai_response_reader.py`, desktop only, like the
log relay) that reads whole answers into an in-process queue. `check_responses` polls only that
queue, once per frame, and never waits. When the thread ends because the worker did (end of file,
a cut-short message, or on Windows CPython's bare `AssertionError`), `check_responses` logs one
ERROR, drops the requests that will get no answer and shows "AI process not available"; the next
request cleans up and starts a new worker. `cleanup()` stops the thread after the worker has
ended and before it closes the queue; a thread still in a read after `STOP_JOIN_SECONDS` has the
queue closed under it (macOS wakes the read; Linux does not, and the ERROR says so); `cleanup()` then closes both queues either way (a second close of a closed queue is harmless).

### AI requests: seeds and failure logs

Every AI sprite request has a seed, and every failed attempt logs what it asked and what came back
(`src/glitchygames/ai/request_log.py`, shared by `AIManager` and the sprite generation service).

- **Seeds.** A request's first seed is drawn from the named random stream `ai.sprite_request`
  (`draw_request_seed()`), so `--random-seed N` repeats the seeds a run sends. Each retry has its
  own seed, `retry_seed(first_seed=..., attempt=...)`, a hash of the first seed and the attempt
  number, never a new draw: one first seed fixes the whole chain. Every attempt sends its seed as
  `seed` in the chat request (`AIRequest.seed`, `LocalAIClient.create(seed=...)`); the AI service
  accepts `seed` (0 up to 2**32 - 2: 0xFFFFFFFF is llama.cpp's `LLAMA_DEFAULT_SEED`, "use a
  random seed") and forwards it to the model server with `max_tokens`, `temperature`, `top_p`
  and `response_format`.
- **Failure logs.** A reply that fails validation, an error or apology reply, and a reply whose
  pixel rows need repair, and a reply that passes validation but is refused by the loader
  (`AI sprite load failed: <error>`) or by the canvas (`AI sprite refused by the canvas`), each
  log one warning, which a player sees at the default level, through
  `log_failed_attempt`. Its first line is the failure (`AI response validation failed: <reason>`),
  then `attempt: N of M`, `seed:`, `parameters:` (the model and output limit), `request:` (every
  message sent, whole) and `reply:` (the whole reply). When the retries run out, the error line
  `Max retries (2) reached, ...` adds the request's first seed. An answer with no content (the
  worker's error, an empty reply, a failed call) logs the same record with `reply:` `(none)`, from
  the manager and, per failed call, from the worker (`AI API call failed: ...`: its headline, seed
  and parameters only, its attempt `unknown`, as the editor's record carries the whole request;
  the worker's logger writes to the worker's own stderr, not into the game's logging). A reply for
  a request no longer pending logs `(not recorded)` for the request, `seed: None` and
  `attempt: unknown`. The parameters logged are the ones the worker sends
  (`ai_worker.ai_call_parameters`). The sprite generation service (the API and console path) logs
  its failures the same way, one attempt of one.
- **Does the model repeat an answer for one seed?** Not verified: no real model could be run
  here. The chat endpoint is OpenAI-compatible; OpenAI documents `seed` as "a best effort to sample
  deterministically" with determinism "not guaranteed"
  (<https://developers.openai.com/api/reference/resources/chat>). The llama.cpp server documents
  `seed` as "Set the random number generator (RNG) seed. Default: -1, which is a random seed" for
  `/completion`
  (<https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md>), and says that with
  `cache_prompt` "the logits are not guaranteed to be bit-for-bit identical for different batch
  sizes", which "can cause nondeterministic results". So a seed makes sampling repeatable, but
  an identical answer is not guaranteed.

## Class Hierarchy

### Event dispatch chain (how events reach your scene)

Every scene has every `on_*_event()` handler, but it gets them a different way from the
engine. A `Scene` *inherits* them: `AllEventStubs` gives it a default for each one, which reports
the event as unhandled, and your scene overrides the ones it uses. `GameEngine` and
`SceneManager` inherit no handlers at all. They pass `on_*_event()` calls along at runtime
through `__getattr__`.

- Solid arrows are inheritance, pointing at the base class.
- Dotted arrows are the runtime calls, numbered in the order an event takes them.
- The Engine box is the engine's classes; the Bitmappy box is the editor's scene.

```mermaid
classDiagram
    direction TB
    namespace Engine {
        class EventInterface {
            <<interface, abc.ABC>>
            #95;#95;subclasshook#95;#95; counts any class with every handler
        }
        class EventInterfaces["MouseEvents, KeyboardEvents, ... (13)"] {
            <<interface, abc.ABC>>
            every on#95;#42;#95;event abstract
        }
        class EventStubs["MouseEventStubs, KeyboardEventStubs, ... (13)"] {
            <<mixin>>
            every on#95;#42;#95;event calls unhandled#95;event
        }
        class AllEventStubs {
            <<mixin>>
            all 13 stub mixins
        }
        class GameOptionsProvider {
            <<Protocol>>
            options dict
        }
        class Scene {
            a default for every on#95;#42;#95;event
        }
        class ManagerProxy["MouseEventManager.MouseEventProxy (one per manager)"] {
            implements MouseEvents
            each on#95;#42;#95;event calls game.on#95;#42;#95;event
        }
        class ResourceManager {
            proxies list
            #95;#95;getattr#95;#95; forwards to its proxies
        }
        class EventManager
        class GameEngine {
            process#95;#42;#95;event calls the event manager
            #95;#95;getattr#95;#95; turns on#95;#42;#95;event into missing#95;event
        }
        class SceneManager {
            #95;#95;getattr#95;#95; sends on#95;#42;#95;event to the active scene
        }
    }
    namespace Bitmappy {
        class BitmapEditorScene {
            overrides the handlers it uses
        }
    }

    EventInterface <|-- EventInterfaces
    EventInterface <|-- EventStubs
    EventStubs <|-- AllEventStubs
    AllEventStubs <|-- Scene
    Scene <|-- BitmapEditorScene
    EventInterfaces <|-- ManagerProxy
    ResourceManager <|-- EventManager
    EventManager <|-- GameEngine
    EventManager <|-- SceneManager

    GameEngine ..> ManagerProxy : 1. process#95;mouse#95;event
    ManagerProxy ..> SceneManager : 2. game.on#95;#42;#95;event
    SceneManager ..> Scene : 3. #95;#95;getattr#95;#95; forwards it
    SceneManager ..> GameEngine : 3b. no active scene, missing#95;event
    EventStubs ..> GameOptionsProvider : unhandled#95;event(game)
```

The interfaces are abstract base classes, not `typing.Protocol`s, but `EventInterface`'s
`__subclasshook__` makes them structural: any class with every handler of an interface counts as
one. `GameOptionsProvider` is a real `Protocol`: `unhandled_event()` needs only the scene's
`options`. Both scene classes also inherit `SceneInterface` (left out to keep the diagram
readable).

**Event flow** — how an SDL event reaches your handler in Bitmappy (the stub a missing handler
falls to is the engine's):

```mermaid
flowchart TD
    SDL["SDL Event"] --> GE
    subgraph ENGINE_BITMAPPY_EVENT_FLOW["Engine"]
        GE["GameEngine\nO#40;1#41; event_handlers lookup"]
        GE --> MGR["Event Manager\ne.g. MouseEventManager"]
        MGR -->|"updates state,\nsynthesizes events"| SM["SceneManager\nforwards to active_scene"]
        STUB["No handler?\nThe stub calls unhandled_event#40;#41;"]
    end
    subgraph APP_BITMAPPY_EVENT_FLOW["Bitmappy"]
        BES["BitmapEditorScene\n#40;the active scene#41;"]
        BES --> HANDLER["Your handler runs\non_left_mouse_drag_event#40;#41;"]
    end
    SM --> BES
    BES --> STUB
```

The `GameEngine` receives every SDL event and does an O(1) dict lookup to find
the right event manager. The event manager updates its internal state (button
tracking, axis values, drag detection) and may synthesize higher-level events
(drag, drop, chord). It then forwards to the `SceneManager`, which passes
everything to the `active_scene`. In Bitmappy, that's `BitmapEditorScene`,
which overrides handlers like `on_key_down_event()`,
`on_left_mouse_button_down_event()`, `on_left_mouse_drag_event()`, and
`on_controller_button_down_event()`. Events it doesn't override hit the stubs, which call
`unhandled_event()`: it does nothing by default, logs each event type once when `debug_events`
is on (the `--debug-events` flag, off by default), and raises `UnhandledEventError` under
`--no-unhandled-events` (as the tests run).

### Sprite hierarchy (renderable objects)

`DirtySprite` is pygame's base for all sprites that support dirty-rect
rendering. GlitchyGames extends it through `RootSprite` → `Sprite` → `BitmappySprite` to add
mouse and keyboard events, non-optional `image`/`rect`, named parent tracking and TOML
load/save. `AnimatedSprite` stands on `RootSprite` too, so it has every mouse and keyboard
handler (silent by default). `DirtySprite` is pygame's, outside both boxes; the Bitmappy box
holds the editor's own sprites.

!!! note "History"
    Before 2026-11-15 `AnimatedSprite` derived from `DirtySprite` directly and had no mouse
    handlers, so the pointer over one ended the game.

```mermaid
flowchart TD
    DS["DirtySprite\ndirty, image, rect"]
    subgraph ENGINE_SPRITE_HIERARCHY["Engine"]
        RS["RootSprite\nmouse and keyboard handlers\nnon-optional image/rect"]
        RS --> SP["Sprite\nx, y, name, parent"]
        SP --> BS["BitmappySprite\nload#40;#41;, save#40;#41;"]
        AS["AnimatedSprite\n_animations, frame_manager\nset_animation#40;#41;, set_frame#40;#41;"]
    end
    subgraph APP_SPRITE_HIERARCHY["Bitmappy"]
        ACS["AnimatedCanvasSprite\npixels_across, pixels_tall\ncanvas_interface.set_pixel_at#40;#41;, show_frame#40;#41;"]
        FSS["FilmStripSprite\nfilm_strip_widget\non_left_mouse_button_down_event#40;#41;"]
    end
    DS --> RS
    RS --> AS
    BS --> ACS
    BS --> FSS
```

## Event Flow

How pygame events propagate through the system: from `GameEngine._pump_events()` (live:
`pygame.event.get()`) through
the engine's own `event_handlers` dispatch table, into specialized event managers, through the
scene manager, and finally into Bitmappy's scene and sprite handlers. The top Engine box is the
dispatch every game gets, the Bitmappy box is the editor's handlers, and the bottom Engine box is
the engine's UI widgets (`glitchygames.ui`) the editor's clicks reach.

```mermaid
flowchart TD
    subgraph ENGINE_BITMAPPY_DISPATCH["Engine"]
        PG["GameEngine._pump_events()\nactive_sources().pump_events()"] --> GE["GameEngine.process_events()"]
        GE --> EH{"event_handlers[event.type]"}

        EH -->|KEYDOWN| KEM["KeyboardEventManager"]
        EH -->|MOUSEBUTTONDOWN| MEM["MouseEventManager"]
        EH -->|CONTROLLERBUTTONDOWN| CEM["ControllerEventManager"]
        EH -->|DROPFILE| DEM["DropEventManager"]
        EH -->|"WINDOW* events"| WEM["WindowEventManager"]
        EH -->|FPSEVENT| GEM["GameEventManager"]

        KEM --> SM["SceneManager.on_key_down_event()"]
        MEM --> SM2["SceneManager.on_left_mouse_button_down_event()"]
        CEM --> SM3["SceneManager.on_controller_button_down_event()"]
        DEM --> SM4["SceneManager.on_drop_file_event()"]
    end

    subgraph APP_BITMAPPY_DISPATCH["Bitmappy"]
        BES["BitmapEditorScene.on_key_down_event()"]
        BES2["BitmapEditorScene.on_left_mouse_button_down_event()"]
        BES3["BitmapEditorScene.on_controller_button_down_event()"]
        BES4["BitmapEditorScene.on_drop_file_event()\nFileIOManager"]

        BES -->|"Ctrl+Z / Ctrl+Y, Ctrl+Shift+Z"| UNDO["handle_undo() / handle_redo()"]
        BES -->|"Ctrl+C / Ctrl+V"| COPY["Copy / paste frame"]
        BES -->|"Ctrl+Shift+Arrow"| PAN["Pan the frame's pixels"]
        BES -->|"Arrow keys, 0-9, Space"| CANVAS["AnimatedCanvasSprite.handle_keyboard_event()"]
        BES -->|"O key"| ONION["toggle_global_onion_skinning_at_frame(): on with none marked by hand marks 3 frames"]
        BES -->|"E key"| ERASER["toggle_eraser(): painting leaves the transparency key"]
        BES -->|"M held"| BACKDROP["show_transparency_as_magenta(): magenta, not checks (display only)"]

        BES2 -->|"Canvas area"| PIXEL["canvas.canvas_interface.set_pixel_at(x, y, color)"]
        BES2 -->|"Ctrl+click"| FLOOD["canvas._flood_fill(x, y, color)"]
        BES2 -->|"Film strip area"| FRAME["FilmStripSprite: select frame"]

        BES3 --> CEH["ControllerEventHandler"]
        CEH --> MCM["MultiControllerManager\n(assigns the controller)"]
        CEH --> MS["ModeSwitcher strategy"]
        MS -->|"Canvas Mode"| CPAINT["Canvas navigation/paint"]
        MS -->|"Film Strip Mode"| FNAV["Frame navigation/select"]
        MS -->|"Slider Mode"| SADJ["Slider adjustment"]
    end

    subgraph ENGINE_BITMAPPY_WIDGETS["Engine: glitchygames.ui widgets"]
        MENU["MenuItem: dialog scene"]
        SLIDER["SliderSprite: adjust RGBA"]
    end

    SM --> BES
    SM2 --> BES2
    SM3 --> BES3
    SM4 --> BES4
    BES2 -->|"Menu item"| MENU
    BES2 -->|"Slider area"| SLIDER
```

### Quitting asks first with unsaved changes

Every quit reaches the editor through the engine's hook: `SceneManager.on_quit_event` asks the
active scene's `agrees_to_quit` before it ends the run (docs/architecture/event_system.md). The
quits are Esc's or Q's release (pressed with no text box active: in one, Esc only cancels the
edit), the window's close button, Cmd+Q on macOS
(SDL sends the last two as QUIT), and a controller's Back (`on_controller_button_down_event` calls
`scene_manager.quit()`).

- Unsaved changes: `AnimatedCanvasSprite.content_fingerprint()` digests what Save would write: the
  text the sprite's one writer (`AnimatedSprite.to_text()`) produces for a new file, so every field
  the file holds counts (hitboxes, loop flags, frame intervals, animation order, the frame anchor,
  transitions, tags, as well as names, durations and pixels), and a field the writer gains counts
  with no change here. The editor keeps the
  fingerprint from the last save that worked, the last load of a file of the user's (`--file`,
  the Load dialog, a drop, the browser's opened file), or new canvas (`remember_content_as_saved`,
  called by the Save dialog's `on_saved` once the whole save worked, written and in a browser
  handed to the player, by the canvas's load and by `on_new_file_event`), and `has_unsaved_changes`
  compares. An AI answer is loaded with `on_load_file_event(..., counts_as_saved=False)`: its temp
  file is deleted, so the sprite is unsaved. Undoing back to the saved picture gives the saved fingerprint again, so it counts as
  saved; a failed save never updates it.
- Nothing unsaved: `agrees_to_quit` says yes and the run ends.
- Unsaved changes: it says no and shows the quit prompt, the engine's `ConfirmationDialogScene`
  (Save..., focused; Quit without saving; Cancel). The prompt pauses the editor
  (`PAUSES_PREVIOUS_SCENE`), so Cancel brings it back as it was, without a new `setup()`.
  Save... opens `SaveDialogScene` with an `on_saved` that notes the drawing as saved, then quits;
  Quit without saving gives
  the changes up (`remember_content_as_saved`) and posts QUIT again, which then goes through.
- While the prompt or a Save dialog is open, a quit is passed to the editor by the dialog, and the
  editor says no without opening another prompt: the dialog stays until it is answered.
- Every dialog (the prompt, Save, Load, New, Delete) pauses the editor, so returning from one
  never runs the editor's `setup()` again (which would reopen `--file` over the drawing).

### Replacing the sprite asks first with unsaved changes

Load (the dialog, and the browser's file picker), New, a file dropped on the canvas and an AI
sprite all replace the canvas's content. They go through one guard,
`BitmapEditorScene.replace_content_after_asking(what=..., proceed=..., declined=...)`
(`protocols.ReplacesContentAfterAsking` is what the managers see of it). `--file` at start-up is
the one replacement outside it: nothing is open yet, so nothing can be lost.

- Nothing unsaved (`has_unsaved_changes()` false): `proceed` runs at once.
- Unsaved changes: the editor shows the replace prompt, built as the quit prompt is (the engine's
  `ConfirmationDialogScene`; the editor pauses beneath it): Save... (focused), Discard changes,
  Cancel (Esc, B). Save... opens `SaveDialogScene`, and `proceed` runs only once the save worked
  (a cancelled or failed save goes back to the editor with nothing replaced). Discard changes
  runs `proceed`. Cancel runs nothing: the pixels, the undo history and the film strips are
  untouched, the dropped file is not loaded; `declined` tells whoever asked.
- The prompt shows when the editor is the active scene with nothing else queued. A Load or New
  dialog closes first (its dismissal would clear a prompt queued by its own callback), so the
  prompt appears a frame after the dialog.
- An AI answer is held by the prompt like any other replacement. Answers that arrive meanwhile
  stay in the response queue (`AIManager.check_responses` stops reading while
  `replacement_is_waiting`) and are offered after the first is answered, so none is dropped
  silently. Cancel on an answer says so in the AI text box and drops that request.
- Every end of a request that is not `proceed` runs `declined`: Cancel, a cancelled Save dialog
  and a failed save alike (the editor sees a request still awaiting its save once the Save
  dialog is gone, `_decline_a_replacement_whose_save_did_not_work`). An AI answer is therefore
  never lost silently: it says "your drawing was kept" and its request is cleaned up.
- A newer request replaces a waiting one that has not been shown yet; the older counts as
  declined, and the text box says "<what> was dropped: a newer request replaced it." (the AI's
  own notice wins for an AI answer). When a waiting request finally shows, what is unsaved is
  checked again: if nothing is left to lose, it proceeds without asking.
- A window close while the prompt is up follows the quit prompt: the editor says no
  (`ConfirmationDialogScene.agrees_to_quit` passes to the editor) and the prompt stays until it
  is answered.
- A file is read before it asks. Load, the picker and a drop call
  `AnimatedCanvasSprite.read_file_for_loading`, which reads and checks the file (the Load rules:
  unreadable, unknown version, nothing to draw, too large for the canvas area, a picture that
  cannot be converted) without touching the canvas. A refused file shows only its error notice,
  no prompt. A good file over unsaved work asks, and `proceed` hands the sprite already read to
  `on_load_file_event(read_sprite=...)`, so the file is parsed once.
- An AI answer replaces an untouched AI result without asking. After an answer loads, the AI
  manager calls `remember_content_as_ai_result`, which keeps the canvas's `content_fingerprint`
  (the one path the quit prompt uses). The next answer passes `replaces_ai_result=True`: while the
  canvas still equals that fingerprint nothing of the player's is in it, so no prompt; any edit
  makes it ask, except that undoing back to exactly the AI's result counts as untouched again.
  Load, New and a drop still ask over an untouched AI result.
- The guard is enforced at run time, not only by a source scan: `proceed` runs inside
  `BitmapEditorScene.replacing_content()`, and the canvas's load (`on_load_file_event`) and the
  new-canvas step raise `RuntimeError` unless it is open (`content_replacement_is_open`). A path
  that goes around the guard (an alias, a `getattr`, a call of a private step) fails when it runs.
  `--file` at start-up opens it itself. `read_file_for_loading` is not gated: it only reads, and
  runs before the guard on purpose.

`tests/test_bitmappy_replace_prompt.py` drives every path with posted input through each choice,
and an invariant test lists every caller of the canvas's `on_load_file_event` and fails on a new
one, so no path can replace the sprite without joining the guard; plants of an alias, a
`getattr` and a private-step call assert the run-time refusal.

Replays: the bundled demo (`src/apps/bitmappy/src/bitmappy/demos/drawing.jsonl.gz`) ends by
frame count, the supervisor setting `quit_requested` with no QUIT event, so the prompt never
appears in it; Bitmappy has no golden replay. A viewer's window close ends a replay whatever the
game answers (`src/glitchygames/replay/driver.py`).

## UI Layout & Component Wiring

How the UI components are arranged on screen and how data flows between them.
Every line is dotted: data flow, and the scene switches to the dialogs (`next_scene`).
Each box says whose the widgets are: "Engine" for the engine's widgets and dialog scenes
(`glitchygames.ui`), "Bitmappy" for the editor's own sprites, scene and managers.

```mermaid
flowchart TB
    subgraph Screen["Display Surface"]
        subgraph MenuArea["Engine: Menu Bar - top 24px"]
            ICON["MenuItem: raspb icon"]
            NEW["MenuItem: New"]
            SAVE_M["MenuItem: Save"]
            LOAD_M["MenuItem: Load"]
        end

        subgraph MainArea["Main Area"]
            subgraph APP_UI_CANVAS["Bitmappy"]
                CANVAS_S["AnimatedCanvasSprite\npixel grid"]
            end
            subgraph RightPanel["Right Side"]
                subgraph APP_UI_FILM_STRIPS["Bitmappy"]
                    FS1["FilmStripSprite 1\nfirst animation"]
                    FS2["FilmStripSprite 2\nsecond animation"]
                    ARROWS["Scroll Arrows"]
                end
                subgraph ENGINE_UI_AI_PROMPT["Engine"]
                    AI["TextSprite 'AI Sprite' +\nMultiLineTextBox (AI prompt, messages)"]
                end
            end
        end

        subgraph BottomArea["Engine: Bottom Controls"]
            CW["ColorWellSprite\ncurrent color"]
            SA["SliderSprite A: 0-255"]
            SR["SliderSprite R: 0-255"]
            SG["SliderSprite G: 0-255"]
            SB["SliderSprite B: 0-255"]
        end
    end

    subgraph APP_UI_OUTSIDE["Bitmappy"]
        AIM["AIManager"]
        BES_RETURN["BitmapEditorScene"]
    end

    subgraph ENGINE_UI_DIALOGS["Engine: glitchygames.ui dialogs"]
        LDS["LoadDialogScene"]
        SDS["SaveDialogScene"]
        NDS["NewCanvasDialogScene"]
    end

    CANVAS_S -.->|"show_frame()"| FS1
    FS1 -.->|"frame selected"| CANVAS_S
    CW -.->|"active color"| CANVAS_S
    SR & SG & SB & SA -.->|"RGBA values"| CW
    AI -.->|"on_submit (Ctrl+Enter)"| AIM

    LOAD_M -.->|"next_scene"| LDS
    SAVE_M -.->|"next_scene"| SDS
    NEW -.->|"next_scene"| NDS

    LDS -.->|"return to"| BES_RETURN
    SDS -.->|"return to"| BES_RETURN
    NDS -.->|"return to"| BES_RETURN
```

## Rendering Pipeline

The steps of each frame, in order (`SceneManager._run_scene_frame`, then `_finish_frame`).
Bitmappy has no world-space sprites, so steps 5 and 6 leave its widgets alone. Dirty-rect
optimization ensures only changed regions are redrawn and pushed to the display. The engine runs
every step; the Bitmappy box is the editor's `update()`, which step 7 calls.

```mermaid
flowchart TD
    subgraph ENGINE_BITMAPPY_FRAME["Engine"]
        BEGIN["1. camera.begin_frame()\nclear the camera's update and shake-advance flags"] --> LOGIC
        LOGIC["2. _update_scene()\nScene.dt_tick(dt): logic, animation, collision\n(dt capped by MAX_FRAME_SECONDS when set)"] --> EVENTS
        EVENTS["3. _process_events(), then _run_supervisor_slot()\nthe engine's event_handlers dict - O(1) lookup\nBitmapEditorScene handlers modify sprites"] --> SERVICES
        SERVICES["4. _update_frame_services()\nshake and rumble"] --> AIM
        AIM["5. _aim_active_camera()\ncamera_target() / follow target\n(skipped when the scene was switched mid-frame)"] --> POSITION
        POSITION["6. _position_active_world_sprites()\nworld sprites' rect from the camera, culling\n(screen-space sprites untouched)"] --> RENDER
        RENDER["7. _render_scene()\nScene.update() (visual only), Scene.light_sprites()\n(the lighting step), LayeredDirty.draw"] --> CHECK{"sprite.dirty?"}
        CHECK -->|"dirty=0"| SKIP["Skip - no redraw"]
        CHECK -->|"dirty=1 or 2"| REDRAW["Blit sprite.image at sprite.rect\ncollect changed rects"]
        SKIP --> STILL
        REDRAW --> STILL
        STILL["8. _advance_still_camera_shake()\nadvance a WORLD shake nothing advanced this frame\n(no aim, no game camera.update())"] --> PRESENT
        PRESENT["9. _present_frame()\ndebug overlay, pygame.display.update rects or flip"] --> FINISH
        FINISH["10. _finish_frame()\npace, then one perf_counter reading sets the next dt"]
    end
    subgraph APP_BITMAPPY_FRAME["Bitmappy"]
        FM["BitmapEditorScene.update()\ncanvas.update_animation(dt)\nFilmStripCoordinator.update_film_strip_animation_timing()\nFilmStripSprite.dirty = 1 when a frame advances"]
    end
    RENDER --> FM
```

The canvas redraws only when it is marked dirty. Every change to it (a click, undo and redo, a
load or new canvas, a frame selection, controller painting, an AI sprite, holding M, O, the onion
fader) asks with `AnimatedCanvasSprite.request_redraw`, which marks it and notes the request; it
is repainted once that frame, however many changes asked, by `AnimatedCanvasSprite.force_redraw`
(which repaints and marks it, so every repaint reaches the screen). A request made before the
canvas updates (from an event) is repainted by the canvas's own `update()`; one made after it (the
editor's late steps: controller moves and AI responses) by the editor's last step
of the frame, `AnimatedCanvasSprite.repaint_if_requested`, so it still shows in its own frame. Only
the canvas's first picture, in its constructor, is painted at once. An idle frame redraws nothing,
and mouse
motion over the canvas marks it dirty only when the hovered pixel changes (or the mouse enters or
leaves the canvas), for its hover outline. A drag writes each painted
pixel into the canvas and the frame's pixel list, and the editor rebuilds the frame's picture
once a frame, before anything draws (`AnimatedCanvasSprite.rebuild_frame_painted_by_drag`, from
`BitmapEditorScene.update`): however many drag events a frame holds, the frame's film strip
thumbnail and visible bounds show every painted pixel in the frame it was painted. Onion skinned
frames draw over the checkerboard before the current frame, in frame order, each pixel at its own
alpha times the onion translucency, by the same rule as every canvas pixel (`draw_color_over`), so
overlapping onion frames blend in turn. Every way of opening a sprite (File > Load, the Load
dialog, `--file` on launch, a dropped sprite or PNG, an AI sprite) finishes in `_finalize_sprite_loading`, which resets
onion skinning for it (`AnimatedCanvasSprite.reset_onion_skinning`: nothing marked and onion
skinning off, so the first O shows it; no mark of the previous sprite kept); a new canvas resets
it too, and onion skinning starts off at launch. O redraws the canvas and the film strips, whose
thumbnails show the yellow onion indicator on marked frames only while onion skinning is on. The
onion manager then follows the sprite's frames (`OnionSkinningManager.follow_frames`): before every
read or change it moves the marks to where their frames are now, so a frame inserted, deleted or
moved by any code keeps its own mark and takes no other's. Each mark knows whether the user set it
(Shift+click, a controller's Y) or a default did (opening a sprite, O's window); O recomputes its
3-frame window only when no mark is the user's. The marks are kept by animation name, so an
animation that is removed (a delete, or the undo of an add) takes its marks with it
(`OnionSkinningManager.take_animation_marks`), and the command that puts it back gives them back
(`AnimationAddCommand`): a new or renamed animation that takes the name shows none of them.
The sprite has one animation order, that of `AnimatedSprite.animation_data` (`animation_order` reads
it, a loaded file's first): no second list is kept in step with it. Every film strip's tabs are
built with its editor set, so with several animations each strip has its delete tab as soon as it is
built, after any load.
While M is held, transparency shows as magenta instead of the checkerboard
(`glitchygames.ui.checkerboard.show_transparency_as_magenta`, the engine context's switch that
`checkerboard_surface` reads): each press and release asks for one repaint of the canvas in its
frame and marks the color well and film strips for redrawing; a lost window focus shows the checkerboard again. The color
well (`ColorWellSprite`) is a split swatch: its left half is the brush color opaque, whatever its
alpha, so a light translucent color stays visible; its right half is the color blended over the
checkerboard (or magenta), as painting it looks. The eraser fills both halves with the backdrop.
To time the
editor's frames (idle, hovering, clicking, dragging, hovering with two onion frames and holding M,
on a typical and a translucent-heavy 64x64 sprite), run `scripts/benchmark_bitmappy_editor_loop.py`;
its docstring says how to compare two commits.

## Undo/Redo & Operations

How user actions flow through operation trackers into the central undo/redo stack.
Canvas operations are batched per drag with 0.1s debounce for efficiency.

```mermaid
flowchart LR
    subgraph UserActions["User Actions"]
        PAINT["Paint pixels"]
        FILL["Flood fill"]
        FSEL["Select frame"]
        FDEL["Delete frame"]
        FCOPY["Paste frame"]
        CMOVE["Controller move / mode change"]
    end

    subgraph Trackers["Operation Trackers"]
        COT["CanvasOperationTracker\npixel-level, batched per drag"]
        FOT["FilmStripOperationTracker\nframe-level operations"]
        FOM["FrameOperationManager\nFramePasteCommand"]
        CPOT["ControllerPositionOperationTracker\ncontroller positions and modes"]
    end

    subgraph URM["UndoRedoManager (max_history=50)"]
        STACK_F["Per-frame Undo/Redo Stacks"]
        STACK_U["Global Undo Stack"]
        STACK_R["Global Redo Stack"]
        TIMELINE["Undo and redo timelines\nthe order of every step"]
    end

    PAINT --> COT
    FILL --> COT
    FSEL --> FOT
    FDEL --> FOT
    FCOPY --> FOM
    CMOVE --> CPOT

    COT -->|"batch submit\n0.1s debounce"| STACK_F
    FOT -->|"submit"| STACK_U
    FOM -->|"push to the pasted frame's stack"| STACK_F
    CPOT -->|"submit"| STACK_U

    STACK_F -.->|"each step's place"| TIMELINE
    STACK_U -.->|"each step's place"| TIMELINE
    TIMELINE -->|"Ctrl+Z: the latest step, on whichever stack"| STACK_R
    STACK_R -->|"Ctrl+Y / Ctrl+Shift+Z: the step undone last"| STACK_U
```

A click on an animation's name on its film strip opens its rename box. Enter renames the animation,
and so does a press anywhere else, which then does its own work (paints, selects, opens a menu) as a
step of its own; Escape cancels. An empty, unchanged or used name closes the box and renames nothing.
A click on the name being typed, or in a slider's box being edited, keeps what was typed. A turn of
the wheel is no click, in the editor or its dialogs (`Scene.WHEEL_NOTCHES_ARE_CLICKS`). A stroke and a
slider drag are the left button's, and only its release ends them, wherever it lands (the AI box
too): a click of the middle, right or a side button inside either leaves it going, and the stroke
stays one undo step. The release of any
button in a dialog with a text box (New, Save, Load, Delete Animation, Delete Frame) gives the box
back the keys its press took. The strip's
sprite has the keyboard focus while the box is open (docs/architecture/event_system.md, "A press takes
the keyboard focus").

One user action is one undo step. Adding, deleting or renaming an animation, and adding or
deleting a frame, select a frame as part of themselves: they run inside
`BitmapEditorScene.selection_not_recorded()`, so the canvas records no selection step of its own,
and the action's step is wrapped in a `SelectionRestoringCommand` that remembers the selection
before and after it. One Ctrl+Z then reverses the action and selects what was selected before it;
one redo repeats it and selects what it selected. The first selection at start-up is no step at
all. Undoing a frame selection moves the whole selection (canvas, editor and film strips) through
`FilmStripCoordinator.select_frame_without_an_undo_step`
(bugs/2026-11-26-adding-an-animation-took-two-undos.md).

A stroke is one undo step however long it lasts: what one left press paints, up to its release,
is submitted at the release and never before, whether a click, a drag or a Ctrl-click fill and the
drag after it. No timer or frame count ends a step; a controller's stroke is likewise A's press to
its release. The step is on the frame the stroke painted, noted at its press (the frame itself,
not its place). A stroke also ends, as its own step, when the frame shown changes while it is held
(a drag going on then paints the new frame as a stroke of its own), before an undo or redo, when
the window loses the focus and when the editor is left, as no release comes then; one path does
all of it, `AnimatedCanvasSprite.end_stroke`. A stroke whose frame is no longer shown at its end
(a frame writer that did not end it first) is still recorded on its own frame, with a warning,
or dropped with one when its frame has left the sprite. A stroke
that changes nothing is no step
(bugs/2026-12-17-a-stroke-held-over-a-tenth-of-a-second-is-two-undo-steps.md).

A frame's own undo history (its paints, pans and pastes) belongs to the frame, not to its place:
`UndoRedoManager.follow_frames` reads an animation and index as the frame object there now, the
pan and paste commands act on their frame wherever it is, and undoing a frame delete puts the same
frame back, so inserting, deleting or moving frames, or renaming the animation, never hands one
frame's history to another (bugs/2026-11-27-a-frames-undo-history-stayed-at-its-position.md).

Undo and redo follow one timeline of every step, in the order it was done, whichever stack holds
it (`UndoRedoManager.undo_latest_step` and `redo_latest_step`): Ctrl+Z always undoes the latest
step, never the canvas frame's own older steps first, and Ctrl+Y redoes in the order steps were
undone. A paint or fill undone while another frame is on the canvas changes its own frame,
wherever that frame is then. A new step after undoing starts a new history, so it ends every redo,
the editor's and every frame's
(bugs/2026-11-29-undo-jumped-back-past-later-steps-on-another-frame.md).

A step that fails to be undone or redone (its command raises or answers False) leaves the history
(the owner, 2026-12-27; it reverses the earlier rule that history is never lost, as a failed step
kept as the latest was retried by every Ctrl+Z and the history behind it could not be reached): the
manager drops it from its stack and timeline with no redo, and `UndoRedoManager.dropped_step` names
it so the editor tells the player in the debug text box and redraws what the sprite holds. A failed
redo also drops the steps undone after it (they rest on a result it never brought back), and the
notice and the log name each of them. A step that fails halfway is rolled back: before each undo or
redo step `UndoRedoManager` holds a copy of what a step can change (`EditorStateCopy`: the sprite's
animation state through `AnimatedSprite.copy_animation_state`, the canvas's and the editor's
selected frame, every controller's mode state and selection, and the onion skin marks) and puts it
back if the step raises or answers False, so a failed step changes nothing. The film strips are
rebuilt from the restored sprite (`on_sprite_loaded`), and a frame is written back only when its
pixels differ, so frames shared between sprites stay shared. The copy is held only while the step
runs (about 0.1 ms and 140 KiB on the largest library sprite). Each part is put back on its own;
a part that cannot be put back is named in the notice ("Could not put back ...: what it changed
there stays"), and `DroppedStep.rolled_back` is True only when everything was put back. Each
dropped step is also logged at ERROR (so at any log level), naming undo or redo, the
step, and its exception with the traceback. The next Ctrl+Z undoes the step before it
(bugs/2026-12-27-a-failed-undo-step-blocked-the-history-behind-it.md).

## Sprite Load/Save Pipeline

How sprites are loaded from TOML files, saved back, and imported via drag-and-drop. Inside each
path, the Bitmappy box is the editor's canvas and the Engine box is the engine's `AnimatedSprite`,
which reads and writes the file; drag and drop is all the editor's (`FileIOManager`).

```mermaid
flowchart TD
    subgraph Load["Load Path"]
        FILE_IN["sprite.toml"]
        subgraph APP_LOAD["Bitmappy"]
            CLOAD["AnimatedCanvasSprite.on_load_file_event()"]
            CLOAD --> DETECT["detect_file_format()\n(src/glitchygames/sprites/file_format.py: TOML only)"]
        end
        subgraph ENGINE_LOAD["Engine"]
            AS["AnimatedSprite().load(filename)\nstatic sprites become one-frame animations"]
        end
        subgraph APP_LOAD_DISPLAY["Bitmappy"]
            CANVAS_L["AnimatedCanvasSprite\ndisplays frames, resizes to fit"]
        end
        FILE_IN --> CLOAD
        DETECT --> AS
        AS --> CANVAS_L
    end

    subgraph Save["Save Path"]
        subgraph APP_SAVE["Bitmappy"]
            CANVAS_SAVE["AnimatedCanvasSprite.on_save_file_event()"] --> SER["AnimatedSpriteSerializer\n-> AnimatedSprite.save()"]
        end
        subgraph ENGINE_SAVE["Engine"]
            DECIDE{"AnimatedSprite.to_text():\nwould the still form give\nthis sprite back?"}
            STATIC["Still picture\npixels in [sprite]"]
            WRITE_TOML["[[animation]] tables\ncolors (per-pixel alpha detected) + frames + animations"]
            DECIDE -->|Yes| STATIC
            DECIDE -->|No| WRITE_TOML
        end
        SER --> DECIDE
        FILE_OUT["output.toml"]
        STATIC --> FILE_OUT
        WRITE_TOML --> FILE_OUT
    end

    subgraph DragDrop["Drag and Drop (FileIOManager)"]
        DROP_FILE["Dropped file"] --> WHERE{"Where?"}
        WHERE -->|"Film strip: image file"| FS_DROP["FilmStripSprite.on_drop_file_event()\non a frame: replace it\nelsewhere: insert a new frame"]
        WHERE -->|"Film strip: any other file"| REFUSED["Refused: the notice says what\nthe target takes (nothing else is asked)"]
        WHERE -->|"Canvas: .toml or a picture"| CLOAD
        WHERE -->|"Canvas: any other file"| REFUSED
    end

    subgraph Picture["A picture (.png), however it arrives"]
        PNG_IN["Canvas drop, Load dialog,\nbrowser picker, --file"] --> CLOAD_PNG["AnimatedCanvasSprite._load_sprite_from_file()"]
        CLOAD_PNG --> CONVERT["FileIOManager.converted_picture()\nPNG -> TOML text, in memory"]
        CONVERT --> TEXT["AnimatedSprite().load_text()\nnamed by the picture"]
    end
```

A picture is converted in memory (`FileIOManager.converted_picture` gives the sprite file's text)
and loaded from that text: no file is written anywhere, beside the picture or in a temporary
folder, so a sprite of the same name beside it is never replaced. The sprite opens with no file name, as after File > New: quitting without a change
asks nothing (the picture is still where it was), and Save asks for a name, its box empty. A
picture dropped on a film strip frame is read straight into that frame and writes no file at all.
The conversion used to be written beside the picture as `<name>.toml`
(bugs/2026-12-17-opening-a-picture-overwrites-the-sprite-beside-it.md).

## Multi-Controller System

Up to 4 color-coded controllers can operate simultaneously: mapped game controllers only, from
the engine's device list (`Scene.input_devices`), each read on SDL's controller layer (its
triggers 0 released to 32767 pulled, its buttons by `CONTROLLER_BUTTON_*`), never the joystick
layer. A joystick SDL has no mapping for, or any device under `--input-mode joystick`, takes no
slot and does nothing, logged once as a warning. Each controller
independently switches between film strip, canvas and slider (A, R, G, B) modes using the
triggers: L2 steps forward, R2 steps back (R2 does nothing in film strip mode). B undoes
and X redoes in film strip and canvas modes. A controller is assigned on its first button press
and takes the first free color (the first of Red, Green, Blue, Yellow no other controller
holds) on its first A or Start,
whichever comes first; each later Start moves it to the next free color (A never re-colors it). The full button list, known issues and
workarounds are in `CONTROLLER_CONTROLS_README.md` at the repository root; the code is
`src/apps/bitmappy/src/bitmappy/controllers/`.

```mermaid
flowchart TD
    subgraph Assignment["Controller Assignment"]
        CONNECT["Controller connected"] --> FIRST["First button press\nMultiControllerManager.assign_controller()"]
        FIRST --> START["First A or Start in film strip mode:\ntake the first free color"]
        START --> RED["Red, if free"]
        START --> GREEN["else Green"]
        START --> BLUE["else Blue"]
        START --> YELLOW["else Yellow"]
    end

    subgraph Modes["Mode Switching per Controller (ModeSwitcher)"]
        FSM["Film Strip Mode\n(starting mode)"]
        CM["Canvas Mode"]
        SLM["Slider Modes\nA, then R, G, B"]

        FSM -->|"L2"| CM
        CM -->|"L2"| SLM
        SLM -->|"L2 on B"| FSM
        SLM -->|"R2 on A"| CM
        CM -->|"R2"| FSM
    end

    subgraph FilmStripControls["Film Strip Mode Controls"]
        FS_NAV["D-pad left/right, L1/R1: Previous/next frame"]
        FS_ANIM["D-pad up/down: Previous/next animation"]
        FS_SEL["A: Select frame"]
        FS_ONION["Y: Toggle onion skinning"]
    end

    subgraph CanvasControls["Canvas Mode Controls"]
        C_MOVE["D-pad: Move cursor"]
        C_PAINT["A: Paint pixel"]
        C_JUMP["L1/R1: Jump 8 pixels\n(with A held: paint 8)"]
        C_VIS["Y: Toggle selected frame visibility"]
    end

    subgraph SliderControls["Slider Mode Controls"]
        S_ADJ["D-pad left/right: Adjust value"]
        S_NAV["D-pad up/down: Previous/next slider"]
        S_JUMP["L1/R1: Adjust by 8"]
    end

    FSM --> FilmStripControls
    CM --> CanvasControls
    SLM --> SliderControls
```
