"""The wrapper's generic loading screen: one centered progress line on a plain background.

The owner (2026-12-29): the loading screen is generic pre-work, not part of fonts. ``LoadingScreen``
is the ``LineScreen`` of the generic loader (glitchygames/loading/loader.py): the engine makes one
over the game's display surface. The font flow's prompts and reports are drawn by
``FontLoadingScreen`` (glitchygames/fonts/font_loading_screen.py), which is this screen with more
drawing added. Rules:

1. Everything is drawn on a plain, opaque background (``BACKGROUND_COLOR``) with the core face,
   Vera, through ``FontManager`` (never a face being downloaded: Vera is bundled, so it is what
   the screen can draw before anything arrives), then made opaque (glitchygames/opacity.py) and
   presented. One call is one frame.
2. A step's progress is one centered line (``draw_line``: ``Loading sounds: 3 of 12``); the
   screen shows the step that is running.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

import pygame

from glitchygames.fonts.font_manager import DEFAULT_FONT_NAME, FontManager, render_line
from glitchygames.opacity import make_opaque

if TYPE_CHECKING:
    from glitchygames.fonts.font_manager import TextFont

# Rule 1: the plain background and the text color
BACKGROUND_COLOR: Final[tuple[int, int, int]] = (16, 18, 32)
TEXT_COLOR: Final[tuple[int, int, int]] = (236, 236, 240)
# The progress line's size (points)
LINE_SIZE: Final[int] = 14


def core_font(*, size: int) -> TextFont:
    """Return Vera at a size, through FontManager (rule 1).

    Returns:
        The font.
    """
    return FontManager.text_font(
        font_config={
            'font_name': DEFAULT_FONT_NAME,
            'font_size': size,
            'font_bold': False,
            'font_italic': False,
        }
    )


class LoadingScreen:
    """The loader's line screen on one surface (rules in the module docstring)."""

    def __init__(self, *, screen: pygame.Surface) -> None:
        """Draw on ``screen``.

        Args:
            screen: The game's display surface.
        """
        self.screen = screen

    def draw_line(self, line: str) -> None:
        """Draw one step's progress line on the plain background (rule 2)."""
        self.screen.fill(BACKGROUND_COLOR)
        width, height = self.screen.get_size()
        text = render_line(font=core_font(size=LINE_SIZE), text=line, color=TEXT_COLOR)
        self.screen.blit(text, text.get_rect(center=(width // 2, height // 2)))
        self.present()

    def present(self) -> None:
        """Make the frame opaque and show it (rule 1)."""
        make_opaque(surface=self.screen)
        pygame.display.flip()
