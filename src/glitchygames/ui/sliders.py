"""GlitchyGames UI slider, color well, and tab control components.

This module contains the SliderSprite, ColorWellSprite, and TabControlSprite widget classes,
and the one formatter and parser for the text typed into a slider's text box.
"""

from __future__ import annotations

import logging
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Self, override

import pygame
from pygame import Rect

from glitchygames.color import (
    MAX_COLOR_CHANNEL_VALUE,
    RGBA_COMPONENT_COUNT,
    TRANSPARENCY_KEY_COLOR,
)
from glitchygames.dirty_marks import mark_dirty_for_redraw
from glitchygames.fonts.font_manager import TextFont, bundled_font, render_line
from glitchygames.opacity import make_opaque
from glitchygames.sprites import (
    BitmappySprite,
)
from glitchygames.ui.checkerboard import checkerboard_surface, draw_color_over
from glitchygames.ui.text_widgets import TextSprite

if TYPE_CHECKING:
    from collections.abc import Callable

    from glitchygames.events.base import HashableEvent, MouseButtonEvent, MouseMotionEvent


LOG = logging.getLogger('game.ui')
LOG.addHandler(logging.NullHandler())

MAX_COLOR_TEXT_INPUT_LENGTH = 3

# The slider text box formats, as the tab control names them
DECIMAL_INPUT_FORMAT = '%d'
HEX_INPUT_FORMAT = '%X'
# The tab labels' bold Vera size at the default --font-size (the old default font's 16)
TAB_FONT_SIZE = 10
# The value boxes' text size (the default font's 14 filled the 13 pixel rows of the sliders)
SLIDER_VALUE_FONT_SIZE = 11
HEX_DIGIT_LETTERS = 'abcdef'
# The keys that commit the typed value and leave the text box
COMMIT_KEYS = frozenset({pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_TAB})


class ColorChannel(StrEnum):
    """A color slider's channel; the value is the slider's name and its events' name.

    A StrEnum, so a member equals its letter ('R' == ColorChannel.RED) and events and
    recordings carry the same letters as before (BUGS.md #155 item 3).
    """

    RED = 'R'
    GREEN = 'G'
    BLUE = 'B'
    ALPHA = 'A'


def format_channel(value: int, input_format: str) -> str:
    """Format a color channel value for a slider text box.

    Args:
        value: The channel value (0-255).
        input_format: The text box format, HEX_INPUT_FORMAT or DECIMAL_INPUT_FORMAT.

    Returns:
        str: Two hex digits ('FF') in the hex format, otherwise decimal ('255').

    """
    if input_format == HEX_INPUT_FORMAT:
        return f'{value:02X}'
    return str(value)


def parse_channel(text: str, input_format: str) -> int | None:
    """Parse the text typed into a slider text box as a color channel value.

    The text is hex in the hex format (where "10" is 16, BUGS.md #110 item 3) or when it
    contains hex letters; otherwise it is decimal.

    Args:
        text: The typed text.
        input_format: The text box format, HEX_INPUT_FORMAT or DECIMAL_INPUT_FORMAT.

    Returns:
        int | None: The value, or None when the text is empty, unparsable or outside 0-255.

    """
    stripped_text = text.strip().lower()
    if not stripped_text:
        return None
    is_hex = input_format == HEX_INPUT_FORMAT or any(
        character in HEX_DIGIT_LETTERS for character in stripped_text
    )
    try:
        value = int(stripped_text, 16 if is_hex else 10)
    except ValueError:
        return None
    if not (0 <= value <= MAX_COLOR_CHANNEL_VALUE):
        return None
    return value


