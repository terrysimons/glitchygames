"""Support module: checks shared by the catalog tests (engine catalog and the probe's catalog).

This module is not a test file: pytest collects only ``test_*.py``.
"""

from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING

import pytest

from glitchygames.checks import required
from glitchygames.fonts.catalog import engine_catalog
from glitchygames.fonts.font_cache import cached_font_path, store_fetched
from tests.filled_font_cache import require_filled_font_cache

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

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


# Decision 12 of plans/2026-12-06-font-library-3-fetcher-and-cache-tools.md (Task 16): the
# engine ships one font family, Bitstream Vera (the default face, what the loading screen draws
# with before anything is downloaded); every other face downloads on demand. The only other font
# file shipped is the capability probe's specimen (fonts/probe/probe.ttf: a few letters of Noto
# Sans Arabic, which the probe renders to learn whether the front end shapes text; no text is
# drawn with it). The WOFF2 specimen was removed with the WOFF2 probe (the owner, 2026-12-09,
# #346). Paths are as the engine wheel and Bitmappy's bundle hold them.
FONT_FILE_SUFFIXES = ('.ttf', '.otf', '.woff', '.woff2')
SHIPPED_ENGINE_FONT_FILES = (
    'glitchygames/fonts/bitstream_vera/Vera.ttf',
    'glitchygames/fonts/bitstream_vera/VeraBI.ttf',
    'glitchygames/fonts/bitstream_vera/VeraBd.ttf',
    'glitchygames/fonts/bitstream_vera/VeraIt.ttf',
    'glitchygames/fonts/probe/probe.ttf',
)


def font_files(*, paths: Iterable[str]) -> list[str]:
    """Pick the font files out of a package's paths, by suffix (any case).

    Returns:
        list[str]: The font files, sorted.
    """
    return sorted(path for path in paths if path.lower().endswith(FONT_FILE_SUFFIXES))


def filled_engine_face_path(*, font_id: str) -> Path:
    """Find an engine face's file in the font cache the tests read (decision 14).

    The engine ships Vera alone (decision 12): a test that draws with another engine face reads
    it from the folder ``font-cache-fill`` filled, never from a path into the package.

    Returns:
        Path: The cached file (its first catalog file).
    """
    entry = engine_catalog().entry(font_id=font_id)
    if entry is None:
        pytest.fail(f'{font_id} is not an engine catalog entry')
    path = cached_font_path(root=require_filled_font_cache(), entry=entry, file=entry.files[0])
    if not path.is_file():
        pytest.fail(
            f'{font_id} is not in the filled font cache ({path}): run `nox -s font-cache` '
            '(glitchygames font-cache-fill), the only step that downloads'
        )
    return path


def store_filled_engine_faces(*, root: Path, font_ids: Iterable[str]) -> tuple[Path, ...]:
    """Store engine faces in a cache root of a test's own, as their downloads would.

    The one shared path for a test that needs a core face cached (decision 12: no file ships to
    copy): each face's bytes come from the filled font cache (``filled_engine_face_path``) and
    are written by the cache's own verified write (``font_cache.store_fetched``).

    Returns:
        tuple[Path, ...]: The cached files, in the order asked.
    """
    catalog = engine_catalog()
    stored: list[Path] = []
    for font_id in font_ids:
        content = filled_engine_face_path(font_id=font_id).read_bytes()
        entry = required(catalog.entry(font_id=font_id), what=font_id)
        stored.append(store_fetched(root=root, entry=entry, file=entry.files[0], content=content))
    return tuple(stored)
