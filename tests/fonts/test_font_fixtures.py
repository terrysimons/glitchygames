"""Tests for the fixture fonts in tests/fonts/fixtures (four Noto script faces)."""

import hashlib

import pytest

from glitchygames.fonts.font_licenses import license_problems
from glitchygames.fonts.scripts import covered_scripts
from tests.fonts.font_fixtures import FIXTURE_CATALOG_PATH, fixture_catalog, fixture_font_path

FIXTURE_SCRIPTS = {
    'noto-sans-arabic-regular': 'Arab',
    'noto-sans-hebrew-regular': 'Hebr',
    'noto-sans-devanagari-regular': 'Deva',
    'noto-sans-thai-regular': 'Thai',
}


def test_the_fixture_catalog_holds_the_four_script_faces():
    """The fixture catalog loads and holds exactly the four script faces."""
    identifiers = {entry.id for entry in fixture_catalog().fonts}

    assert identifiers == set(FIXTURE_SCRIPTS)


@pytest.mark.parametrize('font_id', sorted(FIXTURE_SCRIPTS))
def test_a_fixture_file_matches_its_hash_and_size(font_id: str):
    """Each fixture file's SHA-256 and size equal its catalog row."""
    entry = fixture_catalog().entry(font_id=font_id)
    assert entry is not None
    content = fixture_font_path(font_id=font_id).read_bytes()

    assert hashlib.sha256(content).hexdigest() == entry.files[0].sha256
    assert len(content) == entry.files[0].bytes


@pytest.mark.parametrize(('font_id', 'script'), sorted(FIXTURE_SCRIPTS.items()))
def test_a_fixture_covers_its_script(font_id: str, script: str):
    """Each fixture font covers its script and the catalog declares it."""
    entry = fixture_catalog().entry(font_id=font_id)
    assert entry is not None

    assert script in covered_scripts(font_path=fixture_font_path(font_id=font_id))
    assert script in entry.scripts


@pytest.mark.parametrize('font_id', sorted(FIXTURE_SCRIPTS))
def test_a_fixture_has_no_license_problems(font_id: str):
    """Each fixture carries a license text that passes the license rule."""
    catalog = fixture_catalog()
    entry = catalog.entry(font_id=font_id)
    assert entry is not None

    assert license_problems(entry=entry, catalog=catalog) == []


def test_the_fixture_path_of_an_unknown_id_is_an_error():
    """Asking for an id the catalog lacks raises, naming the id."""
    with pytest.raises(ValueError, match='no-such-font'):
        fixture_font_path(font_id='no-such-font')


def test_the_fixture_catalog_sits_beside_its_fonts():
    """Bundled paths resolve relative to the catalog's own folder."""
    assert fixture_catalog().directory == FIXTURE_CATALOG_PATH.parent
