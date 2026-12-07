"""Support module: doubles of the hosts fonts are downloaded from, as an ``httpx2.MockTransport``.

Each double answers as the real host is documented to, whatever the fetcher would like to see:

- jsDelivr (``cdn.jsdelivr.net``, Fontsource's files): 200 with the file's bytes, 404 for a path
  it does not have.
- A GitHub release download (``github.com/<owner>/<name>/releases/download/<tag>/<asset>``):
  302 with a ``Location`` on ``objects.githubusercontent.com``, which answers 200 with the asset's
  bytes; 404 for an asset the release does not have.
- Any other host does not resolve: the transport raises ``httpx2.ConnectError``.
- A misconfigured release (``redirect_in_a_circle``): every request for its URL answers 302 back
  to the same URL, as a host whose redirect rule points at itself does.

A test fills the table (``serve_jsdelivr``, ``serve_github_asset``), may make a URL time out
(the transport raises ``httpx2.ReadTimeout``, as httpx2 does when a host stops answering), and
reads back every URL asked (``requested``) and every body chunk handed out (``chunks_served``).
Bodies are streamed in ``chunk_size`` pieces, as a network delivers them. This module is not a
test file: pytest collects only ``test_*.py``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

import httpx2

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

JSDELIVR_HOST: Final[str] = 'cdn.jsdelivr.net'
GITHUB_HOST: Final[str] = 'github.com'
GITHUB_ASSET_HOST: Final[str] = 'objects.githubusercontent.com'
RELEASE_DOWNLOAD_PATH: Final[str] = '/releases/download/'
ASSET_PATH_PREFIX: Final[str] = '/github-production-release-asset/'
DEFAULT_CHUNK_SIZE: Final[int] = 1024


class FontHosts:
    """The jsDelivr and GitHub doubles behind one transport, answering from a table."""

    def __init__(self, *, chunk_size: int = DEFAULT_CHUNK_SIZE) -> None:
        """Start with no files served, no timeouts and nothing asked.

        Args:
            chunk_size: How many bytes each streamed body chunk holds.
        """
        self.chunk_size = chunk_size
        self.jsdelivr_files: dict[str, bytes] = {}
        self.github_assets: dict[str, bytes] = {}
        self.redirect_schemes: dict[str, str] = {}
        self.timing_out: set[str] = set()
        self.circular_redirects: set[str] = set()
        self.requested: list[str] = []
        self.chunks_served = 0

    def serve_jsdelivr(self, *, url: str, content: bytes) -> None:
        """Make jsDelivr answer 200 with these bytes at this URL.

        Args:
            url: The full ``https://cdn.jsdelivr.net/...`` URL.
            content: The file's bytes.
        """
        self.jsdelivr_files[url] = content

    def serve_github_asset(
        self, *, url: str, content: bytes, redirect_scheme: str = 'https'
    ) -> None:
        """Make a GitHub release download redirect to its asset host, which serves these bytes.

        Args:
            url: The full ``https://github.com/.../releases/download/...`` URL.
            content: The asset's bytes.
            redirect_scheme: The scheme of the redirect's ``Location`` (GitHub's is https; a
                test gives ``'http'`` to stand for a downgraded redirect).
        """
        self.github_assets[url] = content
        self.redirect_schemes[url] = redirect_scheme

    def redirect_in_a_circle(self, *, url: str) -> None:
        """Make this URL answer 302 back to itself, forever.

        Args:
            url: The misconfigured URL.
        """
        self.circular_redirects.add(url)

    def time_out(self, *, url: str) -> None:
        """Make a request for this URL time out.

        Args:
            url: The URL whose host stops answering.
        """
        self.timing_out.add(url)

    def transport(self) -> httpx2.MockTransport:
        """Give the transport a font client is made with.

        Returns:
            httpx2.MockTransport: A transport answering from this table.
        """
        return httpx2.MockTransport(self.handle)

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        """Answer one request as the host it is addressed to would.

        Args:
            request: The request.

        Returns:
            httpx2.Response: The host's answer.

        Raises:
            httpx2.ReadTimeout: If the test made this URL time out.
            httpx2.ConnectError: If the host is neither double.
        """
        url = str(request.url)
        self.requested.append(url)
        if url in self.timing_out:
            message = f'timed out reading from {request.url.host}'
            raise httpx2.ReadTimeout(message, request=request)
        if url in self.circular_redirects:
            return httpx2.Response(status_code=302, headers={'Location': url})
        host = request.url.host
        if host == JSDELIVR_HOST:
            return self._jsdelivr(url=url)
        if host == GITHUB_HOST and RELEASE_DOWNLOAD_PATH in request.url.path:
            return self._github_release_download(url=url)
        if host == GITHUB_ASSET_HOST and request.url.path.startswith(ASSET_PATH_PREFIX):
            return self._github_asset(path=request.url.path)
        message = f'{host} does not resolve'
        raise httpx2.ConnectError(message, request=request)

    def _jsdelivr(self, *, url: str) -> httpx2.Response:
        content = self.jsdelivr_files.get(url)
        if content is None:
            return httpx2.Response(status_code=404, text="Couldn't find the requested file.")
        return self._streamed_ok(content=content)

    def _github_release_download(self, *, url: str) -> httpx2.Response:
        if url not in self.github_assets:
            return httpx2.Response(status_code=404, text='Not Found')
        asset_number = list(self.github_assets).index(url)
        location = (
            f'{self.redirect_schemes[url]}://{GITHUB_ASSET_HOST}{ASSET_PATH_PREFIX}{asset_number}'
        )
        return httpx2.Response(status_code=302, headers={'Location': location})

    def _github_asset(self, *, path: str) -> httpx2.Response:
        asset_number = int(path.removeprefix(ASSET_PATH_PREFIX))
        content = list(self.github_assets.values())[asset_number]
        return self._streamed_ok(content=content)

    def _streamed_ok(self, *, content: bytes) -> httpx2.Response:
        return httpx2.Response(status_code=200, content=self._chunks(content=content))

    async def _chunks(self, *, content: bytes) -> AsyncIterator[bytes]:
        for start in range(0, len(content), self.chunk_size):
            self.chunks_served += 1
            yield content[start : start + self.chunk_size]
