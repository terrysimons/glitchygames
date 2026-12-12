"""Test how a cast-light grid becomes emitters (mascot_demo.light_combine), each way of combining.

The spec (the owner, 2026-11-25; the lighting master plan's 6b, change 4):

- A grid holds ``0``-``F`` per pixel, or ``█`` for "casts nothing". A glyph maps to
  level / 15 times the brightness scale (2.0 in the forest).
- ``0`` is a light that is off: it adds nothing, but it is part of a patch's shape. ``█`` is not
  a light: it separates patches.
- ``per-pixel``: every lit pixel is its own light at its glyph's brightness, so they add.
- ``per-patch``: each 4-connected patch is one light, as bright as its highest glyph, at the
  patch's brightness-weighted center.
- ``patch-average``: each patch is one light, its mean glyph value times its pixel count, at the
  weighted center.
- Positions are in the sprite's native pixels from the frame's top-left, at pixel centers.

The grids are the forest's lamps' (the candle, the lamp's 3x3 bulb, the ember) and a few edge
cases; every expected value is worked out from the spec, not from the code.
"""

from __future__ import annotations

import pytest

from mascot_demo.light_combine import (
    BRIGHTNESS_SCALE,
    LABEL_OF_COMBINE,
    LIGHT_COMBINE_DEFAULT,
    LONGEST_COMBINE_LABEL,
    LightCombine,
    LightGridError,
    combine_label,
    emitters_of_grid,
    glyph_level,
    grid_patches,
)

# Level D (13) at the forest's scale of 2.0: 13 / 15 * 2
D_BRIGHTNESS = 13 / 15 * 2.0
# Level 4 at the same scale
FOUR_BRIGHTNESS = 4 / 15 * 2.0
CANDLE = '█D█\n███\n███\n███\n███'
LAMP = '█████\n█DDD█\n█DDD█\n█DDD█\n█████\n█████\n█████'
EMBER = '█████\n██4██\n█4D4█\n██4██\n█████'
# Two patches: one F at the top left, a pair of 6 and C at the bottom right, apart
TWO_PATCHES = 'F███\n████\n██6C'
EMPTY = ''
# A D at each end, with an off light between them (one patch) or nothing between them (two)
JOINED_BY_OFF = 'D0D'
SPLIT_BY_NOTHING = 'D█D'


# Decimal places emitter values are compared to (a sum of levels and a sum of brightnesses
# differ in the last bits)
PLACES = 9


def rounded(*triples: tuple[float, float, float]) -> tuple[tuple[float, float, float], ...]:
    """Return (x, y, brightness) triples rounded to ``PLACES`` decimals, for comparison.

    Returns:
        The triples.

    """
    return tuple(
        (round(x, PLACES), round(y, PLACES), round(brightness, PLACES))
        for x, y, brightness in triples
    )


def emitters(grid: str, combine: LightCombine) -> tuple[tuple[float, float, float], ...]:
    """Return a grid's emitters at the forest's brightness scale, as rounded triples.

    Returns:
        Each emitter's (x, y, brightness).

    """
    return rounded(
        *(
            (emitter.x, emitter.y, emitter.brightness)
            for emitter in emitters_of_grid(
                grid=grid, combine=combine, brightness_scale=BRIGHTNESS_SCALE
            )
        )
    )


def test_the_forest_scale_is_two() -> None:
    """The owner's scale for the forest: level 15 is 2.0."""
    assert pytest.approx(2.0) == BRIGHTNESS_SCALE


@pytest.mark.parametrize('combine', list(LightCombine))
def test_the_candle_is_one_light_at_d_every_way(combine: LightCombine) -> None:
    """One lit pixel is one light at its own center, at D's brightness, however it combines."""
    assert emitters(CANDLE, combine) == rounded((1.5, 0.5, D_BRIGHTNESS))


def test_per_pixel_makes_the_lamp_nine_lights_adding_to_nine_candles() -> None:
    """The 3x3 bulb at D: nine lights, one at each pixel's center, summing to 9 times D."""
    lights = emitters(LAMP, LightCombine.PER_PIXEL)

    assert lights == rounded(
        *((column + 0.5, row + 0.5, D_BRIGHTNESS) for row in (1, 2, 3) for column in (1, 2, 3))
    )
    assert sum(brightness for _, _, brightness in lights) == pytest.approx(9 * D_BRIGHTNESS)


