"""Tests for tests/host_sleep_guard.py: a failing test whose window held a host sleep says so.

The host's sleep is a stand-in reader (a clock that reports a sleep on every read, or never, or
a scripted list of readings), so nothing here sleeps the machine; one test reads the real clocks
to show the detector works here.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from tests.host_sleep_guard import (
    JUNIT_PROPERTY,
    PLUGIN_NAME,
    REPORT_SECTION,
    SLEEP_THRESHOLD_SECONDS,
    HostSleepGuard,
    failure_note,
    host_sleep_reader,
    session_line,
)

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


@pytest.fixture
def broken_teardown():
    yield
    raise RuntimeError('the teardown failed')


def test_passes():
    pass


def test_fails():
    raise AssertionError('a deadline ran out')


def test_errors_in_setup(broken_fixture):
    pass


def test_errors_in_teardown(broken_teardown):
    pass


@pytest.mark.skip(reason='skipped on purpose')
def test_skipped():
    pass


@pytest.mark.xfail(reason='fails on purpose', strict=True)
def test_expected_to_fail():
    raise AssertionError('expected')
"""
# INNER_TESTS' outcomes, whatever the host did: the plugin changes none
INNER_OUTCOMES = {'passed': 2, 'failed': 1, 'errors': 2, 'skipped': 1, 'xfailed': 1}
# INNER_TESTS' reports: 3 phases each, but setup and teardown only for the setup error and the skip
INNER_REPORT_COUNT = 16
# The failing tests the stand-in's sleep notes: a call failure, a setup and a teardown error
NOTED_REPORTS = (
    ('test_fails', 'call'),
    ('test_errors_in_setup', 'setup'),
    ('test_errors_in_teardown', 'teardown'),
)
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


class ScriptedClock:
    """A stand-in for the host's sleep reader returning fixed readings, one per read, in order."""

    def __init__(self, *, readings: list[float]) -> None:
        """Hold the readings.

        Args:
            readings: Each read's value, in order; a read past the last fails the inner run.

        """
        self.readings = list(readings)
        self.reads = 0

    def __call__(self) -> float:
        """Return the next reading.

        Returns:
            Seconds.

        Raises:
            LookupError: When every reading was read (the plugin read more often than scripted).

        """
        if self.reads >= len(self.readings):
            message = f'read {self.reads + 1} of {len(self.readings)} scripted readings'
            raise LookupError(message)
        reading = self.readings[self.reads]
        self.reads += 1
        return reading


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
    pytester: pytest.Pytester,
    monkeypatch: pytest.MonkeyPatch,
    *,
    step: float,
    extra_arguments: tuple[str, ...] = (),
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
    result = pytester.runpytest_inprocess(
        *INNER_RUN_ARGUMENTS, *extra_arguments, plugins=[collector]
    )
    return result, collector.by_phase()


def test_a_failing_test_that_spanned_a_sleep_gets_the_note(pytester, monkeypatch):
    """A call failure and setup and teardown errors are noted; no outcome changes."""
    result, reports = run_inner_tests(pytester, monkeypatch, step=SLEEP_PER_READ_SECONDS)

    result.assert_outcomes(**INNER_OUTCOMES)
    note = failure_note(slept_seconds=SLEEP_PER_READ_SECONDS)
    for test_name, phase in NOTED_REPORTS:
        assert reports[test_name, phase].failed
        assert host_sleep_sections(reports[test_name, phase]) == [note], test_name
    assert 'the host slept during this test (30.0 s): rerun it' in result.stdout.str()


def test_skipped_and_xfail_reports_are_left_as_they_are(pytester, monkeypatch):
    """Across a sleep, a skipped and an xfail test keep their outcome and get no note.

    The xfail case holds because the plugin's report wrapper is ``tryfirst`` (outermost): an
    inner one sees the call's raw failure before pytest's skipping plugin makes it "skipped".
    """
    _, reports = run_inner_tests(pytester, monkeypatch, step=SLEEP_PER_READ_SECONDS)

    assert reports['test_skipped', 'setup'].skipped
    assert reports['test_expected_to_fail', 'call'].skipped
    assert hasattr(reports['test_expected_to_fail', 'call'], 'wasxfail')
    for test_name in ('test_skipped', 'test_expected_to_fail'):
        for (name, _), report in reports.items():
            if name == test_name:
                assert host_sleep_sections(report) == [], (test_name, report.when)


