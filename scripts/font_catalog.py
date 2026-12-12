r"""Add fonts to the engine's font catalog, computing each file's hash, size and scripts.

The catalog (``src/glitchygames/fonts/catalog.toml``) is written only through this tool, with
tomlkit so the file's comments survive. The tool measures the font file itself (SHA-256, byte
count, covered scripts), validates the new entry through the catalog models, refuses an id that
already exists, and re-loads the catalog after writing to prove it still parses.

``add`` measures a local file (``--font-path``) or, with ``--fetch``, downloads the file from
every remote source given (through ``glitchygames.fonts.fetch``, into a new empty temporary
folder), refuses sources that disagree, and measures the download; a ``--github-zip`` source's
``asset_sha256`` and ``asset_bytes`` are measured from its archive. A ``--url`` source is a
plain https URL that is the font file itself: for a face no release carries, a file of the
family's repository at a commit (``raw.githubusercontent.com/<owner>/<name>/<commit>/<path>``),
so the URL never changes what it serves. A remote-only entry needs no ``--bundled`` source.

``add`` derives the license artifacts (decision 9) and refuses an entry that lacks one its
license requires (``LICENSE_REQUIREMENTS``), naming it:

- ``--artifact KIND=URL`` (with ``--fetch``) downloads that artifact;
- ``--license-text PATH`` names a license text already beside the catalog;
- with ``--fetch``, the font's repository is searched for what is still missing (the license
  text, NOTICE, AUTHORS and FONTLOG files): a Fontsource source's npm package on jsDelivr, a
  GitHub source's repository at its tag, a ``--url`` repository file's own folder at its commit
  (``raw.githubusercontent.com``; never that repository's root, whose files may be another
  project's);
- the copyright notice is the license text when its copyright line names a Reserved Font
  Name (the name-table line may drop that sentence, as Lexend's does: the owner, 2026-12-08),
  else the font's own name-table copyright line (written as ``COPYRIGHT.txt``), else the license
  text when it carries a copyright line.

Every downloaded artifact is pinned and committed under ``licenses/<family-slug>/`` beside the
catalog; an artifact file already there with other bytes is refused, never overwritten.
``--shown-to-players`` marks the credit artifacts (copyright, attribution) as shown to players.

``--replace`` re-derives an entry the catalog already has (same id) and writes it in that entry's
place, every other entry and comment kept; an artifact file only the replaced entry pinned is
removed. Without it an existing id is refused, and with it a missing one is.

``designer`` and ``description`` (decision 16): the designer is the people the font's own
designer record names (name ID 9), never the copyright holder; a font without one needs
``--designer`` (the people its README names), which also overrides the record. The description
is ``--description``, one line of plain text written for a player deciding whether to download
the face. ``describe`` sets both on existing
entries from a TOML file (``[faces.<id>]`` tables with ``description`` and, optionally,
``designer``).

``refresh-scripts`` sets existing entries' ``scripts`` to what their bundled files cover now
(after ``SCRIPT_CHARACTERS`` gains a script, a face that has it must declare it).

Usage:
    uv run python -m scripts.font_catalog add --id ID --family NAME --description TEXT \\
        --kind readable --spdx OFL-1.1 (--font-path FILE | --fetch) [--weight 400] \\
        [--bundled PATH] [--fontsource ID:VERSION:SUBSET:WEIGHT:STYLE] \\
        [--github REPOSITORY:TAG:ASSET] [--github-zip REPOSITORY:TAG:ASSET:MEMBER] [--url URL] \\
        [--format ttf] [--license-text PATH] [--artifact KIND=URL] [--shown-to-players] \\
        [--designer NAME] [--reserved-font-name NAME] [--review TEXT] [--replace]
    uv run python -m scripts.font_catalog describe --descriptions FILE [--catalog PATH]
    uv run python -m scripts.font_catalog refresh-scripts [--catalog PATH] [--id ID]
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import io
import re
import struct
import sys
import tempfile
import tomllib
import zipfile
from collections.abc import Mapping, Sequence
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import TYPE_CHECKING, Final, get_args

import pygame
import tomlkit
from pydantic import BaseModel, ConfigDict
from tomlkit.items import AoT, Table

from glitchygames.exit_codes import ExitCode
from glitchygames.fonts.catalog import (
    HTTPS_PREFIX,
    ArtifactKind,
    BundledSource,
    FontCatalog,
    FontEntry,
    FontFormat,
    FontKind,
    FontSource,
    FontsourceSource,
    GithubSource,
    GithubZipSource,
    LicenseArtifact,
    OneLineOfText,
    UrlSource,
    download_url,
    load_catalog,
)
from glitchygames.fonts.credits import copyright_line
from glitchygames.fonts.downloads import FontDownloadsDisabledError
from glitchygames.fonts.fetch import (
    UNREADABLE_ZIP_ERRORS,
    FontClient,
    UnpinnedDownloadError,
    fetch_unpinned,
    font_client,
)
from glitchygames.fonts.font_licenses import (
    COPYRIGHT_LINE,
    LICENSE_REQUIREMENTS,
    MINIMUM_REQUIREMENT,
    RESERVED_FONT_NAME_SENTENCE,
)
from glitchygames.fonts.scripts import covered_scripts

if TYPE_CHECKING:
    import httpx2

FONTSOURCE_FIELD_COUNT = 5
GITHUB_FIELD_COUNT = 3
GITHUB_ZIP_FIELD_COUNT = 4
# Where downloaded license artifacts are committed, relative to the catalog's folder
LICENSES_FOLDER: Final[str] = 'licenses'
# The checkout's engine catalog, every subcommand's default --catalog: a repository tool edits the
# repository. The engine's ENGINE_CATALOG_PATH is the installed copy, in site-packages when the
# environment installed the engine non-editable (nox's), where an edit would be lost.
PROJECT_ROOT: Final[Path] = Path(__file__).resolve().parents[1]
CHECKOUT_ENGINE_CATALOG_PATH: Final[Path] = (
    PROJECT_ROOT / 'src' / 'glitchygames' / 'fonts' / 'catalog.toml'
)
# A repository file's URL (owner, name, commit, then the file's path), whose folder is searched
GITHUB_RAW_PREFIX: Final[str] = 'https://raw.githubusercontent.com/'
# The file the font's own name-table copyright line is written to
COPYRIGHT_FILE_NAME: Final[str] = 'COPYRIGHT.txt'
# The most bytes a measured download (a font file or a release archive) may hold, and an
# artifact (a license text, a FONTLOG); the size limit stands in for the pin no download has yet
MAXIMUM_FONT_DOWNLOAD_BYTES: Final[int] = 256 * 1024 * 1024
MAXIMUM_ARTIFACT_BYTES: Final[int] = 4 * 1024 * 1024
# The file names a font's repository keeps each artifact under, tried in this order
REPOSITORY_FILE_NAMES: Final[Mapping[ArtifactKind, tuple[str, ...]]] = MappingProxyType({
    'license-text': ('OFL.txt', 'LICENSE', 'LICENSE.txt', 'LICENSE.md'),
    'notice': ('NOTICE', 'NOTICE.txt'),
    'authors': ('AUTHORS', 'AUTHORS.txt'),
    'fontlog': ('FONTLOG.txt', 'FONTLOG'),
})
# The artifacts that are a credit, which --shown-to-players makes visible to players
CREDIT_KINDS: Final[frozenset[ArtifactKind]] = frozenset({'copyright', 'attribution'})
ARTIFACT_KIND_ORDER: Final[tuple[ArtifactKind, ...]] = get_args(ArtifactKind)
# A file's format when a fetch names none and no release asset says
DEFAULT_FETCH_FORMAT: Final[FontFormat] = 'ttf'

# The OpenType ``name`` table (https://learn.microsoft.com/typography/opentype/spec/name): the
# sfnt versions of TrueType and CFF fonts, the table directory's layout, name ID 0 (the copyright
# notice) and name ID 9 (the designer). A WOFF, WOFF2 or collection file has another header and
# gives neither.
SFNT_VERSIONS: Final[frozenset[int]] = frozenset({0x00010000, 0x4F54544F, 0x74727565})
SFNT_HEADER = struct.Struct('>IH')
SFNT_HEADER_BYTES: Final[int] = 12
TABLE_RECORD = struct.Struct('>4sIII')
NAME_TABLE_TAG: Final[bytes] = b'name'
NAME_TABLE_HEADER = struct.Struct('>HHH')
NAME_RECORD = struct.Struct('>6H')
COPYRIGHT_NAME_ID: Final[int] = 0
DESIGNER_NAME_ID: Final[int] = 9
UNICODE_PLATFORM: Final[int] = 0
MACINTOSH_PLATFORM: Final[int] = 1
MACINTOSH_ROMAN_ENCODING: Final[int] = 0
WINDOWS_PLATFORM: Final[int] = 3
WINDOWS_UNICODE_ENCODINGS: Final[frozenset[int]] = frozenset({1, 10})
WINDOWS_ENGLISH_UNITED_STATES: Final[int] = 0x409

_SPACES = re.compile(r'\s+')
_NOT_A_SLUG_CHARACTER = re.compile(r'[^a-z0-9]+')


class GithubZipRequest(BaseModel):
    """A ``--github-zip`` value, before its archive is measured into a ``GithubZipSource``.

    Attributes:
        repository: The ``owner/name`` repository.
        tag: The release tag.
        asset: The archive's file name.
        member: The font file's path inside the archive.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    repository: str
    tag: str
    asset: str
    member: str


