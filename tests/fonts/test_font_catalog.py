"""Tests for glitchygames/fonts/catalog.py: the font catalog schema and loader."""

import shutil
from typing import TYPE_CHECKING

import pygame
import pygame.freetype
import pytest
from pydantic import ValidationError

from glitchygames.fonts.catalog import (
    ENGINE_CATALOG_PATH,
    FontCatalog,
    FontEntry,
    FontFile,
    GithubZipSource,
    download_bytes,
    download_url,
    engine_catalog,
    load_catalog,
)
from glitchygames.fonts.font_licenses import license_problems
from glitchygames.fonts.scripts import covered_scripts
from tests.fonts.catalog_checks import file_problems

if TYPE_CHECKING:
    from pathlib import Path

VALID_SHA256 = 'a' * 64


def _catalog_text(
    *,
    font_id: str = 'sample',
    extra_font_line: str = '',
    sha256: str = VALID_SHA256,
    kinds: str = '["readable"]',
) -> str:
    """Build one-entry catalog TOML text.

    Returns:
        str: The catalog text.
    """
    return f"""
[[font]]
id = "{font_id}"
family = "Sample"
weight = 400
italic = false
kinds = {kinds}
scripts = ["Latn"]
{extra_font_line}

[font.license]
spdx = "OFL-1.1"
text = "LICENSE.txt"

[[font.files]]
format = "ttf"
sha256 = "{sha256}"
bytes = 10

[[font.files.sources]]
kind = "bundled"
path = "Sample.ttf"
"""


def _write(*, directory: Path, text: str) -> Path:
    path = directory / 'catalog.toml'
    path.write_text(text)
    return path


def test_engine_catalog_holds_the_four_vera_faces():
    """The engine catalog starts with the four Bitstream Vera faces."""
    identifiers = {entry.id for entry in engine_catalog().fonts}

    assert {'vera', 'verabd', 'verait', 'verabi'} <= identifiers


CORE_FACE_KINDS = {
    'noto-sans-regular': {'readable'},
    'noto-sans-bold': {'readable'},
    'atkinson-hyperlegible-next-regular': {'readable'},
    'atkinson-hyperlegible-next-bold': {'readable'},
    'lexend-regular': {'readable'},
    'jetbrains-mono-regular': {'monospace'},
    'jetbrains-mono-bold': {'monospace'},
    'noto-sans-mono-regular': {'monospace'},
    'press-start-2p-regular': {'pixel'},
    'monogram-regular': {'pixel'},
    'pixelify-sans-regular': {'pixel'},
    'silkscreen-regular': {'pixel'},
    'bungee-regular': {'display'},
    'russo-one-regular': {'display'},
    'orbitron-regular': {'display'},
}
CORE_FONT_POINT_SIZE = 14
# The pixel grid each core face states (None: no grid stated); Silkscreen's 8 is the owner's
# decision of 2026-12-05
CORE_FACE_GRIDS = {
    'press-start-2p-regular': 8,
    'monogram-regular': 16,
    'pixelify-sans-regular': None,
    'silkscreen-regular': 8,
}


@pytest.mark.parametrize('font_id', sorted(CORE_FACE_KINDS))
def test_core_face_is_cataloged_with_its_kinds(font_id: str):
    """Each bundled core face is in the engine catalog with the kinds the design names."""
    entry = engine_catalog().entry(font_id=font_id)

    assert entry is not None
    assert set(entry.kinds) == CORE_FACE_KINDS[font_id]


@pytest.mark.parametrize('font_id', sorted(CORE_FACE_GRIDS))
def test_core_pixel_face_states_its_grid(font_id: str):
    """Each core pixel face states the grid it is drawn on, or none."""
    entry = engine_catalog().entry(font_id=font_id)

    assert entry is not None
    assert entry.grid == CORE_FACE_GRIDS[font_id]


