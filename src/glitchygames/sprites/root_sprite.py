"""Root sprite class for Glitchy Games Engine.

This module contains the base RootSprite class that all Glitchy Games sprites
inherit from.
"""

from __future__ import annotations

import logging
import os
from typing import TYPE_CHECKING, Any, ClassVar, Self, cast, override

import pygame

from glitchygames.collision.bounds import opaque_bounds
from glitchygames.events import KeyboardEvents, MouseEvents
from glitchygames.hit_test_rects import note_rect_replaced
from glitchygames.interfaces import SpriteInterface

if TYPE_CHECKING:
    from glitchygames.events.base import (
        HashableEvent,
        KeyEvent,
        MouseButtonEvent,
        MouseMotionEvent,
        MouseWheelEvent,
    )

LOG = logging.getLogger('game.sprites')

# Set to "1" (the test harness does) and every use of a declared-fixed image first checks that the
# pixels are still the ones the engine measured: a draw into it raises FixedImageChangedError.
# Read at each use, never at import. Off for players: the check hashes the whole image.
FIXED_IMAGE_CHECK_VARIABLE = 'GLITCHYGAMES_CHECK_FIXED_IMAGES'


def _pixel_fingerprint(image: pygame.Surface) -> int:
    """A number that changes when the image's pixels (or size) do.

    Args:
        image (pygame.Surface): The image.

    Returns:
        int: The hash of its size and its RGBA bytes.

    """
    return hash((image.get_size(), pygame.image.tobytes(image, 'RGBA')))


class FixedImageChangedError(RuntimeError):
    """A sprite that declared its image fixed (``IMAGE_IS_FIXED``) was drawn into."""


