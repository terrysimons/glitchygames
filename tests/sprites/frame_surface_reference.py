"""The per-pixel frame builder AnimatedSprite used before its one-array write, as a reference.

``AnimatedSprite._create_surface_from_toml_pixels`` builds a frame's drawn surface with one numpy
write (sprite clean-up Task 5b step 2, option A). This is the same surface built pixel by pixel,
as the engine built it until then, under today's rule (only alpha 0 hides; the colorkey is
magenta unless the frame draws opaque magenta): the conservation test
(tests/test_workspace_sprite_files.py) compares the two on every repository sprite frame, and the
benchmark (tests/benchmarks/test_sprite_frame_benchmarks.py) times them.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
import pygame

from glitchygames.color import MAX_COLOR_CHANNEL_VALUE, RGBA_COMPONENT_COUNT, TRANSPARENCY_KEY_COLOR
from glitchygames.sprites.animated import AnimatedSprite
from glitchygames.sprites.pixel_utils import is_color_transparent, opaque_surface

if TYPE_CHECKING:
    from collections.abc import Sequence


def frame_surface_pixel_by_pixel(
    width: int, height: int, pixels: Sequence[tuple[int, ...]]
) -> pygame.Surface:
    """Build a frame's drawn surface one ``set_at`` per pixel.

    Returns:
        pygame.Surface: The surface.

    """
    pixels_to_draw = pixels[: width * height]
    has_translucent_pixels = any(
        len(pixel) == RGBA_COMPONENT_COUNT and 0 < pixel[3] < MAX_COLOR_CHANNEL_VALUE
        for pixel in pixels_to_draw
    )
    if has_translucent_pixels:
        surface = pygame.Surface((width, height), pygame.SRCALPHA)
        transparent_color: tuple[int, ...] = TRANSPARENCY_KEY_COLOR
    else:
        surface = opaque_surface(width, height)
        visible = np.array(
            [pixel[:3] for pixel in pixels_to_draw if not is_color_transparent(pixel)]
            or [(0, 0, 0)],
            dtype=np.uint8,
        )
        colorkey = AnimatedSprite._colorkey_for(visible=visible)
        surface.set_colorkey(colorkey)
        transparent_color = colorkey
    for pixel_index, pixel in enumerate(pixels_to_draw):
        position = (pixel_index % width, pixel_index // width)
        surface.set_at(position, transparent_color if is_color_transparent(pixel) else pixel)
    return surface


def surface_identity(surface: pygame.Surface) -> tuple[object, ...]:
    """Return what makes two frame surfaces draw the same: size, flags, key, bytes.

    Returns:
        tuple[object, ...]: The identity.

    """
    return (
        surface.get_size(),
        surface.get_flags() & pygame.SRCALPHA,
        surface.get_colorkey(),
        pygame.image.tobytes(surface, 'RGBA'),
    )
