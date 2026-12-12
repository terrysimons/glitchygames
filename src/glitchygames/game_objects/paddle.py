#!/usr/bin/env python3
"""Paddle."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Self, override

import pygame
from pygame import draw

from glitchygames.dirty_marks import mark_dirty_for_redraw
from glitchygames.game_objects.sprite_file_look import SpriteFileLook
from glitchygames.movement import Horizontal, Vertical
from glitchygames.movement.speed import Speed
from glitchygames.sprites import Sprite

if TYPE_CHECKING:
    from pathlib import Path

    from glitchygames.audio.library import Sound


# Its level is the engine's (--log-level), never set here: set at import, it outlived the command
# line's (BUGS.md #236)
log = logging.getLogger('game.paddle')


class BasePaddle[MoveT: (Horizontal, Vertical)](Sprite):
    """Base Paddle class."""

    def __init__(
        self: Self,
        axis: type[MoveT],
        speed: int,
        name: str,
        color: tuple[int, int, int],
        *,
        x: int,
        y: int,
        width: int,
        height: int,
        groups: pygame.sprite.LayeredDirty | None = None,  # type: ignore[type-arg]
        collision_sound: Sound | None = None,
        sprite_file: str | Path | None = None,
    ) -> None:
        """Initialize the paddle.

        Args:
            axis (type[MoveT]): The axis to move on.
            speed (int): The speed to move at.
            name (str): The name of the paddle.
            color (tuple[int, int, int]): The color of the paddle.
            x (int): The x position of the paddle.
            y (int): The y position of the paddle.
            width (int): The width of the paddle.
            height (int): The height of the paddle.
            groups (pygame.sprite.LayeredDirty | None): The sprite groups to add the sprite to.
            collision_sound (Sound | None): The sound a ball plays hitting this paddle (the
                game's, from its audio engine), or None for none.
            sprite_file (str | Path | None): A sprite file whose first animation the paddle draws,
                each frame scaled to the paddle's size and tinted by ``color`` (white leaves it
                as drawn), instead of a plain rectangle. The rect, size, collision and motion
                are the same either way. None draws the rectangle.

        """
        if groups is None:
            groups = pygame.sprite.LayeredDirty()  # type: ignore[type-arg]

        super().__init__(name=name, x=x, y=y, width=width, height=height, groups=groups)  # type: ignore[arg-type]

        self.use_gfxdraw = True
        self.moving = False

        # Sprite.__init__ created the image after the display was set, so it already has the
        # display's pixel format (convert() would return an equivalent copy)
        self._color = color
        self._sprite_look: SpriteFileLook | None = None
        if sprite_file is None:
            draw.rect(self.image, color, (0, 0, self.width, self.height))
        else:
            self._sprite_look = SpriteFileLook(
                sprite_file=sprite_file, size=(int(self.width), int(self.height))
            )
            self._sprite_look.draw_onto(image=self.image, tint=color)
        # The sound a ball plays hitting this paddle, None for a silent one: always there to read
        self.snd: Sound | None = collision_sound
        # Create Speed object based on axis type
        speed_obj = Speed(speed, 0) if axis is Horizontal else Speed(0, speed)
        self._move: MoveT = axis(speed_obj)

        # Sub-pixel position accumulator to prevent rounding loss at high frame rates.
        # Without this, round(speed * tiny_dt) loses fractional pixels each frame,
        # causing paddles to move slower as FPS increases.
        self._sub_pixel_x: float = float(x)
        self._sub_pixel_y: float = float(y)

        self.dirty = 1

    def _advance_sprite_look(self: Self, dt: float) -> None:
        """Play the sprite file's animation forward, redrawing the image when its frame changes.

        Does nothing for a paddle drawn as a rectangle (no sprite file).

        Args:
            dt (float): The delta time.

        """
        if self._sprite_look is not None and self._sprite_look.advance(dt):
            self._sprite_look.draw_onto(image=self.image, tint=self._color)
            mark_dirty_for_redraw(self)

    def move_horizontal(self: Self) -> None:
        """Move the paddle horizontally."""
        self.rect.x += self._move.current_speed
        mark_dirty_for_redraw(self)

    def move_vertical(self: Self) -> None:
        """Move the paddle vertically."""
        self.rect.y += self._move.current_speed
        mark_dirty_for_redraw(self)

    def is_at_bottom_of_screen(self: Self) -> bool:
        """Check if the paddle is at the bottom of the screen.

        Returns:
            bool: True if the paddle is at the bottom of the screen, False otherwise.

        """
        return self.rect.bottom >= self.screen_height

    def is_at_top_of_screen(self: Self) -> bool:
        """Check if the paddle is at the top of the screen.

        Returns:
            bool: True if the paddle is at the top of the screen, False otherwise.

        """
        return self.rect.top <= 0

    def is_at_left_of_screen(self: Self) -> bool:
        """Check if the paddle is at the left of the screen.

        Returns:
            bool: True if the paddle is at the left of the screen, False otherwise.

        """
        screen_rect = self.screen.get_rect()
        return self.rect.left + self._move.current_speed < screen_rect.left

    def is_at_right_of_screen(self: Self) -> bool:
        """Check if the paddle is at the right of the screen.

        Returns:
            bool: True if the paddle is at the right of the screen, False otherwise.

        """
        screen_rect = self.screen.get_rect()
        return self.rect.right + self._move.current_speed > screen_rect.right


class HorizontalPaddle(BasePaddle[Horizontal]):
    """Horizontal Paddle."""

    def __init__(
        self: Self,
        name: str,
        size: tuple[int, int],
        position: tuple[int, int],
        color: tuple[int, int, int],
        speed: int,
        *,
        groups: pygame.sprite.LayeredDirty | None = None,  # type: ignore[type-arg]
        collision_sound: Sound | None = None,
        sprite_file: str | Path | None = None,
    ) -> None:
        """Initialize the horizontal paddle.

        Args:
            name (str): The name of the paddle.
            size (tuple[int, int]): The size of the paddle.
            position (tuple[int, int]): The position of the paddle.
            color (tuple[int, int, int]): The color of the paddle.
            speed (int): The speed to move at.
            groups (pygame.sprite.LayeredDirty | None): The sprite groups to add the sprite to.
            collision_sound (Sound | None): The sound a ball plays hitting this paddle (the
                game's, from its audio engine), or None for none.
            sprite_file (str | Path | None): A sprite file whose first animation the paddle draws,
                each frame scaled to the paddle's size and tinted by ``color`` (white leaves it
                as drawn), instead of a plain rectangle. The rect, size, collision and motion
                are the same either way. None draws the rectangle.

        """
        if groups is None:
            groups = pygame.sprite.LayeredDirty()  # type: ignore[type-arg]
        super().__init__(  # type: ignore[arg-type]
            Horizontal,
            speed,
            name,
            color,
            x=position[0],
            y=position[1],
            width=size[0],
            height=size[1],
            groups=groups,
            collision_sound=collision_sound,
            sprite_file=sprite_file,
        )

    def _clamp_to_screen(self: Self) -> None:
        """Keep the paddle on screen, stopping it at an edge (so it does not bounce)."""
        screen_rect = self.screen.get_rect()
        if self.rect.x < 0:
            self.rect.x = 0
            self._sub_pixel_x = 0.0
            self.stop()
        elif self.rect.x + self.rect.width > screen_rect.right:
            self.rect.x = screen_rect.right - self.rect.width
            self._sub_pixel_x = float(self.rect.x)
            self.stop()

    def left(self: Self) -> None:
        """Move left."""
        self._move.left()
        mark_dirty_for_redraw(self)

    def right(self: Self) -> None:
        """Move right."""
        self._move.right()
        mark_dirty_for_redraw(self)

    def stop(self: Self) -> None:
        """Stop moving."""
        self._move.stop()
        mark_dirty_for_redraw(self)

    def speed_up(self: Self) -> None:
        """Speed up."""
        self._move.speed.speed_up_horizontal()
        self._move.current_speed = self._move.speed.x

    @override
    def dt_tick(self: Self, dt: float) -> None:
        """Update the horizontal paddle with delta time.

        Args:
            dt (float): The delta time.

        """
        # Sub-pixel tracking: accumulate float, round for rect
        movement = self._move.get_movement_with_dt(dt)
        self._sub_pixel_x += movement
        self.rect.x = round(self._sub_pixel_x)
        self._advance_sprite_look(dt)
        # Clamped here, in game logic, so the frame's collision sees the paddle on screen
        # (update() runs in the render phase, after collision: the pose rule, CLAUDE.md)
        self._clamp_to_screen()
        mark_dirty_for_redraw(self)


class VerticalPaddle(BasePaddle[Vertical]):
    """Vertical Paddle."""

    def __init__(
        self: Self,
        name: str,
        size: tuple[int, int],
        position: tuple[int, int],
        color: tuple[int, int, int],
        speed: int,
        *,
        groups: pygame.sprite.LayeredDirty | None = None,  # type: ignore[type-arg]
        collision_sound: Sound | None = None,
        sprite_file: str | Path | None = None,
    ) -> None:
        """Initialize the vertical paddle.

        Args:
            name (str): The name of the paddle.
            size (tuple[int, int]): The size of the paddle.
            position (tuple[int, int]): The position of the paddle.
            color (tuple[int, int, int]): The color of the paddle.
            speed (int): The speed to move at.
            groups (pygame.sprite.LayeredDirty | None): The sprite groups to add the sprite to.
            collision_sound (Sound | None): The sound a ball plays hitting this paddle (the
                game's, from its audio engine), or None for none.
            sprite_file (str | Path | None): A sprite file whose first animation the paddle draws,
                each frame scaled to the paddle's size and tinted by ``color`` (white leaves it
                as drawn), instead of a plain rectangle. The rect, size, collision and motion
                are the same either way. None draws the rectangle.

        """
        if groups is None:
            groups = pygame.sprite.LayeredDirty()  # type: ignore[type-arg]

        super().__init__(  # type: ignore[arg-type]
            Vertical,
            speed,
            name,
            color,
            x=position[0],
            y=position[1],
            width=size[0],
            height=size[1],
            groups=groups,
            collision_sound=collision_sound,
            sprite_file=sprite_file,
        )

    def _clamp_to_screen(self: Self) -> None:
        """Keep the paddle on screen, stopping it at an edge (so it does not bounce)."""
        if self.rect.y < 0:
            self.rect.y = 0
            self._sub_pixel_y = 0.0
            self.stop()
        elif self.rect.y + self.rect.height > self.screen_height:
            self.rect.y = self.screen_height - self.rect.height
            self._sub_pixel_y = float(self.rect.y)
            self.stop()

    def up(self: Self) -> None:
        """Move up."""
        self._move.up()
        mark_dirty_for_redraw(self)

    def down(self: Self) -> None:
        """Move down."""
        self._move.down()
        mark_dirty_for_redraw(self)

    def stop(self: Self) -> None:
        """Stop moving."""
        self._move.stop()
        mark_dirty_for_redraw(self)

    def speed_up(self: Self) -> None:
        """Speed up."""
        self._move.speed.speed_up_vertical()
        self._move.current_speed = self._move.speed.y

    @override
    def dt_tick(self: Self, dt: float) -> None:
        """Update the vertical paddle with delta time.

        Args:
            dt (float): The delta time.

        """
        # Sub-pixel tracking: accumulate float, round for rect
        movement = self._move.get_movement_with_dt(dt)
        self._sub_pixel_y += movement
        self.rect.y = round(self._sub_pixel_y)
        self._advance_sprite_look(dt)
        # Clamped here, in game logic, so the frame's collision sees the paddle on screen
        # (update() runs in the render phase, after collision: the pose rule, CLAUDE.md)
        self._clamp_to_screen()
        mark_dirty_for_redraw(self)
