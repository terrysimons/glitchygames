"""The font catalog: what fonts exist, their licenses, and where each file comes from.

A catalog is a TOML file holding an array of ``[[font]]`` tables, each with a nested
``[font.license]`` table and ``[[font.files]]`` tables, each of which lists its
``[[font.files.sources]]``. Files marked ``bundled`` live beside the catalog; others are
downloaded by later sub-plans. The engine's own catalog is ``catalog.toml`` in this package.
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Annotated, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ENGINE_CATALOG_PATH: Final[Path] = Path(__file__).parent / 'catalog.toml'

FontKind = Literal['readable', 'pixel', 'display', 'monospace']


class BundledSource(BaseModel):
    """A file shipped in the repository.

    Attributes:
        kind: Always ``'bundled'``.
        path: The file's path relative to the catalog's folder.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    kind: Literal['bundled']
    path: str


class FontsourceSource(BaseModel):
    """A file downloaded from the Fontsource distribution.

    Attributes:
        kind: Always ``'fontsource'``.
        font_id: The Fontsource package id.
        version: The package version.
        subset: The character subset, such as ``'latin'``.
        weight: The numeric CSS weight.
        style: ``'normal'`` or ``'italic'``.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    kind: Literal['fontsource']
    font_id: str
    version: str
    subset: str
    weight: int
    style: Literal['normal', 'italic']


class GithubSource(BaseModel):
    """A file downloaded from a GitHub release.

    Attributes:
        kind: Always ``'github'``.
        repository: The ``owner/name`` repository.
        tag: The release tag.
        asset: The release asset's file name.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    kind: Literal['github']
    repository: str
    tag: str
    asset: str


FontSource = Annotated[
    BundledSource | FontsourceSource | GithubSource,
    Field(discriminator='kind'),
]


class FontFile(BaseModel):
    """One font file and every place it can be obtained.

    Attributes:
        format: The file format.
        sha256: The file's SHA-256, 64 lowercase hex characters.
        bytes: The file's size in bytes.
        sources: Where to get the file; at least one.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    format: Literal['ttf', 'otf', 'woff', 'woff2']
    sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    bytes: int
    sources: tuple[FontSource, ...] = Field(min_length=1)


class FontLicense(BaseModel):
    """A font's license.

    Attributes:
        spdx: The SPDX license identifier.
        text: A path relative to the catalog's folder, or a URL for a license stated on a page.
        reserved_font_name: The OFL Reserved Font Name, if any.
        review: The owner's review note for a restricted license, if any.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    spdx: str
    text: str
    reserved_font_name: str | None = None
    review: str | None = None


class FontEntry(BaseModel):
    """One face of a font family.

    Attributes:
        id: Lowercase letters, digits and hyphens.
        family: The family name.
        weight: The numeric CSS weight (400 regular, 700 bold).
        italic: Whether the face is italic.
        kinds: What the face is good for.
        grid: The pixel grid size, only for pixel faces.
        scripts: ISO 15924 codes of the scripts the face covers.
        license: The face's license.
        files: The face's files.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    id: str = Field(pattern=r'^[a-z0-9-]+$')
    family: str
    weight: int
    italic: bool
    kinds: frozenset[FontKind]
    grid: int | None = None
    scripts: frozenset[str]
    license: FontLicense
    files: tuple[FontFile, ...]

    @model_validator(mode='after')
    def _grid_only_for_pixel_faces(self) -> FontEntry:
        """Reject a grid on a face that is not a pixel face.

        Returns:
            FontEntry: This entry.

        Raises:
            ValueError: If a grid is given and ``pixel`` is not among the kinds.
        """
        if self.grid is not None and 'pixel' not in self.kinds:
            message = f'font {self.id!r} has a grid but is not a pixel face'
            raise ValueError(message)
        return self


class FontCatalog(BaseModel):
    """A loaded catalog.

    Attributes:
        directory: The catalog's folder, which bundled paths and license texts are relative to.
        fonts: Every entry.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    directory: Path
    fonts: tuple[FontEntry, ...]

    def entry(self, *, font_id: str) -> FontEntry | None:
        """Find an entry by id, ignoring case.

        Args:
            font_id: The id to look up.

        Returns:
            FontEntry | None: The entry, or None if the catalog has no such id.
        """
        wanted = font_id.lower()
        return next((entry for entry in self.fonts if entry.id == wanted), None)

    def bundled_path(self, *, file: FontFile) -> Path | None:
        """Find where a file is bundled in the repository.

        Args:
            file: The file to locate.

        Returns:
            Path | None: The bundled file's path, or None if the file has no bundled source.
        """
        for source in file.sources:
            if isinstance(source, BundledSource):
                return self.directory / source.path
        return None


def load_catalog(*, path: Path) -> FontCatalog:
    """Load and validate a catalog TOML file.

    Args:
        path: The catalog file.

    Returns:
        FontCatalog: The catalog, with its folder set to the file's folder.

    Raises:
        ValueError: If two entries share an id.
    """
    document = tomllib.loads(path.read_text(encoding='utf-8'))
    catalog = FontCatalog.model_validate({
        'directory': path.parent,
        'fonts': document.get('font', []),
    })
    seen: set[str] = set()
    for entry in catalog.fonts:
        if entry.id in seen:
            message = f'duplicate font id {entry.id!r} in {path}'
            raise ValueError(message)
        seen.add(entry.id)
    return catalog


def engine_catalog() -> FontCatalog:
    """Load the engine's own catalog.

    Returns:
        FontCatalog: The catalog read from ``ENGINE_CATALOG_PATH``.
    """
    return load_catalog(path=ENGINE_CATALOG_PATH)
