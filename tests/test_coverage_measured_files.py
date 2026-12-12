"""Tests of tests/coverage_measured_files.py: coverage measured only the repository's files.

The data files are written through coverage's own API (``CoverageData.add_lines``), the format
pytest-cov and ``coverage combine`` write, so the check reads what a real run leaves.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from coverage import CoverageData

from tests import coverage_measured_files
from tests.coverage_measured_files import foreign_files

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.usefixtures('declared_warnings_only')


def write_coverage_data(*, data_file: Path, measured: list[Path]) -> None:
    """Write a coverage data file that measured line 1 of each file given.

    Args:
        data_file: Where to write it.
        measured: The measured files.

    """
    data = CoverageData(basename=str(data_file))
    data.add_lines({str(path): [1] for path in measured})
    data.write()


def test_a_file_outside_the_repository_and_every_installed_packages_folder_is_named(tmp_path):
    """A temp folder's planted module is foreign; a source file and an installed copy are not."""
    repository = tmp_path / 'checkout'
    source = repository / 'src' / 'mascot_demo_art' / 'build.py'
    installed = tmp_path / 'venv' / 'lib' / 'site-packages' / 'mascot_demo_art' / 'build.py'
    planted = tmp_path / 'pytest-0' / 'planted_owls' / 'broken' / '__init__.py'

    assert foreign_files(
        measured=[str(source), str(installed), str(planted)], repository=repository
    ) == [str(planted)]


def test_the_check_fails_naming_a_planted_module_and_passes_without_it(
    tmp_path, monkeypatch, capsys
):
    """The command exits 1 naming each foreign file, 0 once only the repository's are measured.

    The planted module is #346's: its data named a file the combine machine did not have.
    """
    repository = tmp_path / 'checkout'
    repository.mkdir()
    monkeypatch.chdir(repository)
    source = repository / 'src' / 'mascot_demo_art' / 'build.py'
    planted = tmp_path / 'pytest-0' / 'planted_owls' / 'broken' / '__init__.py'
    planted_data = repository / '.coverage.planted'
    clean_data = repository / '.coverage.clean'
    write_coverage_data(data_file=planted_data, measured=[source, planted])
    write_coverage_data(data_file=clean_data, measured=[source])

    planted_exit = coverage_measured_files.main([str(planted_data)])
    planted_output = capsys.readouterr()
    clean_exit = coverage_measured_files.main([str(clean_data)])
    clean_output = capsys.readouterr()

    assert planted_exit == 1
    assert planted_output.err.startswith(f'coverage measured files: {planted} is outside')
    assert str(source) not in planted_output.err
    assert clean_exit == 0
    assert clean_output.out == "coverage measured files: all 1 are the repository's\n"


@pytest.mark.parametrize('arguments', [[], ['one', 'two']])
def test_the_check_wants_exactly_one_data_file(arguments, capsys):
    """No data file named, or two: a usage error, exit 2."""
    exit_code = coverage_measured_files.main(arguments)

    assert exit_code == 2
    assert capsys.readouterr().err.startswith('usage: python -m tests.coverage_measured_files')


def test_a_missing_data_file_is_an_error_not_a_pass(tmp_path, capsys):
    """A data file that does not exist is exit 2, never 0: an absent measurement is not a pass."""
    missing = tmp_path / '.coverage'

    exit_code = coverage_measured_files.main([str(missing)])

    assert exit_code == 2
    assert capsys.readouterr().err == f'coverage measured files: no coverage data file {missing}\n'
