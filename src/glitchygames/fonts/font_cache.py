"""The disk cache of font files: each catalog file kept once, checked against its SHA-256.

The cache is modeled on the sound cache (``glitchygames.audio.disk_cache``) and shares its folder
and app name. The rules:

1. One file per catalog file, ``<root>/fonts/<font id>/<first 16 hex of sha256>.<format>``.
2. Where the cache lives is explicit, never guessed from whether a test is running:
   ``GLITCHYGAMES_FONT_CACHE_ROOT`` unset means the platform's cache folder
   (``state.paths.get_cache_directory('glitchygames')``, the folder the sound cache uses), a path
   means that folder, and an empty value means no disk cache (the bundled file is read in place).
   The variable is read at call time. The test harness sets it to the tests' filled font cache,
   read-only (rule 11), or empty without one (tests/filled_font_cache.py), so no test writes to a
   user's cache folder; a test that wants to write the disk sets it to its own folder.
3. A file is used only when its whole content hashes to the catalog's SHA-256. A cached copy that
   does not (a flipped byte, a truncated write) is replaced from the bundled file; a bundled file
   that does not match raises ``CorruptBundledFontError``, because nothing can repair it.
4. A write goes to a temporary file in the same folder and is then moved into place with
   ``os.replace``, so a reader never sees half a file. A cache folder that cannot be written
   logs one warning per call and the verified bundled file is used instead. The cache's text
   records (the loader's consent file) share this write through ``write_text_atomically``.
   Once a file is in place, each observer ``observe_font_writes`` registered is told its path:
   the browser's page flushes its IndexedDB-backed cache folder there (browser/boot.py, Task 17),
   as it does for the sound cache. Nothing else here knows about the browser's storage.
5. A file with no bundled source and no valid cached copy has no path (None): lookups never
   fetch. The loading screen fetches a game's declared fonts before it is built
   (glitchygames/fonts/loader.py, through ``session``), and ``fill`` fetches for the tools.
6. Fetched bytes are stored by ``store_fetched`` (a font file) and by
   ``font_licenses.store_artifact`` (a license artifact) at the same place a bundled file is
   cached or an artifact is looked up, under the cache root only (never a path built from the
   package). Both go through ``write_verified``, the one place that checks the bytes against the
   pin once more and then writes them with rule 4's atomic write; so bundled and fetched bytes
   share one write path, and bytes of another hash are refused before anything is written. A
   disabled cache (rule 2, an empty root) has nowhere to store: ``store_fetched`` and
   ``store_artifact`` raise ``FontCacheDisabledError`` (``require_cache_root``), and the caller
   reports the face unavailable. A stored file resolves on the next lookup with no fetch.

The cache's operations (``inventory``, ``verify``, ``clear``, ``fill``) are one API, as the sound
cache's are (``glitchygames.audio.cache_inventory``): the ``font-cache-*`` tools, CI's fill and
the tests all call these functions, so they never disagree. Results are frozen pydantic models.

7. The cache's files are of two shapes only: a font file, ``<root>/fonts/<font id>/<first 16 hex
   of sha256>.<format>`` (rule 1), and a fetched license artifact,
   ``<root>/fonts/<font id>/artifacts/<first 16 hex of sha256>-<file name>``
   (``font_licenses.fetched_artifact_path``: a face's artifacts are kept with it, decision 9).
   The font id is a catalog id's shape (lowercase letters, digits, hyphens), the hex lowercase,
   the format a catalog format, and a write's temporary file (rule 4) is neither. Anything else
   under the root (a stray file, a folder of another shape, the loader's consent file, the sound
   cache beside it) is not the cache's: it is never listed, checked or removed, as the root may
   be a folder of the player's. ``inventory`` lists each cache file with its face, its size and
   whether one of the catalogs given pins it (by face id and file name); given ``font_ids``
   (case-insensitive), only those faces' files, as a game's tool asks for its own faces.
8. ``verify`` reads every cache file a catalog pins whole and compares it with the pin
   (``content_matches``, the one comparison); a file that cannot be read, or that has another
   size or hash, is listed as damaged with why. A file no catalog given pins cannot be checked:
   it is listed apart (``uncataloged``), never as damaged. Given ``font_ids``, only those faces'
   files are read (``inventory``'s choice). Verify removes nothing: a lookup
   already replaces a damaged copy from the bundled file (rule 3), and a fill or the loader fetches
   a damaged fetched one again.
9. ``clear`` removes cache files only: those of the faces named (case-insensitive), or every
   cache file, but never a face in ``keep_font_ids``, and then each folder the removal left empty
   (a face's ``artifacts`` folder, its face folder, the ``fonts`` folder), never the root and
   never a folder still holding anything. A face is one face for every game (the cache is keyed
   on face id and hash), and this API knows no games: a face two games declare is removed by a
   clear that names it. So a caller clearing one game's faces names in ``keep_font_ids`` every
   face it must keep (the other games' declared faces, the engine's core faces); then the other
   games' faces stay. No clear forgets the player's
   remembered consent (``<root>/fonts/font-consent.toml``, glitchygames/fonts/loader.py rule 2):
   it is the player's answer, not a copy of anything a fill could fetch again, and forgetting it
   would ask about a face the player declined for good on the next launch; it is not of a cache
   file's shape, so rule 7 already keeps it.
10. ``fill`` makes faces ready ahead of time (CI before the tests, a player before going
   offline). It takes explicit requests (``resolver.FontRequest``), so a caller may pass a
   game's declared fonts, the fonts recordings pin, or both. For each file asked for (a face
   id and the file's SHA-256: a later request of the same file is the same file, but two files
   of one face, as two recordings pinned, are both made ready): a valid cached file whose
   fetched artifacts are all verified is counted as already kept, not fetched again (so a fill
   is idempotent); a file with a bundled source (Vera's faces: the core faces download on
   demand like any face) is copied into the cache (the copy ``ensure_cached`` makes); a copy
   that cannot be written or does not verify fails the face with that reason, and nothing is
   downloaded for it. The rest (a copied face whose fetched artifacts are missing included: the
   session then downloads those only, session rule 2) are fetched by one
   ``session.FontDownloadSession`` run to completion on its own private loop (a session
   fetches one file per face, so a second file of a face waits for another session after
   it): a tool has no frames, so the fill steps it
   ``FILL_STEP_SECONDS`` at a time and sleeps ``FILL_PAUSE_SECONDS`` between steps through
   ``clock.raw_sleep`` (the session's deadlines read ``clock.raw_counter_seconds``; nothing here
   reads or waits on time any other way), and
   closes it when done (its host-lookup threads are let go without waiting, session rule 8). A
   fetch-only face (its license forbids our redistributing it) is fetched only when its id is in
   ``accepted_terms``, the operator's yes; otherwise it is listed in ``terms_not_accepted`` and
   nothing is asked of any host for it. Only ``GLITCHYGAMES_FONT_DOWNLOADS=never`` stops a fill
   (``downloads.reason_the_variable_forbids_font_downloads``, decision 7: not
   ``--no-font-downloads``, an explicit fill is the request) and a disabled cache (rule 2): both
   raise before anything is copied or any client is made. Every face that could not be made
   ready is in the result's ``failures`` with each reason (the session logs failures at INFO
   only, so the result, not a log line, is what a tool reports). A face whose bundled file was
   copied and whose missing fetched artifact was then downloaded counts as fetched, not copied:
   the session made it ready, so a tool reports it with the downloads.
11. A root may be read-only: ``GLITCHYGAMES_FONT_CACHE_READ_ONLY_ROOT`` names a folder (read at
   call time; unset or empty, none) under which nothing is written or removed. The suite reads
   the folder ``font-cache-fill`` filled before it this way (tests/filled_font_cache.py,
   decision 14), so no test writes it. A lookup in a read-only root reads a file with a bundled
   source from the package, verified, in place (as with no disk cache), and only a file without
   one from the root (its valid copy, else no path): rule 3's copy and repair are writes, so a
   read-only root is never asked to hold a bundled file, and a bundled face reads the same file
   whether the root is read-only or absent. Nothing is logged for it. The one write (rule 4)
   refuses any path under it with ``FontCacheReadOnlyError``, an ``OSError``, so every caller
   already treats it as a folder that cannot be written (a fetched face not stored, consent not
   remembered); ``store_fetched``, ``store_artifact``, ``fill`` and ``clear`` refuse before
   anything. ``reason_the_cache_cannot_store`` is the one answer to "may this root be written":
   None, or why not (no root, rule 2; a read-only one), which the loader, the download session
   and the tools ask too. A root beside the read-only folder (a test's own ``tmp_path``) is
   written as usual.
"""

