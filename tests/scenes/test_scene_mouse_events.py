"""Tests for Scene mouse event handler behaviors.

Focuses on verifying that mouse event handlers deliver each event to the sprites under the
pointer: real sprites in the scene's real sprite group, found by the scene's real collision
check (sprites_at_position), receiving real mouse events.
"""

import pygame
import pytest

from glitchygames import events
from glitchygames.events.base import UnhandledEventError
from glitchygames.events.mouse import MouseEventManager
from glitchygames.scenes import Scene

# Every scene mouse handler that hands the event on to sprites
SPRITE_MOUSE_HANDLERS = (
    'on_mouse_drag_event',
    'on_mouse_drop_event',
    'on_left_mouse_drag_event',
    'on_left_mouse_drop_event',
    'on_middle_mouse_drag_event',
    'on_middle_mouse_drop_event',
    'on_right_mouse_drag_event',
    'on_right_mouse_drop_event',
    'on_left_mouse_button_up_event',
    'on_middle_mouse_button_up_event',
    'on_right_mouse_button_up_event',
    'on_middle_mouse_button_down_event',
    'on_right_mouse_button_down_event',
    'on_left_mouse_button_down_event',
    'on_mouse_button_down_event',
)


class MouseSprite(pygame.sprite.DirtySprite):
    """A real sprite that records every mouse handler call it receives, in order."""

    def __init__(self, *, rect: tuple[int, int, int, int], layer: int = 0):
        """Make a sprite covering rect on the given layer."""
        super().__init__()
        self.image = pygame.Surface(rect[2:])
        self.rect = pygame.Rect(rect)
        self._layer = layer
        # A scene offers the focus to sprites whose focusable is true (Scene._get_focusable_sprites)
        self.focusable = False
        self.received: list[tuple[str, tuple[object, ...]]] = []


def _make_recorder(handler_name: str):
    """Return a MouseSprite method that records calls to handler_name.

    Returns:
        Callable: The method.

    """

    def record(self, *arguments):
        self.received.append((handler_name, arguments))

    record.__name__ = handler_name
    record.__doc__ = f'Record the {handler_name} call.'
    return record


for _handler_name in SPRITE_MOUSE_HANDLERS:
    setattr(MouseSprite, _handler_name, _make_recorder(_handler_name))


class FocusedSprite(pygame.sprite.DirtySprite):
    """A real sprite holding focus, far from every click in these tests."""

    def __init__(self):
        """Make a focused 4x4 sprite in the bottom-right corner."""
        super().__init__()
        self.image = pygame.Surface((4, 4))
        self.rect = pygame.Rect(790, 590, 4, 4)
        self.is_active = True
        self.focus_lost_count = 0

    def on_focus_lost(self):
        """Count the focus loss."""
        self.focus_lost_count += 1


class SpriteWithoutHandlers(pygame.sprite.DirtySprite):
    """A real sprite with no mouse handlers at all."""

    def __init__(self, *, rect: tuple[int, int, int, int]):
        """Make a sprite covering rect."""
        super().__init__()
        self.image = pygame.Surface(rect[2:])
        self.rect = pygame.Rect(rect)


def _mouse_event(pos: tuple[int, int], *, button: int = 1) -> events.MouseButtonEvent:
    """Return a real mouse-button event at pos.

    Returns:
        events.MouseButtonEvent: The event.

    """
    return events.MouseButtonEvent(pygame.MOUSEBUTTONDOWN, pos=pos, button=button)


def _motion_event(pos: tuple[int, int]) -> events.MouseMotionEvent:
    """Return a real mouse motion event at pos, the left button held (a drag's event).

    Returns:
        events.MouseMotionEvent: The event.

    """
    return events.MouseMotionEvent(pygame.MOUSEMOTION, pos=pos, rel=(0, 0), buttons=(1, 0, 0))


def _sprite_around(pos: tuple[int, int], *, layer: int = 0) -> MouseSprite:
    """Return a 20x20 MouseSprite centred on pos.

    Returns:
        MouseSprite: The sprite.

    """
    return MouseSprite(rect=(pos[0] - 10, pos[1] - 10, 20, 20), layer=layer)


def _sprite_elsewhere() -> MouseSprite:
    """Return a MouseSprite in the top-left corner, away from every test position.

    Returns:
        MouseSprite: The sprite.

    """
    return MouseSprite(rect=(0, 0, 10, 10))


