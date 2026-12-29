"""Test suite for MenuBar and MenuItem event handling coverage.

This module tests event handlers on MenuBar and MenuItem, including mouse enter/exit,
button up/down, and motion events with collided sprites. Every widget is real and lives in a
real sprite group, so the collisions are pygame's own: a menu item "collides" because the
event's position is inside its rect.
"""

import random

import pygame
import pytest

from glitchygames import events
from glitchygames.recording import post_input_event
from glitchygames.replay.tools.golden_traces import golden_game
from glitchygames.scenes import Scene
from glitchygames.ui import MenuBar, MenuItem
from tests.ui.mouse_capture_support import (
    EMPTY_PLACE,
    MOUSE_BUTTONS,
    MenusGame,
    MenusMadeBarBetweenItemsGame,
    MenusMadeItemsFirstGame,
)
from tests.ui.running_widgets_support import running_widgets

# Test constants
TEST_MENUBAR_WIDTH = 800
TEST_MENUBAR_HEIGHT = 50
TEST_MENU_ITEM_WIDTH = 100
TEST_MENU_ITEM_HEIGHT = 30

# A position inside the File menu (the first menu, at the bar's top-left)
FILE_MENU_POSITION = (50, 15)
# A position no menu or sub-menu of these tests covers
EMPTY_POSITION = (700, 500)
# A position on the bar past every menu of these tests
BAR_PAST_THE_MENUS = (700, 25)


@pytest.fixture(autouse=True)
def drain_menu_events():
    """Keep MENUEVENTs a test posts to the real event queue out of other tests.

    Yields:
        None
    """
    pygame.event.clear(eventtype=events.MENUEVENT)
    yield
    pygame.event.clear(eventtype=events.MENUEVENT)


def _mouse_event(position, event_type=pygame.MOUSEMOTION):
    """Build a real mouse event at a position.

    Returns:
        pygame.event.Event: The event.
    """
    if event_type == pygame.MOUSEMOTION:
        return pygame.event.Event(event_type, pos=position, rel=(0, 0), buttons=(0, 0, 0))
    return pygame.event.Event(event_type, pos=position, button=1)


def _create_menubar():
    """Create a MenuBar with standard test configuration in a real sprite group.

    Returns:
        A MenuBar instance configured for testing.
    """
    return MenuBar(
        x=0,
        y=0,
        width=TEST_MENUBAR_WIDTH,
        height=TEST_MENUBAR_HEIGHT,
        name='test_menubar',
        groups=pygame.sprite.LayeredDirty(),
    )


def _create_menu_item(
    groups,
    *,
    name='FileMenu',
    position=(0, 0),
    width=TEST_MENU_ITEM_WIDTH,
    height=TEST_MENU_ITEM_HEIGHT,
):
    """Create a real MenuItem in the given sprite group.

    Returns:
        MenuItem: The menu item.
    """
    x, y = position
    return MenuItem(x=x, y=y, width=width, height=height, name=name, groups=groups)


def _stage_menubar(stage):
    """Make the test menu bar on a running stage.

    Returns:
        MenuBar: The menu bar.
    """
    return MenuBar(
        x=0,
        y=0,
        width=TEST_MENUBAR_WIDTH,
        height=TEST_MENUBAR_HEIGHT,
        name='test_menubar',
        groups=stage.groups,
    )


def _menu_events_posted():
    """Take the MENUEVENTs posted to the real event queue.

    Returns:
        list: The posted MENUEVENTs, oldest first.
    """
    return pygame.event.get(eventtype=events.MENUEVENT)


class _StrangerSprite(pygame.sprite.DirtySprite):
    """A collidable sprite that is neither a MenuItem nor registered with a menu.

    It records every handler called on it, so a test can show no menu sent it an event.
    """

    def __init__(self, groups, rect):
        super().__init__(groups)
        self.name = 'Stranger'
        self.rect = pygame.Rect(rect)
        self.image = pygame.Surface(pygame.Rect(rect).size)
        self.menu_items = {}
        self.handlers_called = []

    def __getattr__(self, attribute_name):
        if attribute_name.startswith('on_'):
            return lambda *_args, **_kwargs: self.handlers_called.append(attribute_name)
        raise AttributeError(attribute_name)


