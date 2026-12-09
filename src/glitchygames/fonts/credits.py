"""The credits a font license requires players to see.

An artifact recorded with ``shown_to_players`` (an attribution line, say) is the license's own
visible-credit requirement. ``font_credits`` reaches the credit text of the faces asked for, and
only those, so the wrapper's credits or about screen (recorded in ``plans/future-work.md``) and
the ``font-credits`` tool can show it. A face with no such artifact has no credit. Committed
artifacts are read from the folder of the catalog that holds the face, fetched ones from the font
cache; an artifact that is absent or fails its pin yields no text (the face is then unavailable,
so it is never drawn and needs no credit).

``font_notices`` gives every face asked for its designer and its copyright line, the notice
players are shown beside the designer (decision 16, the owner, 2026-12-07): the paragraph of the
first dated ``Copyright`` line (``font_licenses.COPYRIGHT_LINE``) in the face's pinned
``copyright`` artifact, joined onto one line, or None when that artifact is absent or fails its
pin. The ``font-credits`` tool lists both.
"""

from __future__ import annotations

import io
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict

from glitchygames.fonts.font_cache import font_cache_root
from glitchygames.fonts.font_licenses import COPYRIGHT_LINE, artifact_path, verify_artifact

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence
    from pathlib import Path

    from glitchygames.fonts.catalog import FontCatalog, FontEntry, LicenseArtifact


class UnknownFontError(ValueError):
    """A font id that no given catalog holds."""


class FontCredit(BaseModel):
    """The credit text one face's license requires players to see.

    Attributes:
        font_id: The face's catalog id.
        family: The face's family name.
        text: The text of every artifact shown to players, joined by a blank line.
        license: The face's SPDX license id.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    font_id: str
    family: str
    text: str
    license: str


class FontNotice(BaseModel):
    """Who made one face and who holds its copyright, as players are shown them.

    Attributes:
        font_id: The face's catalog id.
        family: The face's family name.
        designer: The face's designer (the catalog's ``designer``).
        copyright: The copyright line of the face's pinned ``copyright`` artifact, on one line,
            or None when the artifact is absent or fails its pin.
        license: The face's SPDX license id.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    font_id: str
    family: str
    designer: str
    copyright: str | None
    license: str


def font_notices(
    *, font_ids: Iterable[str], catalogs: Sequence[FontCatalog]
) -> tuple[FontNotice, ...]:
    """Give each face asked for its designer and copyright line.

    Args:
        font_ids: The faces, in the order wanted.
        catalogs: The catalogs to look each id up in; the first one holding it answers.

    Returns:
        tuple[FontNotice, ...]: One notice per face, in the order asked.

    Raises:
        UnknownFontError: If an id is in none of the catalogs.
    """
    cache_root = font_cache_root()
    notices: list[FontNotice] = []
    for font_id in font_ids:
        located = _catalog_entry(font_id=font_id, catalogs=catalogs)
        if located is None:
            raise UnknownFontError(_unknown_font_message(font_id=font_id))
        entry, catalog = located
        copyright_lines = [
            line
            for artifact in entry.required_artifacts
            if artifact.kind == 'copyright'
            and (
                text := _artifact_text(
                    entry=entry, artifact=artifact, catalog=catalog, cache_root=cache_root
                )
            )
            is not None
            and (line := copyright_line(text=text)) is not None
        ]
        notices.append(
            FontNotice(
                font_id=entry.id,
                family=entry.family,
                designer=entry.designer,
                copyright=copyright_lines[0] if copyright_lines else None,
                license=entry.license.spdx,
            )
        )
    return tuple(notices)


def copyright_line(*, text: str) -> str | None:
    """Return the paragraph of a text's first dated copyright line, joined onto one line.

    Args:
        text: A copyright artifact's text.

    Returns:
        str | None: The paragraph from that line to the next blank line, its lines joined by
            single spaces, or None when the text has no dated copyright line.
    """
    match = COPYRIGHT_LINE.search(text)
    if match is None:
        return None
    paragraph: list[str] = []
    for line in text[match.start() :].splitlines():
        if not line.strip():
            break
        paragraph.append(line.strip())
    return ' '.join(paragraph)


def _catalog_entry(
    *, font_id: str, catalogs: Sequence[FontCatalog]
) -> tuple[FontEntry, FontCatalog] | None:
    """Find a face in the first catalog holding it.

    Returns:
        tuple[FontEntry, FontCatalog] | None: The face and its catalog, or None when no catalog
            holds the id.
    """
    for catalog in catalogs:
        entry = catalog.entry(font_id=font_id)
        if entry is not None:
            return entry, catalog
    return None


def _unknown_font_message(*, font_id: str) -> str:
    """Return the ``UnknownFontError`` message for an id no catalog holds.

    Returns:
        str: The message, naming the id.
    """
    return f'unknown font id {font_id!r}: no catalog holds it'


def font_credits(
    *, font_ids: Iterable[str], catalogs: Sequence[FontCatalog]
) -> tuple[FontCredit, ...]:
    """Collect the credit text of the faces asked for.

    Args:
        font_ids: The faces to credit, in the order wanted.
        catalogs: The catalogs to look each id up in; the first one holding it answers.

    Returns:
        tuple[FontCredit, ...]: One credit per face that has an artifact shown to players, in
            the order asked; a face with none is left out.

    Raises:
        UnknownFontError: If an id is in none of the catalogs.
    """
    cache_root = font_cache_root()
    found: list[FontCredit] = []
    for font_id in font_ids:
        located = _catalog_entry(font_id=font_id, catalogs=catalogs)
        if located is None:
            raise UnknownFontError(_unknown_font_message(font_id=font_id))
        entry, catalog = located
        texts = [
            text
            for artifact in entry.required_artifacts
            if artifact.shown_to_players
            and (
                text := _artifact_text(
                    entry=entry, artifact=artifact, catalog=catalog, cache_root=cache_root
                )
            )
            is not None
        ]
        if texts:
            found.append(
                FontCredit(
                    font_id=entry.id,
                    family=entry.family,
                    text='\n\n'.join(texts),
                    license=entry.license.spdx,
                )
            )
    return tuple(found)


def _artifact_text(
    *, entry: FontEntry, artifact: LicenseArtifact, catalog: FontCatalog, cache_root: Path | None
) -> str | None:
    """Read one artifact's text when it is present and verified.

    The text is the bytes that were verified, read once (``verify_artifact``): a file replaced
    after the check can neither change the text nor fail a second read. They are read as text
    mode reads a file (every line end becomes a newline: upstream license files keep CRLF,
    pinned byte for byte). A byte that is not UTF-8 is shown as U+FFFD, so a pinned notice in
    another encoding is still shown, never hidden and never a crash in the player's prompt.

    Returns:
        str | None: The text, or None when the artifact is absent or fails its pin.
    """
    path = artifact_path(
        entry=entry, artifact=artifact, directory=catalog.directory, root=cache_root
    )
    content, _problem = verify_artifact(entry=entry, artifact=artifact, path=path)
    if content is None:
        return None
    with io.TextIOWrapper(io.BytesIO(content), encoding='utf-8', errors='replace') as text:
        return text.read()
