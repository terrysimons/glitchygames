"""The sprite cache's operations: what it holds, clearing it, verifying it, filling it.

plans/2026-12-28-persistent-sprite-compile-cache.md, decisions 1 and 13. The ``sprite-cache-*``
tools and the tests all ask these functions, so they can never disagree; nothing copies their
logic. It is the sound cache's model (``audio/cache_inventory.py``, the owner, 2026-12-28: "do it
the same way we do for sound") on the shared folder walk (``cache_inventory_kinds``). Results are
frozen pydantic models.

Rules:

1. A cache folder is ``<root>/<game>/sprites/<compile version>/``
   (``disk_cache.sprites_directory``), or the engine folder, ``<root>/engine/sprites/<compile
   version>/``, listed as the game ``engine``: the engine's own sprites, kept once for every game
   (``disk_cache.is_engine_file``). Anything else under the root (a stray file, a folder of another
   shape, a version that is not a number) is not the cache's and is never listed or removed, since
   the root may be a folder of the player's (``GLITCHYGAMES_SPRITE_CACHE_ROOT``).
2. A folder's size and count are its sprite files' (``*.gsc``); a write's temporary files and the
   empty lock files are left out.
3. A compile version older than the current one (``disk_cache.SPRITE_COMPILE_VERSION``) is
   **stale**: only an older engine wrote it. A newer one is not: another engine on the machine may
   be newer (a branch with a bumped compile version shares the platform cache folder), and removing
   its files would make the two engines recompile everything on every launch.
4. ``clear`` removes cache folders only: one game's, every game's, or only the stale ones. A game's
   first load clears its own stale versions (``disk_cache`` rule 9, through ``clear``), beside
   pruning, which looks only at the current version's folder; for the engine folder, shared by
   games of different builds, it keeps its own version and the newest other
   (``keep_newest_engine_versions``). A game's clear leaves the engine folder; a clear of
   everything removes it.
5. ``verify`` reads every sprite file back and reports each one that is not well formed, and why
   (``disk_cache.file_problem``, the same check a read makes). It removes nothing: a read already
   deletes such a file and compiles the sprite again, but silently.
6. ``fill`` puts a game's sprites in its folder ahead of time, and the engine's own once in the
   engine folder, so even a first launch reads them. What a game "declares" is every sprite file
   its package holds, found by content (``testing.sprite_files.sprite_files_by_content``): sprites
   have no declared list as a scene's ``SOUNDS`` is (the plan's "Where sprites differ", item 2). The
   engine's are the sprite files inside the engine package's directory. Each file is compiled as
   ``SpriteFactory.load_sprite`` loads it (an ``AnimatedSprite``, the class in the key) and stored
   by the same call a load makes (``SpriteDiskLayers.store``), so the file lands in the folder the
   path test (``is_engine_file``) picks, and a launch reads exactly what a load would have
   written. A sprite whose compile is never written (it repaired its text, skipped a transition,
   or its loading refused it) is counted as skipped. A sprite class of a game's own that overrides
   a loader step is keyed by its own class and loads from memory only, so a fill never covers it.
   It is idempotent: a file already kept is counted, not compiled or written again.

This module imports pydantic, the standard library, ``sprites.disk_cache`` and the shared kit;
``fill`` imports the sprite loader and the sprite-file finder when called.
"""

from __future__ import annotations

import enum
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict

