"""Downloading a catalog font file or a fetched license artifact, kept only when verified.

The only code in the engine that opens a network connection for fonts. The rules:

1. One client maker: ``font_client`` makes every ``FontClient`` (an ``httpx2.AsyncClient``),
   with httpx2's own timeouts (``CONNECT_TIMEOUT_SECONDS``, ``READ_TIMEOUT_SECONDS``) on each
   source's requests. Redirects (GitHub's release downloads) are followed here, one hop at a time
   up to ``MAX_REDIRECTS``, and every URL, each redirect target included, must be ``https``
   before it is requested: anything else fails that source without asking it. (httpx2's own
   redirect following would request the target before any check could refuse it.) In the
   browser httpx2 sends through the page's fetch (``httpx2-jsfetch``), which follows redirects
   itself, so this loop sees none there; the rule still holds, because the page is served over
   https and a browser never lets an https page fetch an http URL (mixed content is blocked),
   redirect hops included.
2. An injected transport is never the network. With no transport, ``font_client`` asks
   ``GLITCHYGAMES_FONT_DOWNLOADS`` only (``reason_the_variable_forbids_font_downloads``) and raises
   ``FontDownloadsDisabledError`` when it is ``never``, as the test harness sets it, so a test
   that would reach the network fails loudly. The full gate (replay, ``--headless``, the
   ``font-downloads`` flag) is the caller's to ask, because ``font-cache-fill`` downloads even
   with ``--no-font-downloads`` (the owner's decision 7).
3. ``fetch_file`` tries a catalog file's sources in their order, skipping ``bundled`` ones;
   ``fetch_artifact`` fetches a license artifact whose origin is an https URL (a committed
   artifact is never fetched; asking is a ``ValueError``). Both download through one path.
4. A body is streamed: ``progress(bytes_received_delta)`` is called for each chunk as it
   arrives, and a body longer than the expected size is refused at the chunk that passes it.
5. Bytes are kept only when they match the pinned SHA-256 and size
   (``font_cache.content_matches``, the one comparison for downloaded and on-disk bytes).
6. A ``github-zip`` source downloads the release archive (``asset_bytes`` counted in progress),
   checks it against ``asset_sha256`` before opening it (a swapped archive is never unzipped),
   finds the member by its exact name (never extracted to a path), refuses a member whose
   declared size passes the file's ``bytes`` before reading it, reads at most ``bytes`` of it
   (zipfile itself stops at the declared size and fails the CRC on a longer body), and checks
   the member against the file's SHA-256. Whatever zipfile raises for an archive or member it
   cannot read (``UNREADABLE_ZIP_ERRORS``) is that source's reason.
7. A source that fails (an HTTP status other than 200, a transport error or timeout, a non-https
   redirect, a wrong size or hash, a swapped archive, a missing or oversized member, an archive
   or member zipfile cannot read) adds one reason, naming its URL, and the next source is tried. All
   failing returns a ``FetchFailure``; a source failure never raises. ``FetchedFile`` and
   ``FetchFailure`` live in ``fetch_results``, which imports no httpx2, so the font loader can
   name them on a browser's start path without loading the client.
8. One asset is downloaded once per client: the client keeps each archive it fetched (or the
   reason it could not) in memory for its life, and a second member of the same archive, even
   fetched at the same time, waits for and reuses it. Nothing is kept at module level.
9. Nothing here writes to disk: storing verified bytes under ``font_cache_root`` is the cache's
   job (``font_cache``).
10. A caller may run each download (a plain source's file, a release archive, an artifact's
    origin) through its own runner, ``attempt_source``: it is given the URL and the download's
    coroutine and returns its verified bytes. The download session gives each download a total
    deadline this way, since httpx2's timeouts are per operation (``glitchygames.fonts.session``).
    A release archive shared by several members is one download, run through the runner once by
    whichever member asks first (rule 8): a member waiting for it is never inside the runner, so
    it never spends a deadline on the wait, and reading a member from the archive is not a
    download. A runner that gives a download up raises ``SourceAbandonedError`` with its reason,
    which counts as that source's failure (rule 7); for an archive it is the archive's kept
    refusal, so a waiting member fails with it and never downloads the archive again. With no
    runner, each download is simply awaited.
11. The catalog tool measures a file before any pin exists (``scripts/font_catalog.py``), so
    ``fetch_unpinned`` downloads a URL with no hash to compare: rules 1, 2 and 4 hold (https
    only, each redirect checked, the body capped at ``size_limit``), a 404 answers None (the
    file is not there, and the tool looks elsewhere), and any other failure raises
    ``UnpinnedDownloadError`` naming the URL. Nothing the engine draws with comes through it: a
    game's downloads are pinned files and artifacts only (rules 3 and 5).
12. In the browser a host must also let the page read its answer (cross-origin resource
    sharing: the answer, and each redirect's, carries ``Access-Control-Allow-Origin``). A host
    that does not (``BROWSER_UNREADABLE_HOSTS``, measured in Chrome 2026-12-08: GitHub's release
    downloads on github.com, GitLab's raw files) fails that source there at once, its reason
    naming the URL and why, never asking it, and the next source is tried; the desktop has no
    such rule and asks it. jsDelivr (Fontsource) and raw.githubusercontent.com allow any page.
    The platform is read at each use (``sys.platform == 'emscripten'``).
"""

