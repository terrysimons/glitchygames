"""Finding a font file by name: the game's catalog first, then the engine's.

A game may ship its own fonts in a ``fonts/catalog.toml`` inside its package (same layout as the
engine's catalog). ``resolve_font_file`` looks a name up there first, then in the engine's
catalog, and returns a verified path (``ensure_cached``) or None.

A game entry that fails (its catalog cannot be loaded, a bundled file does not match its hash, or
none of its files has a path) logs one warning naming the game package, the font id and the
reason, and the engine's entry of that id answers. An engine entry that fails with
``CorruptBundledFontError`` propagates: a broken engine install must not be hidden here.
``FontManager`` (``bundled_font_path``) catches it, logs it at ERROR and draws with Vera, so the
game still runs.

A face is available only when a file has a path *and* every license artifact it requires is
present and verified (``font_licenses.missing_artifacts``: committed ones beside the catalog,
fetched ones in the font cache). A face with an artifact missing or altered is refused the same
way as one with no file: a game entry gives way to the engine's, an engine entry resolves to None,
so the caller's fallback answers (``glitchygames/fonts/fallback.py``, the fallback chain). A face
that is simply not on disk (not downloaded yet, or refused for an artifact) is logged at INFO
only: the chain's one WARNING names it when something draws it in its place (decision 15, "each
logged once"). A game catalog or file that is broken (cannot be read, or a hash that differs) is
still a WARNING, as above.

``available_path`` answers the same question for one entry of a known catalog, and
``catalog_faces`` lists the faces a game can draw with (its own catalog's, then the engine's):
the fallback chain asks them which faces could stand in for an unavailable one.

``missing_fonts`` plans what a wrapper's loader must fetch: for each face asked for, the file it
would use (``preferred_formats`` order, among the files that have a remote source), listed when no
valid cached or bundled copy of any preferred format exists, or when one exists but a required
artifact is missing. The game's catalog is asked first, as resolution is. Storing what was
fetched is ``font_cache.store_fetched`` and ``font_licenses.store_artifact``; with the cache
disabled nothing can be stored, so the requests are still returned and the caller reports them
unavailable.

``declared_font_ids`` lists what a game declares it uses: its scene class's ``FONTS``, then the
``--font-name`` value when that is a catalog id (the game's catalog, then the engine's; any other
value is a system font and is not added). An id in neither catalog raises ``UnknownFontError``
naming the class. The ids are lower case, each once, in the order declared.

``MissingFontsPolicy`` is what ``--missing-fonts`` chooses for a declared font still not on disk
after the wrapper's loader (the owner's decision 15, ``glitchygames/fonts/loader.py``): ``error``
(the default) stops the game before its first frame, ``fallback`` starts it with the fallback
face. It is defined here, beside ``missing_fonts``, because the engine's options import it and
the loader's own module is imported only by a live start.
"""

from __future__ import annotations

import enum
import importlib.resources
import logging
from pathlib import Path
from typing import TYPE_CHECKING, Final

from pydantic import BaseModel, ConfigDict

from glitchygames.fonts.capabilities import front_end_capabilities
from glitchygames.fonts.catalog import (
    BundledSource,
    FontCatalog,
    FontEntry,
    FontFile,
    engine_catalog,
    load_catalog,
)
from glitchygames.fonts.credits import UnknownFontError
from glitchygames.fonts.font_cache import CorruptBundledFontError, ensure_cached, font_cache_root
from glitchygames.fonts.font_licenses import missing_artifacts

if TYPE_CHECKING:
    from collections.abc import Iterable

    from glitchygames.scenes import Scene

log: logging.Logger = logging.getLogger('game.fonts')

# Where a game package keeps its font catalog, relative to the package
GAME_FONT_CATALOG: Final[str] = 'fonts/catalog.toml'
# Formats tried, in order, when the front end cannot load WOFF2; ``preferred_formats`` adds WOFF2
# first where it can
_FORMATS_WITHOUT_WOFF2: Final[tuple[str, ...]] = ('ttf', 'otf', 'woff')


class MissingFontsPolicy(enum.StrEnum):
    """What ``--missing-fonts`` does with a declared font still missing after the loader."""

    # The game stops before its first frame, naming each font, why, and the fixes
    ERROR = 'error'
    # The game starts and the fallback face draws each missing font, logged once
    FALLBACK = 'fallback'


