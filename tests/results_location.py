"""Pytest plugin: a run's output files go to the repository root, whatever folder it started in.

Two outputs are named by relative paths and so followed the folder the run started in: the JUnit
report (``--junitxml=test-results/junit.xml`` in addopts) and coverage's data file (``.coverage``).
A run started inside a member's tests folder wrote both there, in the source tree, where they can
be committed by mistake or picked up by a package's file patterns
(bugs/2026-12-13-test-results-were-written-inside-the-source-tree.md).

Loaded with ``-p tests.results_location`` in the repository's addopts, so it is in place before
pytest-cov starts coverage (that plugin's ``pytest_load_initial_conftests`` runs first of the
ones that are not wrappers; this one wraps it). Both are anchored on pytest's rootdir, the folder
of the ``pyproject.toml`` that holds the settings.

An explicit absolute path, and an explicit ``COVERAGE_FILE`` (the Linux CI container sets one),
are left as they are.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from collections.abc import Generator

COVERAGE_FILE_VARIABLE = 'COVERAGE_FILE'
COVERAGE_FILE_NAME = '.coverage'
JUNIT_OPTION_PREFIX = '--junitxml='


def anchored_junit_option(*, option: str, root: Path) -> str:
    """Return a ``--junitxml=PATH`` option with a relative PATH made relative to the root.

    Args:
        option: One command-line argument.
        root: The folder a relative report path is anchored on.

    Returns:
        The option with its path anchored, or the argument as it was when it is not a
        ``--junitxml=`` option or its path is already absolute.

    """
    if not option.startswith(JUNIT_OPTION_PREFIX):
        return option
    report_path = Path(option.removeprefix(JUNIT_OPTION_PREFIX))
    if report_path.is_absolute():
        return option
    return f'{JUNIT_OPTION_PREFIX}{root / report_path}'


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_load_initial_conftests(
    early_config: pytest.Config,
    args: list[str],
) -> Generator[None]:
    """Anchor the report path and coverage's data file on the rootdir, before coverage starts.

    Args:
        early_config: The configuration, its rootdir already found.
        args: The command line with the addopts in it; changed in place, as pytest goes on to
            parse this very list.

    Yields:
        Once, to let the other plugins' hooks run.

    """
    root = early_config.rootpath
    args[:] = [anchored_junit_option(option=option, root=root) for option in args]
    os.environ.setdefault(COVERAGE_FILE_VARIABLE, str(root / COVERAGE_FILE_NAME))
    return (yield)