@pytest.mark.parametrize('font_id', sorted(CORE_FACE_KINDS))
def test_core_face_loads_and_renders_in_both_renderers(font_id: str):
    """Each core face loads in pygame.font and pygame.freetype and draws a non-empty line."""
    catalog = engine_catalog()
    entry = catalog.entry(font_id=font_id)
    assert entry is not None
    bundled_path = catalog.bundled_path(file=entry.files[0])
    assert bundled_path is not None

    pygame.font.init()
    pygame.freetype.init()
    font = pygame.font.Font(str(bundled_path), CORE_FONT_POINT_SIZE)
    freetype_font = pygame.freetype.Font(str(bundled_path), CORE_FONT_POINT_SIZE)
    white = (255, 255, 255)

    def render_with_font(text: str) -> pygame.Surface:
        return font.render(text, antialias=True, color=white)

    def render_with_freetype(text: str) -> pygame.Surface:
        return freetype_font.render(text, white)[0]

    for render in (render_with_font, render_with_freetype):
        letters = render('Hamburgefonts')
        digits = render('Quick 7 fox 42')

        # Drawn ink, not a blank line; and different text draws differently (not one notdef box).
        assert pygame.mask.from_surface(letters).count() > 0
        assert pygame.mask.from_surface(digits).count() > 0
        assert pygame.image.tobytes(letters, 'RGBA') != pygame.image.tobytes(digits, 'RGBA')


def test_entry_lookup_ignores_case():
    """Looking up VERA finds the entry whose id is vera."""
    entry = engine_catalog().entry(font_id='VERA')

    assert entry is not None
    assert entry.id == 'vera'
    assert entry.license.spdx == 'Bitstream-Vera'


def test_entry_lookup_of_an_unknown_id_is_none():
    """An id the catalog does not hold gives None."""
    assert engine_catalog().entry(font_id='no-such-font') is None


def test_italic_vera_faces_are_marked_italic_with_css_weights():
    """Vera's italic faces are italic; bold faces weigh 700."""
    catalog = engine_catalog()
    expected = {'vera': (400, False), 'verabd': (700, False), 'verait': (400, True)}
    expected['verabi'] = (700, True)

    for font_id, (weight, italic) in expected.items():
        entry = catalog.entry(font_id=font_id)
        assert entry is not None
        assert (entry.weight, entry.italic) == (weight, italic)


def test_bundled_path_of_vera_is_under_the_catalog_folder():
    """Vera's bundled file resolves to bitstream_vera/Vera.ttf beside the catalog."""
    catalog = engine_catalog()
    entry = catalog.entry(font_id='vera')
    assert entry is not None

    bundled_path = catalog.bundled_path(file=entry.files[0])

    assert bundled_path == ENGINE_CATALOG_PATH.parent / 'bitstream_vera' / 'Vera.ttf'
    assert bundled_path is not None
    assert bundled_path.is_file()


def test_bundled_path_of_a_file_without_a_bundled_source_is_none(tmp_path: Path):
    """A file only available from a download has no bundled path."""
    text = _catalog_text().replace(
        'kind = "bundled"\npath = "Sample.ttf"',
        'kind = "github"\nrepository = "owner/name"\ntag = "v1"\nasset = "Sample.ttf"',
    )
    catalog = load_catalog(path=_write(directory=tmp_path, text=text))

    assert catalog.bundled_path(file=catalog.fonts[0].files[0]) is None


def test_a_valid_catalog_loads(tmp_path: Path):
    """A well-formed catalog loads with its folder recorded."""
    catalog = load_catalog(path=_write(directory=tmp_path, text=_catalog_text()))

    assert isinstance(catalog, FontCatalog)
    assert catalog.directory == tmp_path
    assert catalog.fonts[0].kinds == frozenset({'readable'})


def test_an_unknown_field_fails_to_load(tmp_path: Path):
    """An unrecognized field is an error, not ignored."""
    path = _write(directory=tmp_path, text=_catalog_text(extra_font_line='surprise = 1'))

    with pytest.raises(ValidationError):
        load_catalog(path=path)


