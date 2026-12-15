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
never let go of by it; which one is what the engine recorded
(``Scene.input_focus_holds_at_cleanup`` and the number of the widget's hold), not a guess. A scene
set up again by the scene manager (a dialog reopened, a scene returned to), the active one (even
if it was cleaned up and the next scene's ``setup()`` raised: the next switch cleans it up again)
and one waiting behind a pause screen may hold the focus.

Every hold is released by the time a failure leaves the fixture, so the next test starts clean. A
cleanup or a ``deactivate()`` that raises as the test ends fails the test with its own error; if a
widget was left holding the focus too, the report is raised over it and the test shows both.
Ctrl-C (and ``SystemExit``) is never replaced: the holds are released and it goes on.

Only the scene manager's own calls are recorded: a ``cleanup()`` or a ``setup()`` that a test calls
itself is not seen, so a test of a scene's end switches scenes as a game does.
"""

from __future__ import annotations

import functools
from typing import TYPE_CHECKING

from glitchygames.scenes.scene import Scene
from glitchygames.ui.input_settings import (
    held_input_focus_widgets,
    input_focus_name,
    input_focus_taken_since,
    release_every_input_focus,
    release_input_focus,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Generator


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


def _holds_when_it_went(*, scene: Scene) -> int | None:
    """Tell whether the scene is gone: cleaned up by the scene manager, which won't do so again.

    Args:
        scene: The scene.

    Returns:
        For a scene that was left and neither set up again nor paused since, how many holds of the
        focus had begun when its cleanup ended. None for any other.

    """
    holds = scene.input_focus_holds_at_cleanup
    # isinstance: a stand-in made from the class (Mock(spec=Scene)) answers with a mock
    if isinstance(holds, int) and scene.scene_manager.active_scene is not scene:
        return holds
    return None


def widgets_let_go_of_the_focus() -> Generator[None]:
    """Run a test, then clean up the scenes of the widgets still holding the focus.

    Yields:
        None, while the test runs.

    """
    yield
    scenes: list[Scene] = []
    steps: list[Callable[[], object]] = []
    for widget in held_input_focus_widgets():
        scene = _scene_of(widget=widget)
        if scene is None:
            steps.append(functools.partial(_let_go, widget=widget))
        elif _holds_when_it_went(scene=scene) is None and not any(
            scene is known for known in scenes
        ):
            scenes.append(scene)
            steps.append(scene.cleanup)
    try:
        try:
            _run_each(steps=steps)
        except Exception:
            # The report, if there is one, is raised over the error and the test shows both
            _fail_for_held_widgets()
            raise
        _fail_for_held_widgets()
    finally:
        # Whatever was raised, Ctrl-C too, which nothing above catches: no widget's code runs here
        release_every_input_focus()


def _run_each(*, steps: list[Callable[[], object]]) -> None:
    """Run each step, the later ones too when one raises (Python chains the errors).

    What must end the run (``KeyboardInterrupt``, ``SystemExit``) ends it: no later step runs.

    Args:
        steps: The calls.

    """
    if not steps:
        return
    try:
        steps[0]()
    except Exception:
        _run_each(steps=steps[1:])
        raise
    _run_each(steps=steps[1:])


def _fail_for_held_widgets() -> None:
    """Deactivate the widgets holding the focus and fail the test, naming them (none: nothing).

    Raises:
        InputFocusLeftHeldError: A widget holds the focus after its scene's cleanup.

    """
    report = _report_of_held_widgets()
    try:
        _run_each(
            steps=[
                functools.partial(_let_go, widget=widget) for widget in held_input_focus_widgets()
            ]
        )
    except Exception as error:
        raise InputFocusLeftHeldError(report) from error
    if report:
        raise InputFocusLeftHeldError(report)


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
        holds = _holds_when_it_went(scene=scene)
        is_late = holds is not None and input_focus_taken_since(holder=widget, holds_begun=holds)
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
