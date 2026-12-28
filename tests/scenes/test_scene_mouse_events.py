"""Tests for Scene mouse event handler behaviors.

Focuses on verifying that mouse event handlers deliver each event to the sprites under the
pointer: real sprites in the scene's real sprite group, found by the scene's real collision
check (sprites_at_position), receiving real mouse events.

Every press, drag, drop and release is posted to a running stage and delivered by the engine's
own frame (tests/ui/running_widgets_support.py: ``post_input_event``, ``process_events``,
``HeldPresses``, then the mouse manager and the scene's dispatch), as a player's is; none is a
handler called by hand (.claude/rules/testing.md, "Input goes through the engine's proxy").
"""

import gc
import logging
import weakref
from typing import TYPE_CHECKING

import pygame
import pytest

from glitchygames.checks import required
from glitchygames.events.base import UnhandledEventError
from glitchygames.events.mouse import takes_mouse_events
from glitchygames.replay.ghosts import GhostSample, GhostSprite, GhostTrack
from glitchygames.scenes import Scene
from glitchygames.sprites import AnimatedSprite, Sprite
from glitchygames.sprites.root_sprite import RootSprite
from tests.ui.running_widgets_support import RunningWidgets, WidgetStage, running_widgets

if TYPE_CHECKING:
    from glitchygames import events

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

# The button whose press, drag, drop or release reaches each handler (the generic ones: the left)
HANDLER_BUTTONS = {
    handler_name: (2 if '_middle_' in handler_name else 3 if '_right_' in handler_name else 1)
    for handler_name in SPRITE_MOUSE_HANDLERS
}

# Each drag handler with where the old tests dragged
DRAG_CASES = {
    'on_mouse_drag_event': (50, 50),
    'on_left_mouse_drag_event': (50, 50),
    'on_middle_mouse_drag_event': (200, 300),
    'on_right_mouse_drag_event': (300, 400),
}
# Each drop handler with where the old tests dropped
DROP_CASES = {
    'on_mouse_drop_event': (100, 200),
    'on_left_mouse_drop_event': (150, 250),
    'on_middle_mouse_drop_event': (200, 300),
    'on_right_mouse_drop_event': (300, 400),
}
# Each button's own release handler with where the old tests let go
RELEASE_CASES = {
    'on_left_mouse_button_up_event': (100, 100),
    'on_middle_mouse_button_up_event': (200, 200),
    'on_right_mouse_button_up_event': (300, 300),
}
# The middle and right buttons' press handlers with where the old tests pressed
PRESS_CASES = {
    'on_middle_mouse_button_down_event': (200, 200),
    'on_right_mouse_button_down_event': (300, 300),
}

# What a handler call is seen as: for each event it is handed, the event's type, where, and its
# button (None for a motion)
type Seen = tuple[int, tuple[int, int], int | None]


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
        self.received: list[tuple[str, tuple[events.HashableEvent, ...]]] = []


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


# The generic release too: the scene hands it to the sprites its press went to, and the tests
# compare a sprite's whole record, so it must show
for _handler_name in (*SPRITE_MOUSE_HANDLERS, 'on_mouse_button_up_event'):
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


def _seen(event: events.HashableEvent) -> Seen:
    """Return what a handler was handed, as the tests compare it.

    Returns:
        The event's type, where it is, and its button (None for a motion, which has none).

    """
    button = event.button if event.type in {pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP} else None
    return (event.type, (int(event.pos[0]), int(event.pos[1])), button)


def _calls(sprite: MouseSprite, handler_name: str) -> list[tuple[Seen, ...]]:
    """Return the calls of one handler a sprite was handed, each as what it was handed.

    Returns:
        One tuple per call, of what each argument was (``_seen``).

    """
    return [
        tuple(_seen(argument) for argument in arguments)
        for name, arguments in sprite.received
        if name == handler_name
    ]


def _drag_seen(pos: tuple[int, int], *, button: int) -> list[tuple[Seen, ...]]:
    """Return one drag call at pos, of the press at pos.

    Returns:
        The call, as ``_calls`` gives it.

    """
    return [((pygame.MOUSEMOTION, pos, None), (pygame.MOUSEBUTTONDOWN, pos, button))]


def _drop_seen(pos: tuple[int, int], *, button: int) -> list[tuple[Seen, ...]]:
    """Return one drop call at pos: the mouse manager hands the release as both arguments.

    Returns:
        The call, as ``_calls`` gives it.

    """
    return [((pygame.MOUSEBUTTONUP, pos, button), (pygame.MOUSEBUTTONUP, pos, button))]


def _button_seen(pos: tuple[int, int], *, button: int, event_type: int) -> list[tuple[Seen, ...]]:
    """Return one press or release call at pos.

    Returns:
        The call, as ``_calls`` gives it.

    """
    return [((event_type, pos, button),)]


type Record = list[tuple[str, tuple[Seen, ...]]]

# Each mouse button's own press, release, drag and drop handlers, which the mouse manager calls
# with the generic one of each (``MouseEventProxy``)
OWN_PRESS_HANDLERS = {
    1: 'on_left_mouse_button_down_event',
    2: 'on_middle_mouse_button_down_event',
    3: 'on_right_mouse_button_down_event',
}
OWN_RELEASE_HANDLERS = {
    1: 'on_left_mouse_button_up_event',
    2: 'on_middle_mouse_button_up_event',
    3: 'on_right_mouse_button_up_event',
}
OWN_DRAG_HANDLERS = {
    1: 'on_left_mouse_drag_event',
    2: 'on_middle_mouse_drag_event',
    3: 'on_right_mouse_drag_event',
}
OWN_DROP_HANDLERS = {
    1: 'on_left_mouse_drop_event',
    2: 'on_middle_mouse_drop_event',
    3: 'on_right_mouse_drop_event',
}


def _record(sprite: MouseSprite) -> Record:
    """Return every handler call a sprite was handed, in order, each as what it was handed.

    The tests compare it whole, so a call to any handler the gesture should not reach (another
    button's, a second copy) fails them, as one missing does.

    Returns:
        One (handler name, arguments as ``_seen`` gives them) per call.

    """
    return [
        (name, tuple(_seen(argument) for argument in arguments))
        for name, arguments in sprite.received
    ]


