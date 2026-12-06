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
"""

from __future__ import annotations

import importlib.resources
import logging
from pathlib import Path
from typing import TYPE_CHECKING, Final

from glitchygames.fonts.capabilities import front_end_capabilities
from glitchygames.fonts.catalog import engine_catalog, load_catalog
from glitchygames.fonts.font_cache import CorruptBundledFontError, ensure_cached, font_cache_root

if TYPE_CHECKING:
    from glitchygames.fonts.catalog import FontCatalog, FontEntry

log: logging.Logger = logging.getLogger('game.fonts')

# Where a game package keeps its font catalog, relative to the package
GAME_FONT_CATALOG: Final[str] = 'fonts/catalog.toml'
# Formats tried, in order, when the front end cannot load WOFF2; ``preferred_formats`` adds WOFF2
# first where it can
_FORMATS_WITHOUT_WOFF2: Final[tuple[str, ...]] = ('ttf', 'otf', 'woff')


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


def _game_path(*, font_id: str, game_package: str | None) -> Path | None:
    """Resolve a name through the game's catalog, logging once when the game's entry fails.

    The capability probe (``preferred_formats``) runs outside the game's error handling: a probe
    that cannot run is the engine's failure and propagates, never logged as the game's font.

    Returns:
        Path | None: The game's path, or None when the game has no such font or it failed.
    """
    try:
        catalog = game_catalog(game_package=game_package)
        entry = None if catalog is None else catalog.entry(font_id=font_id)
    except (OSError, ValueError) as error:
        _warn_game_font_failed(game_package=game_package, font_id=font_id, reason=str(error))
        return None
    if catalog is None or entry is None:
        return None
    formats = preferred_formats()
    try:
        path = _first_usable_path(catalog=catalog, entry=entry, formats=formats)
    except (OSError, ValueError) as error:
        # CorruptBundledFontError is a ValueError, so a bad hash lands here too.
        _warn_game_font_failed(game_package=game_package, font_id=font_id, reason=str(error))
        return None
    if path is None:
        _warn_game_font_failed(
            game_package=game_package,
            font_id=font_id,
            reason='none of its files has a usable path',
        )
    return path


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
    return _first_usable_path(catalog=catalog, entry=entry, formats=preferred_formats())


__all__ = [
    'GAME_FONT_CATALOG',
    'CorruptBundledFontError',
    'game_catalog',
    'resolve_font_file',
]
