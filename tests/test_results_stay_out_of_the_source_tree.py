"""A test run's output lands at the repository root, whatever folder it starts in.

``--junitxml=test-results/junit.xml``, coverage's ``.coverage``, Hypothesis's ``.hypothesis/`` and
pytest-benchmark's ``.benchmarks/`` are relative paths, and pytest, coverage and the two plugins
resolve them against the folder the run starts in: a run started inside a member's tests folder
(``cd src/apps/bitmappy/tests && uv run pytest``) wrote them there, inside the source tree
(bugs/2026-12-13-test-results-were-written-inside-the-source-tree.md).

These tests start a real pytest run, with the repository's own addopts that name an output or a
plugin, from a folder deep inside a throwaway project, and look for what the run wrote. They are
also the invariant: after a run started in a member's folder, nothing is new under that folder
but ``__pycache__``.
"""

from __future__ import annotations

import os
import shlex
import signal
import sys
import tomllib
from pathlib import Path, PurePath, PurePosixPath, PureWindowsPath
from typing import TYPE_CHECKING

import pytest
from hypothesis.configuration import set_hypothesis_home_dir, storage_directory

from glitchygames.process import ErrorOutput, StartOptions, start_command, stop_command
from tests.atomic_publish import PUBLISH_FILE_SOURCE
from tests.inner_pytest_run import PROJECT_ROOT
from tests.results_location import (
    COVERAGE_FILE_VARIABLE,
    anchored_benchmark_storage,
    anchored_path,
    pytest_configure,
    pytest_load_initial_conftests,
    pytest_sessionstart,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pytest_mock import MockerFixture

RUN_TIMEOUT_SECONDS = 120
# Where the run starts, relative to the throwaway project's root: a member's tests folder
START_FOLDER = Path('src', 'member', 'tests')
# Environment variables of the outer run that would steer the inner one
OUTER_RUN_ENVIRONMENT_PREFIXES = ('PYTEST_', 'COV_CORE', 'COVERAGE', 'GLITCHYGAMES_TEST')
SAMPLE_MODULE = 'def answer():\n    return 42\n'
# A passing test, and a Hypothesis one (it writes .hypothesis/ even when it passes)
SAMPLE_TEST = """
import os

from hypothesis import given, strategies

from sample_module import answer


def test_answer():
    assert answer() == 42


def test_no_coverage_file_variable_reaches_the_tests():
    inherited = os.environ.get('COVERAGE_FILE')
    expected = os.environ.get('COVERAGE_FILE_EXPECTED_BY_THE_TEST')
    assert inherited == expected


@given(strategies.integers())
def test_an_integer_is_an_integer(value):
    assert isinstance(value, int)
"""
# A test that plants a coverage data file of the outer run's (made after the outer run's own
# start erased the old ones) and then runs a child pytest with --cov, as tests do
# (tests/test_module_copies_guard.py): the child's erase() must leave the planted file alone
CHILD_COVERAGE_RUN_TEST = (
    PUBLISH_FILE_SOURCE
    + """
import os
import subprocess
import sys
from pathlib import Path

from sample_module import answer


def test_a_child_coverage_run_leaves_the_outer_runs_data_alone():
    root = Path(__file__).resolve().parents[3]
    planted = root / '.coverage.planted'
    inherited = os.environ.get('COVERAGE_FILE')
    assert inherited is None
    publish_file(planted, 'planted')
    child = root / 'child-project'
    finished = subprocess.run(
        [sys.executable, '-m', 'pytest', '--cov=child', '-p', 'no:xdist', str(child)],
        cwd=child,
        capture_output=True,
        text=True,
        check=False,
    )
    assert finished.returncode == 0, finished.stdout
    survived = planted.read_text() == 'planted'
    # Gone before the run ends: an xdist run combines every data file beside .coverage
    planted.unlink()
    assert survived
    assert answer() == 42
"""
)
# The child project that test starts pytest-cov in: coverage's parallel mode, as the repository's
CHILD_PROJECT_PYPROJECT = (
    '[tool.pytest.ini_options]\naddopts = "-p no:cacheprovider"\n'
    '[tool.coverage.run]\nparallel = true\n'
)


def repository_addopts() -> list[str]:
    """Return the repository's own addopts, split as a shell would."""
    pyproject = tomllib.loads((PROJECT_ROOT / 'pyproject.toml').read_text())
    return shlex.split(pyproject['tool']['pytest']['ini_options']['addopts'])


def output_addopts() -> list[str]:
    """Return the repository's addopts that decide where results go: its plugins and report.

    The rest of the repository's addopts (xdist, the 100% coverage over every member) do not
    fit a throwaway project.
    """
    addopts = repository_addopts()
    chosen: list[str] = []
    for position, option in enumerate(addopts):
        if option.startswith('--junitxml='):
            chosen.append(option)
        elif option == '-p':
            chosen.extend((option, addopts[position + 1]))
    return chosen


def everything_under(*, folder: Path) -> list[str]:
    """Return every file and folder under a folder, relative to it, but for ``__pycache__``."""
    return sorted(
        path.relative_to(folder).as_posix()
        for path in folder.rglob('*')
        if '__pycache__' not in path.parts
    )


def run_pytest_from(
    *,
    project: Path,
    start_folder: Path,
    extra_arguments: Sequence[str] = (),
    workers: int = 0,
    extra_environment: dict[str, str] | None = None,
) -> None:
    """Run the throwaway project's tests from a folder, with the repository's output addopts."""
    # workers=0: this process runs the tests; else xdist as the repository's addopts run it
    parallelism = ['-n', str(workers), '--dist', 'worksteal'] if workers else ['-p', 'no:xdist']
    addopts = [
        *output_addopts(),
        '--cov=sample_module',
        '--cov-fail-under=100',
        *parallelism,
        '-p',
        'no:randomly',
    ]
    (project / 'pyproject.toml').write_text(
        '[tool.pytest.ini_options]\n'
        f'addopts = "{shlex.join(addopts)}"\n'
        'pythonpath = ["."]\n'
        'testpaths = ["src/member/tests"]\n'
    )
    environment = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith(OUTER_RUN_ENVIRONMENT_PREFIXES)
    }
    environment.update(extra_environment or {})
    # The repository root, so the repository's plugin modules (tests.*) import as they do there
    environment['PYTHONPATH'] = os.pathsep.join([str(PROJECT_ROOT), str(project)])
    # As Ctrl-C ends a pytest run (stop_command), so its cleanup runs
    child = start_command(
        command=[sys.executable, '-m', 'pytest', *extra_arguments, str(project / START_FOLDER)],
        environment=environment,
        output=None,
        errors=ErrorOutput.WITH_OUTPUT,
        options=StartOptions(working_directory=start_folder),
    )
    try:
        output, _ = child.communicate(timeout=RUN_TIMEOUT_SECONDS)
    finally:
        if child.poll() is None:
            stop_command(process=child, first_signal=signal.SIGINT)
    assert child.returncode == 0, output


