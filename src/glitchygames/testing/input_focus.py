"""Clean up the widgets a test leaves holding the input focus, as a scene's cleanup would.

A widget that takes the focus holds SDL's key repeat and text input until it lets go
(glitchygames/ui/input_settings.py). A test that builds a dialog or a text box and ends with it
focused stands for a scene that ends: its cleanup deactivates the widget. The harness fails a test
that ends with a widget still holding the focus (tests/leaked_state_guard.py), so a test class
that opens such widgets asks for a fixture built on ``widgets_let_go_of_the_focus``, which calls
each holder's own ``deactivate()`` (the path a real scene's cleanup takes). A test of the
hand-back itself does not use it: it asserts the game's settings before the test ends.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from glitchygames.ui.input_settings import held_input_focus_widgets, release_input_focus

if TYPE_CHECKING:
    from collections.abc import Generator


def widgets_let_go_of_the_focus() -> Generator[None]:
    """Run a test, then have every widget still holding the focus deactivate.

    Yields:
        None, while the test runs.

    """
    yield
    for widget in held_input_focus_widgets():
        deactivate = getattr(widget, 'deactivate', None)
        if deactivate is None:
            release_input_focus(holder=widget)
        else:
            deactivate()
