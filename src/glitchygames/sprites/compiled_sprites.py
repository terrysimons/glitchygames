"""Compiled sprites: a sprite file's text loaded once per process, its frames shared read-only.

Every sprite of one class loaded from the same text, by the same source, shares one compile: its
frames (``SpriteFrame`` objects, their surfaces and pixels) and each frame's drawn surface at scale
1. Each sprite keeps its own playback state and its own copies of everything else the load set
(plans/2026-11-18-shared-sprite-frames.md, the owner, 2026-11-18: "like we did with sounds").
Before this, sixteen zombies loaded from one file held sixteen copies of its frames
(bugs/2026-11-18-sprite-frames-held-a-tuple-per-pixel.md).

``ENGINE_SPRITE_CACHE`` is the process's one cache, shaped like ``audio/library.py``'s
``SharedSoundCache``: shared by every engine context (an Arcade tile reuses what another game
compiled), least recently used first out past ``limit_bytes``, emptied by the test harness
around every test. It is a read-only cache in the engine context's sense
(plans/2026-10-25-engine-context.md): its values are computed only from their keys and never
written after they are made, except each frame's mirror, made on first use from the frame alone
(``SharedFrameSurfaces``; the cache counts it in its bytes and checks it as it checks the frames).
A sprite already loaded keeps its frames when its entry goes, as it holds them.

The compile is the loader run on the first sprite that loads the text, so a subclass that changes
how a file loads (overriding a loader step such as ``build_color_map``) loads as it always did;
its class is in the key, so its compile is never another class's, in either load order.
"""

from __future__ import annotations

import hashlib
import sys
import threading
from collections import OrderedDict
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Final

import pygame
from pydantic import BaseModel, ConfigDict, Field

from glitchygames.sprites.animated import FrameAnchor
from glitchygames.sprites.frame import (
    SharedFrameSurfaces,
    SpriteFrame,
)

if TYPE_CHECKING:
    from glitchygames.sprites.animated import AnimatedSprite

# Past this many bytes of compiled frames, the least recently used compiles are dropped
DEFAULT_SPRITE_CACHE_LIMIT_BYTES: Final = 64 * 1024 * 1024

# The AnimatedSprite attributes a load sets from the text alone, which a compile captures and every
# load from it copies (frames shared): measured as every attribute a load of each shipped sprite
# changes, less the ones each sprite sets for itself (its state machine, first animation, image,
# surface cache and draw tracking). The conservation test compares a cached load with the loader's
# own on each of them (tests/sprites/test_animated_sprite.py, TestSharedFrames)
SHARED_SPRITE_FIELDS: Final = (
    'name',
    'description',
    'tags',
    '_default_hitbox',
    'frame_anchor',
    'color_budget',
    'color_palette',
    '_animation_frame_intervals',
    '_loop_flags',
    '_animations_without_frame_index',
    'unchosen_animation_name',
    '_game_tables',
    '_loaded_text',
    'transition_data',
    'pixel_row_repairs',
    '_pixel_rows_source',
    '_color_map',
    '_color_order',
)

# A compile's key: the sha256 of the sprite file's text, the source it was loaded from (the
# compile's pixel-row repair warnings name its source, so another source compiles anew), and the
# loading class's qualified name (a subclass may change how a file loads)
type SpriteKey = tuple[str, str, str]


def sprite_key(*, text: str, source_name: str, sprite_class: type) -> SpriteKey:
    """Return the key a sprite file's text, loaded from source_name by sprite_class, is under.

    Args:
        text: The sprite file's TOML text.
        source_name: What the text came from (a file name, a console).
        sprite_class: The class of the sprite loading it.

    Returns:
        SpriteKey: The text's sha256 hexdigest, the source, and the class's qualified name.

    """
    return (
        hashlib.sha256(text.encode('utf-8')).hexdigest(),
        source_name,
        f'{sprite_class.__module__}.{sprite_class.__qualname__}',
    )


