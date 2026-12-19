"""Tests for BuiltInScene, the engine scenes' base (glitchygames/scenes/builtin_scene.py)."""

import inspect
from typing import TYPE_CHECKING

import pygame
import pytest

from glitchygames import events
from glitchygames.scenes import Scene
from glitchygames.scenes.builtin_scene import BuiltInScene
from glitchygames.ui.dialogs import InputConfirmationDialogScene, SaveDialogScene
from tests.input.stand_in_devices import STAND_IN_STICK
from tests.scenes.builtin_scenes.test_builtin_scenes_handle_every_event import (
    ENGINE_SCENE_CLASSES,
)
from tests.ui.running_widgets_support import WidgetStage, running_widgets

if TYPE_CHECKING:
    from collections.abc import Callable

# Every event handler BuiltInScene declares: each one ignores its event on purpose
IGNORED_HANDLER_NAMES = sorted(
    name for name in vars(BuiltInScene) if name.startswith('on_') and name.endswith('_event')
)

# The one that stands over a handler Scene has, on purpose: Scene hands a release to the sprites
# under it and reports one over nothing, and a click beside a built-in scene's widgets is nothing
# to report (the owner, 2026-12-16)
IGNORED_OVER_A_REAL_HANDLER = 'on_mouse_button_up_event'
HANDLER_NAMES_OVER_A_STUB = [
    name for name in IGNORED_HANDLER_NAMES if name != IGNORED_OVER_A_REAL_HANDLER
]


def _what_scene_falls_through_to(handler_name: str) -> type:
    """Return the class ``Scene`` answers the handler from, nearest first.

    Returns:
        The class.

    Raises:
        AssertionError: If ``Scene`` has no such handler (BuiltInScene overrides nothing).

    """
    for defining_class in Scene.__mro__:
        if handler_name in vars(defining_class):
            return defining_class
    message = f'Scene has no {handler_name} for BuiltInScene to override'
    raise AssertionError(message)


def _nearest_definer(owner: type, handler_name: str) -> type:
    """Return the class an owner answers the handler from, nearest first.

    Returns:
        The class.

    Raises:
        AssertionError: If no class of the owner's has the handler.

    """
    for defining_class in owner.__mro__:
        if handler_name in vars(defining_class):
            return defining_class
    message = f'{owner.__name__} has no {handler_name}'
    raise AssertionError(message)


def _parameters(handler: Callable[..., object]) -> list[tuple[str, object, object]]:
    """Return a handler's parameters as names, kinds and defaults (annotations aside).

    Returns:
        The parameters, in order.

    """
    return [
        (parameter.name, parameter.kind, parameter.default)
        for parameter in inspect.signature(handler).parameters.values()
    ]


def test_built_in_scene_ignores_some_events():
    """The base declares its ignored handlers as methods, so the list is its own methods."""
    assert IGNORED_HANDLER_NAMES


@pytest.mark.parametrize('handler_name', HANDLER_NAMES_OVER_A_STUB)
def test_each_ignored_handler_replaces_a_stub_scene_falls_through_to(handler_name):
    """Each one stands over a base stub, never over a handler Scene has (or gains later)."""
    stub_class = _what_scene_falls_through_to(handler_name)

    assert stub_class.__module__.startswith('glitchygames.events.'), stub_class
    assert stub_class.__name__.endswith('EventStubs'), stub_class
    assert _parameters(getattr(BuiltInScene, handler_name)) == _parameters(
        getattr(stub_class, handler_name)
    )


def test_the_release_is_the_only_handler_of_scenes_that_is_ignored():
    """The exception above is still needed: Scene has the handler, and BuiltInScene ignores it."""
    assert _what_scene_falls_through_to(IGNORED_OVER_A_REAL_HANDLER) is Scene
    assert IGNORED_OVER_A_REAL_HANDLER in IGNORED_HANDLER_NAMES


@pytest.mark.parametrize('handler_name', IGNORED_HANDLER_NAMES)
def test_each_ignored_handler_says_why_in_one_line(handler_name):
    """The reason an event is ignored is the handler's one-line docstring."""
    docstring = inspect.getdoc(getattr(BuiltInScene, handler_name))

    assert docstring
    assert '\n' not in docstring


@pytest.mark.parametrize('scene_name', sorted(ENGINE_SCENE_CLASSES))
def test_every_engine_scene_stands_on_built_in_scene(scene_name):
    """Each scene the engine defines is a BuiltInScene: none falls back on the stubs."""
    assert issubclass(ENGINE_SCENE_CLASSES[scene_name], BuiltInScene)


@pytest.mark.parametrize('dialog_class', [InputConfirmationDialogScene, SaveDialogScene])
def test_a_dialogs_own_mouse_release_is_kept(dialog_class):
    """The input dialogs act on a mouse release: theirs overrides the base's no-op.

    Read from the classes' own method tables, nearest first, as the tests above read them.
    """
    assert _nearest_definer(dialog_class, IGNORED_OVER_A_REAL_HANDLER) is (
        InputConfirmationDialogScene
    )
    assert (
        vars(InputConfirmationDialogScene)[IGNORED_OVER_A_REAL_HANDLER]
        is not vars(BuiltInScene)[IGNORED_OVER_A_REAL_HANDLER]
    )


class BuiltInStage(WidgetStage, BuiltInScene):
    """The widget stage standing on BuiltInScene, as the engine's own scenes do."""


def _stick_tilted() -> pygame.event.Event:
    """Return the stand-in stick's first axis tilted halfway, as SDL reports it.

    Returns:
        The JOYAXISMOTION event.

    """
    return pygame.event.Event(
        pygame.JOYAXISMOTION, instance_id=STAND_IN_STICK.instance_id, axis=0, value=0.5
    )


def test_a_game_scene_still_reports_what_it_leaves_unhandled():
    """The safety net is untouched for a game's own scenes, which stand on Scene.

    The running stage, a plain Scene, runs with the flag on (as every game a test runs does).
    The frame raises before it presents: nothing is drawn.
    """
    with (
        running_widgets(stand_in_devices=[STAND_IN_STICK]) as stage,
        pytest.raises(events.UnhandledEventError, match='JoyAxisMotion'),
    ):
        stage.run_frame(_stick_tilted())


@pytest.mark.draws_frames
def test_a_built_in_scene_takes_an_ignored_event_silently(mocker):
    """With the flag on, the base's no-op raises nothing where Scene's stub would."""
    with running_widgets(scene_class=BuiltInStage, stand_in_devices=[STAND_IN_STICK]) as stage:
        axis_handler = mocker.spy(stage.scene, 'on_joy_axis_motion_event')

        stage.run_frame(_stick_tilted())

        assert axis_handler.call_count == 1
