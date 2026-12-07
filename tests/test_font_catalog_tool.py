"""The font catalog tool: it measures a font file, validates, and appends with comments kept."""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from pydantic import ValidationError
from scripts.font_catalog import NewFontEntry, ScriptsChange, add_entry, main, refresh_scripts

from glitchygames.exit_codes import ExitCode
from glitchygames.fonts.catalog import (
    BundledSource,
    FontCatalog,
    FontsourceSource,
    GithubSource,
    LicenseArtifact,
    load_catalog,
)
from glitchygames.fonts.scripts import covered_scripts

if TYPE_CHECKING:
    from pytest_mock import MockerFixture

VERA_PATH = (
    Path(__file__).parents[1] / 'src' / 'glitchygames' / 'fonts' / 'bitstream_vera' / 'Vera.ttf'
)
STARTING_CATALOG = '# Header comment\n\n# Another comment\n'


@pytest.fixture
def catalog_path(tmp_path: Path) -> Path:
    """Make a catalog folder holding a commented, empty catalog and a copy of Vera.

    Args:
        tmp_path: The test's folder.

    Returns:
        Path: The catalog file.
    """
    shutil.copy(VERA_PATH, tmp_path / 'Vera.ttf')
    path = tmp_path / 'catalog.toml'
    path.write_text(STARTING_CATALOG, encoding='utf-8')
    return path


def _add_vera(*, catalog_path: Path, font_id: str = 'vera-copy') -> None:
    add_entry(
        catalog_path=catalog_path,
        font_path=catalog_path.parent / 'Vera.ttf',
        new_entry=NewFontEntry(
            font_id=font_id,
            family='Bitstream Vera Sans',
            weight=400,
            italic=False,
            kinds=['readable'],
            grid=None,
            spdx='Bitstream-Vera',
            license_text='COPYRIGHT.TXT',
            reserved_font_name=None,
            review=None,
            sources=[BundledSource(kind='bundled', path='Vera.ttf')],
        ),
    )


def test_add_entry_measures_the_file_and_load_catalog_accepts_it(catalog_path: Path) -> None:
    """The entry's hash, size, format and scripts are the file's own."""
    _add_vera(catalog_path=catalog_path)

    entry = load_catalog(path=catalog_path).entry(font_id='vera-copy')
    assert entry is not None
    font_file = catalog_path.parent / 'Vera.ttf'
    assert entry.files[0].sha256 == hashlib.sha256(font_file.read_bytes()).hexdigest()
    assert entry.files[0].bytes == font_file.stat().st_size
    assert entry.files[0].format == 'ttf'
    assert entry.scripts == covered_scripts(font_path=font_file)


def test_add_entry_returns_the_written_entry(catalog_path: Path) -> None:
    """The returned entry is what the catalog loads, optional fields and source order kept."""
    entry = add_entry(
        catalog_path=catalog_path,
        font_path=catalog_path.parent / 'Vera.ttf',
        new_entry=NewFontEntry(
            font_id='pixel-face',
            family='Pixel',
            weight=400,
            italic=True,
            kinds=['pixel', 'display'],
            grid=8,
            spdx='OFL-1.1',
            license_text='https://example.test/license',
            reserved_font_name='Pixel',
            review='Restricted: the owner allowed it for the demo (2026-12-05)',
            sources=[
                BundledSource(kind='bundled', path='Vera.ttf'),
                FontsourceSource(
                    kind='fontsource',
                    font_id='pixel',
                    version='1.0.0',
                    subset='latin',
                    weight=400,
                    style='italic',
                ),
                GithubSource(kind='github', repository='owner/name', tag='v1', asset='Pixel.ttf'),
            ],
        ),
    )

    assert load_catalog(path=catalog_path).entry(font_id='pixel-face') == entry
    assert [source.kind for source in entry.files[0].sources] == [
        'bundled',
        'fontsource',
        'github',
    ]
    assert entry.license.reserved_font_name == 'Pixel'
    assert entry.license.review == 'Restricted: the owner allowed it for the demo (2026-12-05)'
    assert entry.grid == 8


def test_add_entry_refuses_an_existing_id_and_leaves_the_file_alone(catalog_path: Path) -> None:
    """A duplicate id raises and the file is untouched."""
    _add_vera(catalog_path=catalog_path)
    before = catalog_path.read_text(encoding='utf-8')

    with pytest.raises(ValueError, match='already exists'):
        _add_vera(catalog_path=catalog_path)

    assert catalog_path.read_text(encoding='utf-8') == before