class CompiledSprite(BaseModel):
    """Everything one load of a sprite file's text set on its sprite, kept read-only.

    The fields are AnimatedSprite's of the same names (without the leading underscore): a
    sprite loaded from the cache copies the mutable ones for itself and shares the frames.
    ``drawn_surfaces`` holds each frame's drawn surface at scale 1, by (animation, frame index);
    ``byte_count`` is what the entry counts against the cache's limit, besides its built mirrors.
    ``shared_frame_surfaces`` holds, by (animation, frame index), the one ``SharedFrameSurfaces``
    every sprite sharing that frame is handed: filled by the first load that shares the frame
    (``AnimatedSprite._apply_compiled_sprite``), its mirror made on first use. The cache counts
    built mirrors in its byte total and reports a mirror written into (``changed_entries``).
    """

    model_config = ConfigDict(frozen=True, extra='forbid', arbitrary_types_allowed=True)

    name: str
    description: str
    tags: tuple[str, ...]
    default_hitbox: pygame.Rect | None
    frame_anchor: FrameAnchor
    color_budget: str | None
    color_palette: str | None
    animations: MappingProxyType[str, tuple[SpriteFrame, ...]]
    animation_frame_intervals: MappingProxyType[str, int | float]
    loop_flags: MappingProxyType[str, bool]
    animations_without_frame_index: frozenset[str]
    unchosen_animation_name: str | None = None
    game_tables: MappingProxyType[str, Any]
    # The text itself, one string every sprite of the compile shares: a save to a new file keeps
    # its comments
    loaded_text: str | None
    transition_data: tuple[dict[str, Any], ...]
    pixel_row_repairs: tuple[str, ...]
    pixel_rows_source: str
    color_map: MappingProxyType[str, tuple[int, ...]]
    color_order: tuple[str, ...]
    drawn_surfaces: MappingProxyType[tuple[str, int], pygame.Surface]
    shared_frame_surfaces: dict[tuple[str, int], SharedFrameSurfaces] = Field(default_factory=dict)
    # Whether the text is one static or animated sprite (sprite_toml.is_one_sprite): a load
    # that requires it (SpriteFactory) checks it here instead of parsing the text again
    is_one_sprite: bool
    byte_count: int
    # How many [[transition]] entries the compile skipped (incomplete or unparsable: it logged
    # each as a warning or an error). Never stored on disk when not 0, or a later launch would
    # load the sprite with nothing logged (plans/2026-12-28-persistent-sprite-compile-cache.md,
    # decision 6). A compile read from disk has none: it was never written with any
    skipped_transitions: int = 0
    # What each slice of the compile cost, in pieces, in order (``compile_file_in_slices`` yields
    # them): stored with the file so a read hands a loading card the same slices a compile does
    # and the card takes the same ticks, cold or warm (decision 11: a recording cannot see how
    # long a load took)
    slice_costs: tuple[int, ...] = ()


def compile_sprite_text(
    *, sprite: AnimatedSprite, text: str, source_name: str, require_sprite_content: bool = False
) -> CompiledSprite:
    """Compile a sprite file's text by loading it, uncached, into the sprite that asked.

    The loader is the sprite's own (its class's overrides included), so a sprite loaded from the
    compile and one loaded without it cannot differ (``AnimatedSprite.compile_text_by_loading``).
    A text the loader refuses raises here, and nothing is made.

    Args:
        sprite: The sprite loading the text; its frames become the compile's templates, and its
            load then gives it frames sharing them.
        text: The sprite file's TOML text.
        source_name: What the text came from (a file name, a console).
        require_sprite_content: Refuse text that is not one static or animated sprite
            (``AnimatedSprite.load_text``).

    Returns:
        CompiledSprite: The compile.

    """
    return sprite.compile_text_by_loading(
        text=text, source_name=source_name, require_sprite_content=require_sprite_content
    )


def compiled_sprite_bytes(
    *,
    animations: dict[str, tuple[SpriteFrame, ...]],
    drawn_surfaces: dict[tuple[str, int], pygame.Surface],
    text: str,
) -> int:
    """Return what a compile holds: its surfaces' bytes, 8 per pixel reference, and its text's.

    Returns:
        int: The byte count.

    """
    frames = [frame for frames in animations.values() for frame in frames]
    surfaces = [frame.read_only_image for frame in frames] + list(drawn_surfaces.values())
    surface_bytes = sum(
        surface.get_width() * surface.get_height() * surface.get_bytesize() for surface in surfaces
    )
    pixel_bytes = sum(8 * len(frame.read_only_pixels) for frame in frames)
    return surface_bytes + pixel_bytes + sys.getsizeof(text)


def built_mirror_bytes(*, compiled: CompiledSprite) -> int:
    """Return the pixel bytes of a compile's mirrors built so far.

    Returns:
        int: The byte count (0 before any is built).

    """
    return sum(shared.mirror_byte_count for shared in compiled.shared_frame_surfaces.values())


def mirrors_are_unchanged(*, compiled: CompiledSprite) -> bool:
    """Say whether every mirror the compile built still matches its drawn surface, flipped.

    Returns:
        bool: False when something wrote into a shared mirror.

    """
    return all(shared.mirror_is_unchanged() for shared in compiled.shared_frame_surfaces.values())


