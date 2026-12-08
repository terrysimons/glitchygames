"""Finding a font file by name: the game's catalog first, then the engine's.

A game may ship its own fonts in a ``fonts/catalog.toml`` inside its package (same layout as the
engine's catalog). ``resolve_font_file`` looks a name up there first, then in the engine's
catalog, and returns a verified path (``ensure_cached``) or None.

A game whose font catalog cannot be read (not valid, or not readable) is warned about once per
engine context, naming the catalog and why, in a line of its own
(``UNREADABLE_GAME_CATALOGS_SLOT``). Each name then looked up without it is noted at INFO and
resolved through the engine's catalog alone: no name is warned about for a face the game never
had, and a name only the game held still follows that one WARNING. A game entry that cannot be
used (a bundled file does not match its hash, none of its files has a path, or a license artifact
is missing) gives way to the engine's entry of that id. When the engine's answers, that
substitution is the face's one WARNING (naming the reason and that the engine's face of that id
draws it). When the engine has no such face, or
it is unavailable too, the name resolves to None and ``resolve_font`` returns every reason, which
the caller's fallback (``glitchygames/fonts/fallback.py``, the fallback chain) puts in its one
WARNING (decision 15, "each logged once"). Reasons are noted at INFO as they are found. An engine
entry that fails with ``CorruptBundledFontError`` propagates: a broken engine install must not be
hidden here. ``FontManager`` (``bundled_font_path``) catches it, logs it at ERROR and draws with
Vera, so the game still runs.

A face is available only when a file has a path *and* every license artifact it requires is
present and verified (``font_licenses.missing_artifacts``: committed ones beside the catalog,
fetched ones in the font cache). A face with an artifact missing or altered is refused the same
way as one with no file.

``available_path`` answers the same question for one entry of a known catalog, and
``catalog_faces`` lists the faces a game can draw with (its own catalog's, then the engine's):
the fallback chain asks them which faces could stand in for an unavailable one.

``missing_fonts`` plans what a wrapper's loader must fetch: for each face asked for, the file it
would use (``preferred_formats`` order, among the files that have a remote source), listed when no
valid cached or bundled copy of any preferred format exists, or when one exists but a required
artifact is missing. The game's catalog is asked first, as resolution is. A face whose file is
damaged (an altered or unreadable bundled file) counts as unavailable here, noted at INFO, and is
listed only when it has a file to fetch: planning never stops a start for a broken file.
``face_request`` builds the request that makes one face ready whether or not it is on disk now
(a font cache fill's: ``font_cache.fill`` fills only what it is asked for): the game's entry of the
id first, then the engine's; its first bundled file in ``preferred_formats`` order (copied), else
the file ``missing_fonts`` would plan (fetched); or, given a SHA-256 (a recording's pin), the file
of that hash in either catalog.
Storing what was fetched is ``font_cache.store_fetched`` and ``font_licenses.store_artifact``;
with the cache disabled nothing can be stored, so the requests are still returned and the caller
reports them unavailable.

``declared_font_ids`` lists what a game declares it uses: its scene class's ``FONTS``, then the
``--font-name`` value when that is a catalog id (the game's catalog, then the engine's; any other
value is a system font and is not added). An id in neither catalog raises ``UnknownFontError``
naming the class. The ids are lower case, each once, in the order declared.

A replay pins its recording's fonts (font sub-plan 3, Task 11; glitchygames/replay/driver.py,
rule 1): ``pin_fonts`` puts the header's ``FontRecord``s in this engine context
(``PINNED_FONTS_SLOT``), and ``resolve_font`` then answers a pinned id as the recorded run drew
it, never with a fetch or the fallback chain: a recorded file by its face's id and SHA-256 (the
game's catalog, then the engine's; cached or bundled, every license artifact present), or the
recorded fallback face, resolved unpinned (``PYGAME_DEFAULT_FACE_ID``: pygame's own font). Ids
not pinned resolve as before, and another engine context never sees the pins.
``pinned_font_refusal`` says why a record cannot be drawn as recorded and which cause it is
(``PinnedFontProblem``: its file, or its fallback face, not on disk, or no longer in any catalog),
which refuses a plain replay before it starts; a rebaseline refuses it too when its file or face
is only not on disk, and draws it with today's file when no catalog lists it any more
(glitchygames/replay/driver.py, rule 1). ``pinned_font`` reads a pin.
``FontResolution.sha256`` names the catalog hash of the file resolved, which a recording writes
(``fallback.recorded_font``).

``MissingFontsPolicy`` is what ``--missing-fonts`` chooses for a declared font still not on disk
after the wrapper's loader (the owner's decision 15, ``glitchygames/fonts/loader.py``): ``error``
(the default) stops the game before its first frame, ``fallback`` starts it with the fallback
face. It is defined here, beside ``missing_fonts``, because the engine's options import it and
the loader's own module is imported only by a live start.
"""

