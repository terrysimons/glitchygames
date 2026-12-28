"""Files a run writes as its output: checked before the run starts, written whole.

- ``output_refusal``: why an output file cannot be written, asked before a run starts
  (``--record-trace``'s recording, ``--rebaseline``'s file and its partial file,
  ``--replay-digest``'s digest file), so the engine refuses it with
  ``ExitCode.CANNOT_WRITE_OUTPUT`` and one line before any game code runs, instead of failing
  part way with a traceback. With ``replace_existing=False``
  (an output that means a new file: ``--record-trace``, ``sound-render``'s ``--sound-output``,
  sound-migrate's file) a name already taken is refused before anything is opened. It creates
  the parent directories (as the writers do) and opens the file for appending; a file the check
  created is removed again. The parent directories it created stay (the writer would create them
  anyway), even when the run is then refused for another reason.
- ``partial_path``: the file an output is written to before it is moved into place
  (``<name>.partial``, next to it).
- ``write_aside_then_replace``: writes an output whole: to its partial file, then moved into
  place, so the destination is never left half written (a watched replay's restart handoff,
  glitchygames/replay/rebuild.py; a bookmarked copy, glitchygames/replay/driver.py). A
  recording (``TraceWriter``, which a rebaseline's recorder is too) streams into the same
  ``partial_path`` over the whole run and is moved by the same ``publish_aside`` once it closes.
- ``publish_aside``: the one publish step. ``replace_existing=True`` renames the partial file
  over the destination (a directory there is refused with ``IsADirectoryError``; on Windows a
  read-only regular file is made writable and the rename tried once more). ``False`` never
  replaces anything: the partial file is linked to the destination name (``os.link``, which fails
  on any existing name, a dangling symbolic link included) and the partial file removed, so a
  file that appears at any moment is never lost (``FileExistsError``; sound-migrate). Where the
  file system cannot link (FAT, exFAT, some network and cloud-sync mounts:
  ``LINK_UNSUPPORTED_ERRNOS``), a name already there (a dangling symbolic link included) is
  refused, and the final name is claimed with an exclusive create (``O_CREAT | O_EXCL``, which
  fails on a taken name) and the finished file copied into it; a failed copy removes the claimed
  name. Any other error from the link (a missing folder, a refused permission) is raised as
  itself.
- ``write_text_whole``: writes a durable record (a file later runs read: a replay-ledger row file,
  the pending ledger) whole, through ``write_aside_then_replace``, and syncs it to the disk before
  it replaces the file, so a power cut keeps either the old text or the new
  (bugs/2026-11-20-ledger-row-writes-are-not-atomic.md). ``write_aside_then_replace`` itself
  stays unsynced: a replay's outputs and bookmarks can be made again.

This module is a leaf: it imports only the standard library.
"""

from __future__ import annotations

import errno
import os
import shutil
import stat
import sys
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


# What ``os.link`` raises where the file system has no hard links (FAT, exFAT, some network and
# cloud-sync mounts), or the two folders are on different devices: not a taken name, not a missing
# folder or a refused permission, which are raised as themselves
LINK_UNSUPPORTED_ERRNOS: Final[frozenset[int]] = frozenset({
    errno.EPERM,
    errno.ENOTSUP,
    errno.EOPNOTSUPP,
    errno.EXDEV,
    errno.EMLINK,
    errno.ENOSYS,
})
# The Windows errors CreateHardLink gives on a file system without hard links
# (https://learn.microsoft.com/en-us/windows/win32/api/winbase/nf-winbase-createhardlinka):
# ERROR_INVALID_FUNCTION (FAT, exFAT) and ERROR_NOT_SUPPORTED (some network shares). Python maps
# them to errno values that other failures share, so they are read from ``winerror``. Not run
# on Windows here.
LINK_UNSUPPORTED_WINDOWS_ERRORS: Final[frozenset[int]] = frozenset({1, 50})

# The suffix of the file an output is written to before it is moved into place
PARTIAL_SUFFIX = '.partial'


def partial_path(*, destination: Path) -> Path:
    """Name the file an output is written to before it is moved into place.

    Args:
        destination: The output's file.

    Returns:
        ``<destination>.partial``, next to it.

    """
    return destination.with_name(destination.name + PARTIAL_SUFFIX)


