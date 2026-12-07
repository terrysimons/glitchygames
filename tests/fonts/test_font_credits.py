"""Tests for glitchygames/fonts/credits.py: the credit text a license requires players to see."""

import hashlib
from typing import TYPE_CHECKING

import pytest
from pydantic import ValidationError

from glitchygames.fonts.catalog import (
    FontCatalog,
    FontEntry,
    LicenseArtifact,
    engine_catalog,
)
from glitchygames.fonts.credits import FontCredit, UnknownFontError, font_credits

if TYPE_CHECKING:
    from pathlib import Path

CREDIT_TEXT = 'Sample Face by A. Author, licensed CC BY 4.0.\n'


def _credited_catalog(*, directory: Path, shown: bool = True) -> FontCatalog:
    """Build a one-face catalog whose attribution artifact is committed in ``directory``.

    Returns:
        FontCatalog: The catalog; the face's attribution is shown to players when ``shown``.
    """
    (directory / 'CREDIT.txt').write_text(CREDIT_TEXT, encoding='utf-8')
    data = CREDIT_TEXT.encode('utf-8')
    entry = (
        engine_catalog()
        .fonts[0]
        .model_copy(
            update={
                'id': 'sample',
                'family': 'Sample Face',
                'required_artifacts': (
                    LicenseArtifact(
                        kind='attribution',
                        origin='CREDIT.txt',
                        sha256=hashlib.sha256(data).hexdigest(),
                        bytes=len(data),
                        shown_to_players=shown,
                    ),
                ),
            }
        )
    )
    return FontCatalog(directory=directory, fonts=(entry,))


def test_a_face_with_a_shown_artifact_has_its_credit_text(tmp_path: Path):
    """The credit carries the face, its family, its license and the artifact's text."""
    catalog = _credited_catalog(directory=tmp_path)

    credited = font_credits(font_ids=['sample'], catalogs=[catalog])

    assert credited == (
        FontCredit(
            font_id='sample',
            family='Sample Face',
            text=CREDIT_TEXT,
            license=catalog.fonts[0].license.spdx,
        ),
    )


def test_a_face_with_no_shown_artifact_returns_no_credit(tmp_path: Path):
    """Only an artifact shown to players makes a credit."""
    catalog = _credited_catalog(directory=tmp_path, shown=False)

    assert font_credits(font_ids=['sample'], catalogs=[catalog]) == ()


def test_an_unknown_id_is_refused_naming_the_id(tmp_path: Path):
    """Planted defect: asking for a face no catalog holds raises."""
    catalog = _credited_catalog(directory=tmp_path)

    with pytest.raises(UnknownFontError, match='no-such-face'):
        font_credits(font_ids=['sample', 'no-such-face'], catalogs=[catalog])


def test_credits_follow_the_order_asked_and_ignore_other_faces(tmp_path: Path):
    """Only the asked faces are credited, once each, in the order asked."""
    catalog = _credited_catalog(directory=tmp_path)
    other = catalog.fonts[0].model_copy(update={'id': 'other', 'family': 'Other'})
    both = catalog.model_copy(update={'fonts': (catalog.fonts[0], other)})

    credited = font_credits(font_ids=['other', 'sample'], catalogs=[both])

    assert [credit.font_id for credit in credited] == ['other', 'sample']


def test_the_first_catalog_holding_an_id_answers(tmp_path: Path):
    """A face is looked up in each catalog in turn, reading the folder of the one that has it."""
    empty = FontCatalog(directory=tmp_path, fonts=())
    catalog = _credited_catalog(directory=tmp_path)

    credited = font_credits(font_ids=['sample'], catalogs=[empty, catalog])

    assert [credit.font_id for credit in credited] == ['sample']


def test_a_font_credit_is_frozen_and_closed():
    """A credit cannot change after it is built and has no stray fields."""
    credit = FontCredit(font_id='a', family='A', text='t', license='OFL-1.1')

    assert hash(credit) == hash(FontCredit(font_id='a', family='A', text='t', license='OFL-1.1'))
    with pytest.raises(ValidationError):
        FontCredit.model_validate({
            'font_id': 'a',
            'family': 'A',
            'text': 't',
            'license': 'x',
            'surprise': 1,
        })


@pytest.mark.parametrize('entry', engine_catalog().fonts, ids=lambda entry: entry.id)
def test_every_engine_face_with_a_shown_artifact_has_a_reachable_credit(entry: FontEntry):
    """Invariant: a face whose license needs a visible credit is returned with that text."""
    shown = [artifact for artifact in entry.required_artifacts if artifact.shown_to_players]

    credited = font_credits(font_ids=[entry.id], catalogs=[engine_catalog()])

    if shown:
        assert len(credited) == 1
        assert credited[0].text.strip()
    else:
        assert credited == ()


def test_a_shown_artifact_that_is_not_fetched_yet_gives_no_credit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """A fetched credit that is absent (or has no cache to be in) is never shown: no credit."""
    catalog = _credited_catalog(directory=tmp_path)
    fetched = (
        catalog
        .fonts[0]
        .required_artifacts[0]
        .model_copy(update={'origin': 'https://example.test/CREDIT.txt'})
    )
    entry = catalog.fonts[0].model_copy(update={'required_artifacts': (fetched,)})
    remote = catalog.model_copy(update={'fonts': (entry,)})

    monkeypatch.setenv('GLITCHYGAMES_FONT_CACHE_ROOT', '')
    assert font_credits(font_ids=['sample'], catalogs=[remote]) == ()
    monkeypatch.setenv('GLITCHYGAMES_FONT_CACHE_ROOT', str(tmp_path / 'cache'))
    assert font_credits(font_ids=['sample'], catalogs=[remote]) == ()


def test_a_shown_artifact_fetched_into_the_cache_gives_its_credit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """A verified fetched credit is read from <root>/fonts/<id>/artifacts/."""
    catalog = _credited_catalog(directory=tmp_path)
    fetched = (
        catalog
        .fonts[0]
        .required_artifacts[0]
        .model_copy(update={'origin': 'https://example.test/CREDIT.txt'})
    )
    entry = catalog.fonts[0].model_copy(update={'required_artifacts': (fetched,)})
    remote = catalog.model_copy(update={'fonts': (entry,)})
    cache = tmp_path / 'cache'
    target = cache / 'fonts' / 'sample' / 'artifacts' / f'{fetched.sha256[:16]}-CREDIT.txt'
    target.parent.mkdir(parents=True)
    target.write_text(CREDIT_TEXT, encoding='utf-8')
    monkeypatch.setenv('GLITCHYGAMES_FONT_CACHE_ROOT', str(cache))

    credited = font_credits(font_ids=['sample'], catalogs=[remote])

    assert [credit.text for credit in credited] == [CREDIT_TEXT]
