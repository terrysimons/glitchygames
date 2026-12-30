"""The files of a disk cache, whatever it caches: the code the sound and sprite caches share.

plans/2026-12-28-persistent-sprite-compile-cache.md, decision 1 (the owner, 2026-12-28: "do it the
same way we do for sound"). What is not about one kind of cached thing lives here, once:

1. The root variable's three states (``cache_root``): unset is the platform cache folder
   (``state.paths.get_cache_directory``), a path is that folder, an empty value is no disk layer
   at all (None). Read at call time, never at import. Each cache names its own variable.
2. A game's folder is one plain name inside the root (``GAME_FOLDER_NAME``), and no game may be
   named ``engine``, the folder of the engine's own files kept once for every game:
   ``<root>/<game>/<kind>/<version>/`` (``game_directory``) and ``<root>/engine/<kind>/<version>/``
   (``engine_directory``).
3. A file is ``<directory>/<key[:2]>/<key><suffix>`` (``file_path``).
4. A write goes to a temporary file of its own in the same folder (``<name>.writing-*``) and is
   then moved into place (``write_aside_then_replace``), so a reader never sees half a file and
   two writers of one file never share a temporary file. A write the system refuses (Windows will
   not replace a file another process has open) is logged and reported, never raised; a cache
   whose callers decide what a refusal means calls ``write_whole_or_raise`` and gets the
   ``OSError``.
5. Writers of one file in several processes take its lock file first (``write_lock``, a kernel
   lock through ``filelock``, released if its process dies). A lock not had in time gives way:
   the caller compiles without writing. In the browser (``sys.platform`` is ``emscripten``) a
   page runs one Python process, so no lock is taken and ``filelock``, which the browser bundle
   does not install, is imported only where one is.
6. ``prune`` removes every temporary file a killed writer left (only one older than
   ``STALE_TEMPORARY_FILE_SECONDS``: a newer one may be another process's write in progress),
   then the oldest written files until the folder is at most its limit. Lock files are never
   removed: one held by another process must stay the same file.
7. The write observers (``WriteObservers``): a cache keeps one, as module state of its own (the
   browser's page flushes its IndexedDB-backed files through it), and ``notify`` tells each
   observer the path of a file once it is in place.

A hit writes nothing: a read is a pure read, because SD cards (a Raspberry Pi's) wear from writes
(the owner, 2026-11-15). The reading of a file, and what a file holds, stay with each cache.

This module imports the standard library and ``glitchygames.state.paths``, ``clock`` and
``browser_platform``; ``filelock`` only when it takes a write lock outside the browser.
"""

from __future__ import annotations

import contextlib
import operator
import os
import re
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Final

from glitchygames import browser_platform, clock
from glitchygames.state.paths import CACHE_APP_NAME, get_cache_directory

if TYPE_CHECKING:
    import logging
    from collections.abc import Callable, Generator

TEMPORARY_MARKER: Final[str] = '.writing-'
KEY_PREFIX_LENGTH: Final[int] = 2
LOCK_SUFFIX: Final[str] = '.lock'
# Rule 2: a game's folder is one plain name inside the root
GAME_FOLDER_NAME: Final[re.Pattern[str]] = re.compile(r'[A-Za-z0-9_.-]+')
# The engine's own files' folder under the root, beside the games' (rule 2): shared by every game
ENGINE_CACHE_FOLDER: Final[str] = 'engine'
# Rule 5: how long a writer waits for another process writing the same file
DEFAULT_WRITE_LOCK_TIMEOUT_SECONDS: Final[float] = 5.0
# Rule 6: a temporary file older than this is a killed writer's, removed by a prune; a newer one
# may be another process's write in progress (a write takes milliseconds; the lock waits 5 seconds)
STALE_TEMPORARY_FILE_SECONDS: Final[float] = 60.0


