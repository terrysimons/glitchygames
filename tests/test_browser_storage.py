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

from tests.browser_page_stand_ins import (
    StandInDocument,
    StandInElement,
    StandInJsNull,
    StandInWindow,
    page_log_records,
)
from tests.harness import PROJECT_ROOT

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from pytest_mock import MockerFixture

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

BROWSER_STORAGE_PATH = PROJECT_ROOT / 'browser' / 'browser_storage.py'
BROWSER_TASKS_PATH = PROJECT_ROOT / 'browser' / 'browser_tasks.py'
BROWSER_PAGE_PATH = PROJECT_ROOT / 'browser' / 'browser_page.py'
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
        # Called as each write-back starts: a test reads what is on disk then (IDBFS reads the
        # mounted folders when FS.syncfs starts, so that is what a write-back stores)
        self.on_write_back_start: Callable[[], None] | None = None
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
        if self.on_write_back_start is not None:
            self.on_write_back_start()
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


class StandInConfirm:
    """``window.confirm(text)``: answers as the player does (set by the test), keeping the text."""

    def __init__(self) -> None:
        """Start answering Cancel."""
        self.answer = False
        self.prompts: list[str] = []

    def __call__(self, text: str) -> bool:
        """Show the dialog.

        Returns:
            What the player chose: True for OK.
        """
        self.prompts.append(text)
        return self.answer


class StandInLocation:
    """``location``: ``reload()`` is counted, and a test may read the page's state as it happens."""

    def __init__(self) -> None:
        """Start never reloaded."""
        self.reloads = 0
        self.on_reload: Callable[[], None] | None = None

    def reload(self) -> None:
        """Reload the page."""
        self.reloads += 1
        if self.on_reload is not None:
            self.on_reload()


class StandInJs(types.ModuleType):
    """``js`` as far as browser_storage uses it: a mount's options, the page, its dialogs."""

    Object: types.SimpleNamespace
    window: StandInWindow
    document: StandInDocument
    confirm: StandInConfirm
    location: StandInLocation


def stand_in_js(*, jsnull: StandInJsNull) -> StandInJs:
    """Return the ``js`` stand-in.

    Returns:
        The module.
    """
    module = StandInJs('js')
    module.Object = types.SimpleNamespace(new=object)
    module.window = StandInWindow(framed=False)
    module.document = StandInDocument(
        jsnull=jsnull,
        elements=[
            StandInElement(tag='button', element_id='clear-saved-data'),
            StandInElement(tag='p', element_id='status'),
        ],
    )
    module.confirm = StandInConfirm()
    module.location = StandInLocation()
    return module


def load_browser_storage(*, mocker: MockerFixture) -> tuple[types.ModuleType, StandInFileSystem]:
    """Load browser/browser_storage.py with Pyodide's modules stood in for.

    Returns:
        The module and its stand-in file system.

    """
    jsnull = StandInJsNull()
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
    js_module = stand_in_js(jsnull=jsnull)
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
        ('browser_page', BROWSER_PAGE_PATH),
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
        elif not (
            storage._sound_flush_state or storage._pending_flushes or storage._pending_clears
        ):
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
SPRITE_CACHE_ROOT_VARIABLE = 'GLITCHYGAMES_SPRITE_CACHE_ROOT'


@pytest.fixture
def cache_observers() -> Iterator[list[types.ModuleType]]:
    """Stop each loaded storage module's cache observers after the test (process-wide lists).

    Yields:
        list[types.ModuleType]: Append each loaded storage module here.
    """
    from glitchygames.engine_cache_kinds import ENGINE_CACHE_KINDS

    loaded: list[types.ModuleType] = []
    yield loaded
    for storage in loaded:
        for kind in ENGINE_CACHE_KINDS:
            kind.stop_observing_writes(observer=storage.flush_after_cache_writes)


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


@pytest.mark.usefixtures('writable_font_cache')
def test_the_sprite_cache_is_mounted_and_loaded_when_it_is_its_own_folder(
    mocker: MockerFixture,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    cache_observers: list[types.ModuleType],
):
    """Decision 9: the sprite cache's root is mounted on IDBFS and loaded before the game starts."""
    monkeypatch.setenv(SOUND_CACHE_ROOT_VARIABLE, str(tmp_path / 'sounds'))
    monkeypatch.setenv(FONT_CACHE_ROOT_VARIABLE, str(tmp_path / 'fonts'))
    monkeypatch.setenv(SPRITE_CACHE_ROOT_VARIABLE, str(tmp_path / 'sprites'))
    storage, file_system = load_browser_storage(mocker=mocker)
    cache_observers.append(storage)

    asyncio.run(storage.mount_engine_caches())

    assert file_system.mounted == [
        str(tmp_path / 'sounds'),
        str(tmp_path / 'fonts'),
        str(tmp_path / 'sprites'),
    ]
    assert file_system.loads == 3


