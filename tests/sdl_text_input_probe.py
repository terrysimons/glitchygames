"""Read SDL's own text input state, which pygame-ce 2.5.8 has no getter for.

``SDL_IsTextInputActive`` is called through ctypes on the SDL library the process loaded for
pygame. A test-only probe: the engine tracks the state itself (glitchygames/ui/input_settings.py)
and this is the measurement the tracking is checked against, on any driver. Measured on pygame-ce
2.5.8 with SDL 2.32.10, on the dummy and the cocoa drivers: 1 after ``set_mode``, so text input
starts on.

The library is the one already loaded: Linux reads ``/proc/self/maps``, macOS asks dyld for its
loaded images, and any other case (Windows) searches the wheel's folders: ``pygame/.dylibs``
(macOS), ``pygame.libs`` and ``pygame_ce.libs`` (Linux auditwheel folders; the name depends on the
distribution) and pygame's own folder (Windows). Not finding it FAILS, because a probe that
quietly skips leaves the leaked-state guard on the tracking it is meant to check. The only skip is
``GLITCHYGAMES_SDL_PROBE_UNAVAILABLE``, set to the reason (used nowhere today).
"""

from __future__ import annotations

import ctypes
import ctypes.util
import functools
import os
import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pygame

if TYPE_CHECKING:
    from collections.abc import Callable

# The SDL core library's file name in each wheel layout, never SDL2_mixer, SDL2_ttf or SDL2_image
SDL_LIBRARY_NAME = re.compile(r'^(lib)?SDL2(?![_a-zA-Z])')
SKIP_ENVIRONMENT_VARIABLE = 'GLITCHYGAMES_SDL_PROBE_UNAVAILABLE'
WHEEL_FOLDER_NAMES = ('.dylibs', 'pygame.libs', 'pygame_ce.libs')
# A line of /proc/self/maps: address, permissions, offset, device, inode, then the path
MAPS_FIELDS = 6
MACOS_SYSTEM_LIBRARY = '/usr/lib/libSystem.B.dylib'


class SdlProbeError(RuntimeError):
    """The SDL library pygame loaded could not be found or called."""


def probe_skip_reason() -> str | None:
    """Return the explicit reason the probe is skipped, or None (the usual case).

    Returns:
        The environment flag's value when set and not empty, else None.

    """
    return os.environ.get(SKIP_ENVIRONMENT_VARIABLE) or None


def _is_sdl_core_library(path: Path) -> bool:
    return bool(SDL_LIBRARY_NAME.match(path.name)) and path.suffix != '.py'


def _linux_loaded_images() -> list[Path]:
    maps = Path('/proc/self/maps')
    if not maps.is_file():
        return []
    paths: list[Path] = []
    for line in maps.read_text(encoding='utf-8', errors='replace').splitlines():
        fields = line.split(maxsplit=MAPS_FIELDS - 1)
        if len(fields) == MAPS_FIELDS and fields[-1].startswith('/'):
            paths.append(Path(fields[-1]))
    return paths


def _macos_loaded_images() -> list[Path]:
    system = ctypes.CDLL(ctypes.util.find_library('System') or MACOS_SYSTEM_LIBRARY)
    image_count = system['_dyld_image_count']
    image_count.restype = ctypes.c_uint32
    image_name = system['_dyld_get_image_name']
    image_name.restype = ctypes.c_char_p
    image_name.argtypes = [ctypes.c_uint32]
    names = (image_name(index) for index in range(image_count()))
    return [Path(name.decode()) for name in names if name]


def loaded_sdl_library() -> Path | None:
    """Find the SDL core library this process has loaded for pygame.

    Returns:
        The library's path, or None where the platform cannot list loaded images.

    """
    if sys.platform.startswith('linux'):
        images = _linux_loaded_images()
    elif sys.platform == 'darwin':
        images = _macos_loaded_images()
    else:
        images = []
    for image in images:
        if _is_sdl_core_library(image) and image.is_file():
            return image
    return None


def sdl_library_in_wheel_folders(*, package: Path) -> Path | None:
    """Find the SDL core library in the folders a pygame-ce wheel ships it in.

    Args:
        package: pygame's own folder.

    Returns:
        The library's path, or None when no wheel layout has one.

    """
    for folder in (
        *(package / name for name in WHEEL_FOLDER_NAMES),
        *(package.parent / name for name in WHEEL_FOLDER_NAMES),
        package,
    ):
        if not folder.is_dir():
            continue
        for candidate in sorted(folder.iterdir()):
            if _is_sdl_core_library(candidate):
                return candidate
    return None


@functools.cache
def _text_input_function() -> Callable[[], int]:
    """Find the library and its ``SDL_IsTextInputActive``, once per process (a failure is not kept).

    Returns:
        The function, called with no arguments.

    Raises:
        SdlProbeError: The library cannot be found or called.

    """
    library_path = loaded_sdl_library() or sdl_library_in_wheel_folders(
        package=Path(pygame.__file__).resolve().parent
    )
    if library_path is None:
        message = (
            'the SDL library pygame-ce loaded was not found: looked in the loaded images and the '
            f'wheel folders; set {SKIP_ENVIRONMENT_VARIABLE} to a reason to skip on purpose'
        )
        raise SdlProbeError(message)
    try:
        function = ctypes.CDLL(str(library_path))['SDL_IsTextInputActive']
    except (OSError, AttributeError) as error:
        message = f'SDL_IsTextInputActive cannot be called on {library_path}: {error}'
        raise SdlProbeError(message) from error
    function.restype = ctypes.c_int
    function.argtypes = []
    return function


def text_input_function_cache_clear() -> None:
    """Forget the found library (a test that makes it unfindable)."""
    _text_input_function.cache_clear()


def sdl_text_input_is_active() -> bool | None:
    """Ask SDL whether text input is active.

    Returns:
        True or False as SDL answers, or None only when the explicit skip flag is set (the
        library not being found or callable raises ``SdlProbeError`` otherwise).

    """
    if probe_skip_reason() is not None:
        return None
    return bool(_text_input_function()())
