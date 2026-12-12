"""Which font licenses the engine accepts, and the check that a catalog entry's license is sound.

The license-artifact rule (decision 9): a license can require more than its text, so every entry
records ``required_artifacts`` (see ``catalog.LicenseArtifact``) and ``LICENSE_REQUIREMENTS``, a
read-only table from SPDX id to the artifact kinds that license needs at minimum, says which.
A SPDX id the table does not list (a ``LicenseRef-*`` or a reviewed restricted license) needs its
license text; whatever more the owner's review names is recorded as further artifacts.

A face is usable only when every required artifact is present and verified, the same as its file
hash. A *committed* artifact (a path beside the catalog) is checked offline by ``license_problems``
and by ``missing_artifacts``; a *fetched* one (an https URL) lives at
``fetched_artifact_path`` under the font cache root, ``<root>/fonts/<id>/artifacts/``, written by
``store_artifact`` (font_cache rule 6) and checked only by ``missing_artifacts``.
``license_problems`` never touches the network or the cache.
"""

from __future__ import annotations

import re
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Final

from glitchygames.fonts.font_cache import (
    FONTS_FOLDER,
    HASH_PREFIX_LENGTH,
    require_cache_root,
    verified_content,
    write_verified,
)

if TYPE_CHECKING:
    from glitchygames.fonts.catalog import ArtifactKind, FontCatalog, FontEntry, LicenseArtifact

# Licenses that allow free redistribution. The two LicenseRef entries are custom texts the owner
# accepted on 2026-12-05.
ACCEPTED_FONT_LICENSES: Final[frozenset[str]] = frozenset({
    'OFL-1.1',
    'Apache-2.0',
    'MIT',
    'CC0-1.0',
    'Bitstream-Vera',
    'Ubuntu-font-1.0',
    'LicenseRef-Misaki',
    'LicenseRef-k8x12',
})

# Each license's name as players read it in the download prompt (decision 16: "Free license: SIL
# Open Font License 1.1"); a license not listed (a LicenseRef text) is named by its SPDX id
LICENSE_NAMES: Final[MappingProxyType[str, str]] = MappingProxyType({
    'OFL-1.1': 'SIL Open Font License 1.1',
    'Apache-2.0': 'Apache License 2.0',
    'MIT': 'MIT License',
    'CC-BY-4.0': 'Creative Commons Attribution 4.0',
    'CC0-1.0': 'Creative Commons Zero 1.0',
    'Bitstream-Vera': 'Bitstream Vera Fonts License',
    'Ubuntu-font-1.0': 'Ubuntu Font Licence 1.0',
})


def license_name(*, spdx: str) -> str:
    """Name a license as players read it.

    Args:
        spdx: The license's SPDX id.

    Returns:
        Its name from ``LICENSE_NAMES``, else the id itself.
    """
    return LICENSE_NAMES.get(spdx, spdx)


# What each license needs at minimum (the owner, 2026-12-06). Apache-2.0 also records a NOTICE file
# when upstream has one, and CC-BY-4.0's attribution is shown to players. Bitstream-Vera is not in
# the owner's list: its license makes the copyright and permission notices part of every copy, and
# its single COPYRIGHT.TXT carries both (awaiting the owner's confirmation).
LICENSE_REQUIREMENTS: Final[MappingProxyType[str, tuple[ArtifactKind, ...]]] = MappingProxyType({
    'OFL-1.1': ('license-text', 'copyright'),
    'Apache-2.0': ('license-text',),
    'CC-BY-4.0': ('license-text', 'attribution'),
    'CC0-1.0': ('license-text',),
    'Bitstream-Vera': ('license-text', 'copyright'),
})
MINIMUM_REQUIREMENT: Final[tuple[ArtifactKind, ...]] = ('license-text',)

