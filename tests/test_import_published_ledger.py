"""scripts/import_published_ledger.py: the published history moves into the repository's rows."""

from __future__ import annotations

import pytest
from scripts import import_published_ledger as import_script
from scripts.import_published_ledger import import_published_ledger

from glitchygames.exit_codes import ExitCode
from glitchygames.recording_metrics import ledger_text, read_row_files
from tests.ledger_repositories import clone_with_published_ledger
from tests.test_recording_metrics import ledger_row

pytestmark = pytest.mark.usefixtures('declared_warnings_only')


def test_every_published_row_becomes_a_row_file_once(tmp_path):
    """Each row once: an import run again adds nothing."""
    rows = [
        ledger_row(measured_at='2026-10-22T21:00:00+00:00'),
        ledger_row(measured_at='2026-10-23T21:00:00+00:00'),
    ]
    clone = clone_with_published_ledger(tmp_path=tmp_path, ledger=ledger_text(rows=rows))
    rows_directory = tmp_path / 'replay-ledger'

    written = import_published_ledger(project_root=clone, rows_directory=rows_directory)
    again = import_published_ledger(project_root=clone, rows_directory=rows_directory)

    assert len(written) == len(rows)
    assert again == []
    assert read_row_files(directory=rows_directory) == rows


def test_an_empty_publication_imports_nothing(tmp_path):
    """Nothing published yet: no files."""
    clone = clone_with_published_ledger(tmp_path=tmp_path, ledger='')

    assert import_published_ledger(project_root=clone, rows_directory=tmp_path / 'rows') == []


def test_an_unreadable_row_file_is_refused_naming_it_and_nothing_is_written(
    tmp_path, mocker, capsys
):
    """The import stops with UNUSABLE_INPUT, the file named on standard error, no row written."""
    rows = [ledger_row(measured_at='2026-10-22T21:00:00+00:00')]
    clone = clone_with_published_ledger(tmp_path=tmp_path, ledger=ledger_text(rows=rows))
    ledger_directory = clone / import_script.PROJECT_SETTINGS.ledger_directory
    ledger_directory.mkdir(parents=True)
    corrupt = ledger_directory / 'corrupt.json'
    corrupt.write_bytes(b'\xff\xfe\x00')
    mocker.patch.object(import_script, 'PROJECT_ROOT', clone)

    status = import_script.main()

    assert status == ExitCode.UNUSABLE_INPUT
    assert str(corrupt) in capsys.readouterr().err
    assert [path.name for path in ledger_directory.iterdir()] == ['corrupt.json']


def test_main_imports_and_succeeds(tmp_path, mocker, capsys):
    """A readable ledger directory: SUCCESS and the summary line."""
    rows = [ledger_row(measured_at='2026-10-22T21:00:00+00:00')]
    clone = clone_with_published_ledger(tmp_path=tmp_path, ledger=ledger_text(rows=rows))
    mocker.patch.object(import_script, 'PROJECT_ROOT', clone)

    assert import_script.main() == ExitCode.SUCCESS
    assert 'Imported 1 published rows' in capsys.readouterr().out