def write_aside_then_replace(
    *, destination: Path, write: Callable[[Path], object], replace_existing: bool = True
) -> None:
    """Write an output to its partial file, then move it into place.

    The partial file is removed whatever happens, so a failed write leaves the destination as
    it was (absent, or its earlier contents) and no partial file behind; the error (an OSError
    when the partial file cannot be written or moved into place) propagates.

    Args:
        destination: The output's file.
        write: Writes the whole output to the path it is given (what it returns is ignored).
        replace_existing: False publishes without replacing: the partial file is hard-linked to
            the destination name, which fails when anything is there (``FileExistsError``; the
            destination is untouched). A file system that cannot link gets an exclusive create
            and a copy instead (``publish_aside``): still never a replacement.

    """
    aside = partial_path(destination=destination)
    try:
        write(aside)
        publish_aside(aside=aside, destination=destination, replace_existing=replace_existing)
    finally:
        aside.unlink(missing_ok=True)


def publish_aside(*, aside: Path, destination: Path, replace_existing: bool) -> None:
    """Move a finished partial file into place: the one publish step every output shares.

    The partial file is not removed when this fails (``write_aside_then_replace`` removes it
    itself; a recording keeps its finished partial file so its frames are not lost). When it
    succeeds the partial file is gone: renamed over the destination, or unlinked after the link.

    Args:
        aside: The finished partial file.
        destination: The output's file.
        replace_existing: True replaces whatever is at the destination (a rename, atomic: the old
            file or the new is there, never half of either). A directory there is refused on every
            platform, and on Windows a read-only file there is made writable and the rename tried
            once more (``_replace_destination``). False hard-links the partial file to
            the destination name, which fails when anything is there (a dangling symbolic link
            included), so a file that appears at any moment is never lost. Where the file system
            cannot link, the final name is claimed with an exclusive create and the file copied
            into it (``_publish_by_exclusive_copy``): the same guarantee.

    Raises:
        FileExistsError: ``replace_existing`` is False and the destination name is taken.
        OSError: The move failed (a directory at the destination: ``IsADirectoryError``), or the
            link failed for a reason other than a file system
            without hard links (a missing folder, a refused permission).

    """
    if replace_existing:
        _replace_destination(aside=aside, destination=destination)
        return
    try:
        os.link(aside, destination)
    except FileExistsError:
        raise
    except OSError as error:
        if not _is_a_file_system_without_hard_links(error=error):
            raise
        # The file system cannot hard-link here
        _publish_by_exclusive_copy(aside=aside, destination=destination)
        return
    aside.unlink(missing_ok=True)


def _replace_destination(*, aside: Path, destination: Path) -> None:
    """Rename the finished partial file over the destination, the same on every platform.

    A directory at the destination is refused with ``IsADirectoryError`` before the rename
    (POSIX says so by itself; Windows only says "Access is denied"), a symbolic link to a
    directory included (Windows cannot replace one either, so no platform does). Windows also
    refuses to replace a read-only file, where POSIX needs only the folder's permission: when the
    destination is a read-only regular file (not a link, not a directory) and the rename fails
    with ``PermissionError`` on Windows, its read-only bit is cleared and the rename tried once
    more; if that fails too the bit is put back. A ``PermissionError`` on a writable file (another
    process holds it) is raised at once, with nothing changed. Any other failure is raised as
    itself, and nothing but that one read-only regular file is ever changed.

    Args:
        aside: The finished partial file.
        destination: The output's file.

    Raises:
        IsADirectoryError: The destination is a directory.
        PermissionError: The rename was refused and the destination is not a read-only regular
            file, the platform is not Windows, or the second try was refused too.
        OSError: The second try failed (the read-only bit is put back first).

    """
    if destination.is_dir():
        # A symbolic link to a directory too (is_dir follows it): Windows cannot replace one
        raise IsADirectoryError(errno.EISDIR, os.strerror(errno.EISDIR), str(destination))
    try:
        aside.replace(destination)
    except PermissionError:
        if sys.platform != 'win32' or destination.is_symlink() or not destination.is_file():
            raise
        original_mode = destination.stat().st_mode
        if original_mode & stat.S_IWRITE:
            # Writable: something else holds it (a share violation); clearing nothing helps
            raise
        # Windows refuses to replace a read-only file (its mode has no write bit): clear only
        # that bit, try once more, and put it back if the retry fails, so a failed publish
        # leaves the destination exactly as it was
        destination.chmod(stat.S_IMODE(original_mode) | stat.S_IWRITE)
        try:
            aside.replace(destination)
        except OSError:
            destination.chmod(stat.S_IMODE(original_mode))
            raise


