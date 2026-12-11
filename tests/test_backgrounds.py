"""The built-in scene backgrounds (glitchygames/backgrounds.py), drawn on real surfaces."""

from __future__ import annotations

import hashlib
import sys
from fractions import Fraction
from pathlib import Path

import pygame
import pytest

from glitchygames import backgrounds as backgrounds_module
from glitchygames.backgrounds import (
    BAR_BLUE,
    BAR_GREY,
    BAR_MAGENTA,
    BOTTOM_BLOCKS,
    DEFAULT_BACKGROUND_PATTERN,
    OSD_GREEN,
    REVERSED_BARS,
    SETUP_BLACK,
    TOP_BARS,
    VCR_BLUE,
    BackgroundPattern,
    active_default_background_pattern,
    background_pattern_surface,
    clear_background_pattern_cache,
    draw_channel_three,
    paint_default_background,
    set_active_default_background_pattern,
)
from glitchygames.checks import required
from glitchygames.engine_context import EngineContext
from glitchygames.fonts import resolver as resolver_module
from glitchygames.fonts.catalog import engine_catalog
from glitchygames.fonts.font_manager import BUNDLED_FONT_DIRECTORY
from glitchygames.opacity import make_opaque
from glitchygames.scenes import Scene
from tests.display_canvas import CANVAS_PATTERN
from tests.fonts.test_font_manager import engine_catalog_with_corrupt_file, run_engine_of

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PATTERN_SIZE = (800, 600)
ODD_SIZES = [(1, 1), (7, 3), (13, 29), (641, 479)]


def rgb_at(surface: pygame.Surface, *, x: int, y: int) -> tuple[int, int, int]:
    """Return a pixel's red, green and blue.

    Args:
        surface: The surface read.
        x: The column.
        y: The row.

    Returns:
        The pixel's RGB.

    """
    color = surface.get_at((x, y))
    return (color.r, color.g, color.b)


def column_in_the_middle_of(*, left: Fraction, right: Fraction, width: int) -> int:
    """Return the pixel column halfway between two fractions of a width.

    Returns:
        The column.

    """
    return int(width * (left + right) / 2)


class TestTestPattern:
    """The SMPTE-style colour bars, strip by strip."""

    def test_the_top_two_thirds_hold_the_seven_bars(self):
        """Each of the seven 75% bars, grey to blue, fills its seventh of the width."""
        surface = background_pattern_surface(
            pattern=BackgroundPattern.TEST_PATTERN, size=PATTERN_SIZE
        )
        width, height = PATTERN_SIZE
        row = height // 3
        for index, color in enumerate(TOP_BARS):
            column = column_in_the_middle_of(
                left=Fraction(index, 7), right=Fraction(index + 1, 7), width=width
            )
            assert rgb_at(surface, x=column, y=row) == color

    def test_the_thin_strip_holds_the_reversed_bars(self):
        """Below the bars: blue, black, magenta, black, cyan, black, grey."""
        surface = background_pattern_surface(
            pattern=BackgroundPattern.TEST_PATTERN, size=PATTERN_SIZE
        )
        width, height = PATTERN_SIZE
        row = int(height * Fraction(17, 24))  # halfway between 2/3 and 3/4
        for index, color in enumerate(REVERSED_BARS):
            column = column_in_the_middle_of(
                left=Fraction(index, 7), right=Fraction(index + 1, 7), width=width
            )
            assert rgb_at(surface, x=column, y=row) == color
        assert REVERSED_BARS[0] == BAR_BLUE
        assert REVERSED_BARS[2] == BAR_MAGENTA
        assert REVERSED_BARS[-1] == BAR_GREY

    def test_the_bottom_row_holds_i_white_q_black_and_the_pluge(self):
        """-I, white, +Q, black, the three PLUGE steps and black, left to right."""
        surface = background_pattern_surface(
            pattern=BackgroundPattern.TEST_PATTERN, size=PATTERN_SIZE
        )
        width, height = PATTERN_SIZE
        row = height - 1
        left = Fraction(0)
        for right, color in BOTTOM_BLOCKS:
            column = column_in_the_middle_of(left=left, right=right, width=width)
            assert rgb_at(surface, x=column, y=row) == color
            left = right
        assert BOTTOM_BLOCKS[-1] == (Fraction(1), SETUP_BLACK)

    @pytest.mark.parametrize('size', [size for size in ODD_SIZES if size[0] >= len(TOP_BARS)])
    def test_any_size_is_covered_edge_to_edge(self, size):
        """At any size the bars meet the edges: the corners are the first and last blocks."""
        surface = background_pattern_surface(pattern=BackgroundPattern.TEST_PATTERN, size=size)
        width, height = size

        assert surface.get_size() == size
        assert rgb_at(surface, x=0, y=0) == TOP_BARS[0]
        assert rgb_at(surface, x=width - 1, y=height - 1) == SETUP_BLACK

    def test_a_single_pixel_shows_the_bar_at_its_centre(self):
        """Narrower than seven bars, a pixel shows the bar its centre falls in (green, at 1x1)."""
        surface = background_pattern_surface(pattern=BackgroundPattern.TEST_PATTERN, size=(1, 1))

        assert rgb_at(surface, x=0, y=0) == TOP_BARS[3]