def cache_root(*, variable: str) -> Path | None:
    """Find a cache's root from its environment variable (rule 1).

    Args:
        variable: The cache's own root variable (``GLITCHYGAMES_SOUND_CACHE_ROOT``).

    Returns:
        The platform cache folder when the variable is unset, its path when it is set, or None (no
        disk layer) when it is empty.
    """
    configured = os.environ.get(variable)
    if configured is None:
        return get_cache_directory(CACHE_APP_NAME)
    return Path(configured) if configured else None


def game_directory(*, root: Path, game: str, kind_folder: str, version: int) -> Path:
    """Name the folder a game's files of one kind and version live in (rule 2).

    Args:
        root: The cache root (``cache_root``).
        game: The game's folder name (its package name): one plain name, never a path.
        kind_folder: The kind's folder name (``sounds``).
        version: The kind's version (its render or compile version).

    Returns:
        ``<root>/<game>/<kind_folder>/<version>``.

    Raises:
        ValueError: The game name is empty, ``.`` or ``..``, has anything but letters, digits,
            ``_``, ``-`` and ``.``, or is ``engine`` (the engine's folder).
    """
    if GAME_FOLDER_NAME.fullmatch(game) is None or game in {'.', '..'}:
        message = f'a game cache folder is one plain name (letters, digits, _ - .), got {game!r}'
        raise ValueError(message)
    if game == ENGINE_CACHE_FOLDER:
        message = f'no game may be named {game!r}: it is the engine folder, shared by every game'
        raise ValueError(message)
    return root / game / kind_folder / str(version)


def engine_directory(*, root: Path, kind_folder: str, version: int) -> Path:
    """Name the folder the engine's own files of one kind and version live in (rule 2).

    Args:
        root: The cache root (``cache_root``).
        kind_folder: The kind's folder name (``sounds``).
        version: The kind's version.

    Returns:
        ``<root>/engine/<kind_folder>/<version>``.
    """
    return root / ENGINE_CACHE_FOLDER / kind_folder / str(version)


def file_path(*, directory: Path, key: str, suffix: str) -> Path:
    """Name a file by its key (rule 3).

    Args:
        directory: The kind's folder, already versioned.
        key: The file's key.
        suffix: The kind's file suffix (``.wav``).

    Returns:
        ``<directory>/<key[:2]>/<key><suffix>``.
    """
    return directory / key[:KEY_PREFIX_LENGTH] / f'{key}{suffix}'


def kind_files(*, directory: Path, suffix: str) -> list[Path]:
    """List a folder's cache files of one suffix (a write's temporary files and locks are left out).

    Args:
        directory: The kind's folder.
        suffix: The kind's file suffix.

    Returns:
        The files, sorted (none when the folder does not exist).
    """
    if not directory.is_dir():
        return []
    return sorted(directory.glob(f'*/*{suffix}'))


def total_bytes(*, directory: Path, suffix: str) -> int:
    """Total a folder's cache files.

    Returns:
        Their bytes (0 when the folder does not exist).
    """
    return sum(path.stat().st_size for path in kind_files(directory=directory, suffix=suffix))


def read_whole(*, path: Path) -> bytes:
    """Read a cache file's bytes: the one binary read for every cache file (sounds, sprites).

    A cache file is a whole file or absent (rule 4), so it is read whole, never held open.

    Args:
        path: The file.

    Returns:
        Its bytes. A file that is missing or cannot be read raises ``OSError``; the caller
        decides what that means (a miss, or a damaged file reported).
    """
    return path.read_bytes()


