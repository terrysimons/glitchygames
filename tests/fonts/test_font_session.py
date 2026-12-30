"""Tests for glitchygames/fonts/session.py: the download session on its private loop.

Every request goes to the host doubles in tests/fonts/font_hosts.py, injected through the
session's client factory. Time is a counter the test sets (the harness clock does not advance),
and a slow host is paced by the test releasing one chunk at a time: no sleep, no thread.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import logging
import shutil
import socket
import sys
import threading
import zipfile
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING

import httpx2
import pytest

from glitchygames.browser_platform import BROWSER_PLATFORM
from glitchygames.engine_context import EngineContext, current_context
from glitchygames.fonts.catalog import (
    ENGINE_CATALOG_PATH,
    BundledSource,
    FontCatalog,
    FontEntry,
    FontFile,
    FontLicense,
    FontsourceSource,
    GithubSource,
    GithubZipSource,
    LicenseArtifact,
    download_url,
)
from glitchygames.fonts.downloads import FONT_DOWNLOADS_VARIABLE, reason_there_is_no_session
from glitchygames.fonts.fetch import NO_REMOTE_SOURCE, FontClient, font_client
from glitchygames.fonts.font_cache import FONT_CACHE_ROOT_VARIABLE, cached_font_path
from glitchygames.fonts.font_licenses import fetched_artifact_path, missing_artifacts
from glitchygames.fonts.font_loader import _session_for as session_for_the_decision
from glitchygames.fonts.font_manager import RESOLVED_FONT_PATHS_SLOT
from glitchygames.fonts.resolver import (
    FontRequest,
    missing_fonts,
    resolve_font_file,
)
from glitchygames.fonts.session import (
    HOST_LOOKUP_THREAD_PREFIX,
    SOURCE_DEADLINE_SECONDS,
    FetchProgress,
    FontDownloadSession,
)
from tests.fonts.font_hosts import FontHosts

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from pytest_mock import MockerFixture, MockType

    from glitchygames.fonts.catalog import FontSource

CHUNK_SIZE = 1024
# Stand-in font files: their bytes need only be pinned, never parsed
FONT_CONTENT = bytes(range(256)) * 16
OTHER_FONT_CONTENT = bytes(reversed(range(256))) * 12
NOTICE_CONTENT = b'Test Sans\nCopyright 2026 The Test Sans Authors\n'
NOTICE_ORIGIN = 'https://cdn.jsdelivr.net/gh/example/test-sans@v1.0/NOTICE'
STEP_LIMIT = 200


def records_naming(*, caplog: pytest.LogCaptureFixture, font_id: str) -> list[int]:
    """List the levels of the font logger's records that name a face as unavailable.

    Returns:
        Their levels, in order.
    """
    return [
        record.levelno
        for record in caplog.records
        if record.name == 'game.fonts' and f'{font_id!r} is unavailable' in record.getMessage()
    ]


def fontsource(*, font_id: str = 'test-sans') -> FontsourceSource:
    """Make a Fontsource source for a stand-in face."""
    return FontsourceSource(
        kind='fontsource', font_id=font_id, version='5.0.0', subset='latin', weight=400,
        style='normal',
    )  # fmt: skip


GITHUB = GithubSource(
    kind='github', repository='example/test-sans', tag='v1.0', asset='TestSans-Regular.ttf'
)


def sha256_of(content: bytes) -> str:
    """Hash bytes as the catalog pins them."""
    return hashlib.sha256(content).hexdigest()


def font_file(*, content: bytes, sources: tuple[FontSource, ...]) -> FontFile:
    """Make a catalog file pinned to these bytes."""
    return FontFile(format='ttf', sha256=sha256_of(content), bytes=len(content), sources=sources)


def notice_artifact(*, content: bytes = NOTICE_CONTENT) -> LicenseArtifact:
    """Make a fetched license artifact pinned to these bytes."""
    return LicenseArtifact(
        kind='notice', origin=NOTICE_ORIGIN, sha256=sha256_of(content), bytes=len(content)
    )


def font_entry(
    *,
    file: FontFile,
    font_id: str = 'test-sans-regular',
    artifacts: tuple[LicenseArtifact, ...] = (),
) -> FontEntry:
    """Make a face holding one file and these required artifacts."""
    return FontEntry(
        id=font_id,
        family='Test Sans',
        designer='Stand-in Designer',
        description='A stand-in face for the tests.',
        weight=400,
        italic=False,
        kinds=frozenset({'readable'}),
        scripts=frozenset({'Latn'}),
        license=FontLicense(spdx='OFL-1.1', text='OFL.txt'),
        files=(file,),
        required_artifacts=artifacts,
    )


def font_request(*, entry: FontEntry, tmp_path: Path) -> FontRequest:
    """Make the request a loader would get for a face's only file."""
    return FontRequest(
        catalog=FontCatalog(directory=tmp_path, fonts=(entry,)), entry=entry, file=entry.files[0]
    )


def zip_archive(*, members: dict[str, bytes]) -> bytes:
    """Build a release zip in memory holding these members."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, mode='w', compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in members.items():
            archive.writestr(name, content)
    return buffer.getvalue()


def url_of(source: FontSource) -> str:
    """Give the URL the fetcher asks for a source."""
    return download_url(source=source, file_format='ttf')


class SetCounter:
    """A seconds counter that reads what the test last set, plus a fixed step per read."""

    def __init__(self, *, step_per_read: float = 0.0) -> None:
        """Start at zero.

        Args:
            step_per_read: How far each read moves the counter on (0: it stays where it is set).
        """
        self.seconds = 0.0
        self.step_per_read = step_per_read
        self.reads = 0

    def __call__(self) -> float:
        self.reads += 1
        read = self.seconds
        self.seconds += self.step_per_read
        return read


class RecordedClients:
    """A client factory for the session that records each client and the context it was made in."""

    def __init__(self, *, hosts: FontHosts) -> None:
        """Make clients whose transport is these doubles."""
        self.hosts = hosts
        self.clients: list[FontClient] = []
        self.contexts: list[EngineContext] = []

    def __call__(self) -> FontClient:
        client = font_client(transport=self.hosts.transport())
        self.clients.append(client)
        self.contexts.append(current_context())
        return client


def make_session(
    *,
    clients: RecordedClients,
    requests: tuple[FontRequest, ...],
    root: Path,
    counter: SetCounter,
) -> FontDownloadSession:
    """Make a session over the doubles with the test's counter."""
    return FontDownloadSession(
        requests=requests, root=root, client_factory=clients, counter=counter
    )


def step_until_done(*, session: FontDownloadSession) -> list[FetchProgress]:
    """Step the session one loop iteration at a time until it is done.

    Returns:
        list[FetchProgress]: The progress after each step.
    """
    progress_after_steps: list[FetchProgress] = []
    for _step in range(STEP_LIMIT):
        if session.done:
            return progress_after_steps
        session.step(budget_seconds=0.0)
        progress_after_steps.append(session.progress)
    pytest.fail(f'the session was not done after {STEP_LIMIT} steps')


def step_until_a_body_waits_on_the_host(*, session: FontDownloadSession, hosts: FontHosts) -> None:
    """Step the session until a paced body waits for the test to release a chunk.

    Starting takes a few loop iterations (the session's tasks, the request, the redirect); after
    this each released chunk arrives in the next step.
    """
    for _step in range(STEP_LIMIT):
        if hosts.chunk_gates:
            return
        session.step(budget_seconds=0.0)
    pytest.fail(f'no body waited on the host after {STEP_LIMIT} steps')


