"""Clean up the widgets a test leaves holding the input focus, as a scene's cleanup would.

A widget that takes the focus holds SDL's key repeat and text input until it lets go
(glitchygames/ui/input_settings.py). A test that builds a dialog or a text box and ends with it
focused stands for a scene that ends: its cleanup deactivates the widget. The harness fails a test
that ends with a widget still holding the focus (tests/leaked_state_guard.py), so a test class
that opens such widgets asks for a fixture built on ``widgets_let_go_of_the_focus``.

It must not hide a scene whose cleanup forgot to let go, and it patches nothing (a patch of a
scene's ``cleanup`` made by a test, a ``mocker`` or a ``monkeypatch`` stays as it was). At the end
it finds each held widget's scene through the ``parent`` chain and runs that scene's own
``cleanup()``, once per scene, as the scene manager would. A widget still holding the focus after
that fails, naming it (everything is put back first, so the next test starts clean). A widget with
no scene in its ``parent`` chain is let go of with its own ``deactivate()``. A test of the
hand-back itself does not use it: it asserts the game's settings before the test ends.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from glitchygames.scenes.scene import Scene
from glitchygames.ui.input_settings import (
    held_input_focus_names,
    held_input_focus_widgets,
    release_input_focus,
)

if TYPE_CHECKING:
    from collections.abc import Generator


class InputFocusLeftHeldError(AssertionError):
    """A scene's cleanup ran and a widget of it still holds the input focus."""


def _scene_of(*, widget: object) -> Scene | None:
    """Follow ``parent`` from the widget to the scene it belongs to.

    Returns:
        The scene, or None when no ``parent`` chain leads to one.

    """
    seen: set[int] = set()
    current: object | None = widget
    while current is not None and id(current) not in seen:
        if isinstance(current, Scene):
            return current
        seen.add(id(current))
        current = getattr(current, 'parent', None)
    return None


def widgets_let_go_of_the_focus() -> Generator[None]:
    """Run a test, then clean up the scenes of the widgets still holding the focus.

    Yields:
        None, while the test runs.

    Raises:
        InputFocusLeftHeldError: A widget still holds the focus after its scene's cleanup.

    """
    yield
    scenes: list[Scene] = []
    without_a_scene: list[object] = []
    for widget in held_input_focus_widgets():
        scene = _scene_of(widget=widget)
        if scene is None:
            without_a_scene.append(widget)
        elif not any(scene is known for known in scenes):
            scenes.append(scene)
    for scene in scenes:
        scene.cleanup()
    for widget in without_a_scene:
        _let_go(widget=widget)
    forgotten = held_input_focus_names()
    for widget in held_input_focus_widgets():
        _let_go(widget=widget)
    if forgotten:
        message = (
            f'the input focus was still held after its scene cleaned up: {", ".join(forgotten)} '
            "(the scene's cleanup() must deactivate it)"
        )
        raise InputFocusLeftHeldError(message)


def _let_go(*, widget: object) -> None:
    """Deactivate the widget by its own method, else release its hold."""
    deactivate = getattr(widget, 'deactivate', None)
    if deactivate is None:
        release_input_focus(holder=widget)
    else:
        deactivate()
