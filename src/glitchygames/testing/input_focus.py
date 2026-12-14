"""Clean up the widgets a test leaves holding the input focus, as a scene's cleanup would.

A widget that takes the focus holds SDL's key repeat and text input until it lets go
(glitchygames/ui/input_settings.py). A test that builds a dialog or a text box and ends with it
focused stands for a scene that ends: its cleanup deactivates the widget. The harness fails a test
that ends with a widget still holding the focus (tests/leaked_state_guard.py), so a test class
that opens such widgets asks for a fixture built on ``widgets_let_go_of_the_focus``, which calls
each holder's own ``deactivate()`` (the path a real scene's cleanup takes).

It must not hide a scene whose cleanup forgot to let go: a widget whose scene's ``cleanup()`` ran
during the test and that still holds the focus afterwards fails, naming it (it is put back first,
so the next test starts clean). A widget whose scene never cleaned up, or that has no scene in its
``parent`` chain, is let go of. A test of the hand-back itself does not use it: it asserts the
game's settings before the test ends.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from glitchygames.scenes.scene import Scene
from glitchygames.ui.input_settings import held_input_focus_widgets, release_input_focus

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

    import pytest


class InputFocusLeftHeldError(AssertionError):
    """A scene's cleanup ran and a widget of it still holds the input focus."""


def _scene_classes() -> list[type[Scene]]:
    """Return Scene and every subclass, each once.

    Returns:
        The classes whose ``cleanup`` a test can run.

    """
    found: list[type[Scene]] = []
    pending: list[type[Scene]] = [Scene]
    while pending:
        scene_class = pending.pop()
        if scene_class not in found:
            found.append(scene_class)
            pending.extend(scene_class.__subclasses__())
    return found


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


def widgets_let_go_of_the_focus(*, monkeypatch: pytest.MonkeyPatch) -> Generator[None]:
    """Run a test, then have every widget still holding the focus deactivate.

    Scenes' ``cleanup`` methods are wrapped for the length of the test (through the given
    ``monkeypatch``, which puts them back), to know which scenes cleaned up.

    Args:
        monkeypatch: The test's, to wrap each scene class's ``cleanup``.

    Yields:
        None, while the test runs.

    Raises:
        InputFocusLeftHeldError: A widget's scene cleaned up and the widget still holds the focus.

    """
    cleaned_up: list[Scene] = []

    def recording(original: Callable[[Scene], None]) -> Callable[[Scene], None]:
        def cleanup(scene: Scene) -> None:
            original(scene)
            cleaned_up.append(scene)

        return cleanup

    with monkeypatch.context() as patch:
        for scene_class in _scene_classes():
            if 'cleanup' in vars(scene_class):
                patch.setattr(scene_class, 'cleanup', recording(vars(scene_class)['cleanup']))
        yield
    forgotten: list[str] = []
    for widget in held_input_focus_widgets():
        scene = _scene_of(widget=widget)
        if scene is not None and any(scene is done for done in cleaned_up):
            forgotten.append(f'{type(widget).__name__} {getattr(widget, "name", "")!r}')
        deactivate = getattr(widget, 'deactivate', None)
        if deactivate is None:
            release_input_focus(holder=widget)
        else:
            deactivate()
    if forgotten:
        message = (
            f'the input focus was still held after its scene cleaned up: {", ".join(forgotten)} '
            "(the scene's cleanup() must deactivate it)"
        )
        raise InputFocusLeftHeldError(message)
