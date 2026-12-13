"""One shared way to run an inner pytest in a fresh interpreter, for tests of the harness.

The flags came from tests/world/test_mock_isolation.py, which copied each comment; every test
that checks the harness or a plugin by running pytest on a generated test file uses this instead:

- A fresh interpreter, so nothing earlier on the worker has loaded the modules under test.
- The project's pytest settings (warnings are errors) without its addopts (xdist, coverage,
  junit); the harness is loaded as a plugin so its fixtures and resets apply.
- The rootdir and the confcutdir are the test's own directory, not the project's (where ``-c``
  alone would put them). Collection builds a directory node for every parent of the test file
  inside the confcutdir, which defaults to the config file's directory, and a parent counts as
  inside unless it is an ancestor of the project's: so the system temp directory was listed
  (pytest's _pytest/main.py, Session.collect), and on Windows another worker's temporary
  directory (replay-metrics-*) vanished between the listing and its lstat (FileNotFoundError
  while collecting, CircleCI build 2730; BUGS.md #259). The rootdir alone did not stop it.
- The inner tests run in their written order (pytest-randomly is blocked by the project's
  addopts, which ``-o addopts=`` clears, and is switched off by name as well).
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

    import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
HARNESS_PLUGIN = 'tests.harness'
DEFAULT_TIMEOUT_SECONDS = 120


def run_inner_pytest(
    *,
    pytester: pytest.Pytester,
    arguments: Sequence[str],
    plugins: Sequence[str] = (HARNESS_PLUGIN,),
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
) -> pytest.RunResult:
    """Run pytest on the pytester's files in a fresh interpreter with the shared inner flags.

    Args:
        pytester: The pytester whose directory is the inner run's rootdir and confcutdir.
        arguments: What follows the shared flags: test files, ``-rE``, coverage options.
        plugins: Plugin modules loaded with ``-p``; the harness by default, none for a test of
            the harness's own session start (loaded from a conftest there).
        timeout_seconds: How long the inner run may take.

    Returns:
        The inner run's result.

    """
    plugin_arguments = [argument for plugin in plugins for argument in ('-p', plugin)]
    return pytester.runpytest_subprocess(
        '-c',
        str(PROJECT_ROOT / 'pyproject.toml'),
        '--rootdir',
        str(pytester.path),
        '--confcutdir',
        str(pytester.path),
        *plugin_arguments,
        '-p',
        'no:cacheprovider',
        '-p',
        'no:xdist',
        '-p',
        'no:randomly',
        '-o',
        'addopts=',
        *arguments,
        timeout=timeout_seconds,
    )
