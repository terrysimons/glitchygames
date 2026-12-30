"""The engine's disk caches, declared once.

The engine keeps three persisted caches: compiled sounds, fonts and compiled sprites. Each has a
root folder named by its own environment variable (``GLITCHYGAMES_<KIND>_CACHE_ROOT``) and tells
its observers the path of each file it writes. The browser page keeps every one of them in
IndexedDB (``browser/browser_storage.py``): it mounts each root and asks for a write-back after each
written file.

``ENGINE_CACHE_KINDS`` is the one list the page iterates, so a kind added here is mounted and
flushed with no second edit, and a kind left out of it is never persisted. Two tests keep the list
whole (``tests/test_engine_cache_kinds.py``): every ``*_CACHE_ROOT`` variable the engine's source
declares names a kind in the list, and the page's mount and flush wiring touches every kind in
the list.

This module imports each cache's module, so nothing a cache imports may import it.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Final

from pydantic import BaseModel, ConfigDict

from glitchygames.audio import disk_cache as sound_disk_cache
from glitchygames.fonts import font_cache
from glitchygames.sprites import disk_cache as sprite_disk_cache


class EngineCacheKind(BaseModel):
    """One persisted cache: where its root is and how to hear its writes.

    Attributes:
        name: The kind's name (``sound``).
        root_variable: The environment variable that names its root.
        root: Finds the root at call time (None: the cache is disabled).
        observe_writes: Registers an observer told each written file's path.
        stop_observing_writes: Unregisters it.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    name: str
    root_variable: str
    root: Callable[[], Path | None]
    observe_writes: Callable[..., None]
    stop_observing_writes: Callable[..., None]


ENGINE_CACHE_KINDS: Final[tuple[EngineCacheKind, ...]] = (
    EngineCacheKind(
        name='sound',
        root_variable=sound_disk_cache.SOUND_CACHE_ROOT_VARIABLE,
        root=sound_disk_cache.sound_cache_root,
        observe_writes=sound_disk_cache.observe_sound_writes,
        stop_observing_writes=sound_disk_cache.stop_observing_sound_writes,
    ),
    EngineCacheKind(
        name='font',
        root_variable=font_cache.FONT_CACHE_ROOT_VARIABLE,
        root=font_cache.font_cache_root,
        observe_writes=font_cache.observe_font_writes,
        stop_observing_writes=font_cache.stop_observing_font_writes,
    ),
    EngineCacheKind(
        name='sprite',
        root_variable=sprite_disk_cache.SPRITE_CACHE_ROOT_VARIABLE,
        root=sprite_disk_cache.sprite_cache_root,
        observe_writes=sprite_disk_cache.observe_sprite_writes,
        stop_observing_writes=sprite_disk_cache.stop_observing_sprite_writes,
    ),
)
