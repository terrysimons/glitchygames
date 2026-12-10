"""What this pygame build can do with fonts, probed once per process.

One fact decides how text is drawn: whether ``pygame.font`` shapes text (joins Arabic letters
through HarfBuzz via ``set_script``). It is a property of the pygame build, the same for every
game and engine context, so the answer is cached for the process.

There is no WOFF2 probe (the owner, 2026-12-09, #346): opening a WOFF2 file with
``pygame.freetype.Font`` crashed the interpreter with a segmentation fault on CircleCI's Windows
machines (Python 3.15.2), which no ``except`` can catch, so the engine never prefers WOFF2. A
crash-safe WOFF2 probe comes back with cataloging WOFF2 (plans/future-work.md).

The probe font is a subset of Noto Sans Arabic (see ``probe/OFL.txt``), listed in its own catalog
``probe/catalog.toml``, not the engine's.
"""

from __future__ import annotations

import functools
from pathlib import Path
from typing import Final

import pygame
from pydantic import BaseModel, ConfigDict

from glitchygames.fonts.catalog import load_catalog

PROBE_CATALOG_PATH: Final[Path] = Path(__file__).parent / 'probe' / 'catalog.toml'
PROBE_FONT_SIZE: Final[int] = 32
PROBE_TEXT: Final[str] = 'سلام'
PROBE_SCRIPT: Final[str] = 'Arab'
_PROBE_TEXT_COLOR: Final[tuple[int, int, int]] = (255, 255, 255)
_PROBE_ERRORS: Final[tuple[type[Exception], ...]] = (
    pygame.error,
    OSError,
    RuntimeError,
    AttributeError,
    TypeError,
    ValueError,
)


class FrontEndCapabilities(BaseModel):
    """What the running pygame build can do with fonts.

    Attributes:
        shapes_text: ``pygame.font`` joins Arabic letters (a shaped render is narrower).
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    shapes_text: bool


def probe_file_path(*, font_id: str) -> Path:
    """Find one of the probe's files through the probe's own catalog.

    Args:
        font_id: The probe entry's id (``'probe-ttf'``).

    Returns:
        Path: The bundled file's path.

    Raises:
        ValueError: If the probe catalog has no such entry or file.
    """
    catalog = load_catalog(path=PROBE_CATALOG_PATH)
    entry = catalog.entry(font_id=font_id)
    if entry is None:
        message = f'the probe catalog has no entry {font_id!r}'
        raise ValueError(message)
    for font_file in entry.files:
        path = catalog.bundled_path(file=font_file)
        if path is not None:
            return path
    message = f'the probe entry {font_id!r} has no bundled file'
    raise ValueError(message)


def _probe_text_width(*, font_path: str, shaped: bool) -> int:
    """Render the probe word at the probe size and measure it.

    Args:
        font_path: The probe's TrueType file.
        shaped: Whether to ask for Arabic shaping and right-to-left direction.

    Returns:
        int: The rendered width in pixels.
    """
    pygame.font.init()
    font = pygame.font.Font(font_path, PROBE_FONT_SIZE)
    if shaped:
        font.set_script(PROBE_SCRIPT)
        font.set_direction(pygame.DIRECTION_RTL)
    return font.render(PROBE_TEXT, antialias=True, color=_PROBE_TEXT_COLOR).get_width()


def _shapes_text() -> bool:
    """Compare the probe word's width with and without shaping.

    Returns:
        bool: True when the shaped render is narrower; False on any error.
    """
    # Found outside the try: a missing probe file is a packaging defect and must propagate.
    font_path = str(probe_file_path(font_id='probe-ttf'))
    try:
        shaped_width = _probe_text_width(font_path=font_path, shaped=True)
        unshaped_width = _probe_text_width(font_path=font_path, shaped=False)
    except _PROBE_ERRORS:
        return False
    return shaped_width < unshaped_width


@functools.cache
def front_end_capabilities() -> FrontEndCapabilities:
    """Probe the pygame build once per process.

    Returns:
        FrontEndCapabilities: Whether text is shaped.
    """
    return FrontEndCapabilities(shapes_text=_shapes_text())