class TestChannelThree:
    """The channel 3 blue screen with its green digit."""

    def test_blue_with_a_green_digit_in_the_upper_right(self):
        """The corners are blue; green pixels are only in the upper-right quarter."""
        surface = background_pattern_surface(
            pattern=BackgroundPattern.CHANNEL_THREE, size=PATTERN_SIZE
        )
        width, height = PATTERN_SIZE
        green_mask = pygame.mask.from_threshold(surface, (*OSD_GREEN, 255), (1, 1, 1, 255))
        upper_right = pygame.mask.Mask((width, height))
        upper_right.draw(pygame.mask.Mask((width // 2, height // 2), fill=True), (width // 2, 0))

        assert rgb_at(surface, x=0, y=0) == VCR_BLUE
        assert rgb_at(surface, x=0, y=height - 1) == VCR_BLUE
        assert green_mask.count() > 0
        assert green_mask.overlap_area(upper_right, (0, 0)) == green_mask.count()

    @pytest.mark.parametrize('size', ODD_SIZES)
    def test_any_size_draws(self, size):
        """Tiny and odd sizes draw without error, blue in the bottom-left corner."""
        surface = background_pattern_surface(pattern=BackgroundPattern.CHANNEL_THREE, size=size)

        assert surface.get_size() == size
        assert rgb_at(surface, x=0, y=size[1] - 1) == VCR_BLUE

    @pytest.mark.expected_log('ERROR', 'game.fonts', "Engine font 'verabd'", count=1)
    def test_the_digits_font_file_is_hash_checked(self, tmp_path, mocker):
        """The digit's Vera Bold comes through the font resolver: a corrupt file is refused."""
        catalog = engine_catalog_with_corrupt_file(
            folder=tmp_path, corrupt_file='bitstream_vera/VeraBd.ttf'
        )
        mocker.patch.object(resolver_module, 'engine_catalog', return_value=catalog)
        surface = pygame.Surface(PATTERN_SIZE)

        with EngineContext(name='corrupt-vera-bold').active():
            draw_channel_three(surface=surface)

        green_mask = pygame.mask.from_threshold(surface, (*OSD_GREEN, 255), (1, 1, 1, 255))
        assert green_mask.count() > 0


OVERRIDING_GAME_PACKAGE = 'standin_channel_three_game'


def write_game_overriding_vera_bold(*, folder):
    """Write a stand-in game whose own catalog names ``verabd`` as the regular Vera file.

    Returns:
        type[Scene]: The game's scene class (module ``<package>.game``).
    """
    engine_vera = engine_catalog().entry(font_id='vera')
    assert engine_vera is not None
    (vera_file,) = engine_vera.files
    package_folder = folder / OVERRIDING_GAME_PACKAGE
    (package_folder / 'fonts').mkdir(parents=True)
    (package_folder / '__init__.py').write_text('', encoding='utf-8')
    (package_folder / 'fonts' / 'catalog.toml').write_text(
        f"""[[font]]
id = "verabd"
family = "Stand-in Game Sans"
designer = "Stand-in Designer"
description = "A stand-in face for the tests."
weight = 700
italic = false
kinds = ["readable"]
scripts = ["Latn"]

[font.license]
spdx = "Bitstream-Vera"
text = "COPYRIGHT.TXT"

[[font.files]]
format = "ttf"
sha256 = "{vera_file.sha256}"
bytes = {vera_file.bytes}

[[font.files.sources]]
kind = "bundled"
path = "Vera.ttf"
""",
        encoding='utf-8',
    )
    for file_name in ('Vera.ttf', 'COPYRIGHT.TXT'):
        (package_folder / 'fonts' / file_name).write_bytes(
            (BUNDLED_FONT_DIRECTORY / file_name).read_bytes()
        )
    return type('OverridingGameScene', (Scene,), {'__module__': f'{OVERRIDING_GAME_PACKAGE}.game'})


class TestChannelThreePerGame:
    """A game's font override wins in its own channel 3 and never reaches another game's."""

    def test_a_games_override_wins_for_it_and_never_reaches_another_game(
        self, tmp_path, monkeypatch
    ):
        clear_background_pattern_cache()
        game_class = write_game_overriding_vera_bold(folder=tmp_path)
        try:
            with monkeypatch.context() as scoped_patch:
                scoped_patch.syspath_prepend(str(tmp_path))
                with EngineContext(name='overriding-game').active():
                    run_engine_of(game=game_class)
                    in_the_game = background_pattern_surface(
                        pattern=BackgroundPattern.CHANNEL_THREE, size=PATTERN_SIZE
                    )
                    game_pixels = hashlib.sha256(
                        pygame.image.tobytes(in_the_game, 'RGB')
                    ).hexdigest()
        finally:
            sys.modules.pop(OVERRIDING_GAME_PACKAGE, None)
        with EngineContext(name='another-game').active():
            elsewhere = background_pattern_surface(
                pattern=BackgroundPattern.CHANNEL_THREE, size=PATTERN_SIZE
            )
            other_pixels = hashlib.sha256(pygame.image.tobytes(elsewhere, 'RGB')).hexdigest()
        clear_background_pattern_cache()
        engine_only = pygame.Surface(PATTERN_SIZE)
        draw_channel_three(surface=engine_only)
        make_opaque(surface=engine_only)

        # The game's copy wins in its own channel 3; the other game keeps the engine's digit
        assert game_pixels != other_pixels
        assert other_pixels == hashlib.sha256(pygame.image.tobytes(engine_only, 'RGB')).hexdigest()


class TestCacheAndDefault:
    """The per-size cache, the process-wide default, and painting a new display."""

    def test_a_pattern_is_drawn_once_per_size(self):
        """The same pattern at the same size is the same cached surface."""
        first = background_pattern_surface(pattern=BackgroundPattern.TEST_PATTERN, size=(32, 24))
        again = background_pattern_surface(pattern=BackgroundPattern.TEST_PATTERN, size=(32, 24))
        other = background_pattern_surface(pattern=BackgroundPattern.TEST_PATTERN, size=(33, 24))

        assert first is again
        assert other is not first

    def test_the_default_is_the_test_pattern_and_can_be_changed(self):
        """The engine default is the test pattern; set_active_default... changes it."""
        assert DEFAULT_BACKGROUND_PATTERN is BackgroundPattern.TEST_PATTERN

        set_active_default_background_pattern(pattern=BackgroundPattern.CHANNEL_THREE)

        assert active_default_background_pattern() is BackgroundPattern.CHANNEL_THREE

    def test_paint_default_background_covers_the_surface_with_the_default(self):
        """paint_default_background copies the active default pattern at the surface's size."""
        set_active_default_background_pattern(pattern=BackgroundPattern.CHANNEL_THREE)
        surface = pygame.Surface((40, 30))

        paint_default_background(surface=surface)

        expected = background_pattern_surface(
            pattern=BackgroundPattern.CHANNEL_THREE, size=(40, 30)
        )
        assert pygame.image.tobytes(surface, 'RGB') == pygame.image.tobytes(expected, 'RGB')

    def test_the_choices_are_the_option_values(self):
        """The patterns' values are the --default-background choices."""
        assert [pattern.value for pattern in BackgroundPattern] == ['test-pattern', 'channel-3']

    @pytest.mark.parametrize('test_order', ['first', 'second'])
    def test_every_test_starts_with_no_pattern_an_earlier_test_drew(self, test_order):
        """The harness empties the pattern cache after each test: no earlier test's pattern stays.

        Each cached pattern is a whole surface at its size, and a run's tests use many display
        sizes: kept for the whole run, the cache's surfaces held 25 MiB on #346's Linux CI share
        (2026-12-10), memory the job's guard counts. What a test may start with is the canvas
        at the display's size, which the harness shows as each test is set up.
        """
        # The pattern cache (backgrounds._drawn_pattern_surface), which the harness empties
        pattern_cache = backgrounds_module._drawn_pattern_surface
        display_surface = required(pygame.display.get_surface(), what='the test display')
        entries_at_start = pattern_cache.cache_info().currsize
        hits_before = pattern_cache.cache_info().hits

        background_pattern_surface(pattern=CANVAS_PATTERN, size=display_surface.get_size())

        # At most one entry, and it is the canvas at this size (asking for it was a hit)
        assert entries_at_start <= 1, test_order
        assert pattern_cache.cache_info().currsize == 1, test_order
        assert pattern_cache.cache_info().hits == hits_before + entries_at_start, test_order

        # A pattern no harness step draws, left cached for the next test
        background_pattern_surface(pattern=BackgroundPattern.TEST_PATTERN, size=(123, 45))
        assert pattern_cache.cache_info().currsize == 2, test_order


# Inner tests, run in this order through the harness: what each test leaves in the pattern cache
# decides what the next starts with. The harness's canvas is the canvas pattern at the test
# display's size, shown at every setup
INNER_PATTERN_CACHE_TESTS = """
from glitchygames import backgrounds
from glitchygames.backgrounds import (
    BackgroundPattern,
    background_pattern_surface,
    clear_background_pattern_cache,
)
from tests.display_canvas import CANVAS_PATTERN, TEST_DISPLAY_SIZE

PATTERN_CACHE = backgrounds._drawn_pattern_surface
# The canvas surface test 1 saw: the cache's own object, so a redraw is a different one
canvas_seen_by_the_test_drawing_nothing = []


def holds_at_most_the_canvas():
    entries = PATTERN_CACHE.cache_info().currsize
    hits = PATTERN_CACHE.cache_info().hits
    canvas()
    return entries == 0 or (entries == 1 and PATTERN_CACHE.cache_info().hits == hits + 1)


def canvas():
    return background_pattern_surface(pattern=CANVAS_PATTERN, size=TEST_DISPLAY_SIZE)


def test_1_draws_nothing():
    canvas_seen_by_the_test_drawing_nothing.append(canvas())


def test_2_starts_with_the_canvas_still_cached():
    # Its setup showed the canvas from the cache: the same surface, not drawn again
    assert PATTERN_CACHE.cache_info().currsize == 1
    assert canvas() is canvas_seen_by_the_test_drawing_nothing[0]


def test_3_draws_another_pattern_beside_the_canvas():
    background_pattern_surface(pattern=BackgroundPattern.TEST_PATTERN, size=(123, 45))


def test_4_starts_with_at_most_the_canvas():
    assert holds_at_most_the_canvas()


def test_5_leaves_only_another_pattern():
    clear_background_pattern_cache()
    background_pattern_surface(pattern=BackgroundPattern.TEST_PATTERN, size=(123, 45))


def test_6_starts_with_at_most_the_canvas():
    assert holds_at_most_the_canvas()
"""
INNER_RUN_TIMEOUT_SECONDS = 120.0


def test_the_harness_keeps_only_its_canvas_in_the_pattern_cache(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A test that drew nothing leaves the canvas cached; any other pattern goes after its test.

    The canvas stays so the next setup does not draw it again (the channel 3 canvas costs about
    34 ms); every other pattern goes, so a run that cycles through display sizes does not keep
    their surfaces (25 MiB on #346's Linux CI share, 2026-12-10).
    """
    monkeypatch.setenv('PYTHONPATH', str(PROJECT_ROOT))
    monkeypatch.setenv('SDL_VIDEODRIVER', 'dummy')
    monkeypatch.setenv('SDL_AUDIODRIVER', 'dummy')
    monkeypatch.delenv('GLITCHYGAMES_TEST_CANVAS', raising=False)
    tests_file = pytester.makepyfile(test_pattern_cache=INNER_PATTERN_CACHE_TESTS)

    # As tests/test_harness_every_item_starts_on_the_canvas.py runs its sequence: the project's
    # settings without its addopts, the harness as a plugin, in this order, in one process
    result = pytester.runpytest_subprocess(
        '-c',
        str(PROJECT_ROOT / 'pyproject.toml'),
        '--rootdir',
        str(pytester.path),
        '--confcutdir',
        str(pytester.path),
        '-p',
        'tests.harness',
        '-p',
        'no:cacheprovider',
        '-p',
        'no:xdist',
        '-p',
        'no:randomly',
        '-o',
        'addopts=',
        str(tests_file),
        timeout=INNER_RUN_TIMEOUT_SECONDS,
    )

    result.assert_outcomes(passed=6)


class TestEngineContextIsolation:
    """The default background is per engine context (BUGS.md #228 item 8: grouped like the rest)."""

    def test_each_engine_context_has_its_own_default_background(self):
        """One context's --default-background never changes another's scenes (audit C2)."""
        second = EngineContext(name='second')
        set_active_default_background_pattern(pattern=BackgroundPattern.CHANNEL_THREE)

        with second.active():
            assert active_default_background_pattern() is DEFAULT_BACKGROUND_PATTERN
            second_surface = pygame.Surface(PATTERN_SIZE)
            paint_default_background(surface=second_surface)
            assert rgb_at(second_surface, x=0, y=0) == BAR_GREY

        assert active_default_background_pattern() is BackgroundPattern.CHANNEL_THREE
        default_surface = pygame.Surface(PATTERN_SIZE)
        paint_default_background(surface=default_surface)
        assert rgb_at(default_surface, x=0, y=0) == VCR_BLUE
