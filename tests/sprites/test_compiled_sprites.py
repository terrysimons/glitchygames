"""Tests for the process cache of compiled sprites (glitchygames/sprites/compiled_sprites.py).

A sprite file's text compiles once per process into read-only frames that every sprite loaded
from the same text shares, as compiled sounds are shared (plans/2026-11-18-shared-sprite-frames.md).
"""

from types import MappingProxyType

import pygame
import pytest

from glitchygames.sprites.animated import AnimatedSprite, FrameAnchor
from glitchygames.sprites.compiled_sprites import (
    DEFAULT_SPRITE_CACHE_LIMIT_BYTES,
    ENGINE_SPRITE_CACHE,
    CompiledSprite,
    SharedSpriteCache,
    sprite_key,
)
from glitchygames.sprites.frame import SpriteFrame


def _compiled(*, byte_count: int, name: str = 'kept') -> CompiledSprite:
    """Return a compiled sprite of one one-frame animation, said to hold byte_count bytes.

    Returns:
        CompiledSprite: The compiled sprite.

    """
    surface = pygame.Surface((2, 2))
    return CompiledSprite(
        name=name,
        description='',
        tags=(),
        default_hitbox=None,
        frame_anchor=FrameAnchor.NONE,
        color_budget=None,
        color_palette=None,
        animations=MappingProxyType({'idle': (SpriteFrame(surface),)}),
        animation_order=('idle',),
        animation_frame_intervals=MappingProxyType({'idle': 0.5}),
        loop_flags=MappingProxyType({'idle': True}),
        animations_without_frame_index=frozenset(),
        game_tables=MappingProxyType({}),
        loaded_text='',
        transition_data=(),
        pixel_row_repairs=(),
        pixel_rows_source='kept.toml',
        color_map=MappingProxyType({}),
        color_order=(),
        is_one_sprite=True,
        drawn_surfaces=MappingProxyType({('idle', 0): surface}),
        byte_count=byte_count,
    )


def test_a_kept_sprite_is_found_by_its_key():
    """What was kept under a key is what that key finds."""
    cache = SharedSpriteCache()
    key = sprite_key(text='[sprite]', source_name='a.toml', sprite_class=AnimatedSprite)
    compiled = _compiled(byte_count=10)

    cache.keep(key=key, compiled=compiled)

    assert cache.compiled(key=key) is compiled
    assert len(cache) == 1


def test_the_same_text_from_another_source_is_another_key():
    """Its repair warnings name its source, so another source compiles anew."""
    assert sprite_key(
        text='[sprite]', source_name='a.toml', sprite_class=AnimatedSprite
    ) != sprite_key(text='[sprite]', source_name='b.toml', sprite_class=AnimatedSprite)


def test_another_class_is_another_key():
    """A subclass may change how a file loads, so it compiles its own."""

    class Subclass(AnimatedSprite):
        """Loads as its base does, but is another class."""

    assert sprite_key(text='[sprite]', source_name='a.toml', sprite_class=AnimatedSprite) != (
        sprite_key(text='[sprite]', source_name='a.toml', sprite_class=Subclass)
    )


def test_another_text_is_another_key():
    """An edited file is a new key: nothing kept goes stale."""
    assert sprite_key(
        text='[sprite]', source_name='a.toml', sprite_class=AnimatedSprite
    ) != sprite_key(text='[sprite]\n', source_name='a.toml', sprite_class=AnimatedSprite)


def test_a_second_keep_of_a_key_returns_the_first():
    """Two loads compiling one text at once keep one compile, and both get it."""
    cache = SharedSpriteCache()
    key = sprite_key(text='[sprite]', source_name='a.toml', sprite_class=AnimatedSprite)
    first = _compiled(byte_count=10, name='first')

    cache.keep(key=key, compiled=first)
    kept = cache.keep(key=key, compiled=_compiled(byte_count=10, name='second'))

    assert kept is first
    assert cache.compiled(key=key) is first


def test_past_the_limit_the_least_recently_used_go():
    """Reading an entry makes it the most recent; the oldest unread one goes first."""
    cache = SharedSpriteCache()
    cache.limit_bytes = 20
    keys = [
        sprite_key(text=f'[sprite] {index}', source_name='a.toml', sprite_class=AnimatedSprite)
        for index in range(3)
    ]
    cache.keep(key=keys[0], compiled=_compiled(byte_count=10))
    cache.keep(key=keys[1], compiled=_compiled(byte_count=10))

    cache.compiled(key=keys[0])
    cache.keep(key=keys[2], compiled=_compiled(byte_count=10))

    assert cache.compiled(key=keys[0]) is not None
    assert cache.compiled(key=keys[1]) is None
    assert cache.compiled(key=keys[2]) is not None


