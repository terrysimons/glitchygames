"""Checks of a sprite file, for the engine's tests and for every package that ships sprites.

Every value has the loaders' type and range (``sprite_file_schema.py``), every pixel row is the
same width, the tags are well formed, a save round trip keeps a sprite's timings, hitboxes,
pixels, metadata and transitions, and the file's text loads to the sprite the file does. The
engine runs these checks on its
own sprites
(tests/sprites/test_engine_sprite_files.py), the repository runs them on every sprite file it
tracks, found by content (``repository_sprite_files``; tests/test_workspace_sprite_files.py), but
the files it lists by path, and a package with sprites of its own
may run them from its own tests too (Papyrus's, and Bitmappy's sprite library).

The current format is checked as well (plans/2026-11-25-sprite-cleanup.md, Task 2): the header
at the current version, the key entry ``[colors."█"]``, no key stand-in (opaque magenta used as
the key on another glyph) and no fully transparent background color, the writer's own layout,
hitboxes inside their frames, every palette entry drawn, a declared profile, the planned
``.gg.`` names kept apart and no duplicate files. ``check_sprite_name_matches_the_file_stem``
waits for an owner decision, and ``check_frame_intervals_are_whole_sixtieths`` and
``check_transition_conditions_have_no_float_literals`` for the physics plan's tick::

    from glitchygames.testing import sprite_files


    def test_rows_have_equal_lengths(sprite_file):
        sprite_files.check_rows_have_equal_lengths(sprite_file=sprite_file)

Each ``check_*`` function raises ``AssertionError`` naming the sprite file and the difference, or
skips (``pytest.skip``) where the sprite is saved in a format that cannot carry what the check
compares. The round trip checks need a display set (``set_display_mode``), since a sprite loads
and saves through one. The functions are named ``check_*`` so pytest never collects them from a
test module that imports this one.

This module imports pytest, as ``glitchygames.testing.replays`` does; ``glitchygames.testing``
never imports it, so the engine's runtime does not need pytest.
"""

from __future__ import annotations

import collections
import os
import re
import tomllib
from decimal import Decimal
from typing import TYPE_CHECKING, Any, cast

import pytest
from pydantic import BaseModel, ConfigDict

from glitchygames.color.constants import MAGENTA_TRANSPARENCY_KEY
from glitchygames.file_header import HEADER_TABLE
from glitchygames.process import OutputCapture, run_command
from glitchygames.sprites import AnimatedSprite, BitmappySprite
from glitchygames.sprites.animated import TRANSPARENCY_KEY_GLYPH, frame_tables_in_load_order
from glitchygames.sprites.pixel_utils import (
    PADDING_GLYPH,
    TRANSPARENT_SPACE_GLYPH,
    normalize_pixel_rows,
    palette_key_problems,
)
from glitchygames.sprites.sprite_file_schema import SpriteFileError, validate_sprite_file
from glitchygames.sprites.sprite_text import sprite_from_text, sprite_to_text
from glitchygames.sprites.sprite_toml import (
    CURRENT_SPRITE_FORMAT_VERSION,
    SPRITE_FILE_KIND,
    VERSION_TWO,
    parse_sprite_toml,
    write_sprite_toml,
)
from glitchygames.sprites.tags import TAGS_KEY, sprite_tags_problems

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

# The frame_interval a sprite file gets when it names none
DEFAULT_TOML_FRAME_INTERVAL = 0.5
ANIMATION_MARKER = '[[animation]]'
SPRITE_FILE_PATTERN = '*.toml'
SPRITE_FILE_SUFFIX = '.toml'
OPAQUE_ALPHA = 255
RGBA_CHANNEL_COUNT = 4
# What makes a TOML file a sprite file, by content: a [sprite] table, a header declaring
# kind = "sprite", or [[animation]] tables with frames (QuickLook's frame-only fixtures have no
# [sprite] table)
SPRITE_TABLE = 'sprite'
ANIMATION_TABLE = 'animation'
FRAME_TABLE = 'frame'
HEADER_KIND_KEY = 'kind'
HEADER_VERSION_KEY = 'version'
# The transparency key's glyph in files written before the key moved to █
OLD_TRANSPARENCY_KEY_GLYPH = '.'
# The same three marks, read from the text of a file that is not valid TOML, so a broken sprite
# file is still found (and then fails the schema check) rather than silently left out
SPRITE_TEXT_MARKS = re.compile(
    r'^\s*\[\s*sprite\s*\]|^\s*\[\[\s*animation\s*\]\]|^\s*kind\s*=\s*["\']sprite["\']',
    re.MULTILINE,
)
# How long git may take to list a repository's files
GIT_TIMEOUT_SECONDS = 60.0
# git's own variables (GIT_DIR, ...): a pytest run inside a git hook inherits them, and they would
# aim git at the hook's repository rather than the one asked about
GIT_VARIABLE_PREFIX = 'GIT_'
# The separator of the planned sprite file names (plans/2026-11-24-sprite-light-data.md, 2.11,
# decision 47): ember.gg.toml, its companions ember.gg.lighting.toml and so on
GG_SEPARATOR = '.gg'
# The share of a frame's border a fully transparent color must cover to be read as a stand-in
# for the transparency key, a second background (the sprite audit's rule,
# .ledger/triage-tools/sprite-audit/audit.py): an interior alpha-0 color is per-pixel alpha
STAND_IN_BACKGROUND_BORDER_SHARE = 0.5
# Ticks per second of the planned tick-based animation timing (decision 22 of
# plans/2026-11-24-sprite-light-data.md): an interval of whole sixtieths is whole ticks
ANIMATION_TICKS_PER_SECOND = 60
# A decimal number written in a [[transition]] condition (``timer > 0.3``), not part of a name
FLOAT_LITERAL = re.compile(r'(?<![\w.])\d+\.\d*|(?<![\w.])\.\d+')
# A TOML table header line: [name] or [[name]]
TABLE_HEADER_LINE = re.compile(r'^\s*\[\[?\s*([^\]]+?)\s*\]\]?\s*(?:#.*)?$')
MULTILINE_STRING_DELIMITERS = ('"""', "'''")
# Where a TOML multi-line string opens or closes (lines_without_comment_lines)
MULTILINE_STRING_DELIMITER: re.Pattern[str] = re.compile('|'.join(MULTILINE_STRING_DELIMITERS))
COLORS_TABLE = 'colors'
COLORS_TABLE_PREFIX = f'{COLORS_TABLE}.'
SPRITE_HITBOX_TABLE = 'sprite.hitbox'
ANIMATION_HEADER = 'animation'
FRAME_HEADER = 'animation.frame'
FRAME_HITBOX_HEADER = 'animation.frame.hitbox'
TRANSITION_HEADER = 'transition'

type SpriteData = dict[str, Any]
type AnimationTiming = tuple[str, float, bool, list[float | None]]
type FrameKey = tuple[str, int]
type FramePixels = tuple[tuple[int, int], list[tuple[int, ...]]]


def _read_sprite_data(*, sprite_file: Path) -> SpriteData:
    """Parse a sprite file as TOML.

    Returns:
        SpriteData: The file's tables.

    """
    return tomllib.loads(sprite_file.read_text(encoding='utf-8'))


def _pixel_blocks(*, sprite_data: SpriteData) -> list[tuple[str, str]]:
    """Return (label, pixels) for the static sprite and every animation frame in a sprite file.

    Returns:
        list[tuple[str, str]]: One entry per pixel block, labelled for failure messages.

    """
    blocks: list[tuple[str, str]] = []
    static_pixels = sprite_data.get('sprite', {}).get('pixels')
    if static_pixels is not None:
        blocks.append(('sprite', static_pixels))
    for animation_index, animation in enumerate(sprite_data.get('animation', [])):
        for frame_index, frame in enumerate(animation.get('frame', [])):
            if 'pixels' in frame:
                label = f'animation {animation_index} frame {frame_index}'
                blocks.append((label, frame['pixels']))
    return blocks


def _frames_in_load_order(*, animation: SpriteData) -> list[SpriteData]:
    """Return an animation's frames in the order the loader gives them.

    The loader (AnimatedSprite._process_toml_animation) orders them with
    frame_tables_in_load_order (by ``frame_index``, a table without one at its file position),
    so the checks compare each frame with the one the loader made from it.

    Returns:
        list[SpriteData]: The ``[[animation.frame]]`` tables, in load order.

    """
    return frame_tables_in_load_order(animation.get('frame', []))


def _animation_timings(*, sprite_data: SpriteData) -> list[AnimationTiming]:
    """Return each animation's timing as written in a sprite file.

    Returns:
        list[AnimationTiming]: (namespace, frame_interval, loop, per-frame frame_interval
        overrides in load order, None where absent).

    """
    return [
        (
            animation.get('namespace', 'default'),
            animation.get('frame_interval', DEFAULT_TOML_FRAME_INTERVAL),
            animation.get('loop', True),
            [frame.get('frame_interval') for frame in _frames_in_load_order(animation=animation)],
        )
        for animation in sprite_data.get('animation', [])
    ]