class ArtifactRequest(BaseModel):
    """A ``--artifact KIND=URL`` value: an artifact to download and commit.

    Attributes:
        kind: The artifact's kind.
        url: The https URL it is downloaded from.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    kind: ArtifactKind
    url: str


type SourceRequest = FontSource | GithubZipRequest


def _entry_document(*, entry: FontEntry) -> str:
    """Render an entry as the catalog's ``[[font]]`` TOML text.

    Args:
        entry: The validated entry.

    Returns:
        str: The TOML text, keys in the catalog's layout order.
    """
    license_fields: dict[str, str] = {'spdx': entry.license.spdx, 'text': entry.license.text}
    if entry.license.reserved_font_name is not None:
        license_fields['reserved_font_name'] = entry.license.reserved_font_name
    if entry.license.review is not None:
        license_fields['review'] = entry.license.review
    font: dict[str, object] = {
        'id': entry.id,
        'family': entry.family,
        'designer': entry.designer,
        'description': entry.description,
        'weight': entry.weight,
        'italic': entry.italic,
        'kinds': sorted(entry.kinds),
    }
    if entry.grid is not None:
        font['grid'] = entry.grid
    font['scripts'] = sorted(entry.scripts)

    # tomlkit emits a dict's sub-tables after its arrays of tables, so each table is dumped on
    # its own under a header written here, which keeps the catalog's layout (license first).
    parts = ['[[font]]\n', tomlkit.dumps(font), '\n[font.license]\n', tomlkit.dumps(license_fields)]
    for artifact in entry.required_artifacts:
        parts.extend(['\n[[font.required_artifacts]]\n', tomlkit.dumps(artifact.model_dump())])
    for file in entry.files:
        file_fields = {'format': file.format, 'sha256': file.sha256, 'bytes': file.bytes}
        parts.extend(['\n[[font.files]]\n', tomlkit.dumps(file_fields)])
        for source in file.sources:
            parts.extend(['\n[[font.files.sources]]\n', tomlkit.dumps(source.model_dump())])
    return ''.join(parts)


class NewFontEntry(BaseModel):
    """What a person supplies for a new catalog entry; the tool measures the rest.

    Attributes:
        font_id: The new entry's id.
        family: The family name.
        designer: Who made the face (decision 16), one line of plain text.
        description: What the face looks like and suits, for a player deciding whether to
            download it (decision 16), one line of plain text.
        weight: The numeric CSS weight.
        italic: Whether the face is italic.
        kinds: What the face is good for.
        grid: The pixel grid size, for pixel faces.
        spdx: The SPDX license identifier.
        license_text: A path relative to the catalog folder, or a URL.
        reserved_font_name: The OFL Reserved Font Name, if any.
        review: The owner's review note for a restricted license, if any (the license rule:
            a restricted license is flagged for the owner, and the decision is recorded here).
        sources: Where the file can be obtained, in order.
        required_artifacts: The license artifacts to record, written under
            ``[[font.required_artifacts]]``; every kind the license requires must be among them.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    font_id: str
    family: str
    designer: str
    description: str
    weight: int
    italic: bool
    kinds: Sequence[str]
    grid: int | None
    spdx: str
    license_text: str
    reserved_font_name: str | None
    review: str | None
    sources: Sequence[FontSource]
    required_artifacts: Sequence[LicenseArtifact] = ()


def _replace_validated(*, catalog_path: Path, text: str) -> None:
    """Write a candidate catalog beside the catalog, load it, then move it over the catalog.

    A candidate that fails validation never reaches the catalog: the temporary file is removed
    whatever happens.

    Args:
        catalog_path: The catalog TOML file.
        text: The candidate catalog's text.
    """
    candidate_path = catalog_path.with_name(f'{catalog_path.name}.candidate')
    candidate_path.write_text(text, encoding='utf-8')
    try:
        load_catalog(path=candidate_path)
        candidate_path.replace(catalog_path)
    finally:
        candidate_path.unlink(missing_ok=True)


def _missing_required_kinds(*, entry: FontEntry) -> list[ArtifactKind]:
    """List the artifact kinds an entry's license requires that it does not record.

    Returns:
        list[ArtifactKind]: The missing kinds, in the license's order.
    """
    recorded = {artifact.kind for artifact in entry.required_artifacts}
    required = LICENSE_REQUIREMENTS.get(entry.license.spdx, MINIMUM_REQUIREMENT)
    return [kind for kind in required if kind not in recorded]


def _new_artifact_files(
    *, catalog_directory: Path, artifact_files: Mapping[str, bytes]
) -> dict[Path, bytes]:
    """Find which artifact files must be written, refusing one already there with other bytes.

    Args:
        catalog_directory: The catalog's folder, which the files' origins are relative to.
        artifact_files: Each artifact's origin and bytes.

    Returns:
        dict[Path, bytes]: The files not yet on disk, by path.

    Raises:
        ValueError: If a file is already there with other bytes (it is never overwritten).
    """
    new_files: dict[Path, bytes] = {}
    for origin, content in artifact_files.items():
        path = catalog_directory / origin
        if not path.exists():
            new_files[path] = content
        elif path.read_bytes() != content:
            message = (
                f'{origin} already exists with other bytes: a committed artifact is never '
                'overwritten (another face of the family pinned it; compare them first)'
            )
            raise ValueError(message)
    return new_files


