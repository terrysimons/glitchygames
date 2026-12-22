"""Today's hitboxes and drawn frames of sprite files, recorded so a later engine change is measured.

Sprite format version 2 changes transparency (only alpha 0 hides) and fits a sprite without a
hitbox in its file to its visible pixels (plans/2026-11-25-sprite-cleanup.md, Task 5b). Before the
engine changes, this records, for every frame of every sprite file, what today's engine does: the
hitbox the sprite collides with, whether the file declares it, the kind of surface the frame draws
from (keyed, per-pixel alpha or opaque) and a digest of the drawn frame over black and over white
(a transparent pixel shows the background, so the two digests together pin which pixels are
transparent and every visible pixel's color). The recording is TOML text, written through tomlkit
like every TOML write; ``scripts/audit_hitboxes.py --baseline`` writes it for the repository's
sprite files, and Task 5b's tests compare the changed engine's records with it: every difference
must be on the owner's approved list.

Each record is a frozen pydantic model, so a recording read back is validated, and the same models
are what a comparison works on::

    from glitchygames.testing import sprite_baseline

    records = [sprite_baseline.sprite_record(sprite_file=path, name='paddle.toml')]
    text = sprite_baseline.baseline_text(records=records)
    assert sprite_baseline.parse_baseline(text=text) == records

The load, the walk over drawn frames and the walk over the repository's sprite files are the
pixel fingerprints' (``glitchygames.testing.sprite_fingerprints``: ``load_sprite_or_refusal``,
whose refusal names the file by its recorded name, never its own path; ``drawn_frames``;
``repository_sprite_records``); only the hitbox, the surface kind and the two digests are this
module's own.

A sprite loads through ``SpriteFactory.load_sprite``, which needs a display set
(``pygame.display.set_mode``), as every sprite load does.
"""

from __future__ import annotations

import hashlib
import tomllib
from enum import StrEnum
from typing import TYPE_CHECKING, Final

import pygame
import tomlkit
from pydantic import BaseModel, ConfigDict

from glitchygames.testing import sprite_fingerprints

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

    from glitchygames.sprites import AnimatedSprite

BLACK: Final = (0, 0, 0)
WHITE: Final = (255, 255, 255)
DIGEST_HEX_LENGTH: Final = 16


class FrameSurfaceKind(StrEnum):
    """The kind of surface a frame draws from."""

    KEYED = 'keyed'
    PER_PIXEL_ALPHA = 'per-pixel-alpha'
    OPAQUE = 'opaque'


class FrameRecord(BaseModel):
    """One frame: its hitbox, whether the file declares it, its surface and its drawn pixels."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    animation: str
    frame_index: int
    hitbox: tuple[int, int, int, int]
    hitbox_declared: bool
    surface: FrameSurfaceKind
    over_black: str
    over_white: str


class SpriteRecord(BaseModel):
    """One sprite file: every frame's record, or why the file did not load."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    name: str
    frames: tuple[FrameRecord, ...] = ()
    load_error: str = ''


def _surface_kind(*, surface: pygame.Surface) -> FrameSurfaceKind:
    """Return the kind of surface: per-pixel alpha, keyed (a colorkey) or opaque.

    Returns:
        FrameSurfaceKind: The kind.

    """
    if surface.get_flags() & pygame.SRCALPHA:
        return FrameSurfaceKind.PER_PIXEL_ALPHA
    if surface.get_colorkey() is not None:
        return FrameSurfaceKind.KEYED
    return FrameSurfaceKind.OPAQUE


def _digest_over(*, surface: pygame.Surface, background: tuple[int, int, int]) -> str:
    """Return a short digest of the surface drawn over a plain background.

    Returns:
        str: The first hex digits of the SHA-256 of the drawn RGB bytes.

    """
    canvas = pygame.Surface(surface.get_size())
    canvas.fill(background)
    canvas.blit(surface, (0, 0))
    drawn = pygame.image.tobytes(canvas, 'RGB')
    return hashlib.sha256(drawn).hexdigest()[:DIGEST_HEX_LENGTH]


def _frame_records(*, sprite: AnimatedSprite) -> tuple[FrameRecord, ...]:
    """Return a record for every frame of every animation, in load order.

    The frames are walked as the fingerprints walk them (``sprite_fingerprints.drawn_frames``):
    the hitbox is read while its frame is shown.

    Returns:
        tuple[FrameRecord, ...]: The records.

    """
    records: list[FrameRecord] = []
    for drawn in sprite_fingerprints.drawn_frames(sprite=sprite):
        hitbox = sprite.hitbox
        records.append(
            FrameRecord(
                animation=drawn.animation,
                frame_index=drawn.frame_index,
                hitbox=(hitbox.x, hitbox.y, hitbox.width, hitbox.height),
                hitbox_declared=drawn.frame.has_explicit_hitbox
                or sprite.default_hitbox is not None,
                surface=_surface_kind(surface=drawn.image),
                over_black=_digest_over(surface=drawn.image, background=BLACK),
                over_white=_digest_over(surface=drawn.image, background=WHITE),
            )
        )
    return tuple(records)