class TestMenuBarMouseEnterEvent:
    """Test MenuBar.on_mouse_enter_event() with collided sprites."""

    def test_mouse_enter_sets_focus(self):
        """Test that on_mouse_enter_event sets has_focus to True.

        Called by hand: the engine never hands a menu an enter or exit (no dispatcher calls a
        menu's enter or exit handlers). The handler's own contract.
        """
        menubar = _create_menubar()

        menubar.on_mouse_enter_event(_mouse_event((50, 25)))

        assert menubar.has_focus is True

    def test_mouse_enter_with_collided_menu_item(self):
        """Test mouse enter gives the registered menu item under the mouse focus.

        Called by hand: the engine never hands a menu an enter or exit (no dispatcher calls a
        menu's enter or exit handlers). The handler's own contract.
        """
        menubar = _create_menubar()
        file_menu = _create_menu_item(menubar.all_sprites)
        menubar.add_menu(file_menu)
        assert getattr(file_menu, 'has_focus', False) is False

        menubar.on_mouse_enter_event(_mouse_event(FILE_MENU_POSITION))

        assert file_menu.has_focus is True
        assert menubar.has_focus is True

    def test_mouse_enter_propagates_to_sub_menu_items(self):
        """Test mouse enter reaches the sub menu items of the collided menu item.

        Called by hand: the engine never hands a menu an enter or exit (no dispatcher calls a
        menu's enter or exit handlers). The handler's own contract.
        """
        menubar = _create_menubar()
        file_menu = _create_menu_item(menubar.all_sprites)
        menubar.add_menu(file_menu)
        new_file = _create_menu_item(menubar.all_sprites, name='NewFile', height=20)
        file_menu.add_menu(new_file)
        # The sub-item is not under the mouse: only the propagation can reach it
        assert not new_file.rect.collidepoint(FILE_MENU_POSITION)

        menubar.on_mouse_enter_event(_mouse_event(FILE_MENU_POSITION))

        assert new_file.has_focus is True

    def test_mouse_enter_ignores_non_registered_sprites(self):
        """Test mouse enter ignores menu items not in the bar's menu_items dict.

        Called by hand: the engine never hands a menu an enter or exit (no dispatcher calls a
        menu's enter or exit handlers). The handler's own contract.
        """
        menubar = _create_menubar()
        unregistered_item = _create_menu_item(menubar.all_sprites, name='UnknownSprite')

        menubar.on_mouse_enter_event(_mouse_event(FILE_MENU_POSITION))

        # The unregistered item should not have its event called
        assert getattr(unregistered_item, 'has_focus', False) is False
        assert menubar.has_focus is True


class TestMenuBarMouseExitEvent:
    """Test MenuBar.on_mouse_exit_event()."""

    def test_mouse_exit_clears_focus(self):
        """Test that on_mouse_exit_event clears has_focus.

        Called by hand: the engine never hands a menu an enter or exit (no dispatcher calls a
        menu's enter or exit handlers). The handler's own contract.
        """
        menubar = _create_menubar()
        menubar.has_focus = True

        menubar.on_mouse_exit_event(_mouse_event((50, 25)))

        assert menubar.has_focus is False

    def test_mouse_exit_with_collided_menu_item(self):
        """Test mouse exit takes the focus from the collided menu item.

        Called by hand: the engine never hands a menu an enter or exit (no dispatcher calls a
        menu's enter or exit handlers). The handler's own contract.
        """
        menubar = _create_menubar()
        file_menu = _create_menu_item(menubar.all_sprites)
        menubar.add_menu(file_menu)
        file_menu.has_focus = True
        file_menu.dirty = 0

        menubar.on_mouse_exit_event(_mouse_event(FILE_MENU_POSITION))

        assert getattr(file_menu, 'has_focus', False) is False
        assert file_menu.dirty == 1
        assert menubar.has_focus is False

    def test_mouse_exit_propagates_to_sub_menu_items(self):
        """Test mouse exit reaches the sub menu items of the collided menu item.

        Called by hand: the engine never hands a menu an enter or exit (no dispatcher calls a
        menu's enter or exit handlers). The handler's own contract.
        """
        menubar = _create_menubar()
        file_menu = _create_menu_item(menubar.all_sprites)
        menubar.add_menu(file_menu)
        new_file = _create_menu_item(menubar.all_sprites, name='NewFile', height=20)
        file_menu.add_menu(new_file)
        assert not new_file.rect.collidepoint(FILE_MENU_POSITION)
        new_file.has_focus = True

        menubar.on_mouse_exit_event(_mouse_event(FILE_MENU_POSITION))

        assert new_file.has_focus is False


class TestMenuBarLeftMouseButtonDownEvent:
    """Test MenuBar.on_left_mouse_button_down_event()."""

    @pytest.mark.draws_frames
    def test_button_down_with_menu_item_collision(self, mocker):
        """Test left mouse button down presses the MenuItem under the mouse."""
        with running_widgets() as stage:
            menubar = _stage_menubar(stage)
            file_menu = _create_menu_item(stage.groups)
            stage.run_frame()
            pressed = mocker.spy(menubar, 'on_left_mouse_button_down_event')
            item_pressed = mocker.spy(file_menu, 'on_left_mouse_button_down_event')

            stage.mouse_down(FILE_MENU_POSITION)

            assert pressed.call_count == 1
            # The item under the press gets it twice: from the scene, and from the bar, which
            # presses the menu under the mouse (without the bar's, once). The bar's second press
            # is redundant and harmless today (a press only sets state); a later fix that drops
            # it, so this becomes 1, is an intended change, not a regression
            assert item_pressed.call_count == 2
            assert file_menu.is_active is True
            assert file_menu.image is file_menu.menu_down_image
            stage.mouse_up(FILE_MENU_POSITION)

    @pytest.mark.draws_frames
    def test_button_down_propagates_to_sub_items(self, mocker):
        """Test button down reaches the sub menu items of the pressed menu item."""
        with running_widgets() as stage:
            menubar = _stage_menubar(stage)
            file_menu = _create_menu_item(stage.groups)
            menubar.add_menu(file_menu)
            new_file = _create_menu_item(stage.groups, name='NewFile', height=20)
            file_menu.add_menu(new_file)
            stage.run_frame()
            assert not new_file.rect.collidepoint(FILE_MENU_POSITION)
            pressed = mocker.spy(menubar, 'on_left_mouse_button_down_event')

            stage.mouse_down(FILE_MENU_POSITION)

            assert pressed.call_count == 1
            assert file_menu.is_active is True
            assert new_file.is_active is True
            stage.mouse_up(FILE_MENU_POSITION)

    def test_button_down_no_collisions(self):
        """Test left mouse button down away from every menu item presses nothing.

        Called by hand: the press is off the bar, and the engine never hands a press to a sprite
        it is not over (the scene finds the sprites under it). The handler's own bounds check.
        """
        menubar = _create_menubar()
        file_menu = _create_menu_item(menubar.all_sprites)

        menubar.on_left_mouse_button_down_event(
            _mouse_event(EMPTY_POSITION, pygame.MOUSEBUTTONDOWN)
        )

        assert file_menu.is_active is False