def add_entry(
    *,
    catalog_path: Path,
    font_path: Path,
    new_entry: NewFontEntry,
    artifact_files: Mapping[str, bytes] = MappingProxyType({}),
    replace: bool = False,
) -> FontEntry:
    """Measure a font file and append its entry to a catalog, writing its new artifact files.

    Args:
        catalog_path: The catalog TOML file.
        font_path: The font file to measure.
        new_entry: The entry's id, family, license and sources.
        artifact_files: The bytes of each artifact origin to commit beside the catalog (the
            files a derivation downloaded); written only when the entry is.
        replace: Write the entry in place of the existing one with its id (``--replace``),
            removing the artifact files only that entry pinned, instead of appending it.

    Returns:
        FontEntry: The entry that was written.

    Raises:
        ValueError: If the id already exists (without ``replace``) or does not (with it), the
            license lacks a required artifact, an artifact file is already there with other
            bytes, or the candidate catalog fails validation.
    """
    font_bytes = font_path.read_bytes()
    entry = FontEntry.model_validate({
        'id': new_entry.font_id,
        'family': new_entry.family,
        'designer': new_entry.designer,
        'description': new_entry.description,
        'weight': new_entry.weight,
        'italic': new_entry.italic,
        'kinds': list(new_entry.kinds),
        'grid': new_entry.grid,
        'scripts': sorted(covered_scripts(font_path=font_path)),
        'license': {
            'spdx': new_entry.spdx,
            'text': new_entry.license_text,
            'reserved_font_name': new_entry.reserved_font_name,
            'review': new_entry.review,
        },
        'required_artifacts': [artifact.model_dump() for artifact in new_entry.required_artifacts],
        'files': [
            {
                'format': font_path.suffix.removeprefix('.').lower(),
                'sha256': hashlib.sha256(font_bytes).hexdigest(),
                'bytes': len(font_bytes),
                'sources': [source.model_dump() for source in new_entry.sources],
            },
        ],
    })
    missing = _missing_required_kinds(entry=entry)
    if missing:
        message = (
            f'font {entry.id!r}: license {entry.license.spdx} requires a '
            f'{" and a ".join(missing)} artifact, and none was found; give each with '
            f'--artifact KIND=URL (for example --artifact {missing[0]}=URL)'
        )
        raise ValueError(message)

    existing_text = catalog_path.read_text(encoding='utf-8')
    existing_catalog = load_catalog(path=catalog_path)
    replaced = existing_catalog.entry(font_id=new_entry.font_id)
    if replaced is not None and not replace:
        message = f'font id {new_entry.font_id!r} already exists in {catalog_path}'
        raise ValueError(message)
    if replaced is None and replace:
        message = f'font id {new_entry.font_id!r} is not in {catalog_path}: nothing to replace'
        raise ValueError(message)
    new_files = _new_artifact_files(
        catalog_directory=catalog_path.parent, artifact_files=artifact_files
    )

    # Appending text keeps every existing comment and byte of the file as it was; a replacement
    # swaps the one table through tomlkit, which keeps the rest. The candidate is validated
    # before anything is written; the artifact files are written, then the candidate moved over
    # the catalog, and a failure removes the files this call wrote.
    if replaced is None:
        separator = '' if not existing_text.strip() else '\n'
        candidate_text = (
            existing_text.rstrip('\n') + '\n' + separator + _entry_document(entry=entry)
        )
    else:
        candidate_text = _replaced_entry_text(
            text=existing_text,
            index=[font.id for font in existing_catalog.fonts].index(entry.id),
            entry=entry,
        )
    written: list[Path] = []
    try:
        for path, content in new_files.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
            written.append(path)
        _replace_validated(catalog_path=catalog_path, text=candidate_text)
    except BaseException:
        # Interrupted or refused, the files this call wrote go with the entry they belong to
        for path in written:
            path.unlink(missing_ok=True)
        raise
    if replaced is not None:
        _remove_unpinned_files(catalog_path=catalog_path, replaced=replaced)
    return entry


def _replaced_entry_text(*, text: str, index: int, entry: FontEntry) -> str:
    """Give a catalog's text with its ``[[font]]`` table at ``index`` replaced by ``entry``'s.

    Returns:
        str: The candidate catalog's text.

    Raises:
        TypeError: If the catalog's ``font`` key, or the entry's rendered one, is not an array
            of tables (never for a catalog ``load_catalog`` accepted).
    """
    document = tomlkit.parse(text)
    font_tables = document.item('font')
    # The blank line between two entries belongs to the earlier one's last table: keep it
    is_last = isinstance(font_tables, AoT) and index == len(font_tables.body) - 1
    separator = '' if is_last else '\n'
    new_tables = tomlkit.parse(_entry_document(entry=entry) + separator).item('font')
    if not isinstance(font_tables, AoT) or not isinstance(new_tables, AoT):
        message = 'a catalog without its [[font]] array of tables'
        raise TypeError(message)
    font_tables[index] = new_tables.body[0]
    return tomlkit.dumps(document)


def _remove_unpinned_files(*, catalog_path: Path, replaced: FontEntry) -> None:
    """Remove the files a replaced entry pinned that no entry of the catalog pins now."""
    pinned = {
        origin
        for font in load_catalog(path=catalog_path).fonts
        for origin in (
            font.license.text,
            *(artifact.origin for artifact in font.required_artifacts),
        )
    }
    for origin in {replaced.license.text, *(a.origin for a in replaced.required_artifacts)}:
        if origin not in pinned and not origin.startswith(HTTPS_PREFIX):
            (catalog_path.parent / origin).unlink(missing_ok=True)


def copyright_notice(*, font_bytes: bytes) -> str | None:
    """Read a font's copyright notice, name ID 0 of its OpenType ``name`` table.

    Args:
        font_bytes: A TrueType or OpenType file's bytes.

    Returns:
        str | None: The notice, or None for a file that is not one (WOFF, WOFF2, a collection,
            anything else), has no name table, or has no copyright record.
    """
    return name_record(font_bytes=font_bytes, name_id=COPYRIGHT_NAME_ID)


def designer_record(*, font_bytes: bytes) -> str | None:
    """Name a face's designer from its designer record, name ID 9 (decision 16).

    The record's line breaks and runs of spaces become single spaces, so it is one line.

    Args:
        font_bytes: A TrueType or OpenType file's bytes.

    Returns:
        str | None: The people the record names, or None when the file has no designer record
            (or one with only spaces), or is not a TrueType or OpenType file.
    """
    record = name_record(font_bytes=font_bytes, name_id=DESIGNER_NAME_ID)
    designer = _SPACES.sub(' ', record or '').strip()
    return designer or None


def name_record(*, font_bytes: bytes, name_id: int) -> str | None:
    """Read one record of a font's OpenType ``name`` table.

    The Windows record (UTF-16, US English first, then any language) wins, then the Macintosh
    Roman one, then a Unicode-platform one.

    Args:
        font_bytes: A TrueType or OpenType file's bytes.
        name_id: The record's name ID (``COPYRIGHT_NAME_ID``, ``DESIGNER_NAME_ID``).

    Returns:
        str | None: The record's text, or None for a file that is not one, has no name table, or
            has no record of that ID it can decode.
    """
    try:
        return _name_table_record(font_bytes=font_bytes, name_id=name_id)
    except struct.error, UnicodeDecodeError:
        return None


def _name_table_record(*, font_bytes: bytes, name_id: int) -> str | None:
    """Find the name table and decode one of its records (``name_record``'s reading).

    Returns:
        str | None: The record's text, or None when there is none.
    """
    if len(font_bytes) < SFNT_HEADER_BYTES:
        return None
    version, table_count = SFNT_HEADER.unpack_from(font_bytes, 0)
    if version not in SFNT_VERSIONS:
        return None
    for table_index in range(table_count):
        tag, _checksum, table_offset, _length = TABLE_RECORD.unpack_from(
            font_bytes, SFNT_HEADER_BYTES + TABLE_RECORD.size * table_index
        )
        if tag == NAME_TABLE_TAG:
            return _best_record(font_bytes=font_bytes, table_offset=table_offset, name_id=name_id)
    return None