from __future__ import annotations

import enum
import importlib.resources
import importlib.util
import logging
from pathlib import Path
from typing import TYPE_CHECKING, Final, Self

import pygame
from pydantic import BaseModel, ConfigDict, model_validator

from glitchygames.checks import required
from glitchygames.engine_context import ContextSlot, current_context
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

# Why a face with no file on disk cannot be used
NOT_ON_DISK: Final[str] = 'not on disk: no file of it is cached or bundled'
# Where a game package keeps its font catalog, relative to the package
GAME_FONT_CATALOG: Final[str] = 'fonts/catalog.toml'
# Formats tried, in order, when the front end cannot load WOFF2; ``preferred_formats`` adds WOFF2
# first where it can
_FORMATS_WITHOUT_WOFF2: Final[tuple[str, ...]] = ('ttf', 'otf', 'woff')
# The game font catalogs that could not be read, per engine context (``<package>/fonts/
# catalog.toml``): each gets its one WARNING the first time it is read there
UNREADABLE_GAME_CATALOGS_SLOT: ContextSlot[set[str]] = ContextSlot(
    name='glitchygames.fonts.resolver.unreadable_game_catalogs', factory=set
)
# The face id of pygame's own font, which draws when Vera, the fallback chain's last face, cannot
# be used (glitchygames/fonts/fallback.py, rule 2d); a recording may name it as a fallback
PYGAME_DEFAULT_FACE_ID: Final[str] = 'pygame-default'
# The engine's own top-level package: a game in it (the engine's scenes) has no game catalog
ENGINE_PACKAGE: Final[str] = __name__.partition('.')[0]
# How many hex digits of a SHA-256 a message shows
SHORT_SHA256_DIGITS: Final[int] = 16


class GameFontCatalogError(ValueError):
    """A game's ``FONT_CATALOG_PACKAGE`` names a package whose font catalog cannot be read.

    Raised at start (``declared_font_ids``): the name is not one identifier (a dotted module
    name, say), or the package cannot be imported, holds no ``fonts/catalog.toml``, or is the
    engine's own (whose catalog is never a game's).
    """


class MissingFontsPolicy(enum.StrEnum):
    """What ``--missing-fonts`` does with a declared font still missing after the loader."""

    # The game stops before its first frame, naming each font, why, and the fixes
    ERROR = 'error'
    # The game starts and the fallback face draws each missing font, logged once
    FALLBACK = 'fallback'


def pygame_default_font_path() -> Path:
    """Return the file of pygame's own default font, the last fallback when Vera cannot load.

    Returns:
        The file ``pygame.font.Font(None, size)`` loads, inside the pygame package.

    """
    return Path(pygame.__file__).parent / pygame.font.get_default_font()