def test_a_bad_sha256_fails_to_load(tmp_path: Path):
    """A sha256 that is not 64 lowercase hex characters is rejected."""
    path = _write(directory=tmp_path, text=_catalog_text(sha256='ABC'))

    with pytest.raises(ValidationError):
        load_catalog(path=path)


def test_a_grid_on_a_non_pixel_face_fails_to_load(tmp_path: Path):
    """Only pixel faces have a grid."""
    path = _write(directory=tmp_path, text=_catalog_text(extra_font_line='grid = 8'))

    with pytest.raises(ValidationError, match='grid'):
        load_catalog(path=path)


def test_a_grid_on_a_pixel_face_loads(tmp_path: Path):
    """A pixel face may state its grid."""
    path = _write(
        directory=tmp_path,
        text=_catalog_text(extra_font_line='grid = 8', kinds='["pixel"]'),
    )

    assert load_catalog(path=path).fonts[0].grid == 8


def test_a_bad_id_fails_to_load(tmp_path: Path):
    """Ids are lowercase letters, digits and hyphens."""
    path = _write(directory=tmp_path, text=_catalog_text(font_id='Bad_Id'))

    with pytest.raises(ValidationError):
        load_catalog(path=path)


def test_a_file_without_sources_fails_to_load(tmp_path: Path):
    """Every file needs at least one source."""
    text = _catalog_text().replace(
        '[[font.files.sources]]\nkind = "bundled"\npath = "Sample.ttf"', ''
    )

    with pytest.raises(ValidationError):
        load_catalog(path=_write(directory=tmp_path, text=text))


def test_a_duplicate_id_fails_to_load_naming_the_id(tmp_path: Path):
    """Two entries with one id are an error that names the id."""
    text = _catalog_text() + _catalog_text()
    path = _write(directory=tmp_path, text=text)

    with pytest.raises(ValueError, match='sample'):
        load_catalog(path=path)


ZIP_SOURCE_LINES = """kind = "github-zip"
repository = "owner/name"
tag = "v1.2"
asset = "Fonts.zip"
member = "fonts/Sample.ttf"
asset_sha256 = "{asset_sha256}"
asset_bytes = 5000"""


def _zip_catalog_text(*, remove_line: str = '', asset_sha256: str = VALID_SHA256) -> str:
    """Build a one-entry catalog whose only source is a github-zip source.

    Returns:
        str: The catalog text.
    """
    zip_lines = ZIP_SOURCE_LINES.format(asset_sha256=asset_sha256)
    if remove_line:
        zip_lines = '\n'.join(
            line for line in zip_lines.splitlines() if not line.startswith(remove_line)
        )
    return _catalog_text().replace('kind = "bundled"\npath = "Sample.ttf"', zip_lines)


def _only_file(*, catalog: FontCatalog) -> FontFile:
    return catalog.fonts[0].files[0]


def test_a_github_zip_source_loads(tmp_path: Path):
    """A zip source loads with every one of its fields."""
    catalog = load_catalog(path=_write(directory=tmp_path, text=_zip_catalog_text()))

    source = _only_file(catalog=catalog).sources[0]
    assert isinstance(source, GithubZipSource)
    assert (source.member, source.asset_bytes, source.asset_sha256) == (
        'fonts/Sample.ttf',
        5000,
        VALID_SHA256,
    )


def test_a_github_zip_source_without_a_member_fails_to_load(tmp_path: Path):
    """A zip source must say which member of the archive is the font."""
    path = _write(directory=tmp_path, text=_zip_catalog_text(remove_line='member'))

    with pytest.raises(ValidationError, match='member'):
        load_catalog(path=path)


def test_a_github_zip_source_with_a_short_asset_sha256_fails_to_load(tmp_path: Path):
    """The archive's checksum is 64 lowercase hex characters like a file's."""
    path = _write(directory=tmp_path, text=_zip_catalog_text(asset_sha256='abc123'))

    with pytest.raises(ValidationError, match='asset_sha256'):
        load_catalog(path=path)