def preferred_formats() -> tuple[str, ...]:
    """Return the file formats to try, best first, for this front end.

    Returns:
        tuple[str, ...]: ``woff2`` first (smallest) where the capability probe says the front end
            loads it, then ttf, otf, woff. WOFF2 is never listed where it does not load.
    """
    if front_end_capabilities().loads_woff2:
        return ('woff2', *_FORMATS_WITHOUT_WOFF2)
    return _FORMATS_WITHOUT_WOFF2


def game_catalog(*, game_package: str | None) -> FontCatalog | None:
    """Load a game package's font catalog.

    Args:
        game_package: The game's top-level package name, or None for no game.

    Returns:
        FontCatalog | None: The catalog, or None when there is no game, the package cannot be
            imported, or it has no ``fonts/catalog.toml`` (most games ship no fonts; nothing is
            logged).

    A catalog file that cannot be read (``OSError``) or is not valid (``ValueError``) propagates;
    ``resolve_font_file`` turns that into one warning.

    The package is read on the filesystem only: the catalog and its fonts are opened as paths
    (``Path(str(resource))``), which holds for an installed or editable package and for today's
    PyInstaller and browser builds, whose packages are folders. A game imported from a zip file
    (a zip importer) would need its catalog and fonts read through ``Traversable`` instead.
    """
    if game_package is None:
        return None
    try:
        package_root = importlib.resources.files(game_package)
    except ImportError, TypeError:
        # TypeError: a game run as a script is package ``__main__``, which has no import spec
        return None
    resource = package_root.joinpath(GAME_FONT_CATALOG)
    if not resource.is_file():
        return None
    return load_catalog(path=Path(str(resource)))


def _first_usable_path(
    *, catalog: FontCatalog, entry: FontEntry, formats: tuple[str, ...]
) -> Path | None:
    """Find the first file of an entry, in the given format order, that has a path.

    Returns:
        Path | None: The verified path, or None when no file has one.
    """
    root = font_cache_root()
    for file_format in formats:
        for file in entry.files:
            if file.format != file_format:
                continue
            path = ensure_cached(catalog=catalog, entry=entry, file=file, root=root)
            if path is not None:
                return path
    return None


def _game_entry(*, font_id: str, game_package: str | None) -> tuple[FontCatalog, FontEntry] | None:
    """Find the game's entry of a name, logging once when the game's catalog fails.

    Returns:
        tuple[FontCatalog, FontEntry] | None: The game's catalog and entry, or None when the game
            has no such font or its catalog failed.
    """
    try:
        catalog = game_catalog(game_package=game_package)
        entry = None if catalog is None else catalog.entry(font_id=font_id)
    except (OSError, ValueError) as error:
        _warn_game_font_failed(game_package=game_package, font_id=font_id, reason=str(error))
        return None
    if catalog is None or entry is None:
        return None
    return catalog, entry


def _artifact_refusal(*, catalog: FontCatalog, entry: FontEntry) -> str | None:
    """Say why a face with a file is refused: a required license artifact is not usable.

    Returns:
        str | None: The reasons (``font_licenses.missing_artifacts``), or None when every
            required artifact is present and verified.
    """
    reasons = missing_artifacts(entry=entry, root=font_cache_root(), directory=catalog.directory)
    return '; '.join(reasons) if reasons else None


def _game_path(*, font_id: str, game_package: str | None) -> Path | None:
    """Resolve a name through the game's catalog, logging once when the game's entry fails.

    The capability probe (``preferred_formats``) runs outside the game's error handling: a probe
    that cannot run is the engine's failure and propagates, never logged as the game's font.

    Returns:
        Path | None: The game's path, or None when the game has no such font or it failed.
    """
    found = _game_entry(font_id=font_id, game_package=game_package)
    if found is None:
        return None
    catalog, entry = found
    formats = preferred_formats()
    try:
        path = _first_usable_path(catalog=catalog, entry=entry, formats=formats)
    except (OSError, ValueError) as error:
        # CorruptBundledFontError is a ValueError, so a bad hash lands here too.
        _warn_game_font_failed(game_package=game_package, font_id=font_id, reason=str(error))
        return None
    if path is None:
        _note_game_font_unavailable(
            game_package=game_package,
            font_id=font_id,
            reason='none of its files has a usable path',
        )
        return None
    refusal = _artifact_refusal(catalog=catalog, entry=entry)
    if refusal is not None:
        _note_game_font_unavailable(game_package=game_package, font_id=font_id, reason=refusal)
        return None
    return path


def _note_game_font_unavailable(*, game_package: str | None, font_id: str, reason: str) -> None:
    """Note at INFO that a game's face is not on disk (the fallback chain warns if it stands in)."""
    log.info(
        'Game %s font %r is unavailable (%s); trying the engine font of that name',
        game_package,
        font_id,
        reason,
    )


