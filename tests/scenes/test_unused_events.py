"""Tests for the events built-in scenes ignore on purpose (glitchygames/scenes/unused_events.py)."""

from types import MappingProxyType
from typing import Self, override

import pygame
import pytest

from glitchygames import events
from glitchygames.scenes import Scene, unused_events
from glitchygames.scenes.unused_events import (
    IGNORED_BY_BUILT_IN_SCENES,
    IGNORED_EVENT_REASON_ATTRIBUTE,
    ignores_unused_events,
    is_event_stub,
)
from glitchygames.ui.dialogs import InputConfirmationDialogScene, SaveDialogScene
from tests.scenes.builtin_scenes.test_builtin_scenes_handle_every_event import (
    ENGINE_SCENE_CLASSES,
)


def _first_real_definition(*, scene_class: type, handler_name: str) -> type:
    """Return the nearest class defining the handler, passing over the ignoring no-ops.

    Returns:
        The class.

    Raises:
        AssertionError: If no class defines it (a broken test set-up).

    """
    for defining_class in scene_class.__mro__:
        handler = defining_class.__dict__.get(handler_name)
        if handler is not None and not hasattr(handler, IGNORED_EVENT_REASON_ATTRIBUTE):
            return defining_class
    message = f'{scene_class.__name__} has no {handler_name}'
    raise AssertionError(message)


@pytest.mark.parametrize('scene_name', sorted(ENGINE_SCENE_CLASSES))
@pytest.mark.parametrize('handler_name', sorted(IGNORED_BY_BUILT_IN_SCENES))
def test_a_built_in_scene_ignores_only_what_it_would_leave_unhandled(scene_name, handler_name):
    """Each ignoring no-op stands where a base stub was: a scene's own handler is never replaced."""
    scene_class = ENGINE_SCENE_CLASSES[scene_name]
    handler = getattr(scene_class, handler_name)
    underneath = _first_real_definition(scene_class=scene_class, handler_name=handler_name)
    is_stub_underneath = underneath.__name__.endswith('EventStubs')

    assert hasattr(handler, IGNORED_EVENT_REASON_ATTRIBUTE) is is_stub_underneath


def test_a_dialogs_own_mouse_release_is_kept():
    """The input dialogs act on a mouse release: theirs stays, the table's no-op is elsewhere."""
    for dialog_class in (InputConfirmationDialogScene, SaveDialogScene):
        handler = dialog_class.on_mouse_button_up_event
        assert handler is InputConfirmationDialogScene.__dict__['on_mouse_button_up_event']
        assert not hasattr(handler, IGNORED_EVENT_REASON_ATTRIBUTE)


def test_a_decorated_scene_keeps_its_own_handler_and_ignores_the_rest():
    """A scene that scrolls keeps its wheel handler, which runs; a stick motion is ignored.

    The scene's flag is on, so the base stub, had it stayed, would raise.
    """

    class ScrollingScene(Scene):
        """A scene with its own wheel handler."""

        def __init__(self: Self) -> None:
            """Start with nothing scrolled."""
            super().__init__(options={'debug_events': False, 'no_unhandled_events': True})
            self.wheel_events: list[events.HashableEvent] = []

        @override
        def on_mouse_wheel_event(self: Self, event: events.MouseWheelEvent) -> None:
            """Note the event."""
            self.wheel_events.append(event)

    decorated = ignores_unused_events(ScrollingScene)
    scene = decorated()
    wheel = events.MouseWheelEvent(pygame.MOUSEWHEEL, x=0, y=1, flipped=False)

    scene.on_mouse_wheel_event(wheel)
    scene.on_joy_axis_motion_event(
        events.JoyAxisEvent(pygame.JOYAXISMOTION, instance_id=0, axis=0, value=0.5)
    )

    assert decorated is ScrollingScene
    assert scene.wheel_events == [wheel]
    assert (
        getattr(ScrollingScene.on_joy_axis_motion_event, IGNORED_EVENT_REASON_ATTRIBUTE)
        == (IGNORED_BY_BUILT_IN_SCENES['on_joy_axis_motion_event'])
    )


def test_an_undecorated_scene_still_reports_what_it_leaves_unhandled():
    """The safety net is untouched for a game's own scenes: Scene is never decorated."""
    scene = Scene(options={'debug_events': False, 'no_unhandled_events': True})

    with pytest.raises(events.UnhandledEventError):
        scene.on_joy_axis_motion_event(
            events.JoyAxisEvent(pygame.JOYAXISMOTION, instance_id=0, axis=0, value=0.5)
        )


def test_a_table_entry_no_class_defines_is_refused(mocker):
    """A misspelled handler in the table fails as the scene class is decorated, not silently."""
    mocker.patch.object(
        unused_events,
        'IGNORED_BY_BUILT_IN_SCENES',
        MappingProxyType({'on_joy_axes_motion_event': 'misspelled'}),
    )

    class AnyScene(Scene):
        """A scene to decorate."""

    with pytest.raises(AttributeError, match='AnyScene has no handler on_joy_axes_motion_event'):
        ignores_unused_events(AnyScene)


def test_is_event_stub_tells_a_stub_from_a_handler():
    """Scene's own audio handler is a handler; its stick handler is the base stub."""
    assert is_event_stub(scene_class=Scene, handler_name='on_joy_axis_motion_event') is True
    assert is_event_stub(scene_class=Scene, handler_name='on_audio_device_added_event') is False
