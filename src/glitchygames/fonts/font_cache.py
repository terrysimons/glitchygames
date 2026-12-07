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
   logs one warning per call and the verified bundled file is used instead. The cache's text
   records (the loader's consent file) share this write through ``write_text_atomically``.
5. A file with no bundled source and no valid cached copy has no path (None): fetching it is a
   later sub-plan's job.
6. Fetched bytes are stored by ``store_fetched`` (a font file) and by
   ``font_licenses.store_artifact`` (a license artifact) at the same place a bundled file is
   cached or an artifact is looked up, under the cache root only (never a path built from the
   package). Both go through ``write_verified``, the one place that checks the bytes against the
   pin once more and then writes them with rule 4's atomic write; so bundled and fetched bytes
   share one write path, and bytes of another hash are refused before anything is written. A
   disabled cache (rule 2, an empty root) has nowhere to store: ``store_fetched`` and
   ``store_artifact`` raise ``FontCacheDisabledError`` (``require_cache_root``), and the caller
   reports the face unavailable. A stored file resolves on the next lookup with no fetch.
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


class FontCacheDisabledError(RuntimeError):
    """Fetched bytes cannot be stored because the font cache is disabled (rule 6)."""


class FetchedContentMismatchError(ValueError):
    """Bytes offered for storing do not match the SHA-256 (or size) the catalog pins (rule 6)."""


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


def write_text_atomically(*, destination: Path, text: str) -> None:
    """Write a text file under the cache root with rule 4's atomic write, in plain text mode.

    The font cache's other records (the loader's consent file) share the font files' write, so a
    reader never sees half of one either.

    Args:
        destination: Where the file goes.
        text: Its content (written with the platform's own line ends).

    A folder or file that cannot be written raises ``OSError`` from the write, and nothing is
    left half-written: the caller decides what that means.
    """
    _write_atomically(destination=destination, content=text)


def _write_atomically(*, destination: Path, content: bytes | str) -> None:
    """Write a file through a temporary file in its folder, then move it into place (rule 4).

    Bytes are written as they are; text in plain text mode (UTF-8, the platform's line ends).
    """
    destination.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        dir=destination.parent, prefix=f'{destination.name}{TEMPORARY_MARKER}'
    )
    temporary_path = Path(temporary_name)
    try:
        _write_descriptor(descriptor=descriptor, content=content)
        temporary_path.replace(destination)
    except BaseException:
        with contextlib.suppress(OSError):
            temporary_path.unlink()
        raise


def _write_descriptor(*, descriptor: int, content: bytes | str) -> None:
    """Write bytes as they are, or text in plain text mode (UTF-8, the platform's line ends)."""
    if isinstance(content, bytes):
        with os.fdopen(descriptor, 'wb') as binary_file:
            binary_file.write(content)
    else:
        with os.fdopen(descriptor, 'w', encoding='utf-8') as text_file:
            text_file.write(content)


def require_cache_root(*, root: Path | None, purpose: str) -> Path:
    """Insist on a cache root to store fetched bytes in (rule 6).

    Args:
        root: The cache root (``font_cache_root``), or None when the disk cache is disabled.
        purpose: What would be stored, for the error message.

    Returns:
        Path: The root.

    Raises:
        FontCacheDisabledError: The cache is disabled (``root`` is None).
    """
    if root is None:
        message = (
            f'cannot store {purpose}: the font cache is disabled '
            f'({FONT_CACHE_ROOT_VARIABLE} is empty)'
        )
        raise FontCacheDisabledError(message)
    return root


def write_verified(
    *, destination: Path, content: bytes, sha256: str, size: int | None = None, purpose: str
) -> Path:
    """Check bytes against their pin once more, then write them atomically (rule 6).

    The one write path for fetched font files and license artifacts.

    Args:
        destination: Where the file goes (under the cache root).
        content: The bytes.
        sha256: The pinned SHA-256, 64 lowercase hex characters.
        size: The pinned size in bytes, or None to check the hash only.
        purpose: What is stored, for the error message.

    Returns:
        Path: The destination.

    Raises:
        FetchedContentMismatchError: The bytes are not the pinned ones; nothing is written.
    """
    if not content_matches(content=content, sha256=sha256, size=size):
        message = f'refusing to store {purpose}: the bytes do not match the pinned SHA-256 {sha256}'
        raise FetchedContentMismatchError(message)
    _write_atomically(destination=destination, content=content)
    return destination


def store_fetched(*, root: Path | None, entry: FontEntry, file: FontFile, content: bytes) -> Path:
    """Store a fetched font file where ``ensure_cached`` looks for it (rule 6).

    Args:
        root: The cache root (``font_cache_root``), or None when the cache is disabled.
        entry: The face the file belongs to.
        file: The catalog file the bytes are for.
        content: The fetched bytes.

    Returns:
        Path: The stored file, ``<root>/fonts/<font id>/<first 16 hex of sha256>.<format>``.

    A disabled cache (``root`` None) raises ``FontCacheDisabledError``, bytes that do not hash to
    the catalog's SHA-256 raise ``FetchedContentMismatchError``, and a folder that cannot be
    written raises ``OSError`` (nothing is left half written).
    """
    purpose = f'{entry.id} {file.format} file'
    return write_verified(
        destination=cached_font_path(
            root=require_cache_root(root=root, purpose=purpose), entry=entry, file=file
        ),
        content=content,
        sha256=file.sha256,
        size=file.bytes,
        purpose=purpose,
    )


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