def _hitbox_sections(
    *, sprite_data: SpriteData
) -> tuple[SpriteData | None, list[SpriteData | None]]:
    """Return the hitboxes a sprite file defines explicitly.

    Returns:
        tuple[SpriteData | None, list[SpriteData | None]]: The [sprite.hitbox] table (or None) and
        each animation frame's [animation.frame.hitbox] (None where absent), animations in file
        order with frames in load order.

    """
    frame_hitboxes: list[SpriteData | None] = []
    for animation in sprite_data.get('animation', []):
        frame_hitboxes.extend(
            frame.get('hitbox') for frame in _frames_in_load_order(animation=animation)
        )
    return sprite_data.get('sprite', {}).get('hitbox'), frame_hitboxes


def _rgba_frames(*, sprite: AnimatedSprite) -> dict[FrameKey, FramePixels]:
    """Return every frame's size and pixels as RGBA tuples (RGB pixels get alpha 255).

    Returns:
        dict[FrameKey, FramePixels]: (animation name, frame position) -> (size, RGBA pixels).

    """
    frames: dict[FrameKey, FramePixels] = {}
    for animation_name, animation_frames in sprite.animations.items():
        for frame_position, frame in enumerate(animation_frames):
            rgba_pixels: list[tuple[int, ...]] = [
                pixel if len(pixel) == RGBA_CHANNEL_COUNT else (*pixel, OPAQUE_ALPHA)
                for pixel in frame.get_pixel_data()
            ]
            frames[animation_name, frame_position] = (frame.get_size(), rgba_pixels)
    return frames


def _metadata(*, sprite: AnimatedSprite) -> tuple[object, ...]:
    """Return what a save must keep of a sprite besides its pixels.

    Returns:
        tuple[object, ...]: The sprite's name, description, tags, frame_anchor and hitbox.

    """
    return (sprite.name, sprite.description, sprite.tags, sprite.frame_anchor, sprite.hitbox)


def _save_and_reload(
    *, sprite_file: Path, directory: Path
) -> tuple[AnimatedSprite, Path, AnimatedSprite]:
    """Load a sprite file, save it into a directory and load the saved file.

    Returns:
        tuple[AnimatedSprite, Path, AnimatedSprite]: The original sprite, the saved file and the
        reloaded sprite.

    """
    original_sprite = AnimatedSprite(str(sprite_file))
    saved_file = directory / sprite_file.name
    original_sprite.save(str(saved_file), 'toml')
    return original_sprite, saved_file, AnimatedSprite(str(saved_file))


def check_values_match_the_schema(*, sprite_file: Path) -> None:
    """Check that every value in a sprite file has the type and range the loaders accept.

    The loaders refuse a file that does not (``sprite_file_schema.validate_sprite_file``), so a
    shipped sprite failing here would fail to load in a game.

    Args:
        sprite_file: The sprite file to check.

    Raises:
        AssertionError: A value has the wrong type or range, or a section has an unknown key; the
            message names the file and each field.

    """
    try:
        validate_sprite_file(
            data=_read_sprite_data(sprite_file=sprite_file), source_name=str(sprite_file)
        )
    except SpriteFileError as error:
        raise AssertionError(str(error)) from error


def check_rows_have_equal_lengths(*, sprite_file: Path) -> None:
    """Check that no pixel block in a sprite file needs the loader to repair it.

    Runs normalize_pixel_rows in strict mode on every block, and checks the palette's keys. The
    loader repairs what this rejects (ragged rows, blank lines between rows, glyphs missing from
    the palette), which changes the art, e.g. a 9-wide row in gold_scarab.toml frame 2 drew a
    notch, and cobra.toml's second eye had no color.

    Args:
        sprite_file: The sprite file to check.

    Raises:
        AssertionError: A block or the palette needs a repair; the message names the file, the
            block and every repair.

    """
    sprite_data = _read_sprite_data(sprite_file=sprite_file)
    palette_glyphs = list(sprite_data.get('colors', {}))
    for problem in palette_key_problems(palette_glyphs):
        message = f'{sprite_file} palette: {problem}'
        raise AssertionError(message)
    for label, pixels in _pixel_blocks(sprite_data=sprite_data):
        try:
            normalize_pixel_rows(pixels, palette_glyphs, strict=True, label=label)
        except ValueError as error:
            message = f'{sprite_file} {error}'
            raise AssertionError(message) from error


def _palette_color(*, entry: SpriteData) -> tuple[int, int, int, int]:
    """Return a ``[colors]`` entry as RGBA, an absent alpha as opaque (255).

    Returns:
        tuple[int, int, int, int]: The entry's red, green, blue and alpha.

    """
    return (entry['red'], entry['green'], entry['blue'], entry.get('alpha', OPAQUE_ALPHA))


def check_palette_colors_are_unique(*, sprite_file: Path) -> None:
    """Check that no two glyphs in a sprite file's ``[colors]`` have the same color.

    Under the palette model (plans/2026-11-24-sprite-light-data.md, decisions 12-17) a pixel's
    palette entry is found from its color, so every color in a palette is unique. Colors compare
    as RGBA, an absent alpha counting as 255 (``alpha = 255`` and no alpha are one color). The
    transparency key counts like any other color: it is one glyph, ``█``, so two glyphs mapped to
    magenta (the old ``.`` beside ``█``) are a duplicate too. The version 2 format will refuse
    duplicates at load; this check holds every shipped file to it now. Only deliberately old-style
    legacy fixtures may break it, and the caller leaves them out.

    Args:
        sprite_file: The sprite file to check.

    Raises:
        AssertionError: Two glyphs share a color; the message names the file, and each pair of
            glyphs with their color (every later glyph paired with the first that has its color).

    """
    first_glyph_by_color: dict[tuple[int, int, int, int], str] = {}
    duplicates: list[str] = []
    for glyph, entry in _read_sprite_data(sprite_file=sprite_file).get('colors', {}).items():
        color = _palette_color(entry=entry)
        first_glyph = first_glyph_by_color.setdefault(color, glyph)
        if first_glyph != glyph:
            duplicates.append(f'{first_glyph!r} and {glyph!r} are both {color}')
    if duplicates:
        message = (
            f'{sprite_file}: colors: {"; ".join(duplicates)}; every color in a palette is unique '
            '(nudge one of each pair a shade on one channel, to a color the palette does not have)'
        )
        raise AssertionError(message)


def check_animation_timings_survive_a_save_round_trip(
    *, sprite_file: Path, directory: Path
) -> None:
    """Check that load -> save writes each animation's frame_interval, loop and overrides back.

    The writer used to hard-code frame_interval = 0.5 and loop = true, so saving (Bitmappy saves
    this way) lost every animation's timing.

    Args:
        sprite_file: The animated sprite file to check.
        directory: Where to save the sprite (a ``tmp_path``).

    Raises:
        AssertionError: The saved file's timings, or the reloaded frames' durations, differ from
            the original's; the message names the file (and the animation).

    """
    original_sprite = AnimatedSprite(str(sprite_file))
    if original_sprite.get_total_frame_count() == 1:
        pytest.skip('single-frame sprites are saved in the static format, without timing')
    saved_file = directory / sprite_file.name
    original_sprite.save(str(saved_file), 'toml')

    original_timings = _animation_timings(sprite_data=_read_sprite_data(sprite_file=sprite_file))
    saved_timings = _animation_timings(sprite_data=_read_sprite_data(sprite_file=saved_file))
    if saved_timings != original_timings:
        message = f'{sprite_file}: saved timings {saved_timings} != original {original_timings}'
        raise AssertionError(message)

    reloaded_sprite = AnimatedSprite(str(saved_file))
    for animation_name, frames in original_sprite.animations.items():
        original_durations = [frame.duration for frame in frames]
        reloaded_durations = [
            frame.duration for frame in reloaded_sprite.animations[animation_name]
        ]
        if reloaded_durations != original_durations:
            message = (
                f'{sprite_file} {animation_name}: reloaded durations {reloaded_durations} '
                f'!= original {original_durations}'
            )
            raise AssertionError(message)