def test_an_entry_larger_than_the_limit_is_still_kept():
    """The entry just compiled stays, as the sound cache keeps the sound it just compiled."""
    cache = SharedSpriteCache()
    cache.limit_bytes = 5
    key = sprite_key(text='[sprite]', source_name='a.toml', sprite_class=AnimatedSprite)

    cache.keep(key=key, compiled=_compiled(byte_count=10))

    assert cache.compiled(key=key) is not None


def test_bytes_held_is_the_sum_of_its_entries():
    """The byte count is what the limit is measured against."""
    cache = SharedSpriteCache()
    cache.keep(
        key=sprite_key(text='a', source_name='a.toml', sprite_class=AnimatedSprite),
        compiled=_compiled(byte_count=7),
    )
    cache.keep(
        key=sprite_key(text='b', source_name='a.toml', sprite_class=AnimatedSprite),
        compiled=_compiled(byte_count=5),
    )

    assert cache.bytes_held == 12


def test_bytes_held_follows_every_keep_eviction_and_clear():
    """The running total is always the sum of the compiles still kept."""
    cache = SharedSpriteCache()
    cache.limit_bytes = 25
    keys = [
        sprite_key(text=f'[sprite] {index}', source_name='a.toml', sprite_class=AnimatedSprite)
        for index in range(5)
    ]

    cache.keep(key=keys[0], compiled=_compiled(byte_count=10))
    cache.keep(key=keys[1], compiled=_compiled(byte_count=10))
    assert cache.bytes_held == 20
    cache.keep(key=keys[2], compiled=_compiled(byte_count=10))  # the oldest goes
    assert cache.bytes_held == 20
    assert cache.compiled(key=keys[0]) is None
    cache.keep(key=keys[2], compiled=_compiled(byte_count=99))  # already kept: nothing added
    assert cache.bytes_held == 20
    cache.keep(key=keys[3], compiled=_compiled(byte_count=30))  # alone past the limit
    assert cache.bytes_held == 30
    assert len(cache) == 1
    cache.clear()
    assert cache.bytes_held == 0
    cache.keep(key=keys[4], compiled=_compiled(byte_count=7))
    assert cache.bytes_held == 7


def test_clear_empties_it():
    """The test harness's reset: the next load compiles."""
    cache = SharedSpriteCache()
    key = sprite_key(text='[sprite]', source_name='a.toml', sprite_class=AnimatedSprite)
    cache.keep(key=key, compiled=_compiled(byte_count=10))

    cache.clear()

    assert len(cache) == 0
    assert cache.compiled(key=key) is None
    assert cache.bytes_held == 0


def test_an_untouched_compile_is_unchanged():
    """A kept compile nothing wrote into reports no change."""
    cache = SharedSpriteCache()
    key = sprite_key(text='[sprite]', source_name='a.toml', sprite_class=AnimatedSprite)
    cache.keep(key=key, compiled=_compiled(byte_count=10))

    assert cache.changed_entries() == []


@pytest.mark.parametrize(
    'write',
    [
        lambda compiled: compiled.animations['idle'][0].read_only_image.set_at((0, 0), (9, 9, 9)),
        lambda compiled: compiled.drawn_surfaces['idle', 0].fill((9, 9, 9)),
        lambda compiled: compiled.animations['idle'][0].read_only_image.set_colorkey((9, 9, 9)),
    ],
    ids=['frame-surface-pixel', 'drawn-surface', 'colorkey'],
)
def test_a_write_into_a_kept_compile_is_reported(write):
    """The cache's promise, values never written after they are made, is checked.

    The test harness fails any test that leaves a compile changed (empty_engine_sprite_cache), so
    a path writing around a frame's copy-on-write (Bitmappy's mouse-up rebuild once wrote its
    edit straight into the shared surface) fails wherever it runs.
    """
    cache = SharedSpriteCache()
    key = sprite_key(text='[sprite]', source_name='a.toml', sprite_class=AnimatedSprite)
    compiled = cache.keep(key=key, compiled=_compiled(byte_count=10))

    write(compiled)

    assert cache.changed_entries() == [key]