class FontRecord(BaseModel):
    """How one declared font resolved at a recorded game's start (a recording's ``fonts``).

    Attributes:
        font_id: The declared id, lower case.
        sha256: The catalog SHA-256 of the file its own face was drawn from, or None.
        fallback_id: The face the fallback chain drew it with when its own face was unavailable
            (``PYGAME_DEFAULT_FACE_ID`` for pygame's own font), or None.

    Exactly one of ``sha256`` and ``fallback_id`` is set, and a face is never its own fallback.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    font_id: str
    sha256: str | None
    fallback_id: str | None

    @model_validator(mode='after')
    def _one_answer(self) -> Self:
        """Refuse a record naming both a file and a fallback, or neither, or itself as fallback.

        Returns:
            The record.

        Raises:
            ValueError: If the record does not name exactly one answer.
        """
        if (self.sha256 is None) == (self.fallback_id is None):
            message = f'font record {self.font_id!r} must set exactly one of sha256 and fallback_id'
            raise ValueError(message)
        if self.fallback_id == self.font_id:
            message = f'font record {self.font_id!r} names the face as its own fallback'
            raise ValueError(message)
        return self


# A replay's pinned fonts, per engine context: each recorded font id to how the recorded run drew
# it (``pin_fonts``; ``resolve_font`` answers a pinned id with it)
PINNED_FONTS_SLOT: ContextSlot[dict[str, FontRecord]] = ContextSlot(
    name='glitchygames.fonts.resolver.pinned_fonts', factory=dict
)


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
    the resolver's own reads (``_readable_game_catalog``) turn that into the catalog's one WARNING.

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


def _first_usable_file(
    *, catalog: FontCatalog, entry: FontEntry, formats: tuple[str, ...]
) -> tuple[Path, FontFile] | None:
    """Find the first file of an entry, in the given format order, that has a path.

    Returns:
        tuple[Path, FontFile] | None: The verified path and its catalog file, or None when no
            file has one.
    """
    root = font_cache_root()
    for file_format in formats:
        for file in entry.files:
            if file.format != file_format:
                continue
            path = ensure_cached(catalog=catalog, entry=entry, file=file, root=root)
            if path is not None:
                return path, file
    return None


def _first_usable_path(
    *, catalog: FontCatalog, entry: FontEntry, formats: tuple[str, ...]
) -> Path | None:
    """Find the first file of an entry, in the given format order, that has a path.

    Returns:
        Path | None: The verified path, or None when no file has one.
    """
    usable = _first_usable_file(catalog=catalog, entry=entry, formats=formats)
    return None if usable is None else usable[0]


def _readable_game_catalog(*, game_package: str | None, asked_for: str) -> FontCatalog | None:
    """Load the game's font catalog, an unreadable one warned about once per engine context.

    An unreadable catalog is the game's one failure, not each name's: its WARNING names the
    catalog and why, the first time this engine context reads it, and every later read (and the
    first) is noted at INFO with what asked for it. None of its faces is offered, so every name
    is looked up in the engine's catalog, and a name only the game held is drawn as a system font
    after that WARNING (never silently).

    Args:
        game_package: The game's top-level package, or None for no game.
        asked_for: What read the catalog, for the INFO note (``"font 'vera'"``).

    Returns:
        FontCatalog | None: The catalog, or None when there is none or it cannot be read.
    """
    try:
        return game_catalog(game_package=game_package)
    except (OSError, ValueError) as error:
        catalog_name = f'{game_package}/{GAME_FONT_CATALOG}'
        warned = current_context().value(slot=UNREADABLE_GAME_CATALOGS_SLOT)
        if catalog_name not in warned:
            warned.add(catalog_name)
            log.warning(
                "Font catalog %s cannot be read (%s): none of the game's own faces is used, and "
                "each name is looked up in the engine's catalog",
                catalog_name,
                error,
            )
        log.info(
            'Font catalog %s cannot be read, so %s is looked up without it', catalog_name, asked_for
        )
        return None


def _game_entry(*, font_id: str, game_package: str | None) -> tuple[FontCatalog, FontEntry] | None:
    """Find the game's entry of a name.

    Returns:
        tuple[FontCatalog, FontEntry] | None: The game's catalog and entry, or None when the game
            has no such font or its catalog cannot be read (``_readable_game_catalog``).
    """
    catalog = _readable_game_catalog(
        game_package=game_package, asked_for=f'font {font_id.lower()!r}'
    )
    entry = None if catalog is None else catalog.entry(font_id=font_id)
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


def _game_file(
    *, font_id: str, game_package: str | None
) -> tuple[tuple[Path, FontFile] | None, str | None]:
    """Resolve a name through the game's catalog.

    The capability probe (``preferred_formats``) runs outside the game's error handling: a probe
    that cannot run is the engine's failure and propagates, never blamed on the game's font.

    Returns:
        tuple[tuple[Path, FontFile] | None, str | None]: The game's path and catalog file (None
            when the game has no such font, its catalog cannot be read, or the face cannot be
            used), and why the game's face cannot
            be used, naming the game (None when it can, or the game has no such face to try: an
            unreadable catalog is its own WARNING, never each name's). Noted at INFO; the caller
            logs the face's one WARNING once it knows what draws it.
    """
    found = _game_entry(font_id=font_id, game_package=game_package)
    if found is None:
        return None, None
    catalog, entry = found
    formats = preferred_formats()
    try:
        usable = _first_usable_file(catalog=catalog, entry=entry, formats=formats)
    except (OSError, ValueError) as error:
        # CorruptBundledFontError is a ValueError, so a bad hash lands here too.
        return None, _game_reason(game_package=game_package, failure=str(error))
    if usable is None:
        return None, _game_reason(game_package=game_package, failure=NOT_ON_DISK)
    refusal = _artifact_refusal(catalog=catalog, entry=entry)
    if refusal is not None:
        return None, _game_reason(game_package=game_package, failure=refusal)
    return usable, None


def _game_reason(*, game_package: str | None, failure: str) -> str:
    """Word why a game's face cannot be used, naming the game, and note it at INFO.

    Returns:
        str: The reason.
    """
    reason = f'game {game_package}: {failure}'
    log.info('Font reason noted (%s)', reason)
    return reason


class FontResolution(BaseModel):
    """How a font name resolved (``resolve_font``).

    Attributes:
        path: The verified file, or None when no face of the name is available.
        sha256: The catalog SHA-256 of ``path``'s file, or None when there is no file or it is
            pygame's own font (a replay's pinned fallback).
        reasons: Why each face of the name tried and not used could not be used, in order (the
            game's, then the engine's); empty when the first face tried answered, or no catalog
            holds the name.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    path: Path | None
    sha256: str | None
    reasons: tuple[str, ...]


