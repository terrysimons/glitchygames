"""scripts/machine_load.py gives the load average, or None where the platform has none.

Three browser tools called ``os.getloadavg`` directly and crashed on Windows, which has no load
average (bugs/2026-12-29-browser-tools-read-the-load-average-windows-lacks.md). The helper is the
one place that asks, and the guard below fails any other file that calls ``os.getloadavg``.
"""

from __future__ import annotations

import ast
import os
import sys
from pathlib import Path

import pytest
from scripts import machine_load

from glitchygames.process import OutputCapture, run_command
from tests.ast_scanning import PROJECT_ROOT

GIT_TIMEOUT_SECONDS = 60
# The one file allowed to call os.getloadavg
HELPER = Path('scripts/machine_load.py')


class TestTheLoadAverage:
    """The helper answers the platform's load average, or None where there is none."""

    def test_windows_has_no_load_average(self, mocker):
        """On Windows the helper answers None, and the one-minute figure is None too."""
        mocker.patch.object(machine_load.sys, 'platform', 'win32')

        assert machine_load.load_averages() is None
        assert machine_load.one_minute_load() is None

    @pytest.mark.skipif(sys.platform == 'win32', reason='Windows has no os.getloadavg')
    def test_a_posix_system_answers_its_three_averages(self, mocker):
        """Elsewhere the helper answers the three averages and the first is the one-minute one."""
        mocker.patch.object(machine_load.os, 'getloadavg', return_value=(4.25, 3.0, 2.0))

        assert machine_load.load_averages() == (4.25, 3.0, 2.0)
        assert machine_load.one_minute_load() == pytest.approx(4.25)

    @pytest.mark.parametrize(
        ('load', 'text'), [(None, 'n/a'), (0.0, '0.0'), (12.349, '12.3'), (155.96, '156.0')]
    )
    def test_a_report_writes_one_decimal_or_n_a(self, load, text):
        """A report line shows one decimal, or 'n/a' where the platform has no load average."""
        assert machine_load.format_load(load=load) == text


def _python_files_tracked() -> list[Path]:
    """Every tracked Python file, relative to the project root (as the process guard lists them)."""
    completed = run_command(
        command=['git', 'ls-files', '-z', '--', '*.py'],
        environment=os.environ,
        working_directory=PROJECT_ROOT,
        capture_output=OutputCapture.APART,
        timeout_seconds=GIT_TIMEOUT_SECONDS,
    )
    return [Path(name) for name in completed.stdout.split('\0') if name]


def _getloadavg_calls(*, source: str) -> list[int]:
    """Line numbers where the source reads ``os.getloadavg`` (a call or a reference)."""
    tree = ast.parse(source)
    return sorted(
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute)
        and node.attr == 'getloadavg'
        and isinstance(node.value, ast.Name)
        and node.value.id == 'os'
    )


def test_only_the_helper_reads_os_getloadavg():
    """No tracked Python file but scripts/machine_load.py reads ``os.getloadavg``.

    Windows has no load average, so a direct read crashes there; ask scripts/machine_load.py.
    """
    offenders = [
        f'{path.as_posix()}:{line}'
        for path in _python_files_tracked()
        if path not in {HELPER, Path('tests/test_machine_load.py')}
        for line in _getloadavg_calls(source=(PROJECT_ROOT / path).read_text(encoding='utf-8'))
    ]

    assert offenders == [], (
        'read the load average through scripts/machine_load.py (Windows has none): '
        + ', '.join(offenders)
    )


def test_the_guard_finds_a_direct_read():
    """The guard's scan finds ``os.getloadavg`` read directly, called or not (a planted defect)."""
    planted = 'import os\nload = os.getloadavg()[0]\nreader = os.getloadavg\n'

    assert _getloadavg_calls(source=planted) == [2, 3]
    assert _getloadavg_calls(source='import os\nload = os.cpu_count()\n') == []
