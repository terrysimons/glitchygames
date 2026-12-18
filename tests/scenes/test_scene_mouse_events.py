"""Tests for Scene mouse event handler behaviors.

Focuses on verifying that mouse event handlers deliver each event to the sprites under the
pointer: real sprites in the scene's real sprite group, found by the scene's real collision
check (sprites_at_position), receiving real mouse events.
"""

import gc
import logging
import weakref

import pygame
import pytest

from glitchygames import events
from glitchygames.events.base import UnhandledEventError
from glitchygames.events.mouse import MouseEventManager, takes_mouse_events
from glitchygames.replay.ghosts import GhostSample, GhostSprite, GhostTrack
from glitchygames.replay.tools.golden_traces import golden_game
from glitchygames.scenes import Scene
from glitchygames.sprites import AnimatedSprite, Sprite
from glitchygames.sprites.root_sprite import RootSprite
from tests.ui.mouse_capture_support import move, press, release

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

    def test_delegates_to_every_sprite_under_the_pointer(self):
        """Every sprite under the pointer receives it, as every other button's drag does.

        It went to the topmost sprite only, from a refactor in 2021 that left no reason; the
        owner made every button's drags follow one rule (2026-12-18,
        bugs/2026-12-18-a-widget-stops-hearing-the-pointer-once-it-leaves.md). With no press
        noted, a drag goes to the sprites under the pointer.
        """
        scene = Scene()
        top_sprite = _sprite_around((50, 50), layer=2)
        bottom_sprite = _sprite_around((50, 50), layer=1)
        scene.all_sprites.add(top_sprite, bottom_sprite)
        event = _motion_event((50, 50))
        trigger = _mouse_event((50, 50))

        scene.on_left_mouse_drag_event(event, trigger)

        assert top_sprite.received == [('on_left_mouse_drag_event', (event, trigger))]
        assert bottom_sprite.received == [('on_left_mouse_drag_event', (event, trigger))]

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


class DragRecordingSprite(Sprite):
    """A real sprite that notes every drag and drop it is handed: the handler, and where."""

    def __init__(self, *args, **kwargs):
        """Make the sprite, with nothing noted yet."""
        super().__init__(*args, **kwargs)
        self.noted: list[tuple[str, tuple[int, int]]] = []


def _make_drag_recorder(handler_name: str):
    """Return a DragRecordingSprite method that notes calls to handler_name and where.

    Returns:
        Callable: The method.

    """

    def record(self, event, trigger):
        self.noted.append((handler_name, tuple(event.pos)))

    record.__name__ = handler_name
    record.__doc__ = f'Note the {handler_name} call and where it is.'
    return record


# Each mouse button with its own drag and drop handlers
DRAG_AND_DROP_HANDLERS = {
    1: ('on_left_mouse_drag_event', 'on_left_mouse_drop_event'),
    2: ('on_middle_mouse_drag_event', 'on_middle_mouse_drop_event'),
    3: ('on_right_mouse_drag_event', 'on_right_mouse_drop_event'),
}
for _handler_names in [
    *DRAG_AND_DROP_HANDLERS.values(),
    ('on_mouse_drag_event', 'on_mouse_drop_event'),
]:
    for _handler_name in _handler_names:
        setattr(DragRecordingSprite, _handler_name, _make_drag_recorder(_handler_name))

# Where the pressed sprite is, and the places a drag of it goes to
DRAGGED_SPRITE_RECT = (100, 100, 40, 40)
OVER_THE_DRAGGED_SPRITE = (130, 130)
BESIDE_THE_DRAGGED_SPRITE = (400, 300)


class DragGame(Scene):
    """A plain Scene: a backdrop, the sprite dragged, and a sprite beside it where a drag goes.

    The backdrop takes every press over nothing; both sprites note what they are handed.
    """

    NAME = 'Drag'

    def setup(self) -> None:
        """Make the backdrop and the sprites."""
        super().setup()
        self.backdrop = Sprite(
            0, 0, self.screen_width, self.screen_height, name='Backdrop', groups=self.all_sprites
        )
        self.dragged = DragRecordingSprite(
            *DRAGGED_SPRITE_RECT, name='Dragged', groups=self.all_sprites
        )
        self.beside = DragRecordingSprite(
            BESIDE_THE_DRAGGED_SPRITE[0] - 10,
            BESIDE_THE_DRAGGED_SPRITE[1] - 10,
            20,
            20,
            name='Beside',
            groups=self.all_sprites,
        )
        # Drawn light, so the frame is not all black (tests/display_canvas.py)
        self.dragged.image.fill((200, 200, 200))

    def on_mouse_motion_event(self, event: events.MouseMotionEvent) -> None:
        """Ignore it: the mouse manager hands the motion to the sprite under the pointer."""


