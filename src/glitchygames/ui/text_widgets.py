"""GlitchyGames UI text display components.

This module contains TextSprite, TextBoxSprite, Scrollbar, and MultiLineTextBox widget classes.
"""

from __future__ import annotations

import logging
from bisect import bisect_left
from typing import TYPE_CHECKING, Any, ClassVar, Self, cast, override

import pygame
from pygame import Rect

from glitchygames import clock
from glitchygames.clipboard import ClipboardUnavailableError, system_clipboard
from glitchygames.color import WHITE
from glitchygames.dirty_marks import mark_dirty_for_redraw
from glitchygames.fonts import FontManager, GameFont
from glitchygames.fonts.font_manager import (
    InkExtent,
    TextFont,
    ink_extent_with_shaped_lines,
    level_on_line_box,
    pad_to_line_height,
    relative_font,
    render_shaped_label,
    shaped_line,
)
from glitchygames.input.state import current_input
from glitchygames.sprites import (
    BitmappySprite,
)
from glitchygames.ui.input_settings import gain_input_focus, release_input_focus

if TYPE_CHECKING:
    from collections.abc import Callable

    from glitchygames.events.base import (
        HashableEvent,
        KeyEvent,
        MouseButtonEvent,
        MouseMotionEvent,
        MouseWheelEvent,
    )
    from glitchygames.fonts.shaping import ShapedLine


LOG = logging.getLogger('game.ui')
LOG.addHandler(logging.NullHandler())

CURSOR_BLINK_FRAME_INTERVAL = 30
# Key repeat while a box has the focus: a click inside, and activate() (the game gets its own
# back when the box loses the focus: ui/input_settings.py)
CLICK_KEY_REPEAT_DELAY_MILLISECONDS = 500
CLICK_KEY_REPEAT_INTERVAL_MILLISECONDS = 50
ACTIVATE_KEY_REPEAT_MILLISECONDS = 200
CURSOR_BLINK_HALF_SECOND = 0.5
PYGAME_MOUSE_SCROLL_UP_BUTTON = 4
PYGAME_MOUSE_SCROLL_DOWN_BUTTON = 5
# How far a notch of the wheel scrolls a text box: what Windows and most text editors start with
WHEEL_LINES_PER_NOTCH = 3
# Where a character's horizontal advance is in its font metrics (pygame.freetype and pygame.font)
ADVANCE_METRIC_INDEX = 4
# A TextSprite's background while it is being edited
EDITING_BACKGROUND_COLOR = (50, 50, 50)
# The border of a text box that has the focus, and the fill of its selected text: white text on it
# is readable (a contrast of about 6 to 1)
FOCUSED_BORDER_COLOR = (64, 64, 255)
SELECTION_HIGHLIGHT_COLOR = FOCUSED_BORDER_COLOR


class TextSprite(BitmappySprite):
    """A text sprite class.

    It tells its owner what happened through the callback it is given:

    - ``on_leave(text_sprite)``: a press elsewhere took the keyboard focus from the text
      (``Scene`` calls ``on_focus_lost``). An owner with typed text commits it here, as a slider
      does with its value box. Without it, losing the focus does nothing more.

    It is a callback, and not a method of a subclass, because a recording knows each sprite by its
    class's name (glitchygames/tracing.py): a subclass for the slider's value box would make every
    recording of a game with a slider diverge.
    """

    log = LOG

    def __init__(
        self: Self,
        x: float,
        y: float,
        width: float,
        height: float,
        *,
        name: str | None = None,
        background_color: tuple[int, ...] = (255, 0, 255),
        text_color: tuple[int, ...] = WHITE,
        alpha: int = 0,
        text: str = 'Text',
        font_size: int | None = None,
        parent: object | None = None,
        groups: pygame.sprite.LayeredDirty[Any] | None = None,
        on_leave: Callable[[TextSprite], None] | None = None,
    ) -> None:
        """Initialize the text sprite.

        Args:
            x: X position
            y: Y position
            width: Width of the sprite
            height: Height of the sprite
            name: Name of the sprite
            background_color: Background color tuple
            text_color: Text color tuple
            alpha: Alpha value
            text: Text content
            font_size: The size of the text at the default --font-size (None: the default font);
                --font-size and --font-dpi scale it
            parent: Parent object
            groups: Sprite groups
            on_leave: Called with the sprite when a press elsewhere takes its keyboard focus

        """
        if groups is None:
            groups = pygame.sprite.LayeredDirty()

        super().__init__(
            x=x,
            y=y,
            width=width,
            height=height,
            name=name,
            focusable=True,
            groups=groups,
        )
        self.on_leave = on_leave

        # Store coordinates
        self._x = x
        self._y = y
        self.background_color: tuple[int, ...] = background_color
        self.text_color: tuple[int, ...] = text_color

        self.alpha: int = alpha
        self.font_size: int | None = font_size
        self._text: str = text
        self.parent: object | None = parent
        self.all_sprites: pygame.sprite.LayeredDirty[Any] = groups

        # Make this instance also act as its own text_box for compatibility
        self.text_box = self

        # Font for text rendering (can be overridden by callers)
        self.font: GameFont = FontManager.get_font()

        # Border width for text box rendering
        self.border_width: int = 0

        # Initialize cursor state for blinking
        self._cursor_timer = 0
        self._cursor_visible = True

        self.update_text(text)

    def on_focus_lost(self) -> None:
        """Tell the owner: the scene took the keyboard focus from the text."""
        if self.on_leave is not None:
            self.on_leave(self)

    @property
    def x(self) -> int | float:
        """The x position."""
        return self._x

    @x.setter
    def x(self, value: float) -> None:
        """Set the x position."""
        self._x = value
        self.rect.x = value
        self.dirty = 2

    @property
    def y(self) -> int | float:
        """The y position."""
        return self._y

    @y.setter
    def y(self, value: float) -> None:
        """Set the y position."""
        self._y = value
        self.rect.y = value
        self.dirty = 2

    @property
    def text(self) -> str:
        """The text content."""
        return self._text

    @text.setter
    def text(self, value: str) -> None:
        """Set the text content."""
        if value != self._text:  # Only update if text has changed
            self._text = str(value)
            self.update_text(self._text)
            self.dirty = 2

    @override
    def update(self) -> None:
        """Update the sprite."""
        # Handle cursor blinking for active text boxes
        if self.is_active:
            self._cursor_timer += 1
            # Blink every 30 frames (0.5 seconds at 60fps)
            if self._cursor_timer >= CURSOR_BLINK_FRAME_INTERVAL:
                # The visibility changes, which the dirty flag below redraws
                self._cursor_visible = not self._cursor_visible
                self._cursor_timer = 0
            # Always mark as dirty when active to ensure continuous updates
            self.dirty = 2
        else:
            # Reset dirty flag when not active
            self.dirty = 1

        # Always dirty here (2 while active, else 1)
        self.update_text(self._text)

    def update_text(self, text: str) -> None:
        """Update the text surface."""
        # Check if background is transparent (alpha = 0)
        rgba_length = 4
        is_transparent = len(self.background_color) == rgba_length and self.background_color[3] == 0

        # Create surface with alpha support
        self.image = pygame.Surface((self.width, self.height), pygame.SRCALPHA)
        self.image = self.image.convert_alpha()

        # Fill with the sprite's background color (darker while editing). The text is rendered
        # on the same color, or a box of background_color surrounds it while editing
        # (BUGS.md #162)
        fill_color: tuple[int, ...] = (
            EDITING_BACKGROUND_COLOR if self.is_active else self.background_color
        )
        if is_transparent:
            self.image.fill((0, 0, 0, 0))
        else:
            self.image.fill(fill_color)

        font: GameFont = (
            FontManager.get_font() if self.font_size is None else relative_font(size=self.font_size)
        )
        current_text_color: tuple[int, ...] = self.text_color  # Use original text color

        text_surface, text_rect = self._render_text_with_font(
            font,
            text,
            current_text_color,
            is_transparent=is_transparent,
            background_color=fill_color,
        )

        # Position the text in the center of our surface
        if text_rect is None:
            text_rect = text_surface.get_rect()
        target_rect = self.image.get_rect()
        text_rect.centerx = target_rect.centerx
        text_rect.centery = target_rect.centery

        # Blit text onto our surface
        self.image.blit(text_surface, text_rect)

        # Add blinking cursor if text box is active
        if self.is_active:
            self._draw_cursor(text_rect, font)

    def _render_text_with_font(
        self,
        font: GameFont,
        text: str,
        text_color: tuple[int, ...],
        *,
        is_transparent: bool,
        background_color: tuple[int, ...] | None = None,
    ) -> tuple[pygame.Surface, pygame.Rect | None]:
        """Render text using the appropriate font system.

        Handles both pygame.freetype.Font and pygame.font.Font. background_color is the color
        the text is rendered on (the sprite's background_color when None). A line that needs
        shaping is render_label's shaped label (transparent behind: the sprite's image is
        already filled with the color it would be rendered on).

        Returns:
            Tuple of (text_surface, text_rect). text_rect may be None.

        """
        shaped_label = render_shaped_label(font=font, text=text, color=text_color)
        if shaped_label is not None:
            return shaped_label, shaped_label.get_rect()
        text_rect = None

        if hasattr(font, 'render_to'):
            # This is a pygame.freetype.Font
            fill_color = None if is_transparent else background_color
            try:
                text_surface, text_rect = self._render_with_freetype_font(
                    font,
                    text,
                    text_color,
                    is_transparent=is_transparent,
                    background_color=background_color,
                )
            except TypeError, ValueError:
                # freetype rejected the background color (the text color renders on both
                # paths), so the text is drawn in its own color with no background. It used to
                # fall back to pygame.font's (text, antialias, color) call, which freetype reads
                # as (text, fgcolor, bgcolor): the antialias flag as the text color, and the
                # text color as the background
                fill_color = None
                text_surface, text_rect = self._render_with_freetype_font(
                    font,
                    text,
                    text_color,
                    is_transparent=True,
                )
            text_surface = level_on_line_box(
                font=font, text=text, ink_surface=text_surface, fill_color=fill_color
            )
            text_rect = text_surface.get_rect()
        else:
            text_surface = self._render_with_pygame_font(
                font,
                text,
                text_color,
                is_transparent=is_transparent,
            )

        return text_surface, text_rect

    def _render_with_freetype_font(
        self,
        font: GameFont,
        text: str,
        text_color: tuple[int, ...],
        *,
        is_transparent: bool,
        background_color: tuple[int, ...] | None = None,
    ) -> tuple[pygame.Surface, pygame.Rect | None]:
        """Render text using pygame.freetype.Font.

        background_color is the color the text is rendered on (the sprite's background_color
        when None).

        Returns:
            Tuple of (text_surface, text_rect). text_rect may be None.

        """
        text_rect = None
        if is_transparent:
            text_surface = pygame.Surface((self.width, self.height), pygame.SRCALPHA)
            text_surface.fill((0, 0, 0, 0))
            text_rect = font.render_to(text_surface, (0, 0), str(text), text_color)
        else:
            render_background = (
                self.background_color if background_color is None else background_color
            )
            render_result = font.render(str(text), text_color, render_background)
            if isinstance(render_result, tuple):
                text_surface, text_rect = render_result
            else:
                text_surface = render_result
        return text_surface, text_rect

    def _render_with_pygame_font(
        self,
        font: GameFont,
        text: str,
        text_color: tuple[int, ...],
        *,
        is_transparent: bool,
    ) -> pygame.Surface:
        """Render text using pygame.font.Font.

        Returns:
            The rendered text surface.

        """
        # pygame.font's render has no background argument here, so a transparent widget and an
        # opaque one render alike (is_transparent is kept for the caller's symmetry with
        # _render_with_freetype_font); rendered once (it used to render up to three times)
        del is_transparent
        render_result = font.render(str(text), FontManager.antialias(), text_color)  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]
        if isinstance(render_result, tuple):
            return render_result[0]
        # Padded to the font's line: SDL_ttf crops a render's height to its glyphs ("Sale" is a
        # pixel shorter than "Sgyp"), which moved a centered label's baseline
        return pad_to_line_height(font=cast('pygame.font.Font', font), text_surface=render_result)

    def _draw_cursor(self, text_rect: pygame.Rect, _font: GameFont) -> None:
        """Draw a blinking cursor at the end of the text."""
        if not self._cursor_visible:
            return
        try:
            # Calculate cursor position at the end of the text
            cursor_x = text_rect.right + 2  # 2 pixels after the text
            cursor_y = text_rect.top
            # Ensure cursor is within bounds
            if cursor_x >= self.width or cursor_y >= self.height:
                return
            # Draw a vertical line for the cursor in the original text color (hover disabled)
            pygame.draw.line(
                self.image,
                self.text_color,
                (cursor_x, cursor_y),
                (cursor_x, cursor_y + text_rect.height),
                2,  # 2 pixel wide cursor
            )
        except TypeError, AttributeError:
            # Handle mock objects in tests - just skip cursor drawing
            pass

    @override
    def on_mouse_motion_event(self, event: MouseMotionEvent) -> None:
        """Handle mouse motion events for hover effects (disabled)."""
        # Hover effects disabled for TextSprite


