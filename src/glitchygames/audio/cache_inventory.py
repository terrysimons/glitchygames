"""The sound cache's operations: what it holds, clearing it, verifying it, filling it.

plans/2026-11-14-sound-cache-on-first-use.md, decision 8. GG Sound Studio's cache panel, the
``sound-cache-*`` commands and the tests all ask these functions, so they can never disagree;
nothing copies their logic. Results are frozen pydantic models.

Rules:

1. A cache folder is ``<root>/<game>/sounds/<render version>/`` (``disk_cache.sounds_directory``),
   or the engine folder, ``<root>/engine/sounds/<render version>/``, listed as the game
   ``engine``: the engine's own sounds, kept once for every game (disk_cache rule 1). Anything
   else under the root (a stray file, a folder of another shape, a version that is not a number)
   is not the cache's and is never listed or removed, since the root may be a folder of
   the player's (``GLITCHYGAMES_SOUND_CACHE_ROOT``).
2. A folder's size and count are its sound files' (``*.wav``); a write's temporary files and the
   empty lock files are left out.
3. A render version older than the current one (``spec.AUDIO_RENDER_VERSION``) is **stale**: only
   an older engine wrote it. A newer one is not: another engine on the machine may be newer (a
   branch with a bumped render version shares the platform cache folder), and removing its files
   would make the two engines recompile everything on every launch.
4. ``clear`` removes cache folders only: one game's, every game's, or only the stale ones. A
   game's start clears its own stale versions (``engine._disk_layers``), beside pruning, which
   looks only at the current version's folder; for the engine folder, shared by games of
   different builds, it keeps its own version and the newest other
   (``keep_newest_engine_versions``).
   A game's clear leaves the engine folder; a clear of everything removes it.
4a. The listening WAVs (glitchygames/audio/listening) are listed apart
   (``CacheInventory.listening``: ``<root>/listening/<render version>/``, stale as rule 3
   says) and only ``clear(listening=True)`` removes them, never a game's clear: rendering them
   takes a while, and nothing prunes them. ``verify`` never reads them: they are plain WAVs,
   not cache files.
5. ``verify`` reads every sound file back and reports each one that is not well formed, and why
   (``disk_cache.file_problem``, the same check a read makes). It removes nothing: a game's read
   already deletes such a file and compiles the sound again, but silently.
6. ``fill`` puts a game's sounds in its folder ahead of time, and the engine's own (the CRT
   power-on's, both backgrounds') once in the engine folder, so even a first launch reads them
   all (a slow machine's first-launch stall).
   It requests them the way a game's start does, through an ``AudioEngine`` on cache ``disk``
   over the root given, then writes any cacheable sound still without a file: the process shares
   compiled samples, so a sound it held already (GG Sound Studio's case) was neither compiled nor
   written. A live sound compiles nothing and a recorded file is never cached: both are skipped.
   It is idempotent: a sound already kept is counted, not written again.

This module imports pydantic, the standard library and ``audio.disk_cache``/``audio.spec``;
``fill`` imports the audio engine and the CRT power-on's sounds when called (the engine imports
this module).
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict

from glitchygames.audio.disk_cache import (
    DISK_CACHE_LIMIT_BYTES,
    ENGINE_CACHE_FOLDER,
    ENGINE_DISK_CACHE_LIMIT_BYTES,
    LISTENING_FOLDER,
    SOUND_SUFFIX,
    SOUNDS_FOLDER,
    DiskSoundCache,
    engine_sounds_directory,
    file_problem,
    sounds_directory,
)
from glitchygames.audio.spec import AUDIO_RENDER_VERSION

if TYPE_CHECKING:
    from collections.abc import Sequence

    from glitchygames.audio.library import SoundSource


class CachedFolder(BaseModel):
    """One game's sounds for one render version (rule 1).

    Attributes:
        game: The game's folder name (its package name, or ``no-game``).
        render_version: The audio render version its sounds were compiled by.
        path: The folder.
        sound_count: Its sound files.
        size_bytes: Their bytes (rule 2).
        stale: Whether only an older engine could have written it (rule 3).
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    game: str
    render_version: int
    path: Path
    sound_count: int
    size_bytes: int
    stale: bool