class TestOnMouseDragEvent:
    """Test Scene.on_mouse_drag_event() behavior."""

    def test_only_sprites_under_the_pointer_receive_it(self):
        """A sprite under the pointer receives the event and its trigger; one elsewhere not."""
        scene = Scene()
        under_sprite = _sprite_around((50, 50))
        elsewhere_sprite = _sprite_elsewhere()
        scene.all_sprites.add(under_sprite, elsewhere_sprite)
        event = _motion_event((50, 50))
        trigger = _mouse_event((50, 50))

        scene.on_mouse_drag_event(event, trigger)

        assert under_sprite.received == [('on_mouse_drag_event', (event, trigger))]
        assert elsewhere_sprite.received == []

    def test_delegates_to_multiple_collided_sprites(self):
        """Every sprite under the pointer receives the event."""
        scene = Scene()
        first_sprite = _sprite_around((50, 50))
        second_sprite = _sprite_around((50, 50), layer=1)
        scene.all_sprites.add(first_sprite, second_sprite)
        event = _motion_event((50, 50))
        trigger = _mouse_event((50, 50))

        scene.on_mouse_drag_event(event, trigger)

        assert first_sprite.received == [('on_mouse_drag_event', (event, trigger))]
        assert second_sprite.received == [('on_mouse_drag_event', (event, trigger))]

    def test_no_error_with_no_collided_sprites(self):
        """Nothing under the pointer: nobody receives the event, and nothing raises."""
        scene = Scene()
        elsewhere_sprite = _sprite_elsewhere()
        scene.all_sprites.add(elsewhere_sprite)

        scene.on_mouse_drag_event(_motion_event((50, 50)), _mouse_event((50, 50)))

        assert elsewhere_sprite.received == []


class TestOnMouseDropEvent:
    """Test Scene.on_mouse_drop_event() behavior."""

    def test_only_sprites_under_the_pointer_receive_it(self):
        """A sprite under the pointer receives the event and its trigger; one elsewhere not."""
        scene = Scene()
        under_sprite = _sprite_around((100, 200))
        elsewhere_sprite = _sprite_elsewhere()
        scene.all_sprites.add(under_sprite, elsewhere_sprite)
        event = _mouse_event((100, 200))
        trigger = _mouse_event((100, 200))

        scene.on_mouse_drop_event(event, trigger)

        assert under_sprite.received == [('on_mouse_drop_event', (event, trigger))]
        assert elsewhere_sprite.received == []

    def test_delegates_to_multiple_collided_sprites(self):
        """Every sprite under the pointer receives the event."""
        scene = Scene()
        first_sprite = _sprite_around((100, 200))
        second_sprite = _sprite_around((100, 200), layer=1)
        scene.all_sprites.add(first_sprite, second_sprite)
        event = _mouse_event((100, 200))
        trigger = _mouse_event((100, 200))

        scene.on_mouse_drop_event(event, trigger)

        assert first_sprite.received == [('on_mouse_drop_event', (event, trigger))]
        assert second_sprite.received == [('on_mouse_drop_event', (event, trigger))]

    def test_no_error_with_no_collided_sprites(self):
        """Nothing under the pointer: nobody receives the event, and nothing raises."""
        scene = Scene()
        elsewhere_sprite = _sprite_elsewhere()
        scene.all_sprites.add(elsewhere_sprite)

        scene.on_mouse_drop_event(_mouse_event((100, 200)), _mouse_event((100, 200)))

        assert elsewhere_sprite.received == []


class TestOnLeftMouseDragEvent:
    """Test Scene.on_left_mouse_drag_event() behavior."""

    def test_only_sprites_under_the_pointer_receive_it(self):
        """A sprite under the pointer receives the event and its trigger; one elsewhere not."""
        scene = Scene()
        under_sprite = _sprite_around((50, 50))
        elsewhere_sprite = _sprite_elsewhere()
        scene.all_sprites.add(under_sprite, elsewhere_sprite)
        event = _motion_event((50, 50))
        trigger = _mouse_event((50, 50))

        scene.on_left_mouse_drag_event(event, trigger)

        assert under_sprite.received == [('on_left_mouse_drag_event', (event, trigger))]
        assert elsewhere_sprite.received == []

    def test_delegates_to_top_sprite_only(self):
        """Only the top sprite under the pointer (highest layer) receives it."""
        scene = Scene()
        top_sprite = _sprite_around((50, 50), layer=2)
        bottom_sprite = _sprite_around((50, 50), layer=1)
        scene.all_sprites.add(top_sprite, bottom_sprite)
        event = _motion_event((50, 50))
        trigger = _mouse_event((50, 50))

        scene.on_left_mouse_drag_event(event, trigger)

        assert top_sprite.received == [('on_left_mouse_drag_event', (event, trigger))]
        assert bottom_sprite.received == []

    def test_no_error_with_no_collided_sprites(self):
        """Nothing under the pointer: nobody receives the event, and nothing raises."""
        scene = Scene()
        elsewhere_sprite = _sprite_elsewhere()
        scene.all_sprites.add(elsewhere_sprite)

        scene.on_left_mouse_drag_event(_motion_event((50, 50)), _mouse_event((50, 50)))

        assert elsewhere_sprite.received == []