def test_add_entry_keeps_the_required_artifacts_it_is_given(catalog_path: Path) -> None:
    """Task 4: an entry's license artifacts survive the write and load back unchanged."""
    license_file = catalog_path.parent / 'COPYRIGHT.TXT'
    license_file.write_text('Copyright 2003 Example\n', encoding='utf-8')
    data = license_file.read_bytes()
    artifact = LicenseArtifact(
        kind='license-text',
        origin='COPYRIGHT.TXT',
        sha256=hashlib.sha256(data).hexdigest(),
        bytes=len(data),
        shown_to_players=True,
    )
    entry = NewFontEntry(
        font_id='vera-copy',
        family='Bitstream Vera Sans',
        weight=400,
        italic=False,
        kinds=['readable'],
        grid=None,
        spdx='Bitstream-Vera',
        license_text='COPYRIGHT.TXT',
        reserved_font_name=None,
        review=None,
        sources=[BundledSource(kind='bundled', path='Vera.ttf')],
        required_artifacts=[artifact],
    )

    add_entry(
        catalog_path=catalog_path, font_path=catalog_path.parent / 'Vera.ttf', new_entry=entry
    )

    loaded = load_catalog(path=catalog_path).fonts[0]
    assert loaded.required_artifacts == (artifact,)
    text = catalog_path.read_text(encoding='utf-8')
    assert text.index('[font.license]') < text.index('[[font.required_artifacts]]')
    assert text.index('[[font.required_artifacts]]') < text.index('[[font.files]]')


def test_add_entry_validates_before_writing(catalog_path: Path) -> None:
    """An entry the models reject is never written."""
    with pytest.raises(ValueError, match='grid'):
        add_entry(
            catalog_path=catalog_path,
            font_path=catalog_path.parent / 'Vera.ttf',
            new_entry=NewFontEntry(
                font_id='bad',
                family='Bad',
                weight=400,
                italic=False,
                kinds=['readable'],
                grid=8,
                spdx='OFL-1.1',
                license_text='x',
                reserved_font_name=None,
                review=None,
                sources=[BundledSource(kind='bundled', path='Vera.ttf')],
            ),
        )

    assert catalog_path.read_text(encoding='utf-8') == STARTING_CATALOG


def test_add_entry_keeps_comments_and_earlier_entries(catalog_path: Path) -> None:
    """Comments and earlier entries survive an add."""
    _add_vera(catalog_path=catalog_path, font_id='first')
    _add_vera(catalog_path=catalog_path, font_id='second')

    text = catalog_path.read_text(encoding='utf-8')
    assert text.startswith(STARTING_CATALOG)
    # The catalog's layout: license table, then files, then each file's sources.
    headers = [line for line in text.splitlines() if line.startswith('[')]
    assert headers[:4] == ['[[font]]', '[font.license]', '[[font.files]]', '[[font.files.sources]]']
    assert [entry.id for entry in load_catalog(path=catalog_path).fonts] == ['first', 'second']


def test_add_entry_rejects_a_catalog_whose_font_key_is_not_an_array(tmp_path: Path) -> None:
    """A catalog whose font key is not an array of tables is refused."""
    shutil.copy(VERA_PATH, tmp_path / 'Vera.ttf')
    path = tmp_path / 'catalog.toml'
    path.write_text('font = 3\n', encoding='utf-8')

    with pytest.raises(ValueError, match='font'):
        _add_vera(catalog_path=path)