@pytest.mark.draws_frames
class TestADragFollowsItsPress:
    """The sprites a press was handed to get the drags and the drop of that press; none other.

    Every button and the generic handlers follow one rule (the owner, 2026-12-18).
    bugs/2026-12-18-a-widget-stops-hearing-the-pointer-once-it-leaves.md: through the real frame
    loop, the drags and the drop went to the sprite under the pointer instead, so a sprite dragged
    off itself heard nothing more of the drag, and the sprite under it got a drag it never began.
    """

    @pytest.mark.parametrize('button', DRAG_AND_DROP_HANDLERS)
    @pytest.mark.parametrize(
        'dragged_to',
        [
            pytest.param(OVER_THE_DRAGGED_SPRITE, id='over the sprite'),
            pytest.param(BESIDE_THE_DRAGGED_SPRITE, id='over another sprite'),
        ],
    )
    def test_the_pressed_sprite_gets_the_drag_and_the_drop(self, dragged_to, button):
        drag_handler, drop_handler = DRAG_AND_DROP_HANDLERS[button]
        buttons_held = tuple(int(held == button) for held in DRAG_AND_DROP_HANDLERS)
        with golden_game(scene_class=DragGame, random_seed=1) as manager:
            scene = manager.active_scene
            assert isinstance(scene, DragGame)
            press(manager, OVER_THE_DRAGGED_SPRITE, button=button)

            move(manager, dragged_to, buttons_held=buttons_held)
            release(manager, dragged_to, button=button)

            assert scene.dragged.noted == [
                ('on_mouse_drag_event', dragged_to),
                (drag_handler, dragged_to),
                ('on_mouse_drop_event', dragged_to),
                (drop_handler, dragged_to),
            ]
            assert scene.beside.noted == []


@pytest.mark.draws_frames
class TestAClickWithNoDragLeavesNoNote:
    """A click with no drag brings no drop: the scene keeps no note of its release past it.

    The scene notes where each release went, for the drop that may follow it in the same release
    (``Scene.sprites_given_the_release``). A click with no motion brings none, and its note kept
    its sprites alive until that button's next release (the review of
    bugs/2026-12-18-a-widget-stops-hearing-the-pointer-once-it-leaves.md, Minor A). The next press
    of the button ends it.
    """

    @pytest.mark.parametrize('button', DRAG_AND_DROP_HANDLERS)
    def test_a_clicked_sprite_removed_since_is_not_kept_after_the_next_press(self, button):
        """Clicked, removed, and the button pressed again elsewhere: nothing keeps the sprite.

        Logging is off for the test: a captured log record's arguments hold the sprite too.
        """
        logging.disable(logging.CRITICAL)
        try:
            with golden_game(scene_class=DragGame, random_seed=1) as manager:
                scene = manager.active_scene
                assert isinstance(scene, DragGame)
                clicked = DragRecordingSprite(
                    *DRAGGED_SPRITE_RECT, name='Clicked', groups=scene.all_sprites
                )
                clicked_reference = weakref.ref(clicked)
                press(manager, OVER_THE_DRAGGED_SPRITE, button=button)
                release(manager, OVER_THE_DRAGGED_SPRITE, button=button)
                # No drag came, so no drop either
                assert clicked.noted == []
                clicked.kill()
                del clicked

                # Held, not yet let go of: its release would replace the note anyway
                press(manager, BESIDE_THE_DRAGGED_SPRITE, button=button)
                gc.collect()
                still_kept = clicked_reference() is not None
                release(manager, BESIDE_THE_DRAGGED_SPRITE, button=button)
        finally:
            logging.disable(logging.NOTSET)

        assert still_kept is False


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