from __future__ import annotations

import contextlib
import hashlib
import logging
import os
import re
import tempfile
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Final, get_args

from pydantic import BaseModel, ConfigDict

from glitchygames import clock
from glitchygames.fonts.catalog import FONT_ID_PATTERN, FontFormat
from glitchygames.state.paths import CACHE_APP_NAME, get_cache_directory

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence

    from glitchygames.fonts.catalog import FontCatalog, FontEntry, FontFile
    from glitchygames.fonts.fetch import FontClient
    from glitchygames.fonts.fetch_results import FetchFailure
    from glitchygames.fonts.resolver import FontRequest

log: logging.Logger = logging.getLogger('game.fonts')

# Rule 2: where the cache lives
FONT_CACHE_ROOT_VARIABLE: Final[str] = 'GLITCHYGAMES_FONT_CACHE_ROOT'
# Rule 11: the folder nothing is written under
FONT_CACHE_READ_ONLY_ROOT_VARIABLE: Final[str] = 'GLITCHYGAMES_FONT_CACHE_READ_ONLY_ROOT'
FONTS_FOLDER: Final[str] = 'fonts'
# Rule 1: how many hex digits of the SHA-256 name a cached file
HASH_PREFIX_LENGTH: Final[int] = 16
TEMPORARY_MARKER: Final[str] = '.writing-'
# Rule 7: the two shapes of a cache file's name (the face folder's name is a catalog id)
FONT_ID_NAME: Final[re.Pattern[str]] = re.compile(FONT_ID_PATTERN)
FONT_FILE_NAME: Final[re.Pattern[str]] = re.compile(
    rf'[0-9a-f]{{{HASH_PREFIX_LENGTH}}}\.(?:{"|".join(get_args(FontFormat))})'
)
FORMAT_BY_SUFFIX: Final[Mapping[str, FontFormat]] = MappingProxyType({
    f'.{file_format}': file_format for file_format in get_args(FontFormat)
})
ARTIFACT_FILE_NAME: Final[re.Pattern[str]] = re.compile(rf'[0-9a-f]{{{HASH_PREFIX_LENGTH}}}-.+')
# A pin a file is compared with: its SHA-256, and its size in bytes or None for the hash only
type ContentPin = tuple[str, int | None]
# Rule 10: a fill's pass over its session, in the loader's proportions (a step of a few
# milliseconds in a 1/60 s frame): the session reads its sockets only while it steps, so a pass
# is a short step and then a sleep, never a spin
FILL_STEP_SECONDS: Final[float] = 0.004
FILL_PAUSE_SECONDS: Final[float] = 0.012