def test_main_add_writes_the_entry_with_sources_in_command_line_order(
    catalog_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The add subcommand does what add_entry does, sources in the given order."""
    status = main([
        'add',
        '--catalog', str(catalog_path),
        '--font-path', str(catalog_path.parent / 'Vera.ttf'),
        '--id', 'vera-cli',
        '--family', 'Bitstream Vera Sans',
        '--weight', '400',
        '--kind', 'readable',
        '--kind', 'display',
        '--spdx', 'Bitstream-Vera',
        '--license-text', 'COPYRIGHT.TXT',
        '--github', 'owner/name:v1:Vera.ttf',
        '--bundled', 'Vera.ttf',
        '--fontsource', 'vera:5.0.0:latin:400:normal',
    ])  # fmt: skip

    assert status == ExitCode.SUCCESS
    assert 'vera-cli' in capsys.readouterr().out
    entry = load_catalog(path=catalog_path).entry(font_id='vera-cli')
    assert entry is not None
    assert [source.kind for source in entry.files[0].sources] == [
        'github',
        'bundled',
        'fontsource',
    ]
    assert entry.kinds == {'readable', 'display'}
    assert entry.license.reserved_font_name is None
    assert entry.license.review is None


def test_main_add_records_the_owners_review_of_a_restricted_license(catalog_path: Path) -> None:
    """--review stores the owner's review note as the entry's license review."""
    review = 'Non-commercial only: the owner accepted it for the jam build (2026-12-05)'

    status = main([
        'add',
        '--catalog', str(catalog_path),
        '--font-path', str(catalog_path.parent / 'Vera.ttf'),
        '--id', 'vera-reviewed',
        '--family', 'Bitstream Vera Sans',
        '--kind', 'readable',
        '--spdx', 'LicenseRef-Restricted',
        '--license-text', 'COPYRIGHT.TXT',
        '--review', review,
        '--bundled', 'Vera.ttf',
    ])  # fmt: skip

    assert status == ExitCode.SUCCESS
    entry = load_catalog(path=catalog_path).entry(font_id='vera-reviewed')
    assert entry is not None
    assert entry.license.review == review


def test_main_reports_a_duplicate_id_with_a_failing_status(catalog_path: Path) -> None:
    """A duplicate id exits refused (``ExitCode.UNUSABLE_INPUT``)."""
    arguments = [
        'add',
        '--catalog', str(catalog_path),
        '--font-path', str(catalog_path.parent / 'Vera.ttf'),
        '--id', 'dup',
        '--family', 'Vera',
        '--kind', 'readable',
        '--spdx', 'Bitstream-Vera',
        '--license-text', 'COPYRIGHT.TXT',
        '--bundled', 'Vera.ttf',
    ]  # fmt: skip
    assert main(arguments) == ExitCode.SUCCESS

    assert main(arguments) == ExitCode.UNUSABLE_INPUT


@pytest.mark.parametrize(
    'bad_source',
    [
        ['--fontsource', 'vera:5.0.0:latin'],
        ['--github', 'owner/name'],
        ['--fontsource', 'vera:5.0.0:latin:heavy:normal'],
    ],
)
def test_main_rejects_a_malformed_source(catalog_path: Path, bad_source: list[str]) -> None:
    """A malformed source value exits with the usage status and writes nothing."""
    with pytest.raises(SystemExit) as raised:
        main([
            'add',
            '--catalog', str(catalog_path),
            '--font-path', str(catalog_path.parent / 'Vera.ttf'),
            '--id', 'x',
            '--family', 'Vera',
            '--kind', 'readable',
            '--spdx', 'Bitstream-Vera',
            '--license-text', 'COPYRIGHT.TXT',
            *bad_source,
        ])  # fmt: skip

    assert raised.value.code == 2
    assert catalog_path.read_text(encoding='utf-8') == STARTING_CATALOG


def test_main_requires_a_source(catalog_path: Path) -> None:
    """An add with no source exits with the usage status."""
    with pytest.raises(SystemExit) as raised:
        main([
            'add',
            '--catalog', str(catalog_path),
            '--font-path', str(catalog_path.parent / 'Vera.ttf'),
            '--id', 'x',
            '--family', 'Vera',
            '--kind', 'readable',
            '--spdx', 'Bitstream-Vera',
            '--license-text', 'COPYRIGHT.TXT',
        ])  # fmt: skip

    assert raised.value.code == 2


def test_new_font_entry_refuses_an_unknown_field() -> None:
    """The parameters model is strict: a misspelled field is an error, not ignored."""
    with pytest.raises(ValidationError, match='extra_forbidden'):
        NewFontEntry.model_validate({
            'font_id': 'x',
            'family': 'X',
            'weight': 400,
            'italic': False,
            'kinds': ['readable'],
            'grid': None,
            'spdx': 'OFL-1.1',
            'license_text': 'x',
            'reserved_font_name': None,
            'sources': [{'kind': 'bundled', 'path': 'x.ttf'}],
            'surprise': 1,
        })


def test_a_candidate_that_fails_validation_leaves_the_catalog_unchanged(
    catalog_path: Path, mocker: MockerFixture
) -> None:
    """The catalog is replaced only after the candidate loads: a failure leaves it byte for byte."""
    before = catalog_path.read_bytes()
    real_load_catalog = load_catalog
    calls: list[Path] = []

    def load_unless_candidate(*, path: Path) -> FontCatalog:
        calls.append(path)
        if path != catalog_path:
            message = 'candidate rejected'
            raise ValueError(message)
        return real_load_catalog(path=path)

    mocker.patch('scripts.font_catalog.load_catalog', side_effect=load_unless_candidate)

    with pytest.raises(ValueError, match='candidate rejected'):
        _add_vera(catalog_path=catalog_path)

    assert catalog_path.read_bytes() == before
    assert len(calls) == 2
    assert sorted(path.name for path in catalog_path.parent.iterdir()) == [
        'Vera.ttf',
        'catalog.toml',
    ]


@pytest.mark.parametrize('missing', ['font', 'catalog'])
def test_main_reports_a_missing_file_with_a_failing_status(
    catalog_path: Path, capsys: pytest.CaptureFixture[str], missing: str
) -> None:
    """A missing font or catalog is a one-line failure, not a traceback."""
    font_path = catalog_path.parent / ('absent.ttf' if missing == 'font' else 'Vera.ttf')
    catalog = catalog_path.parent / ('catalog.toml' if missing == 'font' else 'absent.toml')

    status = main([
        'add',
        '--catalog', str(catalog),
        '--font-path', str(font_path),
        '--id', 'x',
        '--family', 'Vera',
        '--kind', 'readable',
        '--spdx', 'Bitstream-Vera',
        '--license-text', 'COPYRIGHT.TXT',
        '--bundled', 'Vera.ttf',
    ])  # fmt: skip

    assert status == ExitCode.UNUSABLE_INPUT
    assert capsys.readouterr().err.startswith('font_catalog: ')


def test_main_reports_a_corrupt_font_with_a_failing_status(
    catalog_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A file FreeType cannot open is a one-line failure, not a traceback."""
    corrupt = catalog_path.parent / 'corrupt.ttf'
    corrupt.write_bytes(b'not a font')

    status = main([
        'add',
        '--catalog', str(catalog_path),
        '--font-path', str(corrupt),
        '--id', 'x',
        '--family', 'Vera',
        '--kind', 'readable',
        '--spdx', 'Bitstream-Vera',
        '--license-text', 'COPYRIGHT.TXT',
        '--bundled', 'corrupt.ttf',
    ])  # fmt: skip

    assert status == ExitCode.UNUSABLE_INPUT
    assert capsys.readouterr().err.startswith('font_catalog: ')
    assert catalog_path.read_text(encoding='utf-8') == STARTING_CATALOG


def _declare_scripts(*, catalog_path: Path, font_id: str, scripts: str) -> None:
    """Make an entry declare other scripts (a stale catalog: the defect refresh-scripts fixes).

    Args:
        catalog_path: The catalog file.
        font_id: The entry to change.
        scripts: The TOML array's contents, such as ``'"Grek", "Latn"'``.
    """
    text = catalog_path.read_text(encoding='utf-8')
    head, entry_start, rest = text.partition(f'id = "{font_id}"')
    rest = rest.replace('scripts = ["Latn"]', f'scripts = [{scripts}]', 1)
    catalog_path.write_text(head + entry_start + rest, encoding='utf-8')


@pytest.mark.parametrize(
    ('stale_scripts', 'declared_before'),
    [
        pytest.param('"Grek", "Latn"', ('Grek', 'Latn'), id='over_declared'),
        pytest.param('', (), id='under_declared'),
    ],
)
def test_refresh_scripts_sets_each_entry_to_what_its_bundled_files_cover(
    catalog_path: Path, stale_scripts: str, declared_before: tuple[str, ...]
) -> None:
    """A stale entry's scripts become the bundled file's measured scripts; comments survive."""
    _add_vera(catalog_path=catalog_path, font_id='stale')
    _add_vera(catalog_path=catalog_path, font_id='current')
    _declare_scripts(catalog_path=catalog_path, font_id='stale', scripts=stale_scripts)

    changes = refresh_scripts(catalog_path=catalog_path, font_id=None)

    vera_scripts = covered_scripts(font_path=catalog_path.parent / 'Vera.ttf')
    assert changes == [
        ScriptsChange(
            font_id='stale',
            before=declared_before,
            after=tuple(sorted(vera_scripts)),
        )
    ]
    catalog = load_catalog(path=catalog_path)
    assert all(entry.scripts == vera_scripts for entry in catalog.fonts)
    assert catalog_path.read_text(encoding='utf-8').startswith(STARTING_CATALOG)


def test_refresh_scripts_of_a_current_catalog_leaves_the_file_byte_for_byte(
    catalog_path: Path,
) -> None:
    """Nothing to correct: no change reported and not a byte rewritten."""
    _add_vera(catalog_path=catalog_path)
    before = catalog_path.read_bytes()

    assert refresh_scripts(catalog_path=catalog_path, font_id=None) == []
    assert catalog_path.read_bytes() == before


def test_refresh_scripts_of_an_empty_catalog_changes_nothing(catalog_path: Path) -> None:
    """A catalog with no entry (only comments) has nothing to refresh and is not rewritten."""
    assert refresh_scripts(catalog_path=catalog_path, font_id=None) == []
    assert catalog_path.read_text(encoding='utf-8') == STARTING_CATALOG


def test_refresh_scripts_with_an_id_changes_only_that_entry(catalog_path: Path) -> None:
    """--id limits the refresh to one entry (any case); the others stay as written."""
    _add_vera(catalog_path=catalog_path, font_id='first')
    _add_vera(catalog_path=catalog_path, font_id='second')
    _declare_scripts(catalog_path=catalog_path, font_id='first', scripts='"Grek", "Latn"')
    _declare_scripts(catalog_path=catalog_path, font_id='second', scripts='"Grek", "Latn"')

    changes = refresh_scripts(catalog_path=catalog_path, font_id='SECOND')

    assert [change.font_id for change in changes] == ['second']
    catalog = load_catalog(path=catalog_path)
    assert {entry.id: sorted(entry.scripts) for entry in catalog.fonts} == {
        'first': ['Grek', 'Latn'],
        'second': ['Latn'],
    }


def test_refresh_scripts_leaves_an_entry_without_a_bundled_file(catalog_path: Path) -> None:
    """An entry with no bundled file has nothing to measure: its declared scripts stay."""
    add_entry(
        catalog_path=catalog_path,
        font_path=catalog_path.parent / 'Vera.ttf',
        new_entry=NewFontEntry(
            font_id='download-only',
            family='Bitstream Vera Sans',
            weight=400,
            italic=False,
            kinds=['readable'],
            grid=None,
            spdx='Bitstream-Vera',
            license_text='COPYRIGHT.TXT',
            reserved_font_name=None,
            review=None,
            sources=[
                FontsourceSource.model_validate({
                    'kind': 'fontsource',
                    'font_id': 'vera',
                    'version': '5.0.0',
                    'subset': 'latin',
                    'weight': 400,
                    'style': 'normal',
                })
            ],
        ),
    )
    _declare_scripts(catalog_path=catalog_path, font_id='download-only', scripts='"Grek", "Latn"')

    assert refresh_scripts(catalog_path=catalog_path, font_id=None) == []


def test_refresh_scripts_refuses_an_unknown_id(catalog_path: Path) -> None:
    """An id the catalog lacks is refused, the file untouched."""
    _add_vera(catalog_path=catalog_path)
    before = catalog_path.read_bytes()

    with pytest.raises(ValueError, match='absent'):
        refresh_scripts(catalog_path=catalog_path, font_id='absent')
    assert catalog_path.read_bytes() == before


def test_main_refresh_scripts_reports_each_change(
    catalog_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The subcommand writes the corrected scripts and prints one line per changed entry."""
    _add_vera(catalog_path=catalog_path, font_id='stale')
    _declare_scripts(catalog_path=catalog_path, font_id='stale', scripts='"Grek", "Latn"')

    status = main(['refresh-scripts', '--catalog', str(catalog_path)])

    assert status == ExitCode.SUCCESS
    assert capsys.readouterr().out == 'stale: Grek Latn -> Latn\n'
    assert main(['refresh-scripts', '--catalog', str(catalog_path)]) == ExitCode.SUCCESS
    assert capsys.readouterr().out == 'no entry changed\n'


def test_main_refresh_scripts_reports_an_unknown_id_with_a_failing_status(
    catalog_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """An unknown id is a one-line failure, not a traceback."""
    _add_vera(catalog_path=catalog_path)

    status = main(['refresh-scripts', '--catalog', str(catalog_path), '--id', 'absent'])

    assert status == ExitCode.UNUSABLE_INPUT
    assert capsys.readouterr().err.startswith('font_catalog: ')
