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


def verified_content(*, path: Path, sha256: str, size: int | None = None) -> bytes | None:
    """Read a file whole and check it against a pinned SHA-256 (and size, when given).

    The one place a font file or a license artifact is read, hashed and compared. A file that
    cannot be read (deleted or locked by another process between looks) is a miss, never an
    error.

    Args:
        path: The file.
        sha256: The pinned SHA-256, 64 lowercase hex characters.
        size: The pinned size in bytes, or None to check the hash only.

    Returns:
        bytes | None: The file's content, or None when it is unreadable or does not match.
    """
    try:
        content = path.read_bytes()
    except OSError:
        return None
    return content if content_matches(content=content, sha256=sha256, size=size) else None


def content_matches(*, content: bytes, sha256: str, size: int | None = None) -> bool:
    """Compare bytes with a pinned SHA-256 (and size, when given).

    The one comparison every font file and license artifact goes through, whether its bytes
    were read from disk (``verified_content``) or downloaded (``glitchygames.fonts.fetch``).

    Args:
        content: The bytes.
        sha256: The pinned SHA-256, 64 lowercase hex characters.
        size: The pinned size in bytes, or None to check the hash only.

    Returns:
        bool: True when the bytes hash to the pin and, if a size is given, have that size.
    """
    if size is not None and len(content) != size:
        return False
    return hashlib.sha256(content).hexdigest() == sha256


def _is_valid_copy(*, path: Path, file: FontFile) -> bool:
    """Check a cached copy whole (a copy that cannot be read is a miss, never an error).

    Returns:
        bool: Whether the file is readable and hashes to the catalog's SHA-256.
    """
    return verified_content(path=path, sha256=file.sha256) is not None


def _verified_bundled_content(*, bundled: Path, file: FontFile) -> bytes:
    """Read a bundled file whole and check it (rule 3).

    Returns:
        bytes: The file's content.

    Raises:
        CorruptBundledFontError: The file cannot be read or its SHA-256 is not the catalog's.
    """
    content = verified_content(path=bundled, sha256=file.sha256)
    if content is None:
        message = (
            f'bundled font file {bundled} cannot be read or does not have the catalog SHA-256 '
            f'{file.sha256}'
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