def check_hitboxes_survive_a_save_round_trip_unchanged(
    *, sprite_file: Path, directory: Path
) -> None:
    """Check that save writes exactly the hitboxes the file defined: none are synthesized.

    The writer used to turn the visible-pixel fallback into explicit [sprite.hitbox] and
    [animation.frame.hitbox] sections, so saving a sprite without hitboxes froze them.

    Args:
        sprite_file: The sprite file to check.
        directory: Where to save the sprite (a ``tmp_path``).

    Raises:
        AssertionError: The saved file's hitbox sections differ from the original's; the message
            names the file.

    """
    original_sprite = AnimatedSprite(str(sprite_file))
    original_data = _read_sprite_data(sprite_file=sprite_file)
    if original_sprite.get_total_frame_count() == 1 and 'animation' in original_data:
        pytest.skip('a one-frame animation is saved in the static format')
    saved_file = directory / sprite_file.name
    original_sprite.save(str(saved_file), 'toml')

    saved_hitboxes = _hitbox_sections(sprite_data=_read_sprite_data(sprite_file=saved_file))
    original_hitboxes = _hitbox_sections(sprite_data=original_data)
    if saved_hitboxes != original_hitboxes:
        message = f'{sprite_file}: saved hitboxes {saved_hitboxes} != original {original_hitboxes}'
        raise AssertionError(message)


def check_pixels_survive_a_save_round_trip(*, sprite_file: Path, directory: Path) -> None:
    """Check that load -> save -> reload gives every frame (static and animated) the same pixels.

    Args:
        sprite_file: The sprite file to check.
        directory: Where to save the sprite (a ``tmp_path``).

    Raises:
        AssertionError: The reloaded sprite has a different number of frames, or a frame with a
            different size or pixels; the message names the file and the frame.

    """
    original_sprite, _saved_file, reloaded_sprite = _save_and_reload(
        sprite_file=sprite_file, directory=directory
    )
    original_frames = _rgba_frames(sprite=original_sprite)
    reloaded_frames = list(_rgba_frames(sprite=reloaded_sprite).values())
    # A one-frame sprite is saved in the static format, which may rename its animation
    if len(reloaded_frames) != len(original_frames):
        message = (
            f'{sprite_file}: {len(reloaded_frames)} frames reloaded, '
            f'{len(original_frames)} originally'
        )
        raise AssertionError(message)
    for (frame_key, original_frame), reloaded_frame in zip(
        original_frames.items(), reloaded_frames, strict=True
    ):
        if reloaded_frame != original_frame:
            message = f'{sprite_file} frame {frame_key}: pixels differ after a save round trip'
            raise AssertionError(message)


def check_metadata_survives_a_save_round_trip(*, sprite_file: Path, directory: Path) -> None:
    """Check that load -> save -> reload keeps the [sprite] metadata.

    Name, description, tags, frame_anchor and hitbox. The single-frame (static) writer used to
    drop description.

    Args:
        sprite_file: The sprite file to check.
        directory: Where to save the sprite (a ``tmp_path``).

    Raises:
        AssertionError: The reloaded sprite's metadata differs; the message names the file.

    """
    original_sprite, _saved_file, reloaded_sprite = _save_and_reload(
        sprite_file=sprite_file, directory=directory
    )
    original_metadata = _metadata(sprite=original_sprite)
    reloaded_metadata = _metadata(sprite=reloaded_sprite)
    if reloaded_metadata != original_metadata:
        message = f'{sprite_file}: reloaded metadata {reloaded_metadata} != {original_metadata}'
        raise AssertionError(message)


def _loaded_state(*, sprite: AnimatedSprite) -> dict[str, object]:
    """Return everything a load gives a sprite that the text and the file loads must share.

    Returns:
        dict[str, object]: The RGBA frames, metadata, animation order, each animation's metadata
        (loop flag, total duration) and every frame's duration, every hitbox the frames carry
        (None where a frame has none of its own), the transitions as loaded and the pixel row
        repairs.

    """
    return {
        'frames': _rgba_frames(sprite=sprite),
        'metadata': _metadata(sprite=sprite),
        'animation_order': sprite.animation_order,
        'animation_metadata': {
            name: sprite.get_animation_metadata(name) for name in sprite.animations
        },
        'durations': {
            name: [frame.duration for frame in frames] for name, frames in sprite.animations.items()
        },
        'frame_hitboxes': {
            name: [frame.hitbox if frame.has_explicit_hitbox else None for frame in frames]
            for name, frames in sprite.animations.items()
        },
        'transitions': sprite.transition_data,
        'pixel_row_repairs': sprite.pixel_row_repairs,
    }


def check_text_and_file_loads_agree(*, sprite_file: Path) -> None:
    """Check that the text of a sprite file loads to the sprite the file does.

    Loads the file (``AnimatedSprite(path)``) and its text read by hand (``sprite_from_text``),
    and compares the RGBA frames, metadata, animation order, timings, hitboxes, transitions and
    pixel row repairs. The file load reads the file's text and calls the text load, so they must
    never differ.

    Args:
        sprite_file: The sprite file to check.

    Raises:
        AssertionError: The two loads differ; the message names the file and the difference.

    """
    from_file = _loaded_state(sprite=AnimatedSprite(str(sprite_file)))
    from_text = _loaded_state(
        sprite=sprite_from_text(
            text=sprite_file.read_text(encoding='utf-8'), source_name=str(sprite_file)
        )
    )
    for part, file_value in from_file.items():
        if from_text[part] != file_value:
            message = (
                f'{sprite_file}: {part} loaded from the text {from_text[part]} '
                f'!= loaded from the file {file_value}'
            )
            raise AssertionError(message)


def _written_frames(*, document: SpriteData) -> list[list[tuple[int, int, int, int]]]:
    """Decode every frame of a written version 2 document to RGBA, in load order.

    In version 2 every entry means its exact color (an entry without alpha is opaque): the key is
    ``[colors."█"]`` at alpha 0, a visible magenta is magenta at alpha 255.

    Returns:
        list[list[tuple[int, int, int, int]]]: Each frame's pixels, row by row.

    """
    palette = {
        glyph: (
            entry.get('red', 0),
            entry.get('green', 0),
            entry.get('blue', 0),
            entry.get('alpha', OPAQUE_ALPHA),
        )
        for glyph, entry in document.get('colors', {}).items()
    }
    blocks = [
        frame['pixels']
        for animation in document.get('animation', [])
        for frame in _frames_in_load_order(animation=animation)
    ] or [document.get('sprite', {}).get('pixels', '')]
    return [
        [palette[glyph] for row in block.splitlines() for glyph in row] for block in blocks if block
    ]


def check_version_two_write_keeps_every_pixel(*, sprite_file: Path) -> None:
    """Check that the sprite written as version 2 holds exactly the pixels it loaded with.

    Sprite clean-up Task 5b step 3: every writer writes version 2 on request. The loaded sprite
    is written at version 1 explicitly (it must be the default text, byte for byte) and at
    version 2, which must declare the version and the key (the block at exactly
    (255, 0, 255, 0)), carry ``color_budget`` and ``color_palette`` and not version 1's names,
    and decode, by version 2's rule (every entry its exact color), to the loaded frames.

    Args:
        sprite_file: The sprite file to check.

    Raises:
        AssertionError: Naming the file and the first difference.

    """
    sprite = AnimatedSprite(str(sprite_file))
    if sprite.to_text(version=1) != sprite.to_text():
        message = f'{sprite_file}: the explicit version 1 text differs from the default text'
        raise AssertionError(message)
    document = tomllib.loads(sprite.to_text(version=2))
    problems: list[str] = []
    if document.get(HEADER_TABLE, {}).get('version') != VERSION_TWO:
        problems.append('the header is not version 2')
    if document.get('colors', {}).get(TRANSPARENCY_KEY_GLYPH) != {
        'red': 255,
        'green': 0,
        'blue': 255,
        'alpha': 0,
    }:
        problems.append(f'[colors."{TRANSPARENCY_KEY_GLYPH}"] is not (255, 0, 255, 0)')
    sprite_table = document.get('sprite', {})
    problems.extend(
        f'[sprite] lacks {key}'
        for key in ('color_budget', 'color_palette')
        if key not in sprite_table
    )
    problems.extend(
        f'[sprite] still has {key}' for key in ('profile', 'color_space') if key in sprite_table
    )
    loaded = [
        [
            pixel if len(pixel) == RGBA_CHANNEL_COUNT else (*pixel, OPAQUE_ALPHA)
            for pixel in frame.get_pixel_data()
        ]
        for frames in sprite.animations.values()
        for frame in frames
    ]
    if _written_frames(document=document) != loaded:
        problems.append("its frames, decoded by version 2's rule, differ from the loaded frames")
    if problems:
        message = f'{sprite_file}: written as version 2: ' + '; '.join(problems)
        raise AssertionError(message)


def check_save_writes_the_sprites_text(*, sprite_file: Path, directory: Path) -> None:
    """Check that ``save`` writes the sprite ``sprite_to_text`` gives, over the loaded text.

    Loads the file, saves it into ``directory`` (a new file) and compares the saved file's text
    with ``sprite_to_text``'s document written over the loaded file's text, so save and the text
    writer stay one path and a new file keeps the loaded text's comments.

    Args:
        sprite_file: The sprite file to check.
        directory: Where the sprite is saved (a test's ``tmp_path``).

    Raises:
        AssertionError: The saved text differs; the message names the file.

    """
    sprite = AnimatedSprite(str(sprite_file))
    saved_file = directory / sprite_file.name
    sprite.save(str(saved_file), 'toml')
    saved_text = saved_file.read_text(encoding='utf-8')
    expected_text = write_sprite_toml(
        data=parse_sprite_toml(text=sprite_to_text(sprite=sprite), source_name=str(sprite_file)),
        original_text=sprite_file.read_text(encoding='utf-8'),
        original_name=str(sprite_file),
    )
    if saved_text != expected_text:
        message = f'{sprite_file}: save wrote text that differs from sprite_to_text'
        raise AssertionError(message)


