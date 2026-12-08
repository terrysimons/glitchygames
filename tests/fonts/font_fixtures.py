"""Support module: the test fixture fonts for the shaping scripts, and an altered engine Vera.

Four Noto script faces (Fontsource script subsets, SIL OFL 1.1) live beside their catalog in
``tests/fonts/fixtures/``. ``engine_catalog_with_only_an_altered_vera`` builds an engine catalog
whose Vera fails its hash, for the tests of a damaged font file. This module is not a test file:
pytest collects only ``test_*.py``.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Final, cast

import pygame

from glitchygames.checks import required
from glitchygames.fonts import FontManager
from glitchygames.fonts.capabilities import FrontEndCapabilities
from glitchygames.fonts.catalog import (
    ENGINE_CATALOG_PATH,
    FontCatalog,
    engine_catalog,
    load_catalog,
)

if TYPE_CHECKING:
    from pytest_mock import MockerFixture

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


def engine_catalog_with_only_an_altered_vera(*, folder: Path) -> FontCatalog:
    """Make an engine catalog of Vera alone, its file's first byte flipped.

    Returns:
        FontCatalog: The catalog, beside a copy of Vera's folder.
    """
    shutil.copytree(ENGINE_CATALOG_PATH.parent / 'bitstream_vera', folder / 'bitstream_vera')
    vera_file = folder / 'bitstream_vera' / 'Vera.ttf'
    content = bytearray(vera_file.read_bytes())
    content[0] ^= 0xFF
    vera_file.write_bytes(bytes(content))
    vera = required(engine_catalog().entry(font_id='vera'), what='Vera')
    return FontCatalog(directory=folder, fonts=(vera,))


def patch_shaping_capabilities(*, mocker: MockerFixture, shapes_text: bool) -> None:
    """Make the front end's capabilities say whether this build shapes text.

    Args:
        mocker: The test's mocker.
        shapes_text: What the capabilities answer for shaping.
    """
    mocker.patch(
        'glitchygames.fonts.shaping.front_end_capabilities',
        return_value=FrontEndCapabilities(loads_woff2=True, shapes_text=shapes_text),
    )


def font_manager_pygame_font(
    *, mocker: MockerFixture, font_path: Path, size: int
) -> pygame.font.Font:
    """Ask FontManager for its pygame.font font of a file, as for a catalog name resolving to it.

    Args:
        mocker: The test's mocker (the name resolves to the file only while the font is made).
        font_path: The font file.
        size: The size in points (at the test harness's 72 dpi, pygame.font's size).

    Returns:
        The font, which FontManager knows the file of (``font_file_of``).
    """
    resolving = mocker.patch(
        'glitchygames.fonts.font_manager.bundled_font_path', return_value=font_path
    )
    try:
        font = FontManager.pygame_font(
            font_config={'font_name': f'fixture-{font_path.stem}', 'font_size': size}
        )
    finally:
        mocker.stop(resolving)
    return cast('pygame.font.Font', font)


def surface_pixels(*, surface: pygame.Surface, area: pygame.Rect | None = None) -> bytes:
    """Give a surface's pixels (or an area's) as RGBA bytes, to compare two drawings exactly.

    Args:
        surface: The surface.
        area: The part to read (None: all of it).

    Returns:
        The pixels, row by row.
    """
    part = surface if area is None else surface.subsurface(area)
    return pygame.image.tobytes(part, 'RGBA')


def ink_pixels(*, surface: pygame.Surface) -> tuple[tuple[int, int], bytes]:
    """Give a transparent-backed drawing's ink: its size and pixels, wherever it was placed.

    Args:
        surface: A surface with per-pixel alpha whose background is fully transparent.

    Returns:
        The size of the smallest rectangle holding every pixel with any alpha, and its pixels.
    """
    bounds = surface.get_bounding_rect()
    return bounds.size, surface_pixels(surface=surface, area=bounds)
