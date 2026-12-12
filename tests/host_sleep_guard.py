"""Name a host sleep: a failing test whose window held one says so, and so does the run's end.

A test run can span a system sleep. On 2026-12-11 a pre-push ``nox -s test-random`` run on the
owner's Mac went through a lid-close sleep and then a hibernate (Clamshell Sleep on battery,
woken 7.5 hours later), and two tests failed on wall-clock deadlines that ran out while the
machine slept (bugs/2026-12-11-a-host-sleep-failed-two-gate-tests.md). Nothing in the report
said the host had slept, so the failures read as ordinary test failures.

This plugin reads how long the host has slept at the start of each test (its setup) and again
as each of its reports is made (setup, call, teardown), and once at the start of the session.
A failing report (a failure, or an error in setup or teardown) whose window, from that test's
own setup to the report, holds at least ``SLEEP_THRESHOLD_SECONDS`` of sleep gets a section,
"the host slept during this test (N s): rerun it", and the test a ``host_sleep_seconds`` property
in the JUnit XML. A sleep before the test's setup (during an earlier test, or between tests)
notes nothing. The failure stays a failure: it is not made a pass, a skip or a rerun, because a
sleep does not prove the test would have passed. Skipped and xfail reports are left as they are.
A session that spanned a sleep writes one line at its end. Where the clocks cannot be read (a
missing constant, a sandbox refusing the clock) the plugin registers nothing and says so once.
Under pytest-xdist each worker annotates its own tests' reports (the section travels with the
report to the controller) and only the controller writes the session line.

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

import contextlib
import functools
import os
import sys
import time
from typing import TYPE_CHECKING

import pytest

from tests.original_standard_error import original_standard_error

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

# Less sleep than this in a window is the two clocks' reading jitter (microseconds), not a sleep
SLEEP_THRESHOLD_SECONDS = 1.0
# The section a failing report gets (pytest prints it with the failure)
REPORT_SECTION = 'host sleep'
# The name the guard is registered under
PLUGIN_NAME = 'host_sleep_guard'
# The property a noted test gets in the JUnit XML (pytest writes a test's user_properties there)
JUNIT_PROPERTY = 'host_sleep_seconds'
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


def keep_larger_note(
    *, properties: list[tuple[str, object]], note_property: tuple[str, float]
) -> None:
    """Put the JUnit note in a list of user properties once, keeping the larger sleep.

    Args:
        properties: A test's or a report's user properties, changed in place.
        note_property: The note, (``JUNIT_PROPERTY``, seconds slept).

    """
    for index, (name, value) in enumerate(properties):
        if name == JUNIT_PROPERTY:
            if isinstance(value, float) and value < note_property[1]:
                properties[index] = note_property
            return
    properties.append(note_property)


def failure_note(*, slept_seconds: float) -> str:
    """Return the line a failing test's report gets.

    Args:
        slept_seconds: How long the host slept during the test.

    Returns:
        The line.

    """
    return f'the host slept during this test ({slept_seconds:.1f} s): rerun it'


def session_line(*, slept_seconds: float, noted_tests: int) -> str:
    """Return the line a run that spanned a sleep ends with.

    Args:
        slept_seconds: How long the host slept during the run.
        noted_tests: How many failing tests carry the note (a test failing in its call and its
            teardown counts once).

    Returns:
        The line.

    """
    opening = f'host sleep: the host slept {slept_seconds:.1f} s during this run'
    if not noted_tests:
        return f'{opening}; no failing test spanned it'
    return (
        f'{opening}, and {noted_tests} failing test(s) spanned it ("{REPORT_SECTION}" section): '
        'a deadline in host time may have run out asleep; rerun them'
    )


def undetected_line(*, error: Exception) -> str:
    """Return the line a run writes, once, when the host's clocks cannot be read.

    Args:
        error: What reading them raised.

    Returns:
        The line.

    """
    return (
        f'host sleep: not detected on this host (its clocks could not be read: {error!r}); '
        'failing tests carry no host-sleep note\n'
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
        # The failing tests whose reports carry the note, by node id
        self.noted_tests: set[str] = set()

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

    # tryfirst: the outermost wrapper, so it sees the report as pytest's skipping plugin left it
    # (a failing xfail test is already "skipped"); an inner wrapper would note an xfail
    @pytest.hookimpl(wrapper=True, tryfirst=True)
    def pytest_runtest_makereport(
        self, item: pytest.Item
    ) -> Generator[None, pytest.TestReport, pytest.TestReport]:
        """Give a failing report the note when the host slept since the test started.

        The note is a ``REPORT_SECTION`` section (the terminal's failure output) and a
        ``JUNIT_PROPERTY`` user property (the JUnit XML: pytest writes the user properties of
        the test's teardown report there, a copy of the test's list made with that report).

        Returns:
            The report, with the note when the host slept.

        Yields:
            To the report's making.

        """
        report = yield
        start = item.stash.get(TEST_START, None)
        if report.failed and start is not None:
            slept = self.slept_since(start=start)
            if slept:
                report.sections.append((REPORT_SECTION, failure_note(slept_seconds=slept)))
                # On the test's list, which its teardown report copies (pytest's JUnit XML reads
                # that report), and on this report's own copy (a teardown error's report is that
                # one), once each. A test failing in its call and again in its teardown is two
                # JUnit elements: the failure keeps its window so far, the error gets the larger
                # sleep, its window up to the teardown
                note_property = (JUNIT_PROPERTY, round(slept, 1))
                for properties in (item.user_properties, report.user_properties):
                    keep_larger_note(properties=properties, note_property=note_property)
        return report

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        """Count the failing tests whose reports carry the note (its own, or a worker's)."""
        if report.failed and any(name == REPORT_SECTION for name, _ in report.sections):
            self.noted_tests.add(report.nodeid)

    def pytest_terminal_summary(
        self, terminalreporter: pytest.TerminalReporter, config: pytest.Config
    ) -> None:
        """End a run that spanned a sleep with one line (never in an xdist worker)."""
        if self.session_start is None or hasattr(config, 'workerinput'):
            return
        slept = self.slept_since(start=self.session_start)
        if slept:
            terminalreporter.write_line(
                session_line(slept_seconds=slept, noted_tests=len(self.noted_tests)),
                yellow=True,
                bold=True,
            )


def say_once(*, config: pytest.Config, line: str) -> None:
    """Write a line to the standard error the run started with, from the controller only.

    Args:
        config: The run's configuration.
        line: The line, ending in a newline.

    """
    if hasattr(config, 'workerinput'):
        return
    descriptor = original_standard_error(config=config)
    try:
        with contextlib.suppress(OSError):
            os.write(descriptor, line.encode(errors='replace'))
    finally:
        os.close(descriptor)


def pytest_configure(config: pytest.Config) -> None:
    """Register the guard where the host's sleep can be read; elsewhere, nothing.

    One reading is taken first: a Python without a clock's constant (``AttributeError``) or a
    sandbox that refuses a clock (``OSError``) registers nothing and says so once, rather than
    failing every test's report. Windows (no reader) registers nothing silently: documented.
    """
    if config.pluginmanager.has_plugin(PLUGIN_NAME):
        return
    try:
        reader = host_sleep_reader()
        if reader is not None:
            reader()
    except (AttributeError, OSError) as error:
        say_once(config=config, line=undetected_line(error=error))
        return
    if reader is None:
        return
    config.pluginmanager.register(HostSleepGuard(read_slept_seconds=reader), name=PLUGIN_NAME)
