# A Host Sleep Failed Two Gate Tests, and Nothing Said the Host Had Slept

- **Description**: A pre-push `nox -s test-random` run on the owner's Mac (2026-12-11) failed two
  tests on wall-clock deadlines: `tests/test_ansible_ai_service.py`'s `run-llama-server.sh` test
  (`ServiceHome.run`, `subprocess.run(..., timeout=60)`, `TimeoutExpired`) and
  `tests/test_ai_link.py::test_a_round_trip_completes` (a 10 s `wait_until`). The run reported
  840 s, and the failures read as ordinary test failures.
- **Status**: Fixed in the test tooling (2026-12-11, `fix/tests-name-a-host-sleep`): the gate stays
  awake where it can, and a failure that spanned a sleep says so. The tests themselves had no
  defect and are unchanged.
- **Priority**: Medium: a void gate run cost a push and a triage, and could send the next one
  chasing a flake that is not there.
- **Root Cause**: The Mac went to sleep (Clamshell Sleep, on battery at 3%) and then hibernated
  while the test's child was running. The 60 s deadline ran out inside the sleep and hibernate
  step; on the wake, `communicate()` found it already passed and raised. On macOS
  `time.monotonic()` is `mach_absolute_time()`, which stops while the system sleeps but keeps
  running through sleep entry, hibernation and restore, while user processes are frozen.
- **Evidence** (triage report: the Ledger's `item-llama-server-timeout-triage-report.md`):
  - The failure record's Popen shows `returncode: -9` with empty `stdout_seq` and `stderr_seq`: the
    child was still alive at the deadline and had printed nothing. Fault injection matched this
    to "frozen or blocked before any output", not to a background child holding the pipes
    (returncode 0).
  - Timestamps: the child started at absolute 1736171.42 s (`endtime` 1736231.42 less 60);
    `kern.sleep_abs_time` was 1736206.18 s (`kern.sleeptime` 12:16:24) and `kern.wake_abs_time`
    1736284.02 s (`kern.waketime` 19:41:46). The deadline fell 25.2 s into the 77.8 s of
    absolute time between sleep and wake.
  - `pmset -g log`: "Entering Sleep state due to 'Clamshell Sleep' … Using Batt (Charge:3%)" at
    02:07:16, the last DarkWake at 12:15:16, "Maintenance Sleep" at 12:15:22, and "Wake from
    Hibernate … due to lid … Using AC" at 19:41:49.
  - 2,000 serial runs of the test: 0 stalls (max 0.35 s). Four file-wide runs with the failing
    run's seed: 0 failures.
- **Fix**:
  - `tests/host_sleep_guard.py` (a plugin in the root `conftest.py`): reads the host's sleep as
    the gap between a clock that counts sleep and one that does not (macOS:
    `CLOCK_MONOTONIC_RAW` less `CLOCK_UPTIME_RAW`; Linux: `CLOCK_BOOTTIME` less
    `CLOCK_MONOTONIC`; undetected on Windows). It reads the gap when each test's setup starts
    and as each report is made. A failing report whose window holds a sleep gets a "host sleep"
    section, "the host slept during this test (N s): rerun it". The failure stays a failure. A
    run that spanned a sleep ends with one "host sleep:" line.
  - `noxfile._run_awake`: on macOS with caffeinate, every pytest run of test, test-random,
    compare-drivers, performance-test and test-markdown, and the Docker runs of test-linux-x11
    and test-linux-ci, runs under `caffeinate -i -s`. It cannot stop a lid-close sleep on
    battery, which is what happened here: the plugin names that case.
- **Test gap**: A test run could span a system sleep and no one would be told. Nothing compared
  the host's sleep counter across a test or a run, and the gate did nothing to keep the host
  awake.
- **Invariant**: `tests/test_host_sleep_guard.py`. A stand-in reader that reports a sleep on
  every read gives a failing call and a setup error the note, gives a passing test none, and
  ends the run with one line, in process and under pytest-xdist (the note travels from a
  worker). A reader that never reports a sleep notes nothing. With no reader (Windows) no guard
  is registered. The real detector reads this host's clocks. Planting "note every report" and
  "no session line" fails it.
  `tests/test_ci_config.py::test_every_pytest_run_in_the_noxfile_stays_awake` fails on any
  `session.run` naming pytest that bypasses `_run_awake` (only infra-test's own project is
  listed, with why). `test_the_pre_push_suite_runs_stay_awake_on_a_mac` checks the commands
  test-random and performance-test run.
- **Files**: `tests/host_sleep_guard.py`, `tests/test_host_sleep_guard.py`, `conftest.py`,
  `noxfile.py`, `tests/test_ci_config.py`, `docs/architecture/playback/testing.md`,
  `plans/future-work.md`.
- **Defect class and sweep**: Property: a deadline measured in host time holds only if the host
  stayed awake for the whole window. Siblings: 110 `timeout=` sites in tests (`tests/`,
  `src/**/tests/`, `services/**/tests/`). Among subprocess users, `test_ansible_ai_service.py`
  has 9, `test_measure_on_raspberry_pi.py` 2, `test_child_process_guard.py` 2, and
  `child_process_guard.py` 1. Each is exposed to a host sleep in the same way, and none has a
  defect of its own. The most exposed have short bounds: `tests/test_ai_link.py`'s
  `wait_until` (10 s) and the 1.3 s bound in `tests/engine/test_engine_ai_connection.py`. All of
  them are covered by the plugin's note, not by changing their bounds: a larger timeout would
  not have survived 7.5 hours of sleep, and it would hide real hangs for longer. Uncovered:
  Windows has no detector (the module docstring names the equivalent pair,
  `QueryInterruptTime` and `QueryUnbiasedInterruptTime`). The services/ai-service project's own
  suite does not load the root conftest, so it has no detector either.
