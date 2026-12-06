"""The disk cache of font files: each catalog file kept once, checked against its SHA-256.

The cache is modeled on the sound cache (``glitchygames.audio.disk_cache``) and shares its folder
and app name. The rules:

1. One file per catalog file, ``<root>/fonts/<font id>/<first 16 hex of sha256>.<format>``.
2. Where the cache lives is explicit, never guessed from whether a test is running:
   ``GLITCHYGAMES_FONT_CACHE_ROOT`` unset means the platform's cache folder
   (``state.paths.get_cache_directory('glitchygames')``, the folder the sound cache uses), a path
   means that folder, and an empty value means no disk cache (the bundled file is read in place).
   The variable is read at call time. The test harness sets it empty (tests/harness.py), so no
   test writes to a user's cache folder; a test that wants the disk sets it to its own folder.
3. A file is used only when its whole content hashes to the catalog's SHA-256. A cached copy that
   does not (a flipped byte, a truncated write) is replaced from the bundled file; a bundled file
   that does not match raises ``CorruptBundledFontError``, because nothing can repair it.
4. A write goes to a temporary file in the same folder and is then moved into place with
   ``os.replace``, so a reader never sees half a file. A cache folder that cannot be written
   logs one warning per call and the verified bundled file is used instead.
5. A file with no bundled source and no valid cached copy has no path (None): fetching it is a
   later sub-plan's job.
"""

from __future__ import annotations

import contextlib
import hashlib
import logging
import os
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Final

from glitchygames.state.paths import CACHE_APP_NAME, get_cache_directory

if TYPE_CHECKING:
    from glitchygames.fonts.catalog import FontCatalog, FontEntry, FontFile

log: logging.Logger = logging.getLogger('game.fonts')

# Rule 2: where the cache lives
FONT_CACHE_ROOT_VARIABLE: Final[str] = 'GLITCHYGAMES_FONT_CACHE_ROOT'
FONTS_FOLDER: Final[str] = 'fonts'
# Rule 1: how many hex digits of the SHA-256 name a cached file
HASH_PREFIX_LENGTH: Final[int] = 16
TEMPORARY_MARKER: Final[str] = '.writing-'


class CorruptBundledFontError(ValueError):
    """A bundled font file does not match its catalog SHA-256 (rule 3)."""


def font_cache_root() -> Path | None:
    """Find the cache root (rule 2), reading the environment at call time.

    Returns:
        Path | None: The platform cache folder when ``GLITCHYGAMES_FONT_CACHE_ROOT`` is unset,
            its path when it is set, or None (no disk cache) when it is empty.
    """
    configured = os.environ.get(FONT_CACHE_ROOT_VARIABLE)
    if configured is None:
        return get_cache_directory(CACHE_APP_NAME)
    return Path(configured) if configured else None


def cached_font_path(*, root: Path, entry: FontEntry, file: FontFile) -> Path:
    """Name where a catalog file is cached (rule 1).

    Args:
        root: The cache root (``font_cache_root``).
        entry: The face the file belongs to.
        file: The catalog file.

    Returns:
        Path: ``<root>/fonts/<font id>/<first 16 hex of sha256>.<format>``.
    """
    return root / FONTS_FOLDER / entry.id / f'{file.sha256[:HASH_PREFIX_LENGTH]}.{file.format}'


def _is_valid_copy(*, path: Path, file: FontFile) -> bool:
    """Check a cached copy whole.

    A copy that cannot be read (deleted or locked by another process between looks) is a miss,
    never an error.

    Returns:
        bool: Whether the file is readable and hashes to the catalog's SHA-256.
    """
    try:
        content = path.read_bytes()
    except OSError:
        return False
    return hashlib.sha256(content).hexdigest() == file.sha256


def _verified_bundled_content(*, bundled: Path, file: FontFile) -> bytes:
    """Read a bundled file whole and check it (rule 3).

    Returns:
        bytes: The file's content.

    Raises:
        CorruptBundledFontError: The content's SHA-256 is not the catalog's.
    """
    content = bundled.read_bytes()
    actual = hashlib.sha256(content).hexdigest()
    if actual != file.sha256:
        message = (
            f'bundled font file {bundled} has SHA-256 {actual}, but the catalog says {file.sha256}'
        )
        raise CorruptBundledFontError(message)
    return content


def _write_atomically(*, destination: Path, content: bytes) -> None:
    """Write a file through a temporary file in its folder, then move it into place (rule 4)."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        dir=destination.parent, prefix=f'{destination.name}{TEMPORARY_MARKER}'
    )
    temporary_path = Path(temporary_name)
    try:
        with os.fdopen(descriptor, 'wb') as temporary_file:
            temporary_file.write(content)
        temporary_path.replace(destination)
    except BaseException:
        with contextlib.suppress(OSError):
            temporary_path.unlink()
        raise


def ensure_cached(
    *,
    catalog: FontCatalog,
    entry: FontEntry,
    file: FontFile,
    root: Path | None,
) -> Path | None:
    """Find a usable, hash-checked path for a catalog file, caching it on the way (rules 3-5).

    A bundled file that does not match the catalog's SHA-256 raises ``CorruptBundledFontError``
    (from ``_verified_bundled_content``).

    Args:
        catalog: The catalog the entry came from (it locates bundled files).
        entry: The face the file belongs to.
        file: The catalog file.
        root: The cache root, or None to read the bundled file in place.

    Returns:
        Path | None: The cached copy, or the verified bundled file when there is no cache or it
            cannot be written, or None when the file has no bundled source and no valid cached
            copy.

    """
    bundled = catalog.bundled_path(file=file)
    cached = None if root is None else cached_font_path(root=root, entry=entry, file=file)
    if cached is not None and _is_valid_copy(path=cached, file=file):
        return cached
    if bundled is None:
        return None
    content = _verified_bundled_content(bundled=bundled, file=file)
    if cached is None:
        return bundled
    try:
        _write_atomically(destination=cached, content=content)
    except OSError as error:
        log.warning('Font cache %s is not writable (%s); using the bundled file', root, error)
        return bundled
    if not _is_valid_copy(path=cached, file=file):
        log.warning(
            'Cached font %s does not match its SHA-256 after writing; using %s', cached, bundled
        )
        return bundled
    return cached
