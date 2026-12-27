# How We Test Playback

Each tier checks something the others cannot see. The cheapest checks run on every test run;
the real games' replays run as test items too, in child processes, so the engine is exercised the
way a player's run exercises it.

```mermaid
flowchart TD
    subgraph suite ["Every test run (pytest / nox -s test)"]
        goldens["Golden replays<br/>each fixture is a test item"]
        traces["Golden traces<br/>tests/world/test_golden_traces.py"]
        standins["Replay-tool tests<br/>on stand-in games"]
        doors["Doors guard<br/>tests/test_engine_doors.py"]
        memory["Memory guard<br/>(CI Linux only)"]
    end
    subgraph tools ["On demand"]
        verify["glitchygames verify"]
        measure["glitchygames measure<br/>(by hand: nox -s measure-staged)"]
        rebaseline["--rebaseline<br/>(after an intended change)"]
        audit["--audit<br/>(determinism)"]
    end
    goldens -. "same replay as" .-> verify
    measure -. "is a rebaseline per recording" .-> rebaseline
```

## Golden replays

**Intent:** every game still plays its scripted session exactly as recorded, and every control it
binds still works.

- Each `src/<layer>/<member>/tests/fixtures/replays/golden*.jsonl.gz` (the `golden-globs` setting
  in `pyproject.toml`) is collected as one test item by the replay plugin
  (`src/glitchygames/testing/replays.py`, registered through the engine's pytest11 entry point).
- The item replays the recording **headless** in a child process, through the game's console
  script entry point (`--replay-trace PATH --headless --log-level warning`). In this repository's
  suite the harness adds `--no-unhandled-events` (`tests/unhandled_events_raise.py`), so an event
  the game does not handle fails it too.
- It passes only if the child exits `SUCCESS`; otherwise it fails with the divergence report.
- `tests/replay/test_golden_replays.py` checks the fixtures themselves. Its controls rule is that
  every golden pauses and resumes, exercises every keyboard control the game binds, and ends with
  the game's own quit control (`test_every_golden_replay_exercises_every_control`), so a control
  that stops working makes its golden diverge.
- The goldens are recorded through the real engine by `scripts/record_scripted_session.py`, with
  `scripts/golden_inputs.py`.

```mermaid
flowchart LR
    item["pytest collects<br/>golden.jsonl.gz"] --> child["child process:<br/>console script entry point<br/>--replay-trace --headless"]
    child --> replay["ReplaySources: serve inputs,<br/>compare every frame"]
    replay -- "every frame matches" --> pass["exit SUCCESS: pass"]
    replay -- "a frame differs" --> fail["exit REPLAY_DIVERGED:<br/>fail with the report"]
```

## Golden traces

**Intent:** the games that existed before the world-space change still draw exactly what they drew
then (`tests/world/test_golden_traces.py`).

- The baselines in `tests/world/golden/` were recorded by `scripts/record_golden_traces.py` before
  the engine's world-space changes.
- Each test replays the same scripted run in-process, through the golden-trace harness
  (`src/glitchygames/replay/tools/golden_traces.py`), and compares every sprite's rect and
  visibility, frame by frame, and the draw order of the sprites visible in both runs, by the
  replay's own rule (`draw_order_difference` in `src/glitchygames/replay/driver.py`).
- `uv run python -m scripts.measure_golden_trace_draw_order [GAME_KEY ...]` measures that order
  without failing anything: per game, the frames whose draw order differs (with the pair), the
  frames whose whole group order differs (invisible sprites included) and the frames whose visible
  sprites differ. Run it before changing how sprites are ordered.
- A difference fails unless an `EXPECTED_DIFFERENCES` entry explains it, and an entry that
  explains nothing fails too, so the list cannot go stale.
- Later games are covered by their golden replays instead.

## Sprite pixel fingerprints

**Intent:** every sprite file still draws the pixels it drew when its fingerprints were taken.
Replays compare geometry and state, not pixels: a review once recolored one pixel of a shipped
sprite and every test and every recording passed (the owner, 2026-12-21).

- Every frame of every sprite file the repository tracks (the one discovery every repository
  sprite check uses, `repository_sprite_files`) has a fingerprint in
  `tests/fixtures/sprite_pixel_fingerprints.toml`: its size and the first 16 hex digits of the
  SHA-256 of the RGBA pixels the sprite draws for it. The file is loaded through
  `SpriteFactory.load_sprite` and each frame is shown in turn (`set_animation`, `set_frame`); the
  digest is of the sprite's `image` then, the surface the engine draws
  (`AnimatedSprite._create_optimized_surface`), not the loaded frame's
  (`src/glitchygames/testing/sprite_fingerprints.py`, whose load, frame walk and repository walk
  the hitbox baseline, `sprite_baseline`, shares). Pixels are read in RGBA order, so the
  display's pixel format does not matter; a pixel that draws nothing (alpha 0, or hidden by a
  colorkey) counts as (0, 0, 0, 0). A file the loader refuses is recorded with its refusal.
