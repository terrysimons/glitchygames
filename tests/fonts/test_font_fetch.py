"""Tests for glitchygames/fonts/fetch.py: downloading a font file or license artifact, verified.

Every request goes to the host doubles in tests/fonts/font_hosts.py, injected as the client's
transport; the harness's ``GLITCHYGAMES_FONT_DOWNLOADS=never`` makes an un-injected client refuse.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import struct
import sys
import zipfile
from typing import TYPE_CHECKING

import httpx2
import pytest

from glitchygames.browser_platform import BROWSER_PLATFORM
from glitchygames.fonts.browser_hosts import BROWSER_UNREADABLE_HOSTS
from glitchygames.fonts.catalog import (
    BundledSource,
    FontEntry,
    FontFile,
    FontLicense,
    FontsourceSource,
    GithubSource,
    GithubZipSource,
    LicenseArtifact,
    UrlSource,
    download_url,
)
from glitchygames.fonts.downloads import FONT_DOWNLOADS_VARIABLE, FontDownloadsDisabledError
from glitchygames.fonts.fetch import (
    CONNECT_TIMEOUT_SECONDS,
    MAX_REDIRECTS,
    NO_REMOTE_SOURCE,
    READ_TIMEOUT_SECONDS,
    FontClient,
    SourceAbandonedError,
    UnpinnedDownloadError,
    fetch_artifact,
    fetch_file,
    fetch_unpinned,
    font_client,
)
from glitchygames.fonts.fetch_results import FetchedFile, FetchFailure
from tests.fonts.font_hosts import GITHUB_ASSET_HOST, FontHosts

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Coroutine

    from pytest_mock import MockerFixture

    from glitchygames.fonts.catalog import FontSource

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

# A stand-in font file: its bytes need only be pinned, never parsed
FONT_CONTENT = bytes(range(256)) * 16
OTHER_FONT_CONTENT = bytes(reversed(range(256))) * 12
MEMBER_NAME = 'TestSans-1.0/ttf/TestSans-Regular.ttf'
OTHER_MEMBER_NAME = 'TestSans-1.0/ttf/TestSans-Bold.ttf'

FONTSOURCE = FontsourceSource(
    kind='fontsource',
    font_id='test-sans',
    version='5.0.0',
    subset='latin',
    weight=400,
    style='normal',
)
GITHUB = GithubSource(
    kind='github', repository='example/test-sans', tag='v1.0', asset='TestSans-Regular.ttf'
)
SECOND_GITHUB = GithubSource(
    kind='github', repository='example/test-sans', tag='v0.9', asset='TestSans-Regular.ttf'
)
BUNDLED = BundledSource(kind='bundled', path='test-sans/TestSans-Regular.ttf')
# A commit-pinned repository file (the ``url`` kind, decision 12: a core face with no release)
URL_SOURCE_URL = (
    'https://raw.githubusercontent.com/example/test-sans/0123456789abcdef/ttf/TestSans-Regular.ttf'
)
URL_SOURCE = UrlSource(kind='url', url=URL_SOURCE_URL)


def sha256_of(content: bytes) -> str:
    """Hash bytes as the catalog pins them."""
    return hashlib.sha256(content).hexdigest()


def font_file(*, content: bytes, sources: tuple[FontSource, ...]) -> FontFile:
    """Make a catalog file pinned to these bytes."""
    return FontFile(format='ttf', sha256=sha256_of(content), bytes=len(content), sources=sources)


def font_entry(*files: FontFile) -> FontEntry:
    """Make a face holding these files."""
    return FontEntry(
        id='test-sans-regular',
        family='Test Sans',
        designer='Stand-in Designer',
        description='A stand-in face for the tests.',
        weight=400,
        italic=False,
        kinds=frozenset({'readable'}),
        scripts=frozenset({'Latn'}),
        license=FontLicense(spdx='OFL-1.1', text='OFL.txt'),
        files=files,
    )


def zip_archive(*, members: dict[str, bytes]) -> bytes:
    """Build a release zip in memory holding these members."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, mode='w', compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in members.items():
            archive.writestr(name, content)
    return buffer.getvalue()


def zip_source(*, archive: bytes, member: str = MEMBER_NAME) -> GithubZipSource:
    """Make a github-zip source pinned to this archive."""
    return GithubZipSource(
        kind='github-zip',
        repository='example/test-sans',
        tag='v1.0',
        asset='TestSans-1.0.zip',
        member=member,
        asset_sha256=sha256_of(archive),
        asset_bytes=len(archive),
    )


def url_of(source: FontSource) -> str:
    """Give the URL the fetcher asks for a source."""
    return download_url(source=source, file_format='ttf')


class ProgressRecord:
    """Records every progress delta the fetcher reports."""

    def __init__(self) -> None:
        """Start with no deltas."""
        self.deltas: list[int] = []

    def __call__(self, bytes_received_delta: int) -> None:
        self.deltas.append(bytes_received_delta)


def run_with_client[Result](
    *, hosts: FontHosts, work: Callable[[FontClient], Awaitable[Result]]
) -> Result:
    """Run one piece of async work with a client whose transport is the host doubles."""

    async def main() -> Result:
        async with font_client(transport=hosts.transport()) as client:
            return await work(client)

    return asyncio.run(main())


def fetch_one(*, hosts: FontHosts, file: FontFile, progress: ProgressRecord | None = None):
    """Fetch one file through the doubles."""
    return run_with_client(
        hosts=hosts,
        work=lambda client: fetch_file(
            entry=font_entry(file),
            file=file,
            client=client,
            progress=progress if progress is not None else ProgressRecord(),
        ),
    )


