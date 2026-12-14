"""Pytest plugin: a run's output files go to the repository root, whatever folder it started in.

Four outputs are named by paths relative to the working directory, so they followed the folder the
run started in: the JUnit report (``--junitxml=test-results/junit.xml`` in addopts), coverage's
data file (``.coverage``), Hypothesis's storage (``.hypothesis/``, written by every ``@given``
run) and pytest-benchmark's storage (``.benchmarks/``). A run started inside a member's tests
folder wrote them there, in the source tree, where they can be committed by mistake or picked up
by a package's file patterns
(bugs/2026-12-13-test-results-were-written-inside-the-source-tree.md).

Loaded with ``-p tests.results_location`` in the repository's addopts, so it is in place before
pytest-cov starts coverage (that plugin's ``pytest_load_initial_conftests`` runs first of the
ones that are not wrappers; this one wraps it). All four are anchored on pytest's rootdir, the
folder of the ``pyproject.toml`` that holds the settings.

Nothing this plugin decides reaches a child process: coverage reads ``COVERAGE_FILE`` only when
a ``Coverage`` object is made, so the variable is in ``os.environ`` just while pytest-cov makes
its controller (and, in an xdist worker, its worker controller) and is removed again at once.
A child pytest run a test starts with ``--cov`` therefore keeps its own data file: with
``parallel = true`` its ``erase()`` would delete every ``<data file>.*`` beside the outer run's.
Hypothesis and pytest-benchmark are told in process (``set_hypothesis_home_dir``, the parsed
option), not through the environment.

An explicit absolute path, and an explicit ``COVERAGE_FILE`` (the Linux CI container sets one),
are left as they are.
"""

from __future__ import annotations

import contextlib
import os
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from hypothesis.configuration import set_hypothesis_home_dir, storage_directory

if TYPE_CHECKING:
    from collections.abc import Generator
    from pathlib import PurePath

COVERAGE_FILE_VARIABLE = 'COVERAGE_FILE'
COVERAGE_FILE_NAME = '.coverage'
HYPOTHESIS_STORAGE_VARIABLE = 'HYPOTHESIS_STORAGE_DIRECTORY'
WORKER_ATTRIBUTE = 'workerinput'
HYPOTHESIS_FOLDER_NAME = '.hypothesis'
FILE_STORAGE_PREFIX = 'file://'
STORAGE_SCHEME_SEPARATOR = '://'


def anchored_path(*, path: str | PurePath, root: PurePath) -> PurePath:
    """Return a path made relative to the root, an absolute one as it is.

    Args:
        path: A path, as the user or an option's default gave it.
        root: The folder a relative path is anchored on.

    Returns:
        The path, absolute.

    """
    return root / path


def anchored_benchmark_storage(*, storage: str, root: PurePath) -> str:
    """Return pytest-benchmark's storage URI with a relative file path anchored on the root.

    Args:
        storage: The ``--benchmark-storage`` value: ``file://PATH``, a bare path (taken as
            ``file://PATH``), or another scheme (Elasticsearch).
        root: The folder a relative path is anchored on.

    Returns:
        The URI with its file path anchored; another scheme as it was.

    """
    if STORAGE_SCHEME_SEPARATOR in storage and not storage.startswith(FILE_STORAGE_PREFIX):
        return storage
    path = storage.removeprefix(FILE_STORAGE_PREFIX)
    # ``file://`` plus the local path as the platform writes it, not ``Path.as_uri()``: pytest-
    # benchmark cuts the prefix off and hands the rest to ``Path`` (``load_storage``), and
    # ``file:///C:/dir`` would leave ``/C:/dir``, which is not a Windows path
    return f'{FILE_STORAGE_PREFIX}{anchored_path(path=path, root=root)}'


@contextlib.contextmanager
def coverage_data_file_named(*, root: Path) -> Generator[None]:
    """Name coverage's data file for the code inside, then take the variable away again.

    Args:
        root: The folder holding the data file.

    Yields:
        Once, with ``COVERAGE_FILE`` set to ``<root>/.coverage`` unless it was already set.

    """
    if COVERAGE_FILE_VARIABLE in os.environ:
        yield
        return
    os.environ[COVERAGE_FILE_VARIABLE] = str(root / COVERAGE_FILE_NAME)
    try:
        yield
    finally:
        del os.environ[COVERAGE_FILE_VARIABLE]


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_load_initial_conftests(early_config: pytest.Config) -> Generator[None]:
    """Name coverage's data file while pytest-cov makes the run's coverage controller.

    Args:
        early_config: The configuration, its rootdir already found.

    Returns:
        What the other plugins' hooks return.

    """
    with coverage_data_file_named(root=early_config.rootpath):
        return (yield)


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_sessionstart(session: pytest.Session) -> Generator[None]:
    """Name coverage's data file while pytest-cov starts an xdist worker's controller.

    Only in a worker (``config.workerinput`` exists there). In the controller, xdist starts the
    workers inside this very hook (``DSession.pytest_sessionstart``), and a variable set around
    it would be inherited by every worker for its whole life, reaching every child run a test
    starts (the first version of this wrapper did that: bugs/2026-12-13-test-results-were-written-
    inside-the-source-tree.md, round 2). The controller's own coverage controllers are made in
    ``pytest_load_initial_conftests``.

    Args:
        session: The session; its config holds the rootdir.

    Returns:
        What the other plugins' hooks return.

    """
    if not hasattr(session.config, WORKER_ATTRIBUTE):
        return (yield)
    with coverage_data_file_named(root=session.config.rootpath):
        return (yield)


@pytest.hookimpl(tryfirst=True)
def pytest_configure(config: pytest.Config) -> None:
    """Anchor the report path, Hypothesis's storage and pytest-benchmark's on the rootdir.

    Args:
        config: The configuration; ``option.xmlpath`` covers every spelling of the report option
            (``--junitxml=PATH``, ``--junitxml PATH``, ``--junit-xml``).

    """
    root = config.rootpath
    if config.option.xmlpath:
        # Expanded as pytest's own junitxml expands it (~ and $VARIABLE), before the test for an
        # absolute path
        expanded = Path(os.path.expandvars(config.option.xmlpath)).expanduser()
        config.option.xmlpath = str(anchored_path(path=expanded, root=root))
    if HYPOTHESIS_STORAGE_VARIABLE not in os.environ:
        # Hypothesis keeps the setting in a module global: leave it exactly as found
        previous_home = storage_directory(intent_to_write=False).home_directory
        set_hypothesis_home_dir(root / HYPOTHESIS_FOLDER_NAME)
        config.add_cleanup(lambda: set_hypothesis_home_dir(previous_home))
    benchmark_storage = getattr(config.option, 'benchmark_storage', None)
    if benchmark_storage:
        config.option.benchmark_storage = anchored_benchmark_storage(
            storage=benchmark_storage, root=root
        )
