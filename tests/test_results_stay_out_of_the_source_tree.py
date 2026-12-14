"""A test run's results land at the repository root, whatever folder it starts in.

``--junitxml=test-results/junit.xml`` and coverage's ``.coverage`` are relative paths, and pytest
and coverage resolve them against the folder the run starts in: a run started inside a member's
tests folder (``cd src/apps/bitmappy/tests && uv run pytest``) wrote ``test-results/junit.xml`` and
``.coverage`` there, inside the source tree
(bugs/2026-12-13-test-results-were-written-inside-the-source-tree.md).

These tests start a real pytest run, with the repository's own addopts that name an output or a
plugin, from a folder deep inside a throwaway project, and look for what the run wrote.
"""

from __future__ import annotations

import os
import shlex
import sys
import tomllib
from pathlib import Path

import pytest

from glitchygames.process import OutputCapture, run_command
from tests.inner_pytest_run import PROJECT_ROOT
from tests.results_location import anchored_junit_option

RUN_TIMEOUT_SECONDS = 120
# Where the run starts, relative to the throwaway project's root: a member's tests folder
START_FOLDER = Path('src', 'member', 'tests')
# Environment variables of the outer run that would steer the inner one
OUTER_RUN_ENVIRONMENT_PREFIXES = ('PYTEST_', 'COV_CORE', 'COVERAGE', 'GLITCHYGAMES_TEST')
SAMPLE_MODULE = 'def answer():\n    return 42\n'
SAMPLE_TEST = (
    'from sample_module import answer\n\n\ndef test_answer():\n    assert answer() == 42\n'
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


def files_under(*, folder: Path) -> list[str]:
    """Return every file under a folder, relative to it."""
    return sorted(str(path.relative_to(folder)) for path in folder.rglob('*') if path.is_file())


def run_pytest_from(
    *, project: Path, start_folder: Path, extra_environment: dict[str, str] | None = None
) -> None:
    """Run the throwaway project's test from a folder, with the repository's output addopts."""
    addopts = [*output_addopts(), '--cov=sample_module', '-p', 'no:xdist', '-p', 'no:randomly']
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
    # The repository root, so the repository's plugin modules (tests.*) import as they do there
    environment.update(extra_environment or {})
    environment['PYTHONPATH'] = os.pathsep.join([str(PROJECT_ROOT), str(project)])
    finished = run_command(
        command=[sys.executable, '-m', 'pytest', str(project / START_FOLDER / 'test_sample.py')],
        environment=environment,
        timeout_seconds=RUN_TIMEOUT_SECONDS,
        capture_output=OutputCapture.TOGETHER,
        working_directory=start_folder,
    )
    assert finished.returncode == 0, finished.stdout


@pytest.fixture
def throwaway_project(tmp_path: Path) -> Path:
    """Return a project root with one passing test in a member's tests folder."""
    start_folder = tmp_path / START_FOLDER
    start_folder.mkdir(parents=True)
    (tmp_path / 'sample_module.py').write_text(SAMPLE_MODULE)
    (start_folder / 'test_sample.py').write_text(SAMPLE_TEST)
    return tmp_path


def test_a_run_started_in_a_members_tests_folder_writes_nothing_under_src(
    throwaway_project: Path,
) -> None:
    """A run started in a members tests folder writes nothing under src."""
    run_pytest_from(project=throwaway_project, start_folder=throwaway_project / START_FOLDER)

    under_src = [
        name
        for name in files_under(folder=throwaway_project / 'src')
        if name != str(Path('member', 'tests', 'test_sample.py')) and '__pycache__' not in name
    ]
    assert under_src == []


def test_a_run_started_in_a_members_tests_folder_writes_its_results_at_the_project_root(
    throwaway_project: Path,
) -> None:
    """A run started in a members tests folder writes its results at the project root."""
    run_pytest_from(project=throwaway_project, start_folder=throwaway_project / START_FOLDER)

    assert (throwaway_project / 'test-results' / 'junit.xml').is_file()
    assert (throwaway_project / '.coverage').is_file()


def test_a_run_started_at_the_project_root_writes_the_same_files(throwaway_project: Path) -> None:
    """A run started at the project root writes the same files."""
    run_pytest_from(project=throwaway_project, start_folder=throwaway_project)

    assert (throwaway_project / 'test-results' / 'junit.xml').is_file()
    assert (throwaway_project / '.coverage').is_file()


def test_the_repositorys_addopts_load_the_plugin_that_anchors_the_results() -> None:
    """The repositorys addopts load the plugin that anchors the results."""
    assert 'tests.results_location' in output_addopts()


def test_an_explicit_coverage_file_is_not_moved(throwaway_project: Path) -> None:
    """An explicit coverage file is not moved."""
    chosen = throwaway_project / 'chosen-coverage-data'

    run_pytest_from(
        project=throwaway_project,
        start_folder=throwaway_project / START_FOLDER,
        extra_environment={'COVERAGE_FILE': str(chosen)},
    )

    assert chosen.is_file()
    assert not (throwaway_project / '.coverage').exists()


def test_a_relative_report_path_is_anchored_on_the_root(tmp_path: Path) -> None:
    """A relative report path is anchored on the root."""
    assert anchored_junit_option(option='--junitxml=test-results/junit.xml', root=tmp_path) == (
        f'--junitxml={tmp_path / "test-results" / "junit.xml"}'
    )


def test_an_absolute_report_path_is_left_as_it_is(tmp_path: Path) -> None:
    """An absolute report path is left as it is."""
    option = f'--junitxml={tmp_path / "elsewhere" / "junit.xml"}'

    assert anchored_junit_option(option=option, root=Path('/somewhere/else')) == option


def test_an_option_that_is_not_the_report_path_is_left_as_it_is(tmp_path: Path) -> None:
    """An option that is not the report path is left as it is."""
    assert anchored_junit_option(option='--cov=glitchygames', root=tmp_path) == '--cov=glitchygames'
