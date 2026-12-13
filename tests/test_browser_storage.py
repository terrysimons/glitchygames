"""The browser page's persistent storage (browser/browser_storage.py), on the desktop.

The module runs only in Pyodide: it imports ``js``, ``pyodide_js`` and ``pyodide.ffi``. These
tests load it with stand-ins built from Emscripten's contract for ``FS.syncfs(populate,
callback)``: the work is asynchronous, and the callback is called once, with JS null (Pyodide's
``jsnull``) on success or an error object. The stand-in finishes a write-back only when a test
says so (``finish_one``), so no wall-clock time decides an outcome. ``flush_soon``'s scheduling
and the failures IDBFS reports (mount and syncfs, by the types measured in a page) are tested
here; the storage itself was checked across reloads in Chromium and WebKit (the branch's pull
request).
"""

from __future__ import annotations

import asyncio
import errno
import gc
import hashlib
import importlib.util
import logging
import os
import types
from typing import TYPE_CHECKING, Any

import pytest

from tests.browser_page_stand_ins import StandInDocument, StandInJsNull, StandInWindow
from tests.harness import PROJECT_ROOT

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from pytest_mock import MockerFixture

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

BROWSER_STORAGE_PATH = PROJECT_ROOT / 'browser' / 'browser_storage.py'
BROWSER_TASKS_PATH = PROJECT_ROOT / 'browser' / 'browser_tasks.py'
# Event-loop turns a test may take to settle; past it the test fails loudly instead of hanging
TURN_LIMIT = 1000


class StandInFileSystem:
    """Emscripten's FS as far as browser_storage uses it: syncfs, asynchronous, counted.

    ``syncfs`` returns at once and keeps the callback; ``finish_one`` calls the oldest pending
    callback (once, with JS null), from the event loop as Emscripten does, never inside syncfs.
    """

    def __init__(self, *, jsnull: object) -> None:
        """Start with nothing mounted, loaded or written back."""
        self._jsnull = jsnull
        self.filesystems = types.SimpleNamespace(IDBFS=object())
        self.mounted: list[str] = []
        self.loads = 0
        self.write_backs = 0
        self.in_flight = 0
        self.most_in_flight = 0
        self.pending_callbacks: list[Callable[[object], None]] = []
        # Injected failures: what mount or syncfs throws at once, and the error a load's
        # callback is given in place of JS null
        self.mount_error: Exception | None = None
        self.syncfs_error: Exception | None = None
        self.load_callback_error: object = None

    def mount(self, filesystem: object, options: object, path: str) -> None:
        """Mount IDBFS at a path (Emscripten's ``FS.mount(type, opts, mountpoint)``).

        The injected mount_error is raised instead, as FS.mount throws FS.ErrnoError.
        """
        if self.mount_error is not None:
            raise self.mount_error
        assert filesystem is self.filesystems.IDBFS
        del options
        self.mounted.append(path)

    def syncfs(self, populate: bool, callback: Callable[[object], None]) -> None:  # ruff: ignore[boolean-type-hint-positional-argument] - Emscripten's positional signature
        """Load (populate True: done on the loop's next turn) or start a write-back.

        A write-back finishes when finish_one is called. The injected syncfs_error is raised at
        once instead, as FS.syncfs throws when IDBFS's walk of a mounted folder fails outside its
        try blocks.
        """
        if self.syncfs_error is not None:
            raise self.syncfs_error
        if populate:
            self.loads += 1
            result = self._jsnull if self.load_callback_error is None else self.load_callback_error
            asyncio.get_running_loop().call_soon(callback, result)
            return
        self.write_backs += 1
        self.in_flight += 1
        self.most_in_flight = max(self.most_in_flight, self.in_flight)

        self.pending_callbacks.append(callback)

    def finish_one(self) -> None:
        """Finish the oldest pending write-back: its callback runs on the event loop's next turn."""
        callback = self.pending_callbacks.pop(0)
        self.in_flight -= 1
        asyncio.get_running_loop().call_soon(callback, self._jsnull)


class StandInJsExceptionError(Exception):
    """Stands in for ``pyodide.ffi.JsException``: what a JavaScript throw becomes in Python."""


