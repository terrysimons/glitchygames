"""GlitchyGames UI menu components.

This module contains the MenuBar and MenuItem widget classes.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Self, override

import pygame

from glitchygames import events
from glitchygames.color import WHITE
from glitchygames.events.mouse import MousePointer, sprites_under_pointer
from glitchygames.recording import post_event
from glitchygames.sprite_calls import skipping_removed
from glitchygames.sprites import (
    BitmappySprite,
    FocusableSingletonBitmappySprite,
)

if TYPE_CHECKING:
    from glitchygames.events.base import (
        HashableEvent,
        MouseButtonEvent,
        MouseMotionEvent,
        MouseWheelEvent,
    )

LOG = logging.getLogger('game.ui')
LOG.addHandler(logging.NullHandler())


class MenuBar(FocusableSingletonBitmappySprite):
    """A menu bar class."""

    log = LOG

    def __init__(
        self: Self,
        x: float,
        y: float,
        width: float,
        height: float,
        *,
        name: str | None = None,
        groups: pygame.sprite.LayeredDirty[Any] | None = None,
    ) -> None:
        """Initialize a MenuBar.

        Args:
            x (int | float): The x coordinate of the menu bar.
            y (int | float): The y coordinate of the menu bar.
            width (int | float): The width of the menu bar.
            height (int | float): The height of the menu bar.
            name (str | None): The name of the menu bar.
            groups (pygame.sprite.LayeredDirty[Any] | None): The sprite groups to add the sprite to.

        """
        if groups is None:
            groups = pygame.sprite.LayeredDirty()

        super().__init__(x=x, y=y, width=width, height=height, name=name, groups=groups)
        self.all_sprites: pygame.sprite.LayeredDirty[Any] = groups
        self.background_color: tuple[int, ...] = (0, 255, 0)
        self.border_width: int = 2
        self.menu_items: dict[str | None, MenuItem] = {}
        self.menu_offset_x = self.border_width
        self.menu_offset_y = self.border_width
        self.width = width
        self.height = height
        self.has_focus = False
        self.log.debug('MENUBAR GROUPS: %s', groups)

        # Create surface with alpha support
        self.image = pygame.Surface((width, height), pygame.SRCALPHA)
        self.image = self.image.convert_alpha()

        # Create RGBA colors
        menu_bg_color = (WHITE[0], WHITE[1], WHITE[2], 128)  # Semi-transparent white
        border_color = (WHITE[0], WHITE[1], WHITE[2], 128)  # Semi-transparent white

        # Draw with alpha, on the bar's own image: its local rect, not self.rect (its position
        # on the screen), or a bar away from the origin leaves part of itself undrawn
        # (BUGS.md #164)
        pygame.draw.rect(self.image, menu_bg_color, self.image.get_rect())
        pygame.draw.rect(self.image, border_color, self.image.get_rect(), self.border_width)

        # Always refresh the menu bar.
        self.dirty = 2

    def add_menu(self: Self, menu: MenuItem) -> None:
        """Add a menu to the menu bar."""
        self.menu_items[menu.name] = menu
        self.log.info(
            'Before offset: menu %s at x=%s, offset=%s',
            menu.name,
            menu.rect.x,
            self.menu_offset_x,
        )
        menu.image.set_colorkey((255, 0, 255))
        menu.add(self.groups())

        # Only adjust if this isn't the first menu item
        if self.menu_offset_x > self.border_width:
            menu.rect.x = self.menu_offset_x
            # Only adjust text position if it exists
            if hasattr(menu, 'text'):
                menu.text.rect.x = self.menu_offset_x

        menu.rect.y += self.menu_offset_y
        # Only adjust text y position if it exists
        if hasattr(menu, 'text'):
            menu.text.rect.y += self.menu_offset_y

        self.log.info('After offset: menu %s at x=%s', menu.name, menu.rect.x)
        self.menu_offset_x = menu.rect.x + menu.rect.width + self.border_width
        self.log.debug('Menu Items: %s', self.menu_items)

    def add_menu_item(self: Self, menu_item: MenuItem, menu: MenuBar | None = None) -> None:
        """Add a menu item to the menu bar.

        Args:
            menu_item (MenuItem): The menu item to add.
            menu (MenuBar | None): The menu to add the menu item to.

        """
        if menu is None:
            self.add_menu(menu=menu_item)
            self.log.debug('%s Adding new menu %s.', type(self), menu_item)
        else:
            self.log.debug('%s Adding menu item %s to menu %s.', type(self), menu_item, menu)

    @override
    def update(self: Self) -> None:
        """Update the menu bar."""
        for menu_item in self.menu_items.values():
            # Blit with alpha support
            self.image.blit(menu_item.image, (menu_item.rect.x, menu_item.rect.y))

        if self.has_focus:
            focus_color = (WHITE[0], WHITE[1], WHITE[2], 128)
            # The bar's own image, not its screen rect (BUGS.md #164)
            pygame.draw.rect(self.image, focus_color, self.image.get_rect(), 1)

    @override
    def on_left_mouse_drag_event(
        self: Self, event: MouseMotionEvent, trigger: MouseButtonEvent
    ) -> None:
        """Handle left mouse drag events.

        Args:
            event (MouseMotionEvent): The event to handle.
            trigger (object): The object that triggered the event.

        """
        # Not logged: a drag arrives with every mouse motion while a button is held, so a log
        # line here would run every frame of a drag and drown out useful debug output.

    @override
    def on_left_mouse_drop_event(
        self: Self,
        event: MouseButtonEvent,
        trigger: MouseButtonEvent | None = None,
    ) -> None:
        """Handle left mouse drop events.

        Args:
            event (MouseButtonEvent): The event to handle.
            trigger (HashableEvent | None): The object that triggered the event.

        """
        self.log.debug('%s Mouse Drop %s', type(self), self.name)

    @override
    def on_middle_mouse_drag_event(
        self: Self,
        event: MouseMotionEvent,
        trigger: MouseButtonEvent | None = None,
    ) -> None:
        """Handle middle mouse drag events.

        Args:
            event (MouseMotionEvent): The event to handle.
            trigger (HashableEvent | None): The object that triggered the event.

        """
        # Not logged: a drag arrives with every mouse motion while a button is held, so a log
        # line here would run every frame of a drag and drown out useful debug output.

    @override
    def on_middle_mouse_drop_event(
        self: Self,
        event: MouseButtonEvent,
        trigger: MouseButtonEvent | None = None,
    ) -> None:
        """Handle middle mouse drop events.

        Args:
            event (MouseButtonEvent): The event to handle.
            trigger (HashableEvent | None): The object that triggered the event.

        """
        self.log.debug('%s Mouse Drop %s', type(self), self.name)

    @override
    def on_mouse_drag_event(self: Self, event: MouseMotionEvent, trigger: MouseButtonEvent) -> None:
        """Handle mouse drag events.

        Args:
            event (MouseMotionEvent): The event to handle.
            trigger (object): The object that triggered the event.

        """
        # Not logged: a drag arrives with every mouse motion while a button is held, so a log
        # line here would run every frame of a drag and drown out useful debug output.

    @override
    def on_mouse_drop_event(self: Self, event: MouseButtonEvent, trigger: MouseButtonEvent) -> None:
        """Handle mouse drop events.

        Args:
            event (MouseButtonEvent): The event to handle.
            trigger (object): The object that triggered the event.

        """
        self.log.debug('%s Mouse Drop %s', type(self), self.name)

    @override
    def on_mouse_motion_event(self: Self, event: MouseMotionEvent) -> None:
        """Handle mouse motion events.

        Args:
            event (MouseMotionEvent): The event to handle.

        """
        # Not logged: motion arrives every frame while the mouse moves over the menu bar, so a
        # log line here would drown out useful debug output.

    @override
    def on_mouse_enter_event(self: Self, event: HashableEvent) -> None:
        """Handle mouse enter events.

        Args:
            event (pygame.event.Event): The event to handle.

        """
        self.log.debug('%s ENTER MENU %s', type(self), self.name)
        # Figure out which item was entered.
        mouse = MousePointer(pos=event.pos)

        collided_sprites = sprites_under_pointer(group=self.all_sprites, pos=event.pos)

        for collided_sprite in skipping_removed(
            collided_sprites, still_present=lambda candidate: candidate in self.all_sprites
        ):
            # Click the menu item.
            #
            # Don't click sub menus.
            # Asked by type first: a sprite of pygame's own under the pointer may have no name
            if isinstance(collided_sprite, MenuItem) and collided_sprite.name in self.menu_items:
                self.log.debug(
                    '%s %s Mouse enter on %s at %s', type(self), self.name, self.name, mouse
                )
                collided_sprite.on_mouse_enter_event(event)

                for menu_item in collided_sprite.menu_items:
                    collided_sprite.menu_items[menu_item].on_mouse_enter_event(event)

        self.has_focus = True

    @override
    def on_mouse_exit_event(self: Self, event: HashableEvent) -> None:
        """Handle mouse exit events.

        Args:
            event (pygame.event.Event): The event to handle.

        """
        # Figure out which item was entered.
        mouse = MousePointer(pos=event.pos)

        collided_sprites = sprites_under_pointer(group=self.all_sprites, pos=event.pos)

        for collided_sprite in skipping_removed(
            collided_sprites, still_present=lambda candidate: candidate in self.all_sprites
        ):
            # Click the menu item.
            #
            # Don't click sub menus.
            # Asked by type first: a sprite of pygame's own under the pointer may have no name
            if isinstance(collided_sprite, MenuItem) and collided_sprite.name in self.menu_items:
                self.log.debug(
                    '%s %s Mouse exit on %s at %s', type(self), self.name, self.name, mouse
                )
                collided_sprite.on_mouse_exit_event(event)

                for menu_item in collided_sprite.menu_items:
                    collided_sprite.menu_items[menu_item].on_mouse_exit_event(event)

        self.has_focus = False

    @override
    def on_left_mouse_button_down_event(self: Self, event: MouseButtonEvent) -> None:
        """Handle left mouse button down events.

        Args:
            event (MouseButtonEvent): The event to handle.

        """
        # Figure out which item was clicked.
        mouse = MousePointer(pos=event.pos)

        sprites = sprites_under_pointer(group=self.all_sprites, pos=event.pos)

        for sprite in skipping_removed(
            sprites, still_present=lambda candidate: candidate in self.all_sprites
        ):
            # Click the menu item.
            #
            # Don't click sub menus.
            # if sprite.name in self.menu_items:
            if isinstance(sprite, MenuItem):
                self.log.debug('%s Mouse button down on %s at %s', type(self), self.name, mouse)
                sprite.on_left_mouse_button_down_event(event)

                for menu_item in sprite.menu_items:
                    sprite.menu_items[menu_item].on_left_mouse_button_down_event(event)

    @override
    def on_left_mouse_button_up_event(self: Self, event: MouseButtonEvent) -> None:
        """Handle left mouse button up events.

        Args:
            event (MouseButtonEvent): The event to handle.

        """
        mouse = MousePointer(pos=event.pos)

        sprites = sprites_under_pointer(group=self.all_sprites, pos=event.pos)

        for sprite in skipping_removed(
            sprites, still_present=lambda candidate: candidate in self.all_sprites
        ):
            # Click the menu item.
            #
            # Don't click sub menus.
            # if sprite.name in self.menu_items:
            if isinstance(sprite, MenuItem):
                self.log.debug(
                    '%s %s Mouse button up on %s at %s',
                    type(self),
                    self.name,
                    self.name,
                    mouse,
                )
                if sprite.ended_its_press_with(event=event):
                    # It came before the bar in the group, and this release ended its press and
                    # made its choice: nothing is left for the bar to do with it
                    continue
                # Whether the item got this press: if not, the scene hands it no release (pointer
                # capture), so the bar does, below. Asked of the item's press, not of the release:
                # an item after the bar in the group has not had the release yet
                held_the_press = sprite.is_active
                # The item takes the release as a press on purpose: its dropdown stays open for a
                # choice after the click that opened it. Its sub-items take the release, which is
                # how a choice is made (BUGS.md #165: not a bug; tests/ui/test_menubar_events.py
                # pins both)
                sprite.on_left_mouse_button_down_event(event)

                for menu_item in sprite.menu_items:
                    sprite.menu_items[menu_item].on_left_mouse_button_up_event(event)

                if not held_the_press:
                    # Pressed on another item, or on the bar, and let go of over this one: it is
                    # chosen, as a desktop menu chooses the item under the release
                    # (bugs/2026-12-16-a-widget-pressed-and-let-go-elsewhere-stays-dragging.md)
                    sprite.on_left_mouse_button_up_event(event)

    @override
    def on_right_mouse_drag_event(
        self: Self,
        event: MouseMotionEvent,
        trigger: MouseButtonEvent | None = None,
    ) -> None:
        """Handle right mouse drag events.

        Args:
            event (MouseMotionEvent): The event to handle.
            trigger (HashableEvent | None): The object that triggered the event.

        """
        # Not logged: a drag arrives with every mouse motion while a button is held, so a log
        # line here would run every frame of a drag and drown out useful debug output.

    @override
    def on_right_mouse_drop_event(
        self: Self,
        event: MouseButtonEvent,
        trigger: MouseButtonEvent | None = None,
    ) -> None:
        """Handle right mouse drop events.

        Args:
            event (MouseButtonEvent): The event to handle.
            trigger (HashableEvent | None): The object that triggered the event.

        """
        self.log.debug('%s Mouse Drop %s', type(self), self.name)

    @override
    def on_mouse_wheel_event(
        self: Self,
        event: MouseWheelEvent,
        trigger: HashableEvent | None = None,
    ) -> None:
        """Handle mouse wheel events.

        Args:
            event (MouseWheelEvent): The event to handle.
            trigger (HashableEvent | None): The object that triggered the event.

        """
        self.log.debug('%s Mouse Wheel %s', type(self), self.name)


class MenuItem(BitmappySprite):
    """A menu item class.

    This class represents a menu item.  It can be a root level menu item or a sub menu item.

    """

    log = LOG

    def __init__(
        self: Self,
        x: float = 0,
        y: float = 0,
        width: float = 1,
        height: float = 1,
        *,
        name: str | None = None,
        filename: str | None = None,
        parent: object | None = None,
        groups: pygame.sprite.LayeredDirty[Any] | None = None,
    ) -> None:
        """Initialize a MenuItem.

        Args:
            x (int | float): The x coordinate of the menu item.
            y (int | float): The y coordinate of the menu item.
            width (int | float): The width of the menu item.
            height (int | float): The height of the menu item.
            name (str | None): The name of the menu item.
            filename (str | None): The filename of the menu item.
            parent (object | None): The parent of the menu item.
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
            focusable=True,
            filename=filename,
            groups=groups,
        )
        self.all_sprites: pygame.sprite.LayeredDirty[Any] = groups

        self.log.debug('MENUITEM GROUPS: %s', groups)

        self.background_color: tuple[int, ...] = (255, 0, 255)
        self.border_width: int = 2
        self.menu_items: dict[str | None, MenuItem] = {}
        self.menu_offset_x: int = self.border_width
        self.menu_offset_y: int = self.border_width
        # The item's own height: add_menu resizes self.rect to the whole dropped-down menu, so
        # the rect's height is no longer the item's (BUGS.md #165)
        self.item_height: int = int(self.rect.height)
        self.menu_image: pygame.Surface = pygame.Surface((0, 0))
        self.menu_rect: pygame.FRect | pygame.Rect = pygame.Rect(0, 0, 0, 0)
        self.menu_down_image: pygame.Surface = pygame.Surface((0, 0))
        self.menu_down_rect: pygame.FRect | pygame.Rect = pygame.Rect(0, 0, 0, 0)
        self.menu_up_image: pygame.Surface = pygame.Surface((0, 0))
        self.menu_up_rect: pygame.FRect | pygame.Rect = pygame.Rect(0, 0, 0, 0)
        self.is_active: bool = False
        # The release that ended this item's last press (ended_its_press_with)
        self._release_ending_press: MouseButtonEvent | None = None
        self.name = name
        self.parent = parent

        # Don't set a name for the icon.
        if self.name:
            # Avoid circular import: TextSprite is in text_widgets.py
            from glitchygames.ui.text_widgets import TextSprite

            self.image.fill((255, 255, 255))
            self.image.set_colorkey((255, 255, 255))
            self.text = TextSprite(
                background_color=(255, 255, 255),  # White background to match menu
                text_color=(0, 0, 0),
                x=x,
                y=y,
                width=self.width,
                height=self.height,
                text=self.name,
                parent=parent,
                groups=groups,
            )
            # Align the rect with the text position
            self.rect.x = self.text.rect.x
            self.rect.y = self.text.rect.y

        self.menu_up_image = self.image
        self.menu_up_rect = self.rect
        self.menu_down_image = self.menu_up_image
        self.menu_down_rect = self.menu_up_rect

    @override
    def add(self: Self, *groups: Any) -> None:
        """Add the sprite to a group.

        Args:
            *groups: The groups to add the sprite to.

        """
        # There's something funky with MRO and pygame
        # doing things this way avoids dirtier tricks.
        try:
            text = getattr(self, 'text')  # ruff: ignore[get-attr-with-constant]
            text.add(*groups)
        except AttributeError:
            pass

    def add_menu(self: Self, menu: MenuItem) -> None:
        """Add a menu to the menu item.

        Args:
            menu (MenuItem): The menu to add.

        """
        menu.image.set_colorkey((255, 0, 255))
        menu.add(self.groups())
        menu.add(self.all_sprites)
        if not len(self.menu_items.keys()):
            self.menu_offset_y += int(self.rect.height)
        else:
            menu.rect.x += self.menu_offset_x
            menu.rect.y += self.menu_offset_y
            self.menu_offset_y += int(menu.rect.height)

        self.menu_items[menu.name] = menu

        # Now recreate the menu image for later use.
        self.menu_image = pygame.Surface((400, 300))
        self.menu_image.convert()
        self.menu_image.set_colorkey((255, 0, 255))
        self.menu_image.fill((255, 255, 255))
        self.menu_rect = self.menu_image.get_rect()
        self.menu_rect.x = self.rect.x
        self.menu_rect.y = 21

        # A sub-menu without a rect takes no room; with none, the dropped-down menu keeps this
        # item's own size (max() over no rects raised ValueError: BUGS.md #136)
        menu_rects = [
            self.menu_items[mi].rect
            for mi in self.menu_items
            if self.menu_items[mi].rect is not None  # pyright: ignore[reportUnnecessaryComparison]
        ]
        width = max((r.width + 20) for r in menu_rects) * 2.5 if menu_rects else self.rect.width
        heights = [r.height for r in menu_rects]
        height = self.item_height

        if heights:
            self.log.debug('Heights: %s', heights)
            heights.append(self.item_height)
            self.log.debug('New Heights: %s', heights)
            height = sum(heights)

        # Create a new image that is self.height + [menu.height for menu in self.menu_items]
        # Create a new image that is self.width + [menu.width for menu in self.menu_items]
        self.menu_down_image = pygame.Surface((width, height))
        self.menu_down_image.set_colorkey((255, 0, 255))
        self.menu_down_rect = self.menu_down_image.get_rect()
        self.menu_down_rect.x = self.rect.x
        self.menu_down_rect.y = self.rect.y
        self.menu_down_image.fill((255, 255, 255))
        self.rect.width = self.menu_down_rect.width
        self.rect.height = self.menu_down_rect.height

        # Put ourselves at the top of the list (at the top of our own image, not at self.rect.y,
        # our position on the screen)
        self.menu_down_image.blit(self.image, (0, 0))

        # The sub-items start right below the item itself (BUGS.md #165)
        y_offset = self.item_height
        for menu_name in self.menu_items:
            menu_item = self.menu_items[menu_name]
            if menu_item.rect is None:  # pyright: ignore[reportUnnecessaryComparison]
                continue
            menu_item.rect.y = y_offset
            menu_item.rect.width = menu_item.text.width
            menu_item.rect.height = menu_item.text.height
            self.menu_down_image.blit(menu_item.image, (menu_item.rect.x, menu_item.rect.y))
            y_offset += menu_item.rect.height

    def add_menu_item(self: Self, menu_item: MenuItem, menu: MenuBar | None) -> None:
        """Add a menu item to the menu item.

        Args:
            menu_item (MenuItem): The menu item to add.
            menu (MenuBar): The menu to add the menu item to.

        """
        if menu is None:
            self.add_menu(menu=menu_item)
            self.log.debug('%s Adding new menu %s.', type(self), menu_item)
        else:
            self.log.debug('%s Adding menu item %s to menu %s.', type(self), menu_item, menu)

    @override
    def update(self: Self) -> None:
        """Update the menu item."""
        # Draw to our own surface instead of the screen
        if self.is_active and self.menu_image and self.menu_rect:
            self.log.debug('Drawing the menu')
            self.image.blit(self.menu_image, (0, 0))  # Draw relative to our own surface

    @override
    def on_left_mouse_drag_event(
        self: Self, event: MouseMotionEvent, trigger: MouseButtonEvent
    ) -> None:
        """Handle left mouse drag events.

        Args:
            event (MouseMotionEvent): The event to handle.
            trigger (object): The trigger object.

        """
        # Not logged: a drag arrives with every mouse motion while a button is held, so a log
        # line here would run every frame of a drag and drown out useful debug output.

    @override
    def on_left_mouse_drop_event(
        self: Self, event: MouseButtonEvent, trigger: MouseButtonEvent
    ) -> None:
        """Handle left mouse drop events.

        Args:
            event (MouseButtonEvent): The event to handle.
            trigger (object): The trigger object.

        """
        self.log.debug('%s Mouse Drop %s', type(self), self.name)

    @override
    def on_middle_mouse_drag_event(
        self: Self,
        event: MouseMotionEvent,
        trigger: MouseButtonEvent,
    ) -> None:
        """Handle middle mouse drag events.

        Args:
            event (MouseMotionEvent): The event to handle.
            trigger (object): The trigger object.

        """
        # Not logged: a drag arrives with every mouse motion while a button is held, so a log
        # line here would run every frame of a drag and drown out useful debug output.

    @override
    def on_middle_mouse_drop_event(
        self: Self,
        event: MouseButtonEvent,
        trigger: MouseButtonEvent,
    ) -> None:
        """Handle middle mouse drop events.

        Args:
            event (MouseButtonEvent): The event to handle.
            trigger (object): The trigger object.

        """
        self.log.debug('%s Mouse Drop %s', type(self), self.name)

    @override
    def on_mouse_drag_event(self: Self, event: MouseMotionEvent, trigger: MouseButtonEvent) -> None:
        """Handle mouse drag events.

        Args:
            event (MouseMotionEvent): The event to handle.
            trigger (object): The trigger object.

        """
        # Not logged: a drag arrives with every mouse motion while a button is held, so a log
        # line here would run every frame of a drag and drown out useful debug output.

    @override
    def on_mouse_drop_event(self: Self, event: MouseButtonEvent, trigger: MouseButtonEvent) -> None:
        """Handle mouse drop events.

        Args:
            event (MouseButtonEvent): The event to handle.
            trigger (object): The trigger object.

        """
        self.log.debug('%s Mouse Drop %s', type(self), self.name)

    @override
    def on_mouse_motion_event(self: Self, event: MouseMotionEvent) -> None:
        """Handle mouse motion events.

        Args:
            event (MouseMotionEvent): The event to handle.

        """
        mouse = MousePointer(pos=event.pos)

        collided_sprites = sprites_under_pointer(group=self.all_sprites, pos=event.pos)

        for collided_sprite in skipping_removed(
            collided_sprites, still_present=lambda candidate: candidate in self.all_sprites
        ):
            # Asked by type first: a sprite of pygame's own under the pointer may have no name
            if isinstance(collided_sprite, MenuItem) and collided_sprite.name in self.menu_items:
                self.log.debug(
                    'Mouse enter on %s %s at %s',
                    collided_sprite.name,
                    collided_sprite.rect,
                    mouse.rect,
                )
                collided_sprite.on_mouse_motion_event(event)

                # menu_items maps names to items: iterate the items (iterating the dict gave
                # the names, strings without handlers)
                for submenu in collided_sprite.menu_items.values():
                    submenu.on_mouse_motion_event(event)

        self.has_focus = False

    @override
    def on_mouse_enter_event(self: Self, event: HashableEvent) -> None:
        """Handle mouse enter events.

        Args:
            event (pygame.event.Event): The event to handle.

        """
        self.log.debug('%s ENTER MENU %s', type(self), self.name)
        # Figure out which item was entered.
        mouse = MousePointer(pos=event.pos)

        collided_sprites = sprites_under_pointer(group=self.all_sprites, pos=event.pos)

        for collided_sprite in skipping_removed(
            collided_sprites, still_present=lambda candidate: candidate in self.all_sprites
        ):
            # Click the menu item.
            #
            # Don't click sub menus.
            # Asked by type first: a sprite of pygame's own under the pointer may have no name
            if isinstance(collided_sprite, MenuItem) and collided_sprite.name in self.menu_items:
                self.log.debug(
                    'Mouse enter on %s %s at %s',
                    collided_sprite.name,
                    collided_sprite.rect,
                    mouse.rect,
                )
                collided_sprite.on_mouse_enter_event(event)

                for submenu in collided_sprite.menu_items.values():
                    submenu.on_mouse_enter_event(event)

        self.has_focus = True

    @override
    def on_mouse_exit_event(self: Self, event: HashableEvent) -> None:
        """Handle mouse exit events.

        Args:
            event (pygame.event.Event): The event to handle.

        """
        # Figure out which item was entered.
        mouse = MousePointer(pos=event.pos)

        collided_sprites = sprites_under_pointer(group=self.all_sprites, pos=event.pos)

        for collided_sprite in skipping_removed(
            collided_sprites, still_present=lambda candidate: candidate in self.all_sprites
        ):
            # Click the menu item.
            #
            # Don't click sub menus.
            # Asked by type first: a sprite of pygame's own under the pointer may have no name
            if isinstance(collided_sprite, MenuItem) and collided_sprite.name in self.menu_items:
                self.log.debug(
                    'Mouse exit on %s %s at %s',
                    collided_sprite.name,
                    collided_sprite.rect,
                    mouse,
                )
                collided_sprite.on_mouse_exit_event(event)

                # Leaving the item leaves its sub-items too (this sent them an enter event)
                for submenu in collided_sprite.menu_items.values():
                    submenu.on_mouse_exit_event(event)

        self.has_focus = False
        self.dirty = 1

    @override
    def on_left_mouse_button_up_event(self: Self, event: MouseButtonEvent) -> None:
        """Handle left mouse button up events.

        Args:
            event (MouseButtonEvent): The event to handle.

        """
        self.log.debug('%s Mouse Up %s', type(self), self.name)
        # Pressed: the release ends it, wherever it is
        held_the_press = self.is_active
        if held_the_press:
            self._release_ending_press = event
        self.image = self.menu_up_image
        self.rect = self.menu_up_rect
        self.is_active = False
        self.dirty = 2
        self.update()

        if not (held_the_press and self.is_release_over_sprite(event=event)):
            # A choice is a press and its release over the item. Pointer capture hands an item
            # the release of its press wherever it is let go of
            # (bugs/2026-12-16-a-widget-pressed-and-let-go-elsewhere-stays-dragging.md); the item
            # let go of over is chosen by its menu bar (MenuBar.on_left_mouse_button_up_event)
            return

        # Figure out which item was clicked.
        mouse = MousePointer(pos=event.pos)

        self.log.debug('Process MOUSE UP %s at %s', event, mouse)

        sprites = sprites_under_pointer(group=self.all_sprites, pos=event.pos)

        for sprite in skipping_removed(
            sprites, still_present=lambda candidate: candidate in self.all_sprites
        ):
            # Click the menu item.
            #
            # Don't click sub menus.
            # if sprite.name in self.menu_items:
            if isinstance(sprite, MenuItem):
                self.log.debug('Mouse button up on %s at %s', sprite.name, mouse.rect)

                self.log.debug(
                    '%s Clicked Menu Item: Name: %s, '
                    'Width: %s,'
                    'Height: %s, '
                    'Clicked X: %s, Clicked Y: %s,'
                    'my X: %s, '
                    'my Y: %s',
                    type(self),
                    sprite.name,
                    sprite.rect.width,
                    sprite.rect.height,
                    mouse.rect.x,
                    mouse.rect.y,
                    sprite.rect.x,
                    sprite.rect.y,
                )
                menu_item_callback = sprite.callbacks.get('on_menu_item_event', None)

                if menu_item_callback:
                    menu_item_callback(self, event)
                # Create a menu item clicked event.
                # Emit it to the pygame event subsystem.
                post_event(
                    pygame.event.Event(events.MENUEVENT, {'menu': self, 'menu_item': sprite}),
                )

    def ended_its_press_with(self: Self, *, event: MouseButtonEvent) -> bool:
        """Say whether this release already ended the item's press (and so made its choice).

        The menu bar asks it: the scene hands a release to the bar and the item in their group's
        order, so the item may have taken it before the bar sees it.

        Args:
            event: The release.

        Returns:
            True if the item held a press and this release ended it.

        """
        return self._release_ending_press is event

    @override
    def on_left_mouse_button_down_event(self: Self, event: MouseButtonEvent) -> None:
        """Handle left mouse button down events.

        Args:
            event (MouseButtonEvent): The event to handle.

        """
        self.log.debug('%s Mouse Down %s', type(self), self.name)
        self.image = self.menu_down_image
        self.rect = self.menu_down_rect
        self.is_active = True
        self.dirty = 2

        self.update()

        # Figure out which item was clicked.
        mouse = MousePointer(pos=event.pos)

        collided_sprites = sprites_under_pointer(group=self.all_sprites, pos=event.pos)

        for collided_sprite in skipping_removed(
            collided_sprites, still_present=lambda candidate: candidate in self.all_sprites
        ):
            # Click the menu item.
            #
            # Don't click sub menus.
            # Asked by type first: a sprite of pygame's own under the pointer may have no name
            if isinstance(collided_sprite, MenuItem) and collided_sprite.name in self.menu_items:
                clicked_sprite: object = collided_sprite
                self.log.debug(
                    '%s Mouse button down on %s at %s',
                    type(clicked_sprite),
                    collided_sprite.name,
                    mouse.rect,
                )
                collided_sprite.on_left_mouse_button_down_event(event)

    @override
    def on_right_mouse_drag_event(
        self: Self,
        event: MouseMotionEvent,
        trigger: MouseButtonEvent | None = None,
    ) -> None:
        """Handle right mouse drag events.

        Args:
            event (MouseMotionEvent): The event to handle.
            trigger (HashableEvent | None): The object that triggered the event.

        """
        # Not logged: a drag arrives with every mouse motion while a button is held, so a log
        # line here would run every frame of a drag and drown out useful debug output.

    @override
    def on_right_mouse_drop_event(
        self: Self,
        event: MouseButtonEvent,
        trigger: MouseButtonEvent | None = None,
    ) -> None:
        """Handle right mouse drop events.

        Args:
            event (MouseButtonEvent): The event to handle.
            trigger (HashableEvent | None): The object that triggered the event.

        """
        self.log.debug('%s Mouse Drop %s', type(self), self.name)

    @override
    def on_mouse_wheel_event(
        self: Self,
        event: MouseWheelEvent,
        trigger: HashableEvent | None = None,
    ) -> None:
        """Handle mouse wheel events.

        Args:
            event (MouseWheelEvent): The event to handle.
            trigger (HashableEvent | None): The object that triggered the event.

        """
        self.log.debug('%s Mouse Wheel %s', type(self), self.name)
