"""What a cache root holds, for any kind of cached file.

This is the folder walk the sound cache and the sprite cache share.

plans/2026-12-28-persistent-sprite-compile-cache.md, decision 1. A cache folder is
``<root>/<game>/<kind folder>/<version>/`` (``disk_cache_files.game_directory``), or the engine
folder, ``<root>/engine/<kind folder>/<version>/``, listed as the game ``engine``. Anything else
under the root (a stray file, a folder of another shape, a version that is not a number) is not
the cache's and is never listed or removed, since the root may be a folder of the player's.

A ``CacheKind`` says what one cache's folders and files are called; the functions here list them
(``find_version_folders``, ``find_numbered_folders``), remove them (``remove_folders``) and pick
the engine folder's versions to remove (``engine_versions_to_remove``), counting only the files
with the kind's suffix: a write's temporary files and the empty lock files are left out. What
makes a version stale, what the reports are called and what a file holds stay with each cache
(``audio.cache_inventory``).

``verify_folders`` reads every file of the kind back and lists the damaged ones (the sound
cache's ``file_problem`` and the sprite cache's are the callers' checks), so both caches' ``verify``
walk and report the same way.

This module imports pydantic, the standard library and ``glitchygames.disk_cache_files``.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict

from glitchygames.disk_cache_files import read_whole

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence


class CacheKind(BaseModel):
    """What one cache's folders and files are called.

    Attributes:
        folder_name: The kind's folder under a game's (``sounds``).
        file_suffix: Its files' suffix (``.wav``).
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    folder_name: str
    file_suffix: str


class FoundFolder(BaseModel):
    """One version folder found, with what it holds.

    Attributes:
        game: The game's folder name (empty for a folder not under a game, as the listening
            folders are).
        version: The version its folder name is.
        path: The folder.
        file_count: Its files of the kind's suffix.
        size_bytes: Their bytes.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    game: str
    version: int
    path: Path
    file_count: int
    size_bytes: int


class RemovedTotals(BaseModel):
    """What ``remove_folders`` removed.

    Attributes:
        file_count: Files removed.
        size_bytes: Their bytes.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    file_count: int
    size_bytes: int


class DamagedFile(BaseModel):
    """A cache file that is not well formed.

    Attributes:
        path: The file.
        reason: Why.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    path: Path
    reason: str


class VerifiedFiles(BaseModel):
    """What ``verify_folders`` found.

    Attributes:
        checked: Files read.
        damaged: The ones not well formed, in folder then path order.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    checked: int
    damaged: tuple[DamagedFile, ...]


def find_version_folders(*, root: Path, kind: CacheKind) -> list[FoundFolder]:
    """List a root's cache folders of one kind, by game and then version.

    Args:
        root: The cache root.
        kind: What the folders are called.

    Returns:
        The folders; empty when the root does not exist.
    """
    folders: list[FoundFolder] = []
    for game_folder in child_folders(root):
        folders.extend(
            find_numbered_folders(
                parent=game_folder / kind.folder_name,
                suffix=kind.file_suffix,
                game=game_folder.name,
            )
        )
    folders.sort(key=lambda folder: (folder.game, folder.version))
    return folders


def find_numbered_folders(*, parent: Path, suffix: str, game: str = '') -> list[FoundFolder]:
    """List the folders under ``parent`` whose names are numbers (versions), by version.

    Args:
        parent: The folder holding the version folders.
        suffix: The kind's file suffix.
        game: The game they belong to (empty when none).

    Returns:
        The version folders; any other child is not the cache's and is skipped.
    """
    found: list[FoundFolder] = []
    for version_folder in child_folders(parent):
        if not version_folder.name.isdigit():
            continue
        files = sorted(version_folder.rglob(f'*{suffix}'))
        found.append(
            FoundFolder(
                game=game,
                version=int(version_folder.name),
                path=version_folder,
                file_count=len(files),
                size_bytes=sum(path.stat().st_size for path in files),
            )
        )
    found.sort(key=lambda folder: folder.version)
    return found


def remove_folders(*, folders: Sequence[FoundFolder], empty_parent_levels: int) -> RemovedTotals:
    """Remove version folders, and the parents removing them left empty.

    Args:
        folders: The folders to remove.
        empty_parent_levels: How many levels of parents to remove when they are left empty (2 for
            ``<game>/<kind folder>`` and ``<game>``; 0 to leave them).

    Returns:
        What was removed.
    """
    for folder in folders:
        shutil.rmtree(folder.path, ignore_errors=True)
        parent = folder.path.parent
        for _level in range(empty_parent_levels):
            remove_if_empty(parent)
            parent = parent.parent
    return RemovedTotals(
        file_count=sum(folder.file_count for folder in folders),
        size_bytes=sum(folder.size_bytes for folder in folders),
    )


def verify_folders(
    *,
    folders: Sequence[FoundFolder],
    kind: CacheKind,
    file_problem: Callable[[bytes], str | None],
) -> VerifiedFiles:
    """Read every file of a kind in some folders back and report the damaged ones.

    Nothing is removed: a cache's own read already deletes a file it cannot use, but silently.

    Args:
        folders: The version folders to read (``find_version_folders``).
        kind: What the folders' files are called.
        file_problem: The cache's check of one file's bytes: why it is not well formed, or None.

    Returns:
        How many files were read, and each damaged one with why (a file that cannot be read
        counts as damaged).
    """
    checked = 0
    damaged: list[DamagedFile] = []
    for folder in folders:
        for path in sorted(folder.path.rglob(f'*{kind.file_suffix}')):
            checked += 1
            try:
                data = read_whole(path=path)
            except OSError as error:
                damaged.append(
                    DamagedFile(path=path, reason=f'cannot be read: {error.strerror or error}')
                )
                continue
            problem = file_problem(data)
            if problem is not None:
                damaged.append(DamagedFile(path=path, reason=problem))
    return VerifiedFiles(checked=checked, damaged=tuple(damaged))


def engine_versions_to_remove(
    *, engine_folders: Sequence[FoundFolder], own_version: int
) -> list[FoundFolder]:
    """Pick the engine folder's versions to remove: all but a launch's own and the newest other.

    The engine folder is shared by games that may carry different engine builds, so a launch does
    not sweep it as a game sweeps its own folder: two builds alternating then never recompile each
    other's files (the owner, 2026-12-03; plans/2026-12-03-engine-sound-cache.md). A launch never
    removes its own version, even when newer ones exist.

    Args:
        engine_folders: The engine folder's versions (``find_version_folders``' ``engine`` game).
        own_version: The launch's own version.

    Returns:
        The folders to remove.
    """
    others = sorted(
        (folder for folder in engine_folders if folder.version != own_version),
        key=lambda folder: folder.version,
    )
    return others[:-1]


def child_folders(folder: Path) -> list[Path]:
    """A folder's sub-folders, by name (none when it is not a folder).

    Returns:
        The sub-folders.
    """
    if not folder.is_dir():
        return []
    return sorted(child for child in folder.iterdir() if child.is_dir())


def remove_if_empty(folder: Path) -> None:
    """Remove a folder clearing left empty (one with anything else in it stays)."""
    if folder.is_dir() and not any(folder.iterdir()):
        folder.rmdir()