def compiled_sprite_fingerprint(*, compiled: CompiledSprite) -> str:
    """Return a digest of a compile's surfaces: their pixels, colorkeys and surface alphas.

    Returns:
        str: The sha256 hexdigest.

    """
    digest = hashlib.sha256()
    surfaces = [
        frame.read_only_image for frames in compiled.animations.values() for frame in frames
    ] + list(compiled.drawn_surfaces.values())
    for surface in surfaces:
        digest.update(pygame.image.tobytes(surface, 'RGBA'))
        digest.update(repr((surface.get_colorkey(), surface.get_alpha())).encode())
    return digest.hexdigest()


class SharedSpriteCache:
    """The process's compiled sprites by key, shared by every engine context.

    Reads and keeps take one lock, held only for the lookup or the store: a compile runs outside
    it, so two loads of one text at once may both compile, and ``keep`` gives both the first.
    ``clear`` exists for the test harness, which starts every test with an empty cache.
    """

    def __init__(self) -> None:
        """Start empty."""
        self._compiled: OrderedDict[SpriteKey, CompiledSprite] = OrderedDict()
        # Each kept compile's fingerprint when kept (changed_entries)
        self._fingerprints: dict[SpriteKey, str] = {}
        # The running sum of every kept compile's byte count (no sum per keep)
        self._held = 0
        self._lock = threading.Lock()
        self.limit_bytes: int = DEFAULT_SPRITE_CACHE_LIMIT_BYTES

    def __len__(self) -> int:
        """The number of compiled sprites kept.

        Returns:
            The count.

        """
        return len(self._compiled)

    @property
    def bytes_held(self) -> int:
        """The bytes every kept compile counts against the limit, its built mirrors included."""
        with self._lock:
            return self._held_with_mirrors()

    def _held_with_mirrors(self) -> int:
        """Return the kept compiles' bytes plus their mirrors built so far (call with the lock).

        Mirrors are built after a compile is kept, so they are summed when asked for rather
        than kept in the running total.

        Returns:
            int: The byte count.

        """
        return self._held + sum(
            built_mirror_bytes(compiled=compiled) for compiled in self._compiled.values()
        )

    def compiled(self, *, key: SpriteKey) -> CompiledSprite | None:
        """Return the compile kept under key, if any (it becomes the most recently used).

        Args:
            key: The text's key (``sprite_key``).

        Returns:
            The compiled sprite, or None.

        """
        with self._lock:
            compiled = self._compiled.get(key)
            if compiled is not None:
                self._compiled.move_to_end(key)
            return compiled

    def keep(self, *, key: SpriteKey, compiled: CompiledSprite) -> CompiledSprite:
        """Keep a fresh compile under key, unless one is kept already.

        Args:
            key: The text's key (``sprite_key``).
            compiled: The fresh compile.

        Returns:
            The compile now kept under key: the first one when another load kept one first.

        """
        with self._lock:
            kept = self._compiled.get(key)
            if kept is not None:
                self._compiled.move_to_end(key)
                return kept
            self._compiled[key] = compiled
            self._fingerprints[key] = compiled_sprite_fingerprint(compiled=compiled)
            self._held += compiled.byte_count
            self._evict_past_the_limit(keep=key)
            return compiled

    def changed_entries(self) -> list[SpriteKey]:
        """Return the keys of kept compiles whose surfaces changed since they were kept.

        A compile is never written after it is made: a change is a path that wrote around a
        frame's copy-on-write, or into a shared mirror (a built mirror that no longer matches a
        fresh flip of its frame). The test harness fails a test that leaves one.

        Returns:
            list[SpriteKey]: The changed compiles' keys, in the cache's order.

        """
        with self._lock:
            return [
                key
                for key, compiled in self._compiled.items()
                if compiled_sprite_fingerprint(compiled=compiled) != self._fingerprints[key]
                or not mirrors_are_unchanged(compiled=compiled)
            ]

    def clear(self) -> None:
        """Forget every compile (the test harness's reset; the next load compiles)."""
        with self._lock:
            self._compiled.clear()
            self._fingerprints.clear()
            self._held = 0

    def _evict_past_the_limit(self, *, keep: SpriteKey) -> None:
        """Drop the least recently used compiles, never keep, until the rest fit the limit.

        A compile's built mirrors count with it.
        """
        held = self._held_with_mirrors()
        for key in list(self._compiled):
            if held <= self.limit_bytes:
                return
            if key == keep:
                continue
            evicted = self._compiled.pop(key)
            self._held -= evicted.byte_count
            held -= evicted.byte_count + built_mirror_bytes(compiled=evicted)
            del self._fingerprints[key]


# The process's one cache of compiled sprites (SharedSpriteCache)
ENGINE_SPRITE_CACHE: Final[SharedSpriteCache] = SharedSpriteCache()
