"""The font download session: a game's missing fonts fetched on a private loop, one slice a step.

plans/2026-12-05-font-library.md, sub-plan 3 (its fetch rulings). The wrapper's loader asks
``resolver.missing_fonts`` what the game's declared fonts lack, then ``prepared_font_session`` for
a session, and steps it once per loader frame between event pumps until it is ``done``; the
loading screen draws its progress line from ``progress``. A game whose fonts are all cached or
bundled gets no session, so it starts at once.

Rules:

1. No session (None, and so no loop and no client) when nothing is missing, when
   ``downloads.reason_there_is_no_session`` gives a reason (downloads off, or a font cache that
   cannot store: disabled, or read-only; the one decision, shared with the loader), each missing
   font logged unavailable once at INFO with that reason. Failures are
   INFO, never WARNING: the loader reports the outcome (decision 15's report under
   ``--missing-fonts error``, the fallback chain's one WARNING per face under
   ``fallback``), so no face is warned about twice.
2. A session fetches, for each request, its font file unless a valid copy is already in the
   cache (the file a fill just copied from its bundled source, or one a lookup cached), and every
   license artifact its face requires that is fetched (an https origin) and not already verified
   in the cache. A face's downloaded bytes are stored (``font_licenses.store_artifact``, then
   ``font_cache.store_fetched``) only when all of them arrived verified, so a face whose artifact
   fails leaves no usable file. A face fails when any of its downloads fails or its bytes cannot
   be stored (an ``OSError`` from the cache folder); each failure is a
   ``fetch_results.FetchFailure`` in ``unavailable``. One artifact two faces need is downloaded
   once and stored for each.
3. The downloads are coroutines on a private ``asyncio`` loop the session owns, run on the
   calling (main) thread. ``step`` runs the loop one iteration at a time (``call_soon(loop.stop)``,
   then ``run_forever``) until its budget is used, and always at least one iteration, so sockets
   are read only in that slice and a frame never waits on a host. The one exception, on desktop
   only, is the host-name lookup: the system's lookup call blocks, so asyncio runs it on the
   loop's default executor thread (the session gives the loop its own,
   ``HOST_LOOKUP_THREAD_PREFIX`` threads). That thread only returns addresses and touches no game
   state. A lookup that hangs (a dead DNS server) outlives a deadline cancel until the system
   gives up, but the deadline still moves the session on (rule 6), and ``close`` lets the
   executor go without waiting for it (rule 8). The owner accepted this thread on 2026-12-06,
   on desktop only (memory: games are single-threaded; nothing else here runs off the main
   thread). The executor is made with the private loop, never before, so a session that runs on
   a running loop (rule 4) has none. In the browser (``sys.platform == 'emscripten'``) httpx2
   goes through the page's fetch (``httpx2-jsfetch``), which looks hosts up itself, so no thread
   exists there (decision 13): a browser session runs only on the running loop, and stepping
   one that was not started there is refused before any loop or executor is made.
4. For an engine already inside an asyncio loop, ``start_on_running_loop`` makes the session's
   task on that loop instead, and the awaited ticks advance it; no nested loop. This is how the
   browser (``GameHost.run_async``) runs a session. ``step`` then only enforces rule 6's
   deadlines. A session starts once, either way, and never after ``close``. ``step`` called
   inside a running loop on a session not started there is refused at once (``RuntimeError``),
   before any private loop is made.
5. The session's task runs in a copy of the ``contextvars`` taken when the session is made, so
   ``current_context()`` inside a download is the creating game's. What a session leaves is a
   shared cache file only: no context's resolution answers are written, and each game resolves
   the file in its own context.
6. Time is the engine's raw counter (``clock.raw_counter_seconds``, looked up when called), or
   the counter given. httpx2's timeouts are per operation, so a host sending a byte every 29 s
   would never time out: each download also has a total deadline, ``SOURCE_DEADLINE_SECONDS`` on
   the counter. Past it the download is cancelled, its reason names the deadline, and the next
   source is tried (``fetch``'s rule 10). A release zip several faces need is one download with
   one deadline: a face waiting for it spends none of its own, and an abandoned zip fails every
   face that needs it (unless a later source answers) without being downloaded again. The counter
   is read as a step starts and after each loop iteration.
7. ``progress``: ``bytes_needed`` counts each distinct planned download once (a file already
   cached is not planned), a file by its first remote source (a zip asset shared by several
   files once, keyed by its URL and asset hash; a plain file by its hash), artifacts included.
   ``bytes_received`` is every byte that arrived, clamped to ``bytes_needed`` (a failed attempt's
   bytes are not taken back, but cannot push the bar past full). ``waiting`` is true while no
   byte arrived in the last step. ``done`` is every request stored or failed, never the bar
   reaching its total.
8. When done, every failed face is logged once at INFO (its id and each reason; rule 1 says why
   not WARNING), then the client and the private loop are closed. ``close`` cancels whatever is
   still running and closes them too, and an error no rule above expects (a bug) closes them
   before ``step`` raises it. Closing shuts the lookup executor down without waiting (a hung
   lookup's thread ends when the system gives up; queued lookups are cancelled). A session with a
   private loop cannot be closed from inside another running loop (``RuntimeError``): close it
   outside. The caller drops the session once it is done or closed; the resolver then finds the
   stored files.
"""