from __future__ import annotations

import asyncio
import contextlib
import io
import sys
import urllib.parse
import zipfile
import zlib
from http import HTTPStatus
from types import MappingProxyType
from typing import TYPE_CHECKING, Final

import httpx2

from glitchygames.fonts.catalog import (
    BundledSource,
    FontFile,
    GithubZipSource,
    LicenseArtifact,
    download_url,
)
from glitchygames.fonts.downloads import (
    FontDownloadsDisabledError,
    reason_the_variable_forbids_font_downloads,
)
from glitchygames.fonts.fetch_results import FetchedFile, FetchFailure
from glitchygames.fonts.font_cache import content_matches

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Coroutine, Mapping

    from glitchygames.fonts.catalog import FontEntry, FontSource

# Rule 1: httpx2's timeouts for each source's request, and how many redirects are followed
# (a GitHub release download takes one)
CONNECT_TIMEOUT_SECONDS: Final[float] = 10.0
READ_TIMEOUT_SECONDS: Final[float] = 30.0
MAX_REDIRECTS: Final[int] = 5
HTTPS_SCHEME: Final[str] = 'https'
# Rule 6: what zipfile raises for an archive or member it cannot read: a corrupt archive or a
# CRC mismatch (BadZipFile), an encrypted member (RuntimeError), a compression method it lacks
# (NotImplementedError), a corrupt deflate stream (zlib.error), a member that ends early (EOFError)
UNREADABLE_ZIP_ERRORS: Final[tuple[type[Exception], ...]] = (
    zipfile.BadZipFile,
    RuntimeError,
    NotImplementedError,
    zlib.error,
    EOFError,
)
# Rule 3: the one reason of a file that has nothing but bundled sources
NO_REMOTE_SOURCE: Final[str] = 'no remote source'
# Rule 12: the hosts a browser page cannot read, and why (measured in Chrome, 2026-12-08)
BROWSER_PLATFORM: Final[str] = 'emscripten'
BROWSER_UNREADABLE_HOSTS: Final[Mapping[str, str]] = MappingProxyType({
    'github.com': (
        "GitHub's release downloads allow no cross-site reads (their redirect carries no "
        'Access-Control-Allow-Origin), so a browser page cannot read them'
    ),
    'gitlab.com': (
        "GitLab's raw files allow no cross-site reads (no Access-Control-Allow-Origin), so a "
        'browser page cannot read them'
    ),
})

type ProgressCallback = Callable[[int], None]
# Rule 10: given the URL and one source attempt's coroutine, returns the attempt's bytes
type SourceAttempt = Callable[[str, Coroutine[object, object, bytes]], Awaitable[bytes]]