def _source_catalog(*, tmp_path: Path, source_lines: str) -> FontFile:
    text = _catalog_text().replace('kind = "bundled"\npath = "Sample.ttf"', source_lines)
    return _only_file(catalog=load_catalog(path=_write(directory=tmp_path, text=text)))


def test_fontsource_download_url_is_the_versioned_jsdelivr_url(tmp_path: Path):
    """A Fontsource file is fetched from the versioned jsDelivr path with the file's format."""
    file = _source_catalog(
        tmp_path=tmp_path,
        source_lines=(
            'kind = "fontsource"\nfont_id = "noto-sans"\nversion = "5.0.1"\n'
            'subset = "latin"\nweight = 400\nstyle = "normal"'
        ),
    )

    assert download_url(source=file.sources[0], file_format=file.format) == (
        'https://cdn.jsdelivr.net/fontsource/fonts/noto-sans@5.0.1/latin-400-normal.ttf'
    )


def test_github_download_url_is_the_release_asset_url(tmp_path: Path):
    """A GitHub release file is the release's asset."""
    file = _source_catalog(
        tmp_path=tmp_path,
        source_lines='kind = "github"\nrepository = "owner/name"\ntag = "v1"\nasset = "A.ttf"',
    )

    assert download_url(source=file.sources[0], file_format=file.format) == (
        'https://github.com/owner/name/releases/download/v1/A.ttf'
    )


def test_github_zip_download_url_is_the_archive_asset_url(tmp_path: Path):
    """A zip source downloads the archive, not the member."""
    file = _only_file(
        catalog=load_catalog(path=_write(directory=tmp_path, text=_zip_catalog_text()))
    )

    assert download_url(source=file.sources[0], file_format=file.format) == (
        'https://github.com/owner/name/releases/download/v1.2/Fonts.zip'
    )


def test_download_url_refuses_a_bundled_source(tmp_path: Path):
    """A bundled file has nothing to download."""
    catalog = load_catalog(path=_write(directory=tmp_path, text=_catalog_text()))
    file = _only_file(catalog=catalog)

    with pytest.raises(ValueError, match='bundled'):
        download_url(source=file.sources[0], file_format=file.format)


def test_every_download_url_is_https(tmp_path: Path):
    """Invariant: no remote source kind yields a URL that is not https."""
    remote_lines = (
        (
            'kind = "fontsource"\nfont_id = "x"\nversion = "1"\nsubset = "latin"\n'
            'weight = 700\nstyle = "italic"'
        ),
        'kind = "github"\nrepository = "o/n"\ntag = "t"\nasset = "a.ttf"',
        ZIP_SOURCE_LINES.format(asset_sha256=VALID_SHA256),
    )
    for source_lines in remote_lines:
        file = _source_catalog(tmp_path=tmp_path, source_lines=source_lines)
        assert download_url(source=file.sources[0], file_format=file.format).startswith('https://')


def test_download_bytes_counts_the_archive_for_a_zip_source(tmp_path: Path):
    """A zip source downloads the whole archive, so its size is the archive's."""
    file = _only_file(
        catalog=load_catalog(path=_write(directory=tmp_path, text=_zip_catalog_text()))
    )

    assert download_bytes(source=file.sources[0], file=file) == 5000


def test_download_bytes_counts_the_file_for_a_direct_source(tmp_path: Path):
    """Any other source downloads the font file itself."""
    file = _source_catalog(
        tmp_path=tmp_path,
        source_lines='kind = "github"\nrepository = "o/n"\ntag = "t"\nasset = "a.ttf"',
    )

    assert download_bytes(source=file.sources[0], file=file) == file.bytes == 10


