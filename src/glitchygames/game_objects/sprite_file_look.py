"""The look a paddle or a ball takes from a sprite file instead of a drawn rectangle or circle.

A game object (``VerticalPaddle``, ``BallSprite``) is given an optional ``sprite_file``. This module
loads that file's first animation, scales every frame to exactly the object's size, and plays the
frames by the object's own ``dt_tick`` time, so the object's rect, size, collision shape and
motion are the ones it has without a file: only the pixels it draws differ.

An object given no file never makes a ``SpriteFileLook``, and draws exactly as it always did.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Self

import pygame

from glitchygames.color import WHITE
from glitchygames.sprites import SpriteFactory

if TYPE_CHECKING:
    from pathlib import Path


class SpriteFileLook:
    """A sprite file's first animation, scaled to an object's size and played by its dt.

    The sprite file's first animation is the look; its frames keep their own durations, and the
    animation loops. Each frame is multiplied by a tint (white leaves it as drawn), so an object
    that takes a color (a ball's, a paddle's) colors the sprite's light and dark pixels alike.
    """

    def __init__(self: Self, *, sprite_file: str | Path, size: tuple[int, int]) -> None:
        """Load the file and scale its first animation's frames to the size.

        Args:
            sprite_file: The sprite file (TOML) to draw.
            size: The (width, height) every frame is scaled to: the object's own size.

        """
        sprite = SpriteFactory.load_sprite(filename=str(sprite_file))
        animation_name = sprite.animation_names[0]
        frame_count = len(sprite.frames[animation_name])

        self._frame_surfaces: list[pygame.Surface] = []
        self._frame_durations: list[float] = []
        sprite.set_animation(animation_name)
        for frame_index in range(frame_count):
            sprite.set_frame(frame_index)
            # Per-pixel alpha, so a frame whose transparency is a colorkey (the sprite format's
            # magenta) stays transparent when tinted: a tinted key color would no longer match
            surface = sprite.unlit_frame_surface().convert_alpha()
            if surface.get_size() != size:
                surface = pygame.transform.scale(surface, size)
            self._frame_surfaces.append(surface)
            self._frame_durations.append(sprite.get_frame(animation_name, frame_index).duration)

        self._frame_index = 0
        self._seconds_into_frame = 0.0

    @property
    def frame_index(self: Self) -> int:
        """The index of the frame being drawn.

        Returns:
            int: The index, from 0.

        """
        return self._frame_index

    @property
    def frame_count(self: Self) -> int:
        """How many frames the look has.

        Returns:
            int: The count.

        """
        return len(self._frame_surfaces)

    def advance(self: Self, dt: float) -> bool:
        """Play the animation forward by dt seconds, looping at its end.

        Args:
            dt: The seconds to advance.

        Returns:
            bool: True if the frame to draw changed.

        """
        if self.frame_count == 1:
            return False
        previous_index = self._frame_index
        self._seconds_into_frame += dt
        # A frame with no duration would never end: step past it rather than spin
        while self._seconds_into_frame >= self._frame_durations[self._frame_index] > 0:
            self._seconds_into_frame -= self._frame_durations[self._frame_index]
            self._frame_index = (self._frame_index + 1) % self.frame_count
        return self._frame_index != previous_index

    def draw_onto(self: Self, *, image: pygame.Surface, tint: tuple[int, int, int] = WHITE) -> None:
        """Draw the current frame over the whole image, tinted.

        The image is first filled with its colorkey (black when it has none), so the frame's
        transparent pixels leave the image transparent where the image uses a colorkey.

        Args:
            image: The object's image, the same size as the frames.
            tint: The color every pixel is multiplied by; white leaves the frame as drawn.

        """
        frame_surface = self._frame_surfaces[self._frame_index]
        if tint != WHITE:
            frame_surface = frame_surface.copy()
            frame_surface.fill((*tint, 255), special_flags=pygame.BLEND_RGBA_MULT)
        colorkey = image.get_colorkey()
        image.fill(colorkey if colorkey is not None else (0, 0, 0))
        image.blit(frame_surface, (0, 0))
