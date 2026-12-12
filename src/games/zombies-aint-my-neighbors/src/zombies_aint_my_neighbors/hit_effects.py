"""How a sprite is shown: its frame (mirrored when it faces right), a white flash, a fade.

``show_frame`` is the one place a kid, a monster or a held prop sets how its frame is shown: the
engine's look (``AnimatedSprite.mirrored``, ``tint`` and ``alpha``), so the mirror, the hitbox
and the lighting agree. The engine shares a mirrored frame between every sprite drawing it, so
four kids facing right flip each frame once between them.

Feature plan 6 (plans/2026-11-15-zombies-aint-my-neighbors-6-channel-changer.md): a struck zombie
or TV flashes white for 0.05 s (``WHITE_FLASH``, a full-strength white tint), and a crumbled
zombie's slippers fade out (``alpha``). Both are part of the look, which the engine applies
after lighting (in its lighting step, just before the repaint), so in a lit scene the flash and
the fade compose on the lit frame and a light moving meanwhile keeps them.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from glitchygames.sprites.tint import Tint

if TYPE_CHECKING:
    from glitchygames.sprites import AnimatedSprite

# A hit flash: every visible pixel white, the clear ones clear
WHITE_FLASH: Final = Tint(color=(255, 255, 255))
# A fully opaque sprite's alpha
OPAQUE: Final = 255


def show_frame(
    *,
    sprite: AnimatedSprite,
    mirrored: bool,
    tint: Tint | None = None,
    alpha: int | None = None,
) -> None:
    """Show an animated sprite's current frame with its look: mirrored, flashed, faded.

    One call to the engine's ``set_look``: the image is rebuilt once, and only when a part
    changed.

    Args:
        sprite: The sprite, its animation already advanced this frame.
        mirrored: Whether to show the frame flipped left to right.
        tint: A flash (``WHITE_FLASH``), or None for the frame's own colors.
        alpha: A fade from 0 to 255, or None for the frame as drawn.

    """
    sprite.set_look(mirrored=mirrored, tint=tint, alpha=alpha)


def fade_alpha(*, left: float) -> int:
    """Return the alpha for the part of a fade still left (1.0: opaque, 0.0: gone).

    Args:
        left: The share of the fade left; clamped to 0-1, so a frame past the fade's end is 0.

    Returns:
        An int from 0 to 255.

    """
    return round(OPAQUE * min(1.0, max(0.0, left)))
