"""Tests for file_header: the one reader of the [glitchygames] header (kind and version)."""

import pytest

from glitchygames.file_header import HEADER_TABLE, FileHeaderError, make_header, read_file_header

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

CURRENT_VERSION = 3
LEGACY_VERSION = 0


def read(document):
    """Read a document's header as a reader of kind 'thing', current version 3, would."""
    return read_file_header(
        document=document,
        expected_kind='thing',
        current_version=CURRENT_VERSION,
        legacy_version=LEGACY_VERSION,
        source_name='thing.toml',
    )


def test_a_document_with_no_header_is_the_legacy_version():
    """No header means version 0: reading never requires one."""
    assert read({'sprite': {}}) == LEGACY_VERSION


@pytest.mark.parametrize('version', range(1, CURRENT_VERSION + 1))
def test_a_header_gives_its_version_from_one_up_to_the_current(version):
    """Every version a reader understands is returned as written."""
    assert read({HEADER_TABLE: make_header(kind='thing', version=version)}) == version


def test_make_header_writes_kind_then_version():
    """The table's keys come in the order a writer writes them."""
    assert list(make_header(kind='thing', version=2).items()) == [('kind', 'thing'), ('version', 2)]


@pytest.mark.parametrize(
    ('document', 'message'),
    [
        ({HEADER_TABLE: 'thing'}, r'thing\.toml: \[glitchygames\] must be a table'),
        ({HEADER_TABLE: {'version': 1}}, r"kind must be 'thing', got None"),
        (
            {HEADER_TABLE: {'kind': 'sounds', 'version': 1}},
            r"kind must be 'thing', got 'sounds'; this file is not a thing file",
        ),
        ({HEADER_TABLE: {'kind': 'thing'}}, r'version must be an integer, got None'),
        ({HEADER_TABLE: {'kind': 'thing', 'version': '1'}}, r"integer, got '1'"),
        ({HEADER_TABLE: {'kind': 'thing', 'version': 1.0}}, r'integer, got 1\.0'),
        ({HEADER_TABLE: {'kind': 'thing', 'version': True}}, r'integer, got True'),
        (
            {HEADER_TABLE: {'kind': 'thing', 'version': 0}},
            (
                r'version 0 is not valid in a header \(version 0 files have no header\); '
                r'write version = 3'
            ),
        ),
        ({HEADER_TABLE: {'kind': 'thing', 'version': -2}}, r'version -2 is not valid'),
        (
            {HEADER_TABLE: {'kind': 'thing', 'version': 4}},
            (
                r'thing\.toml: version 4 is newer than this engine reads \(version 3\); '
                r'update glitchygames'
            ),
        ),
    ],
)
def test_a_header_this_reader_cannot_accept_is_refused_naming_the_file(document, message):
    """Each refusal is a FileHeaderError (a ValueError) that names the file and what to do."""
    with pytest.raises(FileHeaderError, match=message):
        read(document)
    assert issubclass(FileHeaderError, ValueError)


def test_a_bool_version_is_not_an_integer():
    """True equals 1 in Python, but a header with version = true is refused, as audio refuses it."""
    with pytest.raises(FileHeaderError, match='must be an integer'):
        read({HEADER_TABLE: {'kind': 'thing', 'version': True}})