def _warn_game_font_failed(*, game_package: str | None, font_id: str, reason: str) -> None:
    """Log once that a game's font failed and the engine's of that name is used."""
    log.warning(
        'Game %s font %r failed (%s); using the engine font of that name',
        game_package,
        font_id,
        reason,
    )


def resolve_font_file(*, font_name: str, game_package: str | None) -> Path | None:
    """Find a font file by name: the game's catalog first, then the engine's.

    Args:
        font_name: The font id (case-insensitive).
        game_package: The game's top-level package, or None to skip the game step.

    Returns:
        Path | None: A verified path, or None when no catalog has the name.

    An engine file whose hash differs raises ``CorruptBundledFontError``: it propagates.
    """
    path = _game_path(font_id=font_name, game_package=game_package)
    if path is not None:
        return path
    catalog = engine_catalog()
    entry = catalog.entry(font_id=font_name)
    if entry is None:
        return None
    path = _first_usable_path(catalog=catalog, entry=entry, formats=preferred_formats())
    if path is None:
        return None
    refusal = _artifact_refusal(catalog=catalog, entry=entry)
    if refusal is not None:
        log.info('Engine font %r is unavailable (%s)', font_name, refusal)
        return None
    return path


def available_path(*, catalog: FontCatalog, entry: FontEntry) -> Path | None:
    """Find the file an entry of a known catalog would be drawn from, if it is available.

    Args:
        catalog: The catalog the entry came from (it locates bundled files and artifacts).
        entry: The face.

    Returns:
        Path | None: The verified file (``preferred_formats`` order), or None when no file has a
            path or a required license artifact is missing or altered. Nothing is logged.

    A bundled file that cannot be read or whose hash differs raises ``CorruptBundledFontError``
    (``ensure_cached``), and a cache that cannot be read may raise ``OSError``: the caller decides.
    """
    path = _first_usable_path(catalog=catalog, entry=entry, formats=preferred_formats())
    if path is None or _artifact_refusal(catalog=catalog, entry=entry) is not None:
        return None
    return path


def catalog_faces(*, game_package: str | None) -> tuple[tuple[FontCatalog, FontEntry], ...]:
    """List every face a game can draw with: its own catalog's first, then the engine's.

    Args:
        game_package: The game's top-level package, or None for the engine's faces only.

    Returns:
        tuple[tuple[FontCatalog, FontEntry], ...]: Each face with its catalog, in catalog order,
            the game's before the engine's. An engine face the game shadows (the same id) is
            still listed, after the game's, as resolution falls to it when the game's fails. No
            other game's catalog is ever read. A game catalog that cannot be loaded offers
            nothing (logged at INFO: resolving one of its names warns about it).
    """
    try:
        game = game_catalog(game_package=game_package)
    except (OSError, ValueError) as error:
        log.info('Game %s font catalog offers no fallback face (%s)', game_package, error)
        game = None
    engine = engine_catalog()
    game_faces = () if game is None else tuple((game, entry) for entry in game.fonts)
    return (*game_faces, *((engine, entry) for entry in engine.fonts))


