"""The fallback chain: which face draws a face that is unavailable.

plans/2026-12-06-font-library-3-fetcher-and-cache-tools.md, Task 10 (the owner's decisions 2a, 3,
4, 12 and 15). A face is unavailable when no file of it is on disk (bundled, or in the font cache)
or a license artifact it requires is missing or altered (``resolver.available_path``). Which face
stands in for it is keyed on the unavailable face's role and scripts.

Rules:

1. A face's role is its first kind in the order pixel, monospace, display, readable
   (``role_of``).
2. The chain, first answer wins. Each step takes a face only when it is on disk (bundled or
   cached: decided by the file being readable and verified, never by the face being a core
   face, as the core faces become download-on-demand, decision 12) and, for steps a and b, when
   it covers every script the unavailable face declares:

   a. The role's core face (``CORE_FACE_FOR_ROLE``, decision 3): the bold one for a face of
      weight ``BOLD_WEIGHT`` or more where the role has one, then the regular one. A display
      face then tries the readable core faces, so Russo One falls to Noto Sans for any script
      it lacks (decision 3).
   b. A readable catalog face, the widest first (most scripts), catalog order on a tie (the
      game's catalog before the engine's). The unavailable face itself never answers.
   c. Unifont (``UNIFONT_FONT_ID``, decision 4), whatever the scripts: it covers nearly all of
      them. The real Unifont arrives in sub-plan 5; until then no catalog lists it and this step
      passes (tests use a fixture entry).
   d. Vera, the one bundled face (``vera``, the game's own where its catalog has one). When
      Vera's file cannot be used either (altered, unreadable), pygame's own font draws the face
      (``pygame_default_font_path``): a broken font file never stops the game (the owner,
      2026-12-05).

3. The faces asked are the running game's catalog's and the engine's
   (``resolver.catalog_faces``): never another game's (master decision 5). A candidate that
   cannot be read (a bundled file that is missing or altered, a cache that cannot be read) is
   passed over, logged at INFO. The chain never raises for a damaged file: step d ends in
   pygame's own font.
4. Answers are memoized per engine context (``FALLBACK_ANSWERS_SLOT``), keyed on the face's id
   and the game package: a face cached later does not change what a running game draws with,
   and another game in the same process (the Arcade) asks afresh.
5. Each substitution is logged once per face per context, when the answer is first made, naming
   the face asked for, why it is missing (the caller's reason: the resolver's, or the loader's
   failed download) and the face used. It is the one WARNING a missing face gets (decision 15,
   "each logged once"): the resolver notes its reasons at INFO, the font download session logs
   its failures at INFO, and the loader, under ``--missing-fonts fallback``, asks the path that
   draws (``FontManager``'s ``bundled_font_path``) at once, so the line is logged before the game
   starts. When step d's Vera is damaged too, the line is an ERROR naming that damage instead.

A recording writes how each declared font resolved at the game's start (``recorded_font``, for
the header's ``fonts``): its own file by SHA-256, or the face this chain answered; a replay pins
it (``resolver.pin_fonts``) instead of asking the chain again.

Per-run substitution in the renderer (a line holding a script the chosen face lacks) is decision
2b, sub-plan 5 (``plans/future-work.md``); this chain answers for a whole face.
"""

from __future__ import annotations

import enum
import logging
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Final

from pydantic import BaseModel, ConfigDict