def _best_record(*, font_bytes: bytes, table_offset: int, name_id: int) -> str | None:
    """Decode the best record of one name ID in a name table.

    Returns:
        str | None: The record's text, or None when the table has no such record it can decode.
    """
    _format, record_count, strings_offset = NAME_TABLE_HEADER.unpack_from(font_bytes, table_offset)
    candidates: dict[int, str] = {}
    for record_index in range(record_count):
        platform, encoding, language, record_name_id, length, offset = NAME_RECORD.unpack_from(
            font_bytes, table_offset + NAME_TABLE_HEADER.size + NAME_RECORD.size * record_index
        )
        if record_name_id != name_id:
            continue
        start = table_offset + strings_offset + offset
        raw = font_bytes[start : start + length]
        if platform == WINDOWS_PLATFORM and encoding in WINDOWS_UNICODE_ENCODINGS:
            rank = 0 if language == WINDOWS_ENGLISH_UNITED_STATES else 1
            candidates.setdefault(rank, raw.decode('utf-16-be'))
        elif platform == MACINTOSH_PLATFORM and encoding == MACINTOSH_ROMAN_ENCODING:
            candidates.setdefault(2, raw.decode('mac_roman'))
        elif platform == UNICODE_PLATFORM:
            candidates.setdefault(3, raw.decode('utf-16-be'))
    return candidates[min(candidates)] if candidates else None


def family_slug(*, family: str) -> str:
    """Name a family's license folder: lowercase letters and digits joined by single hyphens.

    Args:
        family: The family name, such as ``'Noto Sans Hebrew'``.

    Returns:
        str: The slug, such as ``'noto-sans-hebrew'``.
    """
    return _NOT_A_SLUG_CHARACTER.sub('-', family.lower()).strip('-')


def repository_urls(*, sources: Sequence[SourceRequest]) -> list[str]:
    """Give the folders a font's license and notices are looked up in, one per remote source.

    A Fontsource source's npm package on jsDelivr (Fontsource publishes each font as the package
    ``@fontsource/<id>``, which carries its license), a GitHub source's repository at the
    release tag, and a ``url`` source's own folder at its commit when the URL is a repository
    file (``raw.githubusercontent.com/<owner>/<name>/<commit>/...``): never the repository's
    root, which in a repository of many families (google/fonts) holds the repository's own
    AUTHORS, not the font's. Bundled sources, and a ``url`` source on any other host, have none.

    Args:
        sources: The entry's sources.

    Returns:
        list[str]: Each folder's https URL, ending in ``/``, without repeats, in source order.
    """
    urls: list[str] = []
    for source in sources:
        if isinstance(source, FontsourceSource):
            url = f'https://cdn.jsdelivr.net/npm/@fontsource/{source.font_id}@{source.version}/'
        elif isinstance(source, GithubSource | GithubZipSource | GithubZipRequest):
            url = f'https://raw.githubusercontent.com/{source.repository}/{source.tag}/'
        elif isinstance(source, UrlSource) and source.url.startswith(GITHUB_RAW_PREFIX):
            url = source.url.rsplit('/', maxsplit=1)[0] + '/'
        else:
            continue
        if url not in urls:
            urls.append(url)
    return urls


class MeasuredDownload(BaseModel):
    """A font file downloaded from every remote source given, which all gave the same bytes.

    Attributes:
        content: The file's bytes.
        sources: The sources, each ``GithubZipRequest`` measured into a ``GithubZipSource``.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    content: bytes
    sources: tuple[FontSource, ...]


def _archive_member(*, archive: bytes, member: str, url: str) -> bytes:
    """Read one member of a downloaded archive by its exact name (never extracted to a path).

    Returns:
        bytes: The member's bytes.

    Raises:
        ValueError: If the archive has no such member, the member is larger than a font may be,
            or zipfile cannot read the archive or the member.
    """
    try:
        with zipfile.ZipFile(io.BytesIO(archive)) as opened_archive:
            return _read_member(opened_archive=opened_archive, member=member, url=url)
    except UNREADABLE_ZIP_ERRORS as error:
        message = (
            f'{url}: zip archive or its member {member!r} could not be read '
            f'({type(error).__name__}: {error})'
        )
        raise ValueError(message) from error


def _read_member(*, opened_archive: zipfile.ZipFile, member: str, url: str) -> bytes:
    """Read a member by its exact name, refusing it by its declared size first.

    Returns:
        bytes: The member's bytes.

    Raises:
        ValueError: If the archive has no such member or it is larger than a font may be.
    """
    try:
        information = opened_archive.getinfo(member)
    except KeyError:
        message = f'{url}: the archive has no member {member!r}'
        raise ValueError(message) from None
    if information.file_size > MAXIMUM_FONT_DOWNLOAD_BYTES:
        message = f'{url}: member {member!r} is {information.file_size} bytes, too large'
        raise ValueError(message)
    return opened_archive.read(information)


async def _downloaded(*, client: FontClient, url: str, size_limit: int) -> bytes:
    """Download a URL that must be there.

    Returns:
        bytes: The body.

    Raises:
        ValueError: If the host answers 404 (nothing to measure).
    """
    content = await fetch_unpinned(client=client, url=url, size_limit=size_limit)
    if content is None:
        message = f'{url}: HTTP 404, nothing to measure'
        raise ValueError(message)
    return content


async def measure_sources(
    *, sources: Sequence[SourceRequest], file_format: str, client: FontClient
) -> MeasuredDownload:
    """Download the file from every remote source and check that they all give the same bytes.

    Args:
        sources: The remote sources, in order (a ``--github-zip`` value not yet measured).
        file_format: The file's format, the Fontsource file extension.
        client: A font client (``font_client``).

    Returns:
        MeasuredDownload: The bytes and the measured sources.

    Raises:
        ValueError: If a source has nothing at its URL, a zip lacks its member or cannot be
            read, or two sources give different bytes.
    """
    content: bytes | None = None
    first_url = ''
    measured: list[FontSource] = []
    for source in sources:
        if isinstance(source, GithubZipRequest):
            pinned_form = GithubSource(
                kind='github', repository=source.repository, tag=source.tag, asset=source.asset
            )
            url = download_url(source=pinned_form, file_format=file_format)
            archive = await _downloaded(
                client=client, url=url, size_limit=MAXIMUM_FONT_DOWNLOAD_BYTES
            )
            source_content = _archive_member(archive=archive, member=source.member, url=url)
            measured.append(
                GithubZipSource(
                    kind='github-zip',
                    repository=source.repository,
                    tag=source.tag,
                    asset=source.asset,
                    member=source.member,
                    asset_sha256=hashlib.sha256(archive).hexdigest(),
                    asset_bytes=len(archive),
                )
            )
        else:
            url = download_url(source=source, file_format=file_format)
            source_content = await _downloaded(
                client=client, url=url, size_limit=MAXIMUM_FONT_DOWNLOAD_BYTES
            )
            measured.append(source)
        if content is None:
            content, first_url = source_content, url
        elif source_content != content:
            message = (
                f'{url}: gives other bytes than {first_url}; every source must give the same '
                'file, or the pin would fail one of them'
            )
            raise ValueError(message)
    if content is None:
        message = 'no remote source to download'
        raise ValueError(message)
    return MeasuredDownload(content=content, sources=tuple(measured))


class DerivedLicense(BaseModel):
    """The license artifacts derived for a new entry, and the files to commit for them.

    Attributes:
        license_text: The license text's origin (the entry's ``license.text``).
        artifacts: The artifacts, in kind order.
        files: Each downloaded or written artifact's origin and bytes, to commit.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    license_text: str
    artifacts: tuple[LicenseArtifact, ...]
    files: Mapping[str, bytes]