class StandInPyodideFfi(types.ModuleType):
    """``pyodide.ffi``'s members browser_storage.py uses."""

    JsException: type[Exception]
    create_once_callable: Callable[[Callable[..., Any]], Callable[..., Any]]
    create_proxy: Callable[[Callable[..., Any]], Callable[..., Any]]
    jsnull: object


class StandInPyodide(types.ModuleType):
    """``pyodide``, holding its ``ffi``."""

    ffi: StandInPyodideFfi


class StandInPyodideJs(types.ModuleType):
    """``pyodide_js``, holding Emscripten's file system."""

    FS: StandInFileSystem


class StandInJs(types.ModuleType):
    """``js`` as far as browser_storage uses it: a mount's options, ``window`` and ``document``."""

    Object: types.SimpleNamespace
    window: StandInWindow
    document: StandInDocument


def stand_in_js() -> StandInJs:
    """Return the ``js`` stand-in.

    Returns:
        The module.
    """
    module = StandInJs('js')
    module.Object = types.SimpleNamespace(new=object)
    module.window = StandInWindow(framed=False)
    module.document = StandInDocument(jsnull=StandInJsNull(), elements=[])
    return module


def load_browser_storage(*, mocker: MockerFixture) -> tuple[types.ModuleType, StandInFileSystem]:
    """Load browser/browser_storage.py with Pyodide's modules stood in for.

    Returns:
        The module and its stand-in file system.

    """
    jsnull = object()
    file_system = StandInFileSystem(jsnull=jsnull)
    pyodide_ffi = StandInPyodideFfi('pyodide.ffi')
    pyodide_ffi.create_once_callable = lambda function: function
    pyodide_ffi.create_proxy = lambda function: function
    pyodide_ffi.jsnull = jsnull
    pyodide_ffi.JsException = StandInJsExceptionError
    pyodide = StandInPyodide('pyodide')
    pyodide.ffi = pyodide_ffi
    pyodide_js = StandInPyodideJs('pyodide_js')
    pyodide_js.FS = file_system
    js_module = stand_in_js()
    mocker.patch.dict(
        'sys.modules',
        {
            'js': js_module,
            'pyodide': pyodide,
            'pyodide.ffi': pyodide_ffi,
            'pyodide_js': pyodide_js,
        },
    )
    # The bundle ships browser_tasks.py beside it, imported by its own name
    module = types.ModuleType('browser_storage')
    for name, path in (
        ('browser_tasks', BROWSER_TASKS_PATH),
        ('browser_storage', BROWSER_STORAGE_PATH),
    ):
        specification = importlib.util.spec_from_file_location(name, path)
        assert specification is not None
        assert specification.loader is not None
        module = importlib.util.module_from_spec(specification)
        mocker.patch.dict('sys.modules', {name: module})
        specification.loader.exec_module(module)
    return module, file_system


async def run_until(condition: Callable[[], bool]) -> None:
    """Give the event loop turns until the condition holds.

    Raises:
        AssertionError: If it does not hold within TURN_LIMIT turns.
    """
    for _ in range(TURN_LIMIT):
        if condition():
            return
        await asyncio.sleep(0)
    message = f'the condition did not hold within {TURN_LIMIT} event-loop turns'
    raise AssertionError(message)


async def settle(*, storage: types.ModuleType, file_system: StandInFileSystem) -> None:
    """Finish write-backs as they start, until no flush is scheduled, running or pending.

    Raises:
        AssertionError: If it has not settled within TURN_LIMIT turns.
    """
    for _ in range(TURN_LIMIT):
        await asyncio.sleep(0)
        if file_system.pending_callbacks:
            file_system.finish_one()
        elif not storage._sound_flush_state and not storage._pending_flushes:
            return
    message = f'storage did not settle within {TURN_LIMIT} event-loop turns'
    raise AssertionError(message)


def test_a_burst_of_requests_in_one_turn_is_one_write_back(mocker: MockerFixture) -> None:
    """A scene's setup writing ten sounds at once asks ten times and flushes once."""
    storage, file_system = load_browser_storage(mocker=mocker)

    async def burst() -> None:
        for _ in range(10):
            storage.flush_soon()
        await settle(storage=storage, file_system=file_system)

    asyncio.run(burst())

    assert file_system.write_backs == 1