# Rule 4: told the path of each cache file written, once it is in place (observe_font_writes):
# the browser's page flushes its IndexedDB-backed cache folder there
_FONT_WRITE_OBSERVERS: list[Callable[[Path], None]] = []


class CorruptBundledFontError(ValueError):
    """A bundled font file does not match its catalog SHA-256 (rule 3)."""


class FontCacheDisabledError(RuntimeError):
    """Fetched bytes cannot be stored because the font cache is disabled (rule 6)."""


class FontCacheReadOnlyError(PermissionError):
    """A write or removal under the read-only root was refused (rule 11)."""


class FetchedContentMismatchError(ValueError):
    """Bytes offered for storing do not match the SHA-256 (or size) the catalog pins (rule 6)."""


def observe_font_writes(*, observer: Callable[[Path], None]) -> None:
    """Call ``observer`` with each cache file's path once a write put it in place (rule 4).

    Args:
        observer: Called with the written file's path.
    """
    _FONT_WRITE_OBSERVERS.append(observer)


def stop_observing_font_writes(*, observer: Callable[[Path], None]) -> None:
    """Stop calling ``observer`` (nothing if it was not observing).

    Args:
        observer: An observer given to ``observe_font_writes``.
    """
    with contextlib.suppress(ValueError):
        _FONT_WRITE_OBSERVERS.remove(observer)


def _notify_font_written(*, path: Path) -> None:
    # A copy: an observer may stop observing while it is told
    for observer in _FONT_WRITE_OBSERVERS.copy():
        observer(path)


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


def read_only_root() -> Path | None:
    """Find the folder nothing is written under (rule 11), reading the environment at call time.

    Returns:
        Path | None: ``GLITCHYGAMES_FONT_CACHE_READ_ONLY_ROOT``'s folder, or None when it is unset
            or empty.
    """
    configured = os.environ.get(FONT_CACHE_READ_ONLY_ROOT_VARIABLE)
    return Path(configured) if configured else None


def _read_only_reason(*, path: Path) -> str | None:
    """Say why nothing may be written at a path: it is the read-only root or inside it (rule 11).

    Returns:
        str | None: The reason, or None when the path may be written.
    """
    read_only = read_only_root()
    if read_only is None or not path.resolve().is_relative_to(read_only.resolve()):
        return None
    return f'the font cache at {read_only} is read-only ({FONT_CACHE_READ_ONLY_ROOT_VARIABLE})'


def reason_the_cache_cannot_store(*, root: Path | None) -> str | None:
    """Say why nothing can be stored in a cache root (rules 2 and 11), or None when it can.

    Args:
        root: The cache root (``font_cache_root``), or None when the disk cache is disabled.

    Returns:
        str | None: Why not (the cache is disabled, or the root is read-only), or None.
    """
    if root is None:
        return f'the font cache is disabled ({FONT_CACHE_ROOT_VARIABLE} is empty)'
    return _read_only_reason(path=root)