class TestOnLeftMouseDropEvent:
    """Test Scene.on_left_mouse_drop_event() behavior."""

    def test_only_sprites_under_the_pointer_receive_it(self):
        """A sprite under the pointer receives the event and its trigger; one elsewhere not."""
        scene = Scene()
        under_sprite = _sprite_around((150, 250))
        elsewhere_sprite = _sprite_elsewhere()
        scene.all_sprites.add(under_sprite, elsewhere_sprite)
        event = _mouse_event((150, 250))
        trigger = _mouse_event((150, 250))

        scene.on_left_mouse_drop_event(event, trigger)

        assert under_sprite.received == [('on_left_mouse_drop_event', (event, trigger))]
        assert elsewhere_sprite.received == []

    def test_delegates_to_multiple_collided_sprites(self):
        """Every sprite under the pointer receives the event."""
        scene = Scene()
        first_sprite = _sprite_around((150, 250))
        second_sprite = _sprite_around((150, 250), layer=1)
        scene.all_sprites.add(first_sprite, second_sprite)
        event = _mouse_event((150, 250))
        trigger = _mouse_event((150, 250))

        scene.on_left_mouse_drop_event(event, trigger)

        assert first_sprite.received == [('on_left_mouse_drop_event', (event, trigger))]
        assert second_sprite.received == [('on_left_mouse_drop_event', (event, trigger))]

    def test_no_error_with_no_collided_sprites(self):
        """Nothing under the pointer: nobody receives the event, and nothing raises."""
        scene = Scene()
        elsewhere_sprite = _sprite_elsewhere()
        scene.all_sprites.add(elsewhere_sprite)

        scene.on_left_mouse_drop_event(_mouse_event((150, 250)), _mouse_event((150, 250)))

        assert elsewhere_sprite.received == []


class TestOnMiddleMouseDragEvent:
    """Test Scene.on_middle_mouse_drag_event() behavior."""

    def test_only_sprites_under_the_pointer_receive_it(self):
        """A sprite under the pointer receives the event and its trigger; one elsewhere not."""
        scene = Scene()
        under_sprite = _sprite_around((200, 300))
        elsewhere_sprite = _sprite_elsewhere()
        scene.all_sprites.add(under_sprite, elsewhere_sprite)
        event = _motion_event((200, 300))
        trigger = _mouse_event((200, 300))

        scene.on_middle_mouse_drag_event(event, trigger)

        assert under_sprite.received == [('on_middle_mouse_drag_event', (event, trigger))]
        assert elsewhere_sprite.received == []

    def test_delegates_to_multiple_collided_sprites(self):
        """Every sprite under the pointer receives the event."""
        scene = Scene()
        first_sprite = _sprite_around((200, 300))
        second_sprite = _sprite_around((200, 300), layer=1)
        scene.all_sprites.add(first_sprite, second_sprite)
        event = _motion_event((200, 300))
        trigger = _mouse_event((200, 300))

        scene.on_middle_mouse_drag_event(event, trigger)

        assert first_sprite.received == [('on_middle_mouse_drag_event', (event, trigger))]
        assert second_sprite.received == [('on_middle_mouse_drag_event', (event, trigger))]

    def test_no_error_with_no_collided_sprites(self):
        """Nothing under the pointer: nobody receives the event, and nothing raises."""
        scene = Scene()
        elsewhere_sprite = _sprite_elsewhere()
        scene.all_sprites.add(elsewhere_sprite)

        scene.on_middle_mouse_drag_event(_motion_event((200, 300)), _mouse_event((200, 300)))

        assert elsewhere_sprite.received == []


class TestOnMiddleMouseDropEvent:
    """Test Scene.on_middle_mouse_drop_event() behavior."""

    def test_only_sprites_under_the_pointer_receive_it(self):
        """A sprite under the pointer receives the event and its trigger; one elsewhere not."""
        scene = Scene()
        under_sprite = _sprite_around((200, 300))
        elsewhere_sprite = _sprite_elsewhere()
        scene.all_sprites.add(under_sprite, elsewhere_sprite)
        event = _mouse_event((200, 300))
        trigger = _mouse_event((200, 300))

        scene.on_middle_mouse_drop_event(event, trigger)

        assert under_sprite.received == [('on_middle_mouse_drop_event', (event, trigger))]
        assert elsewhere_sprite.received == []

    def test_delegates_to_multiple_collided_sprites(self):
        """Every sprite under the pointer receives the event."""
        scene = Scene()
        first_sprite = _sprite_around((200, 300))
        second_sprite = _sprite_around((200, 300), layer=1)
        scene.all_sprites.add(first_sprite, second_sprite)
        event = _mouse_event((200, 300))
        trigger = _mouse_event((200, 300))

        scene.on_middle_mouse_drop_event(event, trigger)

        assert first_sprite.received == [('on_middle_mouse_drop_event', (event, trigger))]
        assert second_sprite.received == [('on_middle_mouse_drop_event', (event, trigger))]

    def test_no_error_with_no_collided_sprites(self):
        """Nothing under the pointer: nobody receives the event, and nothing raises."""
        scene = Scene()
        elsewhere_sprite = _sprite_elsewhere()
        scene.all_sprites.add(elsewhere_sprite)

        scene.on_middle_mouse_drop_event(_mouse_event((200, 300)), _mouse_event((200, 300)))

        assert elsewhere_sprite.received == []