class SliderSprite(BitmappySprite):
    """A slider for a color channel (0-255), with a text box to type the value in.

    The slider works with its owner through the callbacks it is given, never through names looked
    up on its parent:

    - ``on_change(slider)``: the player changed the value, by a press or drag on the
      slider, or by typing it. The slider has its new ``value`` already. Setting ``value`` from
      code calls nothing, and neither does typing the value the slider has.
    - ``get_input_format()``: returns the text box's format, ``HEX_INPUT_FORMAT`` or
      ``DECIMAL_INPUT_FORMAT``. It is asked each time the value is shown or the typed text is
      read, first while the slider is being built.

    A typed value is committed by Enter (the keypad's too), by Tab, and by a press anywhere else,
    which takes the focus from the text box (its ``on_leave``). Escape shows the old value again,
    and so does leaving with text that is no value from 0 to 255. A press in the box being edited
    keeps what was typed.

    Without ``on_change`` a change is only logged; without ``get_input_format`` the text box is
    decimal. The slider does nothing after ``on_change`` returns, so it may remove the slider or
    replace it. The callbacks are the ones given when the slider is built; to change one later,
    set the slider's ``on_change`` or ``get_input_format``. A subclass's own method with either
    name is never called: the constructor's value, ``None`` included, replaces it. Pass it:
    ``on_change=self.on_change``.

    Moving a game to the callbacks: the slider once called its parent's ``on_slider_event`` and
    read its parent's ``slider_input_format``, and no longer does, with no error for a parent
    that still defines them. Pass them to the slider instead:
    ``get_input_format=lambda: self.slider_input_format`` and ``on_change=self.on_slider_event``,
    with the handler's ``event`` parameter removed. The old lookup fell back to decimal for a parent
    without ``slider_input_format``; that lambda raises ``AttributeError``. Set
    ``slider_input_format`` before building the slider, which already asks for it, or leave
    ``get_input_format`` out for decimal. ``on_change`` is called with one positional
    argument, the slider itself: its ``name`` and ``value`` are the ones the old ``trigger``
    carried, but they are live, where the trigger was a copy. The old names were looked up at
    each change, so a handler replaced on the parent, or a ``parent`` set later, took effect; the
    slider keeps the callbacks it was given. ``commit_text`` no longer takes an event either.
    """

    log = logging.getLogger('game')

    def __init__(
        self: Self,
        x: int,
        y: int,
        width: int = 256,
        height: int = 9,
        *,
        name: str | None = None,
        parent: object | None = None,
        groups: pygame.sprite.LayeredDirty[Any] | None = None,
        on_change: Callable[[SliderSprite], None] | None = None,
        get_input_format: Callable[[], str] | None = None,
    ) -> None:
        """Initialize a SliderSprite.

        Args:
            x (int): The x coordinate of the slider sprite.
            y (int): The y coordinate of the slider sprite.
            width (int): The width of the slider sprite.
            height (int): The height of the slider sprite.
            name (str): The name of the slider sprite.
            parent (object | None): The owner, kept only as ``parent``: the slider calls and reads
                nothing on it.
            groups (pygame.sprite.LayeredDirty[Any] | None): The sprite groups to add the sprite to.
            on_change (Callable | None): Called with the slider when the player changes the value.
            get_input_format (Callable | None): Returns the text box's format.

        """
        if groups is None:
            groups = pygame.sprite.LayeredDirty()

        # self.log is the class-level SliderSprite.log (logging.getLogger('game')).
        self.log.info('Initializing slider %s with parent %s', name, parent)

        super().__init__(
            x=x,
            y=y,
            width=width,
            height=height,
            name=name,
            focusable=True,
            parent=parent,
            groups=groups,
        )

        self.on_change = on_change
        # Setting the value below already asks for the format
        self.get_input_format = get_input_format

        # Initialize base values
        self._value = 0
        self.dragging = False

        # Initialize the slider knob
        self.slider_knob = BitmappySprite(
            x=x,
            y=y,
            width=5,
            height=height,
            name=f'{name}_knob',
            groups=groups,
        )
        self.slider_knob.image.fill((200, 200, 200))

        # Create text sprite and event handlers
        self._init_text_sprite(x, y, width, height, groups)

        # Ensure slider rect is properly set for mouse detection
        self.rect = pygame.Rect(x, y, width, height)

        # The knob's left edge runs from the slider's left edge to 5 pixels (its width) short
        # of the right edge
        self.min_x = x
        self.max_x = x + width - 5

        # The track's gradient as last drawn, kept to repaint the image with (see
        # _current_gradient), and the image, size and name it was drawn for
        self._gradient: pygame.Surface | None = None
        self._gradient_drawn_on: pygame.Surface | None = None
        # The name is compared only; Sprite falls back to the class as a name (sprite.py)
        self._gradient_drawn_for: tuple[int | float, int | float, object] | None = None

        # Set up appearance
        self.update_slider_appearance()

        # Make sure we update
        self.dirty = 2
        self.slider_knob.dirty = 2

        # Now set the initial value
        self.value = self._value

    @property
    def value(self) -> int:
        """The slider value."""
        return self._value

    @value.setter
    def value(self, new_value: int) -> None:
        """Set the slider value, move the knob and show the value in the text box's format.

        Setting the value ends any editing in the text box.
        """
        # __init__ makes the knob and the text sprite before it first sets the value
        self._value = max(0, min(MAX_COLOR_CHANNEL_VALUE, new_value))
        self.slider_knob.rect.x = self.min_x + (
            self._value * (self.max_x - self.min_x) // MAX_COLOR_CHANNEL_VALUE
        )
        self.slider_knob.dirty = 2
        # Deactivate text sprite and update text
        self.text_sprite.is_active = False
        self.text_sprite.text = format_channel(self._value, self.input_format)
        self.text_sprite.update_text(self.text_sprite.text)
        self.text_sprite.dirty = 2  # Force redraw

    @property
    def input_format(self) -> str:
        """The text box format: what get_input_format returns, decimal without one."""
        if self.get_input_format is None:
            return DECIMAL_INPUT_FORMAT
        return self.get_input_format()

    def _init_text_sprite(
        self,
        x: int,
        y: int,
        width: int,
        height: int,
        groups: pygame.sprite.LayeredDirty[Any],
    ) -> None:
        """Initialize the text sprite and its event handlers."""
        text_x = x + width + 4  # 4 pixel gap to prevent overlap
        # Center the text sprite vertically with the slider's center, moved down 2 pixels
        text_height = 20
        slider_center_y = y + height // 2
        text_y = slider_center_y - text_height // 2 + 2

        # Calculate text box width to fit between slider end and color well start
        # This will be set by the parent scene after color well is created
        text_width = 44  # Default width, will be updated by parent scene (4 pixels wider)

        self.text_sprite = TextSprite(
            x=text_x,
            y=text_y,
            width=text_width,
            height=text_height,
            text='0',
            font_size=SLIDER_VALUE_FONT_SIZE,
            background_color=(0, 0, 0),  # Solid black background like color well
            on_leave=lambda _text_sprite: self.commit_text(),
            groups=groups,
        )
        # Make text sprite interactive for editing
        self.text_sprite.focusable = True
        self.text_sprite.is_active = False  # Start inactive

        # Store original value for restoration
        self.original_value = self._value

        # Add keyboard event handling for text input
        def handle_text_input(event: HashableEvent) -> None:
            if not self.text_sprite.is_active:
                return
            if event.key in COMMIT_KEYS:
                self.commit_text()
            elif event.key == pygame.K_ESCAPE:
                self._restore_original_value()
            elif (
                event.unicode.isdigit()
                or event.unicode.lower() in HEX_DIGIT_LETTERS
                or event.key == pygame.K_BACKSPACE
            ):
                self._handle_text_character_input(event)

        self.text_sprite.on_key_down_event = handle_text_input

        # Add mouse click handling to activate text editing
        def handle_text_click(event: HashableEvent) -> bool:
            if self.text_sprite.rect.collidepoint(event.pos):
                if self.text_sprite.is_active:
                    # Already being edited: what was typed stays
                    return True
                # Store current value as original for restoration
                self.original_value = self._value
                # Clear the text box for editing
                self.text_sprite.text = ''
                self.text_sprite.is_active = True
                self.text_sprite.update_text(self.text_sprite.text)
                self.text_sprite.dirty = 2
                return True
            return False

        self.text_sprite.on_left_mouse_button_down_event = handle_text_click  # type: ignore[assignment] # ty: ignore[invalid-assignment]

    def _restore_original_value(self) -> None:
        """Restore the slider text to its original value, in the active format, and deactivate.

        It was always written in decimal, even on the hex tab.
        """
        self.text_sprite.text = format_channel(self.original_value, self.input_format)
        self.text_sprite.is_active = False
        self.text_sprite.update_text(self.text_sprite.text)

    def commit_text(self) -> None:
        """Commit the text typed into the text box: the one path for its keys and for leaving it.

        Text that changes the value sets it and calls on_change, so the color well and the canvas
        color follow. The value the slider already has is only shown again; empty, unparsable or
        out-of-range text restores the value the box held when editing began. In every
        case the text box stops editing.
        """
        new_value = parse_channel(self.text_sprite.text, self.input_format)
        if new_value is None:
            self._restore_original_value()
            return

        is_changed = new_value != self._value
        self.value = new_value
        # Update original value for future restorations
        self.original_value = new_value
        if is_changed:
            self._report_change()

    def _report_change(self) -> None:
        """Call on_change, so the owner can update its color: the last thing a change does."""
        if self.on_change is None:
            self.log.info('Slider %s changed to %s but has no on_change', self.name, self._value)
        else:
            self.on_change(self)

    def _set_value_from_mouse(self, event: HashableEvent) -> None:
        """Set the value from the mouse's x position on the slider and call on_change.

        Args:
            event: The mouse event.

        """
        mouse_x = max(self.min_x, min(event.pos[0], self.max_x))
        self.value = ((mouse_x - self.min_x) * MAX_COLOR_CHANNEL_VALUE) // (self.max_x - self.min_x)
        self._report_change()

    def _handle_text_character_input(self, event: HashableEvent) -> None:
        """Handle character input in the slider text input."""
        if event.key == pygame.K_BACKSPACE:
            self.text_sprite.text = self.text_sprite.text[:-1]
        else:
            self.text_sprite.text += event.unicode.lower()

        # Limit to 3 characters to allow both "255" (decimal) and "FF" (hex)
        if len(self.text_sprite.text) > MAX_COLOR_TEXT_INPUT_LENGTH:
            self.text_sprite.text = self.text_sprite.text[:MAX_COLOR_TEXT_INPUT_LENGTH]

        # Force text sprite to update and redraw
        self.text_sprite.update_text(self.text_sprite.text)
        self.text_sprite.dirty = 2

    def update_slider_appearance(self) -> None:
        """Draw the slider's gradient on its image, column by column, and keep a copy of it."""
        for x in range(int(self.width)):
            intensity = int((x / self.width) * 255)
            if self.name == ColorChannel.RED:
                color = (intensity, 0, 0)
            elif self.name == ColorChannel.GREEN:
                color = (0, intensity, 0)
            elif self.name == ColorChannel.BLUE:
                color = (0, 0, intensity)
            else:
                color = (intensity, intensity, intensity)
            pygame.draw.line(self.image, color, (x, 0), (x, self.height))
        self._gradient = self.image.copy()
        # Copied back, never blended: on a display with per-pixel alpha (cocoa) the image takes
        # the display's format, and alpha-blending onto it leaves alpha 0, which the window
        # shows as black (glitchygames/opacity.py)
        self._gradient.set_alpha(None)
        self._gradient_drawn_on = self.image
        self._gradient_drawn_for = (self.width, self.height, self.name)

    def _current_gradient(self) -> pygame.Surface | None:
        """The kept gradient, when it was drawn for the slider's image, size and name.

        The slider is dirty every frame (dirty = 2), but its gradient depends only on these,
        so it is drawn column by column only when one of them changed; otherwise the kept copy
        repaints the image in one blit. The image holds only the gradient: the knob and the
        text box are sprites of their own.

        Returns:
            pygame.Surface | None: The kept gradient, or None when it must be drawn again.

        """
        if self._gradient_drawn_on is not self.image or self._gradient_drawn_for != (
            self.width,
            self.height,
            self.name,
        ):
            return None
        return self._gradient

    @override
    def on_left_mouse_button_down_event(self, event: MouseButtonEvent) -> None:
        """Handle left mouse button down event."""
        self.log.info('Slider %s mouse down event at %s, rect: %s', self.name, event.pos, self.rect)
        if self.rect.collidepoint(event.pos):
            self.log.info('Mouse down on slider %s', self.name)
            self.dragging = True
            self._set_value_from_mouse(event)
        else:
            self.log.info('Mouse click not on slider %s rect', self.name)

    @override
    def on_left_mouse_button_up_event(self, event: MouseButtonEvent) -> None:
        """Handle left mouse button up event."""
        self.log.info('Slider %s mouse up event', self.name)
        self.dragging = False

    @override
    def on_mouse_drag_event(self, event: MouseMotionEvent, trigger: MouseButtonEvent) -> None:
        """Follow a drag of the left press that began on the slider, wherever the pointer is.

        The scene hands the drag to the sprites its press went to (pointer capture,
        ``Scene.sprites_holding_the_press``), so past either end the value is held at 0 or 255.
        The generic drag, not the left one: Bitmappy's editor hands every generic drag to every
        sprite, but its left drag only to the sprites under the pointer
        (bugs/2026-12-18-a-widget-stops-hearing-the-pointer-once-it-leaves.md).
        """
        if self.dragging and trigger.button == pygame.BUTTON_LEFT:
            self._set_value_from_mouse(event)

    @override
    def update(self) -> None:
        """Update the slider."""
        if self.dirty:
            gradient = self._current_gradient()
            if gradient is None:
                self.update_slider_appearance()
            else:
                self.image.blit(gradient, (0, 0))
        super().update()
        self.slider_knob.update()
        self.text_sprite.update()


