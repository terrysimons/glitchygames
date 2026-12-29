"""Visible-pixel bounds of sprite images, used to trim hitboxes to what is drawn.

By default a sprite without a TOML hitbox collides as the smallest rect that contains its
image's visible pixels (per-pixel alpha and colorkey are both honoured), not as the whole
image. A sprite opts out with a ``TRIM_TRANSPARENT_HITBOX = False`` attribute on its class
or instance.

Bounds are measured on every call, never cached per surface: several games (Brave Adventurer,
Clockwork Keep) create a blank image and redraw each frame's pose into that same surface, so
a per-surface cache would keep the blank or first pose. AnimatedSprite frames, whose surfaces
do not change, cache their bounds per frame, and a frame still sharing a compile's surface
keeps them with the compile (see SpriteFrame.opaque_bounds). A sprite whose one image is drawn
once and never again declares ``IMAGE_IS_FIXED = True`` (RootSprite): its bounds are measured once
(``sprite_opaque_bounds``) and kept while ``image`` is the same surface. Under
GLITCHYGAMES_CHECK_FIXED_IMAGES=1 (the test harness sets it) a draw into such an image raises.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import pygame


def opaque_bounds(image: pygame.Surface) -> pygame.Rect:
    """Return the rect of an image's visible pixels, relative to its top-left corner.

    Pixels that are fully transparent (alpha 0, or equal to the colorkey) are trimmed. An
    image with no visible pixels returns its full rect, so invisible trigger sprites (and
    images not drawn yet) keep their area. Measured on every call: about 1 us for 20x20,
    8 us for 64x64 and 1 ms for 800x600.

    Args:
        image (pygame.Surface): The sprite image.

    Returns:
        pygame.Rect: A new rect (callers may mutate it).

    """
    visible_bounds = image.get_bounding_rect()
    if visible_bounds.width == 0 or visible_bounds.height == 0:
        return image.get_rect()
    return visible_bounds


def sprite_opaque_bounds(sprite: object, *, image: pygame.Surface) -> pygame.Rect:
    """Return the visible-pixel bounds of a sprite's image: kept if it declared the image fixed.

    A sprite that says ``IMAGE_IS_FIXED = True`` (``RootSprite``) has them measured once; any
    other sprite, with no such declaration, is measured on every call (see ``opaque_bounds``).

    Args:
        sprite (object): The sprite whose image it is.
        image (pygame.Surface): The sprite's image.

    Returns:
        pygame.Rect: A new rect (callers may mutate it).

    """
    # Looked up by name: any object with an image is a sprite here, a plain stand-in included.
    # The declaration is read first, a plain attribute read: a sprite that does not make it (most
    # do not) is never asked for fixed bounds, which would be a call to be told "not fixed" on
    # every hitbox of every frame (bugs/2026-12-28-small-scenes-paid-for-the-speed-round.md)
    if getattr(sprite, 'IMAGE_IS_FIXED', False):
        fixed_bounds_of = getattr(sprite, 'fixed_image_opaque_bounds', None)
        if fixed_bounds_of is not None:
            fixed_bounds = fixed_bounds_of()
            if fixed_bounds is not None:
                return fixed_bounds
    return opaque_bounds(image)


def trims_transparent_hitbox(sprite: object) -> bool:
    """Whether a sprite's default hitbox is trimmed to its image's visible pixels.

    Reads the sprite's ``TRIM_TRANSPARENT_HITBOX`` attribute (instance or class); a sprite
    without it trims.

    Args:
        sprite (object): The sprite (only its attribute is read).

    Returns:
        bool: True unless the sprite opts out.

    """
    # Looked up by name: the opt-out is optional on any sprite, of any class
    return bool(getattr(sprite, 'TRIM_TRANSPARENT_HITBOX', True))
