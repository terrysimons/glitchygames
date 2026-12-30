"""Compare two compiles of one sprite text, field for field and pixel for pixel.

The disk cache's promise (plans/2026-12-28-persistent-sprite-compile-cache.md, decision 12): a
compile read back from a file is the compile the loader makes. ``compile_differences`` lists every
way two compiles differ, and ``compile_description`` boils one compile down to a stable text, for
the compile-version guard (tests/test_sprite_compile_version.py).
"""

from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING

import pygame

from glitchygames.sprites.animated import AnimatedSprite
from glitchygames.sprites.compiled_sprites import (
    compile_sprite_text,
    compiled_sprite_fingerprint,
)

if TYPE_CHECKING:
    from glitchygames.sprites.compiled_sprites import CompiledSprite

# Every CompiledSprite field that is a plain value, compared as it is
PLAIN_FIELDS = (
    'name',
    'description',
    'tags',
    'default_hitbox',
    'frame_anchor',
    'color_budget',
    'color_palette',
    'animation_frame_intervals',
    'loop_flags',
    'animations_without_frame_index',
    'unchosen_animation_name',
    'game_tables',
    'loaded_text',
    'transition_data',
    'pixel_row_repairs',
    'pixel_rows_source',
    'color_map',
    'color_order',
    'is_one_sprite',
    'byte_count',
)


def compile_text(*, text: str, source_name: str, sprite_class: type = AnimatedSprite):
    """Compile a text with the loader, uncached, as ``load_text`` does on a miss.

    Returns:
        The compile.
    """
    sprite = sprite_class(groups=None)
    return compile_sprite_text(sprite=sprite, text=text, source_name=source_name)


def compile_differences(*, expected: CompiledSprite, actual: CompiledSprite) -> list[str]:
    """List every way ``actual`` differs from ``expected`` (empty when they are the same compile).

    Compared: every plain field (types included: ``1`` is not ``1.0``), each frame's duration
    (and its type), hitbox, rect, loaded rows, pixel tuples, image and drawn surface bytes, formats,
    colorkeys and alphas, visible bounds, and the compile's fingerprint.

    Returns:
        One line per difference.
    """
    problems = [
        f'{field}: {getattr(expected, field)!r} != {getattr(actual, field)!r}'
        for field in PLAIN_FIELDS
        if getattr(expected, field) != getattr(actual, field)
    ]
    if expected.slice_costs != actual.slice_costs:
        problems.append(f'slice_costs: {expected.slice_costs!r} != {actual.slice_costs!r}')
    if list(expected.animations) != list(actual.animations):
        return [*problems, 'animation names or order differ']
    for name, frames in expected.animations.items():
        others = actual.animations[name]
        if len(frames) != len(others):
            problems.append(f'{name}: {len(frames)} frames != {len(others)}')
            continue
        for index, (mine, theirs) in enumerate(zip(frames, others, strict=True)):
            problems.extend(
                f'{name}[{index}] {difference}'
                for difference in frame_differences(
                    expected=mine,
                    actual=theirs,
                    expected_drawn=expected.drawn_surfaces[name, index],
                    actual_drawn=actual.drawn_surfaces[name, index],
                )
            )
    if compiled_sprite_fingerprint(compiled=expected) != compiled_sprite_fingerprint(
        compiled=actual
    ):
        problems.append('the compiles fingerprints differ')
    return problems


def frame_differences(*, expected, actual, expected_drawn, actual_drawn) -> list[str]:
    """List how a frame and its drawn surface differ from another's.

    Returns:
        One line per difference.
    """
    checks = {
        'duration': (expected.duration, actual.duration),
        'duration type': (type(expected.duration), type(actual.duration)),
        'hitbox': (expected.hitbox, actual.hitbox),
        'explicit hitbox': (expected.has_explicit_hitbox, actual.has_explicit_hitbox),
        'rect': (expected.rect, actual.rect),
        'loaded rows': (expected.loaded_pixel_rows, actual.loaded_pixel_rows),
        'pixels': (expected.read_only_pixels, actual.read_only_pixels),
        'pixels type': (type(expected.read_only_pixels), type(actual.read_only_pixels)),
        'visible bounds': (expected.opaque_bounds(), actual.opaque_bounds()),
        **{
            f'{label} {attribute}': (
                _surface_attribute(expected_surface, attribute),
                _surface_attribute(actual_surface, attribute),
            )
            for label, expected_surface, actual_surface in (
                ('image', expected.read_only_image, actual.read_only_image),
                ('drawn', expected_drawn, actual_drawn),
            )
            for attribute in ('size', 'flags', 'bytesize', 'colorkey', 'alpha', 'bytes')
        },
    }
    return [f'{label} differs' for label, (left, right) in checks.items() if left != right]


def _surface_attribute(surface: pygame.Surface, attribute: str) -> object:
    """Read one comparable attribute of a surface.

    Returns:
        The attribute's value (its pixels as RGBA bytes for ``bytes``).
    """
    readers = {
        'size': surface.get_size,
        'flags': surface.get_flags,
        'bytesize': surface.get_bytesize,
        'colorkey': surface.get_colorkey,
        'alpha': surface.get_alpha,
        'bytes': lambda: pygame.image.tobytes(surface, 'RGBA'),
    }
    return readers[attribute]()


def _stable(value: object) -> object:
    """Return a value in a form whose text is the same in every process (sets are sorted)."""
    return sorted(value) if isinstance(value, frozenset) else value


def compile_description(*, compiled: CompiledSprite) -> str:
    """Boil a compile down to a stable text: its plain fields and a digest of each frame.

    Returns:
        The text; equal for two compiles that ``compile_differences`` finds no difference in.
    """
    lines = [
        f'{field}={_stable(getattr(compiled, field))!r}'
        for field in PLAIN_FIELDS
        if field != 'byte_count'
    ]
    for name, frames in compiled.animations.items():
        for index, frame in enumerate(frames):
            digest = hashlib.sha256(
                repr((
                    frame.duration,
                    frame.hitbox,
                    frame.rect,
                    frame.loaded_pixel_rows,
                    frame.read_only_pixels,
                )).encode()
            ).hexdigest()
            lines.append(f'{name}[{index}]={digest}')
    lines.append(f'fingerprint={compiled_sprite_fingerprint(compiled=compiled)}')
    return '\n'.join(lines)
