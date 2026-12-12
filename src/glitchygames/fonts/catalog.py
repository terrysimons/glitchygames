"""The font catalog: what fonts exist, their licenses, and where each file comes from.

A catalog is a TOML file holding an array of ``[[font]]`` tables, each with a nested
``[font.license]`` table and ``[[font.files]]`` tables, each of which lists its
``[[font.files.sources]]``. Files marked ``bundled`` live beside the catalog; others are
downloaded on first use (glitchygames/fonts/fetch.py) into the font cache. The engine's own
catalog is ``catalog.toml`` in this package.

Source kinds:

- ``bundled``: a file beside the catalog (``path``).
- ``fontsource``: the versioned jsDelivr URL
  ``https://cdn.jsdelivr.net/fontsource/fonts/{font_id}@{version}/{subset}-{weight}-{style}.{ext}``,
  the extension being the file's format.
- ``github``: a release asset that is the font file itself,
  ``https://github.com/{repository}/releases/download/{tag}/{asset}``.
- ``github-zip``: a release asset that is an archive; ``member`` names the font inside it,
  ``asset_sha256`` and ``asset_bytes`` describe the archive (the file's own ``sha256`` and
  ``bytes`` describe the extracted member). Downloaded from the same URL form as ``github``.
- ``url``: a plain https URL that is the font file itself (``url``), for a file no release
  carries: the engine's core faces without a release name a file of the family's repository at
  a commit (``raw.githubusercontent.com/<owner>/<name>/<commit>/<path>``), so the URL never
  changes what it serves. Verified by hash and size like every source.

``download_url`` gives a remote source's URL and ``download_bytes`` the number of bytes a download
of that source transfers (the archive's size for a zip, else the file's).

Every entry has a ``designer`` and a ``description`` (one line of plain text each, shown in the
download prompt), written by ``scripts/font_catalog.py``; the copyright holder shown beside the
designer is read from the family's pinned ``copyright`` artifact.

``FontEntry.fetch_only`` marks a face whose license forbids our redistributing it: it is
downloaded only on the player's machine, after consent. Such an entry may not have a ``bundled``
source; loading a catalog that gives it one is refused.
"""

from __future__ import annotations

import tomllib
import unicodedata
from pathlib import Path, PurePosixPath
from typing import Annotated, Final, Literal
from urllib.parse import urlsplit

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

ENGINE_CATALOG_PATH: Final[Path] = Path(__file__).parent / 'catalog.toml'

HTTPS_PREFIX: Final[str] = 'https://'

# The engine's core faces (the owner, 2026-12-06, decision 12): every face of its twelve core
# families, 15 in all (Noto Sans, Atkinson Hyperlegible Next and JetBrains Mono each have a bold).
# What a font cache fill makes ready beside a game's declared fonts, and what a game's cache
# clear never removes (glitchygames/replay/tools/font_cache_tools.py). Named here, not derived
# from the catalog's entries: being core is the owner's decision about the engine, not something
# a face's files say, and since Task 16 they ship no file (they download on demand like any
# face), so a set read off bundled sources would be empty. A face added to or
# taken from the core changes this tuple, and tests/fonts/test_font_catalog.py checks every id
# is an engine entry, the twelve families, and that the fallback chain's faces are among them.
CORE_FACE_IDS: Final[tuple[str, ...]] = (
    'noto-sans-regular',
    'noto-sans-bold',
    'atkinson-hyperlegible-next-regular',
    'atkinson-hyperlegible-next-bold',
    'lexend-regular',
    'jetbrains-mono-regular',
    'jetbrains-mono-bold',
    'noto-sans-mono-regular',
    'press-start-2p-regular',
    'monogram-regular',
    'pixelify-sans-regular',
    'silkscreen-regular',
    'bungee-regular',
    'russo-one-regular',
    'orbitron-regular',
)
CORE_FAMILY_COUNT: Final[int] = 12

FontKind = Literal['readable', 'pixel', 'display', 'monospace']
FontFormat = Literal['ttf', 'otf', 'woff', 'woff2']

# The first four bytes of each kind of font file FreeType opens: an sfnt's version (TrueType
# 0x00010000 or Apple's 'true', CFF OpenType 'OTTO'), a collection's 'ttcf' (the OpenType spec,
# https://learn.microsoft.com/typography/opentype/spec/otff), and WOFF's and WOFF2's
# signatures (https://www.w3.org/TR/WOFF/, https://www.w3.org/TR/WOFF2/)
FONT_FILE_SIGNATURES: Final[frozenset[bytes]] = frozenset({
    b'\x00\x01\x00\x00',
    b'true',
    b'OTTO',
    b'ttcf',
    b'wOFF',
    b'wOF2',
})
FONT_FILE_SIGNATURE_BYTES: Final[int] = 4


