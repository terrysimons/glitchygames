"""The disk layer of the sprite compile cache: compiled sprites kept between launches.

plans/2026-12-28-persistent-sprite-compile-cache.md, build step 2: the layer and its file format,
and, since step 3, the layers ``AnimatedSprite.load_text`` consults between the memory cache and the
compile (``current_layers``). It is the sound
cache's model (``audio/disk_cache.py``, the owner, 2026-12-28: "do it the same way we do for
sound") and shares its code (``disk_cache_files``, ``cache_inventory_kinds``): the root variable's
three states, the game folder rule, the atomic write, the write lock, the prune and the write
observers are the shared kit's, not copies. What is a sprite's is here:

1. One file per compile, ``<directory>/<key[:2]>/<key>.gsc``. The directory is one per game and
   compile version, ``<root>/<game>/sprites/<compile version>/`` (``sprites_directory``), or the
   engine's, ``<root>/engine/sprites/<compile version>/`` (``engine_sprites_directory``), so a
   game's limit, prune and clear touch only its own files and no game may be named ``engine``.
2. The key (``disk_key``) is the sha256 of the sprite file's text joined with the loading class's
   qualified name, hashed again. It leaves out the source's name: a compile that logged a warning
   is never written (rule 7), and only warnings name the source, so one file serves the same text
   from any path. The two versions are folders and header fields, not part of the key, so a
   version change is a clean miss, never a collision.
3. Two integer versions (the API and contract policy). ``SPRITE_CACHE_FORMAT_VERSION``: the file's
   layout. ``SPRITE_COMPILE_VERSION``: what the compiler makes of a text (the loader,
   ``frame_surface``, ``pixel_utils``, ``sprite_toml``'s repairs, ``sprite_file_schema``); it
   names the folder, and bumping it is how a compiler change stops old files being read.
   ``tests/test_sprite_compile_version.py`` fails until it is bumped when a compile changed. The
   header also holds pygame-ce's version: a file written under another is a miss.
4. A file is a header (magic, both versions, pygame-ce's version, the key, three lengths), a UTF-8
   JSON block with every ``CompiledSprite`` field that is not a surface or pixels
   (``SpriteDocument``), one zlib level 1 block of glyph planes, and the sha256 of everything
   before it. A plane is one frame's glyphs as indexes into the sprite's glyph table
   (``SpriteDocument.glyphs``), one, two or four bytes each, so the frame's rows come back
   exactly, glyph for glyph. Surfaces are not stored: a read builds them by the code a fresh
   compile uses (the "plan to frames" half of the load, ``frame_plan.frame_from_plan``, and
   ``AnimatedSprite.freeze_frame_for_compile``), so a glyph and its pixel can never disagree and a
   read is byte-exact by construction. Whether to store them is build step 4's measurement.
5. A read checks the digest, the magic, both versions, pygame-ce's version, the key, every length,
   the zlib block's size and every field's type; anything else is a miss, and the file is
   deleted so the next compile rewrites it. A read writes nothing else and takes no lock. It
   never hands out a surface or a tuple of its own: what it returns is a ``CompiledSprite``, made
   as the loader makes one, for ``ENGINE_SPRITE_CACHE.keep``.
6. A write goes to a temporary file of its own and is moved into place (the shared kit); a write
   the system refuses is logged, never raised. Writers in several processes take the file's lock
   first (``DiskSpriteCache.write_lock``) and read again under it.
7. What is never written (decision 6): a compile that repaired its text (``pixel_row_repairs``
   is not empty: those are the warnings that name the source), one that skipped a
   ``[[transition]]`` entry (``skipped_transitions``: the state machine logged each as a warning
   or an error, and a later launch loading the file would log nothing; the owner, 2026-12-29), a
   frame whose rows the load did not keep, a compile the file cannot hold, and one whose JSON
   block does not read back equal to what was written (checked in memory before the file is made:
   a ``game_tables`` value JSON cannot give back, such as a TOML date). ``write`` then returns
   False and makes no file.
8. Lookup (decision 8): ``SpriteDiskLayers.read`` looks in the game's folder, then the engine's;
   ``write`` writes one file, into the engine's folder when the sprite's source file is inside
   the engine package's directory (``is_engine_file``), else into the game's. No other input
   decides the folder.

9. Which layers a load uses (``current_layers``, read at call time): none when
   ``GLITCHYGAMES_SPRITE_CACHE_ROOT`` is empty or the running game's ``--sprite-cache`` is
   ``ram``; else the layers of the running game's folder (its scene class's top-level package,
   as the sound cache's, ``no-game`` with no game running) under the root, made once per root and
   game in the engine context's ``SPRITE_DISK_LAYERS_SLOT`` and pruned to their limits as they
   are made. A class that overrides a loader step (``LOADER_STEPS``) uses none
   (``class_may_use_the_disk``, decision 7).

A game's first load sweeps its own folders of older compile versions, and the engine folder's but
its own version and the newest other (``_sweep_older_versions``, through ``cache_inventory``, which
holds the inventory, ``verify`` and ``fill`` the ``sprite-cache-*`` tools call).

10. The browser (decision 9): the page mounts the sprite root on IndexedDB with the sound and font
   roots and registers ``observe_sprite_writes``'s observer (its flush) before any layer exists.
   The observers are the engine context's own list (``SPRITE_WRITE_OBSERVERS_SLOT``), and each
   layer, as ``_new_layers`` makes it, tells that list of its writes, so a layer made after the
   page registered is heard. There is no module-level list.

The write observers of one cache object are its own (``DiskSpriteCache.observe_writes``); the only
module state is the context slots.

This module imports numpy, pydantic, pygame, the standard library and
``glitchygames.disk_cache_files``, which imports ``filelock`` only when it takes a write lock
outside the browser.
"""

from __future__ import annotations

import contextlib
import enum
import hashlib
import logging
import struct
import zlib
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Final, NamedTuple

import numpy as np
import pygame
from pydantic import BaseModel, ConfigDict, field_validator

import glitchygames
from glitchygames import disk_cache_files
from glitchygames.cache_inventory_kinds import CacheKind
from glitchygames.checks import required
from glitchygames.engine_context import (
    ContextSlot,
    capture_dict_items,
    capture_list_items,
    current_context,
)
from glitchygames.sprites.animated import (
    AnimatedSprite,
    FrameAnchor,
    SliceResult,
    run_slices_to_the_end,
)
from glitchygames.sprites.compiled_sprites import CompiledSprite, compiled_sprite_bytes, sprite_key
from glitchygames.sprites.frame_plan import FramePlan, frame_from_plan
from glitchygames.sprites.pixel_utils import frame_pixels_from_rows

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

    from glitchygames.sprites.frame import SpriteFrame