def test_per_patch_makes_the_lamp_one_light_as_bright_as_a_candle() -> None:
    """The bulb is one patch: one light at its center (2.5, 2.5), as bright as its highest, D."""
    assert emitters(LAMP, LightCombine.PER_PATCH) == rounded(
        (2.5, 2.5, (D_BRIGHTNESS)),
    )


def test_patch_average_makes_the_lamp_one_light_as_bright_as_all_nine() -> None:
    """The mean D times 9 pixels: one light at the center, 9 times D."""
    assert emitters(LAMP, LightCombine.PATCH_AVERAGE) == rounded(
        (2.5, 2.5, (9 * D_BRIGHTNESS)),
    )


def test_per_pixel_makes_the_ember_five_lights() -> None:
    """The ember: the D core and the four 4s of its ring, each a light at its own brightness."""
    assert emitters(EMBER, LightCombine.PER_PIXEL) == rounded(
        (2.5, 1.5, (FOUR_BRIGHTNESS)),
        (1.5, 2.5, (FOUR_BRIGHTNESS)),
        (2.5, 2.5, (D_BRIGHTNESS)),
        (3.5, 2.5, (FOUR_BRIGHTNESS)),
        (2.5, 3.5, (FOUR_BRIGHTNESS)),
    )


def test_per_patch_makes_the_ember_one_light_at_its_core() -> None:
    """The ember is one patch, symmetric: its weighted center is the core, its brightness D."""
    assert emitters(EMBER, LightCombine.PER_PATCH) == rounded(
        (2.5, 2.5, (D_BRIGHTNESS)),
    )


def test_patch_average_makes_the_ember_one_light_at_its_summed_levels() -> None:
    """Mean (13 + 4 * 4) / 5 = 5.8, times 5 pixels: 29 levels, 29 / 15 * 2, at the core."""
    assert emitters(EMBER, LightCombine.PATCH_AVERAGE) == rounded(
        (2.5, 2.5, (29 / 15 * 2.0)),
    )


def test_two_separate_patches_are_two_lights_in_reading_order() -> None:
    """F alone at (0, 0), and 6 beside C at the bottom right: two patches, top one first.

    The pair's weighted center is (2.5 * 6 + 3.5 * 12) / 18 = 3.1667 across, 2.5 down.
    """
    pair_x = (2.5 * 6 + 3.5 * 12) / 18
    assert emitters(TWO_PATCHES, LightCombine.PER_PATCH) == rounded(
        (0.5, 0.5, (2.0)),
        ((pair_x), 2.5, (12 / 15 * 2.0)),
    )
    assert emitters(TWO_PATCHES, LightCombine.PATCH_AVERAGE) == rounded(
        (0.5, 0.5, (2.0)),
        ((pair_x), 2.5, (18 / 15 * 2.0)),
    )
    assert emitters(TWO_PATCHES, LightCombine.PER_PIXEL) == rounded(
        (0.5, 0.5, (2.0)),
        (2.5, 2.5, (6 / 15 * 2.0)),
        (3.5, 2.5, (12 / 15 * 2.0)),
    )


@pytest.mark.parametrize('combine', list(LightCombine))
@pytest.mark.parametrize(
    'grid', [EMPTY, '█████\n█████', '000\n0█0'], ids=['empty', 'nothing', 'off']
)
def test_a_grid_that_casts_nothing_has_no_emitters(grid: str, combine: LightCombine) -> None:
    """An empty grid, a grid of █, and a grid of lights that are all off: no emitters at all."""
    assert emitters(grid, combine) == ()