class TestMenuBarLeftMouseButtonUpEvent:
    """Test MenuBar.on_left_mouse_button_up_event()."""

    @pytest.mark.draws_frames
    def test_button_up_with_menu_item_collision(self, mocker):
        """Test left mouse button up routes to the collided MenuItem.

        The bar is pressed away from the item, so the item does not hold the press, and let go
        of over the item: the bar has the release (pointer capture) and hands it on.
        """
        with running_widgets() as stage:
            menubar = _stage_menubar(stage)
            file_menu = _create_menu_item(stage.groups)
            stage.run_frame()
            stage.mouse_down(BAR_PAST_THE_MENUS)
            assert file_menu.is_active is False
            released = mocker.spy(menubar, 'on_left_mouse_button_up_event')

            stage.mouse_up(FILE_MENU_POSITION)

            # MenuBar calls on_left_mouse_button_down_event on the sprite (yes, down on up;
            # BUGS.md #165), then, as the item did not hold the press, hands it the release: it
            # is chosen, and up again
            # (bugs/2026-12-16-a-widget-pressed-and-let-go-elsewhere-stays-dragging.md)
            assert released.call_count == 1
            assert file_menu.is_active is False
            assert file_menu.image is file_menu.menu_up_image
            # The choice the release posted reaches the scene in the next frame
            stage.run_frame()
            assert [event.menu for event in stage.scene.menu_choices] == [file_menu]

    @pytest.mark.draws_frames
    def test_button_up_releases_the_sub_items(self, mocker):
        """Test left mouse button up sends the button up to the menu's sub items."""
        with running_widgets() as stage:
            menubar = _stage_menubar(stage)
            file_menu = _create_menu_item(stage.groups)
            menubar.add_menu(file_menu)
            new_file = _create_menu_item(stage.groups, name='NewFile', height=20)
            file_menu.add_menu(new_file)
            stage.run_frame()
            # The press on the menu presses its sub-items too
            stage.mouse_down(FILE_MENU_POSITION)
            assert new_file.is_active is True
            released = mocker.spy(menubar, 'on_left_mouse_button_up_event')

            stage.mouse_up(FILE_MENU_POSITION)

            assert released.call_count == 1
            assert new_file.is_active is False

    @pytest.mark.draws_frames
    def test_button_up_no_collisions(self, mocker):
        """Test left mouse button up away from every menu item changes nothing.

        The bar is pressed away from the item and let go of off the bar: the bar has the release
        (pointer capture), over no menu item.
        """
        with running_widgets() as stage:
            menubar = _stage_menubar(stage)
            file_menu = _create_menu_item(stage.groups)
            stage.run_frame()
            stage.mouse_down(BAR_PAST_THE_MENUS)
            released = mocker.spy(menubar, 'on_left_mouse_button_up_event')

            stage.mouse_up(EMPTY_POSITION)

            assert released.call_count == 1
            assert file_menu.is_active is False
            stage.run_frame()
            assert stage.scene.menu_choices == []


class TestMenuItemMouseMotionEvent:
    """Test MenuItem.on_mouse_motion_event()."""

    @pytest.mark.draws_frames
    def test_motion_event_with_no_collisions(self, mocker):
        """Test mouse motion with no sub-item under the mouse clears focus.

        An icon item (no name, so no label): the mouse manager hands a motion only to the sprite
        on top under the pointer, and a named item's label covers it, so only an icon item gets
        the motion itself.
        """
        with running_widgets() as stage:
            menu_item = _create_menu_item(stage.groups, name=None)
            stage.run_frame()
            menu_item.has_focus = True
            moved = mocker.spy(menu_item, 'on_mouse_motion_event')

            stage.move_mouse(menu_item.rect.center)

            assert moved.call_count == 1
            assert menu_item.has_focus is False

    def test_motion_event_with_collided_sub_item(self):
        """Test mouse motion reaches the registered sub item under the mouse.

        Called by hand: the motion is over the sub-item, away from the item, and the mouse
        manager hands a motion only to the sprite under the pointer. The handler's own contract.
        """
        groups = pygame.sprite.LayeredDirty()
        menu_item = _create_menu_item(groups)
        new_file = _create_menu_item(groups, name='NewFile', position=(0, 200), height=20)
        menu_item.menu_items['NewFile'] = new_file
        new_file.has_focus = True

        menu_item.on_mouse_motion_event(_mouse_event(new_file.rect.center))

        assert new_file.has_focus is False