log: logging.Logger = logging.getLogger('game.sprites.disk_cache')

# Rule 3: the file's layout, and what the compiler makes of a text. Bump the format version when
# the layout changes, and the compile version when a compile changes (its test says when)
SPRITE_CACHE_FORMAT_VERSION: Final[int] = 1
SPRITE_COMPILE_VERSION: Final[int] = 1

# Where the cache lives: the root's environment variable (empty: no disk layer, as the test
# harness sets it once step 3 wires it), the folder name under a game's and a file's suffix
SPRITE_CACHE_ROOT_VARIABLE: Final[str] = 'GLITCHYGAMES_SPRITE_CACHE_ROOT'
SPRITES_FOLDER: Final[str] = 'sprites'
SPRITE_SUFFIX: Final[str] = '.gsc'
SPRITE_CACHE_KIND: Final[CacheKind] = CacheKind(
    folder_name=SPRITES_FOLDER, file_suffix=SPRITE_SUFFIX
)
# The folder of a sprite loaded with no game running (a tool, a test, a script): the sound cache's
# own name for it (audio.engine.NO_GAME_CACHE_FOLDER; a test checks they agree)
NO_GAME_CACHE_FOLDER: Final[str] = 'no-game'
# The limits of a game's folder (the owner's 64 MB: the whole shipped library is about 5 MB
# compressed and mascot-demo's 43 sprites, the largest, 4.4 MB) and of the engine's
DISK_CACHE_LIMIT_BYTES: Final[int] = 64 * 1024 * 1024
ENGINE_DISK_CACHE_LIMIT_BYTES: Final[int] = 8 * 1024 * 1024
# The lock file's suffix and how long a writer waits for another process writing one sprite (the
# shared kit's; read here at call time so a test can shorten it)
LOCK_SUFFIX: Final[str] = disk_cache_files.LOCK_SUFFIX
WRITE_LOCK_TIMEOUT_SECONDS: Final[float] = disk_cache_files.DEFAULT_WRITE_LOCK_TIMEOUT_SECONDS

# Rule 4: the container
MAGIC: Final[bytes] = b'GGSC'
ZLIB_LEVEL: Final[int] = 1
DIGEST_SIZE: Final[int] = hashlib.sha256().digest_size
# magic, format version, compile version, the length of pygame-ce's version
FIXED_HEADER_LAYOUT: Final[str] = '<4sIIH'
FIXED_HEADER_SIZE: Final[int] = 14  # struct.calcsize(FIXED_HEADER_LAYOUT), checked by its test
# the JSON block's length, the zlib block's length, the planes' length once decompressed
LENGTHS_LAYOUT: Final[str] = '<III'
LENGTHS_SIZE: Final[int] = 12  # struct.calcsize(LENGTHS_LAYOUT), checked by its test
# The smallest glyph index width (bytes) that holds a sprite's glyph table, by its size
GLYPH_INDEX_DTYPES: Final[dict[int, str]] = {1: '<u1', 2: '<u2', 4: '<u4'}
UTF32: Final[str] = 'utf-32-le'
BYTES_PER_CODE_POINT: Final[int] = 4


class SpriteCacheMode(enum.StrEnum):
    """What ``--sprite-cache`` keeps compiled sprites in.

    There is no ``none``: the memory layer is how sprites share their frames, so it is never
    optional.
    """

    RAM = 'ram'
    DISK = 'disk'


# --sprite-cache's default (the owner, 2026-12-28: "do it the same way we do for sound")
DEFAULT_SPRITE_CACHE: Final[SpriteCacheMode] = SpriteCacheMode.DISK

# Rule 9, decision 7: the AnimatedSprite methods a compile runs (found from compile_text_in_slices
# by following every ``self.<name>`` call; tests/sprites/test_sprite_disk_cache.py repeats that
# search and fails on a method missing here or listed without being run). A class that defines
# any of them in its own body loads as it always did, memory cache only
LOADER_STEPS: Final[frozenset[str]] = frozenset({
    '_apply_animation_loop_flag',
    '_compile_of_this_load_in_slices',
    '_convert_static_sprite',
    '_create_optimized_surface',
    '_create_toml_frame',
    '_finish_load',
    '_forget_what_an_editor_noted',
    '_frame_logic_image',
    '_get_current_surface',
    '_load_text_in_slices',
    '_load_toml_animations_in_slices',
    '_log_animation_metadata',
    '_log_frame_debug_info',
    '_log_toml_load_results',
    '_plan_toml_frame',
    '_process_toml_animation_in_slices',
    '_record_pixel_row_repairs',
    '_set_initial_animation',
    '_tinted',
    '_update_surface_and_mark_dirty',
    '_with_tint_and_alpha',
    'build_color_map',
    'compile_text_in_slices',
    'get_current_frame',
    'image',
    'rect',
})


def class_may_use_the_disk(*, sprite_class: type) -> bool:
    """Say whether a sprite class's compiles may be stored and read (decision 7).

    Args:
        sprite_class: The class of the sprite loading.

    Returns:
        False when the class, or a class between it and ``AnimatedSprite`` in its method
        resolution order, defines a loader step (``LOADER_STEPS``): the compile is then that
        class's own and stays in memory. True otherwise. Read at the call: classes are not kept.
    """
    for klass in sprite_class.__mro__:
        if klass is AnimatedSprite:
            return True
        if not LOADER_STEPS.isdisjoint(klass.__dict__):
            return False
    # Not an AnimatedSprite at all: nothing here knows how it loads
    return False


def sprite_cache_root() -> Path | None:
    """Find the cache root.

    Returns:
        The platform cache folder when ``GLITCHYGAMES_SPRITE_CACHE_ROOT`` is unset, its path when
        it is set, or None (no disk layer) when it is empty.
    """
    return disk_cache_files.cache_root(variable=SPRITE_CACHE_ROOT_VARIABLE)