def _url_file_name(*, url: str) -> str:
    """Give the last path segment of a URL, the name its artifact is committed under.

    Returns:
        str: The file name.

    Raises:
        ValueError: If the URL's path ends in no file name.
    """
    path = url.split('?', maxsplit=1)[0]
    if path.endswith('/'):
        message = f'{url}: names no file to commit the artifact as'
        raise ValueError(message)
    return PurePosixPath(path).name


class LicenseQuestion(BaseModel):
    """What ``derive_license`` is given about a new entry.

    Attributes:
        family: The family name, whose slug names the license folder.
        font_bytes: The font file's bytes (its name table holds the copyright line).
        sources: The entry's sources, whose repositories are searched.
        local_license_text: A license text already beside the catalog: its relative path and
            bytes (``--license-text``), or None.
        requests: The ``--artifact`` values.
        shown_to_players: Whether the credit artifacts are shown to players.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    family: str
    font_bytes: bytes
    sources: tuple[SourceRequest, ...]
    local_license_text: tuple[str, bytes] | None
    requests: tuple[ArtifactRequest, ...]
    shown_to_players: bool


async def derive_license(*, question: LicenseQuestion, client: FontClient | None) -> DerivedLicense:
    """Gather a new entry's license artifacts (see the module docstring for the order).

    Args:
        question: The entry's family, font bytes, sources and the options given.
        client: A font client when downloads are allowed (``--fetch``), else None.

    Returns:
        DerivedLicense: The artifacts found; ``add_entry`` refuses an entry missing a required
            one.

    Raises:
        ValueError: If a requested artifact is absent at its URL.
    """
    folder = f'{LICENSES_FOLDER}/{family_slug(family=question.family)}'
    found: dict[ArtifactKind, tuple[str, bytes]] = {}
    files: dict[str, bytes] = {}
    if client is not None:
        for request in question.requests:
            origin = f'{folder}/{_url_file_name(url=request.url)}'
            content = await fetch_unpinned(
                client=client, url=request.url, size_limit=MAXIMUM_ARTIFACT_BYTES
            )
            if content is None:
                message = f'--artifact {request.kind}={request.url}: HTTP 404, no such file'
                raise ValueError(message)
            found[request.kind] = (origin, content)
            files[origin] = content
    if question.local_license_text is not None and 'license-text' not in found:
        found['license-text'] = question.local_license_text
    if client is not None:
        await _search_repositories(
            client=client, sources=question.sources, folder=folder, found=found, files=files
        )
    if 'copyright' not in found:
        _derive_copyright(font_bytes=question.font_bytes, folder=folder, found=found, files=files)
    artifacts = tuple(
        LicenseArtifact(
            kind=kind,
            origin=found[kind][0],
            sha256=hashlib.sha256(found[kind][1]).hexdigest(),
            bytes=len(found[kind][1]),
            shown_to_players=question.shown_to_players and kind in CREDIT_KINDS,
        )
        for kind in ARTIFACT_KIND_ORDER
        if kind in found
    )
    license_origin = found['license-text'][0] if 'license-text' in found else ''
    return DerivedLicense(license_text=license_origin, artifacts=artifacts, files=files)


async def _search_repositories(
    *,
    client: FontClient,
    sources: Sequence[SourceRequest],
    folder: str,
    found: dict[ArtifactKind, tuple[str, bytes]],
    files: dict[str, bytes],
) -> None:
    """Look up each artifact kind still missing in the font's repositories, first found wins."""
    for kind, names in REPOSITORY_FILE_NAMES.items():
        if kind in found:
            continue
        for url in (
            f'{repository}{name}'
            for repository in repository_urls(sources=sources)
            for name in names
        ):
            content = await fetch_unpinned(
                client=client, url=url, size_limit=MAXIMUM_ARTIFACT_BYTES
            )
            if content is not None:
                origin = f'{folder}/{_url_file_name(url=url)}'
                found[kind] = (origin, content)
                files[origin] = content
                break


def _derive_copyright(
    *,
    font_bytes: bytes,
    folder: str,
    found: dict[ArtifactKind, tuple[str, bytes]],
    files: dict[str, bytes],
) -> None:
    """Record the copyright notice, in the module docstring's order.

    A license header naming a Reserved Font Name, else the name table's line, else the license
    text when it has a copyright line.
    """
    license_found = found.get('license-text')
    license_header = (
        None
        if license_found is None
        else copyright_line(text=license_found[1].decode('utf-8', errors='replace'))
    )
    if (
        license_found is not None
        and license_header is not None
        and RESERVED_FONT_NAME_SENTENCE.search(license_header)
    ):
        found['copyright'] = license_found
        return
    notice = copyright_notice(font_bytes=font_bytes)
    if notice is not None and COPYRIGHT_LINE.search(notice):
        origin = f'{folder}/{COPYRIGHT_FILE_NAME}'
        content = f'{notice.strip()}\n'.encode()
        found['copyright'] = (origin, content)
        files[origin] = content
        return
    if license_found is not None and license_header is not None:
        found['copyright'] = license_found


class ScriptsChange(BaseModel):
    """One entry whose declared scripts ``refresh_scripts`` corrected.

    Attributes:
        font_id: The entry's id.
        before: The scripts it declared, sorted.
        after: The scripts its bundled files cover, sorted (what it declares now).
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    font_id: str
    before: tuple[str, ...]
    after: tuple[str, ...]


def refresh_scripts(*, catalog_path: Path, font_id: str | None) -> list[ScriptsChange]:
    """Set each entry's ``scripts`` to the scripts its bundled files cover.

    An entry with no bundled file has nothing to measure and is left as written. The catalog is
    edited through tomlkit (every comment and other value kept), validated in a candidate file
    and moved over the catalog in one step; a catalog with nothing to correct is not rewritten.

    Args:
        catalog_path: The catalog TOML file.
        font_id: The one entry to refresh (any case), or None for every entry.

    Returns:
        list[ScriptsChange]: The entries changed, in catalog order.

    Raises:
        ValueError: If ``font_id`` names no entry, or the candidate catalog fails validation.
    """
    catalog = load_catalog(path=catalog_path)
    if font_id is not None and catalog.entry(font_id=font_id) is None:
        message = f'font id {font_id!r} is not in {catalog_path}'
        raise ValueError(message)
    document = tomlkit.parse(catalog_path.read_text(encoding='utf-8'))
    # load_catalog accepted the file, so without an array of font tables it has no entry
    font_tables = document.item('font') if 'font' in document else None
    if not isinstance(font_tables, AoT):
        return []
    changes: list[ScriptsChange] = []
    for entry, font_table in zip(catalog.fonts, font_tables.body, strict=True):
        if font_id is not None and entry.id.lower() != font_id.lower():
            continue
        bundled_paths = [
            path
            for path in (catalog.bundled_path(file=font_file) for font_file in entry.files)
            if path is not None
        ]
        if not bundled_paths:
            continue
        covered_scripts_set: set[str] = set()
        for path in bundled_paths:
            covered_scripts_set |= covered_scripts(font_path=path)
        covered = sorted(covered_scripts_set)
        if covered != sorted(entry.scripts):
            font_table['scripts'] = covered
            changes.append(
                ScriptsChange(
                    font_id=entry.id, before=tuple(sorted(entry.scripts)), after=tuple(covered)
                )
            )
    if changes:
        _replace_validated(catalog_path=catalog_path, text=tomlkit.dumps(document))
    return changes


class FaceDescription(BaseModel):
    """One face's entry in a ``describe`` descriptions file.

    Attributes:
        description: What the face looks like and suits, one line of plain text.
        designer: Who designed it, or None to take its bundled file's designer record.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    description: OneLineOfText
    designer: OneLineOfText | None = None


