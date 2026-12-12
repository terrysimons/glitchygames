# A Host Sleep Failed Two Gate Tests, and Nothing Said the Host Had Slept

- **Description**: A pre-push `nox -s test-random` run on the owner's Mac (2026-12-11) failed two
  tests on wall-clock deadlines: `tests/test_ansible_ai_service.py`'s `run-llama-server.sh` test
  (`ServiceHome.run`, `subprocess.run(..., timeout=60)`, `TimeoutExpired`) and
  `tests/test_ai_link.py::test_a_round_trip_completes` (a 10 s `wait_until`). The run reported
  840 s, and the failures read as ordinary test failures.
- **Status**: Mitigated (2026-12-11): a failure that spanned a sleep is now named, and the gate is
  kept awake where it can be. A sleep still fails such tests (nothing can stop a lid-close sleep
  on battery); the tests themselves had no defect and are unchanged. The pull request is cited
  here once it exists.
- **Priority**: Medium: a void gate run cost a push and a triage, and could send the next one
  chasing a flake that is not there.
- **Root Cause**: The Mac went to sleep (Clamshell Sleep, on battery at 3%) and then hibernated
  while the test's child was running. The 60 s deadline ran out inside the sleep and hibernate
  step; on the wake, `communicate()` found it already passed and raised. On macOS
  `time.monotonic()` is `mach_absolute_time()`, which stops while the system sleeps but keeps
  running through sleep entry, hibernation and restore, while user processes are frozen.
  Not verified (the triage's own caveat): why the shell made no progress in the 34.8 s
  (absolute) between the child's start and the kernel's sleep. That time falls in the
  sleep-entry step after a DarkWake, with the load at about 140 on 16 cores, where processes are
  throttled or frozen; no dump was taken in that run, so it is inferred from the timestamps.
- **Evidence** (from the triage of 2026-12-11, a local record outside the repository; the
  figures that matter are copied here):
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
    and as each report is made. A failing report whose own test's window holds a sleep gets a
    "host sleep" section, "the host slept during this test (N s): rerun it", and the test a
    `host_sleep_seconds` JUnit property. The failure stays a failure. A run that spanned a sleep
    ends with one "host sleep:" line. Unreadable clocks register nothing and say so once.
  - `noxfile._run_awake`: on macOS with caffeinate, every pytest run of test, test-random,
    compare-drivers, performance-test and test-markdown, and the Docker runs of test-linux-x11
    and test-linux-ci, runs with `caffeinate -i -s -w <its pid>` held for it (a shell starts
    caffeinate, then execs the command, so nox's signals reach pytest itself). It cannot stop a
    lid-close sleep on battery, which is what happened here: the plugin names that case.
- **Test gap**: A test run could span a system sleep and no one would be told. Nothing compared
  the host's sleep counter across a test or a run, and the gate did nothing to keep the host
  awake.
- **Invariant**: a note is given only when the reading grew within that test's own window
  (`tests/test_host_sleep_guard.py`).
  - A scripted reader (fixed readings) puts a sleep between two tests: the later failure gets no
    note; inside the failing test: it does.
  - A reader that sleeps on every read notes a call failure and setup and teardown errors,
    leaves passing, skipped and xfail tests alone, writes the JUnit property and ends the run
    with one line, in process and under pytest-xdist. A reader that never sleeps notes nothing.
  - No reader (Windows): no guard. Unreadable clocks: no guard, one line. The real detector
    reads this host's clocks.
  - Planted defects each fail it: the session's window for the test's, the report wrapper made
    inner (trylast), teardown not noted, no trial read, no JUnit property on a teardown report.
  - `tests/test_ci_config.py::test_every_pytest_run_in_the_noxfile_stays_awake` fails on any
    `session.run` running pytest (by the string, or a starred name assigned a command holding
    it) that bypasses `_run_awake`; `test_every_suite_session_stays_awake_on_a_mac` checks the
    commands of test, test-random, performance-test, test-markdown and compare-drivers' runs.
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
  suite does not load the root conftest, so it has no detector either. Possibly undetected
  (unverified): the suite in Docker on a Mac (`test-linux-ci`, `test-linux-x11`). Inside Docker
  Desktop's VM a Mac sleep may not be a guest suspend, so `CLOCK_BOOTTIME - CLOCK_MONOTONIC` may
  not grow; caffeinate still keeps the Mac awake for those runs.