def sprites_directory(*, root: Path, game: str, compile_version: int) -> Path:
    """Name the folder a game's sprites of one compile version live in (rule 1).

    Args:
        root: The cache root (``sprite_cache_root``).
        game: The game's folder name (its package name): one plain name, never a path.
        compile_version: The sprite compile version.

    Returns:
        ``<root>/<game>/sprites/<compile_version>``. A game name that is empty, ``.`` or ``..``,
        has anything but letters, digits, ``_``, ``-`` and ``.``, or is ``engine`` (the engine's
        folder) is refused with a ``ValueError`` (``disk_cache_files.game_directory``).
    """
    return disk_cache_files.game_directory(
        root=root, game=game, kind_folder=SPRITES_FOLDER, version=compile_version
    )


def engine_sprites_directory(*, root: Path, compile_version: int) -> Path:
    """Name the folder the engine's own sprites of one compile version live in (rule 1).

    Args:
        root: The cache root (``sprite_cache_root``).
        compile_version: The sprite compile version.

    Returns:
        ``<root>/engine/sprites/<compile_version>``.
    """
    return disk_cache_files.engine_directory(
        root=root, kind_folder=SPRITES_FOLDER, version=compile_version
    )


def is_engine_file(*, source_path: Path | str | None) -> bool:
    """Say whether a sprite's source file is the engine's own (rule 8, decision 8's path test).

    True when the file's real path is inside the engine package's real directory (the parent of
    ``glitchygames.__file__``, where the engine's assets are, in a checkout, a wheel, a frozen app
    and the browser alike). Both sides are resolved at the call, never kept: a link outside the
    engine pointing at an engine asset is the engine's, and a link inside it pointing outside is
    not. A text with no file, or a path that cannot be resolved, is never the engine's: the file is
    then stored in the loading game's folder, which is always correct, as the cache is keyed by
    content.

    Args:
        source_path: The path the loader read the text from, or None for a text with no file.

    Returns:
        Whether the file is inside the engine package's directory.
    """
    if source_path is None or not str(source_path):
        return False
    engine_directory = Path(required(glitchygames.__file__, what='the engine package file'))
    try:
        return Path(source_path).resolve().is_relative_to(engine_directory.resolve().parent)
    except OSError, RuntimeError:
        return False


def disk_key(*, text: str, sprite_class: type) -> str:
    """Name a compile's file: the text and the loading class, not the source's name (rule 2).

    Args:
        text: The sprite file's TOML text.
        sprite_class: The class of the sprite loading it.

    Returns:
        The sha256 hexdigest of the text's digest joined with the class's qualified name.
    """
    text_digest, _source_name, class_name = sprite_key(
        text=text, source_name='', sprite_class=sprite_class
    )
    return hashlib.sha256(f'{text_digest}\n{class_name}'.encode()).hexdigest()


class FrameEntry(BaseModel):
    """What the JSON block holds of one frame: all but its glyphs, which are in the planes."""

    model_config = ConfigDict(frozen=True, extra='forbid', strict=True)

    duration: int | float
    hitbox: tuple[int, int, int, int] | None
    width: int
    height: int


class SpriteDocument(BaseModel):
    """The JSON block: every ``CompiledSprite`` field that is not a surface, pixels or the text.

    ``loaded_text`` is the caller's (the key's hash proves it is the same text) and
    ``pixel_rows_source`` the caller's source name; both are given to a read, not stored. The
    glyph table (``glyphs``, code points) and its index width (``glyph_bytes``) say how to read
    the planes; ``slice_costs`` is what each slice of the compile cost, so a loading card reading
    the file takes the ticks a compile would. Strict and ``extra='forbid'``: a stored file is
    validated like a request.
    """

    model_config = ConfigDict(frozen=True, extra='forbid', strict=True)

    name: str
    description: str
    tags: tuple[str, ...]
    default_hitbox: tuple[int, int, int, int] | None
    frame_anchor: str
    color_budget: str | None
    color_palette: str | None
    animations: dict[str, tuple[FrameEntry, ...]]
    animation_frame_intervals: dict[str, int | float]
    loop_flags: dict[str, bool]
    animations_without_frame_index: tuple[str, ...]
    unchosen_animation_name: str | None
    game_tables: dict[str, Any]
    transition_data: tuple[dict[str, Any], ...]
    color_map: dict[str, tuple[int, ...]]
    color_order: tuple[str, ...]
    is_one_sprite: bool
    glyphs: tuple[int, ...]
    glyph_bytes: int
    slice_costs: tuple[int, ...]

    @field_validator('frame_anchor')
    @classmethod
    def anchor_is_one_this_build_has(cls, name: str) -> str:
        """Refuse an anchor name ``FrameAnchor`` does not have.

        Returns:
            The name.

        Raises:
            ValueError: The name is not a ``FrameAnchor``.
        """
        if name not in FrameAnchor.__members__:
            message = f'{name!r} is not a frame anchor'
            raise ValueError(message)
        return name


class FileParts(NamedTuple):
    """A file split into its parts (``split_file``)."""

    format_version: int
    compile_version: int
    pygame_version: str
    key_digest: bytes
    document_json: bytes
    planes: bytes


def _rect_as_tuple(rect: pygame.Rect | None) -> tuple[int, int, int, int] | None:
    """Return a rect's four numbers (None for no rect)."""
    return None if rect is None else (rect.x, rect.y, rect.w, rect.h)


def _frame_codes(*, frame: SpriteFrame) -> np.ndarray | None:
    """Return a frame's glyphs as code points, if the file can hold the frame (rule 7).

    Returns:
        One code point per pixel, row-major, or None when the frame's rows were not kept by the
        load, are not ``height`` rows of ``width`` glyphs, or its pixels are not one per glyph.
    """
    rows = frame.loaded_pixel_rows
    width, height = frame.read_only_image.get_size()
    if rows is None or len(rows) != height or any(len(row) != width for row in rows):
        return None
    if len(frame.read_only_pixels) != width * height:
        return None
    return np.frombuffer(''.join(rows).encode(UTF32), dtype='<u4')