class TestOnRightMouseDragEvent:
    """Test Scene.on_right_mouse_drag_event() behavior."""

    def test_only_sprites_under_the_pointer_receive_it(self):
        """A sprite under the pointer receives the event and its trigger; one elsewhere not."""
        scene = Scene()
        under_sprite = _sprite_around((300, 400))
        elsewhere_sprite = _sprite_elsewhere()
        scene.all_sprites.add(under_sprite, elsewhere_sprite)
        event = _motion_event((300, 400))
        trigger = _mouse_event((300, 400))

        scene.on_right_mouse_drag_event(event, trigger)

        assert under_sprite.received == [('on_right_mouse_drag_event', (event, trigger))]
        assert elsewhere_sprite.received == []

    def test_delegates_to_multiple_collided_sprites(self):
        """Every sprite under the pointer receives the event."""
        scene = Scene()
        first_sprite = _sprite_around((300, 400))
        second_sprite = _sprite_around((300, 400), layer=1)
        scene.all_sprites.add(first_sprite, second_sprite)
        event = _motion_event((300, 400))
        trigger = _mouse_event((300, 400))

        scene.on_right_mouse_drag_event(event, trigger)

        assert first_sprite.received == [('on_right_mouse_drag_event', (event, trigger))]
        assert second_sprite.received == [('on_right_mouse_drag_event', (event, trigger))]

    def test_no_error_with_no_collided_sprites(self):
        """Nothing under the pointer: nobody receives the event, and nothing raises."""
        scene = Scene()
        elsewhere_sprite = _sprite_elsewhere()
        scene.all_sprites.add(elsewhere_sprite)

        scene.on_right_mouse_drag_event(_motion_event((300, 400)), _mouse_event((300, 400)))

        assert elsewhere_sprite.received == []


class TestOnRightMouseDropEvent:
    """Test Scene.on_right_mouse_drop_event() behavior."""

    def test_only_sprites_under_the_pointer_receive_it(self):
        """A sprite under the pointer receives the event and its trigger; one elsewhere not."""
        scene = Scene()
        under_sprite = _sprite_around((300, 400))
        elsewhere_sprite = _sprite_elsewhere()
        scene.all_sprites.add(under_sprite, elsewhere_sprite)
        event = _mouse_event((300, 400))
        trigger = _mouse_event((300, 400))

        scene.on_right_mouse_drop_event(event, trigger)

        assert under_sprite.received == [('on_right_mouse_drop_event', (event, trigger))]
        assert elsewhere_sprite.received == []

    def test_delegates_to_multiple_collided_sprites(self):
        """Every sprite under the pointer receives the event."""
        scene = Scene()
        first_sprite = _sprite_around((300, 400))
        second_sprite = _sprite_around((300, 400), layer=1)
        scene.all_sprites.add(first_sprite, second_sprite)
        event = _mouse_event((300, 400))
        trigger = _mouse_event((300, 400))

        scene.on_right_mouse_drop_event(event, trigger)

        assert first_sprite.received == [('on_right_mouse_drop_event', (event, trigger))]
        assert second_sprite.received == [('on_right_mouse_drop_event', (event, trigger))]

    def test_no_error_with_no_collided_sprites(self):
        """Nothing under the pointer: nobody receives the event, and nothing raises."""
        scene = Scene()
        elsewhere_sprite = _sprite_elsewhere()
        scene.all_sprites.add(elsewhere_sprite)

        scene.on_right_mouse_drop_event(_mouse_event((300, 400)), _mouse_event((300, 400)))

        assert elsewhere_sprite.received == []


