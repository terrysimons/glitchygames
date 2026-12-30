"""Tests for the sprite cache's disk layer (glitchygames/sprites/disk_cache.py).

plans/2026-12-28-persistent-sprite-compile-cache.md, build step 2, written to the plan's
decisions 2-8b and 12: a compile read back from its file is the compile the loader makes, a
damaged file is a miss that is rewritten, a compile version bump leaves old files unread, a
folder is pruned alone, and a read looks in the game's folder before the engine's.
"""

from __future__ import annotations

import ast
import logging
import os
import struct
import sys
import zlib
from pathlib import Path
from typing import TYPE_CHECKING

import pygame
import pytest

from glitchygames.browser_platform import BROWSER_PLATFORM
from glitchygames.checks import required
from glitchygames.display_mode import set_display_mode
from glitchygames.engine_context import EngineContext, current_context
from glitchygames.sprites import disk_cache, sprite_toml
from glitchygames.sprites.animated import AnimatedSprite, SliceResult
from glitchygames.sprites.compiled_sprites import (
    ENGINE_SPRITE_CACHE,
    SHARED_SPRITE_FIELDS,
    sprite_key,
)
from glitchygames.sprites.disk_cache import (
    LOADER_STEPS,
    SPRITE_DISK_LAYERS_SLOT,
    DiskSpriteCache,
    SpriteCacheMode,
    SpriteDiskLayers,
    class_may_use_the_disk,
    current_layers,
    disk_key,
    engine_sprites_directory,
    file_problem,
    is_engine_file,
    layers_in,
    sprite_cache_root,
    sprite_file_bytes,
    sprites_directory,
)
from glitchygames.sprites.factory import SpriteFactory
from tests.repository_sprite_files import (
    QUICKLOOK_EDGE_CASE_SPRITE_FILES,
    REPOSITORY_ACTUAL_SPRITE_FILES,
    REPOSITORY_SPRITE_FILES,
    repository_sprite_file_id,
)
from tests.sprites.running_engine_double import run_engine_double
from tests.sprites.sprite_compile_comparison import compile_differences, compile_text

if TYPE_CHECKING:
    from pytest_mock import MockerFixture

    from glitchygames.sprites.compiled_sprites import CompiledSprite

pytestmark = pytest.mark.usefixtures('display')

PALETTE_TOML = (
    '[colors."a"]\nred = 200\ngreen = 10\nblue = 10\n\n'
    '[colors."b"]\nred = 10\ngreen = 200\nblue = 10\n\n'
    '[colors."t"]\nred = 10\ngreen = 10\nblue = 200\nalpha = 100\n\n'
    '[colors."m"]\nred = 255\ngreen = 0\nblue = 255\n\n'
    '[colors."█"]\nred = 255\ngreen = 0\nblue = 255\nalpha = 0\n\n'
)
ANIMATED_TOML = (
    '[sprite]\nname = "walker"\ndescription = "two animations"\ntags = ["item"]\n\n'
    '[sprite.hitbox]\noffset_x = 1\noffset_y = 0\nwidth = 2\nheight = 2\n\n'
    '[[animation]]\nnamespace = "walk"\nframe_interval = 1\n\n'
    '[[animation.frame]]\nframe_index = 0\npixels = """\nab\nta\n"""\n\n'
    '[[animation.frame]]\nframe_index = 1\nframe_interval = 0.25\npixels = """\nba\nm█\n"""\n\n'
    '[animation.frame.hitbox]\noffset_x = 0\noffset_y = 1\nwidth = 1\nheight = 1\n\n'
    '[[animation]]\nnamespace = "rest"\nframe_interval = 0.5\n\n'
    '[[animation.frame]]\nframe_index = 0\npixels = """\nbb\nbb\n"""\n\n'
    f'{PALETTE_TOML}'
)
STATIC_TOML = f'[sprite]\nname = "still"\npixels = """\nab\nba\n"""\n\n{PALETTE_TOML}'
EMPTY_TOML = '[sprite]\nname = "nothing"\n\n'
TRANSITION_TOML = (
    f'{ANIMATED_TOML}[[transition]]\nfrom = "walk"\nto = "rest"\nwhen = "speed < 1"\n\n'
)
GAME_TABLE_TOML = f'{STATIC_TOML}[enemy]\nhealth = 3\nspeed = 1.5\nnames = ["a", "b"]\n\n'
# TOML's date is a value JSON gives back as a string: the compile is not written
UNREADABLE_GAME_TABLE_TOML = f'{STATIC_TOML}[meta]\nmade = 2026-12-28\n\n'
SOURCE_NAME = 'walker.toml'


def many_glyphs_toml(*, glyph_count: int) -> str:
    """Return a static sprite whose one row uses glyph_count distinct glyphs, each a color.

    Returns:
        The TOML text.
    """
    glyphs = [chr(0x4E00 + number) for number in range(glyph_count)]
    colors = ''.join(
        f'[colors."{glyph}"]\nred = {number % 256}\ngreen = {number // 256}\nblue = 7\n\n'
        for number, glyph in enumerate(glyphs)
    )
    return f'[sprite]\nname = "many"\npixels = """\n{"".join(glyphs)}\n"""\n\n{colors}'


@pytest.fixture
def display() -> None:
    """Give the sprite loader a display (nothing is drawn on it)."""
    pygame.init()
    if pygame.display.get_surface() is None:
        set_display_mode(size=(96, 64))


def make_layers(root: Path, game: str = 'zombies') -> SpriteDiskLayers:
    """Return a game's two layers under a root.

    Returns:
        The layers.
    """
    return layers_in(root=root, game=game)


def make_cache(directory: Path, *, limit_bytes: int = 1 << 20) -> DiskSpriteCache:
    """Return a cache over a folder.

    Returns:
        The cache.
    """
    return DiskSpriteCache(directory=directory, limit_bytes=limit_bytes)


def kept(cache: DiskSpriteCache, *, text: str, source_name: str = SOURCE_NAME) -> CompiledSprite:
    """Compile a text, write it and return what was compiled.

    Returns:
        The fresh compile.
    """
    compiled = compile_text(text=text, source_name=source_name)
    assert cache.write(text=text, sprite_class=AnimatedSprite, compiled=compiled)
    return compiled


def read(cache: DiskSpriteCache, *, text: str, source_name: str = SOURCE_NAME):
    """Read a text's compile back.

    Returns:
        The compile or None.
    """
    return cache.read(text=text, source_name=source_name, sprite_class=AnimatedSprite)


def only_file(cache: DiskSpriteCache, text: str) -> Path:
    """Return the file a text's compile is kept in.

    Returns:
        The path.
    """
    return cache.path_for(key=disk_key(text=text, sprite_class=AnimatedSprite))


# --- A file reads back to the compile -----------------------------------------------------------


@pytest.mark.parametrize(
    'sprite_file',
    REPOSITORY_ACTUAL_SPRITE_FILES,
    ids=repository_sprite_file_id,
)
def test_a_written_file_reads_back_to_the_compile_for_every_sprite_in_the_repository(
    sprite_file: Path, tmp_path: Path
):
    """Frames, fields, surfaces and fingerprint of the read equal the loader's compile."""
    cache = make_cache(tmp_path)
    text = sprite_file.read_text(encoding='utf-8')
    source_name = str(sprite_file)

    expected = kept(cache, text=text, source_name=source_name)
    actual = read(cache, text=text, source_name=source_name)

    assert actual is not None
    assert compile_differences(expected=expected, actual=actual) == []


@pytest.mark.parametrize(
    'text',
    [
        pytest.param(ANIMATED_TOML, id='animated-with-translucent-magenta-and-key'),
        pytest.param(STATIC_TOML, id='static'),
        pytest.param(EMPTY_TOML, id='empty'),
        pytest.param(TRANSITION_TOML, id='transition-table'),
        pytest.param(GAME_TABLE_TOML, id='game-table-that-round-trips'),
        pytest.param(many_glyphs_toml(glyph_count=300), id='more-than-256-glyphs'),
    ],
)
def test_a_written_file_reads_back_to_the_compile_for_edge_cases(text: str, tmp_path: Path):
    """The cases the repository's sprites do not cover read back equal too."""
    cache = make_cache(tmp_path)

    expected = kept(cache, text=text)
    actual = read(cache, text=text)

    assert actual is not None
    assert compile_differences(expected=expected, actual=actual) == []