from glitchygames.checks import required
from glitchygames.engine_context import ContextSlot, current_context
from glitchygames.fonts.font_cache import CorruptBundledFontError
from glitchygames.fonts.resolver import (
    PYGAME_DEFAULT_FACE_ID,
    FontRecord,
    available_path,
    catalog_faces,
    pinned_font,
    pygame_default_font_path,
    resolve_font,
    resolve_font_file,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from glitchygames.fonts.catalog import FontCatalog, FontEntry, FontKind

log: logging.Logger = logging.getLogger('game.fonts')

# Rule 1: the order a face's kinds are read in to find its role
ROLE_ORDER: Final[tuple[FontKind, ...]] = ('pixel', 'monospace', 'display', 'readable')
# Rule 2a: each role's core face, (regular id, bold id or None) (decision 3)
CORE_FACE_FOR_ROLE: Final[Mapping[FontKind, tuple[str, str | None]]] = MappingProxyType({
    'readable': ('noto-sans-regular', 'noto-sans-bold'),
    'monospace': ('noto-sans-mono-regular', None),
    'pixel': ('press-start-2p-regular', None),
    'display': ('russo-one-regular', None),
})
# The engine's core faces: every face the role table names, once, in its order. What a font cache
# fill makes ready beside a game's own faces and a game's cache clear keeps for the other games
# (glitchygames/replay/tools/font_cache_tools.py): the faces this chain draws a missing face with
CORE_FACE_IDS: Final[tuple[str, ...]] = tuple(
    dict.fromkeys(
        face_id
        for face_ids in CORE_FACE_FOR_ROLE.values()
        for face_id in face_ids
        if face_id is not None
    )
)
# Rule 2a: the weight from which a face takes its role's bold core face
BOLD_WEIGHT: Final[int] = 700
# Rule 2c
UNIFONT_FONT_ID: Final[str] = 'unifont'
# Rule 2d (the face id answered when Vera cannot be used either is the resolver's
# PYGAME_DEFAULT_FACE_ID, which a recording's fonts may name)
VERA_FONT_ID: Final[str] = 'vera'


class FallbackStep(enum.StrEnum):
    """The step of the chain that answered (rule 2)."""

    CORE_FACE = 'core-face'
    CATALOG_FACE = 'catalog-face'
    UNIFONT = 'unifont'
    VERA = 'vera'
    PYGAME_DEFAULT = 'pygame-default'


class FallbackAnswer(BaseModel):
    """The face that draws an unavailable one.

    Attributes:
        path: The file it is drawn from.
        face_id: The id of the face that answered.
        step: The step of the chain that answered.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    path: Path
    face_id: str
    step: FallbackStep


# Rule 4: each engine context's answers, (face id, game package) to the answer
FALLBACK_ANSWERS_SLOT: ContextSlot[dict[tuple[str, str | None], FallbackAnswer]] = ContextSlot(
    name='glitchygames.fonts.fallback.answers', factory=dict
)


def role_of(*, entry: FontEntry) -> FontKind:
    """Find a face's role: its first kind in the order pixel, monospace, display, readable.

    Args:
        entry: The face.

    Returns:
        FontKind: The role.

    Raises:
        ValueError: If the face has no kind (a catalog entry always has one).
    """
    for kind in ROLE_ORDER:
        if kind in entry.kinds:
            return kind
    message = f'font {entry.id!r} has no kind'
    raise ValueError(message)


def fallback_path(*, entry: FontEntry, game_package: str | None, reason: str) -> FallbackAnswer:
    """Find the face that draws an unavailable face, remembered for this engine context.

    Args:
        entry: The unavailable face.
        game_package: The running game's top-level package, or None for the engine's faces only.
        reason: Why the face is unavailable, for the one line (rule 5).

    Returns:
        FallbackAnswer: The first answer of the chain (rule 2), logged once when it is first
            made in this context (rule 5): at WARNING, or at ERROR when Vera is damaged too.
    """
    answers = current_context().value(slot=FALLBACK_ANSWERS_SLOT)
    key = (entry.id, game_package)
    if key not in answers:
        answer, vera_damage = _chain_answer(entry=entry, game_package=game_package)
        if vera_damage is None:
            log.warning(
                'Font %r is unavailable (%s): drawn with %r (the fallback chain answered at its '
                '%s step)',
                entry.id,
                reason,
                answer.face_id,
                answer.step.value,
            )
        else:
            log.error(
                "Font %r is unavailable (%s): drawn with pygame's own font, as Vera, the fallback "
                "chain's last face, cannot be used (%s)",
                entry.id,
                reason,
                vera_damage,
            )
        answers[key] = answer
    return answers[key]


def fallback_for_name(
    *, font_name: str, game_package: str | None, reason: str
) -> FallbackAnswer | None:
    """Find the face that draws a catalog name whose face is unavailable.

    Args:
        font_name: The font id (case-insensitive).
        game_package: The running game's top-level package, or None.
        reason: Why the face is unavailable, for the one line (rule 5).

    Returns:
        FallbackAnswer | None: ``fallback_path`` of the game's entry of that id, else the
            engine's; None when no catalog of this game holds the name (a system font).
    """
    wanted = font_name.lower()
    entry = next(
        (
            candidate
            for _catalog, candidate in catalog_faces(game_package=game_package)
            if candidate.id == wanted
        ),
        None,
    )
    if entry is None:
        return None
    return fallback_path(entry=entry, game_package=game_package, reason=reason)


def _core_face_ids(*, entry: FontEntry) -> tuple[str, ...]:
    """List the core faces step a tries, in order (rule 2a).

    Returns:
        tuple[str, ...]: The role's bold face (for a bold face, where the role has one), its
            regular face, then the same of the readable role for a display face.
    """
    role = role_of(entry=entry)
    roles: tuple[FontKind, ...] = (role, 'readable') if role == 'display' else (role,)
    face_ids: list[str] = []
    for each_role in roles:
        regular, bold = CORE_FACE_FOR_ROLE[each_role]
        if bold is not None and entry.weight >= BOLD_WEIGHT:
            face_ids.append(bold)
        face_ids.append(regular)
    return tuple(face_ids)


def _on_disk(*, catalog: FontCatalog, entry: FontEntry) -> Path | None:
    """Find a candidate's file, passing over one that cannot be read (rule 3).

    Returns:
        Path | None: The verified file, or None when the face is not available.
    """
    try:
        return available_path(catalog=catalog, entry=entry)
    except (OSError, ValueError) as error:
        # CorruptBundledFontError is a ValueError: a missing or altered bundled file
        log.info('Font %r cannot stand in for another (%s)', entry.id, error)
        return None


def _first_on_disk(
    *, candidates: tuple[tuple[FontCatalog, FontEntry], ...], step: FallbackStep
) -> FallbackAnswer | None:
    """Answer with the first candidate that is on disk.

    Returns:
        FallbackAnswer | None: The answer at this step, or None when no candidate is on disk.
    """
    for catalog, candidate in candidates:
        path = _on_disk(catalog=catalog, entry=candidate)
        if path is not None:
            return FallbackAnswer(path=path, face_id=candidate.id, step=step)
    return None


def _chain_answer(
    *, entry: FontEntry, game_package: str | None
) -> tuple[FallbackAnswer, str | None]:
    """Walk the chain (rule 2).

    Returns:
        tuple[FallbackAnswer, str | None]: The first step's answer (Vera when no other step
            answers, pygame's own font when Vera cannot be used), and Vera's damage in that last
            case, else None.
    """
    faces = catalog_faces(game_package=game_package)

    def covers(candidate: FontEntry) -> bool:
        return entry.scripts <= candidate.scripts

    core_faces = tuple(
        (catalog, candidate)
        for face_id in _core_face_ids(entry=entry)
        for catalog, candidate in faces
        if candidate.id == face_id and covers(candidate)
    )
    readable_faces = tuple(
        sorted(
            (
                (catalog, candidate)
                for catalog, candidate in faces
                if 'readable' in candidate.kinds and candidate.id != entry.id and covers(candidate)
            ),
            # sorted is stable: catalog order on a tie
            key=lambda face: -len(face[1].scripts),
        )
    )
    unifont = tuple(
        (catalog, candidate) for catalog, candidate in faces if candidate.id == UNIFONT_FONT_ID
    )
    for candidates, step in (
        (core_faces, FallbackStep.CORE_FACE),
        (readable_faces, FallbackStep.CATALOG_FACE),
        (unifont, FallbackStep.UNIFONT),
    ):
        answer = _first_on_disk(candidates=candidates, step=step)
        if answer is not None:
            return answer, None
    try:
        vera = required(
            resolve_font_file(font_name=VERA_FONT_ID, game_package=game_package),
            what='the bundled Vera font file',
        )
    except (CorruptBundledFontError, OSError) as error:
        pygame_font = FallbackAnswer(
            path=pygame_default_font_path(),
            face_id=PYGAME_DEFAULT_FACE_ID,
            step=FallbackStep.PYGAME_DEFAULT,
        )
        return pygame_font, str(error)
    return FallbackAnswer(path=vera, face_id=VERA_FONT_ID, step=FallbackStep.VERA), None


def recorded_font(*, font_id: str, game_package: str | None) -> FontRecord:
    """Say how a declared font resolves now, for a recording's ``fonts`` (font sub-plan 3, Task 11).

    The answer is the one the draw path (``FontManager``'s ``bundled_font_path``) gives: a
    replay's pin as pinned (``resolver.pinned_font``: what a rebaseline drew), else the
    face's own file, named by its catalog SHA-256; or, when the face is unavailable, the face the
    chain answers (rule 4's memo, so the face the game was drawn with); or, when its file cannot
    be used (altered, unreadable), Vera, or pygame's own font for Vera itself.

    Args:
        font_id: The declared id (case-insensitive).
        game_package: The running game's top-level package, or None.

    Returns:
        FontRecord: The record, its id lower case.
    """
    wanted = font_id.lower()
    pin = pinned_font(font_id=wanted)
    if pin is not None:
        # A rebaseline's replay drew it as its recording did: NEW records that, not the file a
        # pinned fallback resolves to
        return pin
    try:
        resolution = resolve_font(font_name=wanted, game_package=game_package)
    except CorruptBundledFontError, OSError:
        # As bundled_font_path draws a name whose file failed
        replacement = PYGAME_DEFAULT_FACE_ID if wanted == VERA_FONT_ID else VERA_FONT_ID
        return FontRecord(font_id=wanted, sha256=None, fallback_id=replacement)
    if resolution.sha256 is not None:
        return FontRecord(font_id=wanted, sha256=resolution.sha256, fallback_id=None)
    answer = required(
        fallback_for_name(
            font_name=wanted, game_package=game_package, reason='; '.join(resolution.reasons)
        ),
        what=f'the fallback face of declared font {wanted!r}',
    )
    return FontRecord(font_id=wanted, sha256=None, fallback_id=answer.face_id)


__all__ = [
    'BOLD_WEIGHT',
    'CORE_FACE_FOR_ROLE',
    'CORE_FACE_IDS',
    'FALLBACK_ANSWERS_SLOT',
    'PYGAME_DEFAULT_FACE_ID',
    'ROLE_ORDER',
    'UNIFONT_FONT_ID',
    'VERA_FONT_ID',
    'FallbackAnswer',
    'FallbackStep',
    'fallback_for_name',
    'fallback_path',
    'pygame_default_font_path',
    'recorded_font',
    'role_of',
]