def _document_and_planes(*, compiled: CompiledSprite) -> tuple[SpriteDocument, bytes] | None:
    """Split a compile into its JSON block and its glyph planes (rules 4 and 7).

    Returns:
        The document and the planes' bytes, or None when the file cannot hold the compile.
    """
    frames = [frame for frames in compiled.animations.values() for frame in frames]
    codes_of_frames: list[np.ndarray] = []
    for frame in frames:
        codes = _frame_codes(frame=frame)
        if codes is None:
            return None
        codes_of_frames.append(codes)
    glyphs = np.unique(np.concatenate(codes_of_frames)) if codes_of_frames else np.empty(0, '<u4')
    glyph_bytes = next(width for width in GLYPH_INDEX_DTYPES if len(glyphs) <= 2 ** (8 * width))
    index_dtype = GLYPH_INDEX_DTYPES[glyph_bytes]
    planes = b''.join(
        np.searchsorted(glyphs, codes).astype(index_dtype).tobytes() for codes in codes_of_frames
    )
    document = SpriteDocument(
        name=compiled.name,
        description=compiled.description,
        tags=compiled.tags,
        default_hitbox=_rect_as_tuple(compiled.default_hitbox),
        frame_anchor=compiled.frame_anchor.name,
        color_budget=compiled.color_budget,
        color_palette=compiled.color_palette,
        animations={
            name: tuple(
                FrameEntry(
                    duration=frame.duration,
                    hitbox=_rect_as_tuple(frame.hitbox) if frame.has_explicit_hitbox else None,
                    width=frame.read_only_image.get_width(),
                    height=frame.read_only_image.get_height(),
                )
                for frame in animation_frames
            )
            for name, animation_frames in compiled.animations.items()
        },
        animation_frame_intervals=dict(compiled.animation_frame_intervals),
        loop_flags=dict(compiled.loop_flags),
        animations_without_frame_index=tuple(sorted(compiled.animations_without_frame_index)),
        unchosen_animation_name=compiled.unchosen_animation_name,
        game_tables=dict(compiled.game_tables),
        transition_data=compiled.transition_data,
        color_map=dict(compiled.color_map),
        color_order=compiled.color_order,
        is_one_sprite=compiled.is_one_sprite,
        glyphs=tuple(glyphs.tolist()),
        glyph_bytes=glyph_bytes,
        slice_costs=compiled.slice_costs,
    )
    return document, planes


def sprite_file_bytes(*, key: str, compiled: CompiledSprite) -> bytes | None:
    """Build a compile's file, or say it cannot be one (rules 4 and 7).

    Args:
        key: The compile's key (``disk_key``).
        compiled: The compile.

    Returns:
        The file's bytes, or None when the compile is never written: it repaired its text or
        skipped a transition (it logged an error or a warning), a frame's rows were not kept, or
        its JSON block does not read back equal.
    """
    if compiled.pixel_row_repairs or compiled.skipped_transitions:
        return None
    try:
        split = _document_and_planes(compiled=compiled)
        if split is None:
            return None
        document, planes = split
        document_json = document.model_dump_json().encode('utf-8')
        # The round trip, in memory, before any file is made (rule 7)
        if SpriteDocument.model_validate_json(document_json, strict=True) != document:
            return None
    except ValueError:
        # Pydantic's errors are ValueErrors, as are a glyph no UTF-32 holds and a value JSON
        # cannot hold (a TOML date in a game table is not what it reads back as)
        return None
    compressed = zlib.compress(planes, ZLIB_LEVEL)
    pygame_version = pygame.version.ver.encode('utf-8')
    body = b''.join((
        struct.pack(
            FIXED_HEADER_LAYOUT,
            MAGIC,
            SPRITE_CACHE_FORMAT_VERSION,
            SPRITE_COMPILE_VERSION,
            len(pygame_version),
        ),
        pygame_version,
        bytes.fromhex(key),
        struct.pack(LENGTHS_LAYOUT, len(document_json), len(compressed), len(planes)),
        document_json,
        compressed,
    ))
    return body + hashlib.sha256(body).digest()


class _FilePartsError(ValueError):
    """A file is not a whole sprite cache file; the message says why (``split_file``)."""


def split_file(*, data: bytes) -> tuple[FileParts | None, str | None]:
    """Split a file into its parts, checking everything that needs no key (rule 5).

    Returns:
        The parts and None, or None and why the file is not a whole cache file: its digest, magic,
        lengths and zlib block. Versions are the caller's to compare.
    """
    try:
        return _container_of(data=data), None
    except _FilePartsError as error:
        return None, str(error)


def _container_of(*, data: bytes) -> FileParts:
    """Split a file into its parts.

    Returns:
        The parts.

    Raises:
        _FilePartsError: The file is too short, its digest, magic, header or lengths are wrong,
            or its plane block is not zlib data of the length the header says.
    """
    if len(data) < FIXED_HEADER_SIZE + LENGTHS_SIZE + DIGEST_SIZE:
        message = 'too short to be a sprite cache file'
        raise _FilePartsError(message)
    body = data[:-DIGEST_SIZE]
    if hashlib.sha256(body).digest() != data[-DIGEST_SIZE:]:
        message = 'its digest does not match (cut short or changed)'
        raise _FilePartsError(message)
    magic, format_version, compile_version, pygame_length = struct.unpack(
        FIXED_HEADER_LAYOUT, body[:FIXED_HEADER_SIZE]
    )
    position = FIXED_HEADER_SIZE + pygame_length
    key_end = position + DIGEST_SIZE
    if magic != MAGIC or key_end + LENGTHS_SIZE > len(body):
        message = 'not a sprite cache file (no GGSC magic, or its header runs past the end)'
        raise _FilePartsError(message)
    document_length, compressed_length, planes_length = struct.unpack(
        LENGTHS_LAYOUT, body[key_end : key_end + LENGTHS_SIZE]
    )
    document_start = key_end + LENGTHS_SIZE
    compressed_start = document_start + document_length
    if compressed_start + compressed_length != len(body):
        message = 'its lengths do not add up to the file'
        raise _FilePartsError(message)
    inflater = zlib.decompressobj()
    try:
        planes = inflater.decompress(body[compressed_start:], planes_length + 1)
    except zlib.error as error:
        message = f'its plane block is not zlib data ({error})'
        raise _FilePartsError(message) from error
    if len(planes) != planes_length or not inflater.eof:
        message = 'its plane block is not the length the header says'
        raise _FilePartsError(message)
    return FileParts(
        format_version=format_version,
        compile_version=compile_version,
        pygame_version=body[FIXED_HEADER_SIZE:position].decode('utf-8', errors='replace'),
        key_digest=body[position:key_end],
        document_json=body[document_start:compressed_start],
        planes=planes,
    )


