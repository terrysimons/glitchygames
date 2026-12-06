"""Which font licenses the engine accepts, and the check that a catalog entry's license is sound."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from glitchygames.fonts.catalog import FontCatalog, FontEntry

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

_URL_PREFIX: Final[str] = 'https://'


def license_problems(*, entry: FontEntry, catalog: FontCatalog) -> list[str]:
    """Check one entry's license against the policy.

    The SPDX id must be accepted or carry an owner review note; a license text given as a path
    must exist beside the catalog (a URL is not checked: no network); a reserved font name, when
    given, must not be blank.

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
    return problems