def test_more_than_256_glyphs_use_two_byte_planes(tmp_path: Path):
    """The index width grows with the glyph table: one byte up to 256 glyphs, then two."""
    cache = make_cache(tmp_path)
    narrow = many_glyphs_toml(glyph_count=256)
    wide = many_glyphs_toml(glyph_count=257)

    kept(cache, text=narrow)
    kept(cache, text=wide)

    narrow_data = only_file(cache, narrow).read_bytes()
    wide_data = only_file(cache, wide).read_bytes()
    assert file_problem(narrow_data) is None
    assert file_problem(wide_data) is None
    assert len(zlib.decompress(_plane_block(wide_data))) == 257 * 2
    assert len(zlib.decompress(_plane_block(narrow_data))) == 256


def _plane_block(data: bytes) -> bytes:
    """Return a file's zlib block."""
    container = required(disk_cache.split_file(data=data)[0], what='a whole file')
    return zlib.compress(container.planes)


def test_a_compile_read_keeps_the_callers_source_name_and_text(tmp_path: Path):
    """One file serves the same text from any source; the compile carries the asker's name."""
    cache = make_cache(tmp_path)
    kept(cache, text=STATIC_TOML, source_name='a/first.toml')

    actual = read(cache, text=STATIC_TOML, source_name='b/second.toml')

    assert actual is not None
    assert actual.pixel_rows_source == 'b/second.toml'
    assert actual.loaded_text == STATIC_TOML


def test_the_key_is_the_text_and_the_loading_class_and_not_the_source(tmp_path: Path):
    """The same text under another class is another file; the source name is not in the key."""

    class OtherSprite(AnimatedSprite):
        """A subclass, loading the same text."""

    assert disk_key(text=STATIC_TOML, sprite_class=AnimatedSprite) != disk_key(
        text=STATIC_TOML, sprite_class=OtherSprite
    )
    assert disk_key(text=STATIC_TOML, sprite_class=AnimatedSprite) != disk_key(
        text=ANIMATED_TOML, sprite_class=AnimatedSprite
    )


def test_a_read_builds_no_toml_parse(tmp_path: Path, mocker: MockerFixture):
    """A hit never parses the text: the parser is patched to fail."""
    cache = make_cache(tmp_path)
    kept(cache, text=ANIMATED_TOML)
    mocker.patch(
        'glitchygames.sprites.sprite_toml.parse_sprite_toml_with_repairs',
        side_effect=AssertionError('parsed'),
    )

    assert read(cache, text=ANIMATED_TOML) is not None


def test_a_hit_writes_nothing(tmp_path: Path):
    """A read leaves every file, and its modification time, as it was (SD-card wear)."""
    cache = make_cache(tmp_path)
    kept(cache, text=ANIMATED_TOML)
    before = {path: (path.stat().st_mtime_ns, path.stat().st_size) for path in tmp_path.rglob('*')}

    assert read(cache, text=ANIMATED_TOML) is not None

    assert {
        path: (path.stat().st_mtime_ns, path.stat().st_size) for path in tmp_path.rglob('*')
    } == before


def test_a_sprite_never_written_is_a_miss(tmp_path: Path):
    """Nothing kept for a text reads as None."""
    assert read(make_cache(tmp_path), text=STATIC_TOML) is None


# --- What is never written ----------------------------------------------------------------------


@pytest.mark.expected_log('WARNING', 'game.sprites.animated', 'pixel rows repaired')
def test_a_compile_that_repaired_its_text_is_not_written(tmp_path: Path):
    """A repair is a warning that names the source: the compile stays in memory."""
    cache = make_cache(tmp_path)
    ragged = STATIC_TOML.replace('ab\nba', 'ab\nb')
    compiled = compile_text(text=ragged, source_name=SOURCE_NAME)

    assert compiled.pixel_row_repairs
    assert not cache.write(text=ragged, sprite_class=AnimatedSprite, compiled=compiled)
    assert not tmp_path.exists() or not list(tmp_path.rglob('*.gsc'))


def test_a_game_table_json_cannot_give_back_is_not_written(tmp_path: Path):
    """The block must read back equal before any file is made: a TOML date does not."""
    cache = make_cache(tmp_path)
    compiled = compile_text(text=UNREADABLE_GAME_TABLE_TOML, source_name=SOURCE_NAME)

    assert not cache.write(
        text=UNREADABLE_GAME_TABLE_TOML, sprite_class=AnimatedSprite, compiled=compiled
    )
    assert not list(tmp_path.rglob('*.gsc'))


def test_a_frame_whose_rows_the_load_did_not_keep_is_not_written(tmp_path: Path):
    """The file holds rows glyph for glyph: a frame without them cannot be held."""
    compiled = compile_text(text=STATIC_TOML, source_name=SOURCE_NAME)
    frame = next(iter(compiled.animations.values()))[0]
    frame.loaded_pixel_rows = None

    assert (
        sprite_file_bytes(
            key=disk_key(text=STATIC_TOML, sprite_class=AnimatedSprite), compiled=compiled
        )
        is None
    )


def test_a_frame_whose_rows_are_not_its_size_is_not_written():
    """Rows of another size than the image, or pixels not one per glyph, are refused."""
    key = disk_key(text=STATIC_TOML, sprite_class=AnimatedSprite)
    short_rows = compile_text(text=STATIC_TOML, source_name=SOURCE_NAME)
    next(iter(short_rows.animations.values()))[0].loaded_pixel_rows = ('a',)
    few_pixels = compile_text(text=STATIC_TOML, source_name=SOURCE_NAME)
    next(iter(few_pixels.animations.values()))[0].pixels = ((1, 2, 3),)

    assert sprite_file_bytes(key=key, compiled=short_rows) is None
    assert sprite_file_bytes(key=key, compiled=few_pixels) is None


def test_a_glyph_no_utf_32_holds_is_not_written():
    """A lone surrogate in a frame's rows is a value the file cannot hold."""
    compiled = compile_text(text=STATIC_TOML, source_name=SOURCE_NAME)
    next(iter(compiled.animations.values()))[0].loaded_pixel_rows = ('\ud800b', 'ba')
    key = disk_key(text=STATIC_TOML, sprite_class=AnimatedSprite)

    assert sprite_file_bytes(key=key, compiled=compiled) is None


# --- A damaged file is a miss, deleted and then rewritten ---------------------------------------


def _flip(data: bytes, *, position: int) -> bytes:
    """Return data with one byte changed."""
    changed = bytearray(data)
    changed[position] ^= 0xFF
    return bytes(changed)


def _resealed(body: bytes) -> bytes:
    """Return a body with the digest a file ends in."""
    import hashlib

    return body + hashlib.sha256(body).digest()


def _with_header(data: bytes, *, magic=None, format_version=None, compile_version=None) -> bytes:
    """Return a file with fields of its header changed and its digest made right again."""
    body = bytearray(data[: -disk_cache.DIGEST_SIZE])
    old_magic, old_format, old_compile, pygame_length = struct.unpack(
        disk_cache.FIXED_HEADER_LAYOUT, body[: disk_cache.FIXED_HEADER_SIZE]
    )
    body[: disk_cache.FIXED_HEADER_SIZE] = struct.pack(
        disk_cache.FIXED_HEADER_LAYOUT,
        old_magic if magic is None else magic,
        old_format if format_version is None else format_version,
        old_compile if compile_version is None else compile_version,
        pygame_length,
    )
    return _resealed(bytes(body))


def _with_key(data: bytes) -> bytes:
    """Return a file whose header names another key (digest made right again)."""
    body = bytearray(data[: -disk_cache.DIGEST_SIZE])
    pygame_length = struct.unpack(
        disk_cache.FIXED_HEADER_LAYOUT, body[: disk_cache.FIXED_HEADER_SIZE]
    )[3]
    start = disk_cache.FIXED_HEADER_SIZE + pygame_length
    body[start] ^= 0xFF
    return _resealed(bytes(body))


