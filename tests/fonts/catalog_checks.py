"""Support module: checks shared by the catalog tests (engine catalog and the probe's catalog).

This module is not a test file: pytest collects only ``test_*.py``.
"""

from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from glitchygames.fonts.catalog import FontCatalog, FontEntry


def file_problems(*, catalog: FontCatalog, entry: FontEntry) -> list[str]:
    """Compare each bundled file's SHA-256 and size with its catalog row.

    Returns:
        list[str]: One message per mismatch or missing file; empty when all match.
    """
    problems: list[str] = []
    for font_file in entry.files:
        path = catalog.bundled_path(file=font_file)
        if path is None:
            continue
        if not path.is_file():
            problems.append(f'{entry.id}: bundled file {path} is missing')
            continue
        content = path.read_bytes()
        if hashlib.sha256(content).hexdigest() != font_file.sha256:
            problems.append(f'{entry.id}: SHA-256 of {path.name} differs from the catalog')
        if len(content) != font_file.bytes:
            problems.append(f'{entry.id}: size of {path.name} differs from the catalog')
    return problems