def _refuse_a_read_only_path(*, path: Path, what: str) -> None:
    """Raise when a path is under the read-only root (rule 11).

    Raises:
        FontCacheReadOnlyError: The path is the read-only root or inside it.
    """
    reason = _read_only_reason(path=path)
    if reason is not None:
        message = f'cannot {what} {path}: {reason}'
        raise FontCacheReadOnlyError(message)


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

    A file that cannot be read (deleted or locked by another process between looks) is a miss,
    never an error. The read and the comparison are ``checked_content``'s.

    Args:
        path: The file.
        sha256: The pinned SHA-256, 64 lowercase hex characters.
        size: The pinned size in bytes, or None to check the hash only.

    Returns:
        bytes | None: The file's content, or None when it is unreadable or does not match.
    """
    return checked_content(path=path, pins=((sha256, size),))[0]


def checked_content(*, path: Path, pins: Sequence[ContentPin]) -> tuple[bytes | None, str | None]:
    """Read a file whole and compare it with its pins, saying why it matches none.

    The one place a font file or a license artifact is read, hashed and compared: every lookup
    (``verified_content``) and ``verify`` (rule 8) read through it.

    Args:
        path: The file.
        pins: Each acceptable (SHA-256, size in bytes or None for the hash only); a face shadowed
            in two catalogs may pin two files of one name.

    Returns:
        tuple[bytes | None, str | None]: The content and None when it matches a pin, else None
            and why: it cannot be read, or has another size, or another hash.
    """
    try:
        content = path.read_bytes()
    except OSError as error:
        return None, f'cannot be read: {error.strerror or error}'
    if any(content_matches(content=content, sha256=sha256, size=size) for sha256, size in pins):
        return content, None
    return None, _mismatch_reason(content=content, pins=pins)


def _mismatch_reason(*, content: bytes, pins: Sequence[ContentPin]) -> str:
    """Say why bytes match none of their pins: their size, or else their hash.

    Returns:
        The reason.
    """
    sizes = [size for _sha256, size in pins if size is not None]
    if len(sizes) == len(pins) and len(content) not in sizes:
        pinned_sizes = ' or '.join(str(size) for size in sizes)
        return (
            f'{len(content)} bytes, where the catalog pins {pinned_sizes} bytes '
            '(a truncated or overwritten file)'
        )
    hashes = ' or '.join(sha256 for sha256, _size in pins)
    return f"its SHA-256 is not the catalog's {hashes} (an altered file)"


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

    Missing parent folders are created here; the caller makes none.
    A folder or file that cannot be written raises ``OSError`` from the write, and nothing is
    left half-written: the caller decides what that means.
    """
    _write_atomically(destination=destination, content=text)


def _write_atomically(*, destination: Path, content: bytes | str) -> None:
    """Write a file through a temporary file in its folder, then move it into place (rule 4).

    Bytes are written as they are; text in plain text mode (UTF-8, the platform's line ends).
    A destination under the read-only root raises ``FontCacheReadOnlyError`` before anything is
    made (rule 11).
    """
    _refuse_a_read_only_path(path=destination, what='write')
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
    _notify_font_written(path=destination)


def _write_descriptor(*, descriptor: int, content: bytes | str) -> None:
    """Write bytes as they are, or text in plain text mode (UTF-8, the platform's line ends)."""
    if isinstance(content, bytes):
        with os.fdopen(descriptor, 'wb') as binary_file:
            binary_file.write(content)
    else:
        with os.fdopen(descriptor, 'w', encoding='utf-8') as text_file:
            text_file.write(content)