class TextLine(TextSprite):
    """One line of text in a given font, drawn from its top-left corner, sized to its text.

    TextSprite draws the engine's default font centered in a box of fixed size. A TextLine
    draws the font it is given, starting at its top-left corner, and its rect is exactly as big
    as its text, so a replay comparing the rect follows the text. A subclass naming
    ``WIDEST_TEXT`` (a readout whose text changes every frame, such as a measured frame rate)
    is instead sized once for that text and keeps that rect whatever it shows, the text drawn
    at its left.
    """

    # The widest text the line can show, for a line of a fixed size; None for a line exactly as
    # big as its text
    WIDEST_TEXT: ClassVar[str | None] = None

    def __init__(
        self: Self,
        *,
        font: TextFont,
        text: str,
        color: tuple[int, ...] = WHITE,
        name: str,
        groups: pygame.sprite.LayeredDirty[Any],
        topleft: tuple[int, int] = (0, 0),
    ) -> None:
        """Show a line of text with its top-left corner at ``topleft`` (or move it with ``place``).

        Args:
            font: The font to draw the text in.
            text: The text; it may be empty (the sprite is then made a pixel wide).
            color: The text's color.
            name: The sprite's name.
            groups: The sprite group to add it to.
            topleft: Where the text starts on the screen.

        """
        # Set before TextSprite's __init__, which draws the text (update_text)
        self.line_font = font
        self.fixed_size: tuple[int, int] | None = (
            None if self.WIDEST_TEXT is None else font.size(self.WIDEST_TEXT)
        )
        width, height = font.size(text) if self.fixed_size is None else self.fixed_size
        super().__init__(
            x=topleft[0],
            y=topleft[1],
            # A sprite is made at least a pixel wide; the drawn text then sets its size
            width=max(width, 1),
            height=height,
            name=name,
            text_color=color,
            text=text,
            groups=groups,
        )

    @override
    def update_text(self: Self, text: str) -> None:
        """Draw the text in the line's font: the sprite takes the text's size, or keeps its own.

        Args:
            text: The text.

        """
        rendered_text = self.line_font.render(
            text, antialias=FontManager.antialias(), color=self.text_color
        )
        if self.fixed_size is None:
            self.image = rendered_text
            self.rect.size = self.image.get_size()
            return
        # A transparent surface of the line's fixed size, the text copied in at its left: the
        # maximum of each channel against all zeroes is the text's own pixels, alpha included,
        # so the line looks exactly as the rendered text does, and its rect never changes
        self.image = pygame.Surface(self.fixed_size, pygame.SRCALPHA)
        self.image.blit(rendered_text, (0, 0), special_flags=pygame.BLEND_RGBA_MAX)

    def place(self: Self, *, topleft: tuple[int, int]) -> None:
        """Move the line's top-left corner to ``topleft`` (redrawn only when it moves).

        Args:
            topleft: Where the text starts on the screen.

        """
        if (self.x, self.y) != topleft:
            self.x, self.y = topleft


