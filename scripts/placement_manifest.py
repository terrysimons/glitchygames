"""The placements manifest's one line format and its reader, with nothing else imported.

Plan: plans/2026-12-12-performance-data-in-s3-4-migration.md (the writer,
``scripts/migrate_performance_rows.py``) and plans/2026-12-12-performance-data-in-s3-5-docs-from-
the-bucket.md (the reader, ``scripts/generate_performance_graphs.py``). Both share this one
definition. It imports only pydantic: the docs build loads the page generator by path (the mkdocs
hook cannot import ``scripts.*``) and must not need boto3, which the migration's store imports.

A manifest is one JSON object per line, ``{"commit": ..., "key": ...}``: a row's object key and the
main commit it is shown at, or ``NO_COMMIT`` for a row that names no commit (today's page keeps it
in the ledger file and draws it on no graph).
"""

from __future__ import annotations

import re
from typing import Final

from pydantic import BaseModel, ConfigDict, field_validator

# Where a commit goes in a manifest line for a row that names none (shown only in the ledger file)
NO_COMMIT: Final = 'no-commit'
COMMIT_PATTERN: Final = re.compile(r'[0-9a-f]{40}')


class PlacementLine(BaseModel):
    """One line of the placements manifest: a row's object key and where it is shown.

    Attributes:
        key: The row's object key.
        commit: The commit it is shown at (40 lower-case hex digits), or ``NO_COMMIT``.

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    key: str
    commit: str

    @field_validator('commit')
    @classmethod
    def _commit_or_no_commit(cls, value: str) -> str:
        """Refuse anything but a full commit or ``NO_COMMIT``.

        Returns:
            The value.

        Raises:
            ValueError: It is neither.

        """
        if value != NO_COMMIT and COMMIT_PATTERN.fullmatch(value) is None:
            message = f'{value!r} is neither a 40-digit commit nor {NO_COMMIT!r}'
            raise ValueError(message)
        return value


def parse_placement_line(*, line: str) -> PlacementLine:
    """Read one manifest line.

    Returns:
        The line.

    A line that is not a ``PlacementLine`` raises pydantic's ``ValidationError`` (a ``ValueError``).

    """
    return PlacementLine.model_validate_json(line)


def parse_manifest(*, text: str) -> list[PlacementLine]:
    """Read a placements manifest (the format ``migrate_performance_rows.manifest_text`` writes).

    A line that is not a ``PlacementLine`` raises ``ValueError`` (pydantic's ``ValidationError``).

    Returns:
        Its lines, in order.

    """
    return [parse_placement_line(line=line) for line in text.splitlines() if line.strip()]