class ListeningFolder(BaseModel):
    """The listening WAVs for one render version (rule 4a).

    Attributes:
        render_version: The audio render version that compiled them.
        path: The folder.
        file_count: Its WAV files.
        size_bytes: Their bytes.
        stale: Whether only an older engine could have written it (rule 3).
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    render_version: int
    path: Path
    file_count: int
    size_bytes: int
    stale: bool


class CacheInventory(BaseModel):
    """What a cache root holds, game by game and version by version (by game, then version).

    Attributes:
        root: The cache root.
        folders: Its games' cache folders.
        listening: Its listening folders, by version (rule 4a).
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    root: Path
    folders: tuple[CachedFolder, ...]
    listening: tuple[ListeningFolder, ...] = ()

    @property
    def total_bytes(self) -> int:
        """Every game folder's bytes (the listening folders are ``listening``'s)."""
        return sum(folder.size_bytes for folder in self.folders)

    @property
    def stale_bytes(self) -> int:
        """The stale game folders' bytes: what ``clear(stale_only=True)`` would free."""
        return sum(folder.size_bytes for folder in self.folders if folder.stale)


class ClearReport(BaseModel):
    """What a ``clear`` removed.

    Attributes:
        removed_sounds: Sound files removed.
        freed_bytes: Their bytes.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    removed_sounds: int
    freed_bytes: int


class DamagedFile(BaseModel):
    """A sound file that is not well formed (rule 5).

    Attributes:
        path: The file.
        reason: Why.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    path: Path
    reason: str


class VerifyReport(BaseModel):
    """What ``verify`` found.

    Attributes:
        checked: Sound files read.
        damaged: The ones not well formed, in path order.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    checked: int
    damaged: tuple[DamagedFile, ...]


class FillReport(BaseModel):
    """What a ``fill`` did (rule 6).

    Attributes:
        folder: The game's folder for the current render version.
        engine_folder: The engine folder for it, where the engine's own sounds go.
        written: Sounds written now (in either folder).
        already_kept: Sounds that had their file already.
        skipped: Sounds never cached (live sounds, recorded files).
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    folder: Path
    engine_folder: Path
    written: int
    already_kept: int
    skipped: int


def inventory(*, root: Path | str) -> CacheInventory:
    """List a cache root's folders (rules 1-3).

    Args:
        root: The cache root (``disk_cache.sound_cache_root``), a path or its text.

    Returns:
        The inventory; empty when the root does not exist.
    """
    root = Path(root)
    folders: list[CachedFolder] = []
    for game_folder in _child_folders(root):
        for version_folder in _child_folders(game_folder / SOUNDS_FOLDER):
            if not version_folder.name.isdigit():
                continue
            sounds = sorted(version_folder.rglob(f'*{SOUND_SUFFIX}'))
            render_version = int(version_folder.name)
            folders.append(
                CachedFolder(
                    game=game_folder.name,
                    render_version=render_version,
                    path=version_folder,
                    sound_count=len(sounds),
                    size_bytes=sum(sound.stat().st_size for sound in sounds),
                    stale=render_version < AUDIO_RENDER_VERSION,
                )
            )
    folders.sort(key=lambda folder: (folder.game, folder.render_version))
    return CacheInventory(root=root, folders=tuple(folders), listening=_listening_folders(root))


def _listening_folders(root: Path) -> tuple[ListeningFolder, ...]:
    """List the root's listening folders (rule 4a), by version.

    Returns:
        The folders.
    """
    listening: list[ListeningFolder] = []
    for version_folder in _child_folders(root / LISTENING_FOLDER):
        if not version_folder.name.isdigit():
            continue
        files = sorted(version_folder.rglob(f'*{SOUND_SUFFIX}'))
        render_version = int(version_folder.name)
        listening.append(
            ListeningFolder(
                render_version=render_version,
                path=version_folder,
                file_count=len(files),
                size_bytes=sum(path.stat().st_size for path in files),
                stale=render_version < AUDIO_RENDER_VERSION,
            )
        )
    listening.sort(key=lambda folder: folder.render_version)
    return tuple(listening)