def resolve_font(
    *, font_name: str, game_package: str | None, missing_reason: str | None = None
) -> FontResolution:
    """Find a font file by name, the game's catalog first, then the engine's, saying why not.

    Args:
        font_name: The font id (case-insensitive).
        game_package: The game's top-level package, or None to skip the game step.
        missing_reason: Why the caller already knows the game's face is missing (the loader's
            failed download), used in place of the resolver's own reason in the one WARNING.

    Returns:
        FontResolution: The path and the reasons. When the game's face of the name cannot be
            used and the engine's face of that id answers, that substitution is the face's one
            WARNING, naming the reason and the engine's face drawn. During a replay a pinned name
            (``pin_fonts``) answers as the recorded run drew it (``_pinned_resolution``).

    An engine file whose hash differs raises ``CorruptBundledFontError``: it propagates.
    """
    pin = pinned_font(font_id=font_name)
    if pin is not None:
        return _pinned_resolution(pin=pin, game_package=game_package)
    return _unpinned_resolution(
        font_name=font_name, game_package=game_package, missing_reason=missing_reason
    )


def _unpinned_resolution(
    *, font_name: str, game_package: str | None, missing_reason: str | None
) -> FontResolution:
    """Find a font file by name, the game's catalog first, then the engine's (``resolve_font``).

    Returns:
        FontResolution: The path, its hash and the reasons.
    """
    game_usable, game_reason = _game_file(font_id=font_name, game_package=game_package)
    if game_usable is not None:
        game_path, game_file = game_usable
        return FontResolution(path=game_path, sha256=game_file.sha256, reasons=())
    game_reasons = () if game_reason is None else (game_reason,)
    catalog = engine_catalog()
    entry = catalog.entry(font_id=font_name)
    if entry is None:
        return FontResolution(path=None, sha256=None, reasons=game_reasons)
    usable = _first_usable_file(catalog=catalog, entry=entry, formats=preferred_formats())
    engine_reason = (
        NOT_ON_DISK if usable is None else _artifact_refusal(catalog=catalog, entry=entry)
    )
    if usable is None or engine_reason is not None:
        log.info('Engine font %r is unavailable (%s)', font_name, engine_reason)
        return FontResolution(
            path=None, sha256=None, reasons=(*game_reasons, f'engine: {engine_reason}')
        )
    if game_reason is not None:
        log.warning(
            "Font %r is unavailable (%s): drawn with the engine's face of that id",
            font_name.lower(),
            missing_reason or game_reason,
        )
    path, file = usable
    return FontResolution(path=path, sha256=file.sha256, reasons=game_reasons)


