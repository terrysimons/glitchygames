"""Tests for glitchygames/fonts/credits.py: the credit text a license requires players to see."""

import hashlib
import re
from typing import TYPE_CHECKING

import pytest
from pydantic import ValidationError

from glitchygames.fonts.catalog import (
    FontCatalog,
    FontEntry,
    LicenseArtifact,
    engine_catalog,
)
from glitchygames.fonts.credits import (
    FontCredit,
    FontNotice,
    UnknownFontError,
    copyright_line,
    font_credits,
    font_notices,
)
from glitchygames.fonts.font_licenses import RESERVED_FONT_NAME_SENTENCE
from tests.fonts.font_fixtures import write_pinned_artifact, write_text_as_windows_does

if TYPE_CHECKING:
    from pathlib import Path

    from pytest_mock import MockerFixture

CREDIT_TEXT = 'Sample Face by A. Author, licensed CC BY 4.0.\n'


def _credited_catalog(*, directory: Path, shown: bool = True) -> FontCatalog:
    """Build a one-face catalog whose attribution artifact is committed in ``directory``.

    Returns:
        FontCatalog: The catalog; the face's attribution is shown to players when ``shown``.
    """
    data = write_pinned_artifact(path=directory / 'CREDIT.txt', text=CREDIT_TEXT)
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


def test_a_credit_fixture_passes_its_pin_where_text_mode_writes_crlf(
    tmp_path: Path, mocker: MockerFixture
):
    """The credit fixture writes the bytes it pins, so Windows' CRLF text mode cannot break it."""
    write_text_as_windows_does(mocker=mocker)
    catalog = _credited_catalog(directory=tmp_path)

    assert [credit.text for credit in font_credits(font_ids=['sample'], catalogs=[catalog])] == [
        CREDIT_TEXT
    ]


def test_a_credit_is_the_bytes_that_were_verified_read_once(tmp_path: Path, mocker):
    """Read and checked once: a file replaced after the check cannot change or break the text."""
    catalog = _credited_catalog(directory=tmp_path)
    read_text = mocker.patch('pathlib.Path.read_text', side_effect=OSError('replaced'))

    (credit,) = font_credits(font_ids=['sample'], catalogs=[catalog])

    assert credit.text == CREDIT_TEXT
    read_text.assert_not_called()


def test_a_pinned_artifact_that_is_not_utf_8_is_still_shown(tmp_path: Path):
    """A notice is shown whatever its encoding: a byte that is not UTF-8 never hides it."""
    data = 'Copyright \N{COPYRIGHT SIGN} 2026 A. Author\n'.encode('latin-1')
    (tmp_path / 'CREDIT.txt').write_bytes(data)
    entry = (
        engine_catalog()
        .fonts[0]
        .model_copy(
            update={
                'id': 'sample',
                'required_artifacts': (
                    LicenseArtifact(
                        kind='attribution',
                        origin='CREDIT.txt',
                        sha256=hashlib.sha256(data).hexdigest(),
                        bytes=len(data),
                        shown_to_players=True,
                    ),
                ),
            }
        )
    )
    catalog = FontCatalog(directory=tmp_path, fonts=(entry,))

    (credit,) = font_credits(font_ids=['sample'], catalogs=[catalog])

    assert credit.text == 'Copyright \N{REPLACEMENT CHARACTER} 2026 A. Author\n'


def test_a_credit_reads_its_line_ends_as_text_does(tmp_path: Path):
    """An artifact pinned byte for byte with CRLF ends (upstream OFL.txt files) reads as LF."""
    data = b'Sample Face by A. Author,\r\nlicensed CC BY 4.0.\r\n'
    (tmp_path / 'CREDIT.txt').write_bytes(data)
    entry = (
        engine_catalog()
        .fonts[0]
        .model_copy(
            update={
                'id': 'sample',
                'required_artifacts': (
                    LicenseArtifact(
                        kind='attribution',
                        origin='CREDIT.txt',
                        sha256=hashlib.sha256(data).hexdigest(),
                        bytes=len(data),
                        shown_to_players=True,
                    ),
                ),
            }
        )
    )

    (credit,) = font_credits(
        font_ids=['sample'], catalogs=[FontCatalog(directory=tmp_path, fonts=(entry,))]
    )

    assert credit.text == 'Sample Face by A. Author,\nlicensed CC BY 4.0.\n'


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
    write_pinned_artifact(path=target, text=CREDIT_TEXT)
    monkeypatch.setenv('GLITCHYGAMES_FONT_CACHE_ROOT', str(cache))

    credited = font_credits(font_ids=['sample'], catalogs=[remote])

    assert [credit.text for credit in credited] == [CREDIT_TEXT]


# --- font_notices: each face's designer and copyright line (decision 16) ---

COPYRIGHT_TEXT = (
    'Copyright\n'
    '=========\n'
    '\n'
    'Copyright (c) 2003 by A. Holder, Inc. All Rights Reserved. Sample\n'
    'Face is a trademark of A. Holder, Inc.\n'
    '\n'
    'Permission is hereby granted.\n'
)


