"""Tests for glitchygames/fonts/catalog.py: the font catalog schema and loader."""

from typing import TYPE_CHECKING

import pytest
from pydantic import ValidationError

from glitchygames.fonts.catalog import (
    ENGINE_CATALOG_PATH,
    FontCatalog,
    engine_catalog,
    load_catalog,
)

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
