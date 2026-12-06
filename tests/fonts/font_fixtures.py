"""Support module: the test fixture fonts for the shaping scripts.

Four Noto script faces (Fontsource script subsets, SIL OFL 1.1) live beside their catalog in
``tests/fonts/fixtures/``. This module is not a test file: pytest collects only ``test_*.py``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Final

from glitchygames.fonts.catalog import FontCatalog, load_catalog

FIXTURE_CATALOG_PATH: Final[Path] = Path(__file__).parent / 'fixtures' / 'catalog.toml'


def fixture_catalog() -> FontCatalog:
    """Load the fixture catalog.

    Returns:
        FontCatalog: The catalog read from ``FIXTURE_CATALOG_PATH``.
    """
    return load_catalog(path=FIXTURE_CATALOG_PATH)


def fixture_font_path(*, font_id: str) -> Path:
    """Find a fixture font's bundled file.

    Args:
        font_id: The fixture catalog id, such as ``'noto-sans-arabic-regular'``.

    Returns:
        Path: The font file's path.

    Raises:
        ValueError: If the id is not in the fixture catalog or has no bundled file.
    """
    catalog = fixture_catalog()
    entry = catalog.entry(font_id=font_id)
    if entry is None:
        message = f'no fixture font {font_id!r} in {FIXTURE_CATALOG_PATH}'
        raise ValueError(message)
    for font_file in entry.files:
        path = catalog.bundled_path(file=font_file)
        if path is not None:
            return path
    message = f'fixture font {font_id!r} has no bundled file'
    raise ValueError(message)