def clear(
    *,
    root: Path | str,
    game: str | None = None,
    stale_only: bool = False,
    listening: bool = False,
) -> ClearReport:
    """Remove cache folders (rule 4): one game's or every game's, all or only the stale ones.

    Args:
        root: The cache root, a path or its text.
        game: Only this game's folders; None for every game's.
        stale_only: Only the stale render versions.
        listening: The listening folders instead of the games' (rule 4a).

    Returns:
        What was removed.

    Raises:
        ValueError: If ``listening`` is given with a ``game``: the listening WAVs are no game's.
    """
    if listening:
        if game is not None:
            message = f"the listening WAVs are no game's: clear them without a game ({game!r})"
            raise ValueError(message)
        return _clear_listening(root=Path(root), stale_only=stale_only)
    chosen = [
        folder
        for folder in inventory(root=root).folders
        if (game is None or folder.game == game) and (folder.stale or not stale_only)
    ]
    for folder in chosen:
        shutil.rmtree(folder.path, ignore_errors=True)
        _remove_if_empty(folder.path.parent)  # <game>/sounds
        _remove_if_empty(folder.path.parent.parent)  # <game>
    return ClearReport(
        removed_sounds=sum(folder.sound_count for folder in chosen),
        freed_bytes=sum(folder.size_bytes for folder in chosen),
    )


def keep_newest_engine_versions(*, root: Path | str, render_version: int) -> ClearReport:
    """Remove the engine folder's render versions but a launch's own and the newest other one.

    The engine folder is shared by games that may carry different engine builds, so a launch does
    not sweep it as a game sweeps its own folder: two builds alternating then never recompile each
    other's sounds (the owner, 2026-12-03; plans/2026-12-03-engine-sound-cache.md). A launch never
    removes its own version, even when newer ones exist.

    Args:
        root: The cache root, a path or its text.
        render_version: The launch's own render version.

    Returns:
        What was removed.
    """
    engine_folders = [
        folder for folder in inventory(root=root).folders if folder.game == ENGINE_CACHE_FOLDER
    ]
    others = sorted(
        (folder for folder in engine_folders if folder.render_version != render_version),
        key=lambda folder: folder.render_version,
    )
    removed = others[:-1]
    for folder in removed:
        shutil.rmtree(folder.path, ignore_errors=True)
    return ClearReport(
        removed_sounds=sum(folder.sound_count for folder in removed),
        freed_bytes=sum(folder.size_bytes for folder in removed),
    )


def _clear_listening(*, root: Path, stale_only: bool) -> ClearReport:
    """Remove the listening folders (rule 4a), or only the stale ones.

    Returns:
        What was removed.
    """
    chosen = [folder for folder in _listening_folders(root) if folder.stale or not stale_only]
    for folder in chosen:
        shutil.rmtree(folder.path, ignore_errors=True)
    _remove_if_empty(root / LISTENING_FOLDER)
    return ClearReport(
        removed_sounds=sum(folder.file_count for folder in chosen),
        freed_bytes=sum(folder.size_bytes for folder in chosen),
    )


def verify(*, root: Path | str, game: str | None = None) -> VerifyReport:
    """Read every cache folder's sound files back and report the damaged ones (rule 5).

    Args:
        root: The cache root, a path or its text.
        game: Only this game's folders; None for every game's.

    Returns:
        What was checked and found.
    """
    checked = 0
    damaged: list[DamagedFile] = []
    for folder in inventory(root=root).folders:
        if game is not None and folder.game != game:
            continue
        for path in sorted(folder.path.rglob(f'*{SOUND_SUFFIX}')):
            checked += 1
            try:
                data = path.read_bytes()
            except OSError as error:
                damaged.append(
                    DamagedFile(path=path, reason=f'cannot be read: {error.strerror or error}')
                )
                continue
            problem = file_problem(data)
            if problem is not None:
                damaged.append(DamagedFile(path=path, reason=problem))
    return VerifyReport(checked=checked, damaged=tuple(damaged))


