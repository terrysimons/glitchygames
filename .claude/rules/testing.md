---
paths:
  - "tests/**"
  - "src/**/tests/**"
  - "src/**/sprites/**"
  - "scripts/*.toml"
---

# Testing (the test harness's rules)

Claude Code loads this rule when it reads or edits a test (the `paths` above), so `CLAUDE.md`
stays within its size limit (`tests/test_claude_md.py`). It is the home for test-harness rules
that `CLAUDE.md`'s Testing Guidelines have no room for. It also loads for sprite files and the
sprite engine (`src/**/sprites/**`, `scripts/*.toml`), for its section on pixel fingerprints.

## The fixed-image check

`GLITCHYGAMES_CHECK_FIXED_IMAGES=1` (set by `tests/harness.py`; read at each use, never at import)
makes a sprite that declares `IMAGE_IS_FIXED = True` hash its image on first use and compare on each
later one: a draw into it raises `FixedImageChangedError`. A player's run leaves it unset
(docs/glitchygames/sprites/index.md).

## No module first imported under a faked `sys.platform`

A module that reads `sys.platform` as it loads is built for the faked platform when a test first
imports it while the platform is patched, and stays that way for every later test on the worker
(filelock on Windows: bugs/2026-12-12-filelock-first-imported-under-a-faked-platform.md). The
harness fails such a test (`tests/platform_patched_imports_guard.py`), from its setup's start to
its teardown's end. The string form `mocker.patch('package.attribute')` imports `package`, so it
counts. The ways out, as the failure message says:

- Import the module before patching the platform.
- When the test means the module must not be needed (the browser lacks it), make it unimportable:
  `mocker.patch.dict(sys.modules, {'name': None})`, which raises `ImportError` with no import.
- A stand-in the test builds and removes itself (a package in `tmp_path`): name it with
  `@pytest.mark.stand_in_modules('name')`. It and its submodules must then be gone from
  `sys.modules` after teardown, and a name never imported under a faked platform is a stale mark.

The guard fires only where the module is not yet loaded (a test alone, or first on a worker), so
check a platform-faking test alone: `uv run pytest -n 0 --dummy-only --no-cov path::test`.

## Live frames take a fixed frame time