class TextBoxSprite(BitmappySprite):
    """A text box sprite class."""

    log = LOG

    def __init__(
        self: Self,
        x: int,
        y: int,
        width: int,
        height: int,
        *,
        name: str | None = None,
        _callbacks: Callable[..., Any] | None = None,
        parent: object | None = None,
        groups: pygame.sprite.LayeredDirty[Any] | None = None,
    ) -> None:
        """Initialize a TextBoxSprite.

        Args:
            x (int): The x coordinate of the text box sprite.
            y (int): The y coordinate of the text box sprite.
            width (int): The width of the text box sprite.
            height (int): The height of the text box sprite.
            name (str): The name of the text box sprite.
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
        self.value = None
        self.background_color = (0, 0, 0)
        self.border_width = 1

        self.callbacks: dict[str, Any] = {}

        self.text_box = TextSprite(
            background_color=self.background_color,
            x=x,
            y=y,
            width=self.width - self.border_width,
            height=self.height - self.border_width,
            text=self.value if self.value is not None else '',
            parent=self,
            groups=groups,
        )

        self.x = x
        self.y = y

        self.text_box.x = self.x
        self.text_box.y = self.y

        self.proxies = [self.parent]

    @override
    def update_nested_sprites(self: Self) -> None:
        """Update the nested sprites."""
        self.text_box.dirty = self.dirty

    @override
    def update(self: Self) -> None:
        """Update the text box sprite."""
        self.text_box.background_color = self.background_color
        # At (0, 0) on the box's own image, not at (self.x, self.y), its position on the
        # screen (BUGS.md #164)
        self.image.blit(self.text_box.image, (0, 0))

        # Border drawn with fixed color; hover/click visual feedback not yet implemented
        if self.border_width:
            pygame.draw.rect(
                self.image,
                (128, 128, 128),
                Rect(0, 0, self.width, self.height),
                self.border_width,
            )

    @override
    def on_left_mouse_button_down_event(self: Self, event: MouseButtonEvent) -> None:
        """Handle left mouse button down events.

        Args:
            event (MouseButtonEvent): The event to handle.

        """
        self.background_color = (128, 128, 128)
        mark_dirty_for_redraw(self)

    @override
    def on_left_mouse_button_up_event(self: Self, event: MouseButtonEvent) -> None:
        """Handle left mouse button up events.

        Args:
            event (MouseButtonEvent): The event to handle.

        """
        self.background_color = (0, 0, 0)
        mark_dirty_for_redraw(self)


class Scrollbar:
    """A reusable scrollbar component for scrollable widgets.

    Handles rendering and interaction for vertical scrollbars.
    """

    def __init__(
        self,
        x: float,
        y: float,
        width: float,
        height: float,
        *,
        total_items: int,
        visible_items: int,
        scroll_offset: float = 0,
    ) -> None:
        """Initialize the scrollbar.

        Args:
            x: X position relative to parent surface
            y: Y position relative to parent surface
            width: Scrollbar width in pixels
            height: Scrollbar track height in pixels
            total_items: Total number of items (e.g., total lines)
            visible_items: Number of visible items (e.g., visible lines)
            scroll_offset: Current scroll position (0 to max_scroll)

        """
        self.x: int | float = x
        self.y: int | float = y
        self.width: int | float = width
        self.height: int | float = height
        self.total_items: int = total_items
        self.visible_items: int = visible_items
        self.scroll_offset: float = scroll_offset

        # Visual styling
        self.track_color = (40, 40, 40)
        self.thumb_color = (128, 128, 128)
        self.thumb_hover_color = (160, 160, 160)
        self.thumb_drag_color = (180, 180, 180)

        # Interaction state
        self.is_dragging = False
        self.is_hovering = False
        self.drag_start_y = 0
        self.drag_start_offset = 0

    @property
    def max_scroll(self) -> float:
        """Maximum scroll offset."""
        return max(0, self.total_items - self.visible_items)

    @property
    def is_visible(self) -> bool:
        """Whether scrollbar should be visible."""
        return self.total_items > self.visible_items

    @property
    def thumb_height(self) -> int | float:
        """Calculate thumb height based on content ratio."""
        if self.total_items <= 0:
            return self.height
        ratio = self.visible_items / self.total_items
        return max(20, int(ratio * self.height))

    @property
    def thumb_y(self) -> int | float:
        """Calculate thumb Y position."""
        if self.max_scroll <= 0:
            return self.y
        ratio = self.scroll_offset / self.max_scroll
        available_space = self.height - self.thumb_height
        return self.y + int(ratio * available_space)

    def get_thumb_rect(self) -> pygame.Rect:
        """Get the thumb rectangle for hit testing.

        Returns:
            pygame.Rect: The thumb rect.

        """
        return pygame.Rect(self.x, self.thumb_y, self.width, self.thumb_height)

    def update(self, total_items: int, visible_items: int, scroll_offset: float) -> None:
        """Update scrollbar state.

        Args:
            total_items: New total items count
            visible_items: New visible items count
            scroll_offset: New scroll offset

        """
        self.total_items = total_items
        self.visible_items = visible_items
        self.scroll_offset = max(0, min(scroll_offset, self.max_scroll))

    def handle_mouse_down(self, mouse_pos: tuple[int, int]) -> bool:
        """Handle mouse button down event.

        Args:
            mouse_pos: Absolute mouse position

        Returns:
            True if event was handled

        """
        if not self.is_visible:
            return False

        thumb_rect = self.get_thumb_rect()

        if thumb_rect.collidepoint(mouse_pos):
            # Start dragging thumb
            self.is_dragging = True
            self.drag_start_y = mouse_pos[1]
            self.drag_start_offset = self.scroll_offset
            return True

        # Check if clicked on track (above or below thumb)
        track_rect = pygame.Rect(self.x, self.y, self.width, self.height)
        if track_rect.collidepoint(mouse_pos):
            # Jump to clicked position
            # mouse_pos is already relative to widget, self.y is scrollbar's y in widget
            # So we need to subtract self.y to get position within scrollbar
            relative_y = mouse_pos[1] - self.y
            # Clamp to valid range
            relative_y = max(0, min(relative_y, self.height))
            ratio = relative_y / self.height
            new_offset = ratio * self.max_scroll
            self.scroll_offset = max(0, min(new_offset, self.max_scroll))
            return True

        return False

    def handle_mouse_up(self, _mouse_pos: tuple[int, int]) -> bool:
        """Handle mouse button up event.

        Args:
            _mouse_pos: Absolute mouse position

        Returns:
            True if event was handled

        """
        if self.is_dragging:
            self.is_dragging = False
            return True
        return False

    def handle_mouse_motion(self, mouse_pos: tuple[int, int]) -> bool:
        """Handle mouse motion event.

        Args:
            mouse_pos: Absolute mouse position

        Returns:
            True if event was handled

        """
        if not self.is_visible:
            self.is_hovering = False
            return False

        # Update hover state
        thumb_rect = self.get_thumb_rect()
        self.is_hovering = thumb_rect.collidepoint(mouse_pos)

        # Handle dragging
        if self.is_dragging:
            delta_y = mouse_pos[1] - self.drag_start_y
            # Convert pixel delta to scroll offset delta
            if self.height > self.thumb_height:
                scroll_per_pixel = self.max_scroll / (self.height - self.thumb_height)
                delta_scroll = delta_y * scroll_per_pixel
                new_offset = self.drag_start_offset + delta_scroll
                self.scroll_offset = max(0, min(new_offset, self.max_scroll))
            return True

        return False

    def draw(self, surface: pygame.Surface) -> None:
        """Draw the scrollbar on the given surface.

        Args:
            surface: Surface to draw on (parent widget's image)

        """
        if not self.is_visible:
            return

        # Draw track
        pygame.draw.rect(surface, self.track_color, (self.x, self.y, self.width, self.height))

        # Choose thumb color based on state
        if self.is_dragging:
            thumb_color = self.thumb_drag_color
        elif self.is_hovering:
            thumb_color = self.thumb_hover_color
        else:
            thumb_color = self.thumb_color

        # Draw thumb
        pygame.draw.rect(
            surface,
            thumb_color,
            (self.x, self.thumb_y, self.width, self.thumb_height),
        )


class MultiLineTextBox(BitmappySprite):
    """A multi-line text box sprite class.

    The box tells its owner what happened through the callback it is given, never through a
    handler looked up on its parent:

    - ``on_submit(text)``: Ctrl+Enter (or Cmd+Enter) was pressed while the box has the focus.
      ``text`` is the box's ``text``.

    The box's ``text`` is the text as it was typed or assigned; the cursor and the selection are
    positions in it. ``wrapped_text`` is the text as it is drawn: wrapped to the box's width, with
    a newline at each wrap. Use it to count or lay out drawn lines (``text`` once gave it).

    The box gives up the focus and then calls ``on_submit``, and does nothing after it returns, so
    the callback may remove the box, replace it, or activate it again to keep typing. Without
    ``on_submit``, Ctrl+Enter is only logged and the box keeps the focus. The callback is the one
    given when the box is built; to change it later, set the box's ``on_submit``. A subclass's own
    ``on_submit`` method is never called: the constructor's value, ``None`` included, replaces it.
    Pass it: ``on_submit=self.on_submit``.

    The selection is ``selection_start`` and ``selection_end`` (positions in ``text``; Shift with
    Left or Right extends it, Ctrl+A selects all) and is drawn highlighted. It works as in any text
    editor: moving the cursor (a click, an arrow key) ends it; typing, Return, Backspace, Delete
    and paste replace or remove it; cut and copy take it. With no selection at all (both
    attributes None) they take all the text; a selection that starts where it ends (Shift+Right
    then Shift+Left) is a selection of nothing, so they take nothing. Positions never outlive the
    text they point into: assigning other text to ``text`` ends the selection too, and so does the
    end of editing (Escape, a click elsewhere, ``deactivate()``, the scene taking the focus away),
    so a box that lost the focus any of those ways shows none. Ctrl+Enter with an ``on_submit``
    ends editing too (the cursor stays, the selection ends, and ``on_submit`` still gets the whole
    text); without one, editing has not ended: the box keeps the focus and the selection.

    The highlight is a rectangle for each line shown that holds selected text; a line drawn
    through the shaping helper (Arabic, Thai and the like), whose characters' places are not
    measured, is highlighted from its start to the end of its drawn width when any of it is
    selected. A program that sets ``cursor_pos`` (kept within the text) keeps the selection as it
    was; one that sets ``selection_start`` or ``selection_end`` itself must keep them within the
    text (reading clamps them).

    The wheel scrolls the box under the pointer, being edited or not, three lines a notch, and
    stops at the text's ends (``TAKES_MOUSE_WHEEL``: the scene does nothing for it and does not
    hear of the turn). Scrolling, by the wheel or the scrollbar, moves the view alone: the cursor
    and the selection stay where they are, out of view if need be, and a key that types or moves
    the cursor (or a program that sets it) brings the cursor back into view.

    A new width, height or font (``width``, ``height``, ``rect``, ``font``) lays the same text out
    again, at the next frame or input: ``text``, the cursor and the selection stay as they are. The
    cursor of a box being edited is in view afterwards, as is one that was in view before; else the
    line at the top still holds the character it started with. A new font is a new font object: a
    font changed in place (its size or style set on the object) is not seen, and fonts from
    ``FontManager`` are shared by every user, so give the box another font object instead.

    Moving a game to the callback: the box once looked up ``on_text_submit_event`` on its parent,
    and no longer does, with no error for a parent that still defines it. Pass it to the box
    instead: ``on_submit=self.on_text_submit_event``. It is called with a positional argument.
    ``Scene`` once had that method too (it logged the text) and no longer does: a game's own one
    drops its ``@override`` and any call to ``super()``'s. A box whose parent was a scene gave up
    the focus at Ctrl+Enter even when the game defined no handler; it now needs an ``on_submit``
    to do so. The old name was looked up at each Ctrl+Enter, so a handler replaced on the parent,
    or a ``parent`` set later, took effect; the box keeps the callback it was given.
    """

    log = LOG
    TAKES_MOUSE_WHEEL: ClassVar[bool] = True

    def __init__(
        self: Self,
        x: int,
        y: int,
        width: int,
        height: int,
        *,
        name: str | None = None,
        text: str = '',
        parent: object | None = None,
        groups: pygame.sprite.LayeredDirty[Any] | None = None,
        on_submit: Callable[[str], None] | None = None,
    ) -> None:
        """Initialize a MultiLineTextBox.

        Args:
            x: The x coordinate of the box.
            y: The y coordinate of the box.
            width: The width of the box.
            height: The height of the box.
            name: The name of the box.
            text: The text to show at first.
            parent: The scene or widget the box belongs to. The box calls nothing on it: following
                ``parent`` finds the scene whose cleanup must let go of the focus
                (glitchygames/testing/input_focus.py).
            groups: The sprite groups to add the box to.
            on_submit: Called with the text when it is submitted.

        """
        if groups is None:
            groups = pygame.sprite.LayeredDirty()

        self.log.debug(
            'Creating MultiLineTextBox: name=%s, pos=(%s, %s), size=(%s, %s)',
            name,
            x,
            y,
            width,
            height,
        )

        super().__init__(
            x=x,
            y=y,
            width=width,
            height=height,
            name=name,
            parent=parent,
            groups=groups,
            focusable=True,
        )

        self.on_submit = on_submit

        # The typed text and the text as drawn: empty until the setter wraps the given text, at the
        # end, where the font and the scrollbar it needs are there
        self._original_text: str = ''
        self._text: str = ''
        # Where each character of the drawn text is in the typed text (see _wrap_text)
        self._typed_positions: list[int] = []
        self.is_active = False
        self.cursor_visible = True
        self.cursor_blink_time = clock.frame_clock_milliseconds()
        self.cursor_blink_rate = 530
        self._cursor_pos = 0
        self._last_update_time = clock.frame_clock_milliseconds()
        self._frame_count = 0

        # Initialize selection attributes
        self.selection_start = None
        self.selection_end = None

        # Initialize hover tracking
        self.is_hovered = False

        # Force continuous updates
        self.dirty = 2

        self.image = pygame.Surface((width, height), pygame.SRCALPHA)
        self.image = self.image.convert_alpha()

        # Use FontManager for consistent font handling
        self.font: GameFont = FontManager.get_font()
        self.text_color: tuple[int, ...] = WHITE
        self.cursor_color: tuple[int, ...] = WHITE
        self.base_text_color: tuple[int, ...] = WHITE  # Store base color for hover effects

        # Add scroll tracking
        self.scroll_offset: int = 0
        # Whether the next frame scrolls to the cursor: it was placed, or used, since the last one
        # (see _keep_cursor_in_view)
        self._cursor_is_to_be_shown = True
        # The font the ink extent was measured for, and the extent (see _ink_extent)
        self._measured_ink_extent: tuple[GameFont, InkExtent] | None = None
        # Account for top/bottom padding (5px each = 10px total)
        self.visible_lines: int = int((self.height - 10) // self._get_line_height())
        # What the text, the image and the scrollbar are laid out for (_lay_out_again_if_changed)
        self._laid_out_for = (self.width, self.height, self.font)

        # Create scrollbar component
        scrollbar_width = 8
        self.scrollbar = Scrollbar(
            x=self.width - scrollbar_width - 2,
            y=2,
            width=scrollbar_width,
            height=self.height - 4,
            total_items=1,  # Will be updated when text is set
            visible_items=self.visible_lines,
            scroll_offset=0,
        )

        # Wrapped and scrolled to its end, as text assigned later is
        self.text = text

    def _character_advances(self, text: str) -> list[int]:
        """Return how far each character of the text moves the pen (its advance), in pixels.

        A character the font has no glyph for advances 0.

        Returns:
            list[int]: One advance per character.

        """
        # Each character's metrics hold its horizontal advance at index 4, for pygame.freetype
        # (get_metrics) and pygame.font (metrics) alike; a character with no glyph has None
        if hasattr(self.font, 'get_metrics'):
            metrics = self.font.get_metrics(text)
        else:
            metrics = self.font.metrics(text)
        return [
            int(character_metrics[ADVANCE_METRIC_INDEX]) if character_metrics else 0
            for character_metrics in metrics
        ]

    def _left_bearing(self, text: str) -> int:
        """Return how far right of the pen the text's first ink column is, in pixels.

        A pygame.freetype render starts at the first ink column, so the characters' advances are
        measured from the pen position that many pixels to the left; a pygame.font render
        includes the bearing, so it is 0.

        Returns:
            int: The left bearing (0 for empty text or a pygame.font font).

        """
        if not text or not hasattr(self.font, 'get_metrics'):
            return 0
        return int(self.font.get_rect(text).x)

    def _get_text_width(self, text: str) -> int:
        """Get text width for both pygame.font and pygame.freetype fonts.

        Returns:
            int: The text width.

        """
        if hasattr(self.font, 'get_rect'):
            # pygame.freetype.Font - use get_rect() method
            return self.font.get_rect(text).width
        # pygame.font.Font - size() is a method
        return self.font.size(text)[0]

    def _wrap_typed_line(self, line: str, max_width: float) -> list[tuple[int, str]]:
        """Wrap one typed line (no newline in it) to fit within the specified width.

        The space a line wraps at becomes the break, and spaces that would start a drawn line are
        dropped. So is one that would end it past the width, at the end of the typed line. A
        typed line always gives at least one drawn line, if an empty one (a line of spaces alone,
        wider than the width), so the line breaks around it are kept.

        Returns:
            list[tuple[int, str]]: Each drawn line with the column of the typed line it starts at.
                A drawn line is a run of the typed one: its characters follow each other there.

        """
        # If the line already fits, keep it as is
        if not line or self._get_text_width(line) <= max_width:
            return [(0, line)]

        drawn_lines: list[tuple[int, str]] = []
        current_start = 0
        current_line = ''
        word_start = 0
        for word in line.split(' '):
            test_line = f'{current_line} {word}' if current_line else word
            if self._get_text_width(test_line) <= max_width:
                if not current_line:
                    current_start = word_start
                current_line = test_line
            elif current_line:
                # Current line is full, start a new one
                drawn_lines.append((current_start, current_line))
                current_start, current_line = word_start, word
            else:
                # Single word is too long, force it on its own line
                drawn_lines.append((word_start, word))
            word_start += len(word) + 1

        # Add the last line if there's content, or the only one
        if current_line or not drawn_lines:
            drawn_lines.append((current_start, current_line))
        return drawn_lines

    def _wrap_text(self, text: str, max_width: float) -> tuple[str, list[int]]:
        """Wrap text to fit within the specified width, recording where each character came from.

        The record is what the cursor, the clicks, Up, Down and the highlight map positions with.
        Only the wrap knows which spaces it dropped: comparing the two texts afterwards cannot
        tell a space dropped before a typed newline from a space that became a break
        (bugs/2026-12-16-multi-line-text-box-loses-a-newline-after-a-dropped-space.md).

        Returns:
            tuple[str, list[int]]: The wrapped text, and for each of its characters the position
                in ``text`` of the one it stands for, in ascending order: itself, the typed
                newline, or the space the line wrapped at. A dropped space is in no entry.

        """
        wrapped_lines: list[str] = []
        typed_positions: list[int] = []
        typed_line_start = 0
        for typed_line in text.split('\n'):
            # The break before this typed line's first drawn line is the newline typed before it
            break_position = typed_line_start - 1
            for column, drawn_line in self._wrap_typed_line(typed_line, max_width):
                if wrapped_lines:
                    typed_positions.append(break_position)
                first = typed_line_start + column
                # The break after this drawn line, if the typed line goes on, is the next space
                break_position = first + len(drawn_line)
                typed_positions.extend(range(first, break_position))
                wrapped_lines.append(drawn_line)
            typed_line_start += len(typed_line) + 1

        return '\n'.join(wrapped_lines), typed_positions

    def _wrap_to_the_width(self) -> None:
        """Wrap the typed text to the box's width, in its font."""
        available_width = self.width - 10  # 5px padding on each side
        self._text, self._typed_positions = self._wrap_text(self._original_text, available_width)

    def _lay_out_again_if_changed(self) -> None:
        """Lay the text out again if the box's width, height or font has changed.

        Asked before anything that reads the layout (a frame, an input, ``wrapped_text``) rather
        than done as they are set: a program may change ``rect`` in place, which tells nobody.

        The typed text, the cursor and the selection stay. The line at the top keeps the character
        it started with, unless the cursor was in view, or the box is being edited: then the
        cursor is in view.
        """
        layout = (self.width, self.height, self.font)
        if layout == self._laid_out_for:
            return
        self._laid_out_for = layout

        cursor_line, _ = self._get_cursor_line_and_column_in_wrapped_text(self.cursor_pos)
        shows_cursor = self.is_active or (
            0 <= cursor_line - self.scroll_offset < self.visible_lines
        )
        top_position = self._map_wrapped_position_to_original(int(self.scroll_offset), 0)

        size = (max(0, int(self.width)), max(0, int(self.height)))
        self.image = pygame.Surface(size, pygame.SRCALPHA).convert_alpha()
        self.visible_lines = int((self.height - 10) // self._get_line_height())
        self.scrollbar.x = self.width - self.scrollbar.width - 2
        self.scrollbar.height = self.height - 4
        self._wrap_to_the_width()

        top_line, _ = self._get_cursor_line_and_column_in_wrapped_text(top_position)
        self._scroll_to(top_line)
        if shows_cursor:
            self._scroll_to_the_cursor()
        self.dirty = 2

    def _map_cursor_pos_to_wrapped_text(self, original_pos: int) -> int:
        """Map cursor position from original text to wrapped text position.

        Returns:
            int: The resulting integer value.

        """
        # The drawn characters that stand for something typed before the position: a space the wrap
        # dropped is none of them, so the position after it is drawn where the one before it is
        return min(bisect_left(self._typed_positions, original_pos), len(self._text))

    def _get_cursor_line_and_column_in_wrapped_text(
        self,
        original_cursor_pos: int,
    ) -> tuple[int, int]:
        """Get the line and column of the cursor in the wrapped text.

        Returns:
            tuple[int, int]: The cursor line and column in wrapped text.

        """
        # Map cursor position to wrapped text
        wrapped_cursor_pos = self._map_cursor_pos_to_wrapped_text(original_cursor_pos)

        # Count lines before cursor in wrapped text
        lines_before_cursor = self._text[:wrapped_cursor_pos].count('\n')

        # Find the start of the current line in wrapped text
        current_line_start = (
            self._text[:wrapped_cursor_pos].rindex('\n') + 1
            if '\n' in self._text[:wrapped_cursor_pos]
            else 0
        )

        # Calculate column position
        column_pos = wrapped_cursor_pos - current_line_start

        return lines_before_cursor, column_pos

    def _move_cursor_up(self) -> None:
        """Move cursor up one line in the wrapped text."""
        current_line, current_column = self._get_cursor_line_and_column_in_wrapped_text(
            self.cursor_pos,
        )

        if current_line > 0:
            # Move to the previous line
            wrapped_lines = self._text.split('\n')
            prev_line = wrapped_lines[current_line - 1]

            # Try to maintain the same column position, but don't exceed the line length
            target_column = min(current_column, len(prev_line))

            # Calculate the new cursor position in the original text
            new_cursor_pos = self._map_wrapped_position_to_original(current_line - 1, target_column)
            self._move_cursor(new_cursor_pos)
        else:
            # Already at the top line, move to the beginning
            self._move_cursor(0)

    def _move_cursor_down(self) -> None:
        """Move cursor down one line in the wrapped text."""
        current_line, current_column = self._get_cursor_line_and_column_in_wrapped_text(
            self.cursor_pos,
        )

        wrapped_lines = self._text.split('\n')
        if current_line < len(wrapped_lines) - 1:
            # Move to the next line
            next_line = wrapped_lines[current_line + 1]

            # Try to maintain the same column position, but don't exceed the line length
            target_column = min(current_column, len(next_line))

            # Calculate the new cursor position in the original text
            new_cursor_pos = self._map_wrapped_position_to_original(current_line + 1, target_column)
            self._move_cursor(new_cursor_pos)
        else:
            # Already at the bottom line, move to the end
            self._move_cursor(len(self._original_text))

    def _map_wrapped_position_to_original(self, line: int, column: int) -> int:
        """Map a position in wrapped text (line, column) back to original text position.

        Returns:
            int: The resulting integer value.

        """
        wrapped_lines = self._text.split('\n')

        if line >= len(wrapped_lines):
            return len(self._original_text)

        # Get the text up to the target position in wrapped text
        target_wrapped_pos = sum(len(wrapped_lines[i]) + 1 for i in range(line)) + column
        target_wrapped_pos = min(target_wrapped_pos, len(self._text))

        # Where the drawn character at the target was typed. A dropped space before it is skipped,
        # so the cursor lands before the character shown there, not before the invisible space
        if target_wrapped_pos < len(self._typed_positions):
            return self._typed_positions[target_wrapped_pos]

        # Past the last drawn character: the end of the text
        return len(self._original_text)

    @property
    def text(self) -> str:
        """The text as it was typed or assigned: no wrap adds a newline or drops a space."""
        return self._original_text

    @text.setter
    def text(self, value: str) -> None:
        """Set the text content with automatic wrapping and auto-scroll to bottom."""
        if value != self._original_text:
            # The selection's positions point into the text that is going away
            self._clear_selection()
            # Store the original text before wrapping
            self._original_text = str(value)
            self._wrap_to_the_width()

            # Move cursor to end of ORIGINAL text for auto-scroll to work
            self.cursor_pos = len(self._original_text)

            # Auto-scroll to bottom to show latest content
            total_lines = len(self._text.split('\n'))
            if total_lines > self.visible_lines:
                self.scroll_offset = total_lines - self.visible_lines
            else:
                self.scroll_offset = 0

            # Update scrollbar state
            self.scrollbar.update(total_lines, self.visible_lines, self.scroll_offset)

            self.dirty = 2

    @property
    def wrapped_text(self) -> str:
        """The text as it is drawn: wrapped to the box's width, a newline at each wrap."""
        self._lay_out_again_if_changed()
        return self._text

    @property
    def cursor_pos(self) -> int:
        """The cursor's position in ``text``: 0 before its first character, ``len(text)`` after."""
        return self._cursor_pos

    @cursor_pos.setter
    def cursor_pos(self, value: int) -> None:
        """Place the cursor, kept within the text (a position past either end is its end).

        Setting it does not touch the selection: a program that moves the cursor this way keeps
        the selection it had (Shift with an arrow key then extends it to the new position). The
        keys and clicks go through ``_move_cursor``, which ends it. A box being edited scrolls to
        the cursor at the next frame.
        """
        self._cursor_pos = max(0, min(value, len(self._original_text)))
        self._cursor_is_to_be_shown = True

    def _clear_selection(self) -> None:
        """Select nothing."""
        self.selection_start = None
        self.selection_end = None

    def _end_editing(self) -> None:
        """End editing: give up the focus, and with it the selection.

        Every way editing ends comes here (Escape, Ctrl+Enter with an ``on_submit``, a click
        elsewhere, ``deactivate()``, the scene taking the focus away), so a box that no longer has
        the focus shows no selection. It may be called more than once (a scene unfocuses every
        sprite a press is not on).
        """
        self.is_active = False
        release_input_focus(holder=self)
        self._clear_selection()

    def _selected_range(self) -> tuple[int, int] | None:
        """Return the selected positions of ``text`` in order, or None when nothing is selected.

        A selection that starts where it ends (Shift+Right then Shift+Left) selects nothing.

        Returns:
            tuple[int, int] | None: The first selected position and the one after the last.

        """
        if self.selection_start is None or self.selection_end is None:
            return None
        length = len(self._original_text)
        start = max(0, min(self.selection_start, self.selection_end, length))
        end = min(max(self.selection_start, self.selection_end), length)
        if start >= end:
            return None
        return start, end

    def _move_cursor(self, position: int) -> None:
        """Move the cursor to a position of ``text``: the selection ends, as in any text editor."""
        self.cursor_pos = position
        self._clear_selection()

    def _replace_range(self, start: int, end: int, replacement: str) -> None:
        """Replace the typed text from ``start`` to ``end`` and put the cursor after it.

        Every edit goes through here (typing, Return, Backspace, Delete, paste, cut), so the
        selection ends with the text it pointed into, even when the replacement equals what it
        replaces.
        """
        self._clear_selection()
        self.text = self._original_text[:start] + replacement + self._original_text[end:]
        self.cursor_pos = start + len(replacement)

    def _selection_highlight_rectangles(
        self, shaped_lines: dict[str, ShapedLine | None] | None = None
    ) -> list[pygame.Rect]:
        """Return where the selected text is highlighted, in the box's own coordinates.

        One rectangle for each shown line that holds selected text, from the drawn position of its
        first selected character to the end of its last (the selection and the drawing are
        positions in ``text`` and ``wrapped_text``, mapped as the cursor is). A line break the
        selection holds (a typed newline, or a space where the text wraps) is a space's width at
        the end of its line, so a selected empty line shows too. A space the wrap drops is not
        drawn, so nothing shows for it. Lines scrolled out of view have none.

        Args:
            shaped_lines: The shaped lines the drawing has already rendered, by text, so a
                selected shaped line is not rendered twice in a frame (None: render here).

        Returns:
            list[pygame.Rect]: The rectangles, from the top line down (none without a selection).

        """
        selected = self._selected_range()
        if selected is None:
            return []
        wrapped_start = self._map_cursor_pos_to_wrapped_text(selected[0])
        wrapped_end = self._map_cursor_pos_to_wrapped_text(selected[1])
        first_shown = int(self.scroll_offset)

        lines = self._text.split('\n')
        rectangles: list[pygame.Rect] = []
        line_start = 0
        for line_index, line in enumerate(lines):
            line_end = line_start + len(line)
            if first_shown <= line_index < first_shown + self.visible_lines:
                rectangle = self._line_highlight_rectangle(
                    line=line,
                    line_start=line_start,
                    selected_wrapped_range=(wrapped_start, wrapped_end),
                    shown_line=line_index - first_shown,
                    shaped_lines=shaped_lines,
                )
                if rectangle is not None:
                    rectangles.append(rectangle)
            line_start = line_end + 1
        return rectangles

    def _line_highlight_rectangle(
        self,
        *,
        line: str,
        line_start: int,
        selected_wrapped_range: tuple[int, int],
        shown_line: int,
        shaped_lines: dict[str, ShapedLine | None] | None,
    ) -> pygame.Rect | None:
        """Return the highlight of one shown line of ``wrapped_text``, or None if none of it is.

        Args:
            line: The line as drawn.
            line_start: Where the line starts in ``wrapped_text``.
            selected_wrapped_range: The selection's start and end in ``wrapped_text``.
            shown_line: The line's place among the lines shown (0 is the top one).
            shaped_lines: The lines already rendered by the drawing, by text, or None.

        Returns:
            pygame.Rect | None: The rectangle, in the box's own coordinates.

        """
        wrapped_start, wrapped_end = selected_wrapped_range
        line_end = line_start + len(line)
        first = max(wrapped_start, line_start) - line_start
        last = min(wrapped_end, line_end) - line_start
        # The last line's end is the text's end, which no selection reaches past
        holds_break = wrapped_start <= line_end < wrapped_end
        if last <= first and not holds_break:
            return None
        if shaped_lines is not None:
            shaped = shaped_lines.get(line)
        elif line:
            shaped = shaped_line(
                font=self.font,
                text=line,
                color=self.text_color,
                antialias=FontManager.antialias(),
            )
        else:
            shaped = None
        if shaped is not None:
            # Drawn as one piece from x = 5: the width the shaping helper drew, as a whole
            left = 5 if last > first else 5 + shaped.surface.get_width()
            right = 5 + shaped.surface.get_width()
        else:
            advances = self._character_advances(line) if line else []
            pen = 5 - self._left_bearing(line)
            left = pen + sum(advances[:first])
            right = pen + sum(advances[:last])
        if holds_break:
            right += self._character_advances(' ')[0]
        line_height = self._get_line_height()
        rectangle = pygame.Rect(left, 5 + shown_line * line_height, right - left, line_height)
        rectangle = rectangle.clip(pygame.Rect(1, 1, self.width - 2, self.height - 2))
        return rectangle if rectangle.width > 0 else None

    def _ink_extent(self) -> InkExtent:
        """Return the current font's ink extent, with room for shaped lines, measured once per font.

        A line needing shaping is drawn by pygame.font (``ink_extent_with_shaped_lines``: the
        extent covers it for a face that has such a script, whatever the text, so lines never move
        while one is typed). Measuring renders the font's glyphs (tens of milliseconds), so the
        engine context keeps one measurement per font file, size and style (``INK_EXTENTS_SLOT``:
        every box in the same font shares it), and update() runs every frame, so the box also
        keeps the extent with the font object it was asked for.

        Returns:
            The rise and drop of the current font's ink and its shaped lines' ink.

        """
        measured = self._measured_ink_extent
        if measured is None or measured[0] is not self.font:
            measured = (self.font, ink_extent_with_shaped_lines(font=self.font))
            self._measured_ink_extent = measured
        return measured[1]

    def _get_line_height(self) -> int:
        """Get the line height for the current font: no glyph reaches into the next line.

        Returns:
            Line height in pixels.

        """
        return self._ink_extent().height

    def _get_border_color(self) -> tuple[int, int, int]:
        """Get the border color based on active/hover state.

        Returns:
            RGB color tuple.

        """
        if self.is_active:
            return FOCUSED_BORDER_COLOR
        if self.is_hovered:
            return (100, 150, 255)
        return WHITE

    def _keep_cursor_in_view(self) -> None:
        """Scroll to the cursor's line if it was placed or used since the last time.

        Only when the box is active (being edited), and not at every frame: the wheel and the
        scrollbar may leave the cursor out of view.
        """
        if not self.is_active or not self._cursor_is_to_be_shown:
            return
        self._cursor_is_to_be_shown = False
        self._scroll_to_the_cursor()

    def _scroll_to_the_cursor(self) -> None:
        """Scroll as little as brings the cursor's line into view."""
        cursor_line, _ = self._get_cursor_line_and_column_in_wrapped_text(self.cursor_pos)
        if cursor_line - self.scroll_offset >= self.visible_lines:
            self.scroll_offset = cursor_line - self.visible_lines + 1
            self.scrollbar.scroll_offset = self.scroll_offset
        elif cursor_line < self.scroll_offset:
            self.scroll_offset = cursor_line
            self.scrollbar.scroll_offset = self.scroll_offset

    def _scroll_to(self, line: int) -> None:
        """Show a line of ``wrapped_text`` at the top, or as near it as the text's ends allow."""
        total_lines = self._text.count('\n') + 1
        self.scroll_offset = max(0, min(line, total_lines - self.visible_lines))
        self.scrollbar.update(total_lines, self.visible_lines, self.scroll_offset)

    def _take_the_scrollbars_place(self) -> None:
        """Show what the scrollbar was moved to: the player's own scroll, so the cursor waits."""
        self.scroll_offset = int(self.scrollbar.scroll_offset)
        self._cursor_is_to_be_shown = False
        self.dirty = 2

    def _render_visible_lines(self, text_color: tuple[int, ...], line_height: int) -> None:
        """Render visible text lines with scrolling."""
        if not self._text:
            return

        lines = self._text.split('\n')

        self._keep_cursor_in_view()

        start_idx = int(self.scroll_offset)
        end_idx = int(self.scroll_offset + self.visible_lines)
        visible_lines = lines[start_idx:end_idx]

        # Each line needing shaping is rendered once, for its highlight and for the drawing
        shaped_lines = {
            line: shaped_line(
                font=self.font, text=line, color=text_color, antialias=FontManager.antialias()
            )
            for line in visible_lines
            if line
        }

        # Under the text, which is drawn over it
        for rectangle in self._selection_highlight_rectangles(shaped_lines):
            self.image.fill(SELECTION_HIGHLIGHT_COLOR, rectangle)

        # Every line's baseline sits the font's rise below the line's top
        rise = self._ink_extent().rise
        y_offset = 5
        for line in visible_lines:
            if line:  # Only render non-empty lines
                shaped = shaped_lines[line]
                if shaped is not None:
                    # The shaped line's baseline (its ascent) goes where every line's is
                    text_surface = shaped.surface
                    line_top = y_offset + rise - shaped.ascent
                elif hasattr(self.font, 'get_rect'):
                    render_result = self.font.render(line, text_color)
                    if isinstance(render_result, tuple):
                        # A freetype render is cropped to its ink, whose top is ink.y above the
                        # baseline: lowered by the rest of the rise, 'ace' shares 'Ace's baseline
                        text_surface, ink = render_result
                        line_top = y_offset + rise - ink.y
                    else:  # pragma: no cover - a freetype font's render returns (surface, rect)
                        text_surface = render_result
                        line_top = y_offset
                else:
                    # pygame.font renders the whole line box, its baseline at the ascent (the rise)
                    font_result = self.font.render(
                        line, antialias=FontManager.antialias(), color=text_color
                    )
                    text_surface = font_result[0] if isinstance(font_result, tuple) else font_result
                    line_top = y_offset
                self.image.blit(text_surface, (5, line_top))
            y_offset += line_height

    def _update_cursor_blink(self, current_time: int, line_height: int) -> None:
        """Handle cursor blinking and drawing."""
        if not self.is_active:
            return

        time_since_blink = current_time - self.cursor_blink_time
        if time_since_blink >= self.cursor_blink_rate:
            self.cursor_visible = not self.cursor_visible
            self.cursor_blink_time = current_time

        if not self.cursor_visible:
            return

        lines_before_cursor, column_pos = self._get_cursor_line_and_column_in_wrapped_text(
            self.cursor_pos,
        )

        # Only draw cursor if it's in the visible range
        if not (
            self.scroll_offset <= lines_before_cursor < self.scroll_offset + self.visible_lines
        ):
            return

        # Get the current line text in wrapped text
        # lines_before_cursor counts the newlines before the cursor, so the line exists
        wrapped_lines = self._text.split('\n')
        current_line_text = wrapped_lines[lines_before_cursor]
        text_up_to_cursor = current_line_text[:column_pos]
        text_width = self._get_text_width(text_up_to_cursor)

        cursor_x = text_width + 5
        cursor_y = 5 + ((lines_before_cursor - self.scroll_offset) * line_height)

        pygame.draw.line(
            self.image,
            self.cursor_color,
            (cursor_x, cursor_y),
            (cursor_x, cursor_y + line_height),
            2,
        )

    @override
    def update(self) -> None:
        """Update the multi-line text box."""
        self._frame_count += 1
        current_time = clock.frame_clock_milliseconds()
        self._lay_out_again_if_changed()
        line_height = self._get_line_height()

        # update() runs every frame (dirty = 2), so skip the whole frame dump unless it is logged
        if self.log.isEnabledFor(logging.DEBUG):
            time_since_last_update = current_time - self._last_update_time
            self.log.debug('\n--- Frame %s ---', self._frame_count)
            self.log.debug('Update called after %sms', time_since_last_update)
            self.log.debug(
                'State: active=%s, cursor_visible=%s', self.is_active, self.cursor_visible
            )
            self.log.debug('Dirty flag: %s', self.dirty)

        self._last_update_time = current_time

        # Clear background
        self.image.fill((32, 32, 32, 200))

        # Draw border
        border_color = self._get_border_color()
        pygame.draw.rect(self.image, border_color, (0, 0, self.width, self.height), 1)

        # Set text color based on hover state
        if self.is_hovered and not self.is_active:
            current_text_color = (150, 200, 255)
        else:
            current_text_color = self.base_text_color

        self._render_visible_lines(current_text_color, line_height)
        self._update_cursor_blink(current_time, line_height)

        # Update and draw scrollbar
        if self._text:
            total_lines = len(self._text.split('\n'))
            self.scrollbar.update(total_lines, self.visible_lines, self.scroll_offset)
            self.scrollbar.draw(self.image)

        # Force continuous updates
        self.dirty = 2

    @override
    def on_left_mouse_button_down_event(self, event: MouseButtonEvent) -> None:
        """Handle left mouse button down events."""
        self._lay_out_again_if_changed()
        self.log.debug('\n--- Mouse Event ---')
        self.log.debug('Mouse down at %s', event.pos)
        self.log.debug('Current rect: %s', self.rect)
        self.log.debug(
            'Current state: active=%s, cursor_visible=%s', self.is_active, self.cursor_visible
        )

        # Convert absolute mouse position to widget-relative coordinates
        if self.rect.collidepoint(event.pos):
            relative_pos = (int(event.pos[0] - self.rect.x), int(event.pos[1] - self.rect.y))

            # Check if scrollbar handled the event
            if self.scrollbar.handle_mouse_down(relative_pos):
                self._take_the_scrollbars_place()
                return

        if self.rect.collidepoint(event.pos):
            self.is_active = True
            self.cursor_visible = True
            self.cursor_blink_time = clock.frame_clock_milliseconds()
            # Text input on, and key repeat for backspace (500ms delay, 50ms interval), until the
            # box loses the focus and the game gets back what it had
            gain_input_focus(
                holder=self,
                delay=CLICK_KEY_REPEAT_DELAY_MILLISECONDS,
                interval=CLICK_KEY_REPEAT_INTERVAL_MILLISECONDS,
                text_input=True,
            )

            # Calculate cursor position based on wrapped text, then map to original
            x_rel = int(event.pos[0] - self.rect.x) - 5
            y_rel = int(event.pos[1] - self.rect.y) - 5

            # Get line height (a freetype font's size is a float: the helper rounds it; this
            # used the size unrounded)
            line_height = self._get_line_height()

            # Determine which line was clicked: the click's height is a position among the lines
            # shown (the top padding is the first, the bottom padding the last), and the first
            # line shown is the scroll offset's, which the drawing and the cursor use
            clicked_shown_line = max(0, min(int(y_rel // line_height), self.visible_lines - 1))
            clicked_line = int(self.scroll_offset) + clicked_shown_line

            # Get the wrapped lines
            wrapped_lines = self._text.split('\n')
            if clicked_line >= len(wrapped_lines):
                clicked_line = len(wrapped_lines) - 1

            # Find the character position within the clicked line: walk the characters by their
            # advances (where the next one starts), not their ink widths, which fall behind the
            # drawn text by a pixel or two per character (BUGS.md #165)
            clicked_line_text = wrapped_lines[clicked_line]
            character_left = -self._left_bearing(clicked_line_text)
            char_pos_in_line = len(clicked_line_text)

            for i, advance in enumerate(self._character_advances(clicked_line_text)):
                # A click on a character's middle or left of it goes before the character
                if character_left + (advance / 2) >= x_rel:
                    char_pos_in_line = i
                    break
                character_left += advance

            # Map the wrapped position back to original text position
            self._move_cursor(
                self._map_wrapped_position_to_original(clicked_line, char_pos_in_line)
            )

            self.log.debug('Activated: cursor_pos=%s', self.cursor_pos)
            self.log.debug('Text input started')
            self.dirty = 2
        else:
            # A click outside ends editing: it gives up the focus the box holds (a box that never
            # had it holds none) and ends a selection, even one a program set
            self._end_editing()
            self.log.debug('Deactivated, text input stopped')

    @override
    def on_key_down_event(self, event: KeyEvent) -> None:
        """Handle key down events."""
        if not self.is_active:
            return
        self._lay_out_again_if_changed()

        # Handle Escape key to deactivate
        if event.key == pygame.K_ESCAPE:
            self._end_editing()
            self.log.debug('Deactivated by Escape key')
            self.dirty = 2
            return

        modifiers = current_input().modifiers
        is_ctrl = bool(modifiers & pygame.KMOD_CTRL) or bool(modifiers & pygame.KMOD_META)

        # Handle Ctrl+D (or Cmd+D) to clear contents
        if event.key == pygame.K_d and is_ctrl:
            self.text = ''
            self._move_cursor(0)
            self.dirty = 2
            self.log.debug('Cleared text contents with Ctrl+D')
            return

        is_shift = bool(modifiers & pygame.KMOD_SHIFT)

        # Handle Ctrl+Enter for submission
        if event.key == pygame.K_RETURN and is_ctrl:
            self._handle_ctrl_enter_submit()
            return

        # Handle selection with shift+arrow keys
        if event.key in {pygame.K_LEFT, pygame.K_RIGHT} and is_shift:
            self._handle_shift_arrow(event)
            return

        # Handle clipboard operations or delete with selection
        clipboard_handled = self._handle_clipboard_operation(event, is_ctrl=is_ctrl)
        if clipboard_handled or self._handle_delete_selection(event):
            return

        # Handle regular key events
        self._handle_regular_key(event)

        self.cursor_visible = True
        self.cursor_blink_time = clock.frame_clock_milliseconds()
        self.dirty = 1

    def _handle_ctrl_enter_submit(self) -> None:
        """Handle Ctrl+Enter to submit text: end editing, then call on_submit with the whole text.

        Without ``on_submit`` editing has not ended: the box keeps the focus, and the selection.
        """
        if self.on_submit is None:
            self.log.debug('MultiLineTextBox %s has no on_submit', self.name)
            return
        # Before the callback, which may remove this box or give the focus to another
        self._end_editing()
        self.on_submit(self.text)

    def _handle_shift_arrow(self, event: KeyEvent) -> None:
        """Handle shift+arrow key for text selection."""
        if self.selection_start is None:
            self.selection_start = self.cursor_pos

        if event.key == pygame.K_LEFT:
            self.cursor_pos = max(0, self.cursor_pos - 1)
        else:
            self.cursor_pos = min(len(self._original_text), self.cursor_pos + 1)
        self.selection_end = self.cursor_pos

    def _handle_clipboard_operation(self, event: KeyEvent, *, is_ctrl: bool) -> bool:
        """Handle copy, paste, cut, and select-all operations.

        Returns:
            True if a clipboard operation was handled (caller should return).

        """
        if not is_ctrl:
            return False

        if event.key == pygame.K_c and self.text:
            self._handle_copy()
            return True
        if event.key == pygame.K_v:
            self._handle_paste()
            return True
        if event.key == pygame.K_x and self._original_text:
            self._handle_cut()
            return True
        if event.key == pygame.K_a:
            self.selection_start = 0
            self.selection_end = len(self._original_text)
            self.cursor_pos = len(self._original_text)
            return True
        return False

    def _range_taken_by_copy_and_cut(self) -> tuple[int, int] | None:
        """Return the positions copy and cut take: all the text when nothing is selected.

        Returns:
            tuple[int, int] | None: The range, or None when the selection is of nothing (it
            starts where it ends): then they change neither the text nor the clipboard.

        """
        if self.selection_start is None or self.selection_end is None:
            return 0, len(self._original_text)
        return self._selected_range()

    def _handle_copy(self) -> None:
        """Handle copy operation: the selection, or all the text when nothing is selected."""
        taken = self._range_taken_by_copy_and_cut()
        if taken is None:
            return
        try:
            system_clipboard().copy(self.text[taken[0] : taken[1]])
        except ClipboardUnavailableError:
            self.log.error('Error copying text')  # ruff: ignore[error-instead-of-exception]

    def _handle_paste(self) -> None:
        """Handle paste operation."""
        try:
            clipboard_text = system_clipboard().paste()
        except ClipboardUnavailableError:
            self.log.error('Error pasting text')  # ruff: ignore[error-instead-of-exception]
            return
        if clipboard_text:
            # The selected text, if any, is what the paste replaces. The text setter moves the
            # cursor to the end, so _replace_range places it after the pasted text (BUGS.md #165)
            start, end = self._selected_range() or (self.cursor_pos, self.cursor_pos)
            self._replace_range(start, end, clipboard_text)

    def _handle_cut(self) -> None:
        """Handle cut operation: the selection, or all the text when nothing is selected."""
        taken = self._range_taken_by_copy_and_cut()
        if taken is None:
            return
        start, end = taken
        try:
            system_clipboard().copy(self._original_text[start:end])
        except ClipboardUnavailableError:
            self.log.error('Error cutting text')  # ruff: ignore[error-instead-of-exception]
            return
        self._replace_range(start, end, '')

    def _handle_delete_selection(self, event: KeyEvent) -> bool:
        """Handle delete key with active selection.

        Returns:
            True if the delete was handled.

        """
        if event.key != pygame.K_DELETE:
            return False
        selected = self._selected_range()
        if selected is None:
            return False
        self._replace_range(*selected, '')
        return True

    def _handle_regular_key(self, event: KeyEvent) -> None:
        """Handle regular key events (navigation, text input, backspace, delete)."""
        # Note: self.text setter moves cursor to end, so we save intended position first
        if event.key == pygame.K_RETURN:
            self._handle_return_key()
        elif event.key == pygame.K_BACKSPACE:
            self._handle_backspace_key()
        elif event.key == pygame.K_DELETE:
            self._handle_delete_key()
        elif event.key == pygame.K_LEFT:
            self._move_cursor(max(0, self.cursor_pos - 1))
        elif event.key == pygame.K_RIGHT:
            self._move_cursor(min(len(self._original_text), self.cursor_pos + 1))
        elif event.key == pygame.K_UP:
            self._move_cursor_up()
        elif event.key == pygame.K_DOWN:
            self._move_cursor_down()
        elif event.unicode and event.unicode >= ' ':
            self._handle_text_insert(event.unicode)

    def _handle_return_key(self) -> None:
        """Insert a newline at the cursor, in place of the selected text."""
        self._handle_text_insert('\n')

    def _handle_backspace_key(self) -> None:
        """Delete the selected text, or the character before the cursor."""
        # With nothing to delete too: the player sees where the key was pressed
        self._cursor_is_to_be_shown = True
        selected = self._selected_range()
        if selected is not None:
            self._replace_range(*selected, '')
        elif self.cursor_pos > 0:
            self._replace_range(self.cursor_pos - 1, self.cursor_pos, '')

    def _handle_delete_key(self) -> None:
        """Delete the character at the cursor (Delete with a selection is handled before)."""
        # With nothing to delete too: the player sees where the key was pressed
        self._cursor_is_to_be_shown = True
        if self.cursor_pos < len(self._original_text):
            self._replace_range(self.cursor_pos, self.cursor_pos + 1, '')

    def _handle_text_insert(self, character: str) -> None:
        """Insert a character at the cursor, in place of the selected text.

        Args:
            character: The character to insert.

        """
        start, end = self._selected_range() or (self.cursor_pos, self.cursor_pos)
        self._replace_range(start, end, character)

    def on_mouse_up_event(self, event: HashableEvent) -> None:
        """Handle mouse up events to activate text input."""
        if self.rect.collidepoint(event.pos):
            self.activate()
        else:
            self.deactivate()

    def activate(self) -> None:
        """Activate the text box for input."""
        self.is_active = True
        gain_input_focus(
            holder=self,
            delay=ACTIVATE_KEY_REPEAT_MILLISECONDS,
            text_input=True,
        )
        self.log.debug('MultiLineTextBox activated')

    def deactivate(self) -> None:
        """Deactivate the text box: editing ends, and the selection with it."""
        self._end_editing()
        self.log.debug('MultiLineTextBox deactivated')

    def on_focus_lost(self) -> None:
        """End editing when the scene unfocuses the box (it has set ``is_active``).

        The scene may call this more than once.
        """
        self._end_editing()

    @override
    def on_mouse_motion_event(self, event: MouseMotionEvent) -> None:
        """Show the hover, of the box and of the scrollbar's thumb, while the pointer is over it.

        The thumb being dragged follows the drag (``on_mouse_drag_event``), not the motion: the
        scene hands the drag to the box wherever the pointer is, and the motion only while the
        pointer is over it. The hover ends at ``on_mouse_unfocus_event``.
        """
        self._lay_out_again_if_changed()
        # Convert absolute mouse position to widget-relative coordinates
        relative_pos = (int(event.pos[0] - self.rect.x), int(event.pos[1] - self.rect.y))

        # A thumb let go of outside the box: the release went elsewhere, and no button is down now
        if not event.buttons[0]:
            self.scrollbar.is_dragging = False
        if self.scrollbar.is_dragging:
            return
        # Not dragging, the scrollbar only follows the hover over its thumb
        self.scrollbar.handle_mouse_motion(relative_pos)

        if self.rect.collidepoint(event.pos):
            # Mouse is over the textbox - set hover state
            if not self.is_hovered:
                self.is_hovered = True
                self.dirty = 1  # Mark for redraw to show hover effects
        # Mouse is outside the textbox - clear hover state
        elif self.is_hovered:
            self.is_hovered = False
            self.dirty = 1  # Mark for redraw to remove hover effects

    @override
    def on_mouse_drag_event(self, event: MouseMotionEvent, trigger: MouseButtonEvent) -> None:
        """Move the scrollbar's thumb with a drag of the left press that took it, wherever it is.

        The scene hands the drag to the sprites its press went to (pointer capture,
        ``Scene.sprites_holding_the_press``), so a thumb dragged out of the box goes on following
        the pointer (bugs/2026-12-18-a-widget-stops-hearing-the-pointer-once-it-leaves.md). The
        generic drag, not the left one, as ``SliderSprite`` says.
        """
        if trigger.button != pygame.BUTTON_LEFT or not self.scrollbar.is_dragging:
            return
        self._lay_out_again_if_changed()
        relative_pos = (int(event.pos[0] - self.rect.x), int(event.pos[1] - self.rect.y))
        self.scrollbar.handle_mouse_motion(relative_pos)
        self._take_the_scrollbars_place()

    @override
    def on_mouse_unfocus_event(self, event: HashableEvent, leaving_focus: object = None) -> None:
        """The pointer has left the box (the mouse manager says so): it is no longer hovered.

        The box hears no motion once the pointer is off it, so the hover ends here
        (bugs/2026-12-18-a-widget-stops-hearing-the-pointer-once-it-leaves.md). Redrawn once,
        without unpinning a box whose thumb is being dragged (``mark_dirty_for_redraw``).
        """
        self.is_hovered = False
        self.scrollbar.is_hovering = False
        mark_dirty_for_redraw(self)

    @override
    def on_left_mouse_button_up_event(self, event: MouseButtonEvent) -> None:
        """Handle left mouse button up events."""
        # Convert absolute mouse position to widget-relative coordinates
        relative_pos = (int(event.pos[0] - self.rect.x), int(event.pos[1] - self.rect.y))

        # Check if scrollbar handled the event
        if self.scrollbar.handle_mouse_up(relative_pos):
            self._take_the_scrollbars_place()
            return

    @override
    def on_mouse_wheel_event(
        self,
        event: MouseWheelEvent,
        trigger: HashableEvent | None = None,
    ) -> None:
        """Scroll the view by three lines a notch, leaving the cursor where it is.

        The mouse manager calls it for the box under the pointer (``TAKES_MOUSE_WHEEL``).
        """
        if not self.rect.collidepoint(current_input().mouse_position):
            return
        self._lay_out_again_if_changed()
        # A key pressed since the last frame scrolls first, to the cursor, and then the wheel
        self._keep_cursor_in_view()
        self._cursor_is_to_be_shown = False

        line = int(self.scroll_offset)
        if hasattr(event, 'y'):
            # pygame 2.0+ style
            line -= event.y * WHEEL_LINES_PER_NOTCH
        elif hasattr(event, 'button'):
            # pygame 1.9 style (button 4 = up, button 5 = down)
            if event.button == PYGAME_MOUSE_SCROLL_UP_BUTTON:  # Scroll up
                line -= WHEEL_LINES_PER_NOTCH
            elif event.button == PYGAME_MOUSE_SCROLL_DOWN_BUTTON:  # Scroll down
                line += WHEEL_LINES_PER_NOTCH
        self._scroll_to(line)

        self.dirty = 2
