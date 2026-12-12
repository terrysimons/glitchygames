"""What a font download gives back: verified bytes, or every source's reason for none.

Kept apart from ``fetch`` so that a module naming these results (the font loader, on every
game's start path, the browser's included) imports no download client: httpx2 is not in the
browser bundle, and ``fetch`` imports it at its top. ``fetch`` makes these; nothing here
downloads, reads or writes anything.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from glitchygames.fonts.catalog import FontFile, LicenseArtifact


class FetchedFile(BaseModel):
    """A downloaded file or artifact whose bytes matched their pin.

    Attributes:
        content: The verified bytes.
        source_index: The index, in the file's ``sources``, of the source that gave them (0 for
            an artifact, whose only source is its origin).
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    content: bytes
    source_index: int


class FetchFailure(BaseModel):
    """A file or artifact no source could give.

    Attributes:
        font_id: The face the file or artifact belongs to.
        file: The catalog file or license artifact.
        reasons: One reason per source tried, in order, each naming its URL.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    font_id: str
    file: FontFile | LicenseArtifact
    reasons: tuple[str, ...]