def _press_record(pos: tuple[int, int], *, button: int) -> Record:
    """Return what a sprite under a press gets: the generic press, then the button's own.

    Returns:
        The calls, as ``_record`` gives them.

    """
    press = ((pygame.MOUSEBUTTONDOWN, pos, button),)
    return [('on_mouse_button_down_event', press), (OWN_PRESS_HANDLERS[button], press)]


def _release_record(pos: tuple[int, int], *, button: int) -> Record:
    """Return what a sprite given a release gets: the button's own release, then the generic one.

    Returns:
        The calls, as ``_record`` gives them.

    """
    release = ((pygame.MOUSEBUTTONUP, pos, button),)
    return [(OWN_RELEASE_HANDLERS[button], release), ('on_mouse_button_up_event', release)]


def _drag_record(pos: tuple[int, int], *, button: int) -> Record:
    """Return what a sprite holding a press gets of a drag: the generic drag, then the button's.

    Returns:
        The calls, as ``_record`` gives them.

    """
    (drag,) = _drag_seen(pos, button=button)
    return [('on_mouse_drag_event', drag), (OWN_DRAG_HANDLERS[button], drag)]


def _drop_record(pos: tuple[int, int], *, button: int) -> Record:
    """Return what a sprite given a drag's release gets of its drop: the generic, then the button's.

    Returns:
        The calls, as ``_record`` gives them.

    """
    (drop,) = _drop_seen(pos, button=button)
    return [('on_mouse_drop_event', drop), (OWN_DROP_HANDLERS[button], drop)]


def _whole_drag_and_drop(pos: tuple[int, int], *, button: int) -> Record:
    """Return what a sprite under ``_drag_and_drop`` gets: press, drag, release, then drop.

    Returns:
        The calls, as ``_record`` gives them.

    """
    return (
        _press_record(pos, button=button)
        + _drag_record(pos, button=button)
        + _release_record(pos, button=button)
        + _drop_record(pos, button=button)
    )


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


def _held(button: int) -> tuple[int, int, int]:
    """Return a motion's ``buttons`` with one button held.

    Returns:
        The left, middle and right buttons' states.

    """
    return (int(button == 1), int(button == 2), int(button == 3))


def _press_and_drag(stage: RunningWidgets, pos: tuple[int, int], *, button: int) -> None:
    """Press a button at pos, then move there with it held: one drag, of that press."""
    stage.mouse_down(pos, button=button)
    stage.move_mouse(pos, buttons=_held(button))


def _drag_and_drop(stage: RunningWidgets, pos: tuple[int, int], *, button: int) -> None:
    """Press a button at pos, drag there with it held, and let go there: the drop."""
    _press_and_drag(stage, pos, button=button)
    stage.mouse_up(pos, button=button)


def _add(stage: RunningWidgets, *sprites: pygame.sprite.Sprite) -> None:
    """Put sprites on the running stage, in a frame."""
    stage.scene.all_sprites.add(*sprites)
    stage.run_frame()


@pytest.mark.draws_frames
class TestADragReachesTheSpritesUnderItsPress:
    """Test the scene's drag handlers: the drag of a press over sprites goes to them.

    Each handler is reached by its own button's press and drag (the generic one by the left).
    """

    @pytest.mark.parametrize(('handler_name', 'pos'), DRAG_CASES.items(), ids=DRAG_CASES)
    def test_only_sprites_under_the_pointer_receive_it(self, handler_name, pos):
        """A sprite under the pointer receives the event and its trigger; one elsewhere not."""
        button = HANDLER_BUTTONS[handler_name]
        with running_widgets() as stage:
            under_sprite = _sprite_around(pos)
            elsewhere_sprite = _sprite_elsewhere()
            _add(stage, under_sprite, elsewhere_sprite)

            _press_and_drag(stage, pos, button=button)

            assert _calls(under_sprite, handler_name) == _drag_seen(pos, button=button)
            assert _record(under_sprite) == _press_record(pos, button=button) + _drag_record(
                pos, button=button
            )
            assert elsewhere_sprite.received == []

    @pytest.mark.parametrize(('handler_name', 'pos'), DRAG_CASES.items(), ids=DRAG_CASES)
    def test_delegates_to_multiple_collided_sprites(self, handler_name, pos):
        """Every sprite under the pointer receives the event."""
        button = HANDLER_BUTTONS[handler_name]
        with running_widgets() as stage:
            first_sprite = _sprite_around(pos)
            second_sprite = _sprite_around(pos, layer=1)
            _add(stage, first_sprite, second_sprite)

            _press_and_drag(stage, pos, button=button)

            assert _calls(first_sprite, handler_name) == _drag_seen(pos, button=button)
            expected = _press_record(pos, button=button) + _drag_record(pos, button=button)
            assert _record(first_sprite) == expected
            assert _record(second_sprite) == expected

    @pytest.mark.parametrize(('handler_name', 'pos'), DRAG_CASES.items(), ids=DRAG_CASES)
    def test_no_error_with_no_collided_sprites(self, handler_name, pos, mocker):
        """Nothing under the pointer: nobody receives the event, and nothing raises."""
        with running_widgets() as stage:
            elsewhere_sprite = _sprite_elsewhere()
            _add(stage, elsewhere_sprite)
            drag_handler = mocker.spy(stage.scene, handler_name)

            _press_and_drag(stage, pos, button=HANDLER_BUTTONS[handler_name])

            assert drag_handler.call_count == 1
            assert elsewhere_sprite.received == []


class LeftPressTakingStage(WidgetStage):
    """The widget stage, taking every left press itself and handing it to no sprite.

    As a game's own ``on_left_mouse_button_down_event`` does when it uses the press: the scene
    notes no sprite for its drags, so a left drag goes to the sprites under the pointer.
    """

    def on_left_mouse_button_down_event(self, event: events.MouseButtonEvent) -> None:
        """Take the press, handing it to no sprite."""


