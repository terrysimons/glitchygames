"""Name a host sleep: a failing test whose window held one says so, and so does the run's end.

A test run can span a system sleep. On 2026-12-11 a pre-push ``nox -s test-random`` run on the
owner's Mac went through a lid-close sleep and then a hibernate (Clamshell Sleep on battery,
woken 7.5 hours later), and two tests failed on wall-clock deadlines that ran out while the
machine slept (bugs/2026-12-11-a-host-sleep-failed-two-gate-tests.md). Nothing in the report
said the host had slept, so the failures read as ordinary test failures.

This plugin reads how long the host has slept at the start of each test (its setup) and again
as each of its reports is made (setup, call, teardown), and once at the start of the session.
A failing report whose window holds at least ``SLEEP_THRESHOLD_SECONDS`` of sleep gets a section,
"the host slept during this test (N s): rerun it". The failure stays a failure: it is not made a
pass, a skip or a rerun, because a sleep does not prove the test would have passed. A session
that spanned a sleep writes one line at its end. Under pytest-xdist each worker annotates its
own tests' reports (the section travels with the report to the controller) and only the
controller writes the session line.

How the sleep is read: the gap between a clock that counts time asleep and one that does not.
That gap grows only while the host sleeps, costs two clock reads (no child process, no
``sysctl``), and works the same before and after any number of sleeps.

- **macOS:** ``CLOCK_MONOTONIC_RAW`` (``mach_continuous_time``: counts sleep) less
  ``CLOCK_UPTIME_RAW`` (``mach_absolute_time``, what ``time.monotonic()`` reads: stops in sleep).
  ``mach_absolute_time`` keeps running through the sleep-entry, hibernate and restore steps,
  while user processes are frozen, so the gap can undercount what a test lost (the triage saw 78 s
  of such absolute time around the 7.5 hours); the kernel's own ``kern.sleeptime`` and
  ``kern.waketime`` name the same sleeps but need a ``sysctl`` per read.
- **Linux:** ``CLOCK_BOOTTIME`` (counts suspend) less ``CLOCK_MONOTONIC`` (does not).
- **Windows:** undetected: ``time`` has no ``clock_gettime`` there. The equivalent pair would be
  ``QueryInterruptTime`` (counts sleep) and ``QueryUnbiasedInterruptTime`` (does not), through
  ctypes; it is not written because no Windows machine here can check it.
- Elsewhere (another platform): undetected; the plugin registers nothing.

The clock rule (CLAUDE.md, Clocks): test tooling reads time through ``glitchygames.clock``,
which has no clock that counts sleep. This plugin reads ``time`` itself for a diagnostic, as the
driver comparison plugin (tests/driver_comparison.py, its native run's duration) already does;
nothing it reads reaches a game, a recording or a test's result.

Registered in the root conftest.py's ``pytest_plugins``. Tests: tests/test_host_sleep_guard.py.
Docs: docs/architecture/playback/testing.md ("A host sleep").
"""

from __future__ import annotations

import functools
import sys
import time
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

# Less sleep than this in a window is the two clocks' reading jitter (microseconds), not a sleep
SLEEP_THRESHOLD_SECONDS = 1.0
# The section a failing report gets (pytest prints it with the failure)
REPORT_SECTION = 'host sleep'
# The name the guard is registered under
PLUGIN_NAME = 'host_sleep_guard'
# How long the host had slept when the test's setup started
TEST_START = pytest.StashKey[float]()


def sleep_seconds_between_clocks(*, counting_clock: int, stopped_clock: int) -> float:
    """Return how far a clock that counts sleep is ahead of one that does not.

    Args:
        counting_clock: A ``time.CLOCK_*`` id that counts time asleep.
        stopped_clock: A ``time.CLOCK_*`` id that stops while the host sleeps.

    Returns:
        Seconds: the host's sleep since both clocks started, plus their fixed offset. Only the
        change between two readings means anything.

    """
    stopped = time.clock_gettime(stopped_clock)
    return time.clock_gettime(counting_clock) - stopped