def file_problem(data: bytes) -> str | None:
    """Say why a file is not a well-formed sprite cache file, if it is not (rule 5, without a key).

    What a file can be checked for without knowing its text: its digest, magic, lengths, zlib
    block, JSON block and that its planes fit its frames. A read also checks the versions and the
    key it asks for (``DiskSpriteCache.read``); a file of another format version is reported, as
    this build cannot read what it holds. A file written under another compile version or
    pygame-ce is well formed, so it is not a problem here. ``cache_inventory.verify`` (a later
    step) reports this for every file.

    Args:
        data: The file's bytes.

    Returns:
        Why it is not one, or None for a well-formed file.
    """
    container, problem = split_file(data=data)
    if container is None:
        return problem
    if container.format_version != SPRITE_CACHE_FORMAT_VERSION:
        return (
            f"format version {container.format_version}, not this build's "
            f'{SPRITE_CACHE_FORMAT_VERSION}'
        )
    try:
        document = SpriteDocument.model_validate_json(container.document_json, strict=True)
        _glyph_planes(document=document, planes=container.planes)
    except ValueError as error:
        return f'its JSON block or planes are not valid ({error})'
    return None


def _glyph_planes(*, document: SpriteDocument, planes: bytes) -> list[list[tuple[str, ...]]]:
    """Cut the planes into each frame's rows, checking they fit exactly (rule 5).

    Returns:
        Per animation, per frame, the frame's rows.

    Raises:
        ValueError: A frame's plane runs past the planes, the planes are not all used, an index is
            past the glyph table, or a code point is not a character.
    """
    dtype = GLYPH_INDEX_DTYPES.get(document.glyph_bytes)
    if dtype is None:
        message = f'glyph index width {document.glyph_bytes} is not 1, 2 or 4'
        raise ValueError(message)
    glyph_table = np.asarray(document.glyphs, dtype='<u4')
    position = 0
    rows_of_animations: list[list[tuple[str, ...]]] = []
    for entries in document.animations.values():
        rows_of_frames: list[tuple[str, ...]] = []
        for entry in entries:
            count = entry.width * entry.height
            end = position + count * document.glyph_bytes
            if min(entry.width, entry.height) < 1 or end > len(planes):
                message = 'a frame has no pixels or its plane runs past the planes'
                raise ValueError(message)
            indexes = np.frombuffer(planes, dtype=dtype, count=count, offset=position)
            if int(indexes.max()) >= len(glyph_table):
                message = 'a plane names a glyph past the glyph table'
                raise ValueError(message)
            characters = glyph_table[indexes].astype('<u4').tobytes()
            row_bytes = entry.width * BYTES_PER_CODE_POINT
            rows_of_frames.append(
                tuple(
                    characters[start : start + row_bytes].decode(UTF32)
                    for start in range(0, len(characters), row_bytes)
                )
            )
            position = end
        rows_of_animations.append(rows_of_frames)
    if position != len(planes):
        message = 'the planes hold more than the frames use'
        raise ValueError(message)
    return rows_of_animations


class _ReadPlan(NamedTuple):
    """What a good file holds, checked and ready to build frames from (``_read_plan``)."""

    document: SpriteDocument
    rows_of_animations: list[list[tuple[str, ...]]]
    frame_anchor: FrameAnchor


def _read_plan(*, data: bytes, key: str) -> _ReadPlan | None:
    """Check a file for the read it is asked for (rule 5) and cut its planes into frame rows.

    Everything that can refuse a file is here, before any frame is built: once a plan is
    returned, ``_compiled_in_slices`` cannot fail, so a read that has begun yielding slices never
    has to become a miss.

    Returns:
        The plan, or None for a file that is damaged, or was written under another format
        version, compile version, pygame-ce or key.
    """
    container, _problem = split_file(data=data)
    if container is None:
        return None
    if (
        container.format_version != SPRITE_CACHE_FORMAT_VERSION
        or container.compile_version != SPRITE_COMPILE_VERSION
        or container.pygame_version != pygame.version.ver
        or container.key_digest != bytes.fromhex(key)
    ):
        return None
    try:
        document = SpriteDocument.model_validate_json(container.document_json, strict=True)
        return _ReadPlan(
            document=document,
            rows_of_animations=_glyph_planes(document=document, planes=container.planes),
            frame_anchor=FrameAnchor[document.frame_anchor],
        )
    except ValueError, KeyError:
        # A JSON block that is not a SpriteDocument, planes that do not fit it, or an animation
        # anchor this build does not have
        return None


def _compiled_in_slices(
    *, plan: _ReadPlan, text: str, source_name: str, result: SliceResult[CompiledSprite]
) -> Generator[None]:
    """Build a compile from a checked file: the plan read back, then the load's second half.

    The frames are made as a fresh compile makes them (rule 4): each frame's pixels from its
    rows and the color map (``frame_pixels_from_rows``), its image by ``frame_from_plan``, its
    drawn surface and frozen pixels by ``AnimatedSprite.freeze_frame_for_compile``.

    Args:
        plan: The checked file.
        text: The sprite file's TOML text; the compile's ``loaded_text``.
        source_name: What the text came from; the compile's ``pixel_rows_source``.
        result: Where the compile is left, by the piece of work after the last frame's.

    Yields:
        None, after each frame is built: the read's pieces of work (``DiskSpriteCache.
        read_in_slices`` spreads them over the slices the compile took).
    """
    document = plan.document
    color_map = dict(document.color_map)
    animations: dict[str, tuple[SpriteFrame, ...]] = {}
    drawn_surfaces: dict[tuple[str, int], pygame.Surface] = {}
    for (name, entries), rows_of_frames in zip(
        document.animations.items(), plan.rows_of_animations, strict=True
    ):
        frames: list[SpriteFrame] = []
        for index, (entry, rows) in enumerate(zip(entries, rows_of_frames, strict=True)):
            pixels, needs_alpha = frame_pixels_from_rows(
                rows=rows, width=entry.width, height=entry.height, color_map=color_map
            )
            frame = frame_from_plan(
                plan=FramePlan(
                    rows=rows,
                    kept_rows=rows,
                    width=entry.width,
                    height=entry.height,
                    needs_alpha=needs_alpha,
                    pixels=pixels,
                    duration=entry.duration,
                    hitbox=None if entry.hitbox is None else pygame.Rect(entry.hitbox),
                ),
                color_map=color_map,
            )
            drawn_surfaces[name, index] = AnimatedSprite.freeze_frame_for_compile(frame)
            frames.append(frame)
            yield
        animations[name] = tuple(frames)
    compiled = CompiledSprite(
        name=document.name,
        description=document.description,
        tags=document.tags,
        default_hitbox=None
        if document.default_hitbox is None
        else pygame.Rect(document.default_hitbox),
        frame_anchor=plan.frame_anchor,
        color_budget=document.color_budget,
        color_palette=document.color_palette,
        animations=_read_only(animations),
        animation_frame_intervals=_read_only(dict(document.animation_frame_intervals)),
        loop_flags=_read_only(dict(document.loop_flags)),
        animations_without_frame_index=frozenset(document.animations_without_frame_index),
        unchosen_animation_name=document.unchosen_animation_name,
        game_tables=_read_only(dict(document.game_tables)),
        loaded_text=text,
        transition_data=tuple(dict(transition) for transition in document.transition_data),
        pixel_row_repairs=(),
        pixel_rows_source=source_name,
        color_map=_read_only(color_map),
        color_order=document.color_order,
        drawn_surfaces=_read_only(drawn_surfaces),
        is_one_sprite=document.is_one_sprite,
        byte_count=compiled_sprite_bytes(
            animations=animations, drawn_surfaces=drawn_surfaces, text=text
        ),
        slice_costs=document.slice_costs,
    )
    result.make(compiled)


