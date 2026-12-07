"""The credits a font license requires players to see.

An artifact recorded with ``shown_to_players`` (an attribution line, say) is the license's own
visible-credit requirement. ``font_credits`` reaches the credit text of the faces asked for, and
only those, so the wrapper's credits or about screen (recorded in ``plans/future-work.md``) and
the ``font-credits`` tool can show it. A face with no such artifact has no credit. Committed
artifacts are read from the folder of the catalog that holds the face, fetched ones from the font
cache; an artifact that is absent or fails its pin yields no text (the face is then unavailable,
so it is never drawn and needs no credit).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict

from glitchygames.fonts.font_cache import font_cache_root
from glitchygames.fonts.font_licenses import artifact_path, artifact_problem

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
        for catalog in catalogs:
            entry = catalog.entry(font_id=font_id)
            if entry is not None:
                break
        else:
            message = f'unknown font id {font_id!r}: no catalog holds it'
            raise UnknownFontError(message)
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

    Returns:
        str | None: The text, or None when the artifact is absent or fails its pin.
    """
    path = artifact_path(
        entry=entry, artifact=artifact, directory=catalog.directory, root=cache_root
    )
    if path is None or artifact_problem(entry=entry, artifact=artifact, path=path) is not None:
        return None
    return path.read_text(encoding='utf-8')