def test_requests_while_a_flush_runs_get_one_more_pass_and_never_overlap(
    mocker: MockerFixture,
) -> None:
    """Sounds written while a write-back runs are written by one more pass after it.

    Writes spread over several event-loop turns once started one write-back per turn, eight in
    flight at once in Chromium ("8 FS.syncfs operations in flight at once").
    """
    storage, file_system = load_browser_storage(mocker=mocker)

    async def spread_out() -> None:
        storage.flush_soon()
        await run_until(lambda: len(file_system.pending_callbacks) == 1)  # the pass is running
        for _ in range(5):
            storage.flush_soon()  # during the running pass: one more pass owed
            await asyncio.sleep(0)
        assert file_system.write_backs == 1  # none started while the first is unfinished
        file_system.finish_one()
        await settle(storage=storage, file_system=file_system)

    asyncio.run(spread_out())

    assert file_system.most_in_flight == 1
    assert file_system.write_backs == 2


def test_after_everything_settles_a_new_request_flushes_again(mocker: MockerFixture) -> None:
    """Nothing is left marked as running or owed: the next burst is written too."""
    storage, file_system = load_browser_storage(mocker=mocker)

    async def two_bursts() -> None:
        storage.flush_soon()
        await settle(storage=storage, file_system=file_system)
        storage.flush_soon()
        await settle(storage=storage, file_system=file_system)

    asyncio.run(two_bursts())

    assert file_system.write_backs == 2
    assert file_system.most_in_flight == 1


# --- the engine's caches kept in IndexedDB (boot.py mounts them through mount_engine_caches)

SOUND_CACHE_ROOT_VARIABLE = 'GLITCHYGAMES_SOUND_CACHE_ROOT'
FONT_CACHE_ROOT_VARIABLE = 'GLITCHYGAMES_FONT_CACHE_ROOT'


@pytest.fixture
def cache_observers() -> Iterator[list[types.ModuleType]]:
    """Stop each loaded storage module's cache observers after the test (process-wide lists).

    Yields:
        list[types.ModuleType]: Append each loaded storage module here.
    """
    from glitchygames.audio.disk_cache import stop_observing_sound_writes
    from glitchygames.fonts.font_cache import stop_observing_font_writes

    loaded: list[types.ModuleType] = []
    yield loaded
    for storage in loaded:
        stop_observing_sound_writes(observer=storage.flush_after_cache_writes)
        stop_observing_font_writes(observer=storage.flush_after_cache_writes)


@pytest.fixture
def writable_font_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    """Lift the harness's read-only font cache: these tests name their own roots."""
    from glitchygames.fonts.font_cache import FONT_CACHE_READ_ONLY_ROOT_VARIABLE

    monkeypatch.delenv(FONT_CACHE_READ_ONLY_ROOT_VARIABLE, raising=False)


@pytest.mark.usefixtures('writable_font_cache')
def test_the_font_cache_is_mounted_and_loaded_when_it_is_its_own_folder(
    mocker: MockerFixture,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    cache_observers: list[types.ModuleType],
):
    """Task 17: the font cache root is mounted on IDBFS and loaded before the game starts."""
    monkeypatch.setenv(SOUND_CACHE_ROOT_VARIABLE, str(tmp_path / 'sounds'))
    monkeypatch.setenv(FONT_CACHE_ROOT_VARIABLE, str(tmp_path / 'fonts'))
    storage, file_system = load_browser_storage(mocker=mocker)
    cache_observers.append(storage)

    asyncio.run(storage.mount_engine_caches())

    assert file_system.mounted == [str(tmp_path / 'sounds'), str(tmp_path / 'fonts')]
    assert file_system.loads == 2


