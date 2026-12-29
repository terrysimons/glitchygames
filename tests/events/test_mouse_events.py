"""Tests for mouse event functionality.

This module combines tests for:
- MouseEventProxy forwarding/delegation (drop, drag, motion, button handlers)
- MousePointer properties
- collided_sprites helper
- MouseEventManager initialization and routing
- MouseEvents interface and MouseEventStubs
"""

import argparse
import random
from collections import UserDict

import pygame
import pytest

from glitchygames.camera import Camera2D
from glitchygames.events import (
    MouseButtonEvent,
    MouseEvents,
    MouseEventStubs,
    MouseMotionEvent,
    MouseWheelEvent,
    UnhandledEventError,
)
from glitchygames.events.mouse import (
    MOUSE_BUTTON_LEFT,
    MOUSE_BUTTON_RIGHT,
    MOUSE_BUTTON_WHEEL,
    MOUSE_WHEEL_SCROLL_DOWN,
    MOUSE_WHEEL_SCROLL_UP,
    MouseEventManager,
    MousePointer,
    collided_sprites,
    sprite_taking_the_wheel,
    sprites_under_pointer,
    takes_mouse_events,
)
from glitchygames.hit_test_rects import note_rect_replaced
from glitchygames.input.state import InputSnapshot, set_current_input
from glitchygames.scenes import Scene, SceneManager
from glitchygames.sprites import AnimatedSprite, Sprite
from glitchygames.sprites.root_sprite import RootSprite
from glitchygames.world import CoordinateSpace, position_world_sprites

# The button press a drag or drop handler is given as its trigger
DRAG_TRIGGER = MouseButtonEvent(pygame.MOUSEBUTTONDOWN, button=1, pos=(100, 100))

# Options of a strict game: unhandled events raise UnhandledEventError
STRICT_EVENT_OPTIONS = {'debug_events': False, 'no_unhandled_events': True}

# Every handler MouseEventProxy calls on its game (glitchygames/events/mouse.py): the names Scene
# defines (BUGS.md #199: the proxy called on_*_mouse_drag_down/up_event, which only sprites define)
RECORDED_MOUSE_HANDLER_NAMES = (
    'on_mouse_motion_event',
    'on_mouse_drag_event',
    'on_mouse_drop_event',
    'on_left_mouse_drag_event',
    'on_left_mouse_drop_event',
    'on_middle_mouse_drag_event',
    'on_middle_mouse_drop_event',
    'on_right_mouse_drag_event',
    'on_right_mouse_drop_event',
    'on_mouse_button_down_event',
    'on_mouse_button_up_event',
    'on_left_mouse_button_down_event',
    'on_left_mouse_button_up_event',
    'on_middle_mouse_button_down_event',
    'on_middle_mouse_button_up_event',
    'on_right_mouse_button_down_event',
    'on_right_mouse_button_up_event',
    'on_mouse_scroll_down_event',
    'on_mouse_scroll_up_event',
    'on_mouse_wheel_event',
)


class MouseRecordingScene(Scene):
    """A real scene that records every mouse handler call it receives.

    Each call is recorded in handler_calls as (handler name, arguments): the positional
    arguments, then the keyword arguments' values in the order given. The scene's sprite group
    is a real LayeredDirty, so the proxy's collision checks run for real.
    """

    def __init__(self, options=None, groups=None):
        """Create the scene with strict event options and no handler calls yet."""
        super().__init__(
            options=dict(STRICT_EVENT_OPTIONS) if options is None else options, groups=groups
        )
        self.handler_calls = []

    def called_handler_names(self):
        """The names of the handlers called, in call order.

        Returns:
            list[str]: The handler names.

        """
        return [handler_name for handler_name, _arguments in self.handler_calls]

    def arguments_of(self, handler_name):
        """The arguments of each call to one handler, in call order.

        Returns:
            list[tuple]: The arguments of each call.

        """
        return [
            arguments
            for called_handler_name, arguments in self.handler_calls
            if called_handler_name == handler_name
        ]


def _recording_handler(handler_name):
    """Make a handler that records its call on the scene under handler_name.

    Returns:
        Callable: The handler.

    """

    def record_call(self, *arguments, **keyword_arguments):
        self.handler_calls.append((handler_name, (*arguments, *keyword_arguments.values())))

    record_call.__name__ = handler_name
    return record_call


for _handler_name in RECORDED_MOUSE_HANDLER_NAMES:
    setattr(MouseRecordingScene, _handler_name, _recording_handler(_handler_name))


class RecordingSprite(pygame.sprite.DirtySprite):
    """A real sprite at a real position that records the mouse and focus calls it receives."""

    def __init__(self, *, rect):
        """Create the sprite covering rect, with nothing received yet."""
        super().__init__()
        self.image = pygame.Surface(rect.size)
        self.rect = rect
        self.received = []

    def on_mouse_motion_event(self, event):
        """Record the motion event."""
        self.received.append(('motion', event))

    def on_mouse_focus_event(self, event, current_focus):
        """Record the focus event and the focus it was given."""
        self.received.append(('focus', event, current_focus))

    def on_mouse_unfocus_event(self, event):
        """Record the unfocus event."""
        self.received.append(('unfocus', event))


@pytest.fixture
def mouse_scene():
    """A real scene that records the mouse handler calls it receives.

    Returns:
        MouseRecordingScene: The scene.

    """
    return MouseRecordingScene()


# ---------------------------------------------------------------------------
# MouseEvents interface tests (from test_events_mouse_events.py)
# ---------------------------------------------------------------------------


class TestMouseEventsInterface:
    """Test MouseEvents interface functionality."""

    def test_mouse_events_interface(self):
        """Test MouseEvents interface methods."""
        # Test that MouseEvents has required abstract methods
        assert hasattr(MouseEvents, 'on_mouse_motion_event')
        assert hasattr(MouseEvents, 'on_mouse_drag_event')
        assert hasattr(MouseEvents, 'on_mouse_drop_event')
        assert hasattr(MouseEvents, 'on_left_mouse_drag_event')
        assert hasattr(MouseEvents, 'on_left_mouse_drop_event')
        assert hasattr(MouseEvents, 'on_middle_mouse_drag_event')
        assert hasattr(MouseEvents, 'on_middle_mouse_drop_event')
        assert hasattr(MouseEvents, 'on_right_mouse_drag_event')
        assert hasattr(MouseEvents, 'on_right_mouse_drop_event')
        assert hasattr(MouseEvents, 'on_mouse_button_down_event')
        assert hasattr(MouseEvents, 'on_mouse_button_up_event')
        assert hasattr(MouseEvents, 'on_mouse_wheel_event')

    def test_mouse_event_stubs_implementation(self, mocker):
        """Test MouseEventStubs implementation."""
        # Test that stubs have concrete implementations
        stub = MouseEventStubs()
        assert hasattr(stub, 'on_mouse_motion_event')
        assert hasattr(stub, 'on_mouse_drag_event')
        assert hasattr(stub, 'on_mouse_drop_event')
        assert hasattr(stub, 'on_mouse_button_down_event')
        assert hasattr(stub, 'on_mouse_button_up_event')
        assert hasattr(stub, 'on_mouse_wheel_event')

        # The stub's options are a strict game's, so unhandled events raise
        stub.options = dict(STRICT_EVENT_OPTIONS)

        # Test method calls
        event = MouseMotionEvent(pygame.MOUSEMOTION, pos=(100, 100), rel=(10, 10))
        # Mock the logger to suppress "Unhandled Event" messages during testing
        mocker.patch('glitchygames.events.base.LOG.error')
        with pytest.raises(UnhandledEventError):
            stub.on_mouse_motion_event(event)
        # Expected to call unhandled_event
        # Exception was raised as expected

    def test_mouse_button_down_event(self, mouse_scene):
        """A button down given to the manager reaches the scene's button down handler."""
        manager = MouseEventManager(game=mouse_scene)

        event = MouseButtonEvent(pygame.MOUSEBUTTONDOWN, button=1, pos=(100, 100))
        manager.on_mouse_button_down_event(event)

        assert mouse_scene.arguments_of('on_mouse_button_down_event') == [(event,)]
        assert mouse_scene.arguments_of('on_mouse_button_down_event')[0][0].button == 1

    def test_mouse_button_up_event(self, mouse_scene):
        """A button up given to the manager reaches the scene's button up handler."""
        manager = MouseEventManager(game=mouse_scene)

        event = MouseButtonEvent(pygame.MOUSEBUTTONUP, button=1, pos=(100, 100))
        manager.on_mouse_button_up_event(event)

        assert mouse_scene.arguments_of('on_mouse_button_up_event') == [(event,)]
        assert mouse_scene.arguments_of('on_mouse_button_up_event')[0][0].button == 1

    def test_mouse_motion_event(self, mouse_scene):
        """A motion given to the manager reaches the scene's motion handler."""
        manager = MouseEventManager(game=mouse_scene)

        event = MouseMotionEvent(pygame.MOUSEMOTION, pos=(100, 100), rel=(10, 10))
        manager.on_mouse_motion_event(event)

        assert mouse_scene.arguments_of('on_mouse_motion_event') == [(event,)]
        assert mouse_scene.arguments_of('on_mouse_motion_event')[0][0].pos == (100, 100)

    def test_mouse_wheel_event(self, mocker):
        """Test mouse wheel event handling."""
        stub = MouseEventStubs()
        stub.options = dict(STRICT_EVENT_OPTIONS)

        # Test mouse wheel
        event = MouseWheelEvent(pygame.MOUSEWHEEL, x=0, y=1)
        # Mock the logger to suppress "Unhandled Event" messages during testing
        mocker.patch('glitchygames.events.base.LOG.error')
        with pytest.raises(UnhandledEventError):
            stub.on_mouse_wheel_event(event)
        # Exception was raised as expected

    def test_mouse_drag_event(self, mocker):
        """Test mouse drag event handling."""
        stub = MouseEventStubs()
        stub.options = dict(STRICT_EVENT_OPTIONS)

        # Test mouse drag
        event = MouseMotionEvent(pygame.MOUSEMOTION, pos=(100, 100), rel=(10, 10))
        # Mock the logger to suppress "Unhandled Event" messages during testing
        mocker.patch('glitchygames.events.base.LOG.error')
        with pytest.raises(UnhandledEventError):
            stub.on_mouse_drag_event(event, trigger=DRAG_TRIGGER)
        # Exception was raised as expected

    def test_mouse_drop_event(self, mocker):
        """Test mouse drop event handling."""
        stub = MouseEventStubs()
        stub.options = dict(STRICT_EVENT_OPTIONS)

        # Test mouse drop
        event = MouseButtonEvent(pygame.MOUSEBUTTONUP, button=1, pos=(100, 100))
        # Mock the logger to suppress "Unhandled Event" messages during testing
        mocker.patch('glitchygames.events.base.LOG.error')
        with pytest.raises(UnhandledEventError):
            stub.on_mouse_drop_event(event, trigger=DRAG_TRIGGER)
        # Exception was raised as expected

    def test_left_mouse_drag_event(self, mocker):
        """Test left mouse drag event handling."""
        stub = MouseEventStubs()
        stub.options = dict(STRICT_EVENT_OPTIONS)

        # Test left mouse drag
        event = MouseMotionEvent(pygame.MOUSEMOTION, pos=(100, 100), rel=(10, 10))
        # Mock the logger to suppress "Unhandled Event" messages during testing
        mocker.patch('glitchygames.events.base.LOG.error')
        with pytest.raises(UnhandledEventError):
            stub.on_left_mouse_drag_event(event, trigger=DRAG_TRIGGER)
        # Exception was raised as expected

    def test_left_mouse_drop_event(self, mocker):
        """Test left mouse drop event handling."""
        stub = MouseEventStubs()
        stub.options = dict(STRICT_EVENT_OPTIONS)

        # Test left mouse drop
        event = MouseButtonEvent(pygame.MOUSEBUTTONUP, button=1, pos=(100, 100))
        # Mock the logger to suppress "Unhandled Event" messages during testing
        mocker.patch('glitchygames.events.base.LOG.error')
        with pytest.raises(UnhandledEventError):
            stub.on_left_mouse_drop_event(event, trigger=DRAG_TRIGGER)
        # Exception was raised as expected

    def test_middle_mouse_drag_event(self, mocker):
        """Test middle mouse drag event handling."""
        stub = MouseEventStubs()
        stub.options = dict(STRICT_EVENT_OPTIONS)

        # Test middle mouse drag
        event = MouseMotionEvent(pygame.MOUSEMOTION, pos=(100, 100), rel=(10, 10))
        # Mock the logger to suppress "Unhandled Event" messages during testing
        mocker.patch('glitchygames.events.base.LOG.error')
        with pytest.raises(UnhandledEventError):
            stub.on_middle_mouse_drag_event(event, trigger=DRAG_TRIGGER)
        # Exception was raised as expected

    def test_middle_mouse_drop_event(self, mocker):
        """Test middle mouse drop event handling."""
        stub = MouseEventStubs()
        stub.options = dict(STRICT_EVENT_OPTIONS)

        # Test middle mouse drop
        event = MouseButtonEvent(pygame.MOUSEBUTTONUP, button=2, pos=(100, 100))
        # Mock the logger to suppress "Unhandled Event" messages during testing
        mocker.patch('glitchygames.events.base.LOG.error')
        with pytest.raises(UnhandledEventError):
            stub.on_middle_mouse_drop_event(event, trigger=DRAG_TRIGGER)
        # Exception was raised as expected

    def test_right_mouse_drag_event(self, mocker):
        """Test right mouse drag event handling."""
        stub = MouseEventStubs()
        stub.options = dict(STRICT_EVENT_OPTIONS)

        # Test right mouse drag
        event = MouseMotionEvent(pygame.MOUSEMOTION, pos=(100, 100), rel=(10, 10))
        # Mock the logger to suppress "Unhandled Event" messages during testing
        mocker.patch('glitchygames.events.base.LOG.error')
        with pytest.raises(UnhandledEventError):
            stub.on_right_mouse_drag_event(event, trigger=DRAG_TRIGGER)
        # Exception was raised as expected

    def test_right_mouse_drop_event(self, mocker):
        """Test right mouse drop event handling."""
        stub = MouseEventStubs()
        stub.options = dict(STRICT_EVENT_OPTIONS)

        # Test right mouse drop
        event = MouseButtonEvent(pygame.MOUSEBUTTONUP, button=3, pos=(100, 100))
        # Mock the logger to suppress "Unhandled Event" messages during testing
        mocker.patch('glitchygames.events.base.LOG.error')
        with pytest.raises(UnhandledEventError):
            stub.on_right_mouse_drop_event(event, trigger=DRAG_TRIGGER)
        # Exception was raised as expected


