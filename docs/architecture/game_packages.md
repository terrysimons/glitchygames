# Games as Their Own Packages

A GlitchyGames game, demo or app lives in its own package beside the engine: a
[uv workspace](https://docs.astral.sh/uv/concepts/projects/workspaces/) member under `src/`,
depending on `glitchygames` like any third-party game would. This page explains what a member
is, how to work with one, and how to add one. The why is in the plan,
`plans/2026-10-24-workspace-packages.md`; how the games got here is under "History" below.

## The layout

Four layers, all under `src/`:

```
src/
  glitchygames/        the engine (distribution glitchygames); it has no examples package:
                       every game and demo is a member, and its resources/ holds only what the
                       engine itself ships
  games/<game>/        one member per game: every game (mr-muncher, clockwork-keep,
                       brave-adventurer, paddleslap, drawing-fire,
                       zombies-aint-my-neighbors)
  demos/<demo>/        one member per demo (dt-demo, joystick-demo, mascot-demo,
                       sound-board-demo, text-input-demo): a small
                       program that shows one engine feature (console scripts `dt-demo`,
                       `joystick-demo`, `mascot-demo`, `sound-board-demo`, `text-input-demo`; no browser
                       build); and mascot-demo-art, the code that draws the Mascot Demo's owls and
                       its tools (no console script: they run as `python -m mascot_demo_art.<tool>`,
                       since a member's console script is a game the engine's tools start)
  apps/<app>/          one member per application (Bitmappy)
tests/                 the engine's own tests
scripts/               tools
```

Nothing at the repository root is importable as one of our packages. Tests and tools run from
the root import the installed engine and members (`uv sync` installs them editable, nox
non-editable), and `tests/test_suite_collection.py` checks that `import glitchygames` resolves to
the installed package. Coverage maps the installed copies back to `src/`
(`[tool.coverage.paths]`), so its report names the files in the repository.

### Two meanings of "demo"

- A **demo** (a demos-layer member): a program under `src/demos/<demo>/`, run with its console
  script or `python -m <package>`. It is code.
- A **bundled demo recording**: `<package>/demos/<name>.jsonl.gz`, package data inside a game,
  demo or app (PaddleSlap's `rally.jsonl.gz`, the Timing demo's `timing.jsonl.gz`; every Arcade
  tile has one), replayed by that member's console script. It is data, and
  `glitchygames.bundled_demos` finds it (see "Bundled demos" below).

!!! note "A `demos` directory is not a demos-layer member"
    A `demos` directory inside a package is never a demos-layer member. Demos-layer members
    ship such recordings as their own package data too (`dt_demo/demos/timing.jsonl.gz`,
    `joystick_demo/demos/pad.jsonl.gz`, `text_input_demo/demos/typing.jsonl.gz`).

## What a member is

A member is a directory under its layer, named after its distribution (with hyphens), holding:

```
src/<layer>/<member>/
  pyproject.toml       its metadata (below)
  README.md            one paragraph: what it is, how to play and test it
  src/<package>/       its import package (underscores: a hyphen cannot be imported), never at
                       the member's root, so nothing in the member directory can be imported by
                       accident in place of the installed package
  tests/               its tests (no __init__.py); a game's golden replay is in
                       tests/fixtures/replays/golden.jsonl.gz (a member with several games
                       names each: golden-classic.jsonl.gz, golden-papyrus.jsonl.gz)
```

Its `pyproject.toml` follows Mr. Muncher's (`src/games/mr-muncher/pyproject.toml`):

```toml
[project]
name = "<distribution>"
version = "1.0.0"
description = "<one line>"
requires-python = ">=3.14,<4.0"
# What it imports (decision 10: a member declares every distribution it imports)
dependencies = ["glitchygames>=1.0.0", "pygame-ce"]

[project.scripts]
<console-script> = "<package>:main"

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["src/<package>"]

[tool.uv.sources]
glitchygames = { workspace = true }
```

A member declares every distribution its code imports, and the engine with a version floor
(`tests/test_workspace_config.py`: `test_every_member_declares_what_it_imports`,
`test_every_member_depends_on_the_engine_with_a_floor`): Mr. Muncher's list is
`["glitchygames>=1.0.0", "pydantic", "pygame-ce"]`. A member that reuses another member's code
depends on it too (`"<other>"` in `dependencies`, `<other> = { workspace = true }`). Files inside
the import package (a sprite TOML, a bundled demo) ship as package data: read them through the
module's own path (`Path(__file__).parent / 'sprites'`), never through the repository.

## Working with a member

From the repository root:

```bash
uv sync --all-extras --all-groups --all-packages   # the engine and every member, with the dev tools
uv run <console-script>                            # play it
uv run pytest --no-cov src/<layer>/<member>/tests  # its tests alone (no coverage gate on a subset)
uv run pytest                                      # everything: the engine's and every member's tests
```

!!! warning "Use the full sync"
    A plain `uv sync` keeps every member installed (each is in the root's `dev` dependency
    group, `tests/test_workspace_config.py::test_a_plain_uv_sync_keeps_every_member_installed`)
    but drops the dev tools (pytest among them): use the full command above. The 100% coverage
    gate covers the engine and every member together, so it is met only by the whole run.

Each layer is also an extra of the engine, naming that layer's members, so an installer picks
the engine alone or with them:

```bash
uv build --all-packages                                       # every wheel, into dist/
                                                              # (nox -s build-wheel does the same)
uv pip install --find-links dist glitchygames                 # the engine
uv pip install --find-links dist "glitchygames[games]"        # the engine and every game
uv pip install --find-links dist "glitchygames[demos,apps]"   # the engine, the demos and the apps
```

!!! warning "Not on PyPI yet"
    Neither `glitchygames` nor any member is published, so install from the built wheels as
    above: installing `glitchygames` by name from the index would fetch whatever package someone
    else published under that name.

`uv sync --extra games` does the same in the repository. A layer with no member yet is an empty
extra; `tests/test_workspace_config.py` keeps each extra equal to its layer's members
(`test_each_layer_is_an_extra_naming_exactly_its_members`). The `templates` extra
(cookiecutter) is separate: it is not a layer.

- **Recordings name games by logical names**: `<layer>.<module path inside the package>:<class>`
  (`games.mr_muncher.game:MrMuncherScene`). A recording therefore does not depend on where the
  code lives. The layers are data in the engine, `src/glitchygames/logical_names.py`:
  `MEMBER_LAYERS` (kept equal to the workspace by `tests/test_workspace_config.py`).
- **Golden replays** live with the member's tests; the golden plugin collects them from every
  member, so the engine's `uv run pytest` replays each one.
- **The browser build** ships a member's package as its own archive (`<package>.zip`) beside the
  engine's `glitchygames.zip` (`scripts/build_browser_bundle.py`, `GameSpecification.member_packages`).
  The archive of a member's first package also carries the member's package metadata (its
  `.dist-info`: name, version, console scripts), as its wheel would, so a game unpacked in the
  browser is found by its command as an installed one is (an inner game, such as Zombies Ain't My
  Neighbors' attract demo, finds the game it replays that way).
- **API reference**: `scripts/gen_ref_pages.py` writes a page per member package
  (`<package>/index.md`), listed in `zensical.yml` under "Games API Reference", "Demos API
  Reference" or "Apps API Reference" by its layer.
- **Wheels**: `nox -s build-wheel` builds the wheel of the engine and of every member
  (`uv build --all-packages`).

## Adding a member

A new game, demo or app starts as a member. The Sound Board demo (`src/demos/sound-board-demo/`,
added with the sound engine) is the newest and the smallest to copy; Mr. Muncher is the game to
copy. The workspace is the list of members in the root `pyproject.toml` (`[tool.uv.workspace]
members`): once a member is listed there, `tests/test_workspace_config.py` finds it and fails,
naming the file and key, for every tool's configuration below that leaves it out. The steps say
which entries no test checks.

### 1. Create the member

- `src/<layer>/<member>/pyproject.toml` (above), `README.md`, and `src/<package>/` whose
  `__init__.py` defines or re-exports `main` (and `__main__.py`, for `python -m <package>`).
- `tests/`, with no `__init__.py`, holding test files named for the member:
  `test_<distribution with - as _>.py` or `test_<distribution with - as _>_<subject>.py`
  (`tests/test_suite_collection.py::test_every_members_test_modules_are_named_for_it`). Every
  member has these subjects where they apply:
  - `_logical_names.py` (every member, required by the same test): its scene classes have the
    logical names its recordings will hold (`demos.sound_board_demo:Game`);
  - `_install_location.py`: the package imports from `<member>/src/`, or `site-packages` in a
    wheel install;
  - `_entry_points.py`: the console script and `python -m <package>` resolve to `main`;
  - `_package_data.py` and `_wheel.py`, for a member that ships data (a sprite library, a bundled
    demo): the data is inside the package, checked without building a wheel, and the wheel
    holds only the package and its data.
- pytest imports every test module by its path from the repository root, never by its bare file
  name (`--import-mode=importlib` in the root `pyproject.toml`), so two members may have test
  files or helpers of the same name (BUGS.md #224 item 31). To patch a test module's own names,
  use `__name__` (`mocker.patch(f'{__name__}.LOG')`). A helper module beside the tests is
  imported by that same path (`from src.apps.bitmappy.tests.film_strip_support import ...`),
  never by its bare name
  (`tests/test_suite_collection.py::test_no_member_test_imports_a_module_by_a_bare_name`). A
  member directory whose name holds a dash cannot be named in an `import` statement: give its
  tests their shared helpers as `conftest.py` fixtures (the simplest), or load one with
  `importlib.import_module('src.games.mr-muncher.tests.maze_support')`.
- A member may have a `tests/conftest.py` (Drawing Fire's drains the event queue). It is imported
  by its path too, so nothing may `import conftest` by name: look a conftest up as pytest
  registered it, by its path
  (`pytestconfig.pluginmanager.get_plugin(str(pytestconfig.rootpath / 'conftest.py'))`).

### 2. Register it in the root configuration

| File | What to add |
|---|---|
| `pyproject.toml` | `[tool.uv.workspace] members` (first: this is what makes it a member), `[tool.uv.sources]`, the `dev` dependency group, its layer's extra (`games`, `demos` or `apps` in `[project.optional-dependencies]`), pytest `testpaths` and `addopts` (`--cov=<package>`), coverage `source` and `[tool.coverage.paths]`, ruff `src`, `include` and `namespace-packages` (its tests), isort `known-first-party`, ty `environment.root` and `src.include`, deptry `package_module_name_map` (its distribution -> its import packages; not `known_first_party`, which would hide the extra's use). Not checked by a test: `[tool.glitchygames] games` (its console script, so `glitchygames verify` and `glitchygames measure` with no `--game` take its recordings; a golden or bundled demo no listed game claims fails `tests/test_our_measured_recordings.py`, a member with neither fails nothing), and, for a demo, deptry's `DEP002` list (nothing at the root imports a demo, so `nox -s lint-dependencies` reports its extra entry as unused) |
| `pyrightconfig.json` | `include`; its `src/` in the `extraPaths` of the `tests` environment and of every member's tests environment (each is a copy of `tests`'s); a tests environment for it (a copy of `tests`'s), before its own environment (`"extraPaths": ["src", "<member>/src"]`) |
| `noxfile.py` | `_CODE_DIRS`, `_SOURCE_PACKAGE_DIRS`, `_MEMBER_DISTRIBUTIONS` |
| `wily.cfg` | The `path` list |
| `zensical.yml` | The mkdocstrings `paths` (its `src/`; not checked by a test, but without it `nox -s lint-docs` fails to render its API page), and its API page under its layer's "API Reference" |
| `uv.lock` | Regenerate: `uv lock`, then read its diff: only the new member |

The per-layer entries need nothing: the ruff per-file ignores and ty's `src.exclude` name each
layer's tests by a glob (`src/demos/*/tests/**/*.py`). A game that is one module adds a per-file
ruff ignore (see "Special cases").

### 3. The tables written by hand

Some tests compare what they find with a list written out on purpose, because an expectation
derived from the thing it checks checks nothing. Every member:

- `src/glitchygames/logical_names.py`: its package in `MEMBER_LAYERS` (checked by
  `tests/test_workspace_config.py`); and the two tables in `tests/test_logical_names.py`.
- `tests/workspace_expectations.py`: its console script in `EXPECTED_ALL_CONSOLE_SCRIPTS`.
- `tests/replay/tools/test_settings.py`: its console script in `OUR_GAMES`.

A game also has a golden replay, recorded from a scripted session, and a golden trace:

- `tests/workspace_expectations.py`: `EXPECTED_GOLDENS` and `EXPECTED_GAME_CONSOLE_SCRIPTS` (and
  `EXPECTED_BUNDLED_DEMOS` for a bundled demo).
- `scripts/golden_inputs.py`: its golden input script (`<package>_script`) and controls tail
  (`<package>_controls`), each a callable taking no arguments that returns an `InputScript`,
  importing what it reads of its game inside the function. Any tool reaches them as
  `MODULE:NAME` from the repository root (`--input-script scripts.golden_inputs:<package>_script`,
  `--controls-tail scripts.golden_inputs:<package>_controls`).
- `scripts/record_golden_traces.py`: a `'<module>:<class>'` reference in `GAME_SCENES` (never a
  module-level import of a member: the subprocess import test fails on one), `GAME_MODULES`
  (whose value is the bare package name) and its input script's builder in `SCRIPT_BUILDERS`.
  It records on the engine's golden-trace harness (`glitchygames.replay.tools.golden_traces`).
- `scripts/record_scripted_session.py` records the golden replay on the engine's
  scripted-session recorder (`glitchygames.replay.tools.scripted_sessions`, the
  `record-session` tool): its controls tail in `CONTROLS_TAIL_BUILDERS`, and the game in
  `INPUT_ONLY_PLACEMENT_GAMES` or `POLLED_INPUT_GAMES` when its script needs it. It derives its
  fixture directories from `GAME_MODULES` and the workspace (`REPLAY_FIXTURE_DIRECTORIES`), and
  refuses a game no member holds; add its command to the docstring's list. Record with
  `SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy uv run python -m scripts.record_scripted_session --game <package> --frames N`.
- `tests/replay/golden_replay_controls.py`: its control tables (`GAMEPLAY_ACTION_MAPS`,
  `ENGINE_SCENE_CONTROLS`, `UNEXERCISED_CONTROLS`), and
  `tests/replay/test_record_scripted_session.py::test_a_member_games_fixture_is_directly_in_the_members_replay_fixtures`.

The recording tools themselves are the engine's, and a member has them without declaring
anything (`--record-golden-trace`, `--record-session`, `--verify`, `--measure`, ..., or
`glitchygames <tool>`: [Tools for any game](gameplay_replay.md#tools-for-any-game)).

Engine tests never borrow a member, by import or by path: `tests/test_suite_collection.py`
(`engine_test_imports_of_members`) fails on any root test that imports one. A test only the
member's code can answer goes in the member's tests; an engine test that needs a game uses a
stand-in (`tests/stand_in_harness_games.py`, `tests/stand_in_games.py`). The exemptions are
listed with their reasons (`MEMBER_IMPORT_EXEMPT_MODULES` and `MEMBER_IMPORT_EXEMPT_NAMES` in
`tests/test_suite_collection.py`; a stale one fails): the per-game control tables in
`tests/replay/golden_replay_controls.py`, and the per-game world rules
`tests/world/test_golden_traces.py` imports.

### 4. The browser build (games and apps)

In `scripts/build_browser_bundle.py`, a `GAMES` entry: its `module` and `scene_class`, its
`title`, and `member_packages` (a tuple, dependencies first: each ships as its own archive), and
a `TOUCH_LAYOUTS` entry for its touch controls. `tests/test_build_browser_bundle.py` pins which
games ship member packages. Demos have no browser build.

### What a game's page stores, and the "Clear saved data" button

A browser game keeps data only in IndexedDB, through Emscripten's IDBFS: `browser/boot.py` mounts
`~/.local/share` (saves: `glitchygames.state.open_saves`, one folder per game) and the engine's
cache root, `~/.cache/glitchygames` (compiled sounds, downloaded fonts and the font loader's
remembered choice, `fonts/font-consent.toml`), and `browser/browser_storage.py` writes each
change back (`FS.syncfs`). It stores nothing in `localStorage`, Cache Storage or a service
worker: the page only reads the docs site's color scheme from `localStorage`, which is the docs
site's, not ours. IDBFS names a database by its mounted folder, so every game served from one
site shares them (a player's saves for all games, and one font cache).

Every game's page (the shared template, `browser/index.html`) has a "Clear saved data" button in
the page's header beside the game's title, outside the canvas. It starts disabled and boot
enables it once the folders are mounted. Pressing it asks with `confirm()` (the text says saves
are deleted too, for every GlitchyGames game on the site, and that it cannot be undone); on Cancel
nothing happens. On OK `browser_storage.clear_stored_files` waits for any write-back in flight,
empties every mounted folder (never the folders themselves, and nothing outside them), writes
that back to IndexedDB, and reloads the page, so the game starts as a first visit: the font
prompt shows again. After the clearing no write-back starts, so a late save or the reload's own
page-hide flush cannot refill the stores. If a removal or the write-back fails, the page stays,
the status line says the data could not be cleared and the log has the cause. The databases are
emptied, not deleted: IDBFS keeps its connection open, so `indexedDB.deleteDatabase` would block
until the page unloads (from Emscripten's `libidbfs.js`; not measured in a page). In landscape on a touch device the header is hidden (the canvas fills the
screen); rotate to portrait to reach it.

### 5. The docs

- `docs/games/<game>.md` (a game) or a section of the page for the feature a demo shows (the
  Sound Board demo's is in [Sound](sound.md)), with an "Its package" line linking here; and its
  entry in `zensical.yml`'s `nav`.
- `README.md` and `CLAUDE.md`: where it lives and how to run it.

### 6. Verify

```bash
uv lock                                     # then read its diff: only the new member
uv sync --all-extras --all-groups --all-packages
uv run --extra dev nox -s format-code lint-code lint-dependencies
uv run nox -s static-analysis    # basedpyright (the gate's fixed heap) and ty
uv run pytest --dummy-only --no-cov -q src/<layer>/<member>/tests
# The configuration guards and the hand-written tables
uv run pytest --dummy-only --no-cov -q tests/test_suite_collection.py \
    tests/test_workspace_config.py tests/test_workspace_packages.py tests/test_logical_names.py \
    tests/replay/tools/test_settings.py tests/engine/test_every_game_powers_on.py
uv run pytest                               # the whole suite, both drivers, 100% coverage
uv build --package <distribution>           # the member builds on its own
uv run nox -s lint-docs                     # the docs build strictly
```

A game also checks its golden and its browser build (no `-k <package>` on the member's own
tests: a golden's id is `<console-script>/golden`, hyphenated, so it would be deselected):

```bash
uv run pytest --dummy-only --no-cov -q \
    tests/replay/test_golden_replays.py tests/world/test_golden_traces.py -k <package>
uv run <console-script> --verify            # its golden replay and bundled demos, replayed headless
uv run glitchygames unmeasured --game <console-script>   # what --measure would measure of it
uv run python -m scripts.build_browser_bundle <console-script> --output <scratch directory>
uv run nox -s browser -- <console-script>   # its browser bundle, served and opened
uv run nox -s browser-load-check -- --game <console-script>   # loads in headless Chrome, draws
```

The bundle built without serving must list `<package>.zip` in its `pyscript.toml`. The load
check (`scripts/check_browser_games_load.py`) builds the game's bundle, loads it in headless
Chrome as a player's first visit and fails unless it reaches its first frame with no page error;
it needs Chrome, and the bundle build needs the network once (below). A page loads nothing from
outside: PyScript is the bundle's own `pyscript/` folder and Pyodide, with the packages the games
load (numpy, pydantic and what it needs, micropip) is one `pyodide/` folder every game of a site
shares (`<site>/pyodide/`, published as `play/pyodide/`; each game's `pyscript.toml` names
`../pyodide/pyodide.mjs`), and tomlkit's wheel is in each game's `wheels/`, every file checked against a pinned SHA-256 (`scripts/browser_runtime_pins.py`,
the one file holding the pins; a file with other bytes stops the build). Pyodide is MPL-2.0 and
PyScript Apache-2.0; their licence texts ship with them (`pyscript/LICENSE` in each bundle,
`pyodide/LICENSE` in the shared folder). A bundle built alone (`nox -s browser -- <game>`) is
written the same way, as `<output>` with `pyodide/` beside it, and served from that parent. Chrome cannot reach `pyscript.net`, `cdn.jsdelivr.net`, `pypi.org` or
`files.pythonhosted.org` during the check, so a page that asks one for anything fails; the one
exception is a game that prompts for a font download (Brave Adventurer's Tiny5): the check
answers Download, and that font comes from `cdn.jsdelivr.net`.
The shared folder is 18 MB, so a site is 55 MB (measured 2026-12-28: Paddle Slap 5.1 MB,
Bitmappy 6.9 MB, each game about that; a copy per game would have made it 161 MB) and a player
downloads Pyodide once for all the games.
The build fetches the files once into `~/.cache/glitchygames-pyodide-build` (`pyscript/`,
`pyodide-packages/`, `download-client-wheels/`); CircleCI caches those folders, keyed on the
checksum of `scripts/browser_runtime_pins.py` (and `uv.lock` for the wheels), so a pin change
refetches and nothing else does (`restore-browser-build-caches` in `.circleci/continue_config.yml`).
CircleCI runs it over every game in two places, with one definition (the `linux-browsers`
executor and the `check-browser-games-load` command in `.circleci/continue_config.yml`):
deploy-docs, before it publishes from main, and `browser-load-check`, in a branch's pipeline
whose change touches what a bundle or the check is built from
(`scripts/ci_change_scope.py`'s `BROWSER_PATH_PATTERNS`: the engine, the games' and apps'
members, `browser/`, the pygame-ce submodule, the lock and project settings, the bundle and
check scripts, the noxfile and the CI configuration). The owner asked for the second on
2026-12-19, so a game that stops loading fails its pull request rather than the deploy after
the merge. Three things a new game must get right for it:

- Its member lives under `src/games/` or `src/apps/`, or the branch check would not see it
  change: `tests/test_ci_change_scope.py` fails until `BROWSER_PATH_PATTERNS` names its place.

- A face the bundle does not hold is downloaded on a first visit, after the font loader's
  prompt: name that prompt in the game's `first_visit_loader_screens`
  (`scripts/build_browser_bundle.py` `GAMES`, as Brave Adventurer's `('download_answer',)`), or
  the check fails it.
- Any log line at ERROR level fails the check, even for an error the game handled: log a
  recovered problem at WARNING.

### 7. Commit

Stage the whole member and its registration (`git add -A src tests scripts docs`) and commit.
No commit hook measures the recordings any more (the owner stopped committing replay-ledger rows,
2026-11-22); `nox -s measure-staged` (`scripts/measure_staged_replays.py`) measures them by hand,
if wanted, and uploads the rows to the performance store (nothing is staged; see
[how a machine gets onto the page](../quality/performance.md)).

## Special cases

- **Several games in one project** (Brave Adventurer and its Egyptian edition, Papyrus): one
  member, built and published together, with layered import packages in its own src layout
  (`src/games/brave-adventurer/src/`): the primitives both games share
  (`brave_adventurer_core`), each game on top of them (`brave_adventurer`,
  `brave_adventurer_papyrus`), and a launcher (`brave_adventurer_modes`) as the member's one
  console script. The launcher starts the game a recording's header names, so the golden-replay
  plugin's one console script per member replays every game's golden; the goldens are named
  apart (`golden-<game>.jsonl.gz`). A member that keeps several console scripts instead has each
  recording replayed through the one whose entry point's module holds the game its header names
  (`src/glitchygames/replay/tools/children.py`, `recorded_games_console_script`).
  `scripts/record_scripted_session.py` names each such game's golden (`GOLDEN_FIXTURE_NAMES`)
  and keys its console scripts by game (`GAME_CONSOLE_SCRIPTS`), as
  `tests/replay/test_golden_replays.py` keys each golden's controls: one script can replay
  several games' goldens. Share only by mechanical moves: recordings and golden traces
  name sprites by class name and creation order, so a class may change module but not name, and
  nothing may be created in a different order. Its browser bundle lists every archive a game
  needs, the shared ones first.
- **A game that is one module** (PaddleSlap; the Sound Board demo is one too): its recordings
  name `games.paddleslap:Game`, so `Game` stays defined in the package itself
  (`src/games/paddleslap/src/paddleslap/__init__.py`), not in a `game.py` it re-exports: a
  re-export does not change the class's `__module__`, and the logical name would become
  `games.paddleslap.game:Game`. Ruff's `non-empty-init-module` (RUF067) is ignored for that
  `__init__.py` in the root `pyproject.toml`, with the reason. A package's `__init__` never runs
  as `__main__`, so its `if __name__ == '__main__'` is in `__main__.py` (`python -m paddleslap`).
- **Bundled demos** ship inside the package as package data, `<package>/demos/<name>.jsonl.gz`
  (PaddleSlap's `paddleslap/demos/rally.jsonl.gz`, read through `Path(__file__).parent`). The
  engine finds them in the installed packages: `glitchygames.bundled_demos.bundled_demos()`
  (`find_spec` over the packages its caller names, with no default; bookmarked copies left out)
  returns `BundledDemo` records
  (console script, installed path, install name). It is the one lookup: the replay plugin's
  `bundled_demo_paths` (which raises for a demo no console script replays) and
  `glitchygames.replay.tools.recordings.game_recordings` (a game's own demos, which `--verify`
  and `--measure` take) both call it. Development installs
  are editable (`uv sync`, and the `replay-metrics` nox session's `uv run --all-packages`), so
  the demos are found in the repository and the ledger names them by repository path; under a
  built install (`site-packages`, as nox's test sessions install on purpose) a recording outside
  the repository is named by its install name
  (`glitchygames.replay.tools.measure.recording_ledger_name`).
  A bundled demo is paired with the console script whose entry point is in the demo's own
  package, so a member with several import packages keeps its demos in the package its console
  script starts (Brave Adventurer's `classic` and `papyrus` are in the launcher's
  `brave_adventurer_modes/demos/`). A new member's demo is a recipe in
  `scripts/record_bundled_demos.py` (`DEMO_RECIPES`: scene, input script, frame count, package,
  name and the session's options; `uv run python -m scripts.record_bundled_demos --demo KEY`)
  and an entry in `tests/workspace_expectations.py` `EXPECTED_BUNDLED_DEMOS`; it is recorded
  without a controls tail, must end with nothing held (the Arcade loops it) and stay within
  `MAXIMUM_DEMO_BYTES` (256 KB), both checked by `tests/replay/test_bundled_demos.py`.
- **Engine-private names**: a member uses only the engine's public API. Where a member needs
  something the engine keeps private, give the engine a public read-only API first: PaddleSlap
  reads its ball's path through `BallSprite.trajectory` and `record_trajectory_point`.
- **A known exemption, member tests**: a member's tests may use the engine's test seams (for
  example `SceneManager._reset` and `FontManager._font_cache`, which reset engine state between
  tests); the member's code may not. A public testing helper for them is a follow-up
  (`plans/future-features.md`, item #56).

## Pitfalls

- A plain `uv sync` drops the dev tools (pytest among them): use
  `uv sync --all-extras --all-groups --all-packages`.
- A member-only test run fails the coverage gate: add `--no-cov`, and let the whole run check
  coverage.
- A member's console script resolves through its installed distribution: the golden plugin
  cannot find it unless `--all-packages` installed the member.
- A directory left on disk by a removed or renamed package (its git-ignored `__pycache__`) is
  importable as a namespace package and can shadow the member: delete it.

## History: the moves out of the engine

Every game and demo began in the engine's examples package, and Bitmappy in the engine itself;
all moved into members by 2026-10-26 (Part 3). The plans record each move step by step
(`plans/2026-10-24-workspace-packages.md` and its parts; Mr. Muncher's, the first, is
`plans/2026-10-24-workspace-packages-1-foundation.md`, Task 9). What still matters:

Logical names
:   A game moved from the examples package kept its logical name, so no
    recording changed. Bitmappy, which was not in a layer, did not: its scene's logical name was
    its module path (glitchygames.bitmappy.editor:BitmapEditorScene) and is now
    `apps.bitmappy.editor:BitmapEditorScene`. A plain replay refuses a recording made before the
    move, naming the remedy, and `--replay-trace OLD --rebaseline NEW --headless` converts it (a
    rebaseline compares the game and each scene by qualified name alone and writes the current
    logical names: [gameplay replay](gameplay_replay.md)).

Moved recordings keep their history
:   The root `pyproject.toml`'s
    `[tool.glitchygames.recording-renames]` maps each moved recording's old path to its new one,
    so its run-ledger rows stay connected (each moved member's `_recording_history.py` test
    checks its lines). Each lookup is one step: a recording moved twice needs a line from each of
    its old paths.

Old checkouts
:   A checkout from before the moves can hold ignored leftovers (their
    `__pycache__`) in the old places, src/glitchygames/examples, src/glitchygames/bitmappy and
    tests/examples, which resolve as namespace packages in an editable install. The moved
    members' `test_the_old_example_module_is_gone` (PaddleSlap's and the demos'), Bitmappy's
    `test_the_old_engine_package_is_gone` and the engine's
    `test_the_engines_examples_directory_is_gone` fail on them, naming the leftover; the remedy is
    `rm -rf src/glitchygames/examples src/glitchygames/bitmappy tests/examples`.