def _catalog_with_copyright(*, directory: Path, text: str) -> FontCatalog:
    """Build a one-face catalog whose copyright artifact, committed in ``directory``, holds text.

    Returns:
        FontCatalog: The catalog.
    """
    data = write_pinned_artifact(path=directory / 'COPYRIGHT.txt', text=text)
    entry = (
        engine_catalog()
        .fonts[0]
        .model_copy(
            update={
                'id': 'sample',
                'family': 'Sample Face',
                'designer': 'A. Designer',
                'required_artifacts': (
                    LicenseArtifact(
                        kind='copyright',
                        origin='COPYRIGHT.txt',
                        sha256=hashlib.sha256(data).hexdigest(),
                        bytes=len(data),
                        shown_to_players=False,
                    ),
                ),
            }
        )
    )
    return FontCatalog(directory=directory, fonts=(entry,))


def test_a_notice_names_the_designer_and_the_copyright_paragraph(tmp_path: Path):
    """The notice's copyright is the paragraph of the first dated copyright line, on one line."""
    catalog = _catalog_with_copyright(directory=tmp_path, text=COPYRIGHT_TEXT)

    assert font_notices(font_ids=['sample'], catalogs=[catalog]) == (
        FontNotice(
            font_id='sample',
            family='Sample Face',
            designer='A. Designer',
            copyright=(
                'Copyright (c) 2003 by A. Holder, Inc. All Rights Reserved. Sample Face is a'
                ' trademark of A. Holder, Inc.'
            ),
            license=catalog.fonts[0].license.spdx,
        ),
    )


def test_a_notice_without_a_readable_copyright_has_none(tmp_path: Path):
    """An artifact failing its pin yields no text, as every credit does."""
    catalog = _catalog_with_copyright(directory=tmp_path, text=COPYRIGHT_TEXT)
    write_pinned_artifact(path=tmp_path / 'COPYRIGHT.txt', text='Copyright 2099 Someone Else\n')

    [notice] = font_notices(font_ids=['sample'], catalogs=[catalog])

    assert notice.copyright is None
    assert notice.designer == 'A. Designer'


def test_notices_follow_the_order_asked_and_refuse_an_unknown_id(tmp_path: Path):
    """Every face asked gets a notice, in order; a face no catalog holds raises, named."""
    catalog = _catalog_with_copyright(directory=tmp_path, text=COPYRIGHT_TEXT)
    other = catalog.fonts[0].model_copy(update={'id': 'other', 'family': 'Other'})
    both = catalog.model_copy(update={'fonts': (catalog.fonts[0], other)})

    notices = font_notices(font_ids=['other', 'sample'], catalogs=[both])

    assert [notice.font_id for notice in notices] == ['other', 'sample']
    with pytest.raises(UnknownFontError, match='no-such-face'):
        font_notices(font_ids=['sample', 'no-such-face'], catalogs=[catalog])


@pytest.mark.parametrize('entry', engine_catalog().fonts, ids=lambda entry: entry.id)
def test_every_engine_face_has_a_notice_with_a_dated_copyright(entry: FontEntry):
    """Invariant: every engine face credits its designer and a one-line dated copyright."""
    [notice] = font_notices(font_ids=[entry.id], catalogs=[engine_catalog()])

    assert notice.designer == entry.designer
    assert notice.copyright is not None
    assert notice.copyright.startswith('Copyright ')
    assert '\n' not in notice.copyright
    assert re.search(r'\b(19|20)\d\d\b', notice.copyright)


def test_press_start_2p_credits_codeman38_and_its_project_authors():
    """The face Brave Adventurer draws in: its designer and its copyright line (Task 19)."""
    [notice] = font_notices(font_ids=['press-start-2p-regular'], catalogs=[engine_catalog()])

    assert (notice.family, notice.designer) == ('Press Start 2P', 'CodeMan38')
    # The license header's copyright line, which names the Reserved Font Name (the catalog
    # tool's rule: the owner, 2026-12-08)
    assert notice.copyright == (
        'Copyright 2012 The Press Start 2P Project Authors (cody@zone38.net), with Reserved Font'
        ' Name "Press Start 2P".'
    )


@pytest.mark.parametrize('entry', engine_catalog().fonts, ids=lambda entry: entry.id)
def test_a_license_header_naming_a_reserved_font_name_is_the_faces_credit(entry: FontEntry):
    """Invariant (the owner, 2026-12-08): the catalog tool's copyright rule holds for each face.

    When the license text's copyright line names a Reserved Font Name, that text is the face's
    copyright artifact, so its credit keeps the sentence; a face whose catalog entry declares a
    Reserved Font Name has a license header naming one.
    """
    catalog = engine_catalog()
    license_text = (catalog.directory / entry.license.text).read_text(encoding='utf-8')
    header = copyright_line(text=license_text)
    names_one = header is not None and RESERVED_FONT_NAME_SENTENCE.search(header) is not None
    [notice] = font_notices(font_ids=[entry.id], catalogs=[catalog])
    copyright_origins = [a.origin for a in entry.required_artifacts if a.kind == 'copyright']

    if entry.license.reserved_font_name is not None:
        assert names_one
    if names_one:
        assert copyright_origins == [entry.license.text]
        assert notice.copyright == header


@pytest.mark.parametrize(
    'text',
    ['Copyright\n=========\n', 'Copyright The Authors, no year\n', ''],
    ids=['heading-only', 'undated', 'empty'],
)
def test_a_text_without_a_dated_copyright_line_has_no_copyright_line(text: str):
    """Only a line starting ``Copyright`` that holds a year counts (font_licenses' rule)."""
    assert copyright_line(text=text) is None