def test_a_fetch_only_entry_with_only_remote_sources_loads(tmp_path: Path):
    """A face we may not redistribute loads when every source is remote."""
    text = _zip_catalog_text().replace(
        'scripts = ["Latn"]', 'scripts = ["Latn"]\nfetch_only = true'
    )

    catalog = load_catalog(path=_write(directory=tmp_path, text=text))

    assert catalog.fonts[0].fetch_only is True


def test_an_entry_is_not_fetch_only_by_default(tmp_path: Path):
    """Fetch-only is opt-in."""
    catalog = load_catalog(path=_write(directory=tmp_path, text=_catalog_text()))

    assert catalog.fonts[0].fetch_only is False


def test_a_fetch_only_entry_with_a_bundled_source_is_refused(tmp_path: Path):
    """A face our license forbids redistributing must not be bundled."""
    text = _catalog_text(extra_font_line='fetch_only = true')

    with pytest.raises(ValidationError, match='fetch_only'):
        load_catalog(path=_write(directory=tmp_path, text=text))


def _checked_file_count(*, catalog: FontCatalog) -> int:
    """Count the bundled files whose hash and size the checks above compare.

    Returns:
        int: How many files across the catalog have a bundled path to check.
    """
    return sum(
        1
        for entry in catalog.fonts
        for font_file in entry.files
        if catalog.bundled_path(file=font_file) is not None
    )


def _vacuous_check_problems(*, catalog: FontCatalog) -> list[str]:
    """Find reasons the parametrized checks would pass or skip without checking anything.

    Returns:
        list[str]: One message per reason; empty when the checks have real work to do.
    """
    problems: list[str] = []
    if not catalog.fonts:
        problems.append('the catalog has no entries, so every parametrized check is skipped')
    if _checked_file_count(catalog=catalog) < 1:
        problems.append('no entry has a bundled file, so no hash or size is compared')
    problems.extend(
        f'{entry.id}: declares no script, so the coverage check passes on an empty set'
        for entry in catalog.fonts
        if not entry.scripts
    )
    return problems


def _bundled_files_scripts(*, catalog: FontCatalog, entry: FontEntry) -> frozenset[str]:
    """Find the scripts the entry's bundled files cover, together.

    Returns:
        frozenset[str]: The scripts any bundled file of the entry covers.
    """
    covered: set[str] = set()
    for font_file in entry.files:
        path = catalog.bundled_path(file=font_file)
        if path is not None:
            covered |= covered_scripts(font_path=path)
    return frozenset(covered)


def _missing_scripts(*, catalog: FontCatalog, entry: FontEntry) -> frozenset[str]:
    """Find declared scripts that no bundled file of the entry covers.

    Returns:
        frozenset[str]: The declared scripts the bundled files lack.
    """
    return entry.scripts - _bundled_files_scripts(catalog=catalog, entry=entry)


def _bundled_entries(*, catalog: FontCatalog) -> list[FontEntry]:
    """List the entries with at least one bundled file (the ones whose coverage can be measured).

    Returns:
        list[FontEntry]: The entries, in catalog order.
    """
    return [
        entry
        for entry in catalog.fonts
        if any(catalog.bundled_path(file=font_file) is not None for font_file in entry.files)
    ]


def _copy_vera_catalog(*, destination: Path, spdx: str = 'Bitstream-Vera', scripts: str = '"Latn"'):
    """Copy the Vera entry, its font and its license text into a new catalog folder.

    Returns:
        FontCatalog: The copied catalog, with the requested license id and scripts.
    """
    shutil.copytree(ENGINE_CATALOG_PATH.parent / 'bitstream_vera', destination / 'bitstream_vera')
    text = ENGINE_CATALOG_PATH.read_text(encoding='utf-8')
    first_entry = text.split('[[font]]')[1]
    first_entry = first_entry.replace('scripts = ["Latn"]', f'scripts = [{scripts}]')
    first_entry = first_entry.replace('spdx = "Bitstream-Vera"', f'spdx = "{spdx}"')
    catalog_path = destination / 'catalog.toml'
    catalog_path.write_text('[[font]]' + first_entry, encoding='utf-8')
    return load_catalog(path=catalog_path)