# ---------------------------------------------------------------------------
# MousePointer tests (from test_mouse_events_coverage.py + test_mouse_events_manager_coverage.py)
# ---------------------------------------------------------------------------


class TestMousePointerProperties:
    """Test MousePointer x and y properties."""

    def test_mouse_pointer_x_getter(self):
        """MousePointer.x should return the x coordinate from pos."""
        pointer = MousePointer(pos=(50, 75))
        assert pointer.x == 50

    def test_mouse_pointer_x_setter(self):
        """MousePointer.x setter should update the x coordinate in pos."""
        pointer = MousePointer(pos=(50, 75))
        pointer.x = 100
        assert pointer.pos[0] == 100
        assert pointer.x == 100

    def test_mouse_pointer_y_getter(self):
        """MousePointer.y should return the y coordinate from pos."""
        pointer = MousePointer(pos=(50, 75))
        assert pointer.y == 75

    def test_mouse_pointer_y_setter(self):
        """MousePointer.y setter should update the y coordinate in pos."""
        pointer = MousePointer(pos=(50, 75))
        pointer.y = 200
        assert pointer.pos[1] == 200
        assert pointer.y == 200


class TestMousePointerInit:
    """Test MousePointer initialization."""

    def test_init(self):
        pointer = MousePointer(pos=(100, 200))
        assert pointer.x == 100
        assert pointer.y == 200

    def test_init_with_size(self):
        pointer = MousePointer(pos=(50, 75), size=(2, 2))
        assert pointer.size == (2, 2)

    def test_x_property(self):
        pointer = MousePointer(pos=(100, 200))
        assert pointer.x == 100

    def test_x_setter(self):
        pointer = MousePointer(pos=(100, 200))
        pointer.x = 300
        assert pointer.x == 300
        assert pointer.pos[0] == 300

    def test_y_property(self):
        pointer = MousePointer(pos=(100, 200))
        assert pointer.y == 200

    def test_y_setter(self):
        pointer = MousePointer(pos=(100, 200))
        pointer.y = 400
        assert pointer.y == 400
        assert pointer.pos[1] == 400

    def test_rect_created(self):
        pointer = MousePointer(pos=(10, 20))
        assert pointer.rect is not None
        assert isinstance(pointer.rect, pygame.Rect)
        assert pointer.rect.x == 10
        assert pointer.rect.y == 20


# ---------------------------------------------------------------------------
# collided_sprites helper tests
# (from test_mouse_events_coverage.py + test_mouse_events_manager_coverage.py)
# ---------------------------------------------------------------------------


class TestCollisionHelper:
    """Test the collided_sprites helper function with real sprites at real positions."""

    def test_collided_sprites_with_no_collisions(self, mouse_scene):
        """collided_sprites should return empty list when no sprites collide."""
        mouse_scene.all_sprites.add(RecordingSprite(rect=pygame.Rect(0, 0, 10, 10)))

        event = MouseMotionEvent(pygame.MOUSEMOTION, pos=(100, 100), rel=(0, 0))
        result = collided_sprites(mouse_scene, event=event, index=-1)

        assert result == []

    def test_collided_sprites_with_collisions_and_index(self, mouse_scene):
        """collided_sprites with index should return list with single sprite."""
        lower_sprite = RecordingSprite(rect=pygame.Rect(90, 90, 20, 20))
        upper_sprite = RecordingSprite(rect=pygame.Rect(95, 95, 20, 20))
        elsewhere_sprite = RecordingSprite(rect=pygame.Rect(300, 300, 20, 20))
        mouse_scene.all_sprites.add(lower_sprite, upper_sprite, elsewhere_sprite)

        event = MouseMotionEvent(pygame.MOUSEMOTION, pos=(100, 100), rel=(0, 0))
        result = collided_sprites(mouse_scene, event=event, index=-1)

        assert result == [upper_sprite]

    def test_collided_sprites_with_collisions_no_index(self, mouse_scene):
        """collided_sprites with index=None should return the full list."""
        lower_sprite = RecordingSprite(rect=pygame.Rect(90, 90, 20, 20))
        upper_sprite = RecordingSprite(rect=pygame.Rect(95, 95, 20, 20))
        elsewhere_sprite = RecordingSprite(rect=pygame.Rect(300, 300, 20, 20))
        mouse_scene.all_sprites.add(lower_sprite, upper_sprite, elsewhere_sprite)

        event = MouseMotionEvent(pygame.MOUSEMOTION, pos=(100, 100), rel=(0, 0))
        result = collided_sprites(mouse_scene, event=event, index=None)

        assert result == [lower_sprite, upper_sprite]


class TestCollidedSpritesNoCollision:
    """Test collided_sprites function with no collision."""

    def test_no_collision(self, mouse_scene):
        event = MouseButtonEvent(pygame.MOUSEBUTTONDOWN, button=1, pos=(100, 200))
        result = collided_sprites(mouse_scene, event)
        assert result == []


# ---------------------------------------------------------------------------
# MouseEventProxy drop event tests (from test_mouse_events_coverage.py)
# ---------------------------------------------------------------------------


class TestMouseEventProxyDropEvent:
    """Test MouseEventProxy.on_mouse_drop_event and button-specific drop handlers."""

    def test_drop_event_left_button_forwards_to_game(self, mouse_scene):
        """Left-button drop should forward to game and call left-specific drop."""
        manager = MouseEventManager(game=mouse_scene)
        proxy = manager.proxies[0]

        event = MouseButtonEvent(pygame.MOUSEBUTTONUP, pos=(10, 10), button=MOUSE_BUTTON_LEFT)
        trigger = MouseButtonEvent(pygame.MOUSEBUTTONDOWN, pos=(5, 5), button=MOUSE_BUTTON_LEFT)
        proxy.on_mouse_drop_event(event, trigger)

        assert mouse_scene.handler_calls == [
            ('on_mouse_drop_event', (event, trigger)),
            ('on_left_mouse_drop_event', (event, trigger)),
        ]
        assert proxy.mouse_dropping is False

    def test_drop_event_middle_button_forwards_to_game(self, mouse_scene):
        """Middle-button drop should forward to game and call middle-specific drop."""
        manager = MouseEventManager(game=mouse_scene)
        proxy = manager.proxies[0]

        event = MouseButtonEvent(pygame.MOUSEBUTTONUP, pos=(10, 10), button=MOUSE_BUTTON_WHEEL)
        trigger = MouseButtonEvent(pygame.MOUSEBUTTONDOWN, pos=(5, 5), button=MOUSE_BUTTON_WHEEL)
        proxy.on_mouse_drop_event(event, trigger)

        assert mouse_scene.handler_calls == [
            ('on_mouse_drop_event', (event, trigger)),
            ('on_middle_mouse_drop_event', (event, trigger)),
        ]

    def test_drop_event_right_button_forwards_to_game(self, mouse_scene):
        """Right-button drop should forward to game and call right-specific drop."""
        manager = MouseEventManager(game=mouse_scene)
        proxy = manager.proxies[0]

        event = MouseButtonEvent(pygame.MOUSEBUTTONUP, pos=(10, 10), button=MOUSE_BUTTON_RIGHT)
        trigger = MouseButtonEvent(pygame.MOUSEBUTTONDOWN, pos=(5, 5), button=MOUSE_BUTTON_RIGHT)
        proxy.on_mouse_drop_event(event, trigger)

        assert mouse_scene.handler_calls == [
            ('on_mouse_drop_event', (event, trigger)),
            ('on_right_mouse_drop_event', (event, trigger)),
        ]

    def test_drop_event_scroll_up_button_is_noop(self, mouse_scene):
        """Scroll-up button drop should still forward generic drop but not crash."""
        manager = MouseEventManager(game=mouse_scene)
        proxy = manager.proxies[0]

        event = MouseButtonEvent(pygame.MOUSEBUTTONUP, pos=(10, 10), button=MOUSE_WHEEL_SCROLL_UP)
        trigger = MouseButtonEvent(pygame.MOUSEBUTTONDOWN, pos=(5, 5), button=MOUSE_WHEEL_SCROLL_UP)
        proxy.on_mouse_drop_event(event, trigger)

        assert mouse_scene.handler_calls == [('on_mouse_drop_event', (event, trigger))]

    def test_drop_event_scroll_down_button_is_noop(self, mouse_scene):
        """Scroll-down button drop should still forward generic drop but not crash."""
        manager = MouseEventManager(game=mouse_scene)
        proxy = manager.proxies[0]

        event = MouseButtonEvent(pygame.MOUSEBUTTONUP, pos=(10, 10), button=MOUSE_WHEEL_SCROLL_DOWN)
        trigger = MouseButtonEvent(
            pygame.MOUSEBUTTONDOWN, pos=(5, 5), button=MOUSE_WHEEL_SCROLL_DOWN
        )
        proxy.on_mouse_drop_event(event, trigger)

        assert mouse_scene.handler_calls == [('on_mouse_drop_event', (event, trigger))]

    def test_left_drop_reaches_a_plain_scenes_left_drop_handler(self):
        """A left-button drop given to the proxy reaches Scene.on_left_mouse_drop_event."""

        class LeftDropScene(Scene):
            def __init__(self):
                super().__init__(options=dict(STRICT_EVENT_OPTIONS))
                self.left_drops = []

            def on_mouse_drop_event(self, event, trigger):
                """Accept the generic drop."""

            def on_left_mouse_drop_event(self, event, trigger):
                self.left_drops.append((event, trigger))

        scene = LeftDropScene()
        proxy = MouseEventManager(game=scene).proxies[0]
        event = MouseButtonEvent(pygame.MOUSEBUTTONUP, pos=(10, 10), button=MOUSE_BUTTON_LEFT)
        trigger = MouseButtonEvent(pygame.MOUSEBUTTONDOWN, pos=(5, 5), button=MOUSE_BUTTON_LEFT)

        proxy.on_mouse_drop_event(event, trigger)

        assert scene.left_drops == [(event, trigger)]

    @pytest.mark.parametrize(
        ('button', 'drop_handler_name'),
        [
            (MOUSE_BUTTON_LEFT, 'on_left_mouse_drop_event'),
            (MOUSE_BUTTON_WHEEL, 'on_middle_mouse_drop_event'),
            (MOUSE_BUTTON_RIGHT, 'on_right_mouse_drop_event'),
        ],
    )
    def test_releasing_a_dragged_button_reaches_its_drop_handler(
        self, mouse_scene, button, drop_handler_name
    ):
        """A press, a drag and the release give the drop and that button's drop (BUGS.md #199).

        The release used to call only the game's generic on_mouse_drop_event, so the
        button-specific drop handlers were never called.
        """
        manager = MouseEventManager(game=mouse_scene)
        manager.on_mouse_button_down_event(
            MouseButtonEvent(pygame.MOUSEBUTTONDOWN, pos=(5, 5), button=button)
        )
        manager.on_mouse_motion_event(
            MouseMotionEvent(pygame.MOUSEMOTION, pos=(6, 6), rel=(1, 1), buttons=(1, 1, 1))
        )
        release = MouseButtonEvent(pygame.MOUSEBUTTONUP, pos=(6, 6), button=button)

        manager.on_mouse_button_up_event(release)

        assert mouse_scene.arguments_of('on_mouse_drop_event') == [(release, release)]
        assert mouse_scene.arguments_of(drop_handler_name) == [(release, release)]