def test_a_fontsource_file_with_the_right_bytes_is_returned():
    """The jsDelivr double answers 200 with the pinned bytes: they are the result, from source 0."""
    hosts = FontHosts()
    hosts.serve_jsdelivr(url=url_of(FONTSOURCE), content=FONT_CONTENT)
    file = font_file(content=FONT_CONTENT, sources=(FONTSOURCE, GITHUB))

    result = fetch_one(hosts=hosts, file=file)

    assert result == FetchedFile(content=FONT_CONTENT, source_index=0)
    assert hosts.requested == [url_of(FONTSOURCE)]


def test_one_changed_byte_fails_the_source_and_the_github_source_after_it_answers():
    """A body that does not hash to the pin is dropped and the next source is tried."""
    changed = bytes([FONT_CONTENT[0] ^ 1]) + FONT_CONTENT[1:]
    hosts = FontHosts()
    hosts.serve_jsdelivr(url=url_of(FONTSOURCE), content=changed)
    hosts.serve_github_asset(url=url_of(GITHUB), content=FONT_CONTENT)
    file = font_file(content=FONT_CONTENT, sources=(FONTSOURCE, GITHUB))

    result = fetch_one(hosts=hosts, file=file)

    assert result == FetchedFile(content=FONT_CONTENT, source_index=1)


def test_a_wrong_hash_is_a_reason_when_no_source_answers():
    """The only source's changed byte is named as a hash mismatch."""
    changed = FONT_CONTENT[:-1] + bytes([FONT_CONTENT[-1] ^ 1])
    hosts = FontHosts()
    hosts.serve_jsdelivr(url=url_of(FONTSOURCE), content=changed)
    file = font_file(content=FONT_CONTENT, sources=(FONTSOURCE,))

    result = fetch_one(hosts=hosts, file=file)

    assert isinstance(result, FetchFailure)
    assert len(result.reasons) == 1
    assert url_of(FONTSOURCE) in result.reasons[0]
    assert 'SHA-256' in result.reasons[0]


def test_a_url_source_with_the_right_bytes_is_returned_from_its_url():
    """A ``url`` source is asked for at exactly its URL and its pinned bytes are the result."""
    hosts = FontHosts()
    hosts.serve_github_raw(url=URL_SOURCE_URL, content=FONT_CONTENT)
    file = font_file(content=FONT_CONTENT, sources=(URL_SOURCE,))

    result = fetch_one(hosts=hosts, file=file)

    assert result == FetchedFile(content=FONT_CONTENT, source_index=0)
    assert hosts.requested == [URL_SOURCE_URL]


@pytest.mark.parametrize(
    ('served', 'reason'),
    [
        (FONT_CONTENT[:-1] + bytes([FONT_CONTENT[-1] ^ 1]), 'SHA-256'),
        (FONT_CONTENT[:-1], 'bytes'),
        (FONT_CONTENT + b'x', 'longer'),
    ],
    ids=['one-changed-byte', 'one-byte-short', 'one-byte-long'],
)
def test_a_url_source_is_verified_by_hash_and_size_like_the_others(served: bytes, reason: str):
    """Planted defects: a ``url`` file of another hash or size is refused, naming its URL."""
    hosts = FontHosts()
    hosts.serve_github_raw(url=URL_SOURCE_URL, content=served)
    file = font_file(content=FONT_CONTENT, sources=(URL_SOURCE,))

    result = fetch_one(hosts=hosts, file=file)

    assert isinstance(result, FetchFailure)
    assert len(result.reasons) == 1
    assert URL_SOURCE_URL in result.reasons[0]
    assert reason in result.reasons[0]


def test_a_github_redirect_to_an_https_asset_is_followed():
    """GitHub's 302 to its asset host is followed and the asset's bytes are the result."""
    hosts = FontHosts()
    hosts.serve_github_asset(url=url_of(GITHUB), content=FONT_CONTENT)
    file = font_file(content=FONT_CONTENT, sources=(GITHUB,))

    result = fetch_one(hosts=hosts, file=file)

    assert result == FetchedFile(content=FONT_CONTENT, source_index=0)
    assert hosts.requested[0] == url_of(GITHUB)
    assert hosts.requested[1].startswith(f'https://{GITHUB_ASSET_HOST}/')


def test_a_redirect_to_an_http_url_fails_the_source_without_asking_it():
    """A downgraded redirect is refused before the http URL is requested, and the next answers."""
    hosts = FontHosts()
    hosts.serve_github_asset(url=url_of(SECOND_GITHUB), content=FONT_CONTENT)
    hosts.serve_github_asset(url=url_of(GITHUB), content=FONT_CONTENT, location_form='http')
    file = font_file(content=FONT_CONTENT, sources=(GITHUB,))
    fallback_file = font_file(content=FONT_CONTENT, sources=(GITHUB, SECOND_GITHUB))

    failure = fetch_one(hosts=hosts, file=file)
    recovered = fetch_one(hosts=hosts, file=fallback_file)

    assert isinstance(failure, FetchFailure)
    assert len(failure.reasons) == 1
    assert 'https' in failure.reasons[0]
    assert url_of(GITHUB) in failure.reasons[0]
    assert not any(url.startswith('http://') for url in hosts.requested)
    assert recovered == FetchedFile(content=FONT_CONTENT, source_index=1)


def test_a_zip_source_reads_its_member_and_checks_both_hashes():
    """The archive is checked against its pin, then the member against the file's."""
    archive = zip_archive(members={MEMBER_NAME: FONT_CONTENT, 'OFL.txt': b'license'})
    source = zip_source(archive=archive)
    hosts = FontHosts()
    hosts.serve_github_asset(url=url_of(source), content=archive)
    file = font_file(content=FONT_CONTENT, sources=(source,))
    wrong_member_pin = FontFile(
        format='ttf',
        sha256=sha256_of(OTHER_FONT_CONTENT),
        bytes=len(FONT_CONTENT),
        sources=(source,),
    )

    result = fetch_one(hosts=hosts, file=file)
    member_mismatch = fetch_one(hosts=hosts, file=wrong_member_pin)

    assert result == FetchedFile(content=FONT_CONTENT, source_index=0)
    assert isinstance(member_mismatch, FetchFailure)
    assert MEMBER_NAME in member_mismatch.reasons[0]
    assert 'SHA-256' in member_mismatch.reasons[0]


