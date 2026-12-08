"""The face both games and the title screen draw their text in: Press Start 2P.

Each scene declares it (``Scene.FONTS``), so the engine's font path runs for it: the wrapper's
loading screen fetches it when it is not cached, a recording pins it in its header, and
``font-credits`` lists it. The face is drawn on an 8-pixel grid, so every size the game asks
for is a multiple of 8; text is drawn at its real size through the font call, never scaled as
an image.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from glitchygames.fonts import FontManager
from glitchygames.fonts.font_manager import relative_font_size

if TYPE_CHECKING:
    from glitchygames.fonts.font_manager import TextFont

# The engine catalog's id of the game's face (an engine core face)
GAME_FONT_ID: Final = 'press-start-2p-regular'
# The package holding the game's own font catalog (fonts/catalog.toml beside this module): every
# entry's scene class names it (Scene.FONT_CATALOG_PACKAGE), as the launcher, the classic edition
# and Papyrus are each in a package of their own
GAME_FONT_CATALOG_PACKAGE: Final = __name__.partition('.')[0]


def game_font(*, size: int) -> TextFont:
    """Return the game's face at a size, scaled by --font-size and --font-dpi as the engine's is.

    The font is the engine's cached one for this configuration (asking again returns the same
    font). --font-bold and --font-italic reach it as they reach every catalog face other than
    Vera's (synthetic bold and slant).

    Args:
        size: The size at the default --font-size: a multiple of 8, the face's grid.

    Returns:
        The font.

    """
    return FontManager.text_font(
        font_config={'font_name': GAME_FONT_ID, 'font_size': relative_font_size(size=size)}
    )