@pytest.fixture
def throwaway_project(tmp_path: Path) -> Path:
    """Return a project root with passing tests in a member's tests folder."""
    start_folder = tmp_path / START_FOLDER
    start_folder.mkdir(parents=True)
    (tmp_path / 'sample_module.py').write_text(SAMPLE_MODULE)
    (start_folder / 'test_sample.py').write_text(SAMPLE_TEST)
    return tmp_path


WORKER_COUNTS = pytest.mark.parametrize('workers', [0, 2], ids=['one process', 'two workers'])


@WORKER_COUNTS
def test_a_run_started_in_a_members_tests_folder_writes_nothing_under_src(
    throwaway_project: Path, workers: int
) -> None:
    """A run started in a members tests folder leaves nothing new under src."""
    run_pytest_from(
        project=throwaway_project, start_folder=throwaway_project / START_FOLDER, workers=workers
    )

    assert everything_under(folder=throwaway_project / 'src') == [
        'member',
        'member/tests',
        'member/tests/test_sample.py',
    ]


@WORKER_COUNTS
def test_a_run_started_in_a_members_tests_folder_writes_its_results_at_the_project_root(
    throwaway_project: Path, workers: int
) -> None:
    """A run started in a members tests folder writes all four outputs at the project root."""
    run_pytest_from(
        project=throwaway_project, start_folder=throwaway_project / START_FOLDER, workers=workers
    )

    assert (throwaway_project / 'test-results' / 'junit.xml').is_file()
    assert (throwaway_project / '.coverage').is_file()
    assert (throwaway_project / '.hypothesis').is_dir()
    assert (throwaway_project / '.benchmarks').is_dir()