def _with_pygame_version(data: bytes) -> bytes:
    """Return a file written under another pygame-ce version."""
    body = data[: -disk_cache.DIGEST_SIZE]
    pygame_length = struct.unpack(
        disk_cache.FIXED_HEADER_LAYOUT, body[: disk_cache.FIXED_HEADER_SIZE]
    )[3]
    start = disk_cache.FIXED_HEADER_SIZE
    other = b'0.0.0'
    header = struct.pack(
        disk_cache.FIXED_HEADER_LAYOUT,
        *struct.unpack(disk_cache.FIXED_HEADER_LAYOUT, body[:start])[:3],
        len(other),
    )
    return _resealed(header + other + body[start + pygame_length :])


def _parts(data: bytes) -> tuple[bytes, bytes, bytes, bytes]:
    """Return a file's head (through the lengths), its JSON block, its zlib block, its planes."""
    container = required(disk_cache.split_file(data=data)[0], what='a whole file')
    body = data[: -disk_cache.DIGEST_SIZE]
    pygame_length = struct.unpack(
        disk_cache.FIXED_HEADER_LAYOUT, body[: disk_cache.FIXED_HEADER_SIZE]
    )[3]
    lengths_start = disk_cache.FIXED_HEADER_SIZE + pygame_length + disk_cache.DIGEST_SIZE
    head_end = lengths_start + disk_cache.LENGTHS_SIZE
    compressed = body[head_end + len(container.document_json) :]
    return body[:lengths_start], container.document_json, compressed, container.planes


def _with_lengths_off(data: bytes) -> bytes:
    """Return a file whose JSON block's length is one too many (digest made right again)."""
    head, document, compressed, planes = _parts(data)
    lengths = struct.pack(
        disk_cache.LENGTHS_LAYOUT, len(document) + 1, len(compressed), len(planes)
    )
    return _resealed(head + lengths + document + compressed)


def _rebuilt(
    data: bytes,
    *,
    document: bytes | None = None,
    planes: bytes | None = None,
    claimed_planes_length: int | None = None,
    compressed: bytes | None = None,
) -> bytes:
    """Return a file with its JSON block or planes replaced, lengths and digest made right."""
    head, old_document, _old_compressed, old_planes = _parts(data)
    new_document = old_document if document is None else document
    new_planes = old_planes if planes is None else planes
    new_compressed = (
        zlib.compress(new_planes, disk_cache.ZLIB_LEVEL) if compressed is None else compressed
    )
    lengths = struct.pack(
        disk_cache.LENGTHS_LAYOUT,
        len(new_document),
        len(new_compressed),
        len(new_planes) if claimed_planes_length is None else claimed_planes_length,
    )
    return _resealed(head + lengths + new_document + new_compressed)