import glitchygames
from glitchygames.cache_inventory_kinds import (
    DamagedFile,
    FoundFolder,
    engine_versions_to_remove,
    find_version_folders,
    remove_folders,
    verify_folders,
)
from glitchygames.checks import required
from glitchygames.disk_cache_files import ENGINE_CACHE_FOLDER
from glitchygames.sprites.disk_cache import (
    SPRITE_CACHE_KIND,
    SPRITE_COMPILE_VERSION,
    SpriteDiskLayers,
    file_problem,
    layers_in,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

SPRITE_FILE_SUFFIX = '.toml'


class FillOutcome(enum.StrEnum):
    """What a fill did with one sprite file."""

    WRITTEN = 'written'
    ALREADY_KEPT = 'already_kept'
    SKIPPED = 'skipped'


class CachedFolder(BaseModel):
    """One game's sprites for one compile version (rule 1).

    Attributes:
        game: The game's folder name (its package name, ``no-game``, or ``engine``).
        compile_version: The sprite compile version its sprites were compiled by.
        path: The folder.
        sprite_count: Its sprite files.
        size_bytes: Their bytes (rule 2).
        stale: Whether only an older engine could have written it (rule 3).
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    game: str
    compile_version: int
    path: Path
    sprite_count: int
    size_bytes: int
    stale: bool


class CacheInventory(BaseModel):
    """What a cache root holds, game by game and version by version (by game, then version).

    Attributes:
        root: The cache root.
        folders: Its games' cache folders.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    root: Path
    folders: tuple[CachedFolder, ...]

    @property
    def total_bytes(self) -> int:
        """Every game folder's bytes."""
        return sum(folder.size_bytes for folder in self.folders)

    @property
    def stale_bytes(self) -> int:
        """The stale game folders' bytes: what ``clear(stale_only=True)`` would free."""
        return sum(folder.size_bytes for folder in self.folders if folder.stale)


class ClearReport(BaseModel):
    """What a ``clear`` removed.

    Attributes:
        removed_sprites: Sprite files removed.
        freed_bytes: Their bytes.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    removed_sprites: int
    freed_bytes: int


class VerifyReport(BaseModel):
    """What ``verify`` found.

    Attributes:
        checked: Sprite files read.
        damaged: The ones not well formed, in path order.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    checked: int
    damaged: tuple[DamagedFile, ...]


class FillReport(BaseModel):
    """What a ``fill`` did (rule 6).

    Attributes:
        folder: The game's folder for the current compile version.
        engine_folder: The engine folder for it, where the engine's own sprites go.
        written: Sprites written now (in either folder).
        already_kept: Sprites that had their file already.
        skipped: Sprites never cached (a compile that is never written, a text the loader refuses).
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
        root: The cache root (``disk_cache.sprite_cache_root``), a path or its text.

    Returns:
        The inventory; empty when the root does not exist.
    """
    root = Path(root)
    folders = [
        CachedFolder(
            game=found.game,
            compile_version=found.version,
            path=found.path,
            sprite_count=found.file_count,
            size_bytes=found.size_bytes,
            stale=found.version < SPRITE_COMPILE_VERSION,
        )
        for found in find_version_folders(root=root, kind=SPRITE_CACHE_KIND)
    ]
    return CacheInventory(root=root, folders=tuple(folders))


def clear(*, root: Path | str, game: str | None = None, stale_only: bool = False) -> ClearReport:
    """Remove cache folders (rule 4): one game's or every game's, all or only the stale ones.

    Args:
        root: The cache root, a path or its text.
        game: Only this game's folders; None for every game's.
        stale_only: Only the stale compile versions.

    Returns:
        What was removed.
    """
    chosen = [
        folder
        for folder in inventory(root=root).folders
        if (game is None or folder.game == game) and (folder.stale or not stale_only)
    ]
    # The folders' parents, <game>/sprites and <game>, go when removing left them empty
    removed = remove_folders(folders=_found(chosen), empty_parent_levels=2)
    return ClearReport(removed_sprites=removed.file_count, freed_bytes=removed.size_bytes)


def keep_newest_engine_versions(*, root: Path | str, compile_version: int) -> ClearReport:
    """Remove the engine folder's compile versions but a launch's own and the newest other one.

    The engine folder is shared by games that may carry different engine builds, so a launch does
    not sweep it as a game sweeps its own folder: two builds alternating then never recompile each
    other's sprites (the sound cache's rule, the owner, 2026-12-03). A launch never removes its own
    version, even when newer ones exist.

    Args:
        root: The cache root, a path or its text.
        compile_version: The launch's own compile version.

    Returns:
        What was removed.
    """
    engine_folders = [
        folder for folder in inventory(root=root).folders if folder.game == ENGINE_CACHE_FOLDER
    ]
    removed = engine_versions_to_remove(
        engine_folders=_found(engine_folders), own_version=compile_version
    )
    totals = remove_folders(folders=removed, empty_parent_levels=0)
    return ClearReport(removed_sprites=totals.file_count, freed_bytes=totals.size_bytes)


def _found(folders: Sequence[CachedFolder]) -> list[FoundFolder]:
    """Turn the sprite inventory's folders back into what the shared folder code removes.

    Returns:
        The same folders, as ``FoundFolder``s.
    """
    return [
        FoundFolder(
            game=folder.game,
            version=folder.compile_version,
            path=folder.path,
            file_count=folder.sprite_count,
            size_bytes=folder.size_bytes,
        )
        for folder in folders
    ]


def verify(*, root: Path | str, game: str | None = None) -> VerifyReport:
    """Read every cache folder's sprite files back and report the damaged ones (rule 5).

    Args:
        root: The cache root, a path or its text.
        game: Only this game's folders; None for every game's.

    Returns:
        What was checked and found.
    """
    folders = [
        found
        for found in find_version_folders(root=Path(root), kind=SPRITE_CACHE_KIND)
        if game is None or found.game == game
    ]
    verified = verify_folders(folders=folders, kind=SPRITE_CACHE_KIND, file_problem=file_problem)
    return VerifyReport(checked=verified.checked, damaged=verified.damaged)


def fill(*, root: Path | str, game_name: str, package_directory: Path | None) -> FillReport:
    """Put a game's sprites in its folder, and the engine's own in the engine folder, ahead of time.

    Rule 6. The engine's own sprites are kept once for every game: a second game's fill finds them
    kept.

    Args:
        root: The cache root, a path or its text.
        game_name: The game's folder (its package name: ``identity.game_package``).
        package_directory: Where the game's package is (``identity.package_directory_of``), whose
            sprite files are its own; None for a game whose package cannot be found (only the
            engine's are filled).

    Returns:
        What was written, already kept and skipped.
    """
    # Imported here: the sprite loader imports the disk layer this module reads
    from glitchygames.sprites.animated import AnimatedSprite
    from glitchygames.testing.sprite_files import sprite_files_by_content

    layers = layers_in(root=Path(root), game=game_name)
    engine_directory = Path(required(glitchygames.__file__, what='the engine package file')).parent
    directories = (
        [engine_directory] if package_directory is None else [engine_directory, package_directory]
    )
    seen: set[Path] = set()
    outcomes: Counter[FillOutcome] = Counter()
    for directory in directories:
        for path in sprite_files_by_content(
            candidate_files=directory.rglob(f'*{SPRITE_FILE_SUFFIX}')
        ):
            # A package inside another's directory, or a link, is one file once
            real_path = path.resolve()
            if real_path in seen:
                continue
            seen.add(real_path)
            outcomes[_fill_one(layers=layers, path=path, sprite_class=AnimatedSprite)] += 1
    return FillReport(
        folder=layers.game.directory,
        engine_folder=layers.engine.directory,
        written=outcomes[FillOutcome.WRITTEN],
        already_kept=outcomes[FillOutcome.ALREADY_KEPT],
        skipped=outcomes[FillOutcome.SKIPPED],
    )


def _fill_one(*, layers: SpriteDiskLayers, path: Path, sprite_class: type) -> FillOutcome:
    """Compile one sprite file as a load does and keep it, unless its file is there already.

    Returns:
        The outcome.
    """
    # Text mode, as the loader reads a sprite file (AnimatedSprite._read_sprite_text)
    text = path.read_text(encoding='utf-8')
    source_path = path.resolve().as_posix()
    layer = layers.layer_for(source_path=source_path)
    if layer.has(text=text, sprite_class=sprite_class):
        return FillOutcome.ALREADY_KEPT
    try:
        # The compile a load makes (AnimatedSprite.load_text, through SpriteFactory), uncached:
        # the process's memory cache is neither read nor filled
        compiled = sprite_class(groups=None).compile_text_by_loading(
            text=text, source_name=str(path), require_sprite_content=True
        )
    except ValueError:
        # The loader refuses the text, as a load of it would, every time
        return FillOutcome.SKIPPED
    if layers.store(
        text=text, sprite_class=sprite_class, compiled=compiled, source_path=source_path
    ):
        return FillOutcome.WRITTEN
    # Another process wrote it first, or it is a compile that is never written
    if layer.has(text=text, sprite_class=sprite_class):
        return FillOutcome.ALREADY_KEPT
    return FillOutcome.SKIPPED
