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

A widget that takes the focus back after its scene handed over fails too, naming the widget and
the scene. The scene manager cleaned that scene up during the test, and in a game it does so only
once: key repeat and text input would stay on in the next scene. The scene says so itself
(``Scene.is_cleaned_up``, which the scene manager keeps). A scene set up again by the scene manager
(a dialog reopened, a scene returned to), one that is active, and one waiting behind a pause screen
may hold the focus. Only the scene manager's own calls count: a ``cleanup()`` or a ``setup()``
that a test calls itself is not seen, so a test of a scene's end switches scenes as a game does.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from glitchygames.scenes.scene import Scene
from glitchygames.ui.input_settings import (
    held_input_focus_names,
    held_input_focus_widgets,
    holds_input_focus,
    release_input_focus,
)

if TYPE_CHECKING:
    from collections.abc import Generator


class InputFocusLeftHeldError(AssertionError):
    """A scene's cleanup ran and a widget of it still holds the input focus, or took it back."""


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


def _held_widgets_of_gone_scenes() -> list[tuple[object, str]]:
    """Find the widgets holding the focus whose scene no cleanup would follow for in a game.

    Returns:
        Each widget whose scene the scene manager cleaned up and has not brought back, with a
        name for it and its scene.

    """
    found: list[tuple[object, str]] = []
    widgets = held_input_focus_widgets()
    for widget, name in zip(widgets, held_input_focus_names(), strict=True):
        scene = _scene_of(widget=widget)
        if (
            scene is not None
            and scene.is_cleaned_up
            and scene.scene_manager.active_scene is not scene
        ):
            found.append((widget, f'{name} of {scene.name}'))
    return found


def widgets_let_go_of_the_focus() -> Generator[None]:
    """Run a test, then clean up the scenes of the widgets still holding the focus.

    Yields:
        None, while the test runs.

    Raises:
        InputFocusLeftHeldError: A widget still holds the focus after its scene's cleanup, or
            took it back after the scene manager had cleaned its scene up.

    """
    yield
    scenes: list[Scene] = []
    without_a_scene: list[object] = []
    of_gone_scenes = _held_widgets_of_gone_scenes()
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
    # One its scene's cleanup lets go of was let go of when that scene was left: it came back.
    # One it does not let go of was forgotten then, as now
    taken_back = [name for widget, name in of_gone_scenes if not holds_input_focus(holder=widget)]
    for widget in held_input_focus_widgets():
        _let_go(widget=widget)
    faults = _faults(forgotten=forgotten, taken_back=taken_back)
    if faults:
        raise InputFocusLeftHeldError('; '.join(faults))


def _faults(*, forgotten: list[str], taken_back: list[str]) -> list[str]:
    """Say what is wrong: widgets a scene's cleanup forgot, and those that took the focus back.

    Args:
        forgotten: The widgets still holding the focus after their scene's cleanup.
        taken_back: The widgets, with their scenes, that took it after their scene was gone.

    Returns:
        One sentence for each of the two that has an entry.

    """
    faults: list[str] = []
    if forgotten:
        faults.append(
            f'the input focus was still held after its scene cleaned up: {", ".join(forgotten)} '
            "(the scene's cleanup() must deactivate it)"
        )
    if taken_back:
        faults.append(
            f'the input focus was taken back after its scene was cleaned up: '
            f'{", ".join(taken_back)} (nothing cleans that scene up again: a widget must not take '
            'the focus once its scene has handed over)'
        )
    return faults


def _let_go(*, widget: object) -> None:
    """Deactivate the widget by its own method, else release its hold."""
    deactivate = getattr(widget, 'deactivate', None)
    if deactivate is None:
        release_input_focus(holder=widget)
    else:
        deactivate()