@pytest.mark.usefixtures('writable_font_cache')
def test_the_shared_cache_folder_is_mounted_once(
    mocker: MockerFixture,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    cache_observers: list[types.ModuleType],
):
    """In the page both caches default to one folder (~/.cache/glitchygames): one mount holds both.

    IDBFS is not mounted twice over one path, nor inside a folder already mounted (that would
    split the folder's files between two stores).
    """
    shared = tmp_path / 'cache'
    # The same folder, the font cache inside the sound cache, and the sound cache inside the
    # font cache (review M6: a later root that holds an earlier one replaces it)
    for sound_root, font_root in (
        (shared, shared),
        (shared, shared / 'inner'),
        (shared / 'inner', shared),
    ):
        monkeypatch.setenv(SOUND_CACHE_ROOT_VARIABLE, str(sound_root))
        monkeypatch.setenv(FONT_CACHE_ROOT_VARIABLE, str(font_root))
        storage, file_system = load_browser_storage(mocker=mocker)
        cache_observers.append(storage)

        asyncio.run(storage.mount_engine_caches())

        assert file_system.mounted == [str(shared)]
        assert file_system.loads == 1


def test_a_disabled_font_cache_is_not_mounted(
    mocker: MockerFixture,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    cache_observers: list[types.ModuleType],
):
    """An empty root is no disk cache: nothing to mount for it."""
    monkeypatch.setenv(SOUND_CACHE_ROOT_VARIABLE, str(tmp_path / 'sounds'))
    monkeypatch.setenv(FONT_CACHE_ROOT_VARIABLE, '')
    storage, file_system = load_browser_storage(mocker=mocker)
    cache_observers.append(storage)

    asyncio.run(storage.mount_engine_caches())

    assert file_system.mounted == [str(tmp_path / 'sounds')]


@pytest.mark.usefixtures('writable_font_cache')
def test_a_stored_font_is_flushed(
    mocker: MockerFixture,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    cache_observers: list[types.ModuleType],
):
    """Each font the cache stores asks for a write-back through flush_soon: one per burst."""
    from glitchygames.fonts.catalog import FontEntry, FontFile, FontLicense, FontsourceSource
    from glitchygames.fonts.font_cache import store_fetched

    root = tmp_path / 'fonts'
    monkeypatch.setenv(SOUND_CACHE_ROOT_VARIABLE, '')
    monkeypatch.setenv(FONT_CACHE_ROOT_VARIABLE, str(root))
    storage, file_system = load_browser_storage(mocker=mocker)
    cache_observers.append(storage)
    content = bytes(range(256)) * 4
    file = FontFile(
        format='ttf',
        sha256=hashlib.sha256(content).hexdigest(),
        bytes=len(content),
        sources=(
            FontsourceSource(
                kind='fontsource',
                font_id='standin',
                version='5.0.0',
                subset='latin',
                weight=400,
                style='normal',
            ),
        ),
    )
    entry = FontEntry(
        id='standin-regular',
        family='Stand-in',
        designer='Stand-in Designer',
        description='A stand-in face for the tests.',
        weight=400,
        italic=False,
        kinds=frozenset({'readable'}),
        scripts=frozenset({'Latn'}),
        license=FontLicense(spdx='OFL-1.1', text='OFL.txt'),
        files=(file,),
    )

    async def mount_then_store() -> Path:
        await storage.mount_engine_caches()
        stored = store_fetched(root=root, entry=entry, file=file, content=content)
        await settle(storage=storage, file_system=file_system)
        return stored

    stored = asyncio.run(mount_then_store())

    assert stored.is_file()
    assert file_system.write_backs == 1


def test_the_folders_to_mount_hold_every_root_once_whichever_holds_which(
    mocker: MockerFixture, tmp_path: Path
):
    """Review M6: each root is held by exactly one mount, and no mount is inside another."""
    storage, _file_system = load_browser_storage(mocker=mocker)
    outer, inner, other = tmp_path / 'cache', tmp_path / 'cache' / 'fonts', tmp_path / 'other'
    for roots in (
        [outer, inner],
        [inner, outer],
        [inner, None, outer, other],
        [other, inner, inner, outer],
    ):
        folders = storage.cache_folders_to_mount(roots=roots)

        for root in roots:
            if root is not None:
                assert sum(root.is_relative_to(folder) for folder in folders) == 1
        assert not any(
            first != second and first.is_relative_to(second)
            for first in folders
            for second in folders
        )


