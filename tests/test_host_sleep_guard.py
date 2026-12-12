"""Tests for tests/host_sleep_guard.py: a failing test whose window held a host sleep says so.

The host's sleep is a stand-in reader (a clock that reports a sleep on every read, or never), so
nothing here sleeps the machine; one test reads the real clocks to show the detector works here.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from tests.host_sleep_guard import (
    PLUGIN_NAME,
    REPORT_SECTION,
    SLEEP_THRESHOLD_SECONDS,
    HostSleepGuard,
    failure_note,
    host_sleep_reader,
    session_line,
)

if TYPE_CHECKING:
    import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
# The stand-in's sleep on each read: every window between two reads holds this much
SLEEP_PER_READ_SECONDS = 30.0
INNER_RUN_ARGUMENTS = (
    '-p',
    'tests.host_sleep_guard',
    '-p',
    'no:randomly',
    '-n',
    '0',
    '--no-cov',
    '--assert=plain',
)
INNER_TESTS = """
import pytest


@pytest.fixture
def broken_fixture():
    raise RuntimeError('the fixture failed')


def test_passes():
    pass


def test_fails():
    raise AssertionError('a deadline ran out')


def test_errors_in_setup(broken_fixture):
    pass
"""
# Platforms whose host sleep the plugin reads (the module docstring says why each pair)
DETECTED_PLATFORMS = ('darwin', 'linux')


class SleepingClock:
    """A stand-in for the host's sleep reader: the host slept ``step`` seconds before each read."""

    def __init__(self, *, step: float) -> None:
        """Start at no sleep.

        Args:
            step: Seconds of sleep added before each read (0.0: the host never sleeps).

        """
        self.step = step
        self.total = 0.0

    def __call__(self) -> float:
        """Return the sleep so far, a step more than the last read.

        Returns:
            Seconds.

        """
        self.total += self.step
        return self.total


class ReportCollector:
    """A plugin for an inner run: keeps each report as pytest logs it (sections made by then)."""

    def __init__(self) -> None:
        """Start with no reports."""
        self.reports: list[pytest.TestReport] = []

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        """Keep a report."""
        self.reports.append(report)

    def by_phase(self) -> dict[tuple[str, str | None], pytest.TestReport]:
        """Return the reports by (test name, phase).

        Returns:
            The reports.

        """
        return {(report.nodeid.rsplit('::', 1)[-1], report.when): report for report in self.reports}


def host_sleep_sections(report: pytest.TestReport) -> list[str]:
    """Return the host sleep sections a report carries.

    Returns:
        Their contents.

    """
    return [content for name, content in report.sections if name == REPORT_SECTION]


def run_inner_tests(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch, *, step: float
) -> tuple[pytest.RunResult, dict[tuple[str, str | None], pytest.TestReport]]:
    """Run INNER_TESTS in process with the plugin reading a SleepingClock of ``step``.

    Returns:
        The run's result, and its reports by (test name, phase).

    """
    monkeypatch.setattr(
        'tests.host_sleep_guard.host_sleep_reader', lambda: SleepingClock(step=step)
    )
    pytester.makepyfile(test_inner_run=INNER_TESTS)
    collector = ReportCollector()
    result = pytester.runpytest_inprocess(*INNER_RUN_ARGUMENTS, plugins=[collector])
    return result, collector.by_phase()


def test_a_failing_test_that_spanned_a_sleep_gets_the_note(pytester, monkeypatch):
    """A failure in the call and an error in setup are noted; neither is made a pass or a skip."""
    result, reports = run_inner_tests(pytester, monkeypatch, step=SLEEP_PER_READ_SECONDS)

    result.assert_outcomes(passed=1, failed=1, errors=1)
    note = failure_note(slept_seconds=SLEEP_PER_READ_SECONDS)
    assert host_sleep_sections(reports['test_fails', 'call']) == [note]
    assert host_sleep_sections(reports['test_errors_in_setup', 'setup']) == [note]
    assert 'the host slept during this test (30.0 s): rerun it' in result.stdout.str()


def test_a_passing_test_gets_no_note_even_across_a_sleep(pytester, monkeypatch):
    """Only a failing report is noted: a test that passed through a sleep has nothing to rerun."""
    _, reports = run_inner_tests(pytester, monkeypatch, step=SLEEP_PER_READ_SECONDS)

    for phase in ('setup', 'call', 'teardown'):
        assert host_sleep_sections(reports['test_passes', phase]) == []