ARTIFACTS_FOLDER: Final[str] = 'artifacts'
COPYRIGHT_LINE: Final[re.Pattern[str]] = re.compile(r'^Copyright .*\b(19|20)\d\d', re.MULTILINE)
# What a copyright line says when it names an OFL Reserved Font Name: a license header saying it
# is a face's credit, as the catalog tool derives it (the owner, 2026-12-08)
RESERVED_FONT_NAME_SENTENCE: Final[re.Pattern[str]] = re.compile(
    r'Reserved\s+Font\s+Names?', re.IGNORECASE
)
_URL_PREFIX: Final[str] = 'https://'


def fetched_artifact_path(*, root: Path, entry: FontEntry, artifact: LicenseArtifact) -> Path:
    """Name where a fetched artifact is kept in the font cache.

    Args:
        root: The cache root (``font_cache.font_cache_root``).
        entry: The face the artifact belongs to.
        artifact: A fetched artifact (an https URL origin).

    Returns:
        Path: ``<root>/fonts/<font id>/artifacts/<first 16 hex of sha256>-<file name of the URL>``.
    """
    file_name = artifact.origin.rstrip('/').rsplit('/', maxsplit=1)[-1]
    return (
        root
        / FONTS_FOLDER
        / entry.id
        / ARTIFACTS_FOLDER
        / f'{artifact.sha256[:HASH_PREFIX_LENGTH]}-{file_name}'
    )


def store_artifact(
    *, root: Path | None, entry: FontEntry, artifact: LicenseArtifact, content: bytes
) -> Path:
    """Store a fetched license artifact where ``missing_artifacts`` looks for it.

    The write goes through ``font_cache.write_verified``, the path fetched font files take, so
    the bytes are checked against the artifact's pinned hash and size once more first.

    Args:
        root: The cache root (``font_cache.font_cache_root``), or None when the cache is disabled.
        entry: The face the artifact belongs to.
        artifact: A fetched artifact (an https URL origin).
        content: The fetched bytes.

    Returns:
        Path: The stored file (``fetched_artifact_path``).

    A disabled cache (``root`` None) raises ``FontCacheDisabledError``; bytes that do not match
    the artifact's hash or size raise ``FetchedContentMismatchError``.
    """
    purpose = f'{entry.id} artifact {artifact.kind} ({artifact.origin})'
    return write_verified(
        destination=fetched_artifact_path(
            root=require_cache_root(root=root, purpose=purpose), entry=entry, artifact=artifact
        ),
        content=content,
        sha256=artifact.sha256,
        size=artifact.bytes,
        purpose=purpose,
    )


def engine_directory() -> Path:
    """Find the engine catalog's folder, which its committed artifacts are relative to.

    Returns:
        Path: The package's ``fonts`` folder.
    """
    return Path(__file__).parent


def artifact_path(
    *, entry: FontEntry, artifact: LicenseArtifact, directory: Path, root: Path | None
) -> Path | None:
    """Find where an artifact's file is.

    Args:
        entry: The face the artifact belongs to.
        artifact: The artifact.
        directory: The folder a committed origin is relative to.
        root: The font cache root, or None when there is no disk cache.

    Returns:
        Path | None: The file's path (it may not exist), or None for a fetched artifact when
            there is no cache root.
    """
    if not artifact.is_fetched:
        return directory / artifact.origin
    if root is None:
        return None
    return fetched_artifact_path(root=root, entry=entry, artifact=artifact)


def verify_artifact(
    *, entry: FontEntry, artifact: LicenseArtifact, path: Path | None
) -> tuple[bytes | None, str | None]:
    """Read one artifact file once and compare it with its pinned hash and size.

    Args:
        entry: The face the artifact belongs to.
        artifact: The artifact.
        path: Its file, or None when it cannot exist.

    Returns:
        tuple[bytes | None, str | None]: The content and None when it matches, else None and
            the reason (absent or unreadable, or another hash or size than the catalog pins).
    """
    label = f'{entry.id}: artifact {artifact.kind} ({artifact.origin})'
    if path is None or not path.is_file():
        return None, f'{label} is absent'
    content = verified_content(path=path, sha256=artifact.sha256, size=artifact.bytes)
    if content is None:
        return None, f'{label} is unreadable or has another hash or size than the catalog pins'
    return content, None