# ---------------------------------------------------------------------------
# MouseEventProxy drag event tests (from test_mouse_events_coverage.py)
# ---------------------------------------------------------------------------


class TestMouseEventProxyDragEvent:
    """Test MouseEventProxy.on_mouse_drag_event button routing."""

    def test_drag_event_left_button(self, mouse_scene):
        """Left-button drag should forward to game and call left-specific drag."""
        manager = MouseEventManager(game=mouse_scene)
        proxy = manager.proxies[0]

        event = MouseMotionEvent(pygame.MOUSEMOTION, pos=(10, 10), rel=(1, 1))
        trigger = MouseButtonEvent(pygame.MOUSEBUTTONDOWN, pos=(5, 5), button=MOUSE_BUTTON_LEFT)
        proxy.on_mouse_drag_event(event, trigger)

        assert mouse_scene.handler_calls == [
            ('on_mouse_drag_event', (event, trigger)),
            ('on_left_mouse_drag_event', (event, trigger)),
        ]

    def test_drag_event_middle_button(self, mouse_scene):
        """Middle-button drag should forward to middle-specific drag."""
        manager = MouseEventManager(game=mouse_scene)
        proxy = manager.proxies[0]

        event = MouseMotionEvent(pygame.MOUSEMOTION, pos=(10, 10), rel=(1, 1))
        trigger = MouseButtonEvent(pygame.MOUSEBUTTONDOWN, pos=(5, 5), button=MOUSE_BUTTON_WHEEL)
        proxy.on_mouse_drag_event(event, trigger)

        assert mouse_scene.handler_calls == [
            ('on_mouse_drag_event', (event, trigger)),
            ('on_middle_mouse_drag_event', (event, trigger)),
        ]

    def test_drag_event_right_button(self, mouse_scene):
        """Right-button drag should forward to right-specific drag."""
        manager = MouseEventManager(game=mouse_scene)
        proxy = manager.proxies[0]

        event = MouseMotionEvent(pygame.MOUSEMOTION, pos=(10, 10), rel=(1, 1))
        trigger = MouseButtonEvent(pygame.MOUSEBUTTONDOWN, pos=(5, 5), button=MOUSE_BUTTON_RIGHT)
        proxy.on_mouse_drag_event(event, trigger)

        assert mouse_scene.handler_calls == [
            ('on_mouse_drag_event', (event, trigger)),
            ('on_right_mouse_drag_event', (event, trigger)),
        ]

    def test_drag_event_scroll_up_is_noop(self, mouse_scene):
        """Scroll-up button drag should still forward generic drag."""
        manager = MouseEventManager(game=mouse_scene)
        proxy = manager.proxies[0]

        event = MouseMotionEvent(pygame.MOUSEMOTION, pos=(10, 10), rel=(1, 1))
        trigger = MouseButtonEvent(pygame.MOUSEBUTTONDOWN, pos=(5, 5), button=MOUSE_WHEEL_SCROLL_UP)
        proxy.on_mouse_drag_event(event, trigger)

        assert mouse_scene.handler_calls == [('on_mouse_drag_event', (event, trigger))]

    def test_drag_event_scroll_down_is_noop(self, mouse_scene):
        """Scroll-down button drag should still forward generic drag."""
        manager = MouseEventManager(game=mouse_scene)
        proxy = manager.proxies[0]

        event = MouseMotionEvent(pygame.MOUSEMOTION, pos=(10, 10), rel=(1, 1))
        trigger = MouseButtonEvent(
            pygame.MOUSEBUTTONDOWN, pos=(5, 5), button=MOUSE_WHEEL_SCROLL_DOWN
        )
        proxy.on_mouse_drag_event(event, trigger)

        assert mouse_scene.handler_calls == [('on_mouse_drag_event', (event, trigger))]

    @pytest.mark.parametrize(
        ('button', 'scene_handler_name'),
        [
            (MOUSE_BUTTON_WHEEL, 'on_middle_mouse_drag_event'),
            (MOUSE_BUTTON_RIGHT, 'on_right_mouse_drag_event'),
        ],
    )
    def test_middle_and_right_drags_reach_a_plain_scenes_drag_handler(
        self, button, scene_handler_name
    ):
        """Pressing a button and moving the mouse reaches the scene's handler for that drag."""

        class DragScene(Scene):
            def __init__(self):
                super().__init__(options=dict(STRICT_EVENT_OPTIONS))
                self.drags = []

            def on_mouse_button_down_event(self, event):
                """Accept the generic button down."""

            def on_middle_mouse_button_down_event(self, event):
                """Accept the middle button down."""

            def on_right_mouse_button_down_event(self, event):
                """Accept the right button down."""

            def on_mouse_motion_event(self, event):
                """Accept the motion."""

            def on_mouse_drag_event(self, event, trigger):
                """Accept the generic drag."""

            def on_middle_mouse_drag_event(self, event, trigger):
                self.drags.append(('on_middle_mouse_drag_event', event))

            def on_right_mouse_drag_event(self, event, trigger):
                self.drags.append(('on_right_mouse_drag_event', event))

        scene = DragScene()
        manager = MouseEventManager(game=scene)
        motion = MouseMotionEvent(pygame.MOUSEMOTION, pos=(6, 6), rel=(1, 1), buttons=(0, 1, 1))

        manager.on_mouse_button_down_event(
            MouseButtonEvent(pygame.MOUSEBUTTONDOWN, pos=(5, 5), button=button)
        )
        manager.on_mouse_motion_event(motion)

        assert scene.drags == [(scene_handler_name, motion)]


# ---------------------------------------------------------------------------
# MouseEventProxy motion with collision tests (from test_mouse_events_coverage.py)
# ---------------------------------------------------------------------------