def test_a_swapped_zip_is_never_opened(mocker: MockerFixture):
    """An archive that differs from its pin fails on the archive's hash, before any unzipping."""
    pinned = zip_archive(members={MEMBER_NAME: FONT_CONTENT})
    swapped = zip_archive(members={MEMBER_NAME: OTHER_FONT_CONTENT})
    source = zip_source(archive=pinned)
    hosts = FontHosts()
    hosts.serve_github_asset(url=url_of(source), content=swapped)
    file = font_file(content=FONT_CONTENT, sources=(source,))
    # The constructor parses the central directory: never calling it is never opening the archive
    opened = mocker.patch('zipfile.ZipFile', wraps=zipfile.ZipFile)

    result = fetch_one(hosts=hosts, file=file)

    assert isinstance(result, FetchFailure)
    assert result.reasons[0].startswith(url_of(source))
    assert 'SHA-256' in result.reasons[0]
    assert MEMBER_NAME not in result.reasons[0]
    assert opened.call_count == 0


def test_a_relative_redirect_location_resolves_to_https():
    """A Location of just a path resolves on the redirecting https host and is followed."""
    hosts = FontHosts()
    hosts.serve_github_asset(url=url_of(GITHUB), content=FONT_CONTENT, location_form='relative')
    file = font_file(content=FONT_CONTENT, sources=(GITHUB,))

    result = fetch_one(hosts=hosts, file=file)

    assert result == FetchedFile(content=FONT_CONTENT, source_index=0)
    assert hosts.requested == [
        url_of(GITHUB),
        'https://github.com/github-production-release-asset/0',
    ]


@pytest.mark.parametrize('error', [httpx2.ReadTimeout, httpx2.RemoteProtocolError])
def test_a_body_cut_off_midway_is_a_reason_and_the_next_source_answers(
    error: type[httpx2.TransportError],
):
    """A connection that stalls or drops mid-body fails its source; every response is closed."""
    hosts = FontHosts(chunk_size=1024)
    hosts.serve_jsdelivr(url=url_of(FONTSOURCE), content=FONT_CONTENT)
    hosts.fail_mid_body(url=url_of(FONTSOURCE), error=error)
    hosts.serve_github_asset(url=url_of(GITHUB), content=FONT_CONTENT)
    only_fontsource = font_file(content=FONT_CONTENT, sources=(FONTSOURCE,))
    both = font_file(content=FONT_CONTENT, sources=(FONTSOURCE, GITHUB))

    failure = fetch_one(hosts=hosts, file=only_fontsource)
    recovered = fetch_one(hosts=hosts, file=both)

    assert isinstance(failure, FetchFailure)
    assert failure.reasons[0].startswith(url_of(FONTSOURCE))
    assert error.__name__ in failure.reasons[0]
    assert recovered == FetchedFile(content=FONT_CONTENT, source_index=1)
    assert hosts.responses
    assert all(response.is_closed for response in hosts.responses)


# Header offsets from PKWARE's ZIP specification, APPNOTE.TXT sections 4.3.7 (local file header)
# and 4.3.12 (central directory header):
# https://pkware.cachefly.net/webdocs/casestudies/APPNOTE.TXT
LOCAL_HEADER_SIGNATURE = b'PK\x03\x04'
CENTRAL_HEADER_SIGNATURE = b'PK\x01\x02'
LOCAL_FLAGS_OFFSET = 6
LOCAL_METHOD_OFFSET = 8
LOCAL_NAME_LENGTH_OFFSET = 26
LOCAL_HEADER_LENGTH = 30
CENTRAL_FLAGS_OFFSET = 8
CENTRAL_METHOD_OFFSET = 10
CENTRAL_UNCOMPRESSED_SIZE_OFFSET = 24
ENCRYPTED_FLAG = 0x0001
AES_METHOD = 99  # WinZip AES: zipfile has no decompressor for it
# A deflate block header of 0xFF says "final block, type 3"; type 3 is reserved (RFC 1951 3.2.3)
RESERVED_DEFLATE_BLOCK = 0xFF


def patched_archive(*, compression: int, patch: Callable[[bytearray, int, int], None]) -> bytes:
    """Build a one-member zip with zipfile, then change bytes of its headers.

    ``patch`` gets the archive, the local header's offset and the central header's offset.
    """
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, mode='w', compression=compression) as archive:
        archive.writestr(MEMBER_NAME, FONT_CONTENT)
    patched = bytearray(buffer.getvalue())
    patch(patched, patched.index(LOCAL_HEADER_SIGNATURE), patched.index(CENTRAL_HEADER_SIGNATURE))
    return bytes(patched)


def encrypted_member(archive: bytearray, local: int, central: int) -> None:
    """Set the encrypted flag in both headers (zipfile writes no encryption, but reads the flag)."""
    struct.pack_into('<H', archive, local + LOCAL_FLAGS_OFFSET, ENCRYPTED_FLAG)
    struct.pack_into('<H', archive, central + CENTRAL_FLAGS_OFFSET, ENCRYPTED_FLAG)


def unsupported_compression(archive: bytearray, local: int, central: int) -> None:
    """Name WinZip AES as the member's method in both headers."""
    struct.pack_into('<H', archive, local + LOCAL_METHOD_OFFSET, AES_METHOD)
    struct.pack_into('<H', archive, central + CENTRAL_METHOD_OFFSET, AES_METHOD)