def _advance(*, work: Generator[None]) -> bool:
    """Run one piece of ``_compiled_in_slices``.

    Returns:
        Whether the work has ended (there was no piece left to run).
    """
    try:
        next(work)
    except StopIteration:
        return True
    return False


def _read_only[KeyT, ValueT](mapping: dict[KeyT, ValueT]) -> MappingProxyType[KeyT, ValueT]:
    """Return a read-only view of a dict (a compile's mappings are, as the loader's are)."""
    return MappingProxyType(mapping)


class DiskSpriteCache:
    """Compiled sprites as files in one folder, pruned to a size limit (rules in the module doc)."""

    def __init__(self, *, directory: Path, limit_bytes: int) -> None:
        """Keep sprites in a folder.

        Args:
            directory: The folder, already versioned by the compile version; made on the first
                write.
            limit_bytes: The most the folder's sprite files may hold after ``prune``.
        """
        self._directory = Path(directory)
        self._limit_bytes = limit_bytes
        # Held by the cache, not the module: no module state (the browser's page flushes its
        # IndexedDB-backed files through it)
        self._write_observers = disk_cache_files.WriteObservers()

    @property
    def directory(self) -> Path:
        """The folder this cache reads and writes."""
        return self._directory

    def observe_writes(self, *, observer: Callable[[Path], None]) -> None:
        """Call ``observer`` with each file's path after this cache writes it.

        Args:
            observer: Called with the written file's path, once it is in place.
        """
        self._write_observers.observe(observer=observer)

    def stop_observing_writes(self, *, observer: Callable[[Path], None]) -> None:
        """Stop calling ``observer`` (nothing if it was not observing).

        Args:
            observer: An observer given to ``observe_writes``.
        """
        self._write_observers.stop_observing(observer=observer)

    def path_for(self, *, key: str) -> Path:
        """Name a compile's file.

        Args:
            key: The compile's key (``disk_key``).

        Returns:
            ``<directory>/<key[:2]>/<key>.gsc``.
        """
        return disk_cache_files.file_path(directory=self._directory, key=key, suffix=SPRITE_SUFFIX)

    def read(self, *, text: str, source_name: str, sprite_class: type) -> CompiledSprite | None:
        """Read a text's compile, if a good file holds it (rule 5), all at once.

        The same read as ``read_in_slices``, run to its end: for a load that waits for nobody.

        Args:
            text: The sprite file's TOML text; the compile's ``loaded_text``.
            source_name: What the text came from; the compile's ``pixel_rows_source``.
            sprite_class: The class of the sprite loading it.

        Returns:
            The compile, or None for a miss. A file that is damaged, or written under another
            format version, compile version, pygame-ce or key, is deleted so the next compile
            rewrites it. Nothing is written.
        """
        result: SliceResult[CompiledSprite] = SliceResult()
        run_slices_to_the_end(
            self.read_in_slices(
                text=text, source_name=source_name, sprite_class=sprite_class, result=result
            )
        )
        return result.made() if result.was_made() else None

    def read_in_slices(
        self,
        *,
        text: str,
        source_name: str,
        sprite_class: type,
        result: SliceResult[CompiledSprite],
    ) -> Generator[int]:
        """Read a text's compile a slice at a time, yielding the slices the compile took.

        A file keeps what each slice of its compile cost (``slice_costs``), so a loading card
        reading it takes the ticks a compile would, whatever the cache holds (decision 11). The
        read's own work is spread over those slices, a frame's build to a slice: before the first
        slice the file is checked and cut into frame rows (the zlib block, the JSON block, the
        planes), then each slice builds one more frame, and the slices left over do nothing. A
        read that did it all before its first slice was one frame the size of the whole sprite:
        Zombies' dex (94 frames) took 97 ms in the browser's first warm frame against the
        compile's largest slice of 41 ms (bugs/2026-12-29-warm-sprite-cache-read-was-one-frame.md).

        Args:
            text: The sprite file's TOML text; the compile's ``loaded_text``.
            source_name: What the text came from; the compile's ``pixel_rows_source``.
            sprite_class: The class of the sprite loading it.
            result: Where the compile is left when the read ends; left empty for a miss, which
                yields nothing (a damaged or foreign file is deleted, as ``read`` says).

        Yields:
            int: Each stored slice's cost, in pieces.
        """
        key = disk_key(text=text, sprite_class=sprite_class)
        path = self.path_for(key=key)
        try:
            data = disk_cache_files.read_whole(path=path)
        except OSError:
            return
        plan = _read_plan(data=data, key=key)
        if plan is None:
            path.unlink(missing_ok=True)
            return
        work = _compiled_in_slices(plan=plan, text=text, source_name=source_name, result=result)
        ended = False
        for cost in plan.document.slice_costs:
            if not ended:
                ended = _advance(work=work)
            yield cost
        while not ended:
            ended = _advance(work=work)

    @contextlib.contextmanager
    def write_lock(self, *, text: str, sprite_class: type) -> Generator[bool]:
        """Hold a compile's cross-process write lock while it is read again, compiled and written.

        Args:
            text: The sprite file's TOML text.
            sprite_class: The class of the sprite loading it.

        Yields:
            Whether the lock is held (False after ``WRITE_LOCK_TIMEOUT_SECONDS``: write nothing).
            Always True in the browser, which takes no lock.
        """
        key = disk_key(text=text, sprite_class=sprite_class)
        with disk_cache_files.write_lock(
            path=self.path_for(key=key),
            timeout_seconds=WRITE_LOCK_TIMEOUT_SECONDS,
            logger=log,
            description=f'Sprite {key}',
        ) as held:
            yield held

    def write(self, *, text: str, sprite_class: type, compiled: CompiledSprite) -> bool:
        """Keep a compile (rules 6 and 7).

        Args:
            text: The sprite file's TOML text.
            sprite_class: The class of the sprite that compiled it.
            compiled: The compile.

        Returns:
            Whether it was written. False when the compile is never written (rule 7) or the
            system refused the write (logged). A written file is told to the observers.
        """
        key = disk_key(text=text, sprite_class=sprite_class)
        data = sprite_file_bytes(key=key, compiled=compiled)
        if data is None:
            log.debug('Sprite %s is not written to the disk cache: it cannot be read back', key)
            return False
        path = self.path_for(key=key)
        written = disk_cache_files.write_aside_then_replace(
            path=path, data=data, logger=log, description=f'Sprite {key}'
        )
        if written:
            self._write_observers.notify(path=path)
        return written

    def has(self, *, text: str, sprite_class: type) -> bool:
        """Say whether a compile's file is in this folder (not whether it reads back).

        Args:
            text: The sprite file's TOML text.
            sprite_class: The class of the sprite loading it.

        Returns:
            Whether the file exists.
        """
        return self.path_for(key=disk_key(text=text, sprite_class=sprite_class)).is_file()

    def size_bytes(self) -> int:
        """Total the folder's sprite files.

        Returns:
            Their bytes (0 when the folder does not exist).
        """
        return disk_cache_files.total_bytes(directory=self._directory, suffix=SPRITE_SUFFIX)

    def prune(self) -> None:
        """Remove stale temporary files, then the oldest written sprites until under the limit."""
        disk_cache_files.prune(
            directory=self._directory, suffix=SPRITE_SUFFIX, limit_bytes=self._limit_bytes
        )


