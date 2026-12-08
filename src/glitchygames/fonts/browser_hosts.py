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
"""

from __future__ import annotations

import urllib.parse
from types import MappingProxyType
from typing import TYPE_CHECKING, Final

from glitchygames.fonts.catalog import BundledSource, download_url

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


__all__ = [
    'BROWSER_READABLE_HOSTS',
    'BROWSER_UNREADABLE_HOSTS',
    'face_unreadable_in_the_browser',
    'unreadable_host_reason',
    'url_host',
]