def step_until_the_host_is_asked(*, session: FontDownloadSession, hosts: FontHosts) -> None:
    """Step the session until its first request has reached the hosts (its attempt has started)."""
    for _step in range(STEP_LIMIT):
        if hosts.requested:
            return
        session.step(budget_seconds=0.0)
    pytest.fail(f'nothing was asked of the hosts after {STEP_LIMIT} steps')


def release_and_step_until_done(
    *, session: FontDownloadSession, hosts: FontHosts
) -> list[FetchProgress]:
    """Release one paced chunk before each step until the session is done.

    Returns:
        list[FetchProgress]: The progress after each step.
    """
    progress_after_steps: list[FetchProgress] = []
    for _step in range(STEP_LIMIT):
        if session.done:
            return progress_after_steps
        hosts.release_chunk()
        session.step(budget_seconds=0.0)
        progress_after_steps.append(session.progress)
    pytest.fail(f'the session was not done after {STEP_LIMIT} steps')


def test_each_step_advances_a_paced_host_one_chunk_and_the_progress_follows(
    tmp_path: Path, mocker: MockerFixture
):
    """One released chunk per step: ``bytes_received`` climbs a chunk a step; the file is stored."""
    new_event_loop = mocker.spy(asyncio, 'new_event_loop')
    hosts = FontHosts(chunk_size=CHUNK_SIZE)
    hosts.pace_bodies()
    hosts.serve_jsdelivr(url=url_of(fontsource()), content=FONT_CONTENT)
    entry = font_entry(file=font_file(content=FONT_CONTENT, sources=(fontsource(),)))
    clients = RecordedClients(hosts=hosts)
    session = make_session(
        clients=clients,
        requests=(font_request(entry=entry, tmp_path=tmp_path),),
        root=tmp_path,
        counter=SetCounter(),
    )

    assert session.progress == FetchProgress(
        bytes_received=0, bytes_needed=len(FONT_CONTENT), fonts_done=0, fonts_needed=1, waiting=True
    )
    step_until_a_body_waits_on_the_host(session=session, hosts=hosts)
    assert session.progress.bytes_received == 0
    assert session.progress.waiting
    for chunks in range(1, len(FONT_CONTENT) // CHUNK_SIZE + 1):
        hosts.release_chunk()
        session.step(budget_seconds=0.0)
        assert session.progress.bytes_received == chunks * CHUNK_SIZE
        assert not session.progress.waiting
    step_until_done(session=session)

    assert session.progress == FetchProgress(
        bytes_received=len(FONT_CONTENT),
        bytes_needed=len(FONT_CONTENT),
        fonts_done=1,
        fonts_needed=1,
        waiting=False,
    )
    assert session.unavailable == ()
    stored = cached_font_path(root=tmp_path, entry=entry, file=entry.files[0])
    assert stored.read_bytes() == FONT_CONTENT
    assert clients.clients[0].is_closed
    new_event_loop.assert_called_once()
    assert new_event_loop.spy_return.is_closed()


def test_waiting_turns_true_again_after_a_step_in_which_no_byte_arrived(tmp_path: Path):
    """``waiting`` describes the last step: a byte then none is waiting again."""
    hosts = FontHosts(chunk_size=CHUNK_SIZE)
    hosts.pace_bodies()
    hosts.serve_jsdelivr(url=url_of(fontsource()), content=FONT_CONTENT)
    entry = font_entry(file=font_file(content=FONT_CONTENT, sources=(fontsource(),)))
    session = make_session(
        clients=RecordedClients(hosts=hosts),
        requests=(font_request(entry=entry, tmp_path=tmp_path),),
        root=tmp_path,
        counter=SetCounter(),
    )

    step_until_a_body_waits_on_the_host(session=session, hosts=hosts)
    hosts.release_chunk()
    session.step(budget_seconds=0.0)
    assert not session.progress.waiting
    session.step(budget_seconds=0.0)
    assert session.progress.waiting
    session.close()


def test_a_zip_asset_shared_by_two_fonts_counts_once_and_the_bar_reaches_exactly_the_total(
    tmp_path: Path,
):
    """Two members of one release zip: the total is the zip's size once, and is reached exactly."""
    archive = zip_archive(members={'a/Regular.ttf': FONT_CONTENT, 'a/Bold.ttf': OTHER_FONT_CONTENT})

    def zip_source(*, member: str) -> GithubZipSource:
        return GithubZipSource(
            kind='github-zip', repository='example/test-sans', tag='v1.0', asset='TestSans.zip',
            member=member, asset_sha256=sha256_of(archive), asset_bytes=len(archive),
        )  # fmt: skip

    hosts = FontHosts(chunk_size=CHUNK_SIZE)
    hosts.serve_github_asset(url=url_of(zip_source(member='a/Regular.ttf')), content=archive)
    regular = font_entry(
        font_id='test-sans-regular',
        file=font_file(content=FONT_CONTENT, sources=(zip_source(member='a/Regular.ttf'),)),
    )
    bold = font_entry(
        font_id='test-sans-bold',
        file=font_file(content=OTHER_FONT_CONTENT, sources=(zip_source(member='a/Bold.ttf'),)),
    )
    session = make_session(
        clients=RecordedClients(hosts=hosts),
        requests=(
            font_request(entry=regular, tmp_path=tmp_path),
            font_request(entry=bold, tmp_path=tmp_path),
        ),
        root=tmp_path,
        counter=SetCounter(),
    )

    assert session.progress.bytes_needed == len(archive)
    progress_after_steps = step_until_done(session=session)

    assert all(progress.bytes_received <= len(archive) for progress in progress_after_steps)
    assert session.progress.bytes_received == session.progress.bytes_needed == len(archive)
    assert session.progress.fonts_done == 2
    assert cached_font_path(root=tmp_path, entry=bold, file=bold.files[0]).is_file()
    assert cached_font_path(root=tmp_path, entry=regular, file=regular.files[0]).is_file()


def shared_zip_requests(
    *, archive: bytes, tmp_path: Path
) -> tuple[str, tuple[FontRequest, FontRequest]]:
    """Make two faces whose only source is a member of the same release zip.

    Returns:
        tuple[str, tuple[FontRequest, FontRequest]]: The zip's URL and the two requests.
    """

    def zip_source(*, member: str) -> GithubZipSource:
        return GithubZipSource(
            kind='github-zip', repository='example/test-sans', tag='v1.0', asset='TestSans.zip',
            member=member, asset_sha256=sha256_of(archive), asset_bytes=len(archive),
        )  # fmt: skip

    regular = font_entry(
        font_id='test-sans-regular',
        file=font_file(content=FONT_CONTENT, sources=(zip_source(member='a/Regular.ttf'),)),
    )
    bold = font_entry(
        font_id='test-sans-bold',
        file=font_file(content=OTHER_FONT_CONTENT, sources=(zip_source(member='a/Bold.ttf'),)),
    )
    return url_of(zip_source(member='a/Regular.ttf')), (
        font_request(entry=regular, tmp_path=tmp_path),
        font_request(entry=bold, tmp_path=tmp_path),
    )


def test_a_member_waiting_on_a_shared_zip_finished_just_before_the_deadline_is_stored(
    tmp_path: Path,
):
    """The zip's download ends at 59.9 s; the deadline passes before the waiting member wakes.

    The member waiting on another's download of the same zip never spends its own deadline: the
    archive's one download is what the deadline watches.
    """
    archive = zip_archive(members={'a/Regular.ttf': FONT_CONTENT, 'a/Bold.ttf': OTHER_FONT_CONTENT})
    url, requests = shared_zip_requests(archive=archive, tmp_path=tmp_path)
    hosts = FontHosts(chunk_size=CHUNK_SIZE)
    hosts.pace_bodies()
    hosts.serve_github_asset(url=url, content=archive)
    counter = SetCounter()
    clients = RecordedClients(hosts=hosts)
    session = make_session(clients=clients, requests=requests, root=tmp_path, counter=counter)

    step_until_a_body_waits_on_the_host(session=session, hosts=hosts)
    counter.seconds = SOURCE_DEADLINE_SECONDS - 0.1
    for _step in range(STEP_LIMIT):
        if clients.clients[0].asset_contents:
            break
        hosts.release_chunk()
        session.step(budget_seconds=0.0)
    assert clients.clients[0].asset_contents
    counter.seconds = SOURCE_DEADLINE_SECONDS
    step_until_done(session=session)

    assert session.unavailable == ()
    for request in requests:
        assert cached_font_path(root=tmp_path, entry=request.entry, file=request.file).is_file()


def test_an_abandoned_shared_zip_fails_every_member_and_is_downloaded_once(tmp_path: Path):
    """The zip's host goes silent: at the deadline both faces fail with its reason, asked once."""
    archive = zip_archive(members={'a/Regular.ttf': FONT_CONTENT, 'a/Bold.ttf': OTHER_FONT_CONTENT})
    url, requests = shared_zip_requests(archive=archive, tmp_path=tmp_path)
    hosts = FontHosts(chunk_size=CHUNK_SIZE)
    hosts.stall_body(url=url)
    counter = SetCounter()
    session = make_session(
        clients=RecordedClients(hosts=hosts), requests=requests, root=tmp_path, counter=counter
    )

    step_until_the_host_is_asked(session=session, hosts=hosts)
    counter.seconds = SOURCE_DEADLINE_SECONDS
    step_until_done(session=session)

    assert sorted(failure.font_id for failure in session.unavailable) == [
        'test-sans-bold',
        'test-sans-regular',
    ]
    for failure in session.unavailable:
        (reason,) = failure.reasons
        assert url in reason
        assert f'{SOURCE_DEADLINE_SECONDS:g} s' in reason
    assert hosts.requested == [url]
    assert all(response.is_closed for response in hosts.responses)


def test_a_failed_attempt_then_a_good_source_never_shows_more_than_the_total(tmp_path: Path):
    """A whole body with a wrong hash, then the right one: the bar is clamped, then exactly full."""
    changed = bytes([FONT_CONTENT[0] ^ 1]) + FONT_CONTENT[1:]
    hosts = FontHosts(chunk_size=CHUNK_SIZE)
    hosts.pace_bodies()
    hosts.serve_jsdelivr(url=url_of(fontsource()), content=changed)
    hosts.serve_github_asset(url=url_of(GITHUB), content=FONT_CONTENT)
    entry = font_entry(file=font_file(content=FONT_CONTENT, sources=(fontsource(), GITHUB)))
    session = make_session(
        clients=RecordedClients(hosts=hosts),
        requests=(font_request(entry=entry, tmp_path=tmp_path),),
        root=tmp_path,
        counter=SetCounter(),
    )

    progress_after_steps = release_and_step_until_done(session=session, hosts=hosts)

    assert hosts.chunks_served == 2 * len(FONT_CONTENT) // CHUNK_SIZE
    assert all(progress.bytes_received <= len(FONT_CONTENT) for progress in progress_after_steps)
    assert session.progress.bytes_received == session.progress.bytes_needed == len(FONT_CONTENT)
    assert session.unavailable == ()


def test_fetched_artifacts_are_counted_in_the_total_and_stored_with_the_file(tmp_path: Path):
    """A face's fetched artifact is part of the download: counted, fetched, stored, verified."""
    hosts = FontHosts(chunk_size=CHUNK_SIZE)
    hosts.serve_jsdelivr(url=url_of(fontsource()), content=FONT_CONTENT)
    hosts.serve_jsdelivr(url=NOTICE_ORIGIN, content=NOTICE_CONTENT)
    entry = font_entry(
        file=font_file(content=FONT_CONTENT, sources=(fontsource(),)),
        artifacts=(notice_artifact(),),
    )
    session = make_session(
        clients=RecordedClients(hosts=hosts),
        requests=(font_request(entry=entry, tmp_path=tmp_path),),
        root=tmp_path,
        counter=SetCounter(),
    )

    assert session.progress.bytes_needed == len(FONT_CONTENT) + len(NOTICE_CONTENT)
    step_until_done(session=session)

    assert session.progress.bytes_received == len(FONT_CONTENT) + len(NOTICE_CONTENT)
    assert missing_artifacts(entry=entry, root=tmp_path, directory=tmp_path) == ()
    assert cached_font_path(root=tmp_path, entry=entry, file=entry.files[0]).is_file()


def test_an_artifact_already_in_the_cache_is_neither_counted_nor_fetched(tmp_path: Path):
    """Only what is missing is planned: a verified cached artifact is left alone."""
    hosts = FontHosts(chunk_size=CHUNK_SIZE)
    hosts.serve_jsdelivr(url=url_of(fontsource()), content=FONT_CONTENT)
    artifact = notice_artifact()
    entry = font_entry(
        file=font_file(content=FONT_CONTENT, sources=(fontsource(),)), artifacts=(artifact,)
    )
    cached_artifact = fetched_artifact_path(root=tmp_path, entry=entry, artifact=artifact)
    cached_artifact.parent.mkdir(parents=True)
    cached_artifact.write_bytes(NOTICE_CONTENT)
    session = make_session(
        clients=RecordedClients(hosts=hosts),
        requests=(font_request(entry=entry, tmp_path=tmp_path),),
        root=tmp_path,
        counter=SetCounter(),
    )

    assert session.progress.bytes_needed == len(FONT_CONTENT)
    step_until_done(session=session)

    assert hosts.requested == [url_of(fontsource())]


def test_a_file_already_in_the_cache_is_neither_counted_nor_fetched(tmp_path: Path):
    """A face whose file is cached but whose artifact is not fetches the artifact only."""
    hosts = FontHosts(chunk_size=CHUNK_SIZE)
    hosts.serve_jsdelivr(url=url_of(fontsource()), content=FONT_CONTENT)
    hosts.serve_jsdelivr(url=NOTICE_ORIGIN, content=NOTICE_CONTENT)
    entry = font_entry(
        file=font_file(content=FONT_CONTENT, sources=(fontsource(),)),
        artifacts=(notice_artifact(),),
    )
    cached_file = cached_font_path(root=tmp_path, entry=entry, file=entry.files[0])
    cached_file.parent.mkdir(parents=True)
    cached_file.write_bytes(FONT_CONTENT)
    session = make_session(
        clients=RecordedClients(hosts=hosts),
        requests=(font_request(entry=entry, tmp_path=tmp_path),),
        root=tmp_path,
        counter=SetCounter(),
    )

    assert session.progress.bytes_needed == len(NOTICE_CONTENT)
    step_until_done(session=session)

    assert hosts.requested == [NOTICE_ORIGIN]
    assert session.unavailable == ()
    assert missing_artifacts(entry=entry, root=tmp_path, directory=tmp_path) == ()
    assert cached_file.read_bytes() == FONT_CONTENT


def test_one_artifact_two_faces_need_is_downloaded_once_and_stored_for_each(tmp_path: Path):
    """Regular and Bold sharing a NOTICE: one download, counted once, kept for both faces."""
    hosts = FontHosts(chunk_size=CHUNK_SIZE)
    hosts.serve_jsdelivr(url=url_of(fontsource()), content=FONT_CONTENT)
    hosts.serve_jsdelivr(
        url=url_of(fontsource(font_id='test-sans-bold')), content=OTHER_FONT_CONTENT
    )
    hosts.serve_jsdelivr(url=NOTICE_ORIGIN, content=NOTICE_CONTENT)
    regular = font_entry(
        font_id='test-sans-regular',
        file=font_file(content=FONT_CONTENT, sources=(fontsource(),)),
        artifacts=(notice_artifact(),),
    )
    bold = font_entry(
        font_id='test-sans-bold',
        file=font_file(content=OTHER_FONT_CONTENT, sources=(fontsource(font_id='test-sans-bold'),)),
        artifacts=(notice_artifact(),),
    )
    session = make_session(
        clients=RecordedClients(hosts=hosts),
        requests=(
            font_request(entry=regular, tmp_path=tmp_path),
            font_request(entry=bold, tmp_path=tmp_path),
        ),
        root=tmp_path,
        counter=SetCounter(),
    )

    expected_total = len(FONT_CONTENT) + len(OTHER_FONT_CONTENT) + len(NOTICE_CONTENT)
    assert session.progress.bytes_needed == expected_total
    step_until_done(session=session)

    assert hosts.requested.count(NOTICE_ORIGIN) == 1
    assert session.progress.bytes_received == expected_total
    assert missing_artifacts(entry=regular, root=tmp_path, directory=tmp_path) == ()
    assert missing_artifacts(entry=bold, root=tmp_path, directory=tmp_path) == ()


def test_a_page_plans_the_first_source_it_can_read(
    mocker: MockerFixture, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    """A release zip on github.com first, a jsDelivr file second: a page fetches the second.

    So its progress total is the file's size, not the zip's (the desktop's total is the zip's).
    """
    release_zip = GithubZipSource(
        kind='github-zip',
        repository='example/test-sans',
        tag='v1.0',
        asset='TestSans.zip',
        member='TestSans-Regular.ttf',
        asset_sha256=sha256_of(b'a release zip'),
        asset_bytes=50 * len(FONT_CONTENT),
    )
    entry = font_entry(file=font_file(content=FONT_CONTENT, sources=(release_zip, fontsource())))
    requests = (font_request(entry=entry, tmp_path=tmp_path),)

    desktop = FontDownloadSession(requests=requests, root=tmp_path, client_factory=mocker.Mock())
    monkeypatch.setattr(sys, 'platform', BROWSER_PLATFORM)
    browser = FontDownloadSession(requests=requests, root=tmp_path, client_factory=mocker.Mock())

    assert desktop.progress.bytes_needed == 50 * len(FONT_CONTENT)
    assert browser.progress.bytes_needed == len(FONT_CONTENT)
    desktop.close()
    browser.close()


def test_bundled_sources_are_neither_planned_nor_fetched(tmp_path: Path):
    """A bundled source before a remote one is skipped; a file with nothing remote fails."""
    hosts = FontHosts(chunk_size=CHUNK_SIZE)
    hosts.serve_jsdelivr(url=url_of(fontsource()), content=FONT_CONTENT)
    bundled = BundledSource(kind='bundled', path='test-sans/TestSans.ttf')
    regular = font_entry(file=font_file(content=FONT_CONTENT, sources=(bundled, fontsource())))
    bold = font_entry(
        font_id='test-sans-bold', file=font_file(content=OTHER_FONT_CONTENT, sources=(bundled,))
    )
    session = make_session(
        clients=RecordedClients(hosts=hosts),
        requests=(
            font_request(entry=regular, tmp_path=tmp_path),
            font_request(entry=bold, tmp_path=tmp_path),
        ),
        root=tmp_path,
        counter=SetCounter(),
    )

    assert session.progress.bytes_needed == len(FONT_CONTENT)
    step_until_done(session=session)

    (failure,) = session.unavailable
    assert failure.reasons == (NO_REMOTE_SOURCE,)
    assert cached_font_path(root=tmp_path, entry=regular, file=regular.files[0]).is_file()


def test_a_stalled_host_is_abandoned_at_the_source_deadline_and_the_next_source_answers(
    tmp_path: Path,
):
    """A body that never ends is given up at the deadline, read from the session's counter."""
    hosts = FontHosts(chunk_size=CHUNK_SIZE)
    hosts.stall_body(url=url_of(fontsource()))
    hosts.serve_github_asset(url=url_of(GITHUB), content=FONT_CONTENT)
    entry = font_entry(file=font_file(content=FONT_CONTENT, sources=(fontsource(), GITHUB)))
    counter = SetCounter()
    session = make_session(
        clients=RecordedClients(hosts=hosts),
        requests=(font_request(entry=entry, tmp_path=tmp_path),),
        root=tmp_path,
        counter=counter,
    )

    step_until_the_host_is_asked(session=session, hosts=hosts)
    counter.seconds = SOURCE_DEADLINE_SECONDS - 0.001
    for _step in range(5):
        session.step(budget_seconds=0.0)
    assert not session.done
    assert session.progress.waiting
    assert hosts.requested == [url_of(fontsource())]
    counter.seconds = SOURCE_DEADLINE_SECONDS
    step_until_done(session=session)

    assert session.unavailable == ()
    assert cached_font_path(root=tmp_path, entry=entry, file=entry.files[0]).is_file()
    assert all(response.is_closed for response in hosts.responses)


def test_a_host_that_never_answers_makes_the_font_unavailable_and_it_is_named_once(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
):
    """The only source stalls: past the deadline the font fails, logged once (INFO) with the reason.

    INFO, never WARNING (rule 8): the loader's outcome is the one WARNING or ERROR a face gets.
    """
    hosts = FontHosts(chunk_size=CHUNK_SIZE)
    hosts.stall_body(url=url_of(fontsource()))
    entry = font_entry(file=font_file(content=FONT_CONTENT, sources=(fontsource(),)))
    counter = SetCounter()
    clients = RecordedClients(hosts=hosts)
    session = make_session(
        clients=clients,
        requests=(font_request(entry=entry, tmp_path=tmp_path),),
        root=tmp_path,
        counter=counter,
    )

    step_until_the_host_is_asked(session=session, hosts=hosts)
    counter.seconds = SOURCE_DEADLINE_SECONDS
    with caplog.at_level(logging.INFO, logger='game.fonts'):
        step_until_done(session=session)

    assert records_naming(caplog=caplog, font_id='test-sans-regular') == [logging.INFO]
    (failure,) = session.unavailable
    assert failure.font_id == 'test-sans-regular'
    (reason,) = failure.reasons
    assert url_of(fontsource()) in reason
    assert f'{SOURCE_DEADLINE_SECONDS:g} s' in reason
    assert session.progress.fonts_done == 1
    assert not cached_font_path(root=tmp_path, entry=entry, file=entry.files[0]).exists()
    assert clients.clients[0].is_closed
    assert all(response.is_closed for response in hosts.responses)


def test_a_font_whose_artifact_fails_is_unavailable_and_its_file_is_not_left_usable(
    tmp_path: Path,
):
    """The file arrives but its NOTICE is missing upstream: nothing of the face is stored."""
    hosts = FontHosts(chunk_size=CHUNK_SIZE)
    hosts.serve_jsdelivr(url=url_of(fontsource()), content=FONT_CONTENT)
    entry = font_entry(
        file=font_file(content=FONT_CONTENT, sources=(fontsource(),)),
        artifacts=(notice_artifact(),),
    )
    session = make_session(
        clients=RecordedClients(hosts=hosts),
        requests=(font_request(entry=entry, tmp_path=tmp_path),),
        root=tmp_path,
        counter=SetCounter(),
    )

    step_until_done(session=session)

    (failure,) = session.unavailable
    assert failure.file == notice_artifact()
    assert 'HTTP 404' in failure.reasons[0]
    assert not cached_font_path(root=tmp_path, entry=entry, file=entry.files[0]).exists()


def test_a_font_failing_twice_is_named_in_one_record_with_every_reason(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
):
    """The file and its artifact both fail: one record (INFO) names the font and both reasons."""
    hosts = FontHosts(chunk_size=CHUNK_SIZE)
    entry = font_entry(
        file=font_file(content=FONT_CONTENT, sources=(fontsource(),)),
        artifacts=(notice_artifact(),),
    )
    session = make_session(
        clients=RecordedClients(hosts=hosts),
        requests=(font_request(entry=entry, tmp_path=tmp_path),),
        root=tmp_path,
        counter=SetCounter(),
    )

    with caplog.at_level(logging.INFO, logger='game.fonts'):
        step_until_done(session=session)

    assert len(session.unavailable) == 2
    (record,) = [
        record
        for record in caplog.records
        if record.name == 'game.fonts' and 'test-sans-regular' in record.getMessage()
    ]
    assert record.levelno == logging.INFO
    message = record.getMessage()
    assert message.count('test-sans-regular') == 1
    assert url_of(fontsource()) in message
    assert NOTICE_ORIGIN in message


def test_a_cache_folder_that_cannot_be_written_makes_the_font_unavailable(tmp_path: Path):
    """The bytes arrive but the root is a file, not a folder: the font fails with the reason."""
    root = tmp_path / 'not-a-folder'
    root.write_bytes(b'')
    hosts = FontHosts(chunk_size=CHUNK_SIZE)
    hosts.serve_jsdelivr(url=url_of(fontsource()), content=FONT_CONTENT)
    entry = font_entry(file=font_file(content=FONT_CONTENT, sources=(fontsource(),)))
    session = make_session(
        clients=RecordedClients(hosts=hosts),
        requests=(font_request(entry=entry, tmp_path=tmp_path),),
        root=root,
        counter=SetCounter(),
    )

    step_until_done(session=session)

    (failure,) = session.unavailable
    assert 'could not be stored' in failure.reasons[0]


def test_close_before_done_closes_the_client_and_later_steps_do_nothing(
    tmp_path: Path, mocker: MockerFixture
):
    """Closing mid-download ends the work: the client and loop are closed, the session not done."""
    new_event_loop = mocker.spy(asyncio, 'new_event_loop')
    hosts = FontHosts(chunk_size=CHUNK_SIZE)
    hosts.stall_body(url=url_of(fontsource()))
    entry = font_entry(file=font_file(content=FONT_CONTENT, sources=(fontsource(),)))
    clients = RecordedClients(hosts=hosts)
    session = make_session(
        clients=clients,
        requests=(font_request(entry=entry, tmp_path=tmp_path),),
        root=tmp_path,
        counter=SetCounter(),
    )

    session.step(budget_seconds=0.0)
    session.close()
    session.close()
    session.step(budget_seconds=0.0)

    assert clients.clients[0].is_closed
    assert not session.done
    assert all(response.is_closed for response in hosts.responses)
    new_event_loop.assert_called_once()
    assert new_event_loop.spy_return.is_closed()


def test_close_before_the_first_step_opens_nothing(tmp_path: Path):
    """A session closed unstepped never made a client."""
    hosts = FontHosts(chunk_size=CHUNK_SIZE)
    entry = font_entry(file=font_file(content=FONT_CONTENT, sources=(fontsource(),)))
    clients = RecordedClients(hosts=hosts)
    session = make_session(
        clients=clients,
        requests=(font_request(entry=entry, tmp_path=tmp_path),),
        root=tmp_path,
        counter=SetCounter(),
    )

    session.close()

    assert clients.clients == []


def test_an_unexpected_error_closes_the_session_and_propagates(
    tmp_path: Path, mocker: MockerFixture
):
    """A bug while storing is raised from ``step``, after the client and loop are closed."""
    mocker.patch(
        'glitchygames.fonts.session.store_fetched', side_effect=LookupError('a bug in storing')
    )
    new_event_loop = mocker.spy(asyncio, 'new_event_loop')
    hosts = FontHosts(chunk_size=CHUNK_SIZE)
    hosts.serve_jsdelivr(url=url_of(fontsource()), content=FONT_CONTENT)
    entry = font_entry(file=font_file(content=FONT_CONTENT, sources=(fontsource(),)))
    clients = RecordedClients(hosts=hosts)
    session = make_session(
        clients=clients,
        requests=(font_request(entry=entry, tmp_path=tmp_path),),
        root=tmp_path,
        counter=SetCounter(),
    )

    with pytest.RaisesGroup(pytest.RaisesExc(LookupError, match='a bug in storing')):
        step_until_done(session=session)

    assert clients.clients[0].is_closed
    assert not session.done
    new_event_loop.assert_called_once()
    assert new_event_loop.spy_return.is_closed()


def test_a_step_with_a_budget_runs_until_done_while_the_counter_is_inside_it(tmp_path: Path):
    """A counter that stays inside the budget: one step runs the whole download."""
    hosts = FontHosts(chunk_size=CHUNK_SIZE)
    hosts.serve_jsdelivr(url=url_of(fontsource()), content=FONT_CONTENT)
    entry = font_entry(file=font_file(content=FONT_CONTENT, sources=(fontsource(),)))
    session = make_session(
        clients=RecordedClients(hosts=hosts),
        requests=(font_request(entry=entry, tmp_path=tmp_path),),
        root=tmp_path,
        counter=SetCounter(),
    )

    session.step(budget_seconds=1.0)

    assert session.done


def test_a_step_returns_once_its_budget_is_used_though_nothing_arrived(tmp_path: Path):
    """A host sending nothing never holds a step past its budget."""
    hosts = FontHosts(chunk_size=CHUNK_SIZE)
    hosts.pace_bodies()
    hosts.serve_jsdelivr(url=url_of(fontsource()), content=FONT_CONTENT)
    entry = font_entry(file=font_file(content=FONT_CONTENT, sources=(fontsource(),)))
    counter = SetCounter(step_per_read=0.5)
    session = make_session(
        clients=RecordedClients(hosts=hosts),
        requests=(font_request(entry=entry, tmp_path=tmp_path),),
        root=tmp_path,
        counter=counter,
    )

    session.step(budget_seconds=1.0)

    # Once as the step starts, then once after each iteration: 0.5 s, then 1.0 s, which uses
    # the budget. The two iterations only start the session's tasks, so no attempt reads it.
    assert counter.reads == 3
    assert not session.done
    session.close()


def test_the_async_path_completes_over_awaited_ticks_in_the_creating_context(tmp_path: Path):
    """On a running loop the session's task advances with the caller's awaited ticks."""
    hosts = FontHosts(chunk_size=CHUNK_SIZE)
    hosts.pace_bodies()
    hosts.serve_jsdelivr(url=url_of(fontsource()), content=FONT_CONTENT)
    entry = font_entry(file=font_file(content=FONT_CONTENT, sources=(fontsource(),)))
    clients = RecordedClients(hosts=hosts)
    game_context = EngineContext(name='font session game')
    with game_context.active():
        session = make_session(
            clients=clients,
            requests=(font_request(entry=entry, tmp_path=tmp_path),),
            root=tmp_path,
            counter=SetCounter(),
        )

    async def run_ticks() -> int:
        session.start_on_running_loop()
        ticks = 0
        while not session.done and ticks < STEP_LIMIT:
            hosts.release_chunk()
            session.step(budget_seconds=0.0)
            await asyncio.sleep(0)
            ticks += 1
        return ticks

    ticks = asyncio.run(run_ticks())

    assert session.done
    assert ticks > len(FONT_CONTENT) // CHUNK_SIZE
    assert clients.contexts == [game_context]
    assert clients.clients[0].is_closed
    assert cached_font_path(root=tmp_path, entry=entry, file=entry.files[0]).is_file()
    session.close()


def test_the_async_path_abandons_a_stalled_source_at_the_deadline(tmp_path: Path):
    """``step`` on a running loop enforces the deadline; the loop's ticks do the rest."""
    hosts = FontHosts(chunk_size=CHUNK_SIZE)
    hosts.stall_body(url=url_of(fontsource()))
    entry = font_entry(file=font_file(content=FONT_CONTENT, sources=(fontsource(),)))
    counter = SetCounter()
    session = make_session(
        clients=RecordedClients(hosts=hosts),
        requests=(font_request(entry=entry, tmp_path=tmp_path),),
        root=tmp_path,
        counter=counter,
    )

    async def run_ticks() -> None:
        session.start_on_running_loop()
        for _tick in range(STEP_LIMIT):
            if hosts.requested:
                break
            await asyncio.sleep(0)
        counter.seconds = SOURCE_DEADLINE_SECONDS
        for _tick in range(STEP_LIMIT):
            if session.done:
                return
            session.step(budget_seconds=0.0)
            await asyncio.sleep(0)

    asyncio.run(run_ticks())

    assert session.done
    assert len(session.unavailable) == 1
    assert all(response.is_closed for response in hosts.responses)


def test_closing_on_a_running_loop_cancels_the_downloads(tmp_path: Path):
    """``close`` on the async path cancels the task; the running loop finishes it."""
    hosts = FontHosts(chunk_size=CHUNK_SIZE)
    hosts.stall_body(url=url_of(fontsource()))
    entry = font_entry(file=font_file(content=FONT_CONTENT, sources=(fontsource(),)))
    clients = RecordedClients(hosts=hosts)
    session = make_session(
        clients=clients,
        requests=(font_request(entry=entry, tmp_path=tmp_path),),
        root=tmp_path,
        counter=SetCounter(),
    )

    async def start_then_close() -> None:
        session.start_on_running_loop()
        for _tick in range(3):
            await asyncio.sleep(0)
        session.close()
        for _tick in range(10):
            await asyncio.sleep(0)

    asyncio.run(start_then_close())

    assert not session.done
    assert clients.clients[0].is_closed


def test_a_session_starts_only_once(tmp_path: Path):
    """A stepped session cannot also start on a running loop, nor a started one twice."""
    hosts = FontHosts(chunk_size=CHUNK_SIZE)
    hosts.pace_bodies()
    hosts.serve_jsdelivr(url=url_of(fontsource()), content=FONT_CONTENT)
    entry = font_entry(file=font_file(content=FONT_CONTENT, sources=(fontsource(),)))
    stepped = make_session(
        clients=RecordedClients(hosts=hosts),
        requests=(font_request(entry=entry, tmp_path=tmp_path),),
        root=tmp_path,
        counter=SetCounter(),
    )
    stepped.step(budget_seconds=0.0)

    async def start_twice() -> None:
        with pytest.raises(RuntimeError, match='already started'):
            stepped.start_on_running_loop()
        started = make_session(
            clients=RecordedClients(hosts=hosts),
            requests=(font_request(entry=entry, tmp_path=tmp_path),),
            root=tmp_path,
            counter=SetCounter(),
        )
        started.start_on_running_loop()
        await asyncio.sleep(0)
        with pytest.raises(RuntimeError, match='already started'):
            started.start_on_running_loop()
        started.close()

    asyncio.run(start_twice())
    stepped.close()


def test_a_closed_session_refuses_to_start_on_a_running_loop(tmp_path: Path):
    """``start_on_running_loop`` after ``close`` is refused: nothing is downloaded."""
    hosts = FontHosts(chunk_size=CHUNK_SIZE)
    hosts.serve_jsdelivr(url=url_of(fontsource()), content=FONT_CONTENT)
    entry = font_entry(file=font_file(content=FONT_CONTENT, sources=(fontsource(),)))
    clients = RecordedClients(hosts=hosts)
    session = make_session(
        clients=clients,
        requests=(font_request(entry=entry, tmp_path=tmp_path),),
        root=tmp_path,
        counter=SetCounter(),
    )
    session.close()

    async def start_after_close() -> None:
        with pytest.raises(RuntimeError, match='closed'):
            session.start_on_running_loop()
        await asyncio.sleep(0)

    asyncio.run(start_after_close())

    assert clients.clients == []
    assert hosts.requested == []


def test_stepping_inside_a_running_loop_before_starting_there_is_refused_at_once(
    tmp_path: Path, mocker: MockerFixture
):
    """Misuse on a running loop is named, no private loop is made, and close still works."""
    new_event_loop = mocker.spy(asyncio, 'new_event_loop')
    hosts = FontHosts(chunk_size=CHUNK_SIZE)
    entry = font_entry(file=font_file(content=FONT_CONTENT, sources=(fontsource(),)))
    clients = RecordedClients(hosts=hosts)
    session = make_session(
        clients=clients,
        requests=(font_request(entry=entry, tmp_path=tmp_path),),
        root=tmp_path,
        counter=SetCounter(),
    )

    async def step_on_the_running_loop() -> None:
        with pytest.raises(RuntimeError, match='start_on_running_loop'):
            session.step(budget_seconds=0.0)
        await asyncio.sleep(0)

    asyncio.run(step_on_the_running_loop())
    session.close()

    new_event_loop.assert_not_called()
    assert clients.clients == []


# The browser's platform (decision 13: no thread there; the page's fetch looks hosts up)
BROWSER = BROWSER_PLATFORM


def host_lookup_threads() -> list[str]:
    """Name the session's host-lookup threads now running.

    Returns:
        list[str]: Their names.
    """
    return [
        thread.name
        for thread in threading.enumerate()
        if thread.name.startswith(HOST_LOOKUP_THREAD_PREFIX)
    ]


def test_in_the_browser_the_session_makes_no_executor_and_runs_on_the_running_loop(
    tmp_path: Path, mocker: MockerFixture, monkeypatch: pytest.MonkeyPatch
):
    """Decision 13: under Emscripten no executor is made; awaited ticks advance the downloads."""
    monkeypatch.setattr(sys, 'platform', BROWSER)
    executors = mocker.patch(
        'glitchygames.fonts.session.ThreadPoolExecutor',
        side_effect=AssertionError('the browser session made an executor'),
    )
    new_event_loop = mocker.spy(asyncio, 'new_event_loop')
    hosts = FontHosts(chunk_size=CHUNK_SIZE)
    hosts.pace_bodies()
    hosts.serve_jsdelivr(url=url_of(fontsource()), content=FONT_CONTENT)
    entry = font_entry(file=font_file(content=FONT_CONTENT, sources=(fontsource(),)))
    clients = RecordedClients(hosts=hosts)
    session = make_session(
        clients=clients,
        requests=(font_request(entry=entry, tmp_path=tmp_path),),
        root=tmp_path,
        counter=SetCounter(),
    )

    async def run_ticks() -> tuple[asyncio.AbstractEventLoop, asyncio.AbstractEventLoop, int]:
        started_on = asyncio.get_running_loop()
        session.start_on_running_loop()
        ticks = 0
        while not session.done and ticks < STEP_LIMIT:
            hosts.release_chunk()
            session.step(budget_seconds=0.0)
            await asyncio.sleep(0)
            ticks += 1
        return started_on, asyncio.get_running_loop(), ticks

    started_on, ended_on, ticks = asyncio.run(run_ticks())
    session.close()

    assert session.done
    assert started_on is ended_on
    assert ticks > len(FONT_CONTENT) // CHUNK_SIZE
    executors.assert_not_called()
    # The ticks ran on asyncio.run's loop; the session made no loop of its own
    new_event_loop.assert_not_called()
    assert host_lookup_threads() == []
    assert cached_font_path(root=tmp_path, entry=entry, file=entry.files[0]).is_file()


def test_in_the_browser_a_session_never_runs_a_private_loop(
    tmp_path: Path, mocker: MockerFixture, monkeypatch: pytest.MonkeyPatch
):
    """A private loop needs the lookup thread: the browser refuses it before making anything."""
    monkeypatch.setattr(sys, 'platform', BROWSER)
    executors = mocker.patch('glitchygames.fonts.session.ThreadPoolExecutor')
    new_event_loop = mocker.spy(asyncio, 'new_event_loop')
    hosts = FontHosts(chunk_size=CHUNK_SIZE)
    entry = font_entry(file=font_file(content=FONT_CONTENT, sources=(fontsource(),)))
    clients = RecordedClients(hosts=hosts)
    session = make_session(
        clients=clients,
        requests=(font_request(entry=entry, tmp_path=tmp_path),),
        root=tmp_path,
        counter=SetCounter(),
    )

    with pytest.raises(RuntimeError, match='start_on_running_loop'):
        session.step(budget_seconds=0.0)
    session.close()

    executors.assert_not_called()
    new_event_loop.assert_not_called()
    assert clients.clients == []


def test_on_the_desktop_the_lookup_executor_is_made_only_with_the_private_loop(
    tmp_path: Path, mocker: MockerFixture
):
    """The other branch: a desktop session makes its executor when it first steps, not before."""
    executors = mocker.spy(sys.modules['glitchygames.fonts.session'], 'ThreadPoolExecutor')
    hosts = FontHosts(chunk_size=CHUNK_SIZE)
    hosts.serve_jsdelivr(url=url_of(fontsource()), content=FONT_CONTENT)
    entry = font_entry(file=font_file(content=FONT_CONTENT, sources=(fontsource(),)))
    session = make_session(
        clients=RecordedClients(hosts=hosts),
        requests=(font_request(entry=entry, tmp_path=tmp_path),),
        root=tmp_path,
        counter=SetCounter(),
    )

    assert executors.call_count == 0
    step_until_done(session=session)

    assert executors.call_count == 1
    assert session.done


def test_closing_inside_a_running_loop_a_session_stepped_outside_is_refused(
    tmp_path: Path, mocker: MockerFixture
):
    """A private loop exists: closing from inside another running loop is named, not half done."""
    new_event_loop = mocker.spy(asyncio, 'new_event_loop')
    hosts = FontHosts(chunk_size=CHUNK_SIZE)
    hosts.stall_body(url=url_of(fontsource()))
    entry = font_entry(file=font_file(content=FONT_CONTENT, sources=(fontsource(),)))
    clients = RecordedClients(hosts=hosts)
    session = make_session(
        clients=clients,
        requests=(font_request(entry=entry, tmp_path=tmp_path),),
        root=tmp_path,
        counter=SetCounter(),
    )
    session.step(budget_seconds=0.0)

    async def close_on_the_running_loop() -> None:
        with pytest.raises(RuntimeError, match='outside the running event loop'):
            session.close()
        await asyncio.sleep(0)

    asyncio.run(close_on_the_running_loop())
    assert not new_event_loop.spy_return.is_closed()
    session.close()

    assert new_event_loop.spy_return.is_closed()
    assert clients.clients[0].is_closed


class HungHostLookup:
    """A ``socket.getaddrinfo`` that never returns until the test releases it.

    It runs where asyncio runs every host lookup, on the loop's default executor thread (the
    session's own executor), as a system lookup that hangs on a dead DNS server would.
    """

    def __init__(self) -> None:
        """Start not entered and not released."""
        self.entered = threading.Event()
        self.release = threading.Event()

    def __call__(self, *arguments: object, **keyword_arguments: object) -> list[object]:
        self.entered.set()
        self.release.wait()
        message = 'the test released the hung lookup'
        raise socket.gaierror(message)


@pytest.fixture
def hung_host_lookup(mocker: MockerFixture) -> Iterator[HungHostLookup]:
    """Make every host lookup hang until the test ends, then let the lookup threads finish.

    Yields:
        HungHostLookup: The lookup, to wait for it to be entered.
    """
    lookup = HungHostLookup()
    mocker.patch('socket.getaddrinfo', side_effect=lookup)
    yield lookup
    lookup.release.set()
    for thread in threading.enumerate():
        if thread.name.startswith(HOST_LOOKUP_THREAD_PREFIX):
            thread.join()


def real_transport_clients() -> FontClient:
    """Make a font client on httpx2's real transport (its lookup is the hung double)."""
    return font_client(transport=httpx2.AsyncHTTPTransport())


def step_until_the_lookup_hangs(
    *, session: FontDownloadSession, submitted: MockType, lookup: HungHostLookup
) -> None:
    """Step until the host lookup is handed to the executor, then wait until its thread is in it."""
    for _step in range(STEP_LIMIT):
        if submitted.call_count:
            lookup.entered.wait()
            return
        session.step(budget_seconds=0.0)
    pytest.fail(f'no host lookup was handed to the executor after {STEP_LIMIT} steps')


def test_close_mid_lookup_returns_at_once_and_shuts_the_executor_down_without_waiting(
    tmp_path: Path, mocker: MockerFixture, hung_host_lookup: HungHostLookup
):
    """A lookup that never ends does not hold ``close``: the executor is let go, not joined."""
    shutdown_calls: list[tuple[bool, bool]] = []
    real_shutdown = ThreadPoolExecutor.shutdown

    def shutdown_never_waiting(
        executor: ThreadPoolExecutor, *, wait: bool = True, cancel_futures: bool = False
    ) -> None:
        # Keyword-only: asyncio and the session pass ``wait`` by name
        shutdown_calls.append((wait, cancel_futures))
        if wait:
            message = 'the executor was asked to wait for a lookup that never ends'
            raise AssertionError(message)
        real_shutdown(executor, wait=False, cancel_futures=cancel_futures)

    mocker.patch.object(
        ThreadPoolExecutor, 'shutdown', autospec=True, side_effect=shutdown_never_waiting
    )
    submitted = mocker.spy(ThreadPoolExecutor, 'submit')
    new_event_loop = mocker.spy(asyncio, 'new_event_loop')
    entry = font_entry(file=font_file(content=FONT_CONTENT, sources=(fontsource(),)))
    session = FontDownloadSession(
        requests=(font_request(entry=entry, tmp_path=tmp_path),),
        root=tmp_path,
        client_factory=real_transport_clients,
        counter=SetCounter(),
    )

    step_until_the_lookup_hangs(session=session, submitted=submitted, lookup=hung_host_lookup)
    session.close()

    assert not hung_host_lookup.release.is_set()
    assert (False, True) in shutdown_calls
    assert new_event_loop.spy_return.is_closed()
    assert not session.done


def test_a_hung_lookup_is_left_behind_at_the_deadline_and_the_session_moves_on(
    tmp_path: Path, mocker: MockerFixture, hung_host_lookup: HungHostLookup
):
    """The lookup thread outlives the deadline's cancel; the session still fails the font."""
    submitted = mocker.spy(ThreadPoolExecutor, 'submit')
    entry = font_entry(file=font_file(content=FONT_CONTENT, sources=(fontsource(),)))
    counter = SetCounter()
    session = FontDownloadSession(
        requests=(font_request(entry=entry, tmp_path=tmp_path),),
        root=tmp_path,
        client_factory=real_transport_clients,
        counter=counter,
    )

    step_until_the_lookup_hangs(session=session, submitted=submitted, lookup=hung_host_lookup)
    counter.seconds = SOURCE_DEADLINE_SECONDS
    step_until_done(session=session)

    (failure,) = session.unavailable
    assert f'{SOURCE_DEADLINE_SECONDS:g} s' in failure.reasons[0]
    assert not hung_host_lookup.release.is_set()


def decided_session(
    *, requests: tuple[FontRequest, ...], root: Path | None
) -> FontDownloadSession | None:
    """Decide and make a session the way the loader's flow does (its rule 3).

    Returns:
        The session, or None when ``reason_there_is_no_session`` gives a reason.
    """
    return session_for_the_decision(
        requests=requests,
        root=root,
        no_session_reason=reason_there_is_no_session(requests=requests, root=root),
    )


def test_nothing_missing_makes_no_session(mocker: MockerFixture, tmp_path: Path):
    """No requests: no session, no gate asked, no loop."""
    gate = mocker.patch('glitchygames.fonts.downloads.reason_font_downloads_are_off')
    new_event_loop = mocker.spy(asyncio, 'new_event_loop')

    assert reason_there_is_no_session(requests=(), root=tmp_path) == 'no declared font is missing'
    assert decided_session(requests=(), root=tmp_path) is None
    gate.assert_not_called()
    new_event_loop.assert_not_called()


def test_downloads_off_makes_no_session_and_opens_nothing(mocker: MockerFixture, tmp_path: Path):
    """The harness's ``never``: the reason names the variable; no client, no loop."""
    entry = font_entry(file=font_file(content=FONT_CONTENT, sources=(fontsource(),)))
    requests = (font_request(entry=entry, tmp_path=tmp_path),)
    make_client = mocker.patch('glitchygames.fonts.session.font_client')
    new_event_loop = mocker.spy(asyncio, 'new_event_loop')

    reason = reason_there_is_no_session(requests=requests, root=tmp_path)

    assert reason is not None
    assert FONT_DOWNLOADS_VARIABLE in reason
    assert decided_session(requests=requests, root=tmp_path) is None
    make_client.assert_not_called()
    new_event_loop.assert_not_called()


def test_a_disabled_cache_makes_no_session_and_says_why(mocker: MockerFixture, tmp_path: Path):
    """Nowhere to store: a reason (the loader reports it per face, its rule 5) and no session."""
    mocker.patch('glitchygames.fonts.downloads.reason_font_downloads_are_off', return_value=None)
    regular = font_entry(file=font_file(content=FONT_CONTENT, sources=(fontsource(),)))
    bold = font_entry(
        font_id='test-sans-bold', file=font_file(content=OTHER_FONT_CONTENT, sources=(GITHUB,))
    )
    requests = (
        font_request(entry=regular, tmp_path=tmp_path),
        font_request(entry=bold, tmp_path=tmp_path),
    )

    assert reason_there_is_no_session(requests=requests, root=None) is not None
    assert decided_session(requests=requests, root=None) is None


def test_no_reason_but_a_disabled_cache_still_makes_no_session(tmp_path: Path):
    """A root of None never gets a session, whatever reason it is handed."""
    entry = font_entry(file=font_file(content=FONT_CONTENT, sources=(fontsource(),)))

    session = session_for_the_decision(
        requests=(font_request(entry=entry, tmp_path=tmp_path),), root=None, no_session_reason=None
    )

    assert session is None


def test_downloads_allowed_with_a_cache_makes_a_session_that_has_opened_nothing(
    mocker: MockerFixture, tmp_path: Path
):
    """The gate open and a root: a session, its client made only when it first steps."""
    mocker.patch('glitchygames.fonts.downloads.reason_font_downloads_are_off', return_value=None)
    make_client = mocker.patch('glitchygames.fonts.session.font_client')
    entry = font_entry(file=font_file(content=FONT_CONTENT, sources=(fontsource(),)))

    session = decided_session(
        requests=(font_request(entry=entry, tmp_path=tmp_path),), root=tmp_path
    )

    assert isinstance(session, FontDownloadSession)
    assert session.progress.fonts_needed == 1
    make_client.assert_not_called()
    session.close()


STANDIN_CATALOG_TEXT = """
[[font]]
id = "standin-fetched"
family = "Stand-in Fetched Sans"
designer = "Stand-in Designer"
description = "A stand-in face for the tests."
weight = 400
italic = false
kinds = ["readable"]
scripts = ["Latn"]

[font.license]
spdx = "OFL-1.1"
text = "OFL.txt"

[[font.files]]
format = "ttf"
sha256 = "{sha256}"
bytes = {size}

[[font.files.sources]]
kind = "fontsource"
font_id = "standin-fetched"
version = "5.0.0"
subset = "latin"
weight = 400
style = "normal"
"""


@pytest.fixture
def fetching_game_package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """Make a stand-in game package whose catalog has a face with only a Fontsource source.

    The package is put on the import path the way tests/fonts/test_font_resolver.py's
    ``game_package`` fixture does it.

    Yields:
        str: The package name.
    """
    name = 'standin_fetching_game'
    fonts_folder = tmp_path / 'packages' / name / 'fonts'
    fonts_folder.mkdir(parents=True)
    (fonts_folder.parent / '__init__.py').write_text('', encoding='utf-8')
    (fonts_folder / 'catalog.toml').write_text(
        STANDIN_CATALOG_TEXT.format(sha256=sha256_of(FONT_CONTENT), size=len(FONT_CONTENT)),
        encoding='utf-8',
    )
    shutil.copy(ENGINE_CATALOG_PATH.parent / 'bitstream_vera' / 'COPYRIGHT.TXT', fonts_folder)
    monkeypatch.syspath_prepend(str(tmp_path / 'packages'))
    yield name
    sys.modules.pop(name, None)


def test_a_session_in_one_context_stores_files_and_no_context_answers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fetching_game_package: str
):
    """Cache files are shared; resolution answers stay each context's own until it resolves."""
    cache_root = tmp_path / 'cache'
    monkeypatch.setenv(FONT_CACHE_ROOT_VARIABLE, str(cache_root))
    hosts = FontHosts(chunk_size=CHUNK_SIZE)
    hosts.serve_jsdelivr(url=url_of(fontsource(font_id='standin-fetched')), content=FONT_CONTENT)
    clients = RecordedClients(hosts=hosts)
    first_game = EngineContext(name='first game')
    second_game = EngineContext(name='second game')
    memo_key = ('standin-fetched', fetching_game_package)
    second_answers = second_game.value(slot=RESOLVED_FONT_PATHS_SLOT)
    with second_game.active():
        second_answers[memo_key] = resolve_font_file(
            font_name='standin-fetched', game_package=fetching_game_package
        )
    assert second_answers[memo_key] is None

    with first_game.active():
        requests = missing_fonts(font_ids=('standin-fetched',), game_package=fetching_game_package)
        session = make_session(
            clients=clients, requests=requests, root=cache_root, counter=SetCounter()
        )
    step_until_done(session=session)

    assert clients.contexts == [first_game]
    assert first_game.value(slot=RESOLVED_FONT_PATHS_SLOT) == {}
    assert second_answers == {memo_key: None}
    with second_game.active():
        stored = resolve_font_file(font_name='standin-fetched', game_package=fetching_game_package)
    with first_game.active():
        assert (
            resolve_font_file(font_name='standin-fetched', game_package=fetching_game_package)
            == stored
        )
    assert stored is not None
    assert stored.is_relative_to(cache_root)
    assert stored.read_bytes() == FONT_CONTENT