class TestOnLeftMouseButtonUpEvent:
    """Test Scene.on_left_mouse_button_up_event() behavior."""

    def test_delegates_to_collided_sprites(self):
        """Every sprite under the pointer receives the event; one elsewhere does not."""
        scene = Scene()
        first_sprite = _sprite_around((100, 100))
        second_sprite = _sprite_around((100, 100), layer=1)
        elsewhere_sprite = _sprite_elsewhere()
        scene.all_sprites.add(first_sprite, second_sprite, elsewhere_sprite)
        event = _mouse_event((100, 100))

        # Its press reached the scene, as the scene manager notes it: a lone release reaches no
        # sprite (bugs/2026-12-16-a-widget-pressed-and-let-go-elsewhere-stays-dragging.md)
        scene.record_mouse_press(button=event.button)
        scene.on_left_mouse_button_up_event(event)

        assert first_sprite.received == [('on_left_mouse_button_up_event', (event,))]
        assert second_sprite.received == [('on_left_mouse_button_up_event', (event,))]
        assert elsewhere_sprite.received == []

    def test_no_error_with_no_collided_sprites(self):
        """Nothing under the pointer: nobody receives the event, and nothing raises."""
        scene = Scene()
        elsewhere_sprite = _sprite_elsewhere()
        scene.all_sprites.add(elsewhere_sprite)

        scene.on_left_mouse_button_up_event(_mouse_event((100, 100)))

        assert elsewhere_sprite.received == []


class TestOnMiddleMouseButtonUpEvent:
    """Test Scene.on_middle_mouse_button_up_event() behavior."""

    def test_delegates_to_collided_sprites(self):
        """Every sprite under the pointer receives the event; one elsewhere does not."""
        scene = Scene()
        first_sprite = _sprite_around((200, 200))
        second_sprite = _sprite_around((200, 200), layer=1)
        elsewhere_sprite = _sprite_elsewhere()
        scene.all_sprites.add(first_sprite, second_sprite, elsewhere_sprite)
        event = _mouse_event((200, 200))

        # Its press reached the scene, as the scene manager notes it: a lone release reaches no
        # sprite (bugs/2026-12-16-a-widget-pressed-and-let-go-elsewhere-stays-dragging.md)
        scene.record_mouse_press(button=event.button)
        scene.on_middle_mouse_button_up_event(event)

        assert first_sprite.received == [('on_middle_mouse_button_up_event', (event,))]
        assert second_sprite.received == [('on_middle_mouse_button_up_event', (event,))]
        assert elsewhere_sprite.received == []

    def test_no_error_with_no_collided_sprites(self):
        """Nothing under the pointer: nobody receives the event, and nothing raises."""
        scene = Scene()
        elsewhere_sprite = _sprite_elsewhere()
        scene.all_sprites.add(elsewhere_sprite)

        scene.on_middle_mouse_button_up_event(_mouse_event((200, 200)))

        assert elsewhere_sprite.received == []


class TestOnRightMouseButtonUpEvent:
    """Test Scene.on_right_mouse_button_up_event() behavior."""

    def test_delegates_to_collided_sprites(self):
        """Every sprite under the pointer receives the event; one elsewhere does not."""
        scene = Scene()
        first_sprite = _sprite_around((300, 300))
        second_sprite = _sprite_around((300, 300), layer=1)
        elsewhere_sprite = _sprite_elsewhere()
        scene.all_sprites.add(first_sprite, second_sprite, elsewhere_sprite)
        event = _mouse_event((300, 300))

        # Its press reached the scene, as the scene manager notes it: a lone release reaches no
        # sprite (bugs/2026-12-16-a-widget-pressed-and-let-go-elsewhere-stays-dragging.md)
        scene.record_mouse_press(button=event.button)
        scene.on_right_mouse_button_up_event(event)

        assert first_sprite.received == [('on_right_mouse_button_up_event', (event,))]
        assert second_sprite.received == [('on_right_mouse_button_up_event', (event,))]
        assert elsewhere_sprite.received == []

    def test_no_error_with_no_collided_sprites(self):
        """Nothing under the pointer: nobody receives the event, and nothing raises."""
        scene = Scene()
        elsewhere_sprite = _sprite_elsewhere()
        scene.all_sprites.add(elsewhere_sprite)

        scene.on_right_mouse_button_up_event(_mouse_event((300, 300)))

        assert elsewhere_sprite.received == []


class TestOnMiddleMouseButtonDownEvent:
    """Test Scene.on_middle_mouse_button_down_event() behavior."""

    def test_delegates_to_collided_sprites(self):
        """Every sprite under the pointer receives the event; one elsewhere does not."""
        scene = Scene()
        first_sprite = _sprite_around((200, 200))
        second_sprite = _sprite_around((200, 200), layer=1)
        elsewhere_sprite = _sprite_elsewhere()
        scene.all_sprites.add(first_sprite, second_sprite, elsewhere_sprite)
        event = _mouse_event((200, 200))

        scene.on_middle_mouse_button_down_event(event)

        assert first_sprite.received == [('on_middle_mouse_button_down_event', (event,))]
        assert second_sprite.received == [('on_middle_mouse_button_down_event', (event,))]
        assert elsewhere_sprite.received == []

    def test_no_error_with_no_collided_sprites(self):
        """Nothing under the pointer: nobody receives the event, and nothing raises."""
        scene = Scene()
        elsewhere_sprite = _sprite_elsewhere()
        scene.all_sprites.add(elsewhere_sprite)

        scene.on_middle_mouse_button_down_event(_mouse_event((200, 200)))

        assert elsewhere_sprite.received == []