@pytest.mark.parametrize('entry', engine_catalog().fonts, ids=lambda entry: entry.id)
def test_bundled_files_match_their_catalog_rows(entry: FontEntry):
    """Every bundled file's SHA-256 and size match its catalog row."""
    assert file_problems(catalog=engine_catalog(), entry=entry) == []


@pytest.mark.parametrize('entry', engine_catalog().fonts, ids=lambda entry: entry.id)
def test_faces_cover_the_scripts_they_declare(entry: FontEntry):
    """Each face has every character of every script its entry declares."""
    assert _missing_scripts(catalog=engine_catalog(), entry=entry) == frozenset()


@pytest.mark.parametrize(
    'entry', _bundled_entries(catalog=engine_catalog()), ids=lambda entry: entry.id
)
def test_declared_scripts_are_exactly_the_scripts_the_bundled_files_cover(entry: FontEntry):
    """A face declares every script it can draw, not only a subset of them.

    The text box leaves room for the marks of every script a face can draw (Noto Sans holds the
    whole Devanagari block, so its lines are spaced for Devanagari marks), so a catalog that
    under-declares a face's scripts misstates what the face does on screen.
    """
    assert entry.scripts == _bundled_files_scripts(catalog=engine_catalog(), entry=entry)


def test_the_engine_catalog_has_bundled_entries_to_compare():
    """The equality check above has real work to do."""
    assert _bundled_entries(catalog=engine_catalog())


def test_under_declaring_a_covered_script_fails_the_equality_check(tmp_path: Path):
    """Planted defect: Vera declaring none of its scripts fails it; the subset check passes."""
    catalog = _copy_vera_catalog(destination=tmp_path)
    entry = catalog.fonts[0].model_copy(update={'scripts': frozenset()})

    assert _missing_scripts(catalog=catalog, entry=entry) == frozenset()
    assert entry.scripts != _bundled_files_scripts(catalog=catalog, entry=entry)


@pytest.mark.parametrize('entry', engine_catalog().fonts, ids=lambda entry: entry.id)
def test_engine_licenses_have_no_problems(entry: FontEntry):
    """Each engine entry's license is accepted (or reviewed) and its text exists."""
    assert license_problems(entry=entry, catalog=engine_catalog()) == []


def test_one_changed_byte_fails_the_hash_check(tmp_path: Path):
    """Planted defect: flipping one byte of a copied font is reported."""
    catalog = _copy_vera_catalog(destination=tmp_path)
    font_path = tmp_path / 'bitstream_vera' / 'Vera.ttf'
    content = bytearray(font_path.read_bytes())
    content[-1] ^= 0xFF
    font_path.write_bytes(bytes(content))

    problems = file_problems(catalog=catalog, entry=catalog.fonts[0])

    assert any('SHA-256' in problem for problem in problems)


def test_a_truncated_file_fails_the_size_check(tmp_path: Path):
    """Planted defect: a shorter copied font is reported as a size mismatch."""
    catalog = _copy_vera_catalog(destination=tmp_path)
    font_path = tmp_path / 'bitstream_vera' / 'Vera.ttf'
    font_path.write_bytes(font_path.read_bytes()[:-1])

    problems = file_problems(catalog=catalog, entry=catalog.fonts[0])

    assert any('size' in problem for problem in problems)


def test_a_missing_file_is_reported(tmp_path: Path):
    """Planted defect: a catalog row whose bundled file is gone is reported."""
    catalog = _copy_vera_catalog(destination=tmp_path)
    (tmp_path / 'bitstream_vera' / 'Vera.ttf').unlink()

    problems = file_problems(catalog=catalog, entry=catalog.fonts[0])

    assert any('missing' in problem for problem in problems)


