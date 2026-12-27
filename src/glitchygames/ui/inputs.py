"""GlitchyGames UI input and dialog components.

This module contains the InputBox and InputDialog widget classes.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Self, override

import pygame
from pygame import Rect

from glitchygames import clock
from glitchygames.dirty_marks import mark_dirty_for_redraw
from glitchygames.fonts import FontManager
from glitchygames.fonts.font_manager import bundled_font
from glitchygames.opacity import make_opaque
from glitchygames.sprites import (
    BitmappySprite,
    Sprite,
)
from glitchygames.ui.buttons import ButtonSprite
from glitchygames.ui.input_settings import gain_input_focus, release_input_focus
from glitchygames.ui.text_widgets import TextBoxSprite

if TYPE_CHECKING:
    from collections.abc import Callable
    from typing import Protocol

    from glitchygames.events.base import HashableEvent, KeyEvent, MouseButtonEvent
    from glitchygames.scenes import Scene

    class RectProtocol(Protocol):
        """Parent that exposes a rect for positioning."""

        rect: pygame.Rect
        x: int
        y: int

    class DialogProtocol(Protocol):
        """Parent that handles confirm/cancel events."""

        def on_confirm_event(self, event: HashableEvent, trigger: object) -> None:
            """Handle dialog confirmation events."""
            ...

        def on_cancel_event(self, event: HashableEvent, trigger: object) -> None:
            """Handle dialog cancellation events."""
            ...


LOG = logging.getLogger('game.ui')
LOG.addHandler(logging.NullHandler())

CURSOR_BLINK_HALF_SECOND = 0.5
# The input box's text color; `color` is its border and cursor (BUGS.md #178 item 30)
INPUT_BOX_TEXT_COLOR = (255, 255, 255)
# The text's font size (at the default --font-size) and its distance from the box's left edge
INPUT_BOX_FONT_SIZE = 14
# Key repeat while the box has the focus (bugs/2026-12-13-input-box-leaves-key-repeat-on.md)
INPUT_BOX_KEY_REPEAT_MILLISECONDS = 200
INPUT_BOX_TEXT_MARGIN = 4


class InputBox(Sprite):
    """An input box class.

    The text is drawn at its real size in the scene's font, inside the box's border. Text that is
    wider than the box scrolls horizontally so its end, where typing happens and the cursor sits,
    stays visible: the box shows the last part of the text, clipped at the text margin on the left
    and never drawn over the border. Text that fits is drawn from the left margin, unscrolled.

    The box tells its owner what happened through the callbacks it is given, never through
    handlers looked up on its parent:

    - ``on_confirm(event, input_box)``: Return was pressed while the box has the focus.
    - ``on_cancel(event, input_box)``: Escape was pressed while the box has the focus.
    - ``on_submit(input_box)``: the owner submitted the box (``on_input_box_submit_event``). No
      key submits by itself.

    A click on the box (its left button pressed and let go over it) gives it the focus, so a box
    placed straight on a plain ``Scene`` works with no owner forwarding input: the scene hands it
    the release of its own press (pointer capture), and, once it has the focus, its keys and their
    releases (key capture). Tab or Escape let go of while it has the focus take the focus away.

    Without its callback, Return and Escape going down change nothing, and a submit is only
    logged. The box does nothing after a callback returns, so a callback may remove the box or
    replace it.

    Moving a game to the callbacks: the box once looked up ``on_input_box_submit_event``,
    ``on_confirm_event`` and ``on_cancel_event`` on its parent, and no longer does, with no error
    for a parent that still defines them. Pass them to the box instead:
    ``on_submit=self.on_input_box_submit_event``, ``on_confirm=self.on_confirm_event`` and
    ``on_cancel=self.on_cancel_event``. They are called with positional arguments.
    """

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
        parent: Scene | Sprite | None = None,
        groups: pygame.sprite.LayeredDirty[Any] | None = None,
        on_submit: Callable[[InputBox], None] | None = None,
        on_confirm: Callable[[KeyEvent, InputBox], None] | None = None,
        on_cancel: Callable[[KeyEvent, InputBox], None] | None = None,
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
            parent (Scene | Sprite | None): The scene or widget the box belongs to. The box calls
                nothing on it: following ``parent`` finds the scene whose cleanup must let go of
                the focus (glitchygames/testing/input_focus.py).
            groups (pygame.sprite.LayeredDirty[Any] | None): The sprite groups to add the sprite to.
            on_submit (Callable | None): Called with the box when it is submitted.
            on_confirm (Callable | None): Called with the key event and the box when Return is
                pressed.
            on_cancel (Callable | None): Called with the key event and the box when Escape is
                pressed.

        """
        if groups is None:
            groups = pygame.sprite.LayeredDirty()

        super().__init__(x=x, y=y, width=width, height=height, name=name, groups=groups)
        pygame.font.init()
        # The box sits at (x, y) on its own, wherever its parent is (an offset from the parent,
        # computed here before the parent was even set and then overwritten, is gone:
        # BUGS.md #165)
        self.rect = pygame.Rect(x, y, width, height)
        self.color = color
        # The engine's font, loaded from the bundled file through FontManager (cached): never a
        # system font scan (BUGS.md #156). It is a TextFont, in the font system the options
        # select (pygame.font under the default `auto`).
        self.font = bundled_font(bold=False, size=INPUT_BOX_FONT_SIZE, relative=True)
        self._text = text
        self.text_image = self.font.render(
            self._text, antialias=FontManager.antialias(), color=INPUT_BOX_TEXT_COLOR
        )
        self.is_active = False
        # Keep convert()'s result: the converted copy is the one in the display's format (#143)
        self.image = pygame.Surface((self.width, self.height)).convert()
        self.parent = parent
        self.on_submit = on_submit
        self.on_confirm = on_confirm
        self.on_cancel = on_cancel
        self.cursor_rect = self.text_image.get_rect()

        self.cursor = pygame.Rect(self.cursor_rect.topright, (3, self.cursor_rect.height))

        self.dirty = 2

    @property
    def text(self: Self) -> str:
        """The typed text.

        Returns:
            The text in the box.

        """
        return self._text

    @text.setter
    def text(self: Self, value: str) -> None:
        """Set the text and redraw it, so the box never shows text it no longer holds."""
        self._text = value
        self.render()

    def activate(self: Self) -> None:
        """Activate the input box: it takes the focus, with key repeat on while it has it."""
        self.is_active = True
        gain_input_focus(holder=self, delay=INPUT_BOX_KEY_REPEAT_MILLISECONDS, text_input=True)
        self.dirty = 2

    def deactivate(self: Self) -> None:
        """Deactivate the input box: the game gets back the key repeat it had."""
        self.is_active = False
        release_input_focus(holder=self)
        self.dirty = 0

    def on_focus_lost(self: Self) -> None:
        """Release the focus when the scene unfocuses the box (it has set ``is_active``)."""
        release_input_focus(holder=self)

    def on_input_box_submit_event(self: Self, _event: HashableEvent) -> None:
        """Submit the box: call ``on_submit`` with it.

        Args:
            _event (pygame.event.Event): The event to handle.

        """
        if self.on_submit is None:
            self.log.info('%s: Submitted "%s" but it has no on_submit.', self.name, self.text)
        else:
            self.on_submit(self)

    def _text_topleft(self: Self) -> tuple[int, int]:
        """Return where the text is drawn: its font's line centered vertically in the box.

        The line (not the ink) is centered, so the baseline stays put as the letters change.

        Returns:
            The text's top-left corner in the box.

        """
        return (INPUT_BOX_TEXT_MARGIN, int(self.rect.height - self.font.get_height()) // 2)

    def _scroll_offset(self: Self) -> int:
        """Return how many pixels of the text's left side are scrolled out of the box.

        The text has the box's width less a text margin on each side. Text that fits is not
        scrolled (offset 0), so it is drawn exactly as it always was, cursor included (the cursor
        starts at the text's end and stays left of the border). Longer text is scrolled so its end
        ends at the right text margin, where the cursor then sits.

        Returns:
            The number of text pixels hidden left of the visible area, 0 when the text fits.

        """
        visible_width = int(self.rect.width) - 2 * INPUT_BOX_TEXT_MARGIN
        return max(0, self.text_image.get_width() - visible_width)

    @override
    def update(self: Self) -> None:
        """Update the input box."""
        self.image.fill((0, 0, 0))
        scroll_offset = self._scroll_offset()
        text_left, text_top = self._text_topleft()
        visible_width = self.rect.width - 2 * INPUT_BOX_TEXT_MARGIN
        # Only the visible part of the text is blitted, so a long line never reaches the border
        self.image.blit(
            self.text_image,
            (text_left, text_top),
            area=Rect(scroll_offset, 0, visible_width, self.text_image.get_height()),
        )

        pygame.draw.rect(self.image, self.color, (0, 0, self.rect.width, self.rect.height), 1)

        # Blit the  cursor
        if clock.frame_clock_seconds() % 1 > CURSOR_BLINK_HALF_SECOND and self.is_active:
            self.cursor_rect = self.text_image.get_rect(
                topleft=(text_left - scroll_offset, text_top)
            )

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
        """Take the focus: for an owner that forwards a release to the box itself.

        The engine never calls it (no mouse event has this name): a click reaches the box as
        ``on_left_mouse_button_up_event``.

        Args:
            _event (pygame.event.Event): The event to handle.

        """
        self.activate()

    @override
    def on_left_mouse_button_up_event(self: Self, event: MouseButtonEvent) -> None:
        """Take the focus when the left button is let go of over the box: a click on it.

        The scene hands the box the release of its own press wherever the pointer is
        (pointer capture), so one let go of elsewhere only ends the press, as a button's does
        (``is_release_over_sprite``). Owners that activate the box themselves on a release
        (``InputDialog``'s scenes, the text-input demo) are unchanged: activating twice is one
        focus (``gain_input_focus``).

        Args:
            event (MouseButtonEvent): The release.

        """
        super().on_left_mouse_button_up_event(event)
        if self.is_release_over_sprite(event=event):
            self.activate()

    @override
    def on_key_up_event(self: Self, event: KeyEvent) -> None:
        """Handle key up events.

        Args:
            event (KeyEvent): The event to handle.

        """
        self.log.info('INPUT BOX EVENT: %s', event)
        if self.is_active and event.key in {pygame.K_TAB, pygame.K_ESCAPE}:
            self.deactivate()

    @override
    def on_key_down_event(self: Self, event: KeyEvent) -> None:
        """Handle key down events."""
        if self.is_active:
            if event.key == pygame.K_RETURN:
                # Trigger confirm button instead of adding newline
                if self.on_confirm is not None:
                    self.on_confirm(event, self)
            elif event.key == pygame.K_ESCAPE:
                # Escape cancels, as the Cancel button does (BUGS.md #165 item 6)
                if self.on_cancel is not None:
                    self.on_cancel(event, self)
            # Other keys edit the text; the text setter re-renders, so a key that changes
            # nothing draws nothing
            elif event.key == pygame.K_BACKSPACE:
                self.text = self.text[:-1]
            # Handle colon character - check key combination first, then unicode
            elif event.key == pygame.K_SEMICOLON and (event.mod & pygame.KMOD_SHIFT):
                # Shift+; produces colon (:) - handle case where unicode might not be set
                self.text += ':'
            elif event.unicode and event.unicode.isprintable():
                # Printable text only: control characters (Tab, Ctrl+letters) would be
                # invisible in a file name (BUGS.md #165 item 6)
                self.text += event.unicode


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
            parent=self,
            groups=groups,
            on_submit=self.on_input_box_submit_event,
            on_confirm=self.on_confirm_event,
            on_cancel=self.on_cancel_event,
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
        # Not activated here: the box takes SDL's key repeat and text input when the owning scene
        # sets up (a scene is built before it is shown, and an __init__ that fails would leave the
        # focus held)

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

    def on_confirm_event(self: Self, event: HashableEvent, trigger: object) -> None:
        """Handle confirm events.

        Args:
            event (pygame.event.Event): The event to handle.
            trigger (object): The object that triggered the event.

        """
        if self.parent:
            self.parent.on_confirm_event(event=event, trigger=trigger)
        self.log.info('%s: Got confirm event!', self.name)

    def on_cancel_event(self: Self, event: HashableEvent, trigger: object) -> None:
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
