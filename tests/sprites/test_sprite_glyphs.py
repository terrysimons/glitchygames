"""Tests for the sprite glyph list: its rules, its order, its limits and what a save does with it.

The rules are written out here again, not imported from ``scripts/build_sprite_glyphs.py`` (the
engine's tests never reach ``scripts/``): the script derives the frozen runs, these tests prove
the list the engine builds from them meets every rule on whatever Python runs them.
"""

import hashlib
import os
import subprocess  # ruff: ignore[suspicious-subprocess-import] - a fresh interpreter proves the import cost
import sys
import unicodedata
from itertools import pairwise

import pygame
import pytest

from glitchygames.display_mode import set_display_mode
from glitchygames.sprites import (
    CORE_GLYPH_COUNT,
    CORE_SPRITE_GLYPHS,
    SPRITE_GLYPHS,
    AnimatedSprite,
    SpriteFrame,
    SpriteGlyphLimitError,
    glyph_ranges,
    glyphs,
    glyphs_for_color_count,
)
from glitchygames.sprites import constants as sprite_constants
from glitchygames.sprites.animated import TRANSPARENCY_KEY_GLYPH
from glitchygames.sprites.glyphs import glyph_tier_counts, sprite_glyphs
from glitchygames.sprites.sprite_text import sprite_from_text, sprite_to_text, surface_rgba_pixels

# Today's 64 glyphs, as every sprite file written so far uses them: a change here rewrites files
TODAYS_GLYPHS = '.aAbBcCdDeEfFgGhHiIjJkKlLmMnNoOpPqQrRsStTuUvVwWxXyYzZ0123456789@'

# The list's first 39,655 glyphs, hashed: the list only ever grows at its end, so this must hold
# on every Python and after every append
PINNED_PREFIX_LENGTH = 39655
PINNED_PREFIX_SHA256 = 'b54bacd0d9bfa416dd525184a54935a7b701de00e47f1c87b8c7d54015be4807'

# A full High Color sprite (15 bits per pixel) has this many colors to name
HIGH_COLOR_COLORS = 32768

# Bidirectional classes that would reorder a row of glyphs
REORDERING_BIDI_CLASSES = {
    'R',
    'AL',
    'AN',
    'RLE',
    'RLO',
    'RLI',
    'LRE',
    'LRO',
    'LRI',
    'PDF',
    'PDI',
    'FSI',
}

# Latin lookalikes in Greek and Cyrillic that must never be a glyph (a spot check of the exclusion
# list: Cyrillic a o p c x y, Greek capitals A B O, omicron)
SPOT_CHECKED_LOOKALIKES = ''.join(
    chr(code_point)
    for code_point in (
        0x0430,
        0x043E,
        0x0440,
        0x0441,
        0x0445,
        0x0443,
        0x0391,
        0x0392,
        0x039F,
        0x03BF,
    )
)

SINGLE_CELL_TIERS = (
    glyphs.ascii_punctuation_glyphs,
    glyphs.accented_latin_glyphs,
    glyphs.greek_and_cyrillic_glyphs,
    glyphs.other_single_cell_glyphs,
)


@pytest.fixture(autouse=True)
def display():
    """Give AnimatedSprite a real display for saving and loading."""
    pygame.init()
    if pygame.display.get_surface() is None:
        set_display_mode(size=(96, 64))


def test_the_first_64_glyphs_are_todays_core_glyphs_unchanged():
    """Every existing writer's output stays byte-identical: the core 64 are the old list."""
    assert TODAYS_GLYPHS == CORE_SPRITE_GLYPHS
    assert SPRITE_GLYPHS[:CORE_GLYPH_COUNT] == TODAYS_GLYPHS
    assert CORE_GLYPH_COUNT == len(TODAYS_GLYPHS) == 64


def test_the_list_only_grows_at_its_end():
    """A reordered or removed glyph changes the hash of the pinned prefix; an append does not."""
    prefix = SPRITE_GLYPHS[:PINNED_PREFIX_LENGTH]
    assert len(prefix) == PINNED_PREFIX_LENGTH
    assert hashlib.sha256(prefix.encode()).hexdigest() == PINNED_PREFIX_SHA256


def test_every_glyph_is_distinct_and_the_list_fits_a_full_high_color_sprite():
    """No glyph repeats, there are more than 32,768, and the transparency key is not among them."""
    assert len(set(SPRITE_GLYPHS)) == len(SPRITE_GLYPHS)
    assert len(SPRITE_GLYPHS) > HIGH_COLOR_COLORS
    assert TRANSPARENCY_KEY_GLYPH not in SPRITE_GLYPHS