class TestMenuItemMouseEnterEvent:
    """Test MenuItem.on_mouse_enter_event()."""

    def test_enter_sets_focus(self):
        """Test mouse enter sets has_focus on MenuItem.

        Called by hand: the engine never hands a menu an enter or exit (no dispatcher calls a
        menu's enter or exit handlers). The handler's own contract.
        """
        menu_item = _create_menu_item(pygame.sprite.LayeredDirty())

        menu_item.on_mouse_enter_event(_mouse_event(FILE_MENU_POSITION))

        assert menu_item.has_focus is True

    def test_enter_calls_enter_on_collided_sub_item(self):
        """Test mouse enter gives the registered sub item under the mouse focus.

        Called by hand: the engine never hands a menu an enter or exit (no dispatcher calls a
        menu's enter or exit handlers). The handler's own contract.
        """
        groups = pygame.sprite.LayeredDirty()
        menu_item = _create_menu_item(groups)
        new_file = _create_menu_item(groups, name='NewFile', position=(0, 200), height=20)
        menu_item.menu_items['NewFile'] = new_file

        menu_item.on_mouse_enter_event(_mouse_event(new_file.rect.center))

        assert new_file.has_focus is True


class TestMenuItemMouseExitEvent:
    """Test MenuItem.on_mouse_exit_event()."""

    def test_exit_clears_focus(self):
        """Test mouse exit clears has_focus and sets dirty.

        Called by hand: the engine never hands a menu an enter or exit (no dispatcher calls a
        menu's enter or exit handlers). The handler's own contract.
        """
        menu_item = _create_menu_item(pygame.sprite.LayeredDirty())
        menu_item.has_focus = True

        menu_item.on_mouse_exit_event(_mouse_event(EMPTY_POSITION))

        assert menu_item.has_focus is False
        assert menu_item.dirty == 1

    def test_exit_calls_exit_on_collided_sub_item(self):
        """Test mouse exit takes the focus from the registered sub item under the mouse.

        Called by hand: the engine never hands a menu an enter or exit (no dispatcher calls a
        menu's enter or exit handlers). The handler's own contract.
        """
        groups = pygame.sprite.LayeredDirty()
        menu_item = _create_menu_item(groups)
        new_file = _create_menu_item(groups, name='NewFile', position=(0, 200), height=20)
        menu_item.menu_items['NewFile'] = new_file
        new_file.has_focus = True
        new_file.dirty = 0

        menu_item.on_mouse_exit_event(_mouse_event(new_file.rect.center))

        assert new_file.has_focus is False
        assert new_file.dirty == 1


class TestMenuItemLeftMouseButtonUpEvent:
    """Test MenuItem.on_left_mouse_button_up_event()."""

    @pytest.mark.draws_frames
    def test_button_up_restores_up_image(self, mocker):
        """Test button up restores menu_up_image and deactivates."""
        with running_widgets() as stage:
            menu_item = _create_menu_item(stage.groups)
            stage.run_frame()
            original_up_image = menu_item.menu_up_image
            stage.mouse_down(menu_item.rect.center)
            assert menu_item.is_active is True
            released = mocker.spy(menu_item, 'on_left_mouse_button_up_event')

            stage.mouse_up(menu_item.rect.center)

            assert released.call_count == 1
            assert menu_item.image is original_up_image
            assert menu_item.rect is menu_item.menu_up_rect
            assert menu_item.is_active is False
            assert menu_item.dirty == 2

    @pytest.mark.draws_frames
    def test_button_up_invokes_callback(self, mocker):
        """A release over another item chooses nothing: a choice is a press and release over it.

        bugs/2026-12-16-a-widget-pressed-and-let-go-elsewhere-stays-dragging.md (the menu bar
        chooses the item let go of over).
        """
        with running_widgets() as stage:
            menu_item = _create_menu_item(stage.groups)
            collided_item = _create_menu_item(stage.groups, name='NewFile', position=(0, 200))
            stage.run_frame()
            callback = mocker.Mock()
            collided_item.callbacks = {'on_menu_item_event': callback}
            stage.mouse_down(menu_item.rect.center)
            assert menu_item.is_active is True
            released = mocker.spy(menu_item, 'on_left_mouse_button_up_event')

            stage.mouse_up(collided_item.rect.center)

            assert released.call_count == 1
            callback.assert_not_called()

    @pytest.mark.draws_frames
    def test_a_press_and_release_over_the_item_run_its_callback(self, mocker):
        """A choice: the item's own press and its release over it run its callback once."""
        with running_widgets() as stage:
            menu_item = _create_menu_item(stage.groups)
            stage.run_frame()
            callback = mocker.Mock()
            menu_item.callbacks = {'on_menu_item_event': callback}
            stage.mouse_down(menu_item.rect.center)
            assert menu_item.is_active is True

            stage.mouse_up(menu_item.rect.center)

            # Once, with the item and the engine's own release
            callback.assert_called_once()
            (item, event), _ = callback.call_args
            assert item is menu_item
            assert (event.type, event.pos) == (pygame.MOUSEBUTTONUP, menu_item.rect.center)

    @pytest.mark.draws_frames
    def test_button_up_posts_menu_event(self):
        """A press and its release over the item post a MENUEVENT naming it, once."""
        with running_widgets() as stage:
            menu_item = _create_menu_item(stage.groups)
            _create_menu_item(stage.groups, name='NewFile', position=(0, 200))
            stage.run_frame()
            stage.mouse_down(menu_item.rect.center)
            assert menu_item.is_active is True

            stage.mouse_up(menu_item.rect.center)

            # The choice the release posted reaches the scene in the next frame
            stage.run_frame()
            assert len(stage.scene.menu_choices) == 1
            assert stage.scene.menu_choices[0].menu is menu_item
            assert stage.scene.menu_choices[0].menu_item is menu_item