def host_sleep_reader() -> Callable[[], float] | None:
    """Return a reader of the host's sleep so far on this platform, or None where undetected.

    Returns:
        A call returning seconds that grow only while the host sleeps (macOS, Linux), or None
        (Windows, and any other platform).

    """
    if sys.platform == 'darwin':
        return functools.partial(
            sleep_seconds_between_clocks,
            counting_clock=time.CLOCK_MONOTONIC_RAW,
            stopped_clock=time.CLOCK_UPTIME_RAW,
        )
    if sys.platform == 'linux':
        return functools.partial(
            sleep_seconds_between_clocks,
            counting_clock=time.CLOCK_BOOTTIME,
            stopped_clock=time.CLOCK_MONOTONIC,
        )
    return None


def failure_note(*, slept_seconds: float) -> str:
    """Return the line a failing test's report gets.

    Args:
        slept_seconds: How long the host slept during the test.

    Returns:
        The line.

    """
    return f'the host slept during this test ({slept_seconds:.1f} s): rerun it'


def session_line(*, slept_seconds: float, annotated_failures: int) -> str:
    """Return the line a run that spanned a sleep ends with.

    Args:
        slept_seconds: How long the host slept during the run.
        annotated_failures: How many failing reports were made during a sleep's test.

    Returns:
        The line.

    """
    return (
        f'host sleep: the host slept {slept_seconds:.1f} s during this run, and '
        f'{annotated_failures} failing report(s) spanned it ("{REPORT_SECTION}" section): '
        'a deadline in host time may have run out asleep; rerun them'
    )


class HostSleepGuard:
    """The plugin: notes a host sleep on failing reports and at the session's end."""

    def __init__(self, *, read_slept_seconds: Callable[[], float]) -> None:
        """Hold the reader.

        Args:
            read_slept_seconds: Returns seconds that grow only while the host sleeps
                (``host_sleep_reader()``, or a test's fake).

        """
        self.read_slept_seconds = read_slept_seconds
        self.session_start: float | None = None
        self.annotated_failures = 0

    def slept_since(self, *, start: float) -> float:
        """Return how long the host slept since a reading.

        Args:
            start: An earlier reading.

        Returns:
            Seconds; 0.0 below ``SLEEP_THRESHOLD_SECONDS`` (clock jitter).

        """
        slept = self.read_slept_seconds() - start
        return slept if slept >= SLEEP_THRESHOLD_SECONDS else 0.0

    def pytest_sessionstart(self) -> None:
        """Read the host's sleep as the session starts."""
        self.session_start = self.read_slept_seconds()

    @pytest.hookimpl(wrapper=True, tryfirst=True)
    def pytest_runtest_setup(self, item: pytest.Item) -> Generator[None]:
        """Read the host's sleep before the test's setup (its fixtures included) runs.

        Yields:
            To the setup.

        """
        item.stash[TEST_START] = self.read_slept_seconds()
        return (yield)

    @pytest.hookimpl(wrapper=True)
    def pytest_runtest_makereport(
        self, item: pytest.Item
    ) -> Generator[None, pytest.TestReport, pytest.TestReport]:
        """Give a failing report the note when the host slept since the test started.

        Returns:
            The report, with a ``REPORT_SECTION`` section when the host slept.

        Yields:
            To the report's making.

        """
        report = yield
        start = item.stash.get(TEST_START, None)
        if report.failed and start is not None:
            slept = self.slept_since(start=start)
            if slept:
                report.sections.append((REPORT_SECTION, failure_note(slept_seconds=slept)))
        return report

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        """Count the failing reports that carry the note (its own, or a worker's)."""
        if report.failed and any(name == REPORT_SECTION for name, _ in report.sections):
            self.annotated_failures += 1

    def pytest_terminal_summary(
        self, terminalreporter: pytest.TerminalReporter, config: pytest.Config
    ) -> None:
        """End a run that spanned a sleep with one line (never in an xdist worker)."""
        if self.session_start is None or hasattr(config, 'workerinput'):
            return
        slept = self.slept_since(start=self.session_start)
        if slept:
            terminalreporter.write_line(
                session_line(slept_seconds=slept, annotated_failures=self.annotated_failures),
                yellow=True,
                bold=True,
            )


def pytest_configure(config: pytest.Config) -> None:
    """Register the guard where the host's sleep can be read; elsewhere, nothing."""
    reader = host_sleep_reader()
    if reader is None or config.pluginmanager.has_plugin(PLUGIN_NAME):
        return
    config.pluginmanager.register(HostSleepGuard(read_slept_seconds=reader), name=PLUGIN_NAME)