@pytest.mark.draws_frames
def test_a_left_drag_with_no_press_noted_reaches_every_sprite_under_the_pointer():
    """Every sprite under the pointer receives it, as every other button's drag does.

    It went to the topmost sprite only, from a refactor in 2021 that left no reason; the owner made
    every button's drags follow one rule (2026-12-18,
    bugs/2026-12-18-a-widget-stops-hearing-the-pointer-once-it-leaves.md). With no press noted
    (the scene took the press itself), a drag goes to the sprites under the pointer.
    """
    with running_widgets(scene_class=LeftPressTakingStage) as stage:
        top_sprite = _sprite_around((50, 50), layer=2)
        bottom_sprite = _sprite_around((50, 50), layer=1)
        _add(stage, top_sprite, bottom_sprite)

        _press_and_drag(stage, (50, 50), button=1)

        # No sprite got the left press: the scene took it
        assert _calls(top_sprite, 'on_left_mouse_button_down_event') == []
        assert _calls(top_sprite, 'on_left_mouse_drag_event') == _drag_seen((50, 50), button=1)
        assert _calls(bottom_sprite, 'on_left_mouse_drag_event') == _drag_seen((50, 50), button=1)
        # Each gets the generic press and both drags, and nothing else
        (generic_press, _left_press) = _press_record((50, 50), button=1)
        expected = [generic_press, *_drag_record((50, 50), button=1)]
        assert _record(top_sprite) == expected
        assert _record(bottom_sprite) == expected


@pytest.mark.draws_frames
class TestADropReachesTheSpritesUnderItsPress:
    """Test the scene's drop handlers: the drop that ends a drag goes to the sprites it began on.

    Each handler is reached by its own button's drag and release (the generic one by the left).
    """

    @pytest.mark.parametrize(('handler_name', 'pos'), DROP_CASES.items(), ids=DROP_CASES)
    def test_only_sprites_under_the_pointer_receive_it(self, handler_name, pos):
        """A sprite under the pointer receives the event and its trigger; one elsewhere not."""
        button = HANDLER_BUTTONS[handler_name]
        with running_widgets() as stage:
            under_sprite = _sprite_around(pos)
            elsewhere_sprite = _sprite_elsewhere()
            _add(stage, under_sprite, elsewhere_sprite)

            _drag_and_drop(stage, pos, button=button)

            assert _calls(under_sprite, handler_name) == _drop_seen(pos, button=button)
            assert _record(under_sprite) == _whole_drag_and_drop(pos, button=button)
            assert elsewhere_sprite.received == []

    @pytest.mark.parametrize(('handler_name', 'pos'), DROP_CASES.items(), ids=DROP_CASES)
    def test_delegates_to_multiple_collided_sprites(self, handler_name, pos):
        """Every sprite under the pointer receives the event."""
        button = HANDLER_BUTTONS[handler_name]
        with running_widgets() as stage:
            first_sprite = _sprite_around(pos)
            second_sprite = _sprite_around(pos, layer=1)
            _add(stage, first_sprite, second_sprite)

            _drag_and_drop(stage, pos, button=button)

            assert _calls(first_sprite, handler_name) == _drop_seen(pos, button=button)
            assert _record(first_sprite) == _whole_drag_and_drop(pos, button=button)
            assert _record(second_sprite) == _whole_drag_and_drop(pos, button=button)

    @pytest.mark.parametrize(('handler_name', 'pos'), DROP_CASES.items(), ids=DROP_CASES)
    def test_no_error_with_no_collided_sprites(self, handler_name, pos, mocker):
        """Nothing under the pointer: nobody receives the event, and nothing raises."""
        with running_widgets() as stage:
            elsewhere_sprite = _sprite_elsewhere()
            _add(stage, elsewhere_sprite)
            drop_handler = mocker.spy(stage.scene, handler_name)

            _drag_and_drop(stage, pos, button=HANDLER_BUTTONS[handler_name])

            assert drop_handler.call_count == 1
            assert elsewhere_sprite.received == []


@pytest.mark.draws_frames
class TestAReleaseReachesTheSpritesUnderItsPress:
    """Test each button's own release handler: a click's release goes to the sprites under it."""

    @pytest.mark.parametrize(('handler_name', 'pos'), RELEASE_CASES.items(), ids=RELEASE_CASES)
    def test_delegates_to_collided_sprites(self, handler_name, pos):
        """Every sprite under the pointer receives the event; one elsewhere does not."""
        button = HANDLER_BUTTONS[handler_name]
        with running_widgets() as stage:
            first_sprite = _sprite_around(pos)
            second_sprite = _sprite_around(pos, layer=1)
            elsewhere_sprite = _sprite_elsewhere()
            _add(stage, first_sprite, second_sprite, elsewhere_sprite)

            stage.click(pos, button=button)

            assert OWN_RELEASE_HANDLERS[button] == handler_name
            expected = _press_record(pos, button=button) + _release_record(pos, button=button)
            assert _record(first_sprite) == expected
            assert _record(second_sprite) == expected
            assert elsewhere_sprite.received == []

    @pytest.mark.parametrize(('handler_name', 'pos'), RELEASE_CASES.items(), ids=RELEASE_CASES)
    def test_no_error_with_no_collided_sprites(self, handler_name, pos, mocker):
        """A release whose press never reached the scene: nobody receives it, and nothing raises.

        A lone release, posted with no press, as the old test handed it.
        """
        with running_widgets() as stage:
            elsewhere_sprite = _sprite_elsewhere()
            _add(stage, elsewhere_sprite)
            release_handler = mocker.spy(stage.scene, handler_name)

            stage.mouse_up(pos, button=HANDLER_BUTTONS[handler_name])

            assert release_handler.call_count == 1
            assert elsewhere_sprite.received == []