class TestMouseEventProxyMotionWithCollision:
    """Test MouseEventProxy.on_mouse_motion_event with sprite collision."""

    def test_motion_with_collided_sprite_forwards_to_sprite(self, mouse_scene):
        """When a sprite collides, motion event should be forwarded to the sprite."""
        sprite_under_mouse = RecordingSprite(rect=pygame.Rect(90, 90, 20, 20))
        sprite_elsewhere = RecordingSprite(rect=pygame.Rect(300, 300, 20, 20))
        mouse_scene.all_sprites.add(sprite_under_mouse, sprite_elsewhere)

        manager = MouseEventManager(game=mouse_scene)

        motion_event = MouseMotionEvent(
            pygame.MOUSEMOTION,
            pos=(100, 100),
            rel=(10, 10),
            buttons=(0, 0, 0),
        )
        manager.on_mouse_motion_event(motion_event)

        assert mouse_scene.handler_calls == [('on_mouse_motion_event', (motion_event,))]
        # Entered, it is focused first (BUGS.md #199)
        assert sprite_under_mouse.received == [
            ('focus', motion_event, sprite_under_mouse),
            ('motion', motion_event),
        ]
        assert sprite_elsewhere.received == []

    def test_motion_forwards_only_to_the_topmost_collided_sprite(self, mouse_scene):
        """Of overlapping sprites under the mouse, only the last in the group gets the motion."""
        lower_sprite = RecordingSprite(rect=pygame.Rect(90, 90, 20, 20))
        upper_sprite = RecordingSprite(rect=pygame.Rect(95, 95, 20, 20))
        mouse_scene.all_sprites.add(lower_sprite, upper_sprite)

        manager = MouseEventManager(game=mouse_scene)
        motion_event = MouseMotionEvent(
            pygame.MOUSEMOTION, pos=(100, 100), rel=(1, 1), buttons=(0, 0, 0)
        )
        manager.on_mouse_motion_event(motion_event)

        assert upper_sprite.received == [
            ('focus', motion_event, upper_sprite),
            ('motion', motion_event),
        ]
        assert lower_sprite.received == []

    def test_moving_onto_a_sprite_focuses_it_and_moving_off_unfocuses_it(self, mouse_scene):
        """The sprite under the mouse gets focus, and loses it when the mouse leaves (#199).

        The proxy's focus and unfocus handlers were never called by anything.
        """
        sprite = RecordingSprite(rect=pygame.Rect(90, 90, 20, 20))
        mouse_scene.all_sprites.add(sprite)
        manager = MouseEventManager(game=mouse_scene)
        onto_sprite = MouseMotionEvent(pygame.MOUSEMOTION, pos=(100, 100), rel=(1, 1))
        within_sprite = MouseMotionEvent(pygame.MOUSEMOTION, pos=(101, 100), rel=(1, 0))
        off_sprite = MouseMotionEvent(pygame.MOUSEMOTION, pos=(300, 300), rel=(199, 200))

        manager.on_mouse_motion_event(onto_sprite)
        manager.on_mouse_motion_event(within_sprite)
        manager.on_mouse_motion_event(off_sprite)

        assert sprite.received == [
            ('focus', onto_sprite, sprite),
            ('motion', onto_sprite),
            ('motion', within_sprite),
            ('unfocus', off_sprite),
        ]
        assert manager.proxies[0].current_focus is None
        assert manager.proxies[0].previous_focus is sprite

    def test_moving_from_one_sprite_to_another_moves_the_focus(self, mouse_scene):
        """The sprite left is unfocused before the sprite entered is focused."""
        first_sprite = RecordingSprite(rect=pygame.Rect(0, 0, 20, 20))
        second_sprite = RecordingSprite(rect=pygame.Rect(20, 0, 20, 20))
        mouse_scene.all_sprites.add(first_sprite, second_sprite)
        manager = MouseEventManager(game=mouse_scene)
        onto_first = MouseMotionEvent(pygame.MOUSEMOTION, pos=(10, 10), rel=(1, 1))
        onto_second = MouseMotionEvent(pygame.MOUSEMOTION, pos=(30, 10), rel=(20, 0))

        manager.on_mouse_motion_event(onto_first)
        manager.on_mouse_motion_event(onto_second)

        assert first_sprite.received == [
            ('focus', onto_first, first_sprite),
            ('motion', onto_first),
            ('unfocus', onto_second),
        ]
        assert second_sprite.received == [
            ('focus', onto_second, second_sprite),
            ('motion', onto_second),
        ]

    def test_a_drag_handler_that_presses_another_button_does_not_break_the_drag(self):
        """The drag loop survives a handler changing the mouse state while it runs.

        The proxy calls the drag handlers while walking its mouse state; a handler that leads
        to another button press (a new entry) used to raise 'dictionary changed size during
        iteration'. The drag still reaches the scene once for the button that was held.
        """

        class PressingDragScene(Scene):
            def __init__(self):
                super().__init__(options=dict(STRICT_EVENT_OPTIONS))
                self.mouse_proxy = None
                self.drags = []

            def on_mouse_button_down_event(self, event):
                """Accept the generic button down."""

            def on_left_mouse_button_down_event(self, event):
                """Accept the left button down."""

            def on_right_mouse_button_down_event(self, event):
                """Accept the right button down."""

            def on_mouse_motion_event(self, event):
                """Accept the motion."""

            def on_mouse_drag_event(self, event, trigger):
                self.drags.append(trigger.button)
                if len(self.drags) == 1:
                    assert self.mouse_proxy is not None
                    self.mouse_proxy.on_mouse_button_down_event(
                        MouseButtonEvent(pygame.MOUSEBUTTONDOWN, pos=(6, 6), button=3)
                    )

            def on_left_mouse_drag_event(self, event, trigger):
                """Accept the left drag."""

        scene = PressingDragScene()
        manager = MouseEventManager(game=scene)
        scene.mouse_proxy = manager.proxies[0]
        manager.on_mouse_button_down_event(
            MouseButtonEvent(pygame.MOUSEBUTTONDOWN, pos=(5, 5), button=1)
        )

        manager.on_mouse_motion_event(
            MouseMotionEvent(pygame.MOUSEMOTION, pos=(6, 6), rel=(1, 1), buttons=(1, 0, 0))
        )

        assert scene.drags == [1]

    def test_the_pointer_over_an_animated_sprite_gives_it_the_focus(self, mouse_scene):
        """An AnimatedSprite carries the mouse protocol: pointed at, it takes the focus.

        It once had no mouse handlers, so the pointer over one ended the game (a game's
        kid, 2026-11-15: ``'Kid' object has no attribute 'on_mouse_focus_event'``).
        """
        sprite = AnimatedSprite(groups=mouse_scene.all_sprites)
        sprite.image = pygame.Surface((20, 20))
        sprite.rect = pygame.Rect(90, 90, 20, 20)
        manager = MouseEventManager(game=mouse_scene)

        manager.on_mouse_motion_event(
            MouseMotionEvent(pygame.MOUSEMOTION, pos=(100, 100), rel=(1, 1), buttons=(0, 0, 0))
        )
        manager.on_mouse_motion_event(
            MouseMotionEvent(pygame.MOUSEMOTION, pos=(300, 300), rel=(1, 1), buttons=(0, 0, 0))
        )

        assert manager.proxies[0].previous_focus is sprite

    def test_a_sprite_without_mouse_handlers_under_the_pointer_is_left_alone(self, mouse_scene):
        """A plain pygame sprite in a scene (a replay's ghost is one) gets no call and no focus.

        bugs/2026-12-16-a-mouse-release-over-a-replays-ghost-crashes.md.
        """
        sprite = pygame.sprite.DirtySprite(mouse_scene.all_sprites)
        sprite.image = pygame.Surface((20, 20))
        sprite.rect = pygame.Rect(90, 90, 20, 20)
        manager = MouseEventManager(game=mouse_scene)

        manager.on_mouse_motion_event(
            MouseMotionEvent(pygame.MOUSEMOTION, pos=(100, 100), rel=(1, 1), buttons=(0, 0, 0))
        )
        assert manager.proxies[0].current_focus is None
        manager.on_mouse_motion_event(
            MouseMotionEvent(pygame.MOUSEMOTION, pos=(300, 300), rel=(1, 1), buttons=(0, 0, 0))
        )

        assert manager.proxies[0].current_focus is None

    def test_a_sprite_without_mouse_handlers_leaves_the_focus_to_the_one_below(self, mouse_scene):
        """A ghost moving over a widget takes neither the focus nor the motion from it."""
        widget = RecordingSprite(rect=pygame.Rect(90, 90, 20, 20))
        mouse_scene.all_sprites.add(widget)
        manager = MouseEventManager(game=mouse_scene)
        motion = MouseMotionEvent(pygame.MOUSEMOTION, pos=(100, 100), rel=(1, 1), buttons=(0, 0, 0))
        manager.on_mouse_motion_event(motion)
        calls_before = len(widget.received)

        cover = pygame.sprite.DirtySprite()
        cover.image = pygame.Surface((20, 20))
        cover.rect = pygame.Rect(90, 90, 20, 20)
        mouse_scene.all_sprites.add(cover, layer=1)
        manager.on_mouse_motion_event(motion)

        assert manager.proxies[0].current_focus is widget
        assert widget.received[calls_before:] == [('motion', motion)]

    def test_a_sprite_with_only_some_mouse_handlers_is_not_called_for_the_rest(self, mouse_scene):
        """It takes the press it handles, and the focus without a handler for it."""

        class PressOnlySprite(pygame.sprite.DirtySprite):
            """Handles the left press, and nothing else."""

            def on_left_mouse_button_down_event(self, event):
                """Take the press."""

        sprite = PressOnlySprite(mouse_scene.all_sprites)
        sprite.image = pygame.Surface((20, 20))
        sprite.rect = pygame.Rect(90, 90, 20, 20)
        manager = MouseEventManager(game=mouse_scene)

        manager.on_mouse_motion_event(
            MouseMotionEvent(pygame.MOUSEMOTION, pos=(100, 100), rel=(1, 1), buttons=(0, 0, 0))
        )

        assert manager.proxies[0].current_focus is sprite


# ---------------------------------------------------------------------------
# MouseEventProxy button up scroll wheel tests (from test_mouse_events_coverage.py)
# ---------------------------------------------------------------------------


class TestMouseEventProxyButtonUpScrollWheel:
    """Test scroll-wheel pass-through on button up events."""

    def test_button_up_scroll_up_passes(self, mouse_scene):
        """Button up with scroll-up button should pass without error."""
        manager = MouseEventManager(game=mouse_scene)

        event = MouseButtonEvent(pygame.MOUSEBUTTONUP, pos=(0, 0), button=MOUSE_WHEEL_SCROLL_UP)
        manager.on_mouse_button_up_event(event)

        assert mouse_scene.handler_calls == [('on_mouse_button_up_event', (event,))]

    def test_button_up_scroll_down_passes(self, mouse_scene):
        """Button up with scroll-down button should pass without error."""
        manager = MouseEventManager(game=mouse_scene)

        event = MouseButtonEvent(pygame.MOUSEBUTTONUP, pos=(0, 0), button=MOUSE_WHEEL_SCROLL_DOWN)
        manager.on_mouse_button_up_event(event)

        assert mouse_scene.handler_calls == [('on_mouse_button_up_event', (event,))]


# ---------------------------------------------------------------------------
# MouseEventProxy RuntimeError handling tests (from test_mouse_events_coverage.py)
# ---------------------------------------------------------------------------


class RaisingKeysDict(UserDict):
    """Dict subclass that raises RuntimeError on its first keys() call."""

    def __init__(self, *args, **kwargs):
        """Create the dict, armed to raise on the first keys() call."""
        super().__init__(*args, **kwargs)
        self._raise_on_keys = True

    def keys(self):
        """Raise RuntimeError the first time, then return the keys.

        Returns:
            KeysView: The keys.

        Raises:
            RuntimeError: On the first call.

        """
        if self._raise_on_keys:
            self._raise_on_keys = False
            msg = 'dictionary changed size during iteration'
            raise RuntimeError(msg)
        return super().keys()


class TestMouseEventProxyButtonDownRuntimeError:
    """Test RuntimeError handling during on_mouse_button_down_event."""

    def test_button_down_runtime_error_in_state_keys(self, mouse_scene):
        """RuntimeError when listing mouse_state keys should be caught."""
        manager = MouseEventManager(game=mouse_scene)
        proxy = manager.proxies[0]
        proxy.mouse_state = RaisingKeysDict()

        event = MouseButtonEvent(pygame.MOUSEBUTTONDOWN, pos=(10, 10), button=MOUSE_BUTTON_LEFT)
        # Should not raise
        proxy.on_mouse_button_down_event(event)

        assert mouse_scene.handler_calls == [
            ('on_mouse_button_down_event', (event,)),
            ('on_left_mouse_button_down_event', (event,)),
        ]
        assert proxy.mouse_state[MOUSE_BUTTON_LEFT] is event


class TestMouseEventProxyLeftButtonDownRuntimeError:
    """Test RuntimeError handling during on_left_mouse_button_down_event."""

    def test_left_button_down_runtime_error_in_state_keys(self, mouse_scene):
        """RuntimeError when listing mouse_state keys should be caught."""
        manager = MouseEventManager(game=mouse_scene)
        proxy = manager.proxies[0]
        proxy.mouse_state = RaisingKeysDict()

        event = MouseButtonEvent(pygame.MOUSEBUTTONDOWN, pos=(10, 10), button=MOUSE_BUTTON_LEFT)
        # Should not raise
        proxy.on_left_mouse_button_down_event(event)

        assert mouse_scene.handler_calls == [('on_left_mouse_button_down_event', (event,))]


# ---------------------------------------------------------------------------
# MouseEventProxy button handler tests (from test_mouse_events_coverage.py)
# ---------------------------------------------------------------------------


class TestMouseEventProxyMiddleButtonHandlers:
    """Test middle button up and down handlers."""

    def test_middle_mouse_button_up_forwards_to_game(self, mouse_scene):
        """Middle button up should forward to game."""
        proxy = MouseEventManager(game=mouse_scene).proxies[0]

        event = MouseButtonEvent(pygame.MOUSEBUTTONUP, pos=(10, 10), button=MOUSE_BUTTON_WHEEL)
        proxy.on_middle_mouse_button_up_event(event)

        assert mouse_scene.handler_calls == [('on_middle_mouse_button_up_event', (event,))]

    def test_middle_mouse_button_down_forwards_to_game(self, mouse_scene):
        """Middle button down should forward to game."""
        proxy = MouseEventManager(game=mouse_scene).proxies[0]

        event = MouseButtonEvent(pygame.MOUSEBUTTONDOWN, pos=(10, 10), button=MOUSE_BUTTON_WHEEL)
        proxy.on_middle_mouse_button_down_event(event)

        assert mouse_scene.handler_calls == [('on_middle_mouse_button_down_event', (event,))]


