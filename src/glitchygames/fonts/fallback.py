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
   d. Vera, the one bundled face (``vera``, the game's own where its catalog has one).

3. The faces asked are the running game's catalog's and the engine's
   (``resolver.catalog_faces``): never another game's (master decision 5). A candidate that
   cannot be read (a bundled file that is missing or altered, a cache that cannot be read) is
   passed over, logged at INFO; only the last step's Vera failing propagates, so
   ``FontManager``'s ``bundled_font_path`` logs it and draws with pygame's own font.
4. Answers are memoized per engine context (``FALLBACK_ANSWERS_SLOT``), keyed on the face's id
   and the game package: a face cached later does not change what a running game draws with,
   and another game in the same process (the Arcade) asks afresh.
5. Each substitution is logged once per face per context, at WARNING, naming the face asked for
   and the one used, when the answer is first made. It is the one WARNING a missing face gets
   (decision 15, "each logged once"): the resolver notes a face not on disk at INFO, the font
   download session logs its failures at INFO, and the loader, under ``--missing-fonts
   fallback``, asks the chain at once (so the line is logged before the game starts) rather
   than logging a line of its own.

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
from glitchygames.fonts.resolver import available_path, catalog_faces, resolve_font_file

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
# Rule 2a: the weight from which a face takes its role's bold core face
BOLD_WEIGHT: Final[int] = 700
# Rule 2c
UNIFONT_FONT_ID: Final[str] = 'unifont'
# Rule 2d
VERA_FONT_ID: Final[str] = 'vera'


class FallbackStep(enum.StrEnum):
    """The step of the chain that answered (rule 2)."""

    CORE_FACE = 'core-face'
    CATALOG_FACE = 'catalog-face'
    UNIFONT = 'unifont'
    VERA = 'vera'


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


def fallback_path(*, entry: FontEntry, game_package: str | None) -> FallbackAnswer:
    """Find the face that draws an unavailable face, remembered for this engine context.

    Args:
        entry: The unavailable face.
        game_package: The running game's top-level package, or None for the engine's faces only.

    Returns:
        FallbackAnswer: The first answer of the chain (rule 2), logged once at WARNING when it
            is first made in this context (rule 5).
    """
    answers = current_context().value(slot=FALLBACK_ANSWERS_SLOT)
    key = (entry.id, game_package)
    if key not in answers:
        answer = _chain_answer(entry=entry, game_package=game_package)
        log.warning(
            'Font %r is unavailable: drawn with %r (the fallback chain answered at its %s step)',
            entry.id,
            answer.face_id,
            answer.step.value,
        )
        answers[key] = answer
    return answers[key]


def fallback_for_name(*, font_name: str, game_package: str | None) -> FallbackAnswer | None:
    """Find the face that draws a catalog name whose face is unavailable.

    Args:
        font_name: The font id (case-insensitive).
        game_package: The running game's top-level package, or None.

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
    return None if entry is None else fallback_path(entry=entry, game_package=game_package)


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


def _chain_answer(*, entry: FontEntry, game_package: str | None) -> FallbackAnswer:
    """Walk the chain (rule 2).

    Returns:
        FallbackAnswer: The first step's answer; Vera when no other step answers.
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
            return answer
    vera = required(
        resolve_font_file(font_name=VERA_FONT_ID, game_package=game_package),
        what='the bundled Vera font file',
    )
    return FallbackAnswer(path=vera, face_id=VERA_FONT_ID, step=FallbackStep.VERA)


__all__ = [
    'BOLD_WEIGHT',
    'CORE_FACE_FOR_ROLE',
    'FALLBACK_ANSWERS_SLOT',
    'ROLE_ORDER',
    'UNIFONT_FONT_ID',
    'VERA_FONT_ID',
    'FallbackAnswer',
    'FallbackStep',
    'fallback_for_name',
    'fallback_path',
    'role_of',
]