def test_a_run_that_spanned_a_sleep_ends_with_one_line(pytester, monkeypatch):
    """The session line names the failing reports that carry the note (two here)."""
    result, _ = run_inner_tests(pytester, monkeypatch, step=SLEEP_PER_READ_SECONDS)

    lines = [line for line in result.outlines if line.startswith('host sleep: ')]
    assert len(lines) == 1
    assert lines[0].startswith('host sleep: the host slept ')
    assert 'and 2 failing report(s) spanned it' in lines[0]


def test_without_a_sleep_nothing_is_noted(pytester, monkeypatch):
    """A host that never slept: failures are reported as they are, and no session line."""
    result, reports = run_inner_tests(pytester, monkeypatch, step=0.0)

    result.assert_outcomes(passed=1, failed=1, errors=1)
    assert len(reports) == 8
    assert all(host_sleep_sections(report) == [] for report in reports.values())
    assert not any(line.startswith('host sleep: ') for line in result.outlines)
    assert 'the host slept' not in result.stdout.str()


def test_where_the_sleep_is_unreadable_no_guard_is_registered(pytester, monkeypatch):
    """Windows (no reader): the plugin registers nothing."""
    monkeypatch.setattr('tests.host_sleep_guard.host_sleep_reader', lambda: None)
    pytester.makepyfile(
        test_inner_run=(
            'def test_no_guard(request):\n'
            f'    assert not request.config.pluginmanager.has_plugin({PLUGIN_NAME!r})\n'
        )
    )

    result = pytester.runpytest_inprocess(*INNER_RUN_ARGUMENTS)

    result.assert_outcomes(passed=1)


FAKE_SLEEP_PLUGIN = f"""
import tests.host_sleep_guard


class SleepingClock:
    def __init__(self):
        self.total = 0.0

    def __call__(self):
        self.total += {SLEEP_PER_READ_SECONDS}
        return self.total


tests.host_sleep_guard.host_sleep_reader = SleepingClock
"""


def test_under_xdist_the_note_reaches_the_controller(pytester, monkeypatch):
    """A worker's note travels with its report, and the controller writes the one session line.

    A child run (its workers are processes of their own, which an in-process patch would not
    reach): the stand-in reader is a plugin module each process loads before the guard.
    """
    pytester.makepyfile(fake_sleep=FAKE_SLEEP_PLUGIN, test_inner_run=INNER_TESTS)
    monkeypatch.setenv('PYTHONPATH', f'{PROJECT_ROOT}{os.pathsep}{pytester.path}')

    result = pytester.runpytest_subprocess(
        '-p', 'fake_sleep', '-p', 'tests.host_sleep_guard', '-p', 'no:randomly', '-n', '2',
        '--no-cov', '-o', 'addopts=', '--assert=plain',
    )  # fmt: skip

    result.assert_outcomes(passed=1, failed=1, errors=1)
    output = result.stdout.str()
    assert 'warnings' not in output
    assert output.count('the host slept during this test (30.0 s): rerun it') == 2
    lines = [line for line in result.outlines if line.startswith('host sleep: ')]
    assert len(lines) == 1
    assert 'and 2 failing report(s) spanned it' in lines[0]


def test_sleep_below_the_threshold_is_clock_jitter():
    """Less than SLEEP_THRESHOLD_SECONDS between two readings is no sleep."""
    guard = HostSleepGuard(read_slept_seconds=SleepingClock(step=SLEEP_THRESHOLD_SECONDS / 2))

    assert guard.slept_since(start=0.0) == 0.0
    assert guard.slept_since(start=0.0) == SLEEP_THRESHOLD_SECONDS


def test_the_lines_say_what_happened_and_what_to_do():
    """The note and the session line, word for word, as the brief set them."""
    assert failure_note(slept_seconds=12.345) == (
        'the host slept during this test (12.3 s): rerun it'
    )
    assert session_line(slept_seconds=7.0, annotated_failures=0) == (
        'host sleep: the host slept 7.0 s during this run, and 0 failing report(s) spanned it '
        '("host sleep" section): a deadline in host time may have run out asleep; rerun them'
    )


def test_the_real_detector_reads_this_hosts_clocks():
    """Here (macOS, Linux) the reader reads the two clocks; their gap never shrinks.

    No sleep can be made in a test, so this shows only that the clocks are there and readable
    and that, with no sleep between two reads, the gap stays within the jitter.
    """
    reader = host_sleep_reader()
    if sys.platform not in DETECTED_PLATFORMS:
        assert reader is None
        return
    assert reader is not None
    first = reader()
    second = reader()

    assert first >= 0.0
    assert abs(second - first) < SLEEP_THRESHOLD_SECONDS