@pytest.mark.draws_frames
class TestAPressReachesTheSpritesUnderIt:
    """Test the middle and right buttons' press handlers."""

    @pytest.mark.parametrize(('handler_name', 'pos'), PRESS_CASES.items(), ids=PRESS_CASES)
    def test_delegates_to_collided_sprites(self, handler_name, pos):
        """Every sprite under the pointer receives the event; one elsewhere does not."""
        button = HANDLER_BUTTONS[handler_name]
        with running_widgets() as stage:
            first_sprite = _sprite_around(pos)
            second_sprite = _sprite_around(pos, layer=1)
            elsewhere_sprite = _sprite_elsewhere()
            _add(stage, first_sprite, second_sprite, elsewhere_sprite)

            stage.mouse_down(pos, button=button)

            # Exactly the press's two parts: another button's handler called too fails it
            expected = _press_record(pos, button=button)
            assert OWN_PRESS_HANDLERS[button] == handler_name
            assert _record(first_sprite) == expected
            assert _record(second_sprite) == expected
            assert elsewhere_sprite.received == []

    @pytest.mark.parametrize(('handler_name', 'pos'), PRESS_CASES.items(), ids=PRESS_CASES)
    def test_no_error_with_no_collided_sprites(self, handler_name, pos, mocker):
        """Nothing under the pointer: nobody receives the event, and nothing raises."""
        with running_widgets() as stage:
            elsewhere_sprite = _sprite_elsewhere()
            _add(stage, elsewhere_sprite)
            press_handler = mocker.spy(stage.scene, handler_name)

            stage.mouse_down(pos, button=HANDLER_BUTTONS[handler_name])

            assert press_handler.call_count == 1
            assert elsewhere_sprite.received == []


class GenericPressTakingStage(WidgetStage):
    """The widget stage, taking every press's generic half itself and handing it to no sprite.

    As a game's own ``on_mouse_button_down_event`` does when it uses the press: the button's own
    handler, which the mouse manager calls next, then settles the focus.
    """

    def on_mouse_button_down_event(self, event: events.MouseButtonEvent) -> None:
        """Take the press, handing it to no sprite."""


@pytest.mark.draws_frames
class TestOnLeftMouseButtonDownEvent:
    """Test Scene.on_left_mouse_button_down_event() behavior.

    On a stage that takes each press's generic half itself, so the left handler is the one that
    settles the focus (the first of a press's handlers does: ``Scene._settle_focus_once``).
    """

    def test_click_away_from_focusable_sprites_unfocuses(self, mocker):
        """A click on nothing focusable takes focus from the focused sprite."""
        with running_widgets(scene_class=GenericPressTakingStage) as stage:
            focused_sprite = FocusedSprite()
            _add(stage, focused_sprite)
            left_press = mocker.spy(stage.scene, 'on_left_mouse_button_down_event')

            stage.mouse_down((100, 100))

            assert left_press.call_count == 1
            assert focused_sprite.is_active is False
            assert focused_sprite.focus_lost_count == 1

    def test_click_on_another_focusable_sprite_unfocuses(self):
        """A press on another focusable sprite takes the focus from the focused one."""
        with running_widgets(scene_class=GenericPressTakingStage) as stage:
            focused_sprite = FocusedSprite()
            focusable_sprite = _sprite_around((100, 100))
            focusable_sprite.focusable = True
            _add(stage, focused_sprite, focusable_sprite)

            stage.mouse_down((100, 100))

            assert focused_sprite.is_active is False
            assert focused_sprite.focus_lost_count == 1

    def test_delegates_to_sprites_with_handler(self):
        """The sprite under the pointer receives the click."""
        with running_widgets(scene_class=GenericPressTakingStage) as stage:
            clicked_sprite = _sprite_around((100, 100))
            elsewhere_sprite = _sprite_elsewhere()
            _add(stage, clicked_sprite, elsewhere_sprite)

            stage.mouse_down((100, 100))

            # The stage took the generic half: the left press is all the sprite gets
            left_press = _button_seen((100, 100), button=1, event_type=pygame.MOUSEBUTTONDOWN)
            assert _record(clicked_sprite) == [('on_left_mouse_button_down_event', left_press[0])]
            assert elsewhere_sprite.received == []

    def test_skips_sprites_without_handler(self):
        """A sprite under the pointer without the handler is skipped; the others still get it."""
        with running_widgets(scene_class=GenericPressTakingStage) as stage:
            plain_sprite = SpriteWithoutHandlers(rect=(90, 90, 20, 20))
            clicked_sprite = _sprite_around((100, 100), layer=1)
            _add(stage, plain_sprite, clicked_sprite)

            # Should not raise even though one sprite lacks the handler
            stage.mouse_down((100, 100))

            left_press = _button_seen((100, 100), button=1, event_type=pygame.MOUSEBUTTONDOWN)
            assert _record(clicked_sprite) == [('on_left_mouse_button_down_event', left_press[0])]


@pytest.mark.draws_frames
class TestOnMouseButtonDownEvent:
    """Test Scene.on_mouse_button_down_event() behavior (a left press reaches it first)."""

    def test_click_away_from_focusable_sprites_unfocuses(self, mocker):
        """A click on nothing focusable takes focus from the focused sprite."""
        with running_widgets() as stage:
            focused_sprite = FocusedSprite()
            _add(stage, focused_sprite)
            press = mocker.spy(stage.scene, 'on_mouse_button_down_event')

            stage.mouse_down((100, 100))

            assert press.call_count == 1
            assert focused_sprite.is_active is False
            assert focused_sprite.focus_lost_count == 1

    def test_click_on_another_focusable_sprite_unfocuses(self):
        """A press on another focusable sprite takes the focus from the focused one."""
        with running_widgets() as stage:
            focused_sprite = FocusedSprite()
            focusable_sprite = _sprite_around((100, 100))
            focusable_sprite.focusable = True
            _add(stage, focused_sprite, focusable_sprite)

            stage.mouse_down((100, 100))

            assert focused_sprite.is_active is False
            assert focused_sprite.focus_lost_count == 1

    def test_delegates_to_sprites_with_handler(self):
        """The sprite under the pointer receives the click."""
        with running_widgets() as stage:
            clicked_sprite = _sprite_around((100, 100))
            elsewhere_sprite = _sprite_elsewhere()
            _add(stage, clicked_sprite, elsewhere_sprite)

            stage.mouse_down((100, 100))

            assert _record(clicked_sprite) == _press_record((100, 100), button=1)
            assert elsewhere_sprite.received == []

    def test_skips_sprites_without_handler(self):
        """A sprite under the pointer without the handler is skipped; the others still get it."""
        with running_widgets() as stage:
            plain_sprite = SpriteWithoutHandlers(rect=(90, 90, 20, 20))
            clicked_sprite = _sprite_around((100, 100), layer=1)
            _add(stage, plain_sprite, clicked_sprite)

            # Should not raise even though one sprite lacks the handler
            stage.mouse_down((100, 100))

            assert _record(clicked_sprite) == _press_record((100, 100), button=1)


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