def pin_fonts(*, records: Iterable[FontRecord]) -> None:
    """Pin a replay's recorded fonts in this engine context, replacing any pinned before.

    From then on ``resolve_font`` answers each pinned id as the recorded run drew it, never with a
    fetch or the fallback chain: by the recorded file (its id and SHA-256, cached or bundled), or
    by the recorded fallback face. Ids not pinned resolve as before. The pins are this context's
    alone (``PINNED_FONTS_SLOT``): another game in the process (the Arcade) never sees them.

    Args:
        records: The recording's fonts (``FontRecord``); none pins nothing.
    """
    pins = current_context().reset_value(slot=PINNED_FONTS_SLOT)
    pins.update({record.font_id.lower(): record for record in records})


def _pinned_file(*, record: FontRecord, game_package: str | None) -> tuple[Path | None, str, bool]:
    """Find a recorded file by its face's id and its SHA-256: the game's catalog, then the engine's.

    Returns:
        tuple[Path | None, str, bool]: The verified file (cached or bundled, every license
            artifact present), or None; why not (empty when found); and whether a catalog lists
            the file at all. A file that cannot be read or whose hash differs counts as not on
            disk, its reason given.
    """
    sha256 = required(record.sha256, what='a pinned file record')
    candidates: list[tuple[FontCatalog, FontEntry]] = []
    game = _game_entry(font_id=record.font_id, game_package=game_package)
    if game is not None:
        candidates.append(game)
    engine = engine_catalog()
    engine_entry = engine.entry(font_id=record.font_id)
    if engine_entry is not None:
        candidates.append((engine, engine_entry))
    root = font_cache_root()
    listed = False
    reasons: list[str] = []
    for catalog, entry in candidates:
        for file in entry.files:
            if file.sha256 != sha256:
                continue
            listed = True
            try:
                path = ensure_cached(catalog=catalog, entry=entry, file=file, root=root)
            except (OSError, ValueError) as error:
                # CorruptBundledFontError is a ValueError
                reasons.append(str(error))
                continue
            refusal = None if path is None else _artifact_refusal(catalog=catalog, entry=entry)
            if path is not None and refusal is None:
                return path, '', True
            if refusal is not None:
                reasons.append(refusal)
    short = sha256[:SHORT_SHA256_DIGITS]
    if not listed:
        return None, f'no font catalog lists its recorded file (SHA-256 {short}...)', False
    why = f' ({"; ".join(reasons)})' if reasons else ''
    return None, f'its recorded file (SHA-256 {short}...) is not on disk{why}', True


def _pinned_resolution(*, pin: FontRecord, game_package: str | None) -> FontResolution:
    """Answer a pinned id as the recorded run drew it (``pin_fonts``).

    Returns:
        FontResolution: The recorded file; or the recorded fallback face's file (pygame's own
            font's for ``PYGAME_DEFAULT_FACE_ID``), resolved unpinned; or no path, with the
            reason, when the recorded file is not on disk (the replay's start refuses that
            first: ``pinned_font_refusal``).
    """
    if pin.sha256 is not None:
        path, reason, _listed = _pinned_file(record=pin, game_package=game_package)
        if path is None:
            log.info('Pinned font %r is unavailable (%s)', pin.font_id, reason)
            return FontResolution(path=None, sha256=None, reasons=(f'pinned: {reason}',))
        return FontResolution(path=path, sha256=pin.sha256, reasons=())
    fallback_id = required(pin.fallback_id, what='a pinned fallback record')
    log.info('Font %r is drawn with %r, as its recording was', pin.font_id, fallback_id)
    if fallback_id == PYGAME_DEFAULT_FACE_ID:
        return FontResolution(path=pygame_default_font_path(), sha256=None, reasons=())
    return _unpinned_resolution(
        font_name=fallback_id, game_package=game_package, missing_reason=None
    )


