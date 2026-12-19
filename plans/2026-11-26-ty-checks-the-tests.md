# ty Checks the Tests

The owner, 2026-11-26: own plan file; start with the typed events. Branch `feature/mascot-demo`.

## Why

ty checks the source but not the tests: `pyproject.toml`'s `[tool.ty.src] exclude` lists
`tests`, `src/games/*/tests`, `src/demos/*/tests` and `src/apps/*/tests`, because "ty doesn't
understand pytest-mock's mocker.patch semantics, generating hundreds of false positives". That
reason no longer holds: run over every test file (`git ls-files 'tests/*.py' 'src/*/tests/*.py' |
xargs uv run ty check --output-format concise`), ty reports 2,320 diagnostics in 266 files, and
only 2 involve mocks. basedpyright already checks the tests and passes. The findings are real
typing gaps a type checker would catch in tests the way it does in source.

## What the 2,320 are (measured 2026-11-26 in #346)

| Kind | Count | Example |
|---|---|---|
| A plain `HashableEvent` passed where a handler declares a typed event | 428 | `on_key_down_event` expects `KeyEvent`, found `HashableEvent` |
| Other wrong-type arguments (stand-ins, data) | ~1,195 | `AIManager(SimpleNamespace(...))` where `EditorContext` is declared |
| An optional value used unchecked (`missing-union-attribute`) | 243 | `Surface \| None` (82), `FRect \| Rect \| None` (68) |
| Unresolved attributes (`missing-attribute`) | 216 | attributes set on stand-ins or scenes ad hoc |
| Assignments of the wrong type (`invalid-assignment`) | 147 | `FakeQueue` into `Queue[AIRequest] \| None`; read-only properties |
| Everything else | ~90 | overrides, operators, private module members |

The largest files: `tests/audio/test_voices.py` (335, parametrized cases typed `object`),
`test_bitmappy_ai_manager.py` (154), `test_bitmappy_film_strip_coordinator.py` (98).

## Decisions

1. **A ratchet, one folder at a time.** A folder whose tests reach zero diagnostics leaves ty's
   `exclude` list in the same commit, so it can never regress. Each removal is a type-checker
   configuration change and needs the owner's yes; it only makes checking stricter.
2. **Fix the tests, never silence them.** No new `# ty: ignore`, no `cast` to hide a stand-in;
   the per-line pydantic import suppression is the only standing exception (see memory). A
   finding that is a real bug in the code under test is reported as a bug first.
3. **Order by impact:**
   1. Typed events (below): the biggest single kind, one mechanical rewrite.
   2. Bitmappy's tests (`src/apps/bitmappy/tests`): the largest member folder.
   3. `tests/events`, `tests/scenes`: event-heavy engine tests.
   4. `tests/audio/test_voices.py`: typed case models.
   5. Everything else, folder by folder.

## Step 1: typed events

At run time `HashableEvent(pygame.KEYDOWN, ...)` already returns a `KeyEvent` (the constructor
picks the class from `EVENT_CLASSES`, `src/glitchygames/events/base.py`), but a type checker sees
`HashableEvent`. Each typed class can be constructed directly: `KeyEvent(pygame.KEYDOWN, key=...)`.

- **Change:** every test construction `HashableEvent(pygame.<TYPE>, ...)` (915 sites name the
  type directly; 1,119 constructions in all) becomes the class `EVENT_CLASSES` gives that type.
  A script does the rewrite from `EVENT_CLASSES` itself, so it can't disagree with the engine;
  the remaining constructions (type in a variable) are done by hand or left as `HashableEvent`
  where the handler takes any event.
- **Tool:** `scripts/rewrite_typed_test_events.py`, kept in the tree (a triage tool worth
  keeping), with a `--check` mode that fails when a test still builds a typed event through
  `HashableEvent(pygame.<TYPE>, ...)`.
- **Tests:** the rewrite changes no behavior (runtime classes are identical), so the existing
  suite is the check: the targeted folders pass before and after on both drivers. A test of the
  script: a planted `HashableEvent(pygame.KEYDOWN, ...)` is rewritten to `KeyEvent(...)` and
  `--check` fails on it; an event type with no typed class is left alone.
- **Done when:** the 428 `found HashableEvent` diagnostics are gone, counted by the same ty run.

## Step 2 onward

Each folder step: fix its diagnostics (optional values through `required(value, what=...)`,
stand-ins given the protocol they stand in for or a real object, parametrized data as pydantic
case models), run its tests on both drivers, ask the owner to take the folder off the exclude
list, and run `nox -s static-analysis`. Record each step's before and after counts here.

**Each folder step also declares its warnings** (the owner, 2026-11-27). Bitmappy's tests fail on
any WARNING-or-above record a test does not declare with `@pytest.mark.expected_log` (#346, "every warning a test logs is one it declares":
`src/apps/bitmappy/tests/conftest.py` `every_warning_is_expected`, rules in `expected_logs.py`).
The engine's tests do not have that guard yet: measured at that commit, 1,039 engine tests log
2,414 such records, most in `tests/world`, `tests/replay`, `tests/engine` and `tests/audio`. A
folder step brings the guard to its folder: declare each expected record, report any record
that is a real problem (a normal action that logs a warning is lowered to debug, as the film
strip undo fallback was), and turn the guard on for the folder in the same commit.

## Progress

