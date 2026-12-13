"""Persistent save storage in the browser (IndexedDB through Emscripten's IDBFS).

Pyodide's filesystem is in memory: files written under ``Path.home()`` (where glitchygames.state
keeps saves on this platform: ~/.local/share/<app>) vanish when the page reloads. IDBFS keeps a
directory in IndexedDB, but only when told: ``FS.syncfs(True)`` loads it into memory before use,
``FS.syncfs(False)`` writes changes back. browser/boot.py mounts it before the game starts (over
the saves' folder, then ``mount_engine_caches``: the sound cache's and the font cache's roots),
flushes after every save (glitchygames.state ``observe_disk_save_changes``), after every burst
of written sounds and stored fonts (glitchygames.audio.disk_cache ``observe_sound_writes`` and
glitchygames.fonts.font_cache ``observe_font_writes``, through ``flush_soon``), and when the
page is hidden. Verified across reloads in Chromium and WebKit (../pygame-ce-wasm, results V1-*);
the font cache across reloads in Chrome (Task 17 of
plans/2026-12-06-font-library-3-fetcher-and-cache-tools.md).
"""

import asyncio
import errno
import logging
import os
from pathlib import Path
from typing import Protocol, runtime_checkable

import js
import pyodide_js
from browser_tasks import start_in_background
from pyodide.ffi import JsException, create_once_callable, create_proxy, jsnull

LOG = logging.getLogger('game.browser')

file_system = pyodide_js.FS

# How IDBFS fails, from Pyodide 314.0.3's Emscripten (src/lib/libfs.js, libidbfs.js) and measured
# in a page (fix round 3 of the Task 17 report):
# - FS.mount throws FS.ErrnoError. Already mounted (EBUSY) or not a folder (ENOTDIR) arrive as
#   pyodide.ffi.JsException; a folder that does not exist (ENOENT, thrown from FS.lookupPath)
#   arrives as SystemError ("exception <class 'pyodide.ffi.JsProxy'> is not a BaseException
#   subclass"), Pyodide's own mishandling of that throw. Reading a filesystem the page's FS does
#   not have (a Pyodide that renamed IDBFS) is AttributeError.
# - FS.syncfs reports almost every failure through its callback: an IndexedDB DOMException, an
#   FS.ErrnoError, an Error or a plain string ("Unable to connect to IndexedDB"), each read as
#   its text. Only IDBFS's first walk of a mounted folder (FS.readdir) is outside its try
#   blocks: it throws out of FS.syncfs itself, JsException again.
MOUNT_ERRORS: tuple[type[Exception], ...] = (JsException, SystemError, AttributeError)
# FS.ErrnoError has no message (its class is only ``constructor(errno){this.errno=errno}``), so
# its text is "[object Object]": error_text names it by its errno. Pyodide hands the object over
# as it is only when IDBFS passes it to a syncfs callback. When it is thrown (every FS.mount
# failure, and a syncfs that throws at once), Pyodide 314.0.3 replaces it with an Error of its
# own that keeps no errno (measured: no errno, cause or reference to the thrown object), so
# those reports can only say a JavaScript value was thrown.


@runtime_checkable
class NumberedError(Protocol):
    """An error that carries an errno (FS.ErrnoError, as a syncfs callback receives it)."""

    errno: object


def error_text(error: object) -> str:
    """Describe an error from Emscripten's file system for the log.

    Args:
        error: What was thrown or passed to a callback: an FS.ErrnoError (named by its errno),
            or any other error or string (its text).

    Returns:
        The text.
    """
    if not isinstance(error, NumberedError) or not isinstance(error.errno, int):
        return str(error)
    number = error.errno
    return f'ErrnoError {errno.errorcode.get(number, "unknown")} ({number}): {os.strerror(number)}'


# Flushes started without waiting for them (flush_in_background). Kept until done: the event
# loop holds only weak references to tasks, and one nobody holds can be collected mid-flush
_pending_flushes: set[asyncio.Task[str | None]] = set()

# flush_soon's one flush at a time: 'scheduled' (not started yet: a request joins it), 'running'
# (a request asks for one more pass after it), 'again' (that pass is owed)
_sound_flush_state: set[str] = set()


async def _sync(*, populate: bool) -> str | None:
    """Run FS.syncfs and wait for its callback.

    Returns:
        None on success, else the error text.
    """
    future = asyncio.get_running_loop().create_future()

    def done(error: object = None) -> None:
        # Emscripten passes JS null (pyodide.ffi.jsnull in Python) on success
        if not future.done():
            future.set_result(None if error is None or error is jsnull else error_text(error))

    try:
        file_system.syncfs(populate, create_once_callable(done))
    except JsException as error:
        return error_text(error)
    return await future