class PinnedFontProblem(enum.StrEnum):
    """Why a recorded font cannot be drawn as recorded (``pinned_font_refusal``)."""

    # A catalog lists the recorded file, but no valid copy is on disk: filling the cache fixes it
    FILE_NOT_ON_DISK = 'file-not-on-disk'
    # No catalog lists the recorded file any more (a catalog upgrade): only a rebaseline fixes it
    FILE_NOT_LISTED = 'file-not-listed'
    # The recorded fallback face is in a catalog but not on disk: filling the cache fixes it
    FALLBACK_NOT_ON_DISK = 'fallback-not-on-disk'
    # No catalog holds the recorded fallback face any more: only a rebaseline fixes it
    FALLBACK_NOT_LISTED = 'fallback-not-listed'


class PinnedFontRefusal(BaseModel):
    """Why a recorded font cannot be drawn as the recorded run drew it.

    Attributes:
        font_id: The recorded font's id.
        problem: Which cause it is, which decides the fix.
        reason: The cause in words, naming the font (and its fallback face).
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    font_id: str
    problem: PinnedFontProblem
    reason: str


def pinned_font(*, font_id: str) -> FontRecord | None:
    """Return this engine context's pin of a font id, if a replay pinned it (``pin_fonts``).

    Args:
        font_id: The font id (case-insensitive).

    Returns:
        FontRecord | None: The pinned record, or None when the id is not pinned.
    """
    return current_context().value(slot=PINNED_FONTS_SLOT).get(font_id.lower())


def pinned_font_refusal(
    *, record: FontRecord, game_package: str | None
) -> PinnedFontRefusal | None:
    """Say why a replay cannot draw a recorded font as the recorded run did.

    Args:
        record: The recorded font.
        game_package: The replayed game's top-level package, or None.

    Returns:
        PinnedFontRefusal | None: None when the recorded file is on disk (cached or bundled,
            verified, every license artifact present), or the recorded fallback face is
            (pygame's own font always is); otherwise its cause and why, naming the font (and its
            fallback). Nothing is fetched.
    """
    if record.sha256 is not None:
        path, reason, listed = _pinned_file(record=record, game_package=game_package)
        if path is not None:
            return None
        return PinnedFontRefusal(
            font_id=record.font_id,
            problem=(
                PinnedFontProblem.FILE_NOT_ON_DISK if listed else PinnedFontProblem.FILE_NOT_LISTED
            ),
            reason=f'font {record.font_id!r}: {reason}',
        )
    fallback_id = required(record.fallback_id, what='a fallback record')
    if fallback_id == PYGAME_DEFAULT_FACE_ID:
        return None
    try:
        resolution = _unpinned_resolution(
            font_name=fallback_id, game_package=game_package, missing_reason=None
        )
    except (OSError, ValueError) as error:
        # CorruptBundledFontError is a ValueError
        reasons: tuple[str, ...] = (str(error),)
    else:
        if resolution.path is not None:
            return None
        reasons = resolution.reasons or ('no font catalog holds it',)
    listed = _is_catalog_id(font_id=fallback_id, game_package=game_package)
    return PinnedFontRefusal(
        font_id=record.font_id,
        problem=(
            PinnedFontProblem.FALLBACK_NOT_ON_DISK
            if listed
            else PinnedFontProblem.FALLBACK_NOT_LISTED
        ),
        reason=(
            f'font {record.font_id!r} was drawn with its fallback {fallback_id!r}, which is not '
            f'on disk ({"; ".join(reasons)})'
        ),
    )


def resolve_font_file(*, font_name: str, game_package: str | None) -> Path | None:
    """Find a font file by name: the game's catalog first, then the engine's (``resolve_font``).

    Args:
        font_name: The font id (case-insensitive).
        game_package: The game's top-level package, or None to skip the game step.

    Returns:
        Path | None: A verified path, or None when no catalog has the name or no face of it is
            available.

    An engine file whose hash differs raises ``CorruptBundledFontError``: it propagates.
    """
    return resolve_font(font_name=font_name, game_package=game_package).path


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
            other game's catalog is ever read. A game catalog that cannot be read offers nothing
            (its one WARNING, ``_readable_game_catalog``).
    """
    game = _readable_game_catalog(game_package=game_package, asked_for='the fallback chain')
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