- 2026-11-26: plan written; step 1 started.
- 2026-11-26, step 1 done. `scripts/rewrite_typed_test_events.py` rewrote 903 constructions in
  65 test files (also the keyword form, `HashableEvent(type=pygame.KEYUP, ...)`); 27 test helpers
  annotated `HashableEvent` now name the class they return, and four that take the type in a
  variable build `KeyEvent` (text-input demo, Mr. Muncher, the pause screen, Zombies'
  `screen_support.key_event`). ty over the tests: 2,320 diagnostics before, 1,925 after; the
  "found `HashableEvent`" kind 428 before, 21 after. The 21 left are for the folder steps:
  events built once and dispatched to a handler chosen by type (`test_game_over_scene.py`,
  `test_pause_screen.py`, `test_instant_replay.py`, Zombies' title test), and the engine's own
  types (`FPSEVENT`, `GAMEEVENT`), which the script does not match (not `pygame.` constants).
  Left `HashableEvent` on purpose: `load_file_event` (a `USEREVENT`) and Mr. Muncher's gamepad
  test, which sends joystick and controller events through one handler name. The changed test
  files pass on both drivers (5,441), and the Zombies suite and repository guards (1,483).
- 2026-11-26, step 2 started: Bitmappy's tests, 589 diagnostics in 54 files. The pattern, shown
  on AIManager first (`test_bitmappy_ai_manager.py`, 154 -> 1):
  - A manager declares the narrow protocol of what it uses, not the whole `EditorContext`:
    `protocols.AIEditorContext` (canvas, debug_text, all_sprites), `AICanvas`, `TextBox`,
    `WorkerQueue[ItemT]`, `WorkerProcess`. The editor and multiprocessing satisfy them
    structurally (both type checkers, repo-wide); members only read are properties.
  - Optional members are None, read through one helper each (`_show_ai_text`,
    `_canvas_sprite`, `_canvas_pixels`), which replaced the repeated `hasattr` chains; behavior
    is unchanged (the tests pinning "works without a text box" pass).
  - Stand-ins are typed to the protocol (`StandInEditor`, `FakeQueue[ItemT]`, `FakeCanvas`), and
    tests reach a fake through an accessor that narrows it (`_fake_requests(manager)`). Two
    product suppressions went (a `MockEvent` passed where an event or path is taken: the path is
    passed; the shutdown sentinel `None`, now in the queue's type), and 109 stale test ones.
  - `test_malformed_pixels_have_no_content` passed `[7]` (not a pixel) to reach a defensive
    branch the types rule out: the owner said yes, and the branch and its test were removed
    (#346: "Bitmappy AIManager: no defensive branch for pixels that are not pixels").
  - Bitmappy's tests after AIManager: 589 -> 435.
- 2026-11-26, step 2, FilmStripCoordinator's tests (`test_bitmappy_film_strip_coordinator.py`,
  98 -> 18 findings; Bitmappy's tests 435 -> 354). The owner decided the coordinator stays on
  `EditorContext` (a narrow protocol would copy the editor: it uses 21 editor members and 12 canvas
  members), so its tests drive the real editor instead of `_EditorStandIn` and friends:
  - The shared builder is conftest's `bitmap_editor` fixture; `real_editor_support.py` adds
    `write_sprite_file` and `open_sprite` (a sprite with given animations, written with
    `AnimatedSprite.save` and opened as File > Load does, so the editor builds real strips). The two
    identical local `real_editor` fixtures (`test_bitmappy_editor_scene.py`,
    `test_bitmappy_canvas_panning.py`) are gone, their tests use `bitmap_editor`; three other files
    still keep their own `real_editor` (`test_bitmappy_slider_manager.py`,
    `test_bitmappy_film_strip_rendering.py`, `test_bitmappy_film_strips.py`).
  - Stand-in call records became state: the canvas's animation and frame, `force_redraw` and `dirty`
    on strips and their sprites, tab objects rebuilt, frames gone from the strip, the dialog scene the
    editor switches to. Two calls stay spies (a layout update, the controller reinitialization)
    because no state shows them. "No canvas" is `del editor.canvas`, the state the editor is in while
    it is built. Two tests read the screen (`TestOnTheScreen`).
  - Coordinator coverage is unchanged: this file alone 99.59% (the same two lines other files cover),
    all of Bitmappy's tests 100.00%. Planted defects (scroll offset, selection, frame removal) each
    fail at least one new test.
  - Eight old stand-in tests (`TestStandInOnlyBranches`) reached defensive `hasattr` or truthiness
    guards for objects the real editor cannot be (a frame with no image, a sprite with no
    `_animations`, `on_sprite_loaded(None)`, a strip widget without `update_animations`, a canvas
    without pixels). The owner decided (2026-11-26) to delete those guards and the tests with them,
    as for AIManager; the stand-ins they used went too. The no-canvas guards and the frame-image
    repair went next (2026-11-27, below). The file's ty findings are 0.
  - Seen, not changed: an out-of-range pixel channel raises `OverflowError` out of
    `_create_frame_image_from_pixels`, which catches other errors and logs (moot: the repair went on
    2026-11-27); and after adding an animation the first undo only moved the selection back (fixed
    in #346 ("one film strip action is one undo step"), bugs/2026-11-26-adding-an-animation-took-two-undos.md).
- 2026-11-27, step 2, FileIOManager's tests (`test_bitmappy_file_io.py`, 48 -> 5 findings;
  Bitmappy's tests 336 -> 292). The AIManager pattern, since FileIOManager reads only three editor
  members:
  - `protocols.FileIOEditorContext` (canvas, film_strip_sprites, all_sprites), with `DropCanvas`
    (rect, pixels_across, pixels_tall), `DropTarget` (a film strip's `on_drop_file_event`),
    `LoadingCanvas` (the canvas sprite a dropped file loads into), `AnimationSource` and
    `MiniView`. The editor, `FilmStripSprite` and `AnimatedCanvasSprite` satisfy them (both type
    checkers, repo-wide).
  - Optional editor members through one helper each (`_canvas`, `_film_strip_sprites`), replacing
    the `hasattr` chains; the canvas sprite is found by `_loads_files` (a `TypeIs`), so the three
    product suppressions on the load path went. The canvas's load handler is handed the file
    path, as AIManager's is, instead of a `MockEvent`; the first frame is read through the public
    `animations`, not `_animations`.
  - Tests use typed stand-ins (`StandInEditor`, `StandInCanvas`, `StandInStrip`) and real
    `DropFileEvent`s; 3 stale test suppressions went. Every old test is kept (31), plus one split
    out of a test that mixed a stand-in-only strip into a typed list. Planted defects in each new
    helper (no canvas, no strips, no canvas sprite found, the wrong file loaded) fail 3 to 7
    tests each; `file_io.py` stays at 100% coverage.
  - The 5 findings left were in `TestStandInOnlyBranches`, guards only a stand-in reaches; they
    went on 2026-11-27 (below), and the file's findings are 0.
- 2026-11-27, step 2, guards only stand-ins reach, removed with the tests that existed only for
  them (the owner's yes, 2026-11-27; Bitmappy's tests 292 -> 284 findings):
  - FileIOManager: a film strip without `on_drop_file_event` (`DropTarget` declares it), a loaded
    sprite without `animations` and a canvas sprite without `animated_sprite` (`LoadingCanvas` and
    `AnimationSource` declare them; a `None` animated sprite is still handled), a frame without an
    image (`SpriteFrame.image` is always a surface) and three-component colors
    (`Surface.get_at` returns four). Its 5 `TestStandInOnlyBranches` tests went.
  - FilmStripCoordinator: the no-canvas checks in `_create_film_strips`, `setup_film_strips`,
    `on_sprite_loaded` and `_log_film_strip_debug_state` (the editor makes its canvas in
    `__init__` before the film strips, and `EditorContext.canvas` is not optional), and the
    frame-image repair `_ensure_frames_have_image_data` with `_create_frame_image_from_pixels`,
    `_surface_from_frame_pixel_data` and `_create_default_transparent_frame` (added in #67 for
    frames without an image; a `SpriteFrame` always has one, so it did nothing). Three tests that
    deleted the canvas and the repair's 7 tests went. The 11 tests in `test_bitmappy_film_strips.py`
    that reached the setup check through a patched-out `setup_canvas` and a mock canvas test
    real behavior (renames, deletes and undo), so they now open the sprite in the real editor;
    "no such frame" in `select_frame_without_an_undo_step`, which only their mock canvas had
    reached, has its own real-editor tests.
  - The shared frame insert (`_insert_and_select_frame`): the check for an editor without
    `film_strip_operation_tracker` (the editor makes it in `__init__`). Its test, which used a
    tracker-less stand-in scene, now checks the same behavior on the real editor, with the add
    as one undo step.
  - Planted defects: the insert recording no add fails 3 tests (the converted one and both
    one-step invariants); an out-of-range frame not refused fails 2.
- 2026-11-27, step 3, `tests/events` (29 -> 5 findings), and the warning guard moved to the engine:
  - The guard is `glitchygames.testing.expected_logs` (moved from Bitmappy's tests; the root
    conftest loads it as a plugin, which registers the `expected_log` marker). A folder turns it
    on with a three-line autouse fixture that yields from `only_declared_warnings(request.node)`;
    Bitmappy's conftest and `tests/events/conftest.py` do. Its tests moved to
    `tests/testing/test_expected_logs.py`, with one more that runs a guarded folder through pytest:
    a declared warning passes, an undeclared one and a missing one fail (a guard that never fails,
    planted, fails it).
  - `tests/events`: 62 tests declare their warnings (voice errors, MIDI ports, vanished
    joysticks and controllers, replays without a recorded device answer, unhandled events); none
    is a normal action logging a warning. `test_voice.py` names its repeated one once
    (`SPEECH_RECOGNITION_UNAVAILABLE`).
  - Fixed: drag and drop handlers given a real `MouseButtonEvent` trigger instead of a string;
    FPSEVENT and GAMEEVENT handlers given real `FpsEvent` and `GameEvent` (the test built them on
    `USEREVENT + 1` and `+ 2`, which are not the engine's ids when other custom types came
    first); mocked loggers asserted through the mock `patch.object` returns; a recording typed
    `dict[str, JsonValue]`; `pygame.controller` (the engine's run-time alias) read through
    `vars(pygame)`; a scene narrowed with `isinstance`; one stale ty suppression gone.
  - The 5 left are tests that pass what the types rule out, for the owner: `event.dict`'s
    read-only view assigned to (110), `HashableEvent()` and `ResourceManager()` without their
    required argument (206, 1037: Python's own TypeError), `unhandled_event` given an object
    without `options` (1374: the "standalone stub" branch, `events/base.py` ~337), and a second
    proxy of another class put in `GameEventManager.proxies` (`list[GameEventProxy]`, 214).
- 2026-11-27, step 3, `tests/scenes` (59 -> 7 findings), with the warning guard on
  (`tests/scenes/conftest.py`):
  - 10 tests declare their warnings: the pause scene set up with no scene under it (one test
    checks that warning; four others reach it only because they build the pause scene alone,
    which play never does), WORLD shake with nothing on the camera, unregistered game events.
    None is a normal action logging a warning. (A first pass declared four of them twice, from
    a probe file holding duplicate records; the guard failed them, the counts were fixed.)
  - Fixed: optional surfaces and rects read through `required` or built as locals before they
    are assigned; real `ControllerButtonEvent`, `JoyButtonEvent`, `FpsEvent`, `GameEvent` and
    `MouseMotionEvent` (a drag's event is a motion, its trigger the button press) instead of
    `HashableEvent` or button events; scene subclasses that declare the handler or attribute a
    test adds (`on_custom_test_event`, `custom_data`) instead of setting undeclared ones;
    `focusable` declared on the test's mouse sprite; an int game event subtype; pygame's own
    `LayeredDirty` state read through `vars()`.
  - The 7 left, for the owner:
    - Four stand-in engines given to `SceneManager.game_engine` (`GameEngine | None`):
      `_engine_for`'s `SimpleNamespace` in `test_pause_screen.py` (178, 282, 411) and
      `EngineWithoutGameEvents` in `test_scene_events.py` (234). The plan's rule is a real object:
      a `GoldenTraceEngine` with the game installed, as `tests/events/test_audio_events.py` does;
      the pause tests then use the engine's own running game instead of the scene they build.
    - `scene.game_engine` (`test_pause_screen.py` 234, `test_scene.py` 2977): `_setup_new_scene`
      sets an attribute `Scene` never declares (with a type suppression, `scenes/scene.py`
      ~3012), and no product code reads it: scenes read `scene_manager.game_engine`. A
      leftover; removing it would change those two tests.
    - `fps_log_interval_ms = 'invalid'` (`test_scene.py` 1770): a defensive branch in
      `_log_jitter_stats` for an int that is a string.
- 2026-11-27, the 12 left cleared (the owner's yes): `tests/events` and `tests/scenes` each have 0
  findings. Leaving ty's exclude list waits for the owner's yes.
  - Removed, unreachable from real code, with the tests that existed only for them:
    `unhandled_event`'s "standalone stub" branch (every caller is a Scene or engine with an
    `options` dict; added in #87 with no other reason) and its test; `_log_jitter_stats`'s
    `except (ValueError, TypeError, AttributeError)` (the option is parsed as a float and every
    timer has `ns_now`; #71) and its test; the tests of Python's own TypeError for
    `HashableEvent()` and `ResourceManager()`; the second-proxy test and its `_ForwardingProxy`
    (`GameEventManager` holds one `GameEventProxy`, a singleton, so a second game can't be added).
  - The read-only `event.dict` is now checked as a `MappingProxyType`, not by writing to it.
  - `_setup_new_scene` no longer sets `scene.game_engine` (no reader; scenes read
    `scene_manager.game_engine`); its tests in `test_scene.py` and
    `tests/game_objects/test_game_over_scene.py` check the scene manager's engine and that the
    scene holds none of its own.
  - The pause and unregistered-game-event tests run on a real `GoldenTraceEngine` with the game
    installed; the four "No previous scene found" declarations went with the stand-in setups.
    One test still deliberately reaches that warning
    (`test_setup_without_a_previous_scene_warns_and_uses_a_black_backdrop`): PauseScene's
    fallback for no paused scene, which real play never reaches either, kept for the owner.
- 2026-11-27, `tests/events` and `tests/scenes` leave ty's exclude list (the owner's yes). The
  setting is `exclude = ["tests/*", "!tests/events/", "!tests/scenes/", ...]` with both folders in
  `include`: a plain `"tests"` exclude cannot be re-included (gitignore rules), which a first try
  showed by missing planted errors. Proved by planting a type error in `tests/events`,
  `tests/scenes`, `tests/audio` and `tests/`: ty reported the first two only. The next folder
  that reaches zero adds its own `"!tests/<folder>/"` line and `include` entry.
- 2026-11-27, the warning guard allows the machine's audio. A native run where CoreAudio did not
  start (`AudioQueueStart -66681`) failed 112 guarded tests on undeclared audio warnings. The
  guard now allows, undeclared, the four records the engine logs when the machine's audio does
  not start (`expected_logs.MACHINE_AUDIO_RECORDS`) and the run's summary counts them ("N
  warnings from the machine's audio allowed"); a test that declares one is still held to its
  count. Simulated with an audio driver that cannot start: the guarded folders pass (6,221
  passed, 1 skipped, 266 allowed); a planted undeclared warning still fails.
  `test_a_game_whose_machine_has_no_audio_runs_silently_and_says_so` (`tests/scenes`) runs a
  game in a child process without audio and checks the four records are exactly the allow list.
  Folders later brought under the guard get the same allowance.
- 2026-11-28, step 2 resumed: Bitmappy's tests 281 findings (measured afresh; files changed since
  the last count), 207 after this round.
  - `test_bitmappy_png_loading.py` (34 -> 0) and `test_bitmappy_animated_canvas_sprite.py`
    (26 -> 0): tests that built the editor and canvas with `__new__` and bolted on stand-ins
    (a `SimpleNamespace` canvas, replaced loggers, `MockEvent`, a mocked `AnimatedSprite`, and
    `ParentSceneStandIn` extended with undeclared attributes and handed to `FrameOperationManager`
    and `FileIOManager`) drive conftest's `bitmap_editor`: real PNG and sprite files, real
    `DropFileEvent`s with the mouse over the canvas, the editor's own file and AI managers, and
    undo checked by `handle_undo` putting colours back. Every test kept (the drop and
    first-old-colour paths each fail a planted defect).
  - Removed with the owner's yes (2026-11-28), code nothing real reaches and the tests that
    existed only for it: the controller's disabled stick-axis chain (never called, gated on a flag
    nothing sets, every branch "DISABLED"; 9 tests; `CONTROLLER_CONTROLS_README.md` corrected);
    `_generate_frame_toml_content`'s catch-all (its caller returns first without canvas pixels,
    and pixels are always colour tuples; the packed-integer test went, the no-canvas test now
    expects `MissingValueError`); the drag submit's `hasattr` and `getattr`-default guards for
    editor members the editor always has.
- 2026-11-28, step 2 continued: Bitmappy's tests 207 -> 116.
  - Narrow protocols where a function used one or two members of what it declared:
    `QueueReader`/`QueueWriter` for the AI worker (`get`, `put`), `PixelColorizer` for frame
    rendering (`colorize_pixels`; `ASCIIRenderer` now takes RGB or RGBA colours), `FrameCanvas` for
    the film strip sprite's canvas (size and `show_frame`; the attribute is now declared).
  - The history layer's colours were declared RGB while the canvas is RGBA: `PixelColor` (RGB or
    RGBA, as `set_pixel_at` takes it) throughout, pixel lists as `Sequence`; the brush and flood
    fill commands' identical `_set_pixel` became one function.
  - The AI panel's placement was written twice (setup and re-placement): one pure rule,
    `editor_setup.ai_panel_rect`, tested directly.
  - Stand-in editors replaced by the real editor in the slider, editor setup, history and canvas
    tests; tests use typed constants where ty kept an assigned literal through a call.
  - Single-threaded (the owner, 2026-11-28): the threaded and sleeping multi-controller tests are
    the same events in a known order; no Bitmappy test sleeps or starts a thread.
  - Removed with the owner's yes (2026-11-28), tests of states the types or the editor rule out
    and the guards only they reached (found by measuring coverage without them): the `[None]`
    paste test; the editor's `options is None`; `None` among invalid controller ids (-1 kept as
    `NO_SUCH_CONTROLLER`); three corrupted-state controller tests; six slider tests of states
    before setup (the colour well's no-canvas fallback and the alpha box check went); the AI
    panel's "strips in transition" handling and its four tests.
- 2026-11-28, step 2 continued: Bitmappy's tests 116 -> 36.
  - Removed with the owner's yes: three multi-controller modules nothing wired in
    (`controllers/error_handling.py`, `performance.py`, `enhancements.py`), `StaticSpriteSerializer`,
    `FrameCopyCommand` and `GGUnhandledMenuItemError`, with their 166 tests; and 15 tests that built
    their own data and asserted on it (found by
    `.ledger/triage-tools/self-contained-tests/find_tests_touching_no_product.py`).
  - Controller color order is one rule, `controllers.manager.controller_color_priority`, read from
    the palette (it was copied by hand in the film strip and slider indicators).
  - Stand-in state off the editor (its logger, the handler's drag dictionaries); the display
    surface, a strip's sprite and a controller's indicator read with `required`.
  - Left: about 36 findings, mostly stand-in editors (`FakeEditor`, `_Step`, `Self@__init__`
    trackers) passed where `EditorContext` is declared, and a few wrong-typed arguments.
- 2026-11-29, step 2: Bitmappy's tests 36 -> 0 (ty on `src/apps/bitmappy/tests`; a planted error
  is reported, so the run checks them).
  - Every FakeEditor file now drives the real editor (controller event handler, slider
    operations, strategies, canvas operations, film strip operations): spies on the real methods
    replace the stand-ins' recorders.
  - Removed with the owner's yes, as states only stand-ins reach, with the guards only they
    reached (measured by coverage): about 90 tests (a missing canvas, film strips, sliders,
    trackers or manager; a canvas without an interface or failing reads; a None selection; an
    empty strip map, which the editor never has as it refuses a sprite with no pixels; a frame
    without an image; a non-location). Also removed, unused: the composite and model-capability
    helpers, the flood fill command and four uncalled pixel recorders.
  - Bugs found and fixed: a debug log read the selection on the controller handler instead of
    the editor (the attribute-name check now covers the handler); undo jumped back past later
    steps on another frame, and a paint undone off the canvas changed the shown frame (one undo
    timeline, the owner's choice: bugs/2026-11-29-undo-jumped-back-past-later-steps-on-another-frame.md).
  - `src/apps/bitmappy/tests` is off ty's exclude list (the owner's yes, 2026-11-29:
    `"!src/apps/bitmappy/tests/"` in `[tool.ty]`): the repository's `ty check` reports a planted
    error there. Step 2 is done; next, the later folder steps.
- 2026-11-29, step 4: `tests/audio` 483 -> 0, with the warning guard on (`tests/audio/conftest.py`),
  and off ty's exclude list (the owner's yes, 2026-11-29).
  - Re-including a `tests/` folder takes two lines in `[tool.ty]`: its path in `src.include` and
    its `!` exception in `exclude`. The exception alone leaves it unchecked (a planted error went
    unreported until `tests/audio` was in `include` too; `tests/events` and `tests/scenes` have
    both).
  - Fixed: `PLAY_DEFAULTS` (a plain dict spread into `VoiceTable.play`, 335 findings in
    `test_voices.py`) became `voice_support.play`, its changes an `Unpack`'d `TypedDict`, as are
    the live motor's and both `_voice` helpers'; `WatchedChannel` and `HeldChannel` subclass
    `pygame.mixer.Channel`; `CostlyAudio` is a real `AudioEngine` with its `sound` spied; refused
    mixes, baked instruments and identity requests are parametrized calls; optional samples,
    chunks, specs and partitions are read with `required()`.
  - The owner's answers: `Note(60)`, `Midi(60.0)`, `Midi('60')` and `glide='wobbly'` removed with
    the guard branches only they reached (`Midi(True)` stays: a bool is an int);
    `resolve_pitch([440.0])` removed (`test_assets.py`'s list pitch covers that path); one ty
    suppression for `TableChannel`, one ruff suppression for a six-fixture test.
  - The guard: 52 tests declare the warnings they set out to reach. Three guard rules (the owner):
    `count=None` for property-based tests (the render fuzz's clips vary with collection order);
    the engine's start-up options record allowed and not counted; a `--headless` restart of the
    harness's pygame (native runs only) allowed and counted in the summary.
  - Clipping: chords clipped only in test inputs (a full-level C-E-G peaks at about 2.3; spec 6.5
    keeps the author's levels). Tests not about clipping now play chords that fit;
    `tests/test_workspace_sound_peaks.py` holds every game's declared and power-on sounds within
    full scale (0 of 113 clip; a planted loud click fails it in all 12 games). The engine's own
    sounds kept once per game is a to-do (plans/future-work.md, the owner's call).
  - Checks: `tests/audio` passes on the dummy and cocoa drivers (3441 passed); the whole suite
    39,899 passed; `nox -s static-analysis` clean.
- 2026-11-29, the seven folders already at 0 findings, with the warning guard on, are off ty's
  exclude list (the owner's yes): `tests/color`, `tests/interfaces`, `tests/pixels`,
  `tests/services`, `tests/state`, `tests/templates` and `src/demos/text-input-demo/tests`.
  - 29 tests declare their warnings, all error paths: unreadable or invalid save files and high
    scores, AI calls that fail or reply badly, a sprite that does not parse, a failed temporary
    file. `test_sandbox.py`'s five unreadable slot cases declare theirs on the parametrization
    (`UNREADABLE_SLOTS`); none is a normal action logging a warning.
  - A planted type error in `tests/pixels`, `tests/templates` and the text input demo's tests is
    reported by the repository's `ty check`; the folders pass on the dummy and cocoa drivers
    (368 passed); `nox -s static-analysis` clean.
- 2026-11-29, step 5, the top-level files (`tests/*.py`, 152 test files and their support modules)
  240 -> 0, with the warning guard on and off ty's exclude list (the owner's yes).
  - The guard: each file opts in with `pytestmark = pytest.mark.usefixtures('declared_warnings_only')`
    (a conftest there would turn it on for every folder below); the fixture is its own plugin,
    `tests/declared_warnings_only.py`. 79 tests declare their warnings, all error paths. It found
    one real bug: the CRT power-on's static clipped on a mixer at 22,050 and 32,000 Hz; the static
    now normalizes, and `tests/test_workspace_sound_peaks.py` checks the engine's own sounds at
    four rates.
  - ty: `"tests/*.py"` in `src.include` and `"!tests/*.py"` in `exclude` (a planted error is
    reported; the subfolders stay unchecked).
  - Suppressions, each the owner's yes and the only viable way: the nox stand-in session (11
    calls), the frozen BundledDemo write, the import probe (CPython's private loader; a module
    named with a number and its sys.modules entry), the two process-wide harness patches. The
    owner's rule (2026-11-29): a suppression only where it is the only viable way to write the
    test; a yes covers only the case asked about. Two refused-write checks suppressed on a yes
    never given were removed (an existing test covered them; coverage unchanged), and the frozen
    flag tests now check the declarations instead of writing.
  - Everything else was fixed with real types: real doors, sprites, scenes, fonts and images for
    the stand-ins; typed helper keywords (`Unpack`'d TypedDicts); declared test-double subclasses;
    `required()` for optionals. A capture-device double now sends miniaudio's `array.array`.
  - Checks: the top-level files pass on dummy and cocoa (10795 passed); the whole suite 39,906
    passed at 100% before the guard; `nox -s static-analysis` clean (it had failed from
    #346's "Read-only view tests: the instance's own value declared", a declaration basedpyright rejects, until the fix here: the engine's `Any`
    pattern for an instance's own value over a class-only view).
- 2026-11-29, `tests/replay` 97 -> 0, with the warning guard on (`tests/replay/conftest.py`) and off
  ty's exclude list (the owner's yes; a planted error is reported).
  - Fixed: the shared `ScreenSprite` (`tests/world/test_frame_integration.py`) and `Wanderer` stand
    on `RootSprite`; the running scene, a ghost's image and rect, the mixer's format, the viewer's
    opened tick and a run's host are read with `required()`; key handlers take `KeyEvent`; helpers
    that step a golden manager say so; GhostSample's frozen-ness is checked from its declaration.
  - The owner's answers: the Windows-path tests keep a `PureWindowsPath` passed to functions typed
    `Path` (they read files), one ty suppression per call (11), the only way to test Windows names
    off Windows; `record_trace`'s unknown-hook refusal (caught by `RecordTraceHooks` for typed
    callers) is removed with its only test.
  - The guard: 87 tests declare their warnings, all error paths; MIDI enumeration a recording holds
    ports for but no answers is answered from the recorded ports (not the machine's), one warning
    per question.
  - Checks: 1639 passed on dummy and cocoa; `nox -s static-analysis` clean.
- 2026-11-29, `tests/world` 77 -> 0, with the warning guard on (`tests/world/conftest.py`) and off
  ty's exclude list (the owner's yes; a planted error is reported).
  - Fixed: the plain test sprites stand on `RootSprite` (the deliberately incomplete
    `MissingWorldYSprite` and `PositionlessSprite` stay, as does the `Mover` inside a child game's
    source string); `WorldSprite` declares the engine's opt-in `hidden` and `pixel_snap_mode`;
    header rewrites are functions; the world rule wrapper takes a `NamedWorldRule` protocol;
    frozen `ReplayOptions` and `RebaselineSummary` are checked from their declarations.
  - `check_recorded_game` and `rebaseline_header` take `game_class: type`: they read only the
    class's names, and the tests' stand-in game is a plain class so no walk of `Scene`'s
    subclasses finds it (the owner kept this widening, 2026-11-29, over suppressing 13 calls).
  - Suppressed with the owner's yes: `camera.follow` given a positionless sprite and
    `ReplayOptions` given a bad and an unknown option (refusals real untyped input reaches).
  - The guard: 73 tests declare their warnings, all error paths.
  - Checks: 908 passed on dummy and cocoa; `nox -s static-analysis` clean.
- 2026-11-29, `tests/sprites` 71 -> 0, with the warning guard on (`tests/sprites/conftest.py`) and
  off ty's exclude list (the owner's yes; a planted error is reported).
  - The owner's answers: four hollow tests removed (a `looping` attribute the sprite lacks; three
    `break_when` overwrites), coverage unchanged; `is_pixel_transparent` and `compute_bounding_box`
    take a read-only `Mapping` (25 findings); `Sprite.on_quit_event` calling a `terminate` a plain
    sprite lacks is a to-do (plans/future-work.md), tested through a declared subclass.
  - Fixed: dead `_current_animation` setup removed (`next_animation` reads the frame manager); the
    hitbox opt-out is a subclass declaring `TRIM_TRANSPARENT_HITBOX = False`, as the engine
    documents; frames, fingerprints and tints read with `required()`; pixel lists typed
    `list[tuple[int, ...]]`.
  - Declaration checks for read-only records (the owner kept all five when asked, after I had
    applied the flag tests' approval to them unasked): GhostSample, ReplayOptions,
    RebaselineSummary, a compile's tables (`MappingProxyType`), `animation_order` (no setter).
  - The guard: 47 tests declare their warnings, all repairs and refusals the tests exercise.
  - Checks: 1643 passed; `nox -s static-analysis` clean.
- 2026-11-29, `tests/ui` 33 -> 0, with the warning guard on (`tests/ui/conftest.py`) and off ty's
  exclude list (the owner's yes; a planted error is reported).
  - Fixed: typed events and parents (a declared parent elsewhere on screen; declared recording
    stand-ins for the input box, tab and menu protocols in place of setattr ones); the display and
    images read with `required()`; a real `Scene` for the pause overlay; two unused ty
    suppressions removed.
  - The owner's answer: two tests setting `TextBoxSprite.text_box = None` (ruled out by its type)
    removed with the `update()` guard only they reached; `text_widgets.py` stays at 100%.
  - The guard: five tests declare their warnings (wrongly typed names, an unavailable clipboard).
  - Checks: 847 passed on dummy and cocoa; `nox -s static-analysis` clean.
- 2026-11-30, `tests/engine` 28 -> 0, with the warning guard on (`tests/engine/conftest.py`) and
  off ty's exclude list (the owner's yes; a planted error is reported).
  - Fixed: the optional host, AI link, display and parser choices read with `required()`; the
    engine-construction helper typed as a `Generator`; the scene narrowed before its records are
    read; the exit-status tests spy on `_shutdown` themselves; `NoArgsGame` a real `Scene`;
    `pygame._sdl2.controller` imported.
  - The owner's answers: `FitScreen`'s freeze checked by its declaration; a plain joystick noted
    at INFO, not warned about on every launch (`events/controller.py`; the guard found it, about
    30 tests, since the stand-in devices include a plain joystick).
  - The guard: crashes, refusals, inner-game failures and the rest declared. The no-logging-yet
    hint test now empties and refills the root handlers in place (a monkeypatch swap brought the
    guard's handler back after its teardown; the leak check caught it).
  - Checks: 803 passed on dummy and cocoa; `nox -s static-analysis` clean.
- 2026-11-30, `tests/game_objects` 27 -> 0, with the warning guard on
  (`tests/game_objects/conftest.py`) and off ty's exclude list (the owner's yes; a planted error is
  reported).
  - Fixed: bounce-sound tests count plays through a `RecordedPlays` player attached to a real
    engine `Sound` (`Sound.attach_player`), in place of a raw pygame sound of ten seconds'
    silence kept playing for BUGS.md #258: no timing left. Typed game-over events, a real
    constructed engine for the game-over scene, the display read with `required()`.
  - The owner's answer: `SpeedUpSettings` and `ServeSettings` converted from frozen dataclasses
    to frozen pydantic models (validators keep their messages), so the frozen test checks the
    declaration; its variant is built with `model_validate`, which still validates.
  - The guard: one restart warning declared.
  - Checks: 4169 passed on dummy and cocoa; every user of the settings (7368 tests) passed;
    `nox -s static-analysis` clean.
- 2026-11-30, `tests/debug` 19 -> 0, with the warning guard on (`tests/debug/conftest.py`;
  nothing to declare, and a planted undeclared warning failed, so it runs) and off ty's exclude
  list (the owner's yes; a planted error is reported).
  - Fixed, no product change and no suppression: declared stand-ins in place of attributes set
    after construction (a focusable `RootSprite`, a raising scene hook, a plain sprite with a
    physics body, a world sprite with an image); the anchored animated sprite is a
    `SpawnedSprite`; frame readings built with `dataclasses.replace`; the physics panel gets
    `load_debug_font()`; whole-pixel mouse positions.
  - Checks: 204 passed on dummy and cocoa; `nox -s static-analysis` clean.
- 2026-11-30, `tests/input` 16 -> 0, with the warning guard on (`tests/input/conftest.py`) and
  off ty's exclude list (the owner's yes; a planted error is reported).
  - Fixed, no product change and no suppression: the snapshot helper takes typed device
    keywords; a descriptor variant by `dataclasses.replace`; the live joystick view read with
    `required()`; `write_sys_ex` given a list, as its signature (pygame's own stub) says.
  - The guard: 47 records declared, from replays of recordings missing device and MIDI answers,
    unusable saved action-map entries, and MIDI ports failing or overflowing.
  - Checks: 376 passed on dummy. No test in `tests/input` draws frames, so the native run
    collects none (exit 5, "no tests ran"; by design, docs/quality/driver_comparison.md). The
    message of the commit with the fixes ("Input tests: typed snapshot keywords...") wrongly says
    cocoa too; this entry is the correct record. `nox -s static-analysis` clean.
- 2026-11-30, `tests/lighting` 12 -> 0, with the warning guard on (`tests/lighting/conftest.py`;
  nothing to declare, and a planted undeclared warning failed, so it runs) and off ty's exclude
  list (the owner's yes; a planted error is reported).
  - Fixed, no product change: saved seeds narrowed to int; an unknown `NormalParameters` field
    refused through `model_validate`; `lights_on` takes `ambient` as a typed keyword; a plain
    sprite's image a local; whole-pixel lamp positions.
  - The owner's answer: `AlbedoMap`'s and `StrategyRegistry`'s freezes checked by their
    declarations.
  - Checks: 451 passed on dummy and cocoa (the cocoa run ran this folder's drawing tests);
    `nox -s static-analysis` clean.
- 2026-11-30, `tests/ai` 9 -> 0, with the warning guard on (`tests/ai/conftest.py`) and off ty's
  exclude list (the owner's yes; a planted error is reported).
  - Fixed, no product change: cleaned AI responses read with `required()`, removing eight ty
    suppressions (one already stale); the fake service's answer annotated; the quiet handler's
    `log_message` matches `BaseHTTPRequestHandler`'s under `@override`.
  - The guard: 8 records declared (AI responses repaired at load, a training example that cannot
    be formatted).
  - Checks: 172 passed on dummy (no test here draws frames); `nox -s static-analysis` clean.
- 2026-11-30, `tests/collision` 6 -> 0, with the warning guard on (`tests/collision/conftest.py`;
  nothing to declare, and a planted undeclared warning failed, so it runs) and off ty's exclude
  list (the owner's yes; a planted error is reported).
  - Fixed, no product change: the image stand-ins declare `TRIM_TRANSPARENT_HITBOX` (the
    engine reads it from the instance or the class, `collision/bounds.py`); a declared
    `ImageHitboxSprite` replaces a suppressed attribute write; the display read with `required()`.
  - Checks: 717 passed on dummy (no test here draws frames); `nox -s static-analysis` clean.
- 2026-11-30, `tests/movement` 6 -> 0, with the warning guard on (`tests/movement/conftest.py`;
  nothing to declare, and a planted undeclared warning failed, so it runs) and off ty's exclude
  list (the owner's yes; a planted error is reported).
  - The owner's answer, a bug found on the way: `2.0 + speed` was the float `7.0` while
    `speed + 2.0` was `Speed(12, 7)` (`__radd__` left over from #55). `__radd__` now returns
    `self + other`, with a property test that failed before the fix. Six tests giving `Speed` a
    string are removed (five checked only Python's own arithmetic, one the removed
    `NotImplemented` branch). `speed.py` stays at 100%.
  - Checks: 72 passed on dummy (no test here draws frames); every `Speed` user (7421 tests)
    passed; `nox -s static-analysis` clean.
- 2026-12-01, `tests/fonts` 5 -> 0, with the warning guard on (`tests/fonts/conftest.py`;
  nothing to declare, and a planted undeclared warning failed, so it runs) and off ty's exclude
  list (the owner's yes; a planted error is reported).
  - Fixed, no product change and no suppression: loaded fonts checked to be freetype before
    their path or render tuple is read; a declared `QuietTabParent`; the tab font read with
    `required()`.
  - Checks: 167 passed on dummy (no test here draws frames); `nox -s static-analysis` clean.
- 2026-12-01, `tests/testing` 4 -> 0, with the warning guard on (`tests/testing/conftest.py`)
  and off ty's exclude list (the owner's yes; a planted error is reported).
  - Fixed, no product change: `SolidSprite` stands on `RootSprite` and builds its own picture.
  - The guard found a test fault: the shared `ANIMATED_SPRITE`'s transition had no `when`, so it
    was skipped with a warning wherever it loaded. Completed; fixing it exposed that
    `save_altered` silently did nothing when its text was absent (the dropped-transitions test
    would pass for the wrong reason), so it now raises `LookupError`. Four of the guard's own
    tests declare the records their in-process inner runs log.
  - Checks: 190 passed on dummy and cocoa (this folder's drawing tests ran there);
    `nox -s static-analysis` clean.
- 2026-12-01, `tests/effects` 3 -> 0, with the warning guard on (`tests/effects/conftest.py`;
  nothing to declare, and a planted undeclared warning failed, so it runs) and off ty's exclude
  list (the owner's yes; a planted error is reported).
  - Fixed, no product change and no suppression: shake and rumble variants built with
    `dataclasses.replace` (which reruns their checks) in place of dict spreads.
  - Checks: 183 passed on dummy (no test here draws frames); `nox -s static-analysis` clean.
- 2026-12-01, `tests/animation` 2 -> 0, with the warning guard on (`tests/animation/conftest.py`)
  and off ty's exclude list (the owner's yes; a planted error is reported).
  - Fixed, no product change and no suppression: `region_colors` unpacks each pixel's channels
    and takes either rect type.
  - The guard: 3 tests declare the skipped or unparsable transitions and the failing coroutine
    close they set out to reach.
  - Checks: 168 passed on dummy and cocoa (this folder's drawing tests ran there);
    `nox -s static-analysis` clean.
- 2026-12-01, `tests/benchmarks` 2 -> 0, with the warning guard on (`tests/benchmarks/conftest.py`;
  nothing to declare, run normally or timed, and a planted undeclared warning failed, so it runs)
  and off ty's exclude list (the owner's yes; a planted error is reported).
  - Fixed, no product change and no suppression: a local image; pytest's terminal reporter read
    with `required()`.
  - Checks: 34 passed, 16 skipped on dummy and cocoa; timed (`-n 0 --benchmark-only`) 48 passed;
    `nox -s static-analysis` clean.
- 2026-12-01, `tests/performance` 2 -> 0, with the warning guard on
  (`tests/performance/conftest.py`; nothing to declare, and a planted undeclared warning failed,
  so it runs) and off ty's exclude list (the owner's yes; a planted error is reported).
  - Fixed, no product change and no suppression: the FPS histogram's numbers read through
    `required(re.search(...))`.
  - Checks: 110 passed on dummy (no test here draws frames); `nox -s static-analysis` clean.
- 2026-12-01, `tests/transitions` 2 -> 0, with the warning guard on
  (`tests/transitions/conftest.py`; nothing to declare, and a planted undeclared warning failed,
  so it runs) and off ty's exclude list (the owner's yes; a planted error is reported).
  - Fixed, no product change and no suppression: the recording surface's `blit` matches
    pygame's signature (`pygame.typing`'s `Point` and `RectLike`) under `@override`; the recorded
    area read as a `Rect` through `required()`.
  - Checks: 41 passed on dummy (no test here draws frames); `nox -s static-analysis` clean.
- 2026-12-01, `tests/api` 1 -> 0, with the warning guard on (`tests/api/conftest.py`) and off
  ty's exclude list (the owner's yes; a planted error is reported).
  - Fixed, no product change: the resize test checks `Image.Resampling.NEAREST`, as the client
    passes, in place of the old alias behind a suppression.
  - The guard: 52 tests declare the client's refusals and failures, refused sprite requests and
    AI provider errors (per case where the records differ; never a temporary path).
  - Checks: 194 passed on dummy, twice (no test here draws frames); `nox -s static-analysis`
    clean.
- 2026-12-01, `tests/physics` 1 -> 0, with the warning guard on (`tests/physics/conftest.py`;
  nothing to declare, and a planted undeclared warning failed, so it runs) and off ty's exclude
  list (the owner's yes; a planted error is reported).
  - Fixed, no product change and no suppression: the platformer's acceleration read with
    `required()`.
  - Checks: 48 passed on dummy (no test here draws frames); `nox -s static-analysis` clean.
- 2026-12-02, `tests/timing` 1 -> 0, with the warning guard on (`tests/timing/conftest.py`;
  nothing to declare, and a planted undeclared warning failed, so it runs) and off ty's exclude
  list (the owner's yes; a planted error is reported).
  - The owner's answers: `PygameTimer` takes `get_ticks` and `delay` as `FastTimer` takes its
    counter and sleep, in place of a test replacing its private `_pg`. Injecting surfaced a door
    bypass `_pg` had hidden (the doors scan failed on `pygame.time.get_ticks` in `timing.py`), so
    the defaults are new `clock.raw_ticks_milliseconds()`/`raw_delay()` in the time door; a
    planted read elsewhere fails the gate. `plans/future-work.md`'s "pygame's clock through the
    door too" is rewritten: `PygameTimer` done, `SceneManager`'s pacing `Clock` still outside.
  - Checks: 139 passed on dummy (no test here draws frames); timing, engine, clock, doors and
    process-state tests (927) passed; `timing.py` and `clock.py` at 100%; `nox -s
    static-analysis` clean.
- 2026-12-03, `tests/tools` 1 -> 0, with the warning guard on (`tests/tools/conftest.py`; nothing
  to declare, and a planted undeclared warning failed, so it runs) and off ty's exclude list (the
  owner's yes; a planted error is reported). With it, every folder of `tests/` is under ty
  (checked across all of `tests/`); the members' test folders (`src/*/*/tests`) are still excluded.
  - The owner's answer: a test half passing `None` (Python's own `AttributeError`, no charmap code)
    removed; the empty-string half kept and renamed. `charmap.py` stays at 100%.
  - Also, from the whole-suite run after `tests/timing`: the orphan reproducer test's 5-second
    give-up lost a race under load ~107; it now gives up once its stand-in's child exists
    (bugs/2026-11-29-process-stop-tests-failed-once-under-heavy-load.md, its recurrence).
  - Checks: 124 passed on dummy (no test here draws frames); `nox -s static-analysis` clean.
- 2026-12-03, this branch's member test folders, each at 0 with the warning guard on, re-included,
  and `[tool.ty.src]` tidied (the owner's yes): `src/demos/mascot-demo-art/tests` (20 -> 0),
  `src/demos/mascot-demo/tests` (26), `src/games/drawing-fire/tests` (1),
  `src/games/paddleslap/tests` (2), `src/games/mr-muncher/tests` (4), `src/demos/dt-demo/tests`
  (0). The owner scoped it to the members this branch changes; the zombies game, Brave Adventurer,
  Clockwork Keep and the joystick and sound-board demos stay excluded, by name.
  - Fixed, no product change and no suppression: pose refusals through `Pose.model_validate`;
    whole-pixel `pygame.Rect`s for ranges; typed pieces and `WanderBehavior` narrowing; a real
    PaddleSlap `Game` and real Mr. Muncher level settings in place of stand-ins.
  - The guard: Mr. Muncher's ~35 "plays without its projector" warnings came from its scene
    fixtures having no live voice pool (probed: `ValueError`, 0 live channels), unlike a real run;
    both fixtures give the scene one live voice now, the projector fixture no longer starts a
    second projector, and only the no-free-voice test declares the warning.
  - Tidy: all of `tests/` is one `"tests"` include (its 33 entries, `tests/*` and 34 exceptions
    gone); `src/apps` (only Bitmappy, already checked) needs no lines; exclude names the five
    members left. Planted errors: reported in each of the six and under `tests/`, not in the
    zombies tests.
  - Checks: each folder on dummy and cocoa; `nox -s static-analysis` clean.
  - Follow-up: `tests/test_workspace_config.py` pinned the old layer globs in ty's exclude (for
    pre-flight C12's mocker.patch reason, gone); restated as "a member's tests are checked as
    `tests/` is", plus a new check that exclude names only member test folders (nothing stale).

### Brave Adventurer and Clockwork Keep tests leave ty's exclude list (the owner's yes, 2026-12-19)

  - Findings: Brave Adventurer 24, Clockwork Keep 8, all fixed in the tests with no suppression:
    `required(...)` for optional values (display surface, frame, rumble, filter, tremolo, engine),
    `isinstance` narrowing of the manager's active scene, real `GroundSegment`s and a real
    `Tinker` in place of `SimpleNamespace` stand-ins, a face-name helper over the engine's font
    wrapper, and the abstract-class test checking `inspect.isabstract(LevelManager)` and its exact
    `__abstractmethods__` instead of building it (the owner: no suppression, no helper).
  - Every fixture in both folders, and every test parameter that receives one, is typed, so a
    wrong argument through a fixture fails the gate (planted through `clockwork_scene`,
    `brave_scene` and `real_scene`).
  - `sound-board-demo/tests` (0 findings) left the list too (the owner's yes, 2026-12-19).
  - ty's exclude names the two members left: `zombies-aint-my-neighbors/tests` (32 findings)
    and `joystick-demo/tests` (4).
