"""The face both games and the title screen draw their text in: Tiny5, from the game's own catalog.

Tiny5 (Stefan Schmidt, OFL-1.1) is a small proportional pixel face on an 8-pixel grid (eight
font pixels per em, capitals five tall), chosen by the owner on 2026-12-07 because its pixels
land on whole screen pixels at every multiple of 8. It is not bundled: the game's catalog
(``fonts/catalog.toml`` beside this module) pins its Fontsource file by URL and SHA-256 and its
license text and copyright line, and the engine downloads it on the first launch, before the
game is built (the loading screen), then reads it from the font cache.

Each entry's scene class declares it (``Scene.FONTS``, with Vera), names it for the engine's pause
and game-over screens (``Scene.SCREEN_FONT``) and names this package as the one holding the
catalog (``Scene.FONT_CATALOG_PACKAGE``), so the launcher, both editions and their replays read one
catalog. ``game_font`` names the package to the font lookup too, so a scene built with no engine
running (a test, a screenshot tool) still draws Tiny5. When Tiny5 cannot be had, under
``--missing-fonts fallback``, the pixel role's fallback chain draws its text in Press Start 2P; that
face is not declared, so it is never required (once the engine stops bundling it, a failed
download of a face the game does not draw must not refuse the start). A recording pins Tiny5 in
its header, and ``font-credits`` lists it. Every size the game asks for is a multiple of 8; text
is drawn at its real size through the font call, never scaled as an image.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from glitchygames.fonts import FontManager
from glitchygames.fonts.font_manager import relative_font_size

if TYPE_CHECKING:
    from glitchygames.fonts.font_manager import TextFont

# The game catalog's id of the game's face
GAME_FONT_ID: Final = 'tiny5-regular'
# Every face the game declares (Scene.FONTS): its own and the engine's Vera. Not Press Start 2P,
# the pixel role's fallback for Tiny5: the chain finds it undeclared
GAME_FONTS: Final = (GAME_FONT_ID, 'vera')
# The package holding the game's own font catalog (fonts/catalog.toml beside this module): every
# entry's scene class names it (Scene.FONT_CATALOG_PACKAGE), as the launcher, the classic edition
# and Papyrus are each in a package of their own
GAME_FONT_CATALOG_PACKAGE: Final = __name__.partition('.')[0]


def game_font(*, size: int) -> TextFont:
    """Return the game's face at a size, scaled by --font-size and --font-dpi as the engine's is.

    The font is the engine's cached one for this configuration (asking again returns the same
    font). The lookup reads this package's catalog whether or not an engine runs the game.
    --font-bold and --font-italic reach it as they reach every catalog face other than Vera's
    (synthetic bold and slant).

    Args:
        size: The size at the default --font-size: a multiple of 8, the face's grid.

    Returns:
        The font.

    """
    return FontManager.text_font(
        font_config={
            'font_name': GAME_FONT_ID,
            'font_size': relative_font_size(size=size),
            'game_package': GAME_FONT_CATALOG_PACKAGE,
        }
    )