def _is_available_for_planning(
    *, catalog: FontCatalog, entry: FontEntry, formats: tuple[str, ...]
) -> bool:
    """Say whether a face resolves, a damaged file counting as unavailable (noted at INFO).

    Planning never stops a start for a damaged file (a bundled file altered or unreadable, a
    cache that cannot be read): a broken font file never stops the game (the owner,
    2026-12-05). Drawing the face says what draws it, in its one line.

    Returns:
        bool: True when nothing needs fetching for this face.
    """
    try:
        return _is_available(catalog=catalog, entry=entry, formats=formats)
    except (OSError, ValueError) as error:
        # CorruptBundledFontError is a ValueError
        log.info('Font %r cannot be used as it is (%s)', entry.id, error)
        return False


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
        if _is_available_for_planning(catalog=catalog, entry=entry, formats=formats):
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
    if _is_available_for_planning(catalog=engine, entry=engine_entry, formats=formats):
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


def _bundled_file(*, entry: FontEntry, formats: tuple[str, ...]) -> FontFile | None:
    """Find the first file of an entry, in format order, that has a bundled source.

    Returns:
        FontFile | None: The file, or None when no file in a preferred format is bundled.
    """
    for file_format in formats:
        for file in entry.files:
            if file.format == file_format and any(
                isinstance(source, BundledSource) for source in file.sources
            ):
                return file
    return None


def face_request(
    *, font_id: str, game_package: str | None, sha256: str | None = None
) -> FontRequest | None:
    """Build the request that makes one face ready, whether or not it is on disk now.

    A font cache fill's request (``font_cache.fill`` fills only what it is asked for): unlike
    ``missing_fonts``, a face already cached or bundled is still answered, so the fill can count
    it kept or copy it into the cache.

    Args:
        font_id: The face (case-insensitive).
        game_package: The game's top-level package, or None to skip the game's catalog.
        sha256: The file wanted, by its catalog SHA-256 (a recording's pin), or None for the file
            resolution would use.

    Returns:
        FontRequest | None: The game's entry of the id first, then the engine's (the first with
            such a file answers): without ``sha256``, its first bundled file in
            ``preferred_formats`` order, else its first remote one; with it, the file of that
            hash. None when neither catalog's entry has such a file (no file in a format that
            loads here, or a pin no catalog lists any more).

    Raises:
        UnknownFontError: The id is in neither the game's catalog nor the engine's.
    """
    wanted = font_id.lower()
    formats = preferred_formats()
    entries: list[tuple[FontCatalog, FontEntry]] = []
    found = _game_entry(font_id=wanted, game_package=game_package)
    if found is not None:
        entries.append(found)
    engine = engine_catalog()
    engine_entry = engine.entry(font_id=wanted)
    if engine_entry is not None:
        entries.append((engine, engine_entry))
    if not entries:
        message = f'unknown font id {wanted!r}: no catalog holds it'
        raise UnknownFontError(message)
    for catalog, entry in entries:
        if sha256 is None:
            file = _bundled_file(entry=entry, formats=formats) or _remote_file(
                entry=entry, formats=formats
            )
        else:
            file = next((file for file in entry.files if file.sha256 == sha256), None)
        if file is not None:
            return FontRequest(catalog=catalog, entry=entry, file=file)
    return None


def _is_catalog_id(*, font_id: str, game_package: str | None) -> bool:
    """Say whether the game's catalog or the engine's holds an id.

    Returns:
        bool: True when either catalog has the face.
    """
    if _game_entry(font_id=font_id, game_package=game_package) is not None:
        return True
    return engine_catalog().entry(font_id=font_id) is not None