from __future__ import annotations

import asyncio
import contextvars
import logging
import sys
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Final

from pydantic import BaseModel, ConfigDict

from glitchygames import clock
from glitchygames.checks import required
from glitchygames.fonts.catalog import BundledSource, GithubZipSource, download_bytes, download_url
from glitchygames.fonts.downloads import reason_there_is_no_session
from glitchygames.fonts.fetch import (
    SourceAbandonedError,
    fetch_artifact,
    fetch_file,
    font_client,
)
from glitchygames.fonts.fetch_results import FetchedFile, FetchFailure
from glitchygames.fonts.font_cache import (
    cached_font_path,
    store_fetched,
    verified_content,
)
from glitchygames.fonts.font_licenses import (
    fetched_artifact_path,
    store_artifact,
    verify_artifact,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine, Sequence
    from pathlib import Path

    from glitchygames.fonts.catalog import FontEntry, LicenseArtifact
    from glitchygames.fonts.fetch import FontClient
    from glitchygames.fonts.resolver import FontRequest

log: logging.Logger = logging.getLogger('game.fonts')

# Rule 6: httpx2 times out each connect and each read on its own, so a host trickling a byte
# just inside the read timeout would hold a source forever; no download may take longer
SOURCE_DEADLINE_SECONDS: Final[float] = 60.0

# Rule 3: the private loop's host-lookup threads: their names, and how many at once (a session
# asks a few hosts: jsDelivr, github.com and its release-asset host)
HOST_LOOKUP_THREAD_PREFIX: Final[str] = 'glitchygames-font-host-lookup'
HOST_LOOKUP_THREADS: Final[int] = 4
# Rule 3: the browser's platform, where no thread exists (the page's fetch looks hosts up)
BROWSER_PLATFORM: Final[str] = 'emscripten'

type DownloadKey = tuple[str, ...]


class FetchProgress(BaseModel):
    """Where a session's downloads stand, for the loading screen's progress line (rule 7).

    Attributes:
        bytes_received: Bytes arrived, clamped to ``bytes_needed``.
        bytes_needed: The planned downloads' bytes, each distinct download once.
        fonts_done: Faces stored or failed.
        fonts_needed: Faces the session fetches.
        waiting: True while no byte arrived in the last step (and before the first).
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    bytes_received: int
    bytes_needed: int
    fonts_done: int
    fonts_needed: int
    waiting: bool


def _planned_file_download(*, request: FontRequest) -> tuple[DownloadKey, int] | None:
    """Name a request's planned file download and its size: its first remote source (rule 7).

    Returns:
        tuple[DownloadKey, int] | None: The key (a zip by URL and asset hash, a plain file by its
            hash) and the bytes, or None when the file has no remote source.
    """
    file = request.file
    for source in file.sources:
        if isinstance(source, BundledSource):
            continue
        if isinstance(source, GithubZipSource):
            url = download_url(source=source, file_format=file.format)
            key: DownloadKey = ('asset', url, source.asset_sha256)
        else:
            key = ('file', file.sha256)
        return key, download_bytes(source=source, file=file)
    return None


def _refuse_a_running_loop(*, message: str) -> None:
    """Refuse to run the private loop inside a running one (rules 4 and 8).

    Args:
        message: What the refusal says.

    Raises:
        RuntimeError: If this thread is running an event loop.
    """
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return
    raise RuntimeError(message)


async def _finished(*, tasks: set[asyncio.Task[object]]) -> None:
    """Wait for cancelled tasks to unwind (their exceptions are theirs: none is raised here)."""
    await asyncio.gather(*tasks, return_exceptions=True)


def _artifact_key(*, artifact: LicenseArtifact) -> DownloadKey:
    return ('artifact', artifact.origin, artifact.sha256)


class FontDownloadSession:
    """The missing fonts of one game, fetched a slice at a time (rules in the module docstring)."""

    def __init__(
        self,
        *,
        requests: Sequence[FontRequest],
        root: Path,
        client_factory: Callable[[], FontClient],
        counter: Callable[[], float] | None = None,
    ) -> None:
        """Plan the downloads; nothing is opened until the session first runs.

        Args:
            requests: What to fetch (``resolver.missing_fonts``).
            root: The font cache root the fetched bytes are stored under.
            client_factory: Makes the session's one client (``fetch.font_client``).
            counter: Reads seconds (rule 6); None is the engine's raw counter.
        """
        self._requests = tuple(requests)
        self._root = root
        self._client_factory = client_factory
        self._counter = counter
        self._context = contextvars.copy_context()
        self._artifacts = {
            request.entry.id: self._artifacts_to_fetch(entry=request.entry)
            for request in self._requests
        }
        # Rule 2: the faces whose file is already valid in the cache fetch their artifacts only
        self._file_cached = {
            request.entry.id: self._is_file_cached(request=request) for request in self._requests
        }
        planned: dict[DownloadKey, int] = {}
        for request in self._requests:
            file_download = (
                None
                if self._file_cached[request.entry.id]
                else _planned_file_download(request=request)
            )
            if file_download is not None:
                planned[file_download[0]] = file_download[1]
            for artifact in self._artifacts[request.entry.id]:
                planned[_artifact_key(artifact=artifact)] = artifact.bytes
        self._bytes_needed = sum(planned.values())
        self._bytes_arrived = 0
        self._bytes_at_last_step = 0
        self._waiting = True
        self._fonts_done = 0
        self._unavailable: list[FetchFailure] = []
        # Rule 6: each running download and the counter's seconds when it started
        self._attempt_starts: dict[asyncio.Task[bytes], float] = {}
        self._artifact_downloads: dict[DownloadKey, asyncio.Task[FetchedFile | FetchFailure]] = {}
        self._private_loop: asyncio.AbstractEventLoop | None = None
        # Rule 3: the private loop's executor, where asyncio runs host lookups; made with the
        # private loop (never in the browser), and no thread starts until a lookup is asked
        self._host_lookups: ThreadPoolExecutor | None = None
        self._task: asyncio.Task[None] | None = None
        self._on_running_loop = False
        self._finished = False
        self._closed = False

    @property
    def done(self) -> bool:
        """Whether every request is stored or failed (rule 7)."""
        return self._finished

    @property
    def unavailable(self) -> tuple[FetchFailure, ...]:
        """Every download that failed, or face that could not be stored, so far (rule 2)."""
        return tuple(self._unavailable)

    @property
    def progress(self) -> FetchProgress:
        """Where the downloads stand (rule 7)."""
        return FetchProgress(
            bytes_received=min(self._bytes_arrived, self._bytes_needed),
            bytes_needed=self._bytes_needed,
            fonts_done=self._fonts_done,
            fonts_needed=len(self._requests),
            waiting=self._waiting and not self._finished,
        )

    def step(self, budget_seconds: float) -> None:
        """Advance the downloads for the budget, and always at least one loop iteration (rule 3).

        On a running loop only the deadlines are enforced (rule 4). A closed session does
        nothing. An unexpected error closes the session, then propagates (rule 8).

        Args:
            budget_seconds: The time this step may use; anything not a positive number is none.

        Raises:
            RuntimeError: Inside a running loop before ``start_on_running_loop``, or in the
                browser before it (rule 3: no private loop there).
        """
        if self._closed:
            return
        if not self._on_running_loop:
            _refuse_a_running_loop(
                message=(
                    'a font download session cannot be stepped inside a running event loop '
                    'before start_on_running_loop(): call start_on_running_loop() there, then '
                    'step it each tick'
                )
            )
            if sys.platform == BROWSER_PLATFORM:
                message = (
                    'in the browser a font download session runs only on the running loop (no '
                    'thread there for a private loop): call start_on_running_loop() first'
                )
                raise RuntimeError(message)
        try:
            self._advance(budget_seconds=budget_seconds)
        except BaseException:
            self.close()
            raise
        self._waiting = self._bytes_arrived == self._bytes_at_last_step
        self._bytes_at_last_step = self._bytes_arrived
        if self._finished:
            self.close()

    def start_on_running_loop(self) -> None:
        """Make the session's task on the running loop, whose awaited ticks advance it (rule 4).

        Raises:
            RuntimeError: If the session is closed or was already started (stepped or started
                here).
        """
        if self._closed:
            message = 'this font download session is closed; make a new one to download again'
            raise RuntimeError(message)
        if self._task is not None:
            message = 'this font download session has already started'
            raise RuntimeError(message)
        self._on_running_loop = True
        self._task = asyncio.get_running_loop().create_task(self._run(), context=self._context)

    def close(self) -> None:
        """Cancel what still runs, close the client and the private loop (rule 8); idempotent."""
        if self._closed:
            return
        loop = self._private_loop
        if loop is None:
            self._closed = True
            if self._task is not None:
                self._task.cancel()
            return
        _refuse_a_running_loop(
            message=(
                'a font download session that was stepped cannot be closed inside a running '
                'event loop: close it outside the running event loop'
            )
        )
        self._closed = True
        pending = asyncio.all_tasks(loop)
        for task in pending:
            task.cancel()
        loop.run_until_complete(_finished(tasks=pending))
        loop.run_until_complete(loop.shutdown_asyncgens())
        # Rule 8: not loop.shutdown_default_executor(), which joins the threads and so would
        # wait on a hung lookup; the lookup's thread ends on its own when the system gives up
        # Made with the private loop (rule 3), so a session with one always has it
        host_lookups = required(self._host_lookups, what="the private loop's lookup executor")
        host_lookups.shutdown(wait=False, cancel_futures=True)
        loop.close()

    def _advance(self, *, budget_seconds: float) -> None:
        """Run the work for one step (rules 3 and 4) and raise what the session's task raised."""
        if self._on_running_loop:
            self._enforce_deadlines(now=self._now())
        else:
            self._run_private_loop(budget_seconds=budget_seconds)
        task = self._task
        if task is not None and task.done():
            task.result()

    def _run_private_loop(self, *, budget_seconds: float) -> None:
        """Run the private loop an iteration at a time until the budget is used (rules 3, 6)."""
        loop = self._private_loop
        if loop is None:
            self._host_lookups = ThreadPoolExecutor(
                max_workers=HOST_LOOKUP_THREADS, thread_name_prefix=HOST_LOOKUP_THREAD_PREFIX
            )
            loop = self._private_loop = asyncio.new_event_loop()
            loop.set_default_executor(self._host_lookups)
            self._task = loop.create_task(self._run(), context=self._context)
        budget = max(0.0, budget_seconds)
        now = started = self._now()
        while True:
            self._enforce_deadlines(now=now)
            loop.call_soon(loop.stop)
            loop.run_forever()
            if self._finished:
                return
            now = self._now()
            if now - started >= budget:
                return

    def _now(self) -> float:
        return clock.raw_counter_seconds() if self._counter is None else self._counter()

    def _artifacts_to_fetch(self, *, entry: FontEntry) -> tuple[LicenseArtifact, ...]:
        """List a face's fetched artifacts not already verified in the cache (rule 2).

        Returns:
            tuple[LicenseArtifact, ...]: The artifacts to download.
        """
        return tuple(
            artifact
            for artifact in entry.required_artifacts
            if artifact.is_fetched
            and verify_artifact(
                entry=entry,
                artifact=artifact,
                path=fetched_artifact_path(root=self._root, entry=entry, artifact=artifact),
            )[1]
            is not None
        )

    def _is_file_cached(self, *, request: FontRequest) -> bool:
        """Say whether a request's file is already valid in the cache (rule 2).

        Returns:
            bool: True when only the face's artifacts need fetching.
        """
        cached = cached_font_path(root=self._root, entry=request.entry, file=request.file)
        file = request.file
        return verified_content(path=cached, sha256=file.sha256, size=file.bytes) is not None

    def _enforce_deadlines(self, *, now: float) -> None:
        """Cancel every download that has run for the deadline or longer by ``now`` (rule 6)."""
        for attempt, started_seconds in self._attempt_starts.items():
            if now - started_seconds >= SOURCE_DEADLINE_SECONDS:
                attempt.cancel()

    def _bytes_arrived_now(self, bytes_received_delta: int) -> None:
        self._bytes_arrived += bytes_received_delta

    async def _attempt_within_deadline(
        self, url: str, attempt: Coroutine[object, object, bytes]
    ) -> bytes:
        """Run one download as its own task, given up at the deadline (rule 6).

        Returns:
            bytes: The attempt's verified bytes.

        Raises:
            SourceAbandonedError: If the deadline passed first.
        """
        task = asyncio.get_running_loop().create_task(attempt)
        self._attempt_starts[task] = self._now()
        try:
            await asyncio.wait({task})
        finally:
            del self._attempt_starts[task]
            if not task.done():
                task.cancel()
                await asyncio.wait({task})
        if task.cancelled():
            reason = (
                f'{url}: no complete answer within the {SOURCE_DEADLINE_SECONDS:g} s source '
                'deadline; abandoned'
            )
            raise SourceAbandonedError(reason=reason)
        return task.result()

    async def _run(self) -> None:
        """Fetch every request with one client, then log the failures (rules 2 and 8)."""
        async with self._client_factory() as client, asyncio.TaskGroup() as group:
            for request in self._requests:
                group.create_task(self._fetch_font(request=request, client=client))
        self._log_failures()
        self._finished = True

    async def _artifact_result(
        self, *, entry: FontEntry, artifact: LicenseArtifact, client: FontClient
    ) -> FetchedFile | FetchFailure:
        """Download an artifact once per session, whichever face asks first (rule 2).

        Returns:
            FetchedFile | FetchFailure: The verified bytes, or the failure, for this face.
        """
        key = _artifact_key(artifact=artifact)
        download = self._artifact_downloads.get(key)
        if download is None:
            download = self._artifact_downloads[key] = asyncio.get_running_loop().create_task(
                fetch_artifact(
                    entry=entry,
                    artifact=artifact,
                    client=client,
                    progress=self._bytes_arrived_now,
                    attempt_source=self._attempt_within_deadline,
                )
            )
        result = await download
        if isinstance(result, FetchFailure):
            return result.model_copy(update={'font_id': entry.id})
        return result

    async def _fetch_font(self, *, request: FontRequest, client: FontClient) -> None:
        """Fetch one face's file and artifacts, and store them only when all arrived (rule 2)."""
        entry = request.entry
        artifacts = self._artifacts[entry.id]
        file_cached = self._file_cached[entry.id]
        file_downloads = (
            ()
            if file_cached
            else (
                fetch_file(
                    entry=entry,
                    file=request.file,
                    client=client,
                    progress=self._bytes_arrived_now,
                    attempt_source=self._attempt_within_deadline,
                ),
            )
        )
        results = await asyncio.gather(
            *file_downloads,
            *(
                self._artifact_result(entry=entry, artifact=artifact, client=client)
                for artifact in artifacts
            ),
        )
        failures = [result for result in results if isinstance(result, FetchFailure)]
        if not failures:
            contents = [result.content for result in results if isinstance(result, FetchedFile)]
            file_content = None if file_cached else contents.pop(0)
            failures = self._stored_or_failure(
                request=request,
                file_content=file_content,
                artifact_contents=dict(zip(artifacts, contents, strict=True)),
            )
        self._unavailable.extend(failures)
        self._fonts_done += 1

    def _stored_or_failure(
        self,
        *,
        request: FontRequest,
        file_content: bytes | None,
        artifact_contents: dict[LicenseArtifact, bytes],
    ) -> list[FetchFailure]:
        """Store a face's artifacts, then its file unless it was already cached (None, rule 2).

        Returns:
            list[FetchFailure]: Nothing when stored, else the face's one storing failure.
        """
        entry = request.entry
        try:
            for artifact, content in artifact_contents.items():
                store_artifact(root=self._root, entry=entry, artifact=artifact, content=content)
            if file_content is not None:
                store_fetched(root=self._root, entry=entry, file=request.file, content=file_content)
        except OSError as error:
            reason = f'could not be stored under {self._root}: {error}'
            return [FetchFailure(font_id=entry.id, file=request.file, reasons=(reason,))]
        return []

    def _log_failures(self) -> None:
        """Name each failed face once, with every reason (rule 8)."""
        reasons_by_font: dict[str, list[str]] = {}
        for failure in self._unavailable:
            reasons_by_font.setdefault(failure.font_id, []).extend(failure.reasons)
        for font_id, reasons in reasons_by_font.items():
            log.info('Font %r is unavailable: %s', font_id, '; '.join(reasons))


def prepared_font_session(
    *, requests: Sequence[FontRequest], root: Path | None
) -> FontDownloadSession | None:
    """Make the session that fetches these requests, or None when there must be none (rule 1).

    Args:
        requests: What is missing (``resolver.missing_fonts``).
        root: The font cache root (``font_cache.font_cache_root``), or None when it is disabled.

    Returns:
        FontDownloadSession | None: A session that has opened nothing yet, or None (also for a
            root that cannot store: disabled or read-only).

    Raises:
        ValueError: If the decision gives no reason although the cache is disabled.
    """
    if not requests:
        return None
    reason = reason_there_is_no_session(requests=requests, root=root)
    if reason is not None:
        for request in requests:
            log.info(
                'Font %r is unavailable: %s, so it cannot be downloaded',
                request.entry.id,
                reason,
            )
        return None
    if root is None:
        message = 'reason_there_is_no_session gave no reason for a disabled font cache'
        raise ValueError(message)
    return font_download_session(requests=requests, root=root)


def font_download_session(*, requests: Sequence[FontRequest], root: Path) -> FontDownloadSession:
    """Make the session for requests ``reason_there_is_no_session`` said get one (rule 1).

    Args:
        requests: What is missing.
        root: The font cache root, which can store.

    Returns:
        FontDownloadSession: A session that has opened nothing yet.
    """
    return FontDownloadSession(requests=requests, root=root, client_factory=font_client)