- `tests/test_repository_sprite_pixel_fingerprints.py` compares, one test per sprite file: a
  changed frame fails naming its file, animation and frame; a sprite file with no fingerprint and
  a fingerprint whose file is gone fail too; the recording must be exactly the writer's text.
  Nothing is drawn on the display, so the tests are not `draws_frames`. The whole check takes
  4 to 6 s on 6 workers and 8 to 9 s in one process (181 files, 8,372 frames; measured
  2026-12-21).
- After an intended art change, an added or removed sprite file (add it to git first: the
  discovery reads tracked files) or an engine change to the surface sprites draw, re-take them
  with `uv run python -m scripts.record_sprite_fingerprints`, which prints every difference from
  the recording it replaces, and review the diff as a golden's re-recording is reviewed.
- A tomlkit upgrade that changes how it lays out arrays or inline tables fails the writer-text
  test with no art change: the fix is a re-take (its diff then changes only layout).

## Replay-tool tests on stand-in games

**Intent:** the engine's replay machinery works for **any** game, not just ours. Every tool, every
refusal, every exit code.

- Engine tests never import a workspace member (`tests/test_workspace_config.py`,
  `tests/test_suite_collection.py`), so they record and replay small stand-in games
  (`tests/stand_in_games.py`, `tests/stand_in_harness_games.py`).
- The end-to-end proof is `tests/replay/tools/test_an_unseen_game.py`: a stand-in game in its
  own git repository, run through every tool on both front ends.
- **Uncapped recordings, unless pacing is the point.** Stand-in live recordings
  (`record_stand_in_game`, in a headless child) are uncapped by default (`UNPACED_TARGET_FPS` =
  `'0'`): their frames never wait, and the engine skips measuring the machine's sleep model, so a
  20-frame recording costs its child's start-up and no more. The same frames and sprites are
  recorded either way. A test that reads the recorded frame times (a watched replay presents
  frames by them) or the run's pacing (`processing_paced`, its live frame times) asks for
  `paced=True`, which paces at `STAND_IN_GAME_TARGET_FPS` = `'60'` as a player's run is; each such
  call says why. Replays of either are unpaced, as every replay is
  (`tests/stand_in_games.py`).
- **Shared recordings.** A recording that tests only read is made once per test module
  (`record_stand_in_game_once`), and each test is handed its own copy of the file.
- **Unpaced engine runs.** Engine tests that need no pacing run uncapped (`--target-fps 0`, for
  example `tests/engine/test_engine_event_system.py`), so they never wait for a frame deadline.

## Verify, measure and rebaseline