@pytest.mark.usefixtures('writable_font_cache')
def test_the_sprite_cache_shares_the_one_mount_with_the_others(
    mocker: MockerFixture,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    cache_observers: list[types.ModuleType],
):
    """The three caches default to one folder: one mount holds them, a disabled one adds none."""
    shared = tmp_path / 'cache'
    monkeypatch.setenv(SOUND_CACHE_ROOT_VARIABLE, str(shared))
    monkeypatch.setenv(FONT_CACHE_ROOT_VARIABLE, str(shared))
    monkeypatch.setenv(SPRITE_CACHE_ROOT_VARIABLE, str(shared))
    storage, file_system = load_browser_storage(mocker=mocker)
    cache_observers.append(storage)

    asyncio.run(storage.mount_engine_caches())

    assert file_system.mounted == [str(shared)]
    assert file_system.loads == 1

    monkeypatch.setenv(SPRITE_CACHE_ROOT_VARIABLE, '')
    monkeypatch.setenv(SOUND_CACHE_ROOT_VARIABLE, '')
    monkeypatch.setenv(FONT_CACHE_ROOT_VARIABLE, '')
    storage, file_system = load_browser_storage(mocker=mocker)
    cache_observers.append(storage)

    asyncio.run(storage.mount_engine_caches())

    assert file_system.mounted == []


@pytest.mark.usefixtures('writable_font_cache')
def test_a_written_sprite_is_flushed(
    mocker: MockerFixture,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    cache_observers: list[types.ModuleType],
):
    """Decision 9: each sprite the cache writes asks for a write-back, one per burst."""
    from glitchygames.sprites.animated import AnimatedSprite
    from glitchygames.sprites.disk_cache import current_layers
    from tests.sprites.sprite_compile_comparison import compile_text

    text = (
        '[sprite]\nname = "still"\npixels = """\nab\n"""\n\n'
        '[colors.a]\nred = 0\ngreen = 0\nblue = 0\n\n'
        '[colors.b]\nred = 255\ngreen = 255\nblue = 255\n'
    )
    root = tmp_path / 'sprites'
    monkeypatch.setenv(SOUND_CACHE_ROOT_VARIABLE, '')
    monkeypatch.setenv(FONT_CACHE_ROOT_VARIABLE, '')
    monkeypatch.setenv(SPRITE_CACHE_ROOT_VARIABLE, str(root))
    storage, file_system = load_browser_storage(mocker=mocker)
    cache_observers.append(storage)

    async def mount_then_write() -> None:
        await storage.mount_engine_caches()
        layers = current_layers()
        assert layers is not None
        compiled = compile_text(text=text, source_name='still.toml')
        layers.write(text=text, sprite_class=AnimatedSprite, compiled=compiled, source_path=None)
        layers.write(
            text=text + '\n', sprite_class=AnimatedSprite, compiled=compiled, source_path=None
        )
        await settle(storage=storage, file_system=file_system)

    asyncio.run(mount_then_write())

    assert len(list(root.rglob('*.gsc'))) == 2
    assert file_system.write_backs == 1