class TestMenuItemLeftMouseButtonDownEvent:
    """Test MenuItem.on_left_mouse_button_down_event()."""

    @pytest.mark.draws_frames
    def test_button_down_sets_down_image_and_activates(self, mocker):
        """Test button down switches to menu_down_image and activates."""
        with running_widgets() as stage:
            menu_item = _create_menu_item(stage.groups)
            stage.run_frame()
            pressed = mocker.spy(menu_item, 'on_left_mouse_button_down_event')

            stage.mouse_down(menu_item.rect.center)

            assert pressed.call_count == 1
            assert menu_item.image is menu_item.menu_down_image
            assert menu_item.rect is menu_item.menu_down_rect
            assert menu_item.is_active is True
            assert menu_item.dirty == 2
            stage.mouse_up(menu_item.rect.center)

    def test_button_down_propagates_to_collided_sub_items(self):
        """Test button down presses the registered sub item under the mouse.

        Called by hand: the press is over the sub-item, away from the item, and the engine never
        hands a press to a sprite it is not over. The handler's own contract.
        """
        groups = pygame.sprite.LayeredDirty()
        menu_item = _create_menu_item(groups)
        new_file = _create_menu_item(groups, name='NewFile', position=(0, 200), height=20)
        menu_item.menu_items['NewFile'] = new_file

        menu_item.on_left_mouse_button_down_event(
            _mouse_event(new_file.rect.center, pygame.MOUSEBUTTONDOWN)
        )

        assert new_file.is_active is True


class TestMenuItemNestedSubMenus:
    """A collided sub-item's own sub-items get the event too (they are the dict's values)."""

    @staticmethod
    def _menu_with_nested_item():
        """A real MenuItem whose collided sub-item has a sub-item of its own.

        The nested item is away from the mouse, so only the propagation reaches it.

        Returns:
            The menu item, the collided sub-item, its own sub-item and the event position.

        """
        groups = pygame.sprite.LayeredDirty()
        menu_item = _create_menu_item(groups)
        sub_item = _create_menu_item(groups, name='OpenRecent', position=(0, 200), height=20)
        nested_item = _create_menu_item(groups, name='RecentFile', position=(400, 400), height=20)
        menu_item.menu_items['OpenRecent'] = sub_item
        sub_item.menu_items['RecentFile'] = nested_item
        return menu_item, sub_item, nested_item, sub_item.rect.center

    def test_motion_reaches_nested_sub_items(self):
        """It iterated the dict's keys (names) and called the handler on a string.

        Called by hand: the motion is over the sub-item, away from the item, and the mouse
        manager hands a motion only to the sprite under the pointer. The handler's own contract.
        """
        menu_item, sub_item, nested_item, position = self._menu_with_nested_item()
        sub_item.has_focus = True
        nested_item.has_focus = True

        menu_item.on_mouse_motion_event(_mouse_event(position))

        assert sub_item.has_focus is False
        assert nested_item.has_focus is False

    def test_enter_reaches_nested_sub_items(self):
        """A menu's enter reaches its sub-item's own sub-items.

        Called by hand: the engine never hands a menu an enter or exit (no dispatcher calls a
        menu's enter or exit handlers). The handler's own contract.
        """
        menu_item, sub_item, nested_item, position = self._menu_with_nested_item()

        menu_item.on_mouse_enter_event(_mouse_event(position))

        assert sub_item.has_focus is True
        assert nested_item.has_focus is True

    def test_exit_sends_exit_to_nested_sub_items(self):
        """Leaving the menu leaves its nested items too (it sent them an enter event).

        Called by hand: the engine never hands a menu an enter or exit (no dispatcher calls a
        menu's enter or exit handlers). The handler's own contract.
        """
        menu_item, sub_item, nested_item, position = self._menu_with_nested_item()
        sub_item.has_focus = True
        nested_item.has_focus = True
        nested_item.dirty = 0

        menu_item.on_mouse_exit_event(_mouse_event(position))

        assert sub_item.has_focus is False
        # An exit (not an enter) reached the nested item: focus cleared, marked dirty
        assert nested_item.has_focus is False
        assert nested_item.dirty == 1