- **`glitchygames verify`** replays every golden and bundled demo headless, each in a child (the
  same replay as the plugin's), one line each, then a summary. A replay still running after
  `REPLAY_TIMEOUT_SECONDS` = 300 s is stopped (`src/glitchygames/replay/tools/verify.py`,
  `children.py`). It always uses each recording's own seed and refuses `--random-seed`.
- **`--rebaseline NEW`** replays OLD's inputs on the current code, runs on past differences, and
  writes NEW with a summary of what changed (`src/glitchygames/replay/rebaseline.py`). It is how a
  golden follows an intended change. NEW replaces OLD only as a deliberate, reviewed step.
- **`glitchygames measure`** rebaselines each recording headless into a temporary file, in a
  child, and turns the result into ledger rows (`src/glitchygames/replay/tools/measure.py`).
  - `nox -s measure-staged` (`scripts/measure_staged_replays.py`) runs it by hand whenever this
    machine has not measured the staged code tree. It was the `replay-metrics` pre-commit hook
    until the owner stopped committing replay-ledger rows (2026-11-22); it now uploads the rows
    to the performance store (S3) and stages nothing.

```mermaid
flowchart LR
    change["intended change<br/>to a game"] --> rb["--rebaseline OLD NEW<br/>(review the summary)"]
    rb --> replace["replace OLD with NEW<br/>(deliberate step)"]
    replace --> commit["git commit"]
    commit --> suite["test run: golden replays<br/>must match"]
```

Flags and exits: [Rebaselining](../gameplay_replay.md#rebaselining-rebaseline-new) and
[Tools for any game](../gameplay_replay.md#tools-for-any-game).

## The determinism audit

**Intent:** catch nondeterminism that slipped past the doors (`src/glitchygames/replay/audit.py`).

- `--replay-trace PATH --audit` runs the replay as **two fresh child processes**, headless, each
  with a different `PYTHONHASHSEED` (`AUDIT_HASH_SEEDS` = `'1'`, `'2'`) and a `--replay-digest`
  file: one SHA-256 per replayed frame.
- Fresh processes give fresh engine state, and different hash seeds expose set and dict ordering
  bugs.
- The audit fails if either run diverged from the recording, or if the two digest streams differ.
- It compares the sampled frame only (scene class, each sprite's rect, visibility and draw order),
  so nondeterminism that never moves, hides or reorders a sprite goes unnoticed.
- A child running longer than `AUDIT_REPLAY_TIMEOUT_SECONDS` = 3600 s is an `AuditRunError`.

```mermaid
flowchart LR
    audit["--audit"] --> a["child 1<br/>PYTHONHASHSEED=1<br/>--headless --replay-digest A"]
    audit --> b["child 2<br/>PYTHONHASHSEED=2<br/>--headless --replay-digest B"]
    a --> cmp{"both matched the recording<br/>and digests A == B?"}
    b --> cmp
    cmp -- yes --> ok["SUCCESS"]
    cmp -- no --> bad["AUDIT_NONDETERMINISTIC<br/>(first differing frame)"]
```

Flags: [The determinism audit](../gameplay_replay.md#the-determinism-audit-audit).

## The doors guard

**Intent:** nothing in the engine reads input or time from outside the doors, so a replay reaches
all of it (`tests/test_engine_doors.py`).

- The test parses every engine source file and follows imports and aliases of the watched modules
  (`time`, `datetime`, `pygame` and its event, key, mouse, time and joystick modules, ...;
  `WATCHED_DOOR_MODULES`).
- It fails on any direct read outside `ALLOWED_BYPASSES` and `ALLOWED_FUNCTION_BYPASSES`, each of
  which names its reason.
- The allowed paths are those `src/glitchygames/clock.py` names: `measured_seconds()`, pacing, the
  performance statistics, the audio-glitch probe and the recording's own start stamp.

## The memory guard

**Intent:** a test that runs CI's 2 GB Linux container out of memory stops the run and names the
test, instead of the kernel killing the job silently (`tests/memory_guard.py`;
`tests/test_memory_guard.py`).

- It is on only when `GLITCHYGAMES_TEST_RSS_LIMIT_MB` is set; CircleCI's Linux and Raspberry Pi
  jobs set 1500 (1400 from 2026-11-19 until every machine collected the whole suite, #286; each
  machine imports only its own files again from 2026-12-10, and lowering the limit waits for
  CI's peaks).
- A background thread samples memory every `SAMPLE_INTERVAL_SECONDS`, and each test's start and
  end are checked too.
- It reads the container's memory (cgroup v2) where there is one, else this process's resident
  memory, and does nothing on macOS or Windows.
- It matters for playback because the golden replays and the tools' tests start child processes,
  and the container's figure counts them.

## A run started with a stop signal ignored

**Intent:** a test that stops a child with a signal gets the child's default handling of it,
however the run was launched (`tests/inherited_signals_guard.py`;
`tests/test_inherited_signals_guard.py`;
bugs/2026-11-29-process-stop-tests-failed-once-under-heavy-load.md).

- A command run with `cmd &` by a shell without job control (a script, an agent's tool call)
  starts with SIGINT ignored (POSIX), and every process under it inherits that. A Python process
  keeps an inherited SIG_IGN for SIGINT instead of installing KeyboardInterrupt, so a stop that
  starts with SIGINT, as Ctrl-C stops a pytest run, does nothing, and the SIGTERM a grace later
  kills the child's workers without their cleanup. From 2026-11-20 to 2026-12-11 three such tests
  failed together in every run launched that way, which was read as "under load".
- `process.start_command` starts its child with SIGINT and SIGTERM at their default
  (`process.STOP_SIGNALS`) whatever its caller had, so the product and every test that starts a
  child through it are immune. It runs on the main thread only (the one thread that can set the
  handlers this needs): from any other thread it raises `StartOffTheMainThreadError`, whatever is
  ignored, so a new caller off the main thread fails on its first run. Each of its child's
  streams names its own destination (`output`: a file or None for a pipe; `errors`: merged into
  standard output, a pipe, or `ErrorOutput.TO_FILE` with `StartOptions.error_file`;
  `StartOptions`: a piped input and a working directory), so a child it talks to over pipes
  (scripts/ai_behaviour/paired.py's workers) starts the same way. With
  `StartOptions(ends_with_this_process=True)` the child also ends when its starter is killed
  (`process.WatchedChild`). `run_command`'s child keeps
  what its caller ignores (`nohup`): it shares the caller's group and terminal.
- The harness's session start stops the run, once and before any test (under xdist, before any
  worker is spawned), when the run started with SIGINT or SIGTERM ignored, naming the signal, the
  usual launch and the one to use: run the suite, a gate or a nox session in the foreground or with
  the tool's own background mode (Claude Code's `run_in_background`), never with `&` or `& disown`.
- SIGHUP is only noted: the session's start writes, once, whether the run started with it ignored
  (as under `nohup`), at its default or handled. Every child keeps an ignored SIGHUP, so a test
  that ends a child with SIGHUP puts it at the default in that child itself (`tests/test_process.py`'s
  starter; bugs/2026-12-16-hand-run-tools-leave-their-children-running.md).
- The three tests that stop a child with SIGINT (`test_command_crash_boundary.py`,
  `test_driver_comparison.py`'s `TestStoppingTheNativeRun`, and
  `test_reproduce_orphaned_test_processes.py`'s `TestTrials`) also run with SIGINT ignored where
  they start their child (`tests/signal_handlers.py`, `LAUNCHER_SIGINT`).
- All of this is POSIX. On Windows a signal disposition belongs to the C runtime, which starts
  every process at the defaults, so no run or child starts with a stop signal ignored. The guard
  finds nothing there, and the tests that start a child with SIGINT ignored skip
  (`IGNORED_SIGNALS_REACH_A_CHILD_ON_POSIX_ONLY`).

## A host sleep

**Intent:** a gate run that spans a system sleep says so, instead of reporting the deadlines
that ran out while the host slept as ordinary failures. On 2026-12-11 a pre-push
`nox -s test-random` run went through a lid-close sleep and a hibernate, and two tests failed on
wall-clock deadlines (`bugs/2026-12-11-a-host-sleep-failed-two-gate-tests.md`).

- **The plugin** (`tests/host_sleep_guard.py`, in the root `conftest.py`;
  `tests/test_host_sleep_guard.py`) reads how long the host has slept when each test's setup
  starts, as each of its reports is made, and when the session starts. It reads the gap between
  a clock that counts sleep and one that does not: on macOS, `CLOCK_MONOTONIC_RAW` less
  `CLOCK_UPTIME_RAW`; on Linux, `CLOCK_BOOTTIME` less `CLOCK_MONOTONIC`. It does not detect a
  sleep on Windows, where it registers nothing. Where those clocks cannot be read (a Python
  without the constant, a sandbox refusing the clock) it registers nothing and says so in one
  line at the start of the run.
- A failing report (a failure, or an error in setup or teardown) whose window, from that test's
  own setup to the report, holds at least `SLEEP_THRESHOLD_SECONDS` of sleep gets the note,
  "the host slept during this test (N s): rerun it". A sleep before the test started (during
  an earlier test, or between tests) notes nothing. It stays a failure; a passing, skipped or
  xfail test gets nothing.
- Where the note appears: in the terminal's failure output, as a "host sleep" section (so not
  with `--tb=no`, `--tb=line` or `--show-capture=no`), and in the JUnit XML as the test's
  `host_sleep_seconds` property.
- A run that spanned a sleep ends with one line, starting "host sleep:", that says how long the
  host slept and how many failing tests carry the note ("no failing test spanned it" when
  none). Under pytest-xdist each worker notes its own reports, and only the controller writes
  the line.
- **The gate stays awake where it can.** On macOS, if `caffeinate` is on PATH, every pytest run
  of `test`, `test-random`, `compare-drivers`, `performance-test`, `test-markdown` and
  `test-ai-service`, and the
  Docker runs of `test-linux-x11` and `test-linux-ci`, runs with `caffeinate -i -s` held for it
  (`noxfile._run_awake`). That covers the pre-push hooks, which run test-random,
  compare-drivers and test-ai-service through nox. `-i` stops idle sleep, and `-s` stops system sleep on AC power
  only. **Neither stops a lid-close sleep on battery**, which is what happened on 2026-12-11; the
  plugin's note is what names that case. Elsewhere (or without caffeinate) nothing keeps the
  host awake, and the commands run as given, under the environment rule below.
  - How: a shell starts `caffeinate -i -s -w <its own pid>` in the background and then becomes
    the command (`exec`). So the process nox starts, interrupts and stops is pytest itself, as
    without caffeinate, and caffeinate ends when pytest ends, however it ends.
  - On every OS, a session with its own environment fails if pytest is not installed there,
    rather than running another pytest found on PATH (off the Mac through nox's
    `external='error'`; on the Mac it is looked up there and run by its path).
  - `tests/test_ci_config.py` fails on any pytest run in `noxfile.py` that bypasses
    `_run_awake`.
- A gate run that the plugin says spanned a sleep is not evidence about the code: rerun the
  noted tests, or the gate.

## A CI job split across machines

**Intent:** one CircleCI job ran past CircleCI's one-hour job limit running the whole suite on
one machine (Linux, jobs 3705 and 3707), so the Linux test job runs on six machines and the
Windows one on three (`parallelism`; two until 2026-11-20, Linux three until 2026-11-23), each
running a share (`tests/circleci_test_split.py`;
`tests/test_circleci_test_split.py`).

- It is on only when `GLITCHYGAMES_TEST_SPLIT` is `circleci`; the split jobs set it, and any
  other value stops the run. It needs CircleCI's `CIRCLE_NODE_TOTAL`, `CIRCLE_NODE_INDEX` and
  `circleci` command, so it is never set locally (`nox -s test-linux-ci` leaves it out).
- The share is a hybrid (the owner, 2026-12-10). Ordinary test files go whole to one machine,
  and the other machines never import them. The files that hold `heavy_replay` tests
  (`DEALT_TEST_FILES`) are collected on every machine, and their tests are dealt out.
  - Every test file and golden replay is listed before any is imported. Every listed file but
    the dealt ones goes, sorted, to `circleci tests split --split-by=timings
    --timings-type=filename`: CircleCI's per-file timings from the stored JUnit reports
    (`junit_family=xunit1`, which the test session adds for a split job). A file it has no
    timing for it weighs by name, and says so in `test-results/test-split-messages-<pid>.txt`.
    A file another machine runs is skipped before import (`pytest_ignore_collect`), or, when
    pytest was named it on its command line (the wall_clock run names its three), collected and
    deselected.
  - The dealt files' heavy tests, then their other tests, are dealt round-robin in node-id
    order, so the machines' heavy counts differ by at most one from a test's first run, and so
    do their dealt counts.
- Why a hybrid:
  - From #286 (2026-11-23) every machine collected the whole suite and kept its share test by
    test, because whole files had put all 42 heavy inner-game replay cases on one machine
    (#285's Windows job 5051: 1,914 s against 1,312 and 1,297), where load, timeouts and races
    bite.
  - But importing every test module cost each machine about 320 MiB (macOS, measured
    2026-12-10); the deselected items themselves were at most 85 MiB of it. The hybrid keeps the
    heavy tests spread and the saving: one machine's collection fell from 542-614 MiB to
    308 MiB on macOS, coverage on.
  - Per-file timing balance was checked against CircleCI's per-file timings (jobs 6596 on main
    and 6648 on #346): split largest file first, with the heavy files dealt as above, six
    machines came within 7% of each other (the spread is the dealt tests', as under the per-test
    split), and no ordinary file is more than 38% of a machine's time,
    `tests/test_workspace_sprite_files.py` included (421 s on #346). CircleCI's own splitter
    must confirm it.
- Every collected test runs on exactly one machine, checked three ways:
  - On every machine: a test from a file the listing missed stops the run, and so do a
    `heavy_replay` test outside `DEALT_TEST_FILES` and a file the splitter names that it was not
    given.
  - After the job: each machine's share record (`test-results/test-split-junit.txt`, and
    `-junit-wall-clock.txt` for the wall_clock run: every file given to the splitter and every
    dealt test, the kept ones marked) is saved beside its coverage data. The
    `coverage-combine-*` job audits them before combining
    (`tests/circleci_split_records.py`): every file and dealt test kept by exactly one machine.
  - The unit invariant over simulated machines (`tests/test_circleci_test_split.py`).
- No share reaches the 100% coverage rule alone, so the test session turns it off for a share;
  each machine keeps its `.coverage` in `coverage-data/<job>/`, and a `coverage-combine-*` job
  combines them on the job's Python and applies the rule (`nox -s coverage-combine-3.15`).

## Tests that time real work

**Intent:** a test that times real work against a tolerance measures the machine, not the code,
when other tests share its CPUs. #287's Windows job (5141) ran four workers on four CPUs, and a
timer accuracy test trailed the OS sleep by 19 ms against its 3 ms bound; the owner, 2026-11-23,
kept the workers and set these tests apart.

- Such a test carries `@pytest.mark.wall_clock(reason=...)` (registered in `tests/harness.py`).
  `tests/test_suite_collection.py` holds the swept files to it: a test there that reads the real
  clock is marked, or listed with why it bounds no duration.
- `nox -s test` runs the suite twice: every other test on its workers (`-m "not wall_clock"`,
  coverage rule off), then the marked tests alone, in one process (`-n 0 -m wall_clock`), given only the files that
  hold them (`noxfile.WALL_CLOCK_TEST_FILES`, held to the files using the marker by
  `tests/test_ci_config.py`) so the suite is not collected twice, appending to the first run's coverage, so the 100% rule is applied to both, and writing
  `test-results/junit-wall-clock.xml`. On a split CI machine each run is split on its own (the
  second gives each of its three files to one machine), and a machine given none of them runs
  nothing (exit 5, which passes). `nox -s test-random`,
  the pre-push hook, splits its shuffled run the same way.

## The suite's order in CI

**Intent:** catch a test that passes only after, or only before, another on every CI platform and
driver, not only in the pre-push hook's shuffled run (`nox -s test-random`: 3.15, the dummy
drivers, the owner's Mac). Every ordinary run keeps the files' order (`-p no:randomly` in
`pyproject.toml`'s `addopts`).

- The test session reads `GLITCHYGAMES_TEST_ORDER`: unset or `fixed` keeps the files' order;
  `roll` flips a coin for fixed or shuffled and, for shuffled, draws a seed; a number shuffles
  with that seed. Anything else stops the run (`noxfile.choose_suite_order`).
- `GLITCHYGAMES_SDL_PROBE_UNAVAILABLE`, set to a reason, makes the text input probe (`tests/sdl_text_input_probe.py`) skip, where SDL's library cannot be found or called. Unset, not finding the library the process loaded (`/proc/self/maps` on Linux, dyld's images on macOS, then the wheel's `pygame.libs`, `pygame_ce.libs` and `.dylibs` folders) fails the tests and the leaked-state guard. Nothing sets it today.
- CircleCI's test jobs (macOS, Linux, Windows, the Raspberry Pi) set `roll`, so each machine of
  each job rolls for itself. On CircleCI nothing is drawn: SHA-256 of the workflow's workspace
  ID (`CIRCLE_WORKFLOW_WORKSPACE_ID`), the job and the machine index gives the coin and the seed.
  Each pipeline has a new workspace, so each push rolls anew, and "Rerun workflow from failed"
  keeps it, so a rerun repeats its first run's roll and a shuffle-only failure comes back rather
  than vanishing. That a rerun keeps the workspace ID (and gets a new `CIRCLE_WORKFLOW_ID`) is a
  community report, not CircleCI documentation: compare a rerun's order with its first run's
  before relying on it. Without a workspace (a local run) a roll is a random draw.
- The job's log names the order before the tests start ("Test order: shuffled, seed N" or
  "Test order: fixed"), with the workspace, the machine and whether the workflow is a first run
  or a rerun (its workflow ID differs from its workspace ID), and again after a failure, with the
  command that replays it. The same goes to `test-results/test-order.txt` (in the job's
  artifacts, uploaded even when the tests fail). A split machine shuffled only its share: name
  the files and tests on the lines starting `kept` in its `test-results/test-split-junit.txt` to
  replay its order (pytest-randomly orders each item by its own name, so a share collected alone
  shuffles as the whole suite does, filtered); a rerun may give a machine different files if
  CircleCI's timings changed in between.
- A shuffle only reorders (`--randomly-dont-reset-seed`, as `nox -s test-random`), so coverage,
  the driver comparison and each test's own randomness are unchanged.

- The first rolled run found one (CircleCI job 4458, seed 4083822362): the zombies game's
  scene-name test imported every module of the package, `__main__` included, and a later
  `python -m` test then tripped runpy's warning that `__main__` was already imported. The walk
  now skips `__main__`, and every `python -m` test runs through
  `glitchygames.testing.entry_points.run_package_as_main`, which removes `<package>.__main__`
  from `sys.modules` first; `tests/test_suite_collection.py` fails on any direct
  `runpy.run_module` in a test.

## The local AI service's checks

**Intent:** the service (`services/ai-service/`) is a project of its own, outside the suite, so
nothing ran its tests, linter or type checkers but a person (the owner, 2026-12-16).

- `nox -s test-ai-service` runs them with the service's own `uv.lock`, environment and pytest
  settings, on the Python every other session uses. Its 100% coverage rule is in its
  `pyproject.toml`. The session fails when no test is collected.
- It runs in the service's folder, so its coverage data never mixes with the suite's. Its report is
  `test-results/junit-ai-service.xml`.
- `nox -s lint-ai-service` runs ruff (lint and format), ty and basedpyright on its source and tests,
  in the versions its `uv.lock` pins. ruff keeps the service's own settings; the type checkers'
  are the repository's (`services/ai-service/pyrightconfig.json` and `pyproject.toml`, kept equal by
  `tests/test_ci_config.py`).
- All three tools exit 0 when they find no file. So the session names every file to them, fails when
  `src` or `tests` has none, and fails unless basedpyright says it checked them all.
- Both sessions unset the uv variables that would have them check another copy of the code, or other
  packages, and fail when `uv.lock` doesn't match `pyproject.toml`.
- The pre-push hooks and CircleCI's `checks-linux` job run both sessions. A Markdown-only change
  skips them, as it does the suite.

## Docs-only pull requests

**Intent:** a pull request that changes only Markdown (a plan, a bug file, the docs' prose, a
rule) needn't wait for the test jobs: a plan-only one waited hours for the single macOS queue,
holding back code pull requests (the owner, 2026-11-20).

- `.circleci/config.yml` is a setup configuration: its one small job lists the branch's change
  since it left main (`git diff --name-only --no-renames` against the merge-base, both sides of a
  rename) and runs `scripts/ci_change_scope.py`, which uses Python's standard library only, so
  nothing is installed first. It continues with `.circleci/continue_config.yml`, which holds every
  job, passing the `test-scope` parameter.
- "Markdown only" is the pre-commit hooks' own definition: every changed path matches each
  local hook's `exclude`, `\.md$` (a Markdown-only commit runs no hook but the large-file
  check, below). One definition: `tests/test_ci_change_scope.py` holds the script's pattern to
  the hooks' file.
- `test-scope` is `markdown` for such a branch: the macOS, Linux and Windows test jobs, the
  coverage combines and `checks-linux` (whose only Markdown check is the strict docs build) are
  left out (each carries `filters: pipeline.parameters.test-scope ==
  "all"`), and `markdown-checks` runs on one Linux machine instead: the strict docs build, the
  large-file check (`nox -s lint-large-files`) and the tests that read Markdown
  (`nox -s test-markdown`). Main, a tag, any other change, or a change git can't list gets `all`.
- The tests that read Markdown are `noxfile.MARKDOWN_TEST_FILES`, which
  `tests/test_ci_config.py` holds to exactly the test files that name a Markdown file in their
  code (a string ending `.md`, or a `*.md` pattern; docstrings and comments don't count), less
  `noxfile.MARKDOWN_NAMED_BUT_NOT_READ_TEST_FILES`: the files that name a Markdown file but read
  none of the repository's (a report they write themselves, such as the channel-fade audio test's
  and the logging-cost benchmark's, or a path quoted in a reason), each with its reason. A
  docs-only change doesn't run them
  (#295's `markdown-checks` job ran the audio test and lost it to the disk audio driver). An
  exception that no longer names a Markdown file fails as stale. A test that reads Markdown
  another way isn't detected: add it to the list by hand.
- The workflow is still `build-and-test`, the check main's ruleset requires, so a docs-only pull
  request can still merge.

## The large-file check

**Intent:** a file over 5 MB never reaches a commit (the owner, 2026-12-10). On 2026-12-06 an
agent's edit grew `plans/future-work.md` to 247 MB (one 9-line block repeated 255,402 times).
Every local check passed, GitHub refused the push (GH001: over its 100 MB limit), and four
branches' history had to be rewritten.

- `.pre-commit-config.yaml` runs pre-commit's own `check-added-large-files` (pre-commit-hooks
  v6.0.0) with `--maxkb=5000` at the commit and again at the push
  (`default_install_hook_types: [pre-commit, pre-push]`; `.envrc` installs both shims).
- `--enforce-all`: the hook checks every file the commit stages, or the push changes, not only
  added ones. Without it a modified file is never checked, and that file was modified (a
  modified 7.8 MB file passed the hook without the option, 2026-12-10).
- It is the one hook that sees Markdown: the Markdown exclude is each local hook's own, not the
  file's, because a file-wide exclude would hide Markdown from every hook.
- CI runs it over every tracked file: `nox -s lint` (`checks-linux`) and, on a Markdown-only
  branch, `nox -s lint-large-files` in `markdown-checks`. That catches a commit made without the
  hooks (`--no-verify`, a clone that never installed them).
- `tests/test_ci_config.py` holds the hook's release, its options and stages, and the CI steps.
  The largest tracked file is 1.6 MB (`src/apps/bitmappy/src/bitmappy/resources/bitmappy.png`).

## Memory by test file

**Intent:** when the guard stops a run, find which test files make the test process grow
(`tests/memory_by_file.py`; `tests/test_memory_by_file.py`).

- It is a plugin loaded on request, never by default:
  `GLITCHYGAMES_MEMORY_BY_FILE=rows.json pytest -p tests.memory_by_file -n 0`.
- Per file it writes `kept` (resident memory at the file's end less at its start, with garbage
  collected at both ends), `peak_rise` (the most above that start after any of its tests) and
  `after`, all in MiB. The rows are rewritten after every file, so a run the guard stops keeps
  the files it finished.
- It reads `/proc/self/statm` on Linux and `task_info` on macOS; elsewhere it says so once and
  does nothing. It counts this process only, not the children a test starts.
- macOS keeps freed memory differently from glibc: use its figures to rank files, and
  `nox -s test-linux-ci` for the numbers CI sees.
- To see which code holds Python memory after a file (by allocating line or by the engine
  frame that allocated it), use `uv run python -m scripts.memory_triage` (`collection`, `held`,
  `traced`, `per-test`). The November 2026 triage it came from is
  `bugs/2026-11-17-linux-test-memory-guard-stops.md`.

## Timing the AI link against the game's quit

**Intent:** when a test of a game with AI fails as if the link's control script had not run, see
when each step happened, and show a timing dependency on purpose
(`bugs/2026-12-11-ai-link-stop-reported-stopped-with-its-thread-alive.md`).

- `scripts/triage_ai_link_timing.py` is a pytest plugin loaded on request, never by default:
  `GLITCHYGAMES_TRIAGE_AI_LINK_LOG=timeline.jsonl PYTHONPATH=. uv run pytest -p
  scripts.triage_ai_link_timing -n 0 <tests>`. Its docstring lists every event it records.
- Per test that starts a link, one JSON line: the link's start (with the load average), the
  control script's launch and return, `AiLink.stop()` and the state it left (`stopping`, with
  every thread's stack, when its thread still ran), `GameEngine.start()`'s return with whether
  the script had written its calls file, and three launches of the same script once the game
  has gone.
- `GLITCHYGAMES_TRIAGE_AI_LINK_DELAY_SECONDS` delays each launch on the link's thread (fault
  injection: 1.5 s reproduced the 2026-12-11 failure before its fix);
  `GLITCHYGAMES_TRIAGE_REPEAT=N` runs each selected test N times, for xdist to spread.
- The guard for the class: `tests/leaked_state_guard.py` waits for any AI link thread still
  running when a test ends until it ends (`WAITED_FOR_THREAD_NAMES`), so none reaches the next test,
  and fails the test only if it is still running after `HANG_BACKSTOP_SECONDS`, told as hung with
  every thread's stack. The AI test files make the link's stop wait the same way: in a test, its
  1 s wait would be a deadline, not a product timing.
