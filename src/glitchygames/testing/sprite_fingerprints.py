"""Pixel fingerprints of sprite files: what each frame draws, recorded so any change is seen.

No other check looks at what a sprite file draws: a review recolored one pixel of a shipped
sprite and every test and every recording still passed, since replays compare geometry and state,
not pixels (the owner, 2026-12-21). So every frame of every sprite file gets a fingerprint, taken
through the engine's loader (``SpriteFactory.load_sprite``) and recorded, per file, animation and
frame, in one committed text file; a later run compares. A deliberate art change re-takes them,
as a golden is re-recorded, and the re-take is reviewed in the diff.

A frame's fingerprint is its size and a digest of the RGBA pixels its loaded surface draws
(``frame_rgba_bytes``): read with ``pygame.image.tobytes`` in RGBA order, so it is the same
whatever the display's pixel format, a pixel the frame's colorkey hides counts as transparent,
and every transparent pixel counts as (0, 0, 0, 0), as it draws nothing whatever its color. The
digest is the first ``DIGEST_HEX_LENGTH`` hex digits of the SHA-256 of those bytes.

A file the engine refuses is recorded with its refusal (``load_error``, the file's own path
replaced by its recorded name), so a file that starts or stops loading is a difference too.

The recording is TOML, written through tomlkit like every TOML write, sorted by path, one line per
frame, so a re-take reads well in a diff::

    from glitchygames.testing import sprite_fingerprints

    recorded = sprite_fingerprints.parse_fingerprints(text=path.read_text(encoding='utf-8'))
    current = sprite_fingerprints.sprite_fingerprint(sprite_file=sprite_file, name=name)
    problems = sprite_fingerprints.sprite_differences(
        recorded=sprite_fingerprints.by_name(fingerprints=recorded).get(name), current=current
    )

A sprite loads through ``SpriteFactory.load_sprite``, which needs a display set
(``pygame.display.set_mode``), as every sprite load does; nothing is drawn to it. This
repository's recording is ``tests/fixtures/sprite_pixel_fingerprints.toml``, written by
``uv run python -m scripts.record_sprite_fingerprints`` and checked by
tests/test_repository_sprite_pixel_fingerprints.py.
"""

from __future__ import annotations

import hashlib
import tomllib
from typing import TYPE_CHECKING, Final

import numpy as np
import pygame
import tomlkit
from pydantic import BaseModel, ConfigDict
from tomlkit.items import AoT

from glitchygames.sprites import SpriteFactory
from glitchygames.testing.sprite_files import repository_sprite_files

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

    from tomlkit.items import Table

DIGEST_HEX_LENGTH: Final = 16
RGBA_CHANNEL_COUNT: Final = 4
ALPHA_CHANNEL: Final = 3
# The recording's tables and keys
SPRITE_FILE_TABLE: Final = 'sprite_file'
ANIMATION_TABLE: Final = 'animation'
FRAMES_KEY: Final = 'frames'
FRAME_INDENT: Final = '    '
# What the engine's loader raises for a file it refuses
LOAD_ERRORS: Final = (ValueError, OSError, KeyError, TypeError)


class FrameFingerprint(BaseModel):
    """One frame: its size and the digest of the RGBA pixels it draws."""

    model_config = ConfigDict(frozen=True, extra='forbid', strict=True)

    frame: int
    width: int
    height: int
    rgba_digest: str


class AnimationFingerprint(BaseModel):
    """One animation: every frame's fingerprint, in frame order."""

    model_config = ConfigDict(frozen=True, extra='forbid', strict=True)

    name: str
    frames: tuple[FrameFingerprint, ...]


class SpriteFingerprint(BaseModel):
    """One sprite file: every animation's fingerprints, sorted by name, or why it did not load."""

    model_config = ConfigDict(frozen=True, extra='forbid', strict=True)

    path: str
    animations: tuple[AnimationFingerprint, ...] = ()
    load_error: str = ''


def frame_rgba_bytes(*, surface: pygame.Surface) -> bytes:
    """Return the RGBA bytes a frame's surface draws, the same on every display.

    Row by row, four bytes a pixel. A pixel the surface's colorkey hides, and every pixel of
    alpha 0, is (0, 0, 0, 0): it draws nothing, whatever its color.

    Args:
        surface: The frame's surface.

    Returns:
        bytes: The pixels.

    """
    rgba = (
        np
        .frombuffer(pygame.image.tobytes(surface, 'RGBA'), dtype=np.uint8)
        .reshape(-1, RGBA_CHANNEL_COUNT)
        .copy()
    )
    colorkey = surface.get_colorkey()
    if colorkey is not None:
        keyed = np.all(rgba[:, :ALPHA_CHANNEL] == tuple(colorkey)[:ALPHA_CHANNEL], axis=1)
        rgba[keyed, ALPHA_CHANNEL] = 0
    rgba[rgba[:, ALPHA_CHANNEL] == 0] = 0
    return rgba.tobytes()