class DragGame(WidgetStage):
    """A plain stage: the sprite dragged, and a sprite beside it where a drag goes.

    The stage's backdrop takes every press over nothing, and the stage ignores a motion itself;
    both sprites note what they are handed.
    """

    NAME = 'Drag'

    def setup(self) -> None:
        """Make the sprites (the stage lays the backdrop)."""
        super().setup()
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
        left, middle, right = (int(held == button) for held in DRAG_AND_DROP_HANDLERS)
        with running_widgets(scene_class=DragGame) as stage:
            scene = stage.scene
            assert isinstance(scene, DragGame)
            stage.mouse_down(OVER_THE_DRAGGED_SPRITE, button=button)

            stage.move_mouse(dragged_to, buttons=(left, middle, right))
            stage.mouse_up(dragged_to, button=button)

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
    def test_a_clicked_sprite_removed_since_is_not_kept_after_the_next_press(self, button, caplog):
        """Clicked, removed, and the button pressed again elsewhere: nothing keeps the sprite.

        The engine's logging is quiet for the test: a captured log record's arguments hold the
        sprite too.
        """
        caplog.set_level(logging.CRITICAL, logger='game')
        with running_widgets(scene_class=DragGame) as stage:
            scene = stage.scene
            assert isinstance(scene, DragGame)
            clicked = DragRecordingSprite(
                *DRAGGED_SPRITE_RECT, name='Clicked', groups=scene.all_sprites
            )
            clicked_reference = weakref.ref(clicked)
            stage.mouse_down(OVER_THE_DRAGGED_SPRITE, button=button)
            stage.mouse_up(OVER_THE_DRAGGED_SPRITE, button=button)
            # No drag came, so no drop either
            assert clicked.noted == []
            clicked.kill()
            del clicked

            # Held, not yet let go of: its release would replace the note anyway
            stage.mouse_down(BESIDE_THE_DRAGGED_SPRITE, button=button)
            gc.collect()
            still_kept = clicked_reference() is not None
            stage.mouse_up(BESIDE_THE_DRAGGED_SPRITE, button=button)

        assert still_kept is False


class BareStage(WidgetStage):
    """The widget stage with no backdrop: a press beside the sprites goes to no sprite."""

    def setup(self) -> None:
        """Lay the backdrop, then take it away (the scene's default background shows)."""
        super().setup()
        self.backdrop.kill()


class LeftPressHandingStage(WidgetStage):
    """The widget stage, handing each left press itself to the sprites the test names.

    As a game that hands out presses itself does, through ``hand_press_to_sprites``, so their
    releases follow them.
    """

    def setup(self) -> None:
        """Start handing the left press to no sprite."""
        super().setup()
        self.left_press_goes_to: list[pygame.sprite.Sprite] = []

    def on_left_mouse_button_down_event(self, event: events.MouseButtonEvent) -> None:
        """Hand the press to the sprites named, noting them for its release."""
        self.hand_press_to_sprites(
            event=event,
            sprites=self.left_press_goes_to,
            press_handler='on_left_mouse_button_down_event',
            release_handler='on_left_mouse_button_up_event',
        )


@pytest.mark.draws_frames
class TestPointerCapture:
    """The sprites a press was handed to get its release, wherever it is; no other sprite does.

    bugs/2026-12-16-a-widget-pressed-and-let-go-elsewhere-stays-dragging.md. Through the real mouse
    manager, which calls the button's own handler, then the generic one.
    """

    @pytest.mark.parametrize('button', BUTTON_HANDLERS)
    def test_the_pressed_sprite_gets_the_release_let_go_of_elsewhere_once(self, button):
        with running_widgets() as stage:
            pressed = _capturing_sprite_around((100, 100))
            under_the_release = _capturing_sprite_around((300, 300))
            _add(stage, pressed, under_the_release)

            stage.mouse_down((100, 100), button=button)
            stage.mouse_up((300, 300), button=button)

            assert _releases(pressed) == [BUTTON_HANDLERS[button], 'on_mouse_button_up_event']
            assert under_the_release.received == []

    @pytest.mark.parametrize('button', BUTTON_HANDLERS)
    def test_a_release_whose_press_went_to_no_sprite_is_reported(self, button):
        """It goes to the stub, as a release over nothing did: the sprite under it gets nothing."""
        with running_widgets(scene_class=BareStage) as stage:
            under_the_release = _capturing_sprite_around((300, 300))
            _add(stage, under_the_release)
            stage.mouse_down((100, 100), button=button)

            with pytest.raises(UnhandledEventError):
                stage.mouse_up((300, 300), button=button)

            assert under_the_release.received == []

    @pytest.mark.parametrize('button', BUTTON_HANDLERS)
    def test_a_release_whose_press_never_reached_the_scene_goes_nowhere_quietly(
        self, button, mocker
    ):
        """No sprite gets it, even over one, and nothing is reported (the owner, 2026-12-17)."""
        with running_widgets(scene_class=BareStage) as stage:
            under_the_release = _capturing_sprite_around((300, 300))
            _add(stage, under_the_release)
            release = mocker.spy(stage.scene, 'on_mouse_button_up_event')

            stage.mouse_up((300, 300), button=button)

            assert release.call_count == 1
            assert under_the_release.received == []

    def test_a_sprite_removed_before_the_release_gets_none_and_a_hidden_one_does(self):
        with running_widgets() as stage:
            removed = _capturing_sprite_around((100, 100))
            hidden = _capturing_sprite_around((100, 100), layer=1)
            _add(stage, removed, hidden)
            stage.mouse_down((100, 100))

            stage.scene.all_sprites.remove(removed)
            hidden.visible = 0
            stage.mouse_up((300, 300))

            assert _releases(removed) == []
            assert _releases(hidden) == [
                'on_left_mouse_button_up_event',
                'on_mouse_button_up_event',
            ]

    def test_a_sprite_one_release_removes_gets_none_of_it(self):
        """The first sprite's release handler removes the second: the second gets no release."""
        with running_widgets() as stage:
            second = _capturing_sprite_around((100, 100), layer=1)
            first = RemovingSprite(rect=(90, 90, 20, 20), removes=second)
            _add(stage, first, second)
            stage.mouse_down((100, 100))

            stage.mouse_up((100, 100))

            assert _releases(first) == ['on_left_mouse_button_up_event', 'on_mouse_button_up_event']
            assert _releases(second) == []

    def test_each_button_releases_its_own_press(self):
        """Left held on one sprite, right pressed and let go on another: each its own release."""
        with running_widgets() as stage:
            left_one = _capturing_sprite_around((100, 100))
            right_one = _capturing_sprite_around((300, 300))
            _add(stage, left_one, right_one)

            stage.mouse_down((100, 100), button=1)
            stage.mouse_down((300, 300), button=3)
            stage.mouse_up((100, 100), button=3)
            stage.mouse_up((300, 300), button=1)

            assert _releases(left_one) == [
                'on_left_mouse_button_up_event',
                'on_mouse_button_up_event',
            ]
            assert _releases(right_one) == [
                'on_right_mouse_button_up_event',
                'on_mouse_button_up_event',
            ]

    def test_a_press_the_scene_hands_out_itself_is_captured_too(self):
        """A scene that overrides a press handler hands the press out through the same record."""
        with running_widgets(scene_class=LeftPressHandingStage) as stage:
            scene = stage.scene
            assert isinstance(scene, LeftPressHandingStage)
            pressed = _capturing_sprite_around((100, 100))
            under_the_release = _capturing_sprite_around((300, 300))
            _add(stage, pressed, under_the_release)
            scene.left_press_goes_to = [pressed]

            stage.mouse_down((100, 100))
            stage.mouse_up((300, 300))

            assert _calls(pressed, 'on_left_mouse_button_down_event') == _button_seen(
                (100, 100), button=1, event_type=pygame.MOUSEBUTTONDOWN
            )
            assert [name for name in _releases(pressed) if '_left_' in name] == [
                'on_left_mouse_button_up_event'
            ]
            assert under_the_release.received == []


