"""Files a run writes as its output: checked before the run starts, written whole.

- ``output_refusal``: why an output file cannot be written, asked before a run starts
  (``--record-trace``'s recording, ``--rebaseline``'s partial file, ``--replay-digest``'s digest
  file), so the engine refuses it with ``ExitCode.CANNOT_WRITE_OUTPUT`` and one line before any
  game code runs, instead of failing part way with a traceback. With ``replace_existing=False``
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
  rebaseline writes its partial file over the whole run and moves it once the run is over
  (glitchygames/replay/rebaseline.py), with the same ``partial_path``. With
  ``replace_existing=False`` it never replaces anything: the partial file is linked to the
  destination name (``os.link``, which fails on any existing name, a dangling symbolic link
  included) and the partial file removed, so a file that appears at any moment is never lost
  (``FileExistsError``; sound-migrate).
- ``write_text_whole``: writes a durable record (a file later runs read: a replay-ledger row file,
  the pending ledger) whole, through ``write_aside_then_replace``, and syncs it to the disk before
  it replaces the file, so a power cut keeps either the old text or the new
  (bugs/2026-11-20-ledger-row-writes-are-not-atomic.md). ``write_aside_then_replace`` itself
  stays unsynced: a replay's outputs and bookmarks can be made again.

This module is a leaf: it imports only the standard library.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


class NoReplaceWriteUnsupportedError(OSError):
    """The destination's file system cannot link, so a write that never replaces is impossible.

    Raised by ``write_aside_then_replace(replace_existing=False)`` when ``os.link`` fails for any
    reason but a taken name (FAT and exFAT, some SMB, NFS and cloud-sync mounts); the original
    error is its ``__cause__``. The write fails closed: nothing is replaced.
    """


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
            destination is untouched). A file system that cannot link fails the same way: there is
            no fall back to replacing. Failures are those of ``publish_aside``
            (``FileExistsError``, ``NoReplaceWriteUnsupportedError``).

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
            file or the new is there, never half of either). False hard-links the partial file to
            the destination name, which fails when anything is there (a dangling symbolic link
            included), so a file that appears at any moment is never lost.

    Raises:
        FileExistsError: ``replace_existing`` is False and the destination name is taken.
        NoReplaceWriteUnsupportedError: ``replace_existing`` is False and the file system cannot
            link.

    """
    if replace_existing:
        aside.replace(destination)
        return
    try:
        os.link(aside, destination)
    except FileExistsError:
        raise
    except OSError as error:
        message = f'{destination}: its file system cannot link ({error.strerror or error})'
        raise NoReplaceWriteUnsupportedError(message) from error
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