def frame_fingerprint(*, frame: int, surface: pygame.Surface) -> FrameFingerprint:
    """Return one frame's fingerprint.

    Args:
        frame: The frame's position in its animation.
        surface: The frame's surface.

    Returns:
        FrameFingerprint: Its size and pixel digest.

    """
    width, height = surface.get_size()
    digest = hashlib.sha256(frame_rgba_bytes(surface=surface)).hexdigest()
    return FrameFingerprint(
        frame=frame, width=width, height=height, rgba_digest=digest[:DIGEST_HEX_LENGTH]
    )


def sprite_fingerprint(*, sprite_file: Path, name: str) -> SpriteFingerprint:
    """Load one sprite file through the engine's loader and fingerprint every frame.

    Args:
        sprite_file: The sprite file.
        name: The name it is recorded under (the repository-relative path).

    Returns:
        SpriteFingerprint: The fingerprints, or the loader's refusal.

    """
    try:
        sprite = SpriteFactory.load_sprite(filename=str(sprite_file))
    except LOAD_ERRORS as error:
        message = str(error).replace(str(sprite_file), name)
        return SpriteFingerprint(path=name, load_error=f'{type(error).__name__}: {message}')
    animations = tuple(
        AnimationFingerprint(
            name=animation_name,
            frames=tuple(
                frame_fingerprint(frame=position, surface=frame.read_only_image)
                for position, frame in enumerate(sprite.animations[animation_name])
            ),
        )
        for animation_name in sorted(sprite.animations)
    )
    return SpriteFingerprint(path=name, animations=animations)


def repository_fingerprints(*, repository_root: Path) -> list[SpriteFingerprint]:
    """Fingerprint every sprite file a repository tracks (``repository_sprite_files``).

    Args:
        repository_root: The repository (a git checkout).

    Returns:
        list[SpriteFingerprint]: One per file, named by its path from the root, in path order.

    """
    return [
        sprite_fingerprint(
            sprite_file=sprite_file, name=sprite_file.relative_to(repository_root).as_posix()
        )
        for sprite_file in repository_sprite_files(repository_root=repository_root)
    ]


def _animation_table(*, animation: AnimationFingerprint) -> Table:
    """Return one animation's table: its name, then its frames, one inline table per line.

    Returns:
        Table: The table.

    """
    frames = tomlkit.array()
    for frame in animation.frames:
        inline = tomlkit.inline_table()
        for key, value in frame.model_dump().items():
            inline.add(key, value)
        frames.add_line(inline, indent=FRAME_INDENT)
    frames.add_line(indent='')
    table = tomlkit.table()
    table.add('name', animation.name)
    table.add(FRAMES_KEY, frames)
    return table


def fingerprints_text(*, fingerprints: Iterable[SpriteFingerprint], header: str) -> str:
    """Return fingerprints as TOML text: sorted by path, one line per frame.

    Args:
        fingerprints: The fingerprints.
        header: The comment the text starts with (what wrote it, how to re-take it).

    Returns:
        str: The text.

    """
    document = tomlkit.document()
    for line in header.splitlines():
        document.add(tomlkit.comment(line))
    sprite_tables: list[Table] = []
    for fingerprint in sorted(fingerprints, key=lambda sprite: sprite.path):
        table = tomlkit.table()
        table.add('path', fingerprint.path)
        if fingerprint.load_error:
            table.add('load_error', fingerprint.load_error)
        if fingerprint.animations:
            table.add(
                ANIMATION_TABLE,
                AoT([
                    _animation_table(animation=animation) for animation in fingerprint.animations
                ]),
            )
        sprite_tables.append(table)
    document.add(SPRITE_FILE_TABLE, AoT(sprite_tables))
    return tomlkit.dumps(document)


def parse_fingerprints(*, text: str) -> list[SpriteFingerprint]:
    """Read fingerprints back from a recording's text, validating every value.

    Args:
        text: The recording's text.

    Returns:
        list[SpriteFingerprint]: The fingerprints, in the text's order.

    """
    document = tomllib.loads(text)
    return [
        SpriteFingerprint(
            path=sprite['path'],
            load_error=sprite.get('load_error', ''),
            animations=tuple(
                AnimationFingerprint(
                    name=animation['name'],
                    frames=tuple(FrameFingerprint(**frame) for frame in animation[FRAMES_KEY]),
                )
                for animation in sprite.get(ANIMATION_TABLE, [])
            ),
        )
        for sprite in document.get(SPRITE_FILE_TABLE, [])
    ]