def corrupt_deflate_stream(archive: bytearray, local: int, central: int) -> None:
    """Make the member's first deflate block a reserved type."""
    del central
    name_length, extra_length = struct.unpack_from('<HH', archive, local + LOCAL_NAME_LENGTH_OFFSET)
    archive[local + LOCAL_HEADER_LENGTH + name_length + extra_length] = RESERVED_DEFLATE_BLOCK


def understated_size(archive: bytearray, local: int, central: int) -> None:
    """Make the central directory declare 100 bytes for a member that holds more."""
    del local
    struct.pack_into('<I', archive, central + CENTRAL_UNCOMPRESSED_SIZE_OFFSET, 100)


@pytest.mark.parametrize(
    ('compression', 'patch', 'zipfile_says'),
    [
        (zipfile.ZIP_DEFLATED, encrypted_member, 'encrypted'),
        (zipfile.ZIP_DEFLATED, unsupported_compression, 'compression method is not supported'),
        (zipfile.ZIP_DEFLATED, corrupt_deflate_stream, 'invalid block type'),
        (zipfile.ZIP_STORED, understated_size, 'Bad CRC-32'),
    ],
    ids=['encrypted', 'unsupported-compression', 'corrupt-deflate', 'header-declares-less'],
)
def test_an_unreadable_member_is_a_reason_and_the_next_source_is_tried(
    compression: int, patch: Callable[[bytearray, int, int], None], zipfile_says: str
):
    """Whatever zipfile raises reading the member fails that source, never fetch_file."""
    archive = patched_archive(compression=compression, patch=patch)
    source = zip_source(archive=archive)
    hosts = FontHosts()
    hosts.serve_github_asset(url=url_of(source), content=archive)
    file = font_file(content=FONT_CONTENT, sources=(source, FONTSOURCE))

    result = fetch_one(hosts=hosts, file=file)

    assert isinstance(result, FetchFailure)
    assert len(result.reasons) == 2
    assert MEMBER_NAME in result.reasons[0]
    assert zipfile_says in result.reasons[0]
    assert result.reasons[1] == f'{url_of(FONTSOURCE)}: HTTP 404'


def test_a_member_that_ends_early_is_a_reason(mocker: MockerFixture):
    """The EOFError zipfile raises for a short member fails the source.

    Injected: on this Python zipfile refuses an in-memory member that would read past the central
    directory ("Overlapped entries") before it can run out of bytes, so no archive built here
    reaches its EOFError; a member read from a short file object does.
    """
    archive = zip_archive(members={MEMBER_NAME: FONT_CONTENT})
    source = zip_source(archive=archive)
    hosts = FontHosts()
    hosts.serve_github_asset(url=url_of(source), content=archive)
    file = font_file(content=FONT_CONTENT, sources=(source,))
    mocker.patch.object(zipfile.ZipExtFile, 'read', side_effect=EOFError('ended early'))

    result = fetch_one(hosts=hosts, file=file)

    assert isinstance(result, FetchFailure)
    assert 'EOFError' in result.reasons[0]


def test_a_member_larger_than_the_files_bytes_is_refused_without_reading_it(
    mocker: MockerFixture,
):
    """The member's declared size is checked before its content is decompressed."""
    oversized_member = FONT_CONTENT + bytes(1024 * 1024)
    archive = zip_archive(members={MEMBER_NAME: oversized_member})
    source = zip_source(archive=archive)
    hosts = FontHosts()
    hosts.serve_github_asset(url=url_of(source), content=archive)
    file = font_file(content=FONT_CONTENT, sources=(source,))
    member_reads = mocker.spy(zipfile.ZipFile, 'open')

    result = fetch_one(hosts=hosts, file=file)

    assert isinstance(result, FetchFailure)
    assert str(len(oversized_member)) in result.reasons[0]
    assert str(len(FONT_CONTENT)) in result.reasons[0]
    assert member_reads.call_count == 0


def test_a_missing_member_fails_the_source():
    """An archive without the named member is a reason naming it."""
    archive = zip_archive(members={OTHER_MEMBER_NAME: FONT_CONTENT})
    source = zip_source(archive=archive)
    hosts = FontHosts()
    hosts.serve_github_asset(url=url_of(source), content=archive)
    file = font_file(content=FONT_CONTENT, sources=(source,))

    result = fetch_one(hosts=hosts, file=file)

    assert isinstance(result, FetchFailure)
    assert MEMBER_NAME in result.reasons[0]


def test_a_pinned_asset_that_is_not_a_zip_fails_the_source():
    """Bytes that match the pin but are no archive are a reason, never an exception."""
    not_an_archive = b'not a zip archive at all'
    source = zip_source(archive=not_an_archive)
    hosts = FontHosts()
    hosts.serve_github_asset(url=url_of(source), content=not_an_archive)
    file = font_file(content=FONT_CONTENT, sources=(source,))

    result = fetch_one(hosts=hosts, file=file)

    assert isinstance(result, FetchFailure)
    assert 'zip' in result.reasons[0]


def test_a_redirect_circle_is_abandoned_after_the_redirect_limit():
    """A host redirecting to itself fails its source after MAX_REDIRECTS hops, never forever."""
    hosts = FontHosts()
    hosts.redirect_in_a_circle(url=url_of(GITHUB))
    file = font_file(content=FONT_CONTENT, sources=(GITHUB,))

    result = fetch_one(hosts=hosts, file=file)

    assert isinstance(result, FetchFailure)
    assert 'redirects' in result.reasons[0]
    assert hosts.requested == [url_of(GITHUB)] * (MAX_REDIRECTS + 1)