class DescriptionsFile(BaseModel):
    """A ``describe`` descriptions file: ``[faces.<id>]`` tables.

    Attributes:
        faces: Each face's description, by entry id.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    faces: dict[str, FaceDescription]


# Stands in for a designer or description an entry does not have yet, so a catalog written
# before decision 16 can be read to describe it (``describe_entries``); never written
_NOT_YET_DESCRIBED: Final[str] = 'not yet described'
DESCRIBED_KEYS: Final[frozenset[str]] = frozenset({'designer', 'description'})


def _catalog_before_descriptions(
    *, catalog_path: Path, fonts: list[dict[str, object]]
) -> FontCatalog:
    """Read a catalog whose entries may lack a designer or description, for ``describe``.

    Returns:
        FontCatalog: The catalog, a missing designer or description standing in as
            ``_NOT_YET_DESCRIBED``.
    """
    return FontCatalog.model_validate({
        'directory': catalog_path.parent,
        'fonts': [
            {'designer': _NOT_YET_DESCRIBED, 'description': _NOT_YET_DESCRIBED, **font}
            for font in fonts
        ],
    })


def _derived_designer(*, catalog: FontCatalog, entry: FontEntry) -> str | None:
    """Name an existing entry's designer from its bundled file's designer record.

    Returns:
        str | None: The people the record names, or None without a bundled file or a record.
    """
    bundled_paths = [
        path
        for path in (catalog.bundled_path(file=font_file) for font_file in entry.files)
        if path is not None
    ]
    if not bundled_paths:
        return None
    return designer_record(font_bytes=bundled_paths[0].read_bytes())


def _set_designer_and_description(*, font_table: Table, designer: str, description: str) -> None:
    """Put the designer and description right after the family, keeping every other key's place.

    tomlkit adds a new key after the table's other keys, so the table's items are taken out and
    put back in order with the two keys after ``family`` (sub-tables included, which keeps their
    layout); an earlier designer or description is replaced.
    """
    container = font_table.value
    present = [key.key for key, _item in container.body if key is not None]
    kept = [(key, container.item(key)) for key in present if key not in DESCRIBED_KEYS]
    for key in present:
        font_table.remove(key)
    for key, item in kept:
        font_table.add(key, item)
        if key == 'family':
            font_table.add('designer', designer)
            font_table.add('description', description)


def describe_entries(*, catalog_path: Path, descriptions_path: Path) -> list[tuple[str, str, str]]:
    """Set existing entries' designer and description from a descriptions file (decision 16).

    Each face the file names gets its description, and its designer: the file's, else the people
    its bundled file's designer record (name ID 9) names; never the copyright holder.
    The catalog is edited through tomlkit (comments and every other value kept), validated as a
    candidate and moved over the catalog in one step.

    Args:
        catalog_path: The catalog TOML file.
        descriptions_path: The TOML file of ``[faces.<id>]`` tables.

    Returns:
        list[tuple[str, str, str]]: Each described entry's id, designer and description, in
            catalog order.

    Raises:
        ValueError: If the file names an unknown id, gives no description, a description or
            designer that is not one line of text, or an unknown key, or a designer cannot be
            derived; nothing is written then.
    """
    descriptions = DescriptionsFile.model_validate(
        tomllib.loads(descriptions_path.read_text(encoding='utf-8'))
    )
    text = catalog_path.read_text(encoding='utf-8')
    fonts: list[dict[str, object]] = tomllib.loads(text).get('font', [])
    catalog = _catalog_before_descriptions(catalog_path=catalog_path, fonts=fonts)
    unknown = sorted(set(descriptions.faces) - {entry.id for entry in catalog.fonts})
    if unknown:
        message = f'{descriptions_path} names faces {catalog_path} does not have: {unknown}'
        raise ValueError(message)
    document = tomlkit.parse(text)
    font_tables = document.item('font') if 'font' in document else None
    described: list[tuple[str, str, str]] = []
    if not isinstance(font_tables, AoT):
        return described
    for entry, font_table in zip(catalog.fonts, font_tables.body, strict=True):
        face = descriptions.faces.get(entry.id)
        if face is None:
            continue
        designer = face.designer or _derived_designer(catalog=catalog, entry=entry)
        if designer is None:
            message = (
                f'{entry.id}: no bundled file with a designer record (name ID 9) names its '
                f'designer; give the people its README names as designer in its '
                f'[faces.{entry.id}] table'
            )
            raise ValueError(message)
        _set_designer_and_description(
            font_table=font_table, designer=designer, description=face.description
        )
        described.append((entry.id, designer, face.description))
    if described:
        _replace_validated(catalog_path=catalog_path, text=tomlkit.dumps(document))
    return described


def _split_fields(*, text: str, count: int, option: str) -> list[str]:
    """Split a colon-separated command-line value into exactly ``count`` fields.

    The last field may itself contain colons only if ``count`` allows; the split keeps the
    first ``count - 1`` colons, so a trailing asset name may hold more.

    Args:
        text: The command-line value.
        count: The number of fields expected.
        option: The option name, for the error message.

    Returns:
        list[str]: The fields.

    Raises:
        ValueError: If the value has fewer than ``count`` fields.
    """
    fields = text.split(':', count - 1)
    if len(fields) != count:
        message = f'{option} takes {count} colon-separated fields, got {text!r}'
        raise ValueError(message)
    return fields


def parse_fontsource(*, text: str) -> FontsourceSource:
    """Parse ``ID:VERSION:SUBSET:WEIGHT:STYLE``.

    Args:
        text: The command-line value.

    Returns:
        FontsourceSource: The source.
    """
    font_id, version, subset, weight, style = _split_fields(
        text=text, count=FONTSOURCE_FIELD_COUNT, option='--fontsource'
    )
    return FontsourceSource.model_validate({
        'kind': 'fontsource',
        'font_id': font_id,
        'version': version,
        'subset': subset,
        'weight': int(weight),
        'style': style,
    })


def parse_github(*, text: str) -> GithubSource:
    """Parse ``REPOSITORY:TAG:ASSET``.

    Args:
        text: The command-line value.

    Returns:
        GithubSource: The source.
    """
    repository, tag, asset = _split_fields(text=text, count=GITHUB_FIELD_COUNT, option='--github')
    return GithubSource.model_validate({
        'kind': 'github',
        'repository': repository,
        'tag': tag,
        'asset': asset,
    })


def parse_github_zip(*, text: str) -> GithubZipRequest:
    """Parse ``REPOSITORY:TAG:ASSET:MEMBER`` (the archive is measured when it is downloaded).

    Args:
        text: The command-line value.

    Returns:
        GithubZipRequest: The zip source, its archive not yet measured.
    """
    repository, tag, asset, member = _split_fields(
        text=text, count=GITHUB_ZIP_FIELD_COUNT, option='--github-zip'
    )
    return GithubZipRequest(repository=repository, tag=tag, asset=asset, member=member)


def parse_artifact(*, text: str) -> ArtifactRequest:
    """Parse ``KIND=URL``.

    Args:
        text: The command-line value.

    Returns:
        ArtifactRequest: The artifact to download.

    Raises:
        ValueError: If there is no ``=``, the kind is unknown or the URL is not https.
    """
    kind, separator, url = text.partition('=')
    if not separator or not url.startswith(HTTPS_PREFIX):
        message = f'--artifact takes KIND=URL with an https URL, got {text!r}'
        raise ValueError(message)
    return ArtifactRequest.model_validate({'kind': kind, 'url': url})


def _parse_bundled(value: str) -> SourceRequest:
    """Parse ``--bundled PATH`` (argparse ``type=``).

    Args:
        value: The command-line value.

    Returns:
        SourceRequest: The bundled source.
    """
    return BundledSource(kind='bundled', path=value)


def _parse_fontsource_value(value: str) -> SourceRequest:
    """Parse ``--fontsource``'s value (argparse ``type=``).

    Args:
        value: The command-line value.

    Returns:
        SourceRequest: The Fontsource source.
    """
    return parse_fontsource(text=value)


def _parse_github_value(value: str) -> SourceRequest:
    """Parse ``--github``'s value (argparse ``type=``).

    Args:
        value: The command-line value.

    Returns:
        SourceRequest: The GitHub source.
    """
    return parse_github(text=value)


def _parse_github_zip_value(value: str) -> SourceRequest:
    """Parse ``--github-zip``'s value (argparse ``type=``).

    Args:
        value: The command-line value.

    Returns:
        SourceRequest: The zip source, its archive not yet measured.
    """
    return parse_github_zip(text=value)


def _parse_url_value(value: str) -> SourceRequest:
    """Parse ``--url``'s value (argparse ``type=``).

    Args:
        value: The command-line value.

    Returns:
        SourceRequest: The url source (an https URL with a host and a path, or refused).
    """
    return UrlSource.model_validate({'kind': 'url', 'url': value})


def _parse_artifact_value(value: str) -> ArtifactRequest:
    """Parse ``--artifact``'s value (argparse ``type=``).

    Args:
        value: The command-line value.

    Returns:
        ArtifactRequest: The artifact to download.
    """
    return parse_artifact(text=value)


def _add_add_options(*, add: argparse.ArgumentParser) -> None:
    """Give the ``add`` subcommand's parser its options."""
    add.add_argument('--catalog', type=Path, default=CHECKOUT_ENGINE_CATALOG_PATH)
    add.add_argument('--font-path', type=Path, help='the local font file to measure')
    add.add_argument(
        '--fetch',
        action='store_true',
        help='download the file from every remote source (and the license artifacts) to measure',
    )
    add.add_argument(
        '--format',
        dest='file_format',
        choices=get_args(FontFormat),
        help=f"the downloaded file's format (with --fetch; default: a release asset's suffix, "
        f'else {DEFAULT_FETCH_FORMAT})',
    )
    add.add_argument('--id', dest='font_id', required=True)
    add.add_argument('--family', required=True)
    add.add_argument(
        '--description',
        required=True,
        help='one line on what the face looks like and suits, for a player deciding to download it',
    )
    add.add_argument(
        '--designer',
        help=(
            "who designed the face (default: the font's designer record, name ID 9; give the "
            'people its README names when it has none)'
        ),
    )
    add.add_argument('--weight', type=int, default=400)
    add.add_argument('--italic', action='store_true')
    add.add_argument(
        '--kind', dest='kinds', action='append', required=True, choices=get_args(FontKind)
    )
    add.add_argument('--grid', type=int)
    add.add_argument('--spdx', required=True)
    add.add_argument('--license-text', help='a license text file beside the catalog (a path)')
    add.add_argument(
        '--artifact',
        dest='artifacts',
        action='append',
        default=[],
        type=_parse_artifact_value,
        metavar='KIND=URL',
        help='download and commit this license artifact (with --fetch); repeatable',
    )
    add.add_argument(
        '--shown-to-players',
        action='store_true',
        help='the license requires its credit (copyright, attribution) to be shown to players',
    )
    add.add_argument('--reserved-font-name')
    add.add_argument(
        '--replace',
        action='store_true',
        help="write the entry in place of the catalog's entry with this id (re-derive it)",
    )
    add.add_argument(
        '--review',
        metavar='TEXT',
        help="the owner's review of a restricted license (stored as the license's review)",
    )
    for option, parse, metavar in (
        ('--bundled', _parse_bundled, 'PATH'),
        ('--fontsource', _parse_fontsource_value, 'ID:VERSION:SUBSET:WEIGHT:STYLE'),
        ('--github', _parse_github_value, 'REPOSITORY:TAG:ASSET'),
        ('--github-zip', _parse_github_zip_value, 'REPOSITORY:TAG:ASSET:MEMBER'),
        ('--url', _parse_url_value, 'URL'),
    ):
        add.add_argument(option, dest='sources', action='append', type=parse, metavar=metavar)


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line parser.

    Returns:
        argparse.ArgumentParser: The parser, with ``add``, ``describe`` and ``refresh-scripts``
            subcommands.
    """
    parser = argparse.ArgumentParser(
        prog='font_catalog', description=(__doc__ or '').split('\n')[0]
    )
    subcommands = parser.add_subparsers(dest='command', required=True)
    _add_add_options(
        add=subcommands.add_parser('add', help='Measure a font file and add its catalog entry.')
    )
    describe = subcommands.add_parser(
        'describe', help="Set existing entries' designer and description from a TOML file."
    )
    describe.add_argument('--catalog', type=Path, default=CHECKOUT_ENGINE_CATALOG_PATH)
    describe.add_argument(
        '--descriptions',
        type=Path,
        required=True,
        help='a TOML file of [faces.<id>] tables, each with description (and designer)',
    )
    refresh = subcommands.add_parser(
        'refresh-scripts',
        help="Set entries' scripts to what their bundled files cover now.",
    )
    refresh.add_argument('--catalog', type=Path, default=CHECKOUT_ENGINE_CATALOG_PATH)
    refresh.add_argument(
        '--id', dest='font_id', help='refresh only this entry (default: every entry)'
    )
    return parser


def _run_refresh_scripts(*, catalog_path: Path, font_id: str | None) -> int:
    """Run ``refresh-scripts`` and report each changed entry on a line.

    Returns:
        int: ``ExitCode.SUCCESS``, or ``ExitCode.UNUSABLE_INPUT`` when refused.
    """
    try:
        changes = refresh_scripts(catalog_path=catalog_path, font_id=font_id)
    except (ValueError, OSError, pygame.error) as error:
        sys.stderr.write(f'font_catalog: {error}\n')
        return ExitCode.UNUSABLE_INPUT
    if not changes:
        sys.stdout.write('no entry changed\n')
    for change in changes:
        sys.stdout.write(
            f'{change.font_id}: {" ".join(change.before)} -> {" ".join(change.after)}\n'
        )
    return ExitCode.SUCCESS


def _run_describe(*, catalog_path: Path, descriptions_path: Path) -> int:
    """Run ``describe`` and report each described entry on a line.

    Returns:
        int: ``ExitCode.SUCCESS``, or ``ExitCode.UNUSABLE_INPUT`` when refused.
    """
    try:
        described = describe_entries(catalog_path=catalog_path, descriptions_path=descriptions_path)
    except (ValueError, OSError, pygame.error) as error:
        sys.stderr.write(f'font_catalog: {error}\n')
        return ExitCode.UNUSABLE_INPUT
    for font_id, designer, description in described:
        sys.stdout.write(f'{font_id}: {designer}: {description}\n')
    return ExitCode.SUCCESS


def _check_add_options(*, parser: argparse.ArgumentParser, options: argparse.Namespace) -> None:
    """Refuse combinations of ``add``'s options it cannot run (a usage error, exit 2)."""
    sources: list[SourceRequest] = options.sources or []
    if not sources:
        parser.error('give at least one of --bundled, --fontsource, --github, --github-zip, --url')
    if options.fetch == (options.font_path is not None):
        parser.error('give --font-path or --fetch: the file is measured from one place')
    if not options.fetch:
        needing_fetch = [
            option
            for option, given in (
                ('--github-zip', any(isinstance(source, GithubZipRequest) for source in sources)),
                ('--artifact', bool(options.artifacts)),
                ('--format', options.file_format is not None),
            )
            if given
        ]
        if needing_fetch:
            parser.error(f'{", ".join(needing_fetch)} need --fetch (a download to measure)')
    elif any(isinstance(source, BundledSource) for source in sources):
        parser.error('--bundled names a local file: measure it with --font-path, not --fetch')