The harness pins the live frame-time door (`LiveSources.frame_seconds`) to `FRAME_SECONDS`
(1/60 s) for every test, from its setup's start to its teardown's end (`tests/live_frame_time.py`):
every live loop a test runs in process (`start()`, `begin_frames`/`run_frame_step`,
`GameHost.run_async`, the playback tests' `step_finishing`) takes it, so a slow frame on a busy
machine draws what a quick one does (bugs/2026-12-13-live-test-frames-run-on-measured-frame-time.md).
A replay's frames still take the recording's dt, and a test's own pin goes over the harness's.

- A test about real frame timing marks itself `@pytest.mark.measured_frame_time(reason=...)`:
  its live frames take their measurement. One that also draws (`draws_frames`) must be marked
  `frames_vary(reason=...)`, or the harness fails it at setup; so must a reason be given.
- A test that needs other live frame times pins the door itself
  (`mocker.patch.object(LiveSources, 'frame_seconds', ...)`, or `step_finishing`'s
  `live_frame_seconds=`); it needs no pin for `FRAME_SECONDS`. Pin it only in function scope:
  the harness puts its own door back after each test, so a module- or session-scoped fixture's
  pin would be dropped after its first test, and the harness fails the test that leaves one.
- Not covered: a game a test runs in a child process measures its own frames.

## Unhandled events raise

The harness runs every game a test starts with `--no-unhandled-events`
(`tests/unhandled_events_raise.py`), from the test's setup's start to its teardown's end: an event
no handler took raises `UnhandledEventError`, as it never does for a player (the flag is off by
default). It covers every engine in the test's process, and the child of a headless replay
(`children.HEADLESS_REPLAY_OPTIONS`) or of `record_stand_in_game`.

A game a test starts in a child process any other way must run with it too, and a guard checks:
each Python child writes down the option its games run with (`tests/child_games_raise.py`,
`tests/child_game_watch/sitecustomize.py`), and a test whose child game ran without it fails,
however the game was started.

- When a test raises it, the scene handles the event, declares that it ignores it (a no-op
  handler saying why), or has a bug. Never opt the test out to get past it.
- A test about a run without the flag says so:
  `@pytest.mark.unhandled_events_allowed(reason=...)`. The reason is required.
- Options a test hands to a scene itself are its own: the harness leaves them alone.
- For a child game, give a real game's command `--no-unhandled-events`; a stand-in's scene class
  gets `UNHANDLED_EVENTS_RAISE_SOURCE` (`tests/stand_in_games.py`; `write_stand_in_game` has it),
  so a replay tool's command line under test stays the one a user types.
- Not seen by the guard: a child started without this process's `PYTHONPATH`, with `-E`, `-I` or
  `-S`, or with another `sitecustomize` earlier on its path (one later on it still runs); a browser
  page or a frozen app.
- A wider fixture's child game is the fixture's: only a marker on its module or class excuses it
  (`pytestmark`), never the test that asks for it first. A package or session fixture can't be
  excused.

## The suite logs at WARNING

pyproject.toml's addopts run live logging at `--log-cli-level=WARNING`, locally as in CI and the
shuffled pre-push run. pytest lowers the root logger to that level, so at DEBUG every engine debug
call in every test built a record nobody read (about a fifth of a frame-heavy test's time). A
failing test's captured logs show WARNING and above. For more, ask for it on one run:
`uv run pytest -n 0 --log-cli-level=DEBUG path::test`, or `PYTEST_LOG_CLI_LEVEL=DEBUG nox -s test`.
A test about a record below WARNING captures at its own level with
`caplog.at_level(logging.DEBUG, logger=...)` (or `caplog.set_level` for the whole test) and checks
each record's level, so it holds at any run level (`tests/test_ci_config.py` checks the default).
A test asserting a message absent (`not in caplog.text`, `caplog.records == []`) must name its
level that way even for a WARNING message: below the run's level no record is made and the check
passes whatever happens. `tests/test_caplog_level_source_guard.py` fails one that doesn't; it
cannot tell whether the level named is low enough for the message, so name the message's own.
A helper of the same file given caplog counts as setting the level if it sets one anywhere: the
guard accepts it even when it sets it only on some paths, on another logger, or around its own
block rather than the test's act (and any function sharing its name). Such a helper must set the
message's level around the act whose records the test checks.

## Seeded tests take their seeds from the helper

A test that draws from a seed runs a fresh one every run, then every seed that once failed it, and
a failure names its seed and where to save it: `src/glitchygames/testing/regressed_seeds.py`
(`seed_cases`, `resolve_seed`, `SeedFixtures` for seeds kept in JSON files; the root conftest
loads its report hook). Never draw a seed by hand (`random.SystemRandom`, `secrets`, `os.urandom`,
an unseeded `Random()`): in a driver comparison each run would play another game, and a drawing
test's module that does fails `tests/test_unseeded_randomness_guard.py`
(bugs/2026-12-16-driver-comparison-compared-two-different-games.md). Save a failing seed where
the report says (the console and the JUnit failure); a saved seed keeps its game. A comparison's
summary names its fresh seed key and the command replaying each differing test's game.

## Input goes through the engine's proxy

A test's mouse, keyboard, controller and joystick input is posted with
`glitchygames.recording.post_input_event` and delivered by the engine's own frame
(`GameEngine.process_events`, through `HeldPresses` in `glitchygames/scenes/scene.py`), as a
player's is (the owner, 2026-12-17). Never `pygame.event.post`, which skips the proxy: a recording
does not keep the event as input and an inner game's private queue never sees it. Never call an
`on_*_event` handler yourself to stand for a press: the press never reaches the dispatch it is
meant to test.

- Bitmappy: drive the real editor with `src/apps/bitmappy/tests/running_editor_support.py`
  (`running_editor_with_posted_input`, `running_editor_with_devices` for stand-in pads and
  sticks; `click`, `mouse_down`, `move_mouse`, `press_key`, `controller_press`, `drop_file_at`).
  Arrange state the player cannot reach directly on the running editor's own objects, then post
  the input; observe with `mocker.spy` (its `spy_return` for a handler's answer) or on the screen.
- UI widgets: put them on a running stage with `tests/ui/running_widgets_support.py`
  (`running_widgets`; make each widget with `groups=stage.groups`, then `stage.place`; `click`,
  `mouse_down`, `move_mouse`, `turn_wheel`, `type_key`, `type_text`, `screen_rgb`). A dialog
  scene runs over the stage with `stage.open_scene`; stand-in pads come with
  `running_widgets(stand_in_devices=...)` and `controller_press`. Polled modifiers do not follow
  posted keys: `hold_modifiers` patches the hardware read. It and the
  editor's helper both stand on `tests/running_game_support.py` (`RunningGame`, `run_frame`).
- `tests/test_tests_post_input_through_the_engine.py` fails any use of `pygame.event.post` under
  a `tests/` folder (a call, a variable or callable bound to it, `getattr`, chains of `getattr`
  included), and any `recording.post_event` of a player's input, outside its
  `ALLOWED_DIRECT_POSTS`, which may only shrink. A test of the engine's event path that needs an
  event in pygame's own queue is listed there with its reason. The scan is static: a poster
  reached only at run time (`vars(...)`, `__dict__`, `import_module`, a computed name) escapes it.
- A test of a handler's own contract in a state the engine never delivers (a press outside a
  sprite's bounds) may still call it, and says why in its docstring. The same guard fails any
  other test that calls a mouse, keyboard, controller, joystick or drop handler (by name, or by
  a name computed for `getattr`: a loop, a parametrize value, an f-string, a helper's
  argument; a name it cannot read counts when the fetch is called, unless the owner is a chain
  of attributes from an imported module or what `importlib.import_module` returns; the
  guard's docstring lists the forms it misses): the ones that
  may are in its `ALLOWED_HANDLER_CALLS`, each with its reason, and the list only shrinks
  (`ALLOWED_HANDLER_CALLS_BY_FILE` counts the files still to move).
- A drop carries no position: `drop_file_at` posts a motion to the position and the drop in one
  frame, then a motion back, so it needs an editor whose snapshots follow the posted input.
- `RunningGame.run_frame` (the editor's and the stage's too) fails a frame whose posted input
  the engine did not deliver (`UndeliveredInputError`). It watches the engine's
  `deliver_pygame_event`, the device dispatch's answers during it (`InputDevices.dispatches`)
  and `process_events`' discards, for the frame only, and calls straight through. An event
  counts as delivered only if the device dispatch lets it through: one on a layer or device the
  game does not see (a mapped pad's joystick-layer copy in auto mode, an unplugged pad) fails as
  dropped. A discard or a drop fails too, but for the release of a wheel notch whose press the
  same editor posted, and the ones a call declares with its reason
  (`expected_discards=ExpectedDiscards(events=..., reason=...)`). Make a pad's button with
  `pad_button`, which picks the layer the engine's own rule (`dispatched_layer`) dispatches for
  the run's input mode, and refuses a pad the mode hides. So a test whose
  input never arrives fails, even if it only asserts that nothing happened. Such a test also
  checks first that its input had its effect: a positive precondition.
- `RunningEditor.mouse_position` is where the frame shows the pointer. Only a motion moves it,
  as only a motion moves SDL's polled position; a button's `pos` does not. `run_frame` fails if
  it and the posted input disagree.

## Sprite files have pixel fingerprints

Every frame of every tracked sprite file has a fingerprint (size and a digest of the RGBA pixels
the sprite draws for it: its `image` with that frame shown) in
`tests/fixtures/sprite_pixel_fingerprints.toml`, checked by
`tests/test_repository_sprite_pixel_fingerprints.py`. A sprite file you add, remove or change, or
an engine change to the surface a sprite draws (`AnimatedSprite._create_optimized_surface`), fails
it, naming the file, animation and frame. Re-take them only for an intended change, as a golden is
re-recorded, and review the diff: `uv run python -m scripts.record_sprite_fingerprints` (add a new
sprite file to git first). A tomlkit upgrade that changes its layout fails the writer-text test
with no art change: re-take then too. Never re-take them to make an unintended change pass.
Details: docs/architecture/playback/testing.md.

## A world sprite is placed by `world_x`/`world_y`, never by its rect

The engine rebuilds a world sprite's `rect` from its `world_x`/`world_y` before every render, so a
test that writes the rect places nothing the sprite moves from (the multi-ball tests started
every ball at its serve position that way:
bugs/2026-12-28-multi-ball-tests-wrote-the-rect-of-world-balls.md).
`tests/test_world_sprite_rect_writes_guard.py` fails any write to the rect of a world sprite under
a `tests/` folder (found from the source; its docstring lists what it misses).
Place a ball with `tests/game_objects/ball_helpers.py` (`place_ball`, `place_ball_image_center`,
`place_ball_center`, `separate_balls`) and read where it is drawn with `drawn_position`. A test
about a stale rect leaves the rect alone and asserts that it is stale; one about a missing rect
uses `mocker.patch.object`.