def test_a_404_then_a_timeout_gives_a_failure_with_both_reasons():
    """Every source failing returns a FetchFailure with one reason per source, in order."""
    hosts = FontHosts()
    hosts.time_out(url=url_of(GITHUB))
    file = font_file(content=FONT_CONTENT, sources=(FONTSOURCE, GITHUB))

    result = fetch_one(hosts=hosts, file=file)

    assert isinstance(result, FetchFailure)
    assert result.font_id == 'test-sans-regular'
    assert result.file == file
    assert len(result.reasons) == 2
    assert url_of(FONTSOURCE) in result.reasons[0]
    assert '404' in result.reasons[0]
    assert url_of(GITHUB) in result.reasons[1]
    assert 'ReadTimeout' in result.reasons[1]


def test_two_zip_members_from_one_asset_download_it_once():
    """Two files read from one release zip, fetched together, ask for the asset once."""
    archive = zip_archive(
        members={MEMBER_NAME: FONT_CONTENT, OTHER_MEMBER_NAME: OTHER_FONT_CONTENT}
    )
    regular_source = zip_source(archive=archive)
    bold_source = zip_source(archive=archive, member=OTHER_MEMBER_NAME)
    hosts = FontHosts()
    hosts.serve_github_asset(url=url_of(regular_source), content=archive)
    regular = font_file(content=FONT_CONTENT, sources=(regular_source,))
    bold = font_file(content=OTHER_FONT_CONTENT, sources=(bold_source,))
    entry = font_entry(regular, bold)
    progress = ProgressRecord()

    async def both(client: FontClient) -> list[FetchedFile | FetchFailure]:
        return list(
            await asyncio.gather(
                fetch_file(entry=entry, file=regular, client=client, progress=progress),
                fetch_file(entry=entry, file=bold, client=client, progress=progress),
            )
        )

    results = run_with_client(hosts=hosts, work=both)

    assert results == [
        FetchedFile(content=FONT_CONTENT, source_index=0),
        FetchedFile(content=OTHER_FONT_CONTENT, source_index=0),
    ]
    assert hosts.requested.count(url_of(regular_source)) == 1
    assert sum(progress.deltas) == len(archive)


def test_a_failed_asset_is_not_asked_again_for_its_next_member():
    """The asset's failure is kept for the session as its content would be."""
    archive = zip_archive(members={MEMBER_NAME: FONT_CONTENT})
    regular_source = zip_source(archive=archive)
    bold_source = zip_source(archive=archive, member=OTHER_MEMBER_NAME)
    hosts = FontHosts()
    regular = font_file(content=FONT_CONTENT, sources=(regular_source,))
    bold = font_file(content=OTHER_FONT_CONTENT, sources=(bold_source,))
    entry = font_entry(regular, bold)

    async def one_after_the_other(client: FontClient) -> list[FetchedFile | FetchFailure]:
        first = await fetch_file(
            entry=entry, file=regular, client=client, progress=ProgressRecord()
        )
        second = await fetch_file(entry=entry, file=bold, client=client, progress=ProgressRecord())
        return [first, second]

    results = run_with_client(hosts=hosts, work=one_after_the_other)

    assert all(isinstance(result, FetchFailure) for result in results)
    assert [result.reasons for result in results if isinstance(result, FetchFailure)] == [
        (f'{url_of(regular_source)}: HTTP 404',),
        (f'{url_of(regular_source)}: HTTP 404',),
    ]
    assert hosts.requested.count(url_of(regular_source)) == 1


def test_progress_deltas_sum_to_the_bytes_received():
    """Each chunk is reported as it arrives, and the deltas add up to the body."""
    hosts = FontHosts(chunk_size=500)
    hosts.serve_jsdelivr(url=url_of(FONTSOURCE), content=FONT_CONTENT)
    file = font_file(content=FONT_CONTENT, sources=(FONTSOURCE,))
    progress = ProgressRecord()

    fetch_one(hosts=hosts, file=file, progress=progress)

    assert len(progress.deltas) == hosts.chunks_served > 1
    assert sum(progress.deltas) == len(FONT_CONTENT)


def test_a_body_longer_than_expected_is_refused_as_soon_as_it_passes_the_size():
    """The download stops at the chunk that passes the pinned size, never reading the rest."""
    hosts = FontHosts(chunk_size=1024)
    oversized = FONT_CONTENT + bytes(1024 * 64)
    hosts.serve_jsdelivr(url=url_of(FONTSOURCE), content=oversized)
    file = font_file(content=FONT_CONTENT, sources=(FONTSOURCE,))
    progress = ProgressRecord()

    result = fetch_one(hosts=hosts, file=file, progress=progress)

    chunks_to_pass_the_size = len(FONT_CONTENT) // 1024 + 1
    assert isinstance(result, FetchFailure)
    assert 'longer' in result.reasons[0]
    assert hosts.chunks_served == chunks_to_pass_the_size
    assert sum(progress.deltas) == chunks_to_pass_the_size * 1024


def test_a_bundled_source_is_skipped_and_counted_in_the_index():
    """A bundled source is never fetched; the remote one after it answers at its own index."""
    hosts = FontHosts()
    hosts.serve_jsdelivr(url=url_of(FONTSOURCE), content=FONT_CONTENT)
    file = font_file(content=FONT_CONTENT, sources=(BUNDLED, FONTSOURCE))

    result = fetch_one(hosts=hosts, file=file)

    assert result == FetchedFile(content=FONT_CONTENT, source_index=1)


def test_a_file_with_only_bundled_sources_fails_with_no_remote_source():
    """Nothing to try is a failure saying so, and nothing is asked."""
    hosts = FontHosts()
    file = font_file(content=FONT_CONTENT, sources=(BUNDLED,))

    result = fetch_one(hosts=hosts, file=file)

    assert result == FetchFailure(
        font_id='test-sans-regular', file=file, reasons=(NO_REMOTE_SOURCE,)
    )
    assert hosts.requested == []