def write_whole_or_raise(*, path: Path, content: bytes | str) -> None:
    """Write a file whole or not at all, and raise what the system refuses (rule 4).

    The write ``write_aside_then_replace`` makes, for a cache whose callers decide what a refused
    write means (the font cache reports it as the reason a face failed).

    Args:
        path: The file's final path; its folder is made.
        content: Bytes, written as they are, or text, written in plain text mode (UTF-8, the
            platform's line ends).

    A write or move the system refuses raises ``OSError``, and no temporary file is left behind.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f'{path.name}{TEMPORARY_MARKER}', dir=path.parent
    )
    temporary = Path(temporary_name)
    try:
        if isinstance(content, bytes):
            with os.fdopen(descriptor, 'wb') as binary_file:
                binary_file.write(content)
        else:
            with os.fdopen(descriptor, 'w', encoding='utf-8') as text_file:
                text_file.write(content)
        temporary.replace(path)
    finally:
        with contextlib.suppress(OSError):
            temporary.unlink(missing_ok=True)


def write_aside_then_replace(
    *, path: Path, data: bytes, logger: logging.Logger, description: str
) -> bool:
    """Write a file whole or not at all (rule 4).

    Args:
        path: The file's final path.
        data: Its bytes.
        logger: The cache's logger, told of a refused write.
        description: What the file is, for that log line (``Sound <key>``).

    Returns:
        Whether it was written (a write the system refused is logged instead).
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        write_whole_or_raise(path=path, content=data)
    except OSError as error:
        logger.warning('%s was not written to the disk cache: %s', description, error)
        return False
    return True


@contextlib.contextmanager
def write_lock(
    *, path: Path, timeout_seconds: float, logger: logging.Logger, description: str
) -> Generator[bool]:
    """Hold a file's cross-process write lock while it is read again, built and written (rule 5).

    Args:
        path: The file the lock guards; its lock file is beside it.
        timeout_seconds: How long to wait for another process.
        logger: The cache's logger, told when the lock was not had.
        description: What the file is, for that log line (``Sound <key>``).

    Yields:
        Whether the lock is held (False after ``timeout_seconds``: write nothing). Always True in
        the browser, which takes no lock.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    # The browser (Pyodide) runs one Python process per page, so no write lock (rule 5)
    if browser_platform.in_browser():
        yield True
        return
    # Here, not at the top: the browser bundle does not install filelock (rule 5)
    from filelock import FileLock, Timeout

    lock = FileLock(f'{path}{LOCK_SUFFIX}', timeout=timeout_seconds)
    try:
        lock.acquire()
    except Timeout:
        logger.info('%s: another process holds its cache lock; not writing it', description)
        yield False
        return
    try:
        yield True
    finally:
        lock.release()


def prune(*, directory: Path, suffix: str, limit_bytes: int) -> None:
    """Remove stale temporary files, then the oldest written files until under the limit (rule 6).

    Args:
        directory: The kind's folder.
        suffix: The kind's file suffix.
        limit_bytes: The most the folder's files may hold afterwards.
    """
    if not directory.is_dir():
        return
    stale_before = clock.raw_wall_clock_time().timestamp() - STALE_TEMPORARY_FILE_SECONDS
    for leftover in directory.glob(f'*/*{TEMPORARY_MARKER}*'):
        with contextlib.suppress(FileNotFoundError):
            if leftover.stat().st_mtime < stale_before:
                leftover.unlink(missing_ok=True)
    files = sorted(
        (
            (path.stat().st_mtime, path.stat().st_size, path)
            for path in kind_files(directory=directory, suffix=suffix)
        ),
        key=operator.itemgetter(0),
    )
    total = sum(size for _written, size, _path in files)
    for _written, size, path in files:
        if total <= limit_bytes:
            break
        path.unlink(missing_ok=True)
        total -= size


class WriteObservers:
    """A cache's list of write observers (rule 7); the list is the cache's own module state."""

    def __init__(self) -> None:
        """Start with no observers."""
        self._observers: list[Callable[[Path], None]] = []

    def observe(self, *, observer: Callable[[Path], None]) -> None:
        """Add an observer.

        Args:
            observer: Called with each written file's path, once it is in place.
        """
        self._observers.append(observer)

    def stop_observing(self, *, observer: Callable[[Path], None]) -> None:
        """Remove an observer (nothing if it was not there).

        Args:
            observer: An observer given to ``observe``.
        """
        with contextlib.suppress(ValueError):
            self._observers.remove(observer)

    def notify(self, *, path: Path) -> None:
        """Tell each observer a file is in place.

        Args:
            path: The written file.
        """
        # A copy: an observer may stop observing while it is told
        for observer in self._observers.copy():
            observer(path)