# Where the sprite under test is, and a point beside it
OVER_THE_SPRITE = (100, 100)
BESIDE_THE_SPRITE = (300, 300)
SPRITE_RECT = (90, 90, 20, 20)
# Left, middle and right, the wheel's two (SDL sends a notch as a press and release too), then the
# side buttons
EVERY_MOUSE_BUTTON = (1, 2, 3, 4, 5, 6, 7, 8)


class QuietStage(WidgetStage):
    """A stage that ignores the mouse events no sprite is offered, so none is unhandled."""

    def on_mouse_button_up_event(self, event):
        """Ignore the generic release."""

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


def _give_an_image(sprite: pygame.sprite.Sprite) -> None:
    """Give a sprite made with no image one, so a running game's group can draw it."""
    if getattr(sprite, 'image', None) is None:
        sprite.image = pygame.Surface(SPRITE_RECT[2:])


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

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('button', EVERY_MOUSE_BUTTON)
    @pytest.mark.parametrize('make_sprite', SPRITE_MAKERS.values(), ids=SPRITE_MAKERS.keys())
    def test_every_mouse_event_over_it_is_taken_or_ignored(self, make_sprite, button):
        """Move on, press, drag, let go (the release and the drop), turn the wheel, move off."""
        with running_widgets(scene_class=QuietStage) as stage:
            sprite = make_sprite()
            _give_an_image(sprite)
            sprite.rect = pygame.Rect(SPRITE_RECT)
            _add(stage, sprite)
            # Really under the pointer, whatever the mouse is told
            assert sprite.rect.collidepoint(OVER_THE_SPRITE)

            stage.move_mouse(OVER_THE_SPRITE)
            stage.mouse_down(OVER_THE_SPRITE, button=button)
            stage.run_frame(
                pygame.event.Event(
                    pygame.MOUSEMOTION, pos=OVER_THE_SPRITE, rel=(0, 0), buttons=(0, 0, 0)
                )
            )
            stage.mouse_up(OVER_THE_SPRITE, button=button)
            stage.turn_wheel(notches=1, at=OVER_THE_SPRITE)
            stage.move_mouse(BESIDE_THE_SPRITE)

            assert (
                sprite in stage.scene.sprites_at_position(pos=OVER_THE_SPRITE)
            ) is takes_mouse_events(sprite)

    @pytest.mark.parametrize('make_sprite', SPRITE_MAKERS.values(), ids=SPRITE_MAKERS.keys())
    def test_only_a_sprite_with_mouse_handlers_is_hit(self, make_sprite):
        """The engine's sprites are found under the pointer; pygame's own and a ghost never are."""
        scene = Scene()
        sprite = make_sprite()
        sprite.rect = pygame.Rect(SPRITE_RECT)
        scene.all_sprites.add(sprite)

        expected = [sprite] if isinstance(sprite, RootSprite) else []
        assert scene.sprites_at_position(pos=OVER_THE_SPRITE) == expected

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('handler_name', SPRITE_MOUSE_HANDLERS)
    def test_each_scene_handler_passes_over_a_sprite_with_no_handlers(self, handler_name):
        """Each handler alone: in a whole gesture, the first one to raise would hide the rest.

        Each is reached by the input that reaches it: a press, a click (the release), a press and
        drag (the drag), or a drag let go of (the drop), with its own button.
        """
        button = HANDLER_BUTTONS[handler_name]
        with running_widgets() as stage:
            sprite_below = _sprite_around(OVER_THE_SPRITE, layer=-1)
            _add(stage, SpriteWithoutHandlers(rect=SPRITE_RECT), sprite_below)

            if 'drag' in handler_name:
                _press_and_drag(stage, OVER_THE_SPRITE, button=button)
                expected = _drag_seen(OVER_THE_SPRITE, button=button)
                whole_gesture = _press_record(OVER_THE_SPRITE, button=button) + _drag_record(
                    OVER_THE_SPRITE, button=button
                )
            elif 'drop' in handler_name:
                _drag_and_drop(stage, OVER_THE_SPRITE, button=button)
                expected = _drop_seen(OVER_THE_SPRITE, button=button)
                whole_gesture = _whole_drag_and_drop(OVER_THE_SPRITE, button=button)
            elif '_up_' in handler_name:
                stage.click(OVER_THE_SPRITE, button=button)
                expected = _button_seen(
                    OVER_THE_SPRITE, button=button, event_type=pygame.MOUSEBUTTONUP
                )
                whole_gesture = _press_record(OVER_THE_SPRITE, button=button) + _release_record(
                    OVER_THE_SPRITE, button=button
                )
            else:
                stage.mouse_down(OVER_THE_SPRITE, button=button)
                expected = _button_seen(
                    OVER_THE_SPRITE, button=button, event_type=pygame.MOUSEBUTTONDOWN
                )
                whole_gesture = _press_record(OVER_THE_SPRITE, button=button)

            assert _calls(sprite_below, handler_name) == expected
            assert _record(sprite_below) == whole_gesture

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        'handler_name', ['on_mouse_button_down_event', 'on_left_mouse_button_down_event']
    )
    def test_a_press_skips_a_sprite_that_handles_only_other_mouse_events(self, handler_name):
        """A sprite with some mouse handlers is hit; a press handler it lacks is not called."""

        class MotionOnlySprite(SpriteWithoutHandlers):
            """Handles the motion, and no press."""

            def on_mouse_motion_event(self, event):
                """Take the motion."""

        with running_widgets() as stage:
            motion_sprite = MotionOnlySprite(rect=SPRITE_RECT)
            clicked_sprite = _sprite_around(OVER_THE_SPRITE, layer=1)
            _add(stage, motion_sprite, clicked_sprite)
            assert [
                sprite
                for sprite in stage.scene.sprites_at_position(pos=OVER_THE_SPRITE)
                if sprite is not stage.scene.backdrop
            ] == [motion_sprite, clicked_sprite]

            stage.mouse_down(OVER_THE_SPRITE)

            assert _calls(clicked_sprite, handler_name) == _button_seen(
                OVER_THE_SPRITE, button=1, event_type=pygame.MOUSEBUTTONDOWN
            )
            assert _record(clicked_sprite) == _press_record(OVER_THE_SPRITE, button=1)

    @pytest.mark.draws_frames
    def test_a_ghost_over_a_sprite_takes_nothing_from_it(self):
        """The left drag goes to the sprites under the press: one below a ghost still gets it."""
        with running_widgets() as stage:
            dragged_sprite = _sprite_around(OVER_THE_SPRITE)
            ghost = _ghost()
            stage.scene.all_sprites.add(dragged_sprite)
            stage.scene.all_sprites.add(ghost, layer=1)
            stage.run_frame()
            # Its one sample puts it over the sprite; the engine owns where it is drawn
            assert ghost.rect == pygame.Rect(SPRITE_RECT)

            _press_and_drag(stage, OVER_THE_SPRITE, button=1)

            assert _calls(dragged_sprite, 'on_left_mouse_drag_event') == _drag_seen(
                OVER_THE_SPRITE, button=1
            )
            assert _record(dragged_sprite) == _press_record(
                OVER_THE_SPRITE, button=1
            ) + _drag_record(OVER_THE_SPRITE, button=1)