def test_an_attempt_runner_sees_each_source_and_an_abandoned_one_is_a_reason():
    """A caller's runner gets every attempt with its URL; giving one up moves to the next source."""
    hosts = FontHosts()
    hosts.serve_jsdelivr(url=url_of(FONTSOURCE), content=FONT_CONTENT)
    hosts.serve_github_asset(url=url_of(GITHUB), content=FONT_CONTENT)
    file = font_file(content=FONT_CONTENT, sources=(FONTSOURCE, GITHUB))
    attempted: list[str] = []

    async def abandon_the_first(url: str, attempt: Coroutine[object, object, bytes]) -> bytes:
        attempted.append(url)
        if len(attempted) == 1:
            attempt.close()
            raise SourceAbandonedError(reason=f'{url}: given up')
        return await attempt

    result = run_with_client(
        hosts=hosts,
        work=lambda client: fetch_file(
            entry=font_entry(file),
            file=file,
            client=client,
            progress=ProgressRecord(),
            attempt_source=abandon_the_first,
        ),
    )

    assert result == FetchedFile(content=FONT_CONTENT, source_index=1)
    assert attempted == [url_of(FONTSOURCE), url_of(GITHUB)]
    assert hosts.requested[0] != url_of(FONTSOURCE)


def test_a_runner_wraps_a_shared_archive_download_once_not_each_members_wait():
    """Two members of one zip: the runner sees the archive's one download, never a member's wait."""
    archive = zip_archive(
        members={MEMBER_NAME: FONT_CONTENT, OTHER_MEMBER_NAME: OTHER_FONT_CONTENT}
    )
    regular_source = zip_source(archive=archive)
    bold_source = zip_source(archive=archive, member=OTHER_MEMBER_NAME)
    hosts = FontHosts()
    hosts.serve_github_asset(url=url_of(regular_source), content=archive)
    regular = font_file(content=FONT_CONTENT, sources=(regular_source,))
    bold = font_file(content=OTHER_FONT_CONTENT, sources=(bold_source,))
    entry = font_entry(regular, bold)
    attempted: list[str] = []

    async def record(url: str, attempt: Coroutine[object, object, bytes]) -> bytes:
        attempted.append(url)
        return await attempt

    async def both(client: FontClient) -> list[FetchedFile | FetchFailure]:
        return list(
            await asyncio.gather(
                *(
                    fetch_file(
                        entry=entry,
                        file=file,
                        client=client,
                        progress=ProgressRecord(),
                        attempt_source=record,
                    )
                    for file in (regular, bold)
                )
            )
        )

    results = run_with_client(hosts=hosts, work=both)

    assert results == [
        FetchedFile(content=FONT_CONTENT, source_index=0),
        FetchedFile(content=OTHER_FONT_CONTENT, source_index=0),
    ]
    assert attempted == [url_of(regular_source)]


def test_an_abandoned_archive_download_is_the_archives_refusal_for_every_member():
    """The runner gives the shared download up: each member fails with that reason, asked once."""
    archive = zip_archive(
        members={MEMBER_NAME: FONT_CONTENT, OTHER_MEMBER_NAME: OTHER_FONT_CONTENT}
    )
    regular_source = zip_source(archive=archive)
    bold_source = zip_source(archive=archive, member=OTHER_MEMBER_NAME)
    hosts = FontHosts()
    hosts.serve_github_asset(url=url_of(regular_source), content=archive)
    regular = font_file(content=FONT_CONTENT, sources=(regular_source,))
    bold = font_file(content=OTHER_FONT_CONTENT, sources=(bold_source,))
    entry = font_entry(regular, bold)
    attempted: list[str] = []

    def abandon(url: str, attempt: Coroutine[object, object, bytes]) -> Awaitable[bytes]:
        attempted.append(url)
        attempt.close()
        raise SourceAbandonedError(reason=f'{url}: given up')

    async def both(client: FontClient) -> list[FetchedFile | FetchFailure]:
        return list(
            await asyncio.gather(
                *(
                    fetch_file(
                        entry=entry,
                        file=file,
                        client=client,
                        progress=ProgressRecord(),
                        attempt_source=abandon,
                    )
                    for file in (regular, bold)
                )
            )
        )

    results = run_with_client(hosts=hosts, work=both)

    assert [result.reasons for result in results if isinstance(result, FetchFailure)] == [
        (f'{url_of(regular_source)}: given up',),
        (f'{url_of(regular_source)}: given up',),
    ]
    assert attempted == [url_of(regular_source)]
    assert hosts.requested == []


def test_an_abandoned_artifact_attempt_is_its_failure():
    """An artifact's one attempt goes through the runner too; giving it up is the reason."""
    notice = b'Test Sans\nCopyright 2026 The Test Sans Authors\n'
    artifact = license_artifact(content=notice)
    hosts = FontHosts()

    def abandon(url: str, attempt: Coroutine[object, object, bytes]) -> Awaitable[bytes]:
        attempt.close()
        raise SourceAbandonedError(reason=f'{url}: given up')

    result = run_with_client(
        hosts=hosts,
        work=lambda client: fetch_artifact(
            entry=font_entry(),
            artifact=artifact,
            client=client,
            progress=ProgressRecord(),
            attempt_source=abandon,
        ),
    )

    assert result == FetchFailure(
        font_id='test-sans-regular', file=artifact, reasons=(f'{artifact.origin}: given up',)
    )
    assert hosts.requested == []


def license_artifact(*, content: bytes) -> LicenseArtifact:
    """Make a fetched license artifact pinned to these bytes."""
    return LicenseArtifact(
        kind='notice',
        origin='https://github.com/example/test-sans/releases/download/v1.0/NOTICE',
        sha256=sha256_of(content),
        bytes=len(content),
    )