def artifact_problem(
    *, entry: FontEntry, artifact: LicenseArtifact, path: Path | None
) -> str | None:
    """Say why an artifact file is not usable.

    Returns:
        str | None: The reason, or None when the file matches its pin.
    """
    return verify_artifact(entry=entry, artifact=artifact, path=path)[1]


def missing_artifacts(
    *, entry: FontEntry, root: Path | None, directory: Path | None = None
) -> tuple[str, ...]:
    """List why an entry's required artifacts are not all present and verified.

    Committed artifacts are read from the catalog's folder (the engine catalog's folder unless
    ``directory`` names another catalog's), fetched ones from the font cache under ``root``.

    Args:
        entry: The face to check.
        root: The font cache root, or None when there is no disk cache (no fetched artifact can
            then be present).
        directory: The folder committed origins are relative to; the engine catalog's by default.

    Returns:
        tuple[str, ...]: One reason per artifact that is absent or does not match its pinned
            hash; empty when the face's artifacts are all present and verified.
    """
    committed_directory = directory if directory is not None else engine_directory()
    reasons = (
        artifact_problem(
            entry=entry,
            artifact=artifact,
            path=artifact_path(
                entry=entry, artifact=artifact, directory=committed_directory, root=root
            ),
        )
        for artifact in entry.required_artifacts
    )
    return tuple(reason for reason in reasons if reason is not None)


def _artifact_set_problems(*, entry: FontEntry, catalog: FontCatalog) -> list[str]:
    """Check the artifacts an entry records, offline (committed ones only).

    Returns:
        list[str]: One message per missing kind, mismatched or empty committed artifact.
    """
    problems: list[str] = []
    recorded = {artifact.kind for artifact in entry.required_artifacts}
    problems.extend(
        f'{entry.id}: license {entry.license.spdx!r} requires a {kind} artifact, none is recorded'
        for kind in LICENSE_REQUIREMENTS.get(entry.license.spdx, MINIMUM_REQUIREMENT)
        if kind not in recorded
    )
    for artifact in entry.required_artifacts:
        if artifact.is_fetched:
            continue
        path = catalog.directory / artifact.origin
        content, reason = verify_artifact(entry=entry, artifact=artifact, path=path)
        if content is None:
            problems.append(reason or '')
            continue
        text = content.decode('utf-8')
        label = f'{entry.id}: artifact {artifact.kind} ({artifact.origin})'
        if artifact.shown_to_players and not text.strip():
            problems.append(f'{label}: the credit is empty')
        if artifact.kind == 'copyright' and not COPYRIGHT_LINE.search(text):
            problems.append(f'{label} holds no copyright line')
    return problems


def license_problems(*, entry: FontEntry, catalog: FontCatalog) -> list[str]:
    """Check one entry's license against the policy.

    The SPDX id must be accepted or carry an owner review note; a license text given as a path
    must exist beside the catalog (a URL is not checked: no network); a reserved font name, when
    given, must not be blank. Every artifact kind the license requires (``LICENSE_REQUIREMENTS``)
    must be recorded; each committed artifact must exist and hash to its pin, a copyright
    artifact must hold a copyright line, and a credit shown to players must not be blank.

    Args:
        entry: The entry to check.
        catalog: The catalog the entry belongs to; license text paths are relative to its folder.

    Returns:
        list[str]: One message per problem; empty when the license is fine.
    """
    problems: list[str] = []
    font_license = entry.license
    if font_license.spdx not in ACCEPTED_FONT_LICENSES and not font_license.review:
        problems.append(
            f'{entry.id}: license {font_license.spdx!r} is not accepted and has no review note'
        )
    if (
        not font_license.text.startswith(_URL_PREFIX)
        and not (catalog.directory / font_license.text).is_file()
    ):
        problems.append(f'{entry.id}: license text {font_license.text!r} does not exist')
    if font_license.reserved_font_name is not None and not font_license.reserved_font_name.strip():
        problems.append(f'{entry.id}: reserved font name is blank')
    problems.extend(_artifact_set_problems(entry=entry, catalog=catalog))
    return problems
