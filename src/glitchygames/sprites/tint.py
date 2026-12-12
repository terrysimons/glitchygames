"""A tint: part of an ``AnimatedSprite``'s look that moves every visible pixel toward one color.

``AnimatedSprite.tint`` (None, the default, or a ``Tint``) is applied by the engine whenever it
builds ``image``: after lighting and the mirror, before the fade (``alpha``). A hit flash is a
full-strength white tint (the sprite's shape in solid white); a poisoned glow or a damage blush is
a partial one. Because the engine applies it in the lighting step too, a lit sprite flashes from
its lit colors, and a light that moves during the flash keeps it.

A tint changes only a pixel's red, green and blue, never its alpha: the image's visible pixels,
so its hitbox, are the frame's. Each channel becomes ``round(channel * (1 - strength) + tint *
strength)``; strength 1 is the tint color itself on every visible pixel. The result is a new
surface with per-pixel alpha (a colorkey frame's keyed pixels become alpha 0), so a tinted pixel
that happens to equal the colorkey never turns transparent.
"""

from __future__ import annotations

from typing import Annotated

import numpy as np
import pydantic
import pygame

# One color channel's range
ColorChannel = Annotated[int, pydantic.Field(ge=0, le=255)]


class Tint(pydantic.BaseModel):
    """A color and how far every visible pixel moves toward it (1.0: the color itself)."""

    model_config = pydantic.ConfigDict(frozen=True, extra='forbid')

    color: tuple[ColorChannel, ColorChannel, ColorChannel]
    strength: Annotated[float, pydantic.Field(ge=0.0, le=1.0)] = 1.0


def tinted(*, surface: pygame.Surface, tint: Tint) -> pygame.Surface:
    """Return a new surface: the frame with every visible pixel moved toward the tint's color.

    Args:
        surface: The frame (per-pixel alpha or a colorkey); never changed.
        tint: The color and strength.

    Returns:
        pygame.Surface: A new per-pixel alpha surface of the same size, alpha as the frame's.

    """
    # Blitting onto a clear per-pixel alpha surface copies a per-pixel alpha frame's pixels as
    # they are and leaves a colorkey frame's keyed pixels clear (alpha 0)
    result = pygame.Surface(surface.get_size(), pygame.SRCALPHA)
    result.blit(surface, (0, 0))
    channels = pygame.surfarray.pixels3d(result)
    target = np.array(tint.color, dtype=np.float64)
    moved = channels.astype(np.float64) * (1.0 - tint.strength) + target * tint.strength
    channels[...] = np.rint(moved).astype(np.uint8)
    # The pixel array locks the surface until it is released
    del channels
    return result
