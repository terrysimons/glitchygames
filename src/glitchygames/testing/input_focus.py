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
that fails, naming it and its scene. A widget with no scene in its ``parent`` chain is let go of
with its own ``deactivate()``. A test of the hand-back itself does not use it: it asserts the
game's settings before the test ends.

A widget holding the focus although the scene manager already cleaned its scene up fails too. That
scene is gone: no cleanup of it follows in a game, so none is run here, and key repeat and text
input would stay on in the next scene. Its widget either took the focus after that cleanup or was
never let go of by it; which one is what the engine recorded (``Scene.is_cleaned_up``,
``Scene.input_focus_holds_at_cleanup`` and the number of the widget's hold), not a guess. A scene
set up again by the scene manager (a dialog reopened, a scene returned to), the active one (even
if it was cleaned up and the next scene's ``setup()`` raised: the next switch cleans it up again)
and one waiting behind a pause screen may hold the focus.

Every hold is let go of before a failure is raised, so the next test starts clean. A cleanup that
raises as the test ends fails the test with its own error; if a widget was left holding the focus
too, the report is raised over it and the test shows both.

Only the scene manager's own calls are recorded: a ``cleanup()`` or a ``setup()`` that a test calls
itself is not seen, so a test of a scene's end switches scenes as a game does.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from glitchygames.scenes.scene import Scene
from glitchygames.ui.input_settings import (
    held_input_focus_widgets,
    input_focus_name,
    input_focus_taken_since,
    release_input_focus,
)

if TYPE_CHECKING:
    from collections.abc import Generator


class InputFocusLeftHeldError(AssertionError):
    """A scene's cleanup ran and a widget of it holds the input focus: still, or since."""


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


def _is_gone(*, scene: Scene) -> bool:
    """Tell whether the scene manager cleaned the scene up and will not do so again.

    Args:
        scene: The scene.

    Returns:
        True for a scene that was left and neither set up again nor paused since.

    """
    # "is True": a stand-in made from the class (Mock(spec=Scene)) answers with a mock
    return scene.is_cleaned_up is True and scene.scene_manager.active_scene is not scene


def widgets_let_go_of_the_focus() -> Generator[None]:
    """Run a test, then clean up the scenes of the widgets still holding the focus.

    Yields:
        None, while the test runs.

    Raises:
        InputFocusLeftHeldError: A widget holds the focus after its scene's cleanup.

    """
    yield
    scenes: list[Scene] = []
    for widget in held_input_focus_widgets():
        scene = _scene_of(widget=widget)
        if scene is None:
            _let_go(widget=widget)
        elif not _is_gone(scene=scene) and not any(scene is known for known in scenes):
            scenes.append(scene)
    try:
        _clean_up(scenes=scenes)
    finally:
        # Also when a cleanup raised: its error is then shown as what came before this one
        report = _report_of_held_widgets()
        for widget in held_input_focus_widgets():
            _let_go(widget=widget)
            # Its own method may not release it (nothing if it did)
            release_input_focus(holder=widget)
        if report:
            raise InputFocusLeftHeldError(report)


def _clean_up(*, scenes: list[Scene]) -> None:
    """Run each scene's cleanup, the others' too when one raises (Python chains the errors).

    Args:
        scenes: The scenes.

    """
    if not scenes:
        return
    try:
        scenes[0].cleanup()
    finally:
        _clean_up(scenes=scenes[1:])


def _report_of_held_widgets() -> str:
    """Say which widgets hold the focus, and whether their scene's cleanup forgot them.

    Returns:
        A sentence for those still held since before the cleanup, one for those that took the
        focus after it; empty when no widget holds it.

    """
    forgotten: list[str] = []
    taken_late: list[str] = []
    for widget in held_input_focus_widgets():
        name = input_focus_name(widget=widget)
        scene = _scene_of(widget=widget)
        if scene is None:
            forgotten.append(name)
            continue
        is_late = scene.is_cleaned_up is True and input_focus_taken_since(
            holder=widget, holds_begun=scene.input_focus_holds_at_cleanup
        )
        (taken_late if is_late else forgotten).append(f'{name} of {type(scene).__name__}')
    faults: list[str] = []
    if forgotten:
        faults.append(
            f'the input focus was still held after its scene cleaned up: {", ".join(forgotten)} '
            "(the scene's cleanup() must deactivate it)"
        )
    if taken_late:
        faults.append(
            f'the input focus was taken after its scene was cleaned up: {", ".join(taken_late)} '
            '(nothing cleans that scene up again: a widget must not take the focus once its scene '
            'has handed over)'
        )
    return '; '.join(faults)


def _let_go(*, widget: object) -> None:
    """Deactivate the widget by its own method, else release its hold."""
    deactivate = getattr(widget, 'deactivate', None)
    if deactivate is None:
        release_input_focus(holder=widget)
    else:
        deactivate()