class _SourceFailedError(Exception):
    """One source could not give verified bytes (rule 7)."""

    def __init__(self, *, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class SourceAbandonedError(_SourceFailedError):
    """A caller's runner gave a download up (rule 10); the reason names the URL."""


class UnpinnedDownloadError(Exception):
    """An unpinned download failed other than by the file being absent (rule 11)."""

    def __init__(self, *, reason: str) -> None:
        """Keep the reason, which names the URL.

        Args:
            reason: Why the download failed.
        """
        super().__init__(reason)
        self.reason = reason


def _refuse_what_the_browser_cannot_read(*, url: str) -> None:
    """Fail a source the page cannot read, in the browser only, before asking it (rule 12).

    Raises:
        _SourceFailedError: In the browser, for a host in ``BROWSER_UNREADABLE_HOSTS``.
    """
    if sys.platform != BROWSER_PLATFORM:
        return
    reason = BROWSER_UNREADABLE_HOSTS.get(urllib.parse.urlsplit(url).hostname or '')
    if reason is not None:
        raise _SourceFailedError(reason=f'{url}: skipped in the browser: {reason}')


async def _attempt_directly(url: str, attempt: Coroutine[object, object, bytes]) -> bytes:
    """Await a download with no runner of the caller's (rule 10).

    Returns:
        bytes: The download's verified bytes.
    """
    del url
    return await attempt


class FontClient(httpx2.AsyncClient):
    """The font fetcher's client: httpx2's, plus the archives this session downloaded (rule 8).

    Attributes:
        asset_contents: Each verified archive's bytes, by (URL, pinned SHA-256).
        asset_refusals: Why an archive could not be had, by (URL, pinned SHA-256).
        asset_locks: One lock per archive, so members fetched together download it once.
    """

    def __init__(self, *, transport: httpx2.AsyncBaseTransport | None) -> None:
        """Make the client with the font rules (rule 1).

        Args:
            transport: An injected transport, or None for the network.
        """
        super().__init__(
            transport=transport,
            follow_redirects=False,
            timeout=httpx2.Timeout(READ_TIMEOUT_SECONDS, connect=CONNECT_TIMEOUT_SECONDS),
        )
        self.asset_contents: dict[tuple[str, str], bytes] = {}
        self.asset_refusals: dict[tuple[str, str], str] = {}
        self.asset_locks: dict[tuple[str, str], asyncio.Lock] = {}


def font_client(*, transport: httpx2.AsyncBaseTransport | None = None) -> FontClient:
    """Make the client every font download uses (rules 1 and 2).

    Args:
        transport: An injected transport (a test's host doubles), or None for the network.

    Returns:
        FontClient: The client; use it as an async context manager so it is closed.

    Raises:
        FontDownloadsDisabledError: If no transport is given and ``GLITCHYGAMES_FONT_DOWNLOADS``
            is ``never``.
    """
    if transport is None:
        reason = reason_the_variable_forbids_font_downloads()
        if reason is not None:
            message = f'no font download may reach the network: {reason}'
            raise FontDownloadsDisabledError(message)
    return FontClient(transport=transport)


async def _response_after_https_redirects(*, client: FontClient, url: str) -> httpx2.Response:
    """Request a URL, following redirects only to https URLs, each checked before it is asked.

    Returns:
        httpx2.Response: The first answer that is not a redirect, its body not yet read.

    Raises:
        _SourceFailedError: If a URL is not https or the redirects pass ``MAX_REDIRECTS``.
    """
    request = client.build_request('GET', url)
    for _hop in range(MAX_REDIRECTS + 1):
        if request.url.scheme != HTTPS_SCHEME:
            raise _SourceFailedError(reason=f'{url}: refused {request.url}: not an https URL')
        response = await client.send(request, stream=True)
        if response.next_request is None:
            return response
        await response.aclose()
        request = response.next_request
    raise _SourceFailedError(reason=f'{url}: more than {MAX_REDIRECTS} redirects')


async def _streamed_body(
    *, response: httpx2.Response, url: str, size: int, progress: ProgressCallback
) -> bytes:
    """Read a response's body chunk by chunk, refusing it once it passes the size (rule 4).

    Returns:
        bytes: The body, at most ``size`` bytes.

    Raises:
        _SourceFailedError: If the status is not 200 or the body is longer than ``size``.
    """
    if response.status_code != HTTPStatus.OK:
        raise _SourceFailedError(reason=f'{url}: HTTP {response.status_code}')
    received = bytearray()
    async with contextlib.aclosing(response.aiter_bytes()) as chunks:
        async for chunk in chunks:
            received.extend(chunk)
            progress(len(chunk))
            if len(received) > size:
                raise _SourceFailedError(
                    reason=f'{url}: body is longer than the expected {size} bytes'
                )
    return bytes(received)


async def _received_body(
    *, client: FontClient, url: str, size: int, progress: ProgressCallback
) -> bytes:
    """Request a URL and read its body, closing the response whatever happens (rules 1 and 4).

    Returns:
        bytes: The body, at most ``size`` bytes.
    """
    response = await _response_after_https_redirects(client=client, url=url)
    try:
        return await _streamed_body(response=response, url=url, size=size, progress=progress)
    finally:
        await response.aclose()


async def _download_verified(
    *, client: FontClient, url: str, size: int, sha256: str, progress: ProgressCallback
) -> bytes:
    """Download one URL's body and keep it only when it matches its pin (rules 1, 4, 5 and 7).

    Returns:
        bytes: The verified body.

    Raises:
        _SourceFailedError: If the source fails in any way.
    """
    try:
        content = await _received_body(client=client, url=url, size=size, progress=progress)
    except httpx2.HTTPError as error:
        raise _SourceFailedError(reason=f'{url}: {type(error).__name__}: {error}') from error
    if not content_matches(content=content, sha256=sha256, size=size):
        reason = (
            f'{url}: {len(content)} bytes that do not match the pinned SHA-256 and size '
            f'({size} bytes)'
        )
        raise _SourceFailedError(reason=reason)
    return content


async def _asset_content(
    *,
    client: FontClient,
    source: GithubZipSource,
    url: str,
    progress: ProgressCallback,
    attempt_source: SourceAttempt,
) -> bytes:
    """Give a release archive's verified bytes, downloading it once per client (rules 8, 10).

    Returns:
        bytes: The archive.

    Raises:
        _SourceFailedError: If the archive cannot be had, now or when it was first asked for.
    """
    key = (url, source.asset_sha256)
    lock = client.asset_locks.get(key)
    if lock is None:
        lock = client.asset_locks[key] = asyncio.Lock()
    async with lock:
        if key not in client.asset_contents and key not in client.asset_refusals:
            try:
                client.asset_contents[key] = await attempt_source(
                    url,
                    _download_verified(
                        client=client,
                        url=url,
                        size=source.asset_bytes,
                        sha256=source.asset_sha256,
                        progress=progress,
                    ),
                )
            except _SourceFailedError as error:
                client.asset_refusals[key] = error.reason
        if key in client.asset_refusals:
            raise _SourceFailedError(reason=client.asset_refusals[key])
        return client.asset_contents[key]


def _read_member(
    *, opened_archive: zipfile.ZipFile, source: GithubZipSource, file: FontFile, url: str
) -> bytes:
    """Read a member by its exact name, refusing it by its declared size first (rule 6).

    Returns:
        bytes: At most the file's ``bytes`` of the member.

    Raises:
        _SourceFailedError: If the member is missing or declares more than the file's bytes.
    """
    try:
        member = opened_archive.getinfo(source.member)
    except KeyError:
        reason = f'{url}: the archive has no member {source.member!r}'
        raise _SourceFailedError(reason=reason) from None
    if member.file_size > file.bytes:
        reason = (
            f'{url}: member {source.member!r} is {member.file_size} bytes, more than '
            f"the file's {file.bytes}"
        )
        raise _SourceFailedError(reason=reason)
    with opened_archive.open(member) as member_file:
        return member_file.read(file.bytes)


def _member_content(*, archive: bytes, source: GithubZipSource, file: FontFile, url: str) -> bytes:
    """Read one member of a verified archive, capped and checked (rule 6).

    Returns:
        bytes: The member's verified bytes.

    Raises:
        _SourceFailedError: If the member is missing, too large, unreadable or does not match.
    """
    try:
        with zipfile.ZipFile(io.BytesIO(archive)) as opened_archive:
            content = _read_member(opened_archive=opened_archive, source=source, file=file, url=url)
    except UNREADABLE_ZIP_ERRORS as error:
        reason = (
            f'{url}: zip archive or its member {source.member!r} could not be read '
            f'({type(error).__name__}: {error})'
        )
        raise _SourceFailedError(reason=reason) from error
    if not content_matches(content=content, sha256=file.sha256, size=file.bytes):
        reason = f'{url}: member {source.member!r} does not match the pinned SHA-256 and size'
        raise _SourceFailedError(reason=reason)
    return content


async def _source_content(
    *,
    client: FontClient,
    source: FontSource,
    file: FontFile,
    progress: ProgressCallback,
    attempt_source: SourceAttempt,
) -> bytes:
    """Get a file's verified bytes from one remote source (rules 4-8, 10).

    A failing source raises its ``_SourceFailedError`` from the helper that found the failure.

    Returns:
        bytes: The verified bytes.
    """
    url = download_url(source=source, file_format=file.format)
    _refuse_what_the_browser_cannot_read(url=url)
    if isinstance(source, GithubZipSource):
        archive = await _asset_content(
            client=client, source=source, url=url, progress=progress, attempt_source=attempt_source
        )
        return _member_content(archive=archive, source=source, file=file, url=url)
    return await attempt_source(
        url,
        _download_verified(
            client=client, url=url, size=file.bytes, sha256=file.sha256, progress=progress
        ),
    )


async def fetch_file(
    *,
    entry: FontEntry,
    file: FontFile,
    client: FontClient,
    progress: ProgressCallback,
    attempt_source: SourceAttempt = _attempt_directly,
) -> FetchedFile | FetchFailure:
    """Download a catalog file from the first source that gives its pinned bytes (rules 3-8, 10).

    Args:
        entry: The face the file belongs to.
        file: The catalog file.
        client: The session's client (``font_client``).
        progress: Called with each chunk's byte count as it arrives.
        attempt_source: Runs each download (rule 10); by default it is just awaited.

    Returns:
        FetchedFile | FetchFailure: The verified bytes and their source, or every reason.
    """
    reasons: list[str] = []
    for source_index, source in enumerate(file.sources):
        if isinstance(source, BundledSource):
            continue
        try:
            content = await _source_content(
                client=client,
                source=source,
                file=file,
                progress=progress,
                attempt_source=attempt_source,
            )
        except _SourceFailedError as error:
            reasons.append(error.reason)
            continue
        return FetchedFile(content=content, source_index=source_index)
    return FetchFailure(font_id=entry.id, file=file, reasons=tuple(reasons) or (NO_REMOTE_SOURCE,))


async def fetch_artifact(
    *,
    entry: FontEntry,
    artifact: LicenseArtifact,
    client: FontClient,
    progress: ProgressCallback,
    attempt_source: SourceAttempt = _attempt_directly,
) -> FetchedFile | FetchFailure:
    """Download a fetched license artifact and keep it only when verified (rules 3-5, 7, 10).

    Args:
        entry: The face the artifact belongs to.
        artifact: The artifact; its origin must be an https URL.
        client: The session's client (``font_client``).
        progress: Called with each chunk's byte count as it arrives.
        attempt_source: Runs the download (rule 10); by default it is just awaited.

    Returns:
        FetchedFile | FetchFailure: The verified bytes, or the reason.

    Raises:
        ValueError: If the artifact is committed beside the catalog, which is never fetched.
    """
    if not artifact.is_fetched:
        message = f'artifact {artifact.origin!r} is committed beside the catalog, never fetched'
        raise ValueError(message)
    try:
        _refuse_what_the_browser_cannot_read(url=artifact.origin)
        content = await attempt_source(
            artifact.origin,
            _download_verified(
                client=client,
                url=artifact.origin,
                size=artifact.bytes,
                sha256=artifact.sha256,
                progress=progress,
            ),
        )
    except _SourceFailedError as error:
        return FetchFailure(font_id=entry.id, file=artifact, reasons=(error.reason,))
    return FetchedFile(content=content, source_index=0)


def _ignore_progress(bytes_received_delta: int) -> None:
    """Report no progress: an unpinned download is the catalog tool's, which shows none."""
    del bytes_received_delta


async def _unpinned_body(*, client: FontClient, url: str, size_limit: int) -> bytes | None:
    """Request a URL and read its body, or None for a 404, closing the response (rule 11).

    Returns:
        bytes | None: The body, at most ``size_limit`` bytes, or None when the host has no file.
    """
    response = await _response_after_https_redirects(client=client, url=url)
    try:
        if response.status_code == HTTPStatus.NOT_FOUND:
            return None
        return await _streamed_body(
            response=response, url=url, size=size_limit, progress=_ignore_progress
        )
    finally:
        await response.aclose()


async def fetch_unpinned(*, client: FontClient, url: str, size_limit: int) -> bytes | None:
    """Download a URL whose bytes are not pinned yet, for the catalog tool to measure (rule 11).

    Args:
        client: A font client (``font_client``).
        url: The https URL.
        size_limit: The most bytes the body may hold; a longer body is refused.

    Returns:
        bytes | None: The body, or None when the host answers 404 (no such file).

    Raises:
        UnpinnedDownloadError: If the download fails any other way (another status, a transport
            error or timeout, a non-https redirect, too many redirects, a body over the limit).
    """
    try:
        return await _unpinned_body(client=client, url=url, size_limit=size_limit)
    except httpx2.HTTPError as error:
        raise UnpinnedDownloadError(reason=f'{url}: {type(error).__name__}: {error}') from error
    except _SourceFailedError as error:
        raise UnpinnedDownloadError(reason=error.reason) from error