def _fetch_format(*, options: argparse.Namespace) -> str:
    """Give the format of the file a fetch downloads.

    Returns:
        str: ``--format``, else the suffix of the first release asset, zip member or URL that
            is a font format, else ``DEFAULT_FETCH_FORMAT``.
    """
    if options.file_format is not None:
        return options.file_format
    formats = get_args(FontFormat)
    for source in options.sources:
        name = (
            source.member
            if isinstance(source, GithubZipRequest)
            else source.asset
            if isinstance(source, GithubSource)
            else source.url
            if isinstance(source, UrlSource)
            else ''
        )
        suffix = PurePosixPath(name).suffix.removeprefix('.').lower()
        if suffix in formats:
            return suffix
    return DEFAULT_FETCH_FORMAT


def _write_entry(
    *,
    options: argparse.Namespace,
    font_path: Path,
    sources: Sequence[FontSource],
    derived: DerivedLicense,
) -> FontEntry:
    """Name the designer, then write the entry and its artifact files (``add``'s end).

    Returns:
        FontEntry: The entry written.

    Raises:
        ValueError: If the font has no designer record and ``--designer`` is not given.
    """
    catalog_path: Path = options.catalog
    designer = options.designer or designer_record(font_bytes=font_path.read_bytes())
    if designer is None:
        message = (
            f'font {options.font_id!r} has no designer record (name ID 9); give --designer, '
            'the people its README names'
        )
        raise ValueError(message)
    return add_entry(
        catalog_path=catalog_path,
        font_path=font_path,
        new_entry=NewFontEntry(
            font_id=options.font_id,
            family=options.family,
            designer=designer,
            description=options.description,
            weight=options.weight,
            italic=options.italic,
            kinds=options.kinds,
            grid=options.grid,
            spdx=options.spdx,
            license_text=derived.license_text,
            reserved_font_name=options.reserved_font_name,
            review=options.review,
            sources=sources,
            required_artifacts=derived.artifacts,
        ),
        artifact_files=derived.files,
        replace=options.replace,
    )