def test_a_run_started_at_the_project_root_writes_the_same_files(throwaway_project: Path) -> None:
    """A run started at the project root writes its results there too."""
    run_pytest_from(project=throwaway_project, start_folder=throwaway_project)

    assert (throwaway_project / 'test-results' / 'junit.xml').is_file()
    assert (throwaway_project / '.coverage').is_file()
    assert (throwaway_project / '.hypothesis').is_dir()


@pytest.mark.parametrize(
    'spelling',
    [['--junitxml', 'custom.xml'], ['--junitxml=custom.xml'], ['--junit-xml=custom.xml']],
    ids=['two words', 'equals', 'alias'],
)
def test_every_spelling_of_the_report_option_is_anchored_on_the_root(
    throwaway_project: Path, spelling: list[str]
) -> None:
    """Every spelling of the report option, given on the command line, lands at the root."""
    run_pytest_from(
        project=throwaway_project,
        start_folder=throwaway_project / START_FOLDER,
        extra_arguments=spelling,
    )

    assert (throwaway_project / 'custom.xml').is_file()
    assert not (throwaway_project / START_FOLDER / 'custom.xml').exists()


@WORKER_COUNTS
@pytest.mark.parametrize('start_at_root', [False, True], ids=['member folder', 'root'])
def test_a_child_coverage_run_started_by_a_test_leaves_the_outer_runs_data_alone(
    throwaway_project: Path, workers: int, *, start_at_root: bool
) -> None:
    """A child pytest-cov run, as tests start them, does not erase the outer run's data files."""
    (throwaway_project / START_FOLDER / 'test_sample.py').write_text(CHILD_COVERAGE_RUN_TEST)
    child_project = throwaway_project / 'child-project'
    child_project.mkdir()
    (child_project / 'test_child.py').write_text('def test_child():\n    pass\n')
    (child_project / 'pyproject.toml').write_text(CHILD_PROJECT_PYPROJECT)

    start_folder = throwaway_project if start_at_root else throwaway_project / START_FOLDER

    # The test inside plants the file, runs the child and asserts it survived, and that no
    # worker inherited the variable; a failure there fails this run
    run_pytest_from(project=throwaway_project, start_folder=start_folder, workers=workers)

    assert (throwaway_project / '.coverage').is_file()


def test_the_repositorys_addopts_load_the_plugin_that_anchors_the_results() -> None:
    """The repository's addopts load the plugin."""
    assert 'tests.results_location' in output_addopts()


def test_an_explicit_coverage_file_is_not_moved(throwaway_project: Path) -> None:
    """A COVERAGE_FILE the environment names is kept."""
    chosen = throwaway_project / 'chosen-coverage-data'

    run_pytest_from(
        project=throwaway_project,
        start_folder=throwaway_project / START_FOLDER,
        extra_environment={
            COVERAGE_FILE_VARIABLE: str(chosen),
            'COVERAGE_FILE_EXPECTED_BY_THE_TEST': str(chosen),
        },
    )

    assert chosen.is_file()
    assert not (throwaway_project / '.coverage').exists()


