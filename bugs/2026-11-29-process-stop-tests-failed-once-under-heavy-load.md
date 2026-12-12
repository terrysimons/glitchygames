# Process-Stop Tests Failed Once Under Heavy Load

The title is the first reading, kept so links hold: load was not the cause. The runs that failed
were launched with `cmd &`, so SIGINT was ignored for the whole run (root cause below).

- **Status**: Fixed (2026-12-11, branch `fix/children-start-with-sigint-default`): root cause
  found and reproduced at any load; `start_command` starts its child with SIGINT and SIGTERM at
  their default, and the harness refuses a run started with either ignored. The fourth test's
  race (2026-12-02, below) was a different defect, found and fixed then.
- **Found by**: a whole-suite run on `feature/mascot-demo` (2026-11-29, after the top-level test
  files' warning guard), `uv run pytest --dummy-only`, macOS, 11 workers.

## Root cause (2026-12-11)

**The failing runs were started with `&` from a non-interactive shell, so SIGINT was ignored for
the whole run. Load had nothing to do with it.**

- POSIX: a command run asynchronously (`&`) by a shell without job control starts with SIGINT and
  SIGQUIT set to SIG_IGN. Checked on the owner's Mac: `zsh -c "python3 -c '...getsignal(SIGINT)'
  & wait"` prints `1` (SIG_IGN), and so does the form that launched the 2026-12-11 gate,
  `( ... gate-then-push.sh ... ) &>/dev/null & disown`. Run in the foreground, or through Claude
  Code's `run_in_background`, it prints `default_int_handler`.
- The ignored SIGINT passes through exec to nox, uv, pytest, every xdist worker and every child a
  test starts. Python keeps an inherited SIG_IGN for SIGINT: it installs `default_int_handler`
  only when SIGINT starts at SIG_DFL.
- All three tests stop a child Python with SIGINT and rely on its default handling, so the stop
  did nothing:
  1. `test_command_crash_boundary[2]`: `os.kill(command, SIGINT)` was ignored and
     `running.wait(60)` raised TimeoutExpired; the `finally`'s `stop_command` (SIGTERM) then
     ended the command. The fingerprint is in the traceback: `<Popen: returncode: 143 ...>` on a
     SIGINT test (143 is SIGTERM's 128 + 15, not SIGINT's 130). `[15]` passed in the same run.
  2. `test_a_stopped_native_run_leaves_no_process_its_tests_started`: `stop_native_run`'s SIGINT
     to the group was ignored; after `STOP_GRACE_SECONDS` (10 s) SIGTERM killed the workers
     without their `finally`, and the stand-in's child, in a session of its own, survived.
  3. `TestTrials::test_sigint_to_the_runs_group_leaves_nothing`: the same, through `killpg`.
- Why the three always failed together: the condition belongs to the whole run. In the 2026-12-11
  log they failed on three workers far apart in time (gw8 at log line 38,262, gw7 at 82,423, gw12
  at 85,292 of 85.5k), while their SIGTERM siblings passed.

### Evidence

Deterministic reproduction, no load, no xdist (`-n 0`, the three tests; the triage's
`reproduce_with_sigint_ignored.sh`):

| Launch | Load | Result |
|---|---|---|
| foreground | ~10 | 4 passed, 3.5 s |
| `zsh -c "pytest ... & wait"` (SIGINT ignored) | ~10 | 3 failed, 1 passed (`[15]`), 193 s: the gate's three assertions, `returncode: 143` included |
| the same `&`, SIGINT reset to SIG_DFL before exec | 72 | 4 passed, 4.4 s |

That script is meaningful only against a tree from before the fix (9eaeab2d9 or earlier). With
the fix, the three tests run twice each, and a run launched with `&` stops at the harness's check
before any test, so the script's expected summaries no longer match any of its rows. Its job is
now done by the tests' `sigint-ignored` cases.

Every recorded failure was an `&` launch, and none of the non-`&` runs checked failed (launches
read from the session transcripts):

| Sighting | Launch | Outcome |
|---|---|---|
| 2026-11-20 20:22 (`fix/assert-replacement-engine`) | `{ ...; uv run pytest; ... } > $L 2>&1 &` | the three failed |
| the rerun right after | `run_in_background`, no `&` | passed |
| 2026-11-29 `full19` (this file's) | `( uv run pytest ... ) > ... &` | the three failed |
| `full2`-`full47` but 19 (45 runs) | foreground or `run_in_background` | none of the three failed |
| 2026-12-09, five nox runs (one on clean main) | each `( uv run nox ... ) ... &` | the three failed, 5 of 5 |
| 2026-12-11 #347 gate (`347-push3`) | `( gate-then-push.sh ... ) &>/dev/null & disown` | the three failed |
| the other five gates that day | `run_in_background` | not these three |

8 of 8 `&` runs failed all three. "Under load" came in only because the long runs launched with
`&` were the ones started while other sessions kept the machine busy; the November control runs
passed 80 of 80 at load 155, never launched with `&`.

Ruled out: a grace too short under contention (it reproduces at load ~10 with `-n 0`, and the
control passes at 72); SIGINT before the child installed its handler (the child ignores it for
its whole life, and `[15]` passes); a process forked during the group kill (the leader itself
outlived SIGINT and ended on the SIGTERM, 143); one test's child counted by another (each
reproduces alone, and the child left names its own test's folder); xdist (reproduces with
`-n 0`).

### The test gap

Nothing ran a SIGINT-first stop with SIGINT inherited as ignored. The disposition the suite was
launched with was an unchecked input: every SIGINT-stop test passed or failed by how the shell
started it, and the tests could not tell that apart from load.

### The fix

- **Product** (`src/glitchygames/process.py`): `start_command` starts its child with SIGINT and
  SIGTERM (`STOP_SIGNALS`, the signals `stop_command` sends first that a process can ignore) at
  their default, whatever its caller had. On the main thread each one the caller ignores gets a
  do-nothing handler while `Popen` runs and is ignored again after
  (`_stop_signals_at_their_default`): exec resets a caught signal to its default, so the child
  starts at the default, and a Python child installs KeyboardInterrupt. `start_command` runs on the
  main thread only, the one thread that can set a handler: from any other thread it raises
  `StartOffTheMainThreadError` and starts nothing, whatever is ignored (the owner, 2026-12-12; a
  refusal only while a signal is ignored would show only in runs launched with `&`, which the
  harness refuses, so the suite could never see a new caller off the main thread). No caller starts
  it off the main thread today (every call site in src/, scripts/ and tests/ checked). Not
  `preexec_fn` (Python in the forked child, unsafe while other threads run); `restore_signals`
  resets only SIGPIPE, SIGXFZ and SIGXFSZ. Windows: a child gets no disposition from its parent and
  `stop_command` sends no signal there, so nothing applies. A child in its own session never gets a
  terminal's Ctrl-C, so the ignored SIGINT protected it from nothing; `run_command`'s child, which
  shares the caller's group and terminal, still keeps what the caller ignores (`nohup`).
- **Harness** (`tests/inherited_signals_guard.py`, called from `tests/harness.py`'s
  `pytest_sessionstart`, which runs before xdist spawns its workers): a run started with SIGINT or
  SIGTERM ignored stops once, before any test, with USAGE_ERROR, naming the signal, the usual cause
  (`cmd &`) and the launch to use (foreground, or the tool's background mode). A reset there would
  hide the launch mistake.
- **Tests**, each shown failing before the fix (7 failed, 12 passed) and passing after:
  - `tests/test_process.py`: a `start_command` child started while this process ignores SIGINT
    (and SIGTERM) reports it not ignored, and a stop with that first signal ends it by that
    signal (`-2`, `-15`), where it ended by the fallback before; the handlers inside `Popen` are
    caught, and ignored again afterwards (every platform); a start off the main thread is refused
    and starts nothing, with nothing ignored as with SIGINT or SIGTERM ignored (it started a child
    before the rule was made unconditional); `run_command` keeps an ignored SIGINT and SIGHUP in
    its child.
  - The three tests run twice (`LAUNCHER_SIGINT`, `tests/signal_handlers.py`): with SIGINT at its
    default and with SIGINT ignored where they start their child. Before the fix the ignored
    cases failed as in the gates (`returncode: 143`; the stand-in's child left running).
  - `tests/test_inherited_signals_guard.py`: a run started with SIGINT ignored stops with
    USAGE_ERROR and says so once, and the same run at the default passes its test, each without
    xdist and with two workers (stopped before any worker exists). A planted removal of the
    harness's call fails it, and so does a planted check run after xdist's session start.
- **The defect class**: a child we stop with a signal never inherits that signal ignored.
  Covered: every `start_command` child (the engine's, the scripts', the driver comparison's
  native run and image re-run), and, through the harness's refusal, every child a test starts
  its own way. `scripts/ai_behaviour/paired.py`'s workers too (2026-12-12, the owner's call):
  their raw `Popen` (since #158) was there only because `start_command` had no pipes to a
  child's input and output, so each of `start_command`'s streams now names its own destination
  (the owner, 2026-12-12): `output=None` pipes standard output, `errors` merges standard error
  into it, pipes it, or sends it to a file of its own (`ErrorOutput.TO_FILE` with
  `StartOptions.error_file`), and `StartOptions` pipes standard input and sets the working
  directory. The worker starts through it;
  its launch allowance is gone (`tests/test_child_launches_go_through_process.py`), and
  `tests/test_ai_behaviour.py` checks a worker started under a launcher ignoring SIGINT and
  SIGTERM gets both at their default (it failed before the move). Already immune:
  `tests/test_process.py`'s own SIGINT-stop children and Bitmappy's editor (they set their
  handlers), and every SIGKILL stop. Uncovered: a blocked (not ignored) SIGINT or SIGTERM in a
  launcher's mask would break the same stops; nothing blocks them today, and nothing checks it.

## What happened

One whole-suite run had 3 failures among 39,909 passes (100% coverage), all in tests that stop
child processes and check that nothing is left:

- `tests/test_reproduce_orphaned_test_processes.py::TestTrials::test_sigint_to_the_runs_group_leaves_nothing`:
  a `python -c "import time; time.sleep(120)"` child of the stand-in session was still running.
- `tests/test_driver_comparison.py::TestStoppingTheNativeRun::test_a_stopped_native_run_leaves_no_process_its_tests_started`:
  "the stand-in test left its child running".
- `tests/replay/tools/test_command_crash_boundary.py::test_a_signal_stops_and_reaps_the_commands_child_and_exits_with_its_code[2]`:
  `subprocess.TimeoutExpired` after 60.0 seconds waiting for `glitchygames record-trace` to end.

## Conditions

- The machine's load average was about 55 (other sessions' work); the run took 383 s, where the
  runs before it took 264-285 s.
- The run's full log is the owner's local `.ledger/triage-tools/position-keyed/full19.log`
  (gitignored).

## Not reproduced

- Each test alone: passed.
- Their three files, three times in a row at a load average of 48-53: 48 passed each time.
- The next whole-suite run, at a load average of 46-55: 39,912 passed, 100% coverage.

## Reading of the evidence (disproved 2026-12-11: the root cause above)

Two failures found a child alive after a stop with a grace period, and one hit a 60-second
timeout: timing races lost under contention fit all three. Nothing in the changes before the run
touches process stopping (the guard adds a logging handler; the harness's Popen recorder only had
its suppression comment changed). If it recurs: compare the load and the run's duration, read the
grace and timeout each test uses against the time the stop took, and keep the log.

## Recurrence, 2026-12-02: a fourth test, its race found

- **What happened**: a whole-suite run on `feature/mascot-demo` (after `tests/timing` came under
  ty), `uv run pytest --dummy-only`, took 29 minutes (load average about 107: Spotlight indexing at
  about 190% CPU plus other sessions) and had one failure among 39,926 passes:
  `tests/test_reproduce_orphaned_test_processes.py::test_a_run_that_never_reaches_the_moment_leaves_nothing_running`,
  `FileNotFoundError` reading the stand-in test's `stand-in-child.pid`. Log: the owner's local
  `.ledger/triage-tools/position-keyed/full43.log` (gitignored).
- **Root cause**: the test shortened the script's wait for the moment to 5 seconds. Within it the
  inner pytest had to start, collect, start the stand-in's child and write the pid file; under
  that load it had not, so the script gave up before the child existed, and the test read a file
  never written. Alone it passed 5 of 5 (about 6 s each, load 28-47). A planted 7-second slow start
  in the stand-in reproduced the failure every time.
- **The test gap**: a fixed wall-clock budget for a child process to reach a point, followed by a
  read of what only reaching it produces.
- **Fix**: the test's own `reach_the_moment` gives up once the stand-in's child exists (bounded at
  60 seconds, with a clear failure if it never starts), so the give-up always follows the child's
  start. Shown both ways: the planted slow start now passes, and a planted missing sweep in the
  script still fails it ("the script left the stand-in test's child running"). The give-up after a
  real timeout stays tested by `test_a_run_that_never_reaches_the_moment_is_reported`.
- **Sweep** (2026-12-03, all 19 other tests that patch a `*TIMEOUT*`/`*SECONDS*` constant):
  - 16 cannot lose this race: a patched clock or mocks (`tests/ai/test_local_service.py` 172,
    `tests/test_leaked_state_guard.py` 894, `tests/test_process.py` 552,
    `tests/replay/tools/test_compare_trace.py` 2033), a lock the test itself holds
    (`tests/audio/test_sound_cache.py` 821), an outcome that holds whether or not the child got
    anywhere (`tests/test_ai_behaviour.py` 956, `tests/ai/test_local_service.py` 156,
    `test_compare_trace.py` 1597 and 1994), shortened delays followed by a bounded wait for the
    event (`tests/test_ai_link.py` 256, 318, 357), game time rather than the wall clock (instant
    replay, the zombies title's idle), or a planted thread that outlives the grace
    (`tests/test_leaked_state_guard.py` 304).
  - 3 shared the race, all in `tests/replay/tools/test_compare_trace.py`, none seen failing:
    the stalling child's first frame and the oversized child's header were read under a 0.5 s
    timeout that starts at the token, so a child paused between its token and its data lost (a
    planted 1-second pause failed both); the quick child had to connect within the stranger's
    2-second token wait, and past it the test would have passed without testing its claim.
  - **Fixed** (2026-12-03, the owner's call: all three): the stalling and oversized children send
    token and data in one send, with a send buffer that holds it all, so the data is there when
    the token is read; the quick child waits for a go-file the test creates once its stranger has
    connected, and the test waits for the child to end before the onion skin accepts anything,
    so the order is made, not hoped for. Planted slow children (1 s before connecting, a 3 s slow
    start) pass; a planted product defect (giving up on an ended child before reading its waiting
    connection) still fails the third test.