class SpriteDiskLayers:
    """A context's two layers: the game's folder and the engine's (rule 8)."""

    def __init__(self, *, game: DiskSpriteCache, engine: DiskSpriteCache) -> None:
        """Hold the two layers.

        Args:
            game: The running game's layer (``<root>/<game>/sprites/<compile version>/``; no
                game: ``no-game``).
            engine: The engine's layer (``<root>/engine/sprites/<compile version>/``).
        """
        self.game = game
        self.engine = engine

    def read(self, *, text: str, source_name: str, sprite_class: type) -> CompiledSprite | None:
        """Read a text's compile from the game's folder, then the engine's, all at once.

        The text is the same compile in both, so the order changes only which copy is read, never
        the sprite: the game's copy wins when both exist.

        Args:
            text: The sprite file's TOML text.
            source_name: What the text came from.
            sprite_class: The class of the sprite loading it.

        Returns:
            The compile, or None when neither folder has a good file.
        """
        result: SliceResult[CompiledSprite] = SliceResult()
        run_slices_to_the_end(
            self.read_in_slices(
                text=text, source_name=source_name, sprite_class=sprite_class, result=result
            )
        )
        return result.made() if result.was_made() else None

    def read_in_slices(
        self,
        *,
        text: str,
        source_name: str,
        sprite_class: type,
        result: SliceResult[CompiledSprite],
    ) -> Generator[int]:
        """Read as ``read`` does, a slice at a time (``DiskSpriteCache.read_in_slices``).

        Args:
            text: The sprite file's TOML text.
            source_name: What the text came from.
            sprite_class: The class of the sprite loading it.
            result: Where the compile is left; empty when neither folder has a good file (which
                yields nothing).

        Yields:
            int: Each stored slice's cost, in pieces, of the first folder that has a good file.
        """
        for layer in (self.game, self.engine):
            yield from layer.read_in_slices(
                text=text, source_name=source_name, sprite_class=sprite_class, result=result
            )
            if result.was_made():
                return

    def layer_for(self, *, source_path: Path | str | None) -> DiskSpriteCache:
        """Pick the layer a compile of a source file is written to (rule 8).

        Args:
            source_path: The path the text was read from, or None for a text with no file.

        Returns:
            The engine's layer for a file inside the engine package's directory, else the game's.
        """
        return self.engine if is_engine_file(source_path=source_path) else self.game

    def write(
        self,
        *,
        text: str,
        sprite_class: type,
        compiled: CompiledSprite,
        source_path: Path | str | None,
    ) -> bool:
        """Keep a compile in the one layer its source file belongs to (rule 8).

        Args:
            text: The sprite file's TOML text.
            sprite_class: The class of the sprite that compiled it.
            compiled: The compile.
            source_path: The path the text was read from, or None for a text with no file.

        Returns:
            Whether it was written (``DiskSpriteCache.write``).
        """
        return self.layer_for(source_path=source_path).write(
            text=text, sprite_class=sprite_class, compiled=compiled
        )

    def store(
        self,
        *,
        text: str,
        sprite_class: type,
        compiled: CompiledSprite,
        source_path: Path | str | None,
    ) -> bool:
        """Keep a fresh compile for later launches, if no other process just did (rule 8b).

        The write lock of the file's folder is taken first, and the file looked for again under
        it: a second process loading the same text at once writes nothing more.

        Args:
            text: The sprite file's TOML text.
            sprite_class: The class of the sprite that compiled it.
            compiled: The compile.
            source_path: The path the text was read from, or None for a text with no file.

        Returns:
            Whether this call wrote the file (False when the compile is never written, another
            process wrote it first, the lock timed out, or the system refused the write).
        """
        layer = self.layer_for(source_path=source_path)
        with layer.write_lock(text=text, sprite_class=sprite_class) as held:
            if not held or layer.has(text=text, sprite_class=sprite_class):
                return False
            return layer.write(text=text, sprite_class=sprite_class, compiled=compiled)


def layers_in(*, root: Path, game: str) -> SpriteDiskLayers:
    """Make a game's two layers under a cache root, at this build's compile version.

    Args:
        root: The cache root (``sprite_cache_root``).
        game: The game's folder name (its package name, or ``no-game``).

    Returns:
        The layers, with the game's limit (64 MB) and the engine's (8 MB). Nothing is pruned or
        swept here (``current_layers`` does that, on the first load).

        A game name that is not one plain name, or is ``engine``, is refused with a
        ``ValueError`` (``sprites_directory``).
    """
    return SpriteDiskLayers(
        game=DiskSpriteCache(
            directory=sprites_directory(
                root=root, game=game, compile_version=SPRITE_COMPILE_VERSION
            ),
            limit_bytes=DISK_CACHE_LIMIT_BYTES,
        ),
        engine=DiskSpriteCache(
            directory=engine_sprites_directory(root=root, compile_version=SPRITE_COMPILE_VERSION),
            limit_bytes=ENGINE_DISK_CACHE_LIMIT_BYTES,
        ),
    )


