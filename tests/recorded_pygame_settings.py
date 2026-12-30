"""Record the calls that set pygame's process-wide settings it cannot read back.

pygame-ce 2.5.8 has no reader for the mixer's reserved channel count (``mixer.set_reserved``) or
the window's icon (``display.set_icon``), and the mouse cursor it can read is set by
``mouse.set_cursor``. tests/leaked_state_guard.py has to tell a test that sets one directly (a leak
every later test on the worker meets) from the engine setting it as it runs (``GameEngine`` and the
mixer's partition, which tests/engine_written_state.py's reset covers). So each of the three setters
is wrapped, in the test process only (the harness installs it; a player's run never loads it), to
note what was set and whether the caller was the engine's own code.

The limit: a caller that bound the setter before the wrapper was installed
(``from pygame.display import set_icon``) is not seen; the engine and the tests call
``pygame.display.set_icon`` by attribute.
"""

from __future__ import annotations

import functools
import inspect
from typing import TYPE_CHECKING, Any, Final

import pygame
from pydantic import BaseModel, ConfigDict

if TYPE_CHECKING:
    from collections.abc import Callable

# Callers in these packages are the engine's own: what they set, running an engine changes
ENGINE_MODULE_PREFIX: Final = 'glitchygames.'
# The names of the settings, as the guard tells them
RESERVED_CHANNELS: Final = 'the mixer reserved channels'
WINDOW_ICON: Final = 'the window icon'
MOUSE_CURSOR: Final = 'the mouse cursor'
# SDL_mixer starts with none reserved
NO_RESERVED_CHANNELS: Final = 0
# How a wrapper tells it is installed
ORIGINAL_ATTRIBUTE: Final = 'recorded_original'


class RecordedSetting(BaseModel):
    """What was last set, and how many times something other than the engine set it.

    Attributes:
        value: The last value set by anyone (None until the first set, but for the reserved
            channels).
        outside_value: The last value set by a caller that was not the engine's own code: the
            harness hands back the mixer's reservation after every test, which would hide it.
        writes_outside_the_engine: The number of those calls.

    """

    model_config = ConfigDict(extra='forbid', arbitrary_types_allowed=True)

    value: Any = None
    outside_value: Any = None
    writes_outside_the_engine: int = 0


RECORDS: Final[dict[str, RecordedSetting]] = {
    RESERVED_CHANNELS: RecordedSetting(
        value=NO_RESERVED_CHANNELS, outside_value=NO_RESERVED_CHANNELS
    ),
    WINDOW_ICON: RecordedSetting(),
    MOUSE_CURSOR: RecordedSetting(),
}


def called_by_the_engine() -> bool:
    """Return whether the code that called the wrapper calling this is the engine's own.

    Returns:
        True when that caller's module is in the engine's packages.

    """
    # Frame 0 is this function, 1 the wrapper, 2 the wrapper's caller
    caller = inspect.stack(0)[2].frame
    return str(caller.f_globals.get('__name__', '')).startswith(ENGINE_MODULE_PREFIX)


def recording(
    *, setting: str, original: Callable[..., Any], value_of: Callable[..., Any]
) -> Callable[..., Any]:
    """Return a setter that calls the original, then notes the call if it succeeded.

    Args:
        setting: The record's name.
        original: The pygame function.
        value_of: Reads the value out of the call's arguments.

    Returns:
        The wrapper.

    """

    @functools.wraps(original)
    def recorded(*args: Any, **kwargs: Any) -> Any:
        result = original(*args, **kwargs)
        record = RECORDS[setting]
        value = value_of(*args, **kwargs)
        record.value = value
        if not called_by_the_engine():
            record.outside_value = value
            record.writes_outside_the_engine += 1
        return result

    setattr(recorded, ORIGINAL_ATTRIBUTE, original)
    return recorded


def first_argument(*args: Any, **kwargs: Any) -> Any:
    """Return the call's first argument, however it was passed.

    Returns:
        It; None when the call passed none.

    """
    return args[0] if args else next(iter(kwargs.values()), None)


def install_recorded_settings() -> None:
    """Wrap the three setters, once per process (an inner pytest run loads the harness again)."""
    for setting, owner, name in (
        (RESERVED_CHANNELS, pygame.mixer, 'set_reserved'),
        (WINDOW_ICON, pygame.display, 'set_icon'),
        (MOUSE_CURSOR, pygame.mouse, 'set_cursor'),
    ):
        current = getattr(owner, name)
        if not hasattr(current, ORIGINAL_ATTRIBUTE):
            setattr(
                owner,
                name,
                recording(setting=setting, original=current, value_of=first_argument),
            )