def _is_a_file_system_without_hard_links(*, error: OSError) -> bool:
    """Say whether a failed ``os.link`` means the file system has no hard links at all.

    Args:
        error: What ``os.link`` raised.

    Returns:
        True for the errno values in ``LINK_UNSUPPORTED_ERRNOS``, and on Windows for the
        ``winerror`` values in ``LINK_UNSUPPORTED_WINDOWS_ERRORS``; False for any other failure
        (a missing folder, a refused permission), which the caller raises as itself.

    """
    if error.errno in LINK_UNSUPPORTED_ERRNOS:
        return True
    # winerror exists only on Windows' OSError
    return sys.platform == 'win32' and error.winerror in LINK_UNSUPPORTED_WINDOWS_ERRORS


def _publish_by_exclusive_copy(*, aside: Path, destination: Path) -> None:
    """Publish without a hard link: claim the final name exclusively, copy into it.

    A name already there, a dangling symbolic link included, is refused first
    (``os.path.lexists``: ``O_EXCL`` does not refuse a dangling link on Windows), and
    ``O_CREAT | O_EXCL`` still guards the race between that check and the create, so this never
    replaces. The one weakness a link does not have: while the copy runs, a reader can see the
    final name partly written. A copy that fails (a full disk, an interrupt) removes the name this
    call claimed before it re-raises, so no half-written file is left there; only a kill that
    gives the process no chance to clean up (SIGKILL, power loss) can leave one, and the finished
    partial file is then still beside it. On success the aside is dropped.

    Args:
        aside: The finished partial file.
        destination: The output's file (not there; ``FileExistsError`` when it is taken).

    Raises:
        FileExistsError: Anything, a dangling symbolic link included, is at the destination.

    """
    if os.path.lexists(destination):
        # O_EXCL alone does not refuse a dangling symbolic link on Windows
        raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), str(destination))
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0)
    # 0o666: the process's umask narrows it, as it does for any file the process creates
    descriptor = os.open(destination, flags, 0o666)
    try:
        with os.fdopen(descriptor, 'wb') as claimed, aside.open('rb') as finished:
            shutil.copyfileobj(finished, claimed)
            claimed.flush()
            os.fsync(claimed.fileno())
    except BaseException:
        # Only the name this call created: the exclusive create above is what proves it is ours
        destination.unlink(missing_ok=True)
        raise
    aside.unlink(missing_ok=True)


def write_text_whole(*, destination: Path, text: str) -> None:
    """Write a durable record's text whole: the old text or the new survives any stop.

    The text goes to the partial file, is flushed and synced to the disk, then replaces the
    destination (``write_aside_then_replace``). Known limit: the directory is not synced after
    the replace, so a power cut just after it may still show the old file on some file systems
    (never a truncated one).

    Args:
        destination: The record's file.
        text: Its whole text, with LF line ends, written as UTF-8 with the OS's line ends
            (CRLF on Windows), so a person can edit the file in their usual text editor.

    """

    def write_and_sync(aside: Path) -> None:
        with aside.open('w', encoding='utf-8') as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())

    write_aside_then_replace(destination=destination, write=write_and_sync)


def already_exists_message(*, path: Path) -> str:
    """Say, in one line naming the path, that an output is not replaced because it is there.

    Args:
        path: The file that is there.

    Returns:
        The one-line message.

    """
    return f'{path}: already exists; not replacing it'


def destination_refusal(*, path: Path) -> str | None:
    """Say why a file cannot be replaced by a rename, without opening or creating it.

    For the final name of an output written aside (``write_aside_then_replace``): the rename
    needs only a name that is not a directory, and a writable folder (which the check of the
    partial file beside it, ``output_refusal``, proves). A read-only file in a writable folder
    can be replaced, and an absent one is not created by this check.

    Args:
        path: The final name.

    Returns:
        The reason (one line, naming the path), or None when a rename can replace it.

    """
    if path.is_dir():
        return f'{path} is a directory'
    return None


def output_refusal(*, path: Path, replace_existing: bool) -> str | None:
    """Say why an output file cannot be written, before the run that writes it starts.

    Nothing is opened for writing when the path is refused: a file that is there is never
    truncated by the check, or by a run the check refused.

    Args:
        path: The output's file.
        replace_existing: True when the output is a file the tool rewrites on purpose (a golden
            recording, a digest file, a partial file), False when it means a new file: a name
            already taken (a dangling symbolic link too) is then refused.

    Returns:
        The reason (one line, naming the path), or None when the file can be written.

    """
    if path.is_dir():
        return f'{path} is a directory'
    if not replace_existing and os.path.lexists(path):
        # lexists: a dangling symbolic link is a name taken too
        return already_exists_message(path=path)
    existed = path.exists()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('ab'):
            pass
    except OSError as error:
        return f'{path} cannot be written ({error.strerror or error})'
    if not existed:
        path.unlink(missing_ok=True)
    return None