def sprite_record(*, sprite_file: Path, name: str) -> SpriteRecord:
    """Load one sprite file with today's engine and record every frame.

    A file the engine refuses is recorded with the refusal, so the comparison sees it too.

    Args:
        sprite_file: The sprite file.
        name: The name it is recorded under (the repository-relative path).

    Returns:
        SpriteRecord: The record.

    """
    sprite = sprite_fingerprints.load_sprite_or_refusal(sprite_file=sprite_file, name=name)
    if isinstance(sprite, str):
        return SpriteRecord(name=name, load_error=sprite)
    return SpriteRecord(name=name, frames=_frame_records(sprite=sprite))


def baseline_text(*, records: Iterable[SpriteRecord]) -> str:
    """Return the records as TOML text, one ``[[sprite]]`` table each, sorted by name.

    Returns:
        str: The text.

    """
    document = tomlkit.document()
    document.add(tomlkit.comment('Written by scripts/audit_hitboxes.py --baseline; do not edit'))
    sprites: list[dict[str, object]] = []
    for record in sorted(records, key=lambda sprite: sprite.name):
        table: dict[str, object] = {'name': record.name}
        if record.load_error:
            table['load_error'] = record.load_error
        if record.frames:
            table['frame'] = [frame.model_dump(mode='json') for frame in record.frames]
        sprites.append(table)
    document['sprite'] = sprites
    return tomlkit.dumps(document)


def parse_baseline(*, text: str) -> list[SpriteRecord]:
    """Read records back from a recording's text, validating every value.

    Returns:
        list[SpriteRecord]: The records, in the text's order.

    """
    document = tomllib.loads(text)
    return [
        SpriteRecord(
            name=sprite['name'],
            load_error=sprite.get('load_error', ''),
            frames=tuple(FrameRecord(**frame) for frame in sprite.get('frame', [])),
        )
        for sprite in document.get('sprite', [])
    ]


def _frame_differences(*, name: str, before: FrameRecord, after: FrameRecord) -> list[str]:
    """Return one line per value that differs between two records of the same frame.

    Returns:
        list[str]: The lines (empty when the frame is unchanged).

    """
    where = f'{name} {before.animation}[{before.frame_index}]'
    lines: list[str] = []
    if before.hitbox != after.hitbox:
        declared = 'declared' if before.hitbox_declared else 'default'
        lines.append(f'{where}: {declared} hitbox {before.hitbox} -> {after.hitbox}')
    if before.surface != after.surface:
        lines.append(f'{where}: surface {before.surface} -> {after.surface}')
    if (before.over_black, before.over_white) != (after.over_black, after.over_white):
        lines.append(f'{where}: drawn pixels changed')
    return lines


def differences(*, before: Iterable[SpriteRecord], after: Iterable[SpriteRecord]) -> list[str]:
    """Return one line per difference between two recordings, sorted, for a reviewed report.

    A sprite in only one recording, a changed load error and a changed frame list are differences
    too.

    Returns:
        list[str]: The lines (empty when the recordings agree).

    """
    before_by_name = {record.name: record for record in before}
    after_by_name = {record.name: record for record in after}
    lines: list[str] = [
        f'{name}: only in the {"baseline" if name in before_by_name else "new recording"}'
        for name in sorted(before_by_name.keys() ^ after_by_name.keys())
    ]
    for name in sorted(before_by_name.keys() & after_by_name.keys()):
        old, new = before_by_name[name], after_by_name[name]
        if old.load_error != new.load_error:
            lines.append(f'{name}: load error {old.load_error!r} -> {new.load_error!r}')
        old_keys = [(frame.animation, frame.frame_index) for frame in old.frames]
        new_keys = [(frame.animation, frame.frame_index) for frame in new.frames]
        if old_keys != new_keys:
            lines.append(f'{name}: frames {len(old_keys)} -> {len(new_keys)}, or their order')
            continue
        for old_frame, new_frame in zip(old.frames, new.frames, strict=True):
            lines.extend(_frame_differences(name=name, before=old_frame, after=new_frame))
    return lines


def surface_kind_counts(*, records: Iterable[SpriteRecord]) -> dict[FrameSurfaceKind, int]:
    """Count frames by the kind of surface they draw from (a change of kind changes blit speed).

    Returns:
        dict[FrameSurfaceKind, int]: Each kind's count, every kind present.

    """
    counts = dict.fromkeys(FrameSurfaceKind, 0)
    for record in records:
        for frame in record.frames:
            counts[frame.surface] += 1
    return counts