def test_the_tiers_are_in_order_and_ascii_has_91_glyphs():
    """The core, then each tier's chunk, stitched in order; ASCII holds 91 (the 27 added marks)."""
    counts = glyph_tier_counts()
    assert list(counts) == [
        'core',
        'ascii punctuation',
        'accented latin',
        'greek and cyrillic',
        'other single cell',
        'double width',
    ]
    assert sum(counts.values()) == len(SPRITE_GLYPHS)
    assert counts['ascii punctuation'] == 27
    assert sum(1 for glyph in SPRITE_GLYPHS if ord(glyph) < 128) == 91
    stitched = CORE_SPRITE_GLYPHS + ''.join(tier() for tier in SINGLE_CELL_TIERS)
    assert SPRITE_GLYPHS.startswith(stitched)
    assert stitched + glyphs.double_width_glyphs() == SPRITE_GLYPHS


def test_ascii_punctuation_excludes_only_the_quote_backslash_and_apostrophe():
    """All 27 other ASCII marks are in; the three a TOML string cannot hold plainly are out."""
    marks = {chr(code_point) for code_point in range(0x21, 0x7F) if not chr(code_point).isalnum()}
    assert marks - set(SPRITE_GLYPHS) == set('"\\\'')


def broken_rules(*, glyph):
    """Return the names of the rules a glyph breaks.

    Returns:
        The broken rules' names; empty for a good glyph.

    """
    checks = {
        'one character': len(glyph) == 1,
        'printable': glyph.isprintable(),
        'not whitespace': not glyph.isspace(),
        'not a mark, control, format or separator': unicodedata.category(glyph)[0] not in 'MCZ',
        'not combining': unicodedata.combining(glyph) == 0,
        'unchanged by NFKC': unicodedata.normalize('NFKC', glyph) == glyph,
        'reads left to right': unicodedata.bidirectional(glyph) not in REORDERING_BIDI_CLASSES,
        'not an unsafe ASCII mark': glyph not in '"\\\'',
    }
    return [rule for rule, holds in checks.items() if not holds]


def test_every_glyph_meets_every_rule():
    """Printable, one character, not whitespace, control, format or combining, NFKC-stable.

    Also reads left to right (never reorders a row), and is not one of the three unsafe marks.
    """
    violations = {hex(ord(glyph[0])): broken_rules(glyph=glyph) for glyph in SPRITE_GLYPHS}
    assert {code_point: rules for code_point, rules in violations.items() if rules} == {}


def test_the_rule_check_can_fail():
    """A combining mark, a compatibility ideograph, a space and a quote each break a rule."""
    assert broken_rules(glyph='\u0301')
    assert broken_rules(glyph='\uf900')
    assert broken_rules(glyph=' ')
    assert broken_rules(glyph='"')
    assert not broken_rules(glyph='\u00e9')


def test_every_glyph_has_its_tiers_width():
    """Tiers 1 to 4 are one cell wide (ambiguous width allowed); tier 5 is two cells wide."""
    for tier in SINGLE_CELL_TIERS:
        for glyph in tier():
            assert unicodedata.east_asian_width(glyph) in {'Na', 'N', 'A'}, hex(ord(glyph))
    for glyph in glyphs.double_width_glyphs():
        assert unicodedata.east_asian_width(glyph) == 'W', hex(ord(glyph))


def test_the_double_width_tier_holds_ideographs_and_hangul_but_no_compatibility_ideographs():
    """CJK ideographs and Hangul syllables are in; the compatibility block NFKC changes is not."""
    wide = glyphs.double_width_glyphs()
    assert '一' in wide
    assert '가' in wide
    assert not set(wide) & {chr(code_point) for code_point in range(0xF900, 0xFB00)}


def test_no_greek_or_cyrillic_lookalike_of_an_earlier_glyph_is_a_glyph():
    """The tier 3 exclusions hold: Cyrillic and Greek twins of Latin letters are left out."""
    assert not set(SPOT_CHECKED_LOOKALIKES) & set(SPRITE_GLYPHS)
    # ...while letters that read apart stay in
    assert {'ж', 'Ж', 'Δ', 'Σ', 'ß', 'ø', 'é'} <= set(SPRITE_GLYPHS)


def test_the_accented_latin_tier_is_grouped_by_base_letter():
    """The first accented letters are the a's: the lowercase ones, then the capitals."""
    accented = glyphs.accented_latin_glyphs()
    assert accented.startswith('àáâãäå')
    assert accented.index('à') < accented.index('À') < accented.index('ç')