@pytest.mark.usefixtures('writable_font_cache')
def test_a_written_sound_is_flushed(
    mocker: MockerFixture,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    cache_observers: list[types.ModuleType],
):
    """Review I3: the sound cache's flush, moved from boot.py, still follows each written sound."""
    import numpy as np

    from glitchygames.audio.disk_cache import DiskSoundCache

    root = tmp_path / 'sounds'
    monkeypatch.setenv(SOUND_CACHE_ROOT_VARIABLE, str(root))
    monkeypatch.setenv(FONT_CACHE_ROOT_VARIABLE, '')
    storage, file_system = load_browser_storage(mocker=mocker)
    cache_observers.append(storage)
    cache = DiskSoundCache(directory=root / 'engine', limit_bytes=1024 * 1024)

    async def mount_then_write() -> None:
        await storage.mount_engine_caches()
        cache.write(
            identity_key='ab' + '0' * 30,
            samples_int16=np.linspace(-32768, 32767, num=100).astype(np.int16),
            peak=0.5,
            sample_rate=44100,
        )
        await settle(storage=storage, file_system=file_system)

    asyncio.run(mount_then_write())

    assert file_system.write_backs == 1


# What Pyodide 314.0.3's Emscripten throws or calls back with (its src/lib/libfs.js and
# libidbfs.js, and the page probe of the Task 17 report's fix round 3)
THROWN_ERRNO_ERROR_TEXT = (
    'Error: A value of type object with tag [object Object] was thrown as an error!'
)
MOUNT_FAILURES = {
    'folder already mounted (EBUSY)': StandInJsExceptionError(THROWN_ERRNO_ERROR_TEXT),
    'a file, not a folder (ENOTDIR)': StandInJsExceptionError(THROWN_ERRNO_ERROR_TEXT),
    'no such folder (ENOENT)': SystemError(
        "_PyErr_SetObject: exception <class 'pyodide.ffi.JsProxy'> is not a BaseException subclass"
    ),
}


@pytest.mark.parametrize('error', MOUNT_FAILURES.values(), ids=MOUNT_FAILURES.keys())
def test_a_mount_the_page_refuses_is_reported_and_nothing_is_loaded(
    mocker: MockerFixture, tmp_path: Path, error: Exception
) -> None:
    """FS.mount's ErrnoError, as each reaches Python: reported, and the game still starts."""
    storage, file_system = load_browser_storage(mocker=mocker)
    file_system.mount_error = error

    report = asyncio.run(storage.mount_persistent_directory(str(tmp_path)))

    assert report['mounted'] == f'FAILED: {type(error).__name__}: {error}'
    assert file_system.loads == 0


def test_a_page_whose_file_system_has_no_idbfs_is_reported(
    mocker: MockerFixture, tmp_path: Path
) -> None:
    """A Pyodide that renamed IDBFS: reading a JS object's missing member is AttributeError."""
    storage, file_system = load_browser_storage(mocker=mocker)
    file_system.filesystems = types.SimpleNamespace()

    report = asyncio.run(storage.mount_persistent_directory(str(tmp_path)))

    assert str(report['mounted']).startswith('FAILED: AttributeError')
    assert file_system.loads == 0


def test_an_error_a_mount_never_raises_is_not_hidden(mocker: MockerFixture, tmp_path: Path) -> None:
    """Only the page's refusals are reported: a defect in our code still raises."""
    storage, file_system = load_browser_storage(mocker=mocker)
    file_system.mount_error = KeyError('a defect, not a refused mount')

    with pytest.raises(KeyError, match='a defect'):
        asyncio.run(storage.mount_persistent_directory(str(tmp_path)))


class StandInJsError:
    """A JS error object as Pyodide hands it to a Python callback: its str is the JS text."""

    def __init__(self, text: str) -> None:
        """Hold the JS text."""
        self._text = text

    def __str__(self) -> str:
        """Return the JS text (Pyodide's JsProxy str is the object's toString())."""
        return self._text