class RootSprite(MouseEvents, KeyboardEvents, SpriteInterface, pygame.sprite.DirtySprite):  # ruff: ignore[too-many-public-methods]
    """A root sprite class.  All Glitchy Games sprites inherit from this class.

    It carries the mouse and keyboard protocols, every handler silent unless a subclass overrides
    it, so the engine's dispatchers can call any handler on any sprite
    (tests/test_sprite_classes_are_root_sprites.py keeps every sprite class on it).
    """

    log = LOG
    # The sprite's image is drawn once and its pixels never change afterwards: the engine then
    # works out what depends only on the image (the visible-pixel bounds its hitbox uses) once.
    # Assigning a new surface to ``image`` is always allowed and starts over. Drawing into the
    # surface is a breach, caught under GLITCHYGAMES_CHECK_FIXED_IMAGES (FixedImageChangedError).
    # A sprite that redraws its pose into one surface (Brave's player, Clockwork's Tinker) never
    # says True
    IMAGE_IS_FIXED: ClassVar[bool] = False
    # Whether a turn of the wheel over this sprite is its own: the mouse manager then gives it to
    # the sprite's on_mouse_wheel_event and not to the scene, nor the notch's press and release of
    # button 4 or 5 (events/mouse.py). A sprite that scrolls says True
    TAKES_MOUSE_WHEEL: ClassVar[bool] = False
    # The rect setter reports a replaced rect (glitchygames/hit_test_rects.py): the mouse hit test
    # keeps this sprite's rect in a list until it is told. A subclass that overrides the rect
    # property must call note_rect_replaced() in its setter
    REPORTS_RECT_REPLACEMENT: ClassVar[bool] = True

    # Override pygame's optional property typing — GlitchyGames sprites always
    # have a valid image and rect after __init__, so the getter return types
    # narrow out None.  Setters keep the parent's wider parameter types to
    # satisfy LSP.

    @property
    @override
    def image(self) -> pygame.Surface:
        """The sprite image (always non-None for GlitchyGames sprites)."""
        return self._gg_image

    @image.setter
    def image(self, value: pygame.Surface | None) -> None:
        self._gg_image = cast('pygame.Surface', value)
        # What was worked out from the old surface says nothing of the new one
        self._fixed_image_measure = None

    @property
    @override
    def rect(self) -> pygame.FRect | pygame.Rect:
        """The sprite rect (always non-None for GlitchyGames sprites)."""
        return self._gg_rect

    @rect.setter
    def rect(self, value: pygame.FRect | pygame.Rect | None) -> None:
        self._gg_rect = cast('pygame.FRect | pygame.Rect', value)
        note_rect_replaced()

    def __init__(self: Self, groups: pygame.sprite.LayeredDirty[Any] | None = None) -> None:
        """Initialize a RootSprite.

        Args:
            groups (pygame.sprite.LayeredDirty[Any] | None): The sprite groups to add the sprite to.

        """
        if groups is None:
            groups = pygame.sprite.LayeredDirty()

        super().__init__(groups)
        self._gg_rect = pygame.Rect(0, 0, 0, 0)
        self._gg_image = pygame.Surface((0, 0))  # Non-null placeholder; subclasses replace
        # (surface measured, its visible-pixel bounds, its pixels' fingerprint or None when the
        # check is off): kept only for a sprite that declares IMAGE_IS_FIXED
        self._fixed_image_measure: tuple[pygame.Surface, pygame.Rect, int | None] | None = None

    def fixed_image_opaque_bounds(self: Self) -> pygame.Rect | None:
        """The visible-pixel bounds of this sprite's image, measured once, if it is declared fixed.

        Only a sprite whose class says ``IMAGE_IS_FIXED = True`` has them: measured the first
        time they are asked for, then kept for that surface. A kept answer is used only while
        ``image`` is still the surface it was measured from (an assignment of a new surface
        drops it, and so does any path that replaces the surface without the setter: the
        identity is compared at each use). With ``GLITCHYGAMES_CHECK_FIXED_IMAGES=1`` each
        later use also compares the image's pixels with those measured and raises when they
        differ (FixedImageChangedError).

        Returns:
            pygame.Rect | None: A new rect (callers may mutate it), or None when the sprite does
            not declare its image fixed (the caller measures).

        """
        if not self.IMAGE_IS_FIXED:
            return None

        image = self._gg_image
        checking = os.environ.get(FIXED_IMAGE_CHECK_VARIABLE) == '1'
        measure = self._fixed_image_measure
        if measure is None or measure[0] is not image:
            fingerprint = _pixel_fingerprint(image) if checking else None
            measure = (image, opaque_bounds(image), fingerprint)
            self._fixed_image_measure = measure
        elif checking:
            self._check_fixed_image_is_unchanged(measure=measure)
        return measure[1].copy()

    def _check_fixed_image_is_unchanged(
        self: Self,
        *,
        measure: tuple[pygame.Surface, pygame.Rect, int | None],
    ) -> None:
        """Raise when a declared-fixed image's pixels are not those that were measured.

        Args:
            measure (tuple): What ``fixed_image_opaque_bounds`` kept.

        Raises:
            FixedImageChangedError: The pixels differ.

        """
        image, bounds, fingerprint = measure
        current = _pixel_fingerprint(image)
        if fingerprint is None:
            # Measured while the check was off: the pixels now are the baseline
            self._fixed_image_measure = (image, bounds, current)
        elif current != fingerprint:
            message = (
                f'{type(self).__name__} declares IMAGE_IS_FIXED but its image was drawn into after '
                'the engine measured it. Assign a new surface to image, or stop declaring it fixed.'
            )
            raise FixedImageChangedError(message)

    # The mouse and keyboard protocols: every handler, silent unless a subclass overrides it,
    # so the dispatchers can call any handler on any sprite (moved up from Sprite, 2026-11-15:
    # AnimatedSprite stood outside RootSprite with none, and the pointer over one ended the game)

    @override
    def on_mouse_motion_event(self: Self, event: MouseMotionEvent) -> None:
        """Handle a mouse motion event.

        Args:
            event (MouseMotionEvent): The event to handle.

        """

    @override
    def on_mouse_focus_event(self: Self, event: HashableEvent, entering_focus: object) -> None:
        """Handle a mouse focus event.

        Args:
            event (HashableEvent): The event to handle.
            entering_focus (object): The object entering focus.

        """
        # Custom Event
        self.log.debug(
            'Mouse Focus Event: %s: %s, Entering Focus: %s',
            type(self),
            event,
            entering_focus,
        )

    @override
    def on_mouse_unfocus_event(
        self: Self,
        event: HashableEvent,
        leaving_focus: object = None,
    ) -> None:
        """Handle a mouse unfocus event.

        Args:
            event (HashableEvent): The event to handle.
            leaving_focus (object): The object leaving focus.

        """
        # Custom Event
        self.log.debug('Mouse Unfocus Event: %s: %s', type(self), event)

    def is_release_over_sprite(self: Self, *, event: MouseButtonEvent) -> bool:
        """Whether a mouse release is over this sprite, as the scene's hit test finds it.

        A sprite gets the release of its own press wherever the pointer is then (pointer capture,
        ``Scene.hand_release_to_pressed_sprites``), so one that acts on a click asks this first: a
        press let go of elsewhere only ends the press, as a desktop toolkit's button does.

        Args:
            event: The release.

        Returns:
            bool: True when the release's position is inside the sprite's rect.

        """
        return self.rect.collidepoint(event.pos)

    @override
    def on_mouse_button_up_event(self: Self, event: MouseButtonEvent) -> None:
        """Handle a mouse button up event.

        Args:
            event (MouseButtonEvent): The event to handle.

        """
        # MOUSEBUTTONUP    pos, button
        self.log.debug('%s: %s', type(self), event)

    @override
    def on_left_mouse_button_up_event(self: Self, event: MouseButtonEvent) -> None:
        """Handle a left mouse button up event.

        Args:
            event (MouseButtonEvent): The event to handle.

        """
        # MOUSEBUTTONUP    pos, button

        self.log.debug('%s: Left Mouse Button Up Event: %s @ %s', type(self), event, self)

    @override
    def on_middle_mouse_button_up_event(self: Self, event: MouseButtonEvent) -> None:
        """Handle a middle mouse button up event.

        Args:
            event (MouseButtonEvent): The event to handle.

        """
        # MOUSEBUTTONUP    pos, button
        self.log.debug('%s: Middle Mouse Button Up Event: %s', type(self), event)

    @override
    def on_right_mouse_button_up_event(self: Self, event: MouseButtonEvent) -> None:
        """Handle a right mouse button up event.

        Args:
            event (MouseButtonEvent): The event to handle.

        """
        # MOUSEBUTTONUP    pos, button
        self.log.debug('%s: Right Mouse Button Up Event: %s @ %s', type(self), event, self)

    @override
    def on_mouse_button_down_event(self: Self, event: MouseButtonEvent) -> None:
        """Handle a mouse button down event.

        Args:
            event (MouseButtonEvent): The event to handle.

        """
        # MOUSEBUTTONDOWN  pos, button
        self.log.debug('%s: %s @ %s', type(self), event, self)

    @override
    def on_left_mouse_button_down_event(self: Self, event: MouseButtonEvent) -> None:
        """Handle a left mouse button down event.

        Args:
            event (MouseButtonEvent): The event to handle.

        """
        # MOUSEBUTTONDOWN  pos, button
        self.log.debug('%s: Left Mouse Button Down Event: %s @ %s', type(self), event, self)

    @override
    def on_middle_mouse_button_down_event(self: Self, event: MouseButtonEvent) -> None:
        """Handle a middle mouse button down event.

        Args:
            event (MouseButtonEvent): The event to handle.

        """
        # MOUSEBUTTONDOWN  pos, button
        self.log.debug('%s: Middle Mouse Button Down Event: %s', type(self), event)

    @override
    def on_right_mouse_button_down_event(self: Self, event: MouseButtonEvent) -> None:
        """Handle a right mouse button down event.

        Args:
            event (MouseButtonEvent): The event to handle.

        """
        # MOUSEBUTTONDOWN  pos, button
        self.log.debug('%s: Right Mouse Button Down Event: %s @ %s', type(self), event, self)

    @override
    def on_mouse_scroll_down_event(self: Self, event: MouseButtonEvent) -> None:
        """Handle a mouse scroll down event.

        Args:
            event (MouseButtonEvent): The event to handle.

        """
        # MOUSEBUTTONDOWN  pos, button
        self.log.debug('%s: Mouse Scroll Down Event: %s', type(self), event)

    @override
    def on_mouse_scroll_up_event(self: Self, event: MouseButtonEvent) -> None:
        """Handle a mouse scroll up event.

        Args:
            event (MouseButtonEvent): The event to handle.

        """
        # MOUSEBUTTONDOWN  pos, button
        self.log.debug('%s: Mouse Scroll Up Event: %s', type(self), event)

    @override
    def on_key_down_event(self: Self, event: KeyEvent) -> None:
        """Handle a key down event.

        Args:
            event (KeyEvent): The event to handle.

        """
        # KEYDOWN          unicode, key, mod
        self.log.debug('%s: %s', type(self), event)

    @override
    def on_key_up_event(self: Self, event: KeyEvent) -> None:
        """Handle a key up event.

        Args:
            event (KeyEvent): The event to handle.

        """
        # KEYUP            key, mod
        self.log.debug('%s: %s', type(self), event)

    @override
    def on_key_chord_down_event(self: Self, event: KeyEvent, keys: tuple[KeyEvent, ...]) -> None:
        """Handle a key chord down event.

        Args:
            event (KeyEvent): The event to handle.
            keys (tuple[KeyEvent, ...]): The KEYDOWN events of the keys held, in the order
                they were pressed.

        """
        self.log.debug('%s: %s, %s', type(self), event, keys)

    @override
    def on_key_chord_up_event(self: Self, event: KeyEvent, keys: tuple[KeyEvent, ...]) -> None:
        """Handle a key chord up event.

        Args:
            event (KeyEvent): The event to handle.
            keys (tuple[KeyEvent, ...]): The KEYDOWN events of the keys held, in the order
                they were pressed.

        """
        self.log.debug('%s KEYCHORDUP: %s, %s', type(self), event, keys)

    @override
    def on_left_mouse_drag_event(
        self: Self, event: MouseMotionEvent, trigger: MouseButtonEvent
    ) -> None:
        """Handle a left mouse drag event.

        Args:
            event (MouseMotionEvent): The event to handle.
            trigger (MouseButtonEvent): The event that triggered the drag.

        """

    @override
    def on_middle_mouse_drag_event(
        self: Self,
        event: MouseMotionEvent,
        trigger: MouseButtonEvent,
    ) -> None:
        """Handle a middle mouse drag event.

        Args:
            event (MouseMotionEvent): The event to handle.
            trigger (MouseButtonEvent): The event that triggered the drag.

        """

    @override
    def on_right_mouse_drag_event(
        self: Self, event: MouseMotionEvent, trigger: MouseButtonEvent
    ) -> None:
        """Handle a right mouse drag event.

        Args:
            event (MouseMotionEvent): The event to handle.
            trigger (MouseButtonEvent): The event that triggered the drag.

        """

    @override
    def on_left_mouse_drop_event(
        self: Self, event: MouseButtonEvent, trigger: MouseButtonEvent
    ) -> None:
        """Handle a left mouse drop event.

        Args:
            event (MouseButtonEvent): The event to handle.
            trigger (MouseButtonEvent): The event that triggered the drop.

        """
        self.log.debug(
            '%s: Left Mouse Drop Event: %s @ %s for %s', type(self), event, self, trigger
        )

    @override
    def on_middle_mouse_drop_event(
        self: Self,
        event: MouseButtonEvent,
        trigger: MouseButtonEvent,
    ) -> None:
        """Handle a middle mouse drop event.

        Args:
            event (MouseButtonEvent): The event to handle.
            trigger (MouseButtonEvent): The event that triggered the drop.

        """
        self.log.debug(
            '%s: Middle Mouse Drop Event: %s @ %s for %s', type(self), event, self, trigger
        )

    @override
    def on_right_mouse_drop_event(
        self: Self, event: MouseButtonEvent, trigger: MouseButtonEvent
    ) -> None:
        """Handle a right mouse drop event.

        Args:
            event (MouseButtonEvent): The event to handle.
            trigger (MouseButtonEvent): The event that triggered the drop.

        """
        self.log.debug(
            '%s: Right Mouse Drop Event: %s @ %s for %s', type(self), event, self, trigger
        )

    @override
    def on_mouse_drag_event(self: Self, event: MouseMotionEvent, trigger: MouseButtonEvent) -> None:
        """Handle a mouse drag event.

        Args:
            event (MouseMotionEvent): The event to handle.
            trigger (MouseButtonEvent): The event that triggered the drag.

        """

    @override
    def on_mouse_drop_event(self: Self, event: MouseButtonEvent, trigger: MouseButtonEvent) -> None:
        """Handle a mouse drop event.

        Args:
            event (MouseButtonEvent): The event to handle.
            trigger (MouseButtonEvent): The event that triggered the drop.

        """
        self.log.debug('%s: Mouse Drop Event: %s @ %s for %s', type(self), event, self, trigger)

    @override
    def on_mouse_wheel_event(self: Self, event: MouseWheelEvent) -> None:
        """Handle a mouse wheel event.

        Args:
            event (MouseWheelEvent): The event to handle.

        """
        self.log.debug('%s: Mouse Wheel Event: %s @ %s', type(self), event, self)