def check_both_sprite_classes_save_the_same_text(*, sprite_file: Path, directory: Path) -> None:
    """Check that ``BitmappySprite`` and ``AnimatedSprite`` save a loaded file the same.

    Each class loads the file and saves it into its own folder under ``directory``; the two
    texts must be equal. One writer for both classes, so a class whose save drops what it loaded
    (bugs/2026-11-25-bitmappy-sprite-load-leaves-pixels-empty.md: blank art, lost alpha and
    frames) fails here.

    Args:
        sprite_file: The sprite file to check.
        directory: Where the two copies are saved (a test's ``tmp_path``).

    Raises:
        AssertionError: The texts differ; the message names the file and the first line that
            differs (numbered as in AnimatedSprite's save).

    """
    saved_texts: list[str] = []
    for sprite_class in (AnimatedSprite, BitmappySprite):
        class_directory = directory / sprite_class.__name__
        class_directory.mkdir(parents=True, exist_ok=True)
        saved_file = class_directory / sprite_file.name
        if sprite_class is AnimatedSprite:
            AnimatedSprite(str(sprite_file)).save(str(saved_file), 'toml')
        else:
            BitmappySprite(x=0, y=0, filename=str(sprite_file)).save(str(saved_file), 'toml')
        saved_texts.append(saved_file.read_text(encoding='utf-8'))
    (animated_text, bitmappy_text) = saved_texts
    message = _first_different_line_message(
        sprite_file=sprite_file,
        numbered_lines=list(enumerate(animated_text.split('\n'), start=1)),
        written=bitmappy_text,
        writer='BitmappySprite saves',
        rule="AnimatedSprite's save has the other; both classes save through one writer",
    )
    if message is not None:
        raise AssertionError(message)


def _without_opaque_alpha(*, document: SpriteData) -> SpriteData:
    """Drop an explicit ``alpha = 255`` from every ``[colors]`` entry (BUGS.md #200 item 4).

    Returns:
        SpriteData: The document, its opaque colors without the redundant alpha key.

    """
    if 'colors' not in document:
        return document
    colors = {
        glyph: {
            key: value
            for key, value in entry.items()
            if not (key == 'alpha' and value == OPAQUE_ALPHA)
        }
        for glyph, entry in document['colors'].items()
    }
    return {**document, 'colors': colors}


def check_save_keeps_the_parsed_document(*, sprite_file: Path) -> None:
    """Check that saving a loaded sprite gives back the document its file parses to.

    Loads the file's text (``sprite_from_text``), writes it (``sprite_to_text``) and parses both
    texts with ``parse_sprite_toml``: the documents must be equal. So a save keeps every
    ``[colors]`` entry, used or not, and every frame's rows glyph for glyph, even where two
    glyphs share a color.

    One difference is allowed: an explicit ``alpha = 255`` in the source counts as no alpha, so
    it is removed from the source's entries before comparing. An opaque color has one shape
    (BUGS.md #200 item 4): it loads as plain RGB and a save writes alpha only for 0-254, so an
    explicit 255 carries no information (toadstool's unused ``"█"`` has one).

    Args:
        sprite_file: The sprite file to check.

    Raises:
        AssertionError: The documents differ; the message names the file and every
            top-level table that differs.

    """
    text = sprite_file.read_text(encoding='utf-8')
    source_name = str(sprite_file)
    original_document = _without_opaque_alpha(
        document=parse_sprite_toml(text=text, source_name=source_name)
    )
    saved_document = parse_sprite_toml(
        text=sprite_to_text(sprite=sprite_from_text(text=text, source_name=source_name)),
        source_name=source_name,
    )
    if saved_document != original_document:
        differing_tables = sorted(
            key
            for key in original_document.keys() | saved_document.keys()
            if original_document.get(key) != saved_document.get(key)
        )
        message = (
            f'{sprite_file}: a save changes the parsed document ({", ".join(differing_tables)})'
        )
        raise AssertionError(message)


def check_sprite_tags_are_well_formed(*, sprite_file: Path) -> None:
    """Check that the file's ``[sprite] tags``, if any, is an array of strings.

    A malformed value loads without its bad tags (logged; glitchygames/sprites/tags.py), so a
    shipped sprite is checked here instead.

    Args:
        sprite_file: The sprite file to check.

    Raises:
        AssertionError: The tags are malformed; the message names the file and each problem.

    """
    data = tomllib.loads(sprite_file.read_text(encoding='utf-8'))
    problems = sprite_tags_problems(data.get('sprite', {}).get(TAGS_KEY))
    if problems:
        message = f'{sprite_file}: {"; ".join(problems)}'
        raise AssertionError(message)


def check_transitions_survive_a_save_round_trip(*, sprite_file: Path, directory: Path) -> None:
    """Check that load -> save writes every [[transition]] back with the same keys, values, order.

    The writers used to drop them, so saving (e.g. from Bitmappy) lost the animation state
    machine (cobra 2 -> 0 transitions, Papyrus player 6 -> 0).

    Args:
        sprite_file: The sprite file to check.
        directory: Where to save the sprite (a ``tmp_path``).

    Raises:
        AssertionError: The saved file's transitions differ from the original's; the message
            names the file.

    """
    original_data = _read_sprite_data(sprite_file=sprite_file)
    saved_file = directory / sprite_file.name
    AnimatedSprite(str(sprite_file)).save(str(saved_file), 'toml')

    saved_transitions = _read_sprite_data(sprite_file=saved_file).get('transition', [])
    original_transitions = original_data.get('transition', [])
    if saved_transitions != original_transitions:
        message = (
            f'{sprite_file}: saved transitions {saved_transitions} '
            f'!= original {original_transitions}'
        )
        raise AssertionError(message)


def animated_sprite_files(*, directories: Iterable[Path]) -> list[Path]:
    """Return the sprite files in directories that define an animation.

    Args:
        directories: The directories to look in, each searched for ``*.toml`` files.

    Returns:
        list[Path]: The files containing a ``[[animation]]`` table, each directory's in name order,
        the directories in the order given.

    """
    return [
        sprite_file
        for directory in directories
        for sprite_file in sorted(directory.glob(SPRITE_FILE_PATTERN))
        if ANIMATION_MARKER in sprite_file.read_text(encoding='utf-8')
    ]


# Discovery by content: every sprite file in a repository, wherever it lives


def is_sprite_document(*, document: SpriteData) -> bool:
    """Tell whether a parsed TOML document is a sprite file's, by its content.

    Args:
        document: The parsed TOML.

    Returns:
        bool: True for a ``[sprite]`` table, a ``[glitchygames]`` header with
        ``kind = "sprite"``, or ``[[animation]]`` tables holding frames.

    """
    if SPRITE_TABLE in document:
        return True
    header: object = document.get(HEADER_TABLE)
    if isinstance(header, dict) and cast('SpriteData', header).get(HEADER_KIND_KEY) == (
        SPRITE_FILE_KIND
    ):
        return True
    animations: object = document.get(ANIMATION_TABLE)
    return isinstance(animations, list) and any(
        isinstance(animation, dict) and FRAME_TABLE in animation
        for animation in cast('list[object]', animations)
    )


def is_sprite_text(*, text: str) -> bool:
    """Tell whether a TOML file's text is a sprite file's, by its content.

    Text that is not valid TOML is read for the same marks line by line, so a broken sprite file
    is found (and fails the schema check) instead of dropping out of every check.

    Args:
        text: The file's text.

    Returns:
        bool: True when the text holds a sprite (``is_sprite_document``).

    """
    try:
        document = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return SPRITE_TEXT_MARKS.search(text) is not None
    return is_sprite_document(document=document)


def sprite_files_by_content(*, candidate_files: Iterable[Path]) -> list[Path]:
    """Return the TOML files among candidates whose content is a sprite's.

    Args:
        candidate_files: Files of any kind; only ``*.toml`` ones are read.

    Returns:
        list[Path]: The sprite files, in path order.

    """
    return sorted(
        candidate
        for candidate in candidate_files
        if candidate.suffix == SPRITE_FILE_SUFFIX
        and candidate.is_file()
        and is_sprite_text(text=candidate.read_text(encoding='utf-8'))
    )