# The error a syncfs callback is given (libidbfs.js): a JS error object (an IndexedDB
# DOMException or FS.ErrnoError, which Pyodide hands over as a proxy whose str is its message) or
# a plain string (getDB's "Unable to connect to IndexedDB")
@pytest.mark.parametrize(
    ('error', 'text'),
    [
        pytest.param(
            StandInJsError('InvalidStateError: The database connection is closing.'),
            'InvalidStateError: The database connection is closing.',
            id='an IndexedDB DOMException',
        ),
        pytest.param(
            'Unable to connect to IndexedDB',
            'Unable to connect to IndexedDB',
            id='a plain string',
        ),
    ],
)
def test_a_load_whose_callback_reports_an_error_returns_its_text(
    mocker: MockerFixture, tmp_path: Path, error: object, text: str
) -> None:
    """The callback's error, whatever its JS type, is reported as its text."""
    storage, file_system = load_browser_storage(mocker=mocker)
    file_system.load_callback_error = error

    report = asyncio.run(storage.mount_persistent_directory(str(tmp_path)))

    assert report == {'path': str(tmp_path), 'mounted': True, 'load_error': text}


class StandInErrnoError:
    """Emscripten's FS.ErrnoError as a syncfs callback gets it (measured in Pyodide 314.0.3).

    Its class is ``class{name="ErrnoError";constructor(errno){this.errno=errno}}``: no message,
    so its text is JavaScript's default "[object Object]"; only ``errno`` says what failed.
    """

    name = 'ErrnoError'

    def __init__(self, number: int) -> None:
        """Hold the error number."""
        self.errno = number

    def __str__(self) -> str:
        """Return the text of an object without a toString of its own."""
        return '[object Object]'


def test_a_load_whose_callback_gets_a_file_system_error_names_its_errno(
    mocker: MockerFixture, tmp_path: Path
) -> None:
    """IDBFS hands FS.ErrnoError to the callback: the report names it, not "[object Object]"."""
    storage, file_system = load_browser_storage(mocker=mocker)
    file_system.load_callback_error = StandInErrnoError(errno.ENOENT)

    report = asyncio.run(storage.mount_persistent_directory(str(tmp_path)))

    assert (
        report['load_error'] == f'ErrnoError ENOENT ({errno.ENOENT}): {os.strerror(errno.ENOENT)}'
    )


@pytest.mark.expected_log(
    'WARNING', 'game.browser', 'Writing the stored files back to IndexedDB failed', count=1
)
def test_a_syncfs_that_throws_at_once_returns_its_text_instead_of_raising(
    mocker: MockerFixture,
) -> None:
    """IDBFS's first walk of a mounted folder (FS.readdir) is outside its try blocks."""
    storage, file_system = load_browser_storage(mocker=mocker)
    file_system.syncfs_error = StandInJsExceptionError('ErrnoError: FS error')

    assert asyncio.run(storage.flush()) == 'ErrnoError: FS error'


def test_an_error_syncfs_never_throws_is_not_hidden(mocker: MockerFixture) -> None:
    """Only a JavaScript throw is a failed sync: a defect in our code still raises."""
    storage, file_system = load_browser_storage(mocker=mocker)
    file_system.syncfs_error = KeyError('a defect, not a failed sync')

    with pytest.raises(KeyError, match='a defect'):
        asyncio.run(storage.flush())


def test_a_sync_callback_called_twice_settles_the_flush_once(mocker: MockerFixture) -> None:
    """Emscripten calls the callback once; a repeat (even an error) cannot change the result."""
    storage, file_system = load_browser_storage(mocker=mocker)

    def syncfs_calling_back_twice(populate: object, callback: Callable[[object], None]) -> None:
        del populate
        callback(file_system._jsnull)
        callback(StandInErrnoError(errno.EIO))

    mocker.patch.object(file_system, 'syncfs', syncfs_calling_back_twice)

    assert asyncio.run(storage.flush()) is None


def storage_log_records(*, caplog: pytest.LogCaptureFixture) -> list[tuple[str, int, str]]:
    """Return what was logged on ``game.browser`` and asyncio's logger, as (name, level, text).

    Returns:
        One tuple per record, in order.
    """
    return [
        (record.name, record.levelno, record.getMessage())
        for record in caplog.records
        if record.name in {'game.browser', 'asyncio'}
    ]


