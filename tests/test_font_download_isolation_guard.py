"""The test harness's promise that no test downloads a font (tests/harness.py).

A font download is a network request to a third party. The harness sets
``GLITCHYGAMES_FONT_DOWNLOADS`` to ``never`` for the whole session, whatever a developer's shell
exports, and children inherit it, so a child process of a test never reaches the network either.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from glitchygames.fonts.downloads import FONT_DOWNLOADS_VARIABLE
from glitchygames.process import OutputCapture, run_command
from tests.leaked_state_guard import environment_holds

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SUBPROCESS_TIMEOUT_SECONDS = 120.0
# Loads the harness as the suite does, then reads the variable the gate reads
ASK_WHAT_THE_VARIABLE_IS = """
import os
import tests.harness
print(os.environ.get('GLITCHYGAMES_FONT_DOWNLOADS'))
"""


def test_this_suites_font_downloads_are_never():
    """In this run, the variable says no download happens."""
    assert environment_holds(name=FONT_DOWNLOADS_VARIABLE, value='never')


def test_the_harness_says_never_whatever_the_shell_exports():
    """A shell exporting another value, and the harness still wins, in a child as well."""
    environment = {**os.environ, FONT_DOWNLOADS_VARIABLE: 'always'}

    result = run_command(
        command=[sys.executable, '-c', ASK_WHAT_THE_VARIABLE_IS],
        environment=environment,
        timeout_seconds=SUBPROCESS_TIMEOUT_SECONDS,
        capture_output=OutputCapture.APART,
        working_directory=PROJECT_ROOT,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines()[-1] == 'never'
