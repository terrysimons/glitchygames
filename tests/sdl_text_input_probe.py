"""Read SDL's own text input state, which pygame-ce 2.5.8 has no getter for.

``SDL_IsTextInputActive`` is called through ctypes on the SDL library pygame ships (the wheel's
bundled copy: ``pygame/.dylibs`` on macOS, ``pygame.libs`` on Linux, beside the package on
Windows). A test-only probe: the engine tracks the state itself (glitchygames/ui/input_settings.py)
and this is the measurement the tracking is checked against, on any driver. Measured on pygame-ce
2.5.8 with SDL 2.32.10, on the dummy and the cocoa drivers: 1 after ``set_mode``, so text input
starts on.
"""

from __future__ import annotations

import ctypes
import re
from pathlib import Path

import pygame

# The SDL core library's file name in each wheel layout, never SDL2_mixer, SDL2_ttf or SDL2_image
SDL_LIBRARY_NAME = re.compile(r'^(lib)?SDL2(?![_a-zA-Z])')
NO_LIBRARY_REASON = (
    'the SDL library bundled with pygame-ce was not found, '
    'or SDL_IsTextInputActive cannot be called on it'
)


def _bundled_sdl_library() -> Path | None:
    """Find the SDL core library the pygame wheel ships.

    Returns:
        The library's path, or None when no layout of a wheel has one.

    """
    package = Path(pygame.__file__).resolve().parent
    for folder in (package / '.dylibs', package.parent / 'pygame.libs', package):
        if not folder.is_dir():
            continue
        for candidate in sorted(folder.iterdir()):
            if SDL_LIBRARY_NAME.match(candidate.name) and candidate.suffix != '.py':
                return candidate
    return None


def sdl_text_input_is_active() -> bool | None:
    """Ask SDL whether text input is active.

    Returns:
        True or False as SDL answers, or None when the library cannot be found or called.

    """
    library_path = _bundled_sdl_library()
    if library_path is None:
        return None
    try:
        library = ctypes.CDLL(str(library_path))
        function = library.SDL_IsTextInputActive
    except OSError, AttributeError:
        return None
    function.restype = ctypes.c_int
    function.argtypes = []
    return bool(function())