def test_a_passing_test_gets_no_note_even_across_a_sleep(pytester, monkeypatch):
    """Only a failing report is noted: a test that passed through a sleep has nothing to rerun."""
    _, reports = run_inner_tests(pytester, monkeypatch, step=SLEEP_PER_READ_SECONDS)

    for phase in ('setup', 'call', 'teardown'):
        assert host_sleep_sections(reports['test_passes', phase]) == []


def test_a_run_that_spanned_a_sleep_ends_with_one_line(pytester, monkeypatch):
    """The session line counts the failing tests that carry the note (three here)."""
    result, _ = run_inner_tests(pytester, monkeypatch, step=SLEEP_PER_READ_SECONDS)

    lines = [line for line in result.outlines if line.startswith('host sleep: ')]
    assert len(lines) == 1
    assert lines[0].startswith('host sleep: the host slept ')
    assert 'and 3 failing test(s) spanned it' in lines[0]


def test_a_noted_test_carries_the_sleep_in_the_junit_report(pytester, monkeypatch):
    """The JUnit XML gives a noted test a host_sleep_seconds property, and a passing one none."""
    result, _ = run_inner_tests(
        pytester, monkeypatch, step=SLEEP_PER_READ_SECONDS, extra_arguments=('--junitxml=j.xml',)
    )

    result.assert_outcomes(**INNER_OUTCOMES)
    junit = (pytester.path / 'j.xml').read_text(encoding='utf-8')
    testcases = {
        chunk.split(' name="', 1)[1].split('"', 1)[0]: chunk
        for chunk in junit.split('<testcase ')[1:]
    }
    property_text = f'<property name="{JUNIT_PROPERTY}" value="30.0"'
    assert property_text in testcases['test_fails']
    assert property_text in testcases['test_errors_in_teardown']
    assert JUNIT_PROPERTY not in testcases['test_passes']


# The inner run for the window tests: one passing test, then one failing in its call
WINDOW_TESTS = """
def test_one():
    pass


def test_two():
    raise AssertionError('a real failure')
"""
# The plugin's reads in that run, in order: the trial read at configure, the session's start,
# test_one's setup, test_two's setup, test_two's failing call report, the terminal summary
WINDOW_READS = ('trial', 'session', 'one setup', 'two setup', 'two call', 'summary')


def run_window_tests(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch, *, readings: list[float]
) -> tuple[pytest.RunResult, dict[tuple[str, str | None], pytest.TestReport], ScriptedClock]:
    """Run WINDOW_TESTS with the plugin reading ``readings`` (one per WINDOW_READS entry).

    Returns:
        The run's result, its reports by (test name, phase), and the clock (its read count).

    """
    clock = ScriptedClock(readings=readings)
    monkeypatch.setattr('tests.host_sleep_guard.host_sleep_reader', lambda: clock)
    pytester.makepyfile(test_inner_run=WINDOW_TESTS)
    collector = ReportCollector()
    result = pytester.runpytest_inprocess(*INNER_RUN_ARGUMENTS, plugins=[collector])
    return result, collector.by_phase(), clock


def test_a_sleep_before_a_test_started_does_not_note_its_failure(pytester, monkeypatch):
    """A sleep between test_one's setup and test_two's setup is not test_two's.

    A real failure after a sleep earlier in the run must not be waved off as "rerun it"; the run
    still ends with the session line.
    """
    result, reports, clock = run_window_tests(
        pytester, monkeypatch, readings=[0.0, 0.0, 0.0, 100.0, 100.0, 100.0]
    )

    result.assert_outcomes(passed=1, failed=1)
    assert clock.reads == len(WINDOW_READS)
    assert host_sleep_sections(reports['test_two', 'call']) == []
    assert 'host sleep: the host slept 100.0 s during this run; no failing test spanned it' in (
        result.outlines
    )