@pytest.mark.expected_log(
    'WARNING', 'game.browser', 'Writing the stored files back to IndexedDB failed', count=1
)
def test_a_failed_flush_is_logged_and_still_returns_its_text(
    mocker: MockerFixture, caplog: pytest.LogCaptureFixture
) -> None:
    """A write-back IDBFS refuses is a warning on game.browser, whoever started it.

    Background flushes (after a save, a cached sound or font, the page hidden) and the final flush
    when the game ends dropped the returned text, so a save that never reached IndexedDB was silent
    (bugs/2026-12-13-browser-failed-file-open-is-silent.md, sibling sweep).
    """
    storage, file_system = load_browser_storage(mocker=mocker)
    file_system.syncfs_error = StandInJsExceptionError('ErrnoError: FS error')

    with caplog.at_level(logging.INFO):
        result = asyncio.run(storage.flush())

    assert result == 'ErrnoError: FS error'
    assert storage_log_records(caplog=caplog) == [
        (
            'game.browser',
            logging.WARNING,
            'Writing the stored files back to IndexedDB failed: ErrnoError: FS error',
        )
    ]


@pytest.mark.expected_log('ERROR', 'game.browser', 'to IndexedDB', count=1)
@pytest.mark.parametrize(
    ('start_name', 'description'),
    [
        ('flush_in_background', 'A background write-back to IndexedDB'),
        ('flush_soon', 'A write-back to IndexedDB after cache writes'),
    ],
)
def test_a_flush_started_without_waiting_that_raises_is_logged_not_lost(
    mocker: MockerFixture, caplog: pytest.LogCaptureFixture, start_name: str, description: str
) -> None:
    """A defect inside a flush nobody awaits is an error on game.browser, with its traceback.

    It used to reach only asyncio's "Task exception was never retrieved", at collection.
    """
    storage, file_system = load_browser_storage(mocker=mocker)
    defect = KeyError('a defect, not a failed sync')
    file_system.syncfs_error = defect

    async def start_and_settle() -> None:
        getattr(storage, start_name)()
        await settle(storage=storage, file_system=file_system)

    with caplog.at_level(logging.INFO):
        asyncio.run(start_and_settle())
        gc.collect()

    assert storage_log_records(caplog=caplog) == [
        ('game.browser', logging.ERROR, f'{description} failed')
    ]
    exception_info = caplog.records[-1].exc_info
    assert isinstance(exception_info, tuple)
    assert exception_info[1] is defect


def test_a_background_flush_writes_back_and_is_not_kept_after_it_ends(
    mocker: MockerFixture,
) -> None:
    """flush_in_background starts a write-back at once, and holds nothing once it is done."""
    storage, file_system = load_browser_storage(mocker=mocker)

    async def flush_without_waiting() -> tuple[int, int]:
        storage.flush_in_background()
        await run_until(lambda: len(file_system.pending_callbacks) == 1)
        held_while_running = len(storage._pending_flushes)
        await settle(storage=storage, file_system=file_system)
        return held_while_running, len(storage._pending_flushes)

    held_while_running, held_after = asyncio.run(flush_without_waiting())

    assert file_system.write_backs == 1
    assert held_while_running == 1
    assert held_after == 0


@pytest.mark.parametrize(
    ('target_name', 'event_type'), [('window', 'pagehide'), ('document', 'visibilitychange')]
)
def test_hiding_the_page_starts_a_flush(
    mocker: MockerFixture, *, target_name: str, event_type: str
) -> None:
    """The page's pagehide and visibilitychange events each start a write-back to IndexedDB."""
    storage, file_system = load_browser_storage(mocker=mocker)
    target: StandInWindow | StandInDocument = getattr(storage.js, target_name)
    storage.flush_on_page_hide()

    async def hide_the_page() -> None:
        target.dispatch(event_type=event_type, event=object())
        await settle(storage=storage, file_system=file_system)

    asyncio.run(hide_the_page())

    assert file_system.write_backs == 1
    assert sorted(
        listened_type
        for listened_type, _ in (*storage.js.window.listeners, *storage.js.document.listeners)
    ) == ['pagehide', 'visibilitychange']