def _local_license_text(*, options: argparse.Namespace) -> tuple[str, bytes] | None:
    """Read ``--license-text``, a license text file beside the catalog.

    Returns:
        tuple[str, bytes] | None: Its relative path and bytes, or None when it is not given.

    Raises:
        ValueError: If it is a URL (which is downloaded with ``--artifact`` instead).
    """
    license_text: str | None = options.license_text
    if license_text is None:
        return None
    if license_text.startswith(HTTPS_PREFIX):
        message = (
            f'--license-text {license_text}: give a file beside the catalog, or download it '
            'with --fetch --artifact license-text=URL'
        )
        raise ValueError(message)
    catalog_path: Path = options.catalog
    return license_text, (catalog_path.parent / license_text).read_bytes()


async def _downloaded_font_and_license(
    *,
    options: argparse.Namespace,
    local_license_text: tuple[str, bytes] | None,
    transport: httpx2.AsyncBaseTransport | None,
) -> tuple[MeasuredDownload, DerivedLicense]:
    """Download the file from every remote source, then its license artifacts (``--fetch``).

    Returns:
        tuple[MeasuredDownload, DerivedLicense]: The measured download and the artifacts found.
    """
    async with font_client(transport=transport) as client:
        measured = await measure_sources(
            sources=options.sources, file_format=_fetch_format(options=options), client=client
        )
        derived = await derive_license(
            question=LicenseQuestion(
                family=options.family,
                font_bytes=measured.content,
                sources=measured.sources,
                local_license_text=local_license_text,
                requests=tuple(options.artifacts),
                shown_to_players=options.shown_to_players,
            ),
            client=client,
        )
    return measured, derived


def _run_add(
    *, options: argparse.Namespace, transport: httpx2.AsyncBaseTransport | None
) -> FontEntry:
    """Measure the file (downloading it with ``--fetch``) and write its entry.

    Returns:
        FontEntry: The entry written.
    """
    local_license_text = _local_license_text(options=options)
    if not options.fetch:
        font_path: Path = options.font_path
        derived = asyncio.run(
            derive_license(
                question=LicenseQuestion(
                    family=options.family,
                    font_bytes=font_path.read_bytes(),
                    sources=tuple(options.sources),
                    local_license_text=local_license_text,
                    requests=(),
                    shown_to_players=options.shown_to_players,
                ),
                client=None,
            )
        )
        return _write_entry(
            options=options, font_path=font_path, sources=options.sources, derived=derived
        )
    measured, derived = asyncio.run(
        _downloaded_font_and_license(
            options=options, local_license_text=local_license_text, transport=transport
        )
    )
    # Measured in a new empty folder under the system's temporary folder, removed afterwards
    with tempfile.TemporaryDirectory(prefix='font-catalog-') as folder:
        font_path = Path(folder) / f'{options.font_id}.{_fetch_format(options=options)}'
        font_path.write_bytes(measured.content)
        return _write_entry(
            options=options, font_path=font_path, sources=measured.sources, derived=derived
        )


def main(
    argv: Sequence[str] | None = None, *, transport: httpx2.AsyncBaseTransport | None = None
) -> int:
    """Run the tool.

    Args:
        argv: The arguments, or None for ``sys.argv``.
        transport: The transport downloads use (a test's host doubles), or None for the network.

    Returns:
        int: ``ExitCode.SUCCESS``; ``ExitCode.UNUSABLE_INPUT`` when the entry is refused (a
            duplicate id, an invalid entry, a missing required artifact, a designer no copyright
            line names, a font file that cannot be read or opened, a catalog that cannot be read
            or written, sources that disagree or give nothing, an id ``refresh-scripts`` or
            ``describe`` cannot find); ``ExitCode.SERVICE_UNAVAILABLE`` when a download cannot
            happen or fails (downloads forbidden, a host error, a timeout).
    """
    arguments = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    options = parser.parse_args(arguments)
    if options.command == 'refresh-scripts':
        return _run_refresh_scripts(catalog_path=options.catalog, font_id=options.font_id)
    if options.command == 'describe':
        return _run_describe(catalog_path=options.catalog, descriptions_path=options.descriptions)
    _check_add_options(parser=parser, options=options)
    try:
        entry = _run_add(options=options, transport=transport)
    except (FontDownloadsDisabledError, UnpinnedDownloadError) as error:
        sys.stderr.write(f'font_catalog: {error}\n')
        return ExitCode.SERVICE_UNAVAILABLE
    except (ValueError, OSError, pygame.error) as error:
        sys.stderr.write(f'font_catalog: {error}\n')
        return ExitCode.UNUSABLE_INPUT
    sys.stdout.write(f'added {entry.id} ({entry.files[0].bytes} bytes)\n')
    return ExitCode.SUCCESS


if __name__ == '__main__':
    raise SystemExit(main())
