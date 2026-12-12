"""Glitchy Games Engine sprite module.

Re-exports all public names from submodules for backwards compatibility.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .animated import AnimatedSprite, FrameAnchor
from .animated_interface import AnimatedSpriteInterface
from .bitmappy_sprite import (
    BitmappySprite,
    FocusableSingletonBitmappySprite,
    Singleton,
    SingletonBitmappySprite,
)
from .constants import CORE_GLYPH_COUNT, CORE_SPRITE_GLYPHS, DEFAULT_FILE_FORMAT
from .factory import SpriteFactory
from .frame import SpriteFrame
from .glyphs import SpriteGlyphLimitError, glyphs_for_color_count, sprite_glyphs
from .root_sprite import RootSprite
from .sprite import Sprite

__all__ = [
    'CORE_GLYPH_COUNT',
    'CORE_SPRITE_GLYPHS',
    'DEFAULT_FILE_FORMAT',
    'SPRITE_GLYPHS',
    'AnimatedSprite',
    'AnimatedSpriteInterface',
    'BitmappySprite',
    'FocusableSingletonBitmappySprite',
    'FrameAnchor',
    'RootSprite',
    'Singleton',
    'SingletonBitmappySprite',
    'Sprite',
    'SpriteFactory',
    'SpriteFrame',
    'SpriteGlyphLimitError',
    'glyphs_for_color_count',
]

if TYPE_CHECKING:
    # The whole glyph list, built on first use (see __getattr__)
    SPRITE_GLYPHS: str


def __getattr__(name: str) -> str:
    """Serve ``SPRITE_GLYPHS`` (the whole glyph list) on its first use, so importing stays cheap.

    Args:
        name: The attribute asked for.

    Returns:
        The glyph list, when ``name`` is ``SPRITE_GLYPHS``.

    Raises:
        AttributeError: For any other name.

    """
    if name == 'SPRITE_GLYPHS':
        return sprite_glyphs()
    message = f'module {__name__!r} has no attribute {name!r}'
    raise AttributeError(message)