class TestMouseEventProxyRightButtonHandlers:
    """Test right button up and down handlers."""

    def test_right_mouse_button_up_forwards_to_game(self, mouse_scene):
        """Right button up should forward to game."""
        proxy = MouseEventManager(game=mouse_scene).proxies[0]

        event = MouseButtonEvent(pygame.MOUSEBUTTONUP, pos=(10, 10), button=MOUSE_BUTTON_RIGHT)
        proxy.on_right_mouse_button_up_event(event)

        assert mouse_scene.handler_calls == [('on_right_mouse_button_up_event', (event,))]

    def test_right_mouse_button_down_forwards_to_game(self, mouse_scene):
        """Right button down should forward to game."""
        proxy = MouseEventManager(game=mouse_scene).proxies[0]

        event = MouseButtonEvent(pygame.MOUSEBUTTONDOWN, pos=(10, 10), button=MOUSE_BUTTON_RIGHT)
        proxy.on_right_mouse_button_down_event(event)

        assert mouse_scene.handler_calls == [('on_right_mouse_button_down_event', (event,))]


# ---------------------------------------------------------------------------
# MouseEventProxy delegation tests (from test_mouse_events_manager_coverage.py)
# ---------------------------------------------------------------------------


class TestMouseEventProxyDelegation:
    """Test MouseEventProxy event delegation."""

    def test_proxy_init(self, mouse_scene):
        proxy = MouseEventManager.MouseEventProxy(game=mouse_scene)
        assert proxy.game is mouse_scene
        assert proxy.proxies == [mouse_scene, pygame.mouse]
        assert proxy.mouse_dragging is False
        assert proxy.mouse_dropping is False
        assert proxy.current_focus is None
        assert proxy.previous_focus is None

    def test_on_mouse_button_down_left(self, mouse_scene):
        proxy = MouseEventManager.MouseEventProxy(game=mouse_scene)
        event = MouseButtonEvent(
            pygame.MOUSEBUTTONDOWN,
            button=MOUSE_BUTTON_LEFT,
            pos=(100, 200),
        )
        proxy.on_mouse_button_down_event(event)
        assert mouse_scene.called_handler_names() == [
            'on_mouse_button_down_event',
            'on_left_mouse_button_down_event',
        ]

    def test_on_mouse_button_down_right(self, mouse_scene):
        proxy = MouseEventManager.MouseEventProxy(game=mouse_scene)
        event = MouseButtonEvent(
            pygame.MOUSEBUTTONDOWN,
            button=MOUSE_BUTTON_RIGHT,
            pos=(100, 200),
        )
        proxy.on_mouse_button_down_event(event)
        assert mouse_scene.called_handler_names() == [
            'on_mouse_button_down_event',
            'on_right_mouse_button_down_event',
        ]

    def test_on_mouse_button_down_middle(self, mouse_scene):
        proxy = MouseEventManager.MouseEventProxy(game=mouse_scene)
        event = MouseButtonEvent(
            pygame.MOUSEBUTTONDOWN,
            button=MOUSE_BUTTON_WHEEL,
            pos=(100, 200),
        )
        proxy.on_mouse_button_down_event(event)
        assert mouse_scene.called_handler_names() == [
            'on_mouse_button_down_event',
            'on_middle_mouse_button_down_event',
        ]

    def test_on_mouse_button_down_scroll_up(self, mouse_scene):
        proxy = MouseEventManager.MouseEventProxy(game=mouse_scene)
        event = MouseButtonEvent(
            pygame.MOUSEBUTTONDOWN,
            button=MOUSE_WHEEL_SCROLL_UP,
            pos=(100, 200),
        )
        proxy.on_mouse_button_down_event(event)
        # Button 4 is the wheel turned up (BUGS.md #199: it reached the scroll down handler)
        assert mouse_scene.called_handler_names() == [
            'on_mouse_button_down_event',
            'on_mouse_scroll_up_event',
        ]

    def test_on_mouse_button_down_scroll_down(self, mouse_scene):
        proxy = MouseEventManager.MouseEventProxy(game=mouse_scene)
        event = MouseButtonEvent(
            pygame.MOUSEBUTTONDOWN,
            button=MOUSE_WHEEL_SCROLL_DOWN,
            pos=(100, 200),
        )
        proxy.on_mouse_button_down_event(event)
        # Button 5 is the wheel turned down
        assert mouse_scene.called_handler_names() == [
            'on_mouse_button_down_event',
            'on_mouse_scroll_down_event',
        ]

    def test_on_mouse_button_up_left(self, mouse_scene):
        proxy = MouseEventManager.MouseEventProxy(game=mouse_scene)
        event = MouseButtonEvent(
            pygame.MOUSEBUTTONUP,
            button=MOUSE_BUTTON_LEFT,
            pos=(100, 200),
        )
        proxy.on_mouse_button_up_event(event)
        assert mouse_scene.called_handler_names() == [
            'on_left_mouse_button_up_event',
            'on_mouse_button_up_event',
        ]

    def test_on_mouse_button_up_right(self, mouse_scene):
        proxy = MouseEventManager.MouseEventProxy(game=mouse_scene)
        event = MouseButtonEvent(
            pygame.MOUSEBUTTONUP,
            button=MOUSE_BUTTON_RIGHT,
            pos=(100, 200),
        )
        proxy.on_mouse_button_up_event(event)
        assert mouse_scene.called_handler_names() == [
            'on_right_mouse_button_up_event',
            'on_mouse_button_up_event',
        ]

    def test_on_mouse_button_up_middle(self, mouse_scene):
        proxy = MouseEventManager.MouseEventProxy(game=mouse_scene)
        event = MouseButtonEvent(
            pygame.MOUSEBUTTONUP,
            button=MOUSE_BUTTON_WHEEL,
            pos=(100, 200),
        )
        proxy.on_mouse_button_up_event(event)
        assert mouse_scene.called_handler_names() == [
            'on_middle_mouse_button_up_event',
            'on_mouse_button_up_event',
        ]

    def test_on_mouse_button_up_triggers_drop_if_dragging(self, mouse_scene):
        proxy = MouseEventManager.MouseEventProxy(game=mouse_scene)
        proxy.mouse_dragging = True
        event = MouseButtonEvent(
            pygame.MOUSEBUTTONUP,
            button=MOUSE_BUTTON_LEFT,
            pos=(100, 200),
        )
        proxy.on_mouse_button_up_event(event)
        # The mouse up is both the drop event and its trigger
        assert mouse_scene.arguments_of('on_mouse_drop_event') == [(event, event)]
        assert proxy.mouse_dragging is False

    def test_on_mouse_wheel_event(self, mouse_scene):
        proxy = MouseEventManager.MouseEventProxy(game=mouse_scene)
        event = MouseWheelEvent(pygame.MOUSEWHEEL, x=0, y=1)
        proxy.on_mouse_wheel_event(event)
        assert mouse_scene.handler_calls == [('on_mouse_wheel_event', (event,))]

    def test_on_mouse_drag_event_left(self, mouse_scene):
        proxy = MouseEventManager.MouseEventProxy(game=mouse_scene)
        motion_event = MouseMotionEvent(
            pygame.MOUSEMOTION,
            pos=(150, 250),
            rel=(5, 5),
            buttons=(1, 0, 0),
        )
        trigger = MouseButtonEvent(pygame.MOUSEBUTTONDOWN, button=MOUSE_BUTTON_LEFT, pos=(100, 200))
        proxy.on_mouse_drag_event(motion_event, trigger)
        assert mouse_scene.called_handler_names() == [
            'on_mouse_drag_event',
            'on_left_mouse_drag_event',
        ]

    def test_on_mouse_drag_event_right(self, mouse_scene):
        proxy = MouseEventManager.MouseEventProxy(game=mouse_scene)
        motion_event = MouseMotionEvent(
            pygame.MOUSEMOTION,
            pos=(150, 250),
            rel=(5, 5),
            buttons=(0, 0, 1),
        )
        trigger = MouseButtonEvent(
            pygame.MOUSEBUTTONDOWN, button=MOUSE_BUTTON_RIGHT, pos=(100, 200)
        )
        proxy.on_mouse_drag_event(motion_event, trigger)
        assert mouse_scene.arguments_of('on_right_mouse_drag_event') == [(motion_event, trigger)]

    def test_on_mouse_drag_event_middle(self, mouse_scene):
        proxy = MouseEventManager.MouseEventProxy(game=mouse_scene)
        motion_event = MouseMotionEvent(
            pygame.MOUSEMOTION,
            pos=(150, 250),
            rel=(5, 5),
            buttons=(0, 1, 0),
        )
        trigger = MouseButtonEvent(
            pygame.MOUSEBUTTONDOWN, button=MOUSE_BUTTON_WHEEL, pos=(100, 200)
        )
        proxy.on_mouse_drag_event(motion_event, trigger)
        assert mouse_scene.arguments_of('on_middle_mouse_drag_event') == [(motion_event, trigger)]

    def test_on_mouse_drop_event_left(self, mouse_scene):
        proxy = MouseEventManager.MouseEventProxy(game=mouse_scene)
        event = MouseButtonEvent(pygame.MOUSEBUTTONUP, button=MOUSE_BUTTON_LEFT, pos=(100, 200))
        trigger = MouseButtonEvent(pygame.MOUSEBUTTONDOWN, button=MOUSE_BUTTON_LEFT, pos=(90, 190))
        proxy.on_mouse_drop_event(event, trigger)
        assert mouse_scene.called_handler_names() == [
            'on_mouse_drop_event',
            'on_left_mouse_drop_event',
        ]
        assert proxy.mouse_dropping is False

    def test_on_mouse_drop_event_right(self, mouse_scene):
        proxy = MouseEventManager.MouseEventProxy(game=mouse_scene)
        event = MouseButtonEvent(pygame.MOUSEBUTTONUP, button=MOUSE_BUTTON_RIGHT, pos=(100, 200))
        trigger = MouseButtonEvent(pygame.MOUSEBUTTONDOWN, button=MOUSE_BUTTON_RIGHT, pos=(90, 190))
        proxy.on_mouse_drop_event(event, trigger)
        assert mouse_scene.arguments_of('on_right_mouse_drop_event') == [(event, trigger)]

    def test_on_mouse_drop_event_middle(self, mouse_scene):
        proxy = MouseEventManager.MouseEventProxy(game=mouse_scene)
        event = MouseButtonEvent(pygame.MOUSEBUTTONUP, button=MOUSE_BUTTON_WHEEL, pos=(100, 200))
        trigger = MouseButtonEvent(pygame.MOUSEBUTTONDOWN, button=MOUSE_BUTTON_WHEEL, pos=(90, 190))
        proxy.on_mouse_drop_event(event, trigger)
        assert mouse_scene.arguments_of('on_middle_mouse_drop_event') == [(event, trigger)]

    def test_on_mouse_focus_event(self, mouse_scene):
        proxy = MouseEventManager.MouseEventProxy(game=mouse_scene)
        event = MouseMotionEvent(pygame.MOUSEMOTION, pos=(100, 200), rel=(1, 1), buttons=(0, 0, 0))
        sprite = RecordingSprite(rect=pygame.Rect(90, 190, 20, 20))
        proxy.on_mouse_focus_event(event, sprite)
        assert proxy.current_focus is sprite
        # The sprite is told it has focus, and is given itself as the current focus
        assert sprite.received == [('focus', event, sprite)]

    def test_on_mouse_unfocus_event(self, mouse_scene):
        proxy = MouseEventManager.MouseEventProxy(game=mouse_scene)
        event = MouseMotionEvent(pygame.MOUSEMOTION, pos=(100, 200), rel=(1, 1), buttons=(0, 0, 0))
        sprite = RecordingSprite(rect=pygame.Rect(90, 190, 20, 20))
        proxy.current_focus = sprite
        proxy.on_mouse_unfocus_event(event, sprite)
        assert proxy.current_focus is None
        assert proxy.previous_focus is sprite
        assert sprite.received == [('unfocus', event)]

    def test_on_mouse_unfocus_event_none(self, mouse_scene):
        proxy = MouseEventManager.MouseEventProxy(game=mouse_scene)
        event = MouseMotionEvent(pygame.MOUSEMOTION, pos=(100, 200), rel=(1, 1), buttons=(0, 0, 0))
        proxy.on_mouse_unfocus_event(event, None)
        assert proxy.previous_focus is None


