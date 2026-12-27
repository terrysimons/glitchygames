#!/usr/bin/env python3
"""Game interfaces for sprites and scenes."""

from __future__ import annotations

from typing import TYPE_CHECKING, Self

if TYPE_CHECKING:
    import pygame


class SpriteInterface:
    """Sprite interface."""

    def update_nested_sprites(self: Self) -> None:
        """Update the nested sprites.

        Returns:
            None

        """

    def update(self: Self) -> None:
        """Update the sprite.

        Returns:
            None

        """

    def render(self: Self, screen: pygame.Surface) -> None:
        """Render the sprite.

        Args:
            screen (pygame.Surface): The screen to render to.

        Returns:
            None

        """


class SceneInterface:
    """Scene interface."""

    def switch_to_scene(self: Self, next_scene: SceneInterface | None) -> None:
        """Switch to the next scene.

        Inside an event handler the switch waits until that event is over: the code after this
        call still sees the old active scene. Anywhere else it happens at once.

        Args:
            next_scene (SceneInterface | None): The next scene, or None to end the run (after
                the frame in progress, if any).

        Returns:
            None

        """

    def terminate(self: Self) -> None:
        """End the run: after the frame in progress, or at once between frames.

        Returns:
            None

        """

    def play(self: Self) -> None:
        """Play the scene.

        Returns:
            None

        """

    def pause(self: Self) -> None:
        """Pause the scene.

        Returns:
            None

        """