def tracked_files(*, repository_root: Path) -> list[Path]:
    """Return every file git tracks in a repository.

    Args:
        repository_root: The repository (a git checkout).

    Returns:
        list[Path]: The files, absolute, in git's order.

    Raises:
        RuntimeError: git cannot list the files: an empty listing would pass every check.

    """
    finished = run_command(
        command=['git', 'ls-files', '-z'],
        environment={
            name: value
            for name, value in os.environ.items()
            if not name.startswith(GIT_VARIABLE_PREFIX)
        },
        timeout_seconds=GIT_TIMEOUT_SECONDS,
        capture_output=OutputCapture.APART,
        working_directory=repository_root,
    )
    if finished.returncode != 0:
        message = f'git ls-files failed in {repository_root}: {finished.stderr}'
        raise RuntimeError(message)
    return [repository_root / name for name in (finished.stdout or '').split('\0') if name]


def repository_sprite_files(*, repository_root: Path) -> list[Path]:
    """Return every sprite file a repository tracks, found by content, wherever it lives.

    The one discovery the repository's sprite checks use: games, demos, apps, the engine's
    assets, test fixtures, ``scripts/`` and QuickLook alike. An untracked file is not found.

    Args:
        repository_root: The repository (a git checkout).

    Returns:
        list[Path]: The sprite files, in path order.

    """
    return sprite_files_by_content(candidate_files=tracked_files(repository_root=repository_root))


# Where things are in a sprite file's text, for failure messages that name a line


class SpriteFileLines(BaseModel):
    """The line numbers (from 1) of the tables of one sprite file's text.

    Attributes:
        header: The ``[glitchygames]`` table's line, or None.
        sprite: The ``[sprite]`` table's line, or None.
        sprite_hitbox: The ``[sprite.hitbox]`` table's line, or None.
        colors: The first ``[colors]`` or ``[colors.*]`` line, or None.
        color_entries: Each ``[colors."<glyph>"]`` table's line, by glyph.
        animations: Each ``[[animation]]`` line, in file order.
        frames: Each animation's ``[[animation.frame]]`` lines, in file order.
        frame_hitboxes: Each frame's ``[animation.frame.hitbox]`` line, or None.
        transitions: Each ``[[transition]]`` line, in file order.

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    header: int | None
    sprite: int | None
    sprite_hitbox: int | None
    colors: int | None
    color_entries: dict[str, int]
    animations: list[int]
    frames: list[list[int]]
    frame_hitboxes: list[list[int | None]]
    transitions: list[int]

    def color_line(self, *, glyph: str) -> int:
        """Return a color entry's line: its own table, else the colors table's, else 1.

        Returns:
            int: The line.

        """
        return self.color_entries.get(glyph, self.colors or 1)

    def frame_line(self, *, animation_index: int, frame_index: int) -> int:
        """Return a frame's ``[[animation.frame]]`` line.

        Returns:
            int: The line.

        """
        return self.frames[animation_index][frame_index]


def _color_glyph(*, table_name: str) -> str:
    """Return the glyph of a ``colors.<glyph>`` table name, unquoted as TOML reads it.

    Returns:
        str: The glyph.

    """
    key = table_name[len(COLORS_TABLE_PREFIX) :].strip()
    return tomllib.loads(f'glyph = {key}')['glyph'] if key[:1] in '"\'' else key


class _TableLineRecorder:
    """Records each table header's line while ``sprite_file_lines`` scans a text."""

    def __init__(self) -> None:
        self.single: dict[str, int] = {}
        self.color_entries: dict[str, int] = {}
        self.animations: list[int] = []
        self.frames: list[list[int]] = []
        self.frame_hitboxes: list[list[int | None]] = []
        self.transitions: list[int] = []

    def record(self, *, name: str, number: int) -> None:
        """Record one table header: its name as written between the brackets, and its line."""
        if name in {HEADER_TABLE, SPRITE_TABLE, SPRITE_HITBOX_TABLE}:
            self.single.setdefault(name, number)
        elif name == ANIMATION_HEADER:
            self.animations.append(number)
            self.frames.append([])
            self.frame_hitboxes.append([])
        elif name == FRAME_HEADER and self.frames:
            self.frames[-1].append(number)
            self.frame_hitboxes[-1].append(None)
        elif name == FRAME_HITBOX_HEADER and self.frame_hitboxes and self.frame_hitboxes[-1]:
            self.frame_hitboxes[-1][-1] = number
        elif name == TRANSITION_HEADER:
            self.transitions.append(number)
        elif name == COLORS_TABLE or name.startswith(COLORS_TABLE_PREFIX):
            self.single.setdefault(COLORS_TABLE, number)
            if name != COLORS_TABLE:
                self.color_entries[_color_glyph(table_name=name)] = number

    def lines(self) -> SpriteFileLines:
        """Return what was recorded.

        Returns:
            SpriteFileLines: The lines.

        """
        return SpriteFileLines(
            header=self.single.get(HEADER_TABLE),
            sprite=self.single.get(SPRITE_TABLE),
            sprite_hitbox=self.single.get(SPRITE_HITBOX_TABLE),
            colors=self.single.get(COLORS_TABLE),
            color_entries=self.color_entries,
            animations=self.animations,
            frames=self.frames,
            frame_hitboxes=self.frame_hitboxes,
            transitions=self.transitions,
        )


def sprite_file_lines(*, text: str) -> SpriteFileLines:
    """Find the line of every table in a sprite file's text.

    Lines inside a multi-line string (a pixel block, a description) are skipped, so a pixel row
    beginning with ``[`` is never read as a table.

    Args:
        text: The sprite file's text.

    Returns:
        SpriteFileLines: The lines.

    """
    recorder = _TableLineRecorder()
    inside_multiline_string = False
    for number, line in enumerate(text.splitlines(), start=1):
        delimiter_count = sum(line.count(delimiter) for delimiter in MULTILINE_STRING_DELIMITERS)
        if inside_multiline_string or delimiter_count % 2:
            inside_multiline_string ^= delimiter_count % 2 == 1
            continue
        match = TABLE_HEADER_LINE.match(line)
        if match is not None:
            recorder.record(name=match.group(1), number=number)
    return recorder.lines()