def require_cache_root(*, root: Path | None, purpose: str) -> Path:
    """Insist on a cache root to store fetched bytes in (rules 6 and 11).

    Args:
        root: The cache root (``font_cache_root``), or None when the disk cache is disabled.
        purpose: What would be stored, for the error message.

    Returns:
        Path: The root.

    Raises:
        FontCacheDisabledError: The cache is disabled (``root`` is None).
        FontCacheReadOnlyError: The root is read-only.
    """
    reason = reason_the_cache_cannot_store(root=root)
    # A None root always has a reason; testing it too narrows the type and picks the error class
    if root is None or reason is not None:
        message = f'cannot store {purpose}: {reason}'
        if root is None:
            raise FontCacheDisabledError(message)
        raise FontCacheReadOnlyError(message)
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
        Path | None: The cached copy, or the verified bundled file when there is no cache, it
            is read-only (rule 11: the bundled file first, no copy, no warning) or it cannot be
            written, or None when the file has no bundled source and no valid cached copy.

    """
    bundled = catalog.bundled_path(file=file)
    cached = None if root is None else cached_font_path(root=root, entry=entry, file=file)
    if cached is not None and _read_only_reason(path=cached) is not None:
        return _read_only_lookup(cached=cached, bundled=bundled, file=file)
    if cached is not None and _is_valid_copy(path=cached, file=file):
        return cached
    if bundled is None:
        return None
    content = _verified_bundled_content(bundled=bundled, file=file)
    if cached is None:
        return bundled
    problem = _copy_problem(cached=cached, content=content, file=file)
    if problem is not None:
        log.warning(
            'Font %r is not cached (%s); using the bundled file %s', entry.id, problem, bundled
        )
        return bundled
    return cached


def _read_only_lookup(*, cached: Path, bundled: Path | None, file: FontFile) -> Path | None:
    """Find a file under a read-only root: the bundled file, else the cached copy (rule 11).

    Returns:
        Path | None: The verified bundled file, else the valid cached copy, else None. Nothing is
            written.
    """
    if bundled is not None:
        _verified_bundled_content(bundled=bundled, file=file)
        return bundled
    return cached if _is_valid_copy(path=cached, file=file) else None


def _copy_problem(*, cached: Path, content: bytes, file: FontFile) -> str | None:
    """Write a verified bundled file's copy into the cache, then check it (rules 3 and 4).

    The one copy a lookup (``ensure_cached``) and a fill (rule 10) make.

    Returns:
        str | None: None when the cached copy is valid, else why it is not.
    """
    try:
        _write_atomically(destination=cached, content=content)
    except OSError as error:
        return f'the font cache folder {cached.parent} is not writable: {error}'
    if not _is_valid_copy(path=cached, file=file):
        return f'the cached copy {cached} does not match its SHA-256 after writing'
    return None


class CachedFontFile(BaseModel):
    """One cached font file (rule 7).

    Attributes:
        font_id: The face it belongs to (its folder's name).
        format: The file format (its suffix).
        path: The file.
        size_bytes: Its size.
        cataloged: Whether one of the catalogs given pins it (face id and file name).
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    font_id: str
    format: FontFormat
    path: Path
    size_bytes: int
    cataloged: bool


class CachedArtifact(BaseModel):
    """One fetched license artifact kept with its face (rule 7).

    Attributes:
        font_id: The face it belongs to.
        path: The file.
        size_bytes: Its size.
        cataloged: Whether one of the catalogs given pins it (face id and file name).
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    font_id: str
    path: Path
    size_bytes: int
    cataloged: bool


class FontCacheInventory(BaseModel):
    """What a font cache root holds (rule 7), each list in path order.

    Attributes:
        root: The cache root.
        files: Its font files.
        artifacts: Its fetched license artifacts.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    root: Path
    files: tuple[CachedFontFile, ...]
    artifacts: tuple[CachedArtifact, ...]

    @property
    def total_bytes(self) -> int:
        """Every cache file's bytes, font files and artifacts."""
        return sum(item.size_bytes for item in (*self.files, *self.artifacts))


class DamagedCacheFile(BaseModel):
    """A cache file that is not what its catalog pins (rule 8).

    Attributes:
        path: The file.
        reason: Why.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    path: Path
    reason: str


class FontVerifyReport(BaseModel):
    """What ``verify`` found (rule 8).

    Attributes:
        checked: Cache files compared with their pins.
        damaged: The ones that do not match, in path order.
        uncataloged: Cache files no catalog given pins, which could not be checked.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    checked: int
    damaged: tuple[DamagedCacheFile, ...]
    uncataloged: tuple[Path, ...]


class FontClearReport(BaseModel):
    """What a ``clear`` removed (rule 9).

    Attributes:
        removed_files: Cache files removed (font files and artifacts).
        freed_bytes: Their bytes.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    removed_files: int
    freed_bytes: int


class FontFillFailure(BaseModel):
    """A face a fill could not make ready (rule 10).

    Attributes:
        font_id: The face.
        reasons: Every reason, in order (each source tried, each artifact, a storing error).
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    font_id: str
    reasons: tuple[str, ...]


class FontFillReport(BaseModel):
    """What a ``fill`` did (rule 10), each list of face ids in request order.

    A face is listed once per file of it asked for: twice when two recordings pinned two of its
    files.

    Attributes:
        already_kept: Faces whose cached file and artifacts were valid already.
        copied: Faces copied from their bundled file.
        fetched: Faces downloaded and stored now.
        terms_not_accepted: Fetch-only faces left alone: their id was not in ``accepted_terms``.
        failures: Faces that could not be made ready, each with its reasons.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    already_kept: tuple[str, ...]
    copied: tuple[str, ...]
    fetched: tuple[str, ...]
    terms_not_accepted: tuple[str, ...]
    failures: tuple[FontFillFailure, ...]


type _PinKey = tuple[str, str]


def _catalog_pins(
    *, root: Path, catalogs: Iterable[FontCatalog]
) -> dict[_PinKey, list[ContentPin]]:
    """Map each cache file name a catalog pins, by face id, to its pins (hash, size).

    A face shadowed in another catalog (a game's and the engine's) may pin two files of one name.

    Returns:
        The pins, keyed by (face id, file name).
    """
    from glitchygames.fonts.font_licenses import fetched_artifact_path

    pins: dict[_PinKey, list[ContentPin]] = {}
    for catalog in catalogs:
        for entry in catalog.fonts:
            for file in entry.files:
                name = cached_font_path(root=root, entry=entry, file=file).name
                pins.setdefault((entry.id, name), []).append((file.sha256, file.bytes))
            for artifact in entry.required_artifacts:
                if artifact.is_fetched:
                    name = fetched_artifact_path(root=root, entry=entry, artifact=artifact).name
                    pins.setdefault((entry.id, name), []).append((artifact.sha256, artifact.bytes))
    return pins


def _face_folders(*, root: Path) -> list[Path]:
    """List the cache's face folders: those under ``<root>/fonts`` named as a face id (rule 7).

    Returns:
        The folders, by name.
    """
    fonts_folder = root / FONTS_FOLDER
    if not fonts_folder.is_dir():
        return []
    return sorted(
        child
        for child in fonts_folder.iterdir()
        if child.is_dir() and FONT_ID_NAME.fullmatch(child.name)
    )


def _files_named(*, folder: Path, pattern: re.Pattern[str]) -> list[Path]:
    """List a folder's files whose whole name has a shape, by name (none without the folder).

    Returns:
        The files.
    """
    if not folder.is_dir():
        return []
    return sorted(
        child
        for child in folder.iterdir()
        if child.is_file() and pattern.fullmatch(child.name) and TEMPORARY_MARKER not in child.name
    )


def inventory(
    *, root: Path | str, catalogs: Iterable[FontCatalog], font_ids: Iterable[str] | None = None
) -> FontCacheInventory:
    """List a font cache root's files (rule 7); nothing is written.

    Args:
        root: The cache root (``font_cache_root``), a path or its text.
        catalogs: The catalogs whose pins say which files are cataloged (the engine's, a game's).
        font_ids: The faces whose files are listed (case-insensitive); None for every face.

    Returns:
        The inventory; empty when the root does not exist.
    """
    from glitchygames.fonts.font_licenses import ARTIFACTS_FOLDER

    root = Path(root)
    pins = _catalog_pins(root=root, catalogs=catalogs)
    wanted = _wanted_faces(font_ids=font_ids)
    files: list[CachedFontFile] = []
    artifacts: list[CachedArtifact] = []
    for face_folder in _face_folders(root=root):
        font_id = face_folder.name
        if wanted is not None and font_id not in wanted:
            continue
        files.extend(
            CachedFontFile(
                font_id=font_id,
                format=FORMAT_BY_SUFFIX[path.suffix],
                path=path,
                size_bytes=path.stat().st_size,
                cataloged=(font_id, path.name) in pins,
            )
            for path in _files_named(folder=face_folder, pattern=FONT_FILE_NAME)
        )
        artifacts.extend(
            CachedArtifact(
                font_id=font_id,
                path=path,
                size_bytes=path.stat().st_size,
                cataloged=(font_id, path.name) in pins,
            )
            for path in _files_named(
                folder=face_folder / ARTIFACTS_FOLDER, pattern=ARTIFACT_FILE_NAME
            )
        )
    return FontCacheInventory(root=root, files=tuple(files), artifacts=tuple(artifacts))


def verify(
    *, root: Path | str, catalogs: Iterable[FontCatalog], font_ids: Iterable[str] | None = None
) -> FontVerifyReport:
    """Read every cache file a catalog pins whole and report the damaged ones (rule 8).

    Nothing is removed or repaired.

    Args:
        root: The cache root, a path or its text.
        catalogs: The catalogs whose pins the files are compared with.
        font_ids: The faces whose files are read (case-insensitive); None for every face.

    Returns:
        What was checked and found.
    """
    root = Path(root)
    catalogs = tuple(catalogs)
    pins = _catalog_pins(root=root, catalogs=catalogs)
    listed = inventory(root=root, catalogs=catalogs, font_ids=font_ids)
    checked = 0
    damaged: list[DamagedCacheFile] = []
    uncataloged: list[Path] = []
    for item in (*listed.files, *listed.artifacts):
        item_pins = pins.get((item.font_id, item.path.name))
        if item_pins is None:
            uncataloged.append(item.path)
            continue
        checked += 1
        _content, problem = checked_content(path=item.path, pins=item_pins)
        if problem is not None:
            damaged.append(DamagedCacheFile(path=item.path, reason=problem))
    return FontVerifyReport(checked=checked, damaged=tuple(damaged), uncataloged=tuple(uncataloged))


def clear(
    *,
    root: Path | str,
    font_ids: Iterable[str] | None = None,
    keep_font_ids: Iterable[str] = (),
) -> FontClearReport:
    """Remove cache files: those of some faces, or every one, but the faces kept (rule 9).

    The remembered consent stays (rule 9 says why), and so does every file of no cache shape.
    This API knows no games: a caller clearing one game's faces names the faces other games
    share in ``keep_font_ids``.

    Args:
        root: The cache root, a path or its text.
        font_ids: The faces whose files go (case-insensitive); None for every cache file.
        keep_font_ids: Faces never removed, even when named (case-insensitive).

    Returns:
        What was removed.

    Raises:
        FontCacheReadOnlyError: The root is read-only (rule 11); nothing is removed.
    """
    from glitchygames.fonts.font_licenses import ARTIFACTS_FOLDER

    root = Path(root)
    read_only = _read_only_reason(path=root)
    if read_only is not None:
        message = f'cannot clear {root}: {read_only}'
        raise FontCacheReadOnlyError(message)
    kept = {font_id.lower() for font_id in keep_font_ids}
    listed = inventory(root=root, catalogs=(), font_ids=font_ids)
    chosen = [item for item in (*listed.files, *listed.artifacts) if item.font_id not in kept]
    for item in chosen:
        item.path.unlink(missing_ok=True)
    for font_id in sorted({item.font_id for item in chosen}):
        face_folder = root / FONTS_FOLDER / font_id
        _remove_if_empty(face_folder / ARTIFACTS_FOLDER)
        _remove_if_empty(face_folder)
    if chosen:
        _remove_if_empty(root / FONTS_FOLDER)
    return FontClearReport(
        removed_files=len(chosen), freed_bytes=sum(item.size_bytes for item in chosen)
    )


def _wanted_faces(*, font_ids: Iterable[str] | None) -> set[str] | None:
    """Fold the faces asked for to lower case (cache folders are named by lower-case ids).

    Returns:
        The ids, or None for every face.
    """
    return None if font_ids is None else {font_id.lower() for font_id in font_ids}


def _remove_if_empty(folder: Path) -> None:
    """Remove a folder clearing left empty (one with anything else in it stays)."""
    if folder.is_dir() and not any(folder.iterdir()):
        folder.rmdir()


def _is_kept(*, root: Path, request: FontRequest) -> bool:
    """Say whether a face is ready in the cache: its file valid, its fetched artifacts verified.

    Returns:
        True when a fill has nothing to do for it.
    """
    from glitchygames.fonts.font_licenses import artifact_problem, fetched_artifact_path

    entry = request.entry
    cached = cached_font_path(root=root, entry=entry, file=request.file)
    if verified_content(path=cached, sha256=request.file.sha256, size=request.file.bytes) is None:
        return False
    return all(
        artifact_problem(
            entry=entry,
            artifact=artifact,
            path=fetched_artifact_path(root=root, entry=entry, artifact=artifact),
        )
        is None
        for artifact in entry.required_artifacts
        if artifact.is_fetched
    )


def fill(
    *,
    root: Path | str | None,
    requests: Sequence[FontRequest],
    client_factory: Callable[[], FontClient],
    accepted_terms: frozenset[str] = frozenset(),
) -> FontFillReport:
    """Make faces ready in the cache ahead of time: kept, copied or fetched (rule 10).

    Args:
        root: The cache root (``font_cache_root``), a path or its text; None when it is disabled.
        requests: The faces to make ready, each with the file wanted (``resolver.FontRequest``).
        client_factory: Makes the one client the downloads use (``fetch.font_client``; a test's
            host doubles through its transport).
        accepted_terms: The fetch-only faces the operator said yes to fetching.

    Returns:
        What was kept, copied, fetched, left alone and failed.

    Raises:
        FontDownloadsDisabledError: ``GLITCHYGAMES_FONT_DOWNLOADS`` is ``never``.

    A disabled cache (``root`` None) raises ``FontCacheDisabledError`` and a read-only one
    ``FontCacheReadOnlyError`` (``require_cache_root``), before anything is copied or any client
    is made.
    """
    from glitchygames.fonts.downloads import (
        FontDownloadsDisabledError,
        reason_the_variable_forbids_font_downloads,
    )

    reason = reason_the_variable_forbids_font_downloads()
    if reason is not None:
        message = f'the font cache is not filled: {reason}'
        raise FontDownloadsDisabledError(message)
    cache_root = require_cache_root(
        root=None if root is None else Path(root), purpose='the fonts a fill makes ready'
    )
    files: dict[tuple[str, str], FontRequest] = {}
    for request in requests:
        files.setdefault(_file_key(request=request), request)
    already_kept: list[str] = []
    copied: list[str] = []
    terms_not_accepted: list[str] = []
    to_fetch: list[FontRequest] = []
    reasons_by_file: dict[tuple[str, str], list[str]] = {}
    for key, request in files.items():
        font_id = request.entry.id
        if _is_kept(root=cache_root, request=request):
            already_kept.append(font_id)
            continue
        bundled = request.catalog.bundled_path(file=request.file)
        if bundled is not None:
            problem = _bundled_copy_problem(root=cache_root, request=request, bundled=bundled)
            if problem is not None:
                reasons_by_file[key] = [problem]
                continue
            if _is_kept(root=cache_root, request=request):
                copied.append(font_id)
                continue
            # The file is in the cache now: the session downloads the missing artifacts only
        if request.entry.fetch_only and font_id not in accepted_terms:
            terms_not_accepted.append(font_id)
            continue
        to_fetch.append(request)
    for key, reasons in _fetch_reasons_by_file(
        root=cache_root, requests=to_fetch, client_factory=client_factory
    ).items():
        reasons_by_file.setdefault(key, []).extend(reasons)
    return FontFillReport(
        already_kept=tuple(already_kept),
        copied=tuple(copied),
        fetched=tuple(
            request.entry.id
            for request in to_fetch
            if _file_key(request=request) not in reasons_by_file
        ),
        terms_not_accepted=tuple(terms_not_accepted),
        failures=tuple(
            FontFillFailure(font_id=font_id, reasons=tuple(reasons))
            for (font_id, _sha256), reasons in reasons_by_file.items()
        ),
    )


def _file_key(*, request: FontRequest) -> tuple[str, str]:
    """A fill request's file: its face id and the file's SHA-256 (rule 10).

    Returns:
        The key.
    """
    return request.entry.id, request.file.sha256


def _fetch_reasons_by_file(
    *, root: Path, requests: Sequence[FontRequest], client_factory: Callable[[], FontClient]
) -> dict[tuple[str, str], list[str]]:
    """Fetch the requests, one file of each face per session, and gather what failed.

    Returns:
        Every reason, by the file that failed (``_file_key``).
    """
    reasons_by_file: dict[tuple[str, str], list[str]] = {}
    for batch in _one_file_per_face(requests=requests):
        by_face = {request.entry.id: request for request in batch}
        for failure in _fetch_failures(root=root, requests=batch, client_factory=client_factory):
            key = _file_key(request=by_face[failure.font_id])
            reasons_by_file.setdefault(key, []).extend(failure.reasons)
    return reasons_by_file


def _one_file_per_face(*, requests: Sequence[FontRequest]) -> list[list[FontRequest]]:
    """Split the requests into batches holding at most one file of each face, in order.

    A download session keeps its state per face (one file each), so two files of one face (two
    recordings pinned them) go to two sessions, one after the other (rule 10).

    Returns:
        The batches; usually one.
    """
    batches: list[list[FontRequest]] = []
    for request in requests:
        batch = next(
            (each for each in batches if all(other.entry.id != request.entry.id for other in each)),
            None,
        )
        if batch is None:
            batches.append([request])
        else:
            batch.append(request)
    return batches


def _bundled_copy_problem(*, root: Path, request: FontRequest, bundled: Path) -> str | None:
    """Copy a request's bundled file into the cache unless a valid copy is there (rule 10).

    Returns:
        str | None: None when the cached file is valid, else why it could not be copied.
    """
    cached = cached_font_path(root=root, entry=request.entry, file=request.file)
    if _is_valid_copy(path=cached, file=request.file):
        return None
    try:
        content = _verified_bundled_content(bundled=bundled, file=request.file)
    except CorruptBundledFontError as error:
        return str(error)
    problem = _copy_problem(cached=cached, content=content, file=request.file)
    return None if problem is None else f'could not be copied into the font cache: {problem}'


def _fetch_failures(
    *, root: Path, requests: Sequence[FontRequest], client_factory: Callable[[], FontClient]
) -> tuple[FetchFailure, ...]:
    """Fetch the requests (a batch, never empty) with one session run to completion.

    The session runs on its own private loop, stepped and paced as rule 10 says.

    Returns:
        Every download that failed, or face that could not be stored.
    """
    from glitchygames.fonts.session import FontDownloadSession

    session = FontDownloadSession(requests=requests, root=root, client_factory=client_factory)
    try:
        while True:
            session.step(FILL_STEP_SECONDS)
            if session.done:
                break
            clock.raw_sleep(FILL_PAUSE_SECONDS)
    finally:
        session.close()
    return session.unavailable