def test_the_runs_are_well_formed_and_never_overlap():
    """Each run is (first, last) with first <= last, and no code point is in two tiers."""
    seen: set[int] = set()
    for name in dir(glyph_ranges):
        if not name.endswith('_RUNS'):
            continue
        for first, last in getattr(glyph_ranges, name):
            assert first <= last
            code_points = set(range(first, last + 1))
            assert not seen & code_points
            seen |= code_points
    assert len(seen) == len(SPRITE_GLYPHS) - CORE_GLYPH_COUNT


def test_the_generators_never_ask_the_unicode_database(mocker):
    """Building the list is arithmetic over the frozen runs: no Unicode database is asked."""
    for name in ('category', 'name', 'east_asian_width', 'normalize', 'combining', 'bidirectional'):
        mocker.patch.object(unicodedata, name, side_effect=AssertionError(name))
    expected = sprite_glyphs()
    sprite_glyphs.cache_clear()
    try:
        assert sprite_glyphs() == expected
    finally:
        sprite_glyphs.cache_clear()
        mocker.stopall()
        assert sprite_glyphs() == expected


def test_importing_the_sprites_package_builds_no_glyph_list():
    """Nothing is built at import: a fresh interpreter holds an empty cache until first use."""
    program = (
        'import glitchygames.sprites as sprites\n'
        'from glitchygames.sprites.glyphs import sprite_glyphs\n'
        'assert sprite_glyphs.cache_info().currsize == 0, "built at import"\n'
        'assert len(sprites.SPRITE_GLYPHS) > 32768\n'
        'assert sprite_glyphs.cache_info().currsize == 1\n'
    )
    completed = subprocess.run(  # ruff: ignore[subprocess-without-shell-equals-true] - a fixed program under the test's own interpreter
        [sys.executable, '-c', program],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
        # Headless drivers, as tests/audio/test_sound_spec.py does: on the real display the child
        # would bring up SDL there, and under xdist that broke the other workers' native-driver
        # tests (joystick hot-plug, supervisor posts, 34 failures, every one passing alone)
        env={**os.environ, 'SDL_AUDIODRIVER': 'dummy', 'SDL_VIDEODRIVER': 'dummy'},
    )
    assert completed.returncode == 0, completed.stderr


def test_the_constant_is_importable_from_the_package_and_from_constants():
    """``SPRITE_GLYPHS`` is one list however it is reached; an unknown name is an error."""
    assert sprite_glyphs() == sprite_constants.SPRITE_GLYPHS
    assert sprite_glyphs() == SPRITE_GLYPHS
    with pytest.raises(AttributeError, match='no attribute'):
        _ = sprite_constants.NOT_A_CONSTANT
    import glitchygames.sprites as sprites_package

    with pytest.raises(AttributeError, match='no attribute'):
        _ = sprites_package.NOT_A_CONSTANT


def test_glyphs_for_color_count_returns_the_first_glyphs_in_order():
    """N colors get the first N glyphs; 65 colors get 65 distinct ones, the first 64 the core."""
    assert not glyphs_for_color_count(0)
    assert glyphs_for_color_count(3) == '.aA'
    sixty_five = glyphs_for_color_count(65)
    assert len(set(sixty_five)) == 65
    assert sixty_five[:64] == CORE_SPRITE_GLYPHS
    assert glyphs_for_color_count(len(SPRITE_GLYPHS)) == SPRITE_GLYPHS


def test_a_count_past_the_glyph_list_raises_naming_both_limits():
    """Past the list the error says how many were asked for and what the list holds."""
    with pytest.raises(SpriteGlyphLimitError) as caught:
        glyphs_for_color_count(len(SPRITE_GLYPHS) + 1)
    message = str(caught.value)
    assert str(len(SPRITE_GLYPHS) + 1) in message
    assert f'holds {len(SPRITE_GLYPHS)}' in message
    assert 'no profile budget applies' in message
    assert caught.value.profile_limit is None


def test_a_count_past_the_profile_budget_raises_naming_both_limits():
    """A profile clamps below the list: 257 colors under a 256-color profile is refused."""
    assert (
        glyphs_for_color_count(256, profile_name='16-bit+', profile_limit=256)
        == SPRITE_GLYPHS[:256]
    )
    with pytest.raises(SpriteGlyphLimitError) as caught:
        glyphs_for_color_count(257, profile_name='16-bit+', profile_limit=256)
    message = str(caught.value)
    assert "profile '16-bit+' allows 256" in message
    assert f'holds {len(SPRITE_GLYPHS)}' in message
    assert isinstance(caught.value, ValueError)