class FontRequest(BaseModel):
    """One file a loader must fetch to make a face available.

    Attributes:
        catalog: The catalog the entry came from (the game's or the engine's).
        entry: The face.
        file: The file to fetch: the one resolution would use, among those with a remote source.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    catalog: FontCatalog
    entry: FontEntry
    file: FontFile


def _remote_file(*, entry: FontEntry, formats: tuple[str, ...]) -> FontFile | None:
    """Find the file resolution would use, among those with a remote (not bundled) source.

    Returns:
        FontFile | None: The first such file in format order, or None when no file in a
            preferred format can be fetched.
    """
    for file_format in formats:
        for file in entry.files:
            if file.format == file_format and any(
                not isinstance(source, BundledSource) for source in file.sources
            ):
                return file
    return None


def _is_available(*, catalog: FontCatalog, entry: FontEntry, formats: tuple[str, ...]) -> bool:
    """Say whether a face resolves: a file has a path and its artifacts are all verified.

    Returns:
        bool: True when nothing needs fetching for this face.
    """
    path = _first_usable_path(catalog=catalog, entry=entry, formats=formats)
    return path is not None and _artifact_refusal(catalog=catalog, entry=entry) is None


def _request_for(
    *, font_id: str, game_package: str | None, formats: tuple[str, ...]
) -> FontRequest | None:
    """Plan one face: the game's entry shadows the engine's.

    Returns:
        FontRequest | None: What to fetch, or None when the face is available (or has nothing
            that could be fetched).

    Raises:
        UnknownFontError: The id is in neither the game's catalog nor the engine's.
    """
    found = _game_entry(font_id=font_id, game_package=game_package)
    if found is not None:
        catalog, entry = found
        try:
            available = _is_available(catalog=catalog, entry=entry, formats=formats)
        except (OSError, ValueError) as error:
            # As in resolution, a failing game entry is warned about and the engine's answers.
            _warn_game_font_failed(game_package=game_package, font_id=font_id, reason=str(error))
            available = False
        if available:
            return None
        file = _remote_file(entry=entry, formats=formats)
        if file is not None:
            return FontRequest(catalog=catalog, entry=entry, file=file)
    engine = engine_catalog()
    engine_entry = engine.entry(font_id=font_id)
    if engine_entry is None:
        if found is None:
            message = f'unknown font id {font_id!r}: no catalog holds it'
            raise UnknownFontError(message)
        return None
    if _is_available(catalog=engine, entry=engine_entry, formats=formats):
        return None
    file = _remote_file(entry=engine_entry, formats=formats)
    return None if file is None else FontRequest(catalog=engine, entry=engine_entry, file=file)


def missing_fonts(*, font_ids: Iterable[str], game_package: str | None) -> tuple[FontRequest, ...]:
    """Plan what must be fetched for these faces to resolve.

    Args:
        font_ids: The faces wanted (case-insensitive; each is planned once, in the order given).
        game_package: The game's top-level package, or None to skip the game's catalog.

    Returns:
        tuple[FontRequest, ...]: One request per face that has no valid cached or bundled copy of
            a preferred format, or whose required license artifacts are not all verified, and
            that has a file with a remote source in a preferred format. A face that is available
            (a bundled or cached font) is never listed.

    An id in neither the game's catalog nor the engine's raises ``UnknownFontError``.
    """
    formats = preferred_formats()
    wanted = dict.fromkeys(font_id.lower() for font_id in font_ids)
    requests = (
        _request_for(font_id=font_id, game_package=game_package, formats=formats)
        for font_id in wanted
    )
    return tuple(request for request in requests if request is not None)


def _is_catalog_id(*, font_id: str, game_package: str | None) -> bool:
    """Say whether the game's catalog or the engine's holds an id.

    Returns:
        bool: True when either catalog has the face.
    """
    if _game_entry(font_id=font_id, game_package=game_package) is not None:
        return True
    return engine_catalog().entry(font_id=font_id) is not None


def declared_font_ids(*, game_class: type[Scene], font_name_option: str | None) -> tuple[str, ...]:
    """List the catalog fonts a game uses: its ``FONTS``, then ``--font-name`` when a catalog id.

    Args:
        game_class: The game's scene class (as given to ``GameEngine``).
        font_name_option: The ``--font-name`` value, or None. A catalog id is added; any other
            value is a system font name and is left out.

    Returns:
        tuple[str, ...]: Lower-case ids, duplicates dropped, order kept. ``--font-name``
            defaults to ``Vera``, a catalog id, so a game declaring no ``FONTS`` still lists
            ``vera``: whether a download session is needed is ``missing_fonts``' answer (nothing
            is missing for a bundled face), never an empty declaration.

    Raises:
        UnknownFontError: An id in ``FONTS`` is in neither the game's catalog nor the engine's;
            the message names the class.
    """
    # Imported here: the replay package imports the fonts package
    from glitchygames.replay.tools.identity import game_package

    package = game_package(game=game_class)
    # The engine's own package has no game catalog (as font_manager.current_game_package)
    game_package_name = None if package == __name__.partition('.')[0] else package
    declared = [font_id.lower() for font_id in game_class.FONTS]
    for font_id in declared:
        if not _is_catalog_id(font_id=font_id, game_package=game_package_name):
            message = (
                f'{game_class.__name__}.FONTS names {font_id!r}: '
                "no font catalog (the game's or the engine's) holds it"
            )
            raise UnknownFontError(message)
    if font_name_option and _is_catalog_id(
        font_id=font_name_option.lower(), game_package=game_package_name
    ):
        declared.append(font_name_option.lower())
    return tuple(dict.fromkeys(declared))


__all__ = [
    'GAME_FONT_CATALOG',
    'CorruptBundledFontError',
    'FontRequest',
    'MissingFontsPolicy',
    'available_path',
    'catalog_faces',
    'declared_font_ids',
    'game_catalog',
    'missing_fonts',
    'resolve_font_file',
]