def test_a_fetched_license_artifact_is_downloaded_and_verified():
    """An https artifact comes through the same verified download as a font file."""
    notice = b'Test Sans\nCopyright 2026 The Test Sans Authors\n'
    artifact = license_artifact(content=notice)
    hosts = FontHosts()
    hosts.serve_github_asset(url=artifact.origin, content=notice)

    result = run_with_client(
        hosts=hosts,
        work=lambda client: fetch_artifact(
            entry=font_entry(), artifact=artifact, client=client, progress=ProgressRecord()
        ),
    )

    assert result == FetchedFile(content=notice, source_index=0)


def test_a_license_artifact_with_other_bytes_is_a_failure():
    """An artifact that does not match its pin is a FetchFailure naming the artifact."""
    artifact = license_artifact(content=b'the pinned notice')
    hosts = FontHosts()
    hosts.serve_github_asset(url=artifact.origin, content=b'another notice!!!')

    result = run_with_client(
        hosts=hosts,
        work=lambda client: fetch_artifact(
            entry=font_entry(), artifact=artifact, client=client, progress=ProgressRecord()
        ),
    )

    assert isinstance(result, FetchFailure)
    assert result.file == artifact
    assert 'SHA-256' in result.reasons[0]


def test_a_committed_license_artifact_is_never_fetched():
    """An artifact beside the catalog has nothing to download: asking is a programming error."""
    committed = LicenseArtifact(
        kind='license-text', origin='core/test-sans/OFL.txt', sha256='0' * 64, bytes=10
    )
    hosts = FontHosts()

    with pytest.raises(ValueError, match='committed'):
        run_with_client(
            hosts=hosts,
            work=lambda client: fetch_artifact(
                entry=font_entry(), artifact=committed, client=client, progress=ProgressRecord()
            ),
        )
    assert hosts.requested == []


def test_with_no_transport_and_the_harness_variable_the_client_refuses():
    """A test that would reach the network fails loudly instead."""
    with pytest.raises(FontDownloadsDisabledError, match=FONT_DOWNLOADS_VARIABLE):
        font_client()


def test_with_downloads_allowed_an_uninjected_client_is_made_and_asks_nothing(
    monkeypatch: pytest.MonkeyPatch,
):
    """With the variable unset the real client is made; making it opens no connection."""
    monkeypatch.delenv(FONT_DOWNLOADS_VARIABLE)

    async def make_and_close() -> FontClient:
        async with font_client() as client:
            return client

    client = asyncio.run(make_and_close())

    assert isinstance(client, FontClient)
    assert client.is_closed
    assert client.timeout == httpx2.Timeout(READ_TIMEOUT_SECONDS, connect=CONNECT_TIMEOUT_SECONDS)


# Rule 11: the catalog tool measures a file before any pin exists


def fetch_unpinned_through(*, hosts: FontHosts, url: str, size_limit: int) -> bytes | None:
    """Download a URL with no pin through the doubles."""
    return run_with_client(
        hosts=hosts,
        work=lambda client: fetch_unpinned(client=client, url=url, size_limit=size_limit),
    )


def test_an_unpinned_download_gives_the_hosts_bytes_after_github_redirects():
    """With no pin to compare, the body is what the host sent, redirects followed as for files."""
    hosts = FontHosts()
    hosts.serve_github_asset(url=url_of(GITHUB), content=FONT_CONTENT)

    content = fetch_unpinned_through(hosts=hosts, url=url_of(GITHUB), size_limit=len(FONT_CONTENT))

    assert content == FONT_CONTENT
    assert hosts.requested[1].startswith(f'https://{GITHUB_ASSET_HOST}/')


def test_an_unpinned_download_of_a_file_the_host_lacks_is_none():
    """A 404 means the file is not there (the tool then looks elsewhere), not a failure."""
    assert fetch_unpinned_through(hosts=FontHosts(), url=url_of(FONTSOURCE), size_limit=10) is None
    assert (
        fetch_unpinned_through(
            hosts=FontHosts(),
            url='https://raw.githubusercontent.com/example/test-sans/v1.0/NOTICE',
            size_limit=10,
        )
        is None
    )


def test_an_unpinned_download_longer_than_its_limit_is_refused():
    """The size limit stands in for the pin: a longer body is refused, naming the URL."""
    hosts = FontHosts()
    hosts.serve_jsdelivr(url=url_of(FONTSOURCE), content=FONT_CONTENT)

    with pytest.raises(UnpinnedDownloadError, match='longer than') as raised:
        fetch_unpinned_through(hosts=hosts, url=url_of(FONTSOURCE), size_limit=100)

    assert url_of(FONTSOURCE) in raised.value.reason


@pytest.mark.parametrize(
    ('arrange', 'expected'),
    [
        pytest.param(
            lambda hosts, url: hosts.serve_github_asset(
                url=url, content=FONT_CONTENT, location_form='http'
            ),
            'not an https URL',
            id='http_redirect',
        ),
        pytest.param(lambda hosts, url: hosts.time_out(url=url), 'ReadTimeout', id='timeout'),
        pytest.param(
            lambda hosts, url: hosts.redirect_in_a_circle(url=url), 'redirects', id='circular'
        ),
    ],
)
def test_an_unpinned_download_that_fails_raises_its_reason(
    arrange: Callable[[FontHosts, str], None], expected: str
):
    """A failure other than a missing file raises, the reason naming the URL and the cause."""
    hosts = FontHosts()
    url = url_of(GITHUB)
    arrange(hosts, url)

    with pytest.raises(UnpinnedDownloadError, match=expected) as raised:
        fetch_unpinned_through(hosts=hosts, url=url, size_limit=len(FONT_CONTENT))

    assert url in raised.value.reason
    assert all(response.is_closed for response in hosts.responses)


def test_an_unpinned_download_of_another_status_is_refused():
    """A status other than 200 or 404 (a host error) is a failure, never an absent file."""
    hosts = FontHosts()
    url = 'https://cdn.jsdelivr.net/npm/@fontsource/test-sans@5.0.0/LICENSE'
    hosts.answer_status(url=url, status_code=503)

    with pytest.raises(UnpinnedDownloadError, match='HTTP 503'):
        fetch_unpinned_through(hosts=hosts, url=url, size_limit=10)