def game_font_package(*, game_class: type[Scene]) -> str | None:
    """Return the package whose font catalog a game's own fonts come from.

    Args:
        game_class: The game's scene class (as given to ``GameEngine``).

    Returns:
        str | None: The class's top-level package, or None for a class in the engine's own
            package, which has no game catalog (as ``font_manager.current_game_package``).
    """
    # Imported here: the replay package imports the fonts package
    from glitchygames.replay.tools.identity import game_package

    named = game_class.FONT_CATALOG_PACKAGE
    package = game_package(game=game_class) if named is None else named
    return None if package == ENGINE_PACKAGE else package


def _check_named_catalog_package(*, game_class: type[Scene]) -> None:
    """Refuse a ``FONT_CATALOG_PACKAGE`` whose catalog cannot be read, naming the class.

    Raises:
        GameFontCatalogError: The name is not a top-level package name (not one identifier),
            or the package is the engine's, cannot be imported, or has no ``fonts/catalog.toml``.
    """
    named = game_class.FONT_CATALOG_PACKAGE
    if named is None:
        return
    where = f'{game_class.__name__}.FONT_CATALOG_PACKAGE names {named!r}'
    if not named.isidentifier():
        message = (
            f'{where}: not a top-level package name (one identifier, no dots: the package '
            f"whose {GAME_FONT_CATALOG} is the game's)"
        )
        raise GameFontCatalogError(message)
    if named == ENGINE_PACKAGE:
        message = f"{where}: the engine's own package, whose catalog is never a game's"
        raise GameFontCatalogError(message)
    if importlib.util.find_spec(named) is None:
        message = f'{where}: no such package can be imported, so no {GAME_FONT_CATALOG} is read'
        raise GameFontCatalogError(message)
    if game_catalog(game_package=named) is None:
        message = f'{where}: that package has no {GAME_FONT_CATALOG}'
        raise GameFontCatalogError(message)


def declared_font_ids(*, game_class: type[Scene], font_name_option: str | None) -> tuple[str, ...]:
    """List the catalog fonts a game uses: ``FONTS``, ``SCREEN_FONT``, a catalog ``--font-name``.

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
        UnknownFontError: An id in ``FONTS`` or ``SCREEN_FONT`` is in neither the game's catalog
            nor the engine's; the message names the class and the attribute.

    A ``FONT_CATALOG_PACKAGE`` whose catalog cannot be read is refused first, with
    ``GameFontCatalogError`` (``_check_named_catalog_package``).
    """
    _check_named_catalog_package(game_class=game_class)
    game_package_name = game_font_package(game_class=game_class)
    named = [('FONTS', font_id.lower()) for font_id in game_class.FONTS]
    if game_class.SCREEN_FONT is not None:
        named.append(('SCREEN_FONT', game_class.SCREEN_FONT.lower()))
    for attribute, font_id in named:
        if not _is_catalog_id(font_id=font_id, game_package=game_package_name):
            message = (
                f'{game_class.__name__}.{attribute} names {font_id!r}: '
                "no font catalog (the game's or the engine's) holds it"
            )
            raise UnknownFontError(message)
    declared = [font_id for _, font_id in named]
    if font_name_option and _is_catalog_id(
        font_id=font_name_option.lower(), game_package=game_package_name
    ):
        declared.append(font_name_option.lower())
    return tuple(dict.fromkeys(declared))


__all__ = [
    'ENGINE_PACKAGE',
    'GAME_FONT_CATALOG',
    'PINNED_FONTS_SLOT',
    'PYGAME_DEFAULT_FACE_ID',
    'CorruptBundledFontError',
    'FontRecord',
    'FontRequest',
    'FontResolution',
    'GameFontCatalogError',
    'MissingFontsPolicy',
    'PinnedFontProblem',
    'PinnedFontRefusal',
    'available_path',
    'catalog_faces',
    'declared_font_ids',
    'face_request',
    'game_catalog',
    'game_font_package',
    'missing_fonts',
    'pin_fonts',
    'pinned_font',
    'pinned_font_refusal',
    'pygame_default_font_path',
    'resolve_font',
    'resolve_font_file',
]