class ColorWellSprite(BitmappySprite):
    """A color well sprite class."""

    log = LOG

    def __init__(
        self: Self,
        x: int,
        y: int,
        width: int,
        height: int,
        name: str,
        *,
        parent: object | None = None,
        groups: pygame.sprite.LayeredDirty[Any] | None = None,
    ) -> None:
        """Initialize a ColorWellSprite.

        Args:
            x (int): The x coordinate of the color well sprite.
            y (int): The y coordinate of the color well sprite.
            width (int): The width of the color well sprite.
            height (int): The height of the color well sprite.
            name (str): The name of the color well sprite.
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

        # Override the surface to support alpha
        self.image = pygame.Surface((width, height), pygame.SRCALPHA)

        self.red = 0
        self.green = 0
        self.blue = 0
        self.alpha = 255

    @property
    def active_color(self: Self) -> tuple[int, int, int, int]:
        """The active color.

        Returns:
            tuple[R: int, G: int, B: int, A: int]: The active color.

        """
        return (self.red, self.green, self.blue, self.alpha)

    @active_color.setter
    def active_color(
        self: Self,
        active_color: tuple[int, int, int] | tuple[int, int, int, int],
    ) -> None:
        """Set the active color.

        Args:
            active_color: The new active color as
                (R, G, B) or (R, G, B, A) tuple.

        """
        self.red = active_color[0]
        self.green = active_color[1]
        self.blue = active_color[2]
        # Handle both RGB and RGBA tuples
        if len(active_color) == RGBA_COMPONENT_COUNT:
            self.alpha = active_color[3]
        else:
            self.alpha = 255  # Default to fully opaque if not specified
        mark_dirty_for_redraw(self)

    @override
    def update_nested_sprites(self: Self) -> None:
        """Update the nested sprites."""

    @override
    def update(self: Self) -> None:
        """Update the color well sprite."""
        pygame.draw.rect(self.image, (128, 128, 255), Rect(0, 0, self.width, self.height), 1)

        interior = Rect(1, 1, self.width - 2, self.height - 2)
        check = max(1, interior.height // 2)
        if self.active_color == TRANSPARENCY_KEY_COLOR:
            # The eraser (the transparency key) paints nothing visible: the whole well shows the
            # backdrop, so neither half shows the key's magenta as if it were a color
            self.image.blit(
                checkerboard_surface(size=interior.size, check_size=(check, check)),
                interior.topleft,
            )
            return
        # A split swatch: the left half is the color itself, opaque whatever its alpha, so a
        # light translucent color is never lost over the light checks; the right half is the
        # color as painting it looks, blended over the checkerboard (magenta while M is held)
        left = Rect(interior.x, interior.y, interior.width // 2, interior.height)
        right = Rect(left.right, interior.y, interior.width - left.width, interior.height)
        self.image.fill((self.red, self.green, self.blue, MAX_COLOR_CHANNEL_VALUE), left)
        if self.alpha < MAX_COLOR_CHANNEL_VALUE:
            self.image.blit(
                checkerboard_surface(size=right.size, check_size=(check, check)),
                right.topleft,
            )
        draw_color_over(self.image, color=self.active_color, rect=right)


class TabControlSprite(BitmappySprite):
    """A row of tabs choosing a text box format: decimal or hex.

    The control tells its owner what happened through the callback it is given, never through a
    handler looked up on its parent:

    - ``on_tab_change(tab)``: a tab was pressed, the active one included. ``tab`` is its label,
      ``DECIMAL_INPUT_FORMAT`` or ``HEX_INPUT_FORMAT``.

    Without it the control shows the pressed tab as the active one and only logs. The control does
    nothing after the callback returns, so the callback may remove the control or replace it. The
    callback is the one given when the control is built; to change it later, set the control's
    ``on_tab_change``. A subclass's own ``on_tab_change`` method is never called: the constructor's
    value, ``None`` included, replaces it. Pass it: ``on_tab_change=self.on_tab_change``.

    Moving a game to the callback: the control once looked up ``on_tab_change_event`` on its
    parent, and no longer does, with no error for a parent that still defines it. Pass it to the
    control instead: ``on_tab_change=self.on_tab_change_event``. It is called with a positional
    argument. The old name was looked up at each press, so a handler replaced on the parent, or a
    ``parent`` set later, took effect; the control keeps the callback it was given.
    """

    log = LOG

    def __init__(
        self: Self,
        x: int,
        y: int,
        width: int,
        height: int,
        *,
        name: str | None = None,
        parent: object | None = None,
        groups: pygame.sprite.LayeredDirty[Any] | None = None,
        on_tab_change: Callable[[str], None] | None = None,
    ) -> None:
        """Initialize a TabControlSprite.

        Args:
            x (int): The x coordinate of the tab control sprite.
            y (int): The y coordinate of the tab control sprite.
            width (int): The width of the tab control sprite.
            height (int): The height of the tab control sprite.
            name (str | None): The name of the tab control sprite.
            parent (object | None): The owner, kept only as ``parent``: the control calls nothing
                on it.
            groups (pygame.sprite.LayeredDirty[Any] | None): The sprite groups.
            on_tab_change (Callable | None): Called with the pressed tab's label.

        """
        super().__init__(
            x=x,
            y=y,
            width=width,
            height=height,
            name=name,
            parent=parent,
            groups=groups,
        )

        self.on_tab_change = on_tab_change

        # Tab options
        self.tabs: list[str] = [DECIMAL_INPUT_FORMAT, HEX_INPUT_FORMAT]
        self.active_tab: int = 0  # Start with %d (decimal)

        # Visual properties
        self.tab_height = height
        self.tab_width = width // len(self.tabs)
        self.border_color = (128, 128, 128)
        self.active_color = (200, 200, 200)
        self.inactive_color = (100, 100, 100)
        self.text_color = (0, 0, 0)

        # Built on the first draw and kept: the tab labels never change size (BUGS.md #155 item 2)
        self._tab_font: TextFont | None = None

    @override
    def on_left_mouse_button_down_event(self: Self, event: MouseButtonEvent) -> None:
        """Handle left mouse button down event.

        Args:
            event (MouseButtonEvent): The pygame event.

        """
        if self.rect.collidepoint(event.pos):
            # Calculate which tab was clicked
            relative_x = int(event.pos[0] - self.rect.x)
            clicked_tab = relative_x // self.tab_width

            if 0 <= clicked_tab < len(self.tabs):
                self.active_tab = clicked_tab
                # Redraw once: dirty 2 redrew the tabs every frame after (BUGS.md #155 item 2)
                self.dirty = 1
                self.log.info('Tab control: Switched to tab %s', self.tabs[self.active_tab])

                if self.on_tab_change is None:
                    self.log.debug('Tab control %s has no on_tab_change', self.name)
                else:
                    self.on_tab_change(self.tabs[self.active_tab])

    @override
    def update(self: Self) -> None:
        """Update the tab control sprite."""
        if self.dirty:
            # Clear the surface to black: the image has no SRCALPHA flag, so it is copied onto
            # the screen whole and was never transparent (alpha 0 only showed black on cocoa)
            self.image.fill((0, 0, 0))

            # Draw tabs
            for i, tab_text in enumerate(self.tabs):
                tab_x = i * self.tab_width
                tab_rect = pygame.Rect(tab_x, 0, self.tab_width, self.tab_height)

                # Choose colors based on active state
                bg_color = self.active_color if i == self.active_tab else self.inactive_color

                # Draw tab background
                pygame.draw.rect(self.image, bg_color, tab_rect)
                pygame.draw.rect(self.image, self.border_color, tab_rect, 1)

                # Draw tab text
                try:
                    if self._tab_font is None:
                        self._tab_font = bundled_font(bold=True, size=TAB_FONT_SIZE, relative=True)
                    text_surface = render_line(
                        font=self._tab_font, text=tab_text, color=self.text_color
                    )
                    text_rect = text_surface.get_rect(center=tab_rect.center)
                    self.image.blit(text_surface, text_rect)
                except pygame.error, AttributeError:
                    # Handle font loading errors gracefully
                    pass

            # The text was alpha-blended onto the image, which leaves alpha 0 on a surface in the
            # format of a display with per-pixel alpha (cocoa's): black holes in the window
            make_opaque(surface=self.image)