# Where the sprite under test is, and a point beside it
OVER_THE_SPRITE = (100, 100)
BESIDE_THE_SPRITE = (300, 300)
SPRITE_RECT = (90, 90, 20, 20)
# Left, middle and right, the wheel's two (SDL sends a notch as a press and release too), then the
# side buttons
EVERY_MOUSE_BUTTON = (1, 2, 3, 4, 5, 6, 7, 8)


class QuietScene(Scene):
    """A scene that ignores the mouse events no sprite is offered, so none is unhandled."""

    def on_mouse_button_up_event(self, event):
        """Ignore the generic release."""

    def on_mouse_motion_event(self, event):
        """Ignore the motion."""

    def on_mouse_scroll_up_event(self, event):
        """Ignore the wheel's button 4."""

    def on_mouse_scroll_down_event(self, event):
        """Ignore the wheel's button 5."""

    def on_mouse_wheel_event(self, event):
        """Ignore the wheel."""


def _ghost() -> GhostSprite:
    """Return a ghost showing its one sample (it follows a scene of its own, at time 0).

    Returns:
        GhostSprite: The ghost.

    """
    sample = GhostSample(game_seconds=0.0, world_x=90.0, world_y=90.0, appearance={}, visible=True)
    ghost = GhostSprite(
        track=GhostTrack(samples=(sample,)), image_for=lambda _sample: pygame.Surface((20, 20))
    )
    ghost.scene = Scene()
    ghost.update()
    return ghost


def _animated_sprite() -> AnimatedSprite:
    """Return an animated sprite with an image and no animation.

    Returns:
        AnimatedSprite: The sprite.

    """
    sprite = AnimatedSprite()
    sprite.image = pygame.Surface((20, 20))
    return sprite


# What a scene's group may hold: the engine's sprites, and pygame's own with no handlers (its
# plain Sprite is refused by the group itself)
SPRITE_MAKERS = {
    'ghost': _ghost,
    'pygame DirtySprite': pygame.sprite.DirtySprite,
    'RootSprite': RootSprite,
    'Sprite': lambda: Sprite(x=90, y=90, width=20, height=20),
    'AnimatedSprite': _animated_sprite,
}


