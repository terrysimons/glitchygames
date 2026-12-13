"""A run started with a stop signal ignored stops at its start (tests/inherited_signals_guard.py).

2026-11-20 to 2026-12-11: every run launched with ``cmd &`` started with SIGINT ignored, and the
three tests that stop a child with SIGINT failed together, read as "under load"
(bugs/2026-11-29-process-stop-tests-failed-once-under-heavy-load.md).
"""

from __future__ import annotations

import contextlib
import signal
from pathlib import Path

import pytest

from tests.inherited_signals_guard import ignored_stop_signals, ignored_stop_signals_message
from tests.signal_handlers import (
    IGNORED_SIGNALS_REACH_A_CHILD_ON_POSIX_ONLY,
    sigint_as_launched,
)

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SUBPROCESS_TIMEOUT_SECONDS = 120.0
ONE_TEST = """
def test_nothing():
    pass
"""


def test_this_run_started_with_no_stop_signal_ignored():
    """The run these tests are in passed the check at its start."""
    assert ignored_stop_signals() == []


@pytest.mark.parametrize(
    ('ignored', 'named'),
    [
        (('SIGINT',), ['SIGINT']),
        (('SIGTERM',), ['SIGTERM']),
        (('SIGTERM', 'SIGINT'), ['SIGINT', 'SIGTERM']),
    ],
    ids=['sigint', 'sigterm', 'both'],
)
def test_each_ignored_stop_signal_is_named(ignored, named):
    """SIGINT and SIGTERM, each named when ignored, in that order."""
    with contextlib.ExitStack() as handlers:
        for name in ignored:
            number = getattr(signal, name)
            handlers.callback(signal.signal, number, signal.signal(number, signal.SIG_IGN))

        found = ignored_stop_signals()

    assert found == named


def test_the_message_names_the_signal_the_cause_and_the_launch_to_use():
    """The run is told what was ignored, the usual launch that does it, and the one to use."""
    message = ignored_stop_signals_message(names=['SIGINT'])

    assert message.startswith('This test run started with SIGINT ignored. ')
    assert "'cmd &'" in message
    assert 'run_in_background' in message


# How the end-to-end runs run their test: in one process (xdist off), or under xdist with two
# workers, where the harness's session start must stop the run before any worker is spawned
XDIST_MODES = pytest.mark.parametrize(
    'xdist_arguments', [('-p', 'no:xdist'), ('-n', '2')], ids=['no-xdist', 'two-workers']
)


def run_one_test_through_the_harness(
    *,
    pytester: pytest.Pytester,
    monkeypatch: pytest.MonkeyPatch,
    sigint_ignored: bool,
    xdist_arguments: tuple[str, ...],
) -> pytest.RunResult:
    """Run one empty test in a fresh pytest that loads the harness, started with SIGINT as asked.

    Args:
        pytester: Where the run's files go.
        monkeypatch: Sets the run's environment.
        sigint_ignored: Start the run with SIGINT ignored, as ``cmd &`` would.
        xdist_arguments: ``-p no:xdist``, or ``-n`` and the worker count.

    Returns:
        The run's result.

    """
    monkeypatch.setenv('PYTHONPATH', str(PROJECT_ROOT))
    monkeypatch.setenv('SDL_VIDEODRIVER', 'dummy')
    monkeypatch.setenv('SDL_AUDIODRIVER', 'dummy')
    pytester.makeconftest("pytest_plugins = ['tests.harness']")
    tests = pytester.makepyfile(test_one=ONE_TEST)
    with sigint_as_launched(ignored=sigint_ignored):
        return pytester.runpytest_subprocess(
            '-c',
            str(PROJECT_ROOT / 'pyproject.toml'),
            '--rootdir',
            str(pytester.path),
            '--confcutdir',
            str(pytester.path),
            '-p',
            'no:cacheprovider',
            *xdist_arguments,
            '-p',
            'no:randomly',
            '-o',
            'addopts=',
            str(tests),
            timeout=SUBPROCESS_TIMEOUT_SECONDS,
        )


@IGNORED_SIGNALS_REACH_A_CHILD_ON_POSIX_ONLY
@XDIST_MODES
def test_a_run_started_with_sigint_ignored_stops_once_with_the_cause(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch, xdist_arguments
) -> None:
    """Started as ``cmd &`` starts it: no test runs, and the cause and fix are said once.

    Under xdist, before any worker is spawned: none is named in the output. POSIX only: on Windows
    the run would start with SIGINT at its default whatever this process ignores.
    """
    result = run_one_test_through_the_harness(
        pytester=pytester,
        monkeypatch=monkeypatch,
        sigint_ignored=True,
        xdist_arguments=xdist_arguments,
    )
    output = result.stdout.str() + result.stderr.str()

    assert result.ret == pytest.ExitCode.USAGE_ERROR
    result.stdout.fnmatch_lines(['*started with SIGINT ignored*cmd &*run_in_background*'])
    # pytest reports an Exit's reason once on each stream: one stop, said once
    assert result.stdout.str().count('started with SIGINT ignored') == 1
    assert result.stderr.str().count('started with SIGINT ignored') <= 1
    assert 'test_nothing' not in output
    assert 'gw0' not in output
    assert 'workers' not in output


@XDIST_MODES
def test_a_run_started_with_sigint_at_its_default_runs(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch, xdist_arguments
) -> None:
    """The same run, started with SIGINT at its default, runs its test (on a worker under -n)."""
    result = run_one_test_through_the_harness(
        pytester=pytester,
        monkeypatch=monkeypatch,
        sigint_ignored=False,
        xdist_arguments=xdist_arguments,
    )

    result.assert_outcomes(passed=1)
    assert 'ignored' not in result.stdout.str()
    if '-n' in xdist_arguments:
        # The run did go through xdist, so the ignored run's silence about workers means something
        assert '2 workers' in result.stdout.str()
