"""Which font hosts a browser page can read, as measured (``fetch.py`` rule 12).

plans/2026-12-06-font-library-3-fetcher-and-cache-tools.md, Task 17. A page reads another site's
answer only when that answer, and each redirect's, carries ``Access-Control-Allow-Origin``
(cross-origin resource sharing). Each host a catalog downloads from was measured in Chrome on
2026-12-08 (a page's ``fetch()``, then the headers by hand); the table is in the plan's Task 17.
Rules:

1. ``BROWSER_READABLE_HOSTS`` allow any page; ``BROWSER_UNREADABLE_HOSTS`` do not, with the
   reason. A catalog host in neither has not been measured (a repository test fails on one).
2. In the browser the fetcher skips a source on an unreadable host, never asking it
   (``fetch.py`` rule 12), and the browser's prompt names a face that has nothing readable as one
   that cannot be downloaded there, leaving it out of the sizes it states
   (``face_unreadable_in_the_browser``). This module imports no download client, so the prompt
   can ask it before a session exists.
3. A file's planned download is the first remote source this platform can read
   (``planned_file_download``): in the browser one on an unreadable host is passed over, as the
   fetcher passes it over; on the desktop every remote source is readable. Its key, size and
   host are what the prompt states (``loader.planned_download_bytes``, ``loader.face_site``)
   and what the session's progress total counts, so the three never disagree.
"""

from __future__ import annotations

import urllib.parse
from types import MappingProxyType
from typing import TYPE_CHECKING, Final

from pydantic import BaseModel, ConfigDict

from glitchygames import browser_platform
from glitchygames.fonts.catalog import BundledSource, GithubZipSource, download_bytes, download_url

if TYPE_CHECKING:
    from collections.abc import Mapping

    from glitchygames.fonts.resolver import FontRequest

# Rule 1: measured in Chrome, 2026-12-08: each answers with Access-Control-Allow-Origin: *
BROWSER_READABLE_HOSTS: Final[frozenset[str]] = frozenset({
    'cdn.jsdelivr.net',
    'raw.githubusercontent.com',
})
# Rule 1: measured in Chrome, 2026-12-08: a page's fetch() fails with "Failed to fetch"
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


def url_host(*, url: str) -> str:
    """Name a URL's host.

    Returns:
        The host name, or an empty string for a URL without one.
    """
    return urllib.parse.urlsplit(url).hostname or ''


def unreadable_host_reason(*, url: str) -> str | None:
    """Say why a page cannot read this URL, or None when its host is not known to refuse.

    Returns:
        The host's reason from ``BROWSER_UNREADABLE_HOSTS``, or None.
    """
    return BROWSER_UNREADABLE_HOSTS.get(url_host(url=url))


def face_unreadable_in_the_browser(*, request: FontRequest) -> str | None:
    """Say why a page cannot download this face, or None when it can (rule 2).

    A face cannot be downloaded when every remote source of its file is on an unreadable host,
    or when a license artifact it must fetch is (the fetcher fails the face then).

    Returns:
        The first such host's reason, or None.
    """
    file = request.file
    remote_urls = [
        download_url(source=source, file_format=file.format)
        for source in file.sources
        if not isinstance(source, BundledSource)
    ]
    file_reasons = [unreadable_host_reason(url=url) for url in remote_urls]
    if remote_urls and all(reason is not None for reason in file_reasons):
        return file_reasons[0]
    for artifact in request.entry.required_artifacts:
        if artifact.is_fetched:
            reason = unreadable_host_reason(url=artifact.origin)
            if reason is not None:
                return reason
    return None


class PlannedFileDownload(BaseModel):
    """What fetching a file transfers, from the first source this platform can read (rule 3).

    Attributes:
        key: What makes two downloads one: a release zip by its URL and hash (several faces may
            need it), a plain file by its hash.
        byte_count: The bytes it transfers (a release zip's whole size).
        host: The host it comes from.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    key: tuple[str, ...]
    byte_count: int
    host: str


def planned_file_download(*, request: FontRequest) -> PlannedFileDownload | None:
    """Plan a request's file download: its first remote source this platform can read (rule 3).

    The platform is read at each call (``browser_platform.in_browser``).

    Returns:
        The planned download, or None when the file has no remote source, or in the browser none
            a page can read.
    """
    file = request.file
    in_browser = browser_platform.in_browser()
    for source in file.sources:
        if isinstance(source, BundledSource):
            continue
        url = download_url(source=source, file_format=file.format)
        if in_browser and unreadable_host_reason(url=url) is not None:
            continue
        key = (
            ('asset', url, source.asset_sha256)
            if isinstance(source, GithubZipSource)
            else ('file', file.sha256)
        )
        return PlannedFileDownload(
            key=key, byte_count=download_bytes(source=source, file=file), host=url_host(url=url)
        )
    return None


__all__ = [
    'BROWSER_READABLE_HOSTS',
    'BROWSER_UNREADABLE_HOSTS',
    'PlannedFileDownload',
    'face_unreadable_in_the_browser',
    'planned_file_download',
    'unreadable_host_reason',
    'url_host',
]