class SpriteFrame(BaseModel):
    """One pixel block of a sprite file, normalized as the loader reads it.

    Attributes:
        label: Names the block in messages (``sprite``, ``animation 'walk' frame 1``).
        line: The block's table line.
        rows: Its rows, padded to equal width with ``PADDING_GLYPH``.
        width: Its width in pixels.
        height: Its height in pixels.
        hitbox: Its own hitbox table (a frame's ``[animation.frame.hitbox]``), or None.
        hitbox_line: That hitbox table's line, or None.

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    label: str
    line: int
    rows: tuple[str, ...]
    width: int
    height: int
    hitbox: dict[str, Any] | None
    hitbox_line: int | None


def _sprite_frames(*, document: SpriteData, lines: SpriteFileLines) -> list[SpriteFrame]:
    """Return a sprite file's pixel blocks (the static sprite's, then every frame in file order).

    Returns:
        list[SpriteFrame]: The blocks that have pixels.

    """
    palette_glyphs = list(document.get(COLORS_TABLE, {}))
    frames: list[SpriteFrame] = []
    static_pixels = document.get(SPRITE_TABLE, {}).get('pixels')
    if static_pixels is not None:
        normalized = normalize_pixel_rows(static_pixels, palette_glyphs)
        frames.append(
            SpriteFrame(
                label='sprite',
                line=lines.sprite or 1,
                rows=normalized.rows,
                width=normalized.width,
                height=normalized.height,
                hitbox=None,
                hitbox_line=None,
            )
        )
    for animation_index, animation in enumerate(document.get(ANIMATION_TABLE, [])):
        namespace = animation.get('namespace', 'default')
        for frame_index, frame in enumerate(animation.get(FRAME_TABLE, [])):
            if 'pixels' not in frame:
                continue
            normalized = normalize_pixel_rows(frame['pixels'], palette_glyphs)
            frames.append(
                SpriteFrame(
                    label=f'animation {namespace!r} frame {frame_index}',
                    line=lines.frame_line(animation_index=animation_index, frame_index=frame_index),
                    rows=normalized.rows,
                    width=normalized.width,
                    height=normalized.height,
                    hitbox=frame.get('hitbox'),
                    hitbox_line=lines.frame_hitboxes[animation_index][frame_index],
                )
            )
    return frames


def _palette(*, document: SpriteData) -> dict[str, tuple[int, int, int, int]]:
    """Return a document's ``[colors]`` as RGBA by glyph, an absent alpha as opaque.

    Returns:
        dict[str, tuple[int, int, int, int]]: The colors.

    """
    return {
        glyph: _palette_color(entry=entry)
        for glyph, entry in document.get(COLORS_TABLE, {}).items()
    }


def _is_magenta(*, color: tuple[int, int, int, int]) -> bool:
    """Tell whether a color's red, green and blue are the transparency key's magenta.

    Returns:
        bool: True for magenta at any alpha.

    """
    return color[:3] == MAGENTA_TRANSPARENCY_KEY


def _drawn_glyphs(*, frame: SpriteFrame) -> collections.Counter[str]:
    """Count the glyphs a frame draws (the padding the loader adds is not drawn).

    Returns:
        collections.Counter[str]: Pixels per glyph.

    """
    return collections.Counter(
        glyph for row in frame.rows for glyph in row if glyph != PADDING_GLYPH
    )


def _read_text_and_document(*, sprite_file: Path) -> tuple[str, SpriteData, SpriteFileLines]:
    """Read a sprite file's text, its TOML document and the lines of its tables.

    Returns:
        tuple[str, SpriteData, SpriteFileLines]: The text, document and lines.

    """
    text = sprite_file.read_text(encoding='utf-8')
    return text, tomllib.loads(text), sprite_file_lines(text=text)


def _problems_message(*, sprite_file: Path, problems: list[str], rule: str) -> str:
    """Return the failure message listing every problem found in a file.

    Returns:
        str: The file, each problem and the rule broken.

    """
    return f'{sprite_file}: {"; ".join(problems)} ({rule})'


# The checks the sprite audit found missing (plans/2026-11-25-sprite-cleanup.md, Task 2)


def check_header_has_the_current_version(*, sprite_file: Path) -> None:
    """Check that a sprite file starts with the ``[glitchygames]`` header, at the current version.

    A file with no header is version 0: it loads, but every actual sprite is in the current format
    (plans/2026-11-24-sprite-light-data.md, decision 21).

    Args:
        sprite_file: The sprite file to check.

    Raises:
        AssertionError: The header is missing, or its kind or version is not the current
            sprite format's; the message names the file and the header's line.

    """
    _text, document, lines = _read_text_and_document(sprite_file=sprite_file)
    header = document.get(HEADER_TABLE)
    expected = f'kind = "{SPRITE_FILE_KIND}", version = {CURRENT_SPRITE_FORMAT_VERSION}'
    if header is None:
        message = (
            f'{sprite_file}:1: no [{HEADER_TABLE}] header (version 0); every actual sprite file '
            f'starts with one: {expected}'
        )
        raise AssertionError(message)
    # A header that is not a table has neither kind nor version
    header_fields = cast('SpriteData', header) if isinstance(header, dict) else {}
    kind = header_fields.get(HEADER_KIND_KEY)
    version = header_fields.get(HEADER_VERSION_KEY)
    if kind != SPRITE_FILE_KIND or version != CURRENT_SPRITE_FORMAT_VERSION:
        message = (
            f'{sprite_file}:{lines.header}: header kind = {kind!r}, version = {version!r}; '
            f'the current sprite format is {expected}'
        )
        raise AssertionError(message)


def check_transparency_key_entry_is_present(*, sprite_file: Path) -> None:
    """Check that a sprite file's palette has the transparency key ``█``, opaque magenta.

    The key is ``█``, explicit in every file (plans/2026-11-24-sprite-light-data.md, decision
    28); version 1 writes it as opaque magenta (255, 0, 255).

    Args:
        sprite_file: The sprite file to check.

    Raises:
        AssertionError: ``[colors."█"]`` is missing or not opaque magenta; the message names the
            file, the line of the colors (or of the entry) and the glyph.

    """
    _text, document, lines = _read_text_and_document(sprite_file=sprite_file)
    palette = _palette(document=document)
    key_color = (*MAGENTA_TRANSPARENCY_KEY, OPAQUE_ALPHA)
    line = lines.color_line(glyph=TRANSPARENCY_KEY_GLYPH)
    if TRANSPARENCY_KEY_GLYPH not in palette:
        magenta_glyphs = sorted(
            glyph for glyph, color in palette.items() if _is_magenta(color=color)
        )
        message = (
            f'{sprite_file}:{line}: no [colors."{TRANSPARENCY_KEY_GLYPH}"] entry for the '
            f'transparency key glyph {TRANSPARENCY_KEY_GLYPH!r} (magenta glyphs instead: '
            f'{magenta_glyphs or "none"}); every actual sprite file has it, {key_color}'
        )
        raise AssertionError(message)
    if palette[TRANSPARENCY_KEY_GLYPH] != key_color:
        message = (
            f'{sprite_file}:{line}: glyph {TRANSPARENCY_KEY_GLYPH!r} is '
            f'{palette[TRANSPARENCY_KEY_GLYPH]}; the transparency key is {key_color} in '
            f'version {CURRENT_SPRITE_FORMAT_VERSION}'
        )
        raise AssertionError(message)


def _key_stand_in_reason(*, glyph: str, frames: list[SpriteFrame]) -> str | None:
    """Return why an opaque magenta glyph (not ``█``) stands in for the key, or None if it does not.

    Returns:
        str | None: The reason, or None for a glyph drawn only as whole frames of itself.

    """
    if glyph == OLD_TRANSPARENCY_KEY_GLYPH:
        return f'{OLD_TRANSPARENCY_KEY_GLYPH!r} is the old transparency key'
    frames_drawing_it = [frame for frame in frames if glyph in _drawn_glyphs(frame=frame)]
    if not frames_drawing_it:
        return 'it is never drawn: a leftover key'
    for frame in frames_drawing_it:
        if set(_drawn_glyphs(frame=frame)) - {glyph, TRANSPARENT_SPACE_GLYPH}:
            return f'it is the transparent area around the art of {frame.label} (line {frame.line})'
    return None


def check_no_key_stand_in(*, sprite_file: Path) -> None:
    """Check that no glyph but ``█`` stands in for the transparency key as opaque magenta.

    Today's loader draws every opaque magenta (255, 0, 255) pixel transparent, whatever its glyph,
    so old files keep their key on ``.``, ``@``, ``0`` and others. The owner (2026-11-25) moves
    transparency to alpha: only alpha 0 is invisible, the key is (255, 0, 255, 0) on ``█``, and
    opaque magenta becomes a color that draws. A stand-in left on its glyph would then draw its
    background magenta, so each moves to ``█`` before the engine changes.

    The rule, for each glyph other than ``█`` whose color is opaque magenta: it is a stand-in if
    it is ``.`` (the old key), if it is never drawn (a leftover key), or if some frame draws it
    beside other glyphs (it is the transparent area around or inside the art). A glyph drawn only
    as whole frames of itself is meant visible: Bitmappy's ``colors.toml`` frame 4, all ``B``, a
    color demo the owner wants drawn magenta.

    Args:
        sprite_file: The sprite file to check.

    Raises:
        AssertionError: A stand-in is found; the message names the file and each glyph, its line
            and why it is a stand-in.

    """
    _text, document, lines = _read_text_and_document(sprite_file=sprite_file)
    frames = _sprite_frames(document=document, lines=lines)
    opaque_magenta = (*MAGENTA_TRANSPARENCY_KEY, OPAQUE_ALPHA)
    problems: list[str] = []
    for glyph, color in _palette(document=document).items():
        if glyph == TRANSPARENCY_KEY_GLYPH or color != opaque_magenta:
            continue
        reason = _key_stand_in_reason(glyph=glyph, frames=frames)
        if reason is not None:
            problems.append(
                f'line {lines.color_line(glyph=glyph)}: glyph {glyph!r} is opaque magenta and '
                f'stands in for the key: {reason}'
            )
    if problems:
        raise AssertionError(
            _problems_message(
                sprite_file=sprite_file,
                problems=problems,
                rule=(
                    f'the transparency key is {TRANSPARENCY_KEY_GLYPH!r}; under the alpha rule a '
                    'stand-in would draw magenta'
                ),
            )
        )


def _border_share(*, frame: SpriteFrame, glyph: str) -> float:
    """Return the share of a frame's border pixels drawn with a glyph.

    Returns:
        float: From 0 to 1.

    """
    first_row, *later_rows = frame.rows
    border = list(first_row)
    if later_rows:
        *inner_rows, last_row = later_rows
        border.extend(last_row)
        for row in inner_rows:
            border.extend((row[0], row[-1]))
    return border.count(glyph) / len(border)


def check_no_fully_transparent_color_stands_in_for_the_key(*, sprite_file: Path) -> None:
    """Check that no fully transparent color other than the key is drawn as a background.

    A color with alpha 0 is allowed as per-pixel alpha. One that covers at least half of some
    frame's border (``STAND_IN_BACKGROUND_BORDER_SHARE``, the sprite audit's rule) is drawn where
    the background is: a stand-in for the transparency key, a second key, which belongs on ``█``.

    Args:
        sprite_file: The sprite file to check.

    Raises:
        AssertionError: Such a color is found; the message names the file, the glyph, its line
            and the frame.

    """
    _text, document, lines = _read_text_and_document(sprite_file=sprite_file)
    palette = _palette(document=document)
    transparent_glyphs = {
        glyph
        for glyph, color in palette.items()
        if color[3] == 0 and glyph != TRANSPARENCY_KEY_GLYPH
    }
    problems: list[str] = []
    for glyph in sorted(transparent_glyphs):
        for frame in _sprite_frames(document=document, lines=lines):
            if frame.height == 0:
                continue
            share = _border_share(frame=frame, glyph=glyph)
            if share >= STAND_IN_BACKGROUND_BORDER_SHARE:
                problems.append(
                    f'line {lines.color_line(glyph=glyph)}: glyph {glyph!r} {palette[glyph]} '
                    f'covers {share:.0%} of the border of {frame.label} (line {frame.line})'
                )
                break
    if problems:
        raise AssertionError(
            _problems_message(
                sprite_file=sprite_file,
                problems=problems,
                rule=f'the background is the transparency key {TRANSPARENCY_KEY_GLYPH!r}',
            )
        )


def check_writer_round_trip_keeps_the_text(*, sprite_file: Path) -> None:
    """Check that parsing a sprite file and saving it over its text gives its text, exactly.

    ``parse_sprite_toml`` then ``write_sprite_toml(data=..., original_text=text)``, the save a
    loaded sprite makes over its file: comments, blank lines and order are kept, so the check
    fails only on what a save changes by itself (a file without the current header gains it).
    Whether the file is in the writer's new-file layout is check_text_is_in_the_writers_layout.
    The text is read in text mode, so line ends do not count (the repository checks out text in
    each platform's line ends: ``.gitattributes``); everything else does.

    Args:
        sprite_file: The sprite file to check.

    Raises:
        AssertionError: The saved text differs; the message names the file, the first
            differing line and both versions of it.

    """
    text = sprite_file.read_text(encoding='utf-8')
    written = write_sprite_toml(
        data=parse_sprite_toml(text=text, source_name=str(sprite_file)),
        original_text=text,
        original_name=str(sprite_file),
    )
    message = _first_different_line_message(
        sprite_file=sprite_file,
        numbered_lines=list(enumerate(text.split('\n'), start=1)),
        written=written,
        writer='a save writes',
        rule=(
            'every actual sprite file survives a save over its text unchanged: '
            'parse_sprite_toml then write_sprite_toml with the text gives it back'
        ),
    )
    if message is not None:
        raise AssertionError(message)


def check_text_is_in_the_writers_layout(*, sprite_file: Path) -> None:
    """Check that a sprite file's parsed document, written as a new file, is its text, exactly.

    ``parse_sprite_toml`` then ``write_sprite_toml(data=...)`` (no original text): the file is
    in the layout the writer gives a new file, character for character, so a file made by hand
    or by a tool reads like one the engine wrote. A comment's own line does not count (the owner,
    2026-11-25: a commented file is judged by its layout only); an inline comment, an extra
    blank line or a missing final newline fails. Read in text mode, so line ends do not count;
    everything else does.

    Args:
        sprite_file: The sprite file to check.

    Raises:
        AssertionError: The written text differs; the message names the file, the first
            differing line and both versions of it.

    """
    text = sprite_file.read_text(encoding='utf-8')
    written = write_sprite_toml(data=parse_sprite_toml(text=text, source_name=str(sprite_file)))
    message = _first_different_line_message(
        sprite_file=sprite_file,
        numbered_lines=lines_without_comment_lines(text=text),
        written=written,
        writer='the writer writes',
        rule=(
            "every actual sprite file is in the writer's new-file layout: parse_sprite_toml then "
            'write_sprite_toml gives back its text'
        ),
    )
    if message is not None:
        raise AssertionError(message)


def lines_without_comment_lines(*, text: str) -> list[tuple[int, str]]:
    """Return a TOML text's lines but for those holding only a comment, each with its number.

    A line inside a multi-line string is never a comment (a pixel row may start with ``#``).

    Args:
        text: The TOML text.

    Returns:
        list[tuple[int, str]]: Each kept line's number (from 1) and the line.

    """
    kept: list[tuple[int, str]] = []
    open_quotes: str | None = None
    for number, line in enumerate(text.split('\n'), start=1):
        if open_quotes is None and line.lstrip().startswith('#'):
            continue
        kept.append((number, line))
        for delimiter in MULTILINE_STRING_DELIMITER.finditer(line):
            quotes = delimiter.group()
            if open_quotes is None:
                open_quotes = quotes
            elif open_quotes == quotes:
                open_quotes = None
    return kept


def _first_different_line_message(
    *,
    sprite_file: Path,
    numbered_lines: list[tuple[int, str]],
    written: str,
    writer: str,
    rule: str,
) -> str | None:
    """Name the first line where the written text differs from the file's.

    Args:
        sprite_file: The sprite file checked.
        numbered_lines: The file's lines to compare, each with its number in the file.
        written: The text the writer gave.
        writer: Who wrote it, as the message says it (``the writer writes``).
        rule: The rule the check holds, closing the message.

    Returns:
        The message naming the file, the line and both versions of it, or None when the
        texts are the same.

    """
    original_lines = [line for _, line in numbered_lines]
    written_lines = written.split('\n')
    if written_lines == original_lines:
        return None
    position = next(
        (
            index
            for index, (original, rewritten) in enumerate(
                zip(original_lines, written_lines, strict=False)
            )
            if original != rewritten
        ),
        min(len(original_lines), len(written_lines)),
    )
    # The file's own line number, its comment lines counted
    line_number = (
        numbered_lines[position][0] if position < len(numbered_lines) else numbered_lines[-1][0] + 1
    )

    def line_at(lines: list[str]) -> str:
        return lines[position] if position < len(lines) else '<end of file>'

    return (
        f'{sprite_file}:{line_number}: {writer} {line_at(written_lines)!r} where the '
        f'file has {line_at(original_lines)!r} ({rule})'
    )


def _hitbox_problems(
    *, hitbox: SpriteData, frames: list[SpriteFrame], line: int, where: str
) -> list[str]:
    """Return what is wrong with one hitbox against the frames it applies to.

    Returns:
        list[str]: Nothing, or the problems found.

    """
    offset_x = hitbox.get('offset_x', 0)
    offset_y = hitbox.get('offset_y', 0)
    width = hitbox.get('width', 0)
    height = hitbox.get('height', 0)
    problems: list[str] = []
    if width <= 0 or height <= 0:
        problems.append(f'line {line}: {where} is {width}x{height}, not a box')
    for frame in frames:
        if (
            offset_x < 0
            or offset_y < 0
            or offset_x + width > frame.width
            or offset_y + height > frame.height
        ):
            problems.append(
                f'line {line}: {where} ({offset_x}, {offset_y}, {width}x{height}) reaches '
                f'outside {frame.label} ({frame.width}x{frame.height}, line {frame.line})'
            )
            break
    return problems


def check_hitboxes_are_inside_their_frames(*, sprite_file: Path) -> None:
    """Check that every hitbox has a width and height and lies inside the frames it applies to.

    ``[sprite.hitbox]`` applies to every frame, a frame's ``[animation.frame.hitbox]`` to its
    own frame. The schema allows a zero width, and nothing else compares a box with its frame.

    Args:
        sprite_file: The sprite file to check.

    Raises:
        AssertionError: A hitbox is empty or reaches outside a frame; the message names the
            file, the hitbox's line and the frame.

    """
    _text, document, lines = _read_text_and_document(sprite_file=sprite_file)
    frames = _sprite_frames(document=document, lines=lines)
    problems: list[str] = []
    sprite_hitbox = document.get(SPRITE_TABLE, {}).get('hitbox')
    if sprite_hitbox is not None:
        problems.extend(
            _hitbox_problems(
                hitbox=sprite_hitbox,
                frames=frames,
                line=lines.sprite_hitbox or 1,
                where='[sprite.hitbox]',
            )
        )
    for frame in frames:
        if frame.hitbox is not None:
            problems.extend(
                _hitbox_problems(
                    hitbox=frame.hitbox,
                    frames=[frame],
                    line=frame.hitbox_line or frame.line,
                    where=f'the hitbox of {frame.label}',
                )
            )
    if problems:
        raise AssertionError(
            _problems_message(
                sprite_file=sprite_file,
                problems=problems,
                rule='a hitbox has a width and height and lies inside its frame',
            )
        )


def check_every_palette_entry_is_drawn(*, sprite_file: Path) -> None:
    """Check that every ``[colors]`` entry is drawn somewhere, but the key ``█``.

    An unused entry is a leftover (an old ``.`` key never drawn, a color the art dropped). An
    unused ``█`` is allowed: every file carries the key (decision 28).

    Args:
        sprite_file: The sprite file to check.

    Raises:
        AssertionError: An entry is never drawn; the message names the file and each glyph and
            its line.

    """
    _text, document, lines = _read_text_and_document(sprite_file=sprite_file)
    drawn: collections.Counter[str] = collections.Counter()
    for frame in _sprite_frames(document=document, lines=lines):
        drawn.update(_drawn_glyphs(frame=frame))
    problems = [
        f'line {lines.color_line(glyph=glyph)}: glyph {glyph!r} {color} is never drawn'
        for glyph, color in _palette(document=document).items()
        if glyph != TRANSPARENCY_KEY_GLYPH and glyph not in drawn
    ]
    if problems:
        raise AssertionError(
            _problems_message(
                sprite_file=sprite_file,
                problems=problems,
                rule=f'every palette entry but {TRANSPARENCY_KEY_GLYPH!r} is drawn',
            )
        )


def check_profile_is_declared(*, sprite_file: Path) -> None:
    """Check that the ``[sprite]`` table declares the sprite's color ``profile``.

    Args:
        sprite_file: The sprite file to check.

    Raises:
        AssertionError: No profile (or no ``[sprite]`` table); the message names the file and
            the ``[sprite]`` line.

    """
    _text, document, lines = _read_text_and_document(sprite_file=sprite_file)
    if 'profile' not in document.get(SPRITE_TABLE, {}):
        message = (
            f'{sprite_file}:{lines.sprite or 1}: no profile in [sprite] (every actual sprite '
            'declares its color profile, such as "8-bit+")'
        )
        raise AssertionError(message)


def sprite_file_stem(*, sprite_file: Path) -> str:
    """Return a sprite file's stem under either naming: ``ember.toml`` or ``ember.gg.toml``.

    Returns:
        str: The stem (``ember``).

    """
    return sprite_file.name.removesuffix(SPRITE_FILE_SUFFIX).removesuffix(GG_SEPARATOR)


def check_stems_stay_apart_under_the_gg_separator(*, sprite_files: Iterable[Path]) -> None:
    """Check that the planned ``<stem>.gg.<kind>.toml`` names pair no file with another's stem.

    A companion pairs with its sprite by name (plans/2026-11-24-sprite-light-data.md, 2.10 and
    2.11): ``ember.gg.lighting.toml`` beside ``ember.gg.toml``. The ``.gg.`` separator keeps
    prefix pairs apart (``brick_wall`` and ``brick_wall_grey``: ``brick_wall_grey.gg.toml`` does
    not start with ``brick_wall.gg.``), where a discovery by prefix (``brick_wall*.toml``) would
    pair them. A stem holding ``.gg`` itself would break that, so it fails here.

    Args:
        sprite_files: The sprite files to check, compared within each folder.

    Raises:
        AssertionError: A stem holds ``.gg``, or one file's renamed name would read as another's
            companion; the message names each file.

    """
    stems_by_folder: dict[Path, list[str]] = collections.defaultdict(list)
    problems: list[str] = []
    for sprite_file in sprite_files:
        stem = sprite_file_stem(sprite_file=sprite_file)
        if GG_SEPARATOR in stem:
            problems.append(f'{sprite_file}:1: the stem {stem!r} holds {GG_SEPARATOR!r}')
        stems_by_folder[sprite_file.parent].append(stem)
    for folder, stems in stems_by_folder.items():
        for stem in stems:
            companion_prefix = f'{stem}{GG_SEPARATOR}.'
            problems.extend(
                f'{folder / f"{other}{SPRITE_FILE_SUFFIX}"}:1: renamed '
                f'{other}{GG_SEPARATOR}{SPRITE_FILE_SUFFIX}, it reads as a companion of {stem!r}'
                for other in stems
                if other != stem
                and f'{other}{GG_SEPARATOR}{SPRITE_FILE_SUFFIX}'.startswith(companion_prefix)
            )
    if problems:
        message = '; '.join(problems) + f' (the {GG_SEPARATOR}. separator keeps stems apart)'
        raise AssertionError(message)


def check_no_byte_identical_copies(*, sprite_files: Iterable[Path]) -> None:
    """Check that no two sprite files hold the same text.

    A copy is renamed and converted with its original or drifts from it, so each pair is decided
    (one deleted, or both kept on purpose) before the ``.gg.toml`` rename.

    Args:
        sprite_files: The sprite files to compare.

    Raises:
        AssertionError: Two or more files hold the same text; the message names each group.

    """
    files_by_text: dict[str, list[Path]] = collections.defaultdict(list)
    for sprite_file in sprite_files:
        files_by_text[sprite_file.read_text(encoding='utf-8')].append(sprite_file)
    copies = [
        ' = '.join(f'{path}:1' for path in paths)
        for paths in files_by_text.values()
        if len(paths) > 1
    ]
    if copies:
        message = f'identical sprite files: {"; ".join(copies)} (decide each copy)'
        raise AssertionError(message)


def check_sprite_name_matches_the_file_stem(*, sprite_file: Path) -> None:
    """Check that ``[sprite] name`` is the file's stem.

    An owner decision is open (plans/2026-11-25-sprite-cleanup.md, Task 7): whether the name
    must equal the stem, which matters if Bitmappy or ``sprite_file_stem``'s users derive a file
    name from it.

    Args:
        sprite_file: The sprite file to check.

    Raises:
        AssertionError: The name differs from the stem, or there is none; the message names the
            file, the ``[sprite]`` line, the name and the stem.

    """
    _text, document, lines = _read_text_and_document(sprite_file=sprite_file)
    name = document.get(SPRITE_TABLE, {}).get('name')
    stem = sprite_file_stem(sprite_file=sprite_file)
    if name != stem:
        message = (
            f'{sprite_file}:{lines.sprite or 1}: [sprite] name {name!r} is not the file stem '
            f'{stem!r}'
        )
        raise AssertionError(message)


def _is_whole_sixtieths(*, seconds: float) -> bool:
    """Tell whether a time as written (its shortest decimal) is a whole number of sixtieths.

    Returns:
        bool: True for 0.5 (30/60) or 0.05 (3/60); False for 0.12 (7.2/60).

    """
    return (Decimal(repr(seconds)) * ANIMATION_TICKS_PER_SECOND) % 1 == 0


def check_frame_intervals_are_whole_sixtieths(*, sprite_file: Path) -> None:
    """Check that every ``frame_interval`` is a whole number of sixtieths of a second.

    The planned tick-based animation timing (plans/2026-11-24-sprite-light-data.md, decision 22;
    the physics plan's tick) counts frames in ticks of 1/60 s, so 0.12 s (7.2 ticks) needs a
    rounding rule. Not needed for format version 2.

    Args:
        sprite_file: The sprite file to check.

    Raises:
        AssertionError: An interval is not whole sixtieths; the message names the file and each
            interval with its line.

    """
    _text, document, lines = _read_text_and_document(sprite_file=sprite_file)
    problems: list[str] = []
    for animation_index, animation in enumerate(document.get(ANIMATION_TABLE, [])):
        namespace = animation.get('namespace', 'default')
        interval = animation.get('frame_interval')
        if interval is not None and not _is_whole_sixtieths(seconds=interval):
            problems.append(
                f'line {lines.animations[animation_index]}: animation {namespace!r} '
                f'frame_interval {interval!r} is {interval * ANIMATION_TICKS_PER_SECOND:g}/60 s'
            )
        for frame_index, frame in enumerate(animation.get(FRAME_TABLE, [])):
            interval = frame.get('frame_interval')
            if interval is not None and not _is_whole_sixtieths(seconds=interval):
                frame_line = lines.frame_line(
                    animation_index=animation_index, frame_index=frame_index
                )
                problems.append(
                    f'line {frame_line}: animation {namespace!r} frame {frame_index} '
                    f'frame_interval {interval!r} is '
                    f'{interval * ANIMATION_TICKS_PER_SECOND:g}/60 s'
                )
    if problems:
        raise AssertionError(
            _problems_message(
                sprite_file=sprite_file,
                problems=problems,
                rule='a frame_interval is a whole number of 1/60 s ticks',
            )
        )


def check_transition_conditions_have_no_float_literals(*, sprite_file: Path) -> None:
    """Check that no ``[[transition]]`` compares with a decimal number (``timer > 0.3``).

    Gameplay floats in a transition condition wait for the physics plan's tick (its 3.7
    follow-up): conditions in whole ticks and units. Not needed for format version 2.

    Args:
        sprite_file: The sprite file to check.

    Raises:
        AssertionError: A condition or value is a float; the message names the file and each
            transition with its line.

    """
    _text, document, lines = _read_text_and_document(sprite_file=sprite_file)
    problems: list[str] = []
    for transition_index, transition in enumerate(document.get(TRANSITION_HEADER, [])):
        line = lines.transitions[transition_index]
        where = f'{transition.get("from")} -> {transition.get("to")}'
        for key, value in transition.items():
            if isinstance(value, float) or (
                isinstance(value, str) and FLOAT_LITERAL.search(value) is not None
            ):
                problems.append(f'line {line}: {where}: {key} = {value!r}')
    if problems:
        raise AssertionError(
            _problems_message(
                sprite_file=sprite_file,
                problems=problems,
                rule="a transition condition holds no float (the physics plan's tick)",
            )
        )