# ---------------------------------------------------------------------------
# MouseEventManager tests (from test_mouse_events_manager_coverage.py)
# ---------------------------------------------------------------------------


class TestMouseEventManagerInit:
    """Test MouseEventManager initialization."""

    def test_init(self, mouse_scene):
        manager = MouseEventManager(game=mouse_scene)
        assert len(manager.proxies) == 1

    def test_init_allows_mouse_events(self, mouse_scene):
        """MouseEventManager unblocks the mouse events at SDL."""
        pygame.event.set_blocked(pygame.MOUSEMOTION)
        try:
            MouseEventManager(game=mouse_scene)
            assert not pygame.event.get_blocked(pygame.MOUSEMOTION)
        finally:
            pygame.event.set_allowed(pygame.MOUSEMOTION)

    def test_args(self):
        parser = argparse.ArgumentParser()
        result = MouseEventManager.args(parser)
        assert result is parser


# ---------------------------------------------------------------------------
# MouseEventManager routing tests (from test_events_mouse_events.py)
# ---------------------------------------------------------------------------


class TestMouseEventManagerRouting:
    """Test MouseEventManager in isolation."""

    def test_mouse_manager_initialization(self, mouse_scene):
        """Test MouseEventManager initializes correctly."""
        manager = MouseEventManager(game=mouse_scene)

        assert manager.game is mouse_scene
        assert hasattr(manager, 'on_mouse_motion_event')
        assert hasattr(manager, 'on_mouse_button_down_event')

    def test_mouse_manager_events(self, mouse_scene):
        """Test mouse event handling through manager."""
        # Real sprites in the scene's group, none under the mouse
        mouse_scene.all_sprites.add(
            RecordingSprite(rect=pygame.Rect(300, 300, 10, 10)),
            RecordingSprite(rect=pygame.Rect(400, 400, 10, 10)),
            RecordingSprite(rect=pygame.Rect(500, 500, 10, 10)),
        )
        manager = MouseEventManager(game=mouse_scene)

        motion_event = MouseMotionEvent(
            pygame.MOUSEMOTION,
            pos=(100, 100),
            rel=(10, 10),
            buttons=(0, 0, 0),
        )
        manager.on_mouse_motion_event(motion_event)
        assert mouse_scene.arguments_of('on_mouse_motion_event') == [(motion_event,)]

        down_event = MouseButtonEvent(pygame.MOUSEBUTTONDOWN, pos=(100, 100), button=1)
        manager.on_mouse_button_down_event(down_event)
        assert mouse_scene.arguments_of('on_mouse_button_down_event') == [(down_event,)]

        up_event = MouseButtonEvent(pygame.MOUSEBUTTONUP, pos=(100, 100), button=1)
        manager.on_mouse_button_up_event(up_event)
        assert mouse_scene.arguments_of('on_mouse_button_up_event') == [(up_event,)]
        # No motion came while the button was down, so nothing was dragged or dropped
        assert 'on_mouse_drag_event' not in mouse_scene.called_handler_names()
        assert 'on_mouse_drop_event' not in mouse_scene.called_handler_names()

    def test_mouse_down_order_generic_then_specific(self, mouse_scene):
        """Left down should call generic scene handler first, then left-specific."""
        manager = MouseEventManager(game=mouse_scene)

        event = MouseButtonEvent(pygame.MOUSEBUTTONDOWN, pos=(10, 10), button=1)
        manager.on_mouse_button_down_event(event)

        assert mouse_scene.called_handler_names() == [
            'on_mouse_button_down_event',
            'on_left_mouse_button_down_event',
        ]

    def test_mouse_up_order_specific_then_generic(self, mouse_scene):
        """Left up should call left-specific then generic scene handler."""
        manager = MouseEventManager(game=mouse_scene)

        event = MouseButtonEvent(pygame.MOUSEBUTTONUP, pos=(10, 10), button=1)
        manager.on_mouse_button_up_event(event)

        assert mouse_scene.called_handler_names() == [
            'on_left_mouse_button_up_event',
            'on_mouse_button_up_event',
        ]

    def test_right_button_down_routes_to_right_specific(self, mouse_scene):
        """Right button down should hit right-specific, not middle."""
        manager = MouseEventManager(game=mouse_scene)

        event = MouseButtonEvent(pygame.MOUSEBUTTONDOWN, pos=(10, 10), button=3)
        manager.on_mouse_button_down_event(event)

        assert mouse_scene.arguments_of('on_right_mouse_button_down_event') == [(event,)]
        assert mouse_scene.arguments_of('on_middle_mouse_button_down_event') == []

    def test_middle_mouse_down_up_order_generic_then_specific(self, mouse_scene):
        """Middle button down: generic then specific; up: specific then generic."""
        manager = MouseEventManager(game=mouse_scene)
        middle_down = MouseButtonEvent(pygame.MOUSEBUTTONDOWN, pos=(1, 1), button=2)
        middle_up = MouseButtonEvent(pygame.MOUSEBUTTONUP, pos=(1, 1), button=2)
        manager.on_mouse_button_down_event(middle_down)
        manager.on_mouse_button_up_event(middle_up)

        assert mouse_scene.called_handler_names() == [
            'on_mouse_button_down_event',
            'on_middle_mouse_button_down_event',
            'on_middle_mouse_button_up_event',
            'on_mouse_button_up_event',
        ]

    def test_right_mouse_up_order_specific_then_generic(self, mouse_scene):
        """Right button up should be specific then generic."""
        manager = MouseEventManager(game=mouse_scene)
        right_up = MouseButtonEvent(pygame.MOUSEBUTTONUP, pos=(2, 2), button=3)
        manager.on_mouse_button_up_event(right_up)

        assert mouse_scene.called_handler_names() == [
            'on_right_mouse_button_up_event',
            'on_mouse_button_up_event',
        ]

    def test_right_mouse_down_order_generic_then_specific(self, mouse_scene):
        """Right button down should be generic then specific."""
        manager = MouseEventManager(game=mouse_scene)
        right_down = MouseButtonEvent(pygame.MOUSEBUTTONDOWN, pos=(3, 3), button=3)
        manager.on_mouse_button_down_event(right_down)

        assert mouse_scene.called_handler_names() == [
            'on_mouse_button_down_event',
            'on_right_mouse_button_down_event',
        ]

    def test_drag_drop_lifecycle_middle(self, mouse_scene):
        """Middle button drag/drop lifecycle triggers generic drag/drop."""
        manager = MouseEventManager(game=mouse_scene)
        down = MouseButtonEvent(pygame.MOUSEBUTTONDOWN, pos=(5, 5), button=2)
        motion = MouseMotionEvent(pygame.MOUSEMOTION, pos=(6, 6), rel=(1, 1), buttons=(0, 1, 0))
        up = MouseButtonEvent(pygame.MOUSEBUTTONUP, pos=(7, 7), button=2)
        manager.on_mouse_button_down_event(down)
        manager.on_mouse_motion_event(motion)
        manager.on_mouse_button_up_event(up)

        assert mouse_scene.arguments_of('on_middle_mouse_button_down_event') == [(down,)]
        assert mouse_scene.arguments_of('on_middle_mouse_button_up_event') == [(up,)]
        assert mouse_scene.arguments_of('on_mouse_drag_event') == [(motion, down)]
        assert mouse_scene.arguments_of('on_mouse_drop_event') == [(up, up)]

    def test_drag_drop_lifecycle_right(self, mouse_scene):
        """Right button drag/drop lifecycle triggers generic drag/drop."""
        manager = MouseEventManager(game=mouse_scene)
        down = MouseButtonEvent(pygame.MOUSEBUTTONDOWN, pos=(5, 5), button=3)
        motion = MouseMotionEvent(pygame.MOUSEMOTION, pos=(6, 6), rel=(1, 1), buttons=(0, 0, 1))
        up = MouseButtonEvent(pygame.MOUSEBUTTONUP, pos=(7, 7), button=3)
        manager.on_mouse_button_down_event(down)
        manager.on_mouse_motion_event(motion)
        manager.on_mouse_button_up_event(up)

        assert mouse_scene.arguments_of('on_right_mouse_button_down_event') == [(down,)]
        assert mouse_scene.arguments_of('on_right_mouse_button_up_event') == [(up,)]
        assert mouse_scene.arguments_of('on_mouse_drag_event') == [(motion, down)]
        assert mouse_scene.arguments_of('on_mouse_drop_event') == [(up, up)]

    def test_button4_5_scroll_mapping_on_mousedown(self, mouse_scene):
        """Legacy scroll buttons 4/5 should route to scroll up/down handlers."""
        manager = MouseEventManager(game=mouse_scene)
        button_4 = MouseButtonEvent(pygame.MOUSEBUTTONDOWN, pos=(0, 0), button=4)
        button_5 = MouseButtonEvent(pygame.MOUSEBUTTONDOWN, pos=(0, 0), button=5)
        manager.on_mouse_button_down_event(button_4)
        manager.on_mouse_button_down_event(button_5)

        # Button 4 is the wheel turned up, 5 down
        assert mouse_scene.arguments_of('on_mouse_scroll_up_event') == [(button_4,)]
        assert mouse_scene.arguments_of('on_mouse_scroll_down_event') == [(button_5,)]

    def test_focus_enter_unfocus_sequence_updates_state(self, mouse_scene):
        """Entering focus should unfocus old, set current to new, and call handlers."""
        manager = MouseEventManager(game=mouse_scene)
        proxy = manager.proxies[0]

        old_target = RecordingSprite(rect=pygame.Rect(0, 0, 10, 10))
        new_target = RecordingSprite(rect=pygame.Rect(20, 20, 10, 10))

        # Seed current focus
        proxy.current_focus = old_target
        event = MouseMotionEvent(pygame.MOUSEMOTION, pos=(0, 0), rel=(0, 0))

        proxy.on_mouse_focus_event(event, entering_focus=new_target)

        # Old target should get unfocus
        assert old_target.received == [('unfocus', event)]
        # New target should get focus with current_focus passed
        assert new_target.received == [('focus', event, new_target)]
        # State updated
        assert proxy.current_focus is new_target
        assert proxy.previous_focus is old_target

    def test_unfocus_clears_current_and_sets_previous(self, mouse_scene):
        """Unfocus should call target unfocus, clear current, and record previous."""
        manager = MouseEventManager(game=mouse_scene)
        proxy = manager.proxies[0]

        target = RecordingSprite(rect=pygame.Rect(0, 0, 10, 10))
        proxy.current_focus = target
        event = MouseMotionEvent(pygame.MOUSEMOTION, pos=(0, 0), rel=(0, 0))

        proxy.on_mouse_unfocus_event(event, leaving_focus=target)

        assert target.received == [('unfocus', event)]
        assert proxy.current_focus is None
        assert proxy.previous_focus is target

    def test_unfocus_no_target_is_noop(self, mouse_scene):
        """Unfocus with None should not crash or change state significantly."""
        manager = MouseEventManager(game=mouse_scene)
        proxy = manager.proxies[0]

        proxy.current_focus = None
        event = MouseMotionEvent(pygame.MOUSEMOTION, pos=(0, 0), rel=(0, 0))

        # Should not raise
        proxy.on_mouse_unfocus_event(event, leaving_focus=None)

        assert proxy.current_focus is None
        assert mouse_scene.handler_calls == []

    def test_mouse_wheel_event_routes(self, mouse_scene):
        """Wheel events should route to scene.on_mouse_wheel_event."""
        manager = MouseEventManager(game=mouse_scene)

        # pygame.MOUSEWHEEL delivers x,y deltas
        event = MouseWheelEvent(pygame.MOUSEWHEEL, x=0, y=1)
        manager.on_mouse_wheel_event(event)
        assert mouse_scene.handler_calls == [('on_mouse_wheel_event', (event,))]

    def test_drag_drop_lifecycle_left(self, mouse_scene):
        """Down -> motion -> up should trigger drag then drop lifecycle."""
        manager = MouseEventManager(game=mouse_scene)

        down = MouseButtonEvent(pygame.MOUSEBUTTONDOWN, pos=(5, 5), button=1)
        motion = MouseMotionEvent(pygame.MOUSEMOTION, pos=(6, 6), rel=(1, 1), buttons=(1, 0, 0))
        up = MouseButtonEvent(pygame.MOUSEBUTTONUP, pos=(7, 7), button=1)

        manager.on_mouse_button_down_event(down)
        manager.on_mouse_motion_event(motion)
        manager.on_mouse_button_up_event(up)

        assert mouse_scene.handler_calls == [
            ('on_mouse_button_down_event', (down,)),
            ('on_left_mouse_button_down_event', (down,)),
            ('on_mouse_motion_event', (motion,)),
            ('on_mouse_drag_event', (motion, down)),
            ('on_left_mouse_drag_event', (motion, down)),
            ('on_left_mouse_button_up_event', (up,)),
            ('on_mouse_button_up_event', (up,)),
            ('on_mouse_drop_event', (up, up)),
            ('on_left_mouse_drop_event', (up, up)),
        ]


