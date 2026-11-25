"""Checks of a sprite file, for the engine's tests and for every package that ships sprites.

Every value has the loaders' type and range (``sprite_file_schema.py``), every pixel row is the
same width, the tags are well formed, a save round trip keeps a sprite's timings, hitboxes,
pixels, metadata and transitions, and the file's text loads to the sprite the file does. The
engine runs these checks on its
own sprites
(tests/sprites/test_engine_sprite_files.py), the repository runs them on every workspace member's
sprites, discovered (tests/test_workspace_sprite_files.py), and a package with sprites of its own
may run them from its own tests too (Papyrus's, and Bitmappy's sprite library)::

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

import tomllib
from typing import TYPE_CHECKING, Any

import pytest

from glitchygames.sprites import AnimatedSprite
from glitchygames.sprites.animated import frame_tables_in_load_order
from glitchygames.sprites.pixel_utils import normalize_pixel_rows, palette_key_problems
from glitchygames.sprites.sprite_file_schema import SpriteFileError, validate_sprite_file
from glitchygames.sprites.sprite_text import sprite_from_text, sprite_to_text
from glitchygames.sprites.sprite_toml import parse_sprite_toml
from glitchygames.sprites.tags import TAGS_KEY, sprite_tags_problems

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

# The frame_interval a sprite file gets when it names none
DEFAULT_TOML_FRAME_INTERVAL = 0.5
ANIMATION_MARKER = '[[animation]]'
SPRITE_FILE_PATTERN = '*.toml'
OPAQUE_ALPHA = 255
RGBA_CHANNEL_COUNT = 4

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


def check_save_writes_the_sprites_text(*, sprite_file: Path, directory: Path) -> None:
    """Check that ``save`` writes the text ``sprite_to_text`` gives for the loaded sprite.

    Loads the file, saves it into ``directory`` and compares the saved file's text with
    ``sprite_to_text``, so save and the text writer stay one path.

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
    expected_text = sprite_to_text(sprite=sprite)
    if saved_text != expected_text:
        message = f'{sprite_file}: save wrote text that differs from sprite_to_text'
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