class NotAFontFileError(ValueError):
    """A file given as a font starts with no font format's signature."""


def require_font_file(*, path: Path) -> None:
    """Refuse a file that is no font before FreeType or SDL_ttf opens it.

    Their failure path for a file that is no font crashed a process natively on Windows (#346),
    so a file from an unverified source (a tool's argument) is checked first, by its signature.

    Args:
        path: The file.

    Raises:
        NotAFontFileError: If its first bytes are no font format's signature
            (``FONT_FILE_SIGNATURES``).
    """
    with path.open('rb') as font_file:
        start = font_file.read(FONT_FILE_SIGNATURE_BYTES)
    if start not in FONT_FILE_SIGNATURES:
        message = (
            f'{path} is not a font file: it starts with {start!r}, no TrueType, OpenType, '
            'collection, WOFF or WOFF2 signature'
        )
        raise NotAFontFileError(message)


# A face's id: also its folder's name in the font cache (font_cache rule 1)
FONT_ID_PATTERN: Final[str] = r'^[a-z0-9-]+$'
ArtifactKind = Literal['license-text', 'copyright', 'attribution', 'notice', 'authors', 'fontlog']
# Unicode's "Other" categories: control characters (a line break, a tab), format characters,
# surrogates, private use and unassigned code points; none belongs in one line of plain text
CONTROL_CATEGORY_PREFIX: Final[str] = 'C'


def one_line_of_text(value: str) -> str:
    """Check that a value is one line of plain text: not blank, no control character.

    Args:
        value: The text, such as an entry's designer or description.

    Returns:
        str: The value, unchanged.

    Raises:
        ValueError: If the value is blank or holds a line break or another control character.
    """
    if not value.strip():
        message = 'must not be blank'
        raise ValueError(message)
    if any(
        unicodedata.category(character).startswith(CONTROL_CATEGORY_PREFIX) for character in value
    ):
        message = (
            f'must be one line of plain text, with no line break or control character: {value!r}'
        )
        raise ValueError(message)
    return value


OneLineOfText = Annotated[str, AfterValidator(one_line_of_text)]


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


class GithubZipSource(BaseModel):
    """A font file inside a zip archive attached to a GitHub release.

    Attributes:
        kind: Always ``'github-zip'``.
        repository: The ``owner/name`` repository.
        tag: The release tag.
        asset: The archive's file name.
        member: The font file's path inside the archive.
        asset_sha256: The archive's SHA-256, 64 lowercase hex characters.
        asset_bytes: The archive's size in bytes.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    kind: Literal['github-zip']
    repository: str
    tag: str
    asset: str
    member: str
    asset_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    asset_bytes: int


class UrlSource(BaseModel):
    """A font file downloaded from a plain https URL (a file of a repository at a commit).

    Attributes:
        kind: Always ``'url'``.
        url: The https URL the file is downloaded from, with a host and a path.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    kind: Literal['url']
    url: str

    @model_validator(mode='after')
    def _url_is_https(self) -> UrlSource:
        """Reject a URL that is not https with a host and a path, or carries anything more.

        Parsed by ``urllib.parse.urlsplit``. A pinned file's URL is a host and a path only: user
        info would put a secret in the catalog (and in every log line naming the URL), and a
        query or fragment is something a server may vary. White space anywhere is refused (a
        URL percent-encodes it, as Orbitron's ``%5Bwght%5D`` is).

        Returns:
            UrlSource: The source, unchanged.

        Raises:
            ValueError: If the URL is not an https URL with a host and a path, or has user info,
                a query or a fragment.
        """
        parts = urlsplit(self.url)
        if (
            parts.scheme != 'https'
            or not parts.hostname
            or not parts.path.strip('/')
            or any(character.isspace() for character in self.url)
        ):
            message = f'url source {self.url!r} is not an https URL with a host and a path'
            raise ValueError(message)
        for part, present in (
            ('user info', '@' in parts.netloc),
            ('a query', '?' in self.url),
            ('a fragment', '#' in self.url),
        ):
            if present:
                message = f'url source {self.url!r} has {part}: give the host and path only'
                raise ValueError(message)
        return self


