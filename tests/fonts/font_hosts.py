"""Support module: doubles of the hosts fonts are downloaded from, as an ``httpx2.MockTransport``.

Each double answers as the real host is documented to, whatever the fetcher would like to see:

- jsDelivr (``cdn.jsdelivr.net``, Fontsource's files): 200 with the file's bytes, 404 for a path
  it does not have.
- A GitHub release download (``github.com/<owner>/<name>/releases/download/<tag>/<asset>``):
  302 with a ``Location`` on ``objects.githubusercontent.com``, which answers 200 with the asset's
  bytes; 404 for an asset the release does not have.
- A file in a repository at a tag (``raw.githubusercontent.com/<owner>/<name>/<tag>/<path>``,
  where the catalog tool looks for a font's license and notices): 200 with the file's bytes, 404
  (``404: Not Found``) for a path the repository does not have at that tag.
- A file in a GitLab repository at a commit (``gitlab.com/<owner>/<name>/-/raw/<commit>/<path>``,
  a ``url`` source such as Monogram's): 200 with the file's bytes, 404 for a path it does not
  have.
- A host in trouble (``answer_status``): the URL answers the given status (503, say) with no
  body worth reading.
- Any other host does not resolve: the transport raises ``httpx2.ConnectError``.
- RFC 9110 lets a ``Location`` be relative: ``location_form='relative'`` answers
  ``/github-production-release-asset/<n>``, which resolves on ``github.com`` and is served there.
- A connection that drops or stalls in the middle of a body (``fail_mid_body``): the first chunk
  arrives, then the transport raises the given httpx2 error (``RemoteProtocolError`` is what
  httpx2 raises when a peer closes before the whole body, ``ReadTimeout`` when it stops sending).
- A misconfigured release (``redirect_in_a_circle``): every request for its URL answers 302 back
  to the same URL, as a host whose redirect rule points at itself does.
- A slow host (``pace_bodies``): every body chunk, across all bodies, waits until the test lets one
  more through (``release_chunk``), so a test decides exactly when each chunk arrives, with no
  sleep and no thread.
- A host that sends its headers and then nothing (``stall_body``): the body never yields a byte
  and never ends, as a host trickling slower than any per-operation timeout looks to a client
  that has not given up yet.

A test fills the table (``serve_jsdelivr``, ``serve_github_asset``, ``serve_github_raw``,
``serve_gitlab_raw``), may
make a URL time out (the transport raises ``httpx2.ReadTimeout``, as httpx2 does when a host stops
answering), and reads back every URL asked (``requested``), every body chunk handed out
(``chunks_served``) and every response given (``responses``, to check each was closed).
Bodies are streamed in ``chunk_size`` pieces, as a network delivers them. This module is not a
test file: pytest collects only ``test_*.py``.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Final, Literal

import httpx2

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

JSDELIVR_HOST: Final[str] = 'cdn.jsdelivr.net'
GITHUB_HOST: Final[str] = 'github.com'
GITHUB_ASSET_HOST: Final[str] = 'objects.githubusercontent.com'
GITHUB_RAW_HOST: Final[str] = 'raw.githubusercontent.com'
GITLAB_HOST: Final[str] = 'gitlab.com'
GITLAB_RAW_PATH: Final[str] = '/-/raw/'
RELEASE_DOWNLOAD_PATH: Final[str] = '/releases/download/'
ASSET_PATH_PREFIX: Final[str] = '/github-production-release-asset/'
DEFAULT_CHUNK_SIZE: Final[int] = 1024

LocationForm = Literal['https', 'http', 'relative']


class FontHosts:
    """The jsDelivr, GitHub and GitLab doubles behind one transport, answering from a table."""

    def __init__(self, *, chunk_size: int = DEFAULT_CHUNK_SIZE) -> None:
        """Start with no files served, no timeouts and nothing asked.

        Args:
            chunk_size: How many bytes each streamed body chunk holds.
        """
        self.chunk_size = chunk_size
        self.jsdelivr_files: dict[str, bytes] = {}
        self.github_assets: dict[str, bytes] = {}
        self.github_raw_files: dict[str, bytes] = {}
        self.gitlab_raw_files: dict[str, bytes] = {}
        self.location_forms: dict[str, LocationForm] = {}
        self.body_failures: dict[str, type[httpx2.TransportError]] = {}
        self.timing_out: set[str] = set()
        self.statuses: dict[str, int] = {}
        self.circular_redirects: set[str] = set()
        self.stalled_bodies: set[str] = set()
        self.paced = False
        self.chunks_released = 0
        self.chunk_gates: list[asyncio.Future[None]] = []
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

    def serve_github_raw(self, *, url: str, content: bytes) -> None:
        """Make a repository file answer 200 with these bytes at this URL.

        Args:
            url: The full ``https://raw.githubusercontent.com/<owner>/<name>/<tag>/<path>`` URL.
            content: The file's bytes.
        """
        self.github_raw_files[url] = content

    def serve_gitlab_raw(self, *, url: str, content: bytes) -> None:
        """Make a GitLab repository file answer 200 with these bytes at this URL.

        Args:
            url: The full ``https://gitlab.com/<owner>/<name>/-/raw/<commit>/<path>`` URL.
            content: The file's bytes.
        """
        self.gitlab_raw_files[url] = content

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

    def pace_bodies(self) -> None:
        """Make every body chunk wait until ``release_chunk`` lets one more through."""
        self.paced = True

    def release_chunk(self) -> None:
        """Let one more paced body chunk through, waking the bodies waiting for one."""
        self.chunks_released += 1
        waiting_gates, self.chunk_gates = self.chunk_gates, []
        for gate in waiting_gates:
            gate.set_result(None)

    def stall_body(self, *, url: str) -> None:
        """Make this URL answer 200 with a body that never yields a byte and never ends.

        Args:
            url: The URL whose host goes silent after its headers.
        """
        self.stalled_bodies.add(url)

    def answer_status(self, *, url: str, status_code: int) -> None:
        """Make this URL answer a status of the host's trouble (a 5xx, say).

        Args:
            url: The URL.
            status_code: The HTTP status it answers.
        """
        self.statuses[url] = status_code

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
        ``httpx2.ConnectError`` for a host none of the doubles is.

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
        trouble = self._trouble(url=url)
        if trouble is not None:
            return trouble
        host = request.url.host
        if host == JSDELIVR_HOST:
            return self._jsdelivr(request=request)
        if host == GITHUB_RAW_HOST:
            return self._github_raw(request=request)
        if host == GITLAB_HOST and GITLAB_RAW_PATH in request.url.path:
            return self._gitlab_raw(request=request)
        if host == GITHUB_HOST and RELEASE_DOWNLOAD_PATH in request.url.path:
            return self._github_release_download(url=url)
        if host in {GITHUB_ASSET_HOST, GITHUB_HOST} and request.url.path.startswith(
            ASSET_PATH_PREFIX
        ):
            return self._github_asset(request=request)
        message = f'{host} does not resolve'
        raise httpx2.ConnectError(message, request=request)

    def _trouble(self, *, url: str) -> httpx2.Response | None:
        """Answer a URL the test made misbehave (a status, a redirect loop, a silent body).

        Returns:
            httpx2.Response | None: The misbehaving answer, or None for a URL answered normally.
        """
        if url in self.statuses:
            return httpx2.Response(status_code=self.statuses[url], text='Service Unavailable')
        if url in self.circular_redirects:
            return httpx2.Response(status_code=302, headers={'Location': url})
        if url in self.stalled_bodies:
            return httpx2.Response(status_code=200, content=self._silent_body())
        return None

    def _jsdelivr(self, *, request: httpx2.Request) -> httpx2.Response:
        content = self.jsdelivr_files.get(str(request.url))
        if content is None:
            return httpx2.Response(status_code=404, text="Couldn't find the requested file.")
        return self._streamed_ok(request=request, content=content)

    def _github_raw(self, *, request: httpx2.Request) -> httpx2.Response:
        content = self.github_raw_files.get(str(request.url))
        if content is None:
            return httpx2.Response(status_code=404, text='404: Not Found')
        return self._streamed_ok(request=request, content=content)

    def _gitlab_raw(self, *, request: httpx2.Request) -> httpx2.Response:
        content = self.gitlab_raw_files.get(str(request.url))
        if content is None:
            return httpx2.Response(status_code=404, text='404 Not Found')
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
            await self._next_chunk_released()
            self.chunks_served += 1
            yield content[start : start + self.chunk_size]

    async def _silent_body(self) -> AsyncIterator[bytes]:
        """A body whose first chunk never comes: it waits on a future nothing resolves.

        Yields:
            bytes: Nothing ever: the wait never ends.
        """
        await asyncio.get_running_loop().create_future()
        yield b''

    async def _next_chunk_released(self) -> None:
        """Wait, when bodies are paced, until the test has released one more chunk."""
        while self.paced and self.chunks_served >= self.chunks_released:
            gate = asyncio.get_running_loop().create_future()
            self.chunk_gates.append(gate)
            await gate