class TestMenuHandlersIgnoreOtherSprites:
    """Collided sprites that are not this menu's items (or not MenuItems) get no event."""

    STRANGER_RECT = (600, 400, 20, 20)
    STRANGER_POSITION = (610, 410)

    @pytest.mark.parametrize(
        'handler_name',
        [
            'on_mouse_exit_event',
            'on_left_mouse_button_down_event',
            'on_left_mouse_button_up_event',
        ],
    )
    def test_menubar_ignores_a_stranger(self, handler_name):
        menubar = _create_menubar()
        stranger = _StrangerSprite(menubar.all_sprites, self.STRANGER_RECT)

        getattr(menubar, handler_name)(_mouse_event(self.STRANGER_POSITION, pygame.MOUSEBUTTONUP))

        assert stranger.handlers_called == []

    @pytest.mark.parametrize(
        'handler_name',
        [
            'on_mouse_motion_event',
            'on_mouse_enter_event',
            'on_mouse_exit_event',
            'on_left_mouse_button_up_event',
        ],
    )
    def test_menu_item_ignores_a_stranger(self, handler_name):
        groups = pygame.sprite.LayeredDirty()
        menu_item = _create_menu_item(groups)
        stranger = _StrangerSprite(groups, self.STRANGER_RECT)

        getattr(menu_item, handler_name)(_mouse_event(self.STRANGER_POSITION, pygame.MOUSEBUTTONUP))

        assert stranger.handlers_called == []
        assert _menu_events_posted() == []

    # The handlers that look up the name of what they hit. The bar's motion does no hit test, and
    # its press and release, and the item's release, act on a MenuItem only
    @pytest.mark.parametrize(
        ('make_menu', 'handler_name'),
        [
            ('menubar', 'on_mouse_enter_event'),
            ('menubar', 'on_mouse_exit_event'),
            ('menu_item', 'on_mouse_motion_event'),
            ('menu_item', 'on_mouse_enter_event'),
            ('menu_item', 'on_mouse_exit_event'),
            ('menu_item', 'on_left_mouse_button_down_event'),
        ],
    )
    def test_a_sprite_with_no_handlers_over_a_menu_is_not_there(self, make_menu, handler_name):
        """A menu shares the scene's group, so a replay's ghost can lie over it: no name, no event.

        bugs/2026-12-16-a-mouse-release-over-a-replays-ghost-crashes.md.
        """
        menubar = _create_menubar()
        menu = menubar if make_menu == 'menubar' else _create_menu_item(menubar.all_sprites)
        plain_sprite = pygame.sprite.DirtySprite(menubar.all_sprites)
        plain_sprite.image = pygame.Surface((20, 20))
        plain_sprite.rect = pygame.Rect(self.STRANGER_RECT)

        getattr(menu, handler_name)(_mouse_event(self.STRANGER_POSITION, pygame.MOUSEBUTTONUP))

        assert _menu_events_posted() == []


class TestMenuItemWithoutGroups:
    """A MenuItem made without groups gets a group of its own."""

    def test_menu_item_without_groups_keeps_its_sprites_in_a_new_group(self):
        first_item = MenuItem(x=0, y=0, width=100, height=30, name='FileMenu', groups=None)
        second_item = MenuItem(x=0, y=0, width=100, height=30, name='EditMenu', groups=None)

        assert isinstance(first_item.all_sprites, pygame.sprite.LayeredDirty)
        assert first_item.all_sprites is not second_item.all_sprites
        assert first_item.text in first_item.all_sprites


class _MenuGame(Scene):
    """A plain scene with one menu item."""

    NAME = 'Menu'

    def setup(self):
        """Make the menu item."""
        super().setup()
        self.item = MenuItem(
            x=0, y=0, width=100, height=30, name='FileMenu', groups=self.all_sprites
        )

    def on_mouse_button_up_event(self, event):
        """Ignore the generic release: the menu item takes the left button's own."""


def _post(manager, event_type, **attributes):
    """Post an event in a frame of its own, then run one more (a quit is asked for there)."""
    post_input_event(pygame.event.Event(event_type, **attributes))
    manager.run_frame()
    manager.run_frame()


@pytest.mark.draws_frames
def test_escape_pressed_while_a_menu_item_is_held_does_not_quit():
    """The held item has the keyboard focus, so that Escape never quits; the next one does.

    Escape is let go after the item is, when nothing has the focus.
    bugs/2026-12-16-escape-in-a-text-box-quits-the-game.md.
    """
    escape = {'key': pygame.K_ESCAPE, 'mod': 0, 'unicode': '', 'scancode': 0}
    with golden_game(scene_class=_MenuGame, random_seed=1) as manager:
        scene = manager.active_scene
        assert isinstance(scene, _MenuGame)
        _post(manager, pygame.MOUSEBUTTONDOWN, pos=(10, 10), button=1)
        assert scene.has_keyboard_focus() is True

        _post(manager, pygame.KEYDOWN, **escape)
        _post(manager, pygame.MOUSEBUTTONUP, pos=(10, 10), button=1)
        assert scene.has_keyboard_focus() is False
        _post(manager, pygame.KEYUP, **escape)

        assert manager.quit_requested is False

        _post(manager, pygame.KEYDOWN, **escape)
        _post(manager, pygame.KEYUP, **escape)

        assert manager.quit_requested is True