@pytest.mark.draws_frames
def test_a_release_skips_a_sprite_that_handles_only_other_mouse_events(mocker):
    """The generic release skips a sprite under the pointer that has handlers, but not that one.

    A lone release of button 4, as the old test handed it.
    """

    class MotionOnlySprite(SpriteWithoutHandlers):
        """Handles the motion, and no release."""

        def on_mouse_motion_event(self, event):
            """Take the motion."""

    with running_widgets() as stage:
        motion_sprite = MotionOnlySprite(rect=SPRITE_RECT)
        _add(stage, motion_sprite)
        release = mocker.spy(stage.scene, 'on_mouse_button_up_event')

        stage.mouse_up(OVER_THE_SPRITE, button=4)

        assert release.call_count == 1
        assert motion_sprite in stage.scene.sprites_at_position(pos=OVER_THE_SPRITE)


@pytest.mark.draws_frames
def test_a_release_skips_a_pressed_sprite_that_handles_only_other_mouse_events(mocker):
    """A left click over a sprite with no release handler: its release is handed it, and skips it.

    The press over the sprite notes it, so the release goes to it (pointer capture): the scene
    calls only the release handlers it has, and it has none.
    """

    class MotionOnlySprite(SpriteWithoutHandlers):
        """Handles the motion, and no release."""

        def on_mouse_motion_event(self, event):
            """Take the motion."""

    with running_widgets() as stage:
        motion_sprite = MotionOnlySprite(rect=SPRITE_RECT)
        _add(stage, motion_sprite)
        release = mocker.spy(stage.scene, 'on_mouse_button_up_event')
        handed_out = mocker.spy(stage.scene, 'hand_release_to_pressed_sprites')

        stage.click(OVER_THE_SPRITE, button=1)

        assert release.call_count == 1
        # The left release and the generic one were each handed to the pressed sprite
        assert [motion_sprite in noted for noted in handed_out.spy_return_list] == [True, True]


@pytest.mark.draws_frames
@pytest.mark.parametrize('button', [1, 2, 3])
def test_a_drag_and_drop_skip_a_pressed_sprite_that_handles_only_other_mouse_events(button):
    """A drag and drop of each button over a sprite with only a motion handler raises nothing.

    The press notes the sprite (it has a mouse handler, so it is under the pointer), so the drag
    and the drop go to it (pointer capture): the scene calls only the handlers it has
    (bugs/2026-12-18-a-plain-pygame-sprite-in-a-running-scene-crashes-the-frame.md). The sprite
    below, with every handler, gets them all.
    """

    class MotionOnlySprite(SpriteWithoutHandlers):
        """Handles the motion, and no press, drag, drop or release."""

        def on_mouse_motion_event(self, event):
            """Take the motion."""

    with running_widgets() as stage:
        sprite_below = _sprite_around(OVER_THE_SPRITE, layer=-1)
        _add(stage, MotionOnlySprite(rect=SPRITE_RECT), sprite_below)

        _drag_and_drop(stage, OVER_THE_SPRITE, button=button)

        assert _record(sprite_below) == _whole_drag_and_drop(OVER_THE_SPRITE, button=button)