class NotchIgnoringScene(MouseRecordingScene):
    """The recording scene, taking a wheel notch as no click."""

    WHEEL_NOTCHES_ARE_CLICKS = False


def _button_event(event_type, *, button):
    """Make a press or release of a button.

    Returns:
        MouseButtonEvent: The event.

    """
    return MouseButtonEvent(event_type, pos=(5, 5), button=button)


class TestASceneThatTakesNoNotchAsAClick:
    """``Scene.WHEEL_NOTCHES_ARE_CLICKS`` False: buttons 4 and 5 never reach the scene.

    bugs/2026-12-16-a-wheel-notch-counts-as-a-click-in-bitmappy.md
    """

    @pytest.mark.parametrize('button', [MOUSE_WHEEL_SCROLL_UP, MOUSE_WHEEL_SCROLL_DOWN])
    def test_it_gets_neither_the_press_nor_the_release(self, button):
        """Nothing is called, the scroll handlers included; the turn itself still arrives."""
        scene = NotchIgnoringScene()
        manager = MouseEventManager(game=scene)
        turn = MouseWheelEvent(pygame.MOUSEWHEEL, x=0, y=1)

        manager.on_mouse_wheel_event(turn)
        manager.on_mouse_button_down_event(_button_event(pygame.MOUSEBUTTONDOWN, button=button))
        manager.on_mouse_button_up_event(_button_event(pygame.MOUSEBUTTONUP, button=button))

        assert scene.handler_calls == [('on_mouse_wheel_event', (turn,))]

    @pytest.mark.parametrize('button', [1, 2, 3, 6, 7])
    def test_every_other_button_still_reaches_it(self, button):
        """The middle and side buttons are buttons, not the wheel."""
        scene = NotchIgnoringScene()
        manager = MouseEventManager(game=scene)

        manager.on_mouse_button_down_event(_button_event(pygame.MOUSEBUTTONDOWN, button=button))
        manager.on_mouse_button_up_event(_button_event(pygame.MOUSEBUTTONUP, button=button))

        assert 'on_mouse_button_down_event' in scene.called_handler_names()
        assert 'on_mouse_button_up_event' in scene.called_handler_names()

    def test_a_notch_in_a_drag_leaves_it_a_drag(self):
        """The left button's drag goes on, and its drop comes with its own release."""
        scene = NotchIgnoringScene()
        manager = MouseEventManager(game=scene)
        down = _button_event(pygame.MOUSEBUTTONDOWN, button=MOUSE_BUTTON_LEFT)
        motion = MouseMotionEvent(pygame.MOUSEMOTION, pos=(6, 6), rel=(1, 1), buttons=(1, 0, 0))
        up = _button_event(pygame.MOUSEBUTTONUP, button=MOUSE_BUTTON_LEFT)
        manager.on_mouse_button_down_event(down)
        manager.on_mouse_motion_event(motion)
        scene.handler_calls.clear()

        manager.on_mouse_button_down_event(
            _button_event(pygame.MOUSEBUTTONDOWN, button=MOUSE_WHEEL_SCROLL_UP)
        )
        manager.on_mouse_motion_event(motion)
        manager.on_mouse_button_up_event(
            _button_event(pygame.MOUSEBUTTONUP, button=MOUSE_WHEEL_SCROLL_UP)
        )
        manager.on_mouse_button_up_event(up)

        assert scene.handler_calls == [
            ('on_mouse_motion_event', (motion,)),
            ('on_mouse_drag_event', (motion, down)),
            ('on_left_mouse_drag_event', (motion, down)),
            ('on_left_mouse_button_up_event', (up,)),
            ('on_mouse_button_up_event', (up,)),
            ('on_mouse_drop_event', (up, up)),
            ('on_left_mouse_drop_event', (up, up)),
        ]

    def test_a_notch_begun_in_another_scene_leaves_no_drag(self, mocker):
        """The press went to a scene that takes notches; the release comes to one that does not."""
        scene = MouseRecordingScene()
        manager = MouseEventManager(game=scene)
        manager.on_mouse_button_down_event(
            _button_event(pygame.MOUSEBUTTONDOWN, button=MOUSE_WHEEL_SCROLL_UP)
        )
        mocker.patch.object(MouseRecordingScene, 'WHEEL_NOTCHES_ARE_CLICKS', new=False)
        scene.handler_calls.clear()
        motion = MouseMotionEvent(pygame.MOUSEMOTION, pos=(6, 6), rel=(1, 1), buttons=(0, 0, 0))

        manager.on_mouse_button_up_event(
            _button_event(pygame.MOUSEBUTTONUP, button=MOUSE_WHEEL_SCROLL_UP)
        )
        manager.on_mouse_motion_event(motion)

        assert scene.handler_calls == [('on_mouse_motion_event', (motion,))]

    @pytest.mark.parametrize('takes_notches', [True, False])
    def test_a_notch_in_a_click_gives_the_widget_the_clicks_release_once(
        self, mocker, takes_notches
    ):
        """Scene remembers the sprites under the left release; a notch before it changes nothing."""

        class ReleaseSprite(RecordingSprite):
            def on_left_mouse_button_up_event(self, event):
                self.received.append(('left release', event.button))

            def on_mouse_button_up_event(self, event):
                self.received.append(('release', event.button))

        mocker.patch.object(Scene, 'WHEEL_NOTCHES_ARE_CLICKS', new=takes_notches)
        mocker.patch.object(Scene, 'on_mouse_scroll_up_event')
        scene = Scene(options=dict(STRICT_EVENT_OPTIONS))
        sprite = ReleaseSprite(rect=pygame.Rect(0, 0, 10, 10))
        scene.all_sprites.add(sprite)
        manager = MouseEventManager(game=scene)

        manager.on_mouse_button_down_event(
            _button_event(pygame.MOUSEBUTTONDOWN, button=MOUSE_BUTTON_LEFT)
        )
        manager.on_mouse_button_down_event(
            _button_event(pygame.MOUSEBUTTONDOWN, button=MOUSE_WHEEL_SCROLL_UP)
        )
        manager.on_mouse_button_up_event(
            _button_event(pygame.MOUSEBUTTONUP, button=MOUSE_WHEEL_SCROLL_UP)
        )
        manager.on_mouse_button_up_event(
            _button_event(pygame.MOUSEBUTTONUP, button=MOUSE_BUTTON_LEFT)
        )

        of_the_notch = [('release', MOUSE_WHEEL_SCROLL_UP)] if takes_notches else []
        assert sprite.received == [
            *of_the_notch,
            ('left release', MOUSE_BUTTON_LEFT),
            ('release', MOUSE_BUTTON_LEFT),
        ]

    @pytest.mark.parametrize('event_type', [pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP])
    def test_without_a_scene_the_scene_manager_withholds_no_notch(self, mocker, event_type):
        """Neither half: there is no scene to keep one from, nor a sprite to give it to."""
        manager = SceneManager()
        mocker.patch.object(manager, 'active_scene', new=None)

        notch = _button_event(event_type, button=MOUSE_WHEEL_SCROLL_UP)

        assert manager.withholds_wheel_notch(event=notch) is False

    def test_the_scene_manager_answers_for_its_active_scene(self, mocker):
        """The mouse manager's game is the scene manager: without a scene a notch is a click."""
        manager = SceneManager()
        mocker.patch.object(manager, 'active_scene', new=None)
        assert manager.takes_wheel_notches_as_clicks() is True
        manager.active_scene = MouseRecordingScene()
        assert manager.takes_wheel_notches_as_clicks() is True
        manager.active_scene = NotchIgnoringScene()
        assert manager.takes_wheel_notches_as_clicks() is False


class ScrollingSprite(Sprite):
    """A sprite that scrolls, and records the turns it is given."""

    TAKES_MOUSE_WHEEL = True

    def __init__(self, *, groups):
        """Cover (100, 100) to (150, 150), with nothing received yet."""
        super().__init__(x=100, y=100, width=50, height=50, groups=groups)
        self.received = []

    def on_mouse_wheel_event(self, event):
        """Record the turn."""
        self.received.append(event)