def test_a_sleep_inside_a_test_notes_its_failure(pytester, monkeypatch):
    """A sleep between test_two's setup and its call report is test_two's."""
    result, reports, clock = run_window_tests(
        pytester, monkeypatch, readings=[0.0, 0.0, 0.0, 0.0, 100.0, 100.0]
    )

    result.assert_outcomes(passed=1, failed=1)
    assert clock.reads == len(WINDOW_READS)
    assert host_sleep_sections(reports['test_two', 'call']) == [failure_note(slept_seconds=100.0)]


def test_without_a_sleep_nothing_is_noted(pytester, monkeypatch):
    """A host that never slept: failures are reported as they are, and no session line."""
    result, reports = run_inner_tests(pytester, monkeypatch, step=0.0)

    result.assert_outcomes(**INNER_OUTCOMES)
    assert len(reports) == INNER_REPORT_COUNT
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


def refusing_clock() -> float:
    """A clock a sandbox refuses (``clock_gettime`` raising).

    Raises:
        OSError: Always.

    """
    message = 'the sandbox refuses this clock'
    raise OSError(message)


def missing_constant_reader() -> None:
    """A Python built without a clock's constant (``time.CLOCK_BOOTTIME`` missing).

    Raises:
        AttributeError: Always.

    """
    message = "module 'time' has no attribute 'CLOCK_BOOTTIME'"
    raise AttributeError(message)


@pytest.mark.parametrize(
    ('reader_factory', 'error_name'),
    [(lambda: refusing_clock, 'OSError'), (missing_constant_reader, 'AttributeError')],
    ids=['refused clock', 'missing constant'],
)
def test_where_the_clocks_cannot_be_read_the_run_goes_on_and_says_so(
    pytester, monkeypatch, capfd, reader_factory, error_name
):
    """No guard, every test runs as it would, and one line says the sleep is not detected."""
    monkeypatch.setattr('tests.host_sleep_guard.host_sleep_reader', reader_factory)
    pytester.makepyfile(
        test_inner_run=(
            'def test_no_guard(request):\n'
            f'    assert not request.config.pluginmanager.has_plugin({PLUGIN_NAME!r})\n'
            'def test_fails():\n'
            "    raise AssertionError('a real failure')\n"
        )
    )

    result = pytester.runpytest_inprocess(*INNER_RUN_ARGUMENTS)

    result.assert_outcomes(passed=1, failed=1)
    error_output = capfd.readouterr().err
    assert error_output.count('host sleep: not detected on this host') == 1
    assert error_name in error_output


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
        '--no-cov', '-o', 'addopts=', '--assert=plain', '--junitxml=j.xml',
    )  # fmt: skip

    result.assert_outcomes(**INNER_OUTCOMES)
    output = result.stdout.str()
    assert 'warnings' not in output
    assert output.count('the host slept during this test (30.0 s): rerun it') == len(NOTED_REPORTS)
    lines = [line for line in result.outlines if line.startswith('host sleep: ')]
    assert len(lines) == 1
    assert 'and 3 failing test(s) spanned it' in lines[0]
    junit = (pytester.path / 'j.xml').read_text(encoding='utf-8')
    assert junit.count(f'<property name="{JUNIT_PROPERTY}" value="30.0"') == len(NOTED_REPORTS)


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
    assert session_line(slept_seconds=7.0, noted_tests=2) == (
        'host sleep: the host slept 7.0 s during this run, and 2 failing test(s) spanned it '
        '("host sleep" section): a deadline in host time may have run out asleep; rerun them'
    )
    assert session_line(slept_seconds=7.0, noted_tests=0) == (
        'host sleep: the host slept 7.0 s during this run; no failing test spanned it'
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