def test_a_negative_count_is_refused():
    """A count below zero is a caller's mistake, named as such."""
    with pytest.raises(ValueError, match='must not be negative'):
        glyphs_for_color_count(-1)


def distinct_color_row_sprite(*, color_count):
    """Build a sprite whose one frame is a row of ``color_count`` distinct opaque colors.

    Returns:
        The sprite and its colors in pixel order.

    """
    colors = [
        (index % 250, (index // 250) % 250, index // 62500 + 1 if index else 0)
        for index in range(color_count)
    ]
    # Never the transparency key (255, 0, 255): the first 250 values of each channel stay below it
    assert len(set(colors)) == color_count
    sprite = AnimatedSprite()
    sprite.name = 'many_colors'
    frame = SpriteFrame(pygame.Surface((color_count, 1)))
    frame.set_pixel_data(list(colors))
    sprite.add_animation('only', [frame])
    return sprite, colors


@pytest.mark.parametrize('color_count', [65, 200, 1500])
def test_a_sprite_with_many_colors_saves_and_loads_to_the_same_pixels(color_count):
    """The round trip for 65, 200 and 1,500 colors (past 1,000 it uses double-width glyphs).

    Writing keys such as ``#``, ``[``, ``=``, ``é`` and a CJK ideograph into ``[colors]`` and
    reading them back is proved by this: the sprite must come back pixel for pixel.
    """
    sprite, _colors = distinct_color_row_sprite(color_count=color_count)
    original_pixels = surface_rgba_pixels(surface=sprite.animations['only'][0].image)

    text = sprite_to_text(sprite=sprite)
    reloaded = sprite_from_text(text=text, source_name='many_colors')

    (reloaded_frame,) = next(iter(reloaded.animations.values()))
    assert surface_rgba_pixels(surface=reloaded_frame.image) == original_pixels
    if color_count > 1000:
        # The pixel row uses a double-width glyph, so the long list really was reached
        assert any(unicodedata.east_asian_width(glyph) == 'W' for glyph in text)
    if color_count > 200:
        assert any(glyph in text for glyph in '[]=#é')


def test_a_save_gives_a_new_sprites_most_used_colors_the_earliest_glyphs():
    """In a brand-new sprite the busiest color gets the first glyph, then the next busiest."""
    sprite = AnimatedSprite()
    sprite.name = 'busy'
    frame = SpriteFrame(pygame.Surface((6, 1)))
    rare, common, middling = (10, 0, 0), (20, 0, 0), (30, 0, 0)
    frame.set_pixel_data([rare, common, common, common, middling, middling])
    sprite.add_animation('only', [frame])

    color_map = sprite._build_toml_color_map(kept_rows={})

    assert color_map[common] == SPRITE_GLYPHS[0]
    assert color_map[middling] == SPRITE_GLYPHS[1]
    assert color_map[rare] == SPRITE_GLYPHS[2]


def test_a_resave_keeps_every_colors_glyph_and_a_new_color_takes_the_first_unused_glyph():
    """Loaded colors keep their glyphs through a re-save; the new color gets the first free one."""
    text = (
        '[sprite]\nname = "keep"\npixels = """\n.#\n"""\n\n'
        '[colors."#"]\nred = 10\ngreen = 0\nblue = 0\n\n'
        '[colors."."]\nred = 20\ngreen = 0\nblue = 0\n'
    )
    sprite = sprite_from_text(text=text, source_name='keep')
    (frame,) = (
        sprite.animations['keep']
        if 'keep' in sprite.animations
        else next(iter(sprite.animations.values()))
    )
    frame.set_pixel_data([(10, 0, 0), (20, 0, 0)])
    frame.image = pygame.Surface((3, 1))
    frame.set_pixel_data([(10, 0, 0), (20, 0, 0), (30, 0, 0)])

    resaved = sprite_to_text(sprite=sprite)
    reloaded = sprite_from_text(text=resaved, source_name='kept')

    assert '[colors."#"]\nred = 10' in resaved
    assert '[colors."."]\nred = 20' in resaved
    # The new color takes the first glyph the palette does not use: not the dot, so the "a"
    assert '[colors."a"]\nred = 30' in resaved
    (reloaded_frame,) = next(iter(reloaded.animations.values()))
    assert surface_rgba_pixels(surface=reloaded_frame.image)[:3] == [
        (10, 0, 0, 255),
        (20, 0, 0, 255),
        (30, 0, 0, 255),
    ]


def test_pairs_of_neighboring_glyphs_differ():
    """A sanity check on the stitching: no tier's last glyph repeats the next tier's first."""
    assert all(left != right for left, right in pairwise(SPRITE_GLYPHS))
