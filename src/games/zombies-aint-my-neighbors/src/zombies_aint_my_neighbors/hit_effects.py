"""How a sprite is shown: its frame (mirrored when it faces right), a white flash, a fade.

``show_frame`` is the one place a kid, a monster or a held prop takes its image: the engine's
frame with its look (``AnimatedSprite.mirrored``), so the mirror, the hitbox and the lighting
agree. The engine shares a mirrored frame between every sprite drawing it, so four kids facing
right flip each frame once between them.

Feature plan 6 (plans/2026-11-15-zombies-aint-my-neighbors-6-channel-changer.md): a struck zombie
or TV flashes white for 0.05 s, and a crumbled zombie's slippers fade out. Both make new
surfaces from the frame as the engine shows it (``drawn_frame_with_look``, mirrored included)
and never change the engine's cached one.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

import pygame

if TYPE_CHECKING:
    from glitchygames.sprites import AnimatedSprite

WHITE: Final = (255, 255, 255, 255)
CLEAR: Final = (0, 0, 0, 0)


def show_frame(*, sprite: AnimatedSprite, mirrored: bool) -> None:
    """Show an animated sprite's current frame as the engine draws it, mirrored when asked.

    Sets the engine's ``mirrored`` (the image, hitbox and lighting follow it) and puts back the
    engine's image when a flash or a fade had replaced it.

    Args:
        sprite: The sprite, its animation already advanced this frame.
        mirrored: Whether to show the frame flipped left to right.

    """
    sprite.mirrored = mirrored
    image = sprite.drawn_frame_with_look()
    if sprite.image is not image:
        sprite.image = image
        sprite.dirty = 1


def white_silhouette(surface: pygame.Surface) -> pygame.Surface:
    """Return a frame's shape in solid white, clear everywhere it is clear.

    Args:
        surface: The frame (per-pixel alpha or a colour key: the mask reads either).

    Returns:
        A new surface with per-pixel alpha.

    """
    return pygame.mask.from_surface(surface).to_surface(setcolor=WHITE, unsetcolor=CLEAR)


def faded(surface: pygame.Surface, *, alpha: int) -> pygame.Surface:
    """Return a copy of a frame drawn at an opacity.

    Args:
        surface: The frame.
        alpha: 0 (invisible) to 255 (as drawn).

    Returns:
        A new surface.

    """
    copy = surface.copy()
    copy.set_alpha(alpha)
    return copy