class WheelClaimingSprite(SpriteWithoutHandlers):
    """pygame's own sprite that says it scrolls, with a motion handler and no wheel handler."""

    TAKES_MOUSE_WHEEL = True

    def on_mouse_motion_event(self, event):
        """Take the motion."""


@pytest.mark.draws_frames
def test_a_wheel_turn_over_a_sprite_that_claims_it_but_has_no_handler_raises_nothing():
    """The wheel goes to the topmost sprite that scrolls; one without the handler is passed over.

    The mouse manager asks the sprite before calling it (glitchygames/sprite_calls.py), as for
    every other handler; the scene is handed no turn, as the wheel went to a sprite.
    """
    with running_widgets(scene_class=QuietStage) as stage:
        claiming_sprite = WheelClaimingSprite(rect=SPRITE_RECT)
        _add(stage, claiming_sprite)

        stage.turn_wheel(notches=1, at=OVER_THE_SPRITE)

        assert claiming_sprite in stage.scene.sprites_at_position(pos=OVER_THE_SPRITE)


class SpriteThatRemovesAnother(MouseSprite):
    """A sprite whose chosen handler removes another sprite from every group (a dialog closing)."""

    def __init__(self, *, rect: tuple[int, int, int, int], layer: int = 0):
        """Make the sprite; ``victim`` and ``removing_in`` are set by the test."""
        super().__init__(rect=rect, layer=layer)
        self.victim: MouseSprite | None = None
        self.removing_in: str | None = None


def _make_remover(handler_name: str):
    """Return a SpriteThatRemovesAnother method that records the call, then removes its victim.

    Returns:
        Callable: The method.

    """
    record = _make_recorder(handler_name)

    def remove_the_victim(self, *arguments):
        record(self, *arguments)
        if self.removing_in == handler_name and self.victim is not None:
            self.victim.kill()

    remove_the_victim.__name__ = handler_name
    remove_the_victim.__doc__ = f'Record the {handler_name} call, then remove the victim.'
    return remove_the_victim


for _handler_name in (*SPRITE_MOUSE_HANDLERS, 'on_mouse_button_up_event'):
    setattr(SpriteThatRemovesAnother, _handler_name, _make_remover(_handler_name))


@pytest.mark.draws_frames
@pytest.mark.parametrize('handler_name', SPRITE_MOUSE_HANDLERS)
def test_a_sprite_removed_during_a_mouse_dispatch_gets_no_more_of_that_event(handler_name):
    """A click that closes a dialog does not reach the dialog's buttons later in the same event.

    Every press, drag and drop is handed to a list of sprites made when the event began; the
    sprite first in it removes the second while handling the event, and the second, no longer in
    the scene, must not get it (the owner, 2026-12-28: removed means skipped, as for collisions).
    The remover is lower, so it is handed the event first.
    """
    button = HANDLER_BUTTONS[handler_name]
    with running_widgets() as stage:
        remover = SpriteThatRemovesAnother(rect=SPRITE_RECT, layer=0)
        victim = MouseSprite(rect=SPRITE_RECT, layer=1)
        remover.victim = victim
        remover.removing_in = handler_name
        _add(stage, remover, victim)
        under = stage.scene.sprites_at_position(pos=OVER_THE_SPRITE)
        assert under[-2:] == [remover, victim]

        _drag_and_drop(stage, OVER_THE_SPRITE, button=button)

        # The remover was handed the event, so the removal happened
        assert _calls(remover, handler_name) != []
        assert not victim.alive()
        assert _calls(victim, handler_name) == []


class SpriteThatPutsAnotherBack(MouseSprite):
    """A sprite whose press takes another out of the scene and puts it back, within the handler."""

    def __init__(self, *, rect: tuple[int, int, int, int], layer: int = 0):
        """Make the sprite; ``other`` is set by the test."""
        super().__init__(rect=rect, layer=layer)
        self.other: MouseSprite | None = None

    def on_left_mouse_button_down_event(self, event):
        """Note the press, then remove and re-add the other sprite."""
        self.received.append(('on_left_mouse_button_down_event', (event,)))
        other = required(self.other, what='the other sprite')
        groups = other.groups()
        other.kill()
        other.add(*groups)


@pytest.mark.draws_frames
def test_a_sprite_removed_and_added_back_during_a_dispatch_still_gets_the_event():
    """Removed then re-added before its turn: it is in the scene when reached, so it gets it."""
    with running_widgets() as stage:
        mover = SpriteThatPutsAnotherBack(rect=SPRITE_RECT, layer=0)
        other = MouseSprite(rect=SPRITE_RECT, layer=1)
        mover.other = other
        _add(stage, mover, other)

        stage.mouse_down(OVER_THE_SPRITE, button=1)

        assert _calls(other, 'on_left_mouse_button_down_event') != []


class FocusedSpriteThatRemovesAnother(MouseSprite):
    """A focused sprite whose loss of focus removes another sprite (a text box closing a panel)."""

    def __init__(self, *, rect: tuple[int, int, int, int], layer: int = 0):
        """Make the sprite, focused; ``victim`` is set by the test."""
        super().__init__(rect=rect, layer=layer)
        self.is_active = True
        self.victim: FocusedSpriteThatRemovesAnother | None = None
        self.focus_losses = 0

    def on_focus_lost(self):
        """Note the loss and remove the victim."""
        self.focus_losses += 1
        if self.victim is not None:
            self.victim.kill()


@pytest.mark.draws_frames
def test_a_focused_sprite_removed_while_the_focus_is_taken_is_not_told_it_lost_it():
    """A press elsewhere takes the focus from each focused sprite in turn.

    The first one's loss removes the second, which is then no longer in the scene and is told
    nothing (removed means skipped, the owner, 2026-12-28).
    """
    with running_widgets() as stage:
        first = FocusedSpriteThatRemovesAnother(rect=SPRITE_RECT, layer=0)
        second = FocusedSpriteThatRemovesAnother(rect=SPRITE_RECT, layer=1)
        first.victim = second
        _add(stage, first, second)

        stage.mouse_down(BESIDE_THE_SPRITE, button=1)

        assert first.focus_losses == 1
        assert not second.alive()
        assert second.focus_losses == 0