# Each engine context's layers, by (cache root, game folder): made on the first load that asks
# for them, so a context's sprites go to its own game's folder (an Arcade tile's too). The layers
# hold paths and limits only; a root a test points elsewhere is another entry
SPRITE_DISK_LAYERS_SLOT: ContextSlot[dict[tuple[Path, str], SpriteDiskLayers | None]] = ContextSlot(
    name='glitchygames.sprites.disk_cache.layers',
    factory=dict,
    capture=capture_dict_items,
)


# Each engine context's observers of its sprite layers' writes (observe_sprite_writes), told the
# path of each file written once it is in place: the browser's page flushes its IndexedDB-backed
# files there. A slot, not module state, so the page may register before any layer is made
SPRITE_WRITE_OBSERVERS_SLOT: ContextSlot[list[Callable[[Path], None]]] = ContextSlot(
    name='glitchygames.sprites.disk_cache.write_observers',
    factory=list,
    capture=capture_list_items,
)


def observe_sprite_writes(*, observer: Callable[[Path], None]) -> None:
    """Call ``observer`` with each sprite file's path after a layer of this context writes it.

    Args:
        observer: Called with the written file's path, once it is in place. It hears the layers
            made later too (``_new_layers``).
    """
    current_context().value(slot=SPRITE_WRITE_OBSERVERS_SLOT).append(observer)


def stop_observing_sprite_writes(*, observer: Callable[[Path], None]) -> None:
    """Stop calling ``observer`` (nothing if it was not observing).

    Args:
        observer: An observer given to ``observe_sprite_writes``.
    """
    observers = current_context().value(slot=SPRITE_WRITE_OBSERVERS_SLOT)
    with contextlib.suppress(ValueError):
        observers.remove(observer)


def _running_game_folder_and_mode() -> tuple[str, SpriteCacheMode]:
    """Read the engine context's game folder and ``--sprite-cache`` mode, at the call.

    Returns:
        The game's folder name (its scene class's top-level package, as the sound cache's: the
        class the context's engine was given), or ``no-game`` with none running, and the mode
        (``DEFAULT_SPRITE_CACHE`` with no engine).
    """
    # Imported here: the engine and the replay package import the sprites
    from glitchygames.engine.game_engine import CURRENT_ENGINE_SLOT
    from glitchygames.replay.tools.identity import game_package

    game_engine = current_context().value(slot=CURRENT_ENGINE_SLOT).engine
    if game_engine is None:
        return NO_GAME_CACHE_FOLDER, DEFAULT_SPRITE_CACHE
    mode = SpriteCacheMode(game_engine.options.get('sprite_cache', DEFAULT_SPRITE_CACHE.value))
    game = game_engine.game
    return (NO_GAME_CACHE_FOLDER if game is None else game_package(game=game)), mode


def current_layers() -> SpriteDiskLayers | None:
    """Find the layers a load now uses (rule 9), making them on the first ask.

    Returns:
        The running game's two layers, or None for no disk layer: ``--sprite-cache ram``, or
        ``GLITCHYGAMES_SPRITE_CACHE_ROOT`` empty (the test harness's setting). New layers are
        pruned to their limits as they are made; nothing is written by asking.
    """
    root = sprite_cache_root()
    if root is None:
        return None
    game, mode = _running_game_folder_and_mode()
    if mode is SpriteCacheMode.RAM:
        return None
    layers_by_folder = current_context().value(slot=SPRITE_DISK_LAYERS_SLOT)
    if (root, game) not in layers_by_folder:
        layers_by_folder[root, game] = _new_layers(root=root, game=game)
    return layers_by_folder[root, game]


def _new_layers(*, root: Path, game: str) -> SpriteDiskLayers | None:
    """Make a game's layers and prune them to their limits.

    Returns:
        The layers, or None when the cache refuses the game's name (``engine``, or not one plain
        name): that game's sprites then load as ``--sprite-cache ram`` does, said once.
    """
    try:
        layers = layers_in(root=root, game=game)
    except ValueError as error:
        log.warning('--sprite-cache disk runs as ram for the game %r: %s', game, error)
        return None
    observers = current_context().value(slot=SPRITE_WRITE_OBSERVERS_SLOT)

    def tell_the_observers(path: Path) -> None:
        # A copy: an observer may stop observing while it is told
        for observer in observers.copy():
            observer(path)

    layers.game.observe_writes(observer=tell_the_observers)
    layers.engine.observe_writes(observer=tell_the_observers)
    _sweep_older_versions(root=root, game=game)
    layers.game.prune()
    layers.engine.prune()
    return layers


def _sweep_older_versions(*, root: Path, game: str) -> None:
    """Remove a game's folders of older compile versions, and the engine's but two (decision 2).

    Pruning looks only at the current version's folder, so a launch sweeps its own game's older
    ones; the engine folder is shared by games of different builds, so it keeps its own version and
    the newest other (the sound cache's rule: ``audio.engine._disk_layers``).
    """
    # Imported here: the inventory imports this module for its names
    from glitchygames.sprites import cache_inventory

    swept = cache_inventory.clear(root=root, game=game, stale_only=True)
    if swept.removed_sprites:
        log.info(
            'Removed %d sprites of older compile versions from the %s sprite cache (%d bytes)',
            swept.removed_sprites,
            game,
            swept.freed_bytes,
        )
    engine_swept = cache_inventory.keep_newest_engine_versions(
        root=root, compile_version=SPRITE_COMPILE_VERSION
    )
    if engine_swept.removed_sprites:
        log.info(
            'Removed %d sprites of older compile versions from the engine sprite cache (%d bytes)',
            engine_swept.removed_sprites,
            engine_swept.freed_bytes,
        )


def disk_layers_for(*, sprite_class: type) -> SpriteDiskLayers | None:
    """Find the layers a load by a class of sprite uses (rule 9, decision 7).

    Args:
        sprite_class: The class of the sprite loading.

    Returns:
        ``current_layers()``, or None when the class overrides a loader step (its compile stays
        in memory) or there is no disk layer.
    """
    if not class_may_use_the_disk(sprite_class=sprite_class):
        return None
    return current_layers()