def fill(*, root: Path | str, game_name: str, sounds: Sequence[SoundSource]) -> FillReport:
    """Put a game's sounds in its folder, and the engine's own in the engine folder, ahead of time.

    Rule 6. The engine's own sounds (``engine_sounds.engine_sound_requests``) are kept once for
    every game (plans/2026-12-03-engine-sound-cache.md): a second game's fill finds them kept.

    Args:
        root: The cache root, a path or its text.
        game_name: The game's folder (its package name: ``identity.game_package``).
        sounds: Its declared sounds (``Scene.SOUNDS``).

    Returns:
        What was written, already kept and skipped.
    """
    from glitchygames.audio.engine import AudioEngine
    from glitchygames.audio.engine_sounds import engine_sound_requests
    from glitchygames.audio.library import CacheMode
    from glitchygames.audio.voices import ChannelPartition

    root = Path(root)
    folder = sounds_directory(root=root, game=game_name, render_version=AUDIO_RENDER_VERSION)
    engine_folder = engine_sounds_directory(root=root, render_version=AUDIO_RENDER_VERSION)
    kept_before = _kept_keys(folder, engine_folder)
    audio = AudioEngine(
        partition=ChannelPartition(live=(), library=(), legacy_count=0),
        cache=CacheMode.DISK,
        game_name=game_name,
        disk_root=root,
    )
    requested = [
        *(
            audio.engine_sound(request.instrument, pitch=request.pitch, length=request.length)
            for request in engine_sound_requests()
        ),
        *(audio.sound(source) for source in sounds),
    ]
    cacheable = {
        sound.identity_key: sound
        for sound in requested
        if not sound.is_live and sound.recorded_file is None
    }
    game_disk = DiskSoundCache(directory=folder, limit_bytes=DISK_CACHE_LIMIT_BYTES)
    engine_disk = DiskSoundCache(directory=engine_folder, limit_bytes=ENGINE_DISK_CACHE_LIMIT_BYTES)
    for key, sound in cacheable.items():
        # What the process store already held was not written by its request: write it here
        disk = engine_disk if sound.is_engine_sound else game_disk
        if disk.path_for(identity_key=key).exists() or sound.samples_int16 is None:
            continue
        disk.write(
            identity_key=key,
            samples_int16=sound.samples_int16,
            peak=sound.peak,
            sample_rate=sound.sample_rate,
        )
    # Counted from the folder, not from what was meant to be written
    kept_after = _kept_keys(folder, engine_folder)
    already_kept = len(kept_before & cacheable.keys())
    return FillReport(
        folder=folder,
        engine_folder=engine_folder,
        written=len((kept_after - kept_before) & cacheable.keys()),
        already_kept=already_kept,
        skipped=len({sound.identity_key for sound in requested}) - len(cacheable),
    )


def _kept_keys(*folders: Path) -> set[str]:
    """Return the identity keys of the sounds kept in some folders.

    Returns:
        The keys.
    """
    return {path.stem for folder in folders for path in folder.rglob(f'*{SOUND_SUFFIX}')}


def _child_folders(folder: Path) -> list[Path]:
    """A folder's sub-folders, by name (none when it is not a folder).

    Returns:
        The sub-folders.
    """
    if not folder.is_dir():
        return []
    return sorted(child for child in folder.iterdir() if child.is_dir())


def _remove_if_empty(folder: Path) -> None:
    """Remove a folder clearing left empty (one with anything else in it stays)."""
    if folder.is_dir() and not any(folder.iterdir()):
        folder.rmdir()