def test_a_compiles_mappings_are_read_only():
    """Every sprite copies from them: a change in place would reach them all."""
    compiled = _compiled(byte_count=10)

    for mapping in (
        compiled.animations,
        compiled.animation_frame_intervals,
        compiled.loop_flags,
        compiled.game_tables,
        compiled.color_map,
        compiled.drawn_surfaces,
    ):
        with pytest.raises(TypeError):
            mapping['new'] = ()  # type: ignore[index]


@pytest.mark.parametrize('test_order', ['first', 'second'])
def test_every_test_starts_with_an_empty_engine_sprite_cache(test_order):
    """The harness empties the process cache around each test, so tests stay independent."""
    assert len(ENGINE_SPRITE_CACHE) == 0

    ENGINE_SPRITE_CACHE.keep(
        key=sprite_key(text='[sprite]', source_name='order.toml', sprite_class=AnimatedSprite),
        compiled=_compiled(byte_count=10),
    )

    assert len(ENGINE_SPRITE_CACHE) == 1, test_order


# Mirrors (SharedFrameSurfaces.mirrored_drawn_surface): made on first use and shared by every
# sprite of the compile, so the cache's write check and its byte total cover them too

MIRRORED_TEXT = (
    '[sprite]\nname = "arrow"\npixels = """\nab\nbb\n"""\n\n'
    '[colors."a"]\nred = 200\ngreen = 10\nblue = 10\n\n'
    '[colors."b"]\nred = 10\ngreen = 10\nblue = 200\n'
)


def _mirrored_arrow() -> AnimatedSprite:
    """Load the arrow through the engine's cache and mirror it, building its shared mirror.

    Returns:
        AnimatedSprite: The sprite.

    """
    sprite = AnimatedSprite(groups=None)
    sprite.load_text(text=MIRRORED_TEXT, source_name='arrow.toml')
    sprite.mirrored = True
    return sprite


def test_a_write_into_a_built_mirror_is_reported():
    """A mirror is shared like the frames: writing into it is the bug the harness catches."""
    key = sprite_key(text=MIRRORED_TEXT, source_name='arrow.toml', sprite_class=AnimatedSprite)
    sprite = _mirrored_arrow()
    assert ENGINE_SPRITE_CACHE.changed_entries() == []

    sprite.image.fill((9, 9, 9))

    changed = ENGINE_SPRITE_CACHE.changed_entries()
    # The harness would fail this test at teardown: empty the cache so only the assert decides
    ENGINE_SPRITE_CACHE.clear()
    assert changed == [key]


def test_a_built_mirror_counts_against_the_byte_limit():
    """Building a compile's mirror grows the bytes the cache holds by the mirror's pixels."""
    sprite = AnimatedSprite(groups=None)
    sprite.load_text(text=MIRRORED_TEXT, source_name='arrow.toml')
    before = ENGINE_SPRITE_CACHE.bytes_held
    width, height = sprite.image.get_size()

    sprite.mirrored = True

    assert ENGINE_SPRITE_CACHE.bytes_held == before + width * height * sprite.image.get_bytesize()


def test_built_mirrors_count_when_the_cache_evicts():
    """A compile's mirrors are part of what the limit weighs: with them, two compiles overflow."""
    first = AnimatedSprite(groups=None)
    first.load_text(text=MIRRORED_TEXT, source_name='arrow.toml')
    compile_bytes = ENGINE_SPRITE_CACHE.bytes_held
    width, height = first.image.get_size()
    mirror_bytes = width * height * first.image.get_bytesize()
    first.mirrored = True
    # Two compiles fit without the mirror and overflow with it
    ENGINE_SPRITE_CACHE.limit_bytes = 2 * compile_bytes + mirror_bytes - 1
    try:
        second = AnimatedSprite(groups=None)
        second.load_text(text=MIRRORED_TEXT + '\n', source_name='arrow.toml')

        assert len(ENGINE_SPRITE_CACHE) == 1
        # The second text is one ASCII character longer, and a compile holds its text
        assert ENGINE_SPRITE_CACHE.bytes_held == compile_bytes + 1
    finally:
        ENGINE_SPRITE_CACHE.limit_bytes = DEFAULT_SPRITE_CACHE_LIMIT_BYTES