class TestOnRightMouseButtonDownEvent:
    """Test Scene.on_right_mouse_button_down_event() behavior."""

    def test_delegates_to_collided_sprites(self):
        """Every sprite under the pointer receives the event; one elsewhere does not."""
        scene = Scene()
        first_sprite = _sprite_around((300, 300))
        second_sprite = _sprite_around((300, 300), layer=1)
        elsewhere_sprite = _sprite_elsewhere()
        scene.all_sprites.add(first_sprite, second_sprite, elsewhere_sprite)
        event = _mouse_event((300, 300))

        scene.on_right_mouse_button_down_event(event)

        assert first_sprite.received == [('on_right_mouse_button_down_event', (event,))]
        assert second_sprite.received == [('on_right_mouse_button_down_event', (event,))]
        assert elsewhere_sprite.received == []

    def test_no_error_with_no_collided_sprites(self):
        """Nothing under the pointer: nobody receives the event, and nothing raises."""
        scene = Scene()
        elsewhere_sprite = _sprite_elsewhere()
        scene.all_sprites.add(elsewhere_sprite)

        scene.on_right_mouse_button_down_event(_mouse_event((300, 300)))

        assert elsewhere_sprite.received == []


class TestOnLeftMouseButtonDownEvent:
    """Test Scene.on_left_mouse_button_down_event() behavior."""

    def test_click_away_from_focusable_sprites_unfocuses(self):
        """A click on nothing focusable takes focus from the focused sprite."""
        scene = Scene()
        focused_sprite = FocusedSprite()
        scene.all_sprites.add(focused_sprite)

        scene.on_left_mouse_button_down_event(_mouse_event((100, 100)))

        assert focused_sprite.is_active is False
        assert focused_sprite.focus_lost_count == 1

    def test_click_on_another_focusable_sprite_unfocuses(self):
        """A press on another focusable sprite takes the focus from the focused one."""
        scene = Scene()
        focused_sprite = FocusedSprite()
        focusable_sprite = _sprite_around((100, 100))
        focusable_sprite.focusable = True
        scene.all_sprites.add(focused_sprite, focusable_sprite)

        scene.on_left_mouse_button_down_event(_mouse_event((100, 100)))

        assert focused_sprite.is_active is False
        assert focused_sprite.focus_lost_count == 1

    def test_delegates_to_sprites_with_handler(self):
        """The sprite under the pointer receives the click."""
        scene = Scene()
        clicked_sprite = _sprite_around((100, 100))
        elsewhere_sprite = _sprite_elsewhere()
        scene.all_sprites.add(clicked_sprite, elsewhere_sprite)
        event = _mouse_event((100, 100))

        scene.on_left_mouse_button_down_event(event)

        assert clicked_sprite.received == [('on_left_mouse_button_down_event', (event,))]
        assert elsewhere_sprite.received == []

    def test_skips_sprites_without_handler(self):
        """A sprite under the pointer without the handler is skipped; the others still get it."""
        scene = Scene()
        plain_sprite = SpriteWithoutHandlers(rect=(90, 90, 20, 20))
        clicked_sprite = _sprite_around((100, 100), layer=1)
        scene.all_sprites.add(plain_sprite, clicked_sprite)
        event = _mouse_event((100, 100))

        # Should not raise even though one sprite lacks the handler
        scene.on_left_mouse_button_down_event(event)

        assert clicked_sprite.received == [('on_left_mouse_button_down_event', (event,))]