def _run_the_menu_invariant(*, scene_class, seed):
    """Press and let go of buttons 1 to 3 at random over the menu, in real frames.

    A choice is made exactly for a left press on the bar let go of over an item, once, and it is
    that item, whatever order the bar and its items were made in; once every button is up, no item
    is held (bugs/2026-12-16-a-widget-pressed-and-let-go-elsewhere-stays-dragging.md).
    """
    generator = random.Random(seed)
    with running_widgets(scene_class=scene_class) as stage:
        scene = stage.scene
        assert isinstance(scene, MenusGame)
        stage.run_frame()
        places = [
            *(item.rect.center for item in scene.items),
            (scene.menu_bar.rect.right - 5, scene.menu_bar.rect.centery),
            EMPTY_PLACE,
        ]
        expected: list[str | None] = []
        held: dict[int, tuple[float, float]] = {}
        for _ in range(MENU_INVARIANT_STEPS):
            place = generator.choice(places)
            button = generator.choice(list(MOUSE_BUTTONS))
            if button in held:
                pressed_at = held.pop(button)
                if button == pygame.BUTTON_LEFT and scene.menu_bar.rect.collidepoint(pressed_at):
                    expected.extend(
                        item.name for item in scene.items if item.rect.collidepoint(place)
                    )
                stage.mouse_up(place, button=button)
            else:
                held[button] = place
                stage.mouse_down(place, button=button)
        for button in sorted(held):
            stage.mouse_up(EMPTY_PLACE, button=button)
        stage.run_frame()

        assert scene.chosen == expected
        assert [item.name for item in scene.items if item.is_active] == []


MENU_GAMES = [
    pytest.param(MenusGame, id='bar-first'),
    pytest.param(MenusMadeItemsFirstGame, id='items-first'),
    pytest.param(MenusMadeBarBetweenItemsGame, id='bar-between-items'),
]
# Presses and releases in each run of the menu invariant
MENU_INVARIANT_STEPS = 40


@pytest.mark.draws_frames
class TestEveryMenuChoiceIsMadeOnce:
    """Over seeded random clicks, a menu chooses as a desktop menu does, in any group order."""

    @pytest.mark.parametrize('scene_class', MENU_GAMES)
    @pytest.mark.parametrize('seed', range(8))
    def test_after_every_run(self, scene_class, seed):
        _run_the_menu_invariant(scene_class=scene_class, seed=seed)

    @pytest.mark.parametrize('scene_class', MENU_GAMES)
    @pytest.mark.parametrize(
        ('pressed', 'let_go_over', 'chosen'),
        [('A', 'A', ['A']), ('A', 'B', ['B']), ('A', 'the bar', []), ('the bar', 'C', ['C'])],
    )
    def test_one_click(self, scene_class, pressed, let_go_over, chosen):
        """Each gesture once: the item let go of over, exactly once, and none on the bar alone."""
        with running_widgets(scene_class=scene_class) as stage:
            scene = stage.scene
            assert isinstance(scene, MenusGame)
            stage.run_frame()
            items = {item.name: item for item in scene.items}
            bar_end = (scene.menu_bar.rect.right - 5, scene.menu_bar.rect.centery)
            stage.mouse_down(bar_end if pressed == 'the bar' else items[pressed].rect.center)
            stage.mouse_up(bar_end if let_go_over == 'the bar' else items[let_go_over].rect.center)
            stage.run_frame()

            assert scene.chosen == chosen
            assert [name for name, item in items.items() if item.is_active] == []


class _NamelessMotionSprite(pygame.sprite.DirtySprite):
    """pygame's own sprite with a mouse handler and no ``name``, so the pointer can be over it."""

    def __init__(self, groups, rect):
        """Make it cover rect, under the menu item (layer -1), with no motion taken."""
        super().__init__()
        self._layer = -1
        covered = pygame.Rect(rect)
        self.rect = covered
        self.image = pygame.Surface(covered.size)
        self.motions_taken = 0
        # Added once it has its layer: the group places a sprite by its layer as it is added
        self.add(groups)

    def on_mouse_motion_event(self, event):
        """Count the motion."""
        self.motions_taken += 1


class TestAPlainSpriteUnderAMenuItem:
    """A pygame sprite with no ``name`` under an open menu item raises nothing.

    The menus ask a sprite under the pointer whether it is a ``MenuItem`` before reading its
    ``name`` (bugs/2026-12-18-a-plain-pygame-sprite-in-a-running-scene-crashes-the-frame.md).
    """

    @pytest.mark.draws_frames
    def test_motion_press_and_release_over_both_reach_the_item_alone(self, mocker):
        """The item takes the motion, press and release; the plain sprite below raises nothing.

        An icon item (no name, so no label over it): the mouse manager hands the motion to the
        item, the sprite on top, and the item looks for its own sub-items under the pointer.
        """
        with running_widgets() as stage:
            menu_item = _create_menu_item(stage.groups, name=None)
            plain_sprite = _NamelessMotionSprite(stage.groups, menu_item.rect)
            stage.run_frame()
            assert not hasattr(plain_sprite, 'name')
            moved = mocker.spy(menu_item, 'on_mouse_motion_event')
            pressed = mocker.spy(menu_item, 'on_left_mouse_button_down_event')
            released = mocker.spy(menu_item, 'on_left_mouse_button_up_event')

            stage.move_mouse(menu_item.rect.center)
            stage.click(menu_item.rect.center)

            assert (moved.call_count, pressed.call_count, released.call_count) == (1, 1, 1)
            assert plain_sprite.motions_taken == 0
            assert plain_sprite in stage.scene.all_sprites