async def mount_persistent_directory(path: str) -> dict[str, object]:
    """Mount IDBFS at `path` and load what earlier page loads stored there.

    Returns:
        What happened, for the probe log.
    """
    # In memory (Pyodide's MEMFS): nothing here blocks
    Path(path).mkdir(parents=True, exist_ok=True)  # ruff: ignore[blocking-path-method-in-async-function]
    report: dict[str, object] = {'path': path}
    try:
        file_system.mount(file_system.filesystems.IDBFS, js.Object.new(), path)
        report['mounted'] = True
    except MOUNT_ERRORS as error:
        report['mounted'] = f'FAILED: {type(error).__name__}: {error_text(error)}'
        return report
    report['load_error'] = await _sync(populate=True)
    return report


async def flush() -> str | None:
    """Write every mounted IDBFS directory back to IndexedDB; a failure is logged as a warning.

    Logged here, as the flushes nobody waits for (after a save or a cached file, the page hidden)
    and the final one when the game ends have no one else to report it
    (bugs/2026-12-13-browser-failed-file-open-is-silent.md, sibling sweep).

    Returns:
        None on success, else the error text.
    """
    error = await _sync(populate=False)
    if error is not None:
        LOG.warning('Writing the stored files back to IndexedDB failed: %s', error)
    return error


def flush_in_background() -> None:
    """Start a flush without waiting for it (kept referenced until it finishes)."""
    start_in_background(
        work=flush(),
        description='A background write-back to IndexedDB',
        keep_in=_pending_flushes,
    )


def flush_soon() -> None:
    """Flush soon, with at most one such flush in flight: one write-back for a burst of requests.

    Sounds are written one at a time, across a scene's setup and later frames, and each asks to
    flush. A request with nothing scheduled schedules a flush for the event loop's next turn; a
    request while one is scheduled joins it; a request while one is running asks for one more
    pass once it ends (its files changed after the running pass may have read them). So no two
    of these FS.syncfs calls overlap, and none of the requested changes is left unwritten.
    """
    if 'scheduled' in _sound_flush_state:
        return
    if 'running' in _sound_flush_state:
        _sound_flush_state.add('again')
        return
    _sound_flush_state.add('scheduled')
    asyncio.get_running_loop().call_soon(_start_sound_flush)


def _start_sound_flush() -> None:
    _sound_flush_state.discard('scheduled')
    _sound_flush_state.add('running')
    start_in_background(
        work=_sound_flush_passes(),
        description='A write-back to IndexedDB after cache writes',
        keep_in=_pending_flushes,
    )


async def _sound_flush_passes() -> str | None:
    """Flush, and flush again while requests arrived during the last pass.

    Returns:
        The last pass's error text, or None.
    """
    try:
        while True:
            _sound_flush_state.discard('again')
            error = await flush()
            if 'again' not in _sound_flush_state:
                return error
    finally:
        _sound_flush_state.discard('running')


def flush_on_page_hide() -> None:
    """Start a flush when the page is hidden or unloaded (best effort: it is asynchronous)."""

    def on_hide(_event: object) -> None:
        flush_in_background()

    handler = create_proxy(on_hide)
    js.window.addEventListener('pagehide', handler)
    js.document.addEventListener('visibilitychange', handler)


def flush_after_cache_writes(_path: Path) -> None:
    """Flush the engine's caches once a burst of written sounds or stored fonts is over."""
    flush_soon()


def cache_folders_to_mount(*, roots: list[Path | None]) -> list[Path]:
    """Name the folders that hold these cache roots, each mounted once.

    In the page both caches default to one folder (``~/.cache/glitchygames``): IDBFS cannot be
    mounted twice over one path, and a mount inside a mounted folder would split that folder's
    files between two stores, so a root at or inside an earlier one is held by its mount, and a
    root that holds earlier ones takes their place.

    Args:
        roots: The cache roots, in mount order; None (a disabled cache) is passed over.

    Returns:
        The folders to mount, in order: each root is at or inside exactly one, and none is inside
            another.
    """
    folders: list[Path] = []
    for root in roots:
        if root is None or any(root.is_relative_to(folder) for folder in folders):
            continue
        folders = [folder for folder in folders if not folder.is_relative_to(root)]
        folders.append(root)
    return folders


async def mount_engine_caches() -> list[dict[str, object]]:
    """Mount the sound cache's and the font cache's roots on IDBFS, then observe their writes.

    Each folder is loaded (what earlier visits stored, so a font is downloaded once, not per
    visit: decision 11 of the font library's sub-plan 3), and each written sound and stored font
    asks for a flush (``flush_soon``: one write-back per burst).

    Returns:
        Each mount's report, for the log.
    """
    from glitchygames.audio.disk_cache import observe_sound_writes, sound_cache_root
    from glitchygames.fonts.font_cache import font_cache_root, observe_font_writes

    sound_root = sound_cache_root()
    font_root = font_cache_root()
    reports = [
        await mount_persistent_directory(str(folder))
        for folder in cache_folders_to_mount(roots=[sound_root, font_root])
    ]
    if sound_root is not None:
        observe_sound_writes(observer=flush_after_cache_writes)
    if font_root is not None:
        observe_font_writes(observer=flush_after_cache_writes)
    return reports