class TestOnMouseButtonDownEvent:
    """Test Scene.on_mouse_button_down_event() behavior."""

    def test_click_away_from_focusable_sprites_unfocuses(self):
        """A click on nothing focusable takes focus from the focused sprite."""
        scene = Scene()
        focused_sprite = FocusedSprite()
        scene.all_sprites.add(focused_sprite)

        scene.on_mouse_button_down_event(_mouse_event((100, 100)))

        assert focused_sprite.is_active is False
        assert focused_sprite.focus_lost_count == 1

    def test_click_on_another_focusable_sprite_unfocuses(self):
        """A press on another focusable sprite takes the focus from the focused one."""
        scene = Scene()
        focused_sprite = FocusedSprite()
        focusable_sprite = _sprite_around((100, 100))
        focusable_sprite.focusable = True
        scene.all_sprites.add(focused_sprite, focusable_sprite)

        scene.on_mouse_button_down_event(_mouse_event((100, 100)))

        assert focused_sprite.is_active is False
        assert focused_sprite.focus_lost_count == 1

    def test_delegates_to_sprites_with_handler(self):
        """The sprite under the pointer receives the click."""
        scene = Scene()
        clicked_sprite = _sprite_around((100, 100))
        elsewhere_sprite = _sprite_elsewhere()
        scene.all_sprites.add(clicked_sprite, elsewhere_sprite)
        event = _mouse_event((100, 100))

        scene.on_mouse_button_down_event(event)

        assert clicked_sprite.received == [('on_mouse_button_down_event', (event,))]
        assert elsewhere_sprite.received == []

    def test_skips_sprites_without_handler(self):
        """A sprite under the pointer without the handler is skipped; the others still get it."""
        scene = Scene()
        plain_sprite = SpriteWithoutHandlers(rect=(90, 90, 20, 20))
        clicked_sprite = _sprite_around((100, 100), layer=1)
        scene.all_sprites.add(plain_sprite, clicked_sprite)
        event = _mouse_event((100, 100))

        # Should not raise even though one sprite lacks the handler
        scene.on_mouse_button_down_event(event)

        assert clicked_sprite.received == [('on_mouse_button_down_event', (event,))]


# Each mouse button with its own handlers' names
BUTTON_HANDLERS = {
    1: 'on_left_mouse_button_up_event',
    2: 'on_middle_mouse_button_up_event',
    3: 'on_right_mouse_button_up_event',
}


class ReleaseRecordingSprite(MouseSprite):
    """A MouseSprite that also records the release handler every button shares."""

    def on_mouse_button_up_event(self, event: events.MouseButtonEvent) -> None:
        """Record the call."""
        self.received.append(('on_mouse_button_up_event', (event,)))


class RemovingSprite(ReleaseRecordingSprite):
    """A ReleaseRecordingSprite whose left release removes another sprite from its groups."""

    def __init__(self, *, rect: tuple[int, int, int, int], removes: pygame.sprite.Sprite):
        """Make the sprite covering rect, removing ``removes`` on its left release."""
        super().__init__(rect=rect)
        self.removes = removes

    def on_left_mouse_button_up_event(self, event: events.MouseButtonEvent) -> None:
        """Record the call, then remove the other sprite."""
        self.received.append(('on_left_mouse_button_up_event', (event,)))
        self.removes.kill()


def _capturing_sprite_around(pos: tuple[int, int], *, layer: int = 0) -> ReleaseRecordingSprite:
    """Return a 20x20 ReleaseRecordingSprite centered on pos.

    Returns:
        ReleaseRecordingSprite: The sprite.

    """
    return ReleaseRecordingSprite(rect=(pos[0] - 10, pos[1] - 10, 20, 20), layer=layer)


def _release_event(pos: tuple[int, int], *, button: int) -> events.MouseButtonEvent:
    """Return a real mouse-button release at pos.

    Returns:
        events.MouseButtonEvent: The event.

    """
    return events.MouseButtonEvent(pygame.MOUSEBUTTONUP, pos=pos, button=button)


def _strict_scene_with_its_mouse() -> tuple[Scene, MouseEventManager]:
    """Return a scene that reports unhandled events, and a mouse manager handing it the mouse.

    Returns:
        The scene and its mouse manager.

    """
    scene = Scene(options={'debug_events': False, 'no_unhandled_events': True})
    return scene, MouseEventManager(game=scene)


def _releases(sprite: MouseSprite) -> list[str]:
    """Return the names of the release handlers a sprite was called on, in order.

    Returns:
        The names.

    """
    return [name for name, _arguments in sprite.received if name.endswith('_up_event')]