class TestTheWheelGoesToTheSpriteThatScrolls:
    """A turn is the topmost shown scrolling sprite's under the pointer, or else the scene's."""

    TURN = MouseWheelEvent(pygame.MOUSEWHEEL, x=0, y=1, flipped=False)

    @pytest.fixture(autouse=True)
    def _pointer_over_the_sprites(self):
        """Put the pointer, as the frame polled it, over every sprite here."""
        self._move_the_pointer((110, 110))

    @staticmethod
    def _move_the_pointer(position):
        set_current_input(
            snapshot=InputSnapshot(
                pressed_scancodes=frozenset(),
                modifiers=0,
                mouse_position=position,
                mouse_buttons=(False, False, False),
                mouse_focused=True,
            )
        )

    def test_the_sprite_gets_the_turn_and_the_scene_does_not(self, mouse_scene):
        sprite = ScrollingSprite(groups=mouse_scene.all_sprites)

        MouseEventManager(game=mouse_scene).on_mouse_wheel_event(self.TURN)

        assert sprite.received == [self.TURN]
        assert mouse_scene.handler_calls == []

    def test_a_pointer_beside_the_sprite_gives_the_scene_the_turn(self, mouse_scene):
        sprite = ScrollingSprite(groups=mouse_scene.all_sprites)
        self._move_the_pointer((99, 110))

        MouseEventManager(game=mouse_scene).on_mouse_wheel_event(self.TURN)

        assert sprite.received == []
        assert mouse_scene.handler_calls == [('on_mouse_wheel_event', (self.TURN,))]

    def test_only_the_topmost_of_two_gets_it_and_a_hidden_one_is_passed_over(self, mouse_scene):
        lower, upper = (ScrollingSprite(groups=mouse_scene.all_sprites) for _ in range(2))
        manager = MouseEventManager(game=mouse_scene)

        manager.on_mouse_wheel_event(self.TURN)
        assert (lower.received, upper.received) == ([], [self.TURN])

        upper.visible = 0
        manager.on_mouse_wheel_event(self.TURN)
        assert (lower.received, upper.received) == ([self.TURN], [self.TURN])

    def test_sprites_that_do_not_scroll_are_looked_through(self, mouse_scene):
        """A game's own pointer sprite over the box, or a plain pygame sprite."""
        sprite = ScrollingSprite(groups=mouse_scene.all_sprites)
        Sprite(x=100, y=100, width=50, height=50, groups=mouse_scene.all_sprites)
        mouse_scene.all_sprites.add(RecordingSprite(rect=pygame.Rect(100, 100, 50, 50)))

        MouseEventManager(game=mouse_scene).on_mouse_wheel_event(self.TURN)

        assert sprite.received == [self.TURN]

    @pytest.mark.parametrize(
        ('button', 'handler_name'),
        [
            pytest.param(MOUSE_WHEEL_SCROLL_UP, 'on_mouse_scroll_up_event', id='up'),
            pytest.param(MOUSE_WHEEL_SCROLL_DOWN, 'on_mouse_scroll_down_event', id='down'),
        ],
    )
    def test_the_same_notch_as_a_button_is_none_of_the_scenes(
        self, mouse_scene, button, handler_name
    ):
        """Neither its press nor its release: the notch is the sprite's, and moves no focus.

        Both halves of a notch go by the frame's pointer, as the turn has no position of its own.
        The press's own position is the other side of the sprite's edge here: one notch must not
        reach the sprite and the scene both, nor neither.
        """
        ScrollingSprite(groups=mouse_scene.all_sprites)
        manager = MouseEventManager(game=mouse_scene)

        manager.on_mouse_button_down_event(
            MouseButtonEvent(pygame.MOUSEBUTTONDOWN, button=button, pos=(99, 110))
        )
        manager.on_mouse_button_up_event(
            MouseButtonEvent(pygame.MOUSEBUTTONUP, button=button, pos=(99, 110))
        )
        assert mouse_scene.called_handler_names() == []

        self._move_the_pointer((99, 110))
        manager.on_mouse_button_down_event(
            MouseButtonEvent(pygame.MOUSEBUTTONDOWN, button=button, pos=(110, 110))
        )
        manager.on_mouse_button_up_event(
            MouseButtonEvent(pygame.MOUSEBUTTONUP, button=button, pos=(110, 110))
        )
        assert mouse_scene.called_handler_names() == [
            'on_mouse_button_down_event',
            handler_name,
            'on_mouse_button_up_event',
        ]

    def test_without_a_scene_there_is_no_sprite(self):
        assert sprite_taking_the_wheel(SceneManager(), position=(110, 110)) is None


class RectReadCountingSprite(Sprite):
    """A sprite that counts every read of its rect (what spritecollide does once per sprite)."""

    def __init__(self, *, x, y, groups):
        """Count from zero, then join the group at x, y."""
        self.rect_reads = 0
        super().__init__(x=x, y=y, width=16, height=16, groups=groups)

    @property
    def rect(self):
        self.rect_reads += 1
        return self._gg_rect

    @rect.setter
    def rect(self, value):
        self._gg_rect = value
        note_rect_replaced()


def _spritecollide_answer(*, group, pos):
    """What the hit test answered before it kept a rect list: the spec the cache must equal."""
    touched = pygame.sprite.spritecollide(sprite=MousePointer(pos=pos), group=group, dokill=False)
    return [sprite for sprite in touched if takes_mouse_events(sprite)]


def _crowded_group(*, count=40):
    group = pygame.sprite.LayeredDirty()
    for index in range(count):
        Sprite(x=index * 8, y=0, width=16, height=16, groups=group)
    return group


class WorldStandIn(Sprite):
    """A world-space sprite at world (300, 0), as the engine's positioning step reads it."""

    COORDINATE_SPACE = CoordinateSpace.WORLD

    def __init__(self, *, x, y, width, height, groups):
        """Place the sprite in the world."""
        super().__init__(x=x, y=y, width=width, height=height, groups=groups)
        self.world_x = 300.0
        self.world_y = 0.0


class PlainMouseSprite(pygame.sprite.DirtySprite):
    """A pygame sprite outside RootSprite that has a mouse handler: no rect-change report."""

    def on_mouse_motion_event(self, event):
        """Take the motion (the handler is what makes the pointer able to be over it)."""


class TestTheHitTestKeepsAPerGroupRectList:
    """sprites_under_pointer reads each rect once per change, not once per mouse event.

    The test gap: the hit test was only checked for what it returned, never for what it cost,
    so a Python loop over every sprite ran for each of the 60 motion events of a frame
    (bugs/2026-12-28-the-mouse-hit-test-looped-over-every-sprite-per-event.md).
    """

    def test_a_batch_of_events_reads_each_rect_at_most_once(self):
        group = pygame.sprite.LayeredDirty()
        sprites = [RectReadCountingSprite(x=index * 8, y=0, groups=group) for index in range(40)]
        for sprite in sprites:
            sprite.rect_reads = 0
        for event_index in range(30):
            sprites_under_pointer(group=group, pos=(event_index * 10, 4))
        assert max(sprite.rect_reads for sprite in sprites) <= 1

    def test_a_replaced_rect_is_seen_by_the_next_event(self):
        group = _crowded_group()
        sprites_under_pointer(group=group, pos=(500, 500))
        target = group.sprites()[0]
        target.rect = pygame.Rect(500, 500, 16, 16)
        assert target in sprites_under_pointer(group=group, pos=(504, 504))
        assert target not in sprites_under_pointer(group=group, pos=(2, 2))

    def test_a_sprite_added_between_events_is_seen(self):
        group = _crowded_group()
        sprites_under_pointer(group=group, pos=(600, 600))
        added = Sprite(x=600, y=600, width=16, height=16, groups=group)
        assert sprites_under_pointer(group=group, pos=(604, 604)) == [added]

    def test_a_sprite_removed_between_events_is_gone(self):
        group = _crowded_group()
        first = group.sprites()[0]
        assert first in sprites_under_pointer(group=group, pos=(2, 2))
        first.kill()
        assert first not in sprites_under_pointer(group=group, pos=(2, 2))

    def test_a_rect_moved_in_place_is_seen(self):
        group = _crowded_group()
        sprites_under_pointer(group=group, pos=(700, 700))
        target = group.sprites()[0]
        target.rect.topleft = (700, 700)
        assert target in sprites_under_pointer(group=group, pos=(704, 704))
        assert target not in sprites_under_pointer(group=group, pos=(2, 2))

    def test_a_world_sprite_the_engine_repositions_is_seen(self):
        group = pygame.sprite.LayeredDirty()
        world_sprite = WorldStandIn(x=0, y=0, width=16, height=16, groups=group)
        sprites_under_pointer(group=group, pos=(4, 4))
        position_world_sprites(sprites=group, camera=Camera2D(320, 240), screen_size=(320, 240))
        assert sprites_under_pointer(group=group, pos=(304, 4)) == [world_sprite]
        assert sprites_under_pointer(group=group, pos=(4, 4)) == []

    def test_a_layer_change_keeps_the_drawing_order(self):
        group = pygame.sprite.LayeredDirty()
        below = Sprite(x=0, y=0, width=16, height=16, groups=group)
        above = Sprite(x=0, y=0, width=16, height=16, groups=group)
        assert sprites_under_pointer(group=group, pos=(4, 4)) == [below, above]
        group.change_layer(below, 5)
        assert sprites_under_pointer(group=group, pos=(4, 4)) == [above, below]

    def test_a_plain_sprite_that_replaces_its_rect_is_seen(self):
        group = pygame.sprite.LayeredDirty()
        Sprite(x=0, y=0, width=16, height=16, groups=group)
        plain = PlainMouseSprite(group)
        plain.rect = pygame.Rect(900, 900, 16, 16)
        assert sprites_under_pointer(group=group, pos=(904, 904)) == [plain]
        plain.rect = pygame.Rect(0, 0, 16, 16)
        assert plain in sprites_under_pointer(group=group, pos=(4, 4))
        assert plain not in sprites_under_pointer(group=group, pos=(904, 904))

    def test_a_float_rect_is_hit_tested_as_spritecollide_does(self):
        group = pygame.sprite.LayeredDirty()
        sprite = Sprite(x=0, y=0, width=16, height=16, groups=group)
        sprite.rect = pygame.FRect(10.5, 10.5, 4.0, 4.0)
        for pos in ((10, 10), (11, 11), (14, 14), (15, 15), (16, 16)):
            assert sprites_under_pointer(group=group, pos=pos) == _spritecollide_answer(
                group=group, pos=pos
            )

    @pytest.mark.parametrize('seed', range(8))
    def test_every_answer_equals_spritecollide_through_random_changes(self, seed):
        generator = random.Random(seed)
        group = pygame.sprite.LayeredDirty()
        for _ in range(30):
            Sprite(
                x=generator.randrange(200),
                y=generator.randrange(200),
                width=24,
                height=24,
                groups=group,
            )
        for _ in range(300):
            action = generator.randrange(6)
            members = group.sprites()
            if action == 0 and members:
                generator.choice(members).rect = pygame.Rect(
                    generator.randrange(200), generator.randrange(200), 24, 24
                )
            elif action == 1 and members:
                generator.choice(members).rect.move_ip(generator.randrange(-9, 9), 3)
            elif action == 2:
                Sprite(
                    x=generator.randrange(200),
                    y=generator.randrange(200),
                    width=24,
                    height=24,
                    groups=group,
                )
            elif action == 3 and members:
                generator.choice(members).kill()
            elif action == 4 and members:
                group.change_layer(generator.choice(members), generator.randrange(4))
            pos = (generator.randrange(220), generator.randrange(220))
            assert sprites_under_pointer(group=group, pos=pos) == _spritecollide_answer(
                group=group, pos=pos
            )

    def test_every_sprite_class_that_replaces_its_rect_says_so(self):
        """The invariant of the class: a rect assignment must reach the cache's version.

        A subclass that overrides the rect property without the report would leave a stale
        list, so every RootSprite subclass found must use one of the two reporting properties.
        """
        reporting = {RootSprite.rect, AnimatedSprite.rect}
        pending: list[type[RootSprite]] = [RootSprite]
        found: list[type[RootSprite]] = []
        while pending:
            sprite_class = pending.pop()
            found.append(sprite_class)
            pending.extend(sprite_class.__subclasses__())
        assert len(found) > 5
        assert all(
            sprite_class.rect in reporting
            for sprite_class in found
            if not sprite_class.__module__.startswith(('tests.', 'src.'))
        )