class TestAMenuItemRemovedDuringTheDispatchGetsNoMoreOfIt:
    """Removed means skipped (the owner, 2026-12-28): the menus' own sprite loops follow it.

    A choice's callback may close a menu (remove its items). The loops over the sprites under
    the pointer in ``MenuBar`` and ``MenuItem`` must not hand the rest of the same press or
    release to an item an earlier one removed.
    """

    @pytest.mark.draws_frames
    def test_a_choice_callback_that_removes_another_item_stops_its_choice(self, mocker):
        """An item removed by an earlier item's callback is not chosen by the same release."""
        with running_widgets() as stage:
            chosen_item = _create_menu_item(stage.groups, name='A', position=(0, 100))
            removed_item = _create_menu_item(stage.groups, name='B', position=(0, 100))
            stage.run_frame()
            removed_callback = mocker.Mock()
            chosen_item.callbacks = {'on_menu_item_event': lambda menu, event: removed_item.kill()}
            removed_item.callbacks = {'on_menu_item_event': removed_callback}
            stage.mouse_down(chosen_item.rect.center)

            stage.mouse_up(chosen_item.rect.center)

            assert not removed_item.alive()
            removed_callback.assert_not_called()

    @pytest.mark.draws_frames
    def test_a_press_the_bar_hands_on_skips_an_item_an_earlier_one_removed(self, mocker):
        """The bar hands a press to each item under it; one an earlier item removed gets none."""
        with running_widgets(scene_class=MenusGame) as stage:
            first_item, second_item, _third_item = stage.scene.items
            second_item.rect.center = first_item.rect.center
            stage.run_frame()
            mocker.patch.object(
                first_item,
                'on_left_mouse_button_down_event',
                side_effect=lambda event: second_item.kill(),
            )
            second_pressed = mocker.spy(second_item, 'on_left_mouse_button_down_event')

            stage.mouse_down(first_item.rect.center)

            assert not second_item.alive()
            second_pressed.assert_not_called()

    @staticmethod
    def _stacked_sub_items(stage, *, parent_on_top):
        """Make a menu item with two sub-items stacked on one place, the parent over them.

        Returns:
            The parent, the first sub-item and the second, which the first's handler removes.
        """
        parent = _create_menu_item(stage.groups, name='Parent', position=(0, 100))
        first = _create_menu_item(stage.groups, name='First', position=(0, 100))
        second = _create_menu_item(stage.groups, name='Second', position=(0, 100))
        parent.add_menu(first)
        parent.add_menu(second)
        for sub_item in (first, second):
            sub_item.rect.topleft = parent.rect.topleft
            sub_item.menu_up_rect.topleft = parent.rect.topleft
            sub_item.menu_down_rect.topleft = parent.rect.topleft
        if parent_on_top:
            # The mouse manager hands a motion to the topmost sprite under the pointer
            stage.groups.change_layer(parent, 100)
        stage.run_frame()
        return parent, first, second

    @pytest.mark.draws_frames
    def test_a_motion_the_item_hands_on_skips_a_sub_item_an_earlier_one_removed(self, mocker):
        """The menu item hands a motion to each sub-item under it; a removed one gets none."""
        with running_widgets() as stage:
            _parent, first, second = self._stacked_sub_items(stage, parent_on_top=True)
            mocker.patch.object(
                first, 'on_mouse_motion_event', side_effect=lambda event: second.kill()
            )
            second_moved = mocker.spy(second, 'on_mouse_motion_event')

            stage.move_mouse(first.rect.center)

            assert not second.alive()
            second_moved.assert_not_called()

    @pytest.mark.draws_frames
    def test_a_press_the_item_hands_on_skips_a_sub_item_an_earlier_one_removed(self, mocker):
        """The menu item hands a press to each sub-item under it; a removed one gets none."""
        with running_widgets() as stage:
            _parent, first, second = self._stacked_sub_items(stage, parent_on_top=False)
            mocker.patch.object(
                first, 'on_left_mouse_button_down_event', side_effect=lambda event: second.kill()
            )
            second_pressed = mocker.spy(second, 'on_left_mouse_button_down_event')

            stage.mouse_down(first.rect.center)

            assert not second.alive()
            second_pressed.assert_not_called()

    @pytest.mark.draws_frames
    def test_a_release_the_bar_hands_on_skips_an_item_an_earlier_one_removed(self, mocker):
        """The bar hands a release's press to each item under it; a removed one gets none."""
        with running_widgets(scene_class=MenusGame) as stage:
            first_item, second_item, _third_item = stage.scene.items
            second_item.rect.center = first_item.rect.center
            stage.run_frame()
            stage.mouse_down(first_item.rect.center)
            mocker.patch.object(
                first_item,
                'on_left_mouse_button_down_event',
                side_effect=lambda event: second_item.kill(),
            )
            second_pressed = mocker.spy(second_item, 'on_left_mouse_button_down_event')

            stage.mouse_up(first_item.rect.center)

            assert not second_item.alive()
            second_pressed.assert_not_called()