class TestPointerCapture:
    """The sprites a press was handed to get its release, wherever it is; no other sprite does.

    bugs/2026-12-16-a-widget-pressed-and-let-go-elsewhere-stays-dragging.md. Through the real mouse
    manager, which calls the button's own handler, then the generic one.
    """

    @pytest.mark.parametrize('button', BUTTON_HANDLERS)
    def test_the_pressed_sprite_gets_the_release_let_go_of_elsewhere_once(self, button):
        scene, mouse = _strict_scene_with_its_mouse()
        pressed = _capturing_sprite_around((100, 100))
        under_the_release = _capturing_sprite_around((300, 300))
        scene.all_sprites.add(pressed, under_the_release)

        mouse.on_mouse_button_down_event(_mouse_event((100, 100), button=button))
        mouse.on_mouse_button_up_event(_release_event((300, 300), button=button))

        assert _releases(pressed) == [BUTTON_HANDLERS[button], 'on_mouse_button_up_event']
        assert under_the_release.received == []

    @pytest.mark.parametrize('button', BUTTON_HANDLERS)
    def test_a_release_whose_press_went_to_no_sprite_is_reported(self, button):
        """It goes to the stub, as a release over nothing did: the sprite under it gets nothing."""
        scene, mouse = _strict_scene_with_its_mouse()
        under_the_release = _capturing_sprite_around((300, 300))
        scene.all_sprites.add(under_the_release)
        # Its press reached the scene, as the scene manager notes it: a release whose press never
        # did goes nowhere, quietly, the next test
        scene.record_mouse_press(button=button)
        mouse.on_mouse_button_down_event(_mouse_event((100, 100), button=button))

        with pytest.raises(UnhandledEventError):
            mouse.on_mouse_button_up_event(_release_event((300, 300), button=button))

        assert under_the_release.received == []

    @pytest.mark.parametrize('button', BUTTON_HANDLERS)
    def test_a_release_whose_press_never_reached_the_scene_goes_nowhere_quietly(self, button):
        """No sprite gets it, even over one, and nothing is reported (the owner, 2026-12-17)."""
        scene, mouse = _strict_scene_with_its_mouse()
        under_the_release = _capturing_sprite_around((300, 300))
        scene.all_sprites.add(under_the_release)

        mouse.on_mouse_button_up_event(_release_event((300, 300), button=button))

        assert under_the_release.received == []

    def test_a_sprite_removed_before_the_release_gets_none_and_a_hidden_one_does(self):
        scene, mouse = _strict_scene_with_its_mouse()
        removed = _capturing_sprite_around((100, 100))
        hidden = _capturing_sprite_around((100, 100), layer=1)
        scene.all_sprites.add(removed, hidden)
        mouse.on_mouse_button_down_event(_mouse_event((100, 100)))

        scene.all_sprites.remove(removed)
        hidden.visible = 0
        mouse.on_mouse_button_up_event(_release_event((300, 300), button=1))

        assert _releases(removed) == []
        assert _releases(hidden) == ['on_left_mouse_button_up_event', 'on_mouse_button_up_event']

    def test_a_sprite_one_release_removes_gets_none_of_it(self):
        """The first sprite's release handler removes the second: the second gets no release."""
        scene, mouse = _strict_scene_with_its_mouse()
        second = _capturing_sprite_around((100, 100), layer=1)
        first = RemovingSprite(rect=(90, 90, 20, 20), removes=second)
        scene.all_sprites.add(first, second)
        mouse.on_mouse_button_down_event(_mouse_event((100, 100)))

        mouse.on_mouse_button_up_event(_release_event((100, 100), button=1))

        assert _releases(first) == ['on_left_mouse_button_up_event', 'on_mouse_button_up_event']
        assert _releases(second) == []

    def test_each_button_releases_its_own_press(self):
        """Left held on one sprite, right pressed and let go on another: each its own release."""
        scene, mouse = _strict_scene_with_its_mouse()
        left_one = _capturing_sprite_around((100, 100))
        right_one = _capturing_sprite_around((300, 300))
        scene.all_sprites.add(left_one, right_one)

        mouse.on_mouse_button_down_event(_mouse_event((100, 100), button=1))
        mouse.on_mouse_button_down_event(_mouse_event((300, 300), button=3))
        mouse.on_mouse_button_up_event(_release_event((100, 100), button=3))
        mouse.on_mouse_button_up_event(_release_event((300, 300), button=1))

        assert _releases(left_one) == ['on_left_mouse_button_up_event', 'on_mouse_button_up_event']
        assert _releases(right_one) == [
            'on_right_mouse_button_up_event',
            'on_mouse_button_up_event',
        ]

    def test_a_press_the_scene_hands_out_itself_is_captured_too(self):
        """A scene that overrides a press handler hands the press out through the same record."""
        scene, _mouse = _strict_scene_with_its_mouse()
        pressed = _capturing_sprite_around((100, 100))
        under_the_release = _capturing_sprite_around((300, 300))
        scene.all_sprites.add(pressed, under_the_release)
        press = _mouse_event((100, 100))

        scene.hand_press_to_sprites(
            event=press,
            sprites=[pressed],
            press_handler='on_left_mouse_button_down_event',
            release_handler='on_left_mouse_button_up_event',
        )
        scene.on_left_mouse_button_up_event(_release_event((300, 300), button=1))

        assert pressed.received[0] == ('on_left_mouse_button_down_event', (press,))
        assert _releases(pressed) == ['on_left_mouse_button_up_event']
        assert under_the_release.received == []
