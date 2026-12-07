"""Support module: doubles of the hosts fonts are downloaded from, as an ``httpx2.MockTransport``.

Each double answers as the real host is documented to, whatever the fetcher would like to see:

- jsDelivr (``cdn.jsdelivr.net``, Fontsource's files): 200 with the file's bytes, 404 for a path
  it does not have.
- A GitHub release download (``github.com/<owner>/<name>/releases/download/<tag>/<asset>``):
  302 with a ``Location`` on ``objects.githubusercontent.com``, which answers 200 with the asset's
  bytes; 404 for an asset the release does not have.
- Any other host does not resolve: the transport raises ``httpx2.ConnectError``.
- RFC 9110 lets a ``Location`` be relative: ``location_form='relative'`` answers
  ``/github-production-release-asset/<n>``, which resolves on ``github.com`` and is served there.
- A connection that drops or stalls in the middle of a body (``fail_mid_body``): the first chunk
  arrives, then the transport raises the given httpx2 error (``RemoteProtocolError`` is what
  httpx2 raises when a peer closes before the whole body, ``ReadTimeout`` when it stops sending).
- A misconfigured release (``redirect_in_a_circle``): every request for its URL answers 302 back
  to the same URL, as a host whose redirect rule points at itself does.

A test fills the table (``serve_jsdelivr``, ``serve_github_asset``), may make a URL time out
(the transport raises ``httpx2.ReadTimeout``, as httpx2 does when a host stops answering), and
reads back every URL asked (``requested``), every body chunk handed out (``chunks_served``) and
every response given (``responses``, to check each was closed).
Bodies are streamed in ``chunk_size`` pieces, as a network delivers them. This module is not a
test file: pytest collects only ``test_*.py``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final, Literal

import httpx2

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

JSDELIVR_HOST: Final[str] = 'cdn.jsdelivr.net'
GITHUB_HOST: Final[str] = 'github.com'
GITHUB_ASSET_HOST: Final[str] = 'objects.githubusercontent.com'
RELEASE_DOWNLOAD_PATH: Final[str] = '/releases/download/'
ASSET_PATH_PREFIX: Final[str] = '/github-production-release-asset/'
DEFAULT_CHUNK_SIZE: Final[int] = 1024

LocationForm = Literal['https', 'http', 'relative']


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
        self.location_forms: dict[str, LocationForm] = {}
        self.body_failures: dict[str, type[httpx2.TransportError]] = {}
        self.timing_out: set[str] = set()
        self.circular_redirects: set[str] = set()
        self.requested: list[str] = []
        self.chunks_served = 0
        self.responses: list[httpx2.Response] = []

    def serve_jsdelivr(self, *, url: str, content: bytes) -> None:
        """Make jsDelivr answer 200 with these bytes at this URL.

        Args:
            url: The full ``https://cdn.jsdelivr.net/...`` URL.
            content: The file's bytes.
        """
        self.jsdelivr_files[url] = content

    def serve_github_asset(
        self, *, url: str, content: bytes, location_form: LocationForm = 'https'
    ) -> None:
        """Make a GitHub release download redirect to its asset host, which serves these bytes.

        Args:
            url: The full ``https://github.com/.../releases/download/...`` URL.
            content: The asset's bytes.
            location_form: The redirect's ``Location``: an https URL (GitHub's), an http one
                (a downgraded redirect) or a relative path on ``github.com``.
        """
        self.github_assets[url] = content
        self.location_forms[url] = location_form

    def fail_mid_body(self, *, url: str, error: type[httpx2.TransportError]) -> None:
        """Make this URL's body stop after its first chunk with a transport error.

        Args:
            url: The URL whose body is cut.
            error: The httpx2 error the transport raises.
        """
        self.body_failures[url] = error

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

        The transport raises ``httpx2.ReadTimeout`` for a URL the test made time out and
        ``httpx2.ConnectError`` for a host that is neither double.

        Returns:
            httpx2.Response: The host's answer.
        """
        response = self._answer(request=request)
        self.responses.append(response)
        return response

    def _answer(self, *, request: httpx2.Request) -> httpx2.Response:
        url = str(request.url)
        self.requested.append(url)
        if url in self.timing_out:
            message = f'timed out reading from {request.url.host}'
            raise httpx2.ReadTimeout(message, request=request)
        if url in self.circular_redirects:
            return httpx2.Response(status_code=302, headers={'Location': url})
        host = request.url.host
        if host == JSDELIVR_HOST:
            return self._jsdelivr(request=request)
        if host == GITHUB_HOST and RELEASE_DOWNLOAD_PATH in request.url.path:
            return self._github_release_download(url=url)
        if host in {GITHUB_ASSET_HOST, GITHUB_HOST} and request.url.path.startswith(
            ASSET_PATH_PREFIX
        ):
            return self._github_asset(request=request)
        message = f'{host} does not resolve'
        raise httpx2.ConnectError(message, request=request)

    def _jsdelivr(self, *, request: httpx2.Request) -> httpx2.Response:
        content = self.jsdelivr_files.get(str(request.url))
        if content is None:
            return httpx2.Response(status_code=404, text="Couldn't find the requested file.")
        return self._streamed_ok(request=request, content=content)

    def _github_release_download(self, *, url: str) -> httpx2.Response:
        if url not in self.github_assets:
            return httpx2.Response(status_code=404, text='Not Found')
        asset_path = f'{ASSET_PATH_PREFIX}{list(self.github_assets).index(url)}'
        location_form = self.location_forms[url]
        location = (
            asset_path
            if location_form == 'relative'
            else f'{location_form}://{GITHUB_ASSET_HOST}{asset_path}'
        )
        return httpx2.Response(status_code=302, headers={'Location': location})

    def _github_asset(self, *, request: httpx2.Request) -> httpx2.Response:
        asset_number = int(request.url.path.removeprefix(ASSET_PATH_PREFIX))
        content = list(self.github_assets.values())[asset_number]
        return self._streamed_ok(request=request, content=content)

    def _streamed_ok(self, *, request: httpx2.Request, content: bytes) -> httpx2.Response:
        return httpx2.Response(
            status_code=200, content=self._chunks(request=request, content=content)
        )

    async def _chunks(self, *, request: httpx2.Request, content: bytes) -> AsyncIterator[bytes]:
        failure = self.body_failures.get(str(request.url))
        for start in range(0, len(content), self.chunk_size):
            if failure is not None and start > 0:
                message = 'the connection stopped in the middle of the body'
                raise failure(message, request=request)
            self.chunks_served += 1
            yield content[start : start + self.chunk_size]
