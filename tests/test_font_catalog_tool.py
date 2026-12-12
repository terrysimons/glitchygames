"""The font catalog tool: it measures a font file, validates, and appends with comments kept."""

from __future__ import annotations

import asyncio
import hashlib
import io
import shutil
import struct
import zipfile
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Final

import pytest
from pydantic import ValidationError
from scripts import font_catalog as font_catalog_module
from scripts.check_font_sources import main as check_font_sources_main
from scripts.check_font_sources import project_font_catalogs
from scripts.font_catalog import (
    GithubZipRequest,
    NewFontEntry,
    ScriptsChange,
    add_entry,
    copyright_notice,
    describe_entries,
    designer_record,
    family_slug,
    main,
    measure_sources,
    parse_fontsource,
    parse_github,
    parse_github_zip,
    refresh_scripts,
    repository_urls,
)

from glitchygames.checks import required
from glitchygames.exit_codes import ExitCode
from glitchygames.fonts import catalog as catalog_module
from glitchygames.fonts.catalog import (
    ENGINE_CATALOG_PATH,
    BundledSource,
    FontCatalog,
    FontEntry,
    FontsourceSource,
    GithubSource,
    GithubZipSource,
    LicenseArtifact,
    UrlSource,
    load_catalog,
)
from glitchygames.fonts.fetch import font_client
from glitchygames.fonts.font_licenses import license_problems
from glitchygames.fonts.scripts import covered_scripts
from tests.fonts.catalog_checks import filled_engine_face_path
from tests.fonts.font_hosts import FontHosts

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from _pytest.mark.structures import ParameterSet
    from pytest_mock import MockerFixture

# The checkout's catalogs, which the repository tools read and write: under nox's non-editable
# install, ENGINE_CATALOG_PATH is the installed copy in site-packages instead
CHECKOUT_ENGINE_CATALOG_PATH = (
    Path(__file__).resolve().parents[1] / 'src' / 'glitchygames' / 'fonts' / 'catalog.toml'
)
PROBE_CATALOG_PATH = CHECKOUT_ENGINE_CATALOG_PATH.parent / 'probe' / 'catalog.toml'

VERA_FOLDER = Path(__file__).parents[1] / 'src' / 'glitchygames' / 'fonts' / 'bitstream_vera'
VERA_PATH = VERA_FOLDER / 'Vera.ttf'
STARTING_CATALOG = '# Header comment\n\n# Another comment\n'
VERA_DESCRIPTION = 'A humanist sans for the screen, open and even.'


@pytest.fixture
def catalog_path(tmp_path: Path) -> Path:
    """Make a catalog folder holding a commented, empty catalog and a copy of Vera and its license.

    Args:
        tmp_path: The test's folder.

    Returns:
        Path: The catalog file.
    """
    shutil.copy(VERA_PATH, tmp_path / 'Vera.ttf')
    shutil.copy(VERA_FOLDER / 'COPYRIGHT.TXT', tmp_path / 'COPYRIGHT.TXT')
    path = tmp_path / 'catalog.toml'
    path.write_text(STARTING_CATALOG, encoding='utf-8')
    return path


def _vera_artifacts(*, catalog_path: Path) -> list[LicenseArtifact]:
    """Give the artifacts Vera's license requires, both its COPYRIGHT.TXT (as the engine's are).

    Returns:
        list[LicenseArtifact]: The license text and the copyright notice.
    """
    content = (catalog_path.parent / 'COPYRIGHT.TXT').read_bytes()
    return [
        LicenseArtifact(
            kind=kind,
            origin='COPYRIGHT.TXT',
            sha256=hashlib.sha256(content).hexdigest(),
            bytes=len(content),
        )
        for kind in ('license-text', 'copyright')
    ]


def _add_vera(*, catalog_path: Path, font_id: str = 'vera-copy') -> None:
    add_entry(
        catalog_path=catalog_path,
        font_path=catalog_path.parent / 'Vera.ttf',
        new_entry=NewFontEntry(
            font_id=font_id,
            family='Bitstream Vera Sans',
            designer='Jim Lyles (Bitstream)',
            description=VERA_DESCRIPTION,
            weight=400,
            italic=False,
            kinds=['readable'],
            grid=None,
            spdx='Bitstream-Vera',
            license_text='COPYRIGHT.TXT',
            reserved_font_name=None,
            review=None,
            sources=[BundledSource(kind='bundled', path='Vera.ttf')],
            required_artifacts=_vera_artifacts(catalog_path=catalog_path),
        ),
    )