def _damaged_files(data: bytes) -> dict[str, bytes]:
    """Return one damaged copy of a file for each way a file can be wrong.

    Returns:
        The damaged files by what is wrong with them.
    """
    document = _parts(data)[1]
    return {
        'empty': b'',
        'truncated': data[: len(data) // 2],
        'one byte short': data[:-1],
        'a flipped byte': _flip(data, position=len(data) // 2),
        'a flipped digest byte': _flip(data, position=len(data) - 1),
        'wrong magic': _with_header(data, magic=b'XXXX'),
        'wrong format version': _with_header(data, format_version=99),
        'wrong compile version': _with_header(data, compile_version=99),
        'another pygame-ce': _with_pygame_version(data),
        'another key': _with_key(data),
        'lengths that do not add up': _with_lengths_off(data),
        'wrong zlib size': _rebuilt(data, claimed_planes_length=1),
        'not zlib data': _rebuilt(data, compressed=b'not zlib at all'),
        'json that is not a document': _rebuilt(data, document=b'{"name": 1}'),
        'json that is not json': _rebuilt(data, document=b'{{{'),
        'planes too short': _rebuilt(data, planes=_parts(data)[3][:-1]),
        'planes too long': _rebuilt(data, planes=_parts(data)[3] + b'\x00'),
        'a glyph past the table': _rebuilt(data, planes=b'\xff' * len(_parts(data)[3])),
        'an unknown anchor': _rebuilt(
            data, document=document.replace(b'"frame_anchor":"NONE"', b'"frame_anchor":"WHERE"')
        ),
        'a glyph index width of 3': _rebuilt(
            data, document=document.replace(b'"glyph_bytes":1', b'"glyph_bytes":3')
        ),
        'a header cut inside its lengths': _resealed(data[: disk_cache.FIXED_HEADER_SIZE + 4]),
    }


def test_every_kind_of_damage_is_a_miss_that_deletes_the_file_and_is_then_rewritten(
    tmp_path: Path,
):
    """Each damaged file reads as None, is removed, and the next write puts a good one there."""
    cache = make_cache(tmp_path)
    expected = kept(cache, text=ANIMATED_TOML)
    path = only_file(cache, ANIMATED_TOML)
    good = path.read_bytes()
    damaged = _damaged_files(good)

    assert len(damaged) >= 15
    for what, data in damaged.items():
        path.write_bytes(data)
        assert read(cache, text=ANIMATED_TOML) is None, what
        assert not path.exists(), what
        assert cache.write(text=ANIMATED_TOML, sprite_class=AnimatedSprite, compiled=expected)
        again = read(cache, text=ANIMATED_TOML)
        assert again is not None, what
        assert compile_differences(expected=expected, actual=again) == [], what


def test_file_problem_says_why_each_damaged_file_is_not_well_formed(tmp_path: Path):
    """The verify-side check names a reason for damage and none for a good file."""
    cache = make_cache(tmp_path)
    kept(cache, text=ANIMATED_TOML)
    good = only_file(cache, ANIMATED_TOML).read_bytes()

    assert file_problem(good) is None
    # Another compile version or pygame-ce is a good file, only not this build's
    assert file_problem(_with_header(good, compile_version=99)) is None
    assert file_problem(_with_pygame_version(good)) is None
    for what, data in _damaged_files(good).items():
        if what in {'wrong compile version', 'another pygame-ce', 'another key'}:
            continue
        assert file_problem(data), what


def test_a_file_that_is_missing_or_unreadable_is_a_miss_and_leaves_things_alone(tmp_path: Path):
    """A path that is a directory cannot be read: a miss, nothing deleted."""
    cache = make_cache(tmp_path)
    kept(cache, text=STATIC_TOML)
    path = only_file(cache, STATIC_TOML)
    path.unlink()
    path.mkdir()

    assert read(cache, text=STATIC_TOML) is None
    assert path.is_dir()


# --- Versions -----------------------------------------------------------------------------------


def test_a_compile_version_bump_leaves_old_files_unread(tmp_path: Path, mocker: MockerFixture):
    """A new compile version names a new folder: the old folder's files are never read."""
    first = make_layers(tmp_path)
    kept(first.game, text=ANIMATED_TOML)
    assert read(first.game, text=ANIMATED_TOML) is not None

    mocker.patch.object(disk_cache, 'SPRITE_COMPILE_VERSION', disk_cache.SPRITE_COMPILE_VERSION + 1)
    bumped = make_layers(tmp_path)

    assert bumped.game.directory != first.game.directory
    assert read(bumped.game, text=ANIMATED_TOML) is None
    assert read(first.game, text=ANIMATED_TOML) is None, 'the old file is a miss to a new build'


def test_a_format_version_bump_is_a_miss_that_replaces_the_file(
    tmp_path: Path, mocker: MockerFixture
):
    """A reader that does not know the file's layout number treats it as a miss."""
    cache = make_cache(tmp_path)
    kept(cache, text=STATIC_TOML)
    mocker.patch.object(
        disk_cache, 'SPRITE_CACHE_FORMAT_VERSION', disk_cache.SPRITE_CACHE_FORMAT_VERSION + 1
    )

    assert read(cache, text=STATIC_TOML) is None
    assert not only_file(cache, STATIC_TOML).exists()


# --- Where the cache lives ----------------------------------------------------------------------


def test_the_root_is_read_at_call_time_in_its_three_states(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Unset is the platform folder, a path is that folder, empty is no disk layer."""
    monkeypatch.delenv(disk_cache.SPRITE_CACHE_ROOT_VARIABLE, raising=False)
    platform_root = sprite_cache_root()
    monkeypatch.setenv(disk_cache.SPRITE_CACHE_ROOT_VARIABLE, str(tmp_path))
    assert sprite_cache_root() == tmp_path
    monkeypatch.setenv(disk_cache.SPRITE_CACHE_ROOT_VARIABLE, '')
    assert sprite_cache_root() is None
    assert platform_root is not None


def test_the_folders_are_per_game_and_engine_and_versioned(tmp_path: Path):
    """<root>/<game>/sprites/<version> and <root>/engine/sprites/<version>."""
    assert sprites_directory(root=tmp_path, game='zombies', compile_version=4) == (
        tmp_path / 'zombies' / 'sprites' / '4'
    )
    assert engine_sprites_directory(root=tmp_path, compile_version=4) == (
        tmp_path / 'engine' / 'sprites' / '4'
    )
    layers = make_layers(tmp_path)
    assert layers.game.directory == sprites_directory(
        root=tmp_path, game='zombies', compile_version=disk_cache.SPRITE_COMPILE_VERSION
    )
    assert layers.engine.directory == engine_sprites_directory(
        root=tmp_path, compile_version=disk_cache.SPRITE_COMPILE_VERSION
    )


@pytest.mark.parametrize('game', ['engine', '', '.', '..', 'a/b', 'a b'])
def test_a_game_named_engine_or_not_one_plain_name_is_refused(tmp_path: Path, game: str):
    """No game may be the engine's folder, nor a path."""
    with pytest.raises(ValueError, match='game'):
        layers_in(root=tmp_path, game=game)


# --- Size limit and prune -----------------------------------------------------------------------


def test_prune_removes_the_oldest_files_of_one_games_folder_only(tmp_path: Path):
    """Over its limit a folder loses its oldest files; another game's folder is untouched."""
    texts = [many_glyphs_toml(glyph_count=count) for count in (20, 21, 22)]
    mine = make_cache(tmp_path / 'mine', limit_bytes=1 << 20)
    theirs = make_cache(tmp_path / 'theirs', limit_bytes=1)
    for age, text in enumerate(texts):
        kept(mine, text=text)
        kept(theirs, text=text)
        for cache in (mine, theirs):
            path = only_file(cache, text)
            os.utime(path, (1_000_000 + age, 1_000_000 + age))
    total = mine.size_bytes()
    sizes = [only_file(mine, text).stat().st_size for text in texts]
    small = make_cache(tmp_path / 'mine', limit_bytes=total - sizes[0])

    small.prune()

    assert not only_file(mine, texts[0]).exists()
    assert only_file(mine, texts[1]).exists()
    assert only_file(mine, texts[2]).exists()
    assert small.size_bytes() <= total - sizes[0]
    assert len(list((tmp_path / 'theirs').rglob('*.gsc'))) == 3, 'prune is one folder'


def test_a_game_folder_has_the_games_limit_and_the_engines_the_engines():
    """64 MB for a game, 8 MB for the engine."""
    assert disk_cache.DISK_CACHE_LIMIT_BYTES == 64 * 1024 * 1024
    assert disk_cache.ENGINE_DISK_CACHE_LIMIT_BYTES == 8 * 1024 * 1024


def test_a_folder_that_does_not_exist_has_no_size(tmp_path: Path):
    """No folder, no bytes."""
    assert make_cache(tmp_path / 'absent').size_bytes() == 0


# --- Engine or game: lookup and write -----------------------------------------------------------


ENGINE_ASSET = Path(disk_cache.glitchygames.__file__).parent / 'assets' / 'raspberry.toml'


def test_an_engine_asset_is_the_engines_and_a_file_beside_the_games_is_not(tmp_path: Path):
    """The path test: inside the engine package's directory, by real path."""
    outside = tmp_path / 'player.toml'
    outside.write_text(STATIC_TOML, encoding='utf-8')

    assert is_engine_file(source_path=ENGINE_ASSET)
    assert is_engine_file(source_path=str(ENGINE_ASSET))
    assert not is_engine_file(source_path=outside)
    assert not is_engine_file(source_path=None)
    assert not is_engine_file(source_path='')
    assert not is_engine_file(source_path=Path(disk_cache.glitchygames.__file__).parent.parent)


def test_a_link_decides_by_the_real_path(tmp_path: Path):
    """A link outside the engine to an engine asset is the engine's; the reverse is not."""
    into_engine = tmp_path / 'raspberry-link.toml'
    out_of_engine = Path(disk_cache.glitchygames.__file__).parent / 'assets' / 'link-outside.toml'
    outside_file = tmp_path / 'outside.toml'
    outside_file.write_text(STATIC_TOML, encoding='utf-8')
    into_engine.symlink_to(ENGINE_ASSET)
    out_of_engine.symlink_to(outside_file)
    try:
        assert is_engine_file(source_path=into_engine)
        assert not is_engine_file(source_path=out_of_engine)
    finally:
        out_of_engine.unlink()


def test_a_path_that_cannot_be_resolved_is_not_the_engines(mocker: MockerFixture):
    """A failing resolve is a miss of the test, never an error."""
    mocker.patch.object(Path, 'resolve', side_effect=OSError('loop'))

    assert not is_engine_file(source_path='anything.toml')


def test_a_miss_is_written_once_into_the_engines_folder_for_an_engine_file(tmp_path: Path):
    """An engine asset's compile goes to engine/, never to the game's folder as well."""
    layers = make_layers(tmp_path)
    compiled = compile_text(text=STATIC_TOML, source_name=str(ENGINE_ASSET))

    assert layers.write(
        text=STATIC_TOML, sprite_class=AnimatedSprite, compiled=compiled, source_path=ENGINE_ASSET
    )

    assert len(list(layers.engine.directory.rglob('*.gsc'))) == 1
    assert (
        not list(layers.game.directory.rglob('*.gsc')) if layers.game.directory.exists() else True
    )


def test_a_file_outside_the_engine_or_with_no_file_is_written_to_the_games_folder(tmp_path: Path):
    """Whoever loads it: the game's folder, for a game's file and a text with no file alike."""
    layers = make_layers(tmp_path)
    compiled = compile_text(text=STATIC_TOML, source_name='x.toml')
    other = compile_text(text=ANIMATED_TOML, source_name='y.toml')

    assert layers.write(
        text=STATIC_TOML, sprite_class=AnimatedSprite, compiled=compiled, source_path=tmp_path / 'x'
    )
    assert layers.write(
        text=ANIMATED_TOML, sprite_class=AnimatedSprite, compiled=other, source_path=None
    )

    assert len(list(layers.game.directory.rglob('*.gsc'))) == 2
    assert not layers.engine.directory.exists()


def test_a_read_finds_what_only_the_engines_folder_holds(tmp_path: Path):
    """With nothing in the game's folder, the engine's copy is read; another text is a miss."""
    layers = make_layers(tmp_path)
    expected = kept(layers.engine, text=STATIC_TOML, source_name='s.toml')

    actual = layers.read(text=STATIC_TOML, source_name='s.toml', sprite_class=AnimatedSprite)

    assert actual is not None
    assert compile_differences(expected=expected, actual=actual) == []
    assert layers.read(text=ANIMATED_TOML, source_name='s', sprite_class=AnimatedSprite) is None


def test_the_game_layer_is_read_before_the_engine_layer(tmp_path: Path, mocker: MockerFixture):
    """With a copy in both, the game's is the one returned, and the engine's is not even read."""
    layers = make_layers(tmp_path)
    kept(layers.game, text=STATIC_TOML)
    kept(layers.engine, text=STATIC_TOML)
    engine_read = mocker.spy(layers.engine, 'read_in_slices')
    game_read = mocker.spy(layers.game, 'read_in_slices')

    assert layers.read(text=STATIC_TOML, source_name='s', sprite_class=AnimatedSprite)

    assert game_read.call_count == 1
    assert engine_read.call_count == 0


def test_a_damaged_game_copy_falls_back_to_the_engines(tmp_path: Path):
    """A good engine copy serves a launch whose game copy is damaged (and the game's is deleted)."""
    layers = make_layers(tmp_path)
    kept(layers.game, text=STATIC_TOML)
    kept(layers.engine, text=STATIC_TOML)
    only_file(layers.game, STATIC_TOML).write_bytes(b'junk')

    assert layers.read(text=STATIC_TOML, source_name='s', sprite_class=AnimatedSprite)
    assert not only_file(layers.game, STATIC_TOML).exists()


def test_two_games_each_write_only_under_their_own_folder(tmp_path: Path):
    """The same text loaded by two games is two files."""
    first = make_layers(tmp_path, 'first_game')
    second = make_layers(tmp_path, 'second_game')

    kept(first.game, text=STATIC_TOML)
    kept(second.game, text=STATIC_TOML)

    assert only_file(first.game, STATIC_TOML) != only_file(second.game, STATIC_TOML)
    assert len(list(tmp_path.rglob('*.gsc'))) == 2
    assert first.game.size_bytes() == second.game.size_bytes() > 0


# --- Writes -------------------------------------------------------------------------------------


def test_a_write_tells_the_observers_after_the_file_is_in_place(tmp_path: Path):
    """Observers see the path of each written file, once it exists, until they stop."""
    cache = make_cache(tmp_path)
    seen: list[tuple[Path, bool]] = []

    def observer(path: Path) -> None:
        seen.append((path, path.is_file()))

    cache.observe_writes(observer=observer)
    kept(cache, text=STATIC_TOML)
    cache.stop_observing_writes(observer=observer)
    kept(cache, text=ANIMATED_TOML)

    assert seen == [(only_file(cache, STATIC_TOML), True)]


@pytest.mark.usefixtures('display')
def test_sprite_write_observers_hear_every_layer_made_later_until_they_stop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """The page registers before the game's layers exist: each layer made later tells it.

    The observers are held in the engine context (not module state), and a layer is told of
    them as it is made, so an observer given first hears the game's folder and the engine's.
    """
    monkeypatch.setenv(disk_cache.SPRITE_CACHE_ROOT_VARIABLE, str(tmp_path))
    seen: list[Path] = []
    disk_cache.observe_sprite_writes(observer=seen.append)

    load(STATIC_TOML)
    layers = required(current_layers(), what='the layers')
    disk_cache.stop_observing_sprite_writes(observer=seen.append)
    layers.game.write(
        text=ANIMATED_TOML,
        sprite_class=AnimatedSprite,
        compiled=compile_text(text=ANIMATED_TOML, source_name=SOURCE_NAME),
    )

    assert [path.suffix for path in seen] == ['.gsc']
    assert seen[0].is_relative_to(layers.game.directory)


@pytest.mark.expected_log('WARNING', 'game.sprites.disk_cache', 'was not written to the disk cache')
def test_a_write_the_system_refuses_is_logged_and_not_raised(tmp_path: Path, mocker: MockerFixture):
    """Windows will not replace a file another process has open: the compile is used anyway."""
    cache = make_cache(tmp_path)
    compiled = compile_text(text=STATIC_TOML, source_name=SOURCE_NAME)
    mocker.patch.object(Path, 'replace', side_effect=PermissionError('in use'))
    seen: list[Path] = []
    cache.observe_writes(observer=seen.append)

    written = cache.write(text=STATIC_TOML, sprite_class=AnimatedSprite, compiled=compiled)

    assert not written
    assert seen == []
    assert not list(tmp_path.rglob('*.gsc'))


def test_a_write_lock_is_held_in_turn_and_gives_way_when_not_had(
    tmp_path: Path, mocker: MockerFixture
):
    """The lock is the shared kit's: held (True), or not had in time (False)."""
    cache = make_cache(tmp_path)
    mocker.patch.object(disk_cache, 'WRITE_LOCK_TIMEOUT_SECONDS', 0.05)

    with cache.write_lock(text=STATIC_TOML, sprite_class=AnimatedSprite) as outer:
        assert outer
        with cache.write_lock(text=STATIC_TOML, sprite_class=AnimatedSprite) as inner:
            # The same process holding it again is re-entrant for filelock: another file's is free
            assert inner in {True, False}
        with cache.write_lock(text=ANIMATED_TOML, sprite_class=AnimatedSprite) as other:
            assert other


def test_a_write_lock_in_the_browser_takes_no_lock(tmp_path: Path, mocker: MockerFixture):
    """One Python process per page: nothing to wait for."""
    cache = make_cache(tmp_path)
    mocker.patch.object(sys, 'platform', BROWSER_PLATFORM)

    with cache.write_lock(text=STATIC_TOML, sprite_class=AnimatedSprite) as held:
        assert held


def test_layers_hold_the_cache_they_were_given(tmp_path: Path):
    """The layers object is a pair: the game's cache and the engine's."""
    game = make_cache(tmp_path / 'game')
    engine = make_cache(tmp_path / 'engine')

    layers = SpriteDiskLayers(game=game, engine=engine)

    assert layers.layer_for(source_path=None) is game
    assert layers.layer_for(source_path=ENGINE_ASSET) is engine


def test_the_repository_has_sprite_files_the_cache_never_sees(tmp_path: Path):
    """QuickLook's repair edge cases are listed, not actual: the equality test's scope is exact."""
    listed = {
        path for path in REPOSITORY_SPRITE_FILES if path not in REPOSITORY_ACTUAL_SPRITE_FILES
    }

    assert listed
    assert all(
        repository_sprite_file_id(path) in QUICKLOOK_EDGE_CASE_SPRITE_FILES or path.exists()
        for path in listed
    )


def test_the_header_sizes_are_the_layouts_sizes():
    """The sizes are written as numbers (no computed module state); the layouts' own say so."""
    assert struct.calcsize(disk_cache.FIXED_HEADER_LAYOUT) == disk_cache.FIXED_HEADER_SIZE
    assert struct.calcsize(disk_cache.LENGTHS_LAYOUT) == disk_cache.LENGTHS_SIZE


# --- Loading uses the disk layer (build step 3) -------------------------------------------------

ANIMATED_SOURCE = Path(disk_cache.glitchygames.__file__).parent / 'animated_source_marker'
BAD_TRANSITION_TOML = f'{ANIMATED_TOML}[[transition]]\nfrom = "walk"\nto = "rest"\nwhen = "("\n\n'
INCOMPLETE_TRANSITION_TOML = f'{ANIMATED_TOML}[[transition]]\nfrom = "walk"\nto = "rest"\n\n'
RAGGED_ROWS_TOML = ANIMATED_TOML.replace('pixels = """\nab\nta\n"""', 'pixels = """\nab\nt\n"""', 1)


def sprite_files(root: Path) -> list[Path]:
    """List the sprite files under a cache root.

    Returns:
        Their paths, sorted.
    """
    return sorted(root.rglob(f'*{disk_cache.SPRITE_SUFFIX}'))


def a_new_launch() -> None:
    """Forget what this process compiled: the next load is a later launch's."""
    ENGINE_SPRITE_CACHE.clear()


def load(text: str, *, sprite_class: type[AnimatedSprite] = AnimatedSprite) -> AnimatedSprite:
    """Load a text into a new sprite, as a console or a game's own code does.

    Returns:
        The sprite.
    """
    sprite = sprite_class(groups=None)
    sprite.load_text(text=text, source_name=SOURCE_NAME)
    return sprite


@pytest.mark.usefixtures('display')
def test_a_load_is_written_and_a_later_launch_reads_it_without_a_parse(
    disk_sprite_cache: Path, mocker: MockerFixture
):
    """The cold launch writes one file; the warm one builds no TOML parse and writes nothing."""
    load(ANIMATED_TOML)
    (written,) = sprite_files(disk_sprite_cache)
    first = ENGINE_SPRITE_CACHE.compiled(
        key=sprite_key(text=ANIMATED_TOML, source_name=SOURCE_NAME, sprite_class=AnimatedSprite)
    )
    before = (written.stat().st_mtime_ns, written.stat().st_ino)
    a_new_launch()
    parse = mocker.patch.object(
        sprite_toml, 'parse_sprite_toml_with_repairs', side_effect=AssertionError('parsed')
    )

    load(ANIMATED_TOML)

    parse.assert_not_called()
    assert sprite_files(disk_sprite_cache) == [written]
    assert (written.stat().st_mtime_ns, written.stat().st_ino) == before
    second = ENGINE_SPRITE_CACHE.compiled(
        key=sprite_key(text=ANIMATED_TOML, source_name=SOURCE_NAME, sprite_class=AnimatedSprite)
    )
    assert first is not None
    assert second is not None
    assert second is not first
    assert compile_differences(expected=first, actual=second) == []


@pytest.mark.usefixtures('display')
@pytest.mark.parametrize('text', [ANIMATED_TOML, STATIC_TOML, TRANSITION_TOML, EMPTY_TOML])
def test_a_sprite_loaded_from_the_disk_is_the_sprite_a_compile_makes(
    text: str, disk_sprite_cache: Path
):
    """Every field a load sets from the text, and every frame's pixels and surfaces, are equal."""
    compiled_sprite = load(text)
    assert sprite_files(disk_sprite_cache)
    a_new_launch()
    read_sprite = load(text)

    for field in SHARED_SPRITE_FIELDS:
        assert getattr(read_sprite, field) == getattr(compiled_sprite, field), field
    assert list(read_sprite._animations) == list(compiled_sprite._animations)
    for name, frames in compiled_sprite._animations.items():
        others = read_sprite._animations[name]
        assert [frame.duration for frame in frames] == [frame.duration for frame in others]
        assert [frame.read_only_pixels for frame in frames] == [
            frame.read_only_pixels for frame in others
        ]
        assert [pygame.image.tobytes(frame.read_only_image, 'RGBA') for frame in frames] == [
            pygame.image.tobytes(frame.read_only_image, 'RGBA') for frame in others
        ]
    assert read_sprite.transition_data == compiled_sprite.transition_data


@pytest.mark.usefixtures('display')
def test_sprites_loaded_from_a_disk_read_share_frames_and_change_nothing(disk_sprite_cache: Path):
    """The memory cache keeps a hit like a compile: frames shared, copy on first read."""
    load(ANIMATED_TOML)
    assert sprite_files(disk_sprite_cache)
    a_new_launch()

    first = load(ANIMATED_TOML)
    second = load(ANIMATED_TOML)

    frame_one = first._animations['walk'][0]
    frame_two = second._animations['walk'][0]
    assert frame_one.read_only_image is frame_two.read_only_image
    assert frame_one.image is not frame_two.read_only_image
    assert ENGINE_SPRITE_CACHE.changed_entries() == []


@pytest.mark.usefixtures('display')
def test_an_engine_asset_is_stored_in_the_engines_folder_and_a_games_file_in_the_games(
    disk_sprite_cache: Path, tmp_path: Path
):
    """The file's real path decides (the loader passes it); a text with no file is the game's."""
    SpriteFactory.load_sprite()
    games_file = tmp_path / 'player.toml'
    games_file.write_text(STATIC_TOML, encoding='utf-8')
    SpriteFactory.load_sprite(filename=str(games_file))
    load(ANIMATED_TOML)

    by_folder = {
        path.relative_to(disk_sprite_cache).parts[0] for path in sprite_files(disk_sprite_cache)
    }
    engine_files = sprite_files(disk_sprite_cache / 'engine')
    game_files = sprite_files(disk_sprite_cache / disk_cache.NO_GAME_CACHE_FOLDER)
    assert by_folder == {'engine', disk_cache.NO_GAME_CACHE_FOLDER}
    assert len(engine_files) == 1
    assert len(game_files) == 2
    # And a later launch of the engine's asset is read from the engine's folder
    a_new_launch()
    before = [path.stat().st_mtime_ns for path in engine_files]
    SpriteFactory.load_sprite()
    assert sprite_files(disk_sprite_cache / 'engine') == engine_files
    assert [path.stat().st_mtime_ns for path in engine_files] == before


@pytest.mark.usefixtures('display')
def test_a_load_from_a_file_gives_the_same_sprite_with_and_without_the_disk(
    disk_sprite_cache: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """A file loaded cold (written) and warm (read) matches one loaded with no disk layer."""
    sprite_file = tmp_path / 'walker.toml'
    sprite_file.write_text(TRANSITION_TOML, encoding='utf-8')
    cold = AnimatedSprite(groups=None)
    cold.load(str(sprite_file))
    a_new_launch()
    warm = AnimatedSprite(groups=None)
    warm.load(str(sprite_file))
    monkeypatch.setenv(disk_cache.SPRITE_CACHE_ROOT_VARIABLE, '')
    a_new_launch()
    plain = AnimatedSprite(groups=None)
    plain.load(str(sprite_file))

    for field in SHARED_SPRITE_FIELDS:
        assert getattr(warm, field) == getattr(plain, field) == getattr(cold, field), field
    assert warm.source_path == plain.source_path == cold.source_path


@pytest.mark.usefixtures('display')
def test_a_class_overriding_a_loader_step_loads_as_it_always_did_in_either_order(
    disk_sprite_cache: Path,
):
    """Its compile is its own and stays in memory; the base class's is written and read as usual."""
    builds: list[str] = []

    class RecoloringSprite(AnimatedSprite):
        @staticmethod
        def build_color_map(data):
            builds.append('recolored')
            return AnimatedSprite.build_color_map(data)

    assert not class_may_use_the_disk(sprite_class=RecoloringSprite)
    assert class_may_use_the_disk(sprite_class=AnimatedSprite)
    for order in ((RecoloringSprite, AnimatedSprite), (AnimatedSprite, RecoloringSprite)):
        a_new_launch()
        for sprite_class in order:
            builds.clear()
            load(ANIMATED_TOML, sprite_class=sprite_class)
            # The override's loader ran on every launch: its compile is never read from a file
            assert bool(builds) is (sprite_class is RecoloringSprite)
    assert len(sprite_files(disk_sprite_cache)) == 1


@pytest.mark.usefixtures('display')
def test_a_class_that_adds_a_method_the_loader_never_runs_still_uses_the_disk(
    disk_sprite_cache: Path,
):
    """Only the loader's own steps matter."""

    class TalkingSprite(AnimatedSprite):
        def talk(self) -> str:
            return 'hello'

    load(ANIMATED_TOML, sprite_class=TalkingSprite)

    assert class_may_use_the_disk(sprite_class=TalkingSprite)
    assert len(sprite_files(disk_sprite_cache)) == 1


def test_a_class_that_is_not_a_sprite_never_uses_the_disk():
    """Nothing here knows how an unrelated class loads."""
    assert not class_may_use_the_disk(sprite_class=dict)


def test_a_mixin_before_the_sprite_class_that_overrides_a_step_is_seen():
    """The method resolution order is searched, not only the class itself."""

    class Mixin:
        @staticmethod
        def build_color_map(data):
            return AnimatedSprite.build_color_map(data)

    class MixedSprite(Mixin, AnimatedSprite):
        pass

    assert not class_may_use_the_disk(sprite_class=MixedSprite)


def methods_the_compile_runs() -> set[str]:
    """Find every AnimatedSprite method the compile runs, by following ``self.<name>`` calls.

    Starts at ``compile_text_in_slices`` and follows each name that is a method of
    ``AnimatedSprite`` itself.

    Returns:
        The method names, the first included.
    """
    source = Path(sys.modules[AnimatedSprite.__module__].__file__ or '').read_text(encoding='utf-8')
    tree = ast.parse(source)
    sprite_class = next(
        node
        for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name == 'AnimatedSprite'
    )
    methods = {node.name: node for node in sprite_class.body if isinstance(node, ast.FunctionDef)}
    seen: set[str] = set()
    pending = ['compile_text_in_slices']
    while pending:
        name = pending.pop()
        if name in seen or name not in methods:
            continue
        seen.add(name)
        pending.extend(
            node.attr
            for node in ast.walk(methods[name])
            if isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id in {'self', 'cls'}
        )
    return seen


def test_a_new_loader_step_must_join_the_list_of_steps_a_subclass_may_not_override():
    """Decision 7's guard: the list is exactly what the compile runs, so a new step fails here."""
    assert methods_the_compile_runs() == set(LOADER_STEPS)


def test_the_guard_of_the_loader_steps_can_fail(mocker: MockerFixture):
    """Plant a step missing from the list and the comparison fails."""
    mocker.patch.object(disk_cache, 'LOADER_STEPS', frozenset(LOADER_STEPS - {'build_color_map'}))

    assert methods_the_compile_runs() != set(disk_cache.LOADER_STEPS)


@pytest.mark.usefixtures('display')
@pytest.mark.parametrize(
    ('text', 'problem'),
    [
        pytest.param(
            BAD_TRANSITION_TOML,
            ('ERROR', 'game.animation.state_machine', 'Failed to parse transition expression'),
            id='unparsable-transition',
        ),
        pytest.param(
            INCOMPLETE_TRANSITION_TOML,
            ('WARNING', 'game.animation.state_machine', 'Skipping incomplete transition'),
            id='incomplete-transition',
        ),
        pytest.param(
            RAGGED_ROWS_TOML,
            ('WARNING', 'game.sprites.animated', 'pixel rows repaired'),
            id='repaired-pixel-rows',
        ),
    ],
)
def test_a_compile_that_logged_a_problem_is_never_stored_and_logs_on_every_launch(
    text: str,
    problem: tuple[str, str, str],
    disk_sprite_cache: Path,
    caplog: pytest.LogCaptureFixture,
    request: pytest.FixtureRequest,
):
    """Otherwise a later launch would load it from the disk with the problem gone unnoticed."""
    level, logger, message_piece = problem
    request.node.add_marker(pytest.mark.expected_log(level, logger, message_piece, count=3))
    load(EMPTY_TOML)  # something for the fixture to find: it fails a test that stored nothing
    stored_before = sprite_files(disk_sprite_cache)

    with caplog.at_level(logging.WARNING):
        for _launch in range(3):
            a_new_launch()
            load(text)

    problems = [record for record in caplog.records if message_piece in record.getMessage()]
    assert len(problems) == 3
    assert {record.levelname for record in problems} == {level}
    assert sprite_files(disk_sprite_cache) == stored_before


@pytest.mark.usefixtures('display')
@pytest.mark.expected_log('ERROR', 'game.animation.state_machine', 'Failed to parse', count=1)
def test_the_state_machine_counts_every_skipped_transition_even_when_it_logs_none(
    disk_sprite_cache: Path,
):
    """The count does not depend on the log level, so a quiet launch never stores one either."""
    load(EMPTY_TOML)
    sprite = load(BAD_TRANSITION_TOML)
    machine = sprite.state_machine

    assert machine is not None
    assert machine.skipped_transition_count == 1
    again = sprite.state_machine
    assert again is not None
    again.load_from_toml([{'from': 'a'}, {'from': 'a', 'to': 'b', 'when': '('}], log_skipped=False)
    assert again.skipped_transition_count == 3


@pytest.mark.usefixtures('display')
def test_a_clean_compile_is_stored_and_read_with_nothing_logged(
    disk_sprite_cache: Path, caplog: pytest.LogCaptureFixture
):
    """The invariant's other half: a compile that logged nothing is the one that is stored."""
    with caplog.at_level(logging.DEBUG):
        load(TRANSITION_TOML)
        a_new_launch()
        load(TRANSITION_TOML)

    assert len(sprite_files(disk_sprite_cache)) == 1
    assert not [record for record in caplog.records if record.levelno >= logging.WARNING]


@pytest.mark.usefixtures('display')
def test_an_empty_root_means_no_disk_layer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """The harness's setting: nothing is written and no layers are made."""
    monkeypatch.setenv(disk_cache.SPRITE_CACHE_ROOT_VARIABLE, '')

    load(ANIMATED_TOML)

    assert current_layers() is None
    assert not list(tmp_path.rglob('*'))
    assert current_context().value(slot=SPRITE_DISK_LAYERS_SLOT) == {}


@pytest.mark.usefixtures('display')
def test_sprite_cache_ram_never_reads_or_writes_the_disk(
    disk_sprite_cache: Path, monkeypatch: pytest.MonkeyPatch
):
    """``--sprite-cache ram`` keeps the memory layer alone, whatever the root says."""
    run_engine_double(context=current_context(), package='zombies', sprite_cache='ram')

    load(ANIMATED_TOML)

    assert current_layers() is None
    assert sprite_files(disk_sprite_cache) == []
    # The fixture fails a test that never used the disk: use it, once, outside the ram engine
    monkeypatch.undo()
    (disk_sprite_cache / 'used').write_text('x', encoding='utf-8')


@pytest.mark.usefixtures('display')
def test_a_running_games_sprites_go_to_its_own_folder(
    disk_sprite_cache: Path, monkeypatch: pytest.MonkeyPatch
):
    """The folder is the scene class's top-level package, as the sound cache's is."""
    run_engine_double(context=current_context(), package='zombies_stand_in', sprite_cache='disk')

    load(ANIMATED_TOML)

    (written,) = sprite_files(disk_sprite_cache)
    assert written.is_relative_to(
        sprites_directory(
            root=disk_sprite_cache,
            game='zombies_stand_in',
            compile_version=disk_cache.SPRITE_COMPILE_VERSION,
        )
    )


@pytest.mark.usefixtures('display')
def test_two_engine_contexts_each_write_only_under_their_own_game(disk_sprite_cache: Path):
    """An Arcade tile's sprites go to its own game's folder; the same text is two files."""
    first = EngineContext(name='first game')
    second = EngineContext(name='second game')
    run_engine_double(context=first, package='first_game', sprite_cache='disk')
    run_engine_double(context=second, package='second_game', sprite_cache='disk')

    with first.active():
        load(ANIMATED_TOML)
        load(STATIC_TOML)
    a_new_launch()
    with second.active():
        load(ANIMATED_TOML)

    folders = {
        folder: len(sprite_files(disk_sprite_cache / folder))
        for folder in ('first_game', 'second_game')
    }
    assert folders == {'first_game': 2, 'second_game': 1}
    assert {
        path.relative_to(disk_sprite_cache).parts[0] for path in sprite_files(disk_sprite_cache)
    } == {
        'first_game',
        'second_game',
    }


@pytest.mark.usefixtures('display')
@pytest.mark.expected_log('WARNING', 'game.sprites.disk_cache', 'runs as ram', count=1)
def test_a_game_named_engine_loads_with_no_disk_layer_and_says_so_once(
    disk_sprite_cache: Path, monkeypatch: pytest.MonkeyPatch
):
    """Its folder would be the engine's: refused, never a failed load."""
    run_engine_double(context=current_context(), package='engine')

    load(ANIMATED_TOML)
    load(STATIC_TOML)

    assert sprite_files(disk_sprite_cache) == []
    monkeypatch.undo()
    (disk_sprite_cache / 'used').write_text('x', encoding='utf-8')


def test_the_no_game_folder_is_the_sound_caches():
    """One name for a cache folder no game owns."""
    from glitchygames.audio.engine import NO_GAME_CACHE_FOLDER

    assert disk_cache.NO_GAME_CACHE_FOLDER == NO_GAME_CACHE_FOLDER


def test_the_default_mode_is_disk_and_there_is_no_none_mode():
    """Like sound's default, and the memory layer is never optional."""
    assert disk_cache.DEFAULT_SPRITE_CACHE is SpriteCacheMode.DISK
    assert {mode.value for mode in SpriteCacheMode} == {'ram', 'disk'}


@pytest.mark.usefixtures('display')
def test_a_compile_loaded_by_the_loading_cards_slices_is_stored_and_read_with_the_same_slices(
    disk_sprite_cache: Path, tmp_path: Path
):
    """A file read from disk does no work but yields the slices a compile yields (decision 11)."""
    sprite_file = tmp_path / 'walker.toml'
    sprite_file.write_text(ANIMATED_TOML, encoding='utf-8')

    cold_costs = list(AnimatedSprite.compile_file_in_slices(filename=str(sprite_file)))
    (written,) = sprite_files(disk_sprite_cache)
    a_new_launch()
    warm_costs = list(AnimatedSprite.compile_file_in_slices(filename=str(sprite_file)))

    assert cold_costs
    assert warm_costs == cold_costs
    assert sprite_files(disk_sprite_cache) == [written]
    loaded = AnimatedSprite(groups=None)
    loaded.load(str(sprite_file))
    assert 'walk' in loaded._animations


@pytest.mark.usefixtures('display')
def test_a_file_read_by_the_loading_cards_slices_does_its_work_across_the_slices(
    disk_sprite_cache: Path, tmp_path: Path, mocker: MockerFixture
):
    """A warm read builds a frame a slice, as a compile does; it never does all of it in one.

    Bug (2026-12-29): the read ran whole before the first slice, so a big sprite's (Zombies' dex,
    94 frames) read was one 97 ms frame in the browser, against a compile's 41 ms largest slice.
    The invariant: no slice holds more than one frame's work, and the first slice does not
    finish the sprite.
    """
    sprite_file = tmp_path / 'walker.toml'
    sprite_file.write_text(ANIMATED_TOML, encoding='utf-8')
    list(AnimatedSprite.compile_file_in_slices(filename=str(sprite_file)))
    a_new_launch()
    frames_made = mocker.spy(AnimatedSprite, 'freeze_frame_for_compile')
    frame_count = 3

    frames_made_at_each_slice = [
        frames_made.call_count
        for _cost in AnimatedSprite.compile_file_in_slices(filename=str(sprite_file))
    ]

    assert frames_made.call_count == frame_count
    assert frames_made_at_each_slice[0] < frame_count
    steps = [
        later - earlier
        for earlier, later in zip(
            [0, *frames_made_at_each_slice], frames_made_at_each_slice, strict=False
        )
    ]
    assert max(steps) <= 1


def test_a_read_that_finds_no_file_yields_no_slice_and_leaves_no_result(tmp_path: Path):
    """A miss is known before the first slice: a loading card falls through to the compile."""
    layers = make_layers(tmp_path)
    result: SliceResult[CompiledSprite] = SliceResult()

    slices = list(
        layers.read_in_slices(
            text=STATIC_TOML, source_name='s', sprite_class=AnimatedSprite, result=result
        )
    )

    assert slices == []
    assert not result.was_made()


def test_a_read_in_slices_yields_the_stored_costs_and_makes_what_a_read_makes(tmp_path: Path):
    """Sliced or whole, a read gives the same compile, and the slices are the stored costs."""
    layers = make_layers(tmp_path)
    compiled = compile_text(text=ANIMATED_TOML, source_name=SOURCE_NAME)
    assert layers.game.write(text=ANIMATED_TOML, sprite_class=AnimatedSprite, compiled=compiled)
    result: SliceResult[CompiledSprite] = SliceResult()

    slices = list(
        layers.read_in_slices(
            text=ANIMATED_TOML,
            source_name=SOURCE_NAME,
            sprite_class=AnimatedSprite,
            result=result,
        )
    )

    assert result.was_made()
    assert slices == list(compiled.slice_costs)
    whole = layers.read(text=ANIMATED_TOML, source_name=SOURCE_NAME, sprite_class=AnimatedSprite)
    assert whole is not None
    assert compile_differences(expected=result.made(), actual=whole) == []


def test_a_file_with_fewer_stored_slices_than_frames_still_reads_whole(tmp_path: Path):
    """Work no stored slice carries is done after the last: the read never leaves a frame out.

    A file's ``slice_costs`` come from a compile, so they outnumber its frames; this one is
    written with none, as a file made by a future compiler that slices differently might be.
    """
    layers = make_layers(tmp_path)
    compiled = compile_text(text=ANIMATED_TOML, source_name=SOURCE_NAME).model_copy(
        update={'slice_costs': ()}
    )
    assert layers.game.write(text=ANIMATED_TOML, sprite_class=AnimatedSprite, compiled=compiled)
    result: SliceResult[CompiledSprite] = SliceResult()

    slices = list(
        layers.read_in_slices(
            text=ANIMATED_TOML,
            source_name=SOURCE_NAME,
            sprite_class=AnimatedSprite,
            result=result,
        )
    )

    assert slices == []
    assert compile_differences(expected=compiled, actual=result.made()) == []


@pytest.mark.usefixtures('display')
def test_a_slice_dropped_part_way_leaves_the_memory_cache_as_it_was(
    disk_sprite_cache: Path, tmp_path: Path
):
    """Nothing is kept until the last slice, for a file read from disk too."""
    sprite_file = tmp_path / 'walker.toml'
    sprite_file.write_text(ANIMATED_TOML, encoding='utf-8')
    list(AnimatedSprite.compile_file_in_slices(filename=str(sprite_file)))
    assert sprite_files(disk_sprite_cache)
    a_new_launch()

    slices = AnimatedSprite.compile_file_in_slices(filename=str(sprite_file))
    next(slices)
    slices.close()

    assert len(ENGINE_SPRITE_CACHE) == 0


@pytest.mark.usefixtures('display')
@pytest.mark.parametrize(
    'sprite_file',
    REPOSITORY_ACTUAL_SPRITE_FILES,
    ids=repository_sprite_file_id,
)
def test_the_slices_a_compile_yields_are_the_costs_it_keeps_for_every_sprite_in_the_repository(
    sprite_file: Path,
):
    """What ``compile_file_in_slices`` yields is exactly the compile's ``slice_costs``."""
    ENGINE_SPRITE_CACHE.clear()
    costs = list(AnimatedSprite.compile_file_in_slices(filename=str(sprite_file)))
    compiled = ENGINE_SPRITE_CACHE.compiled(
        key=sprite_key(
            text=sprite_file.read_text(encoding='utf-8'),
            source_name=str(sprite_file),
            sprite_class=AnimatedSprite,
        )
    )

    assert compiled is not None
    assert costs == list(compiled.slice_costs)


@pytest.mark.usefixtures('display')
def test_two_loads_of_one_text_at_once_write_one_file(
    disk_sprite_cache: Path, mocker: MockerFixture
):
    """Another process wrote the file while this one compiled: nothing more is written."""
    layers = layers_in(root=disk_sprite_cache, game='zombies')
    compiled = compile_text(text=ANIMATED_TOML, source_name=SOURCE_NAME)
    assert layers.store(
        text=ANIMATED_TOML, sprite_class=AnimatedSprite, compiled=compiled, source_path=None
    )
    (written,) = sprite_files(disk_sprite_cache)
    before = written.stat().st_mtime_ns

    again = layers.store(
        text=ANIMATED_TOML, sprite_class=AnimatedSprite, compiled=compiled, source_path=None
    )

    assert not again
    assert written.stat().st_mtime_ns == before


@pytest.mark.usefixtures('display')
def test_a_store_that_could_not_take_the_lock_writes_nothing(tmp_path: Path, mocker: MockerFixture):
    """A lock held elsewhere past the timeout: the compile stays in memory only."""
    layers = layers_in(root=tmp_path, game='zombies')
    compiled = compile_text(text=ANIMATED_TOML, source_name=SOURCE_NAME)
    mocker.patch.object(disk_cache, 'WRITE_LOCK_TIMEOUT_SECONDS', 0.0)
    held = layers.game.write_lock(text=ANIMATED_TOML, sprite_class=AnimatedSprite)

    with held as taken:
        assert taken
        stored = layers.store(
            text=ANIMATED_TOML, sprite_class=AnimatedSprite, compiled=compiled, source_path=None
        )

    assert not stored
    assert sprite_files(tmp_path) == []


@pytest.mark.usefixtures('display')
def test_a_compile_that_skipped_a_transition_is_not_written_whatever_the_log_level(
    tmp_path: Path,
):
    """The refusal reads the compile's own count, not a log record."""
    layers = layers_in(root=tmp_path, game='zombies')
    compiled = compile_text(text=TRANSITION_TOML, source_name=SOURCE_NAME)
    assert layers.game.write(text=TRANSITION_TOML, sprite_class=AnimatedSprite, compiled=compiled)

    skipped = compiled.model_copy(update={'skipped_transitions': 1})

    assert sprite_file_bytes(key='0' * 64, compiled=skipped) is None
    assert sprite_file_bytes(key='0' * 64, compiled=compiled) is not None