FontSource = Annotated[
    BundledSource | FontsourceSource | GithubSource | GithubZipSource | UrlSource,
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

    format: FontFormat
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


class LicenseArtifact(BaseModel):
    """One thing a license requires beyond the font file, pinned by hash.

    Attributes:
        kind: What the artifact is: the license text, a copyright notice, an attribution line,
            a NOTICE file, an AUTHORS file or a FONTLOG file.
        origin: A path relative to the catalog's folder (committed, checked offline) or an
            ``https`` URL (fetched into the font cache).
        sha256: The artifact's SHA-256, 64 lowercase hex characters.
        bytes: The artifact's size in bytes; an artifact is never empty.
        shown_to_players: Whether the license requires the credit to be visible to players.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    kind: ArtifactKind
    origin: str
    sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    bytes: int = Field(gt=0)
    shown_to_players: bool = False

    @model_validator(mode='after')
    def _origin_is_a_url_or_a_safe_relative_path(self) -> LicenseArtifact:
        """Reject an origin that is neither an https URL nor a path inside the catalog folder.

        Returns:
            LicenseArtifact: This artifact.

        Raises:
            ValueError: If the origin is another URL scheme, absolute, or climbs out with ``..``.
        """
        if self.is_fetched:
            return self
        path = PurePosixPath(self.origin)
        if '://' in self.origin or path.is_absolute() or '..' in path.parts:
            message = f'artifact origin {self.origin!r} is not an https URL or a relative path'
            raise ValueError(message)
        return self

    @property
    def is_fetched(self) -> bool:
        """Whether the artifact is fetched (an https URL) rather than committed.

        Returns:
            bool: True for a URL origin.
        """
        return self.origin.startswith(HTTPS_PREFIX)


class FontEntry(BaseModel):
    """One face of a font family.

    Attributes:
        id: Lowercase letters, digits and hyphens.
        family: The family name.
        designer: The people who designed the face: its designer record (name ID 9), else the
            people its README names; never its copyright holder. One line of plain text. The
            copyright line lives in the family's pinned ``copyright`` artifact (every engine
            family has one), from which players are shown the holder beside the designer, so
            it is never copied into the catalog (decision 16, the owner, 2026-12-07).
        description: What the face looks like and suits, for a player deciding whether to
            download it (decision 16); one line of plain text.
        weight: The numeric CSS weight (400 regular, 700 bold).
        italic: Whether the face is italic.
        kinds: What the face is good for.
        grid: The pixel grid size, only for pixel faces.
        scripts: ISO 15924 codes of the scripts the face covers.
        license: The face's license.
        files: The face's files.
        fetch_only: Whether the face may only be downloaded on the player's machine, never
            bundled (its license forbids our redistributing it).
        required_artifacts: What the license requires beyond the file (its text, copyright
            notice, attribution, ...); the license check demands the kinds its SPDX id needs.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    id: str = Field(pattern=FONT_ID_PATTERN)
    family: str
    designer: OneLineOfText
    description: OneLineOfText
    weight: int
    italic: bool
    kinds: frozenset[FontKind]
    grid: int | None = None
    scripts: frozenset[str]
    license: FontLicense
    files: tuple[FontFile, ...]
    fetch_only: bool = False
    required_artifacts: tuple[LicenseArtifact, ...] = ()

    @model_validator(mode='after')
    def _fetch_only_has_no_bundled_source(self) -> FontEntry:
        """Reject a fetch-only face that has a bundled source.

        Returns:
            FontEntry: This entry.

        Raises:
            ValueError: If the entry is fetch-only and any of its files has a bundled source.
        """
        if self.fetch_only and any(
            isinstance(source, BundledSource) for file in self.files for source in file.sources
        ):
            message = f'font {self.id!r} is fetch_only but has a bundled source'
            raise ValueError(message)
        return self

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


def download_url(*, source: FontSource, file_format: str) -> str:
    """Give the URL a remote source is downloaded from.

    Args:
        source: A fontsource, github, github-zip or url source.
        file_format: The file's format, used as the Fontsource file extension.

    Returns:
        str: The https URL.

    Raises:
        ValueError: If the source is bundled, which has nothing to download.
    """
    if source.kind == 'bundled':
        message = f'a bundled source ({source.path!r}) has no download URL'
        raise ValueError(message)
    if source.kind == 'url':
        return source.url
    if source.kind == 'fontsource':
        return (
            f'https://cdn.jsdelivr.net/fontsource/fonts/{source.font_id}@{source.version}/'
            f'{source.subset}-{source.weight}-{source.style}.{file_format}'
        )
    return f'https://github.com/{source.repository}/releases/download/{source.tag}/{source.asset}'


def download_bytes(*, source: FontSource, file: FontFile) -> int:
    """Count the bytes downloading a source transfers.

    Args:
        source: The source to download.
        file: The file the source provides.

    Returns:
        int: The archive's size for a zip source, else the file's size.
    """
    if isinstance(source, GithubZipSource):
        return source.asset_bytes
    return file.bytes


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
