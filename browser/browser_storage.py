"""Persistent save storage in the browser (IndexedDB through Emscripten's IDBFS).

Pyodide's filesystem is in memory: files written under ``Path.home()`` (where glitchygames.state
keeps saves on this platform: ~/.local/share/<app>) vanish when the page reloads. IDBFS keeps a
directory in IndexedDB, but only when told: ``FS.syncfs(True)`` loads it into memory before use,
``FS.syncfs(False)`` writes changes back. browser/boot.py mounts it before the game starts (over
the saves' folder, then ``mount_engine_caches``: the sound, font and sprite caches' roots),
flushes after every save (glitchygames.state ``observe_disk_save_changes``), after every burst
of written sounds, stored fonts and written sprites (glitchygames.audio.disk_cache
``observe_sound_writes``, glitchygames.fonts.font_cache ``observe_font_writes`` and
glitchygames.sprites.disk_cache ``observe_sprite_writes``, through ``flush_soon``), and when the
page is hidden. The page's "Clear saved data" button empties every mounted folder and writes that
back (``clear_stored_files``, ``install_clear_saved_data_button``).
Verified across reloads in Chromium and WebKit (../pygame-ce-wasm, results V1-*);
the font cache across reloads in Chrome (Task 17 of
plans/2026-12-06-font-library-3-fetcher-and-cache-tools.md).
"""

import asyncio
import errno
import logging
import os
import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, runtime_checkable

import js
import pyodide_js
from browser_page import element_by_id
from browser_tasks import start_in_background
from pyodide.ffi import JsException, create_once_callable, create_proxy, jsnull

if TYPE_CHECKING:
    from pyodide.ffi import JsProxy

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

# The folders mount_persistent_directory mounted: everything glitchygames stores in the browser
# (saves, the font choice, downloaded fonts, cached sounds) is in them, and nothing else is
_mounted_folders: list[Path] = []

# Holds 'cleared' once the page's stored files were cleared: the page is about to reload, so a
# write-back now (a late save, a cached sound, the page hiding as it reloads) would refill
# IndexedDB
_clearing_state: set[str] = set()

# The clicks' own tasks (apart from the flushes: clearing waits for those, never for itself)
_pending_clears: set[asyncio.Task[None]] = set()

# What the page's "Clear saved data" confirmation says: saves are the player's data, so it says
# they go, and that every game on this site shares these stores (IDBFS keeps one database per
# mounted folder, per site, not per game)
CLEAR_CONFIRMATION = (
    'Clear saved data?\n\n'
    'This deletes everything GlitchyGames stored in this browser for this site, for every '
    'GlitchyGames game on it: saves (your progress is deleted too), downloaded fonts and your '
    'font choice, and cached sounds.\n\n'
    'This cannot be undone. The page reloads afterwards.'
)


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
        _mounted_folders.append(Path(path))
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
    if 'cleared' in _clearing_state:
        return None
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


class ClearFailedError(Exception):
    """The stored files could not all be removed, or their removal could not be written back."""


def _remove_folder_contents(folder: Path) -> list[str]:
    """Remove everything inside ``folder`` (the mounted folder itself stays: it is a mount point).

    Returns:
        One text per entry that could not be removed.
    """
    problems: list[str] = []
    for entry in sorted(folder.iterdir()):
        try:
            if entry.is_dir() and not entry.is_symlink():
                shutil.rmtree(entry)
            else:
                entry.unlink()
        except OSError as error:
            problems.append(f'{entry}: {error}')
    return problems


async def clear_stored_files() -> None:
    """Delete everything glitchygames stores in this browser: every mounted folder, then IndexedDB.

    The IDBFS databases themselves are not deleted: Emscripten keeps each one's connection open,
    so ``indexedDB.deleteDatabase`` would sit blocked until the page unloads. Emptying the
    mounted folders and writing that back removes every record from them through IDBFS's own
    path. Flushes in flight finish first (a second FS.syncfs must not overlap), and afterwards
    none starts (``flush`` does nothing), so nothing refills the stores before the reload.

    Raises:
        ClearFailedError: When a file could not be removed or the write-back failed; the stored
            data is then still there.
    """
    _clearing_state.add('cleared')
    # A flush_soon pass scheduled for the next turn starts as a task first; then wait out each
    # flush in flight (a finished pass owes none: with 'cleared' set, flush() writes nothing)
    await asyncio.sleep(0)
    while _pending_flushes:
        await asyncio.wait(set(_pending_flushes))
    problems = [
        problem for folder in _mounted_folders for problem in _remove_folder_contents(folder)
    ]
    if problems:
        message = 'Could not remove ' + '; '.join(problems)
        raise ClearFailedError(message)
    error = await _sync(populate=False)
    if error is not None:
        message = f'Could not write the cleared storage back to IndexedDB: {error}'
        raise ClearFailedError(message)


async def _confirm_and_clear() -> None:
    """Ask the player; on OK clear the stored files and reload the page, else do nothing."""
    if not js.confirm(CLEAR_CONFIRMATION):
        return
    try:
        await clear_stored_files()
    except ClearFailedError as error:
        LOG.exception('Clearing the saved data failed')
        status = element_by_id(element_id='status')
        if status is not None:
            status.textContent = f'The saved data could not be cleared ({error}). Reload to retry.'
        return
    js.location.reload()


def install_clear_saved_data_button(*, button: JsProxy) -> None:
    """Make the page's "Clear saved data" button work (index.html ships it disabled).

    Args:
        button: The page's button element.
    """

    def on_click(_event: object) -> None:
        start_in_background(
            work=_confirm_and_clear(),
            description='Clearing the saved data',
            keep_in=_pending_clears,
        )

    button.addEventListener('click', create_proxy(on_click))
    button.disabled = False


def flush_on_page_hide() -> None:
    """Start a flush when the page is hidden or unloaded (best effort: it is asynchronous)."""

    def on_hide(_event: object) -> None:
        flush_in_background()

    handler = create_proxy(on_hide)
    js.window.addEventListener('pagehide', handler)
    js.document.addEventListener('visibilitychange', handler)


def flush_after_cache_writes(_path: Path) -> None:
    """Flush the engine's caches once a burst of written sounds, fonts or sprites is over."""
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
    """Mount the sound, font and sprite caches' roots on IDBFS, then observe their writes.

    Each folder is loaded (what earlier visits stored, so a font is downloaded once, not per
    visit: decision 11 of the font library's sub-plan 3; a sprite compiled once, decision 9 of
    plans/2026-12-28-persistent-sprite-compile-cache.md), and each written sound, stored font
    and written sprite asks for a flush (``flush_soon``: one write-back per burst).

    Returns:
        Each mount's report, for the log.
    """
    from glitchygames.audio.disk_cache import observe_sound_writes, sound_cache_root
    from glitchygames.fonts.font_cache import font_cache_root, observe_font_writes
    from glitchygames.sprites.disk_cache import observe_sprite_writes, sprite_cache_root

    sound_root = sound_cache_root()
    font_root = font_cache_root()
    sprite_root = sprite_cache_root()
    reports = [
        await mount_persistent_directory(str(folder))
        for folder in cache_folders_to_mount(roots=[sound_root, font_root, sprite_root])
    ]
    if sound_root is not None:
        observe_sound_writes(observer=flush_after_cache_writes)
    if font_root is not None:
        observe_font_writes(observer=flush_after_cache_writes)
    if sprite_root is not None:
        observe_sprite_writes(observer=flush_after_cache_writes)
    return reports