def test_an_off_light_joins_a_patch_and_nothing_splits_it() -> None:
    """``D0D`` is one patch (the 0 is a light, off); ``D█D`` is two (the █ is not a light).

    The 0 adds no brightness and no weight: the one patch's center is the middle pixel, its
    brightest glyph D, its summed levels 26.
    """
    assert emitters(JOINED_BY_OFF, LightCombine.PER_PATCH) == rounded(
        (1.5, 0.5, (D_BRIGHTNESS)),
    )
    assert emitters(JOINED_BY_OFF, LightCombine.PATCH_AVERAGE) == rounded(
        (1.5, 0.5, (2 * D_BRIGHTNESS)),
    )
    split = rounded(
        (0.5, 0.5, (D_BRIGHTNESS)),
        (2.5, 0.5, (D_BRIGHTNESS)),
    )
    assert emitters(SPLIT_BY_NOTHING, LightCombine.PER_PATCH) == split
    assert emitters(SPLIT_BY_NOTHING, LightCombine.PATCH_AVERAGE) == split


def test_per_pixel_treats_off_and_nothing_alike() -> None:
    """Per pixel, neither 0 nor █ is a light that shines: ``D0D`` and ``D█D`` give the same."""
    assert emitters(JOINED_BY_OFF, LightCombine.PER_PIXEL) == emitters(
        SPLIT_BY_NOTHING, LightCombine.PER_PIXEL
    )


def test_patches_are_four_connected() -> None:
    """Two lit pixels touching only at a corner are two patches."""
    patches = grid_patches(levels=[[13, None], [None, 13]])

    assert sorted(sorted(patch) for patch in patches) == [[(0, 0, 13)], [(1, 1, 13)]]


def test_a_patch_reaches_every_way() -> None:
    """A ring fill reaches up, down, left and right: a U shape is one patch."""
    patches = grid_patches(levels=[[1, None, 1], [1, None, 1], [1, 1, 1]])

    assert len(patches) == 1
    assert len(patches[0]) == 7


def test_the_brightness_scale_scales_every_brightness() -> None:
    """Level F at scale 1.0 is 1.0; at 3.0 it is 3.0."""
    for scale in (1.0, 3.0):
        (light,) = emitters_of_grid(
            grid='F', combine=LightCombine.PER_PATCH, brightness_scale=scale
        )
        assert light.brightness == pytest.approx(scale)


@pytest.mark.parametrize(
    ('glyph', 'level'),
    [('0', 0), ('9', 9), ('a', 10), ('D', 13), ('f', 15), ('F', 15), ('█', None)],
)
def test_glyph_levels(glyph: str, level: int | None) -> None:
    """Hexadecimal digits in either case are levels 0-15; █ casts nothing."""
    assert glyph_level(glyph=glyph) == level


@pytest.mark.parametrize('glyph', ['G', '.', ' ', 'DD', ''])
def test_a_glyph_that_is_not_a_level_is_refused(glyph: str) -> None:
    """Anything but one hexadecimal digit or █ is refused, naming the glyph."""
    with pytest.raises(LightGridError, match='0-F'):
        glyph_level(glyph=glyph)


def test_a_grid_with_rows_of_unequal_length_is_refused() -> None:
    """A grid's rows are one length."""
    with pytest.raises(LightGridError, match='one length'):
        emitters('DD\nD', LightCombine.PER_PIXEL)


def test_c_cycles_the_three_ways_in_order() -> None:
    """per-pixel, per-patch, patch-average, then per-pixel again; the default is per-patch."""
    assert [combine.next() for combine in LightCombine] == [
        LightCombine.PER_PATCH,
        LightCombine.PATCH_AVERAGE,
        LightCombine.PER_PIXEL,
    ]
    assert [combine.value for combine in LightCombine] == [
        'per-pixel',
        'per-patch',
        'patch-average',
    ]
    assert LIGHT_COMBINE_DEFAULT is LightCombine.PER_PATCH


def test_every_choice_has_a_label_no_longer_than_the_longest() -> None:
    """Each label names its choice; the line is sized by one of them (the scene tests the fit)."""
    for combine in LightCombine:
        label = combine_label(combine=combine)
        assert label == LABEL_OF_COMBINE[combine]
        assert combine.value.replace('-', ' ') in label
    assert LONGEST_COMBINE_LABEL in LABEL_OF_COMBINE.values()