def by_name(*, fingerprints: Iterable[SpriteFingerprint]) -> dict[str, SpriteFingerprint]:
    """Index fingerprints by their path.

    Args:
        fingerprints: The fingerprints.

    Returns:
        dict[str, SpriteFingerprint]: Path -> its fingerprint.

    """
    return {fingerprint.path: fingerprint for fingerprint in fingerprints}


def _frame_lines(*, where: str, recorded: FrameFingerprint, current: FrameFingerprint) -> list[str]:
    """Return a line for a frame whose size or pixels differ from its recording.

    Returns:
        list[str]: One line, or none when the frame is unchanged.

    """
    if (recorded.width, recorded.height) != (current.width, current.height):
        return [
            f'{where}: size {recorded.width}x{recorded.height} -> {current.width}x{current.height}'
        ]
    if recorded.rgba_digest != current.rgba_digest:
        return [f'{where}: pixels changed']
    return []


def _animation_lines(
    *, path: str, recorded: AnimationFingerprint, current: AnimationFingerprint
) -> list[str]:
    """Return a line per frame of one animation that differs from its recording.

    Returns:
        list[str]: The lines (empty when the animation is unchanged).

    """
    lines: list[str] = []
    for recorded_frame, current_frame in zip(recorded.frames, current.frames, strict=False):
        lines.extend(
            _frame_lines(
                where=f'{path} animation {current.name!r} frame {current_frame.frame}',
                recorded=recorded_frame,
                current=current_frame,
            )
        )
    if len(recorded.frames) != len(current.frames):
        lines.append(
            f'{path} animation {current.name!r}: {len(recorded.frames)} frames recorded, '
            f'{len(current.frames)} now'
        )
    return lines


def sprite_differences(
    *, recorded: SpriteFingerprint | None, current: SpriteFingerprint
) -> list[str]:
    """Return one line per difference between a sprite file's recording and what it draws now.

    Each line names the file and, for a frame, its animation and frame.

    Args:
        recorded: The file's recorded fingerprint, or None when it has none.
        current: Its fingerprint now.

    Returns:
        list[str]: The lines (empty when they agree).

    """
    path = current.path
    if recorded is None:
        return [f'{path}: no fingerprint recorded']
    if recorded.load_error != current.load_error:
        return [f'{path}: load error {recorded.load_error!r} -> {current.load_error!r}']
    recorded_animations = {animation.name: animation for animation in recorded.animations}
    current_animations = {animation.name: animation for animation in current.animations}
    lines = [
        f'{path} animation {name!r}: only '
        f'{"recorded" if name in recorded_animations else "in the file now"}'
        for name in sorted(recorded_animations.keys() ^ current_animations.keys())
    ]
    for name in sorted(recorded_animations.keys() & current_animations.keys()):
        lines.extend(
            _animation_lines(
                path=path, recorded=recorded_animations[name], current=current_animations[name]
            )
        )
    return lines


def stale_fingerprints(
    *, recorded: Iterable[SpriteFingerprint], sprite_file_names: Iterable[str]
) -> list[str]:
    """Return a line per recorded fingerprint whose sprite file is no longer found.

    Args:
        recorded: The recorded fingerprints.
        sprite_file_names: The names of the sprite files found now.

    Returns:
        list[str]: The lines, sorted (empty when every fingerprint has its file).

    """
    found = set(sprite_file_names)
    return sorted(
        f'{fingerprint.path}: fingerprint recorded, but no such sprite file'
        for fingerprint in recorded
        if fingerprint.path not in found
    )


def differences(
    *, recorded: Iterable[SpriteFingerprint], current: Iterable[SpriteFingerprint]
) -> list[str]:
    """Return one line per difference between two whole recordings.

    Args:
        recorded: The recorded fingerprints.
        current: The fingerprints now.

    Returns:
        list[str]: The stale fingerprints' lines, then each current file's, by path.

    """
    recorded_by_name = by_name(fingerprints=recorded)
    current_by_name = by_name(fingerprints=current)
    lines = stale_fingerprints(
        recorded=recorded_by_name.values(), sprite_file_names=current_by_name
    )
    for name in sorted(current_by_name):
        lines.extend(
            sprite_differences(recorded=recorded_by_name.get(name), current=current_by_name[name])
        )
    return lines