# --- the browser: a host must let the page read its answer (Task 17's cross-site rule)

BROWSER = BROWSER_PLATFORM
GITLAB_URL_SOURCE = UrlSource(
    kind='url',
    url='https://gitlab.com/example/test-sans/-/raw/0123456789abcdef0123456789abcdef01234567/'
    'TestSans-Regular.ttf',
)
TEST_ZIP_ARCHIVE = zip_archive(members={MEMBER_NAME: FONT_CONTENT})


def serve_unreadable(*, hosts: FontHosts, source: FontSource) -> None:
    """Serve a source the browser cannot read, so a desktop fetch of it would succeed."""
    if isinstance(source, UrlSource):
        hosts.serve_gitlab_raw(url=source.url, content=FONT_CONTENT)
    elif isinstance(source, GithubZipSource):
        hosts.serve_github_asset(url=url_of(source), content=TEST_ZIP_ARCHIVE)
    else:
        hosts.serve_github_asset(url=url_of(source), content=FONT_CONTENT)


UNREADABLE_IN_THE_BROWSER = pytest.mark.parametrize(
    'source',
    [GITHUB, zip_source(archive=TEST_ZIP_ARCHIVE), GITLAB_URL_SOURCE],
    ids=['github-release', 'github-release-zip', 'gitlab-raw'],
)


@UNREADABLE_IN_THE_BROWSER
def test_in_the_browser_a_source_whose_host_refuses_cross_site_reads_is_skipped(
    monkeypatch: pytest.MonkeyPatch, source: FontSource
):
    """Measured 2026-12-08: the page cannot read it, so it is skipped with why, never asked."""
    monkeypatch.setattr(sys, 'platform', BROWSER)
    hosts = FontHosts()
    serve_unreadable(hosts=hosts, source=source)
    hosts.serve_jsdelivr(url=url_of(FONTSOURCE), content=FONT_CONTENT)
    file = font_file(content=FONT_CONTENT, sources=(source, FONTSOURCE))

    result = fetch_one(hosts=hosts, file=file)

    assert result == FetchedFile(content=FONT_CONTENT, source_index=1)
    assert hosts.requested == [url_of(FONTSOURCE)]


@UNREADABLE_IN_THE_BROWSER
def test_in_the_browser_an_unreadable_only_source_fails_naming_it_and_the_browser(
    monkeypatch: pytest.MonkeyPatch, source: FontSource
):
    """The reason names the URL and that the browser cannot read that host."""
    monkeypatch.setattr(sys, 'platform', BROWSER)
    hosts = FontHosts()
    serve_unreadable(hosts=hosts, source=source)
    file = font_file(content=FONT_CONTENT, sources=(source,))

    result = fetch_one(hosts=hosts, file=file)

    assert isinstance(result, FetchFailure)
    assert hosts.requested == []
    (reason,) = result.reasons
    assert url_of(source) in reason
    assert 'browser' in reason
    assert 'cross-site' in reason


@UNREADABLE_IN_THE_BROWSER
def test_on_the_desktop_the_same_source_is_asked(source: FontSource):
    """The other branch: only the browser skips a host; the desktop has no cross-site rule."""
    hosts = FontHosts()
    serve_unreadable(hosts=hosts, source=source)
    file = font_file(content=FONT_CONTENT, sources=(source,))

    result = fetch_one(hosts=hosts, file=file)

    assert result == FetchedFile(content=FONT_CONTENT, source_index=0)
    assert hosts.requested[0] == url_of(source)


@pytest.mark.parametrize('source', [FONTSOURCE, URL_SOURCE], ids=['jsdelivr', 'github-raw'])
def test_in_the_browser_a_host_that_allows_cross_site_reads_is_asked(
    monkeypatch: pytest.MonkeyPatch, source: FontSource
):
    """Hosts that answer with ``Access-Control-Allow-Origin: *`` (jsDelivr, GitHub raw files)."""
    monkeypatch.setattr(sys, 'platform', BROWSER)
    hosts = FontHosts()
    hosts.serve_jsdelivr(url=url_of(FONTSOURCE), content=FONT_CONTENT)
    hosts.serve_github_raw(url=URL_SOURCE_URL, content=FONT_CONTENT)
    file = font_file(content=FONT_CONTENT, sources=(source,))

    result = fetch_one(hosts=hosts, file=file)

    assert result == FetchedFile(content=FONT_CONTENT, source_index=0)
    assert hosts.requested == [url_of(source)]


def test_in_the_browser_an_artifact_on_an_unreadable_host_is_a_failure_never_asked(
    monkeypatch: pytest.MonkeyPatch,
):
    """A fetched license artifact follows the same rule as a font file."""
    monkeypatch.setattr(sys, 'platform', BROWSER)
    notice = b'Test Sans\nCopyright 2026 The Test Sans Authors\n'
    artifact = license_artifact(content=notice)
    hosts = FontHosts()
    hosts.serve_github_asset(url=artifact.origin, content=notice)

    result = run_with_client(
        hosts=hosts,
        work=lambda client: fetch_artifact(
            entry=font_entry(), artifact=artifact, client=client, progress=ProgressRecord()
        ),
    )

    assert isinstance(result, FetchFailure)
    assert hosts.requested == []
    assert 'browser' in result.reasons[0]


def test_every_host_the_browser_skips_names_why():
    """The table is the measured answers: each host has a reason a player can read."""
    assert set(BROWSER_UNREADABLE_HOSTS) == {'github.com', 'gitlab.com'}
    assert all('cross-site' in reason for reason in BROWSER_UNREADABLE_HOSTS.values())