@pytest.mark.usefixtures('writable_font_cache')
def test_every_listed_cache_kind_is_mounted_and_observed(
    mocker: MockerFixture,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    cache_observers: list[types.ModuleType],
):
    """The page's wiring iterates ENGINE_CACHE_KINDS: each kind, a real or a new one, is wired.

    Each listed kind gets its own root, and a kind added to the list (the stand-in) has none of
    its wiring written in the page: it is still mounted and its writes still ask for a flush.
    """
    from glitchygames import engine_cache_kinds
    from glitchygames.engine_cache_kinds import ENGINE_CACHE_KINDS, EngineCacheKind

    observed: dict[str, object] = {}

    def recording_kind(*, kind: EngineCacheKind) -> EngineCacheKind:
        def observe(*, observer: Callable[[Path], None]) -> None:
            observed[kind.name] = observer
            kind.observe_writes(observer=observer)

        return kind.model_copy(update={'observe_writes': observe})

    new_root = tmp_path / 'new-kind'
    new_kind = EngineCacheKind(
        name='new-kind',
        root_variable='GLITCHYGAMES_NEW_KIND_CACHE_ROOT',
        root=lambda: new_root,
        observe_writes=lambda *, observer: observed.update({'new-kind': observer}),
        stop_observing_writes=lambda *, observer: None,
    )
    for kind in ENGINE_CACHE_KINDS:
        monkeypatch.setenv(kind.root_variable, str(tmp_path / kind.name))
    monkeypatch.setattr(
        engine_cache_kinds,
        'ENGINE_CACHE_KINDS',
        (*(recording_kind(kind=kind) for kind in ENGINE_CACHE_KINDS), new_kind),
    )
    storage, file_system = load_browser_storage(mocker=mocker)
    cache_observers.append(storage)

    asyncio.run(storage.mount_engine_caches())

    names = [kind.name for kind in ENGINE_CACHE_KINDS]
    assert file_system.mounted == [str(tmp_path / name) for name in names] + [str(new_root)]
    assert set(observed) == {*names, 'new-kind'}
    assert all(observer == storage.flush_after_cache_writes for observer in observed.values())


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
    assert page_log_records(caplog=caplog) == [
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

    assert page_log_records(caplog=caplog) == [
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


# --- the page's "Clear saved data" button (browser/index.html): everything the page stores


def mount_with_files(
    *, storage: types.ModuleType, tmp_path: Path, files: dict[str, str]
) -> list[Path]:
    """Mount two folders (the saves', the caches') and put each file (path under tmp_path) in one.

    Returns:
        The two mounted folders.
    """
    saves, caches = tmp_path / 'share', tmp_path / 'cache'
    for folder in (saves, caches):
        asyncio.run(storage.mount_persistent_directory(str(folder)))
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
    return [saves, caches]


STORED_FILES = {
    'share/zombies/saves.toml': 'a save',
    'cache/glitchygames/fonts/font-consent.toml': 'consent',
    'cache/glitchygames/fonts/Tiny5.ttf': 'a downloaded font',
    'cache/glitchygames/sounds/hit.wav': 'a sound',
    'cache/loose.toml': 'a file straight in a mounted folder',
}


def left_in(folders: list[Path]) -> list[str]:
    """Return what each folder still holds (its files' paths below it, with ``/``), sorted.

    The browser's filesystem is POSIX (Pyodide), so the paths compare as POSIX on Windows too.

    Returns:
        The paths.
    """
    return sorted(
        path.relative_to(folder).as_posix()
        for folder in folders
        for path in folder.rglob('*')
        if path.is_file()
    )


def test_clearing_removes_every_stored_file_and_keeps_the_mounted_folders(
    mocker: MockerFixture, tmp_path: Path
) -> None:
    """Saves, the font choice, fonts and sounds go; the folders IDBFS mounted stay mounted."""
    storage, file_system = load_browser_storage(mocker=mocker)
    folders = mount_with_files(storage=storage, tmp_path=tmp_path, files=STORED_FILES)
    stored_when_written_back: list[list[str]] = []
    file_system.on_write_back_start = lambda: stored_when_written_back.append(left_in(folders))

    async def clear() -> None:
        clearing = asyncio.ensure_future(storage.clear_stored_files())
        await run_until(lambda: len(file_system.pending_callbacks) == 1)
        file_system.finish_one()
        await clearing

    asyncio.run(clear())

    assert left_in(folders) == []
    assert all(folder.is_dir() for folder in folders)
    # One write-back, started after the removal: IndexedDB stores the empty folders
    assert stored_when_written_back == [[]]


@pytest.mark.usefixtures('writable_font_cache')
def test_clearing_removes_the_sprite_cache_the_page_mounted(
    mocker: MockerFixture,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    cache_observers: list[types.ModuleType],
) -> None:
    """Decision 9: "Clear saved data" empties the sprite cache's own folder like the others."""
    sprite_root = tmp_path / 'sprites'
    monkeypatch.setenv(SOUND_CACHE_ROOT_VARIABLE, '')
    monkeypatch.setenv(FONT_CACHE_ROOT_VARIABLE, '')
    monkeypatch.setenv(SPRITE_CACHE_ROOT_VARIABLE, str(sprite_root))
    storage, file_system = load_browser_storage(mocker=mocker)
    cache_observers.append(storage)
    stored = sprite_root / 'no-game' / 'sprites' / '1' / 'ab' / ('ab' + 'c' * 62 + '.gsc')
    stored.parent.mkdir(parents=True)
    stored.write_bytes(b'a sprite')

    async def mount_then_clear() -> None:
        await storage.mount_engine_caches()
        clearing = asyncio.ensure_future(storage.clear_stored_files())
        await run_until(lambda: len(file_system.pending_callbacks) == 1)
        file_system.finish_one()
        await clearing

    asyncio.run(mount_then_clear())

    assert left_in([sprite_root]) == []
    assert sprite_root.is_dir()


def test_clearing_touches_only_the_folders_the_page_mounted(
    mocker: MockerFixture, tmp_path: Path
) -> None:
    """A file beside the mounted folders (the opened files') is not glitchygames' store."""
    storage, file_system = load_browser_storage(mocker=mocker)
    folders = mount_with_files(
        storage=storage, tmp_path=tmp_path, files={**STORED_FILES, 'opened/sprite.toml': 'kept'}
    )

    async def clear() -> None:
        clearing = asyncio.ensure_future(storage.clear_stored_files())
        await run_until(lambda: len(file_system.pending_callbacks) == 1)
        file_system.finish_one()
        await clearing

    asyncio.run(clear())

    assert left_in(folders) == []
    assert (tmp_path / 'opened' / 'sprite.toml').read_text(encoding='utf-8') == 'kept'


def test_clearing_waits_for_a_write_back_in_flight_before_removing_anything(
    mocker: MockerFixture, tmp_path: Path
) -> None:
    """A second FS.syncfs never overlaps the one running ("2 operations in flight at once")."""
    storage, file_system = load_browser_storage(mocker=mocker)
    folders = mount_with_files(storage=storage, tmp_path=tmp_path, files=STORED_FILES)

    async def clear_during_a_flush() -> list[str]:
        storage.flush_in_background()
        await run_until(lambda: len(file_system.pending_callbacks) == 1)
        clearing = asyncio.ensure_future(storage.clear_stored_files())
        for _ in range(20):
            await asyncio.sleep(0)
        held = left_in(folders)
        file_system.finish_one()  # the flush ends
        await run_until(lambda: len(file_system.pending_callbacks) == 1)  # the clearing's own
        file_system.finish_one()
        await clearing
        return held

    held_while_flushing = asyncio.run(clear_during_a_flush())

    assert sorted(held_while_flushing) == sorted([
        'zombies/saves.toml',
        'glitchygames/fonts/font-consent.toml',
        'glitchygames/fonts/Tiny5.ttf',
        'glitchygames/sounds/hit.wav',
        'loose.toml',
    ])
    assert file_system.most_in_flight == 1
    assert left_in(folders) == []


def test_after_clearing_nothing_is_written_back_again(
    mocker: MockerFixture, tmp_path: Path
) -> None:
    """The page is about to reload: a late save, sound or pagehide must not refill IndexedDB."""
    storage, file_system = load_browser_storage(mocker=mocker)
    mount_with_files(storage=storage, tmp_path=tmp_path, files=STORED_FILES)

    async def clear_then_write() -> int:
        clearing = asyncio.ensure_future(storage.clear_stored_files())
        await run_until(lambda: len(file_system.pending_callbacks) == 1)
        file_system.finish_one()
        await clearing
        before = file_system.write_backs
        storage.flush_soon()
        storage.flush_in_background()
        await storage.flush()
        await settle(storage=storage, file_system=file_system)
        return file_system.write_backs - before

    assert asyncio.run(clear_then_write()) == 0


def test_a_write_back_that_fails_is_raised_so_the_page_does_not_reload(
    mocker: MockerFixture, tmp_path: Path
) -> None:
    """If IndexedDB refuses the emptied folders the stored data is still there: say so."""
    storage, file_system = load_browser_storage(mocker=mocker)
    mount_with_files(storage=storage, tmp_path=tmp_path, files=STORED_FILES)
    file_system.syncfs_error = storage.JsException('Unable to connect to IndexedDB')

    with pytest.raises(storage.ClearFailedError, match='Unable to connect to IndexedDB'):
        asyncio.run(storage.clear_stored_files())


def test_a_file_that_cannot_be_removed_is_raised_naming_it(
    mocker: MockerFixture, tmp_path: Path
) -> None:
    """A failed removal is not skipped: the stored data would come back after the reload."""
    storage, _ = load_browser_storage(mocker=mocker)
    mount_with_files(storage=storage, tmp_path=tmp_path, files=STORED_FILES)
    mocker.patch.object(storage.shutil, 'rmtree', side_effect=OSError(errno.EBUSY, 'busy'))

    with pytest.raises(storage.ClearFailedError, match='Could not remove'):
        asyncio.run(storage.clear_stored_files())


def installed_button(*, storage: types.ModuleType) -> StandInElement:
    """Install the click handler on the page's button.

    Returns:
        The button.
    """
    button = storage.js.document.getElementById('clear-saved-data')
    storage.install_clear_saved_data_button(button=button)
    return button.wrapped


def click_and_settle(
    *, storage: types.ModuleType, file_system: StandInFileSystem, button: StandInElement
) -> None:
    """Click the button and finish the page's write-backs."""

    async def click() -> None:
        button.dispatch(event_type='click')
        await settle(storage=storage, file_system=file_system)

    asyncio.run(click())


def test_the_button_is_enabled_once_the_storage_is_ready(mocker: MockerFixture) -> None:
    """index.html ships it disabled; boot enables it after the folders are mounted."""
    storage, _ = load_browser_storage(mocker=mocker)
    button = storage.js.document.getElementById('clear-saved-data').wrapped
    button.disabled = True

    installed_button(storage=storage)

    assert button.disabled is False
    assert [listened for listened, _, _ in button.listeners] == ['click']


def test_cancelling_the_confirmation_deletes_nothing_and_does_not_reload(
    mocker: MockerFixture, tmp_path: Path
) -> None:
    """Cancel leaves every stored file, starts no write-back and keeps the page."""
    storage, file_system = load_browser_storage(mocker=mocker)
    folders = mount_with_files(storage=storage, tmp_path=tmp_path, files=STORED_FILES)
    button = installed_button(storage=storage)
    storage.js.confirm.answer = False

    click_and_settle(storage=storage, file_system=file_system, button=button)

    assert len(storage.js.confirm.prompts) == 1
    assert len(left_in(folders)) == len(STORED_FILES)
    assert file_system.write_backs == 0
    assert storage.js.location.reloads == 0


def test_the_confirmation_says_saves_go_too_and_names_the_rest(mocker: MockerFixture) -> None:
    """Saves are the player's data: the dialog says they are deleted, with the other stores."""
    storage, file_system = load_browser_storage(mocker=mocker)
    button = installed_button(storage=storage)

    click_and_settle(storage=storage, file_system=file_system, button=button)

    (prompt,) = storage.js.confirm.prompts
    for phrase in ('saves', 'downloaded fonts', 'font choice', 'sounds', 'cannot be undone'):
        assert phrase in prompt


def test_confirming_clears_every_store_then_reloads_the_page_after_the_write_back(
    mocker: MockerFixture, tmp_path: Path
) -> None:
    """OK: the folders are emptied, IndexedDB is written, and only then the page reloads."""
    storage, file_system = load_browser_storage(mocker=mocker)
    folders = mount_with_files(storage=storage, tmp_path=tmp_path, files=STORED_FILES)
    button = installed_button(storage=storage)
    storage.js.confirm.answer = True
    written_back_before_reload: list[int] = []
    storage.js.location.on_reload = lambda: written_back_before_reload.append(
        file_system.write_backs - file_system.in_flight
    )

    click_and_settle(storage=storage, file_system=file_system, button=button)

    assert left_in(folders) == []
    assert storage.js.location.reloads == 1
    assert written_back_before_reload == [1]


@pytest.mark.expected_log('ERROR', 'game.browser', 'Clearing the saved data failed', count=1)
def test_a_failed_clearing_says_so_on_the_page_and_does_not_reload(
    mocker: MockerFixture, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The player sees that the data is still there, the log has the cause, the page stays."""
    storage, file_system = load_browser_storage(mocker=mocker)
    mount_with_files(storage=storage, tmp_path=tmp_path, files=STORED_FILES)
    button = installed_button(storage=storage)
    storage.js.confirm.answer = True
    file_system.syncfs_error = storage.JsException('Unable to connect to IndexedDB')

    with caplog.at_level(logging.ERROR, logger='game.browser'):
        click_and_settle(storage=storage, file_system=file_system, button=button)

    status = storage.js.document.getElementById('status').wrapped
    assert 'could not be cleared' in status.textContent
    assert storage.js.location.reloads == 0
    assert any('Clearing the saved data failed' in message for message in caplog.messages)


@pytest.mark.expected_log('ERROR', 'game.browser', 'Clearing the saved data failed', count=1)
def test_a_failed_clearing_on_a_page_without_a_status_line_is_still_logged(
    mocker: MockerFixture, tmp_path: Path
) -> None:
    """The status line is a courtesy: its absence never hides the failure or reloads."""
    storage, file_system = load_browser_storage(mocker=mocker)
    mount_with_files(storage=storage, tmp_path=tmp_path, files=STORED_FILES)
    button = installed_button(storage=storage)
    storage.js.document.body.children[:] = [button]
    storage.js.confirm.answer = True
    file_system.syncfs_error = storage.JsException('Unable to connect to IndexedDB')

    click_and_settle(storage=storage, file_system=file_system, button=button)

    assert storage.js.location.reloads == 0
