"""The one rule for whether a sprite of a given size fits the canvas area.

The New dialog and every way a sprite file comes in (the Load dialog, a drop, a PNG conversion, an
AI answer, ``--file``) ask this module, so they refuse the same sizes
(bugs/2026-12-17-a-load-did-not-refuse-a-sprite-too-large-for-the-canvas-area.md).
"""

from __future__ import annotations

# Space the editor keeps below the canvas (sliders and the color well) and above it (the menu bar)
BOTTOM_MARGIN = 80
MENU_BAR_HEIGHT = 24

# The widest the canvas area is drawn, in screen pixels (the New dialog's own cap, BUGS.md #176)
CANVAS_AREA_MAXIMUM_WIDTH = 350


def available_canvas_height(*, screen_height: int) -> int:
    """Return the screen height left for the canvas below the menu bar and above the sliders.

    Args:
        screen_height: The scene's screen height in screen pixels.

    Returns:
        The height in screen pixels.

    """
    return screen_height - BOTTOM_MARGIN - MENU_BAR_HEIGHT


def available_canvas_width(*, screen_width: int) -> int:
    """Return the screen width left for the canvas: half of the screen.

    Args:
        screen_width: The scene's screen width in screen pixels.

    Returns:
        The width in screen pixels.

    """
    return screen_width // 2


def pixel_size_that_fits(
    *, sprite_width: int, sprite_height: int, screen_width: int, screen_height: int
) -> int:
    """Return the largest whole pixel size at which the sprite fits the canvas area.

    Args:
        sprite_width: The sprite's width in sprite pixels (positive).
        sprite_height: The sprite's height in sprite pixels (positive).
        screen_width: The scene's screen width in screen pixels.
        screen_height: The scene's screen height in screen pixels.

    Returns:
        Screen pixels per sprite pixel; 0 when even 1 does not fit: such a sprite is refused.

    """
    return min(
        available_canvas_height(screen_height=screen_height) // sprite_height,
        available_canvas_width(screen_width=screen_width) // sprite_width,
        CANVAS_AREA_MAXIMUM_WIDTH // sprite_width,
    )


def too_large_message(*, size: str) -> str:
    """Return what the user is told when a size does not fit the canvas area.

    Args:
        size: The size as the user knows it ('512x512').

    Returns:
        The message.

    """
    return f"Can't make a canvas of '{size}': too large to fit; try a smaller size, e.g. 32x32"