def test_the_hooks_that_start_coverage_leave_the_environment_as_they_found_it(
    tmp_path: Path, mocker: MockerFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The variable is set while coverage starts and gone after, in both hooks that start it."""
    monkeypatch.delenv(COVERAGE_FILE_VARIABLE, raising=False)
    root_session = mocker.Mock()
    root_session.config.rootpath = tmp_path
    for hook, argument in (
        (pytest_load_initial_conftests, mocker.Mock(rootpath=tmp_path)),
        (pytest_sessionstart, root_session),
    ):
        running_hook = hook(argument)
        next(running_hook)
        seen_inside = os.environ.get(COVERAGE_FILE_VARIABLE)
        with pytest.raises(StopIteration):
            running_hook.send(None)

        assert seen_inside == str(tmp_path / '.coverage')
        variable_left_behind = COVERAGE_FILE_VARIABLE in os.environ
        assert not variable_left_behind


# (root, given path, expected): each path flavor on every machine, as Windows treats a rooted path
# with no drive (``/elsewhere``: the root's drive) differently from POSIX (absolute as it stands)
ANCHORED_PATHS = [
    (
        PurePosixPath('/root'),
        'test-results/junit.xml',
        PurePosixPath('/root/test-results/junit.xml'),
    ),
    (PurePosixPath('/root'), '/elsewhere/junit.xml', PurePosixPath('/elsewhere/junit.xml')),
    (
        PureWindowsPath('C:/root'),
        'test-results/junit.xml',
        PureWindowsPath('C:/root/test-results/junit.xml'),
    ),
    (
        PureWindowsPath('C:/root'),
        'D:/elsewhere/junit.xml',
        PureWindowsPath('D:/elsewhere/junit.xml'),
    ),
    (PureWindowsPath('C:/root'), '/elsewhere/junit.xml', PureWindowsPath('C:/elsewhere/junit.xml')),
]


@pytest.mark.parametrize(('root', 'given', 'expected'), ANCHORED_PATHS)
def test_a_path_is_anchored_on_the_root_unless_it_is_absolute(
    root: PurePath, given: str, expected: PurePath
) -> None:
    """A relative path joins the root; an absolute one stays; a drive-less rooted one (Windows)."""
    assert anchored_path(path=given, root=root) == expected


def test_a_real_absolute_path_on_this_machine_is_left_as_it_is(tmp_path: Path) -> None:
    """Whatever the platform's own absolute path looks like, the root does not change it."""
    absolute = tmp_path / 'elsewhere' / 'junit.xml'

    assert anchored_path(path=absolute, root=tmp_path / 'root') == absolute


# (root, storage, expected): ``file://`` plus the platform's own local path, which is what
# pytest-benchmark hands to Path
ANCHORED_STORAGES = [
    (PurePosixPath('/root'), 'file://./.benchmarks', 'file:///root/.benchmarks'),
    (PurePosixPath('/root'), '.benchmarks', 'file:///root/.benchmarks'),
    (PurePosixPath('/root'), 'file:///elsewhere', 'file:///elsewhere'),
    (PurePosixPath('/root'), 'elasticsearch+http://host/index', 'elasticsearch+http://host/index'),
    (PureWindowsPath('C:/root'), 'file://./.benchmarks', 'file://C:\\root\\.benchmarks'),
    (PureWindowsPath('C:/root'), '.benchmarks', 'file://C:\\root\\.benchmarks'),
    (PureWindowsPath('C:/root'), 'file://D:\\elsewhere', 'file://D:\\elsewhere'),
    (PureWindowsPath('C:/root'), 'file:///elsewhere', 'file://C:\\elsewhere'),
    (
        PureWindowsPath('C:/root'),
        'elasticsearch+http://host/index',
        'elasticsearch+http://host/index',
    ),
]


@pytest.mark.parametrize(('root', 'storage', 'expected'), ANCHORED_STORAGES)
def test_benchmark_storage_is_anchored_only_when_it_is_a_relative_file_path(
    root: PurePath, storage: str, expected: str
) -> None:
    """A relative file path joins the root; an absolute one or another scheme stays."""
    assert anchored_benchmark_storage(storage=storage, root=root) == expected


def configuration_for(*, mocker: MockerFixture, root: Path, xmlpath: str | None) -> tuple:
    """Return a stand-in pytest configuration for the plugin's configure hook, and its cleanups."""
    cleanups: list = []
    config = mocker.Mock(rootpath=root, add_cleanup=cleanups.append)
    config.option = mocker.Mock(xmlpath=xmlpath, benchmark_storage=None)
    return config, cleanups


def test_a_worker_is_the_only_session_start_that_names_the_coverage_file(
    tmp_path: Path, mocker: MockerFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A controller's session start leaves the variable out, or its workers would inherit it."""
    monkeypatch.delenv(COVERAGE_FILE_VARIABLE, raising=False)
    controller = mocker.Mock(spec_set=['config'])
    controller.config = mocker.Mock(spec_set=['rootpath'], rootpath=tmp_path)
    running_hook = pytest_sessionstart(controller)
    next(running_hook)
    seen_inside = os.environ.get(COVERAGE_FILE_VARIABLE)
    with pytest.raises(StopIteration):
        running_hook.send(None)

    assert seen_inside is None


def test_a_report_path_with_a_home_or_a_variable_is_expanded_before_it_is_anchored(
    tmp_path: Path, mocker: MockerFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``~`` and ``$VARIABLE`` mean what pytest's own expansion makes of them."""
    # POSIX reads HOME; Windows reads USERPROFILE (ntpath.expanduser)
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.setenv('USERPROFILE', str(tmp_path / 'home'))
    monkeypatch.setenv('RESULTS_FOLDER_FOR_THE_TEST', str(tmp_path / 'results'))
    for given, expected in (
        ('~/report.xml', tmp_path / 'home' / 'report.xml'),
        ('$RESULTS_FOLDER_FOR_THE_TEST/report.xml', tmp_path / 'results' / 'report.xml'),
    ):
        config, cleanups = configuration_for(mocker=mocker, root=tmp_path / 'root', xmlpath=given)
        try:
            pytest_configure(config)
        finally:
            for cleanup in cleanups:
                cleanup()

        assert config.option.xmlpath == str(expected)


def test_hypothesis_storage_is_anchored_and_then_put_back_exactly(
    tmp_path: Path, mocker: MockerFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The setting is Hypothesis's module global: set at configure, the prior value back after."""
    monkeypatch.delenv('HYPOTHESIS_STORAGE_DIRECTORY', raising=False)
    outer_home = storage_directory(intent_to_write=False).home_directory
    prior_home = tmp_path / 'prior'
    set_hypothesis_home_dir(prior_home)
    config, cleanups = configuration_for(mocker=mocker, root=tmp_path / 'root', xmlpath=None)
    try:
        pytest_configure(config)
        anchored_home = storage_directory(intent_to_write=False).home_directory
        for cleanup in cleanups:
            cleanup()
        restored_home = storage_directory(intent_to_write=False).home_directory
    finally:
        set_hypothesis_home_dir(outer_home)

    assert anchored_home == tmp_path / 'root' / '.hypothesis'
    assert restored_home == prior_home


def test_an_explicit_hypothesis_storage_directory_is_kept(
    tmp_path: Path, mocker: MockerFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A HYPOTHESIS_STORAGE_DIRECTORY the environment names is not overridden."""
    monkeypatch.setenv('HYPOTHESIS_STORAGE_DIRECTORY', str(tmp_path / 'chosen'))
    config, cleanups = configuration_for(mocker=mocker, root=tmp_path / 'root', xmlpath=None)
    set_home = mocker.patch('tests.results_location.set_hypothesis_home_dir')

    pytest_configure(config)

    set_home.assert_not_called()
    assert cleanups == []