def _add_bundled_noto_sans(*, catalog_path: Path, font_id: str) -> None:
    """Add the core Noto Sans as a bundled entry (its file has a designer record)."""
    folder = catalog_path.parent
    shutil.copy(noto_sans_font_path(), folder / 'NotoSans-Regular.ttf')
    license_text = (NOTO_SANS_LICENSE_FOLDER / 'OFL.txt').read_bytes()
    (folder / 'OFL.txt').write_bytes(license_text)
    add_entry(
        catalog_path=catalog_path,
        font_path=folder / 'NotoSans-Regular.ttf',
        new_entry=NewFontEntry(
            font_id=font_id,
            family='Noto Sans',
            designer='Monotype Design Team',
            description='A plain sans for the tests.',
            weight=400,
            italic=False,
            kinds=['readable'],
            grid=None,
            spdx='OFL-1.1',
            license_text='OFL.txt',
            reserved_font_name=None,
            review=None,
            sources=[BundledSource(kind='bundled', path='NotoSans-Regular.ttf')],
            required_artifacts=[
                LicenseArtifact(
                    kind=kind,
                    origin='OFL.txt',
                    sha256=hashlib.sha256(license_text).hexdigest(),
                    bytes=len(license_text),
                )
                for kind in ('license-text', 'copyright')
            ],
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
            designer='Pixel Designer',
            description='A pixel face for tests.',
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
            required_artifacts=_vera_artifacts(catalog_path=catalog_path),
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
    copyright_artifact = artifact.model_copy(update={'kind': 'copyright'})
    entry = NewFontEntry(
        font_id='vera-copy',
        family='Bitstream Vera Sans',
        designer='Example',
        description=VERA_DESCRIPTION,
        weight=400,
        italic=False,
        kinds=['readable'],
        grid=None,
        spdx='Bitstream-Vera',
        license_text='COPYRIGHT.TXT',
        reserved_font_name=None,
        review=None,
        sources=[BundledSource(kind='bundled', path='Vera.ttf')],
        required_artifacts=[artifact, copyright_artifact],
    )

    add_entry(
        catalog_path=catalog_path, font_path=catalog_path.parent / 'Vera.ttf', new_entry=entry
    )

    loaded = load_catalog(path=catalog_path).fonts[0]
    assert loaded.required_artifacts == (artifact, copyright_artifact)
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
                designer='Bad Designer',
                description='A face the models refuse.',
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
    assert headers[:6] == [
        '[[font]]',
        '[font.license]',
        '[[font.required_artifacts]]',
        '[[font.required_artifacts]]',
        '[[font.files]]',
        '[[font.files.sources]]',
    ]
    assert [entry.id for entry in load_catalog(path=catalog_path).fonts] == ['first', 'second']


def test_add_entry_rejects_a_catalog_whose_font_key_is_not_an_array(tmp_path: Path) -> None:
    """A catalog whose font key is not an array of tables is refused."""
    shutil.copy(VERA_PATH, tmp_path / 'Vera.ttf')
    shutil.copy(VERA_FOLDER / 'COPYRIGHT.TXT', tmp_path / 'COPYRIGHT.TXT')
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
        '--description', 'A face for the tool tests.',
        '--designer', 'Jim Lyles (Bitstream)',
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
        '--description', 'A face for the tool tests.',
        '--designer', 'Jim Lyles (Bitstream)',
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
        '--description', 'A face for the tool tests.',
        '--designer', 'Jim Lyles (Bitstream)',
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
            '--description', 'A face for the tool tests.',
        '--designer', 'Jim Lyles (Bitstream)',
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
            '--description', 'A face for the tool tests.',
        '--designer', 'Jim Lyles (Bitstream)',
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
        'COPYRIGHT.TXT',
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
        '--description', 'A face for the tool tests.',
        '--designer', 'Jim Lyles (Bitstream)',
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
    """A file that is no font is a one-line failure, refused before FreeType opens it."""
    corrupt = catalog_path.parent / 'corrupt.ttf'
    corrupt.write_bytes(b'not a font')

    status = main([
        'add',
        '--catalog', str(catalog_path),
        '--font-path', str(corrupt),
        '--id', 'x',
        '--designer', 'Nobody',
        '--family', 'Vera',
        '--description', 'A face for the tool tests.',
        '--kind', 'readable',
        '--spdx', 'Bitstream-Vera',
        '--license-text', 'COPYRIGHT.TXT',
        '--bundled', 'corrupt.ttf',
    ])  # fmt: skip

    assert status == ExitCode.UNUSABLE_INPUT
    error = capsys.readouterr().err
    assert error.startswith('font_catalog: ')
    assert 'is not a font file' in error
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
            designer='Jim Lyles (Bitstream)',
            description=VERA_DESCRIPTION,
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
            required_artifacts=_vera_artifacts(catalog_path=catalog_path),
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


# Task 14: remote sources, derived license artifacts, designer and description

HEBREW_FIXTURE_FOLDER = Path(__file__).parent / 'fonts' / 'fixtures' / 'noto-sans-hebrew'
HEBREW_FONT = (HEBREW_FIXTURE_FOLDER / 'hebrew-400-normal.ttf').read_bytes()
HEBREW_LICENSE = (HEBREW_FIXTURE_FOLDER / 'OFL.txt').read_bytes()
HEBREW_COPYRIGHT = 'Copyright 2024 The Noto Project Authors (https://github.com/notofonts/hebrew)'
HEBREW_FONTSOURCE = 'noto-sans-hebrew:5.3.0:hebrew:400:normal'
HEBREW_FONTSOURCE_URL = (
    'https://cdn.jsdelivr.net/fontsource/fonts/noto-sans-hebrew@5.3.0/hebrew-400-normal.ttf'
)
# Fontsource publishes each font as an npm package; jsDelivr serves the package's files
HEBREW_PACKAGE_URL = 'https://cdn.jsdelivr.net/npm/@fontsource/noto-sans-hebrew@5.3.0/'
HEBREW_GITHUB_ZIP = 'notofonts/hebrew:v2.004:NotoSansHebrew-v2.004.zip:fonts/ttf/Hebrew.ttf'
HEBREW_ZIP_URL = (
    'https://github.com/notofonts/hebrew/releases/download/v2.004/NotoSansHebrew-v2.004.zip'
)
HEBREW_REPOSITORY_URL = 'https://raw.githubusercontent.com/notofonts/hebrew/v2.004/'
HEBREW_DESCRIPTION = 'A plain Hebrew sans in the Noto family, for menus and running text.'
# Fontsource's subset has no designer record (name ID 9): the people come from the README
HEBREW_DESIGNER = 'Monotype Design Team'
# Noto Sans's license folder; its font (a designer record, name ID 9) downloads on demand, so a
# test reads it from the filled font cache (decision 14: no font file is a committed fixture)
NOTO_SANS_LICENSE_FOLDER = (
    Path(__file__).parents[1] / 'src' / 'glitchygames' / 'fonts' / 'licenses' / 'noto-sans'
)


def noto_sans_font_path() -> Path:
    """Find the engine's Noto Sans Regular in the filled font cache.

    Returns:
        Path: The cached file.
    """
    return filled_engine_face_path(font_id='noto-sans-regular')


def _zip_of(*, members: dict[str, bytes]) -> bytes:
    """Build a release archive in memory, as a GitHub release attaches one."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, mode='w', compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in members.items():
            archive.writestr(name, content)
    return buffer.getvalue()


def _hebrew_add_arguments(*, catalog_path: Path, extra: Sequence[str]) -> list[str]:
    return [
        'add',
        '--catalog', str(catalog_path),
        '--fetch',
        '--id', 'noto-sans-hebrew-regular',
        '--family', 'Noto Sans Hebrew',
        '--description', HEBREW_DESCRIPTION,
        '--designer', HEBREW_DESIGNER,
        '--kind', 'readable',
        '--spdx', 'OFL-1.1',
        *extra,
    ]  # fmt: skip


def test_parse_github_zip_reads_its_four_fields() -> None:
    """REPOSITORY:TAG:ASSET:MEMBER: the member keeps any further colons' text whole."""
    request = parse_github_zip(text=HEBREW_GITHUB_ZIP)

    assert request == GithubZipRequest(
        repository='notofonts/hebrew',
        tag='v2.004',
        asset='NotoSansHebrew-v2.004.zip',
        member='fonts/ttf/Hebrew.ttf',
    )


def test_main_refuses_a_github_zip_with_three_fields(catalog_path: Path) -> None:
    """A zip source without its member is a usage error, and nothing is written."""
    with pytest.raises(SystemExit) as raised:
        main(
            _hebrew_add_arguments(
                catalog_path=catalog_path,
                extra=[
                    '--github-zip',
                    'notofonts/hebrew:v2.004:Hebrew.zip',
                ],
            ),
            transport=FontHosts().transport(),
        )

    assert raised.value.code == ExitCode.ARGUMENT_PARSER_ERROR
    assert catalog_path.read_text(encoding='utf-8') == STARTING_CATALOG


def test_add_fetch_measures_the_downloaded_file_and_the_zip(
    catalog_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Fetched from Fontsource and a release zip: the hash, size, scripts and asset are measured."""
    archive = _zip_of(members={'fonts/ttf/Hebrew.ttf': HEBREW_FONT, 'OFL.txt': HEBREW_LICENSE})
    hosts = FontHosts()
    hosts.serve_jsdelivr(url=HEBREW_FONTSOURCE_URL, content=HEBREW_FONT)
    hosts.serve_github_asset(url=HEBREW_ZIP_URL, content=archive)
    hosts.serve_jsdelivr(url=f'{HEBREW_PACKAGE_URL}LICENSE', content=HEBREW_LICENSE)

    status = main(
        _hebrew_add_arguments(
            catalog_path=catalog_path,
            extra=[
                '--fontsource',
                HEBREW_FONTSOURCE,
                '--github-zip',
                HEBREW_GITHUB_ZIP,
            ],
        ),
        transport=hosts.transport(),
    )

    assert status == ExitCode.SUCCESS, capsys.readouterr().err
    entry = required(
        load_catalog(path=catalog_path).entry(font_id='noto-sans-hebrew-regular'), what='entry'
    )
    (font_file,) = entry.files
    assert font_file.sha256 == hashlib.sha256(HEBREW_FONT).hexdigest()
    assert font_file.bytes == len(HEBREW_FONT)
    assert font_file.format == 'ttf'
    assert entry.scripts == {'Hebr'}
    fontsource, github_zip = font_file.sources
    assert fontsource.kind == 'fontsource'
    assert github_zip == GithubZipSource(
        kind='github-zip',
        repository='notofonts/hebrew',
        tag='v2.004',
        asset='NotoSansHebrew-v2.004.zip',
        member='fonts/ttf/Hebrew.ttf',
        asset_sha256=hashlib.sha256(archive).hexdigest(),
        asset_bytes=len(archive),
    )
    # Nothing but the catalog and the license folder is written beside the catalog
    assert sorted(path.name for path in catalog_path.parent.iterdir()) == [
        'COPYRIGHT.TXT',
        'Vera.ttf',
        'catalog.toml',
        'licenses',
    ]


def test_add_fetch_derives_and_pins_an_ofl_faces_license_text_and_copyright(
    catalog_path: Path,
) -> None:
    """The repository's license text and the name table's copyright line are committed, pinned."""
    hosts = FontHosts()
    hosts.serve_jsdelivr(url=HEBREW_FONTSOURCE_URL, content=HEBREW_FONT)
    hosts.serve_jsdelivr(url=f'{HEBREW_PACKAGE_URL}LICENSE', content=HEBREW_LICENSE)

    status = main(
        _hebrew_add_arguments(catalog_path=catalog_path, extra=['--fontsource', HEBREW_FONTSOURCE]),
        transport=hosts.transport(),
    )

    assert status == ExitCode.SUCCESS
    catalog = load_catalog(path=catalog_path)
    entry = required(catalog.entry(font_id='noto-sans-hebrew-regular'), what='entry')
    folder = catalog_path.parent / 'licenses' / 'noto-sans-hebrew'
    license_file = folder / 'LICENSE'
    copyright_file = folder / 'COPYRIGHT.txt'
    assert license_file.read_bytes() == HEBREW_LICENSE
    assert copyright_file.read_text(encoding='utf-8') == f'{HEBREW_COPYRIGHT}\n'
    assert entry.license.text == 'licenses/noto-sans-hebrew/LICENSE'
    assert {artifact.kind: artifact.origin for artifact in entry.required_artifacts} == {
        'license-text': 'licenses/noto-sans-hebrew/LICENSE',
        'copyright': 'licenses/noto-sans-hebrew/COPYRIGHT.txt',
    }
    for artifact in entry.required_artifacts:
        content = (catalog_path.parent / artifact.origin).read_bytes()
        assert artifact.sha256 == hashlib.sha256(content).hexdigest()
        assert artifact.bytes == len(content)
        assert not artifact.shown_to_players
    assert license_problems(entry=entry, catalog=catalog) == []
    assert entry.designer == 'Monotype Design Team'
    assert entry.description == HEBREW_DESCRIPTION


def test_add_fetch_records_the_notices_its_repository_has(catalog_path: Path) -> None:
    """A release's repository files (license, NOTICE, AUTHORS, FONTLOG) are all recorded."""
    archive = _zip_of(members={'fonts/ttf/Hebrew.ttf': HEBREW_FONT})
    hosts = FontHosts()
    hosts.serve_github_asset(url=HEBREW_ZIP_URL, content=archive)
    hosts.serve_github_raw(url=f'{HEBREW_REPOSITORY_URL}OFL.txt', content=HEBREW_LICENSE)
    hosts.serve_github_raw(url=f'{HEBREW_REPOSITORY_URL}NOTICE', content=b'Notice text\n')
    hosts.serve_github_raw(url=f'{HEBREW_REPOSITORY_URL}AUTHORS.txt', content=b'Authors\n')
    hosts.serve_github_raw(url=f'{HEBREW_REPOSITORY_URL}FONTLOG.txt', content=b'Fontlog\n')

    status = main(
        _hebrew_add_arguments(catalog_path=catalog_path, extra=['--github-zip', HEBREW_GITHUB_ZIP]),
        transport=hosts.transport(),
    )

    assert status == ExitCode.SUCCESS
    entry = required(
        load_catalog(path=catalog_path).entry(font_id='noto-sans-hebrew-regular'), what='entry'
    )
    assert [(artifact.kind, artifact.origin) for artifact in entry.required_artifacts] == [
        ('license-text', 'licenses/noto-sans-hebrew/OFL.txt'),
        ('copyright', 'licenses/noto-sans-hebrew/COPYRIGHT.txt'),
        ('notice', 'licenses/noto-sans-hebrew/NOTICE'),
        ('authors', 'licenses/noto-sans-hebrew/AUTHORS.txt'),
        ('fontlog', 'licenses/noto-sans-hebrew/FONTLOG.txt'),
    ]


def test_an_entry_missing_a_required_artifact_is_refused_naming_it(
    catalog_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """No license text in the repository: refused, naming the kind and its option; no write."""
    hosts = FontHosts()
    hosts.serve_jsdelivr(url=HEBREW_FONTSOURCE_URL, content=HEBREW_FONT)

    status = main(
        _hebrew_add_arguments(catalog_path=catalog_path, extra=['--fontsource', HEBREW_FONTSOURCE]),
        transport=hosts.transport(),
    )

    assert status == ExitCode.UNUSABLE_INPUT
    error = capsys.readouterr().err
    assert 'license-text' in error
    assert '--artifact license-text=URL' in error
    assert catalog_path.read_text(encoding='utf-8') == STARTING_CATALOG
    assert not (catalog_path.parent / 'licenses').exists()


def test_an_artifact_option_supplies_what_the_repository_lacks(catalog_path: Path) -> None:
    """--artifact KIND=URL downloads and commits the artifact; --shown-to-players marks credits."""
    license_url = 'https://raw.githubusercontent.com/notofonts/hebrew/main/OFL.txt'
    hosts = FontHosts()
    hosts.serve_jsdelivr(url=HEBREW_FONTSOURCE_URL, content=HEBREW_FONT)
    hosts.serve_github_raw(url=license_url, content=HEBREW_LICENSE)

    status = main(
        _hebrew_add_arguments(
            catalog_path=catalog_path,
            extra=[
                '--fontsource',
                HEBREW_FONTSOURCE,
                '--artifact',
                f'license-text={license_url}',
                '--shown-to-players',
            ],
        ),
        transport=hosts.transport(),
    )

    assert status == ExitCode.SUCCESS
    entry = required(
        load_catalog(path=catalog_path).entry(font_id='noto-sans-hebrew-regular'), what='entry'
    )
    shown = {artifact.kind: artifact.shown_to_players for artifact in entry.required_artifacts}
    assert shown == {'license-text': False, 'copyright': True}
    assert (catalog_path.parent / 'licenses' / 'noto-sans-hebrew' / 'OFL.txt').read_bytes() == (
        HEBREW_LICENSE
    )
    # The repository was not searched for a license text the option gave
    assert f'{HEBREW_PACKAGE_URL}LICENSE' not in hosts.requested


def test_an_artifact_option_whose_url_is_absent_is_refused(
    catalog_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """An --artifact URL that answers 404 is refused, naming it; nothing is written."""
    hosts = FontHosts()
    hosts.serve_jsdelivr(url=HEBREW_FONTSOURCE_URL, content=HEBREW_FONT)
    missing = 'https://raw.githubusercontent.com/notofonts/hebrew/main/OFL.txt'

    status = main(
        _hebrew_add_arguments(
            catalog_path=catalog_path,
            extra=[
                '--fontsource',
                HEBREW_FONTSOURCE,
                '--artifact',
                f'license-text={missing}',
            ],
        ),
        transport=hosts.transport(),
    )

    assert status == ExitCode.UNUSABLE_INPUT
    assert missing in capsys.readouterr().err
    assert catalog_path.read_text(encoding='utf-8') == STARTING_CATALOG


@pytest.mark.parametrize(
    'bad', ['license-text', 'unknown=https://example.test/x', 'notice=http://x']
)
def test_main_refuses_a_malformed_artifact_option(catalog_path: Path, bad: str) -> None:
    """--artifact needs KIND=URL with a known kind and an https URL."""
    with pytest.raises(SystemExit) as raised:
        main(
            _hebrew_add_arguments(
                catalog_path=catalog_path,
                extra=[
                    '--fontsource',
                    HEBREW_FONTSOURCE,
                    '--artifact',
                    bad,
                ],
            ),
            transport=FontHosts().transport(),
        )

    assert raised.value.code == ExitCode.ARGUMENT_PARSER_ERROR


def test_a_remote_only_entry_needs_no_bundled_source(catalog_path: Path) -> None:
    """A Fontsource-only face is written with that one source and no bundled file."""
    hosts = FontHosts()
    hosts.serve_jsdelivr(url=HEBREW_FONTSOURCE_URL, content=HEBREW_FONT)
    hosts.serve_jsdelivr(url=f'{HEBREW_PACKAGE_URL}LICENSE', content=HEBREW_LICENSE)

    assert (
        main(
            _hebrew_add_arguments(
                catalog_path=catalog_path, extra=['--fontsource', HEBREW_FONTSOURCE]
            ),
            transport=hosts.transport(),
        )
        == ExitCode.SUCCESS
    )

    catalog = load_catalog(path=catalog_path)
    entry = required(catalog.entry(font_id='noto-sans-hebrew-regular'), what='entry')
    assert [source.kind for source in entry.files[0].sources] == ['fontsource']
    assert catalog.bundled_path(file=entry.files[0]) is None


def test_add_fetch_refuses_sources_that_disagree(
    catalog_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Every remote source must give the same bytes, or the pin would fail one of them."""
    archive = _zip_of(
        members={'fonts/ttf/Hebrew.ttf': HEBREW_FONT[:-1] + bytes([HEBREW_FONT[-1] ^ 0xFF])}
    )
    hosts = FontHosts()
    hosts.serve_jsdelivr(url=HEBREW_FONTSOURCE_URL, content=HEBREW_FONT)
    hosts.serve_github_asset(url=HEBREW_ZIP_URL, content=archive)

    status = main(
        _hebrew_add_arguments(
            catalog_path=catalog_path,
            extra=[
                '--fontsource',
                HEBREW_FONTSOURCE,
                '--github-zip',
                HEBREW_GITHUB_ZIP,
            ],
        ),
        transport=hosts.transport(),
    )

    assert status == ExitCode.UNUSABLE_INPUT
    assert HEBREW_ZIP_URL in capsys.readouterr().err
    assert catalog_path.read_text(encoding='utf-8') == STARTING_CATALOG


@pytest.mark.parametrize(
    ('arrange', 'expected', 'status_expected'),
    [
        pytest.param(lambda hosts: None, 'HTTP 404', ExitCode.UNUSABLE_INPUT, id='font_absent'),
        pytest.param(
            lambda hosts: hosts.serve_github_asset(
                url=HEBREW_ZIP_URL, content=_zip_of(members={'other.ttf': HEBREW_FONT})
            ),
            "no member 'fonts/ttf/Hebrew.ttf'",
            ExitCode.UNUSABLE_INPUT,
            id='member_absent',
        ),
        pytest.param(
            lambda hosts: hosts.serve_github_asset(url=HEBREW_ZIP_URL, content=b'not a zip'),
            'could not be read',
            ExitCode.UNUSABLE_INPUT,
            id='archive_unreadable',
        ),
        # A host that fails is the network's trouble, not the input's: unavailable
        pytest.param(
            lambda hosts: hosts.time_out(url=HEBREW_ZIP_URL),
            'ReadTimeout',
            ExitCode.SERVICE_UNAVAILABLE,
            id='timeout',
        ),
        pytest.param(
            lambda hosts: hosts.answer_status(url=HEBREW_ZIP_URL, status_code=503),
            'HTTP 503',
            ExitCode.SERVICE_UNAVAILABLE,
            id='host_error',
        ),
    ],
)
def test_add_fetch_reports_a_source_it_cannot_measure(
    catalog_path: Path,
    capsys: pytest.CaptureFixture[str],
    arrange: Callable[[FontHosts], None],
    expected: str,
    status_expected: ExitCode,
) -> None:
    """A source that gives nothing to measure is a one-line refusal naming why; nothing written."""
    hosts = FontHosts()
    arrange(hosts)

    status = main(
        _hebrew_add_arguments(catalog_path=catalog_path, extra=['--github-zip', HEBREW_GITHUB_ZIP]),
        transport=hosts.transport(),
    )

    assert status == status_expected
    assert expected in capsys.readouterr().err
    assert catalog_path.read_text(encoding='utf-8') == STARTING_CATALOG


def test_add_fetch_with_downloads_forbidden_is_refused_as_unavailable(
    catalog_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """No transport, GLITCHYGAMES_FONT_DOWNLOADS=never (the harness): refused, no traceback."""
    status = main(
        _hebrew_add_arguments(catalog_path=catalog_path, extra=['--fontsource', HEBREW_FONTSOURCE])
    )

    assert status == ExitCode.SERVICE_UNAVAILABLE
    assert capsys.readouterr().err.startswith('font_catalog: ')


@pytest.mark.parametrize(
    ('arguments', 'expected'),
    [
        pytest.param(['--github-zip', HEBREW_GITHUB_ZIP], '--fetch', id='zip_without_fetch'),
        pytest.param(
            ['--artifact', 'notice=https://example.test/NOTICE'], '--fetch', id='artifact'
        ),
        pytest.param([], '--font-path or --fetch', id='no_file'),
    ],
)
def test_add_without_fetch_refuses_what_needs_a_download(
    catalog_path: Path, arguments: list[str], expected: str
) -> None:
    """A zip source (its archive must be measured) and --artifact both need --fetch."""
    with pytest.raises(SystemExit) as raised:
        main([
            'add',
            '--catalog',
            str(catalog_path),
            '--id',
            'x',
            '--family',
            'Vera',
            '--description',
            'A face.',
            '--kind',
            'readable',
            '--spdx',
            'Bitstream-Vera',
            '--license-text',
            'COPYRIGHT.TXT',
            '--fontsource',
            HEBREW_FONTSOURCE,
            *(['--font-path', str(catalog_path.parent / 'Vera.ttf')] if arguments else []),
            *arguments,
        ])

    assert raised.value.code == ExitCode.ARGUMENT_PARSER_ERROR


def test_add_refuses_both_a_font_path_and_fetch(catalog_path: Path) -> None:
    """The file is measured from one place: a local path or the download, never both."""
    with pytest.raises(SystemExit) as raised:
        main(
            _hebrew_add_arguments(
                catalog_path=catalog_path,
                extra=[
                    '--fontsource',
                    HEBREW_FONTSOURCE,
                    '--font-path',
                    str(catalog_path.parent / 'Vera.ttf'),
                ],
            ),
            transport=FontHosts().transport(),
        )

    assert raised.value.code == ExitCode.ARGUMENT_PARSER_ERROR


def test_add_fetch_takes_the_format_from_a_release_asset_or_the_option(catalog_path: Path) -> None:
    """A Fontsource-only fetch needs --format unless the file is TTF: --format woff2 asks for it."""
    woff2_url = HEBREW_FONTSOURCE_URL.replace('.ttf', '.woff2')
    hosts = FontHosts()
    hosts.serve_jsdelivr(url=woff2_url, content=HEBREW_FONT)
    hosts.serve_jsdelivr(url=f'{HEBREW_PACKAGE_URL}LICENSE', content=HEBREW_LICENSE)

    status = main(
        _hebrew_add_arguments(
            catalog_path=catalog_path,
            extra=[
                '--fontsource',
                HEBREW_FONTSOURCE,
                '--format',
                'woff2',
            ],
        ),
        transport=hosts.transport(),
    )

    assert status == ExitCode.SUCCESS
    assert woff2_url in hosts.requested
    entry = required(
        load_catalog(path=catalog_path).entry(font_id='noto-sans-hebrew-regular'), what='entry'
    )
    assert entry.files[0].format == 'woff2'


def test_add_names_the_designer_from_the_designer_record_and_the_option_overrides_it(
    catalog_path: Path,
) -> None:
    """Without --designer the font's designer record (name ID 9); with it, the option's text."""
    folder = catalog_path.parent
    shutil.copy(noto_sans_font_path(), folder / 'NotoSans-Regular.ttf')
    shutil.copy(NOTO_SANS_LICENSE_FOLDER / 'OFL.txt', folder / 'OFL.txt')
    base = [
        'add',
        '--catalog', str(catalog_path),
        '--font-path', str(folder / 'NotoSans-Regular.ttf'),
        '--family', 'Noto Sans',
        '--description', 'A plain sans for the tests.',
        '--kind', 'readable',
        '--spdx', 'OFL-1.1',
        '--license-text', 'OFL.txt',
        '--bundled', 'NotoSans-Regular.ttf',
    ]  # fmt: skip

    assert main([*base, '--id', 'derived']) == ExitCode.SUCCESS
    assert main([*base, '--id', 'given', '--designer', 'Somebody Else']) == ExitCode.SUCCESS

    catalog = load_catalog(path=catalog_path)
    assert required(catalog.entry(font_id='derived'), what='derived').designer == (
        'Monotype Design Team'
    )
    assert required(catalog.entry(font_id='given'), what='given').designer == 'Somebody Else'


def test_add_never_names_the_copyright_holder_as_the_designer(
    catalog_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Vera has a copyright line but no designer record: the tool asks for --designer."""
    status = main([
        'add',
        '--catalog', str(catalog_path),
        '--font-path', str(catalog_path.parent / 'Vera.ttf'),
        '--id', 'vera-copy',
        '--family', 'Bitstream Vera Sans',
        '--description', VERA_DESCRIPTION,
        '--kind', 'readable',
        '--spdx', 'Bitstream-Vera',
        '--license-text', 'COPYRIGHT.TXT',
        '--bundled', 'Vera.ttf',
    ])  # fmt: skip

    assert status == ExitCode.UNUSABLE_INPUT
    error = capsys.readouterr().err
    assert '--designer' in error
    assert 'name ID 9' in error
    assert catalog_path.read_text(encoding='utf-8') == STARTING_CATALOG


def test_add_without_a_description_is_a_usage_error(catalog_path: Path) -> None:
    """A new entry must say what the face looks like (decision 16)."""
    with pytest.raises(SystemExit) as raised:
        main([
            'add',
            '--catalog',
            str(catalog_path),
            '--font-path',
            str(catalog_path.parent / 'Vera.ttf'),
            '--id',
            'x',
            '--family',
            'Vera',
            '--kind',
            'readable',
            '--spdx',
            'Bitstream-Vera',
            '--license-text',
            'COPYRIGHT.TXT',
            '--bundled',
            'Vera.ttf',
        ])

    assert raised.value.code == ExitCode.ARGUMENT_PARSER_ERROR


@pytest.mark.parametrize('description', ['Two\nlines.', '   '])
def test_add_refuses_a_description_that_is_not_one_line_of_text(
    catalog_path: Path, description: str
) -> None:
    """A description is one line of plain text: a line break or nothing but spaces is refused."""
    status = main([
        'add',
        '--catalog',
        str(catalog_path),
        '--font-path',
        str(catalog_path.parent / 'Vera.ttf'),
        '--id',
        'x',
        '--family',
        'Vera',
        '--description',
        description,
        '--kind',
        'readable',
        '--spdx',
        'Bitstream-Vera',
        '--license-text',
        'COPYRIGHT.TXT',
        '--bundled',
        'Vera.ttf',
    ])

    assert status == ExitCode.UNUSABLE_INPUT
    assert catalog_path.read_text(encoding='utf-8') == STARTING_CATALOG


def test_add_refuses_a_face_whose_designer_cannot_be_derived(
    catalog_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A file with no designer record (here no name table at all): the tool asks for --designer."""
    (catalog_path.parent / 'COPYRIGHT.TXT').write_text('No notice here.\n', encoding='utf-8')
    corrupt = catalog_path.parent / 'nameless.ttf'
    corrupt.write_bytes(b'not a font')

    status = main([
        'add',
        '--catalog',
        str(catalog_path),
        '--font-path',
        str(corrupt),
        '--id',
        'x',
        '--family',
        'Vera',
        '--description',
        'A face.',
        '--kind',
        'readable',
        '--spdx',
        'CC0-1.0',
        '--license-text',
        'COPYRIGHT.TXT',
        '--bundled',
        'nameless.ttf',
    ])

    assert status == ExitCode.UNUSABLE_INPUT
    assert '--designer' in capsys.readouterr().err


def test_add_refuses_a_license_folder_file_with_other_bytes(
    catalog_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A family's committed license file is never overwritten with other bytes; nothing written."""
    folder = catalog_path.parent / 'licenses' / 'noto-sans-hebrew'
    folder.mkdir(parents=True)
    (folder / 'LICENSE').write_bytes(b'an older license text\n')
    hosts = FontHosts()
    hosts.serve_jsdelivr(url=HEBREW_FONTSOURCE_URL, content=HEBREW_FONT)
    hosts.serve_jsdelivr(url=f'{HEBREW_PACKAGE_URL}LICENSE', content=HEBREW_LICENSE)

    status = main(
        _hebrew_add_arguments(catalog_path=catalog_path, extra=['--fontsource', HEBREW_FONTSOURCE]),
        transport=hosts.transport(),
    )

    assert status == ExitCode.UNUSABLE_INPUT
    assert 'licenses/noto-sans-hebrew/LICENSE' in capsys.readouterr().err
    assert (folder / 'LICENSE').read_bytes() == b'an older license text\n'
    assert sorted(path.name for path in folder.iterdir()) == ['LICENSE']
    assert catalog_path.read_text(encoding='utf-8') == STARTING_CATALOG


def test_a_second_face_of_a_family_shares_its_license_folder(catalog_path: Path) -> None:
    """A family's second face with identical artifacts shares the committed files as they are."""
    hosts = FontHosts()
    hosts.serve_jsdelivr(url=HEBREW_FONTSOURCE_URL, content=HEBREW_FONT)
    hosts.serve_jsdelivr(url=f'{HEBREW_PACKAGE_URL}LICENSE', content=HEBREW_LICENSE)
    arguments = _hebrew_add_arguments(
        catalog_path=catalog_path, extra=['--fontsource', HEBREW_FONTSOURCE]
    )

    assert main(arguments, transport=hosts.transport()) == ExitCode.SUCCESS
    second = [*arguments]
    second[second.index('noto-sans-hebrew-regular')] = 'noto-sans-hebrew-copy'
    assert main(second, transport=hosts.transport()) == ExitCode.SUCCESS

    catalog = load_catalog(path=catalog_path)
    first_entry, second_entry = catalog.fonts
    assert first_entry.required_artifacts == second_entry.required_artifacts


def test_designer_record_reads_name_id_9() -> None:
    """The name table's designer string of a TrueType file; Vera and the subsets have none."""
    noto_sans = noto_sans_font_path().read_bytes()
    assert designer_record(font_bytes=noto_sans) == 'Monotype Design Team'
    assert designer_record(font_bytes=VERA_PATH.read_bytes()) is None
    # Fontsource's subsets drop the record
    assert designer_record(font_bytes=HEBREW_FONT) is None


@pytest.mark.parametrize(
    ('raw', 'designer'),
    [
        pytest.param(
            '  Elliott Scott,\n Megan Eiswerth  ', 'Elliott Scott, Megan Eiswerth', id='spaces'
        ),
        pytest.param(' \n ', None, id='blank'),
    ],
)
def test_designer_record_is_one_trimmed_line(raw: str, designer: str | None) -> None:
    """Line breaks and runs of spaces become one space; a blank record names nobody."""
    encoded = raw.encode('utf-16-be')
    font_bytes = _sfnt(
        version=0x00010000,
        tables=[
            (
                b'name',
                struct.pack('>HHH', 0, 1, 18)
                + struct.pack('>6H', 3, 1, 0x409, 9, len(encoded), 0)
                + encoded,
            )
        ],
    )

    assert designer_record(font_bytes=font_bytes) == designer


def test_copyright_notice_reads_the_name_table() -> None:
    """The name table's copyright string (name ID 0) of a TrueType file, None for anything else."""
    assert copyright_notice(font_bytes=HEBREW_FONT) == HEBREW_COPYRIGHT
    assert copyright_notice(font_bytes=VERA_PATH.read_bytes()) == (
        'Copyright (c) 2003 by Bitstream, Inc. All Rights Reserved.'
    )
    assert copyright_notice(font_bytes=b'not a font') is None
    assert copyright_notice(font_bytes=b'\x00\x01\x00\x00' + b'\x00' * 4) is None


def test_copyright_notice_of_a_font_without_one_is_none() -> None:
    """A font whose name table has no copyright record (or no name table) has no notice."""
    # The sfnt header of a TrueType file with one table, which is not the name table
    no_name_table = struct.pack('>IHHHH', 0x00010000, 1, 16, 0, 0) + struct.pack(
        '>4sIII', b'head', 0, 28, 0
    )
    # A name table whose only record is the family name (ID 1), in Windows UTF-16
    family = 'Sample'.encode('utf-16-be')
    name_table = struct.pack('>HHH', 0, 1, 18) + struct.pack('>6H', 3, 1, 0x409, 1, len(family), 0)
    only_family = (
        struct.pack('>IHHHH', 0x00010000, 1, 16, 0, 0)
        + struct.pack('>4sIII', b'name', 0, 28, len(name_table) + len(family))
        + name_table
        + family
    )

    assert copyright_notice(font_bytes=no_name_table) is None
    assert copyright_notice(font_bytes=only_family) is None


@pytest.mark.parametrize(
    ('platform', 'encoding', 'language', 'encoded'),
    [
        (3, 1, 0x409, 'Copyright 2001 Sample'.encode('utf-16-be')),
        (3, 10, 0x407, 'Copyright 2001 Sample'.encode('utf-16-be')),
        (1, 0, 0, 'Copyright 2001 Sample'.encode('mac_roman')),
        (0, 3, 0, 'Copyright 2001 Sample'.encode('utf-16-be')),
    ],
)
def test_copyright_notice_reads_each_platforms_encoding(
    platform: int, encoding: int, language: int, encoded: bytes
) -> None:
    """Windows (UTF-16, any language), Macintosh Roman and Unicode records are each decoded."""
    name_table = struct.pack('>HHH', 0, 1, 18) + struct.pack(
        '>6H', platform, encoding, language, 0, len(encoded), 0
    )
    font = (
        struct.pack('>IHHHH', 0x4F54544F, 1, 16, 0, 0)
        + struct.pack('>4sIII', b'name', 0, 28, len(name_table) + len(encoded))
        + name_table
        + encoded
    )

    assert copyright_notice(font_bytes=font) == 'Copyright 2001 Sample'


def test_family_slug_is_the_lowercase_hyphenated_family() -> None:
    """A family's license folder name: lowercase letters and digits joined by single hyphens."""
    assert family_slug(family='Noto Sans Hebrew') == 'noto-sans-hebrew'
    assert family_slug(family='Press Start 2P') == 'press-start-2p'
    assert family_slug(family='  Atkinson  Hyperlegible: Next ') == 'atkinson-hyperlegible-next'


def _write_descriptions(*, folder: Path, text: str) -> Path:
    path = folder / 'descriptions.toml'
    path.write_text(text, encoding='utf-8')
    return path


def _strip_designer_and_description(*, catalog_path: Path) -> None:
    """Make a catalog as it was before Task 14: entries without a designer or description."""
    lines = catalog_path.read_text(encoding='utf-8').splitlines(keepends=True)
    catalog_path.write_text(
        ''.join(line for line in lines if not line.startswith(('designer = ', 'description = '))),
        encoding='utf-8',
    )


def test_describe_fills_every_entrys_designer_and_description(
    catalog_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The designer from the bundled file's designer record unless given; comments kept."""
    _add_bundled_noto_sans(catalog_path=catalog_path, font_id='first')
    _add_bundled_noto_sans(catalog_path=catalog_path, font_id='second')
    _strip_designer_and_description(catalog_path=catalog_path)
    descriptions = _write_descriptions(
        folder=catalog_path.parent,
        text=(
            '[faces.first]\ndescription = "The first face."\n\n'
            '[faces.second]\ndescription = "The second face."\ndesigner = "Jim Lyles"\n'
        ),
    )

    status = main(['describe', '--catalog', str(catalog_path), '--descriptions', str(descriptions)])

    assert status == ExitCode.SUCCESS
    assert capsys.readouterr().out == (
        'first: Monotype Design Team: The first face.\nsecond: Jim Lyles: The second face.\n'
    )
    catalog = load_catalog(path=catalog_path)
    assert [(entry.designer, entry.description) for entry in catalog.fonts] == [
        ('Monotype Design Team', 'The first face.'),
        ('Jim Lyles', 'The second face.'),
    ]
    text = catalog_path.read_text(encoding='utf-8')
    assert text.startswith(STARTING_CATALOG)
    # Each entry's designer and description sit right after its family
    first = text.split('[[font]]')[1]
    keys = [line.split(' = ')[0] for line in first.splitlines() if ' = ' in line][:4]
    assert keys == ['id', 'family', 'designer', 'description']


def test_describe_never_names_the_copyright_holder_as_the_designer(catalog_path: Path) -> None:
    """Vera's file has a copyright line and no designer record: the file must name the designer."""
    _add_vera(catalog_path=catalog_path, font_id='first')
    _strip_designer_and_description(catalog_path=catalog_path)
    before = catalog_path.read_bytes()
    descriptions = _write_descriptions(
        folder=catalog_path.parent, text='[faces.first]\ndescription = "A face."\n'
    )

    with pytest.raises(ValueError, match=r'name ID 9.*\[faces\.first\]'):
        describe_entries(catalog_path=catalog_path, descriptions_path=descriptions)

    assert catalog_path.read_bytes() == before


@pytest.mark.parametrize(
    ('descriptions_text', 'expected'),
    [
        pytest.param('[faces.absent]\ndescription = "A face."\n', 'absent', id='unknown_id'),
        pytest.param('[faces.first]\ndesigner = "X"\n', 'description', id='no_description'),
        pytest.param('[faces.first]\ndescription = "Two\\nlines."\n', 'one line', id='two_lines'),
        pytest.param('[faces.first]\ndescription = "A"\nextra = 1\n', 'extra', id='extra_key'),
    ],
)
def test_describe_refuses_a_bad_descriptions_file_and_writes_nothing(
    catalog_path: Path, descriptions_text: str, expected: str
) -> None:
    """An unknown id, a missing description, two lines or an unknown key: refused, file intact."""
    _add_vera(catalog_path=catalog_path, font_id='first')
    before = catalog_path.read_bytes()
    descriptions = _write_descriptions(folder=catalog_path.parent, text=descriptions_text)

    with pytest.raises(ValueError, match=expected):
        describe_entries(catalog_path=catalog_path, descriptions_path=descriptions)

    assert catalog_path.read_bytes() == before


def test_describe_refuses_an_entry_whose_designer_cannot_be_derived(catalog_path: Path) -> None:
    """No bundled file to read a designer record from: the descriptions must name a designer."""
    _add_vera(catalog_path=catalog_path, font_id='first')
    text = catalog_path.read_text(encoding='utf-8').replace(
        'kind = "bundled"\npath = "Vera.ttf"',
        'kind = "github"\nrepository = "owner/name"\ntag = "v1"\nasset = "Vera.ttf"',
    )
    catalog_path.write_text(text, encoding='utf-8')
    (catalog_path.parent / 'COPYRIGHT.TXT').write_text('No notice.\n', encoding='utf-8')
    descriptions = _write_descriptions(
        folder=catalog_path.parent, text='[faces.first]\ndescription = "A face."\n'
    )

    with pytest.raises(ValueError, match='designer'):
        describe_entries(catalog_path=catalog_path, descriptions_path=descriptions)


def test_main_describe_reports_a_refusal_with_a_failing_status(
    catalog_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A refused descriptions file is a one-line failure, not a traceback."""
    _add_vera(catalog_path=catalog_path, font_id='first')
    descriptions = _write_descriptions(
        folder=catalog_path.parent, text='[faces.absent]\ndescription = "A face."\n'
    )

    status = main(['describe', '--catalog', str(catalog_path), '--descriptions', str(descriptions)])

    assert status == ExitCode.UNUSABLE_INPUT
    assert capsys.readouterr().err.startswith('font_catalog: ')


# The manual source check (scripts/check_font_sources.py)


def _remote_catalog(*, folder: Path, sources_text: str, content: bytes) -> Path:
    """Write a one-entry catalog whose file has these remote sources, pinned to ``content``."""
    folder.mkdir(parents=True, exist_ok=True)
    license_text = b'Copyright 2024 Example\n'
    (folder / 'OFL.txt').write_bytes(license_text)
    license_hash = hashlib.sha256(license_text).hexdigest()
    path = folder / 'catalog.toml'
    path.write_text(
        f"""[[font]]
id = "remote-sans"
family = "Remote Sans"
designer = "Example"
description = "A face for the source check."
weight = 400
italic = false
kinds = ["readable"]
scripts = ["Hebr"]

[font.license]
spdx = "OFL-1.1"
text = "OFL.txt"

[[font.required_artifacts]]
kind = "license-text"
origin = "OFL.txt"
sha256 = "{license_hash}"
bytes = {len(license_text)}

[[font.files]]
format = "ttf"
sha256 = "{hashlib.sha256(content).hexdigest()}"
bytes = {len(content)}
{sources_text}""",
        encoding='utf-8',
    )
    return path


HEBREW_FONTSOURCE_TABLE = """
[[font.files.sources]]
kind = "fontsource"
font_id = "noto-sans-hebrew"
version = "5.3.0"
subset = "hebrew"
weight = 400
style = "normal"
"""


def test_the_source_check_reports_a_match_and_a_mismatch_one_line_each(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Every remote source is fetched alone and compared with the pin; one line per source."""
    archive = _zip_of(members={'fonts/ttf/Hebrew.ttf': HEBREW_FONT})
    zip_table = f"""
[[font.files.sources]]
kind = "github-zip"
repository = "notofonts/hebrew"
tag = "v2.004"
asset = "NotoSansHebrew-v2.004.zip"
member = "fonts/ttf/Hebrew.ttf"
asset_sha256 = "{hashlib.sha256(archive).hexdigest()}"
asset_bytes = {len(archive)}
"""
    catalog = _remote_catalog(
        folder=tmp_path / 'fonts',
        sources_text=HEBREW_FONTSOURCE_TABLE + zip_table,
        content=HEBREW_FONT,
    )
    hosts = FontHosts()
    hosts.serve_jsdelivr(
        url=HEBREW_FONTSOURCE_URL, content=HEBREW_FONT[:-1] + bytes([HEBREW_FONT[-1] ^ 0xFF])
    )
    hosts.serve_github_asset(url=HEBREW_ZIP_URL, content=archive)

    status = check_font_sources_main(['--catalog', str(catalog)], transport=hosts.transport())

    assert status == ExitCode.UNUSABLE_INPUT
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 3
    assert lines[0].startswith(f'FAIL remote-sans {HEBREW_FONTSOURCE_URL}: ')
    assert 'SHA-256' in lines[0]
    assert lines[1] == f'ok   remote-sans {HEBREW_ZIP_URL}'
    assert lines[2] == '1 of 2 remote sources match their pins'


def test_the_source_check_passes_when_every_source_matches(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """All sources match: success, with the count."""
    catalog = _remote_catalog(
        folder=tmp_path / 'fonts', sources_text=HEBREW_FONTSOURCE_TABLE, content=HEBREW_FONT
    )
    hosts = FontHosts()
    hosts.serve_jsdelivr(url=HEBREW_FONTSOURCE_URL, content=HEBREW_FONT)

    status = check_font_sources_main(['--catalog', str(catalog)], transport=hosts.transport())

    assert status == ExitCode.SUCCESS
    assert capsys.readouterr().out.splitlines() == [
        f'ok   remote-sans {HEBREW_FONTSOURCE_URL}',
        '1 of 1 remote sources match their pins',
    ]


def test_the_source_check_also_fetches_url_artifacts(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A license artifact with a URL origin is a remote source too, checked against its pin."""
    notice = b'A notice fetched with the font.\n'
    notice_url = 'https://cdn.jsdelivr.net/npm/@fontsource/noto-sans-hebrew@5.3.0/NOTICE'
    catalog = _remote_catalog(
        folder=tmp_path / 'fonts', sources_text=HEBREW_FONTSOURCE_TABLE, content=HEBREW_FONT
    )
    text = catalog.read_text(encoding='utf-8').replace(
        '[[font.files]]',
        f'[[font.required_artifacts]]\nkind = "notice"\norigin = "{notice_url}"\n'
        f'sha256 = "{hashlib.sha256(notice).hexdigest()}"\nbytes = {len(notice)}\n\n'
        '[[font.files]]',
    )
    catalog.write_text(text, encoding='utf-8')
    hosts = FontHosts()
    hosts.serve_jsdelivr(url=HEBREW_FONTSOURCE_URL, content=HEBREW_FONT)

    status = check_font_sources_main(['--catalog', str(catalog)], transport=hosts.transport())

    assert status == ExitCode.UNUSABLE_INPUT
    lines = capsys.readouterr().out.splitlines()
    assert lines[1].startswith(f'FAIL remote-sans {notice_url}: ')
    assert lines[2] == '1 of 2 remote sources match their pins'


def test_the_source_check_of_catalogs_without_remote_sources_says_so(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A catalog of bundled files only has nothing to fetch: said, never a silent pass."""
    status = check_font_sources_main(
        ['--catalog', str(PROBE_CATALOG_PATH)], transport=FontHosts().transport()
    )

    assert status == ExitCode.SUCCESS
    assert capsys.readouterr().out == '0 of 0 remote sources match their pins\n'


def test_the_source_check_with_downloads_forbidden_is_refused_as_unavailable(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """No transport and GLITCHYGAMES_FONT_DOWNLOADS=never (the harness): refused, one line."""
    catalog = _remote_catalog(
        folder=tmp_path / 'fonts', sources_text=HEBREW_FONTSOURCE_TABLE, content=HEBREW_FONT
    )

    status = check_font_sources_main(['--catalog', str(catalog)])

    assert status == ExitCode.SERVICE_UNAVAILABLE
    assert capsys.readouterr().err.startswith('check_font_sources: ')


def test_the_source_check_reads_every_font_catalog_of_the_project_by_default() -> None:
    """With no --catalog: the engine's catalog and every other fonts catalog under src/.

    The checkout's, compared with the checkout's: the engine's installed copy is elsewhere under
    ``nox -s test``, which installs a non-editable copy.
    """
    paths = project_font_catalogs()

    assert CHECKOUT_ENGINE_CATALOG_PATH in paths
    assert PROBE_CATALOG_PATH in paths
    assert all('fonts' in path.parts for path in paths)
    assert not [path for path in paths if 'tests' in path.parts]


@pytest.mark.parametrize(
    'arguments',
    [
        [
            'add',
            *('--id', 'a-face', '--family', 'A Face', '--description', 'A face'),
            *('--kind', 'readable', '--spdx', 'OFL-1.1'),
        ],
        ['describe', '--descriptions', 'descriptions.toml'],
        ['refresh-scripts'],
    ],
    ids=['add', 'describe', 'refresh-scripts'],
)
def test_the_catalog_tool_writes_the_checkouts_catalog_by_default(
    arguments: list[str], tmp_path: Path, mocker: MockerFixture
) -> None:
    """With no --catalog, every subcommand edits the checkout's catalog, never the installed one.

    From a non-editable environment (nox's), the engine's catalog path is the installed copy in
    site-packages: the tool would have written there, and the checkout would not have changed.
    """
    # The installed copy elsewhere, as nox's install has it (create: the tool need not import it)
    installed = tmp_path / 'site-packages' / 'catalog.toml'
    mocker.patch.object(font_catalog_module, 'ENGINE_CATALOG_PATH', installed, create=True)
    mocker.patch.object(catalog_module, 'ENGINE_CATALOG_PATH', installed)

    options = font_catalog_module.build_parser().parse_args(arguments)

    assert options.catalog == CHECKOUT_ENGINE_CATALOG_PATH


def test_the_source_check_reports_an_unreadable_catalog(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A catalog that cannot be read is a one-line refusal naming it."""
    status = check_font_sources_main(
        ['--catalog', str(tmp_path / 'absent.toml')], transport=FontHosts().transport()
    )

    assert status == ExitCode.UNUSABLE_INPUT
    assert 'absent.toml' in capsys.readouterr().err


def test_a_failed_catalog_write_removes_the_artifact_files_it_wrote(
    catalog_path: Path, mocker: MockerFixture
) -> None:
    """Artifact files are written only with their entry: a candidate refused takes them back."""
    real_load_catalog = load_catalog

    def load_unless_candidate(*, path: Path) -> FontCatalog:
        if path != catalog_path:
            message = 'candidate rejected'
            raise ValueError(message)
        return real_load_catalog(path=path)

    mocker.patch('scripts.font_catalog.load_catalog', side_effect=load_unless_candidate)
    copyright_text = b'Copyright 2003 Bitstream, Inc.\n'
    artifacts = [
        *_vera_artifacts(catalog_path=catalog_path)[:1],
        LicenseArtifact(
            kind='copyright',
            origin='licenses/bitstream-vera-sans/COPYRIGHT.txt',
            sha256=hashlib.sha256(copyright_text).hexdigest(),
            bytes=len(copyright_text),
        ),
    ]

    with pytest.raises(ValueError, match='candidate rejected'):
        add_entry(
            catalog_path=catalog_path,
            font_path=catalog_path.parent / 'Vera.ttf',
            new_entry=NewFontEntry(
                font_id='vera-copy',
                family='Bitstream Vera Sans',
                designer='Jim Lyles (Bitstream)',
                description=VERA_DESCRIPTION,
                weight=400,
                italic=False,
                kinds=['readable'],
                grid=None,
                spdx='Bitstream-Vera',
                license_text='COPYRIGHT.TXT',
                reserved_font_name=None,
                review=None,
                sources=[BundledSource(kind='bundled', path='Vera.ttf')],
                required_artifacts=artifacts,
            ),
            artifact_files={'licenses/bitstream-vera-sans/COPYRIGHT.txt': copyright_text},
        )

    assert not (catalog_path.parent / 'licenses' / 'bitstream-vera-sans' / 'COPYRIGHT.txt').exists()
    assert catalog_path.read_text(encoding='utf-8') == STARTING_CATALOG


def _sfnt(*, version: int, tables: list[tuple[bytes, bytes]]) -> bytes:
    """Build a minimal sfnt file: its header, its table records, then each table's bytes."""
    header_bytes = 12 + 16 * len(tables)
    records = b''
    bodies = b''
    for tag, body in tables:
        records += struct.pack('>4sIII', tag, 0, header_bytes + len(bodies), len(body))
        bodies += body
    return struct.pack('>IHHHH', version, len(tables), 16, 0, 0) + records + bodies


@pytest.mark.parametrize(
    'font_bytes',
    [
        pytest.param(b'wOF2' + b'\x00' * 12, id='woff2_header'),
        pytest.param(struct.pack('>IHHHH', 0x00010000, 3, 0, 0, 0), id='truncated_directory'),
        pytest.param(
            _sfnt(
                version=0x00010000,
                tables=[
                    (
                        b'name',
                        struct.pack('>HHH', 0, 1, 18)
                        + struct.pack('>6H', 2, 0, 0, 0, 4, 0)
                        + b'(c)1',
                    )
                ],
            ),
            id='only_an_iso_platform_record',
        ),
        pytest.param(
            _sfnt(
                version=0x00010000,
                tables=[
                    (
                        b'name',
                        struct.pack('>HHH', 0, 1, 18)
                        + struct.pack('>6H', 3, 1, 0x409, 0, 3, 0)
                        + b'\xd8\x00\x00',
                    )
                ],
            ),
            id='undecodable_record',
        ),
    ],
)
def test_copyright_notice_of_a_file_it_cannot_read_is_none(font_bytes: bytes) -> None:
    """Another header, a short table directory, an unknown platform or bad UTF-16: no notice."""
    assert copyright_notice(font_bytes=font_bytes) is None


def test_repository_urls_are_one_per_repository_in_source_order() -> None:
    """Bundled sources have none; a second source of the same repository adds nothing."""
    fontsource = parse_fontsource(text=HEBREW_FONTSOURCE)

    urls = repository_urls(
        sources=[
            BundledSource(kind='bundled', path='Hebrew.ttf'),
            fontsource,
            fontsource,
            parse_github(text='notofonts/hebrew:v2.004:Hebrew.ttf'),
            parse_github_zip(text=HEBREW_GITHUB_ZIP),
        ]
    )

    assert urls == [HEBREW_PACKAGE_URL, HEBREW_REPOSITORY_URL]


def test_add_fetch_refuses_a_zip_member_larger_than_a_font_may_be(
    catalog_path: Path, capsys: pytest.CaptureFixture[str], mocker: MockerFixture
) -> None:
    """A member's declared size is checked before it is read (a zip bomb is never inflated)."""
    mocker.patch('scripts.font_catalog.MAXIMUM_FONT_DOWNLOAD_BYTES', 1000)
    hosts = FontHosts()
    hosts.serve_github_asset(
        url=HEBREW_ZIP_URL, content=_zip_of(members={'fonts/ttf/Hebrew.ttf': bytes(100_000)})
    )

    status = main(
        _hebrew_add_arguments(catalog_path=catalog_path, extra=['--github-zip', HEBREW_GITHUB_ZIP]),
        transport=hosts.transport(),
    )

    assert status == ExitCode.UNUSABLE_INPUT
    assert 'too large' in capsys.readouterr().err


def test_measure_sources_without_a_remote_source_is_refused() -> None:
    """Nothing to download is a refusal, never an empty measurement."""

    async def measure() -> object:
        async with font_client(transport=FontHosts().transport()) as client:
            return await measure_sources(sources=[], file_format='ttf', client=client)

    with pytest.raises(ValueError, match='no remote source'):
        asyncio.run(measure())


def test_an_artifact_option_whose_url_names_no_file_is_refused_before_downloading(
    catalog_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A URL ending in a slash names nothing to commit: refused, and never asked for."""
    hosts = FontHosts()
    hosts.serve_jsdelivr(url=HEBREW_FONTSOURCE_URL, content=HEBREW_FONT)
    folder_url = 'https://raw.githubusercontent.com/notofonts/hebrew/main/'

    status = main(
        _hebrew_add_arguments(
            catalog_path=catalog_path,
            extra=['--fontsource', HEBREW_FONTSOURCE, '--artifact', f'license-text={folder_url}'],
        ),
        transport=hosts.transport(),
    )

    assert status == ExitCode.UNUSABLE_INPUT
    assert 'names no file' in capsys.readouterr().err
    assert folder_url not in hosts.requested


def test_a_copyright_artifact_option_replaces_the_name_tables_line(catalog_path: Path) -> None:
    """--artifact copyright=URL is the notice: no COPYRIGHT.txt is written from the name table."""
    notice_url = 'https://raw.githubusercontent.com/notofonts/hebrew/main/COPYRIGHT.md'
    notice = b'Copyright 2024 The Noto Project Authors\n'
    hosts = FontHosts()
    hosts.serve_jsdelivr(url=HEBREW_FONTSOURCE_URL, content=HEBREW_FONT)
    hosts.serve_jsdelivr(url=f'{HEBREW_PACKAGE_URL}LICENSE', content=HEBREW_LICENSE)
    hosts.serve_github_raw(url=notice_url, content=notice)

    status = main(
        _hebrew_add_arguments(
            catalog_path=catalog_path,
            extra=['--fontsource', HEBREW_FONTSOURCE, '--artifact', f'copyright={notice_url}'],
        ),
        transport=hosts.transport(),
    )

    assert status == ExitCode.SUCCESS
    entry = required(
        load_catalog(path=catalog_path).entry(font_id='noto-sans-hebrew-regular'), what='entry'
    )
    copyright_artifact = next(a for a in entry.required_artifacts if a.kind == 'copyright')
    assert copyright_artifact.origin == 'licenses/noto-sans-hebrew/COPYRIGHT.md'
    assert not (catalog_path.parent / 'licenses' / 'noto-sans-hebrew' / 'COPYRIGHT.txt').exists()


def test_add_refuses_a_license_text_given_as_a_url(
    catalog_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """--license-text is a file beside the catalog; a URL is downloaded with --artifact instead."""
    status = main([
        'add',
        '--catalog', str(catalog_path),
        '--font-path', str(catalog_path.parent / 'Vera.ttf'),
        '--id', 'x',
        '--family', 'Vera',
        '--description', 'A face.',
        '--kind', 'readable',
        '--spdx', 'Bitstream-Vera',
        '--license-text', 'https://example.test/COPYRIGHT.TXT',
        '--bundled', 'Vera.ttf',
    ])  # fmt: skip

    assert status == ExitCode.UNUSABLE_INPUT
    assert '--artifact license-text=URL' in capsys.readouterr().err
    assert catalog_path.read_text(encoding='utf-8') == STARTING_CATALOG


def test_add_refuses_a_bundled_source_with_fetch(catalog_path: Path) -> None:
    """A bundled file is measured from disk (--font-path); --fetch measures downloads only."""
    with pytest.raises(SystemExit) as raised:
        main(
            _hebrew_add_arguments(
                catalog_path=catalog_path,
                extra=['--fontsource', HEBREW_FONTSOURCE, '--bundled', 'Hebrew.ttf'],
            ),
            transport=FontHosts().transport(),
        )

    assert raised.value.code == ExitCode.ARGUMENT_PARSER_ERROR


def test_describe_changes_only_the_faces_it_names(catalog_path: Path) -> None:
    """A face the file does not name keeps its designer and description."""
    _add_vera(catalog_path=catalog_path, font_id='first')
    _add_vera(catalog_path=catalog_path, font_id='second')
    descriptions = _write_descriptions(
        folder=catalog_path.parent,
        text='[faces.second]\ndescription = "The second face."\ndesigner = "Jim Lyles"\n',
    )

    assert describe_entries(catalog_path=catalog_path, descriptions_path=descriptions) == [
        ('second', 'Jim Lyles', 'The second face.')
    ]
    first, second = load_catalog(path=catalog_path).fonts
    assert (first.designer, first.description) == ('Jim Lyles (Bitstream)', VERA_DESCRIPTION)
    assert second.description == 'The second face.'


@pytest.mark.parametrize('with_entries', [True, False], ids=['entries', 'no_entries'])
def test_describe_with_nothing_to_describe_leaves_the_file_byte_for_byte(
    catalog_path: Path, *, with_entries: bool
) -> None:
    """An empty [faces] table, or a catalog with no entry: nothing described, nothing rewritten."""
    if with_entries:
        _add_vera(catalog_path=catalog_path)
    before = catalog_path.read_bytes()
    descriptions = _write_descriptions(folder=catalog_path.parent, text='[faces]\n')

    assert describe_entries(catalog_path=catalog_path, descriptions_path=descriptions) == []
    assert catalog_path.read_bytes() == before


def _committed_faces() -> list[ParameterSet]:
    """Every entry of the committed catalogs (engine, probe, fixtures) with a bundled file."""
    catalogs = [
        load_catalog(path=ENGINE_CATALOG_PATH),
        load_catalog(path=PROBE_CATALOG_PATH),
        load_catalog(path=Path(__file__).parent / 'fonts' / 'fixtures' / 'catalog.toml'),
    ]
    return [
        pytest.param(catalog, entry, id=f'{catalog.directory.name}-{entry.id}')
        for catalog in catalogs
        for entry in catalog.fonts
        if any(catalog.bundled_path(file=font_file) for font_file in entry.files)
    ]


# A designer record with a typo, corrected with --designer (the ruling of 2026-12-07): each face's
# record as the file writes it, and the name the catalog gives instead. Russo One's record reads
# "Jovanny lemonad"; its copyright line and Google Fonts write "Jovanny Lemonad"
CORRECTED_DESIGNER_RECORDS: Final[Mapping[str, tuple[str, str]]] = MappingProxyType({
    'russo-one-regular': ('Jovanny lemonad', 'Jovanny Lemonad'),
})


@pytest.mark.parametrize(('catalog', 'entry'), _committed_faces())
def test_a_committed_designer_names_the_people_never_the_copyright_holder(
    catalog: FontCatalog, entry: FontEntry
) -> None:
    """Decision 16 (the owner, 2026-12-07): the designer record's people, else the README's.

    A file with a designer record (name ID 9) gives the designer as it is, unless the record has
    a typo the catalog corrects (``CORRECTED_DESIGNER_RECORDS``, held to the record it corrects);
    a file without one was given the people its README names, which are never its copyright
    line's holder.
    """
    font_bytes = required(catalog.bundled_path(file=entry.files[0]), what='file').read_bytes()
    record = designer_record(font_bytes=font_bytes)
    if entry.id in CORRECTED_DESIGNER_RECORDS:
        assert (record, entry.designer) == CORRECTED_DESIGNER_RECORDS[entry.id]
    elif record is not None:
        assert entry.designer == record
    else:
        assert entry.designer not in (copyright_notice(font_bytes=font_bytes) or '')


# Task 16: the ``url`` source kind (a commit-pinned repository file, for a face with no release)

HEBREW_PINNED_URL = (
    'https://raw.githubusercontent.com/notofonts/hebrew/0123456789abcdef0123456789abcdef01234567/'
    'fonts/ttf/NotoSansHebrew-Regular.ttf'
)
# The file's own folder at the commit: where a repository of many families (google/fonts) keeps
# the family's license and FONTLOG beside its font
HEBREW_PINNED_FOLDER_URL = (
    'https://raw.githubusercontent.com/notofonts/hebrew/0123456789abcdef0123456789abcdef01234567/'
    'fonts/ttf/'
)
HEBREW_PINNED_REPOSITORY_ROOT_URL = (
    'https://raw.githubusercontent.com/notofonts/hebrew/0123456789abcdef0123456789abcdef01234567/'
)


def test_add_fetch_with_a_url_source_writes_it_and_finds_the_license_beside_the_file(
    catalog_path: Path,
) -> None:
    """``--url``: measured from its URL, the format its suffix, the license found beside it."""
    hosts = FontHosts()
    hosts.serve_github_raw(url=HEBREW_PINNED_URL, content=HEBREW_FONT)
    hosts.serve_github_raw(url=f'{HEBREW_PINNED_FOLDER_URL}OFL.txt', content=HEBREW_LICENSE)

    status = main(
        _hebrew_add_arguments(catalog_path=catalog_path, extra=['--url', HEBREW_PINNED_URL]),
        transport=hosts.transport(),
    )

    assert status == ExitCode.SUCCESS
    catalog = load_catalog(path=catalog_path)
    entry = required(catalog.entry(font_id='noto-sans-hebrew-regular'), what='entry')
    assert entry.files[0].sources == (UrlSource(kind='url', url=HEBREW_PINNED_URL),)
    assert entry.files[0].format == 'ttf'
    assert entry.files[0].sha256 == hashlib.sha256(HEBREW_FONT).hexdigest()
    assert entry.files[0].bytes == len(HEBREW_FONT)
    assert entry.license.text == 'licenses/noto-sans-hebrew/OFL.txt'
    assert license_problems(entry=entry, catalog=catalog) == []


def test_add_fetch_with_a_url_source_never_takes_the_repository_roots_files(
    catalog_path: Path,
) -> None:
    """Planted defect: a ``--url`` face never records the repository root's AUTHORS.

    A repository of many families (google/fonts) keeps its own AUTHORS at its root, which is not
    the font's: only what is beside the file is the family's.
    """
    hosts = FontHosts()
    hosts.serve_github_raw(url=HEBREW_PINNED_URL, content=HEBREW_FONT)
    hosts.serve_github_raw(url=f'{HEBREW_PINNED_FOLDER_URL}OFL.txt', content=HEBREW_LICENSE)
    hosts.serve_github_raw(
        url=f'{HEBREW_PINNED_REPOSITORY_ROOT_URL}AUTHORS.txt', content=b'Google LLC\n'
    )

    status = main(
        _hebrew_add_arguments(catalog_path=catalog_path, extra=['--url', HEBREW_PINNED_URL]),
        transport=hosts.transport(),
    )

    assert status == ExitCode.SUCCESS
    entry = required(
        load_catalog(path=catalog_path).entry(font_id='noto-sans-hebrew-regular'), what='entry'
    )
    assert {artifact.kind for artifact in entry.required_artifacts} == {
        'license-text',
        'copyright',
    }
    assert f'{HEBREW_PINNED_REPOSITORY_ROOT_URL}AUTHORS.txt' not in hosts.requested


@pytest.mark.parametrize(
    'bad_url', ['http://example.com/A.ttf', 'example.com/A.ttf', 'https://example.com']
)
def test_main_refuses_a_url_source_that_is_not_an_https_file_url(
    catalog_path: Path, bad_url: str
) -> None:
    """A ``--url`` that is not https with a path is a usage error, and nothing is written."""
    with pytest.raises(SystemExit) as raised:
        main(
            _hebrew_add_arguments(catalog_path=catalog_path, extra=['--url', bad_url]),
            transport=FontHosts().transport(),
        )

    assert raised.value.code == ExitCode.ARGUMENT_PARSER_ERROR
    assert catalog_path.read_text(encoding='utf-8') == STARTING_CATALOG


def test_repository_urls_of_a_url_source_are_its_files_folder_at_its_commit() -> None:
    """A repository file's URL gives its folder at that commit; another host gives none."""
    urls = repository_urls(
        sources=[
            UrlSource(kind='url', url=HEBREW_PINNED_URL),
            UrlSource(kind='url', url='https://www.example.com/fonts/Hebrew.ttf'),
        ]
    )

    assert urls == [HEBREW_PINNED_FOLDER_URL]


# The owner's rule (2026-12-08): a license header whose copyright line names a Reserved Font Name
# is the credit, since the name-table line may drop that sentence (Lexend's did)

_HEBREW_LICENSE_HEADER = HEBREW_LICENSE.split(b'\n', maxsplit=1)[0]
HEBREW_RESERVED_NAME_LICENSE = HEBREW_LICENSE.replace(
    _HEBREW_LICENSE_HEADER,
    _HEBREW_LICENSE_HEADER + b', with Reserved Font Name "Noto Sans Hebrew".',
    1,
)


def _hebrew_replace_arguments(*, catalog_path: Path, extra: Sequence[str]) -> list[str]:
    return [*_hebrew_add_arguments(catalog_path=catalog_path, extra=extra), '--replace']


def test_add_fetch_prefers_a_license_header_naming_a_reserved_font_name(
    catalog_path: Path,
) -> None:
    """The license text is the copyright artifact when its copyright line names the RFN."""
    assert HEBREW_RESERVED_NAME_LICENSE != HEBREW_LICENSE
    hosts = FontHosts()
    hosts.serve_jsdelivr(url=HEBREW_FONTSOURCE_URL, content=HEBREW_FONT)
    hosts.serve_jsdelivr(url=f'{HEBREW_PACKAGE_URL}LICENSE', content=HEBREW_RESERVED_NAME_LICENSE)

    status = main(
        _hebrew_add_arguments(catalog_path=catalog_path, extra=['--fontsource', HEBREW_FONTSOURCE]),
        transport=hosts.transport(),
    )

    assert status == ExitCode.SUCCESS
    entry = required(
        load_catalog(path=catalog_path).entry(font_id='noto-sans-hebrew-regular'), what='entry'
    )
    assert {artifact.kind: artifact.origin for artifact in entry.required_artifacts} == {
        'license-text': 'licenses/noto-sans-hebrew/LICENSE',
        'copyright': 'licenses/noto-sans-hebrew/LICENSE',
    }
    assert not (catalog_path.parent / 'licenses' / 'noto-sans-hebrew' / 'COPYRIGHT.txt').exists()


def _add_hebrew_twice(*, catalog_path: Path, hosts: FontHosts, replace_extra: Sequence[str]) -> int:
    """Add Vera, the Hebrew face and Vera again, then replace the Hebrew face.

    Returns:
        int: The replacing run's status.
    """
    _add_vera(catalog_path=catalog_path, font_id='before')
    first = main(
        _hebrew_add_arguments(catalog_path=catalog_path, extra=['--fontsource', HEBREW_FONTSOURCE]),
        transport=hosts.transport(),
    )
    assert first == ExitCode.SUCCESS
    _add_vera(catalog_path=catalog_path, font_id='after')
    return main(
        _hebrew_replace_arguments(
            catalog_path=catalog_path, extra=['--fontsource', HEBREW_FONTSOURCE, *replace_extra]
        ),
        transport=hosts.transport(),
    )


def test_add_replace_rewrites_an_entry_in_its_place(catalog_path: Path) -> None:
    """--replace re-derives an existing entry where it stands; the others and comments stay."""
    hosts = FontHosts()
    hosts.serve_jsdelivr(url=HEBREW_FONTSOURCE_URL, content=HEBREW_FONT)
    hosts.serve_jsdelivr(url=f'{HEBREW_PACKAGE_URL}LICENSE', content=HEBREW_LICENSE)
    notice_url = 'https://raw.githubusercontent.com/notofonts/hebrew/main/COPYRIGHT.md'
    hosts.serve_github_raw(url=notice_url, content=b'Copyright 2024 The Noto Project Authors\n')

    status = _add_hebrew_twice(
        catalog_path=catalog_path,
        hosts=hosts,
        replace_extra=['--artifact', f'copyright={notice_url}'],
    )

    assert status == ExitCode.SUCCESS
    text = catalog_path.read_text(encoding='utf-8')
    assert text.startswith(STARTING_CATALOG)
    catalog = load_catalog(path=catalog_path)
    assert [entry.id for entry in catalog.fonts] == ['before', 'noto-sans-hebrew-regular', 'after']
    entry = required(catalog.entry(font_id='noto-sans-hebrew-regular'), what='entry')
    copyright_artifact = next(a for a in entry.required_artifacts if a.kind == 'copyright')
    assert copyright_artifact.origin == 'licenses/noto-sans-hebrew/COPYRIGHT.md'
    assert license_problems(entry=entry, catalog=catalog) == []


def test_add_replace_removes_a_file_only_the_replaced_entry_pinned(catalog_path: Path) -> None:
    """The name-table COPYRIGHT.txt the old entry pinned goes; the license both pin stays."""
    hosts = FontHosts()
    hosts.serve_jsdelivr(url=HEBREW_FONTSOURCE_URL, content=HEBREW_FONT)
    hosts.serve_jsdelivr(url=f'{HEBREW_PACKAGE_URL}LICENSE', content=HEBREW_LICENSE)
    notice_url = 'https://raw.githubusercontent.com/notofonts/hebrew/main/COPYRIGHT.md'
    hosts.serve_github_raw(url=notice_url, content=b'Copyright 2024 The Noto Project Authors\n')
    folder = catalog_path.parent / 'licenses' / 'noto-sans-hebrew'

    status = _add_hebrew_twice(
        catalog_path=catalog_path,
        hosts=hosts,
        replace_extra=['--artifact', f'copyright={notice_url}'],
    )

    assert status == ExitCode.SUCCESS
    assert sorted(path.name for path in folder.iterdir()) == ['COPYRIGHT.md', 'LICENSE']


def test_add_replace_refuses_an_id_the_catalog_lacks(
    catalog_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Nothing to replace is refused, the catalog untouched."""
    hosts = FontHosts()
    hosts.serve_jsdelivr(url=HEBREW_FONTSOURCE_URL, content=HEBREW_FONT)
    hosts.serve_jsdelivr(url=f'{HEBREW_PACKAGE_URL}LICENSE', content=HEBREW_LICENSE)

    status = main(
        _hebrew_replace_arguments(
            catalog_path=catalog_path, extra=['--fontsource', HEBREW_FONTSOURCE]
        ),
        transport=hosts.transport(),
    )

    assert status == ExitCode.UNUSABLE_INPUT
    assert 'noto-sans-hebrew-regular' in capsys.readouterr().err
    assert catalog_path.read_text(encoding='utf-8') == STARTING_CATALOG
    assert not (catalog_path.parent / 'licenses').exists()


@pytest.mark.parametrize('position', ['between-entries', 'last-entry'])
def test_add_replace_with_the_same_inputs_leaves_the_catalog_byte_for_byte(
    catalog_path: Path, position: str
) -> None:
    """Re-deriving an unchanged entry rewrites nothing: layout and blank lines are kept."""
    hosts = FontHosts()
    hosts.serve_jsdelivr(url=HEBREW_FONTSOURCE_URL, content=HEBREW_FONT)
    hosts.serve_jsdelivr(url=f'{HEBREW_PACKAGE_URL}LICENSE', content=HEBREW_LICENSE)
    _add_vera(catalog_path=catalog_path, font_id='before')
    arguments = _hebrew_add_arguments(
        catalog_path=catalog_path, extra=['--fontsource', HEBREW_FONTSOURCE]
    )
    assert main(arguments, transport=hosts.transport()) == ExitCode.SUCCESS
    if position == 'between-entries':
        _add_vera(catalog_path=catalog_path, font_id='after')
    before = catalog_path.read_bytes()

    status = main([*arguments, '--replace'], transport=hosts.transport())

    assert status == ExitCode.SUCCESS
    assert catalog_path.read_bytes() == before