class TestAnySpriteUnderThePointer:
    """Whatever is in a scene's group, no mouse event over it raises for a handler it lacks.

    bugs/2026-12-16-a-mouse-release-over-a-replays-ghost-crashes.md.
    """

    @pytest.mark.parametrize('button', EVERY_MOUSE_BUTTON)
    @pytest.mark.parametrize('make_sprite', SPRITE_MAKERS.values(), ids=SPRITE_MAKERS.keys())
    def test_every_mouse_event_over_it_is_taken_or_ignored(self, make_sprite, button):
        """Move on, press, drag, let go (the release and the drop), turn the wheel, move off."""
        scene = QuietScene()
        sprite = make_sprite()
        sprite.rect = pygame.Rect(SPRITE_RECT)
        scene.all_sprites.add(sprite)
        # Really under the pointer, whatever the mouse is told
        assert sprite.rect.collidepoint(OVER_THE_SPRITE)
        manager = MouseEventManager(game=scene)

        def move(pos):
            manager.on_mouse_motion_event(
                events.MouseMotionEvent(pygame.MOUSEMOTION, pos=pos, rel=(1, 1), buttons=(0, 0, 0))
            )

        move(OVER_THE_SPRITE)
        manager.on_mouse_button_down_event(_mouse_event(OVER_THE_SPRITE, button=button))
        move(OVER_THE_SPRITE)
        manager.on_mouse_button_up_event(
            events.MouseButtonEvent(pygame.MOUSEBUTTONUP, pos=OVER_THE_SPRITE, button=button)
        )
        manager.on_mouse_wheel_event(events.MouseWheelEvent(pygame.MOUSEWHEEL, x=0, y=1))
        move(BESIDE_THE_SPRITE)

        assert (sprite in scene.sprites_at_position(pos=OVER_THE_SPRITE)) is takes_mouse_events(
            sprite
        )

    @pytest.mark.parametrize('make_sprite', SPRITE_MAKERS.values(), ids=SPRITE_MAKERS.keys())
    def test_only_a_sprite_with_mouse_handlers_is_hit(self, make_sprite):
        """The engine's sprites are found under the pointer; pygame's own and a ghost never are."""
        scene = Scene()
        sprite = make_sprite()
        sprite.rect = pygame.Rect(SPRITE_RECT)
        scene.all_sprites.add(sprite)

        expected = [sprite] if isinstance(sprite, RootSprite) else []
        assert scene.sprites_at_position(pos=OVER_THE_SPRITE) == expected

    @pytest.mark.parametrize('handler_name', SPRITE_MOUSE_HANDLERS)
    def test_each_scene_handler_passes_over_a_sprite_with_no_handlers(self, handler_name):
        """Each handler alone: in a whole gesture, the first one to raise would hide the rest."""
        scene = Scene()
        scene.all_sprites.add(SpriteWithoutHandlers(rect=SPRITE_RECT))
        sprite_below = _sprite_around(OVER_THE_SPRITE, layer=-1)
        scene.all_sprites.add(sprite_below)
        if 'drag' in handler_name:
            arguments = (_motion_event(OVER_THE_SPRITE), _mouse_event(OVER_THE_SPRITE))
        elif 'drop' in handler_name:
            arguments = (_mouse_event(OVER_THE_SPRITE), _mouse_event(OVER_THE_SPRITE))
        else:
            arguments = (_mouse_event(OVER_THE_SPRITE),)
        if '_up_' in handler_name:
            # Its press reached the scene, as the scene manager notes it: a release whose press
            # never did goes nowhere
            # (bugs/2026-12-16-a-widget-pressed-and-let-go-elsewhere-stays-dragging.md)
            scene.record_mouse_press(button=1)

        getattr(scene, handler_name)(*arguments)

        assert sprite_below.received == [(handler_name, arguments)]

    @pytest.mark.parametrize(
        'handler_name', ['on_mouse_button_down_event', 'on_left_mouse_button_down_event']
    )
    def test_a_press_skips_a_sprite_that_handles_only_other_mouse_events(self, handler_name):
        """A sprite with some mouse handlers is hit; a press handler it lacks is not called."""

        class MotionOnlySprite(SpriteWithoutHandlers):
            """Handles the motion, and no press."""

            def on_mouse_motion_event(self, event):
                """Take the motion."""

        scene = Scene()
        motion_sprite = MotionOnlySprite(rect=SPRITE_RECT)
        clicked_sprite = _sprite_around(OVER_THE_SPRITE, layer=1)
        scene.all_sprites.add(motion_sprite, clicked_sprite)
        assert scene.sprites_at_position(pos=OVER_THE_SPRITE) == [motion_sprite, clicked_sprite]
        event = _mouse_event(OVER_THE_SPRITE)

        getattr(scene, handler_name)(event)

        assert clicked_sprite.received == [(handler_name, (event,))]

    def test_a_ghost_over_a_sprite_takes_nothing_from_it(self):
        """The left drag goes to the sprites under the pointer: one below a ghost still gets it."""
        scene = Scene()
        dragged_sprite = _sprite_around(OVER_THE_SPRITE)
        ghost = _ghost()
        ghost.rect = pygame.Rect(SPRITE_RECT)
        scene.all_sprites.add(dragged_sprite)
        scene.all_sprites.add(ghost, layer=1)
        event = _motion_event(OVER_THE_SPRITE)
        trigger = _mouse_event(OVER_THE_SPRITE)

        scene.on_left_mouse_drag_event(event, trigger)

        assert dragged_sprite.received == [('on_left_mouse_drag_event', (event, trigger))]


def test_a_release_skips_a_sprite_that_handles_only_other_mouse_events():
    """The generic release skips a sprite under the pointer that has handlers, but not that one."""

    class MotionOnlySprite(SpriteWithoutHandlers):
        """Handles the motion, and no release."""

        def on_mouse_motion_event(self, event):
            """Take the motion."""

    scene = Scene()
    motion_sprite = MotionOnlySprite(rect=SPRITE_RECT)
    scene.all_sprites.add(motion_sprite)

    scene.on_mouse_button_up_event(_mouse_event(OVER_THE_SPRITE, button=4))

    assert scene.sprites_at_position(pos=OVER_THE_SPRITE) == [motion_sprite]
