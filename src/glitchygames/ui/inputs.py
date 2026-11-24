"""GlitchyGames UI input and dialog components.

This module contains the InputBox, InputDialog, and ConfirmDialog widget classes.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Self, override

import pygame
from pygame import Rect

from glitchygames import clock
from glitchygames.dirty_marks import mark_dirty_for_redraw
from glitchygames.fonts import FontManager
from glitchygames.fonts.font_manager import bundled_font, relative_font, render_label
from glitchygames.input.state import current_input
from glitchygames.opacity import make_opaque
from glitchygames.sprites import (
    BitmappySprite,
    Sprite,
)
from glitchygames.ui.buttons import ButtonSprite
from glitchygames.ui.text_widgets import TextBoxSprite

if TYPE_CHECKING:
    from collections.abc import Callable
    from typing import Protocol

    from glitchygames.events.base import HashableEvent, KeyEvent, MouseButtonEvent

    class RectProtocol(Protocol):
        """Parent that exposes a rect for positioning."""

        rect: pygame.Rect
        x: int
        y: int

    class DialogProtocol(Protocol):
        """Parent that handles confirm/cancel events."""

        def on_confirm_event(self, event: HashableEvent, trigger: HashableEvent) -> None:
            """Handle dialog confirmation events."""
            ...

        def on_cancel_event(self, event: HashableEvent, trigger: HashableEvent) -> None:
            """Handle dialog cancellation events."""
            ...


LOG = logging.getLogger('game.ui')
LOG.addHandler(logging.NullHandler())

CURSOR_BLINK_HALF_SECOND = 0.5
# The input box's text color; `color` is its border and cursor (BUGS.md #178 item 30)
INPUT_BOX_TEXT_COLOR = (255, 255, 255)
# The text's font size (at the default --font-size) and its distance from the box's left edge
INPUT_BOX_FONT_SIZE = 14
INPUT_BOX_TEXT_MARGIN = 4
# The confirmation dialog's message and button label sizes (at the default --font-size)
CONFIRM_TEXT_FONT_SIZE = 14
CONFIRM_BUTTON_FONT_SIZE = 12


class InputBox(Sprite):
    """An input box class."""

    def __init__(
        self: Self,
        x: int,
        y: int,
        width: int,
        height: int,
        *,
        color: tuple[int, ...] = (233, 248, 215),
        text: str = '',
        name: str | None = None,
        parent: RectProtocol | None = None,
        groups: pygame.sprite.LayeredDirty[Any] | None = None,
    ) -> None:
        """Initialize an InputBox.

        Args:
            x (int): The x coordinate of the input box.
            y (int): The y coordinate of the input box.
            width (int): The width of the input box.
            height (int): The height of the input box.
            color (tuple): The color of the input box.
            text (str): The text to display in the input box.
            name (str): The name of the input box.
            parent (object): The parent object.
            groups (pygame.sprite.LayeredDirty[Any] | None): The sprite groups to add the sprite to.

        """
        if groups is None:
            groups = pygame.sprite.LayeredDirty()

        super().__init__(x=x, y=y, width=width, height=height, name=name, groups=groups)
        pygame.font.init()
        # The box sits at (x, y) on its own; a parent only receives its submit, confirm and
        # cancel (an offset from the parent, computed here before the parent was even set and
        # then overwritten, is gone: BUGS.md #165)
        self.rect = pygame.Rect(x, y, width, height)
        self.color = color
        # The engine's font, loaded from the bundled file through FontManager (cached): never a
        # system font scan (BUGS.md #156). It is a TextFont, in the font system the options
        # select (pygame.font under the default `auto`).
        self.font = bundled_font(bold=False, size=INPUT_BOX_FONT_SIZE, relative=True)
        self.text = text
        self.text_image = self.font.render(
            self.text, antialias=FontManager.antialias(), color=INPUT_BOX_TEXT_COLOR
        )
        self.is_active = False
        # Keep convert()'s result: the converted copy is the one in the display's format (#143)
        self.image = pygame.Surface((self.width, self.height)).convert()
        self.parent = parent
        self.cursor_rect = self.text_image.get_rect()

        self.cursor = pygame.Rect(self.cursor_rect.topright, (3, self.cursor_rect.height))

        self.dirty = 2

    def activate(self: Self) -> None:
        """Activate the input box."""
        self.is_active = True
        self.dirty = 2

    def deactivate(self: Self) -> None:
        """Deactivate the input box."""
        self.is_active = False
        self.dirty = 0

    def on_input_box_submit_event(self: Self, _event: HashableEvent) -> None:
        """Handle input box submit events.

        Args:
            _event (pygame.event.Event): The event to handle.

        """
        if self.parent:
            callback = getattr(self.parent, 'on_input_box_submit_event', None)
            if callback:
                # The parent gets the box as `control`, the name its handlers take: `event=`
                # raised TypeError in the dialog scene and text input demo (BUGS.md #178 item 12)
                callback(control=self)
            else:
                self.log.info(
                    '%s: Submitted "%s" but no parent is configured.', self.name, self.text
                )

    def _text_topleft(self: Self) -> tuple[int, int]:
        """Return where the text is drawn: its font's line centered vertically in the box.

        The line (not the ink) is centered, so the baseline stays put as the letters change.

        Returns:
            The text's top-left corner in the box.

        """
        return (INPUT_BOX_TEXT_MARGIN, int(self.rect.height - self.font.get_height()) // 2)

    @override
    def update(self: Self) -> None:
        """Update the input box."""
        self.image.fill((0, 0, 0))
        self.image.blit(self.text_image, self._text_topleft())

        pygame.draw.rect(self.image, self.color, (0, 0, self.rect.width, self.rect.height), 1)

        # Blit the  cursor
        if clock.frame_clock_seconds() % 1 > CURSOR_BLINK_HALF_SECOND and self.is_active:
            self.cursor_rect = self.text_image.get_rect(topleft=self._text_topleft())

            self.cursor.midleft = self.cursor_rect.midright

            pygame.draw.rect(self.image, self.color, self.cursor)

        # The text was alpha-blended onto the image, which leaves alpha 0 on a surface in the
        # format of a display with per-pixel alpha (cocoa's): a black hole in the window
        make_opaque(surface=self.image)

    @override
    def render(self: Self, screen: pygame.Surface | None = None) -> None:
        """Render the input box.

        Args:
            screen (pygame.Surface | None): The surface to render to.

        """
        self.text_image = self.font.render(
            self.text, antialias=FontManager.antialias(), color=INPUT_BOX_TEXT_COLOR
        )

    def on_mouse_up_event(self: Self, _event: HashableEvent) -> None:
        """Handle mouse up events.

        Args:
            _event (pygame.event.Event): The event to handle.

        """
        self.activate()

    @override
    def on_key_up_event(self: Self, event: KeyEvent) -> None:
        """Handle key up events.

        Args:
            event (KeyEvent): The event to handle.

        """
        self.log.info('INPUT BOX EVENT: %s', event)
        if self.is_active:
            pygame.key.set_repeat(200)

            if event.key in {pygame.K_TAB, pygame.K_ESCAPE}:
                self.deactivate()

    @override
    def on_key_down_event(self: Self, event: KeyEvent) -> None:
        """Handle key down events."""
        if self.is_active:
            if event.key == pygame.K_RETURN:
                # Trigger confirm button instead of adding newline
                on_confirm = getattr(self.parent, 'on_confirm_event', None)
                if on_confirm:
                    on_confirm(event=event, trigger=self)
            elif event.key == pygame.K_ESCAPE:
                # Escape cancels, as the Cancel button does (BUGS.md #165 item 6)
                on_cancel = getattr(self.parent, 'on_cancel_event', None)
                if on_cancel:
                    on_cancel(event=event, trigger=self)
            else:
                # Handle other key input
                if event.key == pygame.K_BACKSPACE:
                    self.text = self.text[:-1]
                # Handle colon character - check key combination first, then unicode
                elif event.key == pygame.K_SEMICOLON and (event.mod & pygame.KMOD_SHIFT):
                    # Shift+; produces colon (:) - handle case where unicode might not be set
                    self.text += ':'
                elif event.unicode and event.unicode.isprintable():
                    # Printable text only: control characters (Tab, Ctrl+letters) would be
                    # invisible in a file name (BUGS.md #165 item 6)
                    self.text += event.unicode
                self.render()


class InputDialog(BitmappySprite):
    """An input dialog class."""

    log = LOG

    def __init__(
        self: Self,
        x: int,
        y: int,
        width: int,
        height: int,
        *,
        name: str | None = None,
        dialog_text: str = 'Would you like to do a thing?',
        confirm_text: str = 'Confirm',
        cancel_text: str = 'Cancel',
        _callbacks: Callable[..., Any] | None = None,
        parent: DialogProtocol | None = None,
        groups: pygame.sprite.LayeredDirty[Any] | None = None,
    ) -> None:
        """Initialize an InputDialog.

        Args:
            x (int): The x coordinate of the input dialog.
            y (int): The y coordinate of the input dialog.
            width (int): The width of the input dialog.
            height (int): The height of the input dialog.
            name (str): The name of the input dialog.
            dialog_text (str): The text to display in the dialog.
            confirm_text (str): The text to display on the confirm button.
            cancel_text (str): The text to display on the cancel button.
            _callbacks (Callable): The callbacks to call when events occur.
            parent (object): The parent object.
            groups (pygame.sprite.LayeredDirty[Any] | None): The sprite groups to add the sprite to.

        """
        if groups is None:
            groups = pygame.sprite.LayeredDirty()

        super().__init__(
            x=x,
            y=y,
            width=width,
            height=height,
            name=name,
            parent=parent,
            groups=groups,
        )

        # Set border width
        self.border_width = 1

        # Create a black background surface
        self.image = pygame.Surface((width, height))
        self.image.fill((0, 0, 0))

        # Position dialog text at top
        self.dialog_text_sprite = TextBoxSprite(
            name='dialog_text',
            x=x + 20,
            y=y + 20,
            width=width - 40,
            height=20,
            parent=self,
            groups=groups,
        )
        # Set the text after creation
        self.dialog_text_sprite.text_box.text = dialog_text

        # Position input box in middle
        self.input_box = InputBox(
            x=x + 20,
            y=y + (height // 2) - 10,  # Vertically centered
            width=width - 40,
            height=20,
            text='',
            parent=self,  # type: ignore[arg-type] # ty: ignore[invalid-argument-type]
            groups=groups,
        )

        # Position buttons at bottom
        button_y = y + height - 40  # 20px from bottom

        # Cancel on right
        self.cancel_button = ButtonSprite(
            name=cancel_text,
            x=x + width - 95,  # 20px from right edge
            y=button_y,
            width=75,
            height=20,
            parent=self,  # type: ignore[arg-type] # ty: ignore[invalid-argument-type]
            groups=groups,
        )

        # Confirm to left of cancel
        self.confirm_button = ButtonSprite(
            name=confirm_text,
            x=x + width - 180,  # 10px gap between buttons
            y=button_y,
            width=75,
            height=20,
            parent=self,  # type: ignore[arg-type] # ty: ignore[invalid-argument-type]
            groups=groups,
        )

        self.input_box.activate()

    @override
    def update_nested_sprites(self: Self) -> None:
        """Update the nested sprites."""
        self.cancel_button.dirty = self.dirty
        self.confirm_button.dirty = self.dirty

    @override
    def update(self: Self) -> None:
        """Update the input dialog."""
        # Clear the surface first
        self.image.fill((0, 0, 0))  # Black background

        # Draw the bounding box
        pygame.draw.rect(
            self.image,
            (128, 128, 128),
            Rect(0, 0, self.width, self.height),
            self.border_width,
        )

        # Mark components as dirty
        mark_dirty_for_redraw(self.dialog_text_sprite)
        mark_dirty_for_redraw(self.cancel_button)
        mark_dirty_for_redraw(self.confirm_button)

        # Blit to self.image instead of self.screen
        self.image.blit(
            self.dialog_text_sprite.image,
            (
                self.dialog_text_sprite.rect.x - self.rect.x,
                self.dialog_text_sprite.rect.y - self.rect.y,
            ),
        )
        self.image.blit(
            self.cancel_button.image,
            (self.cancel_button.rect.x - self.rect.x, self.cancel_button.rect.y - self.rect.y),
        )
        self.image.blit(
            self.confirm_button.image,
            (self.confirm_button.rect.x - self.rect.x, self.confirm_button.rect.y - self.rect.y),
        )
        self.image.blit(
            self.input_box.image,
            (self.input_box.rect.x - self.rect.x, self.input_box.rect.y - self.rect.y),
        )

    def on_confirm_event(self: Self, event: HashableEvent, trigger: HashableEvent) -> None:
        """Handle confirm events.

        Args:
            event (pygame.event.Event): The event to handle.
            trigger (object): The object that triggered the event.

        """
        if self.parent:
            self.parent.on_confirm_event(event=event, trigger=trigger)
        self.log.info('%s: Got confirm event!', self.name)

    def on_cancel_event(self: Self, event: HashableEvent, trigger: HashableEvent) -> None:
        """Handle cancel events.

        Args:
            event (pygame.event.Event): The event to handle.
            trigger (object): The object that triggered the event.

        """
        if self.parent:
            self.parent.on_cancel_event(event=event, trigger=trigger)
        self.log.info('%s: Got cancel event!', self.name)

    def on_input_box_cancel_event(self: Self, control: object) -> None:
        """Handle input box cancel events.

        Args:
            control (object): The control that triggered the event.

        """
        control_name = getattr(control, 'name', '')
        control_text = getattr(control, 'text', '')
        self.log.info('%s Got text input from: %s: %s', self.name, control_name, control_text)
        self.on_cancel_event(event=control, trigger=control)  # type: ignore[arg-type] # ty: ignore[invalid-argument-type]

    def on_input_box_submit_event(self: Self, control: InputBox) -> None:
        """Handle a submit from the dialog's input box.

        Args:
            control (InputBox): The input box that was submitted.

        """
        self.log.info('%s Got text input from: %s: %s', self.name, control.name, control.text)
        self.on_confirm_event(event=control, trigger=control)  # type: ignore[arg-type] # ty: ignore[invalid-argument-type]

    @override
    def on_mouse_button_up_event(self: Self, event: MouseButtonEvent) -> None:
        """Handle mouse button up events.

        Args:
            event (MouseButtonEvent): The event to handle.

        """
        self.log.debug('%s Got mouse button up event: %s', self.name, event)
        # Only activate if click was within input box bounds
        if self.input_box.rect.collidepoint(event.pos):
            self.input_box.activate()
        else:
            self.input_box.deactivate()

    @override
    def on_key_up_event(self: Self, event: KeyEvent) -> None:
        """Handle key up events.

        Args:
            event (KeyEvent): The event to handle.

        """
        self.log.info('Got Event: %s from %s', event, self.parent)

        if self.input_box.is_active:
            self.input_box.on_key_up_event(event)
        elif event.key == pygame.K_TAB:
            self.input_box.activate()
        else:
            super().on_key_up_event(event)

    @override
    def on_key_down_event(self: Self, event: KeyEvent) -> None:
        """Handle key down events."""
        if event.key == pygame.K_TAB:
            self.input_box.activate()
        else:
            self.input_box.on_key_down_event(event)


class ConfirmDialog(BitmappySprite):
    """Confirmation dialog with Yes/No buttons."""

    def __init__(
        self,
        text: str,
        confirm_callback: Callable[[], None] | None,
        cancel_callback: Callable[[], None] | None,
        *,
        x: int = 0,
        y: int = 0,
        width: int = 300,
        height: int = 100,
        groups: pygame.sprite.LayeredDirty[Any] | None = None,
    ) -> None:
        """Initialize the confirmation dialog.

        Args:
            text: The confirmation message to display
            confirm_callback: Function to call when user confirms
            cancel_callback: Function to call when user cancels
            x: X position
            y: Y position
            width: Dialog width
            height: Dialog height
            groups: Sprite groups

        """
        super().__init__(x=x, y=y, width=width, height=height, groups=groups)

        self.text = text
        self.confirm_callback = confirm_callback
        self.cancel_callback = cancel_callback

        # Button dimensions
        button_width = 80
        button_height = 30
        button_spacing = 20
        button_y = height - button_height - 10

        # Calculate button positions (centered)
        total_button_width = (button_width * 2) + button_spacing
        buttons_start_x = (width - total_button_width) // 2

        # Create Yes button
        self.yes_button_rect = pygame.Rect(buttons_start_x, button_y, button_width, button_height)

        # Create No button
        self.no_button_rect = pygame.Rect(
            buttons_start_x + button_width + button_spacing,
            button_y,
            button_width,
            button_height,
        )

        self.hover_button = None  # Track which button is hovered

        self.dirty = 2

    @override
    def update(self, *args: object, **kwargs: object) -> None:
        """Update the dialog."""
        # Check mouse position for hover effects
        mouse_position = current_input().mouse_position
        dialog_relative_x = mouse_position[0] - self.rect.x
        dialog_relative_y = mouse_position[1] - self.rect.y

        prev_hover = self.hover_button
        self.hover_button = None

        if self.yes_button_rect.collidepoint(dialog_relative_x, dialog_relative_y):
            self.hover_button = 'yes'
        elif self.no_button_rect.collidepoint(dialog_relative_x, dialog_relative_y):
            self.hover_button = 'no'

        if prev_hover != self.hover_button:
            self.dirty = 2

        # Render if dirty
        if self.dirty:
            self.render()

    @override
    def render(self, screen: pygame.Surface | None = None) -> None:
        """Render the confirmation dialog."""
        # Draw semi-transparent background
        self.image.fill((40, 40, 40))

        # Draw border
        pygame.draw.rect(self.image, (100, 100, 100), self.image.get_rect(), 2)

        # Render text: the engine's font (either font system) at sizes relative to --font-size
        text_surface = render_label(
            font=relative_font(size=CONFIRM_TEXT_FONT_SIZE),
            text=self.text,
            color=(255, 255, 255),
        )
        text_rect = text_surface.get_rect()
        text_rect.centerx = self.image.get_width() // 2
        text_rect.y = 20
        self.image.blit(text_surface, text_rect)

        button_font = relative_font(size=CONFIRM_BUTTON_FONT_SIZE)

        # Draw Yes button
        yes_color = (60, 120, 60) if self.hover_button == 'yes' else (40, 100, 40)
        pygame.draw.rect(self.image, yes_color, self.yes_button_rect)
        pygame.draw.rect(self.image, (80, 140, 80), self.yes_button_rect, 2)

        yes_text = render_label(font=button_font, text='Yes', color=(255, 255, 255))
        yes_text_rect = yes_text.get_rect(center=self.yes_button_rect.center)
        self.image.blit(yes_text, yes_text_rect)

        # Draw No button
        no_color = (120, 60, 60) if self.hover_button == 'no' else (100, 40, 40)
        pygame.draw.rect(self.image, no_color, self.no_button_rect)
        pygame.draw.rect(self.image, (140, 80, 80), self.no_button_rect, 2)

        no_text = render_label(font=button_font, text='No', color=(255, 255, 255))
        no_text_rect = no_text.get_rect(center=self.no_button_rect.center)
        self.image.blit(no_text, no_text_rect)

        self.dirty = 0

    def handle_mouse_down(self, pos: tuple[int, int]) -> bool:
        """Handle mouse down events.

        Args:
            pos: Mouse position relative to dialog

        Returns:
            True if event was handled

        """
        if self.yes_button_rect.collidepoint(pos):
            # User confirmed
            if self.confirm_callback:
                self.confirm_callback()
            self.kill()  # Remove dialog
            return True
        if self.no_button_rect.collidepoint(pos):
            # User cancelled
            if self.cancel_callback:
                self.cancel_callback()
            self.kill()  # Remove dialog
            return True

        return False