def test_declaring_an_uncovered_script_fails_the_coverage_check(tmp_path: Path):
    """Planted defect: Vera declared as covering Greek is reported."""
    catalog = _copy_vera_catalog(destination=tmp_path, scripts='"Latn", "Grek"')

    assert _missing_scripts(catalog=catalog, entry=catalog.fonts[0]) == {'Grek'}


def test_a_restricted_license_without_review_fails(tmp_path: Path):
    """Planted defect: a non-commercial license with no review note is reported."""
    catalog = _copy_vera_catalog(destination=tmp_path, spdx='CC-BY-NC-4.0')

    problems = license_problems(entry=catalog.fonts[0], catalog=catalog)

    assert any('CC-BY-NC-4.0' in problem for problem in problems)


def test_a_restricted_license_with_review_passes(tmp_path: Path):
    """A license outside the accepted set is fine once the owner's review note is recorded."""
    catalog = _copy_vera_catalog(destination=tmp_path, spdx='CC-BY-NC-4.0')
    entry = catalog.fonts[0]
    reviewed = entry.model_copy(
        update={'license': entry.license.model_copy(update={'review': 'owner accepted'})}
    )

    assert license_problems(entry=reviewed, catalog=catalog) == []


def test_a_missing_license_text_file_fails(tmp_path: Path):
    """Planted defect: a license text path that does not exist is reported."""
    catalog = _copy_vera_catalog(destination=tmp_path)
    (tmp_path / 'bitstream_vera' / 'COPYRIGHT.TXT').unlink()

    problems = license_problems(entry=catalog.fonts[0], catalog=catalog)

    assert any('COPYRIGHT.TXT' in problem for problem in problems)


def test_a_license_text_url_is_not_checked_for_existence(tmp_path: Path):
    """A license stated on a page (https URL) needs no file."""
    catalog = _copy_vera_catalog(destination=tmp_path)
    entry = catalog.fonts[0]
    linked = entry.model_copy(
        update={'license': entry.license.model_copy(update={'text': 'https://example.com/license'})}
    )

    assert license_problems(entry=linked, catalog=catalog) == []


def test_an_empty_reserved_font_name_fails(tmp_path: Path):
    """Planted defect: a blank Reserved Font Name is reported."""
    catalog = _copy_vera_catalog(destination=tmp_path)
    entry = catalog.fonts[0]
    blank = entry.model_copy(
        update={'license': entry.license.model_copy(update={'reserved_font_name': '  '})}
    )

    problems = license_problems(entry=blank, catalog=catalog)

    assert any('reserved' in problem for problem in problems)


def test_a_named_reserved_font_name_passes(tmp_path: Path):
    """A non-empty Reserved Font Name is fine."""
    catalog = _copy_vera_catalog(destination=tmp_path)
    entry = catalog.fonts[0]
    named = entry.model_copy(
        update={'license': entry.license.model_copy(update={'reserved_font_name': 'Vera'})}
    )

    assert license_problems(entry=named, catalog=catalog) == []


def test_engine_catalog_checks_are_not_vacuous():
    """The engine catalog has entries, bundled files to hash, and declared scripts to cover."""
    assert _vacuous_check_problems(catalog=engine_catalog()) == []


def test_an_empty_catalog_is_reported_as_vacuous(tmp_path: Path):
    """Planted defect: a catalog with no fonts fails the guard on purpose."""
    catalog = load_catalog(path=_write(directory=tmp_path, text=''))

    problems = _vacuous_check_problems(catalog=catalog)

    assert len(problems) == 2


def test_an_entry_without_scripts_is_reported_as_vacuous(tmp_path: Path):
    """Planted defect: an entry declaring no script fails the guard on purpose."""
    catalog = _copy_vera_catalog(destination=tmp_path)
    scriptless = catalog.fonts[0].model_copy(update={'scripts': frozenset()})
    catalog = catalog.model_copy(update={'fonts': (scriptless,)})

    problems = _vacuous_check_problems(catalog=catalog)

    assert len(problems) == 1
    assert 'declares no script' in problems[0]
