"""What this pygame build can do with fonts, probed once per process.

Two facts decide how text is drawn: whether the build opens WOFF2 files, and whether
``pygame.font`` shapes text (joins Arabic letters through HarfBuzz via ``set_script``). Both are
properties of the pygame build, the same for every game and engine context, so the answer is
cached for the process. The probe font is a subset of Noto Sans Arabic (see ``probe/OFL.txt``),
listed in its own catalog ``probe/catalog.toml``, not the engine's.
"""

from __future__ import annotations

import functools
from pathlib import Path
from typing import Final

import pygame
import pygame.freetype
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
        loads_woff2: Both ``pygame.font`` and ``pygame.freetype`` open a WOFF2 file.
        shapes_text: ``pygame.font`` joins Arabic letters (a shaped render is narrower).
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    loads_woff2: bool
    shapes_text: bool


def probe_file_path(*, font_id: str) -> Path:
    """Find one of the probe's files through the probe's own catalog.

    Args:
        font_id: ``'probe-ttf'`` or ``'probe-woff2'``.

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


def _open_woff2(*, woff2_path: str) -> None:
    """Open the probe's WOFF2 file in both renderers (a refusal raises, uncaught here).

    Args:
        woff2_path: The probe's WOFF2 file.
    """
    pygame.font.init()
    pygame.freetype.init()
    pygame.font.Font(woff2_path, PROBE_FONT_SIZE)
    pygame.freetype.Font(woff2_path, PROBE_FONT_SIZE)


def _loads_woff2() -> bool:
    """Say whether both renderers open the probe's WOFF2 file.

    Returns:
        bool: True when neither renderer raises.
    """
    # Found outside the try: a missing probe file is a packaging defect and must propagate.
    woff2_path = str(probe_file_path(font_id='probe-woff2'))
    try:
        _open_woff2(woff2_path=woff2_path)
    except _PROBE_ERRORS:
        return False
    return True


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
        FrontEndCapabilities: Whether WOFF2 loads and whether text is shaped.
    """
    return FrontEndCapabilities(loads_woff2=_loads_woff2(), shapes_text=_shapes_text())
